"""Python -> named memory -> SCS Input SDK. No automatic command loop."""
from __future__ import annotations
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
import os
import secrets
import struct
import threading
import time
from .receiver import MappingReader

NAME='Local\\ETS2Pilot.Control.v1'
PACKET_LOCK='Local\\ETS2Pilot.Control.Packet.v1'
LAYOUT=struct.Struct('<8sII5QII3fI2Q')
SIZE=96
assert LAYOUT.size==SIZE
_local_writers=set()
_local_lock=threading.Lock()

@dataclass(frozen=True)
class ControlCommand:
    steering: float=0.
    throttle: float=0.
    brake: float=0.
    buttons: int=0

    def validate(self):
        if type(self.buttons) is not int or self.buttons<0 or self.buttons&~31:
            raise ValueError("Unknown vehicle action bits")
        if not all(math.isfinite(v) for v in (self.steering,self.throttle,self.brake)):
            raise ValueError('Control values must be finite')
        if not -1<=self.steering<=1 or not 0<=self.throttle<=1 or not 0<=self.brake<=1:
            raise ValueError('steering must be [-1,1]; throttle/brake must be [0,1]')
        if self.throttle>0 and self.brake>0:
            raise ValueError('Throttle and brake cannot both be positive')
        return self

class ControlWriter:
    """Single writer on its creating thread. Refresh commands explicitly before TTL."""
    def __init__(self):
        self.thread_id=threading.get_ident()
        self.memory=MappingReader(NAME,size=SIZE,access=6)
        self.kernel=self.memory.kernel
        k=self.kernel
        k.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR)
        k.CreateMutexW.restype=wintypes.HANDLE
        k.OpenMutexW.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR)
        k.OpenMutexW.restype=wintypes.HANDLE
        k.ReleaseMutex.argtypes=(wintypes.HANDLE,)
        k.GetTickCount64.argtypes=(); k.GetTickCount64.restype=ctypes.c_uint64
        self.lease=None; self.packet_lock=None; self.closed=True
        self.background=False
        self.sequence=0; self.session=secrets.randbits(64) or 1
        with _local_lock:
            if NAME in _local_writers:
                raise RuntimeError('A controller already owns the command writer')
            _local_writers.add(NAME)
        try:
            self.lease=k.CreateMutexW(None,False,NAME+'.Writer')
            if not self.lease: raise ctypes.WinError(ctypes.get_last_error())
            result=k.WaitForSingleObject(self.lease,0)
            if result not in (0,0x80):
                k.CloseHandle(self.lease); self.lease=None
                raise RuntimeError('Another process owns the command writer')
            if not self.memory.open():
                raise RuntimeError('Control plugin is not loaded; restart ETS2 after installing it')
            self.packet_lock=k.OpenMutexW(0x00100001,False,PACKET_LOCK)
            if not self.packet_lock: raise ctypes.WinError(ctypes.get_last_error())
            self.closed=False
            self.release()
        except Exception:
            self._dispose()
            raise

    def _check_thread(self):
        if threading.get_ident()!=self.thread_id:
            raise RuntimeError('ControlWriter must be used and closed on its creating thread')
        if self.closed: raise RuntimeError('ControlWriter is closed')

    def _publish(self,command,enabled,ego_session=0,epoch=0,ttl_ms=150):
        self._check_thread()
        result=self.kernel.WaitForSingleObject(self.packet_lock,0)
        if result not in (0,0x80):
            raise BlockingIOError('Command packet is busy; retry on the next control iteration')
        try:
            self.sequence+=2
            packet=LAYOUT.pack(b'ETS2CTL1',1,SIZE,self.sequence,self.session,ego_session,epoch,
                self.kernel.GetTickCount64()+ttl_ms,os.getpid(),int(enabled),
                command.steering,command.throttle,command.brake,0,command.buttons,0)
            ctypes.memmove(self.memory.address,packet,SIZE)
        finally:
            self.kernel.ReleaseMutex(self.packet_lock)

    def send(self,command:ControlCommand,ego,ttl_ms=150):
        self._check_thread()
        command.validate()
        if isinstance(ttl_ms,bool) or not isinstance(ttl_ms,int) or not 20<=ttl_ms<=250:
            raise ValueError('Command TTL must be an integer in [20,250] ms')
        if not ego.usable or time.monotonic()-ego.received_monotonic>.25:
            self.release()
            raise RuntimeError('Fresh driving Ego is required; automatic input released')
        self._publish(command,True,ego.session,ego.time_epoch,ttl_ms)

    def release(self):
        self._publish(ControlCommand(),False)

    def _dispose(self):
        self.memory.close()
        if self.packet_lock: self.kernel.CloseHandle(self.packet_lock)
        if self.lease:
            self.kernel.ReleaseMutex(self.lease)
            self.kernel.CloseHandle(self.lease)
        self.packet_lock=self.lease=None; self.closed=True
        with _local_lock: _local_writers.discard(NAME)

    def close(self):
        if self.closed: return
        self._check_thread()
        try:
            self.release()
        finally:
            self._dispose()

    def __enter__(self): return self
    def __exit__(self,*args): self.close()

