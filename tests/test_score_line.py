"""score_line() on a tiny synthetic layer set (no published data, no network).

Layout (UTM 18N metres, origin X0, Y0 in Manhattan):

  y=0    A: MAIN ST (surface, 0..400 m, two-way)      nodes N1 (x=0), N2 (x=200), N3 (x=400)
  x=200  B: CROSS ST (surface, y=0..100, north of N2)
  y=300  E: TEST EXPY (limited access, one-way, 0..400)  -> carriageways 2
  y=600  F: TWO WAY EXPY (limited access, two-way, 0..400) -> carriageways 1
  y=900  G: TEST BRIDGE (limited access bridge, one-way, 0..400)
  y=1200 P: LINCOLN TUNNEL (Port Authority, one-way, 0..400)
  y=1500 R: unnamed ramp (limited access, no corridor, 0..400)
"""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from pyproj import Transformer
from shapely.geometry import LineString, Point

from crashcommute import score

X0, Y0 = 585000.0, 4510000.0
CRS = "EPSG:32618"
TO_LL = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
COUNTS = ["walk", "walk_injury", "walk_fatal", "bike", "bike_injury", "bike_fatal", "drive_all", "drive_injury",
          "drive_fatal", *score.PEOPLE]


def ll_line(*xy):
    return [list(TO_LL.transform(X0 + x, Y0 + y)) for x, y in xy]


def seg_row(sid, xy0, xy1, la=False, corridor=None, oneway=False, **counts):
    row = {c: 0 for c in COUNTS}
    row.update(counts)
    geom = LineString([(X0 + xy0[0], Y0 + xy0[1]), (X0 + xy1[0], Y0 + xy1[1])])
    row.update(segment_id=sid, is_limited_access=la, la_corridor=corridor, length_m=geom.length,
               oneway_list=[str(oneway)], geometry=geom)
    return row


