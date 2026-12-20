"""Bounded speed PID and pedal mapping."""
import math

from .tracking import TrackingError


class PID:
    """Filtered derivative, conditional integration and bounded output."""
    def __init__(self,kp,ki,kd,limit,integral_limit=2.,tau=.25):
        self.kp,self.ki,self.kd=kp,ki,kd
        self.limit,self.integral_limit,self.tau=limit,integral_limit,tau
        self.reset()
    def reset(self):self.integral=0.;self.previous=None;self.derivative=0.
    def step(self,error,dt):
        if not math.isfinite(error) or not math.isfinite(dt) or dt<=0:
            raise TrackingError('控制器输入无效')
        if dt>.25:self.reset()
        dt=min(.1,dt)
        slope=0. if self.previous is None else (error-self.previous)/dt
        self.derivative+=dt/(self.tau+dt)*(slope-self.derivative)
        self.previous=error
        candidate=max(-self.integral_limit,min(self.integral_limit,self.integral+error*dt))
        output=self.kp*error+self.ki*candidate+self.kd*self.derivative
        if abs(output)<=self.limit or output*error<0:self.integral=candidate
        output=self.kp*error+self.ki*self.integral+self.kd*self.derivative
        return max(-self.limit,min(self.limit,output))

class SpeedController:
    def __init__(self):self.pid=PID(.16,.025,.04,.4,integral_limit=4.,tau=.5)
    def reset(self):self.pid.reset()
    def step(self,speed,dt,target=None):
        if target is None:self.reset();return 0.,0.
        if not all(math.isfinite(v) for v in (speed,target)) or target<0:raise TrackingError('目标速度无效')
        if target == 0.:
            self.reset()
            return 0., min(.4, max(.2, .16*speed))
        effort=self.pid.step(target-speed,dt)
        return (min(.35,effort),0.) if effort>.02 else ((0.,min(.4,-effort)) if effort<-.02 else (0.,0.))

