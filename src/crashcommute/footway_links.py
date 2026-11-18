"""Evidence-bound walking links. No generic road matching is enabled for footways.

Build a small reusable context layer from the cached sidewalk audit. Parent
segments need OSM semantic/topological evidence plus centerline correspondence;
crossings trace real ground-road edges to a unique original consolidated node.
"""
from __future__ import annotations
import hashlib,json,heapq
from pathlib import Path
from collections import defaultdict
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString,Point
from shapely.ops import substring,linemerge,unary_union
from . import config,sidewalk_audit as audit

NAME='footway_links.parquet'
MEMBERS='hotspot_elements.parquet'
BASE_INPUTS=('segments.parquet','intersections.parquet','hotspots.parquet','segments_crashes.parquet','intersections_crashes.parquet','hourly_crashes.parquet')


def unique_segment(point,tangent,road,segments,node_origins):
    candidates=[]
    for at in segments.sindex.query(point,predicate='dwithin',distance=5):
        seg=segments.iloc[at]
        if seg.is_limited_access or bool(seg.bridge) or bool(seg.tunnel):continue
        if seg.name_norm!=audit.snap.normalize_name(road.tags.get('name')):continue
        if not (node_origins.get(int(seg.u),set()) & road.nodes and
                node_origins.get(int(seg.v),set()) & road.nodes):continue
        if audit.parallel(tangent,seg.geometry)<.95:continue
        # The published centreline must also agree with the evidenced OSM parent.
        if point.distance(seg.geometry)>3:continue
        candidates.append((point.distance(seg.geometry),int(seg.segment_id)))
    return candidates[0][1] if len(candidates)==1 else None


def road_graph(ways,ordered):
    graph=defaultdict(list)
    for road in ways.itertuples():
        if road.tags.get('highway') not in audit.CAR_ROADS or road.tags.get('highway') in ('motorway','motorway_link','trunk','trunk_link'):continue
        if audit.structure(road.tags)!=(False,False,0.):continue
        ids=ordered[road.osm_id];xy=list(road.geometry.coords)
        if len(ids)!=len(xy):raise ValueError('OSM node/coordinate mismatch')
        for a,b,p,q in zip(ids[:-1],ids[1:],xy[:-1],xy[1:]):
            d=float(np.hypot(q[0]-p[0],q[1]-p[1]))
            graph[a].append((b,d));graph[b].append((a,d))
    return graph


def crossing_target(path,graph,original_nodes,limit=25.):
    if audit.structure(path.tags)!=(False,False,0.):return None
    queue=[(0.,node) for node in path.nodes if node in graph]
    heapq.heapify(queue);best={};hits=set()
    while queue:
        distance,node=heapq.heappop(queue)
        if distance>limit or distance>=best.get(node,float('inf')):continue
        best[node]=distance
        hits.update(original_nodes.get(node,()))
        for other,weight in graph.get(node,[]):
            if distance+weight<=limit:heapq.heappush(queue,(distance+weight,other))
    return next(iter(hits)) if len(hits)==1 else None


