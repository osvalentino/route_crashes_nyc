"""Phase 4 reference routes and percentiles (mocked router; no live API calls)."""
import json

import numpy as np
import pandas as pd
import pytest

from crashcommute import reference, routing, score


# --------------------------------------------------------------------------- #
# Bins, merging and percentiles
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mode,km,expected", [  # bins widened Nov 20 (three per mode)
    ("walk", 0.49, None), ("walk", 0.5, (0.5, 1.5)), ("walk", 1.5, (1.5, 3)), ("walk", 5.0, (3, 5)),
    ("walk", 5.01, None), ("bike", 3.99, (1, 4)), ("bike", 12.0, (8, 20)), ("drive", 1.9, None),
    ("drive", 8.0, (8, 15)), ("drive", 40.0, (15, 40)),
])
def test_bin_of(mode, km, expected):
    assert reference.bin_of(mode, km) == expected


def test_merge_bins_rule():
    counts = [((0.5, 1), 60), ((1, 2), 10), ((2, 3), 70), ((3, 5), 55)]
    out = reference.merge_bins(counts, min_n=50)
    # (1,2) has 10: neighbours 60 (left) and 70 (right) -> merge with the smaller, the left one
    assert out == [(0.5, 2, 70, ["0.5-1 km", "1-2 km"]), (2, 3, 70, ["2-3 km"]), (3, 5, 55, ["3-5 km"])]
    # everything small collapses to one bin, even if it stays below min_n
    tiny = reference.merge_bins([((1, 3), 5), ((3, 5), 4), ((5, 8), 3)], min_n=50)
    assert len(tiny) == 1 and tiny[0][:3] == (1, 8, 12)
    assert reference.merge_bins([((1, 3), 80)], 50) == [(1, 3, 80, ["1-3 km"])]


def test_midrank_percentile_with_ties_and_empty():
    q = [0.0] * 51 + list(np.linspace(1, 10, 50))       # half the distribution is exactly zero
    assert reference.midrank_percentile(0.0, q) == pytest.approx(100 * 25.5 / 101, abs=0.1)
    assert reference.midrank_percentile(100.0, q) == 100.0
    assert reference.midrank_percentile(-1.0, q) == 0.0
    assert reference.midrank_percentile(5.0, []) is None
    assert reference.midrank_percentile(None, q) is None


def _ref_table():
    rows = []
    for mode, lo, hi in [("walk", 0.5, 2), ("walk", 2, 5)]:
        for metric in ("primary", "injury_fatal"):
            rows.append({"mode": mode, "bin": reference.bin_label(lo, hi), "bin_lo": lo, "bin_hi": hi,
                         "scoring_policy": score.route_types.POLICY_VERSION, "metric": metric, "n_eligible": 60, "provisional": True,
                         "quantiles": list(np.linspace(0, 100, 101))})
    rows.append({"mode": "bike", "bin": "1-3 km", "bin_lo": 1, "bin_hi": 3, "metric": "primary", "n_eligible": 0,
                 "provisional": True, "quantiles": []})
    return pd.DataFrame(rows)


def test_percentile_of_uses_the_right_bin_and_handles_missing():
    t = _ref_table()
    assert score.percentile_of(25.0, "walk", 1.2, "primary", t) == pytest.approx(25.2, abs=0.6)
    assert score.percentile_row("walk", 4.0, "primary", t)["bin"] == "2-5 km"
    assert score.percentile_row("walk", 5.0, "primary", t)["bin"] == "2-5 km"      # top edge inclusive
    assert score.percentile_of(10.0, "walk", 7.0, "primary", t) is None            # no bin for 7 km
    assert score.percentile_of(10.0, "bike", 2.0, "primary", t) is None            # empty bin
    assert score.percentile_of(10.0, "drive", 5.0, "primary", t) is None           # no rows at all


