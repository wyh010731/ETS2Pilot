import json,time,math
from pathlib import Path
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.telemetry.vehicle import VehicleReceiver
from ets2pilot.control.tracking import project
from ets2pilot.mapdata import database
r=EgoReceiver();v=VehicleReceiver()
try:
 for _ in range(20):
  e=r.poll();vehicle,error=v.poll(e)
  if e.usable and vehicle:break
  time.sleep(.05)
 result={'ego':{'x':e.x,'y':e.y,'z':e.z,'heading':e.heading,'speed':e.speed_mps,'age':time.monotonic()-e.received_monotonic},'vehicle_error':error}
 if e.usable:
  with database.connect('map/map.sqlite') as db:
   matches=[]
   for row in database.spatial_rows(db,(e.x-20,e.z-20,e.x+20,e.z+20)):
    if row['kind'] not in database.NAVIGATION:continue
    p=project(json.loads(row['geometry_json']),e.x,e.y,e.z,e.forward)
    if p:matches.append({'id':row['id'],'gap':p[0],'height_delta':e.y-p[5],'heading_degrees':math.degrees(math.acos(min(1,p[7])))})
   result['candidates']=sorted(matches,key=lambda p:p['gap'])[:6]
 Path('output/telemetry/localization-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=True))
finally:r.close();v.close()
