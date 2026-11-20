"""Policy v3 walking sidewalk / crossing fallback (synthetic layers, no network).

Layout (UTM metres from X0, Y0):
  QUEENS BLVD, a divided road: north carriageway seg 1 at y=+12, south seg 2 at y=-12 (x 0..400)
  SIDE ST seg 4 at x=200, y=-100..-12; node 7 at (200, -12)
  FAR AVE seg 5 at y=300 and NEAR AVE seg 6 at y=318 (competing names)
  PARK seg 8 at y=600 (for the "no candidate" path at y=640)
  TEST BRIDGE (limited access, bridge) at y=900
"""
from copy import copy

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from pyproj import Transformer
from shapely.geometry import LineString, Point

from crashcommute import score, sidewalk_fallback

X0, Y0 = 585000.0, 4510000.0
CRS = "EPSG:32618"
TO_LL = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
COUNTS = ["walk", "walk_injury", "walk_fatal", "bike", "bike_injury", "bike_fatal", "drive_all", "drive_injury",
          "drive_fatal", *score.PEOPLE]


def ll(*xy):
    return {"type": "LineString", "coordinates": [list(TO_LL.transform(X0 + x, Y0 + y)) for x, y in xy]}


def seg(sid, p, q, name=None, la=False, corridor=None, walk=0, bridge=False):
    row = {c: 0 for c in COUNTS}
    row.update(walk=walk, walk_injury=walk, drive_all=walk, persons_injured=walk)
    g = LineString([(X0 + p[0], Y0 + p[1]), (X0 + q[0], Y0 + q[1])])
    row.update(segment_id=sid, is_limited_access=la, la_corridor=corridor, length_m=g.length, name_norm=name,
               bridge=bridge, tunnel=False, oneway_list=["False"], geometry=g)
    return row


@pytest.fixture(scope="module")
def layers():
    segs = gpd.GeoDataFrame([
        seg(1, (0, 12), (400, 12), "QUEENS BLVD", walk=10),
        seg(2, (0, -12), (400, -12), "QUEENS BLVD", walk=6),
        seg(4, (200, -100), (200, -12), "SIDE ST", walk=50),
        seg(5, (0, 300), (400, 300), "FAR AVE", walk=3),
        seg(6, (0, 318), (400, 318), "NEAR AVE", walk=40),
        seg(8, (0, 600), (400, 600), "PARK DR", walk=9),
        seg(20, (0, 900), (400, 900), None, la=True, corridor="TEST BRIDGE", bridge=True),
    ], crs=CRS)
    nodes = gpd.GeoDataFrame([{**{c: 0 for c in COUNTS}, "node_id": 7, "all_limited_access": False, "walk": 5,
                               "walk_injury": 5, "drive_all": 5, "geometry": Point(X0 + 200, Y0 - 12)}], crs=CRS)
    hourly = pd.DataFrame([{"element_type": "segment", "element_id": 1, "mode": "walk", "hour": 8, "count": 10},
                           {"element_type": "segment", "element_id": 2, "mode": "walk", "hour": 9, "count": 6},
                           {"element_type": "intersection", "element_id": 7, "mode": "walk", "hour": 9, "count": 5}])
    rates = pd.DataFrame([{"la_corridor": "TEST BRIDGE", "mode": "walk", "rate_available": True,
                           "crashes_per_road_edge_km_year": 1.0, "road_edge_km": 0.4, **{p: 0 for p in score.PEOPLE}}])
    hot = gpd.GeoDataFrame([{"hotspot_id": "H0001", "name": "Near Queens Blvd & Side St", "injury_crashes": 30,
                             "parameter_sensitive": False, "diffuse_extent": False, "longitude": 0.0, "latitude": 0.0,
                             "geometry": Point(X0 + 300, Y0).buffer(10)}], crs=CRS)
    L = score.build_layers(segs, nodes, hourly, rates, hot, kinds={"TEST BRIDGE": "bridge"})
    L.hotspot_elements = pd.DataFrame([{"hotspot_id": "H0001", "element_type": "segment", "element_id": 2}])
    return L


def walk(L, *xy, code=7):
    n = len(xy) - 1
    return score.score_line(ll(*xy), "walk", L, waytypes=[[0, n, code]])


