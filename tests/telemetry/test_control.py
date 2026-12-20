"""Control validation and actual Input SDK callback integration (no game driving)."""
import ctypes as c
from dataclasses import replace
import math
import os
from pathlib import Path
import time
import unittest
from ets2pilot.telemetry.control import ControlCommand,ControlWriter,ControlFeedbackReader,NAME,SIZE
from ets2pilot.telemetry.protocol import LIVE,normalize
from ets2pilot.telemetry.receiver import MappingReader
from .test_telemetry import Params,Frame,Value,Placement,REGISTER_EVENT,REGISTER_CHANNEL,LOG

class ControlTests(unittest.TestCase):
    def test_axis_validation(self):
        self.assertEqual(ControlCommand(-1,0,1).validate().brake,1)
        for command in (ControlCommand(math.nan),ControlCommand(2),ControlCommand(throttle=-.1),
                        ControlCommand(brake=1.1),ControlCommand(throttle=.1,brake=.1)):
            with self.assertRaises(ValueError): command.validate()

ACTIVE=c.CFUNCTYPE(None,c.c_uint8,c.c_void_p)
NEXT=c.CFUNCTYPE(c.c_int,c.c_void_p,c.c_uint32,c.c_void_p)
class Input(c.Structure):
    _fields_=[('name',c.c_char_p),('display',c.c_char_p),('type',c.c_uint32),('pad',c.c_uint32)]
class Device(c.Structure):
    _fields_=[('name',c.c_char_p),('display',c.c_char_p),('type',c.c_uint32),('count',c.c_uint32),
              ('inputs',c.POINTER(Input)),('context',c.c_void_p),('active',ACTIVE),('next',NEXT)]
REGISTER_DEVICE=c.CFUNCTYPE(c.c_int,c.POINTER(Device))
class InputParams(c.Structure):
    _fields_=[('name',c.c_char_p),('game',c.c_char_p),('version',c.c_uint32),('pad',c.c_uint32),('log',LOG),('register',REGISTER_DEVICE)]
class InputEvent(c.Structure):
    _fields_=[('index',c.c_uint32),('values',c.c_float*6)]

