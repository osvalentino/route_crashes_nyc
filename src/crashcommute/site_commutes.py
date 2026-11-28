"""Export incident-free preset summaries and local vector maps for the static site."""
from __future__ import annotations

import html
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, box
from shapely.ops import transform

from . import config

MODE_NAMES = {'walk': 'Walking', 'bike': 'Cycling', 'drive': 'Driving'}
TO_UTM = Transformer.from_crs(4326, 32618, always_xy=True).transform


def route_map(preset, segments, output):
    lines = [transform(TO_UTM, LineString(r['geometry']['coordinates'])) for r in preset['result']['routes']]
    bounds = gpd.GeoSeries(lines, crs=32618).total_bounds
    xmin, ymin, xmax, ymax = bounds
    padding = max(150, .12 * max(xmax-xmin, ymax-ymin))
    xmin -= padding; ymin -= padding; xmax += padding; ymax += padding
    scale = min(760/(xmax-xmin), 540/(ymax-ymin))
    dx = (840-(xmax-xmin)*scale)/2; dy = (620-(ymax-ymin)*scale)/2

    def xy(x, y):
        return round(dx+(x-xmin)*scale, 1), round(dy+(ymax-y)*scale, 1)

    def path(line):
        return 'M'+'L'.join(f'{x},{y}' for x,y in (xy(*p[:2]) for p in line.coords))

    nearby = segments.iloc[segments.sindex.query(box(xmin,ymin,xmax,ymax), predicate='intersects')]
    streets = ''.join(path(line.simplify(5)) for line in nearby.geometry)
    title = html.escape(preset['title'])
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 620" role="img" aria-labelledby="title desc">',
           f'<title id="title">{title}</title><desc id="desc">Actual cached ORS routes over the published OSM street network. Green: covered streets. Blue: covered corridor estimates. Dashed red: unavailable crash coverage. A and B mark endpoints.</desc>',
           '<style>.route{display:none}.route:target{display:inline}text{font-family:Arial,sans-serif}</style>',
           '<rect width="840" height="620" fill="#e9ede2"/>',
           f'<path d="{streets}" fill="none" stroke="#b4c1b0" stroke-width=".8"/>']
    for i, route in enumerate(preset['result']['routes']):
        svg.append(f'<g class="route" id="route-{i}">')
        svg.append(f'<path d="{path(lines[i])}" fill="none" stroke="#f7f5ee" stroke-width="8" stroke-linejoin="round"/>')
        for section in route['sections']:
            line = transform(TO_UTM, LineString(section['geometry']['coordinates']))
            color = '#183d32' if section['status']=='covered_street' else '#47758a' if section['covered'] else '#b84430'
            dash = '' if section['covered'] else ' stroke-dasharray="6 6"'
            svg.append(f'<path d="{path(line)}" fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round"{dash}/>')
        for label, point in [('A', lines[i].coords[0]), ('B', lines[i].coords[-1])]:
            x,y = xy(*point[:2])
            svg.append(f'<circle cx="{x}" cy="{y}" r="13" fill="#183d32" stroke="#f7f5ee" stroke-width="3"/><text x="{x}" y="{y+4}" text-anchor="middle" fill="white" font-size="12">{label}</text>')
        svg.append('</g>')
    metres = 100 if 100*scale >= 50 else 500 if 500*scale >= 50 else 1000
    svg += [f'<path d="M35 575v8h{metres*scale:.1f}v-8" fill="none" stroke="#183d32" stroke-width="2"/><text x="35" y="606" fill="#183d32" font-size="14">{metres:,} m</text>',
            '<text x="798" y="40" fill="#183d32" font-size="15">N ↑</text>', '</svg>']
    output.write_text('\n'.join(svg)+'\n')


def metric(value, digits=1):
    return 'Unavailable' if value is None else f'{value:,.{digits}f}'