def test_build_percentile_table_merges_and_flags(monkeypatch):
    # merge rule exercised on the original four walking bins
    monkeypatch.setitem(reference.BINS, "walk", [(0.5, 1), (1, 2), (2, 3), (3, 5)])
    rng = np.random.default_rng(0)
    recs = []
    for lo, hi, n in [(0.5, 1, 70), (1, 2, 20), (2, 3, 60), (3, 5, 0)]:
        for _ in range(n):
            recs.append({"mode": "walk", "bin_lo": lo, "bin_hi": hi, "length_km": (lo + hi) / 2,
                         "scoring_policy": score.route_types.POLICY_VERSION, "eligible": True, "crashes_per_km": float(rng.integers(1, 30)),
                         "injury_fatal_per_km": float(rng.integers(1, 30))})
    ref = pd.DataFrame(recs)
    t = reference.build_percentile_table(ref, target_per_mode=200)
    walk = t[t["mode"].eq("walk") & t["metric"].eq("primary")]
    # 3-5 km (0) merges into 2-3 km (-> 60); then 1-2 km (20) joins its smaller neighbour (60, not 70)
    assert walk["bin"].tolist() == ["0.5-1 km", "1-5 km"]
    assert walk["n_eligible"].tolist() == [70, 80] and walk["merged"].tolist() == [False, True]
    assert all(len(q) == 101 for q in walk["quantiles"]) and walk["provisional"].all()   # 150 < 200 target
    assert walk["source_bins"].tolist() == ["0.5-1 km", "1-2 km,2-3 km,3-5 km"]
    assert t[t["mode"].eq("drive")]["n_eligible"].eq(0).all()


# --------------------------------------------------------------------------- #
# Sampling with a mocked router
# --------------------------------------------------------------------------- #
@pytest.fixture
def grid_nodes():
    xs, ys = np.meshgrid(np.arange(0, 42000, 700.0), np.arange(0, 42000, 700.0))
    x, y = 560000 + xs.ravel(), 4480000 + ys.ravel()
    from pyproj import Transformer
    lon, lat = Transformer.from_crs(32618, 4326, always_xy=True).transform(x, y)
    return pd.DataFrame({"node_id": np.arange(len(x)), "x": x, "y": y, "lon": lon, "lat": lat})


@pytest.fixture
def fake_router(tmp_path, monkeypatch):
    monkeypatch.setattr(routing, "CACHE_DIR", tmp_path / "ors")
    monkeypatch.setattr(routing, "quota", {})
    from pyproj import Transformer
    to_utm = Transformer.from_crs(4326, 32618, always_xy=True)
    state = {"unroutable_every": 0, "calls": 0}

    def get_routes(o, d, mode, alternatives=False):
        key = routing.cache_key(routing.PROFILES[mode], o, d, alternatives)
        path = routing.cache_path(key)
        cached = path.exists()
        if not cached:
            routing.request_count += 1
            state["calls"] += 1
            if state["unroutable_every"] and state["calls"] % state["unroutable_every"] == 0:
                raise routing.RoutingError("unroutable", "No route", detail="ORS 2010")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        (x0, y0), (x1, y1) = to_utm.transform(*o), to_utm.transform(*d)
        km = float(np.hypot(x1 - x0, y1 - y0)) / 1000 * 1.3
        geom = {"type": "LineString", "coordinates": [list(o), list(d)]}
        return [routing.Route(0, routing.PROFILES[mode], geom, km, km * 10, cached)]

    return get_routes, state


def test_sampling_fills_bins_by_actual_length(grid_nodes, fake_router, tmp_path):
    get_routes, _ = fake_router
    routes, stats = reference.sample_routes(grid_nodes, target_per_mode=10, max_requests=1000, get_routes=get_routes,
                                            failures_path=tmp_path / "f.json")
    assert stats.stop_reason == "target reached"
    assert routes.groupby("mode").size().to_dict() == {"bike": 10, "drive": 10, "walk": 10}
    for r in routes.itertuples():
        assert reference.bin_of(r.mode, r.length_km) == (r.bin_lo, r.bin_hi)
    walk_bins = routes[routes["mode"].eq("walk")]["bin"].value_counts()
    assert len(walk_bins) == 3                      # least-filled bins are targeted, so all bins get routes
    assert routes["route_id"].is_unique


