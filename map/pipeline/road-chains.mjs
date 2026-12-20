import {roadFrame,endpointConstraint,distance} from './geometry.mjs';
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const unit=a=>{const n=Math.hypot(...a);return a.map(v=>v/(n||1))};

/** Each road occurs exactly once. Only shared map-node UIDs establish adjacency. */
export function traceRoadChains(roads,portNodes=new Set()){
  const adjacent=new Map(),visited=new Set(),chains=[];
  for(const r of roads)for(const id of [r.node0,r.node1]){if(!adjacent.has(id))adjacent.set(id,[]);adjacent.get(id).push(r);}
  const stop=id=>portNodes.has(id)||adjacent.get(id)?.length!==2;
  const walk=(first,start)=>{
    const segments=[];let road=first,node=start;
    while(road&&!visited.has(road.uid)){
      visited.add(road.uid);const forward=road.node0===node,end=forward?road.node1:road.node0;
      segments.push({road,forward,start:node,end});node=end;
      if(stop(node))break;road=adjacent.get(node).find(r=>!visited.has(r.uid));
    }
    chains.push({id:first.uid,start,end:node,closed:node===start,segments});
  };
  for(const r of roads)if(!visited.has(r.uid)&&(stop(r.node0)||stop(r.node1)))walk(r,stop(r.node0)?r.node0:r.node1);
  for(const r of roads)if(!visited.has(r.uid))walk(r,r.node0);
  if(visited.size!==roads.length)throw new Error('Road-chain inventory mismatch');return chains;
}
function frame(segment,nodes,t){
  const f=roadFrame(segment.road,nodes,segment.forward?t:1-t);
  if(!segment.forward)f.right=f.right.map(v=>-v);return f;
}
export function buildChainConnector(chain,nodes,a,b,forward=true,spacing=3){
  const segments=forward?chain.segments:chain.segments.toReversed().map(s=>({...s,forward:!s.forward,start:s.end,end:s.start}));
  const c0=endpointConstraint(a.point,frame(segments[0],nodes,0)),c1=endpointConstraint(b.point,frame(segments.at(-1),nodes,1));
  if(Math.max(c0.residual,c1.residual)>.15||Math.max(Math.abs(c0.x),Math.abs(c1.x))>30)return {error:'endpoint outside chain cross-section'};
  const total=segments.reduce((n,s)=>n+s.road.length,0),points=[],ranges=[];let offset=0,maxSeamGap=0,maxSeamAngle=0;
  if(!Number.isFinite(total)||total<=0)return {error:'invalid chain length'};
  for(const s of segments){
    const length=s.road.length,n=Math.max(8,Math.ceil(length/spacing)),part=[];
    for(let i=0;i<=n;i++){
      const t=i/n,u=(offset+length*t)/total,w=u*u*(3-2*u),f=frame(s,nodes,t),x=c0.x*(1-w)+c1.x*w,y=c0.y*(1-w)+c1.y*w;
      part.push(f.center.map((v,j)=>v+x*f.right[j]+y*f.up[j]));
    }
    if(points.length){
      maxSeamGap=Math.max(maxSeamGap,distance(points.at(-1),part[0]));
      const da=unit(points.at(-1).map((v,i)=>v-points.at(-2)[i])),db=unit(part[1].map((v,i)=>v-part[0][i]));
      maxSeamAngle=Math.max(maxSeamAngle,Math.acos(Math.max(-1,Math.min(1,dot(da,db)))));
    }
    ranges.push({roadUid:s.road.uid,forward:s.forward,firstPoint:points.length,lastPoint:points.length+part.length-1});
    points.push(...part);offset+=length;
  }
  if(maxSeamGap>.15||maxSeamAngle>.2)return {error:'discontinuous road chain',maxSeamGap,maxSeamAngle};
  const alignment=[dot(unit(points[1].map((v,i)=>v-points[0][i])),a.direction),dot(unit(points.at(-1).map((v,i)=>v-points.at(-2)[i])),b.direction)];
  if(Math.min(...alignment)<.98)return {error:'endpoint heading mismatch',alignment};
  return {points,constraints:[c0,c1],alignment,maxSeamGap,maxSeamAngle,ranges};
}
