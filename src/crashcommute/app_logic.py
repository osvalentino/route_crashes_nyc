"""Phase 6: data shaping for the Panel app (no UI code here, so it can be unit-tested).

Everything the app shows comes from ``score.score_route`` (or its public steps) and the published
preset file. Wording rules: recorded crashes only; never "risk", "safe" or "dangerous"; sections
without crash data are "not covered by the crash data", never zero.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, route_types

PRESET_RESERVE = 20                      # below this many ORS requests left today -> presets only
SITE_URL = "https://osvalentino.github.io/route_crashes_nyc/"
METHODS_URL = SITE_URL + "methods.html"
SPACE_URL = "https://huggingface.co/spaces/ovaceves/nyc_crashes"

MODE_LABEL = {"walk": "Walk", "bike": "Bike", "drive": "Drive"}
MODE_NOUN = {"walk": "walking", "bike": "cycling", "drive": "driving"}
PRIMARY_LABEL = {
    "walk": "crashes in which a pedestrian was injured or killed",
    "bike": "crashes in which a cyclist or e-bike/e-scooter rider was injured or killed",
    "drive": "recorded crashes (all severities)",
}
# Colour-blind-safe (Okabe-Ito / Paul Tol), with marker size as a second cue.
SEVERITY_COLORS = {"fatal": "#882255", "injury": "#E69F00", "pdo": "#8C8C8C"}
SEVERITY_SIZE = {"fatal": 12, "injury": 7, "pdo": 5}
SEVERITY_LABEL = {"fatal": "Someone killed", "injury": "Someone injured", "pdo": "No injury reported"}
ROUTE_COLOR, ALT_COLOR, NOT_COVERED_COLOR = "#0072B2", "#7A9CC6", "#6E6E6E"
WORST_HOUR_COLOR, HOUR_COLOR = "#D55E00", "#56B4E9"
NOT_COVERED_LABELS = {
    "off_street": "Away from streets (park path or plaza)",
    "no_usable_rate": "Highway section without a reliable crash rate",
    "port_authority": "Port Authority crossing (NYPD records almost none of its crashes)",
    "expressway_not_scored_for_mode": "Beside an expressway (not counted for walking or cycling)",
    "independent_path": "Separate path, cycleway, steps or ferry",
    "unverified_path_type": "Path type unknown or unverified",
}
COVERED_LABELS = {"covered_street": "Covered: city streets", "covered_highway": "Covered: highway/bridge rate"}
PEOPLE_ROWS = [("Pedestrians", "ped"), ("Cyclists", "cyc"), ("Motorists", "mot"), ("All people", "persons")]

ERROR_HINTS = {
    "no_geocode_match": "Try a street address (for example 350 5th Ave) or a well-known place name.",
    "outside_nyc": "Pick a start and end inside the five boroughs.",
    "geocoder_unavailable": "The NYC address search is not responding. Try again in a minute, or pick a preset.",
    "unroutable": "Try points closer to a street, or a different travel mode.",
    "ors_quota_exhausted": "Live routing is paused for today. The preset commutes still work.",
    "ors_unavailable": "The routing service is not responding. Try again later, or pick a preset.",
    "missing_api_key": "Live routing is not configured here. The preset commutes still work.",
    "invalid_input": "Enter a start and an end, and pick walk, bike or drive.",
    "internal_error": "Something went wrong while scoring. Try another route or a preset.",
}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def mercator(lon, lat):
    """EPSG:4326 -> Web Mercator (metres), as numpy arrays."""
    lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
    x = lon * 20037508.34 / 180.0
    y = np.log(np.tan((90.0 + lat) * math.pi / 360.0)) * 6378137.0
    return x, y


def lonlat(x, y):
    """Web Mercator -> EPSG:4326."""
    lon = float(x) / 20037508.34 * 180.0
    lat = math.degrees(2 * math.atan(math.exp(float(y) / 6378137.0)) - math.pi / 2)
    return lon, lat


def fmt(x, digits=1):
    return "–" if x is None else f"{x:,.{digits}f}"


# --------------------------------------------------------------------------- #
# Display units (km | mi). Scores, percentiles and published data stay in km; only labels change.
# --------------------------------------------------------------------------- #
KM_PER_MI = 1.609344
UNITS = ("km", "mi")
UNIT_ABBR = {"km": "km", "mi": "mi"}          # compact labels: lengths, table headers, hover
UNIT_WORD = {"km": "km", "mi": "mile"}        # prose: "per covered km" / "per covered mile"


def convert(value, unit: str = "km", *, per: bool = False):
    """The one distance conversion used for display. ``value`` is in km (a length) or, with ``per=True``,
    a rate per km. Returns it in ``unit`` (km or mi); None stays None."""
    if unit not in UNITS:
        raise ValueError(f"unit must be one of {UNITS}, not {unit!r}")
    if value is None or unit == "km":
        return value
    return value * KM_PER_MI if per else value / KM_PER_MI


def fmt_length(km, unit: str = "km", digits: int = 2) -> str:
    """'1.78 km' or '1.10 mi'."""
    v = convert(km, unit)
    return "–" if v is None else f"{v:,.{digits}f} {UNIT_ABBR[unit]}"


def bin_label(bin_text: str | None, unit: str = "km") -> str | None:
    """Reference length bin for display: '1.5-3 km' -> '1.5–3 km' or '0.9–1.9 mi' (one decimal in miles)."""
    if not bin_text:
        return bin_text
    m = re.fullmatch(r"\s*([\d.]+)\s*[-–]\s*([\d.]+)\s*km\s*", str(bin_text))
    if not m:
        return convert_text(str(bin_text), unit)
    if unit == "km":
        return f"{m.group(1)}–{m.group(2)} km"
    lo, hi = (convert(float(g), unit) for g in m.groups())
    return f"{lo:.1f}–{hi:.1f} {UNIT_ABBR[unit]}"


_RANGE_KM = re.compile(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*km\b")
_NUM_KM = re.compile(r"(\d+(?:\.(\d+))?)\s*km\b")
_PER_KM = re.compile(r"\bper (covered )?km\b")


def convert_text(text: str, unit: str = "km") -> str:
    """Convert distances inside free text (data notes): ranges like '1.5-3 km', single values like '0.22 km'
    (same decimals, at least one) and 'per (covered) km'. Unchanged in km."""
    if unit == "km" or not text:
        return text
    text = _RANGE_KM.sub(lambda m: bin_label(m.group(0), unit), text)

    def one(m):
        digits = max(1, len(m.group(2) or ""))
        return f"{convert(float(m.group(1)), unit):.{digits}f} {UNIT_ABBR[unit]}"
    text = _NUM_KM.sub(one, text)
    return _PER_KM.sub(lambda m: f"per {m.group(1) or ''}{UNIT_WORD[unit]}", text)


def how_to_read(unit: str = "km") -> str:
    """The app's 'How to read this' panel, in the chosen display unit."""
    w = UNIT_WORD[unit]
    return f"""
**How to read this**

* Counts are **crashes recorded by NYPD in 2021–2025** on the streets this route uses: crashes
  involving pedestrians (walk), cyclists and e-bike/e-scooter riders (bike) or all crashes (drive).
  They describe how common recorded crashes were along the route, not what will happen on your trip.
* **Crashes per covered {w}** divides by the length that has crash data. Grey dashed stretches are
  **not covered by the crash data** (park paths, separate paths, some highway ramps): that is not the
  same as zero crashes.
* Highways and bridges use each road's average recorded crash rate in both directions, so those counts
  can be fractional and are not drawn as points.
* The **percentile** compares the route with reference routes of similar length across all of NYC
  (200 per mode).
* Percentiles are the same in either unit: switching between km and miles changes the labels, not the comparison.
* Dots are individual crashes (darker and larger = more severe); diamonds mark the centre of an
  injury-crash cluster (hotspot).

[Methods and limitations on the project website]({METHODS_URL})
"""


