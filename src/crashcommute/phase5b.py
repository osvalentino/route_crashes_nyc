"""Phase 5 part 2 checks: walking fallback before/after, check routes, bike cycleway diagnostic.

Read-only helpers for ``notebooks/08_phase5_part2.ipynb``. Scoring always goes through
``score.score_line``; nothing here computes a route score itself.
"""
from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, mapping

from . import config, reference, route_types, routing, score, sidewalk_fallback

AUDIT = config.REPORTS_DIR / "audit" / "phase5b"
V2_ROUTES = AUDIT / "reference_routes_v2.parquet"   # cohort scored with policy v2 (after the Nov 20 top-up)

GREENWAY = ((-74.015, 40.718), (-74.0105, 40.741))          # same OD as Youni's Greenway control
ESPLANADE = ((-74.0160, 40.7190), (-74.0140, 40.7285))       # Hudson River Park riverside, Pier 25 -> Pier 40
WEST_ST_SIDEWALK = ((-74.0145, 40.7207), (-74.0116, 40.7290))  # first attempt: ORS walked the West St side
QUEENS_BLVD_CENTER = (-73.840, 40.719)                        # Forest Hills, straight 400 m stretch


def old_rule_eligible(ref: pd.DataFrame) -> pd.Series:
    """The pre-Nov 20 reference rule: coverage >= 0.5 and not low_data (which includes >= 5 crashes)."""
    return reference.reference_eligible(ref) & ~ref["low_data"].astype(bool)


