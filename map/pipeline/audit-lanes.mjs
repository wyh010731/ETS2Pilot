import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
const output=path.resolve(process.argv[2]||'output/lanes-full'),db=new DatabaseSync(path.join(output,'lane-map.sqlite'),{readOnly:true});
try{
  assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check,'ok');
  const endpoints=new Map(),covered=new Set(),parent=new Map();let roadCandidates=0,pointCount=0;
  const root=id=>{let r=id;while(parent.get(r)!==r)r=parent.get(r);while(id!==r){const next=parent.get(id);parent.set(id,r);id=next;}return r;};
  for(const row of db.prepare('SELECT id,kind,geometry_json,properties_json FROM lanes').iterate()){
    const points=JSON.parse(row.geometry_json);assert.ok(points.length>=2);for(const p of points)assert.ok(p.length===3&&p.every(Number.isFinite));
    pointCount+=points.length;endpoints.set(row.id,[points[0],points.at(-1)]);parent.set(row.id,row.id);
    if(row.kind==='road_candidate'){roadCandidates++;const props=JSON.parse(row.properties_json);for(const id of props.sourceUids)covered.add(id);assert.ok(props.maxSeamGap<=.15&&props.maxSeamAngle<=.2);assert.ok(props.headingCosines.every(n=>n>=.98));}
  }
  let edges=0,maxGap=0;const connected=new Set();
  for(const e of db.prepare('SELECT * FROM edges').iterate()){
    assert.ok(endpoints.has(e.from_id)&&endpoints.has(e.to_id));const a=endpoints.get(e.from_id)[1],b=endpoints.get(e.to_id)[0],gap=Math.hypot(...a.map((v,i)=>v-b[i]));
    assert.ok(gap<=.15);assert.ok(Math.abs(gap-e.gap)<1e-6);maxGap=Math.max(maxGap,gap);edges++;
    connected.add(e.from_id);connected.add(e.to_id);const ra=root(e.from_id),rb=root(e.to_id);if(ra!==rb)parent.set(ra,rb);
  }
  const ledger=[...db.prepare('SELECT uid,status FROM road_status').iterate()];for(const r of ledger)assert.equal(covered.has(r.uid),r.status==='candidate');
  assert.equal(ledger.length,db.prepare('SELECT count(*) n FROM road_references').get().n);
  const report=JSON.parse(db.prepare("SELECT value FROM metadata WHERE key='report'").get().value);
  assert.equal(report.selectedRoads,ledger.length);assert.equal(report.reconstructedRoads,covered.size);assert.equal(report.edges,edges);
  const result={integrity:'ok',roads:ledger.length,candidateRoads:covered.size,unresolvedRoads:ledger.length-covered.size,roadCandidateTrajectories:roadCandidates,trajectories:endpoints.size,points:pointCount,edges,maxConnectionGap:maxGap,weakComponents:new Set([...parent.keys()].map(root)).size,isolatedTrajectories:endpoints.size-connected.size,sourceLedgerConsistent:true,geometryFinite:true,gameValidated:false};
  fs.writeFileSync(path.join(output,'audit.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
}finally{db.close();}