@pytest.fixture(scope="module")
def layers():
    segs = gpd.GeoDataFrame([
        seg_row(1, (0, 0), (200, 0), name_norm="MAIN ST", walk=4, walk_injury=3, walk_fatal=1, drive_all=20, drive_injury=6,
                drive_fatal=1, bike=2, bike_injury=2, ped_injured=3, ped_killed=1, persons_injured=9, persons_killed=1),
        seg_row(2, (200, 0), (400, 0), name_norm="MAIN ST", walk=2, walk_injury=2, drive_all=10, drive_injury=3, persons_injured=3),
        seg_row(3, (200, 0), (200, 100), name_norm="CROSS ST", walk=50, walk_injury=50, drive_all=99, persons_injured=50),  # cross street
        seg_row(10, (0, 300), (400, 300), la=True, corridor="TEST EXPY", oneway=True),
        seg_row(11, (0, 600), (400, 600), la=True, corridor="TWO WAY EXPY", oneway=False),
        seg_row(12, (0, 900), (400, 900), la=True, corridor="TEST BRIDGE", oneway=True),
        seg_row(13, (0, 1200), (400, 1200), la=True, corridor="LINCOLN TUNNEL", oneway=True),
        seg_row(14, (0, 1500), (400, 1500), la=True, corridor=None, oneway=True),
    ], crs=CRS)
    for c in COUNTS:
        segs[c] = segs[c].astype("Int64")
        segs.loc[segs.is_limited_access, c] = pd.NA
    node_rows = []
    for nid, x, w in [(1, 0, 1), (2, 200, 5), (3, 400, 0), (9, 200, 70)]:
        r = {c: 0 for c in COUNTS}
        r.update(walk=w, walk_injury=w, drive_all=2 * w, persons_injured=w)
        r.update(node_id=nid, all_limited_access=False, geometry=Point(X0 + x, Y0 + (100 if nid == 9 else 0)))
        node_rows.append(r)
    nodes = gpd.GeoDataFrame(node_rows, crs=CRS)
    hourly = pd.DataFrame([
        {"element_type": "segment", "element_id": 1, "mode": "walk", "hour": 8, "count": 3},
        {"element_type": "segment", "element_id": 1, "mode": "walk", "hour": 17, "count": 1},
        {"element_type": "intersection", "element_id": 2, "mode": "walk", "hour": 17, "count": 4},
        {"element_type": "segment", "element_id": 3, "mode": "walk", "hour": 9, "count": 50},  # cross street: excluded
        {"element_type": "segment", "element_id": 1, "mode": "drive_all", "hour": 12, "count": 20},
    ])

    def rate(corr, mode, r, avail=True, edge_km=0.8, **people):
        row = {"la_corridor": corr, "mode": mode, "rate_available": avail,
               "crashes_per_road_edge_km_year": r if avail else np.nan, "road_edge_km": edge_km}
        row.update({p: people.get(p, 0) for p in score.PEOPLE})
        return row

    rates = pd.DataFrame([
        rate("TEST EXPY", "drive_all", 10.0, persons_injured=40, persons_killed=1),
        rate("TEST EXPY", "drive_injury", 4.0), rate("TEST EXPY", "fatal", 0.1),
        rate("TEST EXPY", "walk", 0.0), rate("TEST EXPY", "bike", 0.0),
        rate("TWO WAY EXPY", "drive_all", 10.0), rate("TWO WAY EXPY", "drive_injury", 4.0),
        rate("TWO WAY EXPY", "fatal", 0.0),
        rate("TEST BRIDGE", "drive_all", 20.0), rate("TEST BRIDGE", "walk", 2.0), rate("TEST BRIDGE", "bike", 3.0),
        rate("TEST BRIDGE", "drive_injury", 5.0), rate("TEST BRIDGE", "fatal", 0.0),
        rate("LINCOLN TUNNEL", "drive_all", 0.05),
    ])
    hot = gpd.GeoDataFrame([
        {"hotspot_id": "H0001", "name": "Near Main St & Cross St", "injury_crashes": 30, "parameter_sensitive": True,
         "diffuse_extent": False, "longitude": -73.99, "latitude": 40.73,
         "geometry": Point(X0 + 200, Y0 + 30).buffer(15)},
        {"hotspot_id": "H0002", "name": "Under the expressway", "injury_crashes": 10, "parameter_sensitive": False,
         "diffuse_extent": False, "longitude": -73.99, "latitude": 40.73,
         "geometry": Point(X0 + 200, Y0 + 315).buffer(10)},
    ], crs=CRS)
    kinds = {"TEST EXPY": "expressway", "TWO WAY EXPY": "expressway", "TEST BRIDGE": "bridge",
             "LINCOLN TUNNEL": "tunnel"}
    return score.build_layers(segs, nodes, hourly, rates, hot, None, kinds=kinds)


def run(layers, mode, *xy):
    return score.score_line({"type": "LineString", "coordinates": ll_line(*xy)}, mode, layers, waytypes=[[0, len(xy)-1, 3]])


def test_fifty_percent_rule_and_intersections(layers):
    r = run(layers, "walk", (0, 0), (400, 0))
    assert r.matched.segment_ids == [1, 2]          # cross street 3 only touches the buffer (20 of 100 m)
    assert r.matched.intersection_ids == [1, 2, 3]  # node 9 (100 m north) is not within 20 m
    assert r.crashes.total == 4 + 2 + 1 + 5 + 0      # segments + nodes, walk
    assert r.crashes.fatal == 1 and r.crashes.all_crashes == 20 + 10 + 2 + 10 + 0
    assert r.coverage.coverage_share == pytest.approx(1.0) and not r.low_data
    assert r.metrics.crashes_per_km == pytest.approx(12 / 0.4, rel=1e-3)
    assert r.people.ped_killed == 1


def test_route_along_cross_street_matches_it(layers):
    r = run(layers, "walk", (200, 0), (200, 100))
    assert 3 in r.matched.segment_ids and 1 not in r.matched.segment_ids  # main st only ~20 m inside the buffer
    assert set(r.matched.intersection_ids) == {2, 9}


