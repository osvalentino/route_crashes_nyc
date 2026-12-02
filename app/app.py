"""How crash-prone is my commute? (Phase 6 Panel app)

Run locally:   panel serve app/app.py --show
On a Space:    panel serve app/app.py --address 0.0.0.0 --port 7860 --allow-websocket-origin "*"

Map: plain Bokeh (Panel's own renderer) with keyless Esri World Gray Canvas tiles. Clicks use Bokeh's ``Tap`` event, which
Panel delivers to Python identically in a local server and on Hugging Face Spaces (no ipywidgets
bridge); crash points use the WebGL backend so ~3,000 points stay smooth.

Wording: recorded crashes only. Sections without crash data are "not covered by the crash data".
"""
from __future__ import annotations

import asyncio
import os
from functools import partial
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:  # works without `pip install -e .`
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402
import panel as pn  # noqa: E402
import xyzservices.providers as xyz  # noqa: E402
from bokeh.events import Tap  # noqa: E402
from bokeh.models import ColumnDataSource, HoverTool, Range1d  # noqa: E402
from bokeh.plotting import figure  # noqa: E402

from crashcommute import app_logic as al  # noqa: E402
from crashcommute import config, geocode, presets, routing, score  # noqa: E402

pn.extension(notifications=True, sizing_mode="stretch_width")

OFFLINE = os.environ.get("CRASHCOMMUTE_APP_OFFLINE") == "1"   # dev flag: score_route_stub, no network
CACHE = al.ResultCache(Path(os.environ["APP_CACHE_DIR"]) if os.environ.get("APP_CACHE_DIR") else None)
NYC_X, NYC_Y = al.mercator([-74.06, -73.76], [40.57, 40.90])
_NYC_BOX = al.fit_aspect(*NYC_X, *NYC_Y, 900, 440)
# Light basemap that needs no API key (CARTO now requires one). Override with MAP_TILES, e.g. "OpenStreetMap.Mapnik".
TILES = os.environ.get("MAP_TILES", "Esri.WorldGrayCanvas")

CSS = """
.cc-card {font-size: 0.95rem; line-height: 1.4}
.cc-big {font-size: 1.35rem; margin: 0.2rem 0}
.cc-kicker {text-transform: uppercase; letter-spacing: .04em; font-size: .78rem; color: #444; margin: 0}
.cc-small {font-size: .85rem; color: #333}
.cc-table {border-collapse: collapse; margin: .4rem 0; font-size: .88rem}
.cc-table caption {text-align: left; font-weight: 600; padding-bottom: .2rem}
.cc-table th, .cc-table td {padding: .15rem .6rem .15rem 0; text-align: left}
.cc-legend span {display: inline-block; margin-right: .9rem; font-size: .85rem}
.cc-legend i {display: inline-block; width: .8rem; height: .8rem; border-radius: 50%; margin-right: .3rem;
              vertical-align: -1px}
"""

HEADER_CSS = """
#header .title, .title {font-size: clamp(0.85rem, 3.8vw, 1.6rem) !important; white-space: nowrap !important; overflow: visible !important; max-width: none !important;}
#sidebar-button, .sidebar-button {display: none !important;}
"""



def _endpoint_box(name: str) -> pn.widgets.TextInput:
    """A plain text box. Suggestions go to a separate Select (see ``_match_list``), never into the box itself:
    Panel's AutocompleteInput resets the typed text whenever its options change, and only opens its menu on
    the next keystroke, so it could not show debounced server-side suggestions."""
    return pn.widgets.TextInput(name=name, placeholder="Address or place, then Enter (e.g. 350 5th Ave)")


NO_MATCH_PICKED = ""


def _match_list() -> pn.widgets.Select:
    return pn.widgets.Select(name="", options={}, visible=False, styles={"margin-top": "-6px"})


