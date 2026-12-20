"""Read camera placement/projection alongside the existing provider frame seqlock."""
from dataclasses import dataclass
import ctypes,math,struct
from ets2pilot.telemetry.receiver import MappingReader
from ets2pilot.perception.receiver import HEALTH

LAYOUT=struct.Struct('<4f2h27f')
assert LAYOUT.size==128

@dataclass(frozen=True)
class Camera:
    fov: float
    position: tuple
    quaternion: tuple
    projection: tuple
    truck_position: tuple
    truck_quaternion: tuple
    frame: int=0

def decode(raw,frame=0):
    v=LAYOUT.unpack(raw)
    if not all(math.isfinite(x) for x in v) or not 0<v[0]<360:raise ValueError('无效相机参数')
    if not .8<sum(x*x for x in v[6:10])<1.2:raise ValueError('无效相机朝向')
    return Camera(v[0],(v[1]+v[4]*512,v[2],v[3]+v[5]*512),v[6:10],v[10:26],v[26:29],v[29:33],frame)

class CameraReceiver:
    def __init__(self):
        self.health=MappingReader('Local\\ETS2Pilot.Perception.v1',size=48)
        self.camera=MappingReader('Local\\ETS2LACameraProps',size=128)

    def poll(self,pid):
        if not self.health.open() or not self.camera.open():return None
        for _ in range(3):
            before=ctypes.string_at(self.health.address,48);h=HEALTH.unpack(before)
            if h[:3]!=(b'ETS2PER1',1,48) or not h[7] or h[6]!=pid or not self.health.producer_alive(pid):
                self.close();return None
            if h[3]&1:continue
            raw=ctypes.string_at(self.camera.address,128)
            if ctypes.string_at(self.health.address,48)!=before:continue
            self.health.kernel.GetTickCount64.restype=ctypes.c_uint64
            if self.health.kernel.GetTickCount64()-h[4]>1000:return None
            return decode(raw,h[5])
        return None

    def close(self):self.health.close();self.camera.close()
