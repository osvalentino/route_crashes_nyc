"""Cohort refresh and publication guards with temporary data and a fake router."""
import json
from pathlib import Path
import geopandas as gpd
import pytest
from shapely.geometry import LineString
from crashcommute import config, reference_rebuild as rebuild, routing, score
from test_score_line import layers, ll_line  # shared synthetic network fixture


def setup(tmp_path,monkeypatch):
    pub=tmp_path/'published';pub.mkdir();(pub/'manifest.json').write_text('{"files":[]}')
    monkeypatch.setattr(config,'PUBLISHED_DIR',pub)
    monkeypatch.setattr(rebuild,'AUDIT',tmp_path/'audit')
    monkeypatch.setattr(rebuild,'REPORT',tmp_path/'report.md')
    monkeypatch.setattr(routing,'CACHE_DIR',tmp_path/'cache')
    monkeypatch.setattr(routing,'quota',{})
    xy=ll_line((0,0),(600,0))
    old=gpd.GeoDataFrame([{'route_id':'old-od-id','mode':'walk','bin':'0.5-1 km','bin_lo':.5,'bin_hi':1.,
          'origin_lon':xy[0][0],'origin_lat':xy[0][1],'dest_lon':xy[-1][0],'dest_lat':xy[-1][1],
          'length_km':.6,'duration_min':6.,'cache_key':'legacy-key','coverage_share':.68,
          'crashes_total':12.,'eligible':True,'geometry':LineString(xy)}],crs=4326).to_crs(32618)
    src=tmp_path/'source.parquet';old.to_parquet(src)
    return src,xy


def test_offline_missing_metadata_does_not_publish(tmp_path,monkeypatch,layers):
    src,_=setup(tmp_path,monkeypatch)
    monkeypatch.setattr(score,'get_layers',lambda:layers)
    monkeypatch.setattr(config,'ors_api_key',lambda:None)
    monkeypatch.setattr(routing,'get_routes',lambda *a,**kw:pytest.fail('must stay offline'))
    result=rebuild.rebuild(input_path=src,output_dir=tmp_path/'out',publish=True)
    assert not result['published'] and result['metadata_complete']==result['live_requests']==0
    rows=gpd.read_parquet(tmp_path/'out/reference_routes.parquet')
    assert rows.route_id.tolist()==['old-od-id'] and not rows.eligible.any()
    assert rows.not_covered_unverified_path_type_km.iloc[0]==pytest.approx(.6,abs=.001)
    assert not (config.PUBLISHED_DIR/'reference_routes.parquet').exists()


def test_refresh_preserves_od_cohort_and_types(tmp_path,monkeypatch,layers):
    src,xy=setup(tmp_path,monkeypatch)
    monkeypatch.setattr(score,'get_layers',lambda:layers)
    monkeypatch.setattr(config,'ors_api_key',lambda:'test-only')
    def fake(*args,**kwargs):
        routing.request_count+=1
        return [routing.Route(0,'foot-walking',{'type':'LineString','coordinates':xy},.6,6.,False,[[0,1,3]])]
    monkeypatch.setattr(routing,'get_routes',fake)
    result=rebuild.rebuild(input_path=src,output_dir=tmp_path/'out',max_requests=1)
    assert result['metadata_complete']==result['live_requests']==1
    rows=gpd.read_parquet(tmp_path/'out/reference_routes.parquet')
    assert rows.route_id.tolist()==['old-od-id'] and rows.eligible.all()
    assert json.loads(rows.waytypes_json.iloc[0])==[[0,1,3]]
    assert rows.original_cache_key.iloc[0]=='legacy-key'
    table=__import__('pandas').read_parquet(tmp_path/'out/reference_percentiles.parquet')
    assert score.percentile_row('walk',.6,table=table) is None  # one route cannot support a percentile