class CommuteApp:
    def __init__(self):
        self.layers = score.get_layers()
        self.doc = pn.state.curdoc
        self.ends = {"origin": None, "destination": None}      # GeocodeResult or None
        self._end_version = {"origin": 0, "destination": 0}    # bumped whenever an endpoint is set
        self.suggestions = {"origin": {}, "destination": {}}    # label -> GeocodeResult
        self.click_next = "origin"
        self.result: dict | None = None
        self.preset_entry: dict | None = None
        self.selected = 0
        self._sections_cache: dict = {}
        self.suggester = al.Suggester(lambda t: geocode.autocomplete(t, size=al.SUGGEST_MAX),
                                      skip=geocode.looks_like_intersection)
        self._build_widgets()
        self._build_map()
        self._build_charts()
        self.live_disabled, msg = al.presets_only({**routing.saved_quota(), **routing.quota},
                                                 has_key=bool(config.ors_api_key()) or OFFLINE)
        self._set_presets_only(self.live_disabled, msg)

    # ------------------------------------------------------------------ widgets
    def _build_widgets(self):
        self.units = pn.widgets.RadioButtonGroup(name="Units", options={"km": "km", "mi": "mi"}, value="km",
                                                 button_type="default", button_style="outline", width=110,
                                                 sizing_mode="fixed")
        self.units.param.watch(lambda e: self._on_units(), "value")
        self.how_to_read = pn.pane.Markdown(al.how_to_read("km"), styles={"font-size": "0.85rem"})
        self.mode = pn.widgets.RadioButtonGroup(name="Travel mode", options={"Walk": "walk", "Bike": "bike",
                                                                               "Drive": "drive"},
                                                value="walk", button_type="primary", button_style="outline")
        self.box = {"origin": _endpoint_box("Start"), "destination": _endpoint_box("End")}
        self.matches = {k: _match_list() for k in self.box}
        self.matched = {k: pn.pane.Markdown("", styles={"font-size": "0.85rem", "margin-top": "-6px"})
                        for k in self.box}
        for k, w in self.box.items():
            w.param.watch(lambda e, k=k: self._on_typing(k, e.new), "value_input")
            w.param.watch(lambda e, k=k: self._on_enter(k), "value")      # Enter, or leaving the box
            self.matches[k].param.watch(lambda e, k=k: self._on_pick(k, e.new), "value")
        self.swap = pn.widgets.Button(name="⇅ Swap", button_type="light")
        self.reset = pn.widgets.Button(name="Reset", button_type="light")
        self.go = pn.widgets.Button(name="Score route", button_type="primary")
        self.swap.on_click(self._on_swap)
        self.reset.on_click(self._on_reset)
        self.go.on_click(self._on_score)
        self.click_hint = pn.pane.Markdown("Or click the map: the first click sets the **start**, the next the **end**.",
                                           styles={"font-size": "0.85rem"})
        plist = presets.list_presets()
        self.preset = pn.widgets.Select(name="Preset commutes (no live routing needed)",
                                        options={f"{al.MODE_LABEL[p['mode']]}: {p['title']}": p["id"] for p in plist})
        self.preset_go = pn.widgets.Button(name="Show preset", button_type="success")
        self.preset_go.on_click(self._on_preset)
        self.alert = pn.pane.Alert("", alert_type="warning", visible=False)
        self.status = pn.pane.Markdown("", styles={"font-size": "0.9rem"})
        self.spinner = pn.indicators.LoadingSpinner(value=False, size=24, name="", visible=False)
        self.route_pick = pn.widgets.RadioButtonGroup(name="Route", options={"Route 1": 0}, value=0, visible=False,
                                                      button_type="primary", button_style="outline")
        self.route_pick.param.watch(lambda e: self._select(e.new), "value")
        self.summary = pn.pane.HTML("<p>Pick a preset, or enter a start and an end and press <strong>Score "
                                    "route</strong>.</p>", min_width=280,
                                   stylesheets=[CSS])
        self.alt_table = pn.pane.DataFrame(pd.DataFrame(), index=False, sizing_mode="stretch_width")
        self.alt_box = pn.Column(pn.pane.Markdown("**Routes compared**"), self.alt_table, visible=False)
        self.notes = pn.pane.Markdown("", visible=False)
        self.legend = pn.pane.HTML(
            "<div class='cc-legend'>" + "".join(
                f"<span><i style='background:{al.SEVERITY_COLORS[k]}'></i>{al.SEVERITY_LABEL[k]}</span>"
                for k in ("fatal", "injury", "pdo"))
            + f"<span><i style='background:#009E73;border-radius:0;transform:rotate(45deg)'></i>Hotspot centre</span>"
            + f"<span style='border-bottom:3px dashed {al.NOT_COVERED_COLOR}'>Not covered by the crash data</span>"
            + "</div>", stylesheets=[CSS])

    # ------------------------------------------------------------------ map
    def _build_map(self):
        p = figure(x_axis_type="mercator", y_axis_type="mercator", tools="pan,wheel_zoom,reset",
                   active_scroll="wheel_zoom", output_backend="webgl", sizing_mode="stretch_width", height=480,
                   x_range=Range1d(*_NYC_BOX[:2]), y_range=Range1d(*_NYC_BOX[2:]),
                   title="Click to set the start, then the end")
        p.add_tile(xyz.query_name(TILES))
        p.axis.visible = False
        p.grid.visible = False
        p.toolbar.logo = None
        self.src = {k: ColumnDataSource(v) for k, v in {
            "alt": {"xs": [], "ys": [], "label": []}, "sel": {"xs": [], "ys": [], "label": []},
            "nc": {"xs": [], "ys": [], "reason": [], "km": [], "length": []},
            "pts": {c: [] for c in ("x", "y", "color", "size", "date", "hour", "severity", "injured", "killed")},
            "hot": {c: [] for c in ("x", "y", "name", "injury_crashes", "flags")},
            "end": {c: [] for c in ("x", "y", "label", "role")}}.items()}
        alt = p.multi_line("xs", "ys", source=self.src["alt"], line_color=al.ALT_COLOR, line_width=4, line_alpha=0.7)
        sel = p.multi_line("xs", "ys", source=self.src["sel"], line_color=al.ROUTE_COLOR, line_width=6)
        nc = p.multi_line("xs", "ys", source=self.src["nc"], line_color=al.NOT_COVERED_COLOR, line_width=7,
                          line_dash="dashed")
        pts = p.scatter("x", "y", source=self.src["pts"], size="size", fill_color="color", line_color="white",
                        line_width=0.6, fill_alpha=0.85)
        hot = p.scatter("x", "y", source=self.src["hot"], marker="diamond", size=17, fill_color="#009E73",
                        line_color="#003d2c", fill_alpha=0.9)
        end = p.scatter("x", "y", source=self.src["end"], marker="circle", size=15, fill_color="white",
                        line_color="#111", line_width=3)
        p.add_tools(HoverTool(renderers=[alt, sel], tooltips=[("", "@label")]),
                    HoverTool(renderers=[nc], tooltips=[("", "@reason"), ("Length", "@length")]),
                    HoverTool(renderers=[pts], tooltips=[("Date", "@date"), ("Hour", "@hour"),
                                                         ("Severity", "@severity"), ("People injured", "@injured"),
                                                         ("People killed", "@killed")]),
                    HoverTool(renderers=[hot], tooltips=[("Hotspot", "@name"),
                                                         ("Injury crashes in cluster", "@injury_crashes"),
                                                         ("Notes", "@flags")]),
                    HoverTool(renderers=[end], tooltips=[("", "@role: @label")]))
        p.on_event(Tap, self._on_tap)
        self.fig = p
        self.map_pane = pn.pane.Bokeh(p, sizing_mode="stretch_width", min_height=360)

    def _build_charts(self):
        self.hour_fig = figure(height=220, sizing_mode="stretch_width", toolbar_location=None,
                               x_range=[f"{h:02d}" for h in range(24)], title="Crashes by hour of day (worst hours in orange)")
        self.hour_src = ColumnDataSource({"h": [], "count": [], "color": [], "label": []})
        self.hour_fig.vbar(x="h", top="count", width=0.8, color="color", source=self.hour_src)
        self.hour_fig.add_tools(HoverTool(tooltips=[("Hour", "@label"), ("Crashes", "@count")]))
        self.hour_fig.xaxis.major_label_orientation = 0.9
        self.sev_fig = figure(height=170, sizing_mode="stretch_width", toolbar_location=None,
                              y_range=["No injury reported", "Someone injured", "Someone killed"],
                              title="Crashes by severity")
        self.sev_src = ColumnDataSource({"severity": [], "count": [], "color": []})
        self.sev_fig.hbar(y="severity", right="count", height=0.7, color="color", source=self.sev_src)
        self.sev_fig.add_tools(HoverTool(tooltips=[("", "@severity"), ("Crashes", "@count{0.0}")]))
        self.worst_text = pn.pane.Markdown("", styles={"font-size": "0.85rem"})
        self.charts = pn.Column(self.hour_fig, self.worst_text, self.sev_fig, min_width=280,
                                styles={"flex": "1 1 320px"}, visible=False)

    # ------------------------------------------------------------------ endpoints
    def _label(self, k):
        g = self.ends[k]
        self.matched[k].object = "" if g is None else f"Matched: **{g.label}**"

    def _set_end(self, k, g):
        self._end_version[k] += 1
        self.ends[k] = g
        self._label(k)
        self._draw_endpoints()

    def _on_typing(self, k, text):
        """Every keystroke: schedule a debounced lookup. Never writes to the box."""
        token = self.suggester.typed(k, text)
        if OFFLINE or not self.suggester.wanted(text):
            return
        pn.state.execute(partial(self._suggest, k, token, text))

    async def _suggest(self, k, token, text):
        res = await self.suggester.suggest(k, token, text)
        if res is not None:
            self._ui(partial(self._apply_suggestions, k, text, res))

    def _apply_suggestions(self, k, text, res):
        if not self.suggester.is_current(self.box[k].value_input, text):
            return                                   # the user kept typing: drop the stale response
        self.suggestions[k] = {r.label: r for r in res}
        self._show_matches(k)

    def _show_matches(self, k):
        """Fill the match list under box ``k`` (the box itself is never written to)."""
        labels = list(self.suggestions[k])[:al.SUGGEST_MAX]
        head = f"{len(labels)} match{'es' if len(labels) != 1 else ''}: pick one" if labels else "No matches"
        self.matches[k].options = {head: NO_MATCH_PICKED, **{lab: lab for lab in labels}}
        self.matches[k].value = NO_MATCH_PICKED
        self.matches[k].visible = bool(labels)

    def _hide_matches(self, k):
        self.suggestions[k] = {}
        self.matches[k].options = {}
        self.matches[k].visible = False

    def _on_pick(self, k, label):
        """A match was chosen from the list under the box."""
        if label and label in self.suggestions[k]:
            self._set_end(k, self.suggestions[k][label])

    def _on_enter(self, k):
        """Enter in a box: use the match with exactly that text, else geocode the text (off the event loop)."""
        text = (self.box[k].value_input or "").strip()
        if not text:
            return
        if text in self.suggestions[k]:
            self._set_end(k, self.suggestions[k][text])
            return
        if OFFLINE:
            self.matched[k].object = "Offline mode: use a preset."
            return
        self.matched[k].object = "Looking up…"
        pn.state.execute(partial(self._geocode_text, k, text, self._end_version[k]))

    async def _geocode_text(self, k, text, version):
        g, err = await self._lookup(text)
        self._ui(partial(self._apply_geocode, k, text, g, err, version))

    @staticmethod
    async def _lookup(text):
        try:
            return await asyncio.to_thread(geocode.geocode, text), None
        except geocode.GeocodeError as exc:
            return None, exc.message

    def _apply_geocode(self, k, text, g, err, version):
        if (self._end_version[k] != version          # a match was picked (or the map clicked) meanwhile
                or not self.suggester.is_current((self.box[k].value_input or "").strip(), text)):
            return                                   # ... or the box changed while looking up
        if g is not None:
            self._set_end(k, g)
        else:
            self.ends[k] = None
            self.matched[k].object = f"⚠ {err}"
            self._draw_endpoints()

    def _on_tap(self, event):
        if self.live_disabled:
            return
        lon, lat = al.lonlat(event.x, event.y)
        k = self.click_next
        try:
            g = geocode.geocode((lon, lat))
        except geocode.GeocodeError as exc:
            self.matched[k].object = f"⚠ {exc.message}"
            return
        if k == "origin":
            self.ends["destination"] = None
            self._clear_box("destination")
            self._label("destination")
        self._clear_box(k)
        self._set_end(k, g)
        self.click_next = "destination" if k == "origin" else "origin"
        self.fig.title.text = "Click to set the end" if self.click_next == "destination" else \
            "Click to set a new start (or press Score route)"

    def _clear_box(self, k):
        """Empty a box and its match list (map clicks and Reset only; typing handlers never write the box)."""
        self.suggester.typed(k, "")                  # drops any lookup still in flight for this box
        self.box[k].value = self.box[k].value_input = ""
        self._hide_matches(k)

    def _on_swap(self, _):
        o, d = self.ends["origin"], self.ends["destination"]
        self.ends = {"origin": d, "destination": o}
        for k in self.ends:
            self._label(k)
        self._draw_endpoints()

    def _on_reset(self, _):
        self.ends = {"origin": None, "destination": None}
        for k in self.box:
            self._clear_box(k)
            self._label(k)
        self.click_next = "origin"
        self.fig.title.text = "Click to set the start, then the end"
        self._clear_result()
        self._draw_endpoints()

    def _draw_endpoints(self):
        pts = [(g, role) for g, role in ((self.ends["origin"], "Start"), (self.ends["destination"], "End")) if g]
        x, y = al.mercator([g.lon for g, _ in pts], [g.lat for g, _ in pts]) if pts else ([], [])
        self.src["end"].data = {"x": list(x), "y": list(y), "label": [g.label for g, _ in pts],
                                "role": [r for _, r in pts]}

    # ------------------------------------------------------------------ scoring
    def _set_presets_only(self, on: bool, msg: str):
        self.live_disabled = on
        for w in (*self.box.values(), *self.matches.values(), self.go, self.swap):
            w.disabled = on
        self.alert.object, self.alert.visible = msg, bool(on)
        self.click_hint.visible = not on

    def _ui(self, fn):
        """Run ``fn`` on the next tick, holding the Bokeh document lock (needed after an ``await``)."""
        self.doc.add_next_tick_callback(fn)

    def _busy(self, on: bool, text: str = ""):
        self.spinner.value = self.spinner.visible = on
        self.go.disabled = on or self.live_disabled
        self.preset_go.disabled = on
        self.status.object = text

    async def _on_score(self, _):
        # UI changes below go through self._ui: after an ``await`` this callback no longer holds the document lock.
        for k in ("origin", "destination"):         # typed but not confirmed with Enter: look it up now
            text = (self.box[k].value_input or "").strip()
            if self.ends[k] is None and text and not OFFLINE:
                version = self._end_version[k]
                g, err = await self._lookup(text)
                if g is not None and version == self._end_version[k]:
                    self.ends[k] = g
                self._ui(partial(self._apply_geocode, k, text, g, err, version))
        o, d = self.ends["origin"], self.ends["destination"]
        if o is None or d is None:
            self._ui(partial(setattr, self.status, "object", "⚠ Set a start and an end first (type an address and "
                             "press Enter, pick a match, or click the map)."))
            return
        mode = self.mode.value
        self.preset_entry = None
        self._ui(partial(self._busy, True, "Routing and scoring… the main route appears first, alternatives follow."))
        try:
            if OFFLINE:
                result = score.score_route_stub(o.label, d.label, mode)
            else:
                ends = iter([o, d])
                result = await asyncio.to_thread(
                    al.live_query, "origin", "destination", mode, self.layers, CACHE,
                    on_partial=lambda r: self.doc.add_next_tick_callback(lambda: self._show(r, partial=True)),
                    geocode_fn=lambda q: next(ends))
        except Exception as exc:  # noqa: BLE001
            result = {"status": "error", "error": {"code": "internal_error", "message": f"{type(exc).__name__}."}}
        self._ui(partial(self._finish_score, result))

    def _finish_score(self, result):
        self._busy(False)
        if result.get("status") != "ok":
            code = (result.get("error") or {}).get("code")
            self._clear_result()
            self.status.object = "⚠ " + al.error_message(result)
            if code == "ors_quota_exhausted":
                self._set_presets_only(*al.presets_only({"remaining": 0}, True))
            return
        self._show(result)
        q = {**routing.saved_quota(), **routing.quota}
        if al.presets_only(q, True)[0] and not OFFLINE:
            self._set_presets_only(*al.presets_only(q, True))

    async def _on_preset(self, _):
        pid = self.preset.value
        self._busy(True, "Loading preset…")
        entry = await asyncio.to_thread(presets.load_preset, pid)
        self._ui(partial(self._apply_preset, entry))

    def _apply_preset(self, entry):
        self.preset_entry = entry
        self.mode.value = entry["mode"]
        for k in ("origin", "destination"):
            p = entry[k]
            self._end_version[k] += 1
            self.ends[k] = geocode.GeocodeResult(p["label"], p["lon"], p["lat"], p["confidence"], p["borough"],
                                                 p["source"])
            self._label(k)
        self._draw_endpoints()
        self._busy(False, f"Preset: **{entry['title']}**. {entry['description']}"
                   + ("".join(f" _{n}_" for n in entry["geocode_notes"])))
        self._show(entry["result"])

    # ------------------------------------------------------------------ results
    def _clear_result(self):
        self.result = None
        for k in ("alt", "sel", "nc", "pts", "hot"):
            self.src[k].data = {c: [] for c in self.src[k].data}
        self.route_pick.visible = self.alt_box.visible = self.notes.visible = self.charts.visible = False
        self.summary.object = ""

    def _show(self, result: dict, partial: bool = False):
        self.result = result
        routes = result["routes"]
        self.route_pick.options = {("Route 1 (recommended)" if r["route_index"] == 0 else f"Route {r['route_index'] + 1}"):
                                   r["route_index"] for r in routes}
        self.route_pick.visible = len(routes) > 1
        if self.route_pick.value not in [r["route_index"] for r in routes]:
            self.route_pick.value = 0
        self._select(self.route_pick.value, zoom=True)
        if len(routes) > 1:
            self.alt_table.object = al.alternatives_table(routes, result["query"]["mode"], self.units.value)
            self.alt_box.visible = True
        else:
            self.alt_box.visible = False
        if partial:
            self.status.object = "Main route scored; scoring the alternatives…"
        elif not self.preset_entry:
            self.status.object = ""

    def _select(self, idx, zoom: bool = False):
        if not self.result:
            return
        self.selected = idx
        routes = self.result["routes"]
        route = next((r for r in routes if r["route_index"] == idx), routes[0])
        mode = self.result["query"]["mode"]
        if self.preset_entry is not None and not route.get("sections"):
            key = (self.preset_entry["id"], route["route_index"])
            if key in self._sections_cache:
                route["sections"] = self._sections_cache[key]
            else:
                pn.state.execute(partial(self._load_sections, self.preset_entry, route["route_index"]))
        unit = self.units.value
        lay = al.map_layers(self.result, selected=route["route_index"], unit=unit)
        others = [i for i, ri in enumerate(lay["routes"]["index"]) if ri != route["route_index"]]
        mine = [i for i, ri in enumerate(lay["routes"]["index"]) if ri == route["route_index"]]
        pick = lambda ids: {k: [lay["routes"][k][i] for i in ids] for k in ("xs", "ys", "label")}  # noqa: E731
        self.src["alt"].data, self.src["sel"].data = pick(others), pick(mine)
        self.src["nc"].data = lay["not_covered"]
        self.src["pts"].data = {c: list(lay["points"][c]) for c in self.src["pts"].data}
        self.src["hot"].data = {c: list(lay["hotspots"][c]) for c in self.src["hot"].data}
        if zoom and (b := al.bounds(lay)):
            self._zoom(*b)
        card = al.summary_card(route, mode, unit)
        self.summary.object = al.summary_html(card, mode)
        h = al.hourly_data(route)
        self.hour_src.data = {"h": [f"{i:02d}" for i in h["hour"]], "count": list(h["count"]),
                              "color": [al.WORST_HOUR_COLOR if w else al.HOUR_COLOR for w in h["worst"]],
                              "label": list(h["label"])}
        worst = route["hourly"]["worst_hours"]
        self.worst_text.object = ("Worst hours: " + ", ".join(f"{w['hour']:02d}:00 ({w['count']})" for w in worst)
                                  if worst else "Too few crashes to rank the worst hours of the day.")
        sv = al.severity_data(route)
        self.sev_src.data = {"severity": list(sv["severity"]), "count": list(sv["count"]),
                             "color": [al.SEVERITY_COLORS[k] for k in sv["key"]]}
        self.notes.object = "**Data notes**\n\n" + "\n".join(f"* {n}" for n in card["data_notes"])
        self.notes.visible = self.charts.visible = True

    def _on_units(self):
        """Display units changed: re-render the current result and selected route (no re-scoring, no zoom)."""
        unit = self.units.value
        self.how_to_read.object = al.how_to_read(unit)
        if not self.result:
            return
        if len(self.result["routes"]) > 1:
            self.alt_table.object = al.alternatives_table(self.result["routes"], self.result["query"]["mode"], unit)
        self._select(self.selected)

    def _zoom(self, x0, x1, y0, y1):
        """Show this box without distortion: widen one axis to the plot's pixel aspect ratio."""
        w = self.fig.inner_width or 900
        h = self.fig.inner_height or 440
        x0, x1, y0, y1 = al.fit_aspect(x0, x1, y0, y1, w, h)
        self.fig.x_range.start, self.fig.x_range.end = x0, x1
        self.fig.y_range.start, self.fig.y_range.end = y0, y1

    async def _load_sections(self, entry, idx):
        """Presets were published before ``sections`` existed: compute them once, off the event loop."""
        self.status.object = "Drawing the sections not covered by the crash data…"
        secs = await asyncio.to_thread(al.preset_sections, entry, idx, self.layers)
        self._ui(partial(self._apply_sections, entry, idx, secs))

    def _apply_sections(self, entry, idx, secs):
        self._sections_cache[(entry["id"], idx)] = secs
        if self.preset_entry is entry and self.selected == idx:
            route = next(r for r in self.result["routes"] if r["route_index"] == idx)
            route["sections"] = secs
            self.src["nc"].data = al.map_layers(self.result, selected=idx, unit=self.units.value)["not_covered"]
        self.status.object = f"Preset: **{entry['title']}**. {entry['description']}"

    # ------------------------------------------------------------------ layout
    def view(self):
        controls = pn.Column(
            pn.pane.Markdown("Recorded crashes along a route in New York City, 2021–2025."),
            self.alert, pn.Row(self.mode, self.units), self.box["origin"], self.matches["origin"], self.matched["origin"],
            self.box["destination"], self.matches["destination"], self.matched["destination"], pn.Row(self.swap, self.reset), self.go, self.click_hint,
            pn.layout.Divider(), self.preset, self.preset_go, pn.layout.Divider(),
            self.how_to_read,
            styles={"flex": "1 1 300px", "max-width": "440px"}, min_width=260)
        results = pn.Column(
            pn.Row(self.spinner, self.status), self.map_pane, self.legend, self.route_pick,
            pn.FlexBox(pn.Column(self.summary, min_width=260, styles={"flex": "1 1 320px"}),
                       self.charts, flex_wrap="wrap"),
            self.alt_box, self.notes, styles={"flex": "3 1 520px"}, min_width=260)
        body = pn.FlexBox(controls, results, flex_wrap="wrap", gap="24px", sizing_mode="stretch_width")
        return pn.template.FastListTemplate(
            title="How crash-prone is my commute?", main=[body], accent=al.ROUTE_COLOR,
            header_background="#183d32", theme_toggle=False, raw_css=[HEADER_CSS],
            meta_viewport="width=device-width, initial-scale=1",
            meta_description="Recorded crashes along a walking, cycling or driving route in New York City, 2021-2025.",
            main_layout=None)


CommuteApp().view().servable()
