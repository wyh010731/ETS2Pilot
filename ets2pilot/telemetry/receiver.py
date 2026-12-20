"""Win32 named-memory access and read-only Ego receiver; SDK never waits."""
from __future__ import annotations
import ctypes
from ctypes import wintypes
from dataclasses import replace
import os
import threading
import time
from .protocol import MAPPING_NAME,SIZE,LIVE,EgoState,ProtocolError,decode_snapshot,normalize

class MappingReader:
    def __init__(self,name=MAPPING_NAME,size=SIZE,access=4):
        if os.name!='nt':
            raise OSError('ETS2 shared-memory reader currently supports Windows only')
        self.name=name
        self.size=size
        self.access=access
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        api=self.kernel
        api.OpenFileMappingW.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR)
        api.OpenFileMappingW.restype=wintypes.HANDLE
        api.MapViewOfFile.argtypes=(wintypes.HANDLE,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,ctypes.c_size_t)
        api.MapViewOfFile.restype=ctypes.c_void_p
        api.UnmapViewOfFile.argtypes=(ctypes.c_void_p,)
        api.CloseHandle.argtypes=(wintypes.HANDLE,)
        api.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
        api.OpenProcess.restype=wintypes.HANDLE
        api.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD)
        api.WaitForSingleObject.restype=wintypes.DWORD
        self.mapping=None
        self.address=None
        self.process=None
        self.pid=0
    def open(self):
        if self.address:
            return True
        handle=self.kernel.OpenFileMappingW(self.access,False,self.name) # FILE_MAP_READ; never creates a fake producer
        if not handle:
            error=ctypes.get_last_error()
            if error==2:
                return False
            raise ctypes.WinError(error)
        address=self.kernel.MapViewOfFile(handle,self.access,0,0,self.size)
        if not address:
            error=ctypes.get_last_error()
            self.kernel.CloseHandle(handle)
            raise ctypes.WinError(error)
        self.mapping,self.address=handle,address
        return True
    def read(self):
        if not self.open():
            return None
        # Aligned 64-bit sequence reads are atomic on the supported x64 target.
        # Writer's Interlocked operations publish the data; validate before/after
        # plus the copied sequence. Never wait for a busy producer.
        for _ in range(4):
            first=ctypes.c_uint64.from_address(self.address+16).value
            if first&1:
                continue
            raw=ctypes.string_at(self.address,SIZE)
            last=ctypes.c_uint64.from_address(self.address+16).value
            if first==last and not last&1:
                data=decode_snapshot(raw)
                if data['sequence']==last:
                    return data
        return None
    def producer_alive(self,pid):
        if pid!=self.pid or not self.process:
            if self.process:
                self.kernel.CloseHandle(self.process)
            self.process=self.kernel.OpenProcess(0x00100000,False,pid) # SYNCHRONIZE only
            self.pid=pid
            if not self.process:
                raise ctypes.WinError(ctypes.get_last_error())
        return self.kernel.WaitForSingleObject(self.process,0)==258 # WAIT_TIMEOUT
    def close(self):
        if self.address:
            self.kernel.UnmapViewOfFile(self.address)
        if self.mapping:
            self.kernel.CloseHandle(self.mapping)
        if self.process:
            self.kernel.CloseHandle(self.process)
        self.address=self.mapping=self.process=None
        self.pid=0

class EgoReceiver:
    def __init__(self,reader=None,stale_after=1.):
        self.reader=reader if reader is not None else MappingReader()
        self.stale_after=stale_after
        self.state=EgoState()
        self.last_data=None
        self.last_change=0.
        self.skipped=0
        self.next_retry=0.
    def poll(self,now=None):
        now=time.monotonic() if now is None else now
        if now<self.next_retry:
            return self.state
        try:
            data=self.reader.read()
            if data is None:
                if self.last_data is not None:
                    self.state=normalize(self.last_data,self.last_change,now-self.last_change,self.skipped,self.stale_after)
                else:
                    self.state=EgoState()
                    self.next_retry=now+.5
                return self.state
            if not self.reader.producer_alive(data['pid']):
                self.reader.close()
                self.last_data=None
                self.state=replace(self.state,status='disconnected',message='游戏进程已结束',pose_fresh=False)
                self.next_retry=now+.5
                return self.state
            previous=self.last_data
            changed=previous is None or (previous['session'],previous['sequence'])!=(data['session'],data['sequence'])
            if changed:
                if previous is None or (previous['session'],previous['time_epoch'])!=(data['session'],data['time_epoch']):
                    self.skipped=0
                elif data['frame']>previous['frame']+1:
                    self.skipped+=data['frame']-previous['frame']-1
                self.last_change=now
                self.last_data=data
            self.state=normalize(data,self.last_change,max(0,now-self.last_change),self.skipped,self.stale_after)
            if not data['flags']&LIVE:
                self.reader.close()
                self.last_data=None
                self.next_retry=now+.5
            return self.state
        except (OSError,ProtocolError) as error:
            self.reader.close()
            self.last_data=None
            self.state=replace(self.state,status='incompatible' if isinstance(error,ProtocolError) else 'disconnected',message=str(error),pose_fresh=False)
            self.next_retry=now+.5
            return self.state
    def close(self):
        self.reader.close()

class EgoReceiverService:
    """A 60 Hz consumer thread, latest immutable state for a slower UI timer."""
    def __init__(self,name=MAPPING_NAME):
        self.receiver=EgoReceiver(MappingReader(name))
        self.lock=threading.Lock()
        self.stop_event=threading.Event()
        self.state=EgoState()
        self.thread=threading.Thread(target=self.run,name='ets2-ego-reader',daemon=True)
    def start(self):
        self.thread.start()
    def run(self):
        try:
            while not self.stop_event.is_set():
                state=self.receiver.poll()
                with self.lock:
                    self.state=state
                self.stop_event.wait(1/60)
        finally:
            self.receiver.close()
    def latest(self):
        with self.lock:
            return self.state
    def close(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=2)
