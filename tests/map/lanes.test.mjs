import test from 'node:test';
import assert from 'node:assert/strict';
import {endpointConstraint,distance} from '../../map/pipeline/geometry.mjs';
import {buildChainConnector} from '../../map/pipeline/road-chains.mjs';
const buildConnector=(road,nodes,a,b,forward)=>buildChainConnector({segments:[{road,forward:true,start:road.node0,end:road.node1}]},nodes,a,b,forward,1);
const nodes=new Map([['a',{position:[0,0,0],rotation:[1,0,0,0]}],['b',{position:[0,0,-100],rotation:[1,0,0,0]}]]);
const road={node0:'a',node1:'b',length:100};
test('two endpoint constraints produce a directed offset lane with no fabricated boundary',()=>{
  const a={point:[2,0,0],direction:[0,0,-1]},b={point:[3,0,-100],direction:[0,0,-1]},r=buildConnector(road,nodes,a,b,true);
  assert.ok(!r.error);assert.ok(distance(r.points[0],a.point)<1e-9);assert.ok(distance(r.points.at(-1),b.point)<1e-9);assert.equal(r.points.length,101);
  assert.ok(r.points.every(p=>p[0]>=2&&p[0]<=3));
});
test('reverse lane follows travel direction',()=>{
  const r=buildConnector(road,nodes,{point:[-2,0,-100],direction:[0,0,1]},{point:[-2,0,0],direction:[0,0,1]},false);
  assert.ok(!r.error);assert.equal(r.points[0][2],-100);assert.equal(r.points.at(-1)[2],0);
});
test('reject longitudinal gaps and opposing headings rather than joining by distance',()=>{
  const b={point:[2,0,-100],direction:[0,0,-1]};
  assert.match(buildConnector(road,nodes,{point:[2,0,2],direction:[0,0,-1]},b,true).error,/cross-section/);
  assert.match(buildConnector(road,nodes,{point:[2,0,0],direction:[0,0,1]},b,true).error,/heading/);
});
test('cross-section retains vertical offset and reports longitudinal error',()=>{
  const c=endpointConstraint([3,2,4],{center:[0,0,0],right:[1,0,0],up:[0,1,0]});assert.deepEqual(c,{x:3,y:2,residual:4});
});
