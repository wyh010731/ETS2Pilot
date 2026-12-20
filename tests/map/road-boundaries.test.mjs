import test from 'node:test';import assert from 'node:assert/strict';
import {sliceSurface,mergeIntervals,templateSections} from '../../map/pipeline/road-boundaries.mjs';
import {templateLateralPosition,sweepPoint} from '../../map/pipeline/geometry.mjs';
function strip(min,max,z0=0,z1=15,marking=false){return {positions:[[min,0,z0],[max,0,z0],[min,0,z1],[max,0,z1]],normals:Array.from({length:4},()=>[0,1,0]),indices:[0,2,1,1,2,3],materialPath:marking?'lines.mat':'asphalt.mat',appearance:{substance:marking?null:'road',textures:[marking?'/material/special/lines_eu_01.tobj':'/material/road/asphalt.tobj'],curb:false,invisible:false}};}
test('triangle slices join shared faces while retaining gaps between carriageways',()=>{
  assert.deepEqual(sliceSurface([strip(0,4),strip(6,10)],7.23),[[0,4],[6,10]]);assert.deepEqual(mergeIntervals([[1,2],[0,1]]),[[0,2]]);
});
test('continuous paint edges remain inside the asphalt width and dashed internal line is excluded',()=>{
  const r=templateSections([strip(0,12.5),strip(.025,.175,0,15,true),strip(9.075,9.225,0,15,true),strip(4.425,4.575,0,5,true)]);
  assert.ok(!r.error);assert.deepEqual(r.carriageways[0].surface,[0,12.5]);assert.equal(r.carriageways[0].paintEdges.length,2);assert.ok(Math.abs(r.carriageways[0].paintEdges[1].x-9.15)<1e-6);assert.equal(r.carriageways[0].continuousBands.length,2);
});
test('unknown substance does not silently produce a guessed road width',()=>{
  const p=strip(0,8);p.appearance.substance=null;assert.match(templateSections([p]).error,/explicit road/);
});
test('single marking cannot fabricate a pair of carriageway boundaries',()=>{
  assert.equal(templateSections([strip(0,8),strip(1,1.15,0,15,true)]).carriageways[0].paintEdges,null);
});
test('line layer retains partially supported internal bands without inventing dashed-line semantics',()=>{
  const r=templateSections([strip(0,12.5),strip(.025,.175,0,15,true),strip(9.075,9.225,0,15,true),strip(4.425,4.575,0,5,true)]);
  assert.equal(r.markingBands.length,3);const internal=r.markingBands.find(b=>Math.abs(b.x-4.5)<.01);assert.ok(internal.coverage>0&&internal.coverage<.84);assert.equal(internal.pattern,undefined);
});
test('road offset is applied before left template mirroring',()=>{
  assert.equal(templateLateralPosition(13.5,1,2),15.5);assert.equal(templateLateralPosition(13.5,-1,2),-15.5);
  assert.equal(templateLateralPosition(-4.5,1,6.5),2);assert.equal(templateLateralPosition(-4.5,-1,6.5),-2);
  assert.equal(templateLateralPosition(-4.5,1,0),-4.5);
});
test('offset preserves a PPD-constrained lane between its source paint edges',()=>{
  const nodes=new Map([['a',{position:[0,0,0],rotation:[1,0,0,0]}],['b',{position:[0,0,-100],rotation:[1,0,0,0]}]]),road={node0:'a',node1:'b'};
  const boundary=sweepPoint(road,nodes,.5,templateLateralPosition(13.5,1,2)),lane=sweepPoint(road,nodes,.5,13.25);
  assert.ok(Math.abs(boundary[0]-lane[0]-2.25)<1e-9);
});
