"""Window-targeted WGC capture, latest frame only; no foreground activation or game input."""
from dataclasses import dataclass
import threading
import time
from ets2pilot.telemetry.game_window import GameWindow

@dataclass(frozen=True)
class VideoFrame:
    pixels: bytes
    width: int
    height: int
    received: float
    source_time: int
    sequence: int

class WindowCapture:
    def __init__(self,factory=None,windows=None):
        self.factory=factory;self.windows=windows or GameWindow()
        self.lock=threading.Lock();self.control=None;self.capture=None
        self.frame=None;self.error='';self.pid=0;self.generation=0;self.sequence=0
        self.started=0.;self.last_received=0.

    def start(self,pid):
        self.stop()
        hwnd=self.windows.window_handle(pid)
        if not hwnd:raise RuntimeError('未找到 Ego 对应的 ETS2 游戏窗口，请启动游戏')
        if self.windows.api.IsIconic(hwnd):raise RuntimeError('游戏窗口已最小化，请先恢复窗口')
        if self.factory is None:
            from windows_capture import WindowsCapture
            factory=WindowsCapture
        else:factory=self.factory
        token=self.generation;self.pid=pid;self.sequence=0;self.error='';self.started=time.monotonic()
        capture=factory(cursor_capture=False,draw_border=False,monitor_index=None,
                        window_hwnd=int(hwnd),minimum_update_interval=66)
        @capture.event
        def on_frame_arrived(frame,capture_control):
            try:
                now=time.monotonic()
                # Bound copies even when the platform ignores its requested update interval.
                if now-self.last_received<1/16:return
                pixels=frame.frame_buffer.tobytes(order='C')
                if len(pixels)!=frame.width*frame.height*4:raise ValueError('捕获帧不是 BGRA 格式')
                with self.lock:
                    if token!=self.generation:return
                    self.sequence+=1;self.last_received=now
                    self.frame=VideoFrame(pixels,frame.width,frame.height,now,frame.timespan,self.sequence)
            except Exception as error:
                with self.lock:
                    if token==self.generation:self.error=str(error)
                capture_control.stop()
        @capture.event
        def on_closed():
            with self.lock:
                if token==self.generation:self.error='游戏捕获窗口已关闭';self.frame=None
        self.capture=capture
        try:self.control=capture.start_free_threaded()
        except Exception:
            self.stop();raise

    def latest(self):
        control=self.control
        if control is not None and control.is_finished():
            message='游戏捕获线程已结束，请重新开始预览'
            try:control.wait()
            except Exception as error:message=str(error)
            with self.lock:self.error=self.error or message
        with self.lock:return self.frame,self.error

    def stop(self):
        self.generation+=1
        control,self.control=self.control,None
        try:
            if control is not None:control.stop()
        finally:
            self.capture=None;self.pid=0;self.last_received=0.
            with self.lock:self.frame=None
