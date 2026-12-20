import test from 'node:test';
import assert from 'node:assert/strict';
import {decodeToken,extractPrefabs,parsePpd,fitPrefab,samplePpdCurve,resolveAsset,validateCurveConnections} from '../../map/pipeline/prefab.mjs';

test('base-38 token preserves IDs without float conversion',()=>{
  assert.equal(decodeToken(0x750461n),'euro2');assert.equal(decodeToken(1n),'0');assert.throws(()=>decodeToken(38n),/internal zero/);
});
function descriptor(){
  const b=Buffer.alloc(96+208+132);b.writeUInt32LE(25);b.writeUInt32LE(2,4);b.writeUInt32LE(1,8);b.writeUInt32LE(96,48);b.writeUInt32LE(304,52);
  for(let i=0;i<2;i++){const p=96+i*104;b.writeFloatLE(-10*i,p+24);b.writeFloatLE(-1,p+36);for(let j=0;j<16;j++)b.writeInt32LE(-1,p+40+j*4);}
  b.writeFloatLE(-10,304+36);b.writeFloatLE(1,304+40);b.writeFloatLE(1,304+56);b.writeFloatLE(10,304+72);b.writeInt32LE(-1,304+116);return b;
}
test('PPD reads typed blocks, directions and directed navigation curves',()=>{
  const p=parsePpd(descriptor());assert.equal(p.nodes.length,2);assert.equal(p.curves.length,1);
  const points=samplePpdCurve(p.curves[0]);assert.deepEqual(points[0],[0,0,0]);assert.deepEqual(points.at(-1),[0,0,-10]);
  assert.ok(Math.abs(points[4][2]+5)<1e-6);
});
test('PPD rejects unknown versions, truncated blocks and invalid curve indices',()=>{
  let b=descriptor();b.writeUInt32LE(26);assert.throws(()=>parsePpd(b),/version/);
  assert.throws(()=>parsePpd(descriptor().subarray(0,-1)),/bounds/);
  b=descriptor();b.writeUInt32LE(1,304+108);b.writeInt32LE(99,304+76);assert.throws(()=>parsePpd(b),/connection index/);
});
test('prefab origin mapping rotates and translates with one-to-one control alignment',()=>{
  const ppd=parsePpd(descriptor());const nodes=new Map([
    ['a',{position:[100,7,200],rotation:[1,0,0,0]}],['b',{position:[90,7,200],rotation:[1,0,0,0]}]]);
  const fit=fitPrefab({nodeUids:['a','b'],origin:1},ppd,nodes);
  assert.ok(fit.validated);assert.deepEqual(fit.mapping,[1,0]);
  assert.ok(Math.hypot(...fit.apply(ppd.nodes[0].position).map((x,i)=>x-[90,7,200][i]))<1e-8);
  nodes.get('b').position[1]+=1;assert.throws(()=>fitPrefab({nodeUids:['a','b'],origin:1},ppd,nodes),/valid fits/);
});
test('asset resolver rejects traversal and drive-qualified paths',()=>{
  assert.throws(()=>resolveAsset([], '/../private.ppd'),/Invalid asset/);
  assert.throws(()=>resolveAsset([], 'C:/private.ppd'),/Invalid asset/);
});
test('prefab candidates require bounded variable arrays and reciprocal nodes',()=>{
  const b=Buffer.alloc(250);b.writeUInt32LE(4,20);b.writeBigUInt64LE(100n,24);b.writeBigUInt64LE(1n,77);
  b.writeUInt32LE(2,97);b.writeBigUInt64LE(200n,101);b.writeBigUInt64LE(201n,109);
  const a={uid:'00000000000000c8',forward:'0000000000000064',backward:'0000000000000000'},c={...a,uid:'00000000000000c9'};
  const table={offset:250,prefabOffsets:[20],nodes:[a,c]},nodes=new Map([[a.uid,a],[c.uid,c]]);
  assert.equal(extractPrefabs(b,table,nodes).instances.length,1);
  b.writeUInt32LE(1000000,93);assert.equal(extractPrefabs(b,table,nodes).instances.length,0);
});
test('PPD topology retains explicit directed links, rejects crossings and gaps',()=>{
  const a={index:0,start:[0,0,0],end:[0,0,-10],next:[1],previous:[]};
  const b={index:1,start:[0,0,-10],end:[10,0,-10],next:[],previous:[0]};
  assert.equal(validateCurveConnections([a,b]).connections.length,1);
  b.start=[0,5,-10];assert.equal(validateCurveConnections([a,b]).connections.length,0);
  b.start=[0,0,-10];b.previous=[];assert.equal(validateCurveConnections([a,b]).connections.length,0);
});
test('anchor quaternion restores pitched prefab geometry instead of flattening it',()=>{
  const ppd=parsePpd(descriptor()),angle=.2,q=[Math.cos(angle/2),Math.sin(angle/2),0,0];
  const nodes=new Map([['a',{position:[100,5,200],rotation:q,forward:'prefab'}],
    ['b',{position:[100,5+10*Math.sin(angle),200-10*Math.cos(angle)],rotation:q}]]);
  const fit=fitPrefab({uid:'prefab',nodeUids:['a','b'],origin:0},ppd,nodes);
  assert.equal(fit.method,'anchor quaternion');assert.ok(fit.maxError<1e-8);assert.ok(fit.validated);
});
test('full-road delivery can retain anchor geometry with an explicit alignment warning',()=>{
  const ppd=parsePpd(descriptor()),nodes=new Map([
    ['a',{position:[0,0,0],rotation:[1,0,0,0],forward:'p'}],
    ['b',{position:[0,2,-10],rotation:[1,0,0,0]}]]);
  const instance={uid:'p',origin:0,nodeUids:['a','b']};
  assert.throws(()=>fitPrefab(instance,ppd,nodes),/valid fits/);
  const retained=fitPrefab(instance,ppd,nodes,.15,{retainUnvalidated:true});
  assert.equal(retained.validated,false);assert.ok(retained.maxError>1);assert.deepEqual(retained.apply([0,0,-10]),[0,0,-10]);
});
