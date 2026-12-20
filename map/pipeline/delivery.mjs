import fs from 'node:fs';
import path from 'node:path';
import {randomUUID} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {decodeToken} from './prefab.mjs';

const stripComments=text=>text.replace(/"(?:\\.|[^"\\])*"|\/\*[\s\S]*?\*\/|\/\/[^\r\n]*|#[^\r\n]*/g,m=>m.startsWith('"')?m:'');
export function loadRoadLooks(root){
  const looks=new Map();
  for(const file of fs.readdirSync(root).filter(n=>/^road_look(?:\.[^.]+)*\.sii$/.test(n)).sort()){
    const text=stripComments(fs.readFileSync(path.join(root,file),'utf8'));
    for(const m of text.matchAll(/\broad_look\s*:\s*road\.([a-z0-9_]+)\s*\{([^{}]*)\}/g)){
      const body=m[2],get=key=>body.match(new RegExp('\\b'+key+'\\s*:\\s*"([^"\\r\\n]+)"'))?.[1]??null;
      const number=key=>{const value=body.match(new RegExp('\\b'+key+'\\s*:\\s*([+-]?[0-9.]+)'))?.[1];return value===undefined?null:Number(value);};
      const lanes=side=>[...body.matchAll(new RegExp('\\blanes_'+side+'\\s*\\[\\]\\s*:\\s*([^\\s]+)','g'))].map(m=>m[1]);
      const laneLeft=lanes('left'),laneRight=lanes('right');
      const name=get('name'),all=[...laneLeft,...laneRight];
      const rail=all.some(n=>/rail|train/.test(n)),tram=all.some(n=>/tram/.test(n));
      const road=all.some(n=>/\.road\./.test(n)&&!/rail|tram|train/.test(n));
      const category=road&&(rail||tram)?'mixed':road?'road':rail?'rail':tram?'tram':'unclassified';
      if(looks.has(m[1]))throw new Error(`Duplicate road_look ${m[1]}`);
      looks.set(m[1],{token:m[1],name,source:file,lanesLeft:laneLeft,lanesRight:laneRight,category,
        templateLeft:get('template_left'),templateRight:get('template_right'),roadSizeLeft:number('road_size_left'),
        roadSizeRight:number('road_size_right'),roadOffset:number('road_offset')});
    }
  }
  return looks;
}

function bounds(points){return points.reduce((a,p)=>[Math.min(a[0],p[0]),Math.max(a[1],p[0]),Math.min(a[2],p[2]),Math.max(a[3],p[2])],[Infinity,-Infinity,Infinity,-Infinity]);}

export function* roadFeatures(roads,curves,looks){
  for(const r of roads){
    const {points,...properties}=r,lookToken=decodeToken(BigInt('0x'+r.roadLook)),look=looks.get(lookToken);
    if(!look)throw new Error(`Missing road look ${lookToken}`);
    yield {uid:r.uid,kind:'road',sector:r.sector,sourceUid:r.uid,hidden:!!(r.flags&(1<<25)),
      geometry:{type:'LineString',coordinates:points},properties:{...properties,roadLookToken:lookToken,roadLookName:look.name,
        category:look.category,lanesLeft:look.lanesLeft,lanesRight:look.lanesRight}};
  }
  for(const c of curves){const {points,...properties}=c;
    yield {uid:c.uid,kind:'prefab_navigation',sector:c.sector,sourceUid:c.prefabUid,hidden:!!(c.prefabFlags&(1<<17)),
      geometry:{type:'LineString',coordinates:points},properties};
  }
}

