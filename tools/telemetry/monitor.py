"""Console monitor: python -m tools.telemetry.monitor [--seconds 10]."""
import argparse
import time
import sys
from ets2pilot.telemetry.receiver import EgoReceiver

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser=argparse.ArgumentParser(description='ETS2 只读 Ego 状态监视器')
    parser.add_argument('--seconds',type=float,default=0,help='0: until Ctrl+C')
    args=parser.parse_args()
    receiver=EgoReceiver(); started=time.monotonic()
    try:
        while args.seconds<=0 or time.monotonic()-started<args.seconds:
            s=receiver.poll()
            position=f'XYZ=({s.x:.2f}, {s.y:.2f}, {s.z:.2f}) heading={s.heading*360:.1f}deg' if s.pose_valid else 'pose unavailable'
            speed=f'{s.speed_mps:.3f}m/s' if s.usable and s.speed_mps is not None else '--'
            print(f'{s.status}: {position} speed={speed} frame={s.frame} age={s.age_seconds:.2f}s; {s.message}',flush=True)
            time.sleep(.2)
    except KeyboardInterrupt:
        pass
    finally:
        receiver.close()

if __name__=='__main__': main()
