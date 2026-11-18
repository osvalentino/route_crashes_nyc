"""Phase 5 validation helpers for notebooks/05_score_route.ipynb.

Each sanity case runs through ``score.score_route`` (GeoSearch + ORS + score_line). If ORS is
not usable in the current environment (missing/rejected key, service unavailable), the case
falls back to a hand-built geometry along the same road, made from the published segments,
and scores it with ``score.score_line``. Every result records which path was used, so a
fallback is never mistaken for a live ORS route.
"""

from __future__ import annotations

import time
import json
from dataclasses import dataclass, field

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import linemerge, substring

from . import config, score

ORS_FALLBACK_CODES = {"missing_api_key", "ors_unavailable", "ors_quota_exhausted"}
_TO_LL = Transformer.from_crs(config.CRS_ANALYSIS, config.CRS_LATLON, always_xy=True)
_TO_UTM = Transformer.from_crs(config.CRS_LATLON, config.CRS_ANALYSIS, always_xy=True)


@dataclass
class Case:
    key: str
    title: str
    mode: str
    origin: object
    destination: object
    expect: str
    fallback: dict | None = None      # how to hand-build a geometry if ORS is unavailable
    geometry_only: bool = False       # always use the hand-built geometry (live route impossible)


CASES = [
    Case("queens_blvd", "Walk along Queens Blvd (Sunnyside, 39th-48th St)", "walk",
         "39-02 Queens Boulevard", "47-02 Queens Boulevard",
         "more walk crashes per km than the parallel residential street",
         {"name": "Queens Boulevard", "near": (-73.9218, 40.7432), "length_m": 750}),
    Case("47th_ave", "Walk along 47th Ave (parallel residential, 39th-48th St)", "walk",
         "39-01 47th Avenue", "47-02 47th Avenue",
         "fewer walk crashes per km than Queens Blvd",
         {"name": "47th Avenue", "near": (-73.9222, 40.7415), "length_m": 750}),
    Case("hudson_greenway", "Bike on the Hudson River Greenway (Chambers St to W 14th St)", "bike",
         (-74.01500, 40.71800), (-74.01050, 40.74100),
         "low coverage (off-street) -> low_data",
         {"coords": [(-74.01560, 40.71740), (-74.01440, 40.72300), (-74.01330, 40.72800),
                     (-74.01250, 40.73300), (-74.01160, 40.73800), (-74.01060, 40.74150)]}),
    Case("bqe", "Drive on the BQE (Williamsburg to Astoria)", "drive",
         (-73.94400, 40.71400), (-73.90700, 40.76500),
         "limited-access rate used, both directions (carriageways = 2)",
         {"corridor": "BROOKLYN QUEENS EXPY", "near": (-73.9440, 40.7180), "length_m": 3000}),
    Case("brooklyn_bridge", "Walk across the Brooklyn Bridge", "walk",
         "City Hall Park, Manhattan", (-73.99000, 40.69940),
         "bridge walk counts used (not expressway)",
         {"corridor": "BROOKLYN BRIDGE", "near": (-73.9969, 40.7061), "length_m": 1800}),
    Case("lincoln_tunnel", "Drive through the Lincoln Tunnel approach", "drive",
         (-73.99700, 40.76000), (-74.00150, 40.76200),
         "Port Authority note; tunnel not covered. A live route through the tunnel ends in NJ, "
         "which score_route rejects as outside NYC, so this case is checked on the tunnel's NYC section.",
         {"corridor": "LINCOLN TUNNEL", "near": (-74.0010, 40.7590), "length_m": 1500}, geometry_only=True),
    Case("si_to_manhattan", "Walk from Staten Island to Manhattan", "walk",
         "Saint George Ferry Terminal, Staten Island", "Battery Park",
         "unroutable error (no walking route across the harbor)", None),
]


