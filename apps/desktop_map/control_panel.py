"""Manual control panel, reusing the command writer without changing map rendering."""

import time
import json
from dataclasses import asdict
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QDoubleSpinBox,
    QFormLayout,
    QPushButton,
    QCheckBox,
)
from ets2pilot.telemetry.control import (
    ControlCommand,
    ControlWriter,
    ControlFeedbackReader,
    NAME,
    SIZE,
)
from ets2pilot.telemetry.receiver import MappingReader
from ets2pilot.telemetry.game_window import GameWindow


class ControlPanel(QWidget):
    def __init__(self, get_ego, parent=None, writer_factory=ControlWriter, probe=None):
        super().__init__(parent)
        self.get_ego = get_ego
        self.writer_factory = writer_factory
        self.trace_enabled = writer_factory is ControlWriter
        self.require_input_ready = writer_factory is ControlWriter
        self.game_window = GameWindow()
        self.feedback_snapshot = None
        self.waiting_input = False
        self.background_focus_pid = 0
        self.probe = probe or self.plugin_available
        self.feedback_reader = ControlFeedbackReader()
        self.writer = None
        self.session = None
        self.deadline = 0.0
        self.trace = None
        self.last_native = None
        layout = QVBoxLayout(self)
        title = QLabel("手动三轴控制")
        title.setStyleSheet("font-size:18px;font-weight:bold")
        layout.addWidget(title)
        self.background_toggle = QCheckBox("后台控车（不切换前台）")
        self.background_toggle.setToolTip(
            "通知游戏恢复输入处理，但不激活游戏窗口；Windows 前台仍属于查看器。"
        )
        self.background_toggle.toggled.connect(self.background_changed)
        layout.addWidget(self.background_toggle)
        self.connection = QLabel("正在检查连接…")
        self.connection.setWordWrap(True)
        layout.addWidget(self.connection)
        self.vehicle_label = QLabel("车辆状态：未获取")
        self.vehicle_label.setWordWrap(True)
        layout.addWidget(self.vehicle_label)
        self.action_buttons = {}
        for key, label, bits, seconds in [
            ("engine", "通电并启动发动机", 3, 3.0),
            ("parking", "切换驻车制动", 4, 0.3),
            ("drive", "选择前进档", 8, 0.3),
            ("neutral", "选择空档", 16, 0.3),
        ]:
            button = QPushButton(label)
            button.clicked.connect(
                lambda checked=False, b=bits, t=seconds: self.start(
                    buttons=b, seconds=t
                )
            )
            layout.addWidget(button)
            self.action_buttons[key] = button
        form = QFormLayout()
        self.steering = self.axis(-1, 1, 0.01)
        self.throttle = self.axis(0, 1, 0.01)
        self.brake = self.axis(0, 1, 0.01)
        self.duration = self.axis(0.1, 10, 0.1)
        self.duration.setValue(1)
        self.duration.setSuffix(" 秒")
        for label, widget in [
            ("转向", self.steering),
            ("油门", self.throttle),
            ("制动", self.brake),
            ("执行时长", self.duration),
        ]:
            form.addRow(label, widget)
        layout.addLayout(form)
        self.throttle.valueChanged.connect(
            lambda value: self.brake.setValue(0) if value > 0 else None
        )
        self.brake.valueChanged.connect(
            lambda value: self.throttle.setValue(0) if value > 0 else None
        )
        self.start_button = QPushButton("执行定时控制")
        self.start_button.clicked.connect(self.start)
        layout.addWidget(self.start_button)
        self.stop_button = QPushButton("停止并归零（Esc）")
        self.stop_button.setStyleSheet(
            "background:#743d43;font-weight:bold;padding:10px"
        )
        self.stop_button.clicked.connect(lambda: self.stop("已停止，自动输入归零"))
        layout.addWidget(self.stop_button)
        reset = QPushButton("重置参数")
        reset.clicked.connect(lambda: self.stop("参数已归零"))
        layout.addWidget(reset)
        self.status = QLabel("控车关闭；启动查看器不会发送控制命令。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.feedback_label = QLabel("游戏侧回执：等待")
        self.feedback_label.setWordWrap(True)
        layout.addWidget(self.feedback_label)
        note = QLabel(
            "转向为游戏归一化输入，不是车轮角。\n油门与制动互斥。\n\n普通模式执行时切回游戏；后台模式保留当前前台窗口。输入回调恢复才开始计时。\n执行期间以 30 Hz 发送；时长结束、Ego 暂停/断流或切换会话时自动停止。\n\n停止会撤销插件输入，不是制动停车。Esc 在本查看器获得焦点时有效。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(1000)
        self.poll_timer.timeout.connect(self.refresh)
        self.poll_timer.start()
        self.shortcut = QShortcut(QKeySequence("Esc"), self.window())
        self.shortcut.activated.connect(lambda: self.stop("已停止，自动输入归零"))
        QTimer.singleShot(0, self.refresh)

    def background_changed(self, enabled):
        self.stop("后台输入设置已变更，当前操作已停止")

    @staticmethod
    def axis(low, high, step):
        widget = QDoubleSpinBox()
        widget.setRange(low, high)
        widget.setDecimals(2)
        widget.setSingleStep(step)
        return widget

    @staticmethod
    def plugin_available():
        reader = MappingReader(NAME, size=SIZE)
        try:
            return reader.open()
        finally:
            reader.close()

    def show_feedback(self):
        try:
            feedback = self.feedback_reader.read()
            self.feedback_snapshot = feedback
            if feedback is None:
                self.feedback_label.setText(
                    "游戏侧回执：不可用；更新控车插件后重启游戏。"
                )
            elif feedback["age_ms"] > 1000:
                self.feedback_label.setText(
                    "游戏输入回调未更新；执行时将尝试恢复，请确认处于驾驶场景。"
                )
            else:
                if self.writer is not None and feedback.get(
                    "writer_session"
                ) == getattr(self.writer, "session", None):
                    self.last_native = feedback
                axes = feedback["axes"]
                self.feedback_label.setText(
                    f"游戏侧：{feedback['message']}\n输入帧 {feedback['frames']} · 命令 {feedback['command_sequence']}\n转向 {axes[0]:.2f} · 油门 {axes[1]:.2f} · 制动 {axes[2]:.2f}"
                )
        except (OSError, RuntimeError) as error:
            self.feedback_label.setText("回执读取失败：" + str(error))

    def show_vehicle(self, ego):
        def flag(value, on, off):
            return "未获取" if value is None else on if value else off

        gear = (
            "未获取"
            if ego.gear is None
            else (
                "空档"
                if ego.gear == 0
                else f"前进 {ego.gear}" if ego.gear > 0 else f"倒档 {abs(ego.gear)}"
            )
        )
        rpm = "未获取" if ego.engine_rpm is None else f"{ego.engine_rpm:.0f} RPM"
        pedal = lambda value: "未获取" if value is None else f"{value:.2f}"
        self.vehicle_label.setText(
            f"发动机：{flag(ego.engine_enabled,'运行','关闭')} · 供电：{flag(ego.electric_enabled,'开','关')}\n驻车制动：{flag(ego.parking_brake,'已拉起','已释放')} · 档位：{gear}\n转速：{rpm}\n实际输入：油门 {pedal(ego.effective_throttle)} · 制动 {pedal(ego.effective_brake)}"
        )
        self.action_buttons["parking"].setText(
            "释放驻车制动"
            if ego.parking_brake is True
            else (
                "拉起驻车制动"
                if ego.parking_brake is False
                else "切换驻车制动（状态未知）"
            )
        )

    def refresh(self):
        self.show_feedback()
        try:
            available = self.probe()
            ego = self.get_ego()
            self.show_vehicle(ego)
            self.connection.setText(
                ("控车插件：已连接" if available else "控车插件：未加载（请重启游戏）")
                + "\nEgo："
                + ego.message
            )
            ready = (
                self.writer is None
                and available
                and ego.usable
                and time.monotonic() - ego.received_monotonic <= 0.25
            )
            self.start_button.setEnabled(ready)
            for key, button in self.action_buttons.items():
                known = (
                    ego.engine_enabled is not None
                    if key == "engine"
                    else (
                        ego.parking_brake is not None
                        if key == "parking"
                        else ego.gear is not None
                    )
                )
                button.setEnabled(
                    ready and known and (key != "engine" or not ego.engine_enabled)
                )
        except (OSError, RuntimeError) as error:
            self.connection.setText(str(error))
            self.start_button.setEnabled(False)
            for button in self.action_buttons.values():
                button.setEnabled(False)

    def start(self, _checked=False, *, buttons=0, seconds=None):
        if self.writer is not None:
            return
        try:
            self.command = (
                ControlCommand(buttons=buttons)
                if buttons
                else ControlCommand(
                    self.steering.value(), self.throttle.value(), self.brake.value()
                )
            ).validate()
            ego = self.get_ego()
            if not ego.usable or time.monotonic() - ego.received_monotonic > 0.25:
                raise RuntimeError("需要实时、有效的驾驶 Ego")
            self.writer = self.writer_factory()
            self.writer.background = self.background_toggle.isChecked()
            if self.writer.background:
                if not self.game_window.notify_active(ego.producer_pid, True):
                    raise RuntimeError("无法通知游戏恢复后台输入")
                self.background_focus_pid = ego.producer_pid
            self.last_native = None
            if self.trace_enabled:
                try:
                    trace_path = (
                        Path(__file__).resolve().parents[2]
                        / "log/telemetry/viewer-control-trace.jsonl"
                    )
                    trace_path.parent.mkdir(parents=True, exist_ok=True)
                    self.trace = trace_path.open("w", encoding="utf-8")
                except OSError:
                    self.trace = None
            self.session = (ego.session, ego.time_epoch)
            self.run_seconds = self.duration.value() if seconds is None else seconds
            self.waiting_input = self.require_input_ready
            self.wait_deadline = time.monotonic() + 8.0
            self.wait_frame = (self.feedback_snapshot or {}).get("frames", 0)
            self.deadline = (
                0.0 if self.waiting_input else time.monotonic() + self.run_seconds
            )
            if (
                self.waiting_input
                and not self.writer.background
                and self.game_window.foreground_pid() != ego.producer_pid
            ):
                self.game_window.activate(ego.producer_pid)
            for widget in (self.steering, self.throttle, self.brake, self.duration):
                widget.setEnabled(False)
            self.start_button.setEnabled(False)
            self.background_toggle.setEnabled(False)
            for button in self.action_buttons.values():
                button.setEnabled(False)
            self.tick()
            if self.writer is not None:
                self.timer.start()
        except (OSError, RuntimeError, ValueError) as error:
            self.stop("未执行/已停止：" + str(error))

    def tick(self):
        self.show_feedback()
        if self.writer is None:
            return
        if not self.waiting_input and time.monotonic() >= self.deadline:
            self.stop("执行结束，自动输入已归零")
            return
        ego = self.get_ego()
        self.show_vehicle(ego)
        if self.waiting_input:
            if time.monotonic() >= self.wait_deadline:
                self.stop("未执行：游戏输入回调未恢复，请检查驾驶场景和插件连接")
                return
            if (ego.session, ego.time_epoch) != self.session:
                self.stop("等待期间 Ego 会话变化，未执行")
                return
            ack = self.feedback_snapshot
            fresh = (
                ack is not None
                and ack.get("active")
                and ack.get("age_ms", 10000) <= 250
                and ack.get("frames", 0) > self.wait_frame
                and ack.get("writer_session") == getattr(self.writer, "session", None)
            )
            background = getattr(self.writer, "background", False)
            if (
                background
                and ego.usable
                and time.monotonic() - ego.received_monotonic <= 0.25
            ):
                try:
                    self.writer.send(ControlCommand(), ego)
                except BlockingIOError:
                    pass
                except (OSError, RuntimeError, ValueError) as error:
                    self.stop("后台就绪失败：" + str(error))
                    return
            if not (
                fresh
                and ego.usable
                and time.monotonic() - ego.received_monotonic <= 0.25
                and (
                    background or self.game_window.foreground_pid() == ego.producer_pid
                )
            ):
                self.status.setText(
                    "等待后台输入回调恢复…仅发布中性准备命令。"
                    if background
                    else "等待游戏输入就绪…请切回游戏驾驶画面。\n此时仅中性命令，执行时长尚未开始。"
                )
                return
            self.waiting_input = False
            self.deadline = time.monotonic() + self.run_seconds
        if (
            self.require_input_ready
            and not getattr(self.writer, "background", False)
            and self.game_window.foreground_pid() != ego.producer_pid
        ):
            self.stop("游戏失去前台焦点，自动输入已释放")
            return
        if self.command.buttons == 3 and ego.engine_enabled is True:
            self.stop("遥测确认发动机运行，启动命令已释放")
            return
        if (
            not ego.usable
            or (ego.session, ego.time_epoch) != self.session
            or time.monotonic() - ego.received_monotonic > 0.25
        ):
            self.stop("Ego 暂停、断流或会话变化，已停止")
            return
        try:
            self.writer.send(self.command, ego)
            if self.trace is not None:
                try:
                    self.trace.write(
                        json.dumps(
                            dict(
                                monotonic=time.monotonic(),
                                command=asdict(self.command),
                                background=getattr(self.writer, "background", False),
                                foreground_pid=self.game_window.foreground_pid(),
                                ego=asdict(ego),
                                native=self.last_native,
                            ),
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    self.trace.flush()
                except OSError:
                    self.trace.close()
                    self.trace = None
            self.status.setText(
                f"发送中 · 剩余 {max(0,self.deadline-time.monotonic()):.1f} 秒\n动作 {self.command.buttons} · 转向 {self.command.steering:.2f} · 油门 {self.command.throttle:.2f} · 制动 {self.command.brake:.2f}\n命令已写入，实际执行以游戏为准。"
            )
        except BlockingIOError:
            self.status.setText("命令写入忙，下一周期重试；旧命令仍受有效期限制。")
        except (OSError, RuntimeError, ValueError) as error:
            self.stop("已停止：" + str(error))

    def stop(self, message="已停止"):
        self.timer.stop()
        self.background_toggle.setEnabled(True)
        self.waiting_input = False
        if self.trace is not None:
            self.trace.close()
            self.trace = None
        if self.writer is not None and self.last_native is not None:
            message += "；最后游戏回执：" + self.last_native["message"]
        writer, self.writer = self.writer, None
        if writer is not None:
            try:
                writer.close()
            except (OSError, RuntimeError) as error:
                message += f"；释放失败：{error}，旧命令将在有效期内过期"
        if self.background_focus_pid:
            # Give the game a chance to consume the neutral packet before notifying loss of input focus.
            neutral_confirmed = not self.trace_enabled
            if self.trace_enabled and writer is not None:
                until = time.monotonic() + 0.2
                while time.monotonic() < until:
                    try:
                        ack = self.feedback_reader.read()
                        if (
                            ack
                            and ack["writer_session"] == writer.session
                            and ack["command_sequence"] >= writer.sequence
                            and not ack["enabled"]
                        ):
                            neutral_confirmed = True
                            break
                    except (OSError, RuntimeError):
                        break
                    time.sleep(0.005)
            if (
                neutral_confirmed
                and self.game_window.foreground_pid() != self.background_focus_pid
            ):
                self.game_window.notify_active(self.background_focus_pid, False)
            self.background_focus_pid = 0
        for widget in (self.steering, self.throttle, self.brake, self.duration):
            widget.setEnabled(True)
        self.steering.setValue(0)
        self.throttle.setValue(0)
        self.brake.setValue(0)
        self.status.setText(message)
        self.refresh()

    def shutdown(self):
        self.stop("窗口关闭，控车已停止")
        self.poll_timer.stop()
        self.feedback_reader.close()
