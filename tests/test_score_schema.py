import copy
import json

import pytest

from crashcommute import score


@pytest.mark.parametrize("mode", ["walk", "bike", "drive"])
def test_stub_matches_schema_and_is_json(mode):
    out = score.score_route_stub("Union Square", "Times Square", mode)
    text = json.dumps(out)                      # JSON-serializable
    back = score.from_dict(json.loads(text))    # round-trips through the schema
    assert back.status == "ok" and back.is_stub
    assert back.query.mode == mode
    assert all(r.mode == mode for r in back.routes)
    assert {r.metrics.primary_metric for r in back.routes} == {score.PRIMARY_METRIC[mode]}


def test_stub_has_hotspot_route_and_low_data_route():
    out = score.score_route_stub("a", "b", "walk")
    routes = out["routes"]
    assert len(routes) == 2
    assert routes[0]["hotspots"] and not routes[0]["low_data"]
    assert routes[1]["low_data"] and routes[1]["low_data_reasons"]
    # Phase 4: percentiles only for eligible routes; low_data routes keep their crash record
    assert routes[0]["percentile"] is not None and routes[0]["percentile_bin"] == "0.5-1.5 km"
    assert routes[0]["percentile_reference_n"] >= 50
    assert routes[1]["percentile"] is None and routes[1]["percentile_bin"] is None
    assert routes[1]["crashes"]["total"] > 0 and any("fairly compared" in n for n in routes[1]["data_notes"])
    for r in routes:
        assert isinstance(r["crash_points"], list)   # published Nov 20 (Phase 5 part 3)
        for c in r["crash_points"]:
            assert set(c) == {"collision_id", "lon", "lat", "date", "hour", "severity", "persons_injured",
                              "persons_killed", "modes"} and "walk" in c["modes"]
        assert r["geometry"]["type"] == "LineString"
        assert len(r["hourly"]["counts"]) == 24
        lon, lat = r["geometry"]["coordinates"][0]
        assert -74.3 < lon < -73.6 and 40.4 < lat < 41.0           # EPSG:4326 lon/lat order


def test_stub_without_alternatives_and_invalid_mode():
    assert len(score.score_route_stub("a", "b", "drive", alternatives=False)["routes"]) == 1
    bad = score.score_route_stub("a", "b", "skateboard")
    assert bad["status"] == "error" and bad["error"]["code"] == "invalid_input" and bad["routes"] == []
    score.from_dict(bad)


def test_schema_rejects_bad_payloads():
    good = score.score_route_stub("a", "b", "walk")
    missing = copy.deepcopy(good); del missing["routes"][0]["coverage"]
    extra = copy.deepcopy(good); extra["routes"][0]["surprise"] = 1
    wrong = copy.deepcopy(good); wrong["routes"][0]["distance_km"] = "far"
    hours = copy.deepcopy(good); hours["routes"][0]["hourly"]["counts"] = [0] * 23
    share = copy.deepcopy(good); share["routes"][0]["coverage"]["coverage_share"] = 1.5
    reasonless = copy.deepcopy(good); reasonless["routes"][1]["low_data_reasons"] = []
    for bad in [missing, extra, wrong, hours, share, reasonless]:
        with pytest.raises((TypeError, ValueError)):
            score.from_dict(bad)


def test_dataclass_round_trip():
    result = score.from_dict(score.score_route_stub("a", "b", "bike"))
    assert score.from_dict(json.loads(score.to_json(result))) == result
