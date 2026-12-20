"""Versioned 192-byte x64 snapshot shared with plugin/telemetry.cpp."""
from __future__ import annotations
from dataclasses import dataclass
import math
import struct

MAPPING_NAME='Local\\ETS2Pilot.Ego.v1'
MAGIC=b'ETS2EGO1'
VERSION=1
LAYOUT=struct.Struct('<8sIIQQIIQQQQQ3d4f3fIQQQQ3Q')
SIZE=192
assert LAYOUT.size==SIZE
LIVE=1
PAUSED=2
POSE=1
SPEED=2
VELOCITY=4
FIELDS=('magic','version','size','sequence','session','pid','flags','frame',
        'render_us','simulation_us','paused_simulation_us','valid',
        'x','y','z','heading','pitch','roll','speed','vx','vy','vz','supported',
        'pose_frame','speed_frame','velocity_frame','time_epoch','reserved0','reserved1','reserved2')

class ProtocolError(ValueError):
    pass

def decode_snapshot(raw):
    if len(raw)!=SIZE:
        raise ProtocolError('遥测快照长度不匹配')
    data=dict(zip(FIELDS,LAYOUT.unpack(raw)))
    if (data['magic'],data['version'],data['size'])!=(MAGIC,VERSION,SIZE):
        raise ProtocolError('遥测协议版本或标识不匹配')
    if data['sequence']&1:
        raise ProtocolError('遥测快照正在写入')
    if not data['session'] or not data['pid']:
        raise ProtocolError('遥测会话尚未初始化')
    if data['valid'] & ~data['supported']:
        raise ProtocolError('不支持的字段被标记为有效')
    return data

@dataclass(frozen=True)
class EgoState:
    status: str='disconnected'
    message: str='等待游戏遥测插件'
    session: int=0
    frame: int=0
    time_epoch: int=0
    simulation_us: int=0
    received_monotonic: float=0.
    age_seconds: float=0.
    x: float|None=None
    y: float|None=None
    z: float|None=None
    heading: float|None=None
    pitch_rad: float|None=None
    roll_rad: float|None=None
    speed_mps: float|None=None
    local_velocity: tuple|None=None
    pose_valid: bool=False
    pose_fresh: bool=False
    skipped_frames: int=0
    producer_pid: int=0
    gear: int|None=None
    engine_rpm: float|None=None
    engine_enabled: bool|None=None
    parking_brake: bool|None=None
    electric_enabled: bool|None=None
    effective_steering: float|None=None
    effective_throttle: float|None=None
    effective_brake: float|None=None
    @property
    def forward(self):
        return (-math.sin(self.heading*math.tau),-math.cos(self.heading*math.tau)) if self.heading is not None else None
    @property
    def usable(self):
        return self.status=='driving' and self.pose_valid and self.pose_fresh

def normalize(data,received,age=0.,skipped=0,stale_after=1.):
    active=bool(data['flags']&LIVE)
    paused=bool(data['flags']&PAUSED)
    pose_values=[data[k] for k in ('x','y','z','heading','pitch','roll')]
    pose_valid=bool(data['valid']&POSE) and all(math.isfinite(v) for v in pose_values)
    if pose_valid:
        pose_valid=(abs(data['x'])<2e6 and abs(data['z'])<2e6 and abs(data['y'])<20000
                    and -.001<=data['heading']<=1.001 and abs(data['pitch'])<=.251 and abs(data['roll'])<=.501)
    fresh=pose_valid and 0<=data['frame']-data['pose_frame']<=1
    speed=data['speed'] if data['valid']&SPEED and 0<=data['frame']-data['speed_frame']<=1 and math.isfinite(data['speed']) else None
    velocity=tuple(data[k] for k in ('vx','vy','vz')) if data['valid']&VELOCITY and 0<=data['frame']-data['velocity_frame']<=1 else None
    if velocity is not None and not all(math.isfinite(v) for v in velocity):
        velocity=None
    if not active:
        status,message='disconnected','遥测插件已停止'
    elif age>stale_after:
        status,message='stale','遥测无新帧，显示最后已知位置'
    elif paused:
        status,message='paused','游戏暂停/菜单，位置为最后已知状态'
    elif not pose_valid or not fresh:
        status,message='invalid','车辆位置当前不可用'
    else:
        status,message='driving','实时 Ego'
    gear,rpm,steering,throttle,brake,vehicle_flags=struct.unpack('<iffffI',struct.pack('<3Q',data['reserved0'],data['reserved1'],data['reserved2']))
    valid=data['valid'] if status=='driving' else 0
    def measured(bit,value):
        return value if valid&bit and math.isfinite(value) else None
    return EgoState(status,message,data['session'],data['frame'],data['time_epoch'],data['simulation_us'],received,age,
        data['x'] if pose_valid else None,data['y'] if pose_valid else None,data['z'] if pose_valid else None,
        data['heading']%1 if pose_valid else None,data['pitch']*math.tau if pose_valid else None,data['roll']*math.tau if pose_valid else None,
        speed,velocity,pose_valid,fresh,skipped,
        producer_pid=data['pid'],gear=gear if valid&8 else None,engine_rpm=measured(16,rpm),
        engine_enabled=bool(vehicle_flags&1) if valid&256 else None,
        parking_brake=bool(vehicle_flags&2) if valid&512 else None,
        electric_enabled=bool(vehicle_flags&4) if valid&1024 else None,
        effective_steering=measured(32,steering),effective_throttle=measured(64,throttle),effective_brake=measured(128,brake))
