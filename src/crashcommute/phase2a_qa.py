"""Read-back acceptance checks, radius sensitivity and maps for Phase 2a.

Run after ``python -m crashcommute.phase2a`` with
``python -m crashcommute.phase2a_qa``. No API requests or re-downloads are made.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd

from . import aggregate, config, network, phase2a, snap

SITES = [
    ("Times Square — dense streets", 40.7580, -73.9855),
    ("Queens Plaza — bridge approaches", 40.7506, -73.9398),
    ("Atlantic / Flatbush — complex junction", 40.6838, -73.9772),
    ("Fordham / Webster — Bronx junction", 40.8614, -73.8915),
    ("Belt / Ocean — service road and motorway", 40.5857, -73.9669),
    ("St George — Staten Island", 40.6435, -74.0758),
    ("Food Center Drive — off-street addresses", 40.80304, -73.868904),
    ("Brooklyn Bridge Blvd — surface approach", 40.6956, -73.9899),
]


def radius_sensitivity(crashes, nodes, segments, baseline, radii=(15, 20, 25, 30, 40)):
    """Actual reassignment, including changed node IDs, rather than distance coverage alone."""
    rows = []
    for radius in radii:
        result = baseline if radius == 25 else snap.assign_crashes(crashes, nodes, segments, radius=radius)
        changed = (result.element_type.ne(baseline.element_type)
                   | result.element_id.fillna(-1).ne(baseline.element_id.fillna(-1)))
        both_node = result.element_type.eq("node") & baseline.element_type.eq("node")
        node_changed = both_node & result.element_id.ne(baseline.element_id).fillna(False)
        for group, mask in [("all", pd.Series(True, index=result.index)),
                            ("2021-2024", result.year < 2025), ("2025", result.year == 2025)]:
            d = result.loc[mask]
            if d.empty:
                continue
            inter = d.location_type.eq("intersection")
            n = d.element_type.eq("node")
            rows.append({"radius_m": radius, "year_group": group, "crashes": len(d),
                         "node": int(n.sum()), "segment": int(d.element_type.eq("segment").sum()),
                         "unsnapped": int(d.element_type.eq("unsnapped").sum()),
                         "limited_access": int(d.element_type.eq("limited_access").sum()),
                         "intersection_to_node_pct": round(100 * n.sum() / inter.sum(), 3) if inter.any() else None,
                         "node_name_match_pct": round(100 * d.loc[n, "name_match"].mean(), 3) if n.any() else None,
                         "changed_from_25m": int(changed.loc[mask].sum()),
                         "different_node_from_25m": int(node_changed.loc[mask].sum())})
    return pd.DataFrame(rows)


def check_manifest(manifest):
    """Verify every saved artifact against its recorded checksum."""
    inventory = []
    for item in manifest["files"]:
        path = config.ROOT / item["path"]
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != item["sha256"] or path.stat().st_size != item["bytes"]:
            raise ValueError(f"Handoff checksum mismatch: {item['path']}")
        row = {"path": item["path"], "bytes": item["bytes"], "sha256_verified": True}
        if path.suffix == ".parquet":
            df = pd.read_parquet(path)
            row.update(rows=len(df), columns=len(df.columns))
        inventory.append(row)
    return inventory


def plot_checks(crashes, nodes, segments):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import osmnx as ox

    figure_dir = config.REPORTS_DIR / "figures"
    figure_dir.mkdir(parents=True, exist_ok=True)
    # One graph conversion for all consolidation panels.
    original = ox.projection.project_graph(ox.io.load_graphml(network.GRAPH_PATH), to_crs=config.CRS_ANALYSIS)
    original_nodes, original_edges = ox.convert.graph_to_gdfs(original)
    snap_figure, axes = plt.subplots(2, 4, figsize=(20, 10), facecolor="#fcfcfb")
    consolidation, caxes = plt.subplots(2, 4, figsize=(20, 10), facecolor="#fcfcfb")
    site_rows = []
    for (label, lat, lon), ax, cax in zip(SITES, axes.flat, caxes.flat):
        p = network._point_utm(lat, lon)
        box = p.buffer(250).envelope
        s = segments.loc[segments.intersects(box)]
        n = nodes.loc[nodes.within(box)]
        d = crashes.loc[crashes.within(box)]
        old_edges = original_edges.loc[original_edges.intersects(box)]
        old_nodes = original_nodes.loc[original_nodes.within(box)]
        if len(old_edges):
            old_edges.plot(ax=cax, color="#c8c6c1", linewidth=3)
        if len(s):
            s.plot(ax=cax, color="#2a78d6", linewidth=1)
        if len(old_nodes):
            old_nodes.plot(ax=cax, color="#777777", markersize=10)
        if len(n):
            n.plot(ax=cax, color="#eb6834", markersize=35, edgecolor="white", linewidth=0.5)
        # Avoid warning spam from empty limited-access or unsnapped subsets.
        from matplotlib.collections import LineCollection
        for limited, color, width in [(False, "#c8c6c1", 1.4), (True, "#62615e", 2.7)]:
            sub = s.loc[s.is_limited_access.eq(limited)]
            if len(sub):
                sub.plot(ax=ax, color=color, linewidth=width)
        for outcome, color in [("node", "#2a78d6"), ("segment_name_match", "#1baf7a"),
                               ("segment_nearest", "#eda100"), ("limited_access", "#62615e")]:
            sub = d.loc[d.outcome.eq(outcome)]
            if len(sub):
                ax.scatter(sub.geometry.x, sub.geometry.y, s=8, color=color, alpha=0.65, zorder=4)
                assigned = sub.snap_x.notna()
                lines = [[(g.x, g.y), (x, y)] for g, x, y in
                         zip(sub.loc[assigned].geometry, sub.loc[assigned, "snap_x"], sub.loc[assigned, "snap_y"])]
                ax.add_collection(LineCollection(lines, colors=color, linewidths=0.6, alpha=0.5))
        u = d.loc[d.element_type.eq("unsnapped")]
        if len(u):
            ax.scatter(u.geometry.x, u.geometry.y, s=30, marker="x", color="#eb6834", zorder=5)
        for axis in (ax, cax):
            axis.set_xlim(box.bounds[0], box.bounds[2]); axis.set_ylim(box.bounds[1], box.bounds[3])
            axis.set_aspect("equal"); axis.set_axis_off()
        ax.set_title(f"{label}\n{len(d):,} crashes; {len(u):,} unsnapped", fontsize=10, loc="left")
        cax.text(0.01, 0.97, f"{label.split(' — ')[0]}\n{len(old_nodes)} original → {len(n)} consolidated nodes",
                 transform=cax.transAxes, va="top", fontsize=10, zorder=6,
                 bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 3})
        site_rows.append({"site": label, "latitude": lat, "longitude": lon, "crashes": len(d),
                          "unsnapped": len(u), "original_nodes": len(old_nodes), "consolidated_nodes": len(n)})
    handles = [Line2D([], [], marker="o", linestyle="", color=c, label=l) for l, c in
               [("node", "#2a78d6"), ("named segment", "#1baf7a"), ("nearest segment", "#eda100"),
                ("corridor set-aside", "#62615e"), ("unsnapped (x)", "#eb6834")]]
    snap_figure.legend(handles=handles, loc="lower center", ncol=5, frameon=False)
    consolidation.legend(handles=[Line2D([], [], color="#c8c6c1", label="original edges"),
                                   Line2D([], [], color="#2a78d6", label="consolidated edges"),
                                   Line2D([], [], color="#eb6834", marker="o", linestyle="", label="consolidated nodes")],
                         loc="lower center", ncol=3, frameon=False)
    for fig, filename in [(snap_figure, "phase2a_snap_checks.png"), (consolidation, "phase2a_consolidation_checks.png")]:
        fig.subplots_adjust(left=0.025, right=0.98, bottom=0.07, top=0.93, wspace=0.08, hspace=0.22)
        fig.savefig(figure_dir / filename, dpi=150, facecolor=fig.get_facecolor())
        plt.close(fig)
    return pd.DataFrame(site_rows)


def write_summary(quality):
    """Keep one public report; detailed run evidence stays in the ignored audit folder."""
    from .report import _md

    marker = "\n## QA evidence and limitations\n"
    path = config.REPORTS_DIR / "snapping_report.md"
    main = path.read_text().split(marker)[0].rstrip()
    sensitivity = pd.DataFrame(quality["radius_sensitivity"])
    table = sensitivity.loc[sensitivity.year_group.eq("all"), [
        "radius_m", "intersection_to_node_pct", "changed_from_25m", "different_node_from_25m", "unsnapped"]]
    sites = pd.DataFrame(quality["visual_sites"])[["site", "crashes", "unsnapped"]]
    inventory = config.REPORTS_DIR / "audit/network_corridor_inventory.csv"
    unmapped_note = ""
    if inventory.exists():
        corridors = pd.read_csv(inventory)
        missing = corridors.loc[corridors.la_corridor.isna()]
        unmapped_note = (f"This run has {int(missing.segments.sum()):,} unmapped limited-access segments "
                         f"({missing.road_edge_km.sum():.3f} road-edge km), predominantly ramps. ")
    text = [main, "", marker.strip(), "",
            f"Independent read-back: {len(quality['files'])} artifact checksums and "
            f"{sum(quality['validation'].values())} data invariants passed.", "",
            "### Actual radius sensitivity", "", _md(table), "",
            "Retain 25 m: compared with 20 m it recovers additional intersection assignments; "
            "30 m adds less coverage, changes existing node IDs, and does not reduce unmatched "
            "incidents in this run. A larger radius is not proof of a more accurate assignment.", "",
            "### Visual checks", "", quality["visual_review_status"], "", _md(sites), "",
            "![Snapping checks](figures/phase2a_snap_checks.png)", "",
            "![Consolidation checks](figures/phase2a_consolidation_checks.png)", "",
            "Food Center Drive and ferry-site points can reasonably remain unmatched because "
            "the drive graph excludes private/service roads and pedestrian-only facilities. "
            "All unmatched incidents are retained, not silently dropped. These eight windows "
            "are spot-checks rather than ground-truth validation of the entire city.", "",
            "### Name review and downstream limits", "",
            "Henry Hudson Parkway East/West and Brooklyn Bridge Boulevard remain surface roads "
            "despite nearby motorway/bridge aliases. In the downloaded OSM snapshot, named "
            "Shore Parkway ways are surface roads while the motorway is Belt Parkway. Mosholu "
            "Parkway has both primary and motorway sections: do not combine them solely by name.", "",
            unmapped_note + "Unmapped motorway links and mainlines are explicitly inventoried in "
            "`data/reports/audit/`; do not silently allocate them to a named corridor or treat "
            "missing counts as zero. Phase 2b must choose its length denominator explicitly: "
            "road-edge km can include separate carriageways and are not centreline km.", "",
            "The graph represents current OSM rather than historical 2021–2025 roads. "
            "Geocoding changes, non-random missing coordinates on bridges/highways, "
            "off-street locations and micromobility injury proxies remain limitations. "
            "Counts describe recorded crashes, not personal risk or exposure-adjusted rates.", "",
            "### Reproduce and share", "",
            "Run `python -m crashcommute.phase2a`, then `python -m crashcommute.phase2a_qa`. "
            "The latter recreates the ignored audit tables/JSON and the two figures without "
            "API requests. The saved notebook reads these results. Keep "
            "`phase2a_manifest.json` with the matching data/graph; see "
            "[interfaces](../../docs/interfaces.md) for joins, units and handoff requirements. "
            "Large datasets and the local tar.gz handoff package are shared separately, "
            "not committed to Git. Team PR review/merge is separate from technical validation.", ""]
    path.write_text("\n".join(text))


def run():
    folder = config.REPORTS_DIR
    audit = folder / "audit"
    audit.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((folder / "phase2a_manifest.json").read_text())
    inventory = check_manifest(manifest)
    crashes = snap.prepare_crashes()
    snapped = gpd.read_parquet(snap.SNAPPED_PATH)
    segments, nodes = network.load_layers()
    seg_layer = gpd.read_parquet(aggregate.SEGMENTS_CRASHES_PATH)
    node_layer = gpd.read_parquet(aggregate.INTERSECTIONS_CRASHES_PATH)
    hourly = pd.read_parquet(aggregate.HOURLY_PATH)
    la = gpd.read_parquet(snap.LA_PATH)
    nc = pd.read_parquet(snap.LA_NOCOORDS_PATH)
    checks = phase2a.validate_outputs(crashes, snapped, segments, nodes, seg_layer, node_layer, hourly, la, nc,
                                     radius=manifest["radius_m"])
    if manifest["radius_m"] != 25:
        raise ValueError("Sensitivity baseline expects the 25 m deliverable; rerun default phase2a first")
    sensitivity = radius_sensitivity(crashes, nodes, segments, snapped)
    sensitivity.to_csv(audit / "radius_sensitivity.csv", index=False)
    sites = plot_checks(snapped, nodes, segments)
    sites.to_csv(audit / "visual_check_sites.csv", index=False)
    # Every unmatched motorway corridor is explicit for the Phase 2b consumer.
    corridor = segments.loc[segments.is_limited_access].groupby("la_corridor", dropna=False).agg(
        segments=("segment_id", "size"), road_edge_km=("length_m", lambda s: s.sum() / 1000))
    corridor.to_csv(audit / "network_corridor_inventory.csv")
    segments.loc[segments.is_limited_access & segments.la_corridor.isna(),
                 ["segment_id", "name", "ref", "highway", "length_m", "u", "v"]].to_csv(
                     audit / "unmapped_limited_access_segments.csv", index=False)
    un = snapped.loc[snapped.element_type.eq("unsnapped")]
    un.drop(columns="geometry").to_csv(config.PROCESSED_DIR / "crashes_unsnapped_audit.csv", index=False)
    quality = {"generated_at": datetime.now(timezone.utc).isoformat(), "validation": checks,
               "files": inventory, "radius_sensitivity": sensitivity.to_dict(orient="records"),
               "visual_sites": sites.to_dict(orient="records"),
               "visual_review_status": "Figures generated; inspect the paired windows before accepting a new data run.",
               "unsnapped": len(un), "source_graph_sha256": manifest["network"].get("graph_sha256")}
    (audit / "phase2a_qa.json").write_text(json.dumps(quality, indent=2))
    write_summary(quality)
    print(sensitivity.loc[sensitivity.year_group.eq("all")].to_string(index=False))
    print(f"Verified {len(inventory)} checksums, {len(checks)} invariants; rendered {len(sites)} sites")
    return quality


if __name__ == "__main__":
    run()
