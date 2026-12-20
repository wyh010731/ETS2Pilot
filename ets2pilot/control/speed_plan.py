"""Spatial speed planning with curve and braking limits."""

import math
import numpy as np
import osqp
import scipy.sparse as sp

from ets2pilot.control.tracking import project


def tracking_speed_request(target, cruise, deviation):
    """Preserve a positive crawl speed on usable paths."""
    crawl = min(cruise, 5 / 3.6)
    fraction = min(1.0, max(0.0, (deviation - 0.75) / 0.65))
    target = max(crawl, target)
    recovery_speed = max(crawl, 0.65 * target)
    return target + fraction * (recovery_speed - target)


def ramp_speed(requested, current, rate, dt):
    """Ramp acceleration into and out of a steady speed change."""
    jerk = 2.0
    delta = requested - current
    if delta == 0.:
        return current, 0.
    approach_rate = math.copysign(math.sqrt(2 * jerk * abs(delta)), delta)
    desired_rate = min(.8, max(-1.0, approach_rate))
    rate += min(jerk*dt, max(-jerk*dt, desired_rate-rate))
    step = rate*dt
    if delta*step > 0 and abs(step) >= abs(delta):
        return requested, 0.
    return max(0., current+step), rate


def plan_speed(points, ego, cruise, lateral_limit=1.2, braking=.85, acceleration=.8):
    speed = max(0.0, ego.speed_mps or 0.0)
    if len(points) < 3:
        return cruise, "巡航"
    match = project(points, ego.x, ego.y, ego.z, ego.forward)
    if match is None:
        return min(speed, cruise), "参考轨迹暂不可用"
    xyz = np.asarray(points, dtype=float)
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(xyz[:, [0, 2]], axis=0), axis=1))]
    keep = np.r_[True, np.diff(arc) > 1e-6]
    arc, xyz = arc[keep], xyz[keep]
    response_time = 2.6
    horizon = max(120.0, speed**2 / (2 * braking) + response_time * speed + 40.0)
    samples = np.arange(match[1], min(arc[-1], match[1] + horizon) + 1e-6, 2.0)
    if len(samples) < 3:
        return min(speed, cruise), "前方轨迹不足"

    def positions(distance):
        return np.column_stack(
            [np.interp(distance, arc, xyz[:, axis]) for axis in (0, 2)]
        )

    a, b, c = positions(samples - 3.0), positions(samples), positions(samples + 3.0)
    u, v = b - a, c - b
    denominator = (
        np.linalg.norm(u, axis=1)
        * np.linalg.norm(v, axis=1)
        * np.linalg.norm(c - a, axis=1)
    )
    curvature = np.abs(2 * (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])) / np.maximum(
        denominator, 1e-6
    )
    # Tight bends need additional steering authority and time to unwind at exit.
    tightness = np.clip((curvature-.025)/.05, 0., 1.)
    caps = np.minimum(cruise**2, lateral_limit*(1.-.35*tightness) / np.maximum(curvature, 1e-6))
    indices = np.arange(len(caps))
    caps = np.minimum.reduce([caps[np.maximum(0, indices-i)] for i in range(3)])
    # Leave time for both braking response and steering to build up before entry.
    shift = min(len(caps) - 1, math.ceil(response_time * speed / 2.0))
    caps = np.minimum.reduce(
        [
            caps[np.minimum(np.arange(len(caps)) + i, len(caps) - 1)]
            for i in range(shift + 1)
        ]
    )
    for i in range(len(caps) - 2, -1, -1):
        caps[i] = min(caps[i], caps[i + 1] + 4 * braking)
    envelope = caps.copy()
    envelope[0] = min(speed**2, caps[0])
    for i in range(1, len(caps)):
        envelope[i] = min(envelope[i], envelope[i - 1] + 4 * acceleration)
    n = len(caps)
    identity = sp.eye(n, format="csc")
    delta = sp.diags(
        (-np.ones(n - 1), np.ones(n - 1)), (0, 1), shape=(n - 1, n), format="csc"
    )
    jerk = delta[1:] - delta[:-1]
    lower = np.zeros(n)
    lower[0] = envelope[0]
    upper = caps.copy()
    upper[0] = envelope[0]
    result = None
    try:
        solver = osqp.OSQP()
        solver.setup(
            P=sp.triu(
                2 * (identity + 0.25 * (delta.T @ delta) + 2 * (jerk.T @ jerk)),
                format="csc",
            ),
            q=-2 * caps,
            A=sp.vstack((identity, delta), format="csc"),
            l=np.r_[lower, np.full(n - 1, -4 * braking)],
            u=np.r_[upper, np.full(n - 1, 4 * acceleration)],
            verbose=False,
            time_limit=0.008,
            max_iter=1500,
        )
        solver.warm_start(x=envelope)
        solution = solver.solve(raise_error=False)
        if solution.info.status_val in (1, 2) and solution.x is not None:
            x = solution.x
            if (
                np.isfinite(x).all()
                and np.all(x >= lower - 0.02)
                and np.all(x <= upper + 0.02)
                and np.all(np.diff(x) >= -4 * braking - 0.02)
                and np.all(np.diff(x) <= 4 * acceleration + 0.02)
            ):
                result = np.minimum(x, envelope)
    except osqp.OSQPException:
        pass
    profile = envelope if result is None else result
    index = min(n - 1, max(1, math.ceil(speed * 0.5 / 2)))
    target = math.sqrt(max(0.0, min(profile[index], caps[0])))
    return target, "制动包络" if result is None else "速度 QP"
