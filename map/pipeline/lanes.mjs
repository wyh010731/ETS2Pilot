import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {roadFrame,distance,endpointConstraint} from './geometry.mjs';
import {traceRoadChains,buildChainConnector} from './road-chains.mjs';
import {DatabaseSync} from 'node:sqlite';
import {loadRoadLooks} from './delivery.mjs';
import {decodeToken} from './prefab.mjs';

const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const unit=a=>{const n=Math.hypot(...a);return n?a.map(v=>v/n):[0,0,0]};

export function buildLanes(input='output/map',output='output/lanes-full',region=null){
  fs.mkdirSync(output,{recursive:true});
  const read=name=>JSON.parse(fs.readFileSync(path.join(input,name+'.json')));
  const roads=read('roads'),allCurves=read('prefab-curves'),topology=read('prefab-topology'),nodes=new Map(read('nodes').map(n=>[n.uid,n]));
  const curveMap=new Map(allCurves.map(c=>[c.uid,c])),ports=new Map();
  for(const p of topology.ports){if(!ports.has(p.mapNodeUid))ports.set(p.mapNodeUid,[]);ports.get(p.mapNodeUid).push(p);}
  const full=region===null;
  const inside=p=>full||(p[0]>=region[0]&&p[0]<=region[2]&&p[2]>=region[1]&&p[2]<=region[3]);
  const chains=traceRoadChains(roads,new Set(ports.keys())).filter(c=>full||c.segments.some(s=>s.road.points.some(inside)));
  const selected=chains.flatMap(c=>c.segments.map(s=>s.road));
  const looks=loadRoadLooks(path.resolve('data/extracted/def/def/world'));
  const roadCategory=r=>looks.get(decodeToken(BigInt('0x'+r.roadLook)))?.category||'unclassified';
  const prefabIds=new Set(full?allCurves.map(c=>c.prefabUid):[]);for(const r of selected)for(const id of [r.node0,r.node1])for(const p of ports.get(id)||[])if(p.attachedItems.includes(r.uid))prefabIds.add(p.prefabUid);
  const curves=allCurves.filter(c=>prefabIds.has(c.prefabUid)),lanes=curves.map(c=>({id:c.uid,kind:'prefab_navigation',sourceUid:c.prefabUid,points:c.points,leftBoundary:null,rightBoundary:null,quality:c.alignmentValidated?'source_navigation':'alignment_warning',gameValidated:false}));
  const edges=topology.connections.filter(c=>curveMap.has(c.from)&&prefabIds.has(curveMap.get(c.from).prefabUid)).map(c=>({...c,kind:'explicit_ppd'}));
  const diagnostics=[];
  let directPrefabConnections=0;
  for(const ps of ports.values())for(const from of ps)for(const to of ps){
    if(from===to||!prefabIds.has(from.prefabUid)||!prefabIds.has(to.prefabUid)||!from.alignmentValidated||!to.alignmentValidated||!from.attachedItems.includes(to.prefabUid)||!to.attachedItems.includes(from.prefabUid))continue;
    const fromIds=[...new Set([...from.inputCurves,...from.outputCurves])],toIds=[...new Set([...to.inputCurves,...to.outputCurves])];
    for(const fromId of fromIds)for(const toId of toIds){
      const a=curveMap.get(fromId),b=curveMap.get(toId);if(!a||!b)continue;
      const gap=distance(a.points.at(-1),b.points[0]);if(gap>.15)continue;
      const da=unit(a.points.at(-1).map((v,i)=>v-a.points.at(-2)[i])),db=unit(b.points[1].map((v,i)=>v-b.points[0][i]));
      if(dot(da,db)<.98)continue;edges.push({from:fromId,to:toId,kind:'direct_prefab_control_node',gap});directPrefabConnections++;
    }
  }
  function terminals(r,nodeId){
    const ps=(ports.get(nodeId)||[]).filter(p=>p.attachedItems.includes(r.uid)&&p.alignmentValidated);
    if(!ps.length)return null;
    const frame=roadFrame(r,nodes,nodeId===r.node0?0:1),items=new Map();
    for(const id of new Set(ps.flatMap(p=>[...p.inputCurves,...p.outputCurves]))){
      const c=curveMap.get(id);if(!c||!c.alignmentValidated)continue;
      // Array labels are not used to assume direction: actual curve geometry decides.
      for(const end of [false,true]){
        const point=end?c.points.at(-1):c.points[0],constraint=endpointConstraint(point,frame);
        if(constraint.residual>.15||Math.abs(constraint.x)>30||Math.abs(constraint.y)>5)continue;
        const direction=unit(end?point.map((v,i)=>v-c.points.at(-2)[i]):c.points[1].map((v,i)=>v-point[i]));
        const key=(end?'exit:':'entry:')+point.map(v=>Math.round(v*1000)).join(',');
        if(!items.has(key))items.set(key,{point,direction,endsCurve:end,ids:[],x:constraint.x});items.get(key).ids.push(id);
      }
    }
    return [...items.values()];
  }
  const reconstructed=new Set(),status=new Map(selected.map(r=>[r.uid,{uid:r.uid,status:'unresolved',reasons:[]}]));
  const reject=(chain,detail)=>{diagnostics.push({chain:chain.id,...detail});for(const s of chain.segments)status.get(s.road.uid).reasons.push(detail.error);};
  for(const chain of chains){
    const first=chain.segments[0],last=chain.segments.at(-1);
    if(chain.closed){reject(chain,{error:'closed road chain without prefab anchor'});continue;}
    if(chain.segments.some(s=>!s.road.lengthValidated)){reject(chain,{error:'road reference length validation failed'});continue;}
    const a=terminals(first.road,chain.start),b=terminals(last.road,chain.end);
    if(!a||!b){reject(chain,{error:'requires one validated prefab port at each chain endpoint'});continue;}
    // Use the same travel-oriented transverse axis at both ends, even if stored road directions flip.
    for(const t of a)t.x*=first.forward?1:-1;for(const t of b)t.x*=last.forward?1:-1;
    for(const forward of [true,false]){
      const start=(forward?a:b).filter(x=>x.endsCurve).sort((x,y)=>x.x-y.x),end=(forward?b:a).filter(x=>!x.endsCurve).sort((x,y)=>x.x-y.x);
      if(start.length!==end.length){reject(chain,{forward,error:'lane endpoint counts disagree',start:start.length,end:end.length});continue;}
      if(!start.length){reject(chain,{forward,error:'no directed navigation endpoints'});continue;}
      for(let i=0;i<start.length;i++){
        const result=buildChainConnector(chain,nodes,start[i],end[i],forward,full?3:1);
        if(result.error){reject(chain,{forward,lane:i,...result});continue;}
        const id=chain.id+':'+(forward?'forward':'reverse')+':'+i;
        lanes.push({id,kind:'road_candidate',sourceUid:chain.id,sourceUids:chain.segments.map(s=>s.road.uid),sourceCategories:[...new Set(chain.segments.map(s=>roadCategory(s.road)))],points:result.points,leftBoundary:null,rightBoundary:null,quality:'endpoint_constrained_candidate',repairedSourceUids:chain.segments.filter(s=>s.road.tangentScale).map(s=>s.road.uid),lengthCheckIndependent:!chain.segments.some(s=>s.road.tangentScale),gameValidated:false,endpointConstraints:result.constraints,headingCosines:result.alignment,maxSeamGap:result.maxSeamGap,maxSeamAngle:result.maxSeamAngle,sourceRanges:result.ranges});
        for(const from of start[i].ids)edges.push({from,to:id,kind:'shared_control_node',gap:distance(curveMap.get(from).points.at(-1),result.points[0])});
        for(const to of end[i].ids)edges.push({from:id,to,kind:'shared_control_node',gap:distance(result.points.at(-1),curveMap.get(to).points[0])});
        for(const s of chain.segments){reconstructed.add(s.road.uid);status.get(s.road.uid).status='candidate';}
      }
    }
  }
  const ids=new Set(lanes.map(l=>l.id));if(edges.some(e=>!ids.has(e.from)||!ids.has(e.to)))throw new Error('Dangling graph edge');
  const reasons={};for(const s of status.values())if(s.status==='unresolved')for(const reason of new Set(s.reasons))reasons[reason]=(reasons[reason]||0)+1;
  const categories={};for(const r of selected){const category=roadCategory(r);if(!categories[category])categories[category]={total:0,candidate:0,unresolved:0};categories[category].total++;categories[category][status.get(r.uid).status]++;}
  const report={scope:full?'europe only; full source inventory':'europe only; local research prototype',region,selectedRoads:selected.length,chains:chains.length,reconstructedRoads:reconstructed.size,unresolvedRoads:selected.length-reconstructed.size,unresolvedReasonRoadCounts:reasons,prefabs:prefabIds.size,prefabCurves:curves.length,roadCandidates:lanes.length-curves.length,edges:edges.length,directPrefabConnections,maxConnectionGap:edges.reduce((m,e)=>Math.max(m,e.gap),0),gameValidated:false,boundariesAvailable:false,diagnostics};
  const data={schemaVersion:1,coordinates:'ETS2 XYZ metres; X east, Y up, Z south',report,lanes,edges,references:selected.map(r=>({id:r.uid,points:r.points}))};
  report.roadCategories=categories;
  report.sourceAccounting={roadsIncluded:selected.length,sourceRoads:roads.length,navigationIncluded:curves.length,sourceNavigation:allCurves.length};
  if(full&&(selected.length!==roads.length||curves.length!==allCurves.length))throw new Error('Incomplete full-map source inventory');
fs.writeFileSync(path.join(output,'quality-report.json'),JSON.stringify(report,null,2));
  fs.writeFileSync(path.join(output,'road-status.json'),JSON.stringify([...status.values()]));
  fs.writeFileSync(path.join(output,'delivery.json'),JSON.stringify({schemaVersion:1,map:'europe',fullSourceInventory:full,gameValidated:false,roadRecords:selected.length,navigationCurves:curves.length,candidateRoads:reconstructed.size,unresolvedRoads:report.unresolvedRoads,files:['lane-map.sqlite','road-status.json','quality-report.json']},null,2));
  writeDatabase(output,data,status);
  console.log(JSON.stringify({...report,diagnostics:diagnostics.length},null,2));return data;
}
function writeDatabase(output,data,status){
  const target=path.join(output,'lane-map.sqlite');if(fs.existsSync(target))fs.unlinkSync(target);const db=new DatabaseSync(target);
  try{
    db.exec('CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE lanes(id TEXT PRIMARY KEY,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT); CREATE TABLE edges(from_id TEXT,to_id TEXT,kind TEXT,gap REAL); CREATE TABLE road_status(uid TEXT PRIMARY KEY,status TEXT,reasons_json TEXT); CREATE TABLE road_references(uid TEXT PRIMARY KEY,geometry_json TEXT); CREATE VIRTUAL TABLE lane_index USING rtree(rowid,min_x,max_x,min_z,max_z); BEGIN;');
    const lane=db.prepare('INSERT INTO lanes VALUES(?,?,?,?,?)'),index=db.prepare('INSERT INTO lane_index VALUES(?,?,?,?,?)');
    for(const l of data.lanes){const {points,...props}=l;const row=lane.run(l.id,l.kind,l.sourceUid,JSON.stringify(points),JSON.stringify(props));let minX=Infinity,maxX=-Infinity,minZ=Infinity,maxZ=-Infinity;for(const p of points){minX=Math.min(minX,p[0]);maxX=Math.max(maxX,p[0]);minZ=Math.min(minZ,p[2]);maxZ=Math.max(maxZ,p[2]);}index.run(Number(row.lastInsertRowid),minX,maxX,minZ,maxZ);}
    const edge=db.prepare('INSERT INTO edges VALUES(?,?,?,?)');for(const e of data.edges)edge.run(e.from,e.to,e.kind,e.gap);
    const source=db.prepare('INSERT INTO road_status VALUES(?,?,?)');for(const s of status.values())source.run(s.uid,s.status,JSON.stringify([...new Set(s.reasons)]));
    const reference=db.prepare('INSERT INTO road_references VALUES(?,?)');for(const r of data.references)reference.run(r.id,JSON.stringify(r.points));
    db.prepare('INSERT INTO metadata VALUES(?,?)').run('report',JSON.stringify(data.report));db.prepare('INSERT INTO metadata VALUES(?,?)').run('coordinates',data.coordinates);
    db.exec('COMMIT; CREATE INDEX outgoing ON edges(from_id); CREATE INDEX incoming ON edges(to_id);');
    if(db.prepare('PRAGMA integrity_check').get().integrity_check!=='ok')throw new Error('Database integrity failure');
    if(db.prepare('SELECT count(*) n FROM edges e LEFT JOIN lanes a ON a.id=e.from_id LEFT JOIN lanes b ON b.id=e.to_id WHERE a.id IS NULL OR b.id IS NULL').get().n)throw new Error('Dangling database edge');
  }finally{db.close();}
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))buildLanes(process.argv[2],process.argv[3],process.argv[4]==='--full'?null:process.argv[4]?.split(',').map(Number));
