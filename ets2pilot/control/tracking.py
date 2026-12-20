"""Route matching, geometry and the tracking worker."""
from dataclasses import dataclass
import json,math,threading,time
from ets2pilot.mapdata import database

class TrackingError(ValueError):pass

def preview_distance(speed):
    """Reference coverage check; MPC performs its own horizon prediction."""
    return min(35.,10.+max(0.,speed))

def project(points,x,y,z,forward):
    best=None;s=0.
    for i,(a,b) in enumerate(zip(points,points[1:])):
        dx,dz=b[0]-a[0],b[2]-a[2];length=math.hypot(dx,dz)
        if length<1e-6:continue
        t=max(0.,min(1.,((x-a[0])*dx+(z-a[2])*dz)/(length*length)))
        px,pz=a[0]+t*dx,a[2]+t*dz;py=a[1]+t*(b[1]-a[1])
        cosine=(dx*forward[0]+dz*forward[1])/length
        gap=math.hypot(x-px,z-pz)
        if abs(y-py)<=2.5 and cosine>.7:
            candidate=(gap,s+t*length,i,t,px,py,pz,cosine)
            if best is None or gap<best[0]:best=candidate
        s+=length
    return best

def target_at(points,start,distance):
    i,t=start[2],start[3];a,b=points[i],points[i+1]
    current=tuple(a[j]+t*(b[j]-a[j]) for j in range(3))
    for end in points[i+1:]:
        length=math.hypot(end[0]-current[0],end[2]-current[2])
        if length>=distance and length>0:
            return tuple(current[j]+distance/length*(end[j]-current[j]) for j in range(3))
        distance-=length;current=end
    raise TrackingError('前方轨迹不足：断口、分叉或轨迹末端，请接管')

def pursuit(ego,target,wheelbase=3.8,max_wheel_angle=.5):
    fx,fz=ego.forward;dx,dz=target[0]-ego.x,target[2]-ego.z
    lateral=dx*fz-dz*fx # positive to vehicle left
    squared=dx*dx+dz*dz
    if squared<1:raise TrackingError('预瞄目标过近')
    return math.atan2(2*wheelbase*lateral,squared)/max_wheel_angle

def road_curvature(points,projection,speed):
    """Preview circumcircle, sampled by arc length rather than uneven map vertices."""
    offset=min(8.,max(0.,speed)*.35)
    try:a,b,c=(target_at(points,projection,offset+d) for d in (0.,6.,12.))
    except TrackingError:return 0.
    ux,uz=b[0]-a[0],b[2]-a[2];vx,vz=c[0]-b[0],c[2]-b[2]
    denominator=math.hypot(ux,uz)*math.hypot(vx,vz)*math.hypot(c[0]-a[0],c[2]-a[2])
    return -2*(ux*vz-uz*vx)/denominator if denominator>1e-6 else 0.

@dataclass(frozen=True)
class Tracking:
    ready: bool=False
    message: str='等待实时 Ego'
    lane: str=''
    points: tuple=()
    target: tuple|None=None
    error: float=0.
    heading_error: float=0.
    steering: float=0.
    stamp: float=0.
    session: tuple=()
    signed_error: float=0.
    signed_heading: float=0.
    curvature: float=0.