def error_message(result: dict) -> str:
    """Plain-language message for a ``status == "error"`` result."""
    err = result.get("error") or {}
    code = err.get("code", "internal_error")
    msg = err.get("message") or "The route could not be scored."
    hint = ERROR_HINTS.get(code, "")
    return f"{msg} {hint}".strip()


def presets_only(quota: dict | None, has_key: bool, reserve: int = PRESET_RESERVE) -> tuple[bool, str]:
    """(presets-only?, message). Live routing needs a key and at least ``reserve`` ORS requests left."""
    if not has_key:
        return True, ("Live routing is not configured on this server, so only the preset commutes are available. "
                      "They show the same results the live tool would.")
    remaining = (quota or {}).get("remaining")
    if remaining is not None and remaining < reserve:
        return True, ("Today's live-routing allowance is almost used up, so only the preset commutes are available "
                      "until it resets (about 01:15 UTC).")
    return False, ""


# --------------------------------------------------------------------------- #
# Search-box suggestions: debounced, off the event loop, stale responses dropped
# --------------------------------------------------------------------------- #
SUGGEST_DELAY_S = 0.4
SUGGEST_MIN_CHARS = 3
SUGGEST_MAX = 6


class Suggester:
    """Debounced, stale-safe address suggestions for a search box (no UI code, so it can be unit-tested).

    ``typed(key, text)`` is called on every keystroke and returns a token. ``suggest(key, token, text)``
    waits ``delay`` seconds, gives up if another keystroke arrived in the meantime (newer token) or the
    text is too short / skipped, runs ``lookup(text)`` in a worker thread (never blocking the event loop),
    and returns the results, or None if the box moved on while the lookup was running. The UI must still
    check :meth:`is_current` against the box's text before showing results.
    """

    def __init__(self, lookup, delay: float = SUGGEST_DELAY_S, min_chars: int = SUGGEST_MIN_CHARS, skip=None):
        self.lookup, self.delay, self.min_chars, self.skip = lookup, delay, min_chars, skip
        self._token: dict = {}

    def wanted(self, text) -> bool:
        t = (text or "").strip()
        return len(t) >= self.min_chars and not (self.skip and self.skip(t))

    def typed(self, key, text) -> int:
        self._token[key] = self._token.get(key, 0) + 1
        return self._token[key]

    def latest(self, key, token) -> bool:
        return self._token.get(key) == token

    async def suggest(self, key, token, text):
        await asyncio.sleep(self.delay)
        if not self.latest(key, token) or not self.wanted(text):
            return None
        try:
            res = await asyncio.to_thread(self.lookup, text)
        except Exception:  # noqa: BLE001  (a failed lookup just means no suggestions)
            return None
        return res if self.latest(key, token) else None

    @staticmethod
    def is_current(box_text, looked_up_text) -> bool:
        """Show results only if the box still holds exactly the text that was looked up."""
        return (box_text or "") == (looked_up_text or "")