def test_sampling_is_resumable_and_respects_budget(grid_nodes, fake_router, tmp_path):
    get_routes, state = fake_router
    f = tmp_path / "f.json"
    part, s1 = reference.sample_routes(grid_nodes, target_per_mode=10, max_requests=12, get_routes=get_routes,
                                       failures_path=f)
    assert s1.stop_reason.startswith("request budget") and s1.live_requests == 12
    calls_before = state["calls"]
    full, s2 = reference.sample_routes(grid_nodes, target_per_mode=10, max_requests=1000, get_routes=get_routes,
                                       failures_path=f)
    assert s2.stop_reason == "target reached"
    assert set(part["route_id"]) <= set(full["route_id"])          # same seed replays the same pairs
    assert s2.cached_routes >= len(part) and state["calls"] - calls_before == s2.live_requests
    again, s3 = reference.sample_routes(grid_nodes, target_per_mode=10, max_requests=1000, get_routes=get_routes,
                                        failures_path=f)
    assert s3.live_requests == 0 and again["route_id"].tolist() == full["route_id"].tolist()


def test_unroutable_pairs_are_never_requested_twice(grid_nodes, fake_router, tmp_path):
    get_routes, state = fake_router
    state["unroutable_every"] = 4
    f = tmp_path / "f.json"
    _, s1 = reference.sample_routes(grid_nodes, target_per_mode=6, max_requests=1000, get_routes=get_routes,
                                    failures_path=f)
    assert s1.unroutable > 0 and len(json.loads(f.read_text())) == s1.unroutable
    state["unroutable_every"] = 0
    _, s2 = reference.sample_routes(grid_nodes, target_per_mode=6, max_requests=1000, get_routes=get_routes,
                                    failures_path=f)
    assert s2.known_failures == s1.unroutable and s2.live_requests == 0


def test_sampling_stops_at_quota_reserve(grid_nodes, fake_router, tmp_path, monkeypatch):
    get_routes, _ = fake_router
    monkeypatch.setattr(routing, "quota", {"remaining": 20})
    routes, stats = reference.sample_routes(grid_nodes, target_per_mode=10, max_requests=1000, get_routes=get_routes,
                                            failures_path=tmp_path / "f.json", quota_reserve=25)
    assert "quota reserve" in stats.stop_reason and stats.live_requests == 0 and routes.empty


# --------------------------------------------------------------------------- #
# Phase 5 part 2: eligibility, cohort-aware sampling and the top-up driver
# --------------------------------------------------------------------------- #
def test_reference_eligibility_ignores_crash_count():
    ref = pd.DataFrame({"mode": ["walk"] * 4, "length_km": [1.0, 1.0, 1.0, 9.0],
                        "coverage_share": [0.9, 0.9, 0.4, 0.9], "type_metadata_complete": [True, False, True, True],
                        "crashes_total": [0, 0, 50, 50], "low_data": [True, True, True, False]})
    # 0-crash route with coverage counts; incomplete types, low coverage, out-of-range length do not
    assert reference.reference_eligible(ref).tolist() == [True, False, False, False]


def test_sampling_counts_existing_cohort_and_skips_its_pairs(grid_nodes, fake_router, tmp_path):
    get_routes, state = fake_router
    first, _ = reference.sample_routes(grid_nodes, target_per_mode=6, max_requests=1000, get_routes=get_routes,
                                       failures_path=tmp_path / "f.json")
    more, s2 = reference.sample_routes(grid_nodes, target_per_mode=9, max_requests=1000, get_routes=get_routes,
                                       failures_path=tmp_path / "f.json", existing=first)
    assert s2.stop_reason == "target reached"
    assert more.groupby("mode").size().to_dict() == {"bike": 3, "drive": 3, "walk": 3}   # only the shortfall
    assert not set(more["cache_key"]) & set(first["cache_key"])
    again, s3 = reference.sample_routes(grid_nodes, target_per_mode=9, max_requests=1000, get_routes=get_routes,
                                        failures_path=tmp_path / "f.json", existing=first)
    assert s3.live_requests == 0 and again["route_id"].tolist() == more["route_id"].tolist()   # same seed + cohort


def _fake_score(monkeypatch):
    def score_refs(routes, layers=None):
        out = routes.drop(columns=["geometry_ll"]).copy()
        out["coverage_share"], out["crashes_per_km"], out["injury_fatal_per_km"] = 0.9, 1.0, 0.5
        out["type_metadata_complete"], out["low_data"] = True, False
        out["scoring_policy"], out["matching_context"] = score.route_types.POLICY_VERSION, "ctx"
        b = [reference.bin_of(m, k) for m, k in zip(out["mode"], out["length_km"])]
        out["bin_lo"] = [x[0] if x else np.nan for x in b]
        out["bin_hi"] = [x[1] if x else np.nan for x in b]
        out["eligible"] = reference.reference_eligible(out)
        return out
    monkeypatch.setattr(reference, "score_references", score_refs)
    monkeypatch.setattr(reference, "ROUTES_PATH", None)


