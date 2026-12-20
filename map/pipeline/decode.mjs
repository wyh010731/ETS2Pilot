/** Strict format-907 europe map decoder.
 * Format references: https://github.com/sk-zk/map-docs/wiki
 * No third-party code or packages are used.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {extractPrefabs,loadPrefabDefinitions,buildPrefabCurves} from './prefab.mjs';
import {parseSector,itemNames} from './sector.mjs';
import {loadRoadLooks,writeRoadDelivery} from './delivery.mjs';
import {uid,readNode,validItemHeader} from './binary.mjs';
import {sampleRoad,lengthConstrainedScale} from './geometry.mjs';

export function extractRoads(b, nodeTable, globalNodes) {
  const roads = [], rejected = []; const seen = new Set();
  if(!Array.isArray(nodeTable.roadOffsets))throw new Error('Sequential Road offsets are required');
  for (const p of nodeTable.roadOffsets) {
    if (b.readUInt32LE(p) !== 3) continue;
    const id = uid(b,p+4);
    if(!validItemHeader(b,p,nodeTable.offset))continue;
    // Format-907 Road is 269 bytes: 57-byte kdop header, attributes, two UIDs,
    // and cached length. Accept only reciprocal references to actual node records.
    const n0 = uid(b,p+249), n1 = uid(b,p+257), length = b.readFloatLE(p+265);
    const a = globalNodes.get(n0), c = globalNodes.get(n1);
    if (!a || !c || a.forward !== id || c.backward !== id || n0 === n1
        || !Number.isFinite(length) || length <= 0 || length > 5000) {
      rejected.push({offset:p,uid:id,reason:'missing endpoints, reciprocal references or invalid length'}); continue;
    }
    if (seen.has(id)) throw new Error(`Duplicate Road candidate ${id}`);
    seen.add(id);
    let points=sampleRoad(a,c,Math.max(8,Math.ceil(length/15)));
    const metric=ps=>ps.slice(1).reduce((sum,v,i)=>sum+Math.hypot(...v.map((x,j)=>x-ps[i][j])),0);
    let tangentScale=null;
    if(Math.abs(metric(points)-length)/length>=.03){
      points=sampleRoad(a,c,256);
      // Refine sampling first. Length-constrained candidates stay explicitly
      // labeled and still have to pass downstream prefab/seam/heading checks.
      if(Math.abs(metric(points)-length)/length>=.03){
        tangentScale=lengthConstrainedScale(a,c,length);
        if(tangentScale)points=sampleRoad(a,c,256,tangentScale);
      }
    }
    const sampledLength = points.slice(1).reduce((s,v,i)=>s+Math.hypot(...v.map((x,j)=>x-points[i][j])),0);
    const relativeLengthError = Math.abs(sampledLength-length)/length;
    roads.push({uid:id,offset:p,node0:n0,node1:n1,roadLook:uid(b,p+61),flags:b.readUInt32LE(p+52),
      roadFlags:b.readUInt32LE(p+57),length,sampledLength,relativeLengthError,
      lengthValidated:relativeLengthError < 0.03,...(tangentScale?{tangentScale,geometryMethod:'length_constrained_candidate',lengthCheckIndependent:false}:{}),points});
  }
  return {roads,rejected};
}

export function main(input='data/extracted/base_map/map/europe', output='output/map') {
  if(path.basename(path.resolve(input))!=='europe')throw new Error('This delivery reads only the europe main map');
  fs.mkdirSync(output,{recursive:true});
  const nodes = new Map(), sectors = [], diagnostics = [];
  const files = fs.readdirSync(input).filter(x=>x.endsWith('.base')).sort();
  for (const file of files) {
    const b=fs.readFileSync(path.join(input,file));
    try {
      const parsed=parseSector(b);
      const table={offset:parsed.nodeTableOffset,visibilityCount:parsed.visibilityCount,
        nodes:Array.from({length:parsed.nodeCount},(_,i)=>readNode(b,parsed.nodesOffset+i*56))};
      for (const n of table.nodes) {
        const old=nodes.get(n.uid);
        if(old && JSON.stringify(old)!==JSON.stringify(n)) throw new Error(`Conflicting node ${n.uid}`);
      }
      for(const n of table.nodes)nodes.set(n.uid,n);
      sectors.push({file,offset:table.offset,nodes:table.nodes,visibilityCount:table.visibilityCount,
        itemCount:parsed.itemCount,records:parsed.records,sha256:crypto.createHash('sha256').update(b).digest('hex')});
    } catch(e) { throw new Error(`${file}: ${e.message}`); }
  }
  const roads=[],prefabs=[]; const ids=new Set();
  for(const s of sectors){
    const b=fs.readFileSync(path.join(input,s.file));
    const result=extractRoads(b,{offset:s.offset,nodes:s.nodes,roadOffsets:s.records.filter(r=>r.type===3).map(r=>r.offset)},nodes);
    for(const r of result.roads){
      if(ids.has(r.uid)) throw new Error(`Duplicate Road across sectors: ${r.uid}`);
      ids.add(r.uid); roads.push({...r,sector:s.file});
    }
    if(result.rejected.length)diagnostics.push({file:s.file,rejectedRoadCandidates:result.rejected});
    s.roadCount=result.roads.length;
    const prefabResult=extractPrefabs(b,{offset:s.offset,nodes:s.nodes,prefabOffsets:s.records.filter(r=>r.type===4).map(r=>r.offset)},nodes);
    prefabs.push(...prefabResult.instances.map(p=>({...p,sector:s.file})));
    if(prefabResult.rejected.length)diagnostics.push({file:s.file,rejectedPrefabCandidates:prefabResult.rejected});
  }
  const declaredRoads=sectors.reduce((n,s)=>n+s.records.filter(r=>r.type===3).length,0);
  const declaredPrefabs=sectors.reduce((n,s)=>n+s.records.filter(r=>r.type===4).length,0);
  if(roads.length!==declaredRoads||prefabs.length!==declaredPrefabs)throw new Error('Sequential item inventory and geometry extraction differ');
  const auxAudit=[];
  for(const file of files)if(!fs.existsSync(path.join(input,file.replace(/\.base$/,'.aux'))))throw new Error(`Missing auxiliary sector paired with ${file}`);
  for(const file of fs.readdirSync(input).filter(f=>f.endsWith('.aux')).sort()){
    const bytes=fs.readFileSync(path.join(input,file)),parsed=parseSector(bytes),types={};
    for(const r of parsed.records)types[r.name]=(types[r.name]||0)+1;
    if(parsed.records.some(r=>r.type===3||r.type===4))throw new Error(`Unexpected Road/Prefab in auxiliary file ${file}; extend geometry loading before claiming completeness`);
    auxAudit.push({file,itemCount:parsed.itemCount,totalRecords:parsed.records.length,nodeCount:parsed.nodeCount,types,
      bytesConsumed:parsed.consumed,sha256:crypto.createHash('sha256').update(bytes).digest('hex')});
  }
  if(!roads.length)throw new Error('No validated Road records extracted');
  const allPoints=roads.flatMap(r=>r.points);
  const bounds=allPoints.reduce((a,p)=>[Math.min(a[0],p[0]),Math.min(a[1],p[2]),Math.max(a[2],p[0]),Math.max(a[3],p[2])],[Infinity,Infinity,-Infinity,-Infinity]);
  const errors=roads.map(r=>r.relativeLengthError).sort((a,b)=>a-b);
  const versionFile=path.resolve(input,'../../../version/version.sii');
  const gameVersion=fs.existsSync(versionFile)?fs.readFileSync(versionFile,'utf8').match(/\bversion:\s*"([^"]+)"/)?.[1]:null;
  const extractedRoot=path.resolve(input,'../../..');
  const {definitions,diagnostics:definitionDiagnostics}=loadPrefabDefinitions(path.join(extractedRoot,'def/def/world'));
  const prefabResult=buildPrefabCurves(prefabs,nodes,definitions,['base','base_share'].map(p=>path.join(extractedRoot,p)));
  if(prefabResult.placements.length!==prefabs.length)throw new Error('Some main-map prefab descriptors could not be loaded; full delivery blocked');
  const expectedPrefabCurves=prefabResult.placements.reduce((n,p)=>n+p.curveCount,0);
  if(expectedPrefabCurves!==prefabResult.curves.length)throw new Error('Prefab navigation curve coverage mismatch');
  const prefabErrors=prefabResult.curves.map(c=>c.relativeLengthError).filter(e=>e!==null).sort((a,b)=>a-b);
  for(const c of prefabResult.curves)for(const p of c.points){bounds[0]=Math.min(bounds[0],p[0]);bounds[1]=Math.min(bounds[1],p[2]);bounds[2]=Math.max(bounds[2],p[0]);bounds[3]=Math.max(bounds[3],p[2]);}
  fs.writeFileSync(path.join(output,'prefabs.json'),JSON.stringify(prefabs));
  fs.writeFileSync(path.join(output,'prefab-curves.json'),JSON.stringify(prefabResult.curves));
  fs.writeFileSync(path.join(output,'prefab-topology.json'),JSON.stringify({
    schemaVersion:1,scope:'Explicit directed PPD curve links and control ports only; road lane connectors are not inferred',
    connections:prefabResult.connections,ports:prefabResult.ports,diagnostics:prefabResult.connectionDiagnostics}));
  fs.writeFileSync(path.join(output,'prefab-report.json'),JSON.stringify({definitionCount:definitions.size,definitionDiagnostics,
    descriptorCount:prefabResult.descriptorCount,placements:prefabResult.placements,diagnostics:prefabResult.diagnostics},null,2));
  const report={schemaVersion:1,formatVersion:907,gameVersion,input:path.resolve(input),
    method:'Strict sequential format-907 item parsing, declared counts and exact file-end validation',
    map:'europe',scope:'europe main map only; all Road records including hidden; base/base_share PPD assets',
    coverage:{baseFilesParsed:sectors.length,auxFilesAudited:auxAudit.length,declaredRoads,exportedRoads:roads.length,
      declaredPrefabs,exportedPrefabs:prefabs.length,prefabDescriptorsLoaded:prefabResult.placements.length,
      declaredPrefabCurves:expectedPrefabCurves,exportedPrefabCurves:prefabResult.curves.length,
      roadRecordCoverage:roads.length/declaredRoads,prefabCurveCoverage:prefabResult.curves.length/expectedPrefabCurves,
      unknownRecordTypes:0,trailingBytes:0},
    prefabCount:prefabs.length,prefabCurveCount:prefabResult.curves.length,
    prefabPlacementsValidated:prefabResult.placements.filter(p=>p.fitValidated).length,
    prefabPlacementFailures:prefabResult.diagnostics.filter(d=>!d.retainedGeometry).length,
    prefabAlignmentWarnings:prefabResult.diagnostics.filter(d=>d.retainedGeometry).length,
    prefabInternalConnections:prefabResult.connections.length,
    prefabConnectionFailures:prefabResult.connectionDiagnostics.length,
    prefabLengthCheck:{within3Percent:prefabErrors.filter(e=>e<.03).length,
      median:prefabErrors[Math.floor(prefabErrors.length*.5)]??null,p95:prefabErrors[Math.floor(prefabErrors.length*.95)]??null,max:prefabErrors.at(-1)??null},
    sectorFiles:files.length,decodedSectors:sectors.length,nodeCount:nodes.size,roadCount:roads.length,
    roadLengthKm:roads.reduce((s,r)=>s+r.length,0)/1000,
    lengthValidatedRoads:roads.filter(r=>r.lengthValidated).length,
    lengthConstrainedCandidates:roads.filter(r=>r.tangentScale).length,
    independentLengthChecksPassed:roads.filter(r=>r.lengthValidated&&!r.tangentScale).length,
    relativeLengthError:{median:errors[Math.floor(errors.length*.5)],p95:errors[Math.floor(errors.length*.95)],max:errors.at(-1)},
    bounds,diagnostics,
    sectors:sectors.map(({nodes,records,...s})=>({...s,nodeCount:nodes.length,
      types:records.reduce((a,r)=>(a[itemNames[r.type]]=(a[itemNames[r.type]]||0)+1,a),{})})),auxAudit};
  fs.writeFileSync(path.join(output,'item-inventory.json'),JSON.stringify(sectors.map(s=>({file:s.file,itemCount:s.itemCount,records:s.records}))));
  fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2));
  fs.writeFileSync(path.join(output,'roads.json'),JSON.stringify(roads));
  fs.writeFileSync(path.join(output,'nodes.json'),JSON.stringify([...nodes.values()]));
  const looks=loadRoadLooks(path.join(extractedRoot,'def/def/world'));
  writeRoadDelivery(output,roads,prefabResult.curves,nodes,looks,report,{jsonl:false});
  console.log(JSON.stringify({...report,sectors:undefined,auxAudit:undefined,diagnostics:diagnostics.length},null,2));
  return report;
}

if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) main(process.argv[2],process.argv[3]);
