"""Read-only live trace of Python commands, native acknowledgements and actual Ego."""
import argparse
import ctypes
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time
from ets2pilot.telemetry.control import NAME,SIZE,LAYOUT,ControlFeedbackReader
from ets2pilot.telemetry.receiver import EgoReceiver,MappingReader
from ets2pilot.telemetry.game_window import GameWindow

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--seconds',type=float,default=120)
    args=parser.parse_args(); sys.stdout.reconfigure(encoding='utf-8')
    receiver=EgoReceiver(); feedback=ControlFeedbackReader(); memory=MappingReader(NAME,size=SIZE)
    path=Path(__file__).resolve().parents[2]/'log/telemetry/control-diagnosis.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    started=time.monotonic(); count=0; game=GameWindow()
    try:
        with path.open('w',encoding='utf-8') as output:
            while time.monotonic()-started<args.seconds:
                record={'elapsed':round(time.monotonic()-started,3),'foreground_pid':game.foreground_pid()}
                try:
                    ego=receiver.poll(); values=asdict(ego)
                    record['ego']={k:values[k] for k in ('status','frame','session','time_epoch','engine_enabled','parking_brake','gear','effective_throttle','effective_steering','effective_brake','speed_mps')}
                    record['feedback']=feedback.read()
                    if memory.open():
                        v=LAYOUT.unpack(ctypes.string_at(memory.address,SIZE))
                        record['command']={'sequence':v[3],'writer':v[4],'ego_session':v[5],'epoch':v[6],'deadline':v[7],'enabled':v[9],'axes':v[10:13],'buttons':v[14],'background':bool(v[15])}
                except (OSError,RuntimeError) as error: record['error']=str(error)
                output.write(json.dumps(record,ensure_ascii=False)+'\n'); output.flush()
                if count%10==0 or record.get('command',{}).get('enabled'):
                    print(json.dumps(record,ensure_ascii=False),flush=True)
                count+=1; time.sleep(.1)
    finally: receiver.close(); feedback.close(); memory.close()
    print('Trace saved: '+str(path))

if __name__=='__main__': main()
