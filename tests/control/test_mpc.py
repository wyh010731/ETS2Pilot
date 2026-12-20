import math,unittest,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from ets2pilot.control.mpc import LateralMPC, prediction_speeds, reference_curvatures

class MPCTests(unittest.TestCase):
    def test_roundabout_steering_authority_and_exit_unwind(self):
        controller = LateralMPC()
        config = controller.config
        command = controller.step(0., 0., 3., [.108]*config.horizon, -.55, .05, -.5)
        self.assertLess(command, -.55)
        self.assertAlmostEqual(controller.diagnostics['input_limit'], .65)
        self.assertAlmostEqual(controller.diagnostics['input_rate'], .38)
        controller.step(0., 0., 3., [0.]*config.horizon, command, .05, -.6)
        self.assertGreater(controller.diagnostics['input_rate'], config.input_rate)

    def test_exit_unwinds_a_pending_command_even_when_measured_steering_is_small(self):
        controller = LateralMPC(terminal_lqr=True)
        config = controller.config
        controller.step(0., 0., 4., [-.06]*config.horizon, .30, .05, .2)
        command = controller.step(-.2, -.1, 4., [0.]*config.horizon, .30, .05, .08)
        self.assertTrue(controller.diagnostics['unwinding'])
        self.assertLess(command, .30-config.input_rate*.05)
        self.assertGreaterEqual(command, .30-controller.diagnostics['input_rate']*.05-1e-8)

    def test_braking_changes_when_curve_enters_the_steering_horizon(self):
        controller = LateralMPC()
        config = controller.config
        points = [(0., 0., -i) for i in range(21)]
        points += [(-12*(1-math.cos(i/12)), 0., -20-12*math.sin(i/12))
                   for i in range(1, 19)]
        state = SimpleNamespace(points=points, curvature=0.)
        ego = SimpleNamespace(x=0., y=0., z=0., forward=(0., -1.), speed_mps=5.)
        braking = prediction_speeds(5., 2., config)
        uniform = reference_curvatures(state, ego, config)
        turning = reference_curvatures(state, ego, config, braking)
        self.assertAlmostEqual(braking[-1], 2.)
        self.assertAlmostEqual(turning[0], 0.)
        self.assertGreater(max(abs(k) for k in uniform), .03)
        self.assertLess(max(abs(k) for k in turning), .001)
        controller.step(.1, .01, 5., turning, 0., .05, 0., braking)
        self.assertAlmostEqual(controller.diagnostics['preview_end_speed'], 2.)

    def test_recorded_false_failure_uses_relative_dual_tolerance(self):
        case=json.loads((Path(__file__).with_name('mpc-failure-case.json')).read_text(encoding='utf-8'))
        controller=LateralMPC()
        value=controller.step(case['error'],case['heading'],case['speed'],case['curvatures'],case['previous'],case['dt'],-case['measured'])
        self.assertLessEqual(abs(value-case['previous']),controller.config.input_rate*case['dt']+1e-6)
        self.assertLessEqual(controller.diagnostics['dual_residual'],1.1*controller.diagnostics['dual_tolerance'])
        self.assertGreater(case['mpc']['dual_residual'],1e-4)
    def test_workspace_reused_across_speed_changes(self):
        controller=LateralMPC();previous=0.;workspace=None
        for speed in (2.,8.,16.,6.,3.):
            previous=controller.step(.4,.03,speed,[.008]*controller.config.horizon,previous,.04,0.)
            if workspace is None:workspace=controller.solver
            self.assertIs(controller.solver,workspace)
            self.assertLessEqual(abs(previous),controller.config.input_limit)
    def test_closed_loop_straight_and_bends_at_multiple_speeds(self):
        for speed in (3.,10.,20.):
            for curvature in (0.,.008,-.008):
                controller=LateralMPC(terminal_lqr=True);c=controller.config
                error=.6;heading=0.;actual=0.;previous=0.;dt=.05
                errors=[]
                for _ in range(320):
                    command=controller.step(error,heading,speed,[curvature]*c.horizon,previous,dt,actual)
                    self.assertLessEqual(abs(command),c.input_limit+1e-6)
                    self.assertLessEqual(abs(command-previous),c.input_rate*dt+1e-6)
                    error+=speed*heading*dt
                    heading+=speed*(curvature+c.curvature_gain*actual)*dt
                    gain,tau=(1.95,4.9) if speed==3. else (1.,3.5)
                    actual+=(1-math.exp(-dt/tau))*(gain*command-actual)
                    previous=command;errors.append(error)
                self.assertLess(max(abs(v) for v in errors[-20:]),.2,(speed,curvature,error))
    def test_invalid_input_and_standstill(self):
        controller=LateralMPC();n=controller.config.horizon
        self.assertEqual(controller.step(0,0,0,[0]*n,0,.03),0)
        with self.assertRaises(ValueError):controller.step(float('nan'),0,5,[0]*n,0,.03)

if __name__=='__main__':unittest.main()
