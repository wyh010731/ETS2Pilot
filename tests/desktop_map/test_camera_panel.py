import time
import unittest
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from apps.desktop_map.camera_panel import VideoView,CameraPanel
from ets2pilot.perception.capture import VideoFrame

class CameraPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_stale_frame_hidden_and_stop_releases(self):
        class Backend:
            pid=0;started=0.;frame=None;error='';stops=0
            def start(self,pid):self.pid=pid;self.started=time.monotonic()
            def latest(self):return self.frame,self.error
            def stop(self):self.stops+=1;self.pid=0;self.frame=None
        backend=Backend();view=VideoView()
        metadata=SimpleNamespace(poll=lambda pid:None,close=lambda:None)
        panel=CameraPanel(lambda:SimpleNamespace(producer_pid=12),view,backend=backend,metadata=metadata)
        panel.start();panel.timer.stop()
        backend.frame=VideoFrame(bytes([0,0,255,255])*8,4,2,time.monotonic(),1,1)
        panel.tick();self.assertFalse(view.image.isNull());self.assertTrue(panel.save_button.isEnabled())
        backend.frame=VideoFrame(backend.frame.pixels,4,2,time.monotonic()-2,1,1)
        panel.tick();self.assertTrue(view.image.isNull());self.assertFalse(panel.save_button.isEnabled())
        panel.stop();self.assertGreaterEqual(backend.stops,2);self.assertFalse(panel.running)
        panel.close();view.close()

    def test_preview_letterboxes_without_distortion(self):
        view=VideoView();view.resize(200,200)
        frame=VideoFrame(bytes([0,0,255,255])*8,4,2,time.monotonic(),1,1)
        view.set_frame(frame)
        image=QImage(view.size(),QImage.Format.Format_RGB32);view.render(image)
        self.assertEqual(image.pixelColor(100,100).red(),255)
        self.assertLess(image.pixelColor(100,10).red(),20)
        self.assertEqual((view.image.width(),view.image.height()),(4,2));view.close()
