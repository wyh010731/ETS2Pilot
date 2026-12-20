"""Live neutral-only acceptance check for background SDK input; never sends nonzero axes/buttons."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.telemetry.control import ControlWriter,ControlCommand,ControlFeedbackReader
from ets2pilot.telemetry.game_window import GameWindow

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--wait',type=float,default=90)
    parser.add_argument('--notify',action='store_true')
    args=parser.parse_args();sys.stdout.reconfigure(encoding='utf-8')
    receiver=EgoReceiver(); feedback=ControlFeedbackReader();game=GameWindow()
    notified=False; game_pid=0
    result={'verified':False,'nonzero_actions_sent':False,'samples':[]}
    path=Path(__file__).resolve().parents[2]/'output/telemetry/background-verification.json'
    try:
        deadline=time.monotonic()+args.wait
        while True:
            ego=receiver.poll(); ack=feedback.read()
            if ego.usable and game.foreground_pid()!=ego.producer_pid and ack and ack['pid']==ego.producer_pid:break
            if time.monotonic()>deadline:raise RuntimeError('Need live driving Ego with another application in foreground')
            time.sleep(.2)

        result['before']=dict(foreground_pid=game.foreground_pid(),game_pid=ego.producer_pid,feedback=ack)
        game_pid=ego.producer_pid
        with ControlWriter() as writer:
            until=time.monotonic()+2.
            while time.monotonic()<until:
                ego=receiver.poll()
                if game.foreground_pid()==ego.producer_pid:raise RuntimeError('Game became foreground; this is not a background pass')
                writer.send(ControlCommand(),ego)
                if args.notify and not notified and time.monotonic()>until-1.7:
                    notified=game.notify_active(ego.producer_pid,True)
                ack=feedback.read()
                sample=dict(foreground_pid=game.foreground_pid(),frame=ego.frame,feedback=ack)
                result['samples'].append(sample)
                time.sleep(1/30)
            accepted=[sample for sample in result['samples'] if sample['feedback'] and sample['feedback']['reason']==0
                and sample['feedback']['writer_session']==writer.session and sample['feedback']['age_ms']<=250
                and not (sample['feedback'].get('features',0)&256)]
            result['verified']=len(accepted)>=5 and accepted[-1]['feedback']['frames']>accepted[0]['feedback']['frames']
            if not result['verified']:raise RuntimeError('No sustained matching background Input SDK callbacks')
        print('PASS: actual Input SDK callbacks accepted neutral commands while the game stayed in the background; no vehicle actions sent')
        return 0
    except (OSError,RuntimeError) as error:
        result['error']=str(error);print('NOT VERIFIED: '+str(error));return 1
    finally:
        if notified and game.foreground_pid()!=game_pid:game.notify_active(game_pid,False)
        receiver.close();feedback.close()
        path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':raise SystemExit(main())
