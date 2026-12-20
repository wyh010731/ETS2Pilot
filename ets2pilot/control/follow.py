"""Compute one control cycle. The caller owns the input lease and UI lifecycle."""
from dataclasses import dataclass

from ets2pilot.telemetry.control import ControlCommand

from .longitudinal_mpc import LongitudinalMPC
from .tracking import TrackingError
from .mpc import LateralMPC, prediction_speeds, reference_curvatures
from .speed_plan import plan_speed, ramp_speed, tracking_speed_request
from .traffic_follow import TrafficFollower, TrafficLimit


@dataclass(frozen=True)
class FollowResult:
    command: ControlCommand
    target_speed: float | None = None
    speed_method: str = ''
    message: str = ''
    traffic: TrafficLimit | None = None


class FollowController:
    def __init__(self):
        self.speed_controller = LongitudinalMPC()
        self.lateral = LateralMPC(terminal_lqr=True)
        self.reset()

    def reset(self, simple_automatic=False):
        self.speed_controller.reset()
        self.lateral.reset()
        self.simple_automatic = simple_automatic
        self.drive_request_since = None
        self.speed_plan = None
        self.smoothed_speed = None
        self.speed_ramp_rate = 0.
        self.curvatures = None
        self.traffic = TrafficFollower()

    def step(self, state, ego, now, dt, previous, cruise=None, scene=None):
        self.curvatures = None
        if ego.speed_mps is None or ego.speed_mps < -.1 or (ego.gear is not None and ego.gear < 0):
            raise TrackingError('车速不可用或车辆正在倒退')
        speed = max(0., ego.speed_mps)
        traffic = self.traffic.step(state, ego, scene, now) if cruise is not None and scene is not None else None
        if cruise is not None and ego.gear == 0:
            if traffic is not None and (not traffic.allow_acceleration or
                                        (traffic.speed is not None and traffic.speed <= .3)):
                self.drive_request_since = None
                self.smoothed_speed = 0.
                self.speed_ramp_rate = 0.
                _, brake = self.speed_controller.step(speed, dt, 0.)
                return FollowResult(ControlCommand(brake=brake), 0., '停车保持', traffic=traffic)
            return self._start_from_neutral(ego, now)
        self.drive_request_since = None
        target = None
        method = ''
        if cruise is not None:
            if self.speed_plan is None or self.speed_plan[1] is not state.points or now-self.speed_plan[0] >= .2:
                requested, method = plan_speed(state.points, ego, cruise)
                self.speed_plan = (now, state.points, max(.01, requested), method)
            target, method = self.speed_plan[2:]

        usable_speed_plan = method in ('速度 QP', '制动包络', '巡航')
        hold_exit_speed = bool(self.lateral.diagnostics.get('unwinding')) and speed >= .5
        goal = target
        if target is not None:
            if usable_speed_plan:
                requested = tracking_speed_request(target, cruise, state.error)
                goal = requested
                current = speed if self.smoothed_speed is None else self.smoothed_speed
                target, self.speed_ramp_rate = ramp_speed(requested, current, self.speed_ramp_rate, dt)
                target = max(.01, target)
            else:
                self.speed_ramp_rate = 0.
            if hold_exit_speed and goal > speed:
                goal = speed
                if target > speed:
                    target = speed
                    self.speed_ramp_rate = min(0., self.speed_ramp_rate)
                    method = '出弯回正 · 暂缓加速'
            if traffic is not None and traffic.speed is not None:
                limit = 0. if speed < .3 and traffic.speed <= .3 else traffic.speed
                goal = min(goal, limit)
                if limit <= target:
                    target = limit
                    method = traffic.status
                    self.speed_ramp_rate = 0.
            self.smoothed_speed = target
        measured = -ego.effective_steering if ego.effective_steering is not None else None
        speeds = prediction_speeds(speed, target, self.lateral.config)
        self.curvatures = reference_curvatures(state, ego, self.lateral.config, speeds)
        steering = self.lateral.step(state.signed_error, state.signed_heading, speed,
                                    self.curvatures, previous, dt, measured, speeds)
        reference = None
        if target is not None and target > 0.:
            reference = []
            next_speed, rate = target, self.speed_ramp_rate
            for _ in range(self.speed_controller.horizon):
                next_speed, rate = ramp_speed(goal, next_speed, rate, self.speed_controller.step_time)
                if traffic is not None and traffic.speed is not None:
                    next_speed = min(next_speed, traffic.speed)
                reference.append(next_speed)
        throttle, brake = self.speed_controller.step(speed, dt, target, reference)
        if (usable_speed_plan and speed < min(.3, target) and brake == 0.
                and ego.engine_enabled is True and ego.parking_brake is False
                and ego.gear is not None and ego.gear > 0):
            throttle = max(throttle, .35)
        if traffic is not None and (not traffic.allow_acceleration or
                                    (traffic.speed is not None and speed >= traffic.speed)):
            throttle = 0.
        if hold_exit_speed:
            throttle = 0.
        self.speed_controller.applied = throttle-brake
        return FollowResult(ControlCommand(steering=steering, throttle=throttle, brake=brake),
                            target, method, traffic=traffic)

    def _start_from_neutral(self, ego, now):
        if (ego.speed_mps is None or abs(ego.speed_mps) > .1 or ego.engine_enabled is not True
                or ego.parking_brake is not False):
            raise TrackingError('空挡起步需要车辆静止、发动机运行且驻车已释放')
        if self.drive_request_since is None:
            self.drive_request_since = now
        if now-self.drive_request_since >= 3.:
            brake = ego.effective_brake
            if brake is not None and brake > .1:
                raise TrackingError(f'起步未完成，实际制动 {brake:.0%}，请检查制动输入')
            raise TrackingError('起步未完成，游戏仍反馈空挡，请检查变速箱设置')
        if self.simple_automatic:
            return FollowResult(ControlCommand(throttle=.35), message='简单自动挡起步，等待车辆响应')
        return FollowResult(ControlCommand(buttons=8), message='正在选择前进挡，等待游戏确认')