@dataclass
class CaseResult:
    case: Case
    path: str                    # "score_route (ORS)" | "fallback: hand-built geometry" | "not verified"
    result: dict | None = None   # ScoreResult dict (score_route) or None
    route: dict | None = None    # the RouteScore dict that was scored
    error: dict | None = None
    seconds: float | None = None
    notes: list[str] = field(default_factory=list)


def street_line(segments: gpd.GeoDataFrame, near_lonlat, length_m: float, name: str | None = None,
                corridor: str | None = None) -> dict:
    """GeoJSON LineString (EPSG:4326) of ``length_m`` along a named street or LA corridor.

    Built from the published segments: merge the named segments near ``near_lonlat``, take
    the longest continuous piece (one carriageway on divided roads) and cut ``length_m``
    centred on the point nearest ``near_lonlat``.
    """
    x, y = _TO_UTM.transform(*near_lonlat)
    p = shapely.Point(x, y)
    sel = segments
    if name is not None:
        sel = sel[sel["name"].fillna("").eq(name) & ~sel["is_limited_access"].astype(bool)]
    if corridor is not None:
        sel = sel[sel["la_corridor"].fillna("").eq(corridor)]
    sel = sel[sel.distance(p) < max(2000.0, length_m)]
    if sel.empty:
        raise ValueError(f"no segments for {name or corridor} near {near_lonlat}")
    merged = linemerge(shapely.unary_union(list(sel.geometry)))
    parts = [merged] if merged.geom_type == "LineString" else list(merged.geoms)
    line = max(parts, key=lambda g: (g.length >= 0.8 * length_m, -g.distance(p), g.length))
    d = line.project(p)
    a = max(0.0, min(d - length_m / 2, line.length - length_m))
    sub = substring(line, a, min(line.length, a + length_m))
    lon, lat = _TO_LL.transform(*np.asarray(sub.coords).T)
    return {"type": "LineString", "coordinates": [[float(u), float(v)] for u, v in zip(lon, lat)]}


def _fallback_geometry(case: Case, segments: gpd.GeoDataFrame) -> dict:
    fb = case.fallback
    if "coords" in fb:
        return {"type": "LineString", "coordinates": [list(c) for c in fb["coords"]]}
    return street_line(segments, fb["near"], fb["length_m"], name=fb.get("name"), corridor=fb.get("corridor"))


def run_cases(cases=CASES, layers: score.Layers | None = None, segments: gpd.GeoDataFrame | None = None,
              use_ors: bool = True) -> list[CaseResult]:
    """Run every sanity case; fall back to hand-built geometry when ORS is unusable."""
    L = layers or score.get_layers()
    segs = segments if segments is not None else gpd.read_parquet(score.LAYERS_DIR / "segments.parquet")
    out = []
    for case in cases:
        res = None
        if use_ors and not case.geometry_only:
            t = time.perf_counter()
            res = score.score_route(case.origin, case.destination, case.mode, alternatives=True, layers=L)
            dt = time.perf_counter() - t
            if res["status"] == "ok":
                out.append(CaseResult(case, "score_route (ORS)", res, res["routes"][0], seconds=dt))
                continue
            if res["error"]["code"] not in ORS_FALLBACK_CODES:
                out.append(CaseResult(case, "score_route (ORS)", res, None, error=res["error"], seconds=dt))
                continue
        if case.fallback is None:
            out.append(CaseResult(case, "not verified", res, None, error=(res or {}).get("error"),
                                  notes=["Needs a live ORS route; ORS was not usable in this environment."]))
            continue
        geom = _fallback_geometry(case, segs)
        t = time.perf_counter()
        rs = score.score_line(geom, case.mode, L)
        score._fill_percentiles(rs, case.mode)
        dt = time.perf_counter() - t
        path = ("hand-built geometry (a live route through the tunnel ends in NJ)" if case.geometry_only
                else "fallback: hand-built geometry")
        out.append(CaseResult(case, path, res, score.to_dict(rs), seconds=dt, error=(res or {}).get("error")))
    return out