def test_hourly_profile_and_worst_hours_rule(layers):
    r = run(layers, "walk", (0, 0), (400, 0))
    assert r.hourly.counts[8] == 3 and r.hourly.counts[17] == 5 and r.hourly.counts[9] == 0
    assert r.hourly.total == 8 and r.hourly.worst_hours == []           # < 20 crashes: not ranked
    d = run(layers, "drive", (0, 0), (400, 0))
    assert d.hourly.total == 20 and d.hourly.worst_hours == [{"hour": 12, "count": 20}]


def test_drive_expressway_uses_rate_times_carriageways(layers):
    r = run(layers, "drive", (0, 300), (400, 300))
    (c,) = r.matched.corridors
    assert c.corridor == "TEST EXPY" and c.status == "scored" and c.carriageways == 2
    assert c.expected_crashes == pytest.approx(10.0 * 0.4 * 2 * 5)      # rate x km x carriageways x years
    assert r.crashes.total == pytest.approx(40.0) and r.crashes.injury == pytest.approx(16.0)
    assert r.crashes.fatal == pytest.approx(0.4)
    assert r.people.persons_injured == pytest.approx(40 / 0.8 * 0.4 * 2)
    assert r.coverage.limited_access_km == pytest.approx(0.4) and r.coverage.coverage_share == pytest.approx(1.0)
    assert r.matched.segment_ids == [] and r.hotspots == []             # no streets/hotspots under the highway


def test_two_way_limited_access_uses_one_carriageway(layers):
    r = run(layers, "drive", (0, 600), (400, 600))
    assert r.matched.corridors[0].carriageways == 1
    assert r.crashes.total == pytest.approx(10.0 * 0.4 * 1 * 5)


def test_walk_and_bike_get_bridges_but_not_expressways(layers):
    w = run(layers, "walk", (0, 300), (400, 300))   # walking along an expressway (no street nearby)
    assert w.matched.corridors == [] and w.coverage.covered_km == 0
    assert w.coverage.not_covered_km["expressway_not_scored_for_mode"] == pytest.approx(0.4)
    assert w.low_data and w.metrics.crashes_per_km is None
    b = run(layers, "bike", (0, 900), (400, 900))   # cycling across a bridge
    (c,) = b.matched.corridors
    assert c.status == "scored" and c.rate_per_km_year == 3.0
    assert b.crashes.total == pytest.approx(3.0 * 0.4 * 2 * 5) and b.crashes.fatal == 0
    assert b.crashes.all_crashes == pytest.approx(20.0 * 0.4 * 2 * 5)


def test_port_authority_and_no_rate_are_not_covered(layers):
    pa = run(layers, "drive", (0, 1200), (400, 1200))
    assert pa.matched.corridors[0].status == "port_authority" and pa.crashes.total == 0
    assert pa.coverage.not_covered_km["port_authority"] == pytest.approx(0.4) and pa.low_data
    assert any("Port Authority" in n for n in pa.data_notes)
    ramp = run(layers, "drive", (0, 1500), (400, 1500))
    assert ramp.matched.corridors[0].status == "no_usable_rate"
    assert ramp.coverage.not_covered_km["no_usable_rate"] == pytest.approx(0.4)
    assert ramp.metrics.crashes_per_km is None                       # never zero crashes


def test_off_street_and_mixed_coverage(layers):
    r = run(layers, "walk", (0, 0), (200, 0), (200, -200))  # 200 m on Main St then 200 m off-street
    assert r.coverage.surface_km == pytest.approx(0.2, abs=0.02)
    assert r.coverage.not_covered_km["off_street"] == pytest.approx(0.18, abs=0.03)
    assert 0.45 < r.coverage.coverage_share < 0.6
    assert r.matched.segment_ids == [1]


def test_hotspots_flags_and_notes(layers):
    r = run(layers, "walk", (0, 0), (400, 0))
    assert [h.hotspot_id for h in r.hotspots] == ["H0001"] and r.hotspots[0].parameter_sensitive
    assert any("cluster of injury crashes" in n for n in r.data_notes)
    score.from_dict(score.to_dict(score.ScoreResult(
        schema_version=score.SCHEMA_VERSION, status="ok", error=None,
        query=score.Query(None, None, "walk", True), routes=[r], generated_at="x", data_version={})))


