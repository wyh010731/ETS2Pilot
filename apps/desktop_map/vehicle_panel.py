import json,time
from pathlib import Path
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPushButton
from ets2pilot.telemetry.vehicle import VehicleReceiver,geometry,equivalent_curvature

class VehiclePanel(QWidget):
    def __init__(self):
        super().__init__();self.receiver=VehicleReceiver();self.latest=None;self.ego=None;self.recording=None;self.record_end=0.;self.record_frame=None
        layout=QVBoxLayout(self);self.status=QLabel('等待车辆参数');self.status.setWordWrap(True);layout.addWidget(self.status)
        button=QPushButton('保存当前只读样本');button.clicked.connect(self.save);layout.addWidget(button)
        self.record_button=QPushButton('录制30秒车辆响应（只读）');self.record_button.clicked.connect(self.record);layout.addWidget(self.record_button)
        note=QLabel('用于MPC建模：读取轮位、实际轮角与角速度，不发送控制。多轴车辆暂不自动推导等效轴距；延迟、死区和输入映射仍需采样标定。');note.setWordWrap(True);layout.addWidget(note);layout.addStretch()
    def poll(self,ego):
        if self.recording and time.monotonic()>self.record_end:self.stop_record()
        self.latest,error=self.receiver.poll(ego);self.ego=ego
        if not self.latest:self.status.setText(error);return
        data=self.latest;length,message=geometry(data['wheels'])
        lines=[message,f'轮数 {len(data["wheels"])}',f'轴距 {length:.3f} m' if length else '轴距：未确定']
        for w in data['wheels']:
            angle=f'{w["angle_rad"]*180/3.141592653589793:.2f}°' if w['valid']&16 else '不可用'
            lines.append(f'轮 {w["index"]} · z={w["z"]:.3f} m · 实际转角 {angle}')
        if data['angular_rad_s']:lines.append('车体角速度 rad/s：'+str(tuple(round(v,4) for v in data['angular_rad_s'])))
        estimate=equivalent_curvature(data['wheels'])
        if self.recording and self.record_frame!=(data['session'],data['frame']):
            self.record_frame=(data['session'],data['frame'])
            observed=data['angular_rad_s'][1]/ego.speed_mps if data['angular_rad_s'] and ego.speed_mps is not None and ego.speed_mps>2 else None
            try:self.recording.write(json.dumps(dict(time=time.monotonic(),simulation_us=ego.simulation_us,vehicle=data,estimate=estimate,speed=ego.speed_mps,effective_steering=ego.effective_steering,observed_curvature=observed))+'\n')
            except OSError:self.stop_record()
        if estimate:
            lines.append(f'多轴几何曲率 {estimate["curvature"]:.5f} 1/m')
            lines.append(f'滚动约束残差 {estimate["rolling_residual"]:.4f}（非精度保证）')
            if data['angular_rad_s'] and ego.speed_mps is not None and ego.speed_mps>2:
                observed=data['angular_rad_s'][1]/ego.speed_mps
                lines.append(f'横摆响应曲率 {observed:.5f} 1/m · 差值 {observed-estimate["curvature"]:.5f}')
            else:lines.append('速度不足，暂不验证动态曲率')
        self.status.setText('\n'.join(lines))
    def save(self):
        if not self.latest:return
        path=Path(__file__).resolve().parents[2]/'log/telemetry/vehicle-sample.json';path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(dict(time=time.time(),vehicle=self.latest,curvature_estimate=equivalent_curvature(self.latest['wheels']),speed=self.ego.speed_mps,effective_steering=self.ego.effective_steering),ensure_ascii=False,indent=2),encoding='utf-8')
    def record(self):
        if self.recording:self.stop_record();return
        path=Path(__file__).resolve().parents[2]/'log/telemetry/vehicle-identification.jsonl';path.parent.mkdir(parents=True,exist_ok=True)
        try:self.recording=path.open('w',encoding='utf-8')
        except OSError as error:self.status.setText(str(error));return
        self.record_end=time.monotonic()+30;self.record_frame=None;self.record_button.setText('停止录制并保存')
    def stop_record(self):
        if self.recording:self.recording.close();self.recording=None
        self.record_button.setText('录制30秒车辆响应（只读）')
    def close_receiver(self):self.stop_record();self.receiver.close()