def results_table(results: list[CaseResult]) -> pd.DataFrame:
    rows = []
    for r in results:
        rt = r.route or {}
        cov = rt.get("coverage", {})
        met = rt.get("metrics", {})
        corr = rt.get("matched", {}).get("corridors", [])
        rows.append({
            "case": r.case.title, "mode": r.case.mode, "path": r.path,
            "km": cov.get("route_km"), "coverage": cov.get("coverage_share"),
            "crashes_per_km": met.get("crashes_per_km"), "injury_fatal_per_km": met.get("injury_fatal_per_km"),
            "crashes": (rt.get("crashes") or {}).get("total"),
            "segments": len(rt.get("matched", {}).get("segment_ids", [])) if rt else None,
            "intersections": len(rt.get("matched", {}).get("intersection_ids", [])) if rt else None,
            "corridors": "; ".join(f"{c['corridor']} ({c['status']}, x{c['carriageways']})" for c in corr) or "",
            "hotspots": ", ".join(h["hotspot_id"] for h in rt.get("hotspots", [])) if rt else "",
            "low_data": rt.get("low_data") if rt else None,
            "percentile": rt.get("percentile") if rt else None,
            "pct_injury_fatal": rt.get("percentile_injury_fatal") if rt else None,
            "pct_bin": rt.get("percentile_bin") if rt else None,
            "error": (r.error or {}).get("code") if (r.error and r.path == "score_route (ORS)") else "",
            "ms": round(1000 * r.seconds, 1) if r.seconds is not None else None,
            "expect": r.case.expect,
        })
    return pd.DataFrame(rows)


def time_score_line(results: list[CaseResult], layers: score.Layers | None = None, repeats: int = 5) -> pd.DataFrame:
    """Median scoring time using the same cached route/type metadata; no API calls."""
    L = layers or score.get_layers()
    rows = []
    for r in results:
        if not r.route or not r.result or r.path != "score_route (ORS)":
            continue
        # Never time a geometry-only call as if it were the typed live score.
        from . import routing
        q = r.result["query"]
        key = routing.cache_key(routing.PROFILES[r.case.mode],
             (q["origin"]["lon"], q["origin"]["lat"]),
             (q["destination"]["lon"], q["destination"]["lat"]), q["alternatives"])
        path = routing.cache_path(key)
        if not path.exists():
            continue
        cached = routing._parse(json.loads(path.read_text()), routing.PROFILES[r.case.mode], True)[r.route["route_index"]]
        times = []
        for _ in range(repeats):
            t = time.perf_counter()
            score.score_line(cached.geometry, r.case.mode, L, waytypes=cached.waytypes)
            times.append(time.perf_counter() - t)
        rows.append({"case": r.case.title, "km": r.route["coverage"]["route_km"],
                     "median_ms": round(1000 * float(np.median(times)), 1)})
    return pd.DataFrame(rows)


def plot_case(ax, r: CaseResult, layers: score.Layers, pad_m: float = 250) -> None:
    """Map one sanity case (see plot_route)."""
    plot_route(ax, r.route, f"{r.case.title}\ncoverage {r.route['coverage']['coverage_share']:.0%} · {r.path}",
               layers, pad_m)


