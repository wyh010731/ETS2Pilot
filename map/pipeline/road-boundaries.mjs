import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {loadModel} from './model.mjs';
import {loadRoadLooks} from './delivery.mjs';
import {decodeToken} from './prefab.mjs';
import {sweepPoint,templateLateralPosition} from './geometry.mjs';

export function mergeIntervals(intervals,tolerance=.002){
  const result=[];for(const v of intervals.toSorted((a,b)=>a[0]-b[0])){const last=result.at(-1);if(last&&v[0]<=last[1]+tolerance)last[1]=Math.max(last[1],v[1]);else result.push([...v]);}return result;
}
/** Intersect actual upward-facing triangles with a longitudinal Z plane. */
export function sliceSurface(pieces,z){
  const intervals=[];
  for(const p of pieces)for(let i=0;i<p.indices.length;i+=3){
    const ids=p.indices.slice(i,i+3),tri=ids.map(j=>p.positions[j]);if(p.normals&&ids.reduce((s,j)=>s+p.normals[j][1],0)/3<.5)continue;
    const hits=[];for(let j=0;j<3;j++){const a=tri[j],b=tri[(j+1)%3];if((a[2]-z)*(b[2]-z)<0){const t=(z-a[2])/(b[2]-a[2]);hits.push(a[0]+t*(b[0]-a[0]));}}
    if(hits.length===2&&Math.abs(hits[0]-hits[1])>1e-7)intervals.push([Math.min(...hits),Math.max(...hits)]);
  }return mergeIntervals(intervals);
}
export function templateSections(pieces){
  const surface=pieces.filter(p=>!p.appearance.invisible&&p.appearance.substance==='road'&&!p.appearance.curb&&!/decal|lines_|marking/i.test(p.appearance.textures.join(' ')));
  const markings=pieces.filter(p=>!p.appearance.invisible&&/lines_|road_mark|marking|stripe/i.test(p.appearance.textures.join(' ')));
  let z0=Infinity,z1=-Infinity;for(const p of surface)for(const v of p.positions){z0=Math.min(z0,v[2]);z1=Math.max(z1,v[2]);}
  if(!Number.isFinite(z0)||z1-z0<.1)return {error:'no explicit road-substance surface'};
  const samples=Array.from({length:19},(_,i)=>z0+(z1-z0)*(.025+(i+.371)*.95/19));
  const sections=samples.map(z=>sliceSurface(surface,z)),middle=sections[Math.floor(sections.length/2)];
  if(!middle.length||sections.some(s=>s.length!==middle.length))return {error:'longitudinal surface topology changes'};
  for(let i=0;i<middle.length;i++)for(const s of sections)if(Math.max(Math.abs(s[i][0]-middle[i][0]),Math.abs(s[i][1]-middle[i][1]))>.05)return {error:'nonconstant template transverse boundary'};
  const tracks=[];
  for(let sample=0;sample<samples.length;sample++)for(const band of sliceSurface(markings,samples[sample]).filter(b=>b[1]-b[0]>=.025&&b[1]-b[0]<=.4)){
    const center=(band[0]+band[1])/2;let track=tracks.find(t=>!t.sampleIds.has(sample)&&Math.abs(t.center-center)<.08);
    if(!track){track={center,values:[],sampleIds:new Set()};tracks.push(track);}track.values.push(band);track.sampleIds.add(sample);
  }
  const stable=tracks.filter(t=>t.sampleIds.size/samples.length>=.84).map(t=>({x:t.center,coverage:t.sampleIds.size/samples.length,width:t.values.reduce((n,b)=>n+b[1]-b[0],0)/t.values.length})).sort((a,b)=>a.x-b.x);
  const carriageways=middle.map(([min,max])=>{const bands=stable.filter(t=>t.x>=min-.01&&t.x<=max+.01);return {surface:[min,max],paintEdges:bands.length>=2&&bands.at(-1).x-bands[0].x>1.5?[bands[0],bands.at(-1)]:null,continuousBands:bands};});
  const markingBands=tracks.map(t=>({x:t.center,width:t.values.reduce((n,b)=>n+b[1]-b[0],0)/t.values.length,coverage:t.sampleIds.size/samples.length}));
  return {carriageways,markingBands,zRange:[z0,z1],sampleCount:samples.length,surfaceMaterials:[...new Set(surface.map(p=>p.materialPath))],markingMaterials:[...new Set(markings.map(p=>p.materialPath))]};
}

