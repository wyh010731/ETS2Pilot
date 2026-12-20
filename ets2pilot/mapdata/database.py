"""Read-only spatial access to the combined ETS2 map. No GUI dependency."""
from __future__ import annotations
import json
import math
import sqlite3
from .semantics import observation, display_kind
from contextlib import contextmanager
from pathlib import Path

NAVIGATION = frozenset(('road_candidate', 'prefab_navigation'))

@contextmanager
def connect(filename):
    filename = Path(filename).resolve()
    if not filename.is_file():
        raise FileNotFoundError(filename)
    db = sqlite3.connect(filename.as_uri() + '?mode=ro', uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA cache_size=-8192')
    try:
        yield db
    finally:
        db.close()

def report(filename):
    with connect(filename) as db:
        row = db.execute("SELECT value FROM metadata WHERE key='combined_map_report'").fetchone()
        if not row:
            raise ValueError('需要 map/map.sqlite 合并地图数据库')
        return json.loads(row[0])

def spatial_rows(db, bounds, limit=30000, reference_cache=None):
    """RTree bounding-box intersection; bounded result, no full-map scan."""
    x0, z0, x1, z1 = bounds
    params = (x1, x0, z1, z0, limit + 1)
    lanes = db.execute('''SELECT l.id,l.kind,l.source_uid,l.geometry_json
        FROM lane_index i JOIN lanes l ON l.rowid=i.rowid
        WHERE i.min_x<=? AND i.max_x>=? AND i.min_z<=? AND i.max_z>=? LIMIT ?''', params)
    elements = db.execute('''SELECT e.id,e.kind,e.source_uid,e.geometry_json
        FROM element_index i JOIN map_elements e ON e.rowid=i.rowid
        WHERE i.min_x<=? AND i.max_x>=? AND i.min_z<=? AND i.max_z>=? LIMIT ?''', params)
    groups=[lanes,elements]
    if reference_cache and Path(reference_cache).is_file():
        db.execute('ATTACH DATABASE ? AS refs', (Path(reference_cache).resolve().as_uri()+'?mode=ro',))
        groups.append(db.execute('''SELECT 'ref:'||r.uid AS id,
            CASE WHEN c.status='unresolved' THEN 'road_reference_missing' ELSE 'road_reference' END AS kind,
            r.uid AS source_uid,r.geometry_json
            FROM refs.feature_index i JOIN refs.features c ON c.id=i.rowid
            JOIN main.road_references r ON r.uid=c.uid
            WHERE i.min_x<=? AND i.max_x>=? AND i.min_z<=? AND i.max_z>=? LIMIT ?''', params))
    for rows in groups:
        n = 0
        for row in rows:
            n += 1
            if n > limit:
                raise ValueError('当前分块超过要素上限，请放大或减小分块')
            result=dict(row);result['kind']=display_kind(result['id'],result['kind']);yield result

def properties(db, feature_id):
    if feature_id and feature_id.startswith('ref:'):
        uid=feature_id[4:]
        row=db.execute('SELECT r.geometry_json,s.status,s.reasons_json FROM road_references r JOIN road_status s USING(uid) WHERE r.uid=?',(uid,)).fetchone()
        if row:
            return {'id':feature_id,'kind':'road_reference','source_uid':uid,'points':json.loads(row[0]),'properties':{'status':row[1],'reasons':json.loads(row[2]),'meaning':'source reference, not a lane'}}
    for table in ('lanes', 'map_elements'):
        row = db.execute(f'SELECT id,kind,source_uid,geometry_json,properties_json FROM {table} WHERE id=?', (feature_id,)).fetchone()
        if row:
            result = dict(row)
            result['points'] = json.loads(result.pop('geometry_json'))
            result['properties'] = json.loads(result.pop('properties_json'))
            semantic=observation(feature_id,result['kind'])
            if semantic:result['properties']['semantics']=semantic
            if result['kind']=='road_candidate':
                source_uids=result['properties'].get('sourceUids',[result['source_uid']])
                associations=[]
                for source in source_uids:
                    entries=db.execute("SELECT id,kind,properties_json FROM map_elements WHERE source_uid=? AND kind IN ('line','road_surface_edge','paint_edge_candidate')",(source,))
                    for identity,kind,raw in entries:
                        value=json.loads(raw);info=value.get('source',{})
                        associations.append(dict(id=identity,kind=kind,role=(observation(identity,kind) or {}).get('role'),lateral=info.get('worldLateralX'),collision=(observation(identity,kind) or {}).get('collision')))
                result['properties']['boundaryCandidates']=associations
                result['properties']['boundaryAssociationMeaning']='同源道路候选；左右关系和车道包络未完成验证，不作为物理碰撞边界'
            return result
    return None

def segment_distance(x, z, points):
    best = math.inf
    for a, b in zip(points, points[1:]):
        dx, dz = b[0]-a[0], b[2]-a[2]
        n = dx*dx+dz*dz
        t = max(0, min(1, ((x-a[0])*dx+(z-a[2])*dz)/n)) if n else 0
        best = min(best, math.hypot(x-a[0]-t*dx, z-a[2]-t*dz))
    return best

def pick(filename, x, z, radius, kinds, reference_cache=None):
    with connect(filename) as db:
        best, gap = None, radius
        for row in spatial_rows(db, (x-radius, z-radius, x+radius, z+radius), limit=10000,reference_cache=reference_cache):
            if row['kind'] not in kinds:
                continue
            points = json.loads(row['geometry_json'])
            d = segment_distance(x, z, points)
            if d < gap:
                best, gap = row['id'], d
        return properties(db, best) if best else None

def lookup(filename, feature_id):
    with connect(filename) as db:
        return properties(db, feature_id)

def example_route(filename, feature_id, bounds, max_steps=80):
    """Existing directed links only. Not a destination planner or lane change."""
    with connect(filename) as db:
        seed = db.execute('SELECT kind FROM lanes WHERE id=?', (feature_id,)).fetchone()
        if not seed:
            x0,z0,x1,z1 = bounds
            seed = db.execute('''SELECT l.id FROM lane_index i JOIN lanes l ON l.rowid=i.rowid
                WHERE i.min_x<=? AND i.max_x>=? AND i.min_z<=? AND i.max_z>=?
                AND l.kind='road_candidate' LIMIT 1''', (x1,x0,z1,z0)).fetchone()
            feature_id = seed[0] if seed else None
        result, seen = [], set()
        while feature_id and feature_id not in seen and len(result) < max_steps:
            seen.add(feature_id)
            item = properties(db, feature_id)
            if not item:
                break
            result.append(item)
            next_ids = db.execute('SELECT to_id FROM edges WHERE from_id=? ORDER BY to_id', (feature_id,))
            feature_id = next((r[0] for r in next_ids if r[0] not in seen), None)
        return result
