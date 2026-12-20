"""Constrained lateral MPC in normalized ETS2 input space.

Positive reference curvature/heading/error means left. Plugin input is reversed
by the current profile. Curvature gain is identified; actuator tau is provisional.
"""

from dataclasses import dataclass
import math, time
import numpy as np
from scipy.linalg import solve_discrete_are
import scipy.sparse as sp
import osqp


@dataclass(frozen=True)
class MPCConfig:
    horizon: int = 50
    step: float = 0.1
    curvature_gain: float = 0.1436 * 1.10
    actuator_tau: float = 3.5
    input_limit: float = 0.35
    input_rate: float = 0.15
    tight_turn_extra_limit: float = 0.30
    tight_turn_extra_rate: float = 0.23


class LateralMPC:
    def __init__(self, config=MPCConfig(), *, terminal_lqr=False):
        self.config = config
        self.terminal_lqr = terminal_lqr
        self.reset()

    def reset(self):
        self.actuator = 0.0
        self.last_solution = None
        self.diagnostics = {}
        self.solver = None
        self.turn_recent = False

    def step(self, error, heading, speed, curvatures, previous, dt, measured=None, speeds=None):
        started = time.perf_counter()
        c = self.config
        n = c.horizon
        speeds = (speed,) * n if speeds is None else tuple(speeds)
        values = (error, heading, speed, previous, dt, *curvatures, *speeds)
        if (
            not all(math.isfinite(v) for v in values)
            or dt <= 0
            or speed < 0
            or len(curvatures) != n
            or len(speeds) != n
            or min(speeds) < 0
        ):
            raise ValueError("MPC输入无效")
        if abs(previous) > c.input_limit + c.tight_turn_extra_limit + 1e-6:
            raise ValueError("MPC上次输入超限")
        # Low-speed command-to-effective-input fit from synchronized game traces.
        low_speed_model = min(1.0, max(0.0, (6.0 - speed) / 3.0))
        actuator_gain = 1.0 + 0.95 * low_speed_model
        actuator_tau = c.actuator_tau + 1.4 * low_speed_model
        alpha = 1 - math.exp(-min(dt, 0.1) / actuator_tau)
        self.actuator += alpha * (actuator_gain * previous - self.actuator)
        if measured is not None and math.isfinite(measured):
            self.actuator = max(-1.0, min(1.0, measured))
        if speed < 0.5:
            self.diagnostics = dict(status="standstill", solve_ms=0.0)
            return 0.0
        peak = max(abs(k) for k in curvatures)
        low_speed = min(1.0, max(0.0, (8.0 - speed) / 3.0))
        tight_turn = min(1.0, max(0.0, (peak - 0.025) / 0.045))
        curvature_now = curvatures[0]
        expected_steering = -curvature_now / c.curvature_gain
        residual = self.actuator - expected_steering
        pending = actuator_gain * previous - expected_steering
        if abs(curvature_now) >= .025:
            self.turn_recent = True
        elif max(abs(residual), abs(pending)) < .12 and abs(heading) < .06:
            self.turn_recent = False
        unwinding = self.turn_recent and abs(curvature_now) < .025
        input_rate = c.input_rate + c.tight_turn_extra_rate * low_speed * tight_turn
        # Reserve the faster rate for returning from the corner. A later
        # correction in the other direction retains the regular rate.
        unwind_rate = max(input_rate, c.input_rate + c.tight_turn_extra_rate * low_speed)
        unwind_direction = residual if abs(residual) >= .12 else pending
        increase_rate = unwind_rate if unwinding and unwind_direction < -.12 else input_rate
        decrease_rate = unwind_rate if unwinding and unwind_direction > .12 else input_rate
        nominal_limit = c.input_limit + c.tight_turn_extra_limit * low_speed * tight_turn
        # Ramp back into the tighter envelope when leaving a turn.
        return_rate = decrease_rate if previous > 0 else increase_rate
        input_limit = max(nominal_limit, abs(previous) - return_rate * min(dt, 0.1))
        # e_dot=v*heading; heading_dot=v*k_ref+v*gain*u_actual.
        a = np.array(
            [
                [1.0, speed * c.step, 0.0],
                [0.0, 1.0, speed * c.curvature_gain * c.step],
                [0.0, 0.0, math.exp(-c.step / actuator_tau)],
            ]
        )
        b = np.array([0.0, 0.0, actuator_gain * (1 - a[2, 2])])
        x = np.array([error, heading, self.actuator])
        sensitivity = np.zeros((3, n))
        h = np.zeros((n, n))
        g = np.zeros(n)
        q = np.diag([4.0, 12.0, 0.02])
        lateral_prediction = np.zeros((n, n))
        lateral_offset = np.zeros(n)
        for i in range(n):
            distance = speeds[i] * c.step
            a[0, 1] = distance
            a[1, 2] = distance * c.curvature_gain
            x = a @ x + np.array([0.0, distance * curvatures[i], 0.0])
            sensitivity = a @ sensitivity
            sensitivity[:, i] += b
            lateral_prediction[i] = sensitivity[0]
            lateral_offset[i] = x[0]
            weight = 2 * q if i == n - 1 else q
            h += sensitivity.T @ weight @ sensitivity
            g += sensitivity.T @ weight @ x
        terminal_assist = self.terminal_lqr and speeds[-1] >= .5
        if terminal_assist:
            # LQR models continued tracking beyond the finite prediction horizon.
            # Scale the cost so that near-term tracking still dominates.
            terminal = solve_discrete_are(a, b[:, None], q, [[.05]])
            terminal *= min(1., 8./max(np.diag(terminal)/np.diag(q)))
            equilibrium = np.array([0., 0., -curvatures[-1]/c.curvature_gain])
            h += sensitivity.T @ terminal @ sensitivity
            g += sensitivity.T @ terminal @ (x-equilibrium)
        difference = np.eye(n) - np.eye(n, k=-1)
        anchor = np.zeros(n)
        anchor[0] = previous
        h += 0.05 * np.eye(n) + 2.0 * difference.T @ difference
        g -= 2.0 * difference.T @ anchor
        scale = max(1.0, float(np.max(np.diag(h))))
        h /= scale
        g /= scale
        constraint = sp.csc_matrix(np.vstack((np.eye(n), difference)))
        changes = np.full(n, input_rate * c.step)
        down, up = decrease_rate * min(dt, .1), increase_rate * min(dt, .1)
        lower = np.r_[np.full(n, -input_limit), anchor - changes]
        upper = np.r_[np.full(n, input_limit), anchor + changes]
        lower[n], upper[n] = previous-down, previous+up
        rows, columns = np.triu_indices(n)
        matrix = sp.csc_matrix((2 * h[rows, columns], (rows, columns)), shape=(n, n))
        # Fixed sparsity, including explicit zero entries: reuse the solver and
        # its factorization workspace instead of rebuilding it on every UI tick.
        try:
            if self.solver is None:
                self.solver = osqp.OSQP()
                self.solver.setup(
                    P=matrix,
                    q=2 * g,
                    A=constraint,
                    l=lower,
                    u=upper,
                    verbose=False,
                    eps_abs=1e-5,
                    eps_rel=1e-5,
                    max_iter=6000,
                    polishing=False,
                    time_limit=0.02,
                )
            else:
                self.solver.update(Px=matrix.data, q=2 * g, l=lower, u=upper)
            if self.last_solution is not None:
                warm = np.r_[self.last_solution[1:], self.last_solution[-1]].copy()
                anchor_value = previous
                for i in range(n):
                    warm[i] = np.clip(
                        warm[i],
                        max(-input_limit, anchor_value - (down if i == 0 else changes[i])),
                        min(input_limit, anchor_value + (up if i == 0 else changes[i])),
                    )
                    anchor_value = warm[i]
                self.solver.warm_start(x=warm)
            result = self.solver.solve(raise_error=False)
        except Exception as error:
            self.solver = None
            self.diagnostics = dict(status="solver_exception", message=str(error))
            raise ValueError("MPC求解器异常：" + str(error)) from error
        self.diagnostics = dict(
            status=result.info.status,
            solve_ms=(time.perf_counter() - started) * 1000,
            iterations=result.info.iter,
            curvature_gain=c.curvature_gain,
            actuator_tau=actuator_tau,
            actuator_gain=actuator_gain,
            primal_residual=result.info.prim_res,
            dual_residual=result.info.dual_res,
            error=error,
            heading=heading,
            speed=speed,
            preview_end_speed=speeds[-1],
            preview_peak_curvature=peak,
            terminal_lqr=terminal_assist,
            unwinding=unwinding,
            measured_steering=self.actuator,
            previous=previous,
            dt=dt,
        )
        if (
            result.x is None
            or not np.isfinite(result.x).all()
            or result.y is None
            or not np.isfinite(result.y).all()
        ):
            raise ValueError("MPC求解失败：" + result.info.status)
        # OSQP optimality uses absolute + relative tolerance. A fixed dual
        # threshold incorrectly rejects solved QPs when tracking gradients grow.
        dual_scale = max(
            float(np.linalg.norm(2 * h @ result.x, np.inf)),
            float(np.linalg.norm(2 * g, np.inf)),
            float(np.linalg.norm(constraint.T @ result.y, np.inf)),
        )
        dual_tolerance = 1e-5 + 1e-5 * dual_scale
        factor = 1.1 if result.info.status_val == 1 else 10.0
        self.diagnostics.update(dual_tolerance=dual_tolerance, dual_scale=dual_scale)
        if (
            result.info.status_val not in (1, 2)
            or result.info.prim_res > 1e-4
            or result.info.dual_res > factor * dual_tolerance
        ):
            raise ValueError("MPC求解失败：" + result.info.status)
        if (
            np.max(constraint @ result.x - upper) > 1e-4
            or np.max(lower - constraint @ result.x) > 1e-4
        ):
            raise ValueError("MPC约束不满足")
        self.last_solution = result.x
        command = float(
            np.clip(
                result.x[0],
                max(-input_limit, previous-down),
                min(input_limit, previous+up),
            )
        )
        self.diagnostics.update(
            command=command,
            saturated=abs(command) > 0.99 * input_limit,
            input_limit=input_limit,
            input_rate=max(increase_rate, decrease_rate),
            predicted_deviation=float(
                np.max(np.abs(lateral_offset + lateral_prediction @ self.last_solution))
            ),
        )
        return command


