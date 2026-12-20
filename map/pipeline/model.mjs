import fs from 'node:fs';
import {decodeToken,resolveAsset} from './prefab.mjs';

function check(b,p,size,label){if(!Number.isInteger(p)||p<0||!Number.isSafeInteger(size)||size<0||p+size>b.length)throw new Error(`Out of bounds ${label}`);}
const floats=(b,p,n)=>{check(b,p,n*4,'float array');const a=Array.from({length:n},(_,i)=>b.readFloatLE(p+i*4));if(a.some(v=>!Number.isFinite(v)))throw new Error('Nonfinite model coordinates');return a;};

/** Static PMG 0x15: field layout and interleaved vertex streams. */
export function parsePmg(b){
  check(b,0,112,'PMG header');if(b[0]!==21||b.toString('ascii',1,4)!=='gmP')throw new Error('Requires PMG 0x15');
  if(b.readUInt32LE(12)!==0)throw new Error('Skinned models are not supported');
  const pieceCount=b.readUInt32LE(4),partCount=b.readUInt32LE(8),partOffset=b.readUInt32LE(76),pieceOffset=b.readUInt32LE(84);
  if(pieceCount>100000||partCount>100000)throw new Error('Unreasonable PMG count');
  check(b,pieceOffset,pieceCount*100,'PMG pieces');check(b,partOffset,partCount*24,'PMG parts');
  const parts=Array.from({length:partCount},(_,i)=>{const p=partOffset+i*24,start=b.readUInt32LE(p+12),count=b.readUInt32LE(p+8);if(start+count>pieceCount)throw new Error('PMG part exceeds pieces');return {name:decodeToken(b.readBigUInt64LE(p)),start,count};});
  const pieces=Array.from({length:pieceCount},(_,i)=>{
    const p=pieceOffset+i*100,count=b.readUInt32LE(p+4),indexCount=b.readUInt32LE(p),uvCount=b.readUInt32LE(p+12);
    if(count>1000000||indexCount>10000000||indexCount%3||uvCount>16)throw new Error('Invalid PMG vertex/index count');
    const offset=at=>b.readInt32LE(p+at),pos=offset(64),normal=offset(68),tex=offset(72),color=offset(76),factor=offset(80),tan=offset(84),bone=offset(88),indicesAt=offset(96);
    if(pos<0||bone>=0)throw new Error('Unsupported PMG vertex format');
    const stride=12+(normal>=0?12:0)+(tex>=0?8*uvCount:0)+(color>=0?4:0)+(factor>=0?4:0)+(tan>=0?16:0);
    check(b,pos,count?stride*(count-1)+12:0,'PMG positions');check(b,indicesAt,indexCount*2,'PMG indices');
    const positions=Array.from({length:count},(_,j)=>floats(b,pos+j*stride,3));
    const normals=normal>=0?Array.from({length:count},(_,j)=>floats(b,normal+j*stride,3)):null;
    const indices=Array.from({length:indexCount},(_,j)=>b.readUInt16LE(indicesAt+j*2));
    if(indices.some(v=>v>=count))throw new Error('PMG index exceeds vertex count');
    return {index:i,material:b.readUInt32LE(p+16),positions,normals,indices};
  });
  return {parts,pieces};
}

export function parsePmd(b){
  check(b,0,64,'PMD header');if(b.readUInt32LE(0)!==4)throw new Error('Requires PMD version 4');
  const u=p=>b.readUInt32LE(p),materials=u(4),looks=u(8),variants=u(16),partCount=u(20),attributeCount=u(24),valueSize=u(28);
  if(Math.max(materials,looks,variants,partCount,attributeCount)>100000)throw new Error('Unreasonable PMD counts');
  const tokens=(offset,count)=>{check(b,offset,count*8,'PMD tokens');return Array.from({length:count},(_,i)=>decodeToken(b.readBigUInt64LE(offset+i*8)));};
  check(b,u(56),looks*materials*4,'PMD material table');check(b,u(44),partCount*8,'PMD part links');check(b,u(52),attributeCount*16,'PMD attributes');
  check(b,u(48),variants*valueSize,'PMD variant values');
  const materialPaths=Array.from({length:looks},(_,j)=>Array.from({length:materials},(_,i)=>{
    const p=u(u(56)+(j*materials+i)*4),end=b.indexOf(0,p);if(p>=b.length||end<0)throw new Error('Invalid PMD material path');return b.toString('utf8',p,end);
  }));
  const visibility=Array.from({length:variants},(_,j)=>Array.from({length:partCount},(_,i)=>{
    const first=u(u(44)+i*8),end=u(u(44)+i*8+4);if(first>end||end>attributeCount)throw new Error('Invalid PMD attribute range');
    let visible=true;for(let k=first;k<end;k++){const p=u(52)+k*16,name=decodeToken(b.readBigUInt64LE(p)),type=u(p+8),offset=u(p+12);
      if(name==='visible'&&type===0){if(offset+4>valueSize)throw new Error('PMD visibility exceeds variant');visible=b.readInt32LE(u(48)+j*valueSize+offset)!==0;}}
    return visible;
  }));
  return {looks:tokens(u(36),looks),variants:tokens(u(40),variants),materialPaths,visibility};
}