export function extractRoadBoundaries(output='output/road-boundaries',region=[-3000,-4000,-1000,-2000],options={}){
  fs.mkdirSync(output,{recursive:true});const roads=JSON.parse(fs.readFileSync('output/map/roads.json')),nodes=new Map(JSON.parse(fs.readFileSync('output/map/nodes.json')).map(n=>[n.uid,n]));
  const looks=loadRoadLooks('data/extracted/def/def/world'),roots=['data/extracted/base','data/extracted/base_share'],models=new Map(),cache=new Map(),sectors=new Map(),features=[],statuses=[];
  const selected=region===null?roads:roads.filter(r=>r.points.some(p=>p[0]>=region[0]&&p[0]<=region[2]&&p[2]>=region[1]&&p[2]<=region[3]));
  let surfaceEdges=0,paintEdgeCandidates=0,lineCandidates=0;
  for(const road of selected){const status={roadUid:road.uid,paintBoundaries:0,surfaceBoundaries:0,diagnostics:[]};statuses.push(status);
    const look=looks.get(decodeToken(BigInt('0x'+road.roadLook)));status.category=look?.category;
    if(!look||look.category!=='road'){status.diagnostics.push('not explicitly classified as road');continue;}
    if(!road.lengthValidated){status.diagnostics.push('road reference length check failed');continue;}
    if(!sectors.has(road.sector))sectors.set(road.sector,fs.readFileSync(path.join('data/extracted/base_map/map/europe',road.sector)));const b=sectors.get(road.sector),token=offset=>decodeToken(b.readBigUInt64LE(road.offset+offset));
    for(const o of [{model:look.templateRight,variant:token(85),look:token(157),mirror:1,height:b.readInt32LE(road.offset+241)/100,side:'right_template'},{model:look.templateLeft,variant:token(93),look:token(165),mirror:-1,height:b.readInt32LE(road.offset+245)/100,side:'left_template'}]){
      if(!o.model)continue;
      try{const key=[o.model,o.variant,o.look].join('|');if(!cache.has(key)){if(!models.has(o.model)){models.set(o.model,loadModel(roots,o.model));if(models.size>96)models.delete(models.keys().next().value);}const m=models.get(o.model).select(o.variant,o.look);if(m.variantFallback||m.lookFallback)throw new Error('model variant/look unresolved');cache.set(key,templateSections(m.pieces));}const profile=cache.get(key);if(profile.error)throw new Error(profile.error);
        const n=Math.max(8,Math.ceil(road.length/2));
        function add(x,kind,index,evidence){
          const roadOffset=look.roadOffset??0,worldLateralX=templateLateralPosition(x,o.mirror,roadOffset);
          const points=Array.from({length:n+1},(_,i)=>sweepPoint(road,nodes,i/n,worldLateralX,o.height));
          const id=[road.uid,o.side,index,kind,Math.round(x*10000)].join(':');const feature={id,roadUid:road.uid,kind,points,source:{...o,localX:x,roadOffset,worldLateralX,...evidence},quality:'candidate_not_game_validated',gameValidated:false};
          if(options.retainFeatures!==false)features.push(feature);try{options.onFeature?.(feature);}catch(e){e.mapSinkError=true;throw e;}
          if(kind==='paint_edge_candidate'){status.paintBoundaries++;paintEdgeCandidates++;}else if(kind==='road_surface_edge'){status.surfaceBoundaries++;surfaceEdges++;}else{status.lineCandidates=(status.lineCandidates??0)+1;lineCandidates++;}
        }
        profile.carriageways.forEach((c,i)=>{for(const x of c.surface)add(x,'road_surface_edge',i,{materials:profile.surfaceMaterials});if(c.paintEdges)for(const edge of c.paintEdges)add(edge.x,'paint_edge_candidate',i,{markWidth:edge.width,sectionCoverage:edge.coverage,materials:profile.markingMaterials,surfaceSpan:c.surface});else status.diagnostics.push(o.side+': no pair of stable narrow marking bands');});
        if(options.includeLines)profile.markingBands.forEach((band,i)=>add(band.x,'line',i,{markWidth:band.width,sectionCoverage:band.coverage,materials:profile.markingMaterials,pattern:'unknown_texture_alpha',geometryMeaning:'longitudinal marking support, not decoded visible paint pixels',role:'unclassified'}));
      }catch(e){if(e.mapSinkError)throw e;status.diagnostics.push(o.side+': '+e.message);}
    }
    if(!look.templateLeft&&!look.templateRight)status.diagnostics.push('legacy road: no source template; no guessed width emitted');
  }
  const report={map:'europe',region,roadRecordsExamined:selected.length,roadClassified:statuses.filter(s=>s.category==='road').length,roadsWithSurfaceEdges:statuses.filter(s=>s.surfaceBoundaries).length,roadsWithPaintEdgeCandidates:statuses.filter(s=>s.paintBoundaries).length,surfaceEdges,paintEdgeCandidates,lineCandidates,roadsWithLines:statuses.filter(s=>s.lineCandidates).length,gameValidated:false,roadsideHeightSampled:false,prefabBoundariesIncluded:false,statuses};
  if(options.retainFeatures!==false)fs.writeFileSync(output+'/boundaries.json',JSON.stringify(features));fs.writeFileSync(output+'/report.json',JSON.stringify(report,null,2));
  console.log(JSON.stringify({...report,statuses:undefined},null,2));return report;
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))extractRoadBoundaries(process.argv[2]);