def prediction_speeds(speed, target, config):
    """Predict achievable speed changes over the steering horizon."""
    speeds = []
    for _ in range(config.horizon):
        speeds.append(speed)
        if target is not None:
            speed += max(-1.0*config.step, min(.8*config.step, target-speed))
    return speeds


def reference_curvatures(state, ego, config, speeds=None):
    from ets2pilot.control.tracking import project

    p = (
        project(state.points, ego.x, ego.y, ego.z, ego.forward)
        if state.points
        else None
    )
    if p is None:
        return [state.curvature] * config.horizon
    if speeds is None:
        speeds = prediction_speeds(max(0., ego.speed_mps), None, config)
    xz = np.asarray(state.points)[:, [0, 2]]
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xz, axis=0), axis=1))]
    keep = np.r_[True, np.diff(arc) > 1e-6]
    arc, xz = arc[keep], xz[keep]
    stations = p[1] + np.r_[0., np.cumsum(speeds[:-1])] * config.step
    # Center the curvature estimate at each predicted station, including on
    # entry and exit. Shift the window only at the ends of the available path.
    if arc[-1] < 6.:
        return [state.curvature] * config.horizon
    stations = np.clip(stations, 3., arc[-1]-3.)
    a, b, c = [
        np.column_stack([np.interp(stations+offset, arc, axis) for axis in xz.T])
        for offset in (-3., 0., 3.)
    ]
    u, v = b-a, c-b
    denominator = np.linalg.norm(u, axis=1)*np.linalg.norm(v, axis=1)*np.linalg.norm(c-a, axis=1)
    return (-2.*(u[:, 0]*v[:, 1]-u[:, 1]*v[:, 0])/np.maximum(denominator, 1e-6)).tolist()
