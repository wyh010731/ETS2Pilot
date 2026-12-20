"""Current-lane to routed sibling-lane transition, before road endpoints."""
import math
from ets2pilot.control.tracking import project
from ets2pilot.control.connector import connect_endpoints,map_outlines

def split_at(points,arc):
    distance=0.
    for i,(a,b) in enumerate(zip(points,points[1:])):
        length=math.dist(a,b)
        if distance+length>=arc and length>1e-6:
            t=(arc-distance)/length;point=tuple(a[j]+t*(b[j]-a[j]) for j in range(3))
            return tuple(points[:i+1])+(point,), (point,)+tuple(points[i+1:])
        distance+=length
    return None

def connect_sibling(filename,plan,start,points,ego,siblings):
    projection=project(points,ego.x,ego.y,ego.z,ego.forward)
    if projection is None:return False
    origin=split_at(points,projection[1]+5.)
    if origin is None:return False
    for identity in siblings:
        if identity==start or identity not in plan['destination_reachable']:continue
        target=plan['geometry'][identity];match=project(target,ego.x,ego.y,ego.z,ego.forward)
        if match is None:continue
        for distance in (40.,60.,80.,100.):
            destination=split_at(target,match[1]+distance)
            if destination is None:continue
            a,b=origin[0],destination[1]
            if len(a)<2 or len(b)<2:continue
            curve=connect_endpoints(a,b,multilane=True,outlines=map_outlines(filename,a,b))
            if curve is None:continue
            virtual='spline:lane-change:'+start+'>'+identity
            plan['geometry'][start]=a;plan['geometry'][identity]=b;plan['geometry'][virtual]=curve
            plan['successors'][start]=virtual;plan['successors'][virtual]=identity
            plan['generated']=plan['generated']|{virtual};plan['lanes']=plan['lanes']|{start,virtual}
            plan['destination_reachable']=plan['destination_reachable']|{start,virtual}
            plan['ego_start']=start;plan['connector_message']='已从当前车道规划提前换道接入导航'
            return True
    return False