class NativeControlTests(unittest.TestCase):
    def test_python_to_input_callback_and_release(self):
        probe=MappingReader()
        control_probe=MappingReader(NAME,size=SIZE)
        try:
            existing=probe.read()
            if existing and existing['flags']&LIVE and probe.producer_alive(existing['pid']):
                self.skipTest('Live game telemetry owns the mapping')
            if control_probe.open(): self.skipTest('Control mapping is already in use')
        finally: probe.close(); control_probe.close()
        path=Path(os.environ.get('ETS2PILOT_TEST_DLL_DIRECTORY','output/telemetry'))
        telemetry=c.CDLL(str((path/'ets2pilot_telemetry.dll').resolve()))
        control=c.CDLL(str((path/'ets2pilot_control.dll').resolve()))
        telemetry.scs_telemetry_init.argtypes=(c.c_uint32,c.POINTER(Params))
        telemetry.scs_telemetry_init.restype=c.c_int
        control.scs_input_init.argtypes=(c.c_uint32,c.POINTER(InputParams)); control.scs_input_init.restype=c.c_int
        events={}; channels={}; contexts={}; registration={}
        @REGISTER_EVENT
        def register_event(kind,callback,context): events[kind]=callback; return 0
        @REGISTER_CHANNEL
        def register_channel(name,index,kind,flags,callback,context): channels[name]=callback; contexts[name]=context; return 0
        @LOG
        def log(kind,message): pass
        @REGISTER_DEVICE
        def register_device(pointer):
            device=pointer.contents
            registration.update(next=NEXT(c.cast(device.next,c.c_void_p).value),active=ACTIVE(c.cast(device.active,c.c_void_p).value),context=device.context,type=device.type,
                names=[device.inputs[i].name for i in range(device.count)])
            return 0
        params=Params(b'ETS2',b'eut2',0x10000,0,log,register_event,None,register_channel,None)
        ip=InputParams(b'ETS2',b'eut2',0x10000,0,log,register_device)
        self.assertEqual(c.sizeof(Device),56); self.assertEqual(c.sizeof(InputParams),40); self.assertEqual(c.sizeof(InputEvent),28)
        self.assertEqual(telemetry.scs_telemetry_init(0x10001,c.byref(params)),0)
        reader=MappingReader(); writer=None; feedback=ControlFeedbackReader()
        try:
            self.assertEqual(control.scs_input_init(0,c.byref(ip)),-1)
            self.assertEqual(control.scs_input_init(0x10000,c.byref(ip)),0)
            self.assertEqual(registration['type'],2)
            self.assertEqual(registration['names'],[b'steering',b'aforward',b'abackward',b'ignitionon',b'ignitionstrt',b'parkingbrake',b'geardrive',b'gear0'])
            def values():
                result=[]
                registration['actions']=[]
                for i in range(8):
                    item=InputEvent()
                    self.assertEqual(registration['next'](c.byref(item),1 if i==0 else 0,None),0)
                    self.assertEqual(item.index,i)
                    if i<3: result.append(item.values[0])
                    else: registration['actions'].append(bool(c.c_uint8.from_buffer(item,4).value))
                self.assertLess(registration['next'](c.byref(InputEvent()),0,None),0)
                return result
            # Real SDK may signal first activation via callback flags, not active callback.
            registration['next'](c.byref(InputEvent()),3,None)
            self.assertTrue(feedback.read()['active'])
            writer=ControlWriter()
            with self.assertRaises(RuntimeError): ControlWriter()
            events[4](4,None,None)
            def frame(flags=0):
                events[1](1,c.byref(Frame(flags,0,100,100,0)),None)
                value=Value(); value.type=11; value.value.placement=Placement(100.,30.,200.,.25,0.,0.,0)
                channels[b'truck.world.placement'](b'truck.world.placement',0xffffffff,c.byref(value),None)
                for name,kind,raw in [(b'truck.engine.gear',2,1),(b'truck.engine.enabled',1,1),(b'truck.brake.parking',1,0),
                        (b'truck.electric.enabled',1,1),(b'truck.engine.rpm',5,700.),(b'truck.effective.throttle',5,.4)]:
                    reading=Value(); reading.type=kind
                    if kind==1: c.c_uint8.from_buffer(reading,8).value=raw
                    elif kind==2: c.c_int32.from_buffer(reading,8).value=raw
                    else: reading.value.speed=raw
                    channels[name](name,0xffffffff,c.byref(reading),contexts[name])
                events[2](2,None,None)
                return normalize(reader.read(),time.monotonic())
            ego=frame(); self.assertEqual(values(),[0.,0.,0.])
            ego=frame()
            self.assertTrue(ego.engine_enabled); self.assertFalse(ego.parking_brake)
            self.assertEqual(ego.gear,1); self.assertEqual(ego.engine_rpm,700.)
            self.assertAlmostEqual(ego.effective_throttle,.4)
            writer.send(ControlCommand(.25,.4,0),ego)
            actual=values(); self.assertAlmostEqual(actual[0],.25); self.assertAlmostEqual(actual[1],.4)
            self.assertEqual(feedback.read()['reason'],0)
            self.assertEqual(feedback.read()['writer_session'],writer.session)
            self.assertAlmostEqual(feedback.read()['axes'][1],.4)
            writer.send(ControlCommand(buttons=3),ego); self.assertEqual(values(),[0.,0.,0.])
            self.assertEqual(registration['actions'],[True,True,False,False,False])
            self.assertEqual(feedback.read()['buttons'],3)
            writer.release(); values(); self.assertFalse(any(registration['actions']))
            writer.send(ControlCommand(.25,.4,0),ego)
            # One immutable command sample per frame, even if Python writes mid-frame.
            item=InputEvent(); registration['next'](c.byref(item),1,None)
            writer.send(ControlCommand(-.5,0,.2),ego)
            registration['next'](c.byref(item),0,None); self.assertAlmostEqual(item.values[0],.4)
            actual=values(); self.assertAlmostEqual(actual[0],-.5); self.assertAlmostEqual(actual[2],.2)
            ego=frame(); writer.send(ControlCommand(.1),ego,ttl_ms=20)
            self.assertAlmostEqual(values()[0],.1)
            time.sleep(.08)
            self.assertEqual(values(),[0.,0.,0.])
            writer._publish(ControlCommand(.1),True,ego.session,ego.time_epoch,ttl_ms=-1)
            self.assertEqual(values(),[0.,0.,0.])
            writer._publish(ControlCommand(math.nan),True,ego.session,ego.time_epoch)
            self.assertEqual(values(),[0.,0.,0.])
            writer._publish(ControlCommand(.1),True,ego.session+1,ego.time_epoch)
            self.assertEqual(values(),[0.,0.,0.])
            ego=frame(); writer.send(ControlCommand(.3),ego); self.assertAlmostEqual(values()[0],.3)
            events[3](3,None,None); self.assertEqual(values(),[0.,0.,0.])
            events[4](4,None,None); ego=frame()
            self.assertEqual(values(),[0.,0.,0.]) # pre-pause command cannot resume
            writer.send(ControlCommand(.2),ego); self.assertAlmostEqual(values()[0],.2)
            registration['active'](0,None); self.assertEqual(values(),[0.,0.,0.])
            registration['active'](1,None); self.assertEqual(values(),[0.,0.,0.])
            ego=frame(); writer.send(ControlCommand(.1),ego); self.assertAlmostEqual(values()[0],.1)
            ego=frame(flags=1); self.assertEqual(values(),[0.,0.,0.])
            ego=frame(); writer.send(ControlCommand(.1),ego); self.assertAlmostEqual(values()[0],.1)
            with self.assertRaises(RuntimeError): writer.send(ControlCommand(.1),replace(ego,received_monotonic=time.monotonic()-1))
            self.assertEqual(values(),[0.,0.,0.])
            writer.send(ControlCommand(.1),ego); self.assertAlmostEqual(values()[0],.1)
            writer.close(); writer=None; self.assertEqual(values(),[0.,0.,0.])
            writer=ControlWriter(); writer.send(ControlCommand(.1),ego); self.assertAlmostEqual(values()[0],.1)
            telemetry.scs_telemetry_shutdown(); self.assertEqual(values(),[0.,0.,0.])
        finally:
            if writer: writer.close()
            control.scs_input_shutdown(); telemetry.scs_telemetry_shutdown(); reader.close(); feedback.close()

if __name__=='__main__': unittest.main()

