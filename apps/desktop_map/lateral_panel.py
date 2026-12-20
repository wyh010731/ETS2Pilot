"""MPC route tracking with LQR assistance and optional longitudinal MPC and shared control lifecycle."""
import time,json
from collections import deque
from dataclasses import asdict
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPushButton,QCheckBox,QDoubleSpinBox,QFormLayout
from PySide6.QtGui import QPainterPath,QPen,QColor
from ets2pilot.control.tracking import TrackingService,Tracking,TrackingError
from ets2pilot.telemetry.control import ControlCommand
from ets2pilot.control.follow import FollowController
from ets2pilot.telemetry.profile import simple_automatic_configured




class LateralPanel(QWidget):
    def __init__(self,filename,get_ego,control,canvas):
        super().__init__();self.filename=filename;self.get_ego=get_ego;self.control=control;self.canvas=canvas
        self.service=None;self.owner=None;self.last_command=0.;self.last_time=time.monotonic();self.state=Tracking();self.path=None;self.path_points=None;self.log=None
        self.notice=''
        self.accuracy=deque()
        self.follow=FollowController()
        self.get_route_plan=lambda:None;self.get_scene=lambda:None;self.navigation_follow=False;self.navigation_plan=None
        layout=QVBoxLayout(self)
        title=QLabel('导航跟随 · 横向 MPC + LQR 辅助 / 纵向 MPC');title.setStyleSheet('font-size:18px;font-weight:bold');layout.addWidget(title)
        note=QLabel('横向循迹默认只控制转向。导航跟随可根据同一路径上的前车减速、停车和恢复行驶。')
        note.setWordWrap(True);layout.addWidget(note)
        self.observe=QCheckBox('开启轨迹观察（不发送控制）');layout.addWidget(self.observe);self.observe.toggled.connect(self.observation)
        reset=QPushButton('重新匹配当前车道');reset.clicked.connect(self.rematch);layout.addWidget(reset)
        form=QFormLayout();layout.addLayout(form)
        self.longitudinal=QCheckBox('同时启用纵向 MPC（油门 / 制动）');layout.addWidget(self.longitudinal)
        self.traffic_follow=QCheckBox('导航跟随时根据前车限速');self.traffic_follow.setChecked(True);layout.addWidget(self.traffic_follow)
        self.target_speed=QDoubleSpinBox();self.target_speed.setRange(1,1000);self.target_speed.setValue(10);self.target_speed.setSuffix(' km/h');form.addRow('目标速度',self.target_speed)
        self.reverse=QCheckBox('当前存档转向方向：已固定转换');self.reverse.setChecked(True);self.reverse.setEnabled(False)
        self.reverse.setToolTip('本机日志确认插件输入与实际转向相反，统一使用 sign=-1；不允许在此误反转。')
        layout.addWidget(self.reverse)
        self.background=QCheckBox('后台循迹（不切换前台）');layout.addWidget(self.background)
        self.start_button=QPushButton('启动横向循迹');self.start_button.setEnabled(False);self.start_button.clicked.connect(self.start);layout.addWidget(self.start_button)
        self.navigation_button=QPushButton('启动导航跟随（转向 + 定速）');self.navigation_button.clicked.connect(self.start_navigation);layout.addWidget(self.navigation_button)
        stop=QPushButton('停止循迹 / 释放转向');stop.clicked.connect(lambda:self.stop('已停止循迹'));layout.addWidget(stop)
        self.status=QLabel('默认关闭。先观察匹配轨迹，再明确启动。');self.status.setWordWrap(True);layout.addWidget(self.status)
        footer=QLabel('绿色为锁定参考轨迹。前车跟随覆盖当前行驶路径，适合低速验证。遇到横穿车辆和信号灯请接管。Esc 在查看器获得焦点时释放控制。')
        footer.setWordWrap(True);layout.addWidget(footer);layout.addStretch()
        self.timer=QTimer(self);self.timer.setInterval(33);self.timer.timeout.connect(self.tick);self.timer.start()

    def observation(self,enabled):
        if not enabled:
            self.stop('观察已关闭')
            if self.service:self.service.close();self.service=None
            self.state=Tracking();self.path=None;self.canvas.update()
        elif self.service is None:
            self.service=TrackingService(self.filename,self.get_ego)
            self.service.get_route_plan=lambda:self.get_route_plan()
    def rematch(self):
        self.stop('已请求重新匹配')
        if self.service:self.service.reset_requested.set()

    def start_navigation(self):
        if self.owner is not None or self.control.writer is not None:return
        plan=self.get_route_plan()
        if plan is None:self.notice='游戏导航尚未关联，请先设置目的地并等待关联完成';self.status.setText(self.notice);return
        if not self.observe.isChecked():
            self.observe.setChecked(True);self.notice='导航观察已开启，等待绿色参考线后再次启动';self.status.setText(self.notice);return
        if not self.service or self.service.matcher.route_plan is not plan or not self.state.ready:
            self.notice='等待当前车道与导航参考线匹配';self.status.setText(self.notice);return
        if self.state.lane not in plan.get('destination_reachable',()):
            self.notice='当前车道至导航末端尚有断口，不能启动全程导航跟随';self.status.setText(self.notice);return
        ego=self.get_ego()
        stationary_neutral = ego.gear == 0 and ego.speed_mps is not None and abs(ego.speed_mps) <= .1
        if ego.engine_enabled is not True or ego.parking_brake is not False or ego.gear is None or (ego.gear<=0 and not stationary_neutral):
            self.notice='请先启动发动机、释放驻车并挂前进档';self.status.setText(self.notice);return
        self.longitudinal.setChecked(True)
        self.start()
        if self.owner is not None:self.navigation_follow=True;self.navigation_plan=plan

    def start(self):
        self.reverse.setChecked(True)
        if self.owner is not None:return
        if self.control.writer is not None:self.status.setText('手动控车正在执行，请先停止');return
        state=self.state
        if not state.ready or time.monotonic()-state.stamp>.3:self.status.setText('尚无可靠的实时参考轨迹');return
        self.control.steering.setValue(0);self.control.throttle.setValue(0);self.control.brake.setValue(0)
        self.control.background_toggle.setChecked(self.background.isChecked())
        self.control.start(seconds=.5)
        if self.control.writer is None:self.status.setText(self.control.status.text());return
        self.owner=self.control.writer;self.session=state.session;self.last_command=0.;self.last_time=time.monotonic();self.accuracy.clear()
        self.follow.reset(self.longitudinal.isChecked() and simple_automatic_configured())
        if self.service and hasattr(self.service,'active'):self.service.active.set()
        self.notice=''
        try:
            path=Path(__file__).resolve().parents[2]/'log/control/latest.jsonl';path.parent.mkdir(parents=True,exist_ok=True);self.log=path.open('w',encoding='utf-8')
        except OSError:self.log=None
        for widget in (self.background,self.longitudinal,self.traffic_follow,self.target_speed):widget.setEnabled(False)

    def stop(self,message):
        if self.owner is not None and self.control.writer is self.owner:
            self.control.command=ControlCommand()
            self.control.stop(message)
        self.owner=None;self.last_command=0.
        self.navigation_follow=False;self.navigation_plan=None
        self.follow.reset()
        if self.service and hasattr(self.service,'active'):self.service.active.clear()
        self.notice=message
        if self.log:self.log.close();self.log=None
        for widget in (self.background,self.longitudinal,self.traffic_follow,self.target_speed):widget.setEnabled(True)
        self.status.setText(message)

    def tick(self):
        now=time.monotonic();state=self.service.state if self.service else Tracking();self.state=state
        self.start_button.setEnabled(state.ready and now-state.stamp<=.3 and self.owner is None and self.control.writer is None)
        self.navigation_button.setEnabled(self.owner is None and self.control.writer is None)
        if state.points is not self.path_points:
            self.path_points=state.points;self.path=QPainterPath()
            for i,p in enumerate(state.points):
                if i==0:self.path.moveTo(p[0],p[2])
                else:self.path.lineTo(p[0],p[2])
        self.canvas.update()
        if self.owner is None:
            if self.observe.isChecked():self.status.setText((self.notice+'\n' if self.notice else '')+('观察：' if state.ready else '不可启动：')+state.message+(f'\n锁定起始轨迹 {state.lane}\n偏差 {state.error:.2f} m · 航向差 {state.heading_error:.1f}°' if state.lane else ''))
            return
        if self.control.writer is not self.owner:self.stop('控制已由停止按钮或输入保护释放');return
        if self.navigation_follow and self.get_route_plan() is not self.navigation_plan:
            self.stop('导航取消、更新或数据失效，请重新确认路线');return
        if not state.ready or now-state.stamp>.3:self.stop('请求接管：'+state.message);return
        if state.session!=self.session:self.stop('会话变化，请接管');return
        ego=self.get_ego()
        if not ego.usable or now-ego.received_monotonic>.25:self.stop('Ego 过时，请接管');return
        if self.control.waiting_input:
            self.control.command=ControlCommand();self.last_time=now
            self.status.setText('等待游戏输入就绪；仅中性准备命令');return
        ack=self.control.feedback_snapshot
        if not ack or ack.get('age_ms',10000)>250 or ack.get('writer_session')!=self.owner.session:
            self.stop('游戏输入回执过时，请接管');return
        self.accuracy.append((now,state.error))
        while self.accuracy and now-self.accuracy[0][0]>10:self.accuracy.popleft()
        errors=[v for _,v in self.accuracy]
        within=sum(v<=.2 for v in errors)/len(errors)*100
        quality=f"近10秒 ≤0.2m：{within:.0f}% · 最大 {max(errors):.2f}m"
        dt=now-self.last_time
        if dt>.25:self.stop('控制周期中断，请接管');return
        cruise=self.target_speed.value()/3.6 if self.longitudinal.isChecked() else None
        try:
            scene=self.get_scene() if self.navigation_follow and self.traffic_follow.isChecked() else None
            result=self.follow.step(state,ego,now,dt,self.last_command,cruise,scene)
        except (TrackingError,ValueError) as error:
            if self.log:
                try:
                    self.log.write(json.dumps(dict(event='controller_failure',time=now,message=str(error),mpc=self.follow.lateral.diagnostics,longitudinal_mpc=self.follow.speed_controller.diagnostics,error=state.signed_error,heading=state.signed_heading,speed=ego.speed_mps,previous=self.last_command,dt=dt,measured=ego.effective_steering,curvatures=self.follow.curvatures))+'\n')
                    self.log.flush()
                except OSError:pass
            self.stop(str(error));return
        command=result.command
        self.control.command=command
        self.control.deadline=now+.5
        self.last_time=now;self.last_command=command.steering
        if result.message:
            self.status.setText(result.message);return
        speed=max(0.,ego.speed_mps)
        value,throttle,brake=command.steering,command.throttle,command.brake
        planned_speed=result.target_speed
        diagnostics=self.follow.lateral.diagnostics
        config=self.follow.lateral.config
        pedals=f'{result.speed_method} {planned_speed*3.6:.1f} / 巡航 {self.target_speed.value():.0f} km/h · 油门 {throttle:.2f} / 制动 {brake:.2f}' if planned_speed is not None else '油门 / 制动由你控制'
        traffic=result.traffic
        if traffic is not None:
            pedals+='\n'+traffic.status
            if traffic.gap is not None:
                pedals+=f' · {traffic.actor_id} · 净距 {traffic.gap:.1f} m · 前车 {traffic.lead_speed*3.6:.1f} km/h · 相对速度 {(speed-traffic.lead_speed)*3.6:+.1f} km/h'
        self.status.setText(f'MPC 跟随 · LQR 辅助 · 偏差 {state.error:.2f} m\n速度 {speed*3.6:.1f} km/h · 转向 {value:.3f}\nMPC 求解 {diagnostics.get("solve_ms",0):.1f} ms · 输入上限 ±{diagnostics.get("input_limit",config.input_limit):.2f}\n'+pedals+'\n'+quality)
        if self.log:
            try:self.log.write(json.dumps(dict(time=now,algorithm="MPC+LQR",mpc=diagnostics,longitudinal_mpc=self.follow.speed_controller.diagnostics,lane=state.lane,error=state.error,signed_error=state.signed_error,signed_heading=state.signed_heading,curvature=state.curvature,target=state.target,raw=state.steering,steering=value,throttle=throttle,brake=brake,target_speed=planned_speed,cruise_speed=self.target_speed.value()/3.6 if planned_speed is not None else None,speed=ego.speed_mps,limit=diagnostics.get("input_limit",config.input_limit),rate=diagnostics.get("input_rate",config.input_rate),sign=-1,session=state.session,traffic=asdict(traffic) if traffic is not None else None))+'\n');self.log.flush()
            except OSError:self.log.close();self.log=None

    def draw(self,painter):
        if self.observe.isChecked() and self.path and self.state.lane and time.monotonic()-self.state.stamp<=.3:
            painter.save();pen=QPen(QColor('#78f599'),3);pen.setCosmetic(True);painter.setPen(pen);painter.drawPath(self.path);painter.restore()

    def shutdown(self):
        self.timer.stop();self.stop('窗口关闭，循迹已停止')
        if self.service:self.service.close();self.service=None
