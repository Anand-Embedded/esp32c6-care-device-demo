import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fall_logic import FallDetector, torso  # noqa: E402

FPS = 15


def skeleton(hip_y, angle, torso_len=0.2, hip_x=0.5, score=0.9):
    """17 COCO keypoints; only shoulders and hips are placed, the rest are unseen."""
    a = math.radians(angle)
    sx, sy = hip_x + torso_len * math.sin(a), hip_y - torso_len * math.cos(a)
    k = [(0.0, 0.0, 0.0)] * 17
    k[5], k[6] = (sx - 0.02, sy, score), (sx + 0.02, sy, score)
    k[11], k[12] = (hip_x - 0.02, hip_y, score), (hip_x + 0.02, hip_y, score)
    return k


def ramp(a, b, secs):
    n = max(1, int(secs * FPS))
    return [a + (b - a) * (i + 1) / n for i in range(n)]


def motion(*legs, torso_len=0.2):
    """legs: (hip_y_end, angle_end, seconds[, apparent torso length]). Yields (t, keypoints)."""
    hy, ang, tl, t = 0.5, 0.0, torso_len, 0.0
    for leg in legs:
        hy_end, ang_end, secs = leg[:3]
        tl_end = leg[3] if len(leg) > 3 else tl
        for y, g, ln in zip(ramp(hy, hy_end, secs), ramp(ang, ang_end, secs), ramp(tl, tl_end, secs)):
            t += 1 / FPS
            yield t, skeleton(y, g, ln)
        hy, ang, tl = hy_end, ang_end, tl_end


def events(frames, **kw):
    d = FallDetector(**kw)
    return [e for e in (d.update(t, k) for t, k in frames) if e]


STAND = (0.5, 0.0, 2.0)


class Falls(unittest.TestCase):
    def test_fall_and_stay_down(self):
        ev = events(motion(STAND, (0.8, 85, 0.5), (0.8, 85, 6.0)))
        self.assertEqual(len(ev), 1)
        self.assertAlmostEqual(ev[0]['t'] - ev[0]['down_since'], 4.0, delta=0.1)
        self.assertGreater(ev[0]['drop_speed'], 2.0)
        self.assertGreaterEqual(ev[0]['confidence'], 0.5)

    def test_fall_far_from_camera(self):
        # same fall, person half the size in the image
        ev = events(motion((0.5, 0, 2.0), (0.65, 85, 0.5), (0.65, 85, 6.0), torso_len=0.1), )
        self.assertEqual(len(ev), 1)

    def test_fall_then_get_up_quickly(self):
        self.assertEqual(events(motion(STAND, (0.8, 85, 0.5), (0.8, 85, 2.0), (0.5, 0, 1.5), (0.5, 0, 5))), [])

    def test_alarm_once_then_again_after_next_fall(self):
        ev = events(motion(STAND, (0.8, 85, 0.5), (0.8, 85, 10.0), (0.5, 0, 2.0), (0.5, 0, 3.0),
                           (0.8, 85, 0.5), (0.8, 85, 6.0)))
        self.assertEqual(len(ev), 2)

    def test_occluded_frames_do_not_reset(self):
        d = FallDetector()
        out = []
        for i, (t, k) in enumerate(motion(STAND, (0.8, 85, 0.5), (0.8, 85, 6.0))):
            if t > 3.0 and i % 3:              # two of every three frames lost while on the floor
                k = [(x, y, 0.1) for x, y, _ in k]
            out += [e for e in [d.update(t, k)] if e]
        self.assertEqual(len(out), 1)


class NotFalls(unittest.TestCase):
    def test_sit_down(self):
        self.assertEqual(events(motion(STAND, (0.68, 15, 0.6), (0.68, 15, 8.0))), [])

    def test_bend_over(self):
        self.assertEqual(events(motion(STAND, (0.52, 80, 0.5), (0.52, 80, 6.0), (0.5, 0, 0.5))), [])

    def test_lie_down_slowly(self):
        self.assertEqual(events(motion(STAND, (0.8, 85, 6.0), (0.8, 85, 20.0))), [])

    def test_fast_sit_then_slow_lean_later(self):
        # dropped fast into a chair, leaned back much later: not a fall
        self.assertEqual(events(motion(STAND, (0.68, 10, 0.3), (0.68, 10, 3.0), (0.7, 70, 2.0), (0.7, 70, 8.0))), [])

    def test_sit_leaning_towards_camera_then_reach_down(self):
        # leaning towards the camera makes the torso look short; speed must still use the upright length
        self.assertEqual(events(motion(STAND, (0.62, 40, 0.6, 0.08), (0.64, 70, 0.5, 0.08), (0.64, 70, 6.0, 0.08))), [])

    def test_nobody(self):
        d = FallDetector()
        self.assertIsNone(d.update(0.0, [(0.0, 0.0, 0.0)] * 17))


class Torso(unittest.TestCase):
    def test_angles(self):
        self.assertAlmostEqual(torso(skeleton(0.5, 0), 0.3)[3], 0.0, places=6)
        self.assertAlmostEqual(torso(skeleton(0.5, 90), 0.3)[3], 90.0, places=6)
        self.assertAlmostEqual(torso(skeleton(0.5, -45), 0.3)[3], 45.0, places=6)   # either side
        self.assertAlmostEqual(torso(skeleton(0.5, 0, torso_len=0.3), 0.3)[2], 0.3, places=6)
        self.assertIsNone(torso(skeleton(0.5, 0, score=0.2), 0.3))


if __name__ == '__main__':
    unittest.main()