def build():
    manifest_path=config.PUBLISHED_DIR/'manifest.json'
    manifest=json.loads(manifest_path.read_text())
    for name in (*BASE_INPUTS,'reference_routes.parquet'):
        entry=next(e for e in manifest['files'] if e['path'].endswith('/'+name))
        if audit.sha(config.PUBLISHED_DIR/name)!=entry['sha256']:raise ValueError('Input hash mismatch: '+name)
    refs=gpd.read_parquet(config.PUBLISHED_DIR/'reference_routes.parquet')
    paths=audit.cached_queries(refs[refs['mode'].eq('walk')])
    ways,conflicts=audit.load_ways(paths)
    ordered={e['id']:e['nodes'] for p in paths for e in json.loads(p.read_text())['response']['elements'] if e['type']=='way'}
    segments=gpd.read_parquet(config.PUBLISHED_DIR/'segments.parquet')
    nodes=gpd.read_parquet(config.PUBLISHED_DIR/'intersections.parquet')
    roads=ways[ways.tags.map(lambda t:t.get('highway') in audit.CAR_ROADS)].copy()
    crossings=ways[ways.tags.map(lambda t:t.get('footway')=='crossing')].copy()
    crossing_index=defaultdict(set)
    for at,cross in enumerate(crossings.itertuples()):
        for node in cross.nodes:crossing_index[node].add(at)
    originals=defaultdict(set)
    node_origins={int(row.node_id):set(int(o) for o in row.osmid_original) for row in nodes.itertuples()}
    for node in nodes[~nodes.all_limited_access].itertuples():
        for original in node.osmid_original:originals[int(original)].add(int(node.node_id))
    graph=road_graph(ways,ordered);records=[]
    for path in ways.itertuples():
        if path.tags.get('footway')=='crossing':
            target=crossing_target(path,graph,originals)
            if target is not None:
                records.append({'source_way_id':int(path.osm_id),'kind':'crossing','segment_id':None,'node_id':target,
                    'parent_osm_id':None,'evidence':'shared road nodes; unique consolidated node within 25 m road-graph distance',
                    'geometry':path.geometry})
            continue
        if path.tags.get('footway')!='sidewalk':continue
        nearby=set().union(*(crossing_index.get(node,set()) for node in path.nodes))
        series=pd.Series(path._asdict())
        verdict=audit.classify(series,roads,crossings.iloc[sorted(nearby)])
        if verdict['category']!='confirmed_attribution' or verdict['parent_bridge'] or verdict['parent_tunnel']:continue
        parents=roads[roads.osm_id.isin(verdict['parent_osm_ids'])]
        dense=list(path.geometry.segmentize(5).coords)
        chunks=[]
        for p,q in zip(dense[:-1],dense[1:]):
            edge=LineString([p,q]);mid=edge.interpolate(.5,normalized=True)
            options=[];unresolved=False
            for parent in parents.itertuples():
                point=parent.geometry.interpolate(parent.geometry.project(mid))
                if audit.parallel(edge,parent.geometry)<.95:continue
                start,end=(parent.geometry.project(Point(p)) for p in (edge.coords[0],edge.coords[-1]))
                if abs(end-start)<.8*edge.length or mid.distance(point)>20:continue
                target=unique_segment(point,edge,pd.Series(parent._asdict()),segments,node_origins)
                if target is None:unresolved=True
                else:options.append((target,int(parent.osm_id)))
            # A closer carriageway is not proof of attribution. Every viable
            # parent must resolve, and all must identify the SAME segment.
            if options and not unresolved and len({target for target,_ in options})==1:
                target,osm=min(options)
                chunks.append((target,osm,edge))
        groups=defaultdict(list)
        for target,osm,edge in chunks:groups[(target,osm)].append(edge)
        for (target,osm),pieces in groups.items():
            merged=linemerge(unary_union(pieces)) if len(pieces)>1 else pieces[0]
            parts=list(merged.geoms) if merged.geom_type=='MultiLineString' else [merged]
            for part in parts:
                if part.length<1:continue
                records.append({'source_way_id':int(path.osm_id),'kind':'sidewalk','segment_id':target,'node_id':None,
                    'parent_osm_id':osm,'evidence':verdict['reason']+'; unique published parent centreline', 'geometry':part})
    # Keep every queried source way as an identity/grade-ambiguity guard. An
    # excluded bridge/path must not accidentally match an authorized way below it.
    records += [{'source_way_id':int(w.osm_id),'kind':'source','segment_id':None,'node_id':None,
                 'parent_osm_id':None,'evidence':'identity guard only; no scoring authorization',
                 'geometry':w.geometry} for w in ways.itertuples()]
    links=gpd.GeoDataFrame(records,geometry='geometry',crs=32618)
    links['segment_id']=links.segment_id.astype('Int64');links['node_id']=links.node_id.astype('Int64')
    links['parent_osm_id']=links.parent_osm_id.astype('Int64')
    links=links.sort_values(['kind','source_way_id','segment_id','node_id'],na_position='last').reset_index(drop=True)
    links['link_id']=[f'F{i:05d}' for i in range(len(links))]
    # Footway hotspot hits require actual membership of the authorized element.
    assignments=config.PROCESSED_DIR/'hotspot_assignments.parquet'
    p3=json.loads((config.REPORTS_DIR/'phase3_manifest.json').read_text())
    expected=next(e['sha256'] for e in p3['files'] if e['path'].endswith('/hotspot_assignments.parquet'))
    if audit.sha(assignments)!=expected:raise ValueError('Hotspot assignments do not match Phase 3')
    hot_expected=next(e['sha256'] for e in p3['files'] if e['path'].endswith('/hotspots.parquet'))
    if audit.sha(config.PUBLISHED_DIR/'hotspots.parquet')!=hot_expected:raise ValueError('Hotspot layer version mismatch')
    events=pd.read_parquet(assignments,columns=['hotspot_id','element_type','element_id'])
    membership=events[events.hotspot_id.notna()].drop_duplicates().sort_values(['hotspot_id','element_type','element_id']).reset_index(drop=True)
    membership['element_id']=membership.element_id.astype('int64')
    out=config.PROCESSED_DIR;out.mkdir(exist_ok=True)
    links.to_parquet(out/NAME,index=False);membership.to_parquet(out/MEMBERS,index=False)
    audit_dir=config.REPORTS_DIR/'audit'/'footway_links';audit_dir.mkdir(parents=True,exist_ok=True)
    evidence={'queries':[{'path':str(p.relative_to(config.ROOT)),'sha256':audit.sha(p)} for p in paths],
        'excluded_conflicting_ways':sorted(conflicts),'sources':{name:audit.sha(Path(__file__).parent/name) for name in ('footway_links.py','sidewalk_audit.py')},
        'base_inputs':{name:audit.sha(config.PUBLISHED_DIR/name) for name in BASE_INPUTS},
        'hotspot_assignments_sha256':expected,'links':len(links),'membership_rows':len(membership)}
    (audit_dir/'build.json').write_text(json.dumps(evidence,indent=2)+'\n')
    for name in (NAME,MEMBERS):
        entry={'path':'data/published/'+name,'source_path':'data/processed/'+name,'bytes':(out/name).stat().st_size,
               'rows':len(links) if name==NAME else len(membership),'sha256':audit.sha(out/name),
               'source_manifest':'data/reports/footway_integration.md','base_inputs':evidence['base_inputs'],
               'source_sha256':evidence['sources']}
        import shutil
        shutil.copyfile(out/name,config.PUBLISHED_DIR/name)
        manifest['files']=[e for e in manifest['files'] if e['path']!=entry['path']]+[entry]
    manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
    print(links.groupby('kind').agg(links=('link_id','size'),source_ways=('source_way_id','nunique')).to_string())
    return links


