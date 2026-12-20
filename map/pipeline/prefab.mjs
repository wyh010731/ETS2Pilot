import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {uid,validItemHeader} from './binary.mjs';
import {tangent,rotateVector} from './geometry.mjs';

const alphabet='\0'+'0123456789abcdefghijklmnopqrstuvwxyz_';
export function decodeToken(value){
  let n=BigInt(value),result='';
  while(n){const i=Number(n%38n);if(i===0)throw new Error('Invalid internal zero in token');result+=alphabet[i];n/=38n;}
  if(result.length>12)throw new Error('Token exceeds 12 characters');return result;
}

/** Restricted SII reader: only prefab_model units with literal prefab_desc.
 * Includes, encrypted inputs, duplicate names and missing paths are reported.
 * It does not silently pretend to implement the complete SII grammar.
 */
export function loadPrefabDefinitions(root){
  const definitions=new Map(),diagnostics=[];
  if(!fs.existsSync(root))return {definitions,diagnostics:[{error:'Missing prefab definitions directory',root}]};
  for(const name of fs.readdirSync(root).filter(n=>/^prefab(?:\.[^.]+)*\.sii$/.test(n)).sort()){
    const text=fs.readFileSync(path.join(root,name),'utf8');
    if(!/^\s*SiiNunit/i.test(text)){diagnostics.push({file:name,error:'Unsupported SII encoding'});continue;}
    // Preserve quoted strings while stripping line and block comments.
    const clean=text.replace(/"(?:\\.|[^"\\])*"|\/\*[\s\S]*?\*\/|\/\/[^\r\n]*|#[^\r\n]*/g,m=>m.startsWith('"')?m:'');
    if(/@include\b/.test(clean))diagnostics.push({file:name,error:'Includes are not supported by the restricted prefab definition reader'});
    for(const m of clean.matchAll(/\bprefab_model\s*:\s*prefab\.([a-z0-9_]+)\s*\{([^{}]*)\}/g)){
      const desc=m[2].match(/\bprefab_desc\s*:\s*"([^"\r\n]+)"/);
      if(!desc){diagnostics.push({file:name,token:m[1],error:'Missing literal prefab_desc'});continue;}
      if(definitions.has(m[1]))throw new Error(`Duplicate prefab definition ${m[1]}`);
      definitions.set(m[1],{token:m[1],ppd:desc[1],model:m[2].match(/\bmodel_desc\s*:\s*"([^"\r\n]+)"/)?.[1]??desc[1].replace(/\.ppd$/,'.pmd'),source:name});
    }
  }
  return {definitions,diagnostics};
}

export function extractPrefabs(b,table,nodes){
  const instances=[],rejected=[]; const seen=new Set();
  if(!Array.isArray(table.prefabOffsets))throw new Error('Sequential Prefab offsets are required');
  for(const p of table.prefabOffsets){
    if(b.readUInt32LE(p)!==4)continue;
    const id=uid(b,p+4);
    if(!validItemHeader(b,p,table.offset))continue;
    try{
      let o=p+73;
      const parts=b.readUInt32LE(o);o+=4;
      if(parts>256||o+parts*8+4>table.offset)throw new Error('Invalid prefab parts count');o+=parts*8;
      const count=b.readUInt32LE(o);o+=4;
      if(count<1||count>6||o+count*8+4>table.offset)throw new Error('Invalid prefab node count');
      const nodeUids=Array.from({length:count},(_,i)=>uid(b,o+i*8));o+=count*8;
      if(new Set(nodeUids).size!==count||nodeUids.some(k=>{const n=nodes.get(k);return !n||(n.forward!==id&&n.backward!==id)}))throw new Error('Prefab nodes lack reciprocal references');
      const slaves=b.readUInt32LE(o);o+=4;
      if(slaves>1000||o+slaves*8+10+count*12+8>table.offset)throw new Error('Invalid prefab slave count');o+=slaves*8;
      const ferry=uid(b,o);o+=8;const origin=b.readUInt16LE(o);o+=2;
      if(origin>=count)throw new Error('Invalid prefab origin index');o+=count*12;
      const semaphore=uid(b,o);o+=8;
      const model=decodeToken(b.readBigUInt64LE(p+57));
      if(!model)throw new Error('Empty prefab model token');
      if(seen.has(id))throw new Error('Duplicate prefab candidate');seen.add(id);
      instances.push({uid:id,offset:p,byteLength:o-p,model,flags:b.readUInt32LE(p+52),
        variant:decodeToken(b.readBigUInt64LE(p+65)),nodeUids,origin,ferry,semaphore});
    }catch(e){rejected.push({offset:p,uid:id,error:e.message});}
  }
  return {instances,rejected};
}

