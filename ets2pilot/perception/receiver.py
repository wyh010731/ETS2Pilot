"""Read-only pinned ETS2LA ABI plus ETS2Pilot frame health. Never opens input memory."""
from dataclasses import dataclass
import ctypes
import math
import struct
import time
from ets2pilot.telemetry.receiver import MappingReader

HEALTH=struct.Struct('<8sIIQQQII')
VEHICLE=struct.Struct('<12fhhBB')
TRAILER=struct.Struct('<10f')
PARKED=struct.Struct('<10fhB')
SIGNAL=struct.Struct('<3fhh4fifii')
SIZES={'ETS2Pilot.Perception.v1':48,'ETS2LAPluginStatus':6,'ETS2LATraffic':6960,
       'ETS2LAParkedVehicles':1720,'ETS2LASemaphore':1920}

@dataclass(frozen=True)
class Actor:
    id: str
    kind: str
    x: float
    y: float
    z: float
    qw: float
    qx: float
    qy: float
    qz: float
    width: float=0.
    height: float=0.
    length: float=0.
    speed: float|None=None
    state: int=0
    remaining: float|None=None

    def rotate(self,x,z):
        # Same quaternion rotation as upstream float3_t::rotate, projected into X/Z.
        return (x*(1-2*(self.qy*self.qy+self.qz*self.qz))+z*2*(self.qx*self.qz+self.qw*self.qy),
                x*2*(self.qx*self.qz-self.qw*self.qy)+z*(1-2*(self.qx*self.qx+self.qy*self.qy)))

    def corners(self):
        return tuple((self.x+dx,self.z+dz) for dx,dz in
            (self.rotate(x,z) for x,z in ((-self.width/2,-self.length/2),(self.width/2,-self.length/2),
                                         (self.width/2,self.length/2),(-self.width/2,self.length/2))))

def box(values,kind,identity,speed=None):
    if not all(math.isfinite(v) for v in values[:10]):raise ValueError('Non-finite vehicle geometry')
    if not all(0<v<=100 for v in values[7:10]):raise ValueError('Invalid vehicle dimensions')
    norm=sum(v*v for v in values[3:7])
    if not .8<norm<1.2:raise ValueError('Invalid quaternion')
    if speed is not None and (not math.isfinite(speed) or abs(speed)>150):raise ValueError('Invalid speed')
    return Actor(identity,kind,*values[:3],*(v/math.sqrt(norm) for v in values[3:7]),*values[7:10],speed)

def decode(traffic,parked,signals):
    if (len(traffic),len(parked),len(signals))!=(6960,1720,1920):raise ValueError('ETS2LA ABI size mismatch')
    actors=[]; rejected=0
    for slot in range(40):
        v=VEHICLE.unpack_from(traffic,slot*174)
        if v[13]==0:continue # zero-filled unused entry; positions may legitimately be zero
        try:
            if not 0<=v[12]<=3 or v[14] not in (0,1) or v[15] not in (0,1):raise ValueError('Invalid flags/count')
            actors.append(box(v,'trailer' if v[15] else 'vehicle',f'vehicle:{v[13]}',v[10]))
            for i in range(v[12]):
                actors.append(box(TRAILER.unpack_from(traffic,slot*174+54+i*40),'trailer',f'vehicle:{v[13]}:trailer:{i}'))
        except ValueError:rejected+=1
    for slot in range(40):
        v=PARKED.unpack_from(parked,slot*43)
        if v[10]==0:continue
        try:actors.append(box(v,'parked',f'parked:{v[10]}'))
        except ValueError:rejected+=1
    for slot in range(40):
        v=SIGNAL.unpack_from(signals,slot*48)
        if v[9]==0:continue
        try:
            if v[9] not in (1,2) or not all(math.isfinite(t) for t in (*v[:3],*v[5:9],v[10])):raise ValueError('Invalid signal')
            q=v[5:9]; norm=sum(t*t for t in q)
            if not .8<norm<1.2:raise ValueError('Invalid signal orientation')
            actors.append(Actor(f'signal:{v[12]}','light' if v[9]==1 else 'gate',
                v[0]+v[3]*512,v[1],v[2]+v[4]*512,*(t/math.sqrt(norm) for t in q),state=v[11],remaining=v[10]))
        except ValueError:rejected+=1
    return tuple(actors),rejected

@dataclass(frozen=True)
class Scene:
    status: str='disconnected'
    message: str='感知插件未连接；需安装插件并重启游戏'
    actors: tuple=()
    frame: int=0
    age_ms: int=0
    rejected: int=0

class PerceptionReceiver:
    def __init__(self):
        self.maps={name:MappingReader('Local\\'+name,size=size) for name,size in SIZES.items()}
        self.next_retry=0.
        self.scene=Scene()

    def raw(self,name):
        reader=self.maps[name]
        if not reader.open():raise RuntimeError('感知插件未连接；需安装插件并重启游戏')
        return ctypes.string_at(reader.address,reader.size)

    def poll(self,ego):
        now=time.monotonic()
        if now<self.next_retry:return self.scene
        try:
            for _ in range(3):
                before=self.raw('ETS2Pilot.Perception.v1'); h=HEALTH.unpack(before)
                if h[:3]!=(b'ETS2PER1',1,48):raise ValueError('感知心跳协议不兼容')
                if not h[7] or not self.maps['ETS2Pilot.Perception.v1'].producer_alive(h[6]):raise RuntimeError('感知插件已关闭')
                if h[3]&1:continue
                version,_,_=struct.unpack('<i??',self.raw('ETS2LAPluginStatus'))
                if version not in (1610,1620):raise ValueError(f'不支持的 ETS2LA ABI 版本：{version}')
                blobs=[self.raw(n) for n in ('ETS2LATraffic','ETS2LAParkedVehicles','ETS2LASemaphore')]
                if self.raw('ETS2Pilot.Perception.v1')!=before:continue
                reader=self.maps['ETS2Pilot.Perception.v1']
                reader.kernel.GetTickCount64.restype=ctypes.c_uint64
                age=max(0,reader.kernel.GetTickCount64()-h[4])
                if not ego.usable or ego.producer_pid!=h[6]:
                    self.scene=Scene('unavailable','感知：等待同一游戏进程的实时驾驶 Ego');return self.scene
                if age>1000:
                    self.scene=Scene('stale','感知心跳陈旧，目标已隐藏',frame=h[5],age_ms=age);return self.scene
                actors,rejected=decode(*blobs)
                self.scene=Scene('live','实时游戏对象数据（非视觉检测）',actors,h[5],age,rejected)
                return self.scene
            self.scene=Scene('busy','感知帧正在更新，目标暂时隐藏')
        except (OSError,RuntimeError,ValueError,struct.error) as error:
            self.close();self.scene=Scene('disconnected',str(error));self.next_retry=now+.5
        return self.scene

    def close(self):
        for reader in self.maps.values():reader.close()
