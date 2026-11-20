"""Phase 6: data shaping for the Panel app (no UI code here, so it can be unit-tested).

Everything the app shows comes from ``score.score_route`` (or its public steps) and the published
preset file. Wording rules: recorded crashes only; never "risk", "safe" or "dangerous"; sections
without crash data are "not covered by the crash data", never zero.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, route_types

PRESET_RESERVE = 20                      # below this many ORS requests left today -> presets only
SITE_URL = "https://osvalentino.github.io/route_crashes_nyc/"
METHODS_URL = SITE_URL + "methods.html"
SPACE_URL = "https://huggingface.co/spaces/YOUR-HF-USERNAME/how-crash-prone-is-my-commute"  # placeholder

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
# Summary card, charts and tables
# --------------------------------------------------------------------------- #
def percentile_text(route: dict, mode: str) -> str:
    p = route.get("percentile")
    if p is not None:
        n, b = route.get("percentile_reference_n"), route.get("percentile_bin")
        txt = (f"More recorded {MODE_NOUN[mode]} crashes per covered km than {p:.0f}% of {n} reference "
               f"{MODE_NOUN[mode]} routes of similar length ({b}) across all of NYC.")
        if route.get("percentile_provisional"):
            txt += " Provisional: more reference routes are still being added."
        return txt
    reasons = route.get("low_data_reasons") or []
    if reasons:
        return "No comparison with other routes: " + " ".join(reasons)
    return "No comparison with other routes: no reference routes of this length are available."


def summary_card(route: dict, mode: str) -> dict:
    """Values for one route's summary card."""
    cov, cr, pe, met = route["coverage"], route["crashes"], route["people"], route["metrics"]
    pdo = max(0.0, cr["total"] - cr["injury"] - cr["fatal"])
    not_cov = [{"reason": NOT_COVERED_LABELS.get(k, k), "km": v}
               for k, v in cov["not_covered_km"].items() if v and v >= 0.005]
    people = [{"who": who, "injured": pe[f"{key}_injured"], "killed": pe[f"{key}_killed"]} for who, key in PEOPLE_ROWS]
    return {
        "route_index": route["route_index"],
        "length_km": route["distance_km"],
        "duration_min": route.get("duration_min"),
        "primary_label": PRIMARY_LABEL[mode],
        "crashes_per_km": met["crashes_per_km"],
        "injury_fatal_per_km": met["injury_fatal_per_km"],
        "crashes": {"total": cr["total"], "fatal": cr["fatal"], "injury": cr["injury"], "no_injury": round(pdo, 2)},
        "people": people,
        "coverage_share": cov["coverage_share"],
        "covered_km": cov["covered_km"],
        "not_covered": not_cov,
        "percentile": route.get("percentile"),
        "percentile_provisional": route.get("percentile_provisional"),
        "percentile_text": percentile_text(route, mode),
        "low_data": route["low_data"],
        "hotspots": len(route["hotspots"]),
        "data_notes": list(route["data_notes"]),
    }


def summary_html(card: dict, mode: str) -> str:
    """The summary card as accessible HTML (no colour-only information)."""
    c = card["crashes"]
    nc = "".join(f"<li>{x['reason']}: {x['km']:.2f} km</li>" for x in card["not_covered"]) or "<li>None</li>"
    ppl = "".join(f"<tr><th scope='row'>{p['who']}</th><td>{p['injured']:g}</td><td>{p['killed']:g}</td></tr>"
                  for p in card["people"])
    dur = f" · about {card['duration_min']:.0f} min" if card["duration_min"] else ""
    return f"""
<div class="cc-card">
  <p class="cc-kicker">Route {card['route_index'] + 1}: {card['length_km']:.2f} km{dur} · {MODE_NOUN[mode]}</p>
  <p class="cc-big"><strong>{fmt(card['crashes_per_km'])}</strong> recorded crashes per covered km</p>
  <p class="cc-small">Counting {card['primary_label']}, 2021–2025.</p>
  <table class="cc-table"><caption>Recorded crashes on the covered part</caption>
    <tr><th scope="row">Total</th><td>{c['total']:g}</td></tr>
    <tr><th scope="row">Someone killed</th><td>{c['fatal']:g}</td></tr>
    <tr><th scope="row">Someone injured</th><td>{c['injury']:g}</td></tr>
    <tr><th scope="row">No injury reported</th><td>{c['no_injury']:g}</td></tr></table>
  <table class="cc-table"><caption>People hurt in all recorded crashes on the covered part</caption>
    <tr><th></th><th scope="col">Injured</th><th scope="col">Killed</th></tr>{ppl}</table>
  <p><strong>Covered by the crash data:</strong> {card['coverage_share']:.0%} ({card['covered_km']:.2f} km).</p>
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


def alternatives_table(routes: list[dict], mode: str) -> pd.DataFrame:
    rows = []
    for r in routes:
        rows.append({"Route": f"{r['route_index'] + 1}" + (" (recommended)" if r["route_index"] == 0 else ""),
                     "km": round(r["distance_km"], 2),
                     "minutes": None if r.get("duration_min") is None else round(r["duration_min"]),
                     "Crashes per covered km": r["metrics"]["crashes_per_km"],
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


def map_layers(result: dict, selected: int = 0) -> dict:
    """Layers for the map: route lines, not-covered sections, crash points, hotspots, endpoints."""
    routes = result.get("routes") or []
    out = {"routes": {"xs": [], "ys": [], "index": [], "label": []},
           "not_covered": {"xs": [], "ys": [], "reason": [], "km": []},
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
        flags = ["; ".join(f for f, on in (("shape changes with clustering settings", a), ("spread out (>1 km)", b))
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
