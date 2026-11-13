"""Offline integration: real graph conversion, snapping, exports and read-only run."""

import geopandas as gpd
import networkx as nx
import pandas as pd
import pytest
from shapely.geometry import LineString

from crashcommute import aggregate, clean, collect, config, modes, network, phase2a, snap


@pytest.fixture
def phase2_inputs(tmp_path, monkeypatch):
    rows = []
    for i, (on, cross, address, lat) in enumerate([
        ('MAIN STREET', 'SIDE AVENUE', None, '40.7'),
        (None, None, '350 5 AVENUE', '40.7'),
        ('BELT PARKWAY', None, None, '40.7'),
        ('BELT PARKWAY', None, None, None),
    ]):
        row = dict.fromkeys(collect.SELECT_FIELDS)
        row.update({c: '0' for c in collect.COUNT_FIELDS})
        row.update(collision_id=str(i), crash_date='2024-01-01', crash_time='00:00' if i == 0 else '08:00',
                   latitude=lat, longitude='-73.9', on_street_name=on, cross_street_name=cross,
                   off_street_name=address, borough='BROOKLYN', vehicle_type_code1='Sedan')
        rows.append(row)
    raw = pd.DataFrame(rows)
    crashes = clean.clean_crashes(raw, verbose=False)['gdf']
    x, y = crashes.geometry.iloc[0].coords[0]
    G = nx.MultiDiGraph(crs=config.CRS_ANALYSIS, simplified=True)
    for i, coords in enumerate([(x, y), (x+100, y), (x+100, y+100), (x, y-100), (x+100, y-100)]):
        G.add_node(i, x=coords[0], y=coords[1], street_count=2)
    for u, v, name, highway in [(0, 1, '5 Avenue', 'residential'), (1, 2, 'Side Avenue', 'residential'),
                                 (3, 4, 'Belt Parkway', 'motorway')]:
        line = LineString([(G.nodes[u]['x'], G.nodes[u]['y']), (G.nodes[v]['x'], G.nodes[v]['y'])])
        G.add_edge(u, v, name=name, highway=highway, osmid=u+10, length=line.length, geometry=line)
    monkeypatch.setattr(network, 'download_graph', lambda force=False: G.copy())
    monkeypatch.setattr(network, 'graph_meta', lambda: {'osmnx_version': 'test', 'downloaded_at': 'offline', 'polygon': 'synthetic'})
    monkeypatch.setattr(snap, 'prepare_crashes', lambda: snap.add_location_columns(modes.add_mode_columns(crashes)))
    monkeypatch.setattr(collect, 'download_crashes', lambda: raw)
    monkeypatch.setattr(config, 'ROOT', tmp_path)
    monkeypatch.setattr(config, 'REPORTS_DIR', tmp_path / 'reports')
    monkeypatch.setattr(phase2a, 'REPORT_PATH', tmp_path / 'reports/snapping_report.md')
    for module, keys in [(network, ['SEGMENTS_PATH', 'INTERSECTIONS_PATH', 'GRAPH_PATH', 'GRAPH_META_PATH']),
                         (snap, ['SNAPPED_PATH', 'LA_PATH', 'LA_NOCOORDS_PATH', 'CRASHES_PATH']),
                         (aggregate, ['SEGMENTS_CRASHES_PATH', 'INTERSECTIONS_CRASHES_PATH', 'HOURLY_PATH'])]:
        for key in keys:
            monkeypatch.setattr(module, key, tmp_path / getattr(module, key).name)
    return crashes


def test_phase2a_readonly_computes_handoff_without_writes(phase2_inputs, tmp_path):
    res = phase2a.run(write=False)
    assert len(res['la']) == 1 and len(res['nc']) == 1
    assert all(res['validation'].values())
    assert list(tmp_path.iterdir()) == []


def test_prepare_inputs_needs_no_network(phase2_inputs, tmp_path, monkeypatch):
    def unavailable(**kwargs):
        raise AssertionError('Crash-only preparation must not request OSM')
    monkeypatch.setattr(network, 'build_network', unavailable)
    res = phase2a.prepare_inputs(write=True)
    assert len(res['la']) == len(res['nc']) == 1
    assert (tmp_path / 'reports/audit/limited_access_names.csv').exists()
    assert not (tmp_path / 'reports/phase2a_preflight.json').exists()
    assert not (tmp_path / 'reports/phase2a_manifest.json').exists()


@pytest.mark.parametrize('radius', [0, -1, float('nan'), float('inf')])
def test_invalid_radius_fails_before_network(radius):
    with pytest.raises(ValueError, match='positive finite'):
        phase2a.run(radius=radius)


def test_phase2a_writes_readable_validated_artifacts(phase2_inputs, tmp_path):
    for path in [network.GRAPH_PATH, network.GRAPH_META_PATH, snap.CRASHES_PATH]:
        path.write_text('offline fixture')
    res = phase2a.run()
    assert all(res['validation'].values())
    exported = gpd.read_parquet(snap.SNAPPED_PATH)
    assert set(exported.collision_id) == set(phase2_inputs.collision_id)
    assert len(pd.read_parquet(snap.LA_NOCOORDS_PATH)) == 1
    assert (tmp_path / 'reports/phase2a_manifest.json').exists()
    assert (tmp_path / 'reports/audit/limited_access_names.csv').exists()
    # An out-of-network ID must fail validation rather than silently export.
    bad = res['snapped'].copy()
    bad.loc[bad.element_type.eq('node'), 'element_id'] = 999999
    with pytest.raises(ValueError, match='assigned IDs exist'):
        phase2a.validate_outputs(res['crashes'], bad, res['segments'], res['intersections'],
                                res['seg_layer'], res['node_layer'], res['hourly'], res['la'], res['nc'])
