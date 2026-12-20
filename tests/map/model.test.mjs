import test from 'node:test';
import assert from 'node:assert/strict';
import {parsePmg,parsePmd,materialInfo,surfaceBoundary} from '../../map/pipeline/model.mjs';
import {interpolateRotation,sweepPoint} from '../../map/pipeline/geometry.mjs';

function pmg(){
  const b=Buffer.alloc(278);b.writeUInt8(21);b.write('gmP',1,'ascii');b.writeUInt32LE(1,4);b.writeUInt32LE(1,8);b.writeUInt32LE(112,76);b.writeUInt32LE(136,84);
  b.writeBigUInt64LE(1n,112);b.writeUInt32LE(1,120);b.writeUInt32LE(3,136);b.writeUInt32LE(3,140);
  for(const o of [68,72,76,80,84,88,92])b.writeInt32LE(-1,136+o);b.writeUInt32LE(236,200);b.writeUInt32LE(272,232);
  [0,0,0,1,0,0,0,0,-1].forEach((v,i)=>b.writeFloatLE(v,236+i*4));[0,1,2].forEach((v,i)=>b.writeUInt16LE(v,272+i*2));return b;
}
test('PMG uses actual triangle indices and static vertex positions',()=>{
  const p=parsePmg(pmg());assert.deepEqual(p.pieces[0].positions,[[0,0,0],[1,0,0],[0,0,-1]]);assert.deepEqual(p.pieces[0].indices,[0,1,2]);assert.equal(p.parts[0].count,1);
});
test('PMG rejects bad versions, out-of-range vertex indices and truncated geometry',()=>{
  let b=pmg();b[0]=22;assert.throws(()=>parsePmg(b),/0x15/);
  b=pmg();b.writeUInt16LE(3,272);assert.throws(()=>parsePmg(b),/exceeds vertex/);
  assert.throws(()=>parsePmg(pmg().subarray(0,-1)),/bounds/);
});
test('PMD rejects truncated descriptor and unknown version',()=>{
  assert.throws(()=>parsePmd(Buffer.alloc(20)),/bounds/);assert.throws(()=>parsePmd(Buffer.alloc(64)),/version/);
});
test('swept road retains explicit lateral dimensions and road height',()=>{
  const nodes=new Map([['a',{position:[0,5,0],rotation:[1,0,0,0]}],['b',{position:[0,5,-100],rotation:[1,0,0,0]}]]),r={node0:'a',node1:'b'};
  assert.deepEqual(sweepPoint(r,nodes,.5,4,1),[4,6,-50]);assert.deepEqual(interpolateRotation([1,0,0,0],[-1,0,0,0],.5),[1,0,0,0]);
});
test('material flags distinguish real road material from invisible helper mesh',()=>{
  assert.ok(materialInfo('substance: "road"').isRoad);assert.ok(materialInfo('effect: "eut2.none.rfx" {}').invisible);assert.equal(materialInfo('substance:"grass"').isRoad,false);
});
test('surface boundaries weld duplicate vertices and remove internal triangle edges',()=>{
  const positions=[[0,0,0],[1,0,0],[1,0,1],[0,0,0],[1,0,1],[0,0,1]],p={positions,normals:positions.map(()=>[0,1,0]),indices:[0,1,2,3,4,5]};
  const b=surfaceBoundary(p);assert.equal(b.loops.length,1);assert.equal(b.loops[0].length,4);assert.equal(b.rejectedComponents,0);
});
test('surface boundary retains an island hole as a separate closed loop',()=>{
  const positions=[[-2,0,-2],[2,0,-2],[2,0,2],[-2,0,2],[-1,0,-1],[1,0,-1],[1,0,1],[-1,0,1]],indices=[];
  for(let i=0;i<4;i++){const n=(i+1)%4;indices.push(i,n,4+i,n,4+n,4+i);}
  const b=surfaceBoundary({positions,indices,normals:positions.map(()=>[0,1,0])});assert.equal(b.loops.length,2);assert.equal(b.rejectedComponents,0);
});
test('non-manifold boundary falls back to source triangles instead of guessed loops',()=>{
  const positions=[[0,0,0],[1,0,0],[0,0,1],[-1,0,0],[0,0,-1]],p={positions,indices:[0,1,2,0,3,4],normals:positions.map(()=>[0,1,0])};
  const b=surfaceBoundary(p);assert.equal(b.loops.length,0);assert.equal(b.rejectedComponents,1);assert.equal(b.fallbackTriangles.length,2);
});
