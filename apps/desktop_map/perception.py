"""Live traffic overlay, independent of static map tile rendering and control."""
import math
from PySide6.QtCore import QPointF,QRectF
from PySide6.QtGui import QColor,QPen,QPolygonF
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QCheckBox,QTableWidget,QTableWidgetItem,QHeaderView
from ets2pilot.perception.receiver import Scene

COLORS={'vehicle':'#ff9866','trailer':'#ffc078','parked':'#90a4ae','light':'#e9e285','gate':'#e79cdd'}
NAMES={'vehicle':'车辆','trailer':'挂车','parked':'停放车辆','light':'信号灯','gate':'道闸'}
LIGHTS={0:'关闭',1:'黄→红',2:'红',4:'黄→绿',8:'绿',32:'闪黄'}
GATES={0:'关闭中',1:'已关闭',2:'开启中',3:'已开启'}

def detail(actor):
    if actor.kind=='light':return LIGHTS.get(actor.state,f'未知 {actor.state}')
    if actor.kind=='gate':return GATES.get(actor.state,f'未知 {actor.state}')
    return f'{actor.speed*3.6:.1f} km/h' if actor.speed is not None else '—'

class PerceptionPanel(QWidget):
    def __init__(self,canvas):
        super().__init__();self.canvas=canvas;self.scene=Scene();self.rows=[]
        layout=QVBoxLayout(self)
        self.status=QLabel(self.scene.message);self.status.setWordWrap(True);layout.addWidget(self.status)
        self.checks={}
        for kind,label in [('vehicle','车辆与挂车（橙）'),('parked','停放车辆（灰蓝）'),('light','信号灯（按灯色）'),('gate','道闸（紫）')]:
            check=QCheckBox(label);check.setChecked(True);check.toggled.connect(canvas.update)
            layout.addWidget(check);self.checks[kind]=check
        self.labels=QCheckBox('显示目标编号与速度 / 状态');self.labels.setChecked(True)
        self.labels.toggled.connect(canvas.update);layout.addWidget(self.labels)
        self.table=QTableWidget(0,3);self.table.setHorizontalHeaderLabels(['目标','距离','速度 / 状态'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self.locate);layout.addWidget(self.table)
        note=QLabel('双击目标定位。放大至局部可看车身轮廓与朝向。\n数据由游戏内部对象读取，不是摄像头检测；每类上游最多 40 项，挂车另计。\n暂停、断流时隐藏目标；当前不使用这些数据控车。')
        note.setWordWrap(True);layout.addWidget(note)

    def enabled(self,actor):
        return self.checks['vehicle' if actor.kind=='trailer' else actor.kind].isChecked()

    def update_scene(self,scene,ego):
        self.scene=scene
        self.status.setText(f'{scene.message}\n目标 {len(scene.actors)} · 帧 {scene.frame} · 延迟 {scene.age_ms} ms · 异常条目 {scene.rejected}')
        self.rows=sorted(scene.actors,key=lambda a:math.hypot(a.x-(ego.x or 0),a.z-(ego.z or 0)))
        self.table.setRowCount(len(self.rows))
        for i,a in enumerate(self.rows):
            distance=math.hypot(a.x-ego.x,a.z-ego.z)
            for j,text in enumerate((NAMES[a.kind]+' '+a.id.split(':',1)[1],f'{distance:.0f} m',detail(a))):
                item=QTableWidgetItem(text)
                item.setToolTip(f'{a.id}\n世界坐标 {a.x:.2f}, {a.y:.2f}, {a.z:.2f}\n尺寸 {a.width:.2f} × {a.height:.2f} × {a.length:.2f} m'+(f'\n状态计时 {a.remaining:.1f} s' if a.remaining is not None else ''))
                self.table.setItem(i,j,item)
        self.canvas.update()

    def locate(self,row,_column):
        if row>=len(self.rows):return
        actor=self.rows[row];self.canvas.cx=actor.x;self.canvas.cz=actor.z
        self.canvas.scale=max(.8,self.canvas.scale)
        self.canvas.owner.follow_ego.setChecked(False)
        self.canvas.changed.emit();self.canvas.update()

def draw_perception(painter,panel,cx,cz,scale,width,height):
    if panel.scene.status!='live':return
    painter.save();painter.resetTransform()
    label_rects=[]
    def screen(x,z):return QPointF(width/2+(x-cx)*scale,height/2+(z-cz)*scale)
    for actor in panel.scene.actors:
        if not panel.enabled(actor):continue
        point=screen(actor.x,actor.z)
        if not -150<point.x()<width+150 or not -150<point.y()<height+150:continue
        color=COLORS[actor.kind]
        if actor.kind=='light':color={2:'#ff5555',8:'#55ee88',1:'#ffdb55',4:'#ffdb55',32:'#ffdb55',0:'#88939b'}.get(actor.state,color)
        painter.setPen(QPen(QColor(color),1.8));fill=QColor(color);fill.setAlpha(55);painter.setBrush(fill)
        if actor.kind in ('light','gate'):
            painter.drawEllipse(point,5,5)
        elif actor.length*scale>=5:
            painter.drawPolygon(QPolygonF([screen(x,z) for x,z in actor.corners()]))
            dx,dz=actor.rotate(0,-actor.length/2)
            painter.drawLine(point,screen(actor.x+dx,actor.z+dz))
        else:painter.drawEllipse(point,2.5,2.5)
        if panel.labels.isChecked() and scale>=.3:
            label=actor.id.split(':',1)[1]+' '+detail(actor)
            position=point+QPointF(7,-7)
            rect=QRectF(painter.fontMetrics().boundingRect(label)).translated(position).adjusted(-2,-2,2,2)
            if not any(rect.intersects(other) for other in label_rects):
                painter.drawText(position,label);label_rects.append(rect)
    painter.restore()