export function materialInfo(text){
  const substance=text.match(/\bsubstance\s*:\s*"([^"]+)"/)?.[1]??null;
  const textures=[...text.matchAll(/\bsource\s*:\s*"([^"]+)"/g)].map(m=>m[1]);
  const joined=textures.join(' '),isRoad=substance==='road'||/\/road\//i.test(joined);
  const marking=/line|marking|road_mark|zebra|stripe/i.test(joined),curb=/curb|kerb|sidewalk|pavement/i.test(joined);
  return {substance,textures,isRoad,marking,curb,invisible:/effect\s*:\s*"eut2\.none/.test(text),color:marking?[.86,.85,.78]:curb?[.60,.59,.56]:isRoad?[.36,.38,.40]:[.40,.41,.38]};
}

export function loadModel(roots,logical){
  const stem=logical.replace(/\.(pmd|pmg)$/i,''),pmd=resolveAsset(roots,stem+'.pmd'),pmg=resolveAsset(roots,stem+'.pmg');
  if(!pmd||!pmg)throw new Error(`Missing model: ${stem}`);
  const geometry=parsePmg(fs.readFileSync(pmg)),descriptor=parsePmd(fs.readFileSync(pmd)),materialCache=new Map();
  const select=(variant='',look='')=>{
    let vi=descriptor.variants.indexOf(variant),li=descriptor.looks.indexOf(look);
    const variantFallback=!!variant&&vi<0,lookFallback=!!look&&li<0;if(vi<0)vi=0;if(li<0)li=0;
    const active=new Set();geometry.parts.forEach((part,i)=>{if(descriptor.visibility[vi]?.[i]!==false)for(let n=part.start;n<part.start+part.count;n++)active.add(n)});
    const pieces=geometry.pieces.filter(p=>active.has(p.index)).map(p=>{
      const material=descriptor.materialPaths[li]?.[p.material];
      if(!materialCache.has(material)){
        const asset=material?resolveAsset(roots,material):null;materialCache.set(material,asset?materialInfo(fs.readFileSync(asset,'utf8')):materialInfo(''));
      }
      return {...p,materialPath:material,appearance:materialCache.get(material)};
    });
    return {pieces,variantFallback,lookFallback,variants:descriptor.variants,looks:descriptor.looks};
  };
  return {select,geometry,descriptor,logical:stem};
}

/** Boundary loops of upward-facing triangles. Vertex positions are welded
 * within 0.1 mm; non-manifold components are reported instead of guessed. */
export function surfaceBoundary(piece){
  const fallbackTriangles=[];
  const positions=[],keys=new Map(),remap=piece.positions.map(p=>{const key=p.map(x=>Math.round(x*1e4)).join(',');if(!keys.has(key)){keys.set(key,positions.length);positions.push(p);}return keys.get(key);});
  const edges=new Map();let triangles=0;
  for(let i=0;i<piece.indices.length;i+=3){
    const original=piece.indices.slice(i,i+3);
    if(piece.normals&&original.reduce((s,j)=>s+piece.normals[j][1],0)/3<.4)continue;
    const ids=original.map(j=>remap[j]);if(new Set(ids).size<3)continue;triangles++;
    const tri=original.map(j=>piece.positions[j]),area=(tri[1][0]-tri[0][0])*(tri[2][2]-tri[0][2])-(tri[1][2]-tri[0][2])*(tri[2][0]-tri[0][0]);
    if(Math.abs(area)>1e-8)fallbackTriangles.push(area>0?tri:[tri[0],tri[2],tri[1]]);
    for(let j=0;j<3;j++){const a=ids[j],b=ids[(j+1)%3],key=Math.min(a,b)+':'+Math.max(a,b);if(!edges.has(key))edges.set(key,{a,b,count:0});edges.get(key).count++;}
  }
  const adjacency=new Map();
  for(const {a,b,count}of edges.values())if(count===1){if(!adjacency.has(a))adjacency.set(a,[]);if(!adjacency.has(b))adjacency.set(b,[]);adjacency.get(a).push(b);adjacency.get(b).push(a);}
  const loops=[],seen=new Set();let rejectedComponents=0;
  for(const start of adjacency.keys()){
    if(seen.has(start))continue;
    const component=[],queue=[start],componentSet=new Set([start]);
    for(let i=0;i<queue.length;i++){const v=queue[i];component.push(v);for(const n of adjacency.get(v))if(!componentSet.has(n)){componentSet.add(n);queue.push(n);}}
    component.forEach(v=>seen.add(v));
    if(component.some(v=>adjacency.get(v).length!==2)){rejectedComponents++;continue;}
    const loop=[start];let previous=-1,current=start;
    for(let i=0;i<=component.length;i++){const next=adjacency.get(current).find(n=>n!==previous);if(next===start)break;loop.push(next);previous=current;current=next;}
    if(loop.length!==component.length){rejectedComponents++;continue;}
    const points=loop.map(i=>positions[i]);const area=points.reduce((s,p,i)=>s+p[0]*points[(i+1)%points.length][2]-points[(i+1)%points.length][0]*p[2],0)/2;
    if(Math.abs(area)>.005)loops.push(points);
  }
  return {loops:rejectedComponents?[]:loops,fallbackTriangles:rejectedComponents?fallbackTriangles:[],rejectedComponents,triangles};
}
