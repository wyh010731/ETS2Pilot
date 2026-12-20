import math
import struct
import unittest
from types import SimpleNamespace
from ets2pilot.perception.receiver import decode,VEHICLE,TRAILER,PARKED,SIGNAL,HEALTH,PerceptionReceiver,Scene

def buffers():return bytearray(6960),bytearray(1720),bytearray(1920)

class PerceptionTests(unittest.TestCase):
    def test_empty_slots_and_world_origin(self):
        t,p,s=buffers();self.assertEqual(decode(t,p,s),((),0))
        VEHICLE.pack_into(t,0,0,0,0,1,0,0,0,2,3,6,5,.1,0,1,0,0)
        actors,rejected=decode(t,p,s)
        self.assertEqual(len(actors),1);self.assertEqual(actors[0].x,0);self.assertEqual(rejected,0)

    def test_parent_trailer_parked_and_signal_grid(self):
        t,p,s=buffers()
        VEHICLE.pack_into(t,0,10,5,20,1,0,0,0,2,3,6,5,.1,1,7,0,0)
        TRAILER.pack_into(t,54,10,5,30,1,0,0,0,2,3,10)
        PARKED.pack_into(p,0,15,5,20,1,0,0,0,2,3,6,8,0)
        SIGNAL.pack_into(s,0,2,5,3,-2,3,1,0,0,0,1,12,2,9)
        actors,rejected=decode(t,p,s)
        self.assertEqual(rejected,0);self.assertEqual([a.kind for a in actors],['vehicle','trailer','parked','light'])
        self.assertEqual((actors[3].x,actors[3].z),(-1022,1539))
        self.assertEqual(actors[3].state,2)

    def test_reject_bad_geometry_and_layout(self):
        t,p,s=buffers()
        VEHICLE.pack_into(t,0,math.nan,0,0,1,0,0,0,2,3,6,5,0,0,1,0,0)
        actors,rejected=decode(t,p,s);self.assertFalse(actors);self.assertEqual(rejected,1)
        with self.assertRaises(ValueError):decode(t[:-1],p,s)

    def test_quaternion_rotates_box_about_center(self):
        t,p,s=buffers();q=math.sqrt(.5)
        VEHICLE.pack_into(t,0,10,0,20,q,0,q,0,2,3,6,5,0,0,1,0,0)
        actor=decode(t,p,s)[0][0]
        self.assertAlmostEqual(actor.rotate(0,-1)[0],-1,places=5)
        corners=actor.corners()
        self.assertAlmostEqual(max(x for x,z in corners)-min(x for x,z in corners),6,places=5)

    def test_health_hides_stale_paused_wrong_producer_and_closed_frames(self):
        t,p,s=buffers()
        data={'ETS2LATraffic':t,'ETS2LAParkedVehicles':p,'ETS2LASemaphore':s,
              'ETS2LAPluginStatus':struct.pack('<i??',1610,False,False)}
        receiver=PerceptionReceiver.__new__(PerceptionReceiver)
        receiver.scene=Scene();receiver.next_retry=0.
        receiver.maps={'ETS2Pilot.Perception.v1':SimpleNamespace(
            producer_alive=lambda pid:True,kernel=SimpleNamespace(GetTickCount64=lambda:5000),close=lambda:None)}
        receiver.raw=lambda name:data[name]
        ego=SimpleNamespace(usable=True,producer_pid=77)
        def health(tick=5000,sequence=2,live=1):
            data['ETS2Pilot.Perception.v1']=HEALTH.pack(b'ETS2PER1',1,48,sequence,tick,12,77,live)
        health();self.assertEqual(receiver.poll(ego).status,'live')
        health(tick=3000);self.assertEqual(receiver.poll(ego).status,'stale');self.assertFalse(receiver.scene.actors)
        health();ego.usable=False;self.assertEqual(receiver.poll(ego).status,'unavailable')
        ego.usable=True;ego.producer_pid=88;self.assertEqual(receiver.poll(ego).status,'unavailable')
        ego.producer_pid=77;health(sequence=3);self.assertEqual(receiver.poll(ego).status,'busy')
        health(live=0);self.assertEqual(receiver.poll(ego).status,'disconnected')

if __name__=='__main__':unittest.main()