# --------------------------------------------------------------------------- #
# Summary card, charts and tables
# --------------------------------------------------------------------------- #
def percentile_text(route: dict, mode: str, unit: str = "km") -> str:
    p = route.get("percentile")
    if p is not None:
        n, b = route.get("percentile_reference_n"), bin_label(route.get("percentile_bin"), unit)
        txt = (f"More recorded {MODE_NOUN[mode]} crashes per covered {UNIT_WORD[unit]} than {p:.0f}% of {n} "
               f"reference {MODE_NOUN[mode]} routes of similar length ({b}) across all of NYC.")
        if route.get("percentile_provisional"):
            txt += " Provisional: more reference routes are still being added."
        return txt
    reasons = route.get("low_data_reasons") or []
    if reasons:
        return "No comparison with other routes: " + " ".join(convert_text(r, unit) for r in reasons)
    return "No comparison with other routes: no reference routes of this length are available."


def summary_card(route: dict, mode: str, unit: str = "km") -> dict:
    """Values for one route's summary card. ``*_km`` keys are the scored values; the ``*_unit``/``length``
    keys are the same values converted to the display ``unit``."""
    cov, cr, pe, met = route["coverage"], route["crashes"], route["people"], route["metrics"]
    pdo = max(0.0, cr["total"] - cr["injury"] - cr["fatal"])
    not_cov = [{"reason": NOT_COVERED_LABELS.get(k, k), "km": v, "length": fmt_length(v, unit)}
               for k, v in cov["not_covered_km"].items() if v and v >= 0.005]
    people = [{"who": who, "injured": pe[f"{key}_injured"], "killed": pe[f"{key}_killed"]} for who, key in PEOPLE_ROWS]
    pi, pk = met.get("persons_injured_per_km"), met.get("persons_killed_per_km")
    return {
        "unit": unit,
        "route_index": route["route_index"],
        "length_km": route["distance_km"],
        "length": fmt_length(route["distance_km"], unit),
        "duration_min": route.get("duration_min"),
        "primary_label": PRIMARY_LABEL[mode],
        "crashes_per_km": met["crashes_per_km"],
        "injury_fatal_per_km": met["injury_fatal_per_km"],
        "crashes_per_unit": convert(met["crashes_per_km"], unit, per=True),
        "injury_fatal_per_unit": convert(met["injury_fatal_per_km"], unit, per=True),
        "persons_injured_per_unit": convert(pi, unit, per=True),
        "persons_killed_per_unit": convert(pk, unit, per=True),
        "crashes": {"total": cr["total"], "fatal": cr["fatal"], "injury": cr["injury"], "no_injury": round(pdo, 2)},
        "people": people,
        "coverage_share": cov["coverage_share"],
        "covered_km": cov["covered_km"],
        "covered_length": fmt_length(cov["covered_km"], unit),
        "not_covered": not_cov,
        "percentile": route.get("percentile"),
        "percentile_provisional": route.get("percentile_provisional"),
        "percentile_text": percentile_text(route, mode, unit),
        "low_data": route["low_data"],
        "hotspots": len(route["hotspots"]),
        "data_notes": [convert_text(n, unit) for n in route["data_notes"]],
    }


