"""Read-only vehicle identification samples; never creates a control writer."""
import argparse,json,time
from pathlib import Path
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.telemetry.vehicle import VehicleReceiver,equivalent_curvature

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=float,default=15.)
    args=parser.parse_args();ego_reader=EgoReceiver();receiver=VehicleReceiver()
    output=Path(__file__).resolve().parents[2]/'log/telemetry/vehicle-identification.jsonl'
    output.parent.mkdir(parents=True, exist_ok=True)
    frames=set();moving=0;last_error='';started=time.monotonic()
    try:
        with output.open('w',encoding='utf-8') as stream:
            while time.monotonic()-started<max(.1,min(300,args.seconds)):
                ego=ego_reader.poll();data,error=receiver.poll(ego)
                if data and (data['session'],data['frame']) not in frames:
                    frames.add((data['session'],data['frame']));estimate=equivalent_curvature(data['wheels'])
                    dynamic=bool(ego.speed_mps is not None and ego.speed_mps>2 and data['angular_rad_s'])
                    moving+=int(dynamic)
                    stream.write(json.dumps(dict(time=time.monotonic(),simulation_us=ego.simulation_us,vehicle=data,estimate=estimate,speed=ego.speed_mps,effective_steering=ego.effective_steering,observed_curvature=data['angular_rad_s'][1]/ego.speed_mps if dynamic else None))+'\n')
                elif error:last_error=error
                time.sleep(.02)
        print(json.dumps(dict(samples=len(frames),moving_samples=moving,last_error=last_error,path=str(output)),ensure_ascii=True))
    finally:receiver.close();ego_reader.close()

if __name__=='__main__':main()
