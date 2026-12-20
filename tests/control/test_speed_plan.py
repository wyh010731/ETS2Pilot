import math
from types import SimpleNamespace
import unittest

from ets2pilot.control.speed_plan import plan_speed, ramp_speed, tracking_speed_request


class SpeedPlanTests(unittest.TestCase):
    def test_large_deviation_ramps_to_crawl_and_standstill_ramps_up(self):
        speed, rate = 5., 0.
        requested = tracking_speed_request(5., 5., 2.)
        for _ in range(60):
            next_speed, rate = ramp_speed(requested, speed, rate, .1)
            self.assertLessEqual(speed-next_speed,.100001)
            self.assertLessEqual(next_speed, speed)
            speed=next_speed
        self.assertAlmostEqual(speed,.65*5.)
        self.assertAlmostEqual(ramp_speed(2., 0., 0., .1)[0], .02)

    def test_tight_curve_caps_speed_below_wide_curve(self):
        ego = SimpleNamespace(x=0., y=0., z=-12., forward=(0., -1.), speed_mps=4.)
        straight = [(0., 0., -i) for i in range(16)]

        def route(radius):
            return straight + [(-radius*(1-math.cos(i/radius)), 0.,
                                -15-radius*math.sin(i/radius)) for i in range(1, 15)]

        tight, _ = plan_speed(route(9.), ego, 8.)
        wide, _ = plan_speed(route(40.), ego, 8.)
        self.assertLess(tight, 3.)
        self.assertLess(tight, wide)
    def test_brakes_before_curve_and_keeps_straight_cruise(self):
        ego = SimpleNamespace(x=0., y=0., z=0., forward=(0., -1.), speed_mps=60/3.6)
        straight = [(0., 0., -float(i)) for i in range(200)]
        curve = straight[:66] + [(-50*(1-math.cos(i/50)), 0., -65-50*math.sin(i/50)) for i in range(1, 70)]
        straight_speed, _ = plan_speed(straight, ego, ego.speed_mps)
        curve_speed, _ = plan_speed(curve, ego, ego.speed_mps)
        self.assertAlmostEqual(straight_speed, ego.speed_mps, places=2)
        self.assertLess(curve_speed, ego.speed_mps-1.)
