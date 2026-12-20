"""Ego display state, bounded history and Qt overlay; no telemetry IO here."""
from collections import deque
import math
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPainterPath, QPen
from ets2pilot.telemetry.protocol import EgoState

class EgoOverlay:
    def __init__(self):
        self.state=EgoState()
        self.trail=deque(maxlen=2000)
        self.key=None

    def update(self,state):
        self.state=state
        key=(state.session,state.time_epoch,state.frame)
        if not state.usable or key==self.key:
            return
        if self.key is not None and key[:2]!=self.key[:2]:
            self.trail.clear()
        point=(state.x,state.z)
        distance=math.dist(self.trail[-1],point) if self.trail else 1.
        if distance>500:
            self.trail.clear()
        if distance>=.1:
            self.trail.append(point)
        self.key=key

    def description(self):
        state=self.state
        speed=f'{state.speed_mps*3.6:.1f} km/h' if state.usable and state.speed_mps is not None else '速度不可用'
        position=f'X={state.x:.2f} Y={state.y:.2f} Z={state.z:.2f}' if state.pose_valid else '位置不可用'
        heading=f'朝向 {state.heading*360:.1f}°' if state.heading is not None else ''
        return f'{state.message}\n{speed} · {heading}\n{position}\n帧 {state.frame} · 观测跳帧 {state.skipped_frames}'


def draw_ego(painter,overlay,cx,cz,scale,width,height,vehicle=None):
    """Draw trail in world coordinates, then a fixed pixel-size heading marker."""
    if overlay.trail:
        trail=QPainterPath()
        for i,(x,z) in enumerate(overlay.trail):
            if i: trail.lineTo(x,z)
            else: trail.moveTo(x,z)
        pen=QPen(QColor('#63dfaa'),2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawPath(trail)
    ego=overlay.state
    if vehicle and ego.usable and vehicle['session']==ego.session and vehicle['pid']==ego.producer_pid:
        # SDK wheel positions and world placement use the vehicle coordinate frame.
        angle=ego.heading*math.tau;c,s=math.cos(angle),math.sin(angle)
        pen=QPen(QColor('#7bddeb'),2);pen.setCosmetic(True);painter.setPen(pen)
        for wheel in vehicle['wheels']:
            if wheel['valid']&1:
                x=ego.x+c*wheel['x']+s*wheel['z'];z=ego.z-s*wheel['x']+c*wheel['z']
                painter.drawLine(QPointF(x-.18*c,z+.18*s),QPointF(x+.18*c,z-.18*s))
    painter.resetTransform()
    if ego.pose_valid and ego.forward is not None:
        x=(ego.x-cx)*scale+width/2
        z=(ego.z-cz)*scale+height/2
        dx,dz=ego.forward
        marker=QPainterPath()
        marker.moveTo(x+dx*14,z+dz*14)
        marker.lineTo(x-dx*9-dz*8,z-dz*9+dx*8)
        marker.lineTo(x-dx*5,z-dz*5)
        marker.lineTo(x-dx*9+dz*8,z-dz*9-dx*8)
        marker.closeSubpath()
        color=QColor('#63efaa' if ego.usable else '#efbb59' if ego.status=='paused' else '#909da9')
        painter.setPen(QPen(QColor('#111c28'),2))
        painter.setBrush(color)
        painter.drawPath(marker)
        painter.setPen(color)
        painter.drawLine(QPointF(x-4,z),QPointF(x+4,z));painter.drawLine(QPointF(x,z-4),QPointF(x,z+4))
        painter.drawText(QPointF(x+18,z-10),'Ego 原点 · '+ego.status)
