"""Phase 6 app data shaping (stub, fixtures and synthetic layers; no network)."""
import re

import pytest

from crashcommute import app_logic as al, presets, routing, score
from test_score_line import layers, ll_line  # noqa: F401

FORBIDDEN = re.compile(r"\b(risk|risky|safe|safer|safest|danger|dangerous)\b", re.IGNORECASE)


@pytest.fixture
def stub():
    return score.score_route_stub("Union Square", "Times Square", "walk")


def test_summary_card_values_and_wording(stub):
    r0, r1 = stub["routes"]
    card = al.summary_card(r0, "walk")
    assert card["length_km"] == r0["distance_km"] and card["crashes_per_km"] == r0["metrics"]["crashes_per_km"]
    assert card["crashes"]["total"] == r0["crashes"]["total"]
    assert card["crashes"]["no_injury"] == pytest.approx(r0["crashes"]["total"] - r0["crashes"]["injury"]
                                                         - r0["crashes"]["fatal"])
    assert [p["who"] for p in card["people"]] == ["Pedestrians", "Cyclists", "Motorists", "All people"]
    assert "Provisional" in card["percentile_text"] and "across all of NYC" in card["percentile_text"]
    withheld = al.summary_card(r1, "walk")
    assert withheld["percentile"] is None and withheld["percentile_text"].startswith("No comparison")
    assert withheld["not_covered"] and all(x["km"] > 0 for x in withheld["not_covered"])
    for c, r in ((card, r0), (withheld, r1)):
        html = al.summary_html(c, "walk")
        assert "not the same as zero crashes" in html
        assert not FORBIDDEN.search(html)


def test_app_wording_never_says_risk_or_safe():
    texts = [*al.PRIMARY_LABEL.values(), *al.NOT_COVERED_LABELS.values(), *al.ERROR_HINTS.values(),
             *al.SEVERITY_LABEL.values(), al.presets_only({}, False)[1], al.presets_only({"remaining": 1}, True)[1]]
    assert not any(FORBIDDEN.search(t) for t in texts)


def test_map_layers_points_hotspots_and_not_covered(stub):
    stub["routes"][0]["sections"] = [
        {"status": "covered_street", "covered": True, "km": 0.5, "geometry": stub["routes"][0]["geometry"]},
        {"status": "off_street", "covered": False, "km": 0.2, "geometry": stub["routes"][0]["geometry"]}]
    lay = al.map_layers(stub, selected=0)
    assert len(lay["routes"]["xs"]) == 2 and lay["routes"]["index"] == [0, 1]
    assert len(lay["not_covered"]["xs"]) == 1 and "not covered by the crash data" in lay["not_covered"]["reason"][0]
    pts = lay["points"]
    assert len(pts) == len(stub["routes"][0]["crash_points"]) and set(pts["color"]) <= set(al.SEVERITY_COLORS.values())
    assert "unknown" in set(pts["hour"])                                   # null hour shown as unknown
    hs = lay["hotspots"]
    assert len(hs) == len(stub["routes"][0]["hotspots"]) and "clustering settings" in hs["flags"].iloc[0]
    assert list(lay["endpoints"]["role"]) == ["Start", "End"]
    assert al.bounds(lay) is not None
    other = al.map_layers(stub, selected=1)
    assert other["points"].empty and other["hotspots"].empty


def test_hourly_severity_and_alternatives(stub):
    r0 = stub["routes"][0]
    h = al.hourly_data(r0)
    assert len(h) == 24 and h["worst"].sum() == len(r0["hourly"]["worst_hours"])
    sv = al.severity_data(r0)
    assert sv["count"].sum() == pytest.approx(r0["crashes"]["total"])
    t = al.alternatives_table(stub["routes"], "walk")
    assert list(t["Route"]) == ["1 (recommended)", "2"] and t["Percentile"].iloc[1] == "–"


def test_error_messages_and_presets_only_switch():
    for code in ("no_geocode_match", "outside_nyc", "unroutable", "ors_quota_exhausted"):
        msg = al.error_message({"status": "error", "error": {"code": code, "message": "X."}})
        assert msg.startswith("X.") and len(msg) > 5
    assert "preset" in al.error_message({"status": "error", "error": {"code": "ors_quota_exhausted", "message": "Y"}})
    assert al.presets_only({}, has_key=False)[0]
    assert al.presets_only({"remaining": 19}, has_key=True)[0]
    assert not al.presets_only({"remaining": 20}, has_key=True)[0]
    assert not al.presets_only({}, has_key=True)[0]


