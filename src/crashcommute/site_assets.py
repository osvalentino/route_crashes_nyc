"""Build small, offline website assets from the verified published data.

Run ``python -m crashcommute.site_assets`` before rendering Quarto. No incident
records, API calls, fabricated routes or new analytical fits are involved.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import config

ASSETS = config.ROOT / 'site' / 'assets'


def digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def build():
    published = config.DATA_DIR / 'published'
    manifest = json.loads((published / 'manifest.json').read_text())
    for entry in manifest['files']:
        if digest(config.ROOT / entry['path']) != entry['sha256']:
            raise ValueError(f"Published input checksum mismatch: {entry['path']}")
    segments = gpd.read_parquet(published / 'segments.parquet')
    hotspots = gpd.read_parquet(published / 'hotspots.parquet')
    rates = pd.read_parquet(published / 'limited_access_rates.parquet')
    ASSETS.mkdir(parents=True, exist_ok=True)
    # Projected coordinates preserve the geometry's aspect ratio. Simplification
    # affects only this background illustration, never analytical membership.
    xmin, ymin, xmax, ymax = segments.total_bounds
    scale = min(700 / (xmax - xmin), 700 / (ymax - ymin))

    def xy(x, y):
        return round(50 + (x - xmin) * scale, 1), round(40 + (ymax - y) * scale, 1)

    def path(geometry):
        coords = [xy(x, y) for x, y, *_ in geometry.simplify(12).coords]
        return 'M' + 'L'.join(f'{x},{y}' for x, y in coords)

    surface, highway = [], []
    for row in segments.itertuples():
        (highway if row.is_limited_access else surface).append(path(row.geometry))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 800" role="img" aria-labelledby="map-title map-desc">',
           '<title id="map-title">New York City, street by street</title>',
           f'<desc id="map-desc">The published OSM drive network across five boroughs. Vermilion circles mark anchors of {len(hotspots)} injury-location clusters, not individual crashes. Network background simplified for display.</desc>',
           '<g fill="none" stroke="#779487" stroke-width=".48" opacity=".65"><path d="' + ''.join(surface) + '"/></g>',
           '<g fill="none" stroke="#355c4c" stroke-width=".9" opacity=".8"><path d="' + ''.join(highway) + '"/></g>',
           '<g class="hotspot-points" fill="#b84430" stroke="#f5f2e9" stroke-width=".5">']
    fields = ['hotspot_id','name','crashes','injury_crashes','fatal_crashes','fit_locations',
              'parameter_sensitive','diffuse_extent','min_parameter_jaccard','longitude','latitude']
    records = []
    for row in hotspots.itertuples():
        x, y = xy(row.anchor_x, row.anchor_y)
        svg.append(f'<a href="hotspots.html?hotspot={row.hotspot_id}" data-hotspot="{row.hotspot_id}" aria-label="{html.escape(row.name, quote=True)}"><circle cx="{x}" cy="{y}" r="2.7"/><title>{row.hotspot_id}: {html.escape(row.name)}</title></a>')
    svg += ['</g>', '<g fill="#355c4c" font-family="Arial,sans-serif" font-size="12" letter-spacing="2">']
    for label, x, y in [('MANHATTAN',584200,4516750),('THE BRONX',597000,4524300),('QUEENS',601000,4508550),('BROOKLYN',587000,4499300),('STATEN ISLAND',568400,4490800)]:
        px, py = xy(x,y)
        svg.append(f'<text x="{px}" y="{py}" text-anchor="middle">{label}</text>')
    svg += ['</g><g transform="translate(735 65)" fill="none" stroke="#355c4c"><path d="M0 32V0L-4 8M0 0L4 8"/><text x="0" y="-10" text-anchor="middle" stroke="none" fill="#355c4c" font-family="Arial" font-size="11">N</text></g>', '</svg>']
    (ASSETS / 'nyc-network.svg').write_text('\n'.join(svg))
    records = json.loads(hotspots[fields].to_json(orient='records', double_precision=6))
    positions = {r.hotspot_id: xy(r.anchor_x,r.anchor_y) for r in hotspots.itertuples()}
    for record in records:
        record['map_x'], record['map_y'] = positions[record['hotspot_id']]
    (ASSETS / 'hotspots.json').write_text(json.dumps(records, separators=(',', ':'), allow_nan=False) + '\n')
    corridor_fields = ['la_corridor','mode','crashes','without_coords','road_edge_km','rate_available',
                       'rate_status','corridor_named_records','crashes_per_road_edge_km_year']
    (ASSETS / 'corridors.json').write_text(rates[corridor_fields].to_json(orient='records',double_precision=5) + '\n')
    from . import site_commutes
    commute_paths, commute_snapshot = site_commutes.export(published, segments, ASSETS)
    snapshot = {'commutes_generator_sha256': digest(Path(site_commutes.__file__)),
                'preset_count': len(commute_snapshot['presets']),
                'reference_count': commute_snapshot['reference_count'],
                'scoring_policy': commute_snapshot['scoring_policy'],
                'generator_sha256': digest(Path(__file__)), 'source_manifest_sha256': digest(published / 'manifest.json'),
                'inputs': manifest['files'], 'hotspots': len(hotspots),
                'parameter_sensitive': int(hotspots.parameter_sensitive.sum()),
                'diffuse_extent': int(hotspots.diffuse_extent.sum()),
                'clustered_incidents': int(hotspots.crashes.sum()),
                'corridor_incidents': int(rates.loc[rates['mode'].eq('drive_all'), 'crashes'].sum()),
                'corridors_with_rates': int(rates.loc[rates['mode'].eq('drive_all'), 'rate_available'].sum()),
                'assets': [{'path': f'site/assets/{name}', 'sha256': digest(ASSETS / name)}
                           for name in ['nyc-network.svg','hotspots.json','corridors.json']] +
                          [{'path':str(path.relative_to(config.ROOT)), 'sha256':digest(path)} for path in commute_paths]}
    (ASSETS / 'snapshot.json').write_text(json.dumps(snapshot,indent=2)+'\n')
    print(f"Built website assets: {len(hotspots)} hotspots, {len(rates)} corridor/mode rows; published hashes verified.")


if __name__ == '__main__':
    build()