def test_sidewalk_takes_the_whole_divided_street_from_either_side(layers):
    north = walk(layers, (0, 20), (400, 20))
    south = walk(layers, (0, -20), (400, -20))
    for r in (north, south):
        assert r.matched.segment_ids == [1, 2]          # both carriageways, nothing else
        assert r.coverage.coverage_share == pytest.approx(1.0)
        assert r.crashes.total == 16 and r.hourly.total == 16
        assert sidewalk_fallback.SIDEWALK_NOTE in r.data_notes
    assert north.crashes == south.crashes and north.people == south.people
    assert [h.hotspot_id for h in south.hotspots] == ["H0001"]   # member of seg 2 and within 25 m


def test_competing_street_names(layers):
    tie = walk(layers, (0, 309), (400, 309))            # FAR AVE 9 m, NEAR AVE 9 m -> unverified
    assert tie.coverage.coverage_share == 0 and not tie.matched.segment_ids
    near = walk(layers, (0, 305), (400, 305))           # FAR 5 m, NEAR 13 m (>= 2x) -> FAR AVE
    assert near.matched.segment_ids == [5] and near.crashes.total == 3


def test_no_street_within_15_m_stays_unverified(layers):
    r = walk(layers, (0, 640), (400, 640))
    assert r.coverage.coverage_share == 0 and r.coverage.not_covered_km["unverified_path_type"] == pytest.approx(.4, abs=.001)
    assert r.metrics.crashes_per_km is None and not r.matched.segment_ids


def test_crossing_takes_the_nearest_intersection(layers):
    r = walk(layers, (0, -20), (190, -20), (210, -20), (400, -20))
    assert r.matched.intersection_ids == [7] and r.matched.segment_ids == [1, 2]
    assert r.crashes.total == 21 and sidewalk_fallback.CROSSING_NOTE in r.data_notes


def test_long_or_parallel_footway_is_not_a_crossing(layers):
    r = walk(layers, (0, -20), (400, -20))              # passes the side street without a short crossing edge
    assert r.matched.intersection_ids == []


def test_elements_are_deduplicated_across_both_sidewalks(layers):
    r = walk(layers, (0, 20), (400, 20), (400, -20), (0, -20))
    assert r.matched.segment_ids == [1, 2] and r.crashes.total == 16 and r.hourly.total == 16


def test_explicit_links_take_precedence(layers):
    L = copy(layers)
    line = LineString([(X0, Y0 + 20), (X0 + 400, Y0 + 20)])
    L.footways = gpd.GeoDataFrame([
        {"source_way_id": 1, "kind": "source", "segment_id": None, "node_id": None, "geometry": line},
        {"source_way_id": 1, "kind": "sidewalk", "segment_id": 1, "node_id": None, "geometry": line}],
        geometry="geometry", crs=CRS)
    r = walk(L, (0, 20), (400, 20))
    assert r.matched.segment_ids == [1] and r.crashes.total == 10   # explicit parent only, no fallback widening
    assert sidewalk_fallback.SIDEWALK_NOTE not in r.data_notes


def test_scope_is_walk_type_7_only_and_not_bridges(layers):
    for mode, code in [("bike", 7), ("walk", 0), ("walk", 6)]:
        r = score.score_line(ll((0, 20), (400, 20)), mode, layers, waytypes=[[0, 1, code]])
        assert r.coverage.coverage_share == 0 and not r.matched.segment_ids
    bridge = walk(layers, (0, 908), (400, 908))
    assert bridge.coverage.coverage_share == 0 and not bridge.matched.corridors


def test_name_sets_split_multi_names():
    assert sidewalk_fallback.name_set("QUEENS BLVD|NY 25") == {"QUEENS BLVD", "NY 25"}
    assert sidewalk_fallback.name_set(None) == frozenset() and sidewalk_fallback.name_set(np.nan) == frozenset()