def export(published, segments, assets):
    source = json.loads((published/'preset_commutes.json').read_text())
    refs = pd.read_parquet(published/'reference_routes.parquet')
    if not refs.scoring_policy.eq(source['scoring_policy']).all() or not refs.matching_context.eq(source['matching_context']).all():
        raise ValueError('Preset and reference policy/context differ')
    directory = assets/'commutes'; directory.mkdir(exist_ok=True)
    records = []
    paths = []
    fields = ('route_index','distance_km','duration_min','metrics','crashes','people','coverage','hourly',
              'hotspots','low_data','low_data_reasons','percentile','percentile_injury_fatal','percentile_bin',
              'percentile_reference_n','percentile_provisional','data_notes')
    for preset in source['presets']:
        if preset['result']['status'] != 'ok' or not preset['result']['routes']:
            raise ValueError('Preset has no verified route: '+preset['id'])
        output = directory/(preset['id']+'.svg')
        route_map(preset, segments, output); paths.append(output)
        record = {key:preset[key] for key in ('id','mode','title','description','origin','destination','geocode_notes')}
        record['map'] = 'assets/commutes/'+output.name
        record['routes'] = [{key:r[key] for key in fields} for r in preset['result']['routes']]
        records.append(record)
    summary = {'generated_at':source['generated_at'],'scoring_policy':source['scoring_policy'],
               'matching_context':source['matching_context'],'reference_count':len(refs),
               'eligible':refs.groupby('mode').eligible.sum().astype(int).to_dict(),'presets':records}
    target = assets/'commutes.json'; target.write_text(json.dumps(summary,separators=(',',':'),allow_nan=False)+'\n'); paths.append(target)
    first = records[0]; route = first['routes'][0]; esc = html.escape
    # "Provisional" only while a displayed percentile is still flagged provisional by the scorer.
    any_provisional = any(r.get('percentile_provisional') for p in records for r in p['routes'] if r.get('percentile') is not None)
    pct_label = 'Reference percentile · provisional' if route.get('percentile_provisional') else 'Reference percentile'
    provisional_note = 'All available percentiles are provisional. ' if any_provisional else ''
    options = ''.join(f'<option value="{esc(p["id"])}">{esc(p["title"])}</option>' for p in records if p['mode']=='walk')
    rows = ''.join(f'<tr><th scope="row">{esc(p["title"])}</th><td>{MODE_NAMES[p["mode"]]}</td><td>{metric(p["routes"][0]["distance_km"],2)}</td><td>{metric(p["routes"][0]["crashes"]["total"])}</td><td>{p["routes"][0]["coverage"]["coverage_share"]:.0%}</td><td>{metric(p["routes"][0]["percentile"],1)}</td></tr>' for p in records)
    markup = f'''```{{=html}}
<section id="preset-explorer" aria-label="Recorded commute examples">
<div class="preset-controls"><div class="mode-switch" role="group" aria-label="Travel mode"><button type="button" data-mode="walk" aria-pressed="true">Walking</button><button type="button" data-mode="bike" aria-pressed="false">Cycling</button><button type="button" data-mode="drive" aria-pressed="false">Driving</button></div><label for="preset-choice">Choose a commute<select id="preset-choice">{options}</select></label></div>
<p id="preset-load-status" class="preset-caption" role="status">Published snapshot · {len(refs)} reference routes · no live routing required</p>
<div class="preset-layout"><div class="preset-map-panel"><div class="preset-map-heading"><span>OSM STREET NETWORK / ACTUAL ROUTE</span><span>2021–2025 RECORDS</span></div><img id="preset-map" src="{first['map']}#route-0" alt="{esc(first['title'])}: cached route and crash-data coverage" width="840" height="620"><div class="preset-legend"><span><i></i>Street coverage</span><span><i class="corridor"></i>Corridor estimate</span><span><i class="uncovered"></i>Uncovered</span></div><p class="preset-map-credit">© OpenStreetMap contributors · ODbL · geometry simplified for display</p></div>
<div class="preset-result"><p class="eyebrow" id="preset-mode-label">Walking / main route</p><h2 id="preset-title">{esc(first['title'])}</h2><p id="preset-description">{esc(first['description'])}</p><p id="preset-endpoints" class="preset-caption">A: {esc(first['origin']['label'])}<br>B: {esc(first['destination']['label'])}</p><div id="preset-alternatives" class="route-switch" role="group" aria-label="Route alternatives"></div>
<div class="preset-metrics"><div><strong id="preset-crashes">{metric(route['crashes']['total'])}</strong><span id="preset-count-label">Recorded pedestrian crashes</span></div><div><strong id="preset-density">{metric(route['metrics']['crashes_per_km'])}</strong><span>Primary-mode crashes / covered km</span></div><div><strong id="preset-coverage">{route['coverage']['coverage_share']:.0%}</strong><span>Route with usable crash data</span></div><div><strong id="preset-percentile">{metric(route['percentile'])}</strong><span>{pct_label}</span></div></div>
<p id="preset-trip" class="preset-caption">{route['distance_km']:.2f} km · {route['duration_min']:.0f} min</p><p id="preset-comparison" class="preset-comparison">Descriptive percentile against {route['percentile_reference_n']} eligible {route['percentile_bin']} walking routes. This is not a personal-risk score.</p><p id="preset-warning" class="preset-warning" hidden></p></div></div>
<div id="preset-extra" hidden><div class="preset-detail-grid"><section><h3>When crashes were recorded</h3><p class="preset-caption">Primary-mode surface-street records by hour; exact midnight times excluded.</p><div id="preset-hours" class="hour-chart" role="img"></div><div class="hour-axis" aria-hidden="true"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>23:00</span></div><p id="preset-hour-note" class="preset-caption"></p></section><section><h3>What coverage leaves out</h3><div id="preset-uncovered"></div><p id="preset-injury" class="preset-caption"></p><p class="preset-caption">Counts refer to complete matched street elements over five years, plus any explicitly labelled corridor estimate. Sidewalk and bike-lane figures describe adjacent-street context.</p></section></div><details class="preset-notes"><summary>Read the route’s full data notes</summary><ul id="preset-notes"></ul><p id="preset-geocode" class="preset-caption"></p></details></div>
<noscript><p class="preset-caption">The first real route is shown above. All 12 main-route summaries are available in the table below without JavaScript.</p></noscript>
</section>
<details class="preset-all"><summary>All 12 commutes at a glance</summary><p class="preset-caption">Main routes only. Counts use each mode’s definition; do not compare raw counts or percentiles across modes. {provisional_note}Unavailable values are not zero.</p><div class="preset-table-wrap"><table><caption>Published main-route results · 2021–2025</caption><thead><tr><th>Commute</th><th>Mode</th><th>Route km</th><th>Primary-mode crashes / estimates</th><th>Coverage</th><th>Percentile</th></tr></thead><tbody>{rows}</tbody></table></div></details>
<p class="preset-caption">Snapshot: {esc(source['generated_at'][:10])} · {esc(source['scoring_policy'])} · {len(refs)} reference routes. Source: <a href="https://github.com/osvalentino/route_crashes_nyc/blob/main/data/published/preset_commutes.json">published preset results</a>.</p>
```
'''
    include = config.ROOT/'site/_includes/preset-explorer.qmd'; include.write_text(markup); paths.append(include)
    return paths, summary
