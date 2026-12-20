import unittest,math
import sqlite3,tempfile,json,time
from pathlib import Path
from dataclasses import replace
from ets2pilot.telemetry.protocol import EgoState
from types import SimpleNamespace
from ets2pilot.control.tracking import project,target_at,pursuit,TrackingError,Matcher,Tracking
from ets2pilot.control.longitudinal import PID, SpeedController

class TrackingTests(unittest.TestCase):
    def test_speed_controller_pedal_exclusion_and_manual_reset(self):
        controller=SpeedController()
        throttle,brake=controller.step(2,.05,5)
        self.assertGreater(throttle,0);self.assertEqual(brake,0)
        controller.reset();throttle,brake=controller.step(8,.05,5)
        self.assertEqual(throttle,0);self.assertGreater(brake,0)
        self.assertEqual(controller.step(8,.05,None),(0.,0.))
        self.assertEqual(controller.pid.integral,0)
    def test_navigation_highlight_only_current_connected_chain(self):
        from ets2pilot.control.navigation import relevant_chain
        plan={'geometry':{'a':((0,0,0),(0,0,-20)),'b':((0,0,-20),(0,0,-40)),
                          'unrelated':((10,0,-20),(10,0,-40))},'successors':{'a':'b'}}
        ego=SimpleNamespace(x=.1,y=0,z=-5,forward=(0,-1))
        chain,_=relevant_chain(plan,ego)
        self.assertEqual(chain,('a','b'))
        plan['ranks']={'a':0,'b':1};plan['destination_lanes']={'b'}
        ego.x=100
        self.assertEqual(relevant_chain(plan,ego)[0],())
        self.assertEqual(relevant_chain(plan,ego,display_full=True)[0],('a','b'))
    def test_pid_anti_windup_and_reset(self):
        pid=PID(1,.5,.1,.4)
        for _ in range(200):self.assertLessEqual(abs(pid.step(10,.05)),.4)
        self.assertEqual(pid.integral,0)
        pid.reset();self.assertEqual(pid.step(0,.05),0)
        with self.assertRaises(TrackingError):pid.step(float('nan'),.05)






    def test_observation_reacquires_but_active_tracking_keeps_lane_lock(self):
        root=Path(__file__).resolve().parents[2]/'output/lateral';root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            path=Path(folder)/'map.sqlite';db=sqlite3.connect(path)
            db.executescript('''CREATE TABLE lanes(id TEXT,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT);
                CREATE TABLE map_elements(id TEXT,kind TEXT,source_uid TEXT,geometry_json TEXT,properties_json TEXT);
                CREATE VIRTUAL TABLE lane_index USING rtree(rowid,min_x,max_x,min_z,max_z);
                CREATE VIRTUAL TABLE element_index USING rtree(rowid,min_x,max_x,min_z,max_z);
                CREATE TABLE edges(from_id TEXT,to_id TEXT);''')
            for i,x in enumerate((0,10),1):
                db.execute('INSERT INTO lanes VALUES(?,?,?,?,?)',(str(i),'road_candidate','road',json.dumps([[x,0,100],[x,0,-100]]),'{}'))
                db.execute('INSERT INTO lane_index VALUES(?,?,?,?,?)',(i,x,x,-100,100))
            db.commit();db.close()
            ego=EgoState(status='driving',session=1,pose_valid=True,pose_fresh=True,x=0,y=0,z=0,heading=0,speed_mps=2,received_monotonic=time.monotonic())
            matcher=Matcher(path);self.assertEqual(matcher.sample(ego).lane,'1')
            moved=replace(ego,x=10,received_monotonic=time.monotonic())
            self.assertEqual(matcher.sample(moved).lane,'1')
            self.assertEqual(matcher.sample(moved,allow_reacquire=True).lane,'2')
            fast=matcher.sample(replace(moved,speed_mps=10,received_monotonic=time.monotonic()))
            self.assertTrue(fast.ready);self.assertEqual(fast.lane,'2');self.assertTrue(fast.points)



    def test_projection_filters_wrong_direction_and_bridge_level(self):
        points=((0,0,20),(0,0,-20))
        p=project(points,1,0,0,(0,-1));self.assertAlmostEqual(p[0],1)
        self.assertIsNone(project(points,1,10,0,(0,-1)))
        self.assertIsNone(project(points,1,0,0,(0,1)))

    def test_target_progresses_forward_and_rejects_missing_horizon(self):
        points=((0,0,20),(0,0,-20));p=project(points,0,0,0,(0,-1))
        self.assertEqual(target_at(points,p,10),(0,0,-10))
        with self.assertRaises(TrackingError):target_at(points,p,30)

    def test_left_right_correction_and_straight_line(self):
        ego=SimpleNamespace(x=1,z=0,forward=(0,-1))
        self.assertGreater(pursuit(ego,(0,0,-10)),0) # Ego is right of route: turn left.
        ego.x=-1;self.assertLess(pursuit(ego,(0,0,-10)),0)
        ego.x=0;self.assertEqual(pursuit(ego,(0,0,-10)),0)

if __name__=='__main__':unittest.main()