def plot_route(ax, rt: dict, title: str, layers: score.Layers, pad_m: float = 250) -> None:
    """Route (ink), matched segments (blue), intersections (orange), hotspots (aqua), corridor pieces (yellow)."""
    from .viz import INK, INK2, S1, S2, S3, S4, SURFACE, map_axes

    line_ll = score._as_lonlat_line(rt["geometry"])
    line = shapely.transform(line_ll, lambda xy: np.column_stack(_TO_UTM.transform(xy[:, 0], xy[:, 1])))
    minx, miny, maxx, maxy = line.buffer(pad_m).bounds
    box = shapely.box(minx, miny, maxx, maxy)
    context = pd.concat([layers.surface.geometry[layers.surface.intersects(box)],
                         layers.la.geometry[layers.la.intersects(box)]])
    gpd.GeoSeries(context, crs=config.CRS_ANALYSIS).plot(ax=ax, color="#dedcd6", lw=0.8)
    la_here = layers.la[layers.la.intersects(box)]
    if len(la_here):
        la_here.plot(ax=ax, color="#c9c8c2", lw=1.6)
    ids = set(rt["matched"]["segment_ids"])
    ms = layers.surface[layers.surface["segment_id"].isin(ids)]
    if len(ms):
        ms.plot(ax=ax, color=S1, lw=2.4)
    hs = layers.hotspots[layers.hotspots["hotspot_id"].isin({h["hotspot_id"] for h in rt["hotspots"]})]
    if len(hs):
        hs.plot(ax=ax, color=S3, alpha=0.35, edgecolor=S3)
    gpd.GeoSeries([line], crs=config.CRS_ANALYSIS).plot(ax=ax, color=INK, lw=1.2, ls="--")
    mn = layers.nodes[layers.nodes["node_id"].isin(set(rt["matched"]["intersection_ids"]))]
    if len(mn):
        mn.plot(ax=ax, color=S2, markersize=18, edgecolor=SURFACE, lw=0.6, zorder=4)
    corr = [c for c in rt["matched"]["corridors"]]
    if corr:
        la_used = layers.la[layers.la["corridor"].isin({c["corridor"] for c in corr}) & layers.la.intersects(line.buffer(25))]
        if len(la_used):
            la_used.plot(ax=ax, color=S4, lw=3, zorder=3)
    ax.set_xlim(minx, maxx); ax.set_ylim(miny, maxy)
    map_axes(ax)
    ax.set_title(title, loc="left", fontsize=9, color=INK)


# --------------------------------------------------------------------------- #
# Popular places and map clicks (Phase 4, Step 4)
# --------------------------------------------------------------------------- #
# (name, expected lon, expected lat, tolerance km): buildings ~0.4 km, campuses/parks/airports wider.
POPULAR_PLACES = [
    ("Barclays Center", -73.9752, 40.6826, 0.4), ("Penn Station", -73.9935, 40.7506, 0.4),
    ("Grand Central Terminal", -73.9772, 40.7527, 0.4), ("Yankee Stadium", -73.9262, 40.8296, 0.5),
    ("Columbia University", -73.9626, 40.8075, 0.6), ("JFK Airport", -73.7781, 40.6413, 3.0),
    ("Central Park", -73.9654, 40.7829, 2.5), ("Brooklyn Museum", -73.9636, 40.6712, 0.4),
    ("Flushing Meadows Corona Park", -73.8448, 40.7400, 2.0), ("St. George Ferry Terminal", -74.0730, 40.6437, 0.4),
]


def popular_places_table(places=POPULAR_PLACES) -> pd.DataFrame:
    """GeoSearch search + autocomplete for popular places, judged against expected locations."""
    from . import geocode

    rows = []
    for name, lon, lat, tol in places:
        try:
            g = geocode.geocode(name)
            x0, y0 = _TO_UTM.transform(lon, lat)
            x1, y1 = _TO_UTM.transform(g.lon, g.lat)
            km = float(np.hypot(x1 - x0, y1 - y0)) / 1000
            label, glon, glat = g.label, g.lon, g.lat
        except geocode.GeocodeError as exc:
            km, label, glon, glat = None, f"error: {exc.code}", None, None
        sugg = [s.label for s in geocode.autocomplete(name)][:3]
        rows.append({"place": name, "search_label": label, "lon": glon, "lat": glat,
                     "km_from_expected": None if km is None else round(km, 2),
                     "correct": km is not None and km <= tol, "autocomplete_top3": " | ".join(sugg)})
    return pd.DataFrame(rows)
