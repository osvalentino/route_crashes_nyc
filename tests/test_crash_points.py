"""Tie reconciliation for the recreated crash assignment, and RouteScore.crash_points (no network)."""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Point

from crashcommute import aggregate, crashes_snapped as cs, modes, score
from test_score_line import layers, ll_line  # noqa: F401

CRS = "EPSG:32618"


def _segments():
    return gpd.GeoDataFrame({"segment_id": [1, 2], "is_limited_access": [False, False],
                             "name_norm": ["MAIN ST", "MAIN ST"]},
                            geometry=[LineString([(0, 0), (100, 0)]), LineString([(100, 0), (200, 0)])], crs=CRS)


def _crash(cid, xy, seg, hour=8, walk=False):
    row = {c: 0 for c in aggregate.COUNT_MODES + modes.PERSON_COLS}
    row.update({c: False for c in ("walk", "walk_injury", "walk_fatal", "bike", "bike_injury", "bike_fatal",
                                   "bike_vehicle_any", "drive_injury", "fatal")})
    row.update(collision_id=cid, element_type="segment", element_id=seg, outcome="segment_name_match",
               match_street="MAIN ST", cross_norm=None, fallback_from_intersection=False, year=2023, hour=hour,
               time_unknown=False, drive_all=True, walk=walk, geometry=Point(*xy), snap_x=np.nan, snap_y=np.nan)
    return row


def _published(assign: dict, crashes):
    """Published tables as if each crash id sat on assign[id]."""
    df = gpd.GeoDataFrame(crashes, crs=CRS)
    df["element_id"] = df["collision_id"].map(assign)
    seg = aggregate._attach(_segments(), "segment_id", aggregate.element_counts(df, "segment"),
                            na_mask=_segments()["is_limited_access"])
    return seg, aggregate.hourly(df)


def test_only_exact_ties_move_to_match_the_published_counts():
    crashes = [_crash("tie-walk", (100, 0), 1, walk=True), _crash("tie-drive", (100, 0), 1, hour=17),
               _crash("plain", (50, 1), 1)]
    snapped = gpd.GeoDataFrame(crashes, crs=CRS)
    pub_seg, pub_hour = _published({"tie-walk": 2, "tie-drive": 1, "plain": 1}, crashes)
    ties = cs.find_ties(snapped, _segments())
    assert set(snapped.loc[ties.index, "collision_id"]) == {"tie-walk", "tie-drive"}
    fixed, info = cs.reconcile(snapped, _segments(), pub_seg, pub_hour)
    assert dict(zip(fixed.collision_id, fixed.element_id)) == {"tie-walk": 2, "tie-drive": 1, "plain": 1}
    assert info["moved"] == 1 and info["moves"][0]["collision_id"] == "tie-walk"
    assert fixed.loc[fixed.collision_id.eq("tie-walk"), "snap_x"].iloc[0] == pytest.approx(100)


def test_reconcile_stops_when_a_non_tie_would_have_to_move():
    crashes = [_crash("tie", (100, 0), 1), _crash("plain", (50, 1), 1, hour=17)]   # distinguishable by hour
    snapped = gpd.GeoDataFrame(crashes, crs=CRS)
    pub_seg, pub_hour = _published({"tie": 1, "plain": 2}, crashes)   # needs the non-tie on segment 2
    with pytest.raises(cs.ReconcileError):
        cs.reconcile(snapped, _segments(), pub_seg, pub_hour)


def test_crash_points_filter_by_mode_and_matched_elements(layers):
    cp = pd.DataFrame([
        {"collision_id": "a", "element_type": "segment", "element_id": 1, "latitude": 40.7, "longitude": -73.9,
         "crash_date": pd.Timestamp("2023-05-01").date(), "hour": 8, "time_unknown": False, "severity": "injury",
         "walk": True, "bike": False, "persons_injured": 1, "persons_killed": 0},
        {"collision_id": "b", "element_type": "segment", "element_id": 1, "latitude": 40.7, "longitude": -73.9,
         "crash_date": pd.Timestamp("2022-01-01").date(), "hour": 0, "time_unknown": True, "severity": "pdo",
         "walk": False, "bike": False, "persons_injured": 0, "persons_killed": 0},
        {"collision_id": "c", "element_type": "intersection", "element_id": 2, "latitude": 40.7, "longitude": -73.9,
         "crash_date": pd.Timestamp("2021-03-01").date(), "hour": 0, "time_unknown": True, "severity": "injury",
         "walk": True, "bike": True, "persons_injured": 2, "persons_killed": 0},
        {"collision_id": "d", "element_type": "segment", "element_id": 3, "latitude": 40.7, "longitude": -73.9,
         "crash_date": pd.Timestamp("2021-03-01").date(), "hour": 9, "time_unknown": False, "severity": "injury",
         "walk": True, "bike": False, "persons_injured": 1, "persons_killed": 0}])
    walk = score.crash_points_for(cp, "walk", [1], [2])
    assert [p["collision_id"] for p in walk] == ["c", "a"]             # sorted by date; segment 3 not matched
    assert walk[0]["hour"] is None and walk[0]["modes"] == ["walk", "bike", "drive"]
    assert [p["collision_id"] for p in score.crash_points_for(cp, "drive", [1], [])] == ["b", "a"]
    assert score.crash_points_for(None, "walk", [1], [2]) is None
    from copy import copy
    L = copy(layers); L.crash_points = cp
    r = score.score_line({"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))}, "walk", L,
                         waytypes=[[0, 1, 3]])
    assert {p["collision_id"] for p in r.crash_points} == {"a", "c"}
    no_data = score.score_line({"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))}, "walk", layers,
                               waytypes=[[0, 1, 3]])
    assert no_data.crash_points is None