export function writeRoadDelivery(output,roads,curves,nodes,looks,report,{jsonl=true}={}){
  const temp=path.join(output,'roads-'+randomUUID()+'.sqlite'),db=new DatabaseSync(temp);
  const jsonlFd=jsonl?fs.openSync(path.join(output,'all-roads.jsonl'),'w'):null;let count=0,batch=[];
  try{
    db.exec(`PRAGMA journal_mode=DELETE; PRAGMA synchronous=NORMAL;
      CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
      CREATE TABLE features(id INTEGER PRIMARY KEY,uid TEXT UNIQUE NOT NULL,kind TEXT NOT NULL,
        sector TEXT NOT NULL,source_uid TEXT NOT NULL,hidden INTEGER NOT NULL,geometry_json TEXT NOT NULL,properties_json TEXT NOT NULL);
      CREATE VIRTUAL TABLE feature_index USING rtree(id,min_x,max_x,min_z,max_z);
      CREATE TABLE nodes(uid TEXT PRIMARY KEY,x REAL,y REAL,z REAL,rotation_json TEXT,backward_uid TEXT,forward_uid TEXT,flags INTEGER);
      CREATE TABLE road_looks(token TEXT PRIMARY KEY,name TEXT,category TEXT,definition_json TEXT);
      CREATE VIEW roads AS SELECT * FROM features WHERE kind='road';
      CREATE VIEW prefab_roads AS SELECT * FROM features WHERE kind='prefab_navigation';
      BEGIN;`);
    const feature=db.prepare('INSERT INTO features VALUES(?,?,?,?,?,?,?,?)'),index=db.prepare('INSERT INTO feature_index VALUES(?,?,?,?,?)');
    for(const f of roadFeatures(roads,curves,looks)){
      const id=++count,geometry=JSON.stringify(f.geometry),properties=JSON.stringify(f.properties);
      feature.run(id,f.uid,f.kind,f.sector,f.sourceUid,Number(f.hidden),geometry,properties);
      index.run(id,...bounds(f.geometry.coordinates));if(jsonlFd!==null)batch.push(JSON.stringify(f)+'\n');
      if(batch.length>=500){fs.writeSync(jsonlFd,batch.join(''));batch=[];}
    }
    if(batch.length)fs.writeSync(jsonlFd,batch.join(''));
    const node=db.prepare('INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?)');
    for(const n of nodes.values())node.run(n.uid,...n.position,JSON.stringify(n.rotation),n.backward,n.forward,n.flags);
    const look=db.prepare('INSERT INTO road_looks VALUES(?,?,?,?)');
    for(const d of looks.values())look.run(d.token,d.name,d.category,JSON.stringify(d));
    const metadata=db.prepare('INSERT INTO metadata VALUES(?,?)');
    metadata.run('coordinate_system',JSON.stringify({name:'ETS2 game world',unit:'metre',axes:['east X','up Y','south Z'],geographic:false}));
    metadata.run('scope',JSON.stringify({map:'europe',allHiddenRecordsIncluded:true,academy:false,eventMaps:false}));
    metadata.run('coverage',JSON.stringify(report.coverage));
    metadata.run('counts',JSON.stringify({roads:roads.length,prefabNavigationCurves:curves.length,features:count,nodes:nodes.size}));
    metadata.run('quality',JSON.stringify({roadLengthCheck:report.relativeLengthError,prefabLengthCheck:report.prefabLengthCheck,
      prefabAlignmentWarnings:report.prefabAlignmentWarnings??0,prefabPlacementFailures:report.prefabPlacementFailures}));
    db.exec('COMMIT; CREATE INDEX by_source ON features(source_uid); CREATE INDEX by_kind ON features(kind);');
    const integrity=db.prepare('PRAGMA integrity_check').get().integrity_check;
    if(integrity!=='ok')throw new Error(`SQLite integrity check failed: ${integrity}`);
    if(db.prepare('SELECT count(*) AS n FROM features').get().n!==roads.length+curves.length)throw new Error('Road database row count mismatch');
  }finally{if(jsonlFd!==null)fs.closeSync(jsonlFd);db.close();}
  const final=path.join(output,'all-roads.sqlite');if(fs.existsSync(final))fs.unlinkSync(final);fs.renameSync(temp,final);
  const manifest={schemaVersion:1,map:'europe',coordinateSystem:'Game XYZ metres; not longitude/latitude',
    allHiddenRecordsIncluded:true,featureCount:count,roadRecords:roads.length,prefabNavigationCurves:curves.length,
    coverage:report.coverage,files:['all-roads.sqlite',...(jsonl?['all-roads.jsonl']:[]),'roads.json','prefab-curves.json','item-inventory.json','report.json']};
  fs.writeFileSync(path.join(output,'delivery.json'),JSON.stringify(manifest,null,2));
  return manifest;
}
