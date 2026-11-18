"""Attribution needs semantic, geometric and topological evidence; no API calls."""
import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString
from crashcommute.sidewalk_audit import classify,match_way,structure


def data(road_tags=None):
    path=pd.Series({'osm_id':1,'tags':{'highway':'footway','footway':'sidewalk'},'nodes':{10,11},'geometry':LineString([(0,8),(100,8)])})
    roads=gpd.GeoDataFrame([{'osm_id':2,'tags':road_tags or {'highway':'residential','name':'Main Street','sidewalk:both':'separate'},'nodes':{20,21},'geometry':LineString([(0,0),(100,0)])}],crs=32618)
    crossings=gpd.GeoDataFrame([{'osm_id':3,'tags':{'highway':'footway','footway':'crossing'},'nodes':{10,20},'geometry':LineString([(0,8),(0,0)])}],crs=32618)
    return path,roads,crossings


def test_semantics_parallel_parent_and_crossing_confirm_street():
    path,roads,crossings=data()
    result=classify(path,roads,crossings)
    assert result['category']=='confirmed_attribution' and result['parent_osm_ids']==[2]
    assert result['parent_name']=='MAIN ST'
    # Proximity and a sidewalk tag alone are not enough.
    assert classify(path,roads,crossings.iloc[0:0])['category']=='ambiguous'
    roads.at[0,'tags']={'highway':'residential','name':'Main Street'}
    assert classify(path,roads,crossings)['category']=='ambiguous'


def test_explicit_name_and_grade_separation():
    path,roads,crossings=data()
    path['tags']={'highway':'footway','footway':'sidewalk','is_sidepath:of:name':'Main Street'}
    assert classify(path,roads,crossings.iloc[0:0])['category']=='confirmed_attribution'
    path['tags']['bridge']='yes';path['tags']['layer']='1'
    assert classify(path,roads,crossings)['category']=='ambiguous'
    assert structure({'layer':'1;2'}) is None


def test_competing_parallel_roads_are_not_forced():
    path,roads,crossings=data()
    road2=roads.copy();road2['osm_id']=4;road2.at[0,'tags']={'highway':'residential','name':'Other Street','sidewalk:both':'separate'}
    roads=gpd.GeoDataFrame(pd.concat([roads,road2],ignore_index=True),crs=32618)
    result=classify(path,roads,crossings)
    assert result['category']=='ambiguous' and result['reason']=='multiple_parent_streets'


def test_independent_and_crossing_tags():
    path,roads,crossings=data()
    path['tags']={'highway':'footway','is_sidepath':'no'}
    assert classify(path,roads,crossings)['category']=='independent_path'
    path['tags']['footway']='sidewalk'
    assert classify(path,roads,crossings)['reason']=='contradictory_sidepath_tags'
    path['tags']={'highway':'footway','footway':'crossing'}
    assert classify(path,roads,crossings)['reason']=='crossing_requires_intersection_attribution'


def test_source_way_alignment_excludes_crossing_and_equal_competitors():
    path,roads,crossings=data()
    source=gpd.GeoDataFrame([path],crs=32618)
    edge=LineString([(30,8),(45,8)])
    matched,reason=match_way(edge,source)
    assert matched.osm_id==1 and reason is None
    assert match_way(LineString([(30,0),(30,16)]),source)[0] is None
    duplicate=source.copy();duplicate['osm_id']=5
    source=gpd.GeoDataFrame(pd.concat([source,duplicate],ignore_index=True),crs=32618)
    assert match_way(edge,source)[1]=='multiple_matching_osm_ways'


def test_left_right_refers_to_parent_way_direction():
    path,roads,crossings=data({'highway':'residential','name':'Main Street','sidewalk:right':'separate'})
    assert classify(path,roads,crossings)['category']=='ambiguous'  # path is on the left
    roads.at[0,'geometry']=LineString([(100,0),(0,0)])
    result=classify(path,roads,crossings)
    assert result['category']=='confirmed_attribution'
    assert __import__('json').loads(result['parent_evidence_json'])[0]['road_side']=='right'


def test_missing_or_nonfinite_bridge_layers_stay_unverified():
    assert structure({'bridge':'yes'}) is None
    assert structure({'tunnel':'yes','layer':'nan'}) is None
    assert structure({'bridge':'yes','tunnel':'yes','layer':'1'}) is None
    assert structure({'bridge':'yes','layer':'1'})==(True,False,1.)