def summary_html(card: dict, mode: str) -> str:
    """The summary card as accessible HTML (no colour-only information)."""
    c = card["crashes"]
    w = UNIT_WORD[card.get("unit", "km")]
    nc = "".join(f"<li>{x['reason']}: {x['length']}</li>" for x in card["not_covered"]) or "<li>None</li>"
    ppl = "".join(f"<tr><th scope='row'>{p['who']}</th><td>{p['injured']:g}</td><td>{p['killed']:g}</td></tr>"
                  for p in card["people"])
    dur = f" · about {card['duration_min']:.0f} min" if card["duration_min"] else ""
    return f"""
<div class="cc-card">
  <p class="cc-kicker">Route {card['route_index'] + 1}: {card['length']}{dur} · {MODE_NOUN[mode]}</p>
  <p class="cc-big"><strong>{fmt(card['crashes_per_unit'])}</strong> recorded crashes per covered {w}</p>
  <p class="cc-small">Counting {card['primary_label']}, 2021–2025.</p>
  <p class="cc-small">Crashes in which someone was injured or killed: <strong>{fmt(card['injury_fatal_per_unit'])}</strong>
    per covered {w}. People injured: <strong>{fmt(card['persons_injured_per_unit'])}</strong> per covered {w};
    killed: <strong>{fmt(card['persons_killed_per_unit'], 2)}</strong> per covered {w}.</p>
  <table class="cc-table"><caption>Recorded crashes on the covered part</caption>
    <tr><th scope="row">Total</th><td>{c['total']:g}</td></tr>
    <tr><th scope="row">Someone killed</th><td>{c['fatal']:g}</td></tr>
    <tr><th scope="row">Someone injured</th><td>{c['injury']:g}</td></tr>
    <tr><th scope="row">No injury reported</th><td>{c['no_injury']:g}</td></tr></table>
  <table class="cc-table"><caption>People hurt in all recorded crashes on the covered part</caption>
    <tr><th></th><th scope="col">Injured</th><th scope="col">Killed</th></tr>{ppl}</table>
  <p><strong>Covered by the crash data:</strong> {card['coverage_share']:.0%} ({card['covered_length']}).</p>
  <p class="cc-small">Not covered by the crash data (not the same as zero crashes):</p><ul class="cc-small">{nc}</ul>
  <p><strong>Comparison:</strong> {card['percentile_text']}</p>
</div>"""


def hourly_data(route: dict) -> pd.DataFrame:
    h = route["hourly"]
    worst = {w["hour"] for w in h["worst_hours"]}
    return pd.DataFrame({"hour": range(24), "count": h["counts"], "worst": [i in worst for i in range(24)],
                         "label": [f"{i:02d}:00" for i in range(24)]})


def severity_data(route: dict) -> pd.DataFrame:
    c = route["crashes"]
    pdo = max(0.0, c["total"] - c["injury"] - c["fatal"])
    return pd.DataFrame({"severity": ["Someone killed", "Someone injured", "No injury reported"],
                         "key": ["fatal", "injury", "pdo"], "count": [c["fatal"], c["injury"], pdo]})


