"""Read-only console acceptance sampling; no control imports or commands."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import time
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.perception.receiver import PerceptionReceiver

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=float,default=10)
    args=parser.parse_args();ego=EgoReceiver();receiver=PerceptionReceiver()
    output=Path(__file__).resolve().parents[2]/'output/perception/live-check.json'
    frames=set();maximum=0;last=None;started=time.monotonic()
    try:
        while time.monotonic()-started<max(.1,args.seconds):
            last=receiver.poll(ego.poll())
            if last.status=='live':frames.add(last.frame);maximum=max(maximum,len(last.actors))
            time.sleep(.1)
        report=dict(live_frames_observed=len(frames),maximum_objects=maximum,
            verified_stream=len(frames)>1,verified_objects=len(frames)>1 and maximum>0,
            note='Stream/object presence only; does not verify spatial alignment',last=asdict(last))
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in report.items() if k!='last'},ensure_ascii=True))
        print(last.message)
        return 0 if report['verified_stream'] else 1
    finally:receiver.close();ego.close()

if __name__=='__main__':raise SystemExit(main())