function block(b,start,count,size,label){
  if(!Number.isInteger(start)||start<96||count>100000||start+count*size>b.length)throw new Error(`Out of bounds PPD ${label} block`);
}
function floats(b,p,n){return Array.from({length:n},(_,i)=>b.readFloatLE(p+4*i));}
function finite(a,label){if(a.some(x=>!Number.isFinite(x)||Math.abs(x)>1e7))throw new Error(`Invalid PPD ${label}`);return a;}
function quaternion(b,p){const q=finite(floats(b,p,4),'quaternion'),norm=q.reduce((s,x)=>s+x*x,0);if(Math.abs(norm-1)>.02)throw new Error('Non-unit PPD quaternion');return q;}
function indices(b,p,count,total,label){
  if(count>4)throw new Error(`Too many ${label} connections`);
  const a=Array.from({length:count},(_,i)=>b.readInt32LE(p+i*4));
  if(a.some(x=>x<0||x>=total))throw new Error(`Invalid ${label} connection index`);return a;
}

/** PPD 23/24/25 share the node and navigation-curve layouts used here.
 * Other blocks remain uninterpreted. Struct field facts cross-checked against
 * ConverterPIX/src/structs/ppd_0x17.h through ppd_0x19.h (no code copied).
 */
export function parsePpd(b){
  if(b.length<96)throw new Error('Truncated PPD header');
  const version=b.readUInt32LE(0);if(![23,24,25].includes(version))throw new Error(`Unsupported PPD version ${version}`);
  const nodeCount=b.readUInt32LE(4),curveCount=b.readUInt32LE(8),nodeOffset=b.readUInt32LE(48),curveOffset=b.readUInt32LE(52);
  if(nodeCount<1||nodeCount>6)throw new Error('Unsupported PPD control node count');
  block(b,nodeOffset,nodeCount,104,'node');block(b,curveOffset,curveCount,132,'curve');
  if(curveCount&&nodeOffset<curveOffset+132*curveCount&&curveOffset<nodeOffset+104*nodeCount)throw new Error('Overlapping PPD node and curve blocks');
  const nodes=Array.from({length:nodeCount},(_,i)=>{
    const p=nodeOffset+i*104;
    const input=Array.from({length:8},(_,j)=>b.readInt32LE(p+40+j*4));
    const output=Array.from({length:8},(_,j)=>b.readInt32LE(p+72+j*4));
    if([...input,...output].some(x=>x < -1||x>=curveCount))throw new Error('Invalid PPD node curve index');
    return {index:i,position:finite(floats(b,p+16,3),'node position'),direction:finite(floats(b,p+28,3),'node direction'),input,output};
  });
  const curves=Array.from({length:curveCount},(_,i)=>{
    const p=curveOffset+i*132,length=b.readFloatLE(p+72);
    if(!Number.isFinite(length)||length<0||length>10000)throw new Error('Invalid PPD curve length');
    return {index:i,name:uid(b,p),flags:b.readUInt32LE(p+8),leadsToNodes:b.readUInt32LE(p+12),
      start:finite(floats(b,p+16,3),'curve start'),end:finite(floats(b,p+28,3),'curve end'),
      startRotation:quaternion(b,p+40),endRotation:quaternion(b,p+56),length,
      next:indices(b,p+76,b.readUInt32LE(p+108),curveCount,'next'),
      previous:indices(b,p+92,b.readUInt32LE(p+112),curveCount,'previous'),
      semaphoreId:b.readInt32LE(p+116),trafficRule:uid(b,p+120)};
  });
  return {version,nodes,curves};
}

export function samplePpdCurve(c){
  const a=tangent(c.startRotation,c.length),b=tangent(c.endRotation,c.length);
  const steps=Math.max(8,Math.ceil(c.length/3));
  return Array.from({length:steps+1},(_,i)=>{
    const t=i/steps,t2=t*t,t3=t2*t;
    return c.start.map((x,j)=>(2*t3-3*t2+1)*x+(t3-2*t2+t)*a[j]+(-2*t3+3*t2)*c.end[j]+(t3-t2)*b[j]);
  });
}

