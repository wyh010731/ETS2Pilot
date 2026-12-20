/** Independent inventory/geometry audit against a fresh official base_map extraction. */
import fs from 'node:fs';import path from 'node:path';import crypto from 'node:crypto';import assert from 'node:assert/strict';import {DatabaseSync} from 'node:sqlite';import {parseSector} from './sector.mjs';
const directory=path.resolve('output/completeness-audit'),source=path.join(directory,'source-base-map/map/europe');
const old=JSON.parse(fs.readFileSync('output/map/report.json')),hashes=new Map(old.sectors.map(s=>[s.file,s.sha256]));
const roads=new Set(),prefabs=new Set(),nodeIds=new Set(),types={},hashMismatches=[],parsed=[];let baseCount=0,auxCount=0,declaredRoads=0,declaredPrefabs=0;
for(const name of fs.readdirSync(source).filter(n=>/\.(base|aux)$/.test(n)).sort()){
  const bytes=fs.readFileSync(path.join(source,name)),sector=parseSector(bytes),isBase=name.endsWith('.base');
  if(isBase){baseCount++;const hash=crypto.createHash('sha256').update(bytes).digest('hex');if(hashes.get(name)!==hash)hashMismatches.push(name);}else auxCount++;
  for(const r of sector.records){types[r.name]=(types[r.name]??0)+1;if(r.type===3){roads.add(r.uid);declaredRoads++;}if(r.type===4){prefabs.add(r.uid);declaredPrefabs++;}}
  if(isBase)for(let i=0;i<sector.nodeCount;i++)nodeIds.add(bytes.readBigUInt64LE(sector.nodesOffset+i*56).toString(16).padStart(16,'0'));
  parsed.push({name,items:sector.itemCount,nodes:sector.nodeCount,consumed:sector.consumed,bytes:bytes.length});
}
assert.equal(roads.size,declaredRoads);assert.equal(prefabs.size,declaredPrefabs);
const db=new DatabaseSync('map/map.sqlite',{readOnly:true}),set=table=>new Set(db.prepare('SELECT uid FROM '+table).all().map(r=>r.uid));
function compare(a,b){return {source:a.size,output:b.size,missing:[...a].filter(id=>!b.has(id)),extra:[...b].filter(id=>!a.has(id))};}
try{
  const inventory={roads:compare(roads,set('road_sources')),roadReferences:compare(roads,set('road_references')),prefabs:compare(prefabs,set('prefab_instances')),nodes:compare(nodeIds,set('source_nodes'))};
  for(const [label,c] of Object.entries(inventory)){assert.equal(c.missing.length,0,label+' missing');assert.equal(c.extra.length,0,label+' extra');}
  assert.equal(hashMismatches.length,0,'Installed base map differs from decoded source');
  const roadCoverage=db.prepare(`SELECT b.category,count(*) total,sum(s.status='candidate') navigation,
      sum(b.surface_count>0) surface,sum(b.paint_count>0) paint,sum(b.line_count>0) line
      FROM boundary_status b JOIN road_status s USING(uid) GROUP BY b.category`).all();
  const missingReasons={navigation:{},boundary:{}};
  for(const s of db.prepare("SELECT reasons_json FROM road_status WHERE status='unresolved'").iterate())for(const reason of new Set(JSON.parse(s.reasons_json)))missingReasons.navigation[reason]=(missingReasons.navigation[reason]??0)+1;
  for(const s of db.prepare('SELECT diagnostics_json FROM boundary_status WHERE paint_count=0').iterate())for(const reason of new Set(JSON.parse(s.diagnostics_json)))missingReasons.boundary[reason]=(missingReasons.boundary[reason]??0)+1;
  console.log('Fresh source inventories match. Checking every spatial index bound...');
  const geometryAudit={lanes:0,elements:0,points:0};
  for(const [table,index,key] of [['lanes','lane_index','lanes'],['map_elements','element_index','elements']]){
    for(const r of db.prepare(`SELECT f.id,f.geometry_json,i.min_x,i.max_x,i.min_z,i.max_z FROM ${table} f LEFT JOIN ${index} i ON i.rowid=f.rowid`).iterate()){
      assert.notEqual(r.min_x,null,'Missing spatial row '+r.id);const ps=JSON.parse(r.geometry_json);assert.ok(ps.length>=2);
      for(const p of ps){assert.ok(p.length===3&&p.every(Number.isFinite));assert.ok(p[0]>=r.min_x-.001&&p[0]<=r.max_x+.001&&p[2]>=r.min_z-.001&&p[2]<=r.max_z+.001,'Incorrect spatial extent '+r.id);geometryAudit.points++;}geometryAudit[key]++;
    }
  }
  console.log('Checking density/limits of all occupied detailed-view cells...');
  const grid=JSON.parse(fs.readFileSync('map/spatial-grid.json','utf8'));
  const spatialCount=table=>db.prepare(`SELECT count(*) n FROM ${table} WHERE min_x<=? AND max_x>=? AND min_z<=? AND max_z>=?`),laneCount=spatialCount('lane_index'),elementCount=spatialCount('element_index');
  let maxLanes=0,maxElements=0,maxReference=0;const oversizedCells=[];
  const refs=JSON.parse(fs.readFileSync('output/map/roads.json')),refCells=new Map();
  for(const r of refs){let x0=Infinity,z0=Infinity,x1=-Infinity,z1=-Infinity;for(const p of r.points){x0=Math.min(x0,p[0]);x1=Math.max(x1,p[0]);z0=Math.min(z0,p[2]);z1=Math.max(z1,p[2]);}for(let x=Math.floor(x0/2000);x<=Math.floor(x1/2000);x++)for(let z=Math.floor(z0/2000);z<=Math.floor(z1/2000);z++){const k=x+','+z;refCells.set(k,(refCells.get(k)??0)+1);}}
  for(const key of grid.keys){const [x,z]=key.split(',').map(Number),p=[(x+1)*2000,x*2000,(z+1)*2000,z*2000],lanes=laneCount.get(...p).n,elements=elementCount.get(...p).n,references=refCells.get(key)??0;maxLanes=Math.max(maxLanes,lanes);maxElements=Math.max(maxElements,elements);maxReference=Math.max(maxReference,references);if(Math.max(lanes,elements,references)>30000)oversizedCells.push({key,lanes,elements,references});}
  const prefabLineStatus=JSON.parse(fs.readFileSync('map/prefab-line-status.json'));
  const report={scope:'Installed base_map.scs/map/europe, excluding academy/events, no missing DLC reconstructed',sourceRecordComplete:true,semanticDrivingMapComplete:false,gameValidated:false,
    freshSource:{baseSectors:baseCount,auxSectors:auxCount,hashMismatches,types},inventory,geometryAudit,
    detailedView:{cellsChecked:grid.keys.length,perQueryLimit:30000,maxLanes,maxElements,maxReference,oversizedCells},roadCoverage,missingReasons,
    prefabLineCoverage:{total:prefabLineStatus.length,withLines:prefabLineStatus.filter(s=>s.lineOutlines>0).length,withoutLines:prefabLineStatus.filter(s=>!s.lineOutlines).length,errors:prefabLineStatus.filter(s=>s.error)},
    interpretation:['Unexplored roads are not filtered','Overview intentionally displays reference road network only','Detailed layers use current viewport RTree queries','A source road existing does not establish valid lane/boundary/marking reconstruction','No gap is automatically declared traversable']};
  fs.writeFileSync(path.join(directory,'report.json'),JSON.stringify(report,null,2));fs.writeFileSync(path.join(directory,'sectors.json'),JSON.stringify(parsed,null,2));
  console.log(JSON.stringify({...report,missingReasons:undefined,freshSource:{baseSectors:baseCount,auxSectors:auxCount,hashMismatches}},null,2));
}finally{db.close();}
