"""Phase 4: reference routes, percentile tables and the low-data threshold.

Reference routes are ordinary ORS routes between random intersections, scored with the same
``score.score_line`` as user routes. Their per-mode, per-length-bin distributions turn a
user route's crashes per km into a percentile.

Sampling (``sample_routes``):
* Origins are random intersections from ``data/published/intersections.parquet`` (nodes that
  touch only limited-access roads excluded), drawn with a fixed seed.
* For each attempt the least-filled mode and its least-filled length bin are chosen; a
  destination is drawn at a straight-line distance of (uniform bin length) / 1.3, within ±15%.
* Routes are requested with ``routing.get_routes(..., alternatives=False)`` (cached, so a pair is
  only ever requested once) and binned by the *actual* ORS length. Unroutable pairs are kept in
  a negative cache; routes outside every bin are discarded (but stay in the ORS cache).
* The run is deterministic and resumable: re-running replays earlier attempts from the caches
  and only requests new pairs. It stops cleanly at the request budget, when ORS reports the
  daily quota is (nearly) used up, or when the per-mode target is reached.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import shape

from . import config, routing, score

log = logging.getLogger(__name__)

BINS = {  # ORS route length (km); lower bound inclusive, upper exclusive (last bin inclusive)
    "walk": [(0.5, 1), (1, 2), (2, 3), (3, 5)],
    "bike": [(1, 3), (3, 5), (5, 8), (8, 12), (12, 20)],
    "drive": [(2, 5), (5, 10), (10, 15), (15, 25), (25, 40)],
}
DETOUR = 1.3                 # route length / straight-line distance used to aim at a bin
RING = 0.15                  # destination annulus: straight-line target ± 15%
TARGET_PER_MODE = 200        # while the ORS key allows 200 requests/day (see CLAUDE.md)
SEED = 5500
QUOTA_RESERVE = 25           # stop sampling when ORS reports fewer than this many requests left
MIN_ELIGIBLE = 50            # merge bins with fewer eligible reference routes
FAILURES_PATH = config.RAW_DIR / "reference_failures.json"
ROUTES_PATH = config.PROCESSED_DIR / "reference_routes.parquet"
PERCENTILES_NAME = "reference_percentiles.parquet"
PERCENTILES_PATH = config.PROCESSED_DIR / PERCENTILES_NAME

_TO_UTM = Transformer.from_crs(config.CRS_LATLON, config.CRS_ANALYSIS, always_xy=True)


def bin_label(lo: float, hi: float) -> str:
    return f"{lo:g}-{hi:g} km"


def bin_of(mode: str, length_km: float):
    """(lo, hi) bin containing ``length_km`` for ``mode``, or None."""
    bins = BINS[mode]
    for i, (lo, hi) in enumerate(bins):
        last = i == len(bins) - 1
        if lo <= length_km < hi or (last and length_km == hi):
            return (lo, hi)
    return None


@dataclass
class SampleStats:
    attempts: int = 0
    live_requests: int = 0
    cached_routes: int = 0
    unroutable: int = 0
    known_failures: int = 0
    outside_bins: int = 0
    no_destination: int = 0
    stop_reason: str = ""
    per_bin: dict = field(default_factory=dict)

    def as_dict(self):
        return self.__dict__ | {"per_bin": {f"{m} {b}": n for (m, b), n in sorted(self.per_bin.items())}}


def candidate_nodes(intersections: gpd.GeoDataFrame) -> pd.DataFrame:
    """Origins/destinations: intersections not touching only limited-access roads (lon/lat + UTM)."""
    n = intersections[~intersections["all_limited_access"].astype(bool)].copy()
    n = n.to_crs(config.CRS_ANALYSIS) if n.crs and n.crs.to_epsg() != 32618 else n
    ll = n.to_crs(config.CRS_LATLON)
    return pd.DataFrame({"node_id": n["node_id"].to_numpy(), "x": n.geometry.x.to_numpy(), "y": n.geometry.y.to_numpy(),
                         "lon": ll.geometry.x.to_numpy(), "lat": ll.geometry.y.to_numpy()}).sort_values("node_id",
                                                                                                    ignore_index=True)


def _load_failures(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save_failures(path: Path, failures: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(failures, indent=1, sort_keys=True))


def sample_routes(nodes: pd.DataFrame, target_per_mode: int = TARGET_PER_MODE, max_requests: int = 160,
                  seed: int = SEED, modes=("walk", "bike", "drive"), get_routes=None,
                  failures_path: Path | None = None, quota_reserve: int = QUOTA_RESERVE,
                  max_attempts: int | None = None) -> tuple[pd.DataFrame, SampleStats]:
    """Draw and route reference pairs (see module docstring). Returns (routes, stats)."""
    from sklearn.neighbors import KDTree

    get_routes = get_routes or routing.get_routes
    failures_path = failures_path or FAILURES_PATH
    failures = _load_failures(failures_path)
    rng = np.random.default_rng(seed)
    xy = nodes[["x", "y"]].to_numpy()
    tree = KDTree(xy)
    counts = {m: {b: 0 for b in BINS[m]} for m in modes}
    per_bin_target = {m: math.ceil(target_per_mode / len(BINS[m])) for m in modes}
    rows, seen = [], set()
    stats = SampleStats()
    max_attempts = max_attempts or 25 * target_per_mode * len(modes)
    start_requests = routing.request_count

    for _ in range(max_attempts):
        open_modes = [m for m in modes if sum(counts[m].values()) < target_per_mode]
        if not open_modes:
            stats.stop_reason = "target reached"
            break
        mode = min(open_modes, key=lambda m: (sum(counts[m].values()) / target_per_mode, modes.index(m)))
        lo, hi = min(BINS[mode], key=lambda b: (counts[mode][b] / per_bin_target[mode], b))
        stats.attempts += 1
        straight_m = rng.uniform(lo, hi) / DETOUR * 1000
        i = int(rng.integers(len(nodes)))
        ring = tree.query_radius(xy[i:i + 1], r=straight_m * (1 + RING))[0]
        d = np.hypot(*(xy[ring] - xy[i]).T)
        ring = ring[d >= straight_m * (1 - RING)]
        if len(ring) == 0:
            stats.no_destination += 1
            continue
        j = int(ring[rng.integers(len(ring))])
        o = (float(nodes.lon[i]), float(nodes.lat[i]))
        dst = (float(nodes.lon[j]), float(nodes.lat[j]))
        key = routing.cache_key(routing.PROFILES[mode], o, dst, False)
        if key in failures:
            stats.known_failures += 1
            continue
        cached = routing.cache_path(key).exists()
        if not cached:
            if routing.request_count - start_requests >= max_requests:
                stats.stop_reason = f"request budget ({max_requests}) reached"
                break
            if routing.quota.get("remaining") is not None and routing.quota["remaining"] <= quota_reserve:
                stats.stop_reason = f"ORS quota reserve reached ({routing.quota['remaining']} left today)"
                break
        try:
            routes = get_routes(o, dst, mode, alternatives=False)
        except routing.RoutingError as exc:
            if exc.code == "unroutable":
                stats.unroutable += 1
                failures[key] = exc.detail or exc.code
                _save_failures(failures_path, failures)
                continue
            stats.stop_reason = f"{exc.code}: {exc.detail}"
            break
        stats.cached_routes += int(routes[0].from_cache)
        r = routes[0]
        b = bin_of(mode, r.distance_km)
        if b is None:
            stats.outside_bins += 1
            continue
        if key in seen:
            continue
        seen.add(key)
        counts[mode][b] += 1
        rows.append({"route_id": hashlib.sha1(key.encode()).hexdigest()[:12], "mode": mode,
                     "profile": routing.PROFILES[mode], "bin": bin_label(*b), "bin_lo": b[0], "bin_hi": b[1],
                     "origin_node": int(nodes.node_id[i]), "dest_node": int(nodes.node_id[j]),
                     "origin_lon": o[0], "origin_lat": o[1], "dest_lon": dst[0], "dest_lat": dst[1],
                     "straight_km": round(float(np.hypot(*(xy[j] - xy[i]))) / 1000, 3),
                     "length_km": round(r.distance_km, 3), "duration_min": r.duration_min,
                     "geometry_ll": r.geometry, "waytypes_json": json.dumps(r.waytypes), "cache_key": key})
        if stats.attempts % 25 == 0:
            log.info("attempts %d, live requests %d, routes %s", stats.attempts,
                     routing.request_count - start_requests, {m: sum(c.values()) for m, c in counts.items()})
    else:
        stats.stop_reason = stats.stop_reason or "max attempts"
    stats.live_requests = routing.request_count - start_requests
    stats.per_bin = {(m, bin_label(*b)): n for m in modes for b, n in counts[m].items()}
    return pd.DataFrame(rows), stats


# --------------------------------------------------------------------------- #
# Scoring and tables
# --------------------------------------------------------------------------- #
SCORE_FIELDS = ["coverage_share", "covered_km", "surface_km", "limited_access_km"]


def flatten_score(rs: dict) -> dict:
    """RouteScore dict -> flat columns for the reference table."""
    cov, met, cr, pe = rs["coverage"], rs["metrics"], rs["crashes"], rs["people"]
    out = {k: cov[k] for k in SCORE_FIELDS}
    out.update({f"not_covered_{k}_km": v for k, v in cov["not_covered_km"].items()})
    out.update({"crashes_per_km": met["crashes_per_km"], "injury_fatal_per_km": met["injury_fatal_per_km"],
                "persons_injured_per_km": met["persons_injured_per_km"],
                "persons_killed_per_km": met["persons_killed_per_km"],
                "crashes_total": cr["total"], "crashes_injury": cr["injury"], "crashes_fatal": cr["fatal"],
                "all_crashes": cr["all_crashes"], **{f"people_{k}": v for k, v in pe.items()},
                "hourly_total": rs["hourly"]["total"], "n_segments": len(rs["matched"]["segment_ids"]),
                "n_intersections": len(rs["matched"]["intersection_ids"]),
                "hotspot_ids": ",".join(h["hotspot_id"] for h in rs["hotspots"]),
                "corridors": json.dumps(rs["matched"]["corridors"]),
                "low_data": rs["low_data"], "low_data_reasons": " | ".join(rs["low_data_reasons"])})
    return out


def score_references(routes: pd.DataFrame, layers=None) -> gpd.GeoDataFrame:
    """Score every reference route with score.score_line (the only scorer)."""
    L = layers or score.get_layers()
    recs = []
    for row in routes.to_dict("records"):
        rs = score.to_dict(score.score_line(row["geometry_ll"], row["mode"], L,
                          waytypes=json.loads(row.get("waytypes_json") or "null")))
        recs.append({k: v for k, v in row.items() if k != "geometry_ll"} | {"scoring_policy": score.route_types.POLICY_VERSION, "matching_context": L.data_version.get("matching_context", "none")} | flatten_score(rs)
                    | {"geometry": shape(row["geometry_ll"])})
    gdf = gpd.GeoDataFrame(recs, geometry="geometry", crs=config.CRS_LATLON).to_crs(config.CRS_ANALYSIS)
    gdf["eligible"] = gdf["coverage_share"].ge(score.LOW_DATA_COVERAGE) & ~gdf["low_data"].astype(bool)
    return gdf


def threshold_table(ref: pd.DataFrame, candidates=(1, 3, 5, 10)) -> pd.DataFrame:
    """How many reference routes each candidate minimum crash count would flag, per mode."""
    rows = []
    covered = ref["coverage_share"].ge(score.LOW_DATA_COVERAGE)
    for mode, g in ref[covered].groupby("mode"):
        for t in candidates:
            flagged = g["crashes_total"].lt(t)
            rows.append({"mode": mode, "min_crashes": t, "routes_with_coverage": len(g),
                         "flagged": int(flagged.sum()), "flagged_pct": round(100 * flagged.mean(), 1),
                         "rel_error_at_threshold": round(1 / math.sqrt(t), 2)})
    return pd.DataFrame(rows)


def merge_bins(counts: list[tuple[tuple[float, float], int]], min_n: int = MIN_ELIGIBLE):
    """Merge adjacent length bins until each has >= min_n eligible routes (or one bin is left).

    Rule: repeatedly take the bin with the fewest eligible routes (ties: the shorter bin) and
    merge it with whichever adjacent bin has fewer eligible routes (ties: the shorter neighbour).
    Returns a list of (lo, hi, n, [source bins]).
    """
    groups = [[lo, hi, n, [bin_label(lo, hi)]] for (lo, hi), n in counts]
    while len(groups) > 1 and min(g[2] for g in groups) < min_n:
        k = min(range(len(groups)), key=lambda i: (groups[i][2], i))
        if k == 0:
            nb = 1
        elif k == len(groups) - 1:
            nb = k - 1
        else:
            nb = k - 1 if groups[k - 1][2] <= groups[k + 1][2] else k + 1
        a, b = sorted((k, nb))
        groups[a] = [groups[a][0], groups[b][1], groups[a][2] + groups[b][2], groups[a][3] + groups[b][3]]
        del groups[b]
    return [tuple(g) for g in groups]


def build_percentile_table(ref: pd.DataFrame, target_per_mode: int = TARGET_PER_MODE,
                           min_n: int = MIN_ELIGIBLE) -> pd.DataFrame:
    """One row per (mode, merged bin, metric): n_eligible and quantiles 0..100 (101 values)."""
    if "scoring_policy" not in ref or not ref.scoring_policy.eq(score.route_types.POLICY_VERSION).all():
        raise ValueError("Re-score references with the current policy before building percentiles")
    if "matching_context" in ref and ref.matching_context.nunique(dropna=False)!=1:
        raise ValueError("Reference scoring contexts must match before pooling distributions")
    rows = []
    for mode in BINS:
        g = ref[ref["mode"].eq(mode)]
        elig = g[g["eligible"].astype(bool)]
        counts = [((lo, hi), int(elig["bin_lo"].eq(lo).sum())) for lo, hi in BINS[mode]]
        for lo, hi, n, sources in merge_bins(counts, min_n):
            in_bin = elig[(elig["bin_lo"] >= lo) & (elig["bin_hi"] <= hi)]
            for metric, col in (("primary", "crashes_per_km"), ("injury_fatal", "injury_fatal_per_km")):
                vals = in_bin[col].dropna().to_numpy(dtype=float)
                q = np.quantile(vals, np.linspace(0, 1, 101)).round(4).tolist() if len(vals) >= score.MIN_REFERENCE_ROUTES else []
                rows.append({"mode": mode, "bin": bin_label(lo, hi), "bin_lo": lo, "bin_hi": hi,
                             "source_bins": ",".join(sources), "merged": len(sources) > 1, "metric": metric,
                             "n_eligible": int(len(vals)), "n_routes_mode": int(len(g)),
                             "comparison_available": bool(len(vals) >= score.MIN_REFERENCE_ROUTES),
                             "min_reference_routes": score.MIN_REFERENCE_ROUTES,
                             "target_per_mode": target_per_mode,
                             "scoring_policy": score.route_types.POLICY_VERSION,
                             "matching_context": str(g.matching_context.iloc[0]) if len(g) and "matching_context" in g else "none",
                             "provisional": bool(len(g) < target_per_mode or len(vals) < min_n),
                             "quantiles": q})
    return pd.DataFrame(rows)


def midrank_percentile(value: float, quantiles) -> float | None:
    """Mid-rank percentile of ``value`` against a quantile vector (ties count half)."""
    q = np.asarray(quantiles, dtype=float)
    if value is None or not len(q) or not np.isfinite(value):
        return None
    below = float((q < value).sum())
    equal = float((q == value).sum())
    return round(100 * (below + equal / 2) / len(q), 1)


# --------------------------------------------------------------------------- #
# Run / publish
# --------------------------------------------------------------------------- #
STATS_PATH = config.PROCESSED_DIR / "reference_sampling_stats.json"


def run(target_per_mode: int = TARGET_PER_MODE, max_requests: int = 160, quota_reserve: int = QUOTA_RESERVE,
        layers=None, build_tables: bool = True) -> dict:
    """Sample (resumable), score, and write reference_routes (+ percentile table) to data/processed/."""
    L = layers or score.get_layers()
    inter = gpd.read_parquet(score.LAYERS_DIR / "intersections.parquet")
    nodes = candidate_nodes(inter)
    routes, stats = sample_routes(nodes, target_per_mode=target_per_mode, max_requests=max_requests,
                                  quota_reserve=quota_reserve)
    ref = score_references(routes, L) if len(routes) else gpd.GeoDataFrame()
    ROUTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    if len(ref):
        ref.to_parquet(ROUTES_PATH, index=False)
    STATS_PATH.write_text(json.dumps(stats.as_dict() | {"ors_quota": dict(routing.quota)}, indent=1))
    out = {"routes": ref, "stats": stats}
    if build_tables and len(ref):
        table = build_percentile_table(ref, target_per_mode)
        table.to_parquet(PERCENTILES_PATH, index=False)
        out["table"] = table
    return out


def publish(paths=(PERCENTILES_PATH, ROUTES_PATH), size_limit_mb: float = 50.0) -> list[dict]:
    """Copy outputs to data/published/ and add/replace their manifest entries (checksum, rows)."""
    import shutil
    from datetime import datetime, timezone

    pub = config.PUBLISHED_DIR
    man_path = pub / "manifest.json"
    man = json.loads(man_path.read_text())
    done = []
    for src in paths:
        src = Path(src)
        if not src.exists():
            continue
        size = src.stat().st_size
        if size > size_limit_mb * 1024 * 1024:
            log.warning("%s is %.1f MB (> %s MB): not published", src.name, size / 1e6, size_limit_mb)
            continue
        dst = pub / src.name
        shutil.copyfile(src, dst)
        rows = len(pd.read_parquet(dst))
        entry = {"path": f"data/published/{src.name}", "source_path": f"data/processed/{src.name}",
                 "source_manifest": "data/reports/reference_routes_report.md", "bytes": size, "rows": rows,
                 "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
                 "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "phase": "4",
                 "scoring_policy": score.route_types.POLICY_VERSION,
                 "source_sha256": {name: hashlib.sha256((config.ROOT / "src/crashcommute" / name).read_bytes()).hexdigest()
                                   for name in ("score.py", "route_types.py", "reference.py", "routing.py", "footway_links.py", "sidewalk_audit.py")}}
        man["files"] = [f for f in man["files"] if f["path"] != entry["path"]] + [entry]
        done.append(entry)
    man_path.write_text(json.dumps(man, indent=2) + "\n")
    return done


def main() -> None:
    import argparse

    p = argparse.ArgumentParser(description="Phase 4 reference routes (resumable; uses the ORS cache).")
    p.add_argument("--target", type=int, default=TARGET_PER_MODE)
    p.add_argument("--max-requests", type=int, default=160)
    p.add_argument("--reserve", type=int, default=QUOTA_RESERVE)
    p.add_argument("--publish", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    out = run(a.target, a.max_requests, a.reserve)
    print(json.dumps(out["stats"].as_dict(), indent=1))
    if a.publish:
        print(json.dumps(publish(), indent=1))


if __name__ == "__main__":
    main()


REPORT_PATH = config.REPORTS_DIR / "reference_routes_report.md"


def counts_table(ref: pd.DataFrame) -> pd.DataFrame:
    """Routes and eligible routes per mode x bin, plus coverage / low-data exclusions."""
    g = ref.groupby(["mode", "bin_lo", "bin"], sort=True)
    t = g.agg(routes=("route_id", "size"),
              coverage_ok=("coverage_share", lambda s: int((s >= score.LOW_DATA_COVERAGE).sum())),
              eligible=("eligible", "sum")).reset_index().drop(columns="bin_lo")
    t["eligible"] = t["eligible"].astype(int)
    return t


def write_report(parts: dict) -> Path:
    """Write data/reports/reference_routes_report.md from precomputed tables (see notebook 06)."""
    from datetime import datetime, timezone

    from .report import _md

    s = parts["stats"]
    lines = [
        "# Phase 4: reference routes, percentiles and the low-data threshold",
        "",
        f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} (notebook 06). "
        f"Reference routes: ORS primary routes between random intersections (seed {SEED}), scored with "
        "`score.score_line`. Counts are recorded crashes, not personal risk.",
        "",
        f"**Status: provisional.** Target {parts['target']} routes per mode while the ORS key allows 200 "
        f"requests/day; top up daily with `python -m crashcommute.reference` (resumable, cached).",
        "",
        "## Sampling",
        "",
        _md(pd.DataFrame([{k: v for k, v in s.items() if k != "per_bin"}])),
        "",
        "## Routes and eligible routes per mode and length bin",
        "",
        "Eligible = `coverage_share >= 0.5` and not `low_data` (which includes the crash-count rule below).",
        "",
        _md(parts["counts"]),
        "",
        "## Low-data crash-count threshold",
        "",
        "Share of reference routes with coverage >= 0.5 that each candidate minimum primary-mode crash count "
        "would flag (Poisson relative error of a count n is about 1/sqrt(n)):",
        "",
        _md(parts["threshold_table"]),
        "",
        parts["threshold_text"],
        "",
        "## Percentile table (merged bins)",
        "",
        _md(parts["table_summary"]),
        "",
        parts.get("merge_text", ""),
        "",
        "## Sanity routes (live `score_route`)",
        "",
        _md(parts["sanity"]),
        "",
        "## Popular places (GeoSearch)",
        "",
        _md(parts["places"]),
        "",
        "## Findings and caveats",
        "",
        *[f"- {x}" for x in parts.get("findings", [])],
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines))
    return REPORT_PATH


def rescore(row, layers=None) -> dict:
    """Re-score one stored reference route (for maps): GeoJSON EPSG:4326 -> score_line dict."""
    from shapely.geometry import mapping

    geom = gpd.GeoSeries([row.geometry], crs=config.CRS_ANALYSIS).to_crs(config.CRS_LATLON).iloc[0]
    return score.to_dict(score.score_line(mapping(geom), row.mode, layers or score.get_layers(),
                      waytypes=json.loads(getattr(row, "waytypes_json", "null") or "null")))


def extremes(ref: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """n highest and n lowest crashes_per_km among eligible routes per mode."""
    parts = []
    for mode, g in ref[ref["eligible"].astype(bool)].groupby("mode"):
        g = g.sort_values("crashes_per_km")
        parts += [g.tail(n).assign(rank_group="highest"), g.head(n).assign(rank_group="lowest")]
    return pd.concat(parts)
