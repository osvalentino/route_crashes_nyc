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
    # Widened Nov 20 (Phase 5 part 2): three bins per mode so each can reach ~67 routes at 200/mode.
    "walk": [(0.5, 1.5), (1.5, 3), (3, 5)],
    "bike": [(1, 4), (4, 8), (8, 20)],
    "drive": [(2, 8), (8, 15), (15, 40)],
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
                  max_attempts: int | None = None, existing: pd.DataFrame | None = None
                  ) -> tuple[pd.DataFrame, SampleStats]:
    """Draw and route reference pairs (see module docstring). Returns (new routes, stats).

    ``existing``: the current reference cohort (``mode``, ``length_km``, ``cache_key``). Its routes
    count toward the per-mode / per-bin targets and its pairs are never drawn again. The random
    stream is seeded with ``seed + len(existing)``, so a top-up that stops early (budget, quota,
    crash) replays the same draws from the ORS cache when it is re-run on the same cohort.
    """
    from sklearn.neighbors import KDTree

    get_routes = get_routes or routing.get_routes
    failures_path = failures_path or FAILURES_PATH
    failures = _load_failures(failures_path)
    existing = existing if existing is not None else pd.DataFrame(columns=["mode", "length_km", "cache_key"])
    rng = np.random.default_rng(seed + len(existing))
    xy = nodes[["x", "y"]].to_numpy()
    tree = KDTree(xy)
    counts = {m: {b: 0 for b in BINS[m]} for m in modes}
    for m, km in zip(existing["mode"], existing["length_km"]):
        b = bin_of(m, float(km)) if m in counts else None
        if b is not None:
            counts[m][b] += 1
    per_bin_target = {m: math.ceil(target_per_mode / len(BINS[m])) for m in modes}
    rows = []
    seen = set(existing["cache_key"].dropna())
    if "original_cache_key" in existing:
        seen |= set(existing["original_cache_key"].dropna())
    stats = SampleStats()
    max_attempts = max_attempts or 25 * target_per_mode * len(modes)
    start_requests = routing.request_count

    for _ in range(max_attempts):
        open_modes = [m for m in modes if sum(counts[m].values()) < target_per_mode]
        if not open_modes:
            stats.stop_reason = "target reached"
            break
        # Most under-filled (mode, bin) first, across all modes still below target.
        mode, (lo, hi) = min(((m, b) for m in open_modes for b in BINS[m]),
                             key=lambda mb: (counts[mb[0]][mb[1]] / per_bin_target[mb[0]], modes.index(mb[0]), mb[1]))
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
        wt = json.loads(row.get("waytypes_json") or "null")
        rs = score.to_dict(score.score_line(row["geometry_ll"], row["mode"], L, waytypes=wt))
        b = bin_of(row["mode"], float(row["length_km"]))
        binfo = ({"bin": bin_label(*b), "bin_lo": b[0], "bin_hi": b[1]} if b
                 else {"bin": None, "bin_lo": np.nan, "bin_hi": np.nan})
        recs.append({k: v for k, v in row.items() if k != "geometry_ll"} | binfo
                    | {"type_metadata_complete": type_metadata_complete(row["geometry_ll"], wt),
                       "in_reference_length_range": b is not None} | {"scoring_policy": score.route_types.POLICY_VERSION, "matching_context": L.data_version.get("matching_context", "none")} | flatten_score(rs)
                    | {"geometry": shape(row["geometry_ll"])})
    gdf = gpd.GeoDataFrame(recs, geometry="geometry", crs=config.CRS_LATLON).to_crs(config.CRS_ANALYSIS)
    gdf["eligible"] = reference_eligible(gdf)
    return gdf


def type_metadata_complete(geometry_ll: dict, waytypes) -> bool:
    """True when every original edge of the route has exactly one valid ORS waytype."""
    codes = score.route_types.edge_types(len(geometry_ll["coordinates"]), waytypes, unassigned=-1)
    return bool(len(codes) and np.all(codes >= 0))


