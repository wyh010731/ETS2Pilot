import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {writeRoadDelivery} from '../../map/pipeline/delivery.mjs';

function temporaryOutput(t){
  fs.mkdirSync('output',{recursive:true});const output=fs.mkdtempSync(path.resolve('output/delivery-test-'));
  t.after(()=>{const target=path.resolve(output),root=path.resolve('output')+path.sep;if(!target.startsWith(root)||!path.basename(target).startsWith('delivery-test-'))throw new Error('Unsafe test cleanup path');fs.rmSync(target,{recursive:true,force:true});});
  return output;
}

test('unified SQLite and JSONL retain hidden roads, native XYZ and complete counts',t=>{
  const output=temporaryOutput(t);
  const roads=[{uid:'road1',sector:'sector.base',roadLook:'0000000000000001',flags:1<<25,length:10,
    points:[[0,2,0],[0,2,-10]]}];
  const curves=[{uid:'prefab1:0',prefabUid:'prefab1',sector:'sector.base',length:5,points:[[0,2,-10],[5,2,-10]]}];
  const looks=new Map([['0',{token:'0',name:'Example road',category:'road',lanesLeft:[],lanesRight:[]}]]);
  const report={coverage:{declaredRoads:1,exportedRoads:1},relativeLengthError:{},prefabLengthCheck:{},prefabPlacementFailures:0};
  const result=writeRoadDelivery(output,roads,curves,new Map(),looks,report);
  assert.equal(result.featureCount,2);assert.ok(result.allHiddenRecordsIncluded);
  const db=new DatabaseSync(path.join(output,'all-roads.sqlite'),{readOnly:true});
  try{
    assert.equal(db.prepare('SELECT count(*) AS n FROM roads').get().n,1);
    assert.equal(db.prepare('SELECT count(*) AS n FROM prefab_roads').get().n,1);
    assert.equal(db.prepare('SELECT hidden FROM roads').get().hidden,1);
    assert.equal(db.prepare('SELECT count(*) AS n FROM feature_index WHERE min_x<=1 AND max_x>=-1 AND min_z<=-9 AND max_z>=-11').get().n,2);
    assert.deepEqual(JSON.parse(db.prepare('SELECT geometry_json FROM roads').get().geometry_json).coordinates[0],[0,2,0]);
    assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check,'ok');
  }finally{db.close();}
  assert.equal(fs.readFileSync(path.join(output,'all-roads.jsonl'),'utf8').trim().split('\n').length,2);
});
test('native pipeline can omit the duplicate JSONL export',t=>{
  const output=temporaryOutput(t);
  const result=writeRoadDelivery(output,[],[],new Map(),new Map(),{coverage:{},relativeLengthError:{},prefabLengthCheck:{}},{jsonl:false});
  assert.equal(result.featureCount,0);assert.ok(!fs.existsSync(path.join(output,'all-roads.jsonl')));assert.ok(fs.existsSync(path.join(output,'all-roads.sqlite')));
  assert.ok(!result.files.includes('all-roads.jsonl'));
});
