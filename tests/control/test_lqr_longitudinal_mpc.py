import math
import unittest

from ets2pilot.control.lqr import LateralLQR
from ets2pilot.control.longitudinal_mpc import LongitudinalMPC


class ControllerTests(unittest.TestCase):
    def test_longitudinal_mpc_anticipates_a_falling_speed_reference(self):
        controller = LongitudinalMPC()
        reference = [7.-.08*(i+1) for i in range(controller.horizon)]
        throttle, brake = controller.step(7., .05, 7., reference)
        self.assertEqual(throttle, 0.)
        self.assertGreater(brake, 0.)

    def test_lqr_tracks_straight_and_bends_with_actuator_delay(self):
        dt = .05
        for speed, curvature in ((3., .09), (5., -.03), (12., 0.), (16., .008)):
            with self.subTest(speed=speed, curvature=curvature):
                controller = LateralLQR()
                config = controller.config
                error, heading, actual, previous = .4, 0., 0., 0.
                blend = min(1., max(0., (6.-speed)/3.))
                errors = []
                for tick in range(700):
                    elapsed = tick*dt
                    preview = [curvature*min(1., max(0., (elapsed+i*config.step-5.)/4.))
                               for i in range(config.horizon)]
                    command = controller.step(error, heading, speed, preview,
                                              previous, dt, actual, [speed]*config.horizon)
                    self.assertLessEqual(abs(command-previous),
                                         dt*controller.diagnostics['input_rate']+1e-8)
                    error += speed*heading*dt
                    errors.append(abs(error))
                    heading += speed*(preview[0]+config.curvature_gain*actual)*dt
                    actual += (1.-math.exp(-dt/(config.actuator_tau+1.4*blend)))*(
                        (1.+.95*blend)*command-actual)
                    previous = command
                self.assertLess(max(errors), 2.)
                self.assertLess(max(errors[-20:]), .25)

    def test_longitudinal_mpc_slows_then_resumes_with_bounded_pedals(self):
        controller = LongitudinalMPC()
        speed, previous = 7., 0.
        dt = .05
        for target in (3., 6.):
            for _ in range(160):
                throttle, brake = controller.step(speed, dt, target)
                self.assertFalse(throttle and brake)
                self.assertLessEqual(throttle, .35)
                self.assertLessEqual(brake, .4)
                effort = throttle-brake
                self.assertLessEqual(abs(effort-previous), dt*controller.pedal_rate+1e-8)
                speed += dt*(controller.pedal_gain*effort-.15)
                previous = effort
            self.assertAlmostEqual(speed, target, delta=.15)
        self.assertEqual(controller.step(0., dt, 0.), (0., .2))
