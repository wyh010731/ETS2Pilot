"""Protocol regressions and SDK ABI smoke tests against the actual compiled DLL."""
import ctypes as c
import math
import os
from pathlib import Path
import unittest
from ets2pilot.telemetry.protocol import *
from ets2pilot.telemetry.receiver import EgoReceiver, MappingReader


def fixture(**changes):
    d=dict.fromkeys(FIELDS,0)
    d.update(magic=MAGIC,version=1,size=SIZE,sequence=2,session=7,pid=os.getpid(),flags=LIVE,
             frame=1,valid=POSE|SPEED,supported=POSE|SPEED,pose_frame=1,speed_frame=1,x=100.,z=200.,speed=10.)
    d.update(changes)
    return d

class FakeReader:
    def __init__(self): self.data=fixture(); self.alive=True
    def read(self): return self.data
    def producer_alive(self,pid): return self.alive
    def close(self): pass

class ProtocolTests(unittest.TestCase):
    def test_layout(self):
        data=fixture()
        self.assertEqual(decode_snapshot(LAYOUT.pack(*(data[k] for k in FIELDS))),data)
        for change in ({'version':2},{'sequence':3},{'valid':8},{'session':0}):
            d=fixture(**change)
            with self.assertRaises(ProtocolError): decode_snapshot(LAYOUT.pack(*(d[k] for k in FIELDS)))
    def test_cardinal_directions_and_units(self):
        for heading,expected in [(0,(0,-1)),(.25,(-1,0)),(.5,(0,1)),(.75,(1,0))]:
            state=normalize(fixture(heading=heading),0)
            for a,b in zip(state.forward,expected): self.assertAlmostEqual(a,b)
            self.assertEqual(state.speed_mps,10.)
    def test_invalid_and_null_fields(self):
        self.assertFalse(normalize(fixture(x=math.nan),0).usable)
        self.assertFalse(normalize(fixture(valid=0),0).pose_valid)
        self.assertFalse(normalize(fixture(frame=4),0).usable)
        self.assertIsNone(normalize(fixture(speed=math.inf),0).speed_mps)
    def test_pause_stale_shutdown(self):
        self.assertEqual(normalize(fixture(flags=LIVE|PAUSED),0).status,'paused')
        self.assertEqual(normalize(fixture(),0,age=2).status,'stale')
        self.assertEqual(normalize(fixture(flags=0),0).status,'disconnected')
    def test_receiver_heartbeat_and_restart(self):
        reader=FakeReader(); receiver=EgoReceiver(reader)
        self.assertTrue(receiver.poll(0).usable)
        self.assertEqual(receiver.poll(2).status,'stale')
        reader.data=fixture(sequence=4,frame=4,pose_frame=4,speed_frame=4)
        self.assertTrue(receiver.poll(2.1).usable)
        self.assertEqual(receiver.state.skipped_frames,2)
        reader.data=fixture(sequence=6,session=8)
        self.assertEqual(receiver.poll(2.2).skipped_frames,0)
        reader.alive=False
        self.assertEqual(receiver.poll(2.3).status,'disconnected')
    def test_vehicle_fields_use_valid_bits_and_disappear_on_pause(self):
        import struct
        raw=struct.pack('<iffffI',0,0.,.1,.4,0.,2)
        reserved=struct.unpack('<3Q',raw)
        data=fixture(valid=2047,supported=2047,reserved0=reserved[0],reserved1=reserved[1],reserved2=reserved[2])
        state=normalize(data,0)
        self.assertFalse(state.engine_enabled); self.assertTrue(state.parking_brake)
        self.assertFalse(state.electric_enabled); self.assertEqual(state.gear,0)
        self.assertAlmostEqual(state.effective_throttle,.4)
        self.assertIsNone(normalize(fixture(),0).engine_enabled)
        data['flags']=LIVE|PAUSED
        self.assertIsNone(normalize(data,0).parking_brake)

    def test_missing_mapping(self):
        reader=MappingReader('Local\\ETS2Pilot.Test.Missing.'+str(os.getpid()))
        try: self.assertIsNone(reader.read())
        finally: reader.close()

EVENT=c.CFUNCTYPE(None,c.c_uint32,c.c_void_p,c.c_void_p)
CHANNEL=c.CFUNCTYPE(None,c.c_char_p,c.c_uint32,c.c_void_p,c.c_void_p)
REGISTER_EVENT=c.CFUNCTYPE(c.c_int,c.c_uint32,EVENT,c.c_void_p)
REGISTER_CHANNEL=c.CFUNCTYPE(c.c_int,c.c_char_p,c.c_uint32,c.c_uint32,c.c_uint32,CHANNEL,c.c_void_p)
LOG=c.CFUNCTYPE(None,c.c_int,c.c_char_p)
class Params(c.Structure):
    _fields_=[('name',c.c_char_p),('game',c.c_char_p),('version',c.c_uint32),('pad',c.c_uint32),('log',LOG),
              ('event',REGISTER_EVENT),('unregister_event',c.c_void_p),('channel',REGISTER_CHANNEL),('unregister_channel',c.c_void_p)]
