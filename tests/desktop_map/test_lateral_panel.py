import time,unittest
from dataclasses import replace
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QWidget
from apps.desktop_map.control_panel import ControlPanel
from apps.desktop_map.lateral_panel import LateralPanel
from ets2pilot.telemetry.protocol import EgoState
from ets2pilot.control.tracking import Tracking

class Writer:
    session=42
    def __init__(self):self.commands=[];self.closed=False
    def send(self,command,ego):self.commands.append(command)
    def close(self):self.closed=True

class LateralPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_navigation_follow_requires_connected_route_and_releases_on_change(self):
        ego=EgoState(status='driving',session=3,time_epoch=1,pose_valid=True,pose_fresh=True,received_monotonic=time.monotonic(),speed_mps=-.001,engine_enabled=True,parking_brake=False,gear=0)
        control=ControlPanel(lambda:ego,writer_factory=Writer,probe=lambda:True)
        canvas=QWidget();panel=LateralPanel('unused',lambda:ego,control,canvas)
        panel.timer.stop();control.poll_timer.stop()
        state=Tracking(True,'ready','lane',(),(0,0,-10),.1,0,.1,time.monotonic(),(3,1),signed_error=.1)
        plan={'destination_reachable':set()}
        panel.get_route_plan=lambda:plan
        panel.observe.blockSignals(True);panel.observe.setChecked(True);panel.observe.blockSignals(False)
        panel.service=SimpleNamespace(state=state,matcher=SimpleNamespace(route_plan=plan))
        panel.state=state;panel.start_navigation();self.assertIsNone(control.writer)
        plan['destination_reachable']={'lane'}
        panel.start_navigation();control.timer.stop()
        self.assertIsNotNone(control.writer);self.assertTrue(panel.navigation_follow);self.assertTrue(panel.longitudinal.isChecked())
        control.feedback_snapshot={'age_ms':0,'writer_session':42}
        panel.follow.simple_automatic=True
        panel.tick()
        self.assertEqual(control.command.buttons,0)
        self.assertEqual(control.command.throttle,.35)
        panel.follow.simple_automatic=False
        panel.tick()
        self.assertEqual(control.command.buttons,8)
        self.assertEqual(control.command.throttle,0.)
        ego=replace(ego,gear=1)
        panel.last_time-=.033;panel.tick()
        self.assertEqual(control.command.buttons,0)
        self.assertGreaterEqual(control.command.throttle,.35)
        panel.get_route_plan=lambda:None;panel.tick()
        self.assertIsNone(control.writer);self.assertFalse(panel.navigation_follow)
        panel.service=None;panel.shutdown();control.shutdown();panel.close();canvas.close();control.close()
    def test_opt_in_speed_pid_and_release_all_axes(self):
        ego=EgoState(status='driving',session=3,time_epoch=1,pose_valid=True,pose_fresh=True,received_monotonic=time.monotonic(),speed_mps=0,engine_enabled=True,parking_brake=False,gear=1)
        control=ControlPanel(lambda:ego,writer_factory=Writer,probe=lambda:True)
        canvas=QWidget();panel=LateralPanel('unused.sqlite',lambda:ego,control,canvas)
        panel.timer.stop();control.poll_timer.stop()
        self.assertFalse(panel.longitudinal.isChecked())
        panel.longitudinal.setChecked(True)
        state=Tracking(True,'ready','lane',(),(0,0,-10),.1,0,.1,time.monotonic(),(3,1),signed_error=.1)
        panel.state=state;panel.start();control.timer.stop()
        panel.service=SimpleNamespace(state=state)
        control.feedback_snapshot={'age_ms':0,'writer_session':42}
        panel.last_time-=.033;panel.tick()
        self.assertGreaterEqual(control.command.throttle,.25);self.assertEqual(control.command.brake,0)
        self.assertFalse(panel.longitudinal.isEnabled())
        panel.service.state=Tracking(message='lost',stamp=time.monotonic());panel.tick()
        self.assertIsNone(control.writer)
        self.assertEqual((control.command.steering,control.command.throttle,control.command.brake),(0,0,0))
        panel.service=None;panel.shutdown();control.shutdown();panel.close();canvas.close();control.close()
    def test_only_steering_and_latched_stop_on_bad_match(self):
        ego=EgoState(status='driving',session=3,time_epoch=1,pose_valid=True,pose_fresh=True,received_monotonic=time.monotonic(),speed_mps=3)
        control=ControlPanel(lambda:ego,writer_factory=Writer,probe=lambda:True)
        canvas=QWidget();panel=LateralPanel('unused.sqlite',lambda:ego,control,canvas)
        panel.timer.stop();control.poll_timer.stop()
        state=Tracking(True,'ready','lane',(),(0,0,-10),.1,0,.1,time.monotonic(),(3,1),signed_error=.1)
        panel.reverse.setChecked(False) # Even stale/programmatic UI state must not invert the controller.
        panel.state=state;panel.start();control.timer.stop()
        self.assertTrue(panel.reverse.isChecked());self.assertFalse(panel.reverse.isEnabled())
        owner=control.writer;self.assertIsNotNone(owner)
        panel.service=SimpleNamespace(state=state)
        control.feedback_snapshot={'age_ms':0,'writer_session':42}
        panel.last_time-=.033;panel.tick()
        self.assertLess(control.command.steering,0)
        self.assertEqual((control.command.throttle,control.command.brake,control.command.buttons),(0,0,0))
        panel.service.state=Tracking(message='ambiguous',stamp=time.monotonic());panel.tick()
        self.assertTrue(owner.closed);self.assertIsNone(control.writer)
        self.assertFalse(panel.reverse.isEnabled())
        panel.service.state=state;panel.tick();self.assertIsNone(control.writer) # Never auto re-engage.
        panel.service=None;panel.shutdown();control.shutdown();panel.close();canvas.close();control.close()