def alternatives_table(routes: list[dict], mode: str, unit: str = "km") -> pd.DataFrame:
    a, w = UNIT_ABBR[unit], UNIT_WORD[unit]

    def rate(x):
        v = convert(x, unit, per=True)
        return None if v is None else round(v, 2)
    rows = []
    for r in routes:
        m = r["metrics"]
        pi, pk = m.get("persons_injured_per_km"), m.get("persons_killed_per_km")
        people = None if pi is None or pk is None else pi + pk
        rows.append({"Route": f"{r['route_index'] + 1}" + (" (recommended)" if r["route_index"] == 0 else ""),
                     f"Length ({a})": round(convert(r["distance_km"], unit), 2),
                     "minutes": None if r.get("duration_min") is None else round(r["duration_min"]),
                     f"Crashes per covered {w}": rate(m["crashes_per_km"]),
                     f"Injury or fatal crashes per covered {w}": rate(m["injury_fatal_per_km"]),
                     f"People injured or killed per covered {w}": rate(people),
                     "Crashes (total)": r["crashes"]["total"],
                     "Killed or injured (crashes)": r["crashes"]["injury"] + r["crashes"]["fatal"],
                     "Covered": f"{r['coverage']['coverage_share']:.0%}",
                     "Percentile": "–" if r["percentile"] is None else f"{r['percentile']:.0f}"
                     + (" (provisional)" if r.get("percentile_provisional") else "")})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# Map layers (Web Mercator, ready for Bokeh ColumnDataSources)
# --------------------------------------------------------------------------- #
def _line_xy(geom: dict):
    c = np.asarray(geom["coordinates"], dtype=float)
    return mercator(c[:, 0], c[:, 1])


def map_layers(result: dict, selected: int = 0, unit: str = "km") -> dict:
    """Layers for the map: route lines, not-covered sections, crash points, hotspots, endpoints."""
    routes = result.get("routes") or []
    out = {"routes": {"xs": [], "ys": [], "index": [], "label": []},
           "not_covered": {"xs": [], "ys": [], "reason": [], "km": [], "length": []},
           "points": pd.DataFrame(columns=["x", "y", "color", "size", "date", "hour", "severity", "injured", "killed"]),
           "hotspots": pd.DataFrame(columns=["x", "y", "name", "injury_crashes", "flags"]),
           "endpoints": pd.DataFrame(columns=["x", "y", "label", "role"])}
    for r in routes:
        x, y = _line_xy(r["geometry"])
        out["routes"]["xs"].append(list(x)); out["routes"]["ys"].append(list(y))
        out["routes"]["index"].append(r["route_index"])
        out["routes"]["label"].append(f"Route {r['route_index'] + 1}")
    sel = next((r for r in routes if r["route_index"] == selected), routes[0] if routes else None)
    if sel is None:
        return out
    for s in sel.get("sections") or []:
        if s["covered"]:
            continue
        x, y = _line_xy(s["geometry"])
        out["not_covered"]["xs"].append(list(x)); out["not_covered"]["ys"].append(list(y))
        out["not_covered"]["reason"].append(NOT_COVERED_LABELS.get(s["status"], s["status"])
                                            + " (not covered by the crash data)")
        out["not_covered"]["km"].append(round(s["km"], 2))
        out["not_covered"]["length"].append(fmt_length(s["km"], unit))
    pts = sel.get("crash_points") or []
    if pts:
        df = pd.DataFrame(pts)
        x, y = mercator(df["lon"], df["lat"])
        order = df["severity"].map({"pdo": 0, "injury": 1, "fatal": 2}).fillna(0)
        out["points"] = pd.DataFrame({
            "x": x, "y": y, "color": df["severity"].map(SEVERITY_COLORS).fillna("#8C8C8C"),
            "size": df["severity"].map(SEVERITY_SIZE).fillna(5),
            "date": df["date"], "hour": [("unknown" if h is None or (isinstance(h, float) and np.isnan(h))
                                          else f"{int(h):02d}:00") for h in df["hour"]],
            "severity": df["severity"].map(SEVERITY_LABEL).fillna(df["severity"]),
            "injured": df["persons_injured"], "killed": df["persons_killed"], "_o": order,
        }).sort_values("_o").drop(columns="_o").reset_index(drop=True)   # fatal drawn on top
    if sel["hotspots"]:
        h = pd.DataFrame(sel["hotspots"])
        x, y = mercator(h["lon"], h["lat"])
        spread = f"spread out (>{convert_text('1 km', unit)})"
        flags = ["; ".join(f for f, on in (("shape changes with clustering settings", a), (spread, b))
                           if on) or "none" for a, b in zip(h["parameter_sensitive"], h["diffuse_extent"])]
        out["hotspots"] = pd.DataFrame({"x": x, "y": y, "name": h["name"], "injury_crashes": h["injury_crashes"],
                                        "flags": flags})
    q = result.get("query") or {}
    ends = [(q.get("origin"), "Start"), (q.get("destination"), "End")]
    ends = [(p, role) for p, role in ends if p]
    if ends:
        x, y = mercator([p["lon"] for p, _ in ends], [p["lat"] for p, _ in ends])
        out["endpoints"] = pd.DataFrame({"x": x, "y": y, "label": [p["label"] for p, _ in ends],
                                         "role": [r for _, r in ends]})
    return out


