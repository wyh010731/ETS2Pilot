"""Finite-horizon preview LQR for lateral tracking in normalized input space."""
import math
import time

import numpy as np
from scipy.linalg import solve_discrete_are

from .mpc import MPCConfig


class LateralLQR:
    def __init__(self, config=MPCConfig()):
        self.config = config
        self.reset()

    def reset(self):
        self.actuator = 0.
        self.diagnostics = {}

    def step(self, error, heading, speed, curvatures, previous, dt, measured, speeds):
        started = time.perf_counter()
        config = self.config
        if dt <= 0 or not all(math.isfinite(value) for value in
                              (error, heading, speed, previous, dt, *curvatures, *speeds)):
            raise ValueError('LQR 输入无效')
        model_blend = min(1., max(0., (6.-speed)/3.))
        gain = 1.+.95*model_blend
        tau = config.actuator_tau+1.4*model_blend
        if measured is None:
            self.actuator += (1.-math.exp(-dt/tau))*(gain*previous-self.actuator)
        else:
            self.actuator = max(-1., min(1., measured))
        if speed < .5:
            self.diagnostics = dict(status='standstill')
            return 0.

        peak = max(abs(value) for value in curvatures)
        low_speed = min(1., max(0., (8.-speed)/3.))
        tight = min(1., max(0., (peak-.025)/.045))
        unwind = min(1., max(0., (abs(self.actuator)-.35)/.40))
        rate = config.input_rate+config.tight_turn_extra_rate*low_speed*max(tight, unwind)
        change = rate*min(dt, .1)
        limit = max(config.input_limit+config.tight_turn_extra_limit*low_speed*tight,
                    abs(previous)-change)

        decay = math.exp(-config.step/tau)
        b = np.array([0., 0., gain*(1.-decay)])
        q = np.diag([.08+.12*low_speed, 12., 400.])
        effort_weight = 650.-250.*low_speed
        terminal_distance = max(.5, speeds[-1])*config.step
        terminal_model = np.array([[1., terminal_distance, 0.],
                                   [0., 1., terminal_distance*config.curvature_gain],
                                   [0., 0., decay]])
        p = solve_discrete_are(terminal_model, b[:, None], q, [[effort_weight]])
        offset = p[:, 2]*curvatures[-1]/config.curvature_gain
        for velocity, curvature in reversed(tuple(zip(speeds, curvatures))):
            distance = velocity*config.step
            a = np.array([[1., distance, 0.],
                          [0., 1., distance*config.curvature_gain],
                          [0., 0., decay]])
            actuator_ref = -curvature/config.curvature_gain
            command_ref = actuator_ref/gain
            disturbance = np.array([0., distance*curvature, 0.])
            projection = b @ p
            denominator = effort_weight+projection @ b
            feedback = projection @ a / denominator
            future_offset = p @ disturbance+offset
            feedforward = (b @ future_offset-effort_weight*command_ref) / denominator
            offset = a.T @ future_offset-denominator*feedback*feedforward
            offset[2] -= q[2, 2]*actuator_ref
            p = q+a.T @ p @ a-denominator*np.outer(feedback, feedback)
        state = np.array([error, heading, self.actuator])
        raw = -feedback @ state-feedforward
        command = float(np.clip(raw, max(-limit, previous-change), min(limit, previous+change)))
        self.diagnostics = dict(status='lqr', solve_ms=(time.perf_counter()-started)*1000,
                                input_limit=limit, input_rate=rate, raw=float(raw),
                                preview_peak_curvature=peak, preview_end_speed=speeds[-1])
        return command
