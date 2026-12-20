import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {DatabaseSync} from 'node:sqlite';
const output=path.resolve(process.argv[2]||'map'),db=new DatabaseSync(path.join(output,'map.sqlite'),{readOnly:true});
try{
  const grid=JSON.parse(fs.readFileSync(path.join(output,'spatial-grid.json'),'utf8')),report=JSON.parse(fs.readFileSync(path.join(output,'report.json')));
  assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check,'ok');
  const count=t=>db.prepare('SELECT count(*) n FROM '+t).get().n;
  assert.equal(count('road_sources'),74694);assert.equal(count('road_references'),74694);assert.equal(count('road_status'),74694);assert.equal(count('boundary_status'),74694);assert.equal(count('prefab_instances'),20593);
  assert.equal(count('edges'),report.edges);assert.equal(count('lanes'),report.counts.prefab_navigation+report.counts.road_candidate);
  assert.ok(count('edges')>=340274);assert.ok(count('lanes')>=315707);
  assert.equal(db.prepare('SELECT count(*) n FROM edges e LEFT JOIN lanes a ON a.id=e.from_id LEFT JOIN lanes b ON b.id=e.to_id WHERE a.id IS NULL OR b.id IS NULL').get().n,0);
  assert.equal(db.prepare('SELECT count(*) n FROM lane_road_sources s LEFT JOIN lanes l ON l.id=s.lane_id LEFT JOIN road_sources r ON r.uid=s.road_uid WHERE l.id IS NULL OR r.uid IS NULL').get().n,0);
  assert.equal(db.prepare('SELECT count(*) n FROM boundary_lines s LEFT JOIN map_elements b ON b.id=s.boundary_id LEFT JOIN map_elements l ON l.id=s.line_id WHERE b.id IS NULL OR l.id IS NULL OR b.source_uid<>l.source_uid').get().n,0);
  const counts=Object.fromEntries(db.prepare('SELECT kind,count(*) n FROM map_features GROUP BY kind').all().map(r=>[r.kind,r.n]));for(const [kind,n] of Object.entries(counts))assert.equal(n,report.counts[kind]);
  assert.equal(count('map_elements'),count('element_index'));assert.equal(count('lanes'),count('lane_index'));
  let elements=0,points=0,offsetTransforms=0;
  for(const r of db.prepare('SELECT id,kind,geometry_json,properties_json FROM map_elements').iterate()){
    const geometry=JSON.parse(r.geometry_json),p=JSON.parse(r.properties_json);assert.ok(geometry.length>=2);
    for(const v of geometry)assert.ok(v.length===3&&v.every(Number.isFinite));points+=geometry.length;elements++;
    if(r.kind!=='line_outline'){assert.ok(Math.abs(p.source.worldLateralX-(p.source.localX+p.source.roadOffset)*p.source.mirror)<1e-8);offsetTransforms++;}
    if(r.kind==='line'||r.kind==='line_outline')assert.equal(p.source.pattern,'unknown_texture_alpha');
  }
  for(const key of grid.keys)assert.match(key,/^-?\d+,-?\d+$/);
  const prefabStatus=JSON.parse(fs.readFileSync(path.join(output,'prefab-line-status.json')));assert.equal(prefabStatus.length,20593);
  const result={integrity:'ok',sourceRoads:74694,prefabInstances:20593,navigationTrajectories:count('lanes'),edges:count('edges'),elements,elementPoints:points,counts,offsetTransformsVerified:offsetTransforms,occupiedSpatialCells:grid.keys.length,sourceAndSpatialIndexesConsistent:true,graphHasNoDanglingEdges:true,gameValidated:false};
  fs.writeFileSync(path.join(output,'audit.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
}finally{db.close();}
