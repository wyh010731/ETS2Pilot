"""Receding-horizon speed control with bounded signed pedal commands."""
import math

import numpy as np
import osqp
import scipy.sparse as sp

from .tracking import TrackingError


class LongitudinalMPC:
    horizon = 20
    step_time = .15
    pedal_gain = 3.5
    pedal_rate = .65

    def __init__(self):
        self.solver = None
        self.reset()

    def reset(self):
        self.applied = 0.
        self.previous_speed = None
        self.disturbance = 0.
        self.diagnostics = {}

    def step(self, speed, dt, target=None, reference=None):
        if target is None:
            self.reset()
            return 0., 0.
        if not all(math.isfinite(v) for v in (speed, dt, target)) or dt <= 0. or target < 0.:
            raise TrackingError('纵向 MPC 输入无效')
        if target == 0.:
            self.reset()
            self.diagnostics = {'status': 'stop_hold'}
            return 0., min(.4, max(.2, .16*speed))

        if self.previous_speed is not None and dt <= .25:
            observed = (speed-self.previous_speed)/dt-self.pedal_gain*self.applied
            self.disturbance += dt/(1.+dt)*(np.clip(observed, -.8, .8)-self.disturbance)
        self.previous_speed = speed
        n = self.horizon
        if self.solver is None:
            self.response = self.pedal_gain*self.step_time*np.tril(np.ones((n, n)))
            difference = np.eye(n)-np.eye(n, k=-1)
            cost = self.response.T @ self.response+.35*np.eye(n)+6.*difference.T @ difference
            self.solver = osqp.OSQP()
            self.solver.setup(P=sp.csc_matrix(np.triu(2.*cost)), q=np.zeros(n),
                              A=sp.csc_matrix(np.vstack((np.eye(n), difference))),
                              l=np.zeros(2*n), u=np.zeros(2*n),
                              verbose=False, eps_abs=1e-5, eps_rel=1e-5)
        error = speed+self.disturbance*self.step_time*np.arange(1, n+1)
        error -= target if reference is None else reference
        linear = 2.*(self.response.T @ error)
        linear[0] -= 12.*self.applied
        increments = np.full(n, self.pedal_rate*self.step_time)
        increments[0] = self.pedal_rate*min(dt, .1)
        anchor = np.zeros(n)
        anchor[0] = self.applied
        self.solver.update(q=linear, l=np.r_[np.full(n, -.4), anchor-increments],
                           u=np.r_[np.full(n, .35), anchor+increments])
        result = self.solver.solve(raise_error=False)
        self.diagnostics = dict(status=result.info.status, solve_ms=1000.*result.info.run_time,
                                disturbance=float(self.disturbance))
        if result.info.status_val not in (1, 2) or result.x is None or not np.isfinite(result.x).all():
            raise TrackingError('纵向 MPC 求解失败：'+result.info.status)
        effort = float(np.clip(result.x[0], max(-.4, self.applied-increments[0]),
                               min(.35, self.applied+increments[0])))
        self.applied = effort
        return max(0., effort), max(0., -effort)