class _L:
    data_version = {"matching_context": "ctx"}


def _topup(tmp_path, monkeypatch, grid_nodes, get_routes, **kw):
    _fake_score(monkeypatch)
    monkeypatch.setattr(reference, "ROUTES_PATH", tmp_path / "r.parquet")
    monkeypatch.setattr(reference, "PERCENTILES_PATH", tmp_path / "p.parquet")
    monkeypatch.setattr(reference, "STATS_PATH", tmp_path / "s.json")
    monkeypatch.setattr(reference.gpd.GeoDataFrame, "to_parquet", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", lambda *a, **k: None)
    cohort = pd.DataFrame(columns=reference.COHORT_COLS + ["geometry_ll"])
    return reference.topup(publish_tables=False, layers=_L(), get_routes=get_routes, cohort=cohort,
                           nodes=grid_nodes, failures_path=tmp_path / "f.json", target_per_mode=6, **kw)


def test_topup_stops_at_budget_and_reports_status(grid_nodes, fake_router, tmp_path, monkeypatch):
    get_routes, state = fake_router
    out = _topup(tmp_path, monkeypatch, grid_nodes, get_routes, max_requests=5)
    assert out["status"] == "ok" and out["live_requests"] == 5 and state["calls"] == 5
    assert out["stop_reason"].startswith("request budget") and out["routes_added"] <= 5
    assert set(out["status_table"]["mode"]) == {"walk", "bike", "drive"} and out["routes_needed"] > 0


def test_topup_stops_at_reserve_and_refuses_below_it(grid_nodes, fake_router, tmp_path, monkeypatch):
    get_routes, state = fake_router
    import time
    monkeypatch.setattr(routing, "quota", {"remaining": 30})
    calls = {"n": 0}

    def counting(o, d, mode, alternatives=False):
        r = get_routes(o, d, mode, alternatives)
        if not r[0].from_cache:
            routing.quota["remaining"] -= 1
            calls["n"] += 1
        return r
    out = _topup(tmp_path, monkeypatch, grid_nodes, counting, max_requests=100, reserve=25)
    assert calls["n"] == 5 and "quota reserve" in out["stop_reason"]
    routing.quota.clear()
    (routing.CACHE_DIR).mkdir(parents=True, exist_ok=True)
    (routing.CACHE_DIR / "quota.json").write_text(json.dumps({"remaining": 20, "reset": time.time() + 3600}))
    refused = _topup(tmp_path, monkeypatch, grid_nodes, counting, max_requests=100, reserve=25)
    assert refused["status"] == "refused" and calls["n"] == 5          # no request made
    (routing.CACHE_DIR / "quota.json").write_text(json.dumps({"remaining": 20, "reset": time.time() - 1}))
    assert routing.saved_quota() == {}                                  # yesterday's window no longer applies


def test_offline_rebuild_makes_no_requests(grid_nodes, fake_router, tmp_path, monkeypatch):
    get_routes, state = fake_router
    out = _topup(tmp_path, monkeypatch, grid_nodes, get_routes, max_requests=0)
    assert out["status"] == "ok" and out["live_requests"] == 0 and state["calls"] == 0


def test_tables_refuse_other_scoring_policy():
    ref = pd.DataFrame({"mode": ["walk"], "bin_lo": [0.5], "bin_hi": [1.5], "eligible": [True],
                        "crashes_per_km": [1.0], "injury_fatal_per_km": [1.0],
                        "scoring_policy": ["waytype-parent-links-v2"]})
    with pytest.raises(ValueError):
        reference.build_percentile_table(ref)
    old = pd.DataFrame([{"mode": "walk", "bin_lo": 0.5, "bin_hi": 5, "metric": "primary", "n_eligible": 80,
                         "scoring_policy": "waytype-parent-links-v2", "matching_context": "c", "bin": "0.5-5 km",
                         "provisional": True, "quantiles": list(range(101))}])
    assert score.percentile_row("walk", 1.0, table=old, matching_context="c") is None
    assert score.route_types.POLICY_VERSION == "waytype-parent-links-v3"
