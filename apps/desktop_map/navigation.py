"""Navigation node overlay. Node chords are not a lane-level control path."""
import time
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QCheckBox,QPushButton
from PySide6.QtGui import QPainterPath,QPen,QColor
from ets2pilot.perception.route import RouteReceiver
from ets2pilot.control.navigation import build_plan,relevant_chain

class NavigationPanel(QWidget):
    def __init__(self,filename,canvas):
        super().__init__();self.filename=filename;self.canvas=canvas;self.receiver=RouteReceiver()
        self.pool=ThreadPoolExecutor(max_workers=1);self.future=None;self.key=();self.nodes={};self.path=QPainterPath();self.valid=False;self.plan=None;self.plan_key=()
        self.last_live=0.;self.build_error='';self.rendered_plan=None;self.selected=();self.selection_message='';self.cached_path=QPainterPath()
        layout=QVBoxLayout(self);self.show_route=QCheckBox('显示全程导航轨迹');self.show_route.setChecked(True)
        self.show_route.toggled.connect(canvas.update);layout.addWidget(self.show_route)
        self.status=QLabel('等待导航');self.status.setWordWrap(True);layout.addWidget(self.status)
        replan=QPushButton('从自车位置重新规划');replan.clicked.connect(self.replan);layout.addWidget(replan)
        note=QLabel('紫色为导航关联的黄色/蓝色轨迹；控制仍从自车车道出发，仅沿有向连接选择导航分支。歧义分支不强行选择。');note.setWordWrap(True);layout.addWidget(note);layout.addStretch()
    def poll(self,ego):
        route=self.receiver.poll(ego)
        if not route.live:
            # A seqlock collision is not route cancellation. Keep a short, bounded
            # last-good snapshot; never erase the key or suppress its rebuild.
            self.valid=(route.message=='导航正在更新' and time.monotonic()-self.last_live<.3 and ego.usable and time.monotonic()-ego.received_monotonic<.25)
            self.status.setText(route.message);self.canvas.update();return
        self.last_live=time.monotonic()
        key=tuple(uid for uid,_,_ in route.tasks)
        self.valid=route.live and bool(key)
        if self.future is not None and self.future.done():
            try:
                result=self.future.result()
                if self.future_key==key:self.plan=result;self.plan_key=key;self.nodes=result['nodes']
            except Exception as error:self.nodes={};self.plan=None;self.build_error=str(error)
            self.future=None
        if key!=self.key:
            self.key=key;self.path=QPainterPath();self.plan=None;self.attempted=None;self.build_error=''
        if key and self.future is None and self.plan is None and getattr(self,'attempted',None)!=key:
            self.attempted=key;self.future_key=key;self.future=self.pool.submit(build_plan,self.filename,key,ego)
        self.path=QPainterPath();connected=False;matched=0
        for uid in key:
            point=self.nodes.get(f'{uid:016x}')
            if point is None:connected=False;continue
            matched+=1
            if connected:self.path.lineTo(point[0],point[2])
            else:self.path.moveTo(point[0],point[2])
            connected=True
        text=route.message
        if key:text+=f'\n节点 {len(key)} · 地图关联 {matched}\n剩余距离 {route.tasks[0][1]/1000:.1f} km · 剩余游戏时间 {route.tasks[0][2]/60:.0f} 分钟'
        if self.future is not None:text+='\n正在后台关联道路与路口…'
        if self.build_error:text+='\n关联失败：'+self.build_error
        if self.plan and self.valid:
            if self.rendered_plan is not self.plan:
                self.rendered_plan=self.plan;self.cached_path=QPainterPath()
                self.selected,self.selection_message=relevant_chain(self.plan,ego,display_full=True)
                for identity in self.selected:
                    points=self.plan['geometry'][identity]
                    self.cached_path.moveTo(points[0][0],points[0][2])
                    for p in points[1:]:self.cached_path.lineTo(p[0],p[2])
            self.path=self.cached_path
            selected,selection_message=self.selected,self.selection_message
            text+=f"\n候选车道 {len(self.plan['lanes'])} · 全程显示轨迹 {len(selected)}\n{selection_message}"
            text+='\n'+self.plan.get('connector_message','')
            text+=f"\nB样条候选补接 {len(self.plan.get('generated',()))} 段（已筛除轮廓交叉；边界/规则未验收）"
        self.status.setText(text);self.canvas.update()
    def draw(self,painter):
        if self.valid and self.show_route.isChecked():
            painter.save();pen=QPen(QColor('#d88cff'),4);pen.setCosmetic(True);painter.setPen(pen);painter.drawPath(self.path);painter.restore()
    def close_receiver(self):self.receiver.close();self.pool.shutdown(wait=False,cancel_futures=True)
    def replan(self):
        if self.future is not None and not self.future.done():return
        self.plan=None;self.attempted=None;self.valid=False;self.status.setText('准备从自车位置重新规划')