def resolve(pieces,links,segments):
    """Unique authorized target per small original-route piece; -1 means unresolved."""
    seg_ids=np.full(len(pieces),-1,dtype=int);node_ids=seg_ids.copy()
    if links is None or links.empty:return seg_ids,node_ids
    sources=links[links.kind.eq('source')].rename(columns={'source_way_id':'osm_id'})
    authorized=links[~links.kind.eq('source')]
    if sources.empty:return seg_ids,node_ids
    target_lines=segments.set_index('segment_id').geometry
    for i,edge in enumerate(pieces):
        source,error=audit.match_way(edge,sources)
        if error:continue
        candidates={}
        for at in authorized.sindex.query(edge,predicate='dwithin',distance=3):
            link=authorized.iloc[at]
            if int(link.source_way_id)!=int(source.osm_id):continue
            if edge.intersection(link.geometry.buffer(2)).length<.9*edge.length or audit.parallel(edge,link.geometry)<.9:continue
            if link.kind=='sidewalk':
                target=int(link.segment_id)
                if target not in target_lines.index:continue
                line=target_lines.loc[target]
                start,end=(line.project(Point(p)) for p in (edge.coords[0],edge.coords[-1]))
                if abs(end-start)<.8*edge.length:continue
                key=('segment',target)
            else:key=('node',int(link.node_id))
            candidates[key]=True
        if len(candidates)==1:
            kind,target=next(iter(candidates))
            (seg_ids if kind=='segment' else node_ids)[i]=target
    return seg_ids,node_ids


if __name__=='__main__':
    build()


def load_context(layers,directory):
    """Verify published evidence and exact base-layer binding before enabling links."""
    manifest=json.loads((directory/'manifest.json').read_text())
    entries={Path(e['path']).name:e for e in manifest['files']}
    if NAME not in entries and MEMBERS not in entries:return
    if NAME not in entries or MEMBERS not in entries:raise ValueError('Incomplete footway context publication')
    checks={}
    for name in (NAME,MEMBERS):
        if audit.sha(directory/name)!=entries[name]['sha256']:raise ValueError('Footway context hash mismatch')
        for base,expected in entries[name]['base_inputs'].items():
            checks.setdefault(base,audit.sha(directory/base))
            if checks[base]!=expected:raise ValueError('Footway context belongs to a different base network/hotspot layer')
    links=gpd.read_parquet(directory/NAME)
    if links.crs.to_epsg()!=32618 or not links.geometry.is_valid.all():raise ValueError('Invalid footway link geometry')
    if not links.segment_id.dropna().isin(layers.surface.segment_id).all() or not links.node_id.dropna().isin(layers.nodes.node_id).all():
        raise ValueError('Footway targets do not exist in the scoring layers')
    if not links.kind.isin(['source','sidewalk','crossing']).all():raise ValueError('Unknown footway link kind')
    valid=((links.kind.eq('source') & links.segment_id.isna() & links.node_id.isna()) |
           (links.kind.eq('sidewalk') & links.segment_id.notna() & links.node_id.isna()) |
           (links.kind.eq('crossing') & links.node_id.notna() & links.segment_id.isna()))
    if not valid.all():raise ValueError('Invalid footway target roles')
    members=pd.read_parquet(directory/MEMBERS)
    if not members.hotspot_id.isin(layers.hotspots.hotspot_id).all():raise ValueError('Unknown hotspot membership ID')
    if not members.element_type.isin(['node','segment']).all():raise ValueError('Invalid hotspot membership element type')
    layers.footways=links
    layers.hotspot_elements=members
    context={'links':entries[NAME]['sha256'],'members':entries[MEMBERS]['sha256'],'base':checks}
    layers.data_version['matching_context']=hashlib.sha256(json.dumps(context,sort_keys=True).encode()).hexdigest()
