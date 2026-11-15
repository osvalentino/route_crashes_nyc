"""Spatial injury-crash clusters on de-stacked, stable network locations.

Run ``python -m crashcommute.phase3`` after Phase 2a. No API calls are made.
HDBSCAN fits unique site coordinates; incident counts are aggregated afterwards.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import get_x, get_y, line_interpolate_point, line_locate_point, points, union_all
from shapely.geometry import Point
from sklearn import __version__ as sklearn_version
from sklearn.cluster import HDBSCAN
from sklearn.metrics import adjusted_rand_score

from . import config, modes, network, snap

DEFAULT = (20, 10)
GRID = tuple((size, samples) for size in (20, 40, 60) for samples in (5, 10))
MAX_CLUSTER_SITES = 200
BIN_M = 25.0
FOOTPRINT_M = 40.0
NAME_RADIUS_M = 150.0


def prepare_sites(crashes, segments, nodes, bin_m=BIN_M):
    """Return eligible incidents, unique fit sites, and mutually exclusive exclusions."""
    if not np.isfinite(bin_m) or bin_m <= 0:
        raise ValueError("Site bin width must be positive and finite")
    if crashes.crs is None or crashes.crs.to_epsg() != 32618:
        raise ValueError("Crash inputs must use EPSG:32618")
    if crashes.collision_id.isna().any() or not crashes.collision_id.is_unique:
        raise ValueError("Collision IDs must be unique and present")
    reason = pd.Series("eligible", index=crashes.index, dtype="str")
    serious = crashes.severity.isin(["injury", "fatal"])
    reason.loc[~serious] = "property_damage_only"
    reason.loc[serious & crashes.element_type.eq("limited_access")] = "limited_access_reference"
    reason.loc[serious & crashes.element_type.eq("unsnapped")] = "unsnapped_location"
    surface = serious & crashes.element_type.isin(["node", "segment"])
    reason.loc[surface & ~crashes.name_match.astype(bool)] = "nearest_only_uncertain"
    if not crashes.element_type.isin(["node", "segment", "limited_access", "unsnapped"]).all():
        raise ValueError("Unexpected Phase 2a assignment type")
    events = crashes.loc[reason.eq("eligible")].copy().reset_index(drop=True)
    if not np.isfinite(events[["snap_x", "snap_y"]].to_numpy(float)).all() or events.element_id.isna().any():
        raise ValueError("Eligible incidents have missing assignments or snap coordinates")
    if not segments.segment_id.is_unique or not nodes.node_id.is_unique:
        raise ValueError("Network element IDs must be unique")
    is_node = events.element_type.eq("node")
    events["site_key"] = ""
    events["site_x"] = np.nan
    events["site_y"] = np.nan
    if is_node.any():
        ids = events.loc[is_node, "element_id"].astype("int64")
        if not ids.isin(nodes.node_id).all():
            raise ValueError("Assigned node not present in network")
        geom = nodes.set_index("node_id").geometry.loc[ids].values
        events.loc[is_node, "site_key"] = "node:" + ids.astype(str).to_numpy()
        events.loc[is_node, "site_x"] = geom.x
        events.loc[is_node, "site_y"] = geom.y
    if (~is_node).any():
        ids = events.loc[~is_node, "element_id"].astype("int64")
        if not ids.isin(segments.segment_id).all():
            raise ValueError("Assigned segment not present in network")
        lines = segments.set_index("segment_id").loc[ids]
        if lines.is_limited_access.any():
            raise ValueError("Surface input unexpectedly assigned to limited-access segment")
        geom = lines.geometry.values
        pos = line_locate_point(geom, points(events.loc[~is_node, "snap_x"], events.loc[~is_node, "snap_y"]))
        last = np.maximum(np.ceil(geom.length / bin_m).astype(int) - 1, 0)
        bins = np.minimum(np.floor(pos / bin_m).astype(int), last)
        middle = (bins * bin_m + np.minimum((bins + 1) * bin_m, geom.length)) / 2
        site = line_interpolate_point(geom, middle)
        events.loc[~is_node, "site_key"] = "segment:" + ids.astype(str).to_numpy() + ":" + bins.astype(str)
        events.loc[~is_node, "site_x"] = get_x(site)
        events.loc[~is_node, "site_y"] = get_y(site)
    # Round only the derived network sites, never raw geocodes across years.
    events["fit_key"] = pd.Series([f"{x:.2f},{y:.2f}" for x, y in zip(events.site_x.round(2), events.site_y.round(2))], index=events.index, dtype="string")
    sites = events.groupby("fit_key", sort=True).agg(
        x=("site_x", "first"), y=("site_y", "first"), crashes=("collision_id", "size"),
        network_sites=("site_key", "nunique")).reset_index()
    sites = sites.sort_values(["x", "y", "fit_key"]).reset_index(drop=True)
    xy = sites.fit_key.str.split(",", expand=True).astype(float) if len(sites) else None
    sites["x"] = xy[0].to_numpy() if len(sites) else pd.Series(dtype=float)
    sites["y"] = xy[1].to_numpy() if len(sites) else pd.Series(dtype=float)
    sites = sites.sort_values(["x", "y", "fit_key"]).reset_index(drop=True)
    sites["fit_id"] = np.arange(len(sites), dtype="int64")
    events["fit_id"] = events.fit_key.map(sites.set_index("fit_key").fit_id).astype("int64")
    audit = crashes[["collision_id", "year", "severity", "element_type", "name_match"]].copy()
    audit["reason"] = reason
    return events, sites, audit


def fit_sites(sites, min_cluster_size=DEFAULT[0], min_samples=DEFAULT[1], max_cluster_size=MAX_CLUSTER_SITES):
    if min_cluster_size < 2 or min_samples < 1 or max_cluster_size < min_cluster_size:
        raise ValueError("Invalid HDBSCAN site-count parameters")
    if len(sites) < max(min_cluster_size, min_samples + 1):
        return np.full(len(sites), -1, dtype=int), np.zeros(len(sites))
    model = HDBSCAN(min_cluster_size=min_cluster_size, min_samples=min_samples,
                    max_cluster_size=max_cluster_size, cluster_selection_method="eom",
                    metric="euclidean", algorithm="kd_tree", n_jobs=1, copy=True)
    labels = model.fit_predict(sites[["x", "y"]].to_numpy(float))
    return labels, model.probabilities_


def compare_labels(base, other):
    a, b = np.asarray(base), np.asarray(other)
    both = (a >= 0) & (b >= 0)
    union = (a >= 0) | (b >= 0)
    return {"adjusted_rand_all": float(adjusted_rand_score(a, b)) if len(a) else None,
            "adjusted_rand_both_clustered": float(adjusted_rand_score(a[both], b[both])) if both.sum() > 1 else None,
            "clustered_membership_jaccard": float(both.sum() / union.sum()) if union.any() else None}


def cluster_stability(base, alternatives):
    """Best set-overlap Jaccard per baseline cluster; noise never counts as a match."""
    rows = []
    for label in sorted(set(base) - {-1}):
        selected = np.asarray(base) == label
        scores = []
        for alternative in alternatives:
            values, overlaps = np.unique(np.asarray(alternative)[selected], return_counts=True)
            candidates = [(int(overlap) / (int(selected.sum()) + int((alternative == value).sum()) - int(overlap)))
                          for value, overlap in zip(values, overlaps) if value >= 0]
            scores.append(max(candidates, default=0.0))
        rows.append({"cluster_label": label, "min_parameter_jaccard": min(scores) if scores else np.nan,
                     "mean_parameter_jaccard": float(np.mean(scores)) if scores else np.nan})
    return pd.DataFrame(rows, columns=["cluster_label", "min_parameter_jaccard", "mean_parameter_jaccard"])


def sensitivity(sites, baseline, events, segments, nodes, grid=GRID):
    rows, alternatives = [], []
    for size, samples in grid:
        print(f"HDBSCAN sensitivity: min_sites={size}, min_samples={samples}", flush=True)
        labels, _ = fit_sites(sites, size, samples)
        counts = pd.Series(labels[labels >= 0]).value_counts()
        rows.append({"setting": f"sites{size}_samples{samples}", "bin_m": BIN_M,
                     "min_cluster_size": size, "min_samples": samples, "fit_locations": len(sites),
                     "clusters": len(counts), "noise_locations": int((labels < 0).sum()),
                     "noise_pct": float(100 * (labels < 0).mean()) if len(labels) else 0,
                     "largest_cluster_sites": int(counts.max()) if len(counts) else 0,
                     **compare_labels(baseline, labels)})
        if (size, samples) != DEFAULT:
            alternatives.append(labels)
    # Re-binning changes the fit catalogue: compare the same incident IDs instead.
    alternate_events, alternate_sites, _ = prepare_sites(events, segments, nodes, bin_m=50)
    labels50, _ = fit_sites(alternate_sites)
    by_event = pd.Series(labels50[alternate_events.fit_id], index=alternate_events.collision_id)
    rows.append({"setting": "50m_bins_event_comparison", "bin_m": 50,
                 "min_cluster_size": DEFAULT[0], "min_samples": DEFAULT[1],
                 "fit_locations": len(alternate_sites), "clusters": len(set(labels50) - {-1}),
                 "noise_locations": int((labels50 < 0).sum()),
                 "noise_pct": float(100 * (labels50 < 0).mean()) if len(labels50) else 0,
                 "largest_cluster_sites": int(pd.Series(labels50[labels50 >= 0]).value_counts().max()) if (labels50 >= 0).any() else 0,
                 **compare_labels(baseline[events.fit_id], by_event.reindex(events.collision_id).to_numpy())})
    return pd.DataFrame(rows), cluster_stability(baseline, alternatives)


def summarize(events, sites, labels, probabilities, nodes, stability):
    events = events.copy()
    events["cluster_label"] = labels[events.fit_id]
    events["membership_probability"] = probabilities[events.fit_id]
    sites = sites.copy()
    sites["cluster_label"] = labels
    sites["membership_probability"] = probabilities
    candidates = nodes.loc[~nodes.all_limited_access & nodes.street_names.map(lambda v: len(set(v)) >= 2)].copy()
    rows = []
    for label, d in events.loc[events.cluster_label >= 0].groupby("cluster_label", sort=True):
        loc = sites.loc[sites.cluster_label.eq(label)]
        busiest = loc.sort_values(["crashes", "x", "y"], ascending=[False, True, True]).iloc[0]
        anchor = Point(busiest.x, busiest.y)
        node_id, distance, name = None, np.nan, None
        if len(candidates):
            result = candidates.sindex.nearest(anchor, return_all=True, return_distance=True)
            ix = result[0][1]
            distances = result[1]
            choices = sorted(zip(distances, candidates.iloc[ix].node_id.to_numpy(), ix))
            distance, nearest_id, at = choices[0]
            if distance <= NAME_RADIUS_M:
                node_id = int(nearest_id)
                name = "Near " + " & ".join(sorted(set(candidates.iloc[at].street_names))[:3])
        if name is None:
            names = d.on_street_name.dropna().value_counts()
            name = "Near " + (str(names.index[0]) if len(names) else "unnamed surface streets")
        point_geoms = gpd.GeoSeries(points(loc.x, loc.y), crs=config.CRS_ANALYSIS)
        footprint = union_all(point_geoms.buffer(FOOTPRINT_M).values)
        row = {"cluster_label": int(label), "name": name, "name_node_id": node_id,
               "name_distance_m": float(distance), "name_basis": "nearest_multistreet_node" if node_id is not None else "member_road_fallback",
               "anchor_x": anchor.x, "anchor_y": anchor.y, "fit_locations": len(loc),
               "network_sites": int(d.site_key.nunique()), "crashes": len(d),
               "injury_crashes": int(d.severity.eq("injury").sum()), "fatal_crashes": int(d.severity.eq("fatal").sum()),
               "walk_crashes": int(d.walk.sum()), "bike_crashes": int(d.bike.sum()),
               "years_with_records": int(d.year.nunique()),
               "mean_membership_probability": float(loc.membership_probability.mean()),
               "max_anchor_distance_m": float(point_geoms.distance(anchor).max()),
               "area_m2": float(footprint.area), "geometry": footprint}
        row.update({c: int(d[c].sum()) for c in modes.PERSON_COLS})
        row.update({f"crashes_{y}": int(d.year.eq(y).sum()) for y in range(2021, 2026)})
        rows.append(row)
    columns = ["cluster_label", "name", "name_node_id", "name_distance_m", "name_basis", "anchor_x", "anchor_y",
               "fit_locations", "network_sites", "crashes", "injury_crashes", "fatal_crashes", "walk_crashes", "bike_crashes",
               "years_with_records", "mean_membership_probability", "max_anchor_distance_m", "area_m2", "geometry",
               *modes.PERSON_COLS, *[f"crashes_{y}" for y in range(2021, 2026)]]
    hotspots = gpd.GeoDataFrame(rows, columns=columns, crs=config.CRS_ANALYSIS)
    hotspots = hotspots.merge(stability, on="cluster_label", how="left", validate="one_to_one")
    hotspots = hotspots.sort_values(["crashes", "anchor_x", "anchor_y"], ascending=[False, True, True]).reset_index(drop=True)
    hotspots["hotspot_id"] = [f"H{i:04d}" for i in range(1, len(hotspots) + 1)]
    hotspots["name_node_id"] = hotspots.name_node_id.astype("Int64")
    hotspots["parameter_sensitive"] = hotspots.min_parameter_jaccard.lt(0.5)
    hotspots["diffuse_extent"] = hotspots.max_anchor_distance_m.gt(1000)
    hotspots["geometry_basis"] = "union of 40 m buffers around member fit sites; not a confidence boundary"
    if len(hotspots):
        wgs = gpd.GeoSeries(points(hotspots.anchor_x, hotspots.anchor_y), crs=config.CRS_ANALYSIS).to_crs(config.CRS_LATLON)
        hotspots["longitude"] = wgs.x
        hotspots["latitude"] = wgs.y
    else:
        hotspots["longitude"] = pd.Series(dtype=float)
        hotspots["latitude"] = pd.Series(dtype=float)
    ids = hotspots.set_index("cluster_label").hotspot_id
    events["hotspot_id"] = events.cluster_label.map(ids).astype("string")
    sites["hotspot_id"] = sites.cluster_label.map(ids).astype("string")
    return hotspots, events, sites


def validate(hotspots, events, sites):
    """Fail closed on missing incidents, invalid footprints or lost casualty totals."""
    checks = {
        "unique hotspot IDs": hotspots.hotspot_id.is_unique,
        "unique eligible collisions": events.collision_id.is_unique,
        "projected valid footprints": hotspots.crs.to_epsg() == 32618 and hotspots.geometry.is_valid.all() and not hotspots.geometry.is_empty.any(),
        "cluster and noise conserve incidents": int(hotspots.crashes.sum()) + int(events.cluster_label.lt(0).sum()) == len(events),
        "site counts conserve incidents": int(sites.crashes.sum()) == len(events),
        "membership range": events.membership_probability.between(0, 1).all(),
        "noise has no hotspot": events.loc[events.cluster_label.lt(0), "hotspot_id"].isna().all(),
        "members have hotspot": events.loc[events.cluster_label.ge(0), "hotspot_id"].notna().all(),
        "only serious surface named assignments": events.severity.isin(["injury", "fatal"]).all() and events.element_type.isin(["node", "segment"]).all() and events.name_match.all(),
        "cluster size bounds": hotspots.fit_locations.between(DEFAULT[0], MAX_CLUSTER_SITES).all(),
        "names within radius": hotspots.loc[hotspots.name_node_id.notna(), "name_distance_m"].le(NAME_RADIUS_M).all(),
    }
    clustered = events.loc[events.cluster_label.ge(0)]
    for col in modes.PERSON_COLS:
        checks[f"conserve {col}"] = int(hotspots[col].sum()) == int(clustered[col].sum())
    for year in range(2021, 2026):
        checks[f"conserve {year}"] = int(hotspots[f"crashes_{year}"].sum()) == int(clustered.year.eq(year).sum())
    checks["member locations inside footprints"] = all(
        row.geometry.covers(Point(site.x, site.y))
        for row in hotspots.itertuples() for site in sites.loc[sites.cluster_label.eq(row.cluster_label)].itertuples())
    if not all(checks.values()):
        raise ValueError(f"Phase 3 validation failed: {[k for k,v in checks.items() if not v]}")
    return {k: bool(v) for k, v in checks.items()}


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plot_results(hotspots, comparisons, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(12, 6), layout="constrained")
    boundary = config.RAW_DIR / "borough_boundaries_water.geojson"
    if boundary.exists():
        gpd.read_file(boundary).to_crs(config.CRS_ANALYSIS).boundary.plot(ax=axes[0], color="0.75", linewidth=.5)
    if len(hotspots):
        hotspots.plot(ax=axes[0], color="#c54436", alpha=.65)
        top = hotspots.head(5)
        axes[0].scatter(top.anchor_x, top.anchor_y, s=12, color="black")
        for row in top.itertuples():
            axes[0].annotate(row.hotspot_id, (row.anchor_x, row.anchor_y), fontsize=7, xytext=(3,3), textcoords="offset points")
    axes[0].set_title("Injury/fatal crash clusters, 2021–2025\n40 m site buffers; five busiest clusters labeled")
    axes[0].set_axis_off()
    c = comparisons.iloc[:6]
    axes[1].barh(c.setting, c.clusters, color="#367e91")
    axes[1].set_xlabel("Clusters of distinct network locations")
    axes[1].set_title("HDBSCAN parameter sensitivity\n25 m segment bins; maximum 200 sites per cluster")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def run():
    """Reproduce Phase 3 from the checksummed local Phase 2a handoff."""
    required = [network.SEGMENTS_PATH, network.INTERSECTIONS_PATH, snap.SNAPPED_PATH]
    manifest2a = json.loads((config.REPORTS_DIR / "phase2a_manifest.json").read_text())
    recorded = {entry["path"]: entry["sha256"] for entry in manifest2a["files"]}
    inputs = []
    for path in required:
        relative = str(path.relative_to(config.ROOT))
        digest = sha256(path)
        if recorded.get(relative) != digest:
            raise ValueError(f"Input differs from Phase 2a manifest: {relative}")
        inputs.append({"path": relative, "sha256": digest})
    segments, nodes = network.load_layers()
    crashes = gpd.read_parquet(snap.SNAPPED_PATH)
    events, sites, audit = prepare_sites(crashes, segments, nodes)
    print(f"Eligible incidents: {len(events):,}; independent fit sites: {len(sites):,}", flush=True)
    labels, probabilities = fit_sites(sites)
    comparisons, stability = sensitivity(sites, labels, events, segments, nodes)
    hotspots, events, sites = summarize(events, sites, labels, probabilities, nodes, stability)
    checks = validate(hotspots, events, sites)
    audit_dir = config.REPORTS_DIR / "audit" / "phase3"
    audit_dir.mkdir(parents=True, exist_ok=True)
    summary = audit.groupby(["reason", "year"], observed=True).size().unstack(fill_value=0)
    summary.to_csv(audit_dir / "exclusions.csv")
    comparisons.to_csv(audit_dir / "sensitivity.csv", index=False)
    audit.to_parquet(audit_dir / "input_audit.parquet", index=False)
    artifacts = []
    for name, data in [("hotspots", hotspots), ("hotspot_assignments", events), ("hotspot_sites", gpd.GeoDataFrame(sites, geometry=points(sites.x, sites.y), crs=config.CRS_ANALYSIS))]:
        path = config.PROCESSED_DIR / f"{name}.parquet"
        data.to_parquet(path, index=False)
        artifacts.append({"path": str(path.relative_to(config.ROOT)), "bytes": path.stat().st_size, "sha256": sha256(path)})
    restored = [gpd.read_parquet(config.PROCESSED_DIR / f"{name}.parquet") for name in ["hotspots", "hotspot_assignments", "hotspot_sites"]]
    validate(*restored)
    figure = config.REPORTS_DIR / "figures" / "phase3_hotspots.png"
    plot_results(hotspots, comparisons, figure)
    exclusions = audit.reason.value_counts()
    lines = ["# Phase 3: injury-crash hotspots", "", f"2021–2025: {len(crashes):,} usable-coordinate inputs; {len(events):,} eligible injury/fatal incidents at {len(sites):,} distinct network locations. {len(hotspots):,} clusters contain {int(hotspots.crashes.sum()):,} incidents; {int(events.cluster_label.lt(0).sum()):,} eligible incidents remain noise.", "", "## Method and exclusions", "", "Only name-matched surface-road node/segment injury or fatal crashes are eligible. Limited-access reference points, unsnapped and nearest-only uncertain matches are excluded; coordinate-rejected Phase 1 rows cannot enter this spatial analysis. Midnight records remain included. These counts are conditional on available coordinates and assignment quality, not all NYC casualties.", "", "| Input category | Incidents |", "|---|---:|"]
    lines += [f"| {key} | {value:,} |" for key,value in exclusions.items()]
    lines += ["", "Repeated geocodes are collapsed onto stable network locations: intersections use node coordinates; segments use 25 m along-line bins (midpoints). Derived sites within a 1 cm rounded coordinate cell are deduplicated. HDBSCAN fits these distinct locations without incident weights or jitter; real incident/casualty counts are added afterwards. This prevents stacked geocodes from creating independent observations but also removes frequency information from the fit. Isolated high-count sites may remain noise. The 2026 OSM snapshot does not reconstruct historical road layouts.", "", "Defaults fixed before final run: min_cluster_size=20 sites, min_samples=10, max_cluster_size=200, Euclidean metres in EPSG:32618, EOM selection. The size cap limits sites, not physical extent. [Implementation: scikit-learn HDBSCAN](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.HDBSCAN.html).", "", "Footprints are unions of 40 m buffers around member sites, potentially multipart; they are display footprints, not significance or confidence boundaries. The busiest member location is the anchor. Naming uses the nearest non-limited-access node with at least two street names within 150 m; otherwise a member-road fallback is explicit. Names describe the anchor vicinity, not every street in a cluster. IDs rank total member incidents and are snapshot/run-specific.", "", "## Sensitivity", "", "| Setting | Sites | Clusters | Noise sites (%) | ARI | Membership Jaccard |", "|---|---:|---:|---:|---:|---:|"]
    lines += [f"| {r.setting} | {r.fit_locations:,} | {r.clusters} | {r.noise_pct:.1f} | {r.adjusted_rand_all:.3f} | {r.clustered_membership_jaccard:.3f} |" for r in comparisons.itertuples()]
    lines += ["", f"{int(hotspots.parameter_sensitive.sum())} clusters have minimum best-match site Jaccard <0.5 across the other five parameter settings; {int(hotspots.diffuse_extent.sum())} have a member >1 km from the anchor. These are review flags, not pass/fail significance tests. The 50 m bin perturbation compares identical incident IDs (event-weighted); the six main settings compare sites. ARI includes noise as one group and can conceal noise changes; membership Jaccard is also reported. Per-cluster stability excludes noise matches and does not include the differently binned catalogue.", "", "## Largest clusters by member incident count", "", "| ID | Anchor vicinity | Incidents | Sites | Min parameter Jaccard |", "|---|---|---:|---:|---:|"]
    lines += [f"| {r.hotspot_id} | {r.name} | {r.crashes} | {r.fit_locations} | {r.min_parameter_jaccard:.2f} |" for r in hotspots.head(10).itertuples()]
    lines += ["", "![Hotspots and sensitivity](figures/phase3_hotspots.png)", "", "## Reproduction and delivery", "", "Run `python -m crashcommute.phase3` after Phase 2a, using the crashcommute environment. `notebooks/04_hotspots.ipynb` reads the outputs and displays this review. `phase3_manifest.json` checksums input/output data and source. Detailed exclusions, per-input audit and sensitivity CSVs live in ignored `data/reports/audit/phase3/`. All three processed Parquet files remain ignored; share them separately with the matching manifest. No network download is needed.", "", f"Reopened all three exports; {len(checks)} validation invariants passed, including casualty/year totals, noise accounting, footprints, naming distances and unique IDs.", "", "Hotspots describe the spatial density of recorded injury locations. They are not exposure-adjusted risk, causal effects, statistical significance, or a recommendation to divert traffic. Mode counts overlap. HDBSCAN membership values express model membership strength, not crash probability or confidence. Parameter-sensitive clusters require inspection before downstream policy claims."]
    (config.REPORTS_DIR / "hotspots_report.md").write_text("\n".join(lines) + "\n")
    result = {"generated_at": datetime.now(timezone.utc).isoformat(), "sklearn_version": sklearn_version,
              "parameters": {"min_cluster_size": 20, "min_samples": 10, "max_cluster_size": 200, "bin_m": BIN_M, "footprint_m": FOOTPRINT_M, "name_radius_m": NAME_RADIUS_M, "metric": "euclidean", "cluster_selection_method": "eom", "crs": config.CRS_ANALYSIS},
              "inputs": inputs, "files": artifacts, "source": {"path": "src/crashcommute/phase3.py", "sha256": sha256(Path(__file__))},
              "counts": {"input": len(crashes), "eligible": len(events), "sites": len(sites), "hotspots": len(hotspots), "clustered_incidents": int(hotspots.crashes.sum()), "noise_incidents": int(events.cluster_label.lt(0).sum())}, "validation": checks}
    (config.REPORTS_DIR / "phase3_manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["counts"], indent=2), flush=True)
    return result


if __name__ == "__main__":
    run()