const distance=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]));
const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const normalize=v=>{const n=Math.hypot(...v);if(n<1e-8)throw new Error('Degenerate control node direction');return v.map(x=>x/n)};
function matchControls(apply,ppd,targets){
  const available=new Set(targets.map((_,i)=>i)),mapping=[],errors=[];
  for(const s of ppd.nodes){const p=apply(s.position);let best=-1,error=Infinity;
    for(const i of available){const d=distance(p,targets[i].position);if(d<error){best=i;error=d}}
    if(best<0)break;available.delete(best);mapping.push(best);errors.push(error);
  }
  return {mapping,maxError:available.size?Infinity:Math.max(...errors)};
}
/** Fit a rigid yaw+translation transform, pinned to explicit origin index.
 * Multiple control nodes validate both the fit and their one-to-one mapping.
 * Single-node descriptors use the node orientation and remain unverified.
 */
export function fitPrefab(instance,ppd,nodes,tolerance=.15,options={}){
  if(instance.nodeUids.length!==ppd.nodes.length)throw new Error('Map/PPD control node count mismatch');
  const targets=instance.nodeUids.map(id=>nodes.get(id));if(targets.some(x=>!x))throw new Error('Missing prefab control node');
  const source=ppd.nodes[instance.origin],anchor=targets[0];
  // PPD control direction points into the prefab. The red map node has the
  // prefab as its forward item. Its quaternion supplies pitch and roll too;
  // a yaw-only fit loses sloped/banked junctions even when horizontal fits.
  let anchorFit=null;
  if(anchor.forward===instance.uid){
    const forward=normalize(source.direction),right=normalize(cross(forward,[0,1,0])),up=cross(right,forward);
    const apply=p=>{const v=p.map((x,i)=>x-source.position[i]),r=rotateVector(anchor.rotation,[dot(v,right),dot(v,up),-dot(v,forward)]);return r.map((x,i)=>x+anchor.position[i])};
    const matched=matchControls(apply,ppd,targets);
    anchorFit={...matched,apply,method:'anchor quaternion',angle:null,validated:false};
    if(matched.maxError<=tolerance)return {...matched,apply,method:'anchor quaternion',angle:null,validated:targets.length>1};
  }
  const transform=angle=>{
    const co=Math.cos(angle),si=Math.sin(angle);
    return p=>{const x=p[0]-source.position[0],z=p[2]-source.position[2];return [anchor.position[0]+co*x-si*z,anchor.position[1]+p[1]-source.position[1],anchor.position[2]+si*x+co*z]};
  };
  const angles=[];
  if(targets.length>1){
    const v=targets[1].position.map((x,i)=>x-anchor.position[i]);
    for(const s of ppd.nodes){const u=s.position.map((x,i)=>x-source.position[i]);
      if(Math.hypot(u[0],u[2])<.01||Math.abs(Math.hypot(u[0],u[2])-Math.hypot(v[0],v[2]))>tolerance)continue;
      angles.push(Math.atan2(v[2],v[0])-Math.atan2(u[2],u[0]));
    }
  }else{
    const direction=tangent(anchor.rotation,1);
    angles.push(Math.atan2(direction[2],direction[0])-Math.atan2(source.direction[2],source.direction[0]));
  }
  const fits=[];
  for(const angle of angles){
    const apply=transform(angle),matched=matchControls(apply,ppd,targets);
    if(matched.maxError<=tolerance&&!fits.some(f=>Math.abs(Math.sin((f.angle-angle)/2))<1e-6))fits.push({angle,apply,...matched});
  }
  if(fits.length!==1){
    if(options.retainUnvalidated&&anchorFit)return anchorFit;
    throw new Error(`Prefab transform has ${fits.length} valid fits`);
  }
  return {...fits[0],method:'yaw fit',validated:targets.length>1};
}

