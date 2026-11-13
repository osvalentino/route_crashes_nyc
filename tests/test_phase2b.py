import hashlib
import json

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from crashcommute import config, modes, network, phase2b as p, snap


def row(identifier, corridor='BELT PKWY', year=2021, **updates):
    data = dict(collision_id=identifier, la_corridor=corridor, year=year, crash_date=f'{year}-01-01',
                on_street_name=corridor, latitude='40.7', longitude='-73.9', coord_status='missing_coordinates')
    data.update(dict.fromkeys(p.MODES, False))
    data.update(dict.fromkeys(modes.PERSON_COLS, 0))
    data['drive_all'] = True
    data.update(updates)
    return data


@pytest.fixture
def inputs():
    yes = pd.DataFrame([row('a', drive_injury=True, persons_injured=1, mot_injured=1),
                        row('d', 'INTERSTATE (UNNAMED)', year=2022)])
    no = pd.DataFrame([row('b', year=2022, fatal=True, persons_killed=1, mot_killed=1),
                       row('c', 'LAURELTON PKWY', walk=True, drive_injury=True, persons_injured=2, ped_injured=2)])
    return yes, no


@pytest.fixture
def ways():
    return gpd.GeoDataFrame({
        'way_id': [1, 2, 3, 4], 'la_corridor': ['BELT PKWY'] * 3 + ['NO NAMED RECORDS'],
        'length_m': [100., 100., 20., 100.], 'oneway': [True, True, True, False],
        'is_link': [False, False, True, False], 'shared_structure_way': [False] * 4,
    }, geometry=[LineString([(0,0),(100,0)]), LineString([(0,10),(100,10)]),
                 LineString([(100,0),(100,20)]), LineString([(0,50),(100,50)])], crs=config.CRS_ANALYSIS)


def test_alias_recovery_and_complete_year_denominator(inputs, ways):
    cohort = p.combine_crashes(*inputs, years=(2021,2022))
    assert cohort.collision_id.is_unique and len(cohort) == 4
    assert cohort.loc[cohort.collision_id.eq('c'), 'la_corridor'].item() == 'BELT PKWY'
    assert cohort.loc[cohort.collision_id.eq('c'), 'source_corridor'].item() == 'LAURELTON PKWY'
    lengths = p.corridor_lengths(ways, cohort).set_index('la_corridor')
    assert lengths.loc['BELT PKWY', 'road_edge_km'] == pytest.approx(.22)
    assert lengths.loc['BELT PKWY', 'mainline_equivalent_km_proxy'] == pytest.approx(.1)
    summary, annual = p.aggregate_rates(cohort, lengths.reset_index(), years=(2021,2022))
    r = summary.set_index(['la_corridor','mode'])
    drive = r.loc[('BELT PKWY','drive_all')]
    assert drive.crashes == 3 and drive.without_coords == 2
    assert drive.crashes_per_road_edge_km_year == pytest.approx(3 / 2 / .22)
    walk = r.loc[('BELT PKWY','walk')]
    assert walk.years_with_mode_records == 1 and walk.calendar_years == 2
    assert walk.crashes_per_road_edge_km_year == pytest.approx(1 / 2 / .22)
    assert pd.isna(r.loc[('INTERSTATE (UNNAMED)','drive_all'),'crashes_per_road_edge_km_year'])
    assert r.loc[('INTERSTATE (UNNAMED)','drive_all'),'crashes'] == 1
    assert pd.isna(r.loc[('NO NAMED RECORDS','drive_all'),'crashes_per_road_edge_km_year'])
    assert annual.loc[annual.la_corridor.eq('BELT PKWY') & annual['mode'].eq('walk') & annual.year.eq(2022), 'crashes'].item() == 0
    assert all(p.validate(cohort,lengths.reset_index(),summary,annual,years=(2021,2022)).values())
    # Moving a crash between years preserves totals but must still fail validation.
    bad = annual.copy()
    mask = bad.la_corridor.eq('BELT PKWY') & bad['mode'].eq('drive_all')
    bad.loc[mask & bad.year.eq(2021), 'crashes'] += 1
    bad.loc[mask & bad.year.eq(2022), 'crashes'] -= 1
    bad.loc[mask, 'crashes_per_road_edge_km_year'] = bad.loc[mask, 'crashes'] / bad.loc[mask, 'road_edge_km']
    with pytest.raises(ValueError, match='annual cells'):
        p.validate(cohort,lengths.reset_index(),summary,bad,years=(2021,2022))


