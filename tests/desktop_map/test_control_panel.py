"""Manual control state transitions; all commands go to a fake writer."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import time
import unittest
from dataclasses import replace
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from apps.desktop_map.control_panel import ControlPanel
from ets2pilot.telemetry.protocol import EgoState

class Writer:
    def __init__(self): self.commands=[]; self.closed=False; self.session=123
    def send(self,command,ego): self.commands.append(command)
    def close(self): self.closed=True

class ControlPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.ego=EgoState(status='driving',message='test',session=1,frame=1,pose_valid=True,pose_fresh=True,received_monotonic=time.monotonic())
        self.created=[]
        def factory():
            writer=Writer(); self.created.append(writer); return writer
        self.panel=ControlPanel(lambda:self.ego,writer_factory=factory,probe=lambda:True)
        self.panel.show(); self.app.processEvents()
    def tearDown(self): self.panel.shutdown(); self.panel.close(); self.app.processEvents()
    def start(self): QTest.mouseClick(self.panel.start_button,Qt.MouseButton.LeftButton)
    def test_default_and_stop_reset(self):
        self.assertFalse(self.created)
        self.panel.steering.setValue(.1); self.panel.throttle.setValue(.2)
        self.start(); writer=self.created[0]
        self.assertAlmostEqual(writer.commands[0].throttle,.2)
        self.assertFalse(self.panel.steering.isEnabled())
        QTest.mouseClick(self.panel.stop_button,Qt.MouseButton.LeftButton)
        self.assertTrue(writer.closed); self.assertIsNone(self.panel.writer)
        self.assertEqual(self.panel.steering.value(),0); self.assertEqual(self.panel.throttle.value(),0)
        self.assertTrue(self.panel.steering.isEnabled())
    def test_pedals_are_mutually_exclusive(self):
        self.panel.throttle.setValue(.5); self.panel.brake.setValue(.3)
        self.assertEqual(self.panel.throttle.value(),0)
        self.panel.throttle.setValue(.2); self.assertEqual(self.panel.brake.value(),0)
    def test_pause_session_and_timeout_require_restart(self):
        for changes in ({'status':'paused'},{'session':2},{'received_monotonic':time.monotonic()-1}):
            original=self.ego
            self.panel.refresh(); self.start(); writer=self.created[-1]
            self.ego=replace(original,**changes); self.panel.tick()
            self.assertTrue(writer.closed); self.assertIsNone(self.panel.writer)
            self.ego=replace(original,received_monotonic=time.monotonic()); self.panel.refresh(); self.panel.tick()
            self.assertIsNone(self.panel.writer)
        self.start(); writer=self.created[-1]
        self.panel.deadline=time.monotonic()-1; self.panel.tick()
        self.assertTrue(writer.closed)
    def test_unavailable_or_failed_connection(self):
        self.panel.probe=lambda:False; self.panel.refresh()
        self.assertFalse(self.panel.start_button.isEnabled()); self.assertFalse(self.created)
        def failed(): raise RuntimeError('writer already owned')
        self.panel.probe=lambda:True; self.panel.writer_factory=failed; self.panel.refresh(); self.start()
        self.assertIsNone(self.panel.writer); self.assertIn('writer already owned',self.panel.status.text())
    def test_game_feedback_distinguishes_accepted_and_inactive(self):
        self.panel.feedback_reader.close()
        class Feedback:
            value=dict(age_ms=0,axes=(0.,1.,0.),message='DLL 已接受并提交三轴输入',frames=50,command_sequence=20)
            def read(self): return self.value
            def close(self): pass
        feedback=Feedback(); self.panel.feedback_reader=feedback
        self.panel.show_feedback()
        self.assertIn('DLL 已接受',self.panel.feedback_label.text())
        self.assertIn('油门 1.00',self.panel.feedback_label.text())
        feedback.value=dict(feedback.value,age_ms=2000)
        self.panel.show_feedback()
        self.assertIn('输入回调未更新',self.panel.feedback_label.text())

    def test_vehicle_state_and_engine_start_confirmation(self):
        self.ego=replace(self.ego,engine_enabled=False,electric_enabled=False,parking_brake=True,gear=0,engine_rpm=0.)
        self.panel.refresh()
        self.assertIn('发动机：关闭',self.panel.vehicle_label.text())
        self.assertEqual(self.panel.action_buttons['parking'].text(),'释放驻车制动')
        self.panel.throttle.setValue(1)
        QTest.mouseClick(self.panel.action_buttons['engine'],Qt.MouseButton.LeftButton)
        writer=self.created[-1]
        self.assertEqual(writer.commands[-1].buttons,3)
        self.assertEqual(writer.commands[-1].throttle,0)
        self.ego=replace(self.ego,engine_enabled=True,engine_rpm=700.)
        self.panel.tick()
        self.assertTrue(writer.closed)
        self.assertIn('确认发动机运行',self.panel.status.text())
        self.assertFalse(self.panel.action_buttons['engine'].isEnabled())
    def test_unknown_vehicle_state_does_not_offer_toggle(self):
        self.panel.refresh()
        self.assertIn('未获取',self.panel.vehicle_label.text())
        self.assertFalse(self.panel.action_buttons['parking'].isEnabled())
        self.ego=replace(self.ego,engine_enabled=True,parking_brake=True,gear=0)
        self.panel.refresh()
        QTest.mouseClick(self.panel.action_buttons['parking'],Qt.MouseButton.LeftButton)
        self.assertEqual(self.created[-1].commands[-1].buttons,4)

    def test_duration_waits_for_real_input_polling_and_game_focus(self):
        self.ego=replace(self.ego,producer_pid=12345)
        class Game:
            pid=0
            def activate(self,pid): return False
            def foreground_pid(self): return self.pid
        class Feedback:
            value=dict(age_ms=2000,active=True,frames=100,writer_session=123,axes=(0,0,0),message='old',command_sequence=0)
            def read(self): return self.value
            def close(self): pass
        self.panel.feedback_reader.close()
        self.panel.feedback_reader=Feedback()
        self.panel.game_window=Game()
        self.panel.require_input_ready=True
        self.panel.refresh(); self.start()
        writer=self.created[-1]
        self.assertEqual(writer.commands,[])
        self.assertTrue(self.panel.waiting_input); self.assertEqual(self.panel.deadline,0.)
        self.panel.feedback_reader.value=dict(self.panel.feedback_reader.value,age_ms=0,frames=101)
        self.panel.tick(); self.assertEqual(writer.commands,[]) # no game focus
        self.panel.game_window.pid=12345
        self.panel.tick()
        self.assertFalse(self.panel.waiting_input)
        self.assertEqual(len(writer.commands),1)
        self.assertGreater(self.panel.deadline,time.monotonic()+.8)
        self.panel.game_window.pid=0; self.panel.tick()
        self.assertTrue(writer.closed)
        self.assertIn('失去前台焦点',self.panel.status.text())

    def test_no_game_input_times_out_without_nonzero_command(self):
        self.panel.require_input_ready=True
        self.panel.game_window=type('Game',(),{'activate':lambda *args:False,'foreground_pid':lambda self:0})()
        self.start(); writer=self.created[-1]
        self.panel.wait_deadline=time.monotonic()-1; self.panel.tick()
        self.assertEqual(writer.commands,[]); self.assertTrue(writer.closed)
        self.assertIn('输入回调未恢复',self.panel.status.text())

    def test_background_mode_arms_without_switching_windows(self):
        self.ego=replace(self.ego,producer_pid=12345)
        class Game:
            def activate(self,pid): raise AssertionError('Background mode must never activate the game')
            def foreground_pid(self): return 999
            def notify_active(self,pid,active): return True
        class Feedback:
            value=dict(age_ms=0,active=True,frames=100,writer_session=123,axes=(0,0,0),message='armed',command_sequence=2,features=3)
            def read(self): return self.value
            def close(self): pass
        self.panel.feedback_reader.close(); self.panel.feedback_reader=Feedback()
        self.panel.game_window=Game(); self.panel.require_input_ready=True
        self.panel.background_toggle.setChecked(True)
        self.panel.throttle.setValue(.2)
        self.panel.refresh(); self.start(); writer=self.created[-1]
        self.assertTrue(writer.background)
        self.assertTrue(self.panel.waiting_input)
        self.assertTrue(all(command.throttle==0 for command in writer.commands))
        self.panel.feedback_reader.value=dict(self.panel.feedback_reader.value,frames=101)
        self.panel.tick()
        self.assertFalse(self.panel.waiting_input)
        self.assertAlmostEqual(writer.commands[-1].throttle,.2)
        self.panel.tick(); self.assertFalse(writer.closed) # other application remains foreground

    def test_background_mode_rejects_failed_input_notification(self):
        self.ego=replace(self.ego,producer_pid=12345)
        self.panel.game_window=type('Game',(),{'notify_active':lambda *args:False,'foreground_pid':lambda self:999})()
        self.panel.background_toggle.setChecked(True)
        self.start()
        self.assertTrue(self.created[-1].closed)
        self.assertIn('无法通知游戏',self.panel.status.text())

    def test_shutdown_releases_writer(self):
        self.start(); writer=self.created[0]; self.panel.shutdown()
        self.assertTrue(writer.closed)
        self.assertFalse(self.panel.timer.isActive()); self.assertFalse(self.panel.poll_timer.isActive())

if __name__=='__main__': unittest.main()