class Frame(c.Structure):
    _fields_=[('flags',c.c_uint32),('pad',c.c_uint32),('render',c.c_uint64),('simulation',c.c_uint64),('paused',c.c_uint64)]
class Placement(c.Structure):
    _fields_=[('x',c.c_double),('y',c.c_double),('z',c.c_double),('heading',c.c_float),('pitch',c.c_float),('roll',c.c_float),('pad',c.c_uint32)]
class ValueUnion(c.Union):
    _fields_=[('placement',Placement),('speed',c.c_float),('vector',c.c_float*3)]
class Value(c.Structure):
    _fields_=[('type',c.c_uint32),('pad',c.c_uint32),('value',ValueUnion)]

class NativeBridgeTests(unittest.TestCase):
    def test_sdk_callbacks_to_shared_memory(self):
        # Never interfere with an actual running producer.
        probe=MappingReader()
        try:
            existing=probe.read()
            if existing and existing['flags']&LIVE and probe.producer_alive(existing['pid']):
                self.skipTest('Live producer owns the mapping; close the game before native mock tests')
        finally: probe.close()
        dll=c.CDLL(str(Path('output/telemetry/ets2pilot_telemetry.dll').resolve()))
        dll.scs_telemetry_init.argtypes=(c.c_uint32,c.POINTER(Params)); dll.scs_telemetry_init.restype=c.c_int
        dll.scs_telemetry_shutdown.argtypes=(); dll.scs_telemetry_shutdown.restype=None
        events={}; channels={}
        @REGISTER_EVENT
        def event(kind,callback,context): events[kind]=callback; return 0
        @REGISTER_CHANNEL
        def channel(name,index,kind,flags,callback,context):
            self.assertEqual(index,0xffffffff); self.assertEqual(flags,3)
            channels[name]=(callback,kind); return 0
        @LOG
        def log(kind,message): pass
        params=Params(b'Euro Truck Simulator 2',b'eut2',0x10000,0,log,event,None,channel,None)
        self.assertEqual(c.sizeof(params),64); self.assertEqual(c.sizeof(Value),48)
        self.assertEqual(dll.scs_telemetry_init(0,c.byref(params)),-1)
        self.assertEqual(dll.scs_telemetry_init(0x10001,c.byref(params)),0)
        reader=MappingReader()
        def send(name,value): channels[name][0](name,0xffffffff,c.byref(value) if value is not None else None,None)
        try:
            self.assertEqual(normalize(reader.read(),0).status,'paused')
            events[4](4,None,None)
            frame=Frame(0,0,100,100,0); events[1](1,c.byref(frame),None)
            placement=Value(); placement.type=11; placement.value.placement=Placement(1234.,30.,-5678.,.25,.01,-.02,0)
            speed=Value(); speed.type=5; speed.value.speed=12.5
            velocity=Value(); velocity.type=7; velocity.value.vector[:]=(1.,2.,3.)
            send(b'truck.world.placement',placement); send(b'truck.speed',speed); send(b'truck.local.velocity.linear',velocity)
            events[2](2,None,None)
            state=normalize(reader.read(),0)
            self.assertTrue(state.usable); self.assertEqual((state.x,state.y,state.z),(1234.,30.,-5678.))
            self.assertEqual(state.speed_mps,12.5); self.assertEqual(state.local_velocity,(1.,2.,3.))
            self.assertAlmostEqual(state.forward[0],-1)
            events[3](3,None,None)
            self.assertEqual(normalize(reader.read(),0).status,'paused')
            send(b'truck.world.placement',None); events[2](2,None,None)
            self.assertFalse(normalize(reader.read(),0).pose_valid)
            frame.flags=1; events[1](1,c.byref(frame),None); events[2](2,None,None)
            self.assertEqual(reader.read()['time_epoch'],1); self.assertEqual(reader.read()['valid'],0)
            dll.scs_telemetry_shutdown()
            self.assertEqual(normalize(reader.read(),0).status,'disconnected')
            # A reader retaining the old mapping must accept a new plugin session.
            old_session=reader.read()['session']
            self.assertEqual(dll.scs_telemetry_init(0x10000,c.byref(params)),0)
            self.assertNotEqual(reader.read()['session'],old_session)
        finally:
            dll.scs_telemetry_shutdown(); reader.close()

if __name__=='__main__': unittest.main()