class Matcher:
    def item(self,db,identity):
        if self.route_plan is not None and identity in self.route_plan.get('geometry',{}):
            return dict(kind='road_candidate',points=self.route_plan['geometry'][identity])
        return database.properties(db,identity)
    def __init__(self,filename):self.filename=filename;self.route_plan=None;self.lane=None;self.points=();self.session=None;self.tail=None;self.seen=set();self.terminal=False
    def reset(self):self.lane=None;self.points=();self.session=None;self.tail=None;self.seen=set();self.terminal=False

    def successors(self,db,lane):
        if self.route_plan is not None:
            nxt=self.route_plan['successors'].get(lane)
            return [nxt] if nxt else []
        return [r[0] for r in db.execute('SELECT DISTINCT to_id FROM edges WHERE from_id=?',(lane,))]

    def sample(self,ego,allow_reacquire=False):
        if not ego.usable or time.monotonic()-ego.received_monotonic>.25:raise TrackingError('Ego 暂停或过时')
        if ego.speed_mps is None or not math.isfinite(ego.speed_mps):raise TrackingError('速度不可用')
        if ego.speed_mps<-.1 or (ego.gear is not None and ego.gear<0):raise TrackingError('倒车不支持')
        session=(ego.session,ego.time_epoch)
        if session!=self.session:self.reset();self.session=session
        match=project(self.points,ego.x,ego.y,ego.z,ego.forward) if self.points else None
        if self.lane and (match is None or (allow_reacquire and match[0]>3)):
            if allow_reacquire:self.reset();self.session=session
            else:raise TrackingError('偏离锁定车道，请接管并重新匹配')
        if not self.lane:
            with database.connect(self.filename) as db:
                candidates=[]
                for row in database.spatial_rows(db,(ego.x-15,ego.z-15,ego.x+15,ego.z+15),limit=10000):
                    if row['kind'] not in database.NAVIGATION:continue
                    if self.route_plan is not None and row['id'] not in self.route_plan['lanes']:continue
                    pts=list(self.route_plan['geometry'][row['id']]) if self.route_plan is not None and row['id'] in self.route_plan['geometry'] else json.loads(row['geometry_json']);p=project(pts,ego.x,ego.y,ego.z,ego.forward)
                    if p and p[0]<3:candidates.append((p[0]+(1-p[7])*3,row['id'],pts,p))
                candidates.sort(key=lambda a:a[0])
                if not candidates:raise TrackingError('未找到同向同高度导航轨迹')
                if len(candidates)>1 and candidates[1][0]-candidates[0][0]<.5:raise TrackingError('车道匹配歧义，请先驶入明确路段')
                _,lane,pts,match=candidates[0];seen={lane};self.lane=lane
                # Only unique explicit successors. Never choose a branch by alphabetical ID.
                length=sum(math.hypot(b[0]-a[0],b[2]-a[2]) for a,b in zip(pts,pts[1:]))
                for _ in range(40):
                    if length>match[1]+200:break
                    ids=self.successors(db,lane)
                    if len(ids)!=1 or ids[0] in seen:break
                    nxt=self.item(db,ids[0])
                    if not nxt or nxt['kind'] not in database.NAVIGATION:break
                    more=list(nxt['points']);a,b=pts[-2:];c,d=more[:2]
                    u=(b[0]-a[0],b[2]-a[2]);v=(d[0]-c[0],d[2]-c[2]);n=math.hypot(*u)*math.hypot(*v)
                    if math.dist(b,c)>1.5 or not n or (u[0]*v[0]+u[1]*v[1])/n<.8:break
                    length+=sum(math.hypot(q[0]-p[0],q[2]-p[2]) for p,q in zip(more,more[1:]))
                    pts+=more;lane=ids[0];seen.add(lane)
                self.points=tuple(tuple(p) for p in pts)
                self.tail=lane;self.seen=seen
        # Refresh only the unique directed continuation, never re-match to a neighboring lane.
        remaining=sum(math.hypot(b[0]-a[0],b[2]-a[2]) for a,b in zip(self.points,self.points[1:]))-match[1]
        if remaining<100 and not self.terminal:
            pts=list(self.points)
            with database.connect(self.filename) as db:
                for _ in range(40):
                    if remaining>=200:break
                    ids=self.successors(db,self.tail)
                    if len(ids)!=1 or ids[0] in self.seen:self.terminal=True;break
                    item=self.item(db,ids[0])
                    if not item or item['kind'] not in database.NAVIGATION:self.terminal=True;break
                    more=item['points'];a,b=pts[-2:];c,d=more[:2]
                    u=(b[0]-a[0],b[2]-a[2]);v=(d[0]-c[0],d[2]-c[2]);n=math.hypot(*u)*math.hypot(*v)
                    if math.dist(b,c)>1.5 or not n or (u[0]*v[0]+u[1]*v[1])/n<.8:self.terminal=True;break
                    remaining+=sum(math.hypot(q[0]-p[0],q[2]-p[2]) for p,q in zip(more,more[1:]))
                    pts+=more;self.tail=ids[0];self.seen.add(self.tail)
            self.points=tuple(tuple(p) for p in pts)
        if match[2]>100:
            self.points=self.points[match[2]-1:]
            match=project(self.points,ego.x,ego.y,ego.z,ego.forward)
            if match is None:raise TrackingError('局部轨迹更新失效，请接管')
        lookahead=preview_distance(ego.speed_mps)
        try:target=target_at(self.points,match,lookahead+max(0,ego.speed_mps)*.5)
        except TrackingError as error:
            return Tracking(False,'已匹配，但'+str(error),self.lane,self.points,error=match[0],stamp=time.monotonic(),session=session)
        raw=pursuit(ego,target)
        reason=''
        a,b=self.points[match[2]:match[2]+2]
        dx,dz=b[0]-a[0],b[2]-a[2];length=math.hypot(dx,dz)
        signed=((match[4]-ego.x)*dz-(match[6]-ego.z)*dx)/length
        fx,fz=ego.forward
        heading=math.atan2(dx*fz-dz*fx,dx*fx+dz*fz)
        return Tracking(not reason,'已匹配；'+reason if reason else '匹配成功 / 可循迹',self.lane,self.points,target,match[0],math.degrees(math.acos(max(-1,min(1,match[7])))),raw,time.monotonic(),session,signed,heading,road_curvature(self.points,match,ego.speed_mps))

class TrackingService:
    def __init__(self,filename,get_ego):
        self.matcher=Matcher(filename);self.get_ego=get_ego;self.state=Tracking();self.halt=threading.Event();self.reset_requested=threading.Event()
        self.active=threading.Event();self.last_reset=0.;self.get_route_plan=lambda:None
        self.thread=threading.Thread(target=self.run,daemon=True,name='lane-matching');self.thread.start()
    def run(self):
        while not self.halt.is_set():
            if self.reset_requested.is_set():self.matcher.reset();self.reset_requested.clear()
            try:
                plan=self.get_route_plan()
                if plan is not self.matcher.route_plan:
                    if self.active.is_set():raise TrackingError('导航路线变化，请重新确认参考轨迹')
                    self.matcher.reset();self.matcher.route_plan=plan
                self.state=self.matcher.sample(self.get_ego(),allow_reacquire=not self.active.is_set())
                if not self.active.is_set() and self.state.lane and self.state.target is None and time.monotonic()-self.last_reset>.5:
                    self.matcher.reset();self.last_reset=time.monotonic()
            except Exception as error:
                self.state=Tracking(message=str(error),stamp=time.monotonic())
                if not self.active.is_set() and time.monotonic()-self.last_reset>.5:
                    self.matcher.reset();self.last_reset=time.monotonic()
            self.halt.wait(.05)
    def close(self):self.halt.set();self.thread.join(timeout=2)
