"""OSM drive network for NYC (Phase 2a).

Pipeline: download (cached) -> project to EPSG:32618 -> consolidate complex
intersections (15 m, dead ends kept) -> undirected -> segments + intersections
GeoParquet layers.

Reproducibility: ``segment_id`` and ``node_id`` are stable only for one cached OSM
download (``data/raw/osm_drive_nyc.graphml`` + ``osm_drive_nyc.meta.json``). Always
reuse the cached graph; re-download only on purpose (``force=True``).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import requests

from . import collect, config, snap

log = logging.getLogger(__name__)

GRAPH_PATH = config.RAW_DIR / "osm_drive_nyc.graphml"
GRAPH_META_PATH = config.RAW_DIR / "osm_drive_nyc.meta.json"
SEGMENTS_PATH = config.PROCESSED_DIR / "segments.parquet"
INTERSECTIONS_PATH = config.PROCESSED_DIR / "intersections.parquet"

CONSOLIDATE_TOLERANCE_M = 15
EXTRA_WAY_TAGS = ["name", "ref", "highway", "oneway", "bridge", "tunnel", "service",
                  "alt_name", "official_name", "old_name"]

# Highest-ranking class wins when simplification/consolidation merged several.
HIGHWAY_RANK = [
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service", "road", "busway",
]


# --------------------------------------------------------------------------- #
# Download / cache
# --------------------------------------------------------------------------- #
def study_polygon():
    """Union of the five borough polygons *with water areas* (EPSG:4326).

    The shoreline-clipped polygons would cut every bridge span over water, so the
    water-included boundaries (the city limit, which stops at NJ and Westchester)
    are used for the download.
    """
    b = collect.fetch_borough_boundaries(water=True)
    return b.to_crs(config.CRS_LATLON).union_all()


def download_graph(force: bool = False):
    """Load the cached raw OSM drive graph, downloading it only if absent (or ``force``)."""
    import osmnx as ox

    if GRAPH_PATH.exists() and not force:
        log.info("Loading cached graph %s", GRAPH_PATH)
        return ox.io.load_graphml(GRAPH_PATH)
    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    ox.settings.cache_folder = str(config.RAW_DIR / "osmnx_http_cache")
    ox.settings.http_user_agent = "crashcommute/0.1 (https://github.com/osvalentino/route_crashes_nyc; academic research)"
    ox.settings.requests_timeout = 180
    ox.settings.overpass_url = os.environ.get("OVERPASS_URL", "https://overpass-api.de/api")
    log.info("Downloading OSM drive network from Overpass (this takes several minutes)")
    try:
        G = ox.graph.graph_from_polygon(study_polygon(), network_type="drive", simplify=True,
                                       retain_all=False, truncate_by_edge=True)
    except requests.RequestException as exc:
        raise RuntimeError(
            f"OSM download failed at {ox.settings.overpass_url}. Existing cached data was preserved. "
            "Retry when the service is available, set OVERPASS_URL to another API base URL, "
            "or obtain the team's osm_drive_nyc.graphml and matching metadata. "
            "Use python -m crashcommute.phase2a --prepare-inputs for crash-only outputs."
        ) from exc
    GRAPH_PATH.parent.mkdir(parents=True, exist_ok=True)
    ox.io.save_graphml(G, GRAPH_PATH)
    meta = {
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "osmnx_version": ox.__version__,
        "overpass_url": ox.settings.overpass_url,
        "network_type": "drive",
        "polygon": "union of NYC borough boundaries, water areas included (wh2p-dxnf)",
        "simplify": True,
        "retain_all": False,
        "truncate_by_edge": True,
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
    }
    GRAPH_META_PATH.write_text(json.dumps(meta, indent=2))
    return G


def graph_meta() -> dict:
    return json.loads(GRAPH_META_PATH.read_text()) if GRAPH_META_PATH.exists() else {}


# --------------------------------------------------------------------------- #
# Consolidation
# --------------------------------------------------------------------------- #
def edge_stats(G) -> dict:
    """Edge count and total edge length (km) from geometry (projected graph)."""
    import osmnx as ox

    edges = ox.convert.graph_to_gdfs(G, nodes=False)
    return {"nodes": G.number_of_nodes(), "edges": G.number_of_edges(),
            "length_km": float(edges.geometry.length.sum() / 1000)}


def consolidate(G_proj, tolerance: float = CONSOLIDATE_TOLERANCE_M, max_length_loss_pct: float = 1.0):
    """Merge complex intersections (``dead_ends=True``) and report before/after stats.

    Raises ``RuntimeError`` if total edge length drops by more than
    ``max_length_loss_pct`` percent, so a human can look before continuing.
    """
    import osmnx as ox

    before = edge_stats(G_proj)
    Gc = ox.simplification.consolidate_intersections(
        G_proj, tolerance=tolerance, rebuild_graph=True, dead_ends=True, reconnect_edges=True
    )
    after = edge_stats(Gc)
    loss_pct = 100 * (before["length_km"] - after["length_km"]) / before["length_km"]
    stats = {"before": before, "after": after, "length_change_pct": round(-loss_pct, 3),
             "tolerance_m": tolerance}
    log.info("Consolidation: %s", stats)
    if loss_pct > max_length_loss_pct:
        raise RuntimeError(
            f"Consolidation removed {loss_pct:.2f}% of edge length (> {max_length_loss_pct}%). "
            f"Stopping for review. Stats: {stats}"
        )
    return Gc, stats


# --------------------------------------------------------------------------- #
# Attribute helpers
# --------------------------------------------------------------------------- #
def as_list(value) -> list[str]:
    """OSM attributes can be a scalar, a list, or missing; always return list[str]."""
    if value is None:
        return []
    if isinstance(value, float) and np.isnan(value):
        return []
    if isinstance(value, (list, tuple, set, np.ndarray)):
        items = list(value)
    else:
        items = [value]
    out: list[str] = []
    for v in items:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        s = str(v)
        if s not in out:
            out.append(s)
    return out


def primary_highway(values: list[str]) -> str | None:
    """Highest-ranking highway class in HIGHWAY_RANK (unknown classes rank last)."""
    if not values:
        return None
    rank = {h: i for i, h in enumerate(HIGHWAY_RANK)}
    return sorted(values, key=lambda h: (rank.get(h, len(rank)), h))[0]


def _truthy_tag(values: list[str]) -> bool:
    return any(v.lower() not in ("no", "false", "0", "") for v in values)


def classify_edge_limited_access(highway: str | None, names: list[str]) -> tuple[bool, str | None]:
    """(is_limited_access, corridor) for one edge.

    - motorway / motorway_link: always limited-access.
    - trunk / trunk_link: only when a name is a named expressway or limited-access
      parkway (shared classifier); ordinary "Parkway" streets and service roads are not.
    - any class: named major bridges and tunnels from the shared list.
    """
    # A surface approach can have a bridge/highway alt_name. Do not let that
    # alias override the explicit surface name (e.g. Brooklyn Bridge Boulevard).
    if highway not in ("motorway", "motorway_link") and any(snap.is_surface_override(n) for n in names):
        return False, None
    hits = [snap.classify_limited_access(n) for n in names]
    hits = [h for h in hits if h is not None]
    corridor = hits[0][0] if hits else None
    if highway in ("motorway", "motorway_link"):
        return True, corridor
    if highway in ("trunk", "trunk_link") and hits:
        return True, corridor
    if any(kind in ("bridge", "tunnel") for _, kind in hits):
        return True, corridor
    return False, None


# --------------------------------------------------------------------------- #
# Layers
# --------------------------------------------------------------------------- #
def build_segments(Gu) -> gpd.GeoDataFrame:
    """One row per undirected edge with list attributes, normalized names and flags.

    ``segment_id``: edges sorted by (u, v, key) of the undirected consolidated graph,
    numbered 0..n-1. Stable only for one cached OSM download.
    """
    import osmnx as ox

    edges = ox.convert.graph_to_gdfs(Gu, nodes=False).reset_index()
    edges = edges.sort_values(["u", "v", "key"]).reset_index(drop=True)
    out = gpd.GeoDataFrame({"segment_id": np.arange(len(edges), dtype="int64")},
                           geometry=edges.geometry.values, crs=edges.crs)
    out["u"] = edges["u"].astype("int64").values
    out["v"] = edges["v"].astype("int64").values
    out["key"] = edges["key"].astype("int64").values
    out["length_m"] = out.geometry.length.round(2)
    for col in ["name", "ref", "highway", "alt_name", "official_name", "old_name", "service",
                "bridge", "tunnel", "oneway"]:
        out[f"{col}_list"] = edges[col].map(as_list).values if col in edges else [[] for _ in range(len(edges))]
    out["name"] = out["name_list"].map(lambda xs: "; ".join(xs) if xs else None)
    out["ref"] = out["ref_list"].map(lambda xs: "; ".join(xs) if xs else None)
    out["highway"] = out["highway_list"].map(primary_highway)
    out["bridge"] = out["bridge_list"].map(_truthy_tag)
    out["tunnel"] = out["tunnel_list"].map(_truthy_tag)
    all_names = out["name_list"] + out["alt_name_list"] + out["official_name_list"] + out["old_name_list"]
    out["name_norm"] = all_names.map(
        lambda xs: "|".join(sorted({n for n in (snap.normalize_name(x) for x in xs) if n})) or None
    )
    la = [classify_edge_limited_access(h, names) for h, names in zip(out["highway"], all_names)]
    out["is_limited_access"] = [a for a, _ in la]
    out["la_corridor"] = [c for _, c in la]
    keep = ["segment_id", "u", "v", "key", "length_m", "name", "name_list", "alt_name_list", "name_norm",
            "ref", "ref_list", "highway", "highway_list", "is_limited_access", "la_corridor", "bridge",
            "tunnel", "service_list", "oneway_list", "geometry"]
    return out[keep]


def build_intersections(Gu, segments: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """One row per consolidated node: street names of incident segments and degree."""
    import osmnx as ox

    nodes = ox.convert.graph_to_gdfs(Gu, edges=False)
    inc = pd.concat([segments[["u", "segment_id"]].rename(columns={"u": "node"}),
                     segments[["v", "segment_id"]].rename(columns={"v": "node"})])
    inc = inc.merge(segments[["segment_id", "name_list", "name_norm", "is_limited_access"]], on="segment_id")
    g = inc.groupby("node")
    names = g["name_list"].agg(lambda s: sorted({n for xs in s for n in xs}))
    norms = g["name_norm"].agg(lambda s: "|".join(sorted({n for x in s.dropna() for n in x.split("|")})) or None)
    n_seg = g["segment_id"].nunique()
    n_la = inc[inc["is_limited_access"]].groupby("node")["segment_id"].nunique()
    out = gpd.GeoDataFrame(
        {"node_id": nodes.index.astype("int64")}, geometry=nodes.geometry.values, crs=nodes.crs
    )
    out["street_names"] = out["node_id"].map(names).map(lambda x: x if isinstance(x, list) else [])
    out["street_names_norm"] = out["node_id"].map(norms)
    out["degree"] = out["node_id"].map(dict(Gu.degree())).astype("int64")
    out["n_segments"] = out["node_id"].map(n_seg).fillna(0).astype("int64")
    out["n_limited_access_segments"] = out["node_id"].map(n_la).fillna(0).astype("int64")
    out["all_limited_access"] = (out["n_segments"] > 0) & (out["n_limited_access_segments"] == out["n_segments"])
    if "osmid_original" in nodes:
        out["osmid_original"] = nodes["osmid_original"].map(lambda x: [int(i) for i in as_list(x)]).values
    return out


def trunk_name_review(segments: gpd.GeoDataFrame) -> pd.DataFrame:
    """Every distinct name on trunk/trunk_link segments with its classification."""
    t = segments[segments["highway"].isin(["trunk", "trunk_link"])]
    rows = []
    for names, la, corr, length in zip(t["name_list"], t["is_limited_access"], t["la_corridor"], t["length_m"]):
        for n in as_list(names) or ["(no name)"]:
            rows.append({"name": n, "is_limited_access": la, "corridor": corr, "length_m": length})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return (df.groupby(["name", "is_limited_access"], dropna=False)
            .agg(corridor=("corridor", "first"), segments=("length_m", "size"),
                 km=("length_m", lambda x: round(x.sum() / 1000, 2)))
            .reset_index().sort_values(["is_limited_access", "km"], ascending=[False, False]))


def build_network(force_download: bool = False, write: bool = True) -> dict:
    """Download/load, project, consolidate, undirect, and write the two layers."""
    import osmnx as ox

    G = download_graph(force=force_download)
    G_proj = ox.projection.project_graph(G, to_crs=config.CRS_ANALYSIS)
    Gc, stats = consolidate(G_proj)
    Gu = ox.convert.to_undirected(Gc)
    stats["undirected"] = edge_stats(Gu)
    segments = build_segments(Gu)
    intersections = build_intersections(Gu, segments)
    if write:
        SEGMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        segments.to_parquet(SEGMENTS_PATH, index=False)
        intersections.to_parquet(INTERSECTIONS_PATH, index=False)
    return {"G_proj": G_proj, "Gc": Gc, "Gu": Gu, "segments": segments,
            "intersections": intersections, "stats": stats, "meta": graph_meta()}


def load_layers() -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    return gpd.read_parquet(SEGMENTS_PATH), gpd.read_parquet(INTERSECTIONS_PATH)


# --------------------------------------------------------------------------- #
# Spot-check plot
# --------------------------------------------------------------------------- #
def _point_utm(lat: float, lon: float):
    return gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs=config.CRS_LATLON).to_crs(config.CRS_ANALYSIS).iloc[0]


def plot_consolidation_check(ax, res: dict, lat: float, lon: float, radius: float = 160) -> None:
    """Original OSM nodes/edges (grey) vs consolidated nodes (orange) and segments (blue)."""
    import osmnx as ox

    from .viz import CONTEXT, S1, S2, SURFACE, map_axes

    p = _point_utm(lat, lon)
    box = p.buffer(radius).envelope
    n0, e0 = ox.convert.graph_to_gdfs(res["G_proj"])
    e0 = e0[e0.intersects(box)]
    n0 = n0[n0.within(box)]
    segs = res["segments"][res["segments"].intersects(box)]
    nodes = res["intersections"][res["intersections"].within(box)]
    e0.plot(ax=ax, color=CONTEXT, lw=4, alpha=0.6)
    segs.plot(ax=ax, color=S1, lw=1.2)
    n0.plot(ax=ax, color="#7d7c78", markersize=10, zorder=3)
    nodes.plot(ax=ax, color=S2, markersize=60, edgecolor=SURFACE, lw=1, zorder=4)
    ax.set_xlim(box.bounds[0], box.bounds[2]); ax.set_ylim(box.bounds[1], box.bounds[3])
    map_axes(ax)
    ax.text(0.01, 0.01, f"{len(n0)} OSM nodes → {len(nodes)} consolidated", transform=ax.transAxes,
            fontsize=9, color="#52514e")
