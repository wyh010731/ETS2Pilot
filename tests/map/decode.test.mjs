import test from 'node:test';
import assert from 'node:assert/strict';
import {extractRoads} from '../../map/pipeline/decode.mjs';
import {sampleRoad,lengthConstrainedScale,roadFrame,distance} from '../../map/pipeline/geometry.mjs';
import {parseSector} from '../../map/pipeline/sector.mjs';
import {readNode} from '../../map/pipeline/binary.mjs';
function nodeTable(b){const s=parseSector(b);return {offset:s.nodeTableOffset,roadOffsets:s.records.filter(r=>r.type===3).map(r=>r.offset),nodes:Array.from({length:s.nodeCount},(_,i)=>readNode(b,s.nodesOffset+i*56))};}

function fixture(){
  const b=Buffer.alloc(20+269+4+112+4);
  b.writeUInt32LE(907);b.writeBigUInt64LE(0x750461n,4);b.writeUInt32LE(3,12);b.writeUInt32LE(1,16);
  b.writeUInt32LE(3,20);b.writeBigUInt64LE(100n,24);
  b.writeBigUInt64LE(200n,20+249);b.writeBigUInt64LE(201n,20+257);b.writeFloatLE(100,20+265);
  b.writeUInt32LE(2,289);
  for(let i=0;i<2;i++){
    const p=293+i*56;b.writeBigUInt64LE(BigInt(200+i),p);b.writeInt32LE(-100*256*i,p+16);
    b.writeFloatLE(1,p+20);b.writeBigUInt64LE(100n,p+(i===0?44:36));
    // first node flags=1 also creates a suffix-table candidate: recovery must
    // retain the maximal aligned node table, not silently drop the first node.
    b.writeUInt32LE(1,p+52);
  }
  return b;
}
test('sequential parser reads the complete declared node table',()=>{
  const table=nodeTable(fixture());assert.equal(table.nodes.length,2);assert.equal(table.offset,289);
});
test('reject truncated input and unsupported format',()=>{
  assert.throws(()=>nodeTable(fixture().subarray(0,-1)));
  const b=fixture();b.writeUInt32LE(906);assert.throws(()=>nodeTable(b),/Requires/);
});
test('Road requires actual reciprocal node references',()=>{
  const b=fixture(),t=nodeTable(b),nodes=new Map(t.nodes.map(n=>[n.uid,n]));
  let result=extractRoads(b,t,nodes);assert.equal(result.roads.length,1);assert.ok(result.roads[0].lengthValidated);
  nodes.get(t.nodes[1].uid).backward='0000000000000000';
  result=extractRoads(b,t,nodes);assert.equal(result.roads.length,0);assert.equal(result.rejected.length,1);
});
test('Hermite interpolation preserves endpoints and straight-line metric',()=>{
  const a={position:[0,5,0],rotation:[1,0,0,0]},b={position:[0,5,-100],rotation:[1,0,0,0]};
  const p=sampleRoad(a,b,10);assert.deepEqual(p[0],a.position);assert.deepEqual(p.at(-1),b.position);
  assert.ok(Math.abs(p[5][2]+50)<1e-8);
});
test('target road length-constrained candidate retains endpoints and shared sweep geometry',()=>{
  const a={position:[-28483.6796875,41.98828125,5340.3984375],rotation:[-.8652083873748779,-8.113809712995135e-8,.5014125108718872,-4.7021810445357914e-8]};
  const b={position:[-28414.6484375,37.48828125,5403.26953125],rotation:[.09647130966186523,-.004580903332680464,.9942050576210022,.047210268676280975]};
  const scale=lengthConstrainedScale(a,b,112.15879821777344);assert.ok(scale>1&&scale<2);
  const points=sampleRoad(a,b,256,scale);assert.deepEqual(points[0],a.position);assert.deepEqual(points.at(-1),b.position);
  assert.ok(Math.abs(points.slice(1).reduce((s,p,i)=>s+distance(p,points[i]),0)-112.15879821777344)<1e-6);
  const frame=roadFrame({node0:'a',node1:'b',tangentScale:scale},new Map([['a',a],['b',b]]),.5);
  assert.ok(distance(frame.center,points[128])<1e-5);
});