@pytest.mark.parametrize('mutation,error', [('duplicate','unique'),('year','outside'),('missing','Missing'),('negative','nonnegative')])
def test_invalid_inputs_fail(inputs, mutation, error):
    yes, no = [x.copy() for x in inputs]
    if mutation == 'duplicate': no.loc[0,'collision_id'] = 'a'
    if mutation == 'year': no.loc[0,'year'] = 2030
    if mutation == 'missing': yes.loc[0,'la_corridor'] = None
    if mutation == 'negative': yes.loc[0,'persons_injured'] = -1
    with pytest.raises(ValueError,match=error): p.combine_crashes(yes,no,years=(2021,2022))


@pytest.mark.parametrize('tags,expected', [
    ({'name':'Belt Parkway','alt_name':'Laurelton Parkway','highway':'motorway'}, {'BELT PKWY'}),
    ({'name':'Henry Hudson Parkway','bridge:name':'Henry Hudson Bridge','bridge':'yes','highway':'motorway'}, {'HENRY HUDSON PKWY','HENRY HUDSON BRIDGE'}),
    ({'name':'Queens–Midtown Tunnel','tunnel':'yes','highway':'motorway'}, {'QUEENS MIDTOWN TUNNEL'}),
    ({'name':'Henry Hudson Parkway East','alt_name':'Henry Hudson Parkway','highway':'secondary'}, set()),
    ({'name':'Brooklyn Bridge Boulevard','alt_name':'Brooklyn Bridge','highway':'trunk'}, set()),
    ({'name':'Queens-Midtown Expressway','highway':'secondary'}, set()),
    ({'ref':'I 95','highway':'motorway'}, set()),
    ({'name':'Verrazzano–Narrows Bridge','highway':'motorway'}, {'VERRAZZANO NARROWS BRIDGE'}),
    ({'name':'Bronx–Whitestone Bridge','highway':'motorway'}, {'BRONX WHITESTONE BRIDGE'}),
    ({'name':'Marine Parkway–Gil Hodges Memorial Bridge','highway':'primary'}, {'MARINE PKWY BRIDGE'}),
])
def test_way_identity_and_surface_overrides(tags,expected):
    assert p.way_corridors(tags) == expected


def test_clips_crossing_way_with_both_endpoints_outside():
    elements=[{'type':'node','id':1,'lon':-74.01,'lat':40.7},
              {'type':'node','id':2,'lon':-73.99,'lat':40.7},
              {'type':'way','id':3,'nodes':[1,2],'tags':{'name':'Brooklyn Bridge','highway':'primary','oneway':'no'}}]
    boundary=gpd.GeoDataFrame(geometry=[box(-74.005,40.695,-73.995,40.705)],crs=config.CRS_LATLON)
    ways=p.build_way_geometry(elements,boundary)
    assert len(ways)==1 and ways.geometry.is_valid.all()
    assert 830 < ways.length_m.item() < 860
    assert ways.crs.to_epsg()==32618
    elements.append(elements[-1].copy())
    with pytest.raises(ValueError,match='duplicated'):p.build_way_geometry(elements,boundary)


def test_calendar_completeness_and_zero_years():
    months=[{'year':y,'month':m,'possibly_incomplete':False} for y in [2021,2022] for m in range(1,13)]
    assert p.complete_calendar_years({'monthly':months},years=(2021,2022))==(2021,2022)
    with pytest.raises(ValueError,match='missing or flagged'):
        p.complete_calendar_years({'monthly':months[:-1]},years=(2021,2022))
    months[0]['possibly_incomplete']=True
    with pytest.raises(ValueError,match='missing or flagged'):
        p.complete_calendar_years({'monthly':months},years=(2021,2022))