FEEDBACK_NAME='Local\\ETS2Pilot.Control.Status.v1'
FEEDBACK_LAYOUT=struct.Struct('<8sIIQQIIQQQIIfffIQ')
assert FEEDBACK_LAYOUT.size==96
REASONS={0:'DLL 已接受并提交三轴输入',1:'没有有效命令',2:'命令已禁用',3:'命令过期',
         4:'Ego 未就绪（暂停/字段陈旧/会话不符）',5:'等待新的激活后命令',6:'控制数值无效',
         7:'命令锁繁忙',8:'设备尚未激活',9:'控车插件已关闭'}

class ControlFeedbackReader(MappingReader):
    def __init__(self):
        super().__init__(FEEDBACK_NAME,size=96)
        self.kernel.GetTickCount64.argtypes=()
        self.kernel.GetTickCount64.restype=ctypes.c_uint64

    def read(self):
        if not self.open(): return None
        for _ in range(4):
            first=ctypes.c_uint64.from_address(self.address+16).value
            if first&1: continue
            values=FEEDBACK_LAYOUT.unpack(ctypes.string_at(self.address,96))
            last=ctypes.c_uint64.from_address(self.address+16).value
            if first!=last or first!=values[3] or last&1: continue
            if values[:3]!=(b'ETS2ACK1',1,96):
                raise RuntimeError('控车回执协议不匹配')
            return dict(tick=values[4],pid=values[5],active=bool(values[6]),frames=values[7],
                command_sequence=values[8],writer_session=values[9],reason=values[10],enabled=values[11],
                axes=values[12:15],buttons=values[16]&0xffffffff,foreground_pid=values[16]>>32,features=values[15],age_ms=max(0,self.kernel.GetTickCount64()-values[4]),
                message=REASONS.get(values[10],'未知回执'))
        return None

def main():
    """Status by default; an explicitly enabled short pulse for manual game testing."""
    import argparse
    import sys
    from .receiver import EgoReceiver
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='ETS2Pilot 控车接口：默认仅检查连接')
    parser.add_argument('--enable',action='store_true',help='明确启用短时轴命令')
    parser.add_argument('--release',action='store_true',help='发布中性命令并退出')
    parser.add_argument('--steering',type=float,default=0.)
    parser.add_argument('--throttle',type=float,default=0.)
    parser.add_argument('--brake',type=float,default=0.)
    parser.add_argument('--seconds',type=float,default=1.)
    args=parser.parse_args()
    receiver=EgoReceiver()
    try:
        if not args.enable and not args.release:
            memory=MappingReader(NAME,size=SIZE)
            try: print('控制插件共享内存：'+('存在' if memory.open() else '未加载'))
            finally: memory.close()
            state=receiver.poll()
            print(f'Ego：{state.status}；{state.message}。未发送控制命令。')
            return 0
        if args.enable and args.release:
            parser.error('--enable and --release are mutually exclusive')
        command=ControlCommand(args.steering,args.throttle,args.brake).validate()
        if not math.isfinite(args.seconds) or not .1<=args.seconds<=10:
            parser.error('--seconds must be in [0.1,10]')
        with ControlWriter() as writer:
            if args.release:
                print('已发布中性命令；这不是制动停车，也不强制接管其他进程。')
                return 0
            started=time.monotonic()
            while time.monotonic()-started<args.seconds:
                ego=receiver.poll()
                writer.send(command,ego)
                time.sleep(1/30)
        print('短时命令已结束，已释放自动输入。')
        return 0
    except (OSError,RuntimeError,ValueError) as error:
        print(f'控车未执行/已停止：{error}',file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('已中断，释放自动输入。')
        return 0
    finally:
        receiver.close()

if __name__=='__main__':
    raise SystemExit(main())