export function resolveAsset(roots,logical){
  const relative=logical.replace(/^\//,'');if(!relative||relative.split(/[\\/]/).includes('..')||path.isAbsolute(relative)||relative.includes(':'))throw new Error('Invalid asset path');
  const matches=roots.map(root=>path.join(root,relative)).filter(p=>fs.existsSync(p));
  if(matches.length>1){
    const hashes=matches.map(p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex'));
    if(new Set(hashes).size>1)throw new Error(`Conflicting assets require explicit mount order: ${logical}`);
  }
  return matches[0]??null;
}

export function buildPrefabCurves(instances,nodes,definitions,roots){
  const curves=[],diagnostics=[],cache=new Map(),placements=[],ports=[],connections=[],connectionDiagnostics=[];
  for(const instance of instances){
    try{
      const def=definitions.get(instance.model);if(!def)throw new Error(`Missing prefab definition: ${instance.model}`);
      const asset=resolveAsset(roots,def.ppd);if(!asset)throw new Error(`Missing PPD asset: ${def.ppd}`);
      if(!cache.has(asset)){
        try {const bytes=fs.readFileSync(asset);cache.set(asset,{...parsePpd(bytes),sha256:crypto.createHash('sha256').update(bytes).digest('hex')});}
        catch(e){cache.set(asset,{error:e.message});}
      }
      const ppd=cache.get(asset);if(ppd.error)throw new Error(ppd.error);
      const fit=fitPrefab(instance,ppd,nodes,.15,{retainUnvalidated:true});
      placements.push({uid:instance.uid,model:instance.model,ppd:def.ppd,ppdSha256:ppd.sha256,ppdVersion:ppd.version,
        fitValidated:fit.validated,transformMethod:fit.method,maxNodeError:fit.maxError,angle:fit.angle,nodeMapping:fit.mapping,curveCount:ppd.curves.length});
      if(!fit.validated&&ppd.curves.length)diagnostics.push({uid:instance.uid,model:instance.model,sector:instance.sector,
        retainedGeometry:true,maxNodeError:fit.maxError,error:'Anchor geometry retained; control nodes do not align within tolerance'});
      for(const n of ppd.nodes){
        const mapNodeUid=instance.nodeUids[fit.mapping[n.index]],mapNode=nodes.get(mapNodeUid);
        ports.push({prefabUid:instance.uid,ppdNodeIndex:n.index,mapNodeUid,
          inputCurves:n.input.filter(i=>i>=0).map(i=>instance.uid+':'+i),
          outputCurves:n.output.filter(i=>i>=0).map(i=>instance.uid+':'+i),
          alignmentValidated:fit.validated,attachedItems:[mapNode.backward,mapNode.forward].filter(id=>id!=='0000000000000000'&&id!==instance.uid)});
      }
      const links=validateCurveConnections(ppd.curves);
      connections.push(...links.connections.map(c=>({...c,from:instance.uid+':'+c.from,to:instance.uid+':'+c.to})));
      connectionDiagnostics.push(...links.diagnostics.map(c=>({...c,prefabUid:instance.uid,model:instance.model})));
      for(const c of ppd.curves){
        const points=samplePpdCurve(c).map(fit.apply);
        const sampledLength=points.slice(1).reduce((s,p,i)=>s+distance(p,points[i]),0);
        curves.push({uid:instance.uid+':'+c.index,prefabUid:instance.uid,model:instance.model,ppd:def.ppd,
          sector:instance.sector,index:c.index,alignmentValidated:fit.validated,maxNodeError:fit.maxError,
          flags:c.flags,prefabFlags:instance.flags,next:c.next,previous:c.previous,
          semaphoreId:c.semaphoreId,trafficRule:c.trafficRule,length:c.length,sampledLength,
          relativeLengthError:c.length?Math.abs(sampledLength-c.length)/c.length:null,points});
      }
    }catch(e){diagnostics.push({uid:instance.uid,model:instance.model,sector:instance.sector,error:e.message});}
  }
  return {curves,placements,ports,connections,connectionDiagnostics,diagnostics,descriptorCount:cache.size};
}

export function validateCurveConnections(curves,tolerance=.15){
  const connections=[],diagnostics=[];
  for(const c of curves)for(const index of c.next){
    const next=curves[index],gap=next?distance(c.end,next.start):Infinity;
    if(!next||!next.previous.includes(c.index)||gap>tolerance){
      diagnostics.push({from:c.index,to:index,gap:Number.isFinite(gap)?gap:null,error:'Nonreciprocal or discontinuous PPD connection'});continue;
    }
    connections.push({from:c.index,to:index,gap});
  }
  return {connections,diagnostics};
}
