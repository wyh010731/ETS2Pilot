import fs from 'node:fs';
import path from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {extractRoadBoundaries} from './road-boundaries.mjs';
import {loadModel,surfaceBoundary} from './model.mjs';
import {loadPrefabDefinitions,resolveAsset,parsePpd,fitPrefab} from './prefab.mjs';
import {packageMap} from './package-map.mjs';

const output=path.resolve(process.argv[2]||'map');fs.mkdirSync(output,{recursive:true});
const laneInput=path.resolve(process.argv[3]||'output/lanes-full/lane-map.sqlite');
const target=path.join(output,'map.sqlite');fs.copyFileSync(laneInput,target);
const db=new DatabaseSync(target),cell=2000,cells=new Set(),counts={},bounds=[Infinity,Infinity,-Infinity,-Infinity];
db.exec(`CREATE TABLE map_elements(id TEXT PRIMARY KEY,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT);
CREATE VIRTUAL TABLE element_index USING rtree(rowid,min_x,max_x,min_z,max_z);
CREATE TABLE boundary_status(uid TEXT PRIMARY KEY,category TEXT,surface_count INTEGER,paint_count INTEGER,line_count INTEGER,diagnostics_json TEXT);
CREATE VIEW boundaries AS SELECT * FROM map_elements WHERE kind IN ('road_surface_edge','paint_edge_candidate');
CREATE VIEW lines AS SELECT * FROM map_elements WHERE kind IN ('line','line_outline');
CREATE VIEW map_features AS SELECT id,kind,source_uid,geometry_json,properties_json FROM lanes UNION ALL SELECT id,kind,source_uid,geometry_json,properties_json FROM map_elements;
BEGIN;`);
const insert=db.prepare('INSERT INTO map_elements VALUES(?,?,?,?,?)'),spatial=db.prepare('INSERT INTO element_index VALUES(?,?,?,?,?)');
function publish(f,persist=false){
  if(f.points.length<2)return;counts[f.kind]=(counts[f.kind]||0)+1;
  let minX=Infinity,maxX=-Infinity,minZ=Infinity,maxZ=-Infinity;for(const p of f.points){if(p.some(v=>!Number.isFinite(v)))throw new Error('Nonfinite map feature');minX=Math.min(minX,p[0]);maxX=Math.max(maxX,p[0]);minZ=Math.min(minZ,p[2]);maxZ=Math.max(maxZ,p[2]);}
  bounds[0]=Math.min(bounds[0],minX);bounds[1]=Math.min(bounds[1],minZ);bounds[2]=Math.max(bounds[2],maxX);bounds[3]=Math.max(bounds[3],maxZ);
  if(persist){const {points,...props}=f,r=insert.run(f.id,f.kind,f.sourceUid,JSON.stringify(points),JSON.stringify(props));spatial.run(Number(r.lastInsertRowid),minX,maxX,minZ,maxZ);}
  for(let x=Math.floor(minX/cell);x<=Math.floor(maxX/cell);x++)for(let z=Math.floor(minZ/cell);z<=Math.floor(maxZ/cell);z++)cells.add(x+','+z);
}