def test_wide_boulevard_chains_across_service_roads():
    # service roads at y=+-25, main carriageways at y=+-7: from the y=+31 sidewalk the far service road is 56 m away
    segs = gpd.GeoDataFrame([seg(1, (0, 25), (400, 25), "WIDE BLVD", walk=1), seg(2, (0, 7), (400, 7), "WIDE BLVD", walk=2),
                             seg(3, (0, -7), (400, -7), "WIDE BLVD", walk=3), seg(4, (0, -25), (400, -25), "WIDE BLVD", walk=4),
                             seg(5, (0, -150), (400, -150), "WIDE BLVD", walk=99)], crs=CRS)   # far parallel same name: excluded
    nodes = gpd.GeoDataFrame(columns=["node_id", "all_limited_access", *COUNTS, "geometry"], geometry="geometry", crs=CRS)
    hot = gpd.GeoDataFrame(columns=["hotspot_id", "name", "injury_crashes", "parameter_sensitive", "diffuse_extent",
                                    "longitude", "latitude", "geometry"], geometry="geometry", crs=CRS)
    L = score.build_layers(segs, nodes, pd.DataFrame(columns=["element_type", "element_id", "mode", "hour", "count"]),
                           pd.DataFrame(columns=["la_corridor", "mode"]), hot)
    north, south = walk(L, (0, 31), (400, 31)), walk(L, (0, -31), (400, -31))
    assert north.matched.segment_ids == south.matched.segment_ids == [1, 2, 3, 4]
    assert north.crashes.total == south.crashes.total == 10


def _layers_from(segs):
    nodes = gpd.GeoDataFrame(columns=["node_id", "all_limited_access", *COUNTS, "geometry"], geometry="geometry", crs=CRS)
    hot = gpd.GeoDataFrame(columns=["hotspot_id", "name", "injury_crashes", "parameter_sensitive", "diffuse_extent",
                                    "longitude", "latitude", "geometry"], geometry="geometry", crs=CRS)
    return score.build_layers(gpd.GeoDataFrame(segs, crs=CRS), nodes,
                              pd.DataFrame(columns=["element_type", "element_id", "mode", "hour", "count"]),
                              pd.DataFrame(columns=["la_corridor", "mode"]), hot)


def test_chaining_has_no_total_width_cap():
    # four carriageways 40 m apart span 120 m; the sidewalk sits 5 m outside the first one,
    # so the last is 125 m away (beyond the first 120 m search window). A fifth one 45 m further is not chained.
    ys = [0, 40, 80, 120]
    segs = [seg(i + 1, (0, y), (400, y), "GRAND CONCOURSE", walk=i + 1) for i, y in enumerate(ys)]
    segs.append(seg(9, (0, 165), (400, 165), "GRAND CONCOURSE", walk=100))
    L = _layers_from(segs)
    r = walk(L, (0, -5), (400, -5))
    assert r.matched.segment_ids == [1, 2, 3, 4] and r.crashes.total == 10
    far = walk(L, (0, 170), (400, 170))          # from the other side the gap of 45 m stops the chain
    assert far.matched.segment_ids == [9]


# --------------------------------------------------------------------------- #
# Policy v4: bike cycleways (ORS waytype 6) beside a street
# --------------------------------------------------------------------------- #
def bike(L, *xy, code=6):
    return score.score_line(ll(*xy), "bike", L, waytypes=[[0, len(xy) - 1, code]])


def test_cycleway_beside_street_takes_the_street(layers):
    r = bike(layers, (0, 20), (400, 20))
    assert r.matched.segment_ids == [1, 2] and r.coverage.coverage_share == pytest.approx(1.0)
    assert r.coverage.not_covered_km["independent_path"] == 0
    assert sidewalk_fallback.BIKE_LANE_NOTE in r.data_notes


def test_cycleway_without_street_or_on_bridge_stays_uncovered(layers):
    park = bike(layers, (0, 640), (400, 640))
    assert park.coverage.coverage_share == 0 and park.coverage.not_covered_km["independent_path"] == pytest.approx(.4, abs=.001)
    bridge = bike(layers, (0, 908), (400, 908))
    assert bridge.coverage.coverage_share == 0 and not bridge.matched.corridors and not bridge.matched.segment_ids


def test_cycleway_explicit_links_take_precedence(layers):
    L = copy(layers)
    line = LineString([(X0, Y0 + 20), (X0 + 400, Y0 + 20)])
    L.footways = gpd.GeoDataFrame([
        {"source_way_id": 1, "kind": "source", "segment_id": None, "node_id": None, "geometry": line},
        {"source_way_id": 1, "kind": "sidewalk", "segment_id": 1, "node_id": None, "geometry": line}],
        geometry="geometry", crs=CRS)
    r = bike(L, (0, 20), (400, 20))
    assert r.matched.segment_ids == [1] and sidewalk_fallback.BIKE_LANE_NOTE not in r.data_notes
