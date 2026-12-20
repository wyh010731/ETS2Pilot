from dataclasses import replace
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ets2pilot.control.follow import FollowController
from ets2pilot.control.tracking import Tracking
from ets2pilot.control.traffic_follow import TrafficFollower, find_lead
from ets2pilot.perception.receiver import Actor, Scene


def vehicle(identity, z, speed=0., x=0., y=0.):
    return Actor(identity, 'vehicle', x, y, z, 1., 0., 0., 0., 2.5, 3., 6., speed)


class TrafficFollowTests(unittest.TestCase):
    def setUp(self):
        self.state = Tracking(points=((0., 0., 0.), (0., 0., -120.)))
        self.ego = SimpleNamespace(x=0., y=0., z=0., forward=(0., -1.), speed_mps=8.,
                                   gear=1, effective_steering=0., engine_enabled=True,
                                   parking_brake=False)

    def test_lqr_terminal_assist_stays_within_mpc_rate_limit(self):
        controller = FollowController()
        state = replace(self.state, signed_error=.3)
        result = controller.step(state, self.ego, 0., .05, .1)
        self.assertLessEqual(abs(result.command.steering-.1), .0075+1e-8)
        self.assertTrue(controller.lateral.diagnostics['terminal_lqr'])

    def test_curve_exit_holds_acceleration_until_steering_recovers(self):
        controller = FollowController()
        controller.lateral.diagnostics = {'unwinding': True}
        with patch('ets2pilot.control.follow.plan_speed', return_value=(12., '巡航')), \
             patch.object(controller.lateral, 'step', return_value=0.), \
             patch.object(controller.speed_controller, 'step', return_value=(.2, 0.)):
            result = controller.step(self.state, self.ego, 0., .05, .1, 12.)
        self.assertEqual(result.target_speed, self.ego.speed_mps)
        self.assertEqual(result.command.throttle, 0.)

    def test_path_overlap_and_trailer_clearance(self):
        truck = vehicle('vehicle:1', -30., 4.)
        trailer = replace(vehicle('vehicle:1:trailer:0', -22.), kind='trailer', speed=None)
        actors = (vehicle('adjacent', -10., x=3.5), vehicle('overpass', -10., y=5.),
                  vehicle('behind', 5.), truck, trailer)
        lead = find_lead(self.state.points, self.ego, actors)
        self.assertEqual(lead.actor_id, trailer.id)
        self.assertAlmostEqual(lead.gap, 16.)
        self.assertAlmostEqual(lead.lead_speed, 4.)
        self.assertLess(lead.speed, self.ego.speed_mps)

    def test_lead_around_bend_uses_arc_distance(self):
        turn = replace(vehicle('bend', -20., 4., x=15.),
                       qw=math.sqrt(.5), qy=-math.sqrt(.5))
        points = ((0., 0., 0.), (0., 0., -20.), (40., 0., -20.))
        lead = find_lead(points, self.ego, (turn,))
        self.assertAlmostEqual(lead.gap, 29.)
        self.assertAlmostEqual(lead.lead_speed, 4.)

    def test_clear_confirmation_and_frozen_frame(self):
        follower = TrafficFollower()
        live = Scene('live', actors=(vehicle('lead', -15.),), frame=1)
        self.assertEqual(follower.step(self.state, self.ego, live, 0.).actor_id, 'lead')
        clear = replace(live, actors=(), frame=2)
        self.assertEqual(follower.step(self.state, self.ego, clear, .1).actor_id, 'lead')
        clear = replace(clear, frame=3)
        self.assertIsNone(follower.step(self.state, self.ego, clear, .5).speed)
        self.assertFalse(follower.step(self.state, self.ego, clear, .9).allow_acceleration)
        self.assertEqual(follower.step(self.state, self.ego, clear, 1.3).speed, 0.)

    def test_stop_hold_in_drive_and_neutral_then_resume(self):
        controller = FollowController()
        controller.reset(simple_automatic=True)
        self.ego.speed_mps = 0.
        live = Scene('live', actors=(vehicle('lead', -10.),), frame=1)
        with patch('ets2pilot.control.follow.plan_speed', return_value=(8., '巡航')), \
             patch('ets2pilot.control.follow.reference_curvatures', return_value=()), \
             patch.object(controller.lateral, 'step', return_value=0.):
            for gear, now in ((1, 0.), (0, .1)):
                self.ego.gear = gear
                hold = controller.step(self.state, self.ego, now, .1, 0., 8., live)
                self.assertEqual(hold.target_speed, 0.)
                self.assertEqual(hold.command.throttle, 0.)
                self.assertEqual(hold.command.buttons, 0)
                self.assertGreater(hold.command.brake, 0.)
            close = replace(live, actors=(vehicle('lead', -11., 2.),), frame=2)
            hold = controller.step(self.state, self.ego, .2, .1, 0., 8., close)
            self.assertGreater(hold.command.brake, 0.)
            self.assertEqual(hold.command.throttle, 0.)
            moving = replace(live, actors=(vehicle('lead', -18., 2.),), frame=3)
            resume = controller.step(self.state, self.ego, .3, .1, 0., 8., moving)
            self.assertGreater(resume.command.throttle, 0.)
            self.assertEqual(resume.command.brake, 0.)
