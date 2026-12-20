"""Native Python map viewer: SQLite RTree -> worker-built paths -> batched paint."""
from __future__ import annotations
import argparse
from collections import OrderedDict
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
import time
import traceback
import hashlib
import sqlite3
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Qt, QTimer, QRectF, QEvent
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform, QFont, QFontDatabase
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QScrollArea, QTabWidget, QSplitter, QLabel, QCheckBox, QPushButton, QLineEdit, QPlainTextEdit, QFileDialog, QMessageBox)
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from ets2pilot.mapdata import database
from ets2pilot.telemetry.receiver import EgoReceiverService
from apps.desktop_map.ego import EgoOverlay, draw_ego
from apps.desktop_map.control_panel import ControlPanel
from ets2pilot.perception.receiver import PerceptionReceiver
from apps.desktop_map.navigation import NavigationPanel
from apps.desktop_map.vehicle_panel import VehiclePanel
from apps.desktop_map.perception import PerceptionPanel,draw_perception
from apps.desktop_map.camera_panel import CameraPanel,VideoView
from apps.desktop_map.lateral_panel import LateralPanel
CELL = 2000
COLORS = {'road_candidate':'#eab95d', 'prefab_navigation':'#54bbd4',
          'paint_edge_candidate':'#f4efdf', 'road_surface_edge':'#5897c9',
          'line':'#ba94d5', 'line_outline':'#ba94d5',
          'physical_boundary':'#ff8648','crossable_marking':'#f8f8e8',
          'road_reference':'#465e76','road_reference_missing':'#c97583'}

def configure_fonts(app):
    # Explicit loading also works in Qt's offscreen test backend, whose Windows
    # system font fallback can otherwise render Chinese as empty squares.
    for filename in ('C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/msyh.ttf','C:/Windows/Fonts/simhei.ttf'):
        if Path(filename).is_file():
            font_id=QFontDatabase.addApplicationFont(filename)
            families=QFontDatabase.applicationFontFamilies(font_id)
            if families:
                app.setFont(QFont(families[0],10))
                return families[0]
    return app.font().family()

class Signals(QObject):
    done = Signal(object, object, object)

class Job(QRunnable):
    def __init__(self, key, fn):
        super().__init__()
        self.key, self.fn, self.signals = key, fn, Signals()
    def run(self):
        try:
            self.signals.done.emit(self.key, self.fn(), None)
        except Exception:
            self.signals.done.emit(self.key, None, traceback.format_exc())

@dataclass
class Tile:
    paths: dict
    arrows: dict
    count: int
    points: int
    seconds: float

def direction_markers(points,spacing=25.):
    """Arc-length markers in point order; skip zero-length XZ segments."""
    segments=[]
    total=0.
    for a,b in zip(points,points[1:]):
        dx,dz=b[0]-a[0],b[2]-a[2]
        length=math.hypot(dx,dz)
        if length>1e-8:
            segments.append((total,length,a,dx/length,dz/length))
            total+=length
    if total<1 or spacing<=0:
        return []
    midpoint=total/2
    targets=[(midpoint,0)]
    for index in range(1,math.ceil(total/2/spacing)+1):
        for sign in (-1,1):
            target=midpoint+sign*index*spacing
            if 8<target<total-8:
                targets.append((target,sign*index))
    markers=[]
    segment_index=0
    for target,index in sorted(targets):
        while segment_index+1<len(segments) and target>segments[segment_index][0]+segments[segment_index][1]:
            segment_index+=1
        start,length,a,dx,dz=segments[segment_index]
        markers.append((a[0]+(target-start)*dx,a[2]+(target-start)*dz,dx,dz,index,total))
    return markers

