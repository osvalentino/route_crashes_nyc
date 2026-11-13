"""Phase 2a end to end: network -> limited-access set-aside -> snapping -> layers -> report.

Run with ``python -m crashcommute.phase2a``. Reuses the cached OSM graph; never
re-downloads unless ``--force-download`` is given. Does not modify
``data/processed/crashes_2021_2025.parquet``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd

from . import aggregate, collect, config, modes, network, snap

log = logging.getLogger(__name__)

REPORT_PATH = config.REPORTS_DIR / "snapping_report.md"
SNAPPED_COLS = snap.KEEP_COLS + [
    "element_type", "element_id", "outcome", "distance_m", "name_match", "fallback_from_intersection",
    "nearest_node_m", "snap_x", "snap_y",
]


# --------------------------------------------------------------------------- #
# Choosing R
# --------------------------------------------------------------------------- #
def nearest_node_table(crashes: gpd.GeoDataFrame, intersections: gpd.GeoDataFrame) -> pd.DataFrame:
    """Distance from each intersection crash to the nearest candidate node, with year group."""
    nodes = intersections[~intersections["all_limited_access"].astype(bool)].reset_index(drop=True)
    inter = crashes[crashes["location_type"].eq("intersection")]
    d = snap.nearest_node_distance(inter.geometry, nodes)
    return pd.DataFrame({"distance_m": d, "year_group": snap.year_group(inter["year"].to_numpy())},
                        index=inter.index)


def distance_quantiles(dist: pd.DataFrame) -> pd.DataFrame:
    qs = [0.5, 0.75, 0.9, 0.95, 0.975, 0.99]
    rows = []
    for g, d in [("all", dist)] + list(dist.groupby("year_group")):
        x = d["distance_m"]
        row = {"year_group": g, "crashes": len(x)}
        row.update({f"p{int(q * 1000) / 10:g}": round(float(x.quantile(q)), 1) for q in qs})
        for r in (10, 15, 20, 25, 30, 40, 50):
            row[f"within_{r}m_pct"] = round(100 * float((x <= r).mean()), 1)
        rows.append(row)
    return pd.DataFrame(rows)


def node_spacing(intersections: gpd.GeoDataFrame) -> pd.Series:
    """Distance from each node to its nearest *other* node (how close neighbours are)."""
    nodes = intersections[~intersections["all_limited_access"].astype(bool)].reset_index(drop=True)
    pairs = nodes.sindex.query(nodes.geometry, predicate="dwithin", distance=300)
    a, b = pairs
    keep = a != b
    a, b = a[keep], b[keep]
    d = np.asarray(nodes.geometry.values[a].distance(nodes.geometry.values[b]))
    s = pd.Series(d).groupby(a).min()
    return s.reindex(range(len(nodes)))


# --------------------------------------------------------------------------- #
# Summaries
# --------------------------------------------------------------------------- #
def accounting(snapped: pd.DataFrame, n_kept: int) -> pd.DataFrame:
    vc = snapped["element_type"].value_counts()
    t = pd.DataFrame({"element_type": ["node", "segment", "limited_access", "unsnapped"]})
    t["crashes"] = t["element_type"].map(vc).fillna(0).astype(int)
    t["pct"] = (100 * t["crashes"] / n_kept).round(2)
    total = pd.DataFrame([{"element_type": "total", "crashes": int(t["crashes"].sum()),
                           "pct": round(100 * t["crashes"].sum() / n_kept, 2)}])
    out = pd.concat([t, total], ignore_index=True)
    ok = (len(snapped) == n_kept) and snapped["collision_id"].is_unique and int(t["crashes"].sum()) == n_kept
    out.attrs["ok"] = bool(ok)
    return out


def name_match_rates(snapped: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for lt, d in snapped.groupby("location_type"):
        a = d[d["element_type"].isin(["node", "segment"])]
        if len(a):
            rows.append({"location_type": lt, "assigned": len(a),
                         "name_match_pct": round(100 * a["name_match"].mean(), 1)})
    n = snapped[snapped["element_type"].eq("node")]
    if len(n):
        rows.append({"location_type": "intersection (node only)", "assigned": len(n),
                     "name_match_pct": round(100 * n["name_match"].mean(), 1)})
    return pd.DataFrame(rows)


def distance_by_outcome(snapped: pd.DataFrame) -> pd.DataFrame:
    a = snapped[snapped["element_type"].isin(["node", "segment"])].copy()
    a["year_group"] = snap.year_group(a["year"].to_numpy())
    g = a.groupby(["outcome", "year_group"])["distance_m"]
    return g.describe(percentiles=[0.5, 0.9]).round(1)[["count", "mean", "50%", "90%", "max"]].reset_index()


def unsnapped_rates(snapped: pd.DataFrame) -> pd.DataFrame:
    d = snapped[~snapped["location_type"].eq("limited_access")].copy()
    d["year_group"] = snap.year_group(d["year"].to_numpy())
    t = d.groupby(["location_type", "year_group"]).agg(
        crashes=("outcome", "size"), unsnapped=("outcome", lambda s: int((s == "unsnapped").sum())))
    t["unsnapped_pct"] = (100 * t["unsnapped"] / t["crashes"]).round(1)
    addr = d[d["location_type"].eq("address")]
    only_addr = addr["on_norm"].isna() & addr["off_street_norm"].notna()
    t2 = pd.DataFrame({
        "address subtype": ["on-street name only", "building address only (off_street_name)"],
        "crashes": [int((~only_addr).sum()), int(only_addr.sum())],
        "unsnapped_pct": [round(100 * float(addr.loc[~only_addr, "outcome"].eq("unsnapped").mean()), 1),
                          round(100 * float(addr.loc[only_addr, "outcome"].eq("unsnapped").mean()), 1)],
    })
    return t.reset_index(), t2


def top_elements(layer: gpd.GeoDataFrame, id_col: str, name_col: str, mode: str, n: int = 20) -> pd.DataFrame:
    cols = list(dict.fromkeys([id_col, name_col, mode, "drive_all", "persons_injured", "persons_killed"]))
    t = layer[layer[mode].fillna(0) > 0].sort_values(mode, ascending=False).head(n)[cols].copy()
    if name_col == "street_names":
        t[name_col] = t[name_col].map(lambda xs: " & ".join(xs) if len(xs) else "(unnamed)")
    if "length_m" in layer.columns:
        t["length_m"] = layer.loc[t.index, "length_m"].round(0)
    return t.reset_index(drop=True)


def la_corridor_counts(la: pd.DataFrame, nc: pd.DataFrame) -> pd.DataFrame:
    a = la.groupby("la_corridor").size().rename("with_coords")
    b = nc.groupby("la_corridor").size().rename("without_coords")
    t = pd.concat([a, b], axis=1).fillna(0).astype(int)
    t["total"] = t.sum(axis=1)
    t["pct_without_coords"] = (100 * t["without_coords"] / t["total"]).round(1)
    return t.sort_values("total", ascending=False).reset_index().rename(columns={"index": "la_corridor"})


def validate_outputs(crashes, snapped, segments, intersections, seg_layer, node_layer, hourly, la, nc,
                     radius=snap.INTERSECTION_RADIUS_M):
    """Fail before exporting if assignment, join or aggregation invariants break."""
    checks = {}

    def check(name, condition):
        checks[name] = bool(condition)
        if not checks[name]:
            raise ValueError(f"Phase 2a validation failed: {name}")

    check("one row per input collision", accounting(snapped, len(crashes)).attrs["ok"]
          and set(snapped.collision_id) == set(crashes.collision_id))
    for name, layer, key in [("segments", segments, "segment_id"), ("intersections", intersections, "node_id")]:
        check(f"{name}: unique non-null IDs", layer[key].notna().all() and layer[key].is_unique)
        check(f"{name}: valid projected geometry", layer.crs.to_epsg() == 32618
              and layer.geometry.notna().all() and layer.geometry.is_valid.all())
    check("positive segment lengths", (segments.length_m > 0).all())
    check("segment endpoints exist", set(segments.u) | set(segments.v) <= set(intersections.node_id))
    assigned = snapped.element_type.isin(["node", "segment"])
    check("assigned IDs and distances present", snapped.loc[assigned, "element_id"].notna().all()
          and np.isfinite(snapped.loc[assigned, "distance_m"]).all())
    check("unassigned collisions have no element ID", snapped.loc[~assigned, "element_id"].isna().all())
    for outcome, limit in [("node", radius), ("segment_name_match", snap.SEGMENT_NAME_RADIUS_M),
                           ("segment_nearest", snap.SEGMENT_NEAREST_RADIUS_M)]:
        check(f"{outcome}: distances within tolerance",
              snapped.loc[snapped.outcome.eq(outcome), "distance_m"].between(0, limit + 1e-7).all())
    for typ, ids in [("node", intersections.node_id), ("segment", segments.segment_id)]:
        check(f"{typ}: assigned IDs exist", snapped.loc[snapped.element_type.eq(typ), "element_id"].isin(ids).all())
    for label, layer, ids, key in [("segments", seg_layer, segments.segment_id, "segment_id"),
                                   ("intersections", node_layer, intersections.node_id, "node_id")]:
        check(f"{label}: aggregate keys match base layer", layer[key].is_unique and set(layer[key]) == set(ids))
    limited_ids = segments.loc[segments.is_limited_access, "segment_id"]
    check("no surface assignments to limited-access segments",
          not snapped.loc[snapped.element_type.eq("segment"), "element_id"].isin(limited_ids).any())
    check("limited-access inputs unique and disjoint", la.collision_id.is_unique and nc.collision_id.is_unique
          and not set(la.collision_id) & set(nc.collision_id))
    check("limited-access set-aside conserved", set(la.collision_id)
          == set(snapped.loc[snapped.element_type.eq("limited_access"), "collision_id"]))
    check("limited-access counts are unknown, not zero",
          seg_layer.loc[seg_layer.is_limited_access, aggregate.COUNT_MODES].isna().all().all())
    for mode in aggregate.COUNT_MODES:
        expected = snapped.loc[assigned, "fatal" if mode == "drive_fatal" else mode].sum()
        check(f"{mode}: aggregate total conserved", seg_layer[mode].sum() + node_layer[mode].sum() == expected)
    for column in modes.PERSON_COLS:
        check(f"{column}: people total conserved",
              seg_layer[column].sum() + node_layer[column].sum() == snapped.loc[assigned, column].sum())
    for typ, layer, key in [("node", node_layer, "node_id"), ("segment", seg_layer, "segment_id")]:
        df = snapped.loc[snapped.element_type.eq(typ)].copy()
        df["drive_fatal"] = df.fatal
        columns = aggregate.COUNT_MODES + modes.PERSON_COLS
        expected = df.groupby("element_id")[columns].sum()
        actual = layer.set_index(key)[columns].fillna(0)
        check(f"{typ}: counts agree for every element",
              actual.eq(expected.reindex(actual.index, fill_value=0)).all().all())
    known = assigned & ~snapped.time_unknown & snapped.hour.notna()
    check("hourly values in range", hourly.hour.between(0, 23).all())
    check("hourly keys unique", not hourly.duplicated(["element_type", "element_id", "mode", "hour"]).any())
    check("hourly modes and types valid", hourly["mode"].isin(aggregate.HOURLY_MODES).all()
          and hourly.element_type.isin(["intersection", "segment"]).all() and (hourly["count"] > 0).all())
    check("hourly IDs exist", hourly.loc[hourly.element_type.eq("intersection"), "element_id"].isin(intersections.node_id).all()
          and hourly.loc[hourly.element_type.eq("segment"), "element_id"].isin(segments.segment_id).all())
    for mode in aggregate.HOURLY_MODES:
        check(f"{mode}: hourly total excludes unknown times",
              hourly.loc[hourly["mode"].eq(mode), "count"].sum() == snapped.loc[known, mode].sum())
        expected = snapped.loc[known & snapped[mode]].groupby(["element_type", "element_id", "hour"]).size()
        actual = hourly.loc[hourly["mode"].eq(mode)].copy()
        actual["element_type"] = actual.element_type.replace({"intersection": "node"})
        actual = actual.set_index(["element_type", "element_id", "hour"])["count"]
        check(f"{mode}: hourly cells agree", expected.to_dict() == actual.to_dict())
    return checks


def write_handoff(res: dict) -> None:
    """Export classification review tables and checksummed artifact inventory."""
    folder = config.REPORTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    audit = folder / "audit"
    audit.mkdir(parents=True, exist_ok=True)
    res["la_review"].to_csv(audit / "limited_access_names.csv", index=False)
    res["surface_review"].to_csv(audit / "surface_names_review.csv", index=False)
    res["trunk_review"].to_csv(audit / "trunk_names_review.csv", index=False)
    paths = [network.SEGMENTS_PATH, network.INTERSECTIONS_PATH, snap.SNAPPED_PATH,
             aggregate.SEGMENTS_CRASHES_PATH, aggregate.INTERSECTIONS_CRASHES_PATH,
             aggregate.HOURLY_PATH, snap.LA_PATH, snap.LA_NOCOORDS_PATH,
             network.GRAPH_PATH, network.GRAPH_META_PATH, snap.CRASHES_PATH]
    files = []
    for path in paths:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        files.append({"path": str(path.relative_to(config.ROOT)), "bytes": path.stat().st_size,
                      "sha256": digest.hexdigest()})
    manifest = {"generated_at": datetime.now(timezone.utc).isoformat(),
                "radius_m": res["radius"], "network": res["meta"],
                "validation": res["validation"], "files": files}
    manifest["source_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((config.ROOT / "src/crashcommute").glob("*.py"))
    }
    (folder / "phase2a_manifest.json").write_text(json.dumps(manifest, indent=2))


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def report_markdown(res: dict) -> str:
    from .report import _md

    meta, st = res["meta"], res["net_stats"]
    acc = res["accounting"]
    counts, pct = res["outcomes"]
    parts = [
        "# Phase 2a snapping report: street network, crash snapping, crash layers",
        "",
        f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `python -m crashcommute.phase2a`.",
        "",
        "## OSM network (reproducibility)",
        "",
        f"- OSM download: **{meta.get('downloaded_at')}**, OSMnx **{meta.get('osmnx_version')}**, "
        f"`network_type=\"drive\"`, polygon = {meta.get('polygon')}.",
        "- `segment_id` / `node_id` are stable only for this download (cached at "
        "`data/raw/osm_drive_nyc.graphml`). Re-downloading changes them.",
        "",
        _md(pd.DataFrame([
            {"graph": "raw (directed, projected)", **st["before"]},
            {"graph": f"consolidated ({st['tolerance_m']} m, dead_ends=True)", **st["after"]},
            {"graph": "undirected (final)", **st["undirected"]},
        ]).round(1)),
        "",
        f"Total edge length change from consolidation: **{st['length_change_pct']}%** (guard: stop if it drops by more than 1%).",
        "",
        f"Layers: {res['n_segments']:,} segments ({res['n_la_segments']:,} limited-access, "
        f"{res['la_km']:.0f} km), {res['n_nodes']:,} intersections.",
        "",
        "## Limited-access crashes (set aside for Phase 2b)",
        "",
        f"{res['n_la']:,} kept crashes have a limited-access on-street name and were not snapped "
        f"(`crashes_limited_access.parquet`). Another {res['n_la_nc']:,} raw rows without coordinates "
        "are limited-access (`crashes_limited_access_nocoords.parquet`).",
        "",
        _md(res["la_corridors"].head(25)),
        "",
        "Full name-classification review tables: `limited_access_names.csv`, "
        "`surface_names_review.csv`, and `trunk_names_review.csv` in `data/reports/audit/` (gitignored). "
        "These are classification inventories, not evidence of joint owner approval. "
        "Confirm corridor aliases and unmatched names before Phase 2b rates are finalized.",
        "",
        "## Choosing R (intersection crash → node)",
        "",
        "Distance from each intersection crash to the nearest candidate node:",
        "",
        _md(res["dist_quantiles"]),
        "",
        res["radius_note"],
        "",
        "## Export validation",
        "",
        _md(pd.DataFrame([{"check": k, "passed": v} for k, v in res["validation"].items()])),
        "",
        "Checksums and network provenance: `phase2a_manifest.json`. "
        "See `docs/interfaces.md` for keys, units and downstream joins.",
        "",
        "## Outcomes",
        "",
        "Counts:",
        "",
        _md(counts.reset_index()),
        "",
        "Row %:",
        "",
        _md(pct.reset_index()),
        "",
        "Accounting check (every kept crash counted exactly once): "
        + ("**passed**" if acc.attrs.get("ok") else "**FAILED**"),
        "",
        _md(acc),
        "",
        "Name-match rates among assigned crashes:",
        "",
        _md(res["name_rates"]),
        "",
        "Unsnapped rates by type and year group:",
        "",
        _md(res["unsnapped"][0]),
        "",
        _md(res["unsnapped"][1]),
        "",
        "Snap distance by outcome and year group (m):",
        "",
        _md(res["dist_by_outcome"]),
        "",
        "## Top 10 intersections by mode",
        "",
    ]
    for m in ["walk", "bike", "drive_injury"]:
        parts += [f"**{m}**", "", _md(res["top_nodes"][m].head(10)), ""]
    parts += ["## Top 10 segments by mode", ""]
    for m in ["walk", "bike", "drive_injury"]:
        parts += [f"**{m}**", "", _md(res["top_segments"][m].head(10)), ""]
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #
def prepare_inputs(write: bool = False) -> dict:
    """Prepare and optionally export crash-only handoffs without downloading OSM."""
    crashes = snap.prepare_crashes()
    raw = collect.download_crashes()
    la, nc = snap.split_limited_access(crashes, raw)
    la_review, surface_review = snap.la_name_review(raw, n=raw.on_street_name.nunique())
    if not (la.collision_id.is_unique and nc.collision_id.is_unique
            and not set(la.collision_id) & set(nc.collision_id)):
        raise ValueError("Limited-access inputs must have unique, disjoint collision IDs")
    if write:
        snap.LA_PATH.parent.mkdir(parents=True, exist_ok=True)
        audit = config.REPORTS_DIR / "audit"
        audit.mkdir(parents=True, exist_ok=True)
        la.to_parquet(snap.LA_PATH, index=False)
        nc.to_parquet(snap.LA_NOCOORDS_PATH, index=False)
        la_review.to_csv(audit / "limited_access_names.csv", index=False)
        surface_review.to_csv(audit / "surface_names_review.csv", index=False)
    return {"crashes": crashes, "raw": raw, "la": la, "nc": nc,
            "la_review": la_review, "surface_review": surface_review}


def run(radius: float = snap.INTERSECTION_RADIUS_M, force_download: bool = False, write: bool = True) -> dict:
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("Intersection radius must be a positive finite number of metres")
    inputs = prepare_inputs()
    crashes, la, nc = inputs["crashes"], inputs["la"], inputs["nc"]
    net = network.build_network(force_download=force_download, write=write)
    segments, intersections = net["segments"], net["intersections"]

    dist = nearest_node_table(crashes, intersections)
    snapped = snap.assign_crashes(crashes, intersections, segments, radius=radius)
    snapped["nearest_node_m"] = dist["distance_m"].reindex(snapped.index)
    snapped = snapped[[c for c in SNAPPED_COLS if c in snapped.columns] + ["geometry"]]
    seg_layer, node_layer = aggregate.build_layers(snapped, segments, intersections)
    hourly = aggregate.hourly(snapped)
    validation = validate_outputs(crashes, snapped, segments, intersections, seg_layer, node_layer, hourly, la, nc,
                                  radius=radius)

    q = distance_quantiles(dist)
    res = {
        "meta": net["meta"], "net_stats": net["stats"], "segments": segments, "intersections": intersections,
        "validation": validation, "la_review": inputs["la_review"], "surface_review": inputs["surface_review"],
        "G_proj": net["G_proj"],
        "n_segments": len(segments), "n_la_segments": int(segments["is_limited_access"].sum()),
        "la_km": float(segments.loc[segments["is_limited_access"], "length_m"].sum() / 1000),
        "n_nodes": len(intersections), "trunk_review": network.trunk_name_review(segments),
        "crashes": crashes, "la": la, "nc": nc, "n_la": len(la) if la is not None else 0,
        "n_la_nc": len(nc) if nc is not None else 0,
        "la_corridors": la_corridor_counts(la, nc) if la is not None else None,
        "dist": dist, "dist_quantiles": q, "node_spacing": node_spacing(intersections), "radius": radius,
        "snapped": snapped, "outcomes": snap.outcome_table(snapped),
        "accounting": accounting(snapped, len(crashes)), "name_rates": name_match_rates(snapped),
        "unsnapped": unsnapped_rates(snapped), "dist_by_outcome": distance_by_outcome(snapped),
        "seg_layer": seg_layer, "node_layer": node_layer, "hourly": hourly,
        "top_nodes": {m: top_elements(node_layer, "node_id", "street_names", m)
                      for m in ["walk", "bike", "bike_vehicle_any", "drive_all", "drive_injury", "fatal"]},
        "top_segments": {m: top_elements(seg_layer, "segment_id", "name", m)
                         for m in ["walk", "bike", "bike_vehicle_any", "drive_all", "drive_injury", "fatal"]},
    }
    sp = res["node_spacing"]
    res["radius_note"] = (
        f"**R = {radius:g} m.** Median distance from a node to its nearest neighbouring node is "
        f"{sp.median():.0f} m (10th percentile {sp.quantile(0.1):.0f} m; "
        f"{100 * (sp < 2 * radius).mean():.1f}% of nodes have a neighbour closer than 2R). "
        + RADIUS_RATIONALE
    )
    if write:
        snapped.to_parquet(snap.SNAPPED_PATH, index=False)
        aggregate.write_layers(seg_layer, node_layer, hourly)
        la.to_parquet(snap.LA_PATH, index=False)
        nc.to_parquet(snap.LA_NOCOORDS_PATH, index=False)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(report_markdown(res))
        write_handoff(res)
    return res


RADIUS_RATIONALE = (
    "The default 25 m is a conservative spatial tolerance, not a positional-accuracy estimate. "
    "Compare the 15/20/25/30/40/50 m coverage columns above separately for 2021–2024 and 2025. "
    "Nearby candidate nodes can overlap; matching on/cross names takes priority over distance. "
    "Unmatched intersections fall back to a named segment within 50 m, then a nearest segment "
    "within 25 m. Neither larger radii nor a name match establish that a parking-lot crash "
    "occurred on the public street. Inspect dense intersections and address stacks before "
    "changing the tolerance. This network and these counts describe recorded crashes, "
    "not personal risk or traffic-volume-adjusted rates."
)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--force-download", action="store_true")
    p.add_argument("--radius", type=float, default=snap.INTERSECTION_RADIUS_M)
    p.add_argument("--prepare-inputs", action="store_true",
                   help="export crash-only Phase 2b inputs without downloading OSM; not full 2a acceptance")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.prepare_inputs:
        res = prepare_inputs(write=True)
        print(f"Crash inputs only: {len(res['la']):,} with coordinates, {len(res['nc']):,} without; full 2a not validated")
        return
    res = run(radius=a.radius, force_download=a.force_download)
    print(res["accounting"].to_string(index=False))
    print(f"report: {REPORT_PATH}")


if __name__ == "__main__":
    main()


# --------------------------------------------------------------------------- #
# Map: crash -> assigned element
# --------------------------------------------------------------------------- #
def plot_snap_map(ax, res: dict, lat: float, lon: float, half_width: float = 250) -> None:
    """Crashes (dots) with a line to their assigned element; unsnapped as x."""
    from matplotlib.collections import LineCollection

    from .viz import CONTEXT, S1, S2, S3, S4, SURFACE, map_axes

    p = network._point_utm(lat, lon)
    box = p.buffer(half_width).envelope
    segs = res["segments"][res["segments"].intersects(box)]
    nodes = res["intersections"][res["intersections"].within(box)]
    sn = res["snapped"]
    sn = sn[sn.within(box)]
    segs[~segs["is_limited_access"]].plot(ax=ax, color="#d6d5d0", lw=1.5)
    segs[segs["is_limited_access"]].plot(ax=ax, color=CONTEXT, lw=3)
    nodes.plot(ax=ax, color="#7d7c78", markersize=8, zorder=3)
    for outcome, color in [("node", S1), ("segment_name_match", S3), ("segment_nearest", S4)]:
        d = sn[sn["outcome"] == outcome]
        if len(d):
            lines = [[(x, y), (sx, sy)] for x, y, sx, sy in zip(d.geometry.x, d.geometry.y, d["snap_x"], d["snap_y"])]
            ax.add_collection(LineCollection(lines, colors=color, linewidths=0.7, alpha=0.7, zorder=4))
            ax.scatter(d.geometry.x, d.geometry.y, s=5, color=color, zorder=5)
    u = sn[sn["outcome"] == "unsnapped"]
    ax.scatter(u.geometry.x, u.geometry.y, s=14, marker="x", color=S2, zorder=6)
    la = sn[sn["outcome"] == "limited_access"]
    ax.scatter(la.geometry.x, la.geometry.y, s=5, color=CONTEXT, zorder=5)
    ax.set_xlim(box.bounds[0], box.bounds[2]); ax.set_ylim(box.bounds[1], box.bounds[3])
    map_axes(ax)
    ax.text(0.01, 0.01, f"{len(sn):,} crashes", transform=ax.transAxes, fontsize=9, color="#52514e")
