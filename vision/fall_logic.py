"""Fall decision on top of a pose model (17 COCO keypoints per frame).

Runs on the camera after the on-device pose model; only the event leaves the
device, never the video. Three cues, all scaled by the person's torso length so
distance from the camera doesn't matter:

  1. fast downward drop of the hip centre,
  2. torso tipping towards horizontal straight after it,
  3. still down after a confirmation window (people who get straight back up
     do not raise an alarm).

Every threshold is a constructor argument: they are first guesses and get
tuned on the real camera, mounting height and rooms.
"""
import math
from collections import deque

L_SHO, R_SHO, L_HIP, R_HIP = 5, 6, 11, 12


def torso(kps, min_score):
    """(hip_x, hip_y, torso_len, angle_from_vertical_deg) or None if not visible."""
    pts = [kps[i] for i in (L_SHO, R_SHO, L_HIP, R_HIP)]
    if any(p[2] < min_score for p in pts):
        return None
    sx, sy = (pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2
    hx, hy = (pts[2][0] + pts[3][0]) / 2, (pts[2][1] + pts[3][1]) / 2
    length = math.hypot(sx - hx, sy - hy)
    if length < 1e-3:
        return None
    angle = math.degrees(math.atan2(abs(sx - hx), hy - sy))    # image y grows downwards
    return hx, hy, length, angle


class FallDetector:
    def __init__(self, drop_speed=2.0, down_angle=60.0, up_angle=35.0, tip_within=1.5,
                 confirm_s=4.0, window_s=1.0, min_score=0.3):
        self.drop_speed = drop_speed      # torso lengths per second, hip moving down
        self.down_angle = down_angle      # torso this far from vertical counts as down
        self.up_angle = up_angle          # back below this = person got up
        self.tip_within = tip_within      # tipping must follow the drop within this (s)
        self.confirm_s = confirm_s
        self.window_s = window_s
        self.min_score = min_score
        self.hist = deque()               # (t, hip_y) in image units
        self.scale = None                 # torso length while upright (a tipped torso looks shorter)
        self.drop_at = None               # last frame of a fast drop
        self.drop_speed_seen = 0.0
        self.down_since = None
        self.alarmed = False

    def _peak_drop(self, t):
        while self.hist and t - self.hist[0][0] > self.window_s:
            self.hist.popleft()
        if len(self.hist) < 2:
            return 0.0
        t1, y1 = self.hist[-1]
        best = 0.0
        for t0, y0 in self.hist:
            if t1 - t0 >= 0.2:
                best = max(best, (y1 - y0) / (t1 - t0))
        return best / self.scale

    def update(self, t, kps):
        """Feed one frame. Returns a fall event dict once per fall, else None."""
        tr = torso(kps, self.min_score)
        if tr is None:
            return None                   # occluded frame: keep the state, decide on the next one
        _, hy, length, angle = tr
        if self.scale is None or angle <= self.up_angle:
            self.scale = length
        self.hist.append((t, hy))

        speed = self._peak_drop(t)
        if speed >= self.drop_speed:
            if self.drop_at is None or t - self.drop_at > self.tip_within:
                self.drop_speed_seen = 0.0            # a new drop, not the same one
            self.drop_at, self.drop_speed_seen = t, max(speed, self.drop_speed_seen)

        if angle >= self.down_angle:
            if self.down_since is None and self.drop_at is not None and t - self.drop_at <= self.tip_within:
                self.down_since = t       # dropped fast, then tipped over: candidate fall
            if self.down_since is not None and not self.alarmed and t - self.down_since >= self.confirm_s:
                self.alarmed = True
                conf = min(1.0, 0.5 + 0.5 * (self.drop_speed_seen - self.drop_speed) / self.drop_speed)
                return {'type': 'fall', 't': t, 'down_since': self.down_since,
                        'drop_speed': round(self.drop_speed_seen, 2), 'confidence': round(conf, 2)}
        elif angle <= self.up_angle:
            self.down_since = None        # got up (or never went down)
            self.alarmed = False
        return None
