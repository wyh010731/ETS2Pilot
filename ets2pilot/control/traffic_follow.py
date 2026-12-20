"""Select the closest vehicle occupying the tracked route and limit speed."""
from dataclasses import dataclass
import math

from .tracking import project


@dataclass(frozen=True)
class TrafficLimit:
    speed: float | None = None
    status: str = '前方畅通'
    actor_id: str | None = None
    gap: float | None = None
    lead_speed: float | None = None
    allow_acceleration: bool = True


def find_lead(points, ego, actors):
    match = project(points, ego.x, ego.y, ego.z, ego.forward)
    if match is None:
        return TrafficLimit(0., '前车检测：轨迹投影失效')
    speed = max(0., ego.speed_mps)
    horizon = max(80., speed ** 2 / 3 + 1.8 * speed + 15.)
    segments = []
    arc = -match[3] * math.hypot(
        points[match[2]+1][0]-points[match[2]][0],
        points[match[2]+1][2]-points[match[2]][2],
    )
    for i in range(match[2], len(points)-1):
        a, b = points[i], points[i+1]
        dx, dz = b[0]-a[0], b[2]-a[2]
        length = math.hypot(dx, dz)
        if length > 1e-6:
            segments.append((a, b, dx/length, dz/length, length, arc))
        arc += length
        if arc > horizon:
            break

    speeds = {actor.id: actor.speed for actor in actors if actor.speed is not None}
    lead = TrafficLimit()
    for actor in actors:
        if actor.kind not in ('vehicle', 'trailer', 'parked'):
            continue
        if math.hypot(actor.x-ego.x, actor.z-ego.z) > horizon+actor.length:
            continue
        right = actor.rotate(1., 0.)
        forward = actor.rotate(0., -1.)
        closest = None
        for a, b, ux, uz, length, start in segments:
            dx, dz = actor.x-a[0], actor.z-a[2]
            along = dx*ux+dz*uz
            station = max(0., min(length, along))
            if abs(actor.y-(a[1]+station/length*(b[1]-a[1]))) > 2.5:
                continue
            lateral = abs(dx*uz-dz*ux)
            half_width = (abs(right[0]*uz-right[1]*ux)*actor.width
                          + abs(forward[0]*uz-forward[1]*ux)*actor.length)/2
            if lateral > 1.3+half_width:
                continue
            half_length = (abs(right[0]*ux+right[1]*uz)*actor.width
                           + abs(forward[0]*ux+forward[1]*uz)*actor.length)/2
            if along < -half_length or along > length+half_length:
                continue
            center = start+along
            if center+half_length <= 0. or center-half_length > horizon:
                continue
            distance = math.hypot(lateral, along-station)
            if closest is None or distance < closest[0]:
                heading = forward[0]*ux+forward[1]*uz
                closest = distance, center-half_length-3., heading
        if closest is None:
            continue
        _, gap, heading = closest
        actor_speed = speeds.get(actor.id.split(':trailer:')[0], 0.)
        lead_speed = max(0., actor_speed*heading)
        if lead.gap is None or gap < lead.gap:
            # Follow the time gap and cap speed by the available stopping distance.
            desired_gap = 5.+1.8*speed
            follow_speed = max(0., lead_speed+.35*(gap-desired_gap))
            stopping_speed = math.sqrt(max(0., lead_speed**2+3.*(gap-5.)))
            limit = min(follow_speed, stopping_speed)
            if speed < .3 and gap <= 5.5:
                limit = 0.
            lead = TrafficLimit(limit, '前车跟随', actor.id, gap, lead_speed)
    return lead


class TrafficFollower:
    def __init__(self):
        self.frame = None
        self.last_frame_at = None
        self.last_seen = None
        self.limit = TrafficLimit()

    def step(self, state, ego, scene, now):
        if scene.status == 'live' and scene.age_ms <= 350 and scene.frame != self.frame:
            self.frame = scene.frame
            self.last_frame_at = now
            observed = find_lead(state.points, ego, scene.actors)
            if observed.speed is not None:
                self.last_seen = now
                self.limit = observed
            elif self.last_seen is None or now-self.last_seen >= .4:
                self.limit = observed
        age = math.inf if self.last_frame_at is None else now-self.last_frame_at
        if scene.status == 'live' and scene.age_ms <= 350 and age <= .35:
            return self.limit
        if age <= .7:
            speed = max(0., ego.speed_mps)
            if self.limit.speed is not None:
                speed = min(speed, self.limit.speed)
            return TrafficLimit(speed, '感知暂时中断 · 禁止加速',
                                self.limit.actor_id, self.limit.gap, self.limit.lead_speed, False)
        return TrafficLimit(0., '感知失联 · 停车并提示接管', allow_acceleration=False)
