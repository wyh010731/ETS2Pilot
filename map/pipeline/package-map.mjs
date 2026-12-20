import fs from 'node:fs';import path from 'node:path';import {DatabaseSync} from 'node:sqlite';import {fileURLToPath} from 'node:url';
export function packageMap(output='map'){
  const db=new DatabaseSync(path.join(output,'map.sqlite'));
  try{
    db.prepare('ATTACH DATABASE ? AS original').run(path.resolve('output/map/all-roads.sqlite'));
    db.exec(`CREATE TABLE IF NOT EXISTS source_nodes AS SELECT * FROM original.nodes;
      CREATE TABLE IF NOT EXISTS road_looks AS SELECT * FROM original.road_looks;
      CREATE TABLE IF NOT EXISTS road_sources AS SELECT uid,sector,hidden,properties_json FROM original.features WHERE kind='road';
      CREATE UNIQUE INDEX IF NOT EXISTS road_source_uid ON road_sources(uid);
      CREATE TABLE IF NOT EXISTS prefab_instances(uid TEXT PRIMARY KEY,properties_json TEXT);
      CREATE TABLE IF NOT EXISTS lane_road_sources(lane_id TEXT,road_uid TEXT,range_json TEXT,PRIMARY KEY(lane_id,road_uid));
      CREATE TABLE IF NOT EXISTS boundary_lines(boundary_id TEXT,line_id TEXT,PRIMARY KEY(boundary_id,line_id));
      BEGIN; DELETE FROM prefab_instances; DELETE FROM lane_road_sources; DELETE FROM boundary_lines;`);
    const prefab=db.prepare('INSERT INTO prefab_instances VALUES(?,?)');for(const p of JSON.parse(fs.readFileSync('output/map/prefabs.json')))prefab.run(p.uid,JSON.stringify(p));
    const link=db.prepare('INSERT INTO lane_road_sources VALUES(?,?,?)');for(const r of db.prepare("SELECT id,properties_json FROM lanes WHERE kind='road_candidate'").iterate()){
      const p=JSON.parse(r.properties_json);for(const uid of p.sourceUids??[p.sourceUid])link.run(r.id,uid,JSON.stringify(p.sourceRanges?.find(s=>s.roadUid===uid)??null));
    }
    db.exec(`INSERT INTO boundary_lines SELECT b.id,l.id FROM map_elements b JOIN map_elements l ON l.source_uid=b.source_uid AND l.kind='line' WHERE b.kind='paint_edge_candidate' AND json_extract(b.properties_json,'$.source.side')=json_extract(l.properties_json,'$.source.side') AND abs(json_extract(b.properties_json,'$.source.worldLateralX')-json_extract(l.properties_json,'$.source.worldLateralX'))<0.08;
      COMMIT; CREATE INDEX IF NOT EXISTS road_to_lanes ON lane_road_sources(road_uid);`);
    const summary={sourceNodes:db.prepare('SELECT count(*) n FROM source_nodes').get().n,roadSources:db.prepare('SELECT count(*) n FROM road_sources').get().n,prefabInstances:db.prepare('SELECT count(*) n FROM prefab_instances').get().n,laneRoadAssociations:db.prepare('SELECT count(*) n FROM lane_road_sources').get().n,boundaryLineAssociations:db.prepare('SELECT count(*) n FROM boundary_lines').get().n};
    db.prepare('INSERT OR REPLACE INTO metadata VALUES(?,?)').run('source_packaging',JSON.stringify(summary));
    const report=JSON.parse(fs.readFileSync(path.join(output,'report.json')));report.sourcePackaging=summary;fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2));db.prepare('INSERT OR REPLACE INTO metadata VALUES(?,?)').run('combined_map_report',JSON.stringify(report));
    fs.writeFileSync(path.join(output,'source-packaging.json'),JSON.stringify(summary,null,2));console.log(summary);return summary;
  }finally{db.close();}
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))packageMap(process.argv[2]);
