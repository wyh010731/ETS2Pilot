import json,time,math
from pathlib import Path
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.perception.route import RouteReceiver
from ets2pilot.control.navigation import build_plan,relevant_chain
r=RouteReceiver();e=EgoReceiver()
try:
 for _ in range(30):
  ego=e.poll();route=r.poll(ego)
  if route.live and route.tasks:break
  time.sleep(.1)
 result={'message':route.message,'nodes':len(route.tasks)}
 if route.tasks:
  p=build_plan('map/map.sqlite',[x[0] for x in route.tasks],ego);chain,msg=relevant_chain(p,ego,True);gaps=[]
  for a,b in zip(chain,chain[1:]):
   if p['successors'].get(a)!=b:
    pa,pb=p['geometry'][a],p['geometry'][b];u=(pa[-1][0]-pa[-2][0],pa[-1][2]-pa[-2][2]);v=(pb[1][0]-pb[0][0],pb[1][2]-pb[0][2]);dx,dz=pb[0][0]-pa[-1][0],pb[0][2]-pa[-1][2];gaps.append(dict(source=a,target=b,start=pa[-1],end=pb[0],gap=math.dist(pa[-1],pb[0]),forward=(dx*u[0]+dz*u[1])/math.hypot(*u),lateral=abs(dx*u[1]-dz*u[0])/math.hypot(*u),cosine=sum(x*y for x,y in zip(u,v))/(math.hypot(*u)*math.hypot(*v))))
  result.update(segments=len(chain),generated=len(p.get('generated',())),reachable=len(p['destination_reachable']),connector=p.get('connector_message'),selection=msg,gaps=gaps,tasks=route.tasks)
 Path('output/perception/current-navigation-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='tasks'},ensure_ascii=True))
finally:r.close();e.close()
