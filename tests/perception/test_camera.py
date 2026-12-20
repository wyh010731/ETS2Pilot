import unittest
from ets2pilot.perception.camera import decode,LAYOUT
from ets2pilot.perception.capture import WindowCapture
from types import SimpleNamespace

class CameraProtocolTests(unittest.TestCase):
    def test_grid_pose_and_projection_offsets(self):
        raw=LAYOUT.pack(62,2,3,4,-2,3,1,0,0,0,*range(16),11,12,13,1,0,0,0)
        camera=decode(raw,42)
        self.assertEqual(camera.position,(-1022,3,1540))
        self.assertEqual(camera.projection,tuple(range(16)))
        self.assertEqual(camera.truck_position,(11,12,13));self.assertEqual(camera.frame,42)

    def test_invalid_camera_is_not_exposed(self):
        with self.assertRaises(ValueError):decode(bytes(128))

    def test_exact_window_target_and_owned_frame_buffer(self):
        class Buffer:
            def __init__(self):self.data=bytes([1,2,3,255])*4
            def tobytes(self,order):return self.data
        class Control:
            stopped=False
            def stop(self):self.stopped=True
            def is_finished(self):return False
        class Capture:
            def __init__(self,**kwargs):self.kwargs=kwargs;self.callbacks={};self.control=Control()
            def event(self,fn):self.callbacks[fn.__name__]=fn;return fn
            def start_free_threaded(self):return self.control
        windows=SimpleNamespace(window_handle=lambda pid:987,api=SimpleNamespace(IsIconic=lambda hwnd:False))
        capture=WindowCapture(factory=Capture,windows=windows)
        capture.start(12);native=capture.capture
        self.assertEqual(native.kwargs['window_hwnd'],987);self.assertIsNone(native.kwargs['monitor_index'])
        buffer=Buffer();frame=SimpleNamespace(frame_buffer=buffer,width=2,height=2,timespan=100)
        native.callbacks['on_frame_arrived'](frame,native.control)
        result,error=capture.latest();self.assertFalse(error);self.assertEqual(result.sequence,1)
        buffer.data=bytes(16);self.assertNotEqual(result.pixels,buffer.data)
        capture.stop();self.assertTrue(native.control.stopped);self.assertIsNone(capture.latest()[0])
        native.callbacks['on_closed']();self.assertFalse(capture.latest()[1]) # old session cannot poison restart

if __name__=='__main__':unittest.main()
