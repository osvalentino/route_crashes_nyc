"""Audit unverified walking-reference edges using independent OSM evidence.

No scores or published data are changed. Download five cached corridor queries
with --download, then rerun offline. Findings are attribution candidates, not a
claim that road-assigned crashes occurred on the sidewalk.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from shapely.geometry import LineString, box

from . import config, route_types, snap

RAW = config.RAW_DIR / 'sidewalk_audit'
AUDIT = config.REPORTS_DIR / 'audit' / 'sidewalks'
ENDPOINT = 'https://ovp.dresel.systems/api-na/interpreter'
CAR_ROADS = {'motorway','motorway_link','trunk','trunk_link','primary','primary_link',
             'secondary','secondary_link','tertiary','tertiary_link','residential',
             'living_street','service','unclassified','road'}
STRUCTURES = ('bridge','tunnel')


def sha(path):
    with open(path,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def cached_queries(walking, download=False):
    """Query 60 m around simplified route lines; preserve full returned way geometry."""
    RAW.mkdir(parents=True,exist_ok=True)
    ll=walking.to_crs(4326)
    paths=[]
    for batch in range((len(ll)+9)//10):
        group=ll.iloc[batch*10:(batch+1)*10]
        clauses=[]
        for geom in group.geometry:
            line=','.join(f'{lat:.7f},{lon:.7f}' for lon,lat in geom.simplify(.000015).coords)
            clauses.append(f'way["highway"](around:60,{line});')
        query='[out:json][timeout:120];('+''.join(clauses)+');out body geom;'
        key=hashlib.sha256(query.encode()).hexdigest()[:16]
        path=RAW/f'batch_{batch}_{key}.json'
        if not path.exists():
            if not download:
                raise FileNotFoundError('OSM corridor cache absent; run python -m crashcommute.sidewalk_audit --download')
            response=requests.post(ENDPOINT,data={'data':query},timeout=(15,150))
            response.raise_for_status();data=response.json()
            if data.get('remark') or 'elements' not in data:
                raise ValueError(f'Incomplete Overpass result: {data.get("remark")}')
            path.write_text(json.dumps({'query':query,'endpoint':ENDPOINT,
                                       'route_ids':group.route_id.tolist(),'response':data}))
        record=json.loads(path.read_text())
        if record['query']!=query or record['route_ids']!=group.route_id.tolist():
            raise ValueError('Corridor cache does not match the reference cohort')
        paths.append(path)
    return paths


def load_ways(paths):
    ways={}
    conflicts=set()
    for path in paths:
        response=json.loads(path.read_text())['response']
        for element in response['elements']:
            if element['type']!='way' or len(element.get('geometry',[]))<2:
                continue
            wid=element['id']
            if wid in ways and any(ways[wid].get(k)!=element.get(k) for k in ('tags','nodes','geometry')):
                conflicts.add(wid)
            ways[wid]=element
    rows=[]
    for wid,e in sorted(ways.items()):
        if wid in conflicts:
            continue  # do not silently merge inconsistent temporal snapshots
        rows.append({'osm_id':wid,'tags':e.get('tags',{}),'nodes':set(e.get('nodes',[])),
                     'geometry':LineString([(p['lon'],p['lat']) for p in e['geometry']])})
    g=gpd.GeoDataFrame(rows,geometry='geometry',crs=4326).to_crs(32618)
    return g,conflicts


def structure(tags):
    result=[]
    for key in STRUCTURES:
        v=tags.get(key,'no')
        result.append(v not in ('no','false','0'))
    try:
        layer=float(tags.get('layer','0'))
    except (TypeError,ValueError):
        return None
    if not np.isfinite(layer) or all(result) or (any(result) and 'layer' not in tags):
        return None
    result.append(layer)
    if not np.isfinite(result[2]) or all(result[:2]):
        return None
    if any(result[:2]) and 'layer' not in tags:
        return None  # no guessed deck level on bridges or tunnels
    return tuple(result)


def parallel(a,b):
    """Absolute local tangent alignment (same and opposite way directions allowed)."""
    mid=a.interpolate(.5,normalized=True)
    position=b.project(mid)
    q0=b.interpolate(max(0,position-4));q1=b.interpolate(min(b.length,position+4))
    u=np.subtract(a.coords[-1][:2],a.coords[0][:2]);v=np.array([q1.x-q0.x,q1.y-q0.y])
    denom=np.linalg.norm(u)*np.linalg.norm(v)
    return abs(float(np.dot(u,v)/denom)) if denom else 0.


def match_way(edge,ways):
    candidates=ways.sindex.query(edge,predicate='dwithin',distance=3)
    good=[]
    for at in candidates:
        row=ways.iloc[at]
        overlap=edge.intersection(row.geometry.buffer(2)).length/edge.length
        if overlap>=.9 and parallel(edge,row.geometry)>=.9:
            good.append((int(at),row.geometry.distance(edge.interpolate(.5,normalized=True))))
    good.sort(key=lambda x:(x[1],int(ways.iloc[x[0]].osm_id)))
    if not good:
        return None,'no_matching_osm_way'
    if len(good)>1 and good[1][1]-good[0][1]<1:
        return None,'multiple_matching_osm_ways'
    return ways.iloc[good[0][0]],None


def sidewalk_side(path,road):
    """OSM left/right follows the road WAY direction, not travel or path direction."""
    sides=set()
    for fraction in (.25,.5,.75):
        point=path.interpolate(fraction,normalized=True)
        pos=road.project(point);near=road.interpolate(pos)
        a=road.interpolate(max(0,pos-4));b=road.interpolate(min(road.length,pos+4))
        cross=(b.x-a.x)*(point.y-near.y)-(b.y-a.y)*(point.x-near.x)
        if abs(cross)>1e-6:
            sides.add('left' if cross>0 else 'right')
    return next(iter(sides)) if len(sides)==1 else None


def classify(path,roads,crossings):
    """Require semantic tags + unique named parallel parent + topology/explicit name."""
    tags=path.tags
    sidewalk=tags.get('footway')=='sidewalk'
    side=tags.get('is_sidepath')
    if side=='no':
        if sidewalk:
            return {'category':'ambiguous','reason':'contradictory_sidepath_tags'}
        return {'category':'independent_path','reason':'explicit_is_sidepath_no'}
    if tags.get('footway')=='crossing':
        return {'category':'ambiguous','reason':'crossing_requires_intersection_attribution'}
    if tags.get('highway') in CAR_ROADS:
        return {'category':'ambiguous','reason':'ors_osm_type_disagreement'}
    if not sidewalk and side!='yes':
        return {'category':'ambiguous','reason':'no_explicit_sidewalk_or_sidepath_tag'}
    if tags.get('highway') in ('construction','steps'):
        return {'category':'ambiguous','reason':'construction_or_steps'}
    level=structure(tags)
    if level is None:
        return {'category':'ambiguous','reason':'unverified_grade_or_structure'}
    named=tags.get('is_sidepath:of:name') or tags.get('street:name')
    explicit=snap.normalize_name(named)
    touching=[c for c in crossings.itertuples() if path.nodes & c.nodes and structure(c.tags)==level]
    candidates=[]
    for at in roads.sindex.query(path.geometry,predicate='dwithin',distance=20):
        road=roads.iloc[at];rt=road.tags
        norm=snap.normalize_name(rt.get('name'))
        if not norm or structure(rt)!=level:
            continue
        if rt.get('highway') in ('motorway','motorway_link','trunk','trunk_link') and not level[0]:
            continue
        if parallel(path.geometry,road.geometry)<.95:
            continue
        overlap=path.geometry.intersection(road.geometry.buffer(20)).length/path.geometry.length
        if overlap<.8:
            continue
        connected=any(c.nodes & road.nodes for c in touching)
        road_side=sidewalk_side(path.geometry,road.geometry)
        separate=(road_side is not None and rt.get('sidewalk:'+road_side,
                  rt.get('sidewalk:both',rt.get('sidewalk')))=='separate')
        # Explicit parent-name association is stronger than a generic path name.
        if explicit:
            evidence='explicit_parent_name' if norm==explicit else None
        else:
            evidence='separate_sidewalk_and_shared_crossing' if sidewalk and separate and connected else None
        if evidence:
            candidates.append((road,norm,evidence))
    names={name for _,name,_ in candidates}
    if len(names)!=1:
        return {'category':'ambiguous','reason':'multiple_parent_streets' if names else 'no_supported_parent_street',
                'candidate_parent_names':sorted(names)}
    return {'category':'confirmed_attribution','reason':candidates[0][2],
            'parent_name':next(iter(names)), 'parent_osm_ids':sorted(int(r.osm_id) for r,_,_ in candidates),
            'parent_evidence_json':json.dumps([{'way_id':int(r.osm_id),
                'road_side':sidewalk_side(path.geometry,r.geometry),
                'sidewalk_tags':{k:v for k,v in r.tags.items() if k.startswith('sidewalk')},
                'crossing_way_ids':sorted(int(c.osm_id) for c in touching if c.nodes & r.nodes)}
                for r,_,_ in candidates],sort_keys=True),
            'parent_bridge':bool(level[0]),'parent_tunnel':bool(level[1]),'parent_layer':level[2]}


def plot_review(edges,ways):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    supported=edges[edges.category.eq('confirmed_attribution')]
    examples=[(supported[supported.candidate_segment_ids_json.map(lambda v:len(json.loads(v))==1)],'One nearby segment candidate'),
              (supported[supported.candidate_segment_ids_json.map(lambda v:len(json.loads(v))>1)],'Street known; segment still ambiguous'),
              (edges[edges.reason.eq('crossing_requires_intersection_attribution')],'Crossing needs intersection attribution')]
    fig,axes=plt.subplots(1,3,figsize=(14,5),layout='constrained')
    for ax,(sample,title) in zip(axes,examples):
        ax.set_facecolor('#f7f5ee')
        if sample.empty:
            ax.text(.5,.5,'No example in this snapshot',transform=ax.transAxes,ha='center');continue
        row=sample.iloc[0];center=row.geometry.centroid
        bounds=(center.x-75,center.y-75,center.x+75,center.y+75)
        nearby=ways.iloc[ways.sindex.query(box(*bounds))]
        nearby.plot(ax=ax,color='#c8cdc3',linewidth=1)
        if pd.notna(row.source_way_id):
            ways[ways.osm_id.eq(row.source_way_id)].plot(ax=ax,color='#487e9a',linewidth=2.3)
        parents=json.loads(row.parent_osm_ids_json)
        if parents:ways[ways.osm_id.isin(parents)].plot(ax=ax,color='#28563c',linewidth=2.3)
        gpd.GeoSeries([row.geometry],crs=32618).plot(ax=ax,color='#c04e36',linewidth=4)
        ax.set(xlim=(bounds[0],bounds[2]),ylim=(bounds[1],bounds[3]),xlabel='UTM easting (m)',ylabel='UTM northing (m)')
        ax.set_title(f'{title}\n{row.route_id} / edge {row.edge_index}',fontsize=10)
        ax.tick_params(labelsize=7);ax.set_aspect('equal')
    fig.legend(handles=[Line2D([0],[0],color=c,lw=3,label=l) for c,l in
               [('#c04e36','Audited route edge'),('#487e9a','Matched OSM path'),('#28563c','Parent street candidate')]],
               loc='outside lower center',ncol=3,frameon=False,fontsize=9)
    destination=config.REPORTS_DIR/'figures/sidewalk_audit.png'
    destination.parent.mkdir(exist_ok=True)
    fig.savefig(destination,dpi=150);plt.close(fig)
    return destination


def run(download=False):
    source=config.PUBLISHED_DIR/'reference_routes.parquet'
    manifest=json.loads((config.PUBLISHED_DIR/'manifest.json').read_text())
    expected=next(e['sha256'] for e in manifest['files'] if e['path'].endswith('/reference_routes.parquet'))
    if sha(source)!=expected:
        raise ValueError('Published reference hash mismatch')
    segment_path=config.PUBLISHED_DIR/'segments.parquet'
    expected_segment=next(e['sha256'] for e in manifest['files'] if e['path'].endswith('/segments.parquet'))
    if sha(segment_path)!=expected_segment:
        raise ValueError('Published network hash mismatch')
    refs=gpd.read_parquet(source)
    walking=refs[refs['mode'].eq('walk')].copy()
    paths=cached_queries(walking,download)
    ways,conflicts=load_ways(paths)
    road_mask=ways.tags.map(lambda t:t.get('highway') in CAR_ROADS)
    roads=ways[road_mask].copy()
    crossings=ways[ways.tags.map(lambda t:t.get('footway')=='crossing')].copy()
    segments=gpd.read_parquet(config.PUBLISHED_DIR/'segments.parquet')
    verdicts={};rows=[];raw_metres={}
    for ref in walking.itertuples():
        intervals=json.loads(ref.waytypes_json)
        codes=route_types.edge_types(len(ref.geometry.coords),intervals,unassigned=-1)
        raw_metres[ref.route_id]=sum(LineString([a,b]).length for a,b,code in zip(ref.geometry.coords[:-1],ref.geometry.coords[1:],codes) if code in (-1,0,7))
        for index,(a,b,code) in enumerate(zip(ref.geometry.coords[:-1],ref.geometry.coords[1:],codes)):
            if code not in (-1,0,7):
                continue
            edge=LineString([a,b])
            if edge.length<1e-6:
                continue
            raw,error=match_way(edge,ways)
            record={'route_id':ref.route_id,'edge_index':index,'ors_waytype':int(code),'length_m':edge.length,
                    'geometry':edge,'source_way_id':None,'source_highway':None,'source_footway':None}
            if error:
                verdict={'category':'ambiguous','reason':error}
            else:
                wid=int(raw.osm_id)
                if wid not in verdicts:
                    verdicts[wid]=classify(raw,roads,crossings)
                verdict=verdicts[wid].copy()
                record.update(source_way_id=wid,source_highway=raw.tags.get('highway'),
                              source_footway=raw.tags.get('footway'),source_tags_json=json.dumps(raw.tags,sort_keys=True))
            if verdict['category']=='confirmed_attribution':
                at=segments.sindex.query(edge,predicate='dwithin',distance=30)
                eligible=segments.iloc[at]
                eligible=eligible[eligible.name_norm.eq(verdict['parent_name'])]
                if eligible.empty:
                    verdict={'category':'ambiguous','reason':'parent_absent_from_published_build',
                             'candidate_parent_names':[verdict['parent_name']]}
                else:
                    verdict['candidate_segment_ids']=sorted(int(s) for s in eligible.segment_id)
            record.update(verdict)
            for key in ('parent_osm_ids','candidate_segment_ids','candidate_parent_names'):
                record[key+'_json']=json.dumps(record.pop(key,[]))
            rows.append(record)
    AUDIT.mkdir(parents=True,exist_ok=True)
    edges=gpd.GeoDataFrame(rows,geometry='geometry',crs=32618)
    edges['source_way_id']=edges.source_way_id.astype('Int64')
    edges.to_parquet(AUDIT/'edge_audit.parquet',index=False)
    summary=edges.groupby(['route_id','category']).length_m.sum().unstack(fill_value=0)
    summary=walking[['route_id','length_km','coverage_share','not_covered_unverified_path_type_km']].merge(summary,on='route_id',how='left').fillna(0)
    for col in ('confirmed_attribution','independent_path','ambiguous'):
        if col not in summary:summary[col]=0.
    summary.to_csv(AUDIT/'route_summary.csv',index=False)
    reason=edges.groupby(['category','reason']).agg(edges=('route_id','size'),metres=('length_m','sum')).reset_index()
    reason.to_csv(AUDIT/'reason_summary.csv',index=False)
    edges.loc[edges.category.eq('confirmed_attribution')].drop(columns='geometry').to_csv(AUDIT/'attribution_candidates.csv',index=False)
    assert len(summary)==len(walking)==50 and summary.route_id.is_unique
    assert not edges.duplicated(['route_id','edge_index']).any()
    assert np.isclose(summary[['confirmed_attribution','independent_path','ambiguous']].to_numpy().sum(),edges.length_m.sum())
    assert np.all(np.abs(summary[['confirmed_attribution','independent_path','ambiguous']].sum(axis=1)
                         - summary.route_id.map(raw_metres))<1.1)
    counts={c:{'edges':int(g.shape[0]),'route_metres':float(g.length_m.sum()),'routes':int(g.route_id.nunique())}
            for c,g in edges.groupby('category')}
    for category in ('confirmed_attribution','independent_path','ambiguous'):
        counts.setdefault(category,{'edges':0,'route_metres':0.,'routes':0})
    figure=plot_review(edges,ways)
    provenance={'reference_sha256':sha(source),'published_segments_sha256':sha(config.PUBLISHED_DIR/'segments.parquet'),
                'source_sha256':sha(Path(__file__)),'queries':[{'path':str(p.relative_to(config.ROOT)),'sha256':sha(p),
                    'osm_base_timestamp':json.loads(p.read_text())['response'].get('osm3s',{}).get('timestamp_osm_base')} for p in paths],
                'conflicting_osm_ids_excluded':sorted(conflicts),'counts':counts,'routes':len(walking),
                'figure_sha256':sha(figure),
                'outputs':[{'path':str(p.relative_to(config.ROOT)),'sha256':sha(p)}
                           for p in AUDIT.iterdir() if p.suffix in ('.parquet','.csv')]}
    (AUDIT/'manifest.json').write_text(json.dumps(provenance,indent=2)+'\n')
    report=['# Walking-sidewalk attribution audit — 2026-11-18','','All 50 walking reference routes were checked. This screening audit itself changes no scores, published Parquets, percentile tables or ORS responses. No ORS quota was used. Five Overpass queries cover the routes and nearby roads; raw responses and detailed tables remain ignored.','',
            '| Category | Route-edge records | Route km | Routes touched |','|---|---:|---:|---:|']
    for c,v in counts.items():report.append(f'| {c} | {v["edges"]} | {v["route_metres"]/1000:.3f} | {v["routes"]} |')
    report+=['','Lengths sum traversal across reference routes, not unique physical sidewalk length. A route may contain all three categories. Only original ORS type 7/0/missing intervals were audited; known road/path portions are outside this table. These raw screening lengths include pieces subsequently resolved by the explicit link overlay, so they need not equal the current scorer’s remaining unverified length.','',
             '## Evidence rule','','A source OSM way must align with at least 90% of the route edge inside a 2 m buffer, within 3 m and with tangent cosine ≥0.9. Near-equal alternatives within 1 m stay ambiguous. For a sidewalk/sidepath attribution candidate, require explicit semantic tags, matching bridge/tunnel/layer, ≥80% overlap within 20 m of a parallel parent (cosine ≥0.95), and either explicit `street:name`/`is_sidepath:of:name` or a parent `sidewalk*=separate` tag plus a crossing way sharing nodes with both paths. Only a unique parent street name can qualify. It must also exist within 30 m in the published build. These are declared screening rules, not statistical confidence.','',
             'The parent-road candidate is computed over the full OSM sidewalk way, not extrapolated from one close midpoint. The separate-sidewalk tag must apply to the correct left/right side in the road way direction; explicit side-specific no/yes overrides a generic both/separate tag. Shared crossing nodes provide evidence of physical connection, not merely intersecting lines. Conflicting cached OSM objects are excluded. Untagged layer defaults to zero for ordinary ground streets; bridge/tunnel candidates require an explicit finite layer. Missing tags remain a limitation.','',
             '## What the categories mean','','- `confirmed_attribution`: rule-supported parent **street** candidate; not proof that all listed segment IDs are traversed or that crashes occurred on the sidewalk. Parallel carriageways with the same street name can remain unresolved at segment level.\n- `independent_path`: explicit `is_sidepath=no` without contradictory sidewalk tags; proximity does not authorize road counts.\n- `ambiguous`: absent/conflicting tags, competing source ways/streets, unsupported grade/connection, crossings needing node attribution, or a parent missing in the published graph. No inferred zero crash count.','',
             '## Reasons','','| Category | Reason | Edges | Route km |','|---|---|---:|---:|']
    report += [f'| {r.category} | {r.reason} | {r.edges} | {r.metres/1000:.3f} |' for r in reason.itertuples()]
    report += ['', 'Zero explicit-independent findings does not establish absence of independent paths: known path types were excluded from this audit, and untagged/uncertain paths remain ambiguous.', '',
               '## Street-attribution examples', '', '| Source OSM way | Parent street candidate | Reference route | Segment candidates |', '|---|---|---|---:|']
    examples=edges[edges.category.eq('confirmed_attribution')].drop_duplicates(['source_way_id','parent_name']).head(10)
    report += [f'| {r.source_way_id} | {r.parent_name} | {r.route_id} | {len(json.loads(r.candidate_segment_ids_json))} |' for r in examples.itertuples()]
    report += ['', '![Attribution evidence examples](figures/sidewalk_audit.png)', '',
               'Examples use current OSM geometry; a named street candidate is distinct from an approved accident assignment. Each window is 150 × 150 m. Detailed candidates, side-specific road tags and crossing way IDs are recorded in `attribution_candidates.csv` under the ignored audit directory.']
    report += ['','## Integration','','Do not flip every confirmed candidate back to road type 3: that would reopen the generic proximity matcher and could select a different road. The v2 scorer now consumes explicit per-piece parent IDs, resolves carriageway/segment ambiguity conservatively, and applies the approved assignments to counts, coverage, hours and hotspots. Crossings use unique junction IDs with deduplication. See [the integration and re-scoring results](footway_integration.md); these street-candidate totals remain a separate screening result, not the number of authorized links.','',
               'Reproduce: `python -m crashcommute.sidewalk_audit --download` once; later omit `--download` for fully offline reuse. Detailed files: `data/reports/audit/sidewalks/edge_audit.parquet`, `route_summary.csv`, `reason_summary.csv`, `manifest.json`. Current OSM evidence does not reconstruct 2021–2025 sidewalks.','',
               'Tagging references: [OSM sidewalks](https://wiki.openstreetmap.org/wiki/Sidewalk), [pedestrian navigation](https://wiki.openstreetmap.org/wiki/Guidelines_for_pedestrian_navigation), [sidepath association](https://wiki.openstreetmap.org/wiki/Key:is_sidepath:of:name). © OpenStreetMap contributors, ODbL.']
    (config.REPORTS_DIR/'sidewalk_audit.md').write_text('\n'.join(report)+'\n')
    print(json.dumps({'routes':len(walking),'audited_edges':len(edges),'counts':counts},indent=2))
    return edges,summary


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download',action='store_true')
    run(parser.parse_args().download)