console.log('Publishing complete navigation graph and source references...');
for(const r of db.prepare('SELECT id,kind,source_uid,geometry_json,properties_json FROM lanes').iterate()){
  const p=JSON.parse(r.properties_json);publish({id:r.id,kind:r.kind,sourceUid:r.source_uid,quality:p.quality,sourceCategories:p.sourceCategories,points:JSON.parse(r.geometry_json)});
}
for(const r of db.prepare('SELECT r.uid,r.geometry_json,s.status FROM road_references r JOIN road_status s USING(uid)').iterate())publish({id:'ref:'+r.uid,kind:'road_reference',sourceUid:r.uid,unresolved:r.status==='unresolved',points:JSON.parse(r.geometry_json)});
const edgeCount=db.prepare('SELECT count(*) n FROM edges').get().n;
console.log('Extracting full-main-map road boundaries and line supports...');
const boundary=extractRoadBoundaries(path.join(output,'boundary-report'),null,{includeLines:true,retainFeatures:false,writePreview:false,onFeature:f=>publish({...f,sourceUid:f.roadUid},true)});
const statusInsert=db.prepare('INSERT INTO boundary_status VALUES(?,?,?,?,?,?)');for(const s of boundary.statuses)statusInsert.run(s.roadUid,s.category??null,s.surfaceBoundaries,s.paintBoundaries,s.lineCandidates??0,JSON.stringify(s.diagnostics));
console.log('Extracting prefab marking mesh outlines...');
const prefabs=JSON.parse(fs.readFileSync('output/map/prefabs.json')),nodes=new Map(JSON.parse(fs.readFileSync('output/map/nodes.json')).map(n=>[n.uid,n])),defs=loadPrefabDefinitions('data/extracted/def/def/world').definitions,roots=['data/extracted/base','data/extracted/base_share'];
const symbols=new Map(),models=new Map(),ppds=new Map(),prefabStatuses=[];
for(const p of prefabs){
  try{const def=defs.get(p.model);if(!def)throw new Error('Missing prefab definition');const key=def.model+'|'+p.variant;
    if(!symbols.has(key)){
      if(!models.has(def.model)){models.set(def.model,loadModel(roots,def.model));if(models.size>96)models.delete(models.keys().next().value);}const selection=models.get(def.model).select(p.variant,'');if(selection.variantFallback)throw new Error('Unknown prefab variant');
      const segments=[];let rejected=0,pieces=0;
      for(const piece of selection.pieces.filter(q=>!q.appearance.invisible&&/lines_|road_mark|marking|stripe/i.test(q.appearance.textures.join(' ')))){
        pieces++;const result=surfaceBoundary(piece);rejected+=result.rejectedComponents;for(const loop of result.loops)segments.push({points:[...loop,loop[0]],material:piece.materialPath,piece:piece.index});
      }symbols.set(key,{segments,rejected,pieces});
    }
    const symbol=symbols.get(key);if(!symbol.segments.length){prefabStatuses.push({uid:p.uid,lineOutlines:0,rejectedComponents:symbol.rejected});continue;}
    const asset=resolveAsset(roots,def.ppd);if(!asset)throw new Error('Missing PPD');if(!ppds.has(asset))ppds.set(asset,parsePpd(fs.readFileSync(asset)));const fit=fitPrefab(p,ppds.get(asset),nodes);
    if(!fit.validated)throw new Error('Unvalidated prefab placement');
    symbol.segments.forEach((s,i)=>publish({id:p.uid+':marking-outline:'+i,kind:'line_outline',sourceUid:p.uid,points:s.points.map(fit.apply),quality:'source_mesh_outline_not_paint_pixels',source:{model:def.model,variant:p.variant,look:'default',lookValidated:false,material:s.material,piece:s.piece,pattern:'unknown_texture_alpha',role:'unclassified',geometryMeaning:'marking mesh perimeter, not a lane centerline'},gameValidated:false},true));
    prefabStatuses.push({uid:p.uid,lineOutlines:symbol.segments.length,rejectedComponents:symbol.rejected});
  }catch(e){prefabStatuses.push({uid:p.uid,error:e.message,lineOutlines:0});}
}
db.exec('COMMIT; CREATE INDEX elements_by_source ON map_elements(source_uid); CREATE INDEX elements_by_kind ON map_elements(kind);');
const laneReport=JSON.parse(db.prepare("SELECT value FROM metadata WHERE key='report'").get().value);
const report={schemaVersion:1,map:'europe',fullSourceInventory:true,coordinates:{axes:['east X','up Y','south Z'],unit:'metre',geographic:false},counts,sourceRoads:laneReport.selectedRoads,candidateRoads:laneReport.reconstructedRoads,unresolvedRoads:laneReport.unresolvedRoads,boundaries:{...boundary,statuses:undefined},prefabs:{sourceInstances:prefabs.length,instancesWithLineOutlines:prefabStatuses.filter(s=>s.lineOutlines>0).length,errors:prefabStatuses.filter(s=>s.error).length,rejectedComponents:prefabStatuses.reduce((n,s)=>n+(s.rejectedComponents??0),0)},edges:edgeCount,spatialGrid:{cellSize:cell,cells:cells.size},bounds,gameValidated:false,limitations:['No inferred lane-change edges','No connected prefab carriageway boundary','Marking support geometry has unknown texture alpha and semantic role','Swept road height/profile approximate','Unknown and rejected records retained in status ledgers']};
db.prepare('INSERT INTO metadata VALUES(?,?)').run('combined_map_report',JSON.stringify(report));
if(db.prepare('PRAGMA integrity_check').get().integrity_check!=='ok')throw new Error('Map integrity failed');db.close();
fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2));fs.writeFileSync(path.join(output,'prefab-line-status.json'),JSON.stringify(prefabStatuses));
fs.writeFileSync(path.join(output,'spatial-grid.json'),JSON.stringify({cellSize:cell,keys:[...cells]}));
fs.writeFileSync(path.join(output,'delivery.json'),JSON.stringify({map:'europe',primaryDatabase:'map.sqlite',viewer:path.relative(output,path.resolve('启动地图查看器.cmd')).replaceAll(path.sep,'/'),dataFiles:['map.sqlite','report.json','prefab-line-status.json','boundary-report/report.json','spatial-grid.json'],fullSourceInventory:true,gameValidated:false},null,2));
packageMap(output);console.log(JSON.stringify(report,null,2));
