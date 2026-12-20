import test from 'node:test';import assert from 'node:assert/strict';import {pointPolylineGap} from '../../map/pipeline/audit-boundary-overlap.mjs';
test('overlap audit measures segment distance rather than sparse point distance',()=>{
  assert.equal(pointPolylineGap([.2,0,-50],[[[0,0,0],[0,0,-100]]]),.2);
});
test('overlap audit excludes vertically separate paths',()=>{
  assert.equal(pointPolylineGap([0,10,-50],[[[0,0,0],[0,0,-100]]]),Infinity);
});
