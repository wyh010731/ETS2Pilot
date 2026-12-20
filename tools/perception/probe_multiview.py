"""Capture evidence for the temporary multiview experiment; never changes game camera/input."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import time
from PySide6.QtGui import QImage
from ets2pilot.telemetry.receiver import EgoReceiver
from ets2pilot.perception.camera import CameraReceiver
from ets2pilot.perception.capture import WindowCapture

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--label',choices=('cockpit','exterior','side','restored'),required=True)
    parser.add_argument('--seconds',type=float,default=3.)
    args=parser.parse_args()
    output=Path(__file__).resolve().parents[2]/'output/camera/multiview-experiment'
    output.mkdir(parents=True,exist_ok=True)
    receiver=EgoReceiver();metadata=CameraReceiver();capture=WindowCapture()
    try:
        ego=receiver.poll()
        if not ego.producer_pid:raise RuntimeError('Need a running game and telemetry producer')
        capture.start(ego.producer_pid)
        until=time.monotonic()+max(.5,args.seconds)
        while time.monotonic()<until:
            time.sleep(.1)
            frame,error=capture.latest()
            if error:raise RuntimeError(error)
        frame,error=capture.latest()
        if frame is None or time.monotonic()-frame.received>1:raise RuntimeError('No fresh game image')
        image=QImage(frame.pixels,frame.width,frame.height,frame.width*4,QImage.Format.Format_RGB32)
        if not image.save(str(output/(args.label+'.png'))):raise RuntimeError('PNG save failed')
        camera=metadata.poll(ego.producer_pid)
        report=dict(label=args.label,game_pid=ego.producer_pid,frames=frame.sequence,
            width=frame.width,height=frame.height,ego=asdict(receiver.poll()),
            camera=asdict(camera) if camera else None,
            note='Current game output; compare both viewports visually. No camera or vehicle commands sent.')
        (output/(args.label+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(label=args.label,frames=frame.sequence,width=frame.width,height=frame.height)))
    finally:capture.stop();metadata.close();receiver.close()

if __name__=='__main__':main()
