import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from ets2pilot.mapdata import database

class DatabaseTests(unittest.TestCase):
    def setUp(self):
        parent=Path(__file__).resolve().parents[2]/'output/desktop-map/tests'
        parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent)
        self.filename=Path(self.directory.name)/'map.sqlite'
        db=sqlite3.connect(self.filename)
        db.executescript('''CREATE TABLE lanes(id TEXT PRIMARY KEY,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT);
            CREATE TABLE map_elements(id TEXT PRIMARY KEY,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT);
            CREATE VIRTUAL TABLE lane_index USING rtree(rowid,min_x,max_x,min_z,max_z);
            CREATE VIRTUAL TABLE element_index USING rtree(rowid,min_x,max_x,min_z,max_z);
            CREATE TABLE edges(from_id TEXT,to_id TEXT); CREATE INDEX outgoing ON edges(from_id);
            CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);''')
        for i,feature_id in enumerate(('a','b','c'),1):
            points=[[0,0,-10*(i-1)],[0,0,-10*i]]
            db.execute('INSERT INTO lanes VALUES(?,?,?,?,?)',(feature_id,'road_candidate','road',json.dumps(points),'{}'))
            db.execute('INSERT INTO lane_index VALUES(?,?,?,?,?)',(i,0,0,-10*i,-10*(i-1)))
        db.execute('INSERT INTO map_elements VALUES(?,?,?,?,?)',('paint','paint_edge_candidate','road',json.dumps([[2,0,0],[2,0,-30]]),'{}'))
        db.execute('INSERT INTO element_index VALUES(1,2,2,-30,0)')
        db.executemany('INSERT INTO edges VALUES(?,?)',[('a','b'),('b','c'),('c','a')])
        db.execute('INSERT INTO metadata VALUES(?,?)',('combined_map_report',json.dumps({'sourceRoads':1})))
        db.commit()
        db.close()
    def tearDown(self):
        self.directory.cleanup()
    def test_readonly_and_connection_closes(self):
        with database.connect(self.filename) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM lanes")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
    def test_missing_database_never_created(self):
        missing=self.filename.with_name('missing.sqlite')
        with self.assertRaises(FileNotFoundError):
            with database.connect(missing):
                pass
        self.assertFalse(missing.exists())
    def test_rtree_filters_both_layers(self):
        with database.connect(self.filename) as db:
            rows=list(database.spatial_rows(db,(-1,-9,3,-1)))
            self.assertEqual({r['id'] for r in rows},{'a','paint'})
            self.assertEqual(list(database.spatial_rows(db,(100,100,110,110))),[])
    def test_picking_uses_segments_and_enabled_layers(self):
        self.assertEqual(database.pick(self.filename,.1,-5,3,{'road_candidate'})['id'],'a')
        self.assertEqual(database.pick(self.filename,.1,-5,3,{'paint_edge_candidate'})['id'],'paint')
    def test_directed_route_stops_at_cycle_and_uses_existing_links(self):
        route=database.example_route(self.filename,'a',(-5,-30,5,0))
        self.assertEqual([r['id'] for r in route],['a','b','c'])
    def test_spatial_limit_fails_instead_of_silently_truncating(self):
        with database.connect(self.filename) as db:
            with self.assertRaisesRegex(ValueError,'上限'):
                list(database.spatial_rows(db,(-5,-50,5,0),limit=1))
    def test_properties_and_unknown_id(self):
        self.assertIsNone(database.lookup(self.filename,'missing'))
        self.assertEqual(database.lookup(self.filename,'paint')['points'][0],[2,0,0])

if __name__=='__main__':
    unittest.main()
