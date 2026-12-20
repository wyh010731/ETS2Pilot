"""Read-only wheel geometry and physical steering; angles converted from turns."""
import ctypes,struct,math,time
from dataclasses import dataclass
from ets2pilot.telemetry.receiver import MappingReader

HEADER=struct.Struct('<8sIIQQIIQII3fI');WHEEL=struct.Struct('<5fIII');SIZE=1096

def decode(blob):
    if len(blob)!=SIZE:raise ValueError('车辆参数长度错误')
    h=HEADER.unpack_from(blob)
    if h[:3]!=(b'ETS2VEH1',1,SIZE) or h[3]&1 or h[8]>32:raise ValueError('车辆参数协议错误')
    wheels=[]
    for i in range(h[8]):
        x,y,z,radius,angle,flags,valid,_=WHEEL.unpack_from(blob,72+i*32)
        if not all(math.isfinite(v) for v in (x,y,z,radius,angle)):raise ValueError('车轮数值无效')
        if valid&16 and abs(angle)>.25:raise ValueError('车轮转角超出SDK范围')
        wheels.append(dict(index=i,x=x,y=y,z=z,radius=radius,angle_rad=angle*math.tau,flags=flags,valid=valid))
    angular=tuple(v*math.tau for v in h[10:13]) if h[9]&1 else None
    if angular and not all(math.isfinite(v) for v in angular):raise ValueError('角速度无效')
    return dict(session=h[4],pid=h[5],flags=h[6],frame=h[7],wheels=wheels,angular_rad_s=angular)

def geometry(wheels):
    physical=[w for w in wheels if w['valid']&13==13 and w['flags']&2]
    axles=[]
    for w in sorted(physical,key=lambda w:w['z']):
        if not axles or abs(w['z']-axles[-1][0]['z'])>.1:axles.append([])
        axles[-1].append(w)
    if len(axles)!=2:return None,f'识别到 {len(axles)} 根物理车轴，多轴等效模型待标定'
    steering=[a for a in axles if any(w['flags']&1 for w in a)]
    if len(steering)!=1:return None,'多轴转向或转向轴信息不足'
    centers=[sum(w['z'] for w in a)/len(a) for a in axles]
    length=abs(centers[1]-centers[0])
    if not 1<length<15:return None,'轴距推导异常'
    return length,'双轴几何模型可用（尚未标定转向响应）'

def equivalent_curvature(wheels):
    """Least-squares rolling constraints in forward/left coordinates.

    tan(delta) = (beta + curvature*s)/(1-curvature*l).
    Tandem fixed axles cannot all roll without slip in a turn: report residual,
    not an exact physical wheelbase. beta is lateral/forward velocity ratio.
    """
    rows=[]
    for w in wheels:
        if w['valid']&29!=29 or not w['flags']&2:continue
        angle=w['angle_rad']
        if abs(angle)>1.4:return None
        tangent=math.tan(angle);s=-w['z'];left=-w['x']
        rows.append((s+left*tangent,tangent))
    if len(rows)<4:return None
    n=len(rows);mean_a=sum(a for a,b in rows)/n;mean_b=sum(b for a,b in rows)/n
    denominator=sum((a-mean_a)**2 for a,b in rows)
    if denominator<1e-6:return None
    curvature=sum((a-mean_a)*(b-mean_b) for a,b in rows)/denominator
    beta=mean_b-curvature*mean_a
    residual=math.sqrt(sum((b-beta-curvature*a)**2 for a,b in rows)/n)
    if not all(math.isfinite(v) for v in (curvature,beta,residual)):return None
    return dict(curvature=curvature,lateral_velocity_ratio=beta,rolling_residual=residual,wheels=n)

class VehicleReceiver:
    def __init__(self):self.reader=MappingReader('Local\\ETS2Pilot.Vehicle.v1',size=SIZE);self.frame=None;self.changed=0.
    def poll(self,ego):
        try:
            if not self.reader.open():raise ValueError('需更新遥测插件并重启游戏')
            for _ in range(3):
                before=ctypes.string_at(self.reader.address+16,8)
                if struct.unpack('<Q',before)[0]&1:continue
                blob=ctypes.string_at(self.reader.address,SIZE)
                if before!=ctypes.string_at(self.reader.address+16,8):continue
                data=decode(blob)
                if not data['flags']&1 or not self.reader.producer_alive(data['pid']):raise ValueError('车辆参数插件未运行')
                if data['pid']!=ego.producer_pid or data['session']!=ego.session or not ego.usable:raise ValueError('等待同一车辆的实时驾驶数据')
                key=(data['session'],data['frame'])
                if key!=self.frame:self.frame=key;self.changed=time.monotonic()
                if time.monotonic()-self.changed>.5:raise ValueError('车辆参数已过时')
                return data,''
            return None,'车辆参数正在更新'
        except (OSError,ValueError,struct.error) as error:return None,str(error)
    def close(self):self.reader.close()
