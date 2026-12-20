import test from 'node:test';
import assert from 'node:assert/strict';
import {parseSector} from '../../map/pipeline/sector.mjs';

function header(b,count=1){b.writeUInt32LE(907);b.writeBigUInt64LE(0x750461n,4);b.writeUInt32LE(3,12);b.writeUInt32LE(count,16);}
function roadSector(){const b=Buffer.alloc(20+269+4+2*56+4);header(b);b.writeUInt32LE(3,20);b.writeBigUInt64LE(100n,24);b.writeUInt32LE(2,289);return b;}
test('sequential parser consumes declared items, nodes and exact file ending',()=>{
  const b=roadSector(),s=parseSector(b);assert.equal(s.itemCount,1);assert.equal(s.records[0].name,'Road');
  assert.equal(s.records[0].offset,20);assert.equal(s.records[0].byteLength,269);assert.equal(s.nodeCount,2);assert.equal(s.consumed,b.length);
});
test('unknown item, corrupted declared counts, truncation and trailing bytes fail closed',()=>{
  let b=roadSector();b.writeUInt32LE(999,20);assert.throws(()=>parseSector(b),/Unsupported item type/);
  b=roadSector();b.writeUInt32LE(2,16);assert.throws(()=>parseSector(b));
  assert.throws(()=>parseSector(roadSector().subarray(0,-1)),/bounds/);
  assert.throws(()=>parseSector(Buffer.concat([roadSector(),Buffer.alloc(1)])),/Trailing bytes/);
});
test('compound child Road is counted, not skipped as decoration',()=>{
  const b=Buffer.alloc(20+57+8+4+269+4+4+4);header(b);
  b.writeUInt32LE(40,20);b.writeBigUInt64LE(1n,24);b.writeUInt32LE(1,85);
  b.writeUInt32LE(3,89);b.writeBigUInt64LE(2n,93);
  const s=parseSector(b);assert.deepEqual(s.records.map(r=>[r.name,r.depth]),[['Compound',0],['Road',1]]);assert.equal(s.consumed,b.length);
});