def test_rejects_bad_input(layers):
    with pytest.raises(ValueError):
        score.score_line({"type": "LineString", "coordinates": ll_line((0, 0), (10, 0))}, "skate", layers)
    with pytest.raises(ValueError):
        score.score_line({"type": "Point", "coordinates": ll_line((0, 0))[0]}, "walk", layers)


# --------------------------------------------------------------------------- #
# score_route with injected geocoder/router (no network)
# --------------------------------------------------------------------------- #
from crashcommute import geocode as gc  # noqa: E402
from crashcommute import routing as rt  # noqa: E402


def fake_geocode(q):
    if q == "nowhere":
        raise gc.GeocodeError("no_geocode_match", 'No NYC address or place matched "nowhere".')
    if isinstance(q, tuple):
        return gc.GeocodeResult(f"{q}", q[0], q[1], None, None, "coordinates")
    pts = {"west": (0, 0), "east": (400, 0), "far": (5000, 5000)}
    lon, lat = TO_LL.transform(X0 + pts[q][0], Y0 + pts[q][1])
    return gc.GeocodeResult(q.title(), lon, lat, 0.9, "Manhattan", "geosearch")


def fake_routes(o, d, mode, alternatives):
    main = rt.Route(0, rt.PROFILES[mode], {"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))}, 0.41, 5.0, False, [[0, 1, 3]])
    alt = rt.Route(1, rt.PROFILES[mode], {"type": "LineString", "coordinates": ll_line((0, 0), (200, 0), (200, -200))},
                   0.42, 6.0, False, [[0, 2, 3]])
    return [main, alt] if alternatives else [main]


def test_score_route_ok(layers):
    out = score.score_route("west", "east", "walk", layers=layers, geocode_fn=fake_geocode, routes_fn=fake_routes)
    res = score.from_dict(out)
    assert res.status == "ok" and len(res.routes) == 2 and not res.is_stub
    r0 = res.routes[0]
    assert r0.ors_profile == "foot-walking" and r0.distance_km == 0.41 and r0.duration_min == 5.0
    assert r0.percentile is None and r0.percentile_bin is None
    assert res.query.origin.label == "West"


@pytest.mark.parametrize("o,d,routes_fn,code", [
    ("nowhere", "east", fake_routes, "no_geocode_match"),
    ("west", "far", fake_routes, "outside_nyc"),               # inside the bbox but off the street network
    ((-75.16, 39.95), "east", fake_routes, "outside_nyc"),     # Philadelphia coordinates
    ("west", "east", lambda *a: (_ for _ in ()).throw(rt.RoutingError("unroutable", "No route")), "unroutable"),
    ("west", "east", lambda *a: (_ for _ in ()).throw(rt.RoutingError("ors_quota_exhausted", "Limit")),
     "ors_quota_exhausted"),
])
def test_score_route_structured_errors(layers, o, d, routes_fn, code):
    geo = fake_geocode if not isinstance(o, tuple) else gc.geocode
    out = score.score_route(o, d, "walk", layers=layers, geocode_fn=geo, routes_fn=routes_fn)
    assert out["status"] == "error" and out["error"]["code"] == code and out["routes"] == []
    score.from_dict(out)


def test_score_route_invalid_mode(layers):
    out = score.score_route("west", "east", "skate", layers=layers, geocode_fn=fake_geocode, routes_fn=fake_routes)
    assert out["error"]["code"] == "invalid_input"


def test_low_data_count_threshold(layers, monkeypatch):
    monkeypatch.setattr(score, "LOW_DATA_MIN_CRASHES", 5)
    r = run(layers, "bike", (0, 0), (400, 0))       # 2 bike crashes on fully covered streets
    assert r.coverage.coverage_share == pytest.approx(1.0)
    assert r.low_data and any("Only 2 bike crashes" in x for x in r.low_data_reasons)
    assert r.crashes.total == 2 and r.matched.segment_ids == [1, 2]       # full record still returned
    assert any("can't be fairly compared" in n for n in r.data_notes)
    w = run(layers, "walk", (0, 0), (400, 0))       # 12 walk crashes -> enough
    assert not w.low_data and not any("fairly compared" in n for n in w.data_notes)


def test_percentiles_only_for_eligible_routes(layers):
    import pandas as pd
    t = pd.DataFrame([{"mode": "walk", "bin": "0.5-1 km", "bin_lo": 0.0, "bin_hi": 1.0, "metric": m,
                       "scoring_policy": score.route_types.POLICY_VERSION, "n_eligible": 60, "provisional": True, "quantiles": list(np.linspace(0, 60, 101))}
                      for m in ("primary", "injury_fatal")])
    ok = run(layers, "walk", (0, 0), (400, 0))
    score._fill_percentiles(ok, "walk", t)
    assert ok.percentile is not None and ok.percentile_bin == "0.5-1 km" and ok.percentile_reference_n == 60
    assert ok.percentile_injury_fatal is not None and ok.percentile_provisional
    low = run(layers, "walk", (0, 0), (200, 0), (200, -200))   # ~50% covered -> may be eligible; force low
    low.low_data = True
    score._fill_percentiles(low, "walk", t)
    assert low.percentile is None and low.percentile_bin is None


# Policy v3: a WALKING footway (type 7) parallel to a street is now a sidewalk of that street
# (tests/test_sidewalk_fallback.py). Footway is still unverified for bikes; other types for walking.
@pytest.mark.parametrize('mode,code,reason',[('walk',4,'independent_path'),('walk',5,'independent_path'),('walk',6,'independent_path'),
                                      ('bike',7,'unverified_path_type'),('walk',8,'independent_path'),('walk',9,'independent_path'),('walk',0,'unverified_path_type')])
def test_parallel_path_never_inherits_street_records(layers,mode,code,reason):
    geometry={'type':'LineString','coordinates':ll_line((0,8),(400,8))}
    r=score.score_line(geometry,mode,layers,waytypes=[[0,1,code]])
    assert r.coverage.coverage_share==0 and r.coverage.not_covered_km[reason]==pytest.approx(.4,abs=.001)
    assert r.crashes.total==r.crashes.all_crashes==r.people.persons_injured==r.hourly.total==0
    assert not r.hotspots and not r.matched.segment_ids and not r.matched.intersection_ids
    assert r.metrics.crashes_per_km is None and r.low_data


def test_missing_types_and_mixed_route_conserve_length(layers):
    geometry={'type':'LineString','coordinates':ll_line((0,0),(100,0),(100,8),(400,8))}
    unknown=score.score_line(geometry,'walk',layers)
    assert unknown.coverage.coverage_share==0 and unknown.metrics.crashes_per_km is None
    mixed=score.score_line(geometry,'walk',layers,waytypes=[[0,1,3],[1,3,6]])
    assert mixed.coverage.covered_km==pytest.approx(.1,abs=.001)
    assert mixed.coverage.not_covered_km['independent_path']==pytest.approx(.308,abs=.001)
    assert mixed.coverage.route_km==pytest.approx(mixed.coverage.covered_km+sum(mixed.coverage.not_covered_km.values()),abs=.002)
    assert mixed.matched.segment_ids==[1] and not mixed.hotspots


def test_footway_on_bridge_is_unverified_not_zero_risk(layers):
    geometry={'type':'LineString','coordinates':ll_line((0,900),(400,900))}
    r=score.score_line(geometry,'walk',layers,waytypes=[[0,1,7]])
    assert r.coverage.not_covered_km['unverified_path_type']==pytest.approx(.4,abs=.001)
    assert not r.matched.corridors and r.metrics.crashes_per_km is None


def test_reject_stale_percentile_policy(layers):
    t=pd.DataFrame([{'mode':'walk','bin_lo':0.,'bin_hi':1.,'metric':'primary','n_eligible':60,
                     'quantiles':list(range(101))}])
    assert score.percentile_of(10,'walk',.4,table=t) is None
    t['scoring_policy']='old-policy'
    assert score.percentile_of(10,'walk',.4,table=t) is None
