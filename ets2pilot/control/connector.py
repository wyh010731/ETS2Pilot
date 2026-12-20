"""Bounded endpoint connector, not a legal-lane-change or collision validator."""
import math
import numpy as np
from scipy.interpolate import BSpline

def crosses_outlines(points,outlines):
    """Exact horizontal segment intersections, with interpolated height gating."""
    p=np.asarray(points[:-1]);r=np.asarray(points[1:])-p
    arrays=[np.asarray(line) for line in outlines if len(line)>1]
    if not arrays:return False
    q=np.concatenate([line[:-1] for line in arrays]);s=np.concatenate([np.diff(line,axis=0) for line in arrays])
    # Broad phase: only segments whose bounds intersect the candidate bounds.
    bounds_min=np.min(np.asarray(points),axis=0);bounds_max=np.max(np.asarray(points),axis=0)
    ends=q+s
    keep=(np.minimum(q[:,0],ends[:,0])<=bounds_max[0])&(np.maximum(q[:,0],ends[:,0])>=bounds_min[0])&(np.minimum(q[:,2],ends[:,2])<=bounds_max[2])&(np.maximum(q[:,2],ends[:,2])>=bounds_min[2])
    q=q[keep];s=s[keep]
    if not len(q):return False
    for origin,delta in zip(p,r):
        denominator=delta[0]*s[:,2]-delta[2]*s[:,0]
        valid=np.abs(denominator)>1e-9
        diff=q-origin
        squared=delta[0]**2+delta[2]**2
        if squared>1e-9:
            begin=(diff[:,0]*delta[0]+diff[:,2]*delta[2])/squared
            end=begin+(s[:,0]*delta[0]+s[:,2]*delta[2])/squared
            collinear=(~valid)&(np.abs(diff[:,0]*delta[2]-diff[:,2]*delta[0])<1e-7)
            overlap=(np.maximum(begin,end)>=0)&(np.minimum(begin,end)<=1)
            height=np.abs(origin[1]+np.clip(begin,0,1)*delta[1]-q[:,1])<.8
            if np.any(collinear&overlap&height):return True
        t=np.divide(diff[:,0]*s[:,2]-diff[:,2]*s[:,0],denominator,out=np.zeros(len(q)),where=valid)
        u=np.divide(diff[:,0]*delta[2]-diff[:,2]*delta[0],denominator,out=np.zeros(len(q)),where=valid)
        mask=valid&(t>=0)&(t<=1)&(u>=0)&(u<=1)
        if np.any(mask & (np.abs(origin[1]+t*delta[1]-q[:,1]-u*s[:,1])<.8)):return True
    return False

def map_outlines(filename,incoming,outgoing):
    import json
    from ets2pilot.mapdata import database
    pts=[incoming[-1],outgoing[0]]
    bounds=(min(p[0] for p in pts)-30,min(p[2] for p in pts)-30,max(p[0] for p in pts)+30,max(p[2] for p in pts)+30)
    with database.connect(filename) as db:
        return [json.loads(row['geometry_json']) for row in database.spatial_rows(db,bounds,limit=30000) if row['kind']=='physical_boundary']

def connect_endpoints(incoming,outgoing,multilane=False,outlines=()):
    a,b=incoming[-1],outgoing[0]
    def direction(p,q):
        dx,dz=q[0]-p[0],q[2]-p[2];n=math.hypot(dx,dz)
        return (dx/n,dz/n) if n>1e-6 else None
    u=direction(incoming[-2],a);v=direction(b,outgoing[1])
    if u is None or v is None:return None
    dx,dz=b[0]-a[0],b[2]-a[2]
    forward=dx*u[0]+dz*u[1];lateral=abs(dx*u[1]-dz*u[0])
    if not .3<=forward<=(180 if multilane else 80) or lateral>(18. if multilane else 5.5) or (lateral>.5 and forward<15) or abs(b[1]-a[1])>(min(4.,.05*forward) if multilane else 1.) or sum(x*y for x,y in zip(u,v))<(.92 if multilane else .97):return None
    length=math.hypot(dx,dz);best=None
    # Optimize endpoint handle lengths while preserving position/tangent exactly.
    scales=np.linspace(.2,.65,10) if multilane else [1/3]
    for sa in scales:
        for sb in scales:
            controls=np.array([a,(a[0]+length*sa*u[0],a[1]+(b[1]-a[1])/3,a[2]+length*sa*u[1]),
                               (b[0]-length*sb*v[0],b[1]-(b[1]-a[1])/3,b[2]-length*sb*v[1]),b])
            spline=BSpline([0,0,0,0,1,1,1,1],controls,3)
            t=np.linspace(0,1,max(100,math.ceil(length*4)+1));points=spline(t);d=spline.derivative()(t);dd=spline.derivative(2)(t)
            norm=np.hypot(d[:,0],d[:,2]);curvature=np.abs(d[:,0]*dd[:,2]-d[:,2]*dd[:,0])/np.maximum(norm,1e-8)**3
            if not np.isfinite(points).all() or norm.min()<1 or curvature.max()>(.06 if multilane else .02):continue
            if np.any(d[:,0]*u[0]+d[:,2]*u[1]<=0):continue
            if crosses_outlines(points,outlines):continue
            score=float(curvature.max()+np.mean(curvature**2))
            if best is None or score<best[0]:best=(score,points)
    return tuple(tuple(float(v) for v in p) for p in best[1]) if best else None

def reconnect_with_runup(filename,incoming,outgoing):
    """Try earlier/later join locations without moving the physical boundary."""
    def trim(points,meters,reverse=False):
        pts=list(reversed(points)) if reverse else list(points);distance=0.
        for i in range(1,len(pts)-1):
            distance+=math.dist(pts[i-1],pts[i])
            if distance>=meters:
                result=pts[i:]
                return tuple(reversed(result)) if reverse else tuple(result)
        return None
    for before,after in ((20,0),(0,20),(20,20),(40,20),(20,40),(40,40),(60,20),(80,20),(100,20),(120,20),(80,40)):
        a=trim(incoming,before,True) if before else incoming
        b=trim(outgoing,after) if after else outgoing
        if a is None or b is None:continue
        points=connect_endpoints(a,b,multilane=True,outlines=map_outlines(filename,a,b))
        if points:return a,points,b
    return None