def bounds(layers: dict, pad: float = 0.12):
    xs = [v for line in layers["routes"]["xs"] for v in line]
    ys = [v for line in layers["routes"]["ys"] for v in line]
    if not xs:
        return None
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    dx, dy = max(x1 - x0, 400) * pad, max(y1 - y0, 400) * pad
    return x0 - dx, x1 + dx, y0 - dy, y1 + dy


def fit_aspect(x0, x1, y0, y1, width_px: float, height_px: float):
    """Expand a Web Mercator box so that metres per pixel are equal on both axes (no distortion)."""
    cx, cy, dx, dy = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    target = width_px / max(height_px, 1)
    if dx / dy < target:
        dx = dy * target
    else:
        dy = dx / target
    return cx - dx / 2, cx + dx / 2, cy - dy / 2, cy + dy / 2


# --------------------------------------------------------------------------- #
# Result cache (memory + disk) and progressive live scoring
# --------------------------------------------------------------------------- #
class ResultCache:
    """score_route results keyed by (policy, matching context, mode, rounded endpoints)."""

    def __init__(self, directory: Path | None = None):
        self.dir = Path(directory) if directory else config.RAW_DIR / "app_cache"
        self.mem: dict[str, dict] = {}

    @staticmethod
    def key(o: tuple[float, float], d: tuple[float, float], mode: str, context: str = "") -> str:
        raw = f"{route_types.POLICY_VERSION}|{context}|{mode}|{o[0]:.5f},{o[1]:.5f}|{d[0]:.5f},{d[1]:.5f}"
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def get(self, key: str) -> dict | None:
        if key in self.mem:
            return self.mem[key]
        p = self.dir / f"{key}.json.gz"
        if p.exists():
            try:
                self.mem[key] = json.loads(gzip.decompress(p.read_bytes()))
                return self.mem[key]
            except (OSError, ValueError):
                return None
        return None

    def put(self, key: str, result: dict) -> None:
        if result.get("status") != "ok":
            return
        self.mem[key] = result
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / f"{key}.json.gz").write_bytes(gzip.compress(json.dumps(result).encode()))
        except OSError:
            pass


def live_query(origin, destination, mode: str, layers, cache: ResultCache, *, on_partial=None,
               geocode_fn=None, routes_fn=None) -> dict:
    """score_route in steps: returns the full result; calls ``on_partial(result)`` with only the main
    route as soon as it is scored (not called for cache hits or errors). Same output as score_route."""
    from . import score
    o, d, err = score.resolve_places(origin, destination, mode, True, layers, geocode_fn)
    if err:
        return err
    key = cache.key((o.lon, o.lat), (d.lon, d.lat), mode, layers.data_version.get("matching_context", ""))
    hit = cache.get(key)
    if hit is not None:
        return hit
    routes, err = score.fetch_routes(o, d, mode, True, layers, routes_fn)
    if err:
        return err
    try:
        first = score.score_ors_route(routes[0], mode, layers)
        if on_partial is not None and len(routes) > 1:
            on_partial(score.assemble(o, d, mode, True, [first], layers))
        rest = [score.score_ors_route(r, mode, layers) for r in routes[1:]]
    except Exception as exc:  # noqa: BLE001
        return score._error("internal_error", "The route could not be scored.", mode, True,
                            detail=f"{type(exc).__name__}: {exc}", origin=o, destination=d,
                            data_version=layers.data_version)
    result = score.assemble(o, d, mode, True, [first] + rest, layers)
    cache.put(key, result)
    return result


def preset_sections(entry: dict, route_index: int, layers=None) -> list[dict]:
    """Sections for a preset route (presets were published before ``sections`` existed)."""
    from . import score
    rec = next(r for r in entry["ors_routes"] if r["route_index"] == route_index)
    return score.route_sections(rec["geometry"], entry["mode"], rec["waytypes"], layers)
