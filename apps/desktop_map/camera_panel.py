"""Aspect-preserving live game-window preview below the map."""

from dataclasses import asdict
import json
from pathlib import Path
import time
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QFileDialog,
    QCheckBox,
)
from ets2pilot.perception.capture import WindowCapture
from ets2pilot.perception.camera import CameraReceiver


class VideoView(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.message = "尚未开始捕获"
        self.setMinimumSize(320, 180)

    def set_frame(self, frame):
        # Copy into Qt-owned memory; the capture thread retains no GUI objects.
        self.image = QImage(
            frame.pixels,
            frame.width,
            frame.height,
            frame.width * 4,
            QImage.Format.Format_RGB32,
        ).copy()
        self.message = ""
        self.update()

    def clear(self, message):
        self.image = QImage()
        self.message = message
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#090e14"))
        if self.image.isNull():
            painter.setPen(QColor("#a8bbce"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            scale = min(
                self.width() / self.image.width(), self.height() / self.image.height()
            )
            w, h = self.image.width() * scale, self.image.height() * scale
            painter.drawImage(
                QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h),
                self.image,
            )
        painter.end()


class CameraPanel(QWidget):
    def __init__(self, get_ego, preview, parent=None, backend=None, metadata=None):
        super().__init__(parent)
        self.get_ego = get_ego
        self.preview = preview
        self.backend = backend or WindowCapture()
        self.metadata = metadata or CameraReceiver()
        self.window_backend = self.backend
        self.last_sequence = 0
        self.camera = None
        self.last_meta = 0.0
        self.running = False
        layout = QVBoxLayout(self)
        title = QLabel("前视预览 · 游戏当前视角")
        title.setStyleSheet("font-size:17px;font-weight:bold")
        layout.addWidget(title)
        note = QLabel(
            "请在游戏中切到驾驶舱并将视线回正。\n捕获仅针对 ETS2 窗口，不切换前台。\n画面可包含仪表、后视镜和 HUD；不是独立离屏前视传感器。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.independent = QCheckBox("实验：第二视口独立输出")
        self.independent.setToolTip(
            "需安装显示前分离插件和双视口配置。启用时游戏仅显示左视口，查看器接收右视口；停止预览不改变游戏的单驾驶舱显示。第二视口仍继承主相机变化。"
        )
        try:
            state_path = (
                Path(__file__).resolve().parents[2]
                / "output/camera/multiview-experiment/state.json"
            )
            experiment_active = json.loads(
                state_path.read_text(encoding="utf-8-sig")
            ).get("active", False)
        except (OSError, ValueError):
            experiment_active = False
        self.independent.setEnabled(experiment_active)
        if not experiment_active:
            self.independent.setToolTip("已恢复原生单视图；独立视口实验已停用。")
        layout.addWidget(self.independent)
        self.start_button = QPushButton("开始预览")
        self.start_button.clicked.connect(self.start)
        layout.addWidget(self.start_button)
        self.stop_button = QPushButton("停止预览")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.setEnabled(False)
        layout.addWidget(self.stop_button)
        self.save_button = QPushButton("保存当前图像与参数")
        self.save_button.clicked.connect(self.save)
        self.save_button.setEnabled(False)
        layout.addWidget(self.save_button)
        self.status = QLabel("预览关闭；不会自动捕获或保存画面。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.parameters = QLabel("相机参数：等待")
        self.parameters.setWordWrap(True)
        layout.addWidget(self.parameters)
        tip = QLabel(
            "可拖动地图与图像之间的分隔条调整大小。保持游戏窗口恢复状态；最小化可能停止出帧。\n\n图像按原始宽高比显示，保存时保留捕获分辨率。图像与插件参数独立采样，尚未严格同步。"
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.independent.toggled.connect(self.mode_changed)

    def mode_changed(self, enabled):
        self.stop()
        if enabled:
            from ets2pilot.perception.render_capture import RenderCapture

            self.backend = RenderCapture()
        else:
            self.backend = self.window_backend

    def start(self):
        self.stop()
        try:
            ego = self.get_ego()
            if not ego.producer_pid:
                raise RuntimeError("请先启动游戏并连接 Ego 遥测")
            self.backend.start(ego.producer_pid)
            self.running = True
            self.last_sequence = 0
            self.preview.clear("等待游戏窗口出帧…")
            self.preview.show()
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.status.setText("正在连接游戏窗口…")
            self.timer.start()
        except Exception as error:
            self.stop()
            self.status.setText("未开始：" + str(error))

    def tick(self):
        frame, error = self.backend.latest()
        now = time.monotonic()
        ego = self.get_ego()
        if ego.producer_pid != self.backend.pid:
            self.stop()
            self.status.setText("游戏进程变化，预览已停止")
            return
        if error:
            self.stop()
            self.status.setText("捕获停止：" + error)
            return
        if frame is None or now - frame.received > 1:
            self.save_button.setEnabled(False)
            self.preview.clear("等待新画面；请检查游戏是否最小化或停止渲染")
            self.status.setText("尚无新画面；不显示旧帧")
            return
        if frame.sequence != self.last_sequence:
            self.preview.set_frame(frame)
            self.last_sequence = frame.sequence
        self.save_button.setEnabled(True)
        fps = frame.sequence / max(0.01, now - self.backend.started)
        self.status.setText(
            f"捕获中 · PID {self.backend.pid}\n{frame.width} × {frame.height} · {fps:.1f} FPS\n帧 {frame.sequence} · 接收后 {(now-frame.received)*1000:.0f} ms\n当前视角由游戏决定"
        )
        if now - self.last_meta > 0.5:
            self.last_meta = now
            try:
                self.camera = (
                    self.metadata.poll(self.backend.pid)
                    if getattr(self.backend, "metadata_supported", True)
                    else None
                )
            except (OSError, RuntimeError, ValueError):
                self.metadata.close()
                self.camera = None
            if self.camera:
                x, y, z = self.camera.position
                self.parameters.setText(
                    f"插件相机参数 · 帧 {self.camera.frame}\nFOV 原始值 {self.camera.fov:.4f}\n世界位置 {x:.1f}, {y:.1f}, {z:.1f}\n投影矩阵已读取；未与图像严格同步"
                )
            else:
                self.parameters.setText(
                    "第二视口相机参数尚未标定，不能把主相机参数当训练标注"
                    if self.independent.isChecked()
                    else "相机参数不可用；窗口图像仍可独立预览"
                )

    def stop(self):
        self.timer.stop()
        self.running = False
        try:
            self.backend.stop()
        except Exception as error:
            self.status.setText("释放捕获失败：" + str(error))
        self.metadata.close()
        self.camera = None
        self.last_meta = 0.0
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.preview.clear("预览已停止")
        self.preview.hide()
        self.status.setText("预览已停止")
        self.parameters.setText("相机参数：等待")

    def save(self):
        frame, _ = self.backend.latest()
        if frame is None or time.monotonic() - frame.received > 1:
            return
        directory = Path(__file__).resolve().parents[2] / "output/camera"
        directory.mkdir(parents=True, exist_ok=True)
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "保存游戏画面",
            str(directory / time.strftime("front-%Y%m%d-%H%M%S.png")),
            "PNG (*.png)",
        )
        if not filename:
            return
        try:
            image = QImage(
                frame.pixels,
                frame.width,
                frame.height,
                frame.width * 4,
                QImage.Format.Format_RGB32,
            )
            if not image.save(filename):
                raise OSError("图像保存失败")
            info = dict(
                source=(
                    "native second viewport"
                    if self.independent.isChecked()
                    else "Windows Graphics Capture / current ETS2 view"
                ),
                pid=self.backend.pid,
                width=frame.width,
                height=frame.height,
                sequence=frame.sequence,
                received_monotonic=frame.received,
                capture_timespan=frame.source_time,
                camera=asdict(self.camera) if self.camera else None,
                ego=asdict(self.get_ego()),
                synchronization="independent samples; not frame synchronized",
            )
            Path(filename).with_suffix(".json").write_text(
                json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.status.setText("图像与参数已保存：" + filename)
        except (OSError, ValueError) as error:
            self.status.setText("保存失败：" + str(error))
