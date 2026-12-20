import test from 'node:test';
import assert from 'node:assert/strict';
import {traceRoadChains,buildChainConnector} from '../../map/pipeline/road-chains.mjs';
const a={uid:'a',node0:'0',node1:'1',length:50},b={uid:'b',node0:'2',node1:'1',length:50};
const nodes=new Map([['0',{position:[0,0,0],rotation:[1,0,0,0]}],['1',{position:[0,0,-50],rotation:[1,0,0,0]}],['2',{position:[0,0,-100],rotation:[0,0,1,0]}]]);
test('chains follow shared UID and retain reversed segment orientation',()=>{
  const chains=traceRoadChains([a,b],new Set(['0','2']));assert.equal(chains.length,1);assert.deepEqual(chains[0].segments.map(s=>s.forward),[true,false]);
});
test('branch and prefab nodes stop chain traversal without losing roads',()=>{
  const c={uid:'c',node0:'1',node1:'3'};assert.equal(traceRoadChains([a,b,c]).length,3);
  assert.equal(traceRoadChains([a,b],new Set(['1'])).length,2);
});
test('closed components are explicit and inventory has no duplicated roads',()=>{
  const roads=[a,{uid:'b',node0:'1',node1:'2'},{uid:'c',node0:'2',node1:'0'}],chains=traceRoadChains(roads);
  assert.equal(chains.length,1);assert.equal(chains[0].closed,true);assert.equal(new Set(chains.flatMap(c=>c.segments.map(s=>s.road.uid))).size,3);
});
test('chain sweep validates joins, flags a direction-discontinuous shared node',()=>{
  // Correct frame at shared nodes requires consistent orientation along each stored road.
  const straightB={...b,node0:'1',node1:'2'};const goodNodes=new Map(nodes);goodNodes.set('2',{position:[0,0,-100],rotation:[1,0,0,0]});
  const chain=traceRoadChains([a,straightB])[0],start={point:[2,0,0],direction:[0,0,-1]},end={point:[2,0,-100],direction:[0,0,-1]};
  const good=buildChainConnector(chain,goodNodes,start,end);assert.ok(!good.error);assert.ok(good.maxSeamGap<1e-8);assert.equal(good.ranges.length,2);
  const bad=buildChainConnector(traceRoadChains([a,b])[0],nodes,start,end);assert.ok(bad.error);
});