def eligibility_by_bin(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Eligible reference routes per mode x bin for several (label -> routes with an 'eligible' column)."""
    out = None
    for label, ref in tables.items():
        t = reference.status_table(ref)[["mode", "bin", "routes", "eligible"]].rename(columns={"eligible": label})
        out = t if out is None else out.merge(t.drop(columns="routes"), on=["mode", "bin"], how="outer")
    return out


def walking_coverage(v2: pd.DataFrame, v3: pd.DataFrame) -> pd.DataFrame:
    """Per-route walking coverage under v2 and v3 (same cohort and geometry)."""
    a = v2[v2["mode"].eq("walk")][["route_id", "length_km", "coverage_share", "crashes_total", "eligible"]]
    b = v3[v3["mode"].eq("walk")][["route_id", "coverage_share", "crashes_total", "eligible",
                                   "not_covered_unverified_path_type_km"]]
    return a.merge(b, on="route_id", suffixes=("_v2", "_v3"), validate="one_to_one")


def walking_summary(cmp: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for tag in ("v2", "v3"):
        rows.append({"policy": route_types.POLICY_VERSION.replace("v3", tag), "routes": len(cmp),
                     "mean_coverage": round(cmp[f"coverage_share_{tag}"].mean(), 3),
                     "median_coverage": round(cmp[f"coverage_share_{tag}"].median(), 3),
                     "coverage_ge_50pct": int(cmp[f"coverage_share_{tag}"].ge(0.5).sum()),
                     "eligible": int(cmp[f"eligible_{tag}"].sum())})
    return pd.DataFrame(rows)


def queens_blvd_sides(center=QUEENS_BLVD_CENTER, half_length=200.0, outside=6.0, layers=None):
    """Hand-built sidewalk lines on both sides of Queens Blvd (EPSG:4326 GeoJSON), type 7 throughout.

    The street axis is fitted to the published Queens Blvd segments within 250 m of ``center``;
    each sidewalk runs ``outside`` metres beyond the outermost carriageway on its side.
    """
    L = layers or score.get_layers()
    s = L.surface
    qb = s[s["name_norm"].fillna("").str.contains("QUEENS BLVD")]
    to_utm, to_ll = score._transformers()
    cx, cy = to_utm.transform(*center)
    sub = qb[qb.distance(shapely.Point(cx, cy)) < 250]
    xy = np.vstack([np.asarray(g.coords) for g in sub.geometry])
    c = xy.mean(0)
    d = np.linalg.svd(xy - c)[2][0]
    n = np.array([-d[1], d[0]])
    near = np.abs((xy - c) @ d) <= half_length
    off = (xy[near] - c) @ n
    out = {}
    for side, o in (("north/west side", off.max() + outside), ("south/east side", off.min() - outside)):
        pts = [c + d * t + n * o for t in (-half_length, half_length)]  # one edge: tests the sidewalk rule only
        lon, lat = to_ll.transform(*np.array(pts).T)
        out[side] = {"type": "LineString", "coordinates": [[float(x), float(y)] for x, y in zip(lon, lat)]}
    return out


def score_check_routes(layers=None, get_routes=None) -> dict:
    """Greenway (bike), Hudson River Park esplanade (walk) and Queens Blvd both sides (walk)."""
    L = layers or score.get_layers()
    get_routes = get_routes or routing.get_routes
    out = {}
    g = get_routes(*GREENWAY, "bike", alternatives=False)[0]
    out["Greenway bike (ORS waytypes)"] = score.score_line(g.geometry, "bike", L, waytypes=g.waytypes)
    out["Greenway bike (road-only control)"] = score.score_line(
        g.geometry, "bike", L, waytypes=[[0, len(g.geometry["coordinates"]) - 1, 3]])
    e = get_routes(*ESPLANADE, "walk", alternatives=False)[0]
    out["Esplanade walk (ORS waytypes)"] = score.score_line(e.geometry, "walk", L, waytypes=e.waytypes)
    w = get_routes(*WEST_ST_SIDEWALK, "walk", alternatives=False)[0]
    out["Pier 25 to West St & Clarkson walk (ORS waytypes)"] = score.score_line(w.geometry, "walk", L, waytypes=w.waytypes)
    out["_geometries"] = {"greenway": g.geometry, "esplanade": e.geometry, "west_st": w.geometry,
                          "greenway_waytypes": g.waytypes, "esplanade_waytypes": e.waytypes}
    for side, geom in queens_blvd_sides(layers=L).items():
        out[f"Queens Blvd walk, {side} (hand-built sidewalk)"] = score.score_line(
            geom, "walk", L, waytypes=[[0, len(geom["coordinates"]) - 1, 7]])
        out["_geometries"][side] = geom
    return out


def check_table(results: dict) -> pd.DataFrame:
    rows = []
    for name, r in results.items():
        if name.startswith("_"):
            continue
        rows.append({"route": name, "km": r.distance_km, "coverage": r.coverage.coverage_share,
                     "unverified_km": r.coverage.not_covered_km["unverified_path_type"],
                     "independent_path_km": r.coverage.not_covered_km["independent_path"],
                     "crashes": r.crashes.total, "crashes_per_km": r.metrics.crashes_per_km,
                     "segments": len(r.matched.segment_ids), "intersections": len(r.matched.intersection_ids),
                     "hotspots": ",".join(h.hotspot_id for h in r.hotspots), "low_data": r.low_data,
                     "sidewalk_fallback": sidewalk_fallback.SIDEWALK_NOTE in r.data_notes})
    return pd.DataFrame(rows)


def cycleway_diagnostic(ref: pd.DataFrame, layers=None) -> pd.DataFrame:
    """Diagnostic only: km of bike reference routes on ORS waytype 6 (cycleway), and how much of it
    runs within 15 m of, and within 20 degrees of, a non-limited-access street (protected lanes)."""
    L = layers or score.get_layers()
    ok, _ = sidewalk_fallback.prepare(L.surface)
    surf = L.surface[ok]
    to_utm, _ = score._transformers()
    rows = []
    bike = ref[ref["mode"].eq("bike")]
    geoms = bike.geometry.to_crs(config.CRS_ANALYSIS) if hasattr(bike, "geometry") else None
    for (_, r), g in zip(bike.iterrows(), geoms):
        coords = np.asarray(g.coords)[:, :2]
        codes = route_types.edge_types(len(coords), json.loads(r["waytypes_json"] or "null"), unassigned=-1)
        cyc = np.flatnonzero(codes == 6)
        total = parallel = 0.0
        if len(cyc):
            a, b = coords[cyc], coords[cyc + 1]
            pieces = [score._pieces(LineString([p, q])) for p, q in zip(a, b)]
            pa = np.concatenate([p[0] for p in pieces])
            pb = np.concatenate([p[1] for p in pieces])
            plen = np.concatenate([p[2] for p in pieces])
            total = plen.sum() / 1000
            lines = shapely.linestrings(np.stack([pa, pb], axis=1))
            pi, si = surf.sindex.query(lines, predicate="dwithin", distance=sidewalk_fallback.SIDEWALK_M)
            if len(pi):
                mids = shapely.points((pa[pi] + pb[pi]) / 2)
                ang = sidewalk_fallback._angles(sidewalk_fallback._unit(pb[pi] - pa[pi]),
                                                sidewalk_fallback._street_dirs(surf.geometry.values[si], mids))
                par = np.unique(pi[ang <= sidewalk_fallback.SIDEWALK_ANGLE])
                parallel = plen[par].sum() / 1000
        rows.append({"route_id": r["route_id"], "length_km": r["length_km"], "cycleway_km": round(total, 3),
                     "cycleway_beside_street_km": round(parallel, 3), "eligible": bool(r["eligible"])})
    return pd.DataFrame(rows)


def geometry_ll(ref_row) -> dict:
    g = gpd.GeoSeries([ref_row.geometry], crs=config.CRS_ANALYSIS).to_crs(config.CRS_LATLON).iloc[0]
    return mapping(g)


def chain_from_segment(L, pos: int) -> tuple[list[int], float]:
    """Positional indexes of the carriageways a sidewalk beside surface segment ``pos`` would chain to,
    and the centreline-to-centreline width across them (m). Same rule as the sidewalk fallback."""
    ok, names = sidewalk_fallback.prepare(L.surface)
    g = L.surface.geometry.values[pos]
    mid = np.asarray(g.interpolate(0.5, normalized=True).coords[0])
    p0 = np.asarray(g.interpolate(max(g.length / 2 - 3, 0)).coords[0])
    p1 = np.asarray(g.interpolate(min(g.length / 2 + 3, g.length)).coords[0])
    d = sidewalk_fallback._unit((p1 - p0)[None, :])[0]
    shared = names[pos]
    taken, lo, hi = {pos}, 0.0, 0.0
    radius = sidewalk_fallback.CROSS_SECTION_M
    while True:
        street = sidewalk_fallback._cross_section(L.surface, ok, names, shared, mid, d, radius)
        lo, hi = sidewalk_fallback._chain(street, taken, lo, hi)
        if hi + sidewalk_fallback.STREET_M <= radius and -lo + sidewalk_fallback.STREET_M <= radius:
            return sorted(taken), hi - lo
        radius *= 2


def widest_chains(L=None, top: int = 20, sample: int | None = None) -> pd.DataFrame:
    """The ``top`` widest chained streets city-wide (one row per street name and borough, at its widest point)."""
    L = L or score.get_layers()
    ok, names = sidewalk_fallback.prepare(L.surface)
    cand = [i for i in range(len(L.surface)) if ok[i] and names[i]]
    if sample:
        cand = cand[:sample]
    rows = []
    for i in cand:
        taken, width = chain_from_segment(L, i)
        if len(taken) > 1:
            rows.append({"pos": i, "width_m": round(width, 1), "carriageways": len(taken),
                         "segment_ids": [int(L.surface["segment_id"].iloc[t]) for t in taken]})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["name"] = [str(L.surface["name"].iloc[i]) for i in df["pos"]]
    mids = gpd.GeoSeries(L.surface.geometry.iloc[df["pos"].to_numpy()].interpolate(0.5, normalized=True).values,
                         crs=config.CRS_ANALYSIS)
    boroughs = gpd.read_file(config.RAW_DIR / "borough_boundaries.geojson").to_crs(config.CRS_ANALYSIS)
    bcol = next(c for c in ("boroname", "BoroName", "boro_name") if c in boroughs)
    j = gpd.sjoin_nearest(gpd.GeoDataFrame(geometry=mids.values, crs=config.CRS_ANALYSIS), boroughs[[bcol, "geometry"]],
                          how="left")
    df["borough"] = j.groupby(level=0)[bcol].first().reindex(range(len(df))).to_numpy()
    best = df.sort_values("width_m", ascending=False).drop_duplicates(["name", "borough"])
    return best.head(top).reset_index(drop=True)[["name", "borough", "width_m", "carriageways", "segment_ids", "pos"]]


def as_v3_bike(waytypes):
    """v3 treated cycleways (6) like every other independent path type; relabelling 6 -> 4 reproduces it."""
    if waytypes is None:
        return None
    return [[s, e, 4 if c == 6 else c] for s, e, c in waytypes]


def bike_v3_v4(ref: pd.DataFrame, layers=None) -> pd.DataFrame:
    """Per bike reference route: coverage, crashes per covered km and eligibility under v3 and v4."""
    L = layers or score.get_layers()
    rows = []
    for r in ref[ref["mode"].eq("bike")].itertuples():
        g, wt = geometry_ll(r), json.loads(r.waytypes_json or "null")
        out = {"route_id": r.route_id, "length_km": r.length_km}
        for tag, w in (("v3", as_v3_bike(wt)), ("v4", wt)):
            s = score.score_line(g, "bike", L, waytypes=w)
            out[f"coverage_{tag}"] = s.coverage.coverage_share
            out[f"crashes_per_km_{tag}"] = s.metrics.crashes_per_km
            out[f"eligible_{tag}"] = bool(s.coverage.coverage_share >= score.LOW_DATA_COVERAGE
                                          and reference.type_metadata_complete(g, wt)
                                          and reference.bin_of("bike", float(r.length_km)) is not None)
        rows.append(out)
    return pd.DataFrame(rows)


def plot_crash_points(ax, rt: dict, title: str, layers=None, pad_m: float = 200) -> None:
    """Route map (as sanity.plot_route) with its crash points coloured by severity."""
    from . import sanity
    from .viz import INK2, S2, S3
    L = layers or score.get_layers()
    sanity.plot_route(ax, rt, title, L, pad_m=pad_m)
    pts = rt.get("crash_points") or []
    if not pts:
        return
    to_utm, _ = score._transformers()
    x, y = to_utm.transform([p["lon"] for p in pts], [p["lat"] for p in pts])
    sev = np.array([p["severity"] for p in pts])
    for s, col, size in (("pdo", INK2, 4), ("injury", S2, 9), ("fatal", "#b40000", 30)):
        m = sev == s
        if m.any():
            ax.scatter(np.asarray(x)[m], np.asarray(y)[m], s=size, color=col, alpha=0.7, zorder=5, label=s, lw=0)
    ax.legend(loc="lower right", fontsize=7, frameon=False)
