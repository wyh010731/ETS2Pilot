"""Read-only route snapshot, guarded by the perception producer's frame seqlock."""
from dataclasses import dataclass
import ctypes,math,struct,time
from ets2pilot.telemetry.receiver import MappingReader
from ets2pilot.perception.receiver import HEALTH

HEADER=struct.Struct('<8sIIQII')
ITEM=struct.Struct('<Qff')

def decode_route(blob):
    if len(blob)!=96032:raise ValueError('导航数据长度错误')
    magic,version,count,tick,pid,reserved=HEADER.unpack_from(blob)
    if magic!=b'ETS2RTE1' or version!=1 or count>6000 or reserved:raise ValueError('导航协议错误')
    tasks=tuple(ITEM.unpack_from(blob,32+i*16) for i in range(count))
    if any(not uid or not math.isfinite(d) or not math.isfinite(t) or d<0 or t<0 for uid,d,t in tasks):
        raise ValueError('导航节点数据无效')
    return tasks,tick,pid

@dataclass(frozen=True)
class Route:
    tasks: tuple=()
    message: str='等待导航插件'
    live: bool=False

class RouteReceiver:
    def __init__(self):
        self.health=MappingReader('Local\\ETS2Pilot.Perception.v1',size=48)
        self.route=MappingReader('Local\\ETS2Pilot.Route.v1',size=96032)
    def poll(self,ego):
        try:
            if not self.health.open() or not self.route.open():return Route(message='需安装新版感知插件并重启游戏')
            for _ in range(3):
                before=ctypes.string_at(self.health.address,48);h=HEALTH.unpack(before)
                if h[:3]!=(b'ETS2PER1',1,48) or not h[7] or not self.health.producer_alive(h[6]):return Route(message='导航插件未运行')
                if h[3]&1:continue
                blob=ctypes.string_at(self.route.address,96032)
                if before!=ctypes.string_at(self.health.address,48):continue
                tasks,tick,pid=decode_route(blob)
                self.health.kernel.GetTickCount64.restype=ctypes.c_uint64
                if not ego.usable or time.monotonic()-ego.received_monotonic>.5 or pid!=ego.producer_pid or pid!=h[6]:return Route(message='等待同一游戏的实时 Ego')
                if not 0<=self.health.kernel.GetTickCount64()-tick<=1000:return Route(message='导航数据过时')
                return Route(tasks,'导航路线有效' if tasks else '未设置导航路线',True)
            return Route(message='导航正在更新')
        except (OSError,ValueError,struct.error) as error:
            self.close();return Route(message=str(error))
    def close(self):self.health.close();self.route.close()