def reference_eligible(ref: pd.DataFrame) -> pd.Series:
    """Reference-distribution eligibility (Phase 5 part 2, Nov 20).

    coverage_share >= 0.5, complete waytype intervals, and a length inside the mode's bins.
    The crash count is deliberately NOT used: requiring >= 5 crashes would keep short quiet routes
    out of the reference distribution and bias it upward. The 5-crash rule only decides whether a
    *user* route's percentile is shown (``score._fill_percentiles``).
    """
    ok = ref["coverage_share"].ge(score.LOW_DATA_COVERAGE)
    if "type_metadata_complete" in ref:
        ok &= ref["type_metadata_complete"].astype(bool)
    in_range = [bin_of(m, float(km)) is not None for m, km in zip(ref["mode"], ref["length_km"])]
    return ok & pd.Series(in_range, index=ref.index)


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
    if "matching_context" in ref and ref.matching_context.nunique(dropna=False) > 1:
        raise ValueError("Reference scoring contexts must match before pooling distributions")
    context = str(ref["matching_context"].iloc[0]) if len(ref) and "matching_context" in ref else "none"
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
                             "matching_context": context,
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


COHORT_COLS = ["route_id", "mode", "profile", "origin_node", "dest_node", "origin_lon", "origin_lat", "dest_lon",
               "dest_lat", "straight_km", "length_km", "duration_min", "cache_key", "waytypes_json"]
DAILY_LIMIT = 200


def load_cohort(path: Path | None = None) -> pd.DataFrame:
    """The current reference cohort (published file) as plain rows with ``geometry_ll`` (EPSG:4326)."""
    from shapely.geometry import mapping

    path = Path(path) if path else config.PUBLISHED_DIR / "reference_routes.parquet"
    if not path.exists():
        return pd.DataFrame(columns=COHORT_COLS + ["geometry_ll"])
    g = gpd.read_parquet(path)
    ll = g.to_crs(config.CRS_LATLON).geometry
    out = pd.DataFrame({c: g[c] if c in g else None for c in COHORT_COLS})
    if "original_cache_key" in g:
        out["original_cache_key"] = g["original_cache_key"]
    out["geometry_ll"] = [mapping(x) for x in ll]
    return out


def status_table(ref: pd.DataFrame) -> pd.DataFrame:
    """Routes and eligible routes per mode x bin (current BINS), plus out-of-range routes."""
    rows = []
    for mode, bins in BINS.items():
        g = ref[ref["mode"].eq(mode)]
        for lo, hi in bins:
            inb = g[[bin_of(mode, float(k)) == (lo, hi) for k in g["length_km"]]]
            rows.append({"mode": mode, "bin": bin_label(lo, hi), "routes": len(inb),
                         "target": math.ceil(TARGET_PER_MODE / len(bins)),
                         "eligible": int(inb["eligible"].sum()) if "eligible" in inb else None})
        out = g[[bin_of(mode, float(k)) is None for k in g["length_km"]]]
        if len(out):
            rows.append({"mode": mode, "bin": "outside bins", "routes": len(out), "target": 0, "eligible": 0})
    return pd.DataFrame(rows)


def estimate_days(ref: pd.DataFrame, routes_added: int, live_requests: int,
                  target_per_mode: int = TARGET_PER_MODE, reserve: int = QUOTA_RESERVE) -> dict:
    """Routes still needed and days of top-ups at (daily limit - reserve) requests per day."""
    needed = 0
    for mode in BINS:
        n = sum(bin_of(mode, float(k)) is not None for k in ref.loc[ref["mode"].eq(mode), "length_km"])
        needed += max(0, target_per_mode - n)
    yield_ = routes_added / live_requests if live_requests else 0.9
    per_day = (DAILY_LIMIT - reserve) * max(yield_, 0.1)
    return {"routes_needed": needed, "routes_per_request": round(yield_, 2),
            "estimated_days": math.ceil(needed / per_day) if needed else 0}


