"""Offscreen live-overlay checks; uses synthetic states, never calls them game validation."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import sys
import time
from pathlib import Path
from dataclasses import replace
from PySide6.QtWidgets import QApplication
from apps.desktop_map.viewer import MapWindow,ROOT,configure_fonts
from ets2pilot.telemetry.protocol import EgoState
app=QApplication([]); configure_fonts(app)
w=MapWindow(ROOT/'map/map.sqlite'); w.show()
try:
    w.ego_timer.stop(); w.ego_service.close()
    w.perception_timer.stop(); w.perception_receiver.close()
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        app.processEvents()
        if w.raster is not None and not w.jobs and not w.load_timer.isActive(): break
        time.sleep(.01)
    assert w.raster is not None and not w.errors
    s=EgoState(status='driving',message='合成测试 Ego',session=7,frame=1,x=-2000.,y=30.,z=-3100.,heading=.25,speed_mps=10.,pose_valid=True,pose_fresh=True)
    w.apply_ego(s); app.processEvents()
    assert len(w.ego_overlay.trail)==1
    first=w.canvas.grab().toImage()
    w.apply_ego(replace(s,frame=2,x=-1990.)); assert len(w.ego_overlay.trail)==2
    w.apply_ego(replace(s,status='paused',frame=3)); assert len(w.ego_overlay.trail)==2
    paused=w.canvas.grab().toImage(); assert first!=paused
    w.apply_ego(replace(s,status='stale')); assert not w.ego_overlay.state.usable
    w.apply_ego(replace(s,session=99,frame=1)); assert len(w.ego_overlay.trail)==1
    w.apply_ego(replace(s,session=99,frame=2,x=3000.)); assert len(w.ego_overlay.trail)==1
    w.follow_ego.setChecked(True); w.apply_ego(s)
    assert (w.canvas.cx,w.canvas.cz)==(s.x,s.z)
    w.canvas.grab().save(str(ROOT/'output/desktop-map/ego-overlay-synthetic.png'))
    w.grab().save(str(ROOT/'output/desktop-map/ego-window-synthetic.png'))
    from ets2pilot.perception.receiver import Scene,Actor
    actors=(Actor('vehicle:fixture-1','vehicle',s.x+5,s.y,s.z-12,1,0,0,0,2.5,3,8,8),
            Actor('parked:fixture-2','parked',s.x-8,s.y,s.z+6,1,0,0,0,2,2,5),
            Actor('signal:fixture-3','light',s.x+9,s.y,s.z-25,1,0,0,0,state=2,remaining=8))
    w.perception_panel.update_scene(Scene('live','合成目标测试，非游戏实测',actors,1),s)
    w.canvas.scale=5
    w.sidebar.setCurrentWidget(w.perception_panel)
    w.schedule()
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
        app.processEvents()
        if not w.jobs and not w.load_timer.isActive():break
        time.sleep(.01)
    assert w.perception_panel.table.rowCount()==3
    w.grab().save(str(ROOT/'output/desktop-map/perception-synthetic.png'))
    assert w.ego_service.thread.is_alive() is False
    print('PASS: live/paused/stale marker; bounded trail; teleport/session reset; follow; clean receiver shutdown')
finally: w.close(); app.processEvents()