def test_boundary_fragment_has_counts_but_no_density(inputs,ways):
    cohort=p.combine_crashes(*inputs,years=(2021,2022))
    tiny=ways.iloc[[0]].copy()
    tiny['geometry']=[LineString([(0,0),(1,0)])]
    tiny['length_m']=1.0
    tiny['source_length_m']=1000.0
    lengths=p.corridor_lengths(tiny,cohort)
    summary,_=p.aggregate_rates(cohort,lengths,years=(2021,2022))
    d=summary.loc[summary.la_corridor.eq('BELT PKWY') & summary['mode'].eq('drive_all')].iloc[0]
    assert d.crashes==3 and d.rate_status=='boundary_fragment'
    assert not d.rate_available and pd.isna(d.crashes_per_road_edge_km_year)


def test_wrong_rate_is_detected(inputs,ways):
    cohort=p.combine_crashes(*inputs,years=(2021,2022))
    lengths=p.corridor_lengths(ways,cohort)
    summary,annual=p.aggregate_rates(cohort,lengths,years=(2021,2022))
    summary.loc[summary.rate_available,'crashes_per_road_edge_km_year']+=1
    with pytest.raises(ValueError,match='density formula'):
        p.validate(cohort,lengths,summary,annual,years=(2021,2022))


def test_full_offline_pipeline_exports_and_reopens(tmp_path,monkeypatch,inputs):
    for name,value in [('ROOT',tmp_path),('RAW_DIR',tmp_path/'raw'),('PROCESSED_DIR',tmp_path/'processed'),('REPORTS_DIR',tmp_path/'reports')]:
        monkeypatch.setattr(config,name,value)
        value.mkdir(parents=True,exist_ok=True)
    monkeypatch.setattr(snap,'LA_PATH',config.PROCESSED_DIR/'crashes_limited_access.parquet')
    monkeypatch.setattr(snap,'LA_NOCOORDS_PATH',config.PROCESSED_DIR/'crashes_limited_access_nocoords.parquet')
    yes,no=inputs
    gpd.GeoDataFrame(yes,geometry=gpd.points_from_xy(yes.longitude.astype(float),yes.latitude.astype(float)),crs=config.CRS_LATLON).to_parquet(snap.LA_PATH,index=False)
    no.to_parquet(snap.LA_NOCOORDS_PATH,index=False)
    (config.REPORTS_DIR/'phase2a_manifest.json').write_text(json.dumps({'files':[
        {'path':str(path.relative_to(tmp_path)),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()} for path in [snap.LA_PATH,snap.LA_NOCOORDS_PATH]]}))
    (config.REPORTS_DIR/'cleaning_report.json').write_text(json.dumps({'monthly':[
        {'year':y,'month':m,'possibly_incomplete':False} for y in p.YEARS for m in range(1,13)]}))
    elements=[{'type':'node','id':1,'lon':-73.91,'lat':40.7}, {'type':'node','id':2,'lon':-73.9,'lat':40.7},
              {'type':'way','id':3,'nodes':[1,2],'tags':{'name':'Belt Parkway','highway':'motorway','oneway':'yes'}}]
    cache=config.RAW_DIR/'osmnx_http_cache';cache.mkdir()
    (cache/'test.json').write_text(json.dumps({'elements':elements,'osm3s':{'timestamp_osm_base':'test'}}))
    monkeypatch.setattr(network,'graph_meta',lambda:{'osm_base_timestamp':'test','graph_sha256':'test-graph'})
    gpd.GeoDataFrame(geometry=[box(-74,40.6,-73.8,40.8)],crs=config.CRS_LATLON).to_file(config.RAW_DIR/'borough_boundaries_water.geojson',driver='GeoJSON')
    result=p.run()
    assert len(result['cohort'])==4 and all(result['checks'].values())
    rates=pd.read_parquet(config.PROCESSED_DIR/'limited_access_rates.parquet')
    assert rates.loc[rates['mode'].eq('drive_all'),'crashes'].sum()==4
    assert (config.REPORTS_DIR/'limited_access_report.md').exists()
    assert (config.REPORTS_DIR/'figures/phase2b_coverage.png').exists()
    assert (config.REPORTS_DIR/'phase2b_manifest.json').exists()
    # Changed handoff inputs cannot silently produce another cohort.
    with snap.LA_NOCOORDS_PATH.open('ab') as stream:stream.write(b'changed')
    with pytest.raises(ValueError,match='checksum mismatch'):p.run()
