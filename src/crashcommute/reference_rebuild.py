"""Re-score the same published reference cohort with path-type provenance.

Offline by default. ``--max-requests 150`` optionally refreshes each OD pair with
waytype-bearing ORS routes, honoring the quota reserve and versioned cache. No
sampling or implicit top-ups. Published files are only replaced with --publish,
and publication is refused if any route lacks complete, valid type information.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import mapping

from . import config, reference, route_types, routing, score

AUDIT = config.REPORTS_DIR / 'audit' / 'matching'
REPORT = config.REPORTS_DIR / 'route_matching_rebuild.md'


def rebuild(max_requests=0, reserve=25, publish=False, input_path=None, output_dir=None):
    if max_requests < 0 or reserve < 0:
        raise ValueError('Request budget and quota reserve must be non-negative')
    source = Path(input_path) if input_path else config.PUBLISHED_DIR / 'reference_routes.parquet'
    output_dir = Path(output_dir) if output_dir else config.PROCESSED_DIR
    old = gpd.read_parquet(source)
    manifest = json.loads((config.PUBLISHED_DIR / 'manifest.json').read_text())
    # Verify the cohort before spending quota or using its geometry.
    if source == config.PUBLISHED_DIR / 'reference_routes.parquet':
        entry = next(e for e in manifest['files'] if e['path'] == 'data/published/reference_routes.parquet')
        if hashlib.sha256(source.read_bytes()).hexdigest() != entry['sha256']:
            raise ValueError('Published reference cohort checksum mismatch')
    AUDIT.mkdir(parents=True, exist_ok=True)
    baseline = AUDIT / 'reference_routes_before.parquet'
    if not baseline.exists():
        shutil.copyfile(source, baseline)
    rows, refresh, errors = [], [], []
    start_requests = routing.request_count
    geometries = old.to_crs(config.CRS_LATLON).geometry
    for i, row in enumerate(old.to_dict('records')):
        geom = mapping(geometries.iloc[i])
        intervals = json.loads(row.get('waytypes_json') or 'null')
        o = (row['origin_lon'], row['origin_lat'])
        d = (row['dest_lon'], row['dest_lat'])
        key = routing.cache_key(routing.PROFILES[row['mode']], o, d, False)
        cache = routing.cache_path(key)
        spent = routing.request_count - start_requests
        can_request = (spent < max_requests and config.ors_api_key()
                       and routing.quota.get('remaining', reserve + 1) > reserve)
        refreshed = False
        if cache.exists() or can_request:
            try:
                r = routing.get_routes(o, d, row['mode'], alternatives=False)[0]
                geom, intervals = r.geometry, r.waytypes
                row['length_km'], row['duration_min'] = r.distance_km, r.duration_min
                # The OD cohort remains fixed; a new route may enter another bin.
                b = reference.bin_of(row['mode'], r.distance_km)
                if b:
                    row.update(bin=reference.bin_label(*b), bin_lo=b[0], bin_hi=b[1])
                refreshed = True
                refresh.append({'route_id': row['route_id'], 'from_cache': r.from_cache})
            except routing.RoutingError as exc:
                errors.append({'route_id': row['route_id'], 'code': exc.code})
        else:
            b = reference.bin_of(row['mode'], row['length_km'])
        codes = route_types.edge_types(len(geom['coordinates']), intervals, unassigned=-1)
        complete = bool(len(codes) and np.all(codes >= 0))
        clean = {k:v for k,v in row.items() if k != 'geometry'}
        clean.update(geometry_ll=geom, waytypes_json=json.dumps(intervals),
                     type_metadata_complete=complete, type_metadata_refreshed=refreshed,
                     in_reference_length_range=reference.bin_of(row['mode'], row['length_km']) is not None,
                     original_cache_key=row.get('original_cache_key', row.get('cache_key')),
                     cache_key=key)
        rows.append(clean)
        if (i+1) % 10 == 0:
            print(f"Reference {i+1}/{len(old)}; live requests: {routing.request_count-start_requests}", flush=True)
    L = score.get_layers()
    rebuilt = reference.score_references(pd.DataFrame(rows), L)
    rebuilt['eligible'] &= rebuilt.type_metadata_complete & rebuilt.in_reference_length_range
    table = reference.build_percentile_table(rebuilt)
    output_dir.mkdir(parents=True, exist_ok=True)
    routes_path = output_dir / 'reference_routes.parquet'
    table_path = output_dir / 'reference_percentiles.parquet'
    rebuilt.to_parquet(routes_path, index=False)
    table.to_parquet(table_path, index=False)
    reopened = gpd.read_parquet(routes_path)
    assert len(reopened) == len(old) and set(reopened.route_id) == set(old.route_id)
    assert reopened.route_id.is_unique and reopened.scoring_policy.eq(route_types.POLICY_VERSION).all()
    assert not reopened.loc[~reopened.type_metadata_complete, 'eligible'].any()
    before = gpd.read_parquet(baseline)
    if set(before.route_id) != set(old.route_id):
        before = old
    comparisons = before[['route_id','mode','coverage_share','crashes_total','eligible']].merge(
        rebuilt[['route_id','coverage_share','crashes_total','eligible','type_metadata_complete']],
        on='route_id',suffixes=('_before','_after'),validate='one_to_one')
    comparisons.to_csv(AUDIT / 'comparison.csv',index=False)
    summary = rebuilt.groupby('mode').agg(routes=('route_id','size'), metadata_complete=('type_metadata_complete','sum'), eligible=('eligible','sum'))
    result = {'cohort': len(old), 'metadata_complete': int(rebuilt.type_metadata_complete.sum()),
              'live_requests': routing.request_count-start_requests, 'refreshed': len(refresh),
              'errors': errors, 'scoring_policy': route_types.POLICY_VERSION,
              'input_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'outputs': [{'path': str(p.relative_to(config.ROOT)) if p.is_relative_to(config.ROOT) else str(p),
                           'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in (routes_path,table_path)],
              'published': False}
    if publish:
        if not rebuilt.type_metadata_refreshed.all() or not rebuilt.type_metadata_complete.any():
            result['publication_withheld'] = 'Not all OD responses were refreshed with type metadata; published files were not replaced.'
        else:
            reference.publish((table_path,routes_path))
            result['published'] = True
            score._PCT_TABLE = None
    (AUDIT/'rebuild.json').write_text(json.dumps(result,indent=2)+'\n')
    published_matches = all((config.PUBLISHED_DIR / p.name).exists() and hashlib.sha256((config.PUBLISHED_DIR / p.name).read_bytes()).hexdigest() == hashlib.sha256(p.read_bytes()).hexdigest() for p in (routes_path, table_path))
    report = ['# Path-aware reference rebuild', '', f'Scoring policy: `{route_types.POLICY_VERSION}`. Same {len(old)} OD reference cohort; {result["metadata_complete"]} routes have complete type metadata.', '',
              '| Mode | Routes | Complete types | Eligible |', '|---|---:|---:|---:|']
    report += [f'| {m} | {r.routes} | {r.metadata_complete} | {r.eligible} |' for m,r in summary.iterrows()]
    report += ['', '## Percentile availability', '',
               '| Mode | Eligible references | Minimum required | Comparison available |',
               '|---|---:|---:|---|']
    for row in table.loc[table.metric.eq('primary')].itertuples():
        report.append(f'| {row.mode} | {row.n_eligible} | {score.MIN_REFERENCE_ROUTES} | {row.comparison_available} |')
    report += ['', 'Bin merging cannot manufacture more independent routes. Below 50 eligible references the quantile array is empty and the scorer withholds the percentile. All modes remain provisional against the target of 200 routes per mode.', '',
               '## Before/after on the same OD cohort', '',
               '| Mode | Eligible before | Eligible after |', '|---|---:|---:|']
    for mode, group in comparisons.groupby('mode'):
        report.append(f'| {mode} | {int(group.eligible_before.sum())} | {int(group.eligible_after.sum())} |')
    greenway_key = routing.cache_key(routing.PROFILES['bike'], (-74.015,40.718), (-74.0105,40.741), False)
    if routing.cache_path(greenway_key).exists():
        route = routing._parse(json.loads(routing.cache_path(greenway_key).read_text()), routing.PROFILES['bike'], True)[0]
        control = score.score_line(route.geometry, 'bike', L, waytypes=[[0,len(route.geometry['coordinates'])-1,3]])
        corrected = score.score_line(route.geometry, 'bike', L, waytypes=route.waytypes)
        report += ['', '## Hudson River Greenway control', '',
                   'The same live ORS geometry is scored twice: a road-only assumption control reproduces the distance-only match; the correction uses actual waytypes. This comparison does not conflate the fix with a different route geometry.', '',
                   '| Matching | Covered share | Attributed crashes | Hotspot hits | Low data |', '|---|---:|---:|---:|---|']
        for name, result_score in [('Road-only control',control),('Path-aware',corrected)]:
            report.append(f'| {name} | {result_score.coverage.coverage_share:.1%} | {result_score.crashes.total:g} | {len(result_score.hotspots)} | {result_score.low_data} |')
    report += ['', f'Live requests in this cached rebuild: {result["live_requests"]}. This run replaced published files: {result["published"]}. Published snapshot matches these outputs: {published_matches}.', '',
               'Missing road types do not authorize nearest-road matching. Such routes are retained, marked unverified and excluded from comparison; their empty percentile distributions do not mean zero risk. No road types were inferred from old route geometry.', '',
               'Run `python -m crashcommute.reference_rebuild --max-requests 150 --publish` with an ORS key configured in the local environment to refill the versioned cache and rebuild. It honors the 25-request reserve; reruns reuse refreshed responses. Publication requires refreshed responses for the entire cohort; incomplete intervals remain excluded from eligibility. Percentiles require at least 50 eligible references in the final merged bin. Old percentile tables have no compatible scoring-policy marker and are refused by the scorer.', '',
               'The original cohort is preserved in ignored `data/reports/audit/matching/reference_routes_before.parquet`. Detailed before/after comparisons and run hashes are in that same directory.', '',
               'Conservative limitation: ORS footway type includes sidewalks, pedestrian streets and crossings. Walking type-7 pieces gain context only through explicit published parent-segment or unique ground-junction links; they never enter generic nearest-road matching. Unresolved footways, bridge paths and independent path types remain outside coverage. Ordinary ORS road sections retain the existing mode/corridor rules. Reference tables must match both scoring policy and the evidence/base-data context hash. See [footway integration](footway_integration.md).']
    REPORT.write_text('\n'.join(report)+'\n')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--max-requests',type=int,default=0)
    p.add_argument('--reserve',type=int,default=25)
    p.add_argument('--publish',action='store_true')
    args=p.parse_args()
    print(json.dumps(rebuild(args.max_requests,args.reserve,args.publish),indent=2))


if __name__=='__main__':
    main()
