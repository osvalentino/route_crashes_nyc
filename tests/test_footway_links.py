import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString
from crashcommute import score,footway_links
from test_score_line import layers,ll_line,X0,Y0


def links():
    def line(xy):return LineString([(X0+x,Y0+y) for x,y in xy])
    rows=[{'source_way_id':101,'kind':'source','segment_id':None,'node_id':None,'geometry':line([(0,8),(400,8)])},
          {'source_way_id':101,'kind':'sidewalk','segment_id':1,'node_id':None,'geometry':line([(0,8),(200,8)])},
          {'source_way_id':101,'kind':'sidewalk','segment_id':2,'node_id':None,'geometry':line([(200,8),(400,8)])},
          {'source_way_id':102,'kind':'source','segment_id':None,'node_id':None,'geometry':line([(200,8),(200,-8)])},
          {'source_way_id':102,'kind':'crossing','segment_id':None,'node_id':2,'geometry':line([(200,8),(200,-8)])}]
    return gpd.GeoDataFrame(rows,geometry='geometry',crs=32618)


def test_sidewalk_uses_only_authorized_segments_and_member_hotspots(layers):
    from copy import copy
    L=copy(layers);L.footways=links()
    L.hotspot_elements=pd.DataFrame([{'element_type':'segment','element_id':1,'hotspot_id':'H0001'}])
    fake=L.hotspots.iloc[[0]].copy();fake['hotspot_id']='H9999'
    L.hotspots=gpd.GeoDataFrame(pd.concat([L.hotspots,fake],ignore_index=True),crs=32618)
    r=score.score_line({'type':'LineString','coordinates':ll_line((0,8),(400,8))},'walk',L,waytypes=[[0,1,7]])
    assert r.coverage.coverage_share==1 and r.matched.segment_ids==[1,2]
    assert not r.matched.intersection_ids  # no broad nearby-junction query for sidewalks
    assert r.crashes.total==6 and r.hourly.total==4
    assert [h.hotspot_id for h in r.hotspots]==['H0001']  # no membership for the coincident fake


def test_crossing_junction_deduplicated_with_repeated_traversal(layers):
    from copy import copy
    L=copy(layers);L.footways=links()
    geometry={'type':'LineString','coordinates':ll_line((0,8),(200,8),(200,-8),(200,8),(400,8))}
    r=score.score_line(geometry,'walk',L,waytypes=[[0,4,7]])
    assert r.matched.segment_ids==[1,2] and r.matched.intersection_ids==[2]
    assert r.crashes.total==11 and r.hourly.total==8  # node 2 counted once, not twice
    assert r.coverage.coverage_share==1


def test_path_types_and_bike_do_not_gain_sidewalk_permissions(layers):
    from copy import copy
    L=copy(layers);L.footways=links()
    for mode,code in [('walk',6),('bike',7)]:
        r=score.score_line({'type':'LineString','coordinates':ll_line((0,8),(400,8))},mode,L,waytypes=[[0,1,code]])
        assert r.coverage.coverage_share==0 and not r.matched.segment_ids and not r.hotspots


def test_competing_source_geometry_stays_unverified(layers):
    # v3: the EXPLICIT lookup still refuses an ambiguous source way; the piece then falls to the
    # geometric walking sidewalk fallback (same-named Main St), never to an explicit parent link.
    from copy import copy
    from crashcommute import sidewalk_fallback
    L=copy(layers);L.footways=links()
    competitor=L.footways.iloc[[0]].copy();competitor['source_way_id']=999
    L.footways=gpd.GeoDataFrame(pd.concat([L.footways,competitor],ignore_index=True),crs=32618)
    edges=[LineString([(X0+x,Y0+8),(X0+x+10,Y0+8)]) for x in range(0,400,10)]
    fs,fn=footway_links.resolve(edges,L.footways,L.surface)
    assert (fs<0).all() and (fn<0).all()
    r=score.score_line({'type':'LineString','coordinates':ll_line((0,8),(400,8))},'walk',L,waytypes=[[0,1,7]])
    assert r.matched.segment_ids==[1,2] and sidewalk_fallback.SIDEWALK_NOTE in r.data_notes
    assert not any(n.startswith('Verified sidewalk links') for n in r.data_notes)


def test_crossing_trace_requires_unique_junction_and_ground_level():
    path=pd.Series({'tags':{'highway':'footway','footway':'crossing'},'nodes':{10}})
    graph={10:[(20,20.),(30,30.)]}
    assert footway_links.crossing_target(path,graph,{20:{2},30:{3}})==2
    graph[10][1]=(30,24.)
    assert footway_links.crossing_target(path,graph,{20:{2},30:{3}}) is None
    path['tags']={'highway':'footway','footway':'crossing','bridge':'yes','layer':'1'}
    assert footway_links.crossing_target(path,{10:[(20,5.)]},{20:{2}}) is None


def test_segment_binding_uses_original_endpoints_not_closest_carriageway():
    from shapely.geometry import Point
    road=pd.Series({'tags':{'name':'Main Street'},'nodes':{10,20}})
    base={'segment_id':1,'u':1,'v':2,'is_limited_access':False,'bridge':False,'tunnel':False,'name_norm':'MAIN ST','geometry':LineString([(0,0),(100,0)])}
    segments=gpd.GeoDataFrame([base],geometry='geometry',crs=32618)
    origins={1:{10},2:{20}}
    point=Point(50,0);tangent=LineString([(40,8),(60,8)])
    assert footway_links.unique_segment(point,tangent,road,segments,origins)==1
    assert footway_links.unique_segment(point,tangent,road,segments,{1:{30},2:{40}}) is None
    other=base|{'segment_id':2,'geometry':LineString([(0,2),(100,2)])}
    segments=gpd.GeoDataFrame([base,other],geometry='geometry',crs=32618)
    assert footway_links.unique_segment(point,tangent,road,segments,origins) is None


def test_loader_binds_context_to_base_data_and_membership(tmp_path,layers):
    import json,hashlib
    from copy import copy
    import pytest
    L=copy(layers)
    links().to_parquet(tmp_path/footway_links.NAME,index=False)
    pd.DataFrame([{'hotspot_id':'H0001','element_type':'segment','element_id':1}]).to_parquet(tmp_path/footway_links.MEMBERS,index=False)
    base=tmp_path/'segments.parquet';base.write_bytes(b'tiny fixture base')
    entries=[{'path':'data/published/'+name,'sha256':hashlib.sha256((tmp_path/name).read_bytes()).hexdigest(),
              'base_inputs':{'segments.parquet':'wrong'}} for name in (footway_links.NAME,footway_links.MEMBERS)]
    (tmp_path/'manifest.json').write_text(json.dumps({'files':entries}))
    with pytest.raises(ValueError,match='different base'):
        footway_links.load_context(L,tmp_path)
    for entry in entries:entry['base_inputs']['segments.parquet']=hashlib.sha256(base.read_bytes()).hexdigest()
    (tmp_path/'manifest.json').write_text(json.dumps({'files':entries}))
    footway_links.load_context(L,tmp_path)
    assert L.data_version['matching_context']!='none' and len(L.footways)==5


def test_percentiles_refuse_other_matching_context():
    import numpy as np
    table=pd.DataFrame([{'mode':'walk','metric':'primary','bin_lo':0,'bin_hi':5,'scoring_policy':score.route_types.POLICY_VERSION,
                         'matching_context':'expected','n_eligible':60,'quantiles':np.arange(101)}])
    assert score.percentile_row('walk',1,table=table,matching_context='expected') is not None
    assert score.percentile_row('walk',1,table=table,matching_context='different') is None
