"""Independent fixtures for site deduplication, exclusions and spatial clustering."""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, LineString
from crashcommute import phase3


def fixture():
    nodes = gpd.GeoDataFrame({'node_id':[1,2], 'all_limited_access':[False,False],
        'street_names':[['A','B'],['C','D']]}, geometry=[Point(500000,4500000),Point(500100,4500000)], crs=32618)
    segments = gpd.GeoDataFrame({'segment_id':[3], 'is_limited_access':[False]}, geometry=[LineString([(500000,4500000),(500100,4500000)])],crs=32618)
    d = gpd.GeoDataFrame({'collision_id':range(7),'year':[2021]*7,'severity':['injury']*6+['pdo'],
        'element_type':['node','node','segment','limited_access','unsnapped','node','node'],
        'element_id':[1,1,3,3,None,2,1], 'name_match':[True]*5+[False,True],
        'snap_x':[500000,500000,500100,500050,np.nan,500100,500000], 'snap_y':[4500000]*7},geometry=[Point(500000,4500000)]*7,crs=32618)
    return d,segments,nodes


def test_exclusion_partition_and_endpoint_bin():
    d,s,n=fixture()
    e,p,a=phase3.prepare_sites(d,s,n)
    assert len(e)==3 and len(p)==2
    assert e.site_key.tolist()==['node:1','node:1','segment:3:3']
    assert e.iloc[2].site_x==500087.5
    assert a.reason.tolist()==['eligible','eligible','eligible','limited_access_reference','unsnapped_location','nearest_only_uncertain','property_damage_only']


def test_stacks_do_not_change_fit_catalogue():
    d,s,n=fixture()
    e,p,_=phase3.prepare_sites(d,s,n)
    copies=pd.concat([d,d.iloc[[0]].assign(collision_id=100)])
    e2,p2,_=phase3.prepare_sites(copies,s,n)
    pd.testing.assert_frame_equal(p[['x','y','fit_id']],p2[['x','y','fit_id']])
    assert p2.crashes.sum()==p.crashes.sum()+1
    shuffled=phase3.prepare_sites(copies.sample(frac=1,random_state=3),s,n)[1]
    pd.testing.assert_frame_equal(p2,shuffled)


def test_empty_input_and_invalid_ids():
    d,s,n=fixture()
    e,p,a=phase3.prepare_sites(d.iloc[0:0],s,n)
    assert not len(e) and not len(p)
    labels,prob=phase3.fit_sites(p)
    assert len(labels)==len(prob)==0
    with pytest.raises(ValueError,match='unique'):
        phase3.prepare_sites(pd.concat([d,d]),s,n)
    with pytest.raises(ValueError,match='EPSG'):
        phase3.prepare_sites(d.to_crs(4326),s,n)


def test_two_separated_clouds_and_noise_matching():
    rng=np.random.default_rng(7)
    xy=np.vstack([rng.normal(0,2,(40,2)),rng.normal(1000,2,(40,2))])
    labels,probs=phase3.fit_sites(pd.DataFrame(xy,columns=['x','y']))
    assert len(set(labels)-{-1})==2
    assert len(set(labels[:40]))==len(set(labels[40:]))==1
    assert labels[0]!=labels[-1]
    assert np.all((probs>=0)&(probs<=1))
    base=np.array([0,0,1,1,-1])
    alt=np.array([-1,-1,2,2,-1])
    stability=phase3.cluster_stability(base,[alt])
    assert stability.min_parameter_jaccard.tolist()==[0,1]
    assert phase3.compare_labels(base,alt)['clustered_membership_jaccard']==.5


def test_export_accounting_and_naming(tmp_path):
    d,s,n=fixture()
    # Artificial assigned labels test the summary independently of the fit.
    e,p,_=phase3.prepare_sites(d,s,n)
    for c in phase3.modes.PERSON_COLS:
        e[c]=[1,0,2]
    e['walk']=[True,False,False]
    e['bike']=False
    e['on_street_name']='A'
    labels=np.zeros(len(p),dtype=int)
    stability=phase3.cluster_stability(labels,[labels])
    h,e,p=phase3.summarize(e,p,labels,np.ones(len(p)),n,stability)
    assert h.iloc[0]['name']=='Near A & B'
    assert h.iloc[0].crashes==3 and h.iloc[0].persons_injured==3
    assert h.geometry.iloc[0].covers(Point(500087.5,4500000))
    h.to_parquet(tmp_path/'hotspots.parquet')
    restored=gpd.read_parquet(tmp_path/'hotspots.parquet')
    assert restored.crashes.sum()==3 and restored.crs.to_epsg()==32618
    h2,e2,p2=phase3.summarize(e,p,np.full(len(p),-1),np.zeros(len(p)),n,phase3.cluster_stability(np.full(len(p),-1),[]))
    assert h2.empty and e2.hotspot_id.isna().all()


def test_validate_detects_lost_casualties_and_noise_ids(monkeypatch):
    d,s,n=fixture()
    e,p,_=phase3.prepare_sites(d,s,n)
    for c in phase3.modes.PERSON_COLS:
        e[c]=[1,0,2]
    e['walk']=True
    e['bike']=False
    e['on_street_name']='A'
    labels=np.zeros(len(p),dtype=int)
    h,e,p=phase3.summarize(e,p,labels,np.ones(len(p)),n,phase3.cluster_stability(labels,[labels]))
    monkeypatch.setattr(phase3,'DEFAULT',(2,1))
    assert all(phase3.validate(h,e,p).values())
    h.loc[0,'persons_injured']+=1
    with pytest.raises(ValueError,match='conserve persons_injured'):
        phase3.validate(h,e,p)
    h.loc[0,'persons_injured']-=1
    h,e,p=phase3.summarize(e,p,np.full(len(p),-1),np.zeros(len(p)),n,phase3.cluster_stability(np.full(len(p),-1),[]))
    assert all(phase3.validate(h,e,p).values())
    e.loc[0,'hotspot_id']='H9999'
    with pytest.raises(ValueError,match='noise has no hotspot'):
        phase3.validate(h,e,p)