def topup(max_requests: int = 150, reserve: int = QUOTA_RESERVE, *, publish_tables: bool = True,
          target_per_mode: int = TARGET_PER_MODE, layers=None, get_routes=None, cohort: pd.DataFrame | None = None,
          nodes: pd.DataFrame | None = None, failures_path: Path | None = None, refresh_presets: bool = True) -> dict:
    """Daily top-up: sample new pairs toward ``target_per_mode`` (most under-filled bins first), then
    re-score the whole cohort offline, rebuild the percentile tables and (optionally) publish them.

    * Refuses to start (``status == "refused"``) when the last saved ORS quota for today is at or
      below ``reserve``; stops when ORS reports <= ``reserve`` left or after ``max_requests``.
    * ``max_requests=0`` is an offline rebuild (no network): re-score + rebuild + publish.
    * Publication requires one scoring policy and one matching context across the cohort and table,
      equal to the current layers' (``build_percentile_table`` raises otherwise).
    """
    cohort = load_cohort() if cohort is None else cohort
    saved = routing.saved_quota()
    if max_requests > 0 and saved.get("remaining") is not None and saved["remaining"] <= reserve:
        return {"status": "refused", "reason": f"ORS reports {saved['remaining']} requests left today "
                f"(reserve {reserve}); try after the daily reset.", "quota": saved}
    if saved and not routing.quota:
        routing.quota.update({k: v for k, v in saved.items() if k in ("limit", "remaining", "reset")})
    new = pd.DataFrame()
    stats = SampleStats(stop_reason="offline rebuild")
    if max_requests > 0:
        if nodes is None:
            nodes = candidate_nodes(gpd.read_parquet(score.LAYERS_DIR / "intersections.parquet"))
        new, stats = sample_routes(nodes, target_per_mode=target_per_mode, max_requests=max_requests,
                                   get_routes=get_routes, failures_path=failures_path,
                                   quota_reserve=reserve, existing=cohort)
    keep = [c for c in COHORT_COLS + ["original_cache_key", "geometry_ll"] if c in cohort or c in new]
    allr = pd.concat([cohort.reindex(columns=keep), new.reindex(columns=keep)], ignore_index=True)
    assert allr["route_id"].is_unique, "duplicate reference route ids"
    L = layers or score.get_layers()
    ref = score_references(allr, L)
    table = build_percentile_table(ref, target_per_mode)
    ctx = L.data_version.get("matching_context", "none")
    if len(ref) and not (ref["matching_context"].eq(ctx).all() and table["matching_context"].eq(ctx).all()
            and table["scoring_policy"].eq(score.route_types.POLICY_VERSION).all()):
        raise ValueError("Reference scoring policy/matching context differs from the current layers")
    ROUTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    ref.to_parquet(ROUTES_PATH, index=False)
    table.to_parquet(PERCENTILES_PATH, index=False)
    STATS_PATH.write_text(json.dumps(stats.as_dict() | {"ors_quota": dict(routing.quota)}, indent=1))
    published = publish() if publish_tables else []
    if publish_tables:
        score._PCT_TABLE = None
    presets_refreshed = False
    if publish_tables and refresh_presets:
        from . import presets
        presets_refreshed = presets.refresh_offline(layers=L)
    left = routing.quota.get("remaining")
    return {"status": "ok", "stop_reason": stats.stop_reason, "live_requests": stats.live_requests,
            "routes_added": len(new), "requests_left": left, "routes": ref, "table": table, "stats": stats,
            "status_table": status_table(ref), "published": [e["path"] for e in published],
            "presets_refreshed": presets_refreshed,
            **estimate_days(ref, len(new), stats.live_requests, target_per_mode, reserve)}


def print_status(out: dict) -> None:
    if out["status"] != "ok":
        print(f"Top-up refused: {out['reason']}")
        return
    print(f"Stop reason: {out['stop_reason']}. Live ORS requests: {out['live_requests']}; "
          f"routes added: {out['routes_added']}; ORS requests left today: {out['requests_left']}")
    print(out["status_table"].to_string(index=False))
    elig = out["routes"].groupby("mode")["eligible"].sum().astype(int).to_dict()
    print(f"Eligible references per mode: {elig}")
    print(f"Routes still needed for {TARGET_PER_MODE}/mode: {out['routes_needed']} "
          f"(~{out['estimated_days']} more day(s) of top-ups at {out['routes_per_request']} routes/request)")
    print(f"Published: {out['published'] or 'nothing'}; presets refreshed: {out['presets_refreshed']}")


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


def main(argv=None) -> None:
    import argparse

    p = argparse.ArgumentParser(description="Phase 4 reference routes (resumable; uses the versioned ORS cache).")
    sub = p.add_subparsers(dest="command", required=True)
    t = sub.add_parser("topup", help="sample new routes toward 200/mode, re-score all, rebuild and publish tables")
    t.add_argument("--max-requests", type=int, default=150)
    t.add_argument("--reserve", type=int, default=QUOTA_RESERVE)
    t.add_argument("--no-publish", action="store_true")
    r = sub.add_parser("rebuild", help="offline: re-score the cohort, rebuild and publish tables (no ORS)")
    r.add_argument("--no-publish", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.command == "topup":
        if a.max_requests <= 0:
            p.error("--max-requests must be positive (use `rebuild` for an offline rebuild)")
        out = topup(a.max_requests, a.reserve, publish_tables=not a.no_publish)
    else:
        out = topup(0, publish_tables=not a.no_publish)
    print_status(out)
    if out["status"] != "ok":
        raise SystemExit(2)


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