def test_mercator_round_trip():
    x, y = al.mercator(-73.9857, 40.7484)
    lon, lat = al.lonlat(x, y)
    assert lon == pytest.approx(-73.9857, abs=1e-9) and lat == pytest.approx(40.7484, abs=1e-9)


def _fake_routes(n):
    def routes_fn(o, d, mode, alternatives=True):
        routes_fn.calls += 1
        return [routing.Route(i, "foot-walking", {"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))},
                              0.4, 5.0, True, [[0, 1, 3]]) for i in range(n)]
    routes_fn.calls = 0
    return routes_fn


def test_live_query_partial_then_full_then_cache(layers, tmp_path, monkeypatch):
    from crashcommute import geocode
    monkeypatch.setattr(score, "_near_network", lambda p, L: True)
    monkeypatch.setattr(score, "_PCT_TABLE", __import__("pandas").DataFrame())
    place = geocode.GeocodeResult("A", -73.98, 40.75, 1.0, None, "geosearch")
    cache = al.ResultCache(tmp_path)
    partial, routes_fn = [], _fake_routes(2)
    full = al.live_query("a", "b", "walk", layers, cache, on_partial=partial.append,
                         geocode_fn=lambda q: place, routes_fn=routes_fn)
    assert full["status"] == "ok" and len(full["routes"]) == 2
    assert len(partial) == 1 and len(partial[0]["routes"]) == 1
    assert full["routes"][0]["sections"] and full["routes"][0]["sections"][0]["covered"]
    again = al.live_query("a", "b", "walk", layers, al.ResultCache(tmp_path), geocode_fn=lambda q: place,
                          routes_fn=routes_fn)
    assert routes_fn.calls == 1 and again == full                 # disk cache: no second routing call


def test_presets_load_one_at_a_time_without_network(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("no network in presets")
    monkeypatch.setattr(routing, "get_routes", no_network)
    listed = presets.list_presets()
    ids = [p["id"] for p in listed]
    assert "walk-jackson-heights-queens-center" in ids and len(ids) == 12
    e = presets.load_preset(ids[0])
    card = al.summary_card(e["result"]["routes"][0], e["mode"])
    assert card["length_km"] > 0 and isinstance(e["result"]["routes"][0]["crash_points"], list)


def test_sections_partition_the_route_by_status(layers):
    geometry = {"type": "LineString", "coordinates": ll_line((0, 0), (200, 0), (200, 8), (400, 8))}
    r = score.score_line(geometry, "walk", layers, waytypes=[[0, 1, 3], [1, 3, 6]])
    secs = r.sections
    assert [s["status"] for s in secs] == ["covered_street", "independent_path"]
    assert secs[0]["covered"] and not secs[1]["covered"]
    assert sum(s["km"] for s in secs) == pytest.approx(r.coverage.route_km, abs=0.002)
    assert secs[1]["km"] == pytest.approx(r.coverage.not_covered_km["independent_path"], abs=0.002)
    for s in secs:
        assert s["geometry"]["type"] == "LineString" and len(s["geometry"]["coordinates"]) >= 2
    lay = al.map_layers({"routes": [score.to_dict(r)], "query": {}}, 0)
    assert len(lay["not_covered"]["xs"]) == 1 and lay["not_covered"]["reason"][0].startswith("Separate path")


def test_fit_aspect_keeps_metres_per_pixel_equal():
    x0, x1, y0, y1 = al.fit_aspect(0, 1000, 0, 4000, width_px=900, height_px=450)
    assert (x1 - x0) / 900 == pytest.approx((y1 - y0) / 450) and y1 - y0 == pytest.approx(4000)
    x0, x1, y0, y1 = al.fit_aspect(0, 9000, 0, 100, width_px=900, height_px=450)
    assert (x1 - x0) == pytest.approx(9000) and (y1 - y0) == pytest.approx(4500)
