/** Shared world-coordinate geometry. No IO or pipeline imports. */
export const distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
export function rotateVector(q,v){
  const n=Math.hypot(...q),w=q[0]/n,u=q.slice(1).map(x=>x/n),uv=cross(u,v),uuv=cross(u,uv);
  return v.map((x,i)=>x+2*(w*uv[i]+uuv[i]));
}

export function interpolateRotation(a,b,t){
  const sign=a.reduce((s,x,i)=>s+x*b[i],0)<0?-1:1,q=a.map((x,i)=>x*(1-t)+b[i]*sign*t),n=Math.hypot(...q);
  return q.map(x=>x/n);
}
export function roadFrame(road,nodes,t){
  const a=nodes.get(road.node0),b=nodes.get(road.node1),d=Math.hypot(...a.position.map((x,i)=>x-b.position[i]));
  const m=q=>rotateVector(q,[0,0,-d*(road.tangentScale??1)]),ma=m(a.rotation),mb=m(b.rotation),t2=t*t,t3=t*t*t;
  const center=a.position.map((x,i)=>(2*t3-3*t2+1)*x+(t3-2*t2+t)*ma[i]+(-2*t3+3*t2)*b.position[i]+(t3-t2)*mb[i]);
  return {center,right:rotateVector(interpolateRotation(a.rotation,b.rotation,t),[1,0,0]),up:rotateVector(interpolateRotation(a.rotation,b.rotation,t),[0,1,0])};
}
export function sweepPoint(road,nodes,t,x,y=0){const f=roadFrame(road,nodes,t);return f.center.map((v,i)=>v+x*f.right[i]+y*f.up[i]);}
// road_offset displaces each template away from the reference line before
// mirroring the left template. PPD world navigation already includes it.
export function templateLateralPosition(localX,mirror,offset=0){
  if(![localX,offset].every(Number.isFinite)||![1,-1].includes(mirror))throw new Error('Invalid template lateral transform');
  return (localX+offset)*mirror;
}

export function tangent(q, d) {
  const [w,x,y,z] = q; // SCS binary quaternion order w,x,y,z.
  return [-2*(x*z+w*y)*d, -2*(y*z-w*x)*d, -(1-2*(x*x+y*y))*d];
}

export function sampleRoad(a, b, steps = 16, tangentScale=1) {
  const d = Math.hypot(...a.position.map((v,i) => v-b.position[i]))*tangentScale;
  const m0 = tangent(a.rotation, d), m1 = tangent(b.rotation, d);
  return Array.from({length: steps + 1}, (_,i) => {
    const t=i/steps, t2=t*t, t3=t2*t;
    return a.position.map((v,j) => (2*t3-3*t2+1)*v+(t3-2*t2+t)*m0[j]
      +(-2*t3+3*t2)*b.position[j]+(t3-t2)*m1[j]);
  });
}

// Constrained candidate, not proof of the engine's interpolation. Never infer
// arbitrary tangents: retain endpoint directions and bound their common scale.
export function lengthConstrainedScale(a,b,length){
  const metric=scale=>{const p=sampleRoad(a,b,256,scale);return p.slice(1).reduce((s,v,i)=>s+distance(v,p[i]),0)};
  let lo=1,hi=2;
  if(metric(lo)>=length||metric(hi)<length)return null;
  for(let i=0;i<35;i++){const mid=(lo+hi)/2;if(metric(mid)<length)lo=mid;else hi=mid;}
  return (lo+hi)/2;
}


export function endpointConstraint(point,frame){
  const delta=point.map((v,i)=>v-frame.center[i]);
  const x=dot(delta,frame.right),y=dot(delta,frame.up);
  const projected=frame.center.map((v,i)=>v+x*frame.right[i]+y*frame.up[i]);
  return {x,y,residual:distance(point,projected)};
}
