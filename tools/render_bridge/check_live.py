"""Explicit short live render separation test. No vehicle or keyboard commands."""
from dataclasses import asdict
from pathlib import Path
import json,time
from PySide6.QtGui import QImage
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.perception.render_capture import RenderCapture
from ets2pilot.perception.capture import WindowCapture

def main():
    ego_receiver=EgoReceiver();render=RenderCapture();window=WindowCapture()
    output=Path(__file__).resolve().parents[2]/'output/render';output.mkdir(parents=True,exist_ok=True)
    report={'verified':False,'note':'Image stream validation; visual checking still required; no calibrated sensor pose'}
    try:
        ego=ego_receiver.poll()
        if not ego.usable:raise RuntimeError('Need live driving scene')
        if abs(ego.speed_mps or 0)>.1:raise RuntimeError('Keep vehicle stationary for display experiment')
        render.start(ego.producer_pid);window.start(ego.producer_pid)
        frames=set();last=None;until=time.monotonic()+5
        while time.monotonic()<until:
            frame,error=render.latest()
            if error:raise RuntimeError(error)
            if frame:last=frame;frames.add(frame.sequence)
            time.sleep(.03)
        if last is None:raise RuntimeError('No native sensor frame received')
        def save(frame,name):
            image=QImage(frame.pixels,frame.width,frame.height,frame.width*4,QImage.Format.Format_RGB32)
            if not image.save(str(output/name)):raise RuntimeError('Failed to save image')
        save(last,'native-front.png')
        display,error=window.latest()
        if display:save(display,'game-display.png')
        report.update(verified=len(frames)>3,native_frames=len(frames),width=last.width,height=last.height,game_pid=ego.producer_pid,ego=asdict(ego))
        print(json.dumps({k:v for k,v in report.items() if k!='ego'},ensure_ascii=True))
    except Exception as error:
        report['error']=str(error);print(str(error));raise
    finally:
        render.stop();window.stop();ego_receiver.close()
        (output/'live-check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