def make_tile(filename, key, reference_cache=None):
    started = time.perf_counter()
    x0, z0 = key[0]*CELL, key[1]*CELL
    paths, arrows, count, point_count = {}, {}, 0, 0
    with database.connect(filename) as db:
        for row in database.spatial_rows(db, (x0,z0,x0+CELL,z0+CELL),reference_cache=reference_cache):
            points = json.loads(row['geometry_json'])
            if len(points) < 2:
                continue
            count += 1
            point_count += len(points)
            path = paths.setdefault(row['kind'], QPainterPath())
            path.moveTo(points[0][0]-x0, points[0][2]-z0)
            for p in points[1:]:
                path.lineTo(p[0]-x0, p[2]-z0)
            if row['kind'] in database.NAVIGATION:
                arrows.setdefault(row['kind'],[]).extend((x-x0,z-z0,dx,dz,index,total)
                    for x,z,dx,dz,index,total in direction_markers(points))
    return Tile(paths,arrows,count,point_count,time.perf_counter()-started)

def render_image(width,height,pixel_ratio):
    if width<1 or height<1 or pixel_ratio<=0:
        raise ValueError('Invalid viewport resolution')
    image=QImage(math.ceil(width*pixel_ratio),math.ceil(height*pixel_ratio),QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(pixel_ratio)
    image.fill(QColor('#111c28'))
    return image

def rasterize_view(tiles,cx,cz,scale,width,height,kinds,show_directions=True,pixel_ratio=1.):
    """Worker-only vector rendering; the GUI only translates/scales this image."""
    image=render_image(width,height,pixel_ratio)
    painter=QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
    painter.setTransform(QTransform(scale,0,0,scale,width/2-cx*scale,height/2-cz*scale))
    arrow_cells=set()
    for key,tile in tiles:
        painter.save()
        painter.translate(key[0]*CELL,key[1]*CELL)
        painter.setClipRect(QRectF(0,0,CELL,CELL))
        for kind in ('road_reference','road_reference_missing','prefab_navigation','road_candidate','road_surface_edge','paint_edge_candidate','line','line_outline','crossable_marking','physical_boundary'):
            if kind in kinds and kind in tile.paths:
                pen=QPen(QColor(COLORS[kind]),2.2 if kind=='paint_edge_candidate' else 1)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawPath(tile.paths[kind])
        if show_directions:
            stride=max(1,math.ceil(90/(25*scale)))
            for kind,markers in tile.arrows.items():
                if kind not in kinds:
                    continue
                heads=QPainterPath()
                for x,z,dx,dz,index,total in markers:
                    if index%stride or total*scale<14 or not (0<=x<CELL and 0<=z<CELL):
                        continue
                    sx=(x+key[0]*CELL-cx)*scale+width/2
                    sy=(z+key[1]*CELL-cz)*scale+height/2
                    if not (-8<=sx<=width+8 and -8<=sy<=height+8):
                        continue
                    cell=(int(sx//18),int(sy//18))
                    if cell in arrow_cells:
                        continue
                    arrow_cells.add(cell)
                    back,wing=7/scale,3.5/scale
                    heads.moveTo(x-dx*back-dz*wing,z-dz*back+dx*wing)
                    heads.lineTo(x,z)
                    heads.lineTo(x-dx*back+dz*wing,z-dz*back-dx*wing)
                pen=QPen(QColor(COLORS[kind]),1.5)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawPath(heads)
        painter.restore()
    painter.end()
    return image,QRectF(cx-width/2/scale,cz-height/2/scale,width/scale,height/scale)

def rasterize_overview(paths,cx,cz,scale,width,height,pixel_ratio=1.):
    """Reproject world-space vector overview at the exact current viewport DPI."""
    image=render_image(width,height,pixel_ratio)
    painter=QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
    painter.setTransform(QTransform(scale,0,0,scale,width/2-cx*scale,height/2-cz*scale))
    for kind,path in paths.items():
        pen=QPen(QColor('#7892ad' if kind=='resolved' else '#c97583'),1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawPath(path)
    painter.end()
    return image,QRectF(cx-width/2/scale,cz-height/2/scale,width/scale,height/scale)

def make_overview(filename, bounds, reference_cache):
    """Cache world-space reference vectors; no fixed-resolution full-map bitmap."""
    resolved, unresolved = QPainterPath(), QPainterPath()
    reference_cache.parent.mkdir(parents=True,exist_ok=True)
    index=None
    temporary=reference_cache.with_suffix('.tmp')
    if not reference_cache.is_file():
        index=sqlite3.connect(temporary)
        index.executescript('DROP TABLE IF EXISTS feature_index; DROP TABLE IF EXISTS features; CREATE TABLE features(id INTEGER PRIMARY KEY,uid TEXT UNIQUE,status TEXT); CREATE VIRTUAL TABLE feature_index USING rtree(rowid,min_x,max_x,min_z,max_z); BEGIN;')
    rowid=0
    with database.connect(filename) as db:
        for row in db.execute('''SELECT r.geometry_json,s.status,r.uid FROM road_references r
                JOIN road_status s USING(uid)'''):
            points = json.loads(row[0])
            if not points:
                continue
            rowid+=1
            if index is not None:
                xs=[p[0] for p in points]
                zs=[p[2] for p in points]
                index.execute('INSERT INTO features VALUES(?,?,?)',(rowid,row[2],row[1]))
                index.execute('INSERT INTO feature_index VALUES(?,?,?,?,?)',(rowid,min(xs),max(xs),min(zs),max(zs)))
            path = unresolved if row[1]=='unresolved' else resolved
            path.moveTo(points[0][0],points[0][2])
            for p in points[1:]:
                path.lineTo(p[0],p[2])
    if index is not None:
        index.commit()
        index.close()
        temporary.replace(reference_cache)
    return {'resolved':resolved,'unresolved':unresolved}

class Canvas(QWidget):
    changed = Signal()
    clicked = Signal(float,float)
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.cx, self.cz, self.scale = -2000., -3100., 1.
        self.drag = None
        self.moved = 0
        self.frames = []
        self.setMinimumSize(500,400)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    def bounds(self):
        return (self.cx-self.width()/2/self.scale,self.cz-self.height()/2/self.scale,
                self.cx+self.width()/2/self.scale,self.cz+self.height()/2/self.scale)
    def detailed(self):
        return max(self.width(),self.height())/self.scale <= 6500
    def keys(self):
        a,b,c,d = self.bounds()
        return [(x,z) for x in range(math.floor(a/CELL),math.floor(c/CELL)+1)
                for z in range(math.floor(b/CELL),math.floor(d/CELL)+1)] if self.detailed() else []
    def world(self, position):
        return (self.cx+(position.x()-self.width()/2)/self.scale,
                self.cz+(position.y()-self.height()/2)/self.scale)
    def wheelEvent(self, event):
        before = self.world(event.position())
        self.scale = max(.002,min(30,self.scale*math.exp(event.angleDelta().y()/600)))
        after = self.world(event.position())
        self.cx += before[0]-after[0]
        self.cz += before[1]-after[1]
        self.update()
        self.changed.emit()
    def mousePressEvent(self, event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.drag = event.position()
            self.moved = 0
    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.owner.follow_ego.setChecked(False)
            delta = event.position()-self.drag
            self.moved += abs(delta.x())+abs(delta.y())
            self.cx -= delta.x()/self.scale
            self.cz -= delta.y()/self.scale
            self.drag = event.position()
            self.update()
            self.changed.emit()
    def mouseReleaseEvent(self, event):
        if self.drag is not None and self.moved<5 and self.detailed():
            self.clicked.emit(*self.world(event.position()))
        self.drag = None
    def resizeEvent(self, event):
        self.changed.emit()
    def event(self,event):
        result=super().event(event)
        if event.type()==QEvent.Type.DevicePixelRatioChange:
            self.changed.emit()
        return result
    def paintEvent(self, event):
        started = time.perf_counter()
        painter = QPainter(self)
        painter.fillRect(self.rect(),QColor('#111c28'))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
        transform = QTransform(self.scale,0,0,self.scale,self.width()/2-self.cx*self.scale,self.height()/2-self.cz*self.scale)
        painter.setTransform(transform)
        # Reuse only a transient viewport image while a sharp vector re-render
        # is in flight, for both overview and detailed zoom levels.
        if self.owner.raster is not None:
            image,rect=self.owner.raster
            painter.drawImage(rect,image)
        if self.owner.highlight is not None:
            pen=QPen(QColor('#74f3a2'),3)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(self.owner.highlight)
        self.owner.lateral_panel.draw(painter)
        self.owner.navigation_panel.draw(painter)
        draw_perception(painter,self.owner.perception_panel,self.cx,self.cz,self.scale,self.width(),self.height())
        draw_ego(painter,self.owner.ego_overlay,self.cx,self.cz,self.scale,self.width(),self.height(),self.owner.vehicle_panel.latest)
        painter.setPen(QColor('#b9cadc'))
        text = '局部详细几何 · 后台分块加载' if self.detailed() else '矢量参考路网概览 · 放大后显示导航、边界与 Line'
        painter.drawText(18,self.height()-18,text)
        painter.end()
        self.frames.append((time.perf_counter()-started)*1000)
        self.frames=self.frames[-120:]

class MapWindow(QMainWindow):
    def __init__(self, filename):
        super().__init__()
        self.filename = Path(filename).resolve()
        stat=self.filename.stat()
        digest=hashlib.sha256(f'{self.filename}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()[:16]
        self.reference_cache=ROOT/'output/desktop-map'/('reference-index-'+digest+'.sqlite')
        self.report = database.report(filename)
        self.tiles = OrderedDict()
        self.overview = None
        self.raster = None
        self.raster_dirty = True
        self.highlight = None
        self.selected = None
        self.jobs = {}
        self.wanted=set()
        self.errors = []
        self.loaded_tiles = 0
        self.read_seconds = []
        self.closing = False
        self.ego_overlay=EgoOverlay()
        self.ego_service=EgoReceiverService()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.setWindowTitle('ETS2Pilot · Python 地图研究工具')
        self.resize(1500,1000)
        root = QWidget()
        layout = QHBoxLayout(root)
        side = QWidget()
        side.setFixedWidth(310)
        panel=QVBoxLayout(side)
        title=QLabel('ETS2 主地图 · Python')
        title.setStyleSheet('font-size:20px;font-weight:bold')
        panel.addWidget(title)
        panel.addWidget(QLabel(f"{self.report['sourceRoads']:,} 道路 · {self.report['edges']:,} 连接\n本地 SQLite · 按视野后台读取"))
        self.checks = {}
        for label,kinds in [('黄色/青色：导航轨迹',('road_candidate','prefab_navigation')),
                ('白色：标线边缘候选（非物理路沿）',('paint_edge_candidate',)),
                ('蓝色：路面几何边缘（非碰撞认定）',('road_surface_edge',)),
                ('紫色：未确认网格/标线候选',('line','line_outline')),
                ('橙色：已确认物理边界',('physical_boundary',)),
                ('浅白：车道标线（可跨规则）',('crossable_marking',)),
                ('参考线（红色为导航缺口）',('road_reference','road_reference_missing'))]:
            check=QCheckBox(label)
            check.setChecked(True)
            check.setToolTip('这些图层在局部详细视图显示；概览只显示源参考路网，不表示详细数据丢失。')
            check.toggled.connect(self.layers_changed)
            panel.addWidget(check)
            self.checks[kinds]=check
        self.directions=QCheckBox('显示行驶方向箭头')
        self.directions.setChecked(True)
        self.directions.toggled.connect(self.layers_changed)
        panel.addWidget(self.directions)
        self.ego_label=QLabel('Ego：等待游戏遥测插件')
        self.ego_label.setWordWrap(True)
        panel.addWidget(self.ego_label)
        self.follow_ego=QCheckBox('跟随自车（拖动地图取消）')
        panel.addWidget(self.follow_ego)
        ego_button=QPushButton('定位自车')
        ego_button.clicked.connect(self.locate_ego)
        panel.addWidget(ego_button)
        self.location=QLineEdit()
        self.location.setPlaceholderText('X,Z 或要素完整 ID')
        panel.addWidget(self.location)
        go=QPushButton('定位')
        go.clicked.connect(self.locate)
        self.location.returnPressed.connect(self.locate)
        panel.addWidget(go)
        for text,callback in [('研究区域',self.detail),('全图',self.fit),('示例有向路径',self.route),('保存当前图片',self.save_image)]:
            button=QPushButton(text)
            button.clicked.connect(callback)
            panel.addWidget(button)
        note=QLabel('拖动平移 · 滚轮以鼠标位置缩放\n点击要素查看来源与质量\n\n边界、导航和 Line 尚未游戏内验证。\n不推断变道权限，路口边界未闭合。\n全图概览仅显示参考路网。')
        note.setWordWrap(True)
        panel.addWidget(note)
        self.status=QLabel('正在载入…')
        self.status.setWordWrap(True)
        panel.addWidget(self.status)
        self.info=QPlainTextEdit()
        self.info.setReadOnly(True)
        panel.addWidget(self.info,1)
        self.canvas=Canvas(self)
        self.sidebar=QTabWidget()
        self.sidebar.setFixedWidth(330)
        self.sidebar.addTab(side,'地图与 Ego')
        self.control_panel=ControlPanel(self.ego_service.latest,self)
        control_scroll=QScrollArea()
        control_scroll.setWidgetResizable(True)
        control_scroll.setWidget(self.control_panel)
        self.sidebar.addTab(control_scroll,'车辆控制')
        self.perception_receiver=PerceptionReceiver()
        self.perception_panel=PerceptionPanel(self.canvas)
        self.sidebar.addTab(self.perception_panel,'周围交通')
        self.navigation_panel=NavigationPanel(self.filename,self.canvas)
        self.sidebar.addTab(self.navigation_panel,'游戏导航')
        self.vehicle_panel=VehiclePanel();self.sidebar.addTab(self.vehicle_panel,'车辆参数')
        self.video_view=VideoView()
        self.camera_panel=CameraPanel(self.ego_service.latest,self.video_view,self)
        self.sidebar.addTab(self.camera_panel,'前视图')
        self.lateral_panel=LateralPanel(self.filename,self.ego_service.latest,self.control_panel,self.canvas)
        self.lateral_panel.get_route_plan=lambda:self.navigation_panel.plan if self.navigation_panel.valid else None
        self.lateral_panel.get_scene=lambda:self.perception_receiver.scene
        lateral_scroll=QScrollArea();lateral_scroll.setWidgetResizable(True);lateral_scroll.setWidget(self.lateral_panel)
        self.sidebar.addTab(lateral_scroll,'横向循迹')
        self.map_video_splitter=QSplitter(Qt.Orientation.Vertical)
        self.map_video_splitter.addWidget(self.canvas)
        self.map_video_splitter.addWidget(self.video_view)
        self.map_video_splitter.setSizes([650,350])
        self.video_view.hide()
        layout.addWidget(self.sidebar)
        layout.addWidget(self.map_video_splitter,1)
        self.setCentralWidget(root)
        self.setStyleSheet('QWidget{background:#192a3c;color:#e2eaf4;font-size:13px} QPushButton,QLineEdit,QPlainTextEdit{background:#243c53;border:1px solid #4c647b;padding:6px} QPushButton:hover{background:#35536d}')
        self.load_timer=QTimer(self)
        self.load_timer.setSingleShot(True)
        self.load_timer.setInterval(100)
        self.load_timer.timeout.connect(self.load_view)
        self.canvas.changed.connect(self.schedule)
        self.canvas.clicked.connect(self.select)
        self.submit('overview',lambda:make_overview(self.filename,self.report['bounds'],self.reference_cache))
        self.ego_timer=QTimer(self)
        self.ego_timer.setInterval(50)
        self.ego_timer.timeout.connect(self.update_ego)
        self.ego_service.start()
        self.ego_timer.start()
        self.perception_timer=QTimer(self)
        self.perception_timer.setInterval(100)
        self.perception_timer.timeout.connect(self.update_perception)
        self.perception_timer.start()
        QTimer.singleShot(0,self.load_view)
    def update_perception(self):
        ego=self.ego_service.latest()
        self.perception_panel.update_scene(self.perception_receiver.poll(ego),ego)
        self.navigation_panel.poll(ego)
        self.vehicle_panel.poll(ego)
    def update_ego(self):
        self.apply_ego(self.ego_service.latest())
    def apply_ego(self,state):
        self.ego_overlay.update(state)
        self.ego_label.setText(self.ego_overlay.description())
        if self.follow_ego.isChecked() and state.usable:
            if math.hypot(self.canvas.cx-state.x,self.canvas.cz-state.z)*self.canvas.scale>20:
                self.locate_ego(reset_scale=False)
        self.canvas.update()
    def locate_ego(self,_checked=False,reset_scale=True):
        if not self.ego_overlay.state.pose_valid:
            return
        self.canvas.cx,self.canvas.cz=self.ego_overlay.state.x,self.ego_overlay.state.z
        if reset_scale:
            self.canvas.scale=1.
        self.raster_dirty=True
        # Continuous following must not postpone loading forever at high zoom.
        if not self.load_timer.isActive():
            self.load_timer.start()
        self.canvas.update()
    def kinds(self):
        return {kind for kinds,check in self.checks.items() if check.isChecked() for kind in kinds}
    def submit(self,key,fn):
        if key in self.jobs:
            return
        job=Job(key,fn)
        self.jobs[key]=job
        job.signals.done.connect(self.completed)
        self.pool.start(job)
    def completed(self,key,value,error):
        self.jobs.pop(key,None)
        if self.closing:
            return
        if error:
            self.errors.append(error)
            self.info.setPlainText(error)
        elif isinstance(key,tuple) and key[0]=='tile':
            if value is not None:
                self.tiles[key[1]]=value
                self.tiles.move_to_end(key[1])
                self.loaded_tiles+=1
                self.read_seconds.append(value.seconds)
                while len(self.tiles)>48:
                    self.tiles.popitem(last=False)
                self.raster_dirty=True
                self.request_render()
            QTimer.singleShot(0,self.load_view)
        elif key=='overview':
            self.overview=value
            self.tiles.clear()
            self.schedule()
        elif key=='raster':
            self.raster=value
            if self.raster_dirty:
                QTimer.singleShot(0,self.request_render)
        elif key in ('pick','lookup'):
            if value:
                self.selected=value['id']
                self.highlight=self.path([value['points']])
                details={k:v for k,v in value.items() if k!='points'}
                self.info.setPlainText(json.dumps(details,ensure_ascii=False,indent=2))
                if key=='lookup':
                    p=value['points'][len(value['points'])//2]
                    self.canvas.cx,self.canvas.cz,self.canvas.scale=p[0],p[2],1.
                    self.schedule()
            else:
                self.info.setPlainText('没有找到附近可见要素/该要素 ID。')
        elif key=='route':
            self.highlight=self.path([v['points'] for v in value])
            self.info.setPlainText(f'沿已有连接浏览 {len(value)} 段轨迹。\n不跨缺口，不代表目的地路径规划。')
        self.canvas.update()
        self.update_status()
    @staticmethod
    def path(lines):
        path=QPainterPath()
        for points in lines:
            if not points:
                continue
            path.moveTo(points[0][0],points[0][2])
            for p in points[1:]:
                path.lineTo(p[0],p[2])
        return path
    def schedule(self):
        self.raster_dirty=True
        self.load_timer.start()
    def load_view(self):
        if self.closing:
            return
        detailed=self.canvas.detailed()
        for check in self.checks.values():
            check.setEnabled(detailed)
        self.directions.setEnabled(detailed)
        self.wanted=set(self.canvas.keys())
        for key in self.wanted:
            if key in self.tiles:
                self.tiles.move_to_end(key)
            else:
                if sum(isinstance(k,tuple) and k[0]=='tile' for k in self.jobs)>=18:
                    break
                self.submit(('tile',key),lambda key=key:make_tile(self.filename,key,self.reference_cache) if key in self.wanted else None)
        self.request_render()
        self.update_status()
    def layers_changed(self,_checked):
        self.raster_dirty=True
        self.request_render()
        self.canvas.update()
    def request_render(self):
        if self.closing or not self.raster_dirty or 'raster' in self.jobs:
            return
        if not self.canvas.detailed():
            if self.overview is None:
                return
            self.raster_dirty=False
            args=(self.overview,self.canvas.cx,self.canvas.cz,self.canvas.scale,self.canvas.width(),self.canvas.height(),self.canvas.devicePixelRatioF())
            self.submit('raster',lambda:rasterize_overview(*args))
            return
        keys=self.canvas.keys()
        tiles=[(key,self.tiles[key]) for key in keys if key in self.tiles]
        if not tiles:
            return
        self.raster_dirty=False
        args=(tiles,self.canvas.cx,self.canvas.cz,self.canvas.scale,self.canvas.width(),self.canvas.height(),self.kinds(),self.directions.isChecked(),self.canvas.devicePixelRatioF())
        self.submit('raster',lambda:rasterize_view(*args))
    def update_status(self):
        keys=self.canvas.keys()
        loaded=sum(k in self.tiles for k in keys)
        visible=sum(self.tiles[k].count for k in keys if k in self.tiles)
        paint=self.canvas.frames[-1] if self.canvas.frames else 0
        if self.canvas.detailed():
            phase=f'详细层：分块 {loaded}/{len(keys)}'
            if loaded<len(keys):
                phase+='（加载中，尚不能判断缺口）'
            elif 'raster' in self.jobs:
                phase+='（正在更新画面）'
            else:
                phase+='（当前视野已加载）'
            mode=f'{phase}\n视野相关要素 {visible:,}（含跨块重复）'
        else:
            mode='概览：仅源参考路网\n导航、边界和 Line 按层级暂不显示\n放大至视野宽度约 6.5 km 内加载详细层'
        self.status.setText(f'{mode}\n缓存 {len(self.tiles)}/48 · 后台任务 {len(self.jobs)}\n最近绘制 {paint:.1f} ms · X={self.canvas.cx:.1f} Z={self.canvas.cz:.1f}')
    def select(self,x,z):
        if 'pick' not in self.jobs:
            kinds=self.kinds()
            radius=10/self.canvas.scale
            self.submit('pick',lambda:database.pick(self.filename,x,z,radius,kinds,self.reference_cache))
    def locate(self):
        value=self.location.text().strip()
        try:
            coords=[float(v) for v in value.split(',')]
            if len(coords)!=2 or not all(math.isfinite(v) for v in coords):
                raise ValueError()
            self.canvas.cx,self.canvas.cz=coords
            self.canvas.scale=1.
            self.canvas.update()
            self.schedule()
        except ValueError:
            self.submit('lookup',lambda:database.lookup(self.filename,value))
    def detail(self):
        self.canvas.cx,self.canvas.cz,self.canvas.scale=-2000.,-3100.,1.
        self.canvas.update()
        self.schedule()
    def fit(self):
        a,b,c,d=self.report['bounds']
        self.canvas.cx,self.canvas.cz=(a+c)/2,(b+d)/2
        self.canvas.scale=min((self.canvas.width()-50)/(c-a),(self.canvas.height()-50)/(d-b))
        self.canvas.update()
        self.schedule()
    def route(self):
        bounds=self.canvas.bounds()
        seed=self.selected
        self.submit('route',lambda:database.example_route(self.filename,seed,bounds))
    def save_image(self):
        filename,_=QFileDialog.getSaveFileName(self,'保存当前视图','ets2-map.png','PNG (*.png)')
        if filename:
            self.canvas.grab().save(filename)
    def closeEvent(self,event):
        self.closing=True
        self.load_timer.stop()
        self.lateral_panel.shutdown()
        self.control_panel.shutdown()
        self.camera_panel.stop()
        self.ego_timer.stop()
        self.perception_timer.stop()
        self.perception_receiver.close()
        self.navigation_panel.close_receiver()
        self.vehicle_panel.close_receiver()
        self.ego_service.close()
        self.pool.clear()
        self.pool.waitForDone()
        event.accept()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',type=Path,default=ROOT/'map/map.sqlite')
    args=parser.parse_args()
    app=QApplication(sys.argv[:1])
    configure_fonts(app)
    try:
        window=MapWindow(args.db)
    except Exception as error:
        QMessageBox.critical(None,'无法打开地图',f'{error}\n\n需要先生成 map/map.sqlite。')
        return 1
    window.show()
    return app.exec()

if __name__=='__main__':
    raise SystemExit(main())
