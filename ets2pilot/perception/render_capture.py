"""Receive the second viewport directly from the native Present bridge, not screen capture."""
import ctypes,struct,time,json,hashlib
from ctypes import wintypes
from pathlib import Path
from ets2pilot.telemetry.receiver import MappingReader
from ets2pilot.perception.capture import VideoFrame

HEADER=struct.Struct('<8sIIQQ6IQ')
CAPACITY=1920*2160*4

class RenderCapture:
    metadata_supported=False
    def __init__(self):
        self.reader=MappingReader('Local\\ETS2Pilot.Render.v1',size=64+CAPACITY,access=6)
        self.pid=0;self.started=0.;self.sequence=0
        self.owner=None

    def start(self,pid):
        self.stop()
        root=Path(__file__).resolve().parents[2]
        state_file=root/'output/camera/multiview-experiment/state.json'
        state=json.loads(state_file.read_text(encoding='utf-8-sig'))
        if not state['active']:raise RuntimeError('需先安装本项目双视口实验配置并重启游戏')
        config=Path(state['gameHome'])/'multimon_config.sii'
        if hashlib.sha256(config.read_bytes()).hexdigest().upper()!=state['candidateHash'].upper():
            raise RuntimeError('双视口配置已变化，拒绝按左右分区处理')
        k=self.reader.kernel
        k.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR)
        k.CreateMutexW.restype=wintypes.HANDLE
        k.ReleaseMutex.argtypes=(wintypes.HANDLE,)
        owner=k.CreateMutexW(None,False,'Local\\ETS2Pilot.Render.Consumer')
        if not owner:raise ctypes.WinError(ctypes.get_last_error())
        if k.WaitForSingleObject(owner,0) not in (0,0x80):
            k.CloseHandle(owner);raise RuntimeError('另一程序正在接收独立前视输出')
        self.owner=owner
        if not self.reader.open():raise RuntimeError('显示前分离插件未加载，请安装并重启游戏')
        h=HEADER.unpack(ctypes.string_at(self.reader.address,64))
        if h[:3]!=(b'ETS2REN1',1,64) or h[5]!=pid or not self.reader.producer_alive(pid):
            self.reader.close();raise RuntimeError('渲染插件协议或游戏进程不匹配')
        if h[10]==5:self.reader.close();raise RuntimeError('原生图形钩子初始化失败')
        self.reader.kernel.GetTickCount64.restype=ctypes.c_uint64
        self.minimum_tick=self.reader.kernel.GetTickCount64()
        self.base_sequence=h[3]//2
        self.pid=pid;self.started=time.monotonic();self.sequence=0

    def latest(self):
        if not self.pid or not self.reader.address:return None,''
        if not self.reader.producer_alive(self.pid):return None,'游戏进程已结束'
        k=self.reader.kernel;k.GetTickCount64.restype=ctypes.c_uint64
        # Sole aligned 64-bit lease store on supported Windows x64; no payload publication.
        ctypes.c_uint64.from_address(self.reader.address+56).value=k.GetTickCount64()+500
        for _ in range(3):
            before=ctypes.string_at(self.reader.address,64);h=HEADER.unpack(before)
            if h[10] in (3,4,5):return None,{3:'不支持的图像格式、MSAA 或尺寸',4:'GPU 资源或渲染状态初始化失败',5:'图形钩子初始化失败'}[h[10]]
            if h[3]&1 or not h[6] or h[4]<self.minimum_tick:continue
            w,height,stride,fmt=h[6:10]
            if w>1920 or height>2160 or stride!=w*4 or fmt not in (28,87):return None,'无效渲染帧布局'
            pixels=ctypes.string_at(self.reader.address+64,stride*height)
            after=HEADER.unpack(ctypes.string_at(self.reader.address,64))
            if h[3]!=after[3] or after[3]&1:continue
            age=max(0,k.GetTickCount64()-h[4])/1000
            if age>1:return None,''
            if fmt==28:
                # Qt RGB32 on Windows is BGRA. Preserve alpha and swap R/B.
                import numpy as np
                a=np.frombuffer(pixels,dtype=np.uint8).reshape(height,w,4)
                pixels=a[:,:,[2,1,0,3]].tobytes()
            self.sequence=h[3]//2-self.base_sequence
            return VideoFrame(pixels,w,height,time.monotonic()-age,h[4]*10000,self.sequence),''
        return None,''

    def stop(self):
        if self.reader.address:
            ctypes.c_uint64.from_address(self.reader.address+56).value=0
        self.reader.close();self.pid=0
        if self.owner:
            self.reader.kernel.ReleaseMutex(self.owner);self.reader.kernel.CloseHandle(self.owner);self.owner=None
