"""Check visible digits and moving joints on the real in-call native arm layer."""
import re
import unittest

from hand_actions import Hands, hand_pose
from live_gestures import ArmSurface, Gestures, _renderer


def _count(n, aspect=1.36, now=1.2):
    target = hand_pose((Hands(n, n),), 1.2)[1]
    return Gestures(42).sample(now, aspect, (0.,)*14, target)[1]


@unittest.skipUnless(_renderer(), 'build person_signal before testing the native hand surface')
class NativeHandSurfaceTests(unittest.TestCase):
    def test_visible_fingers_thumb_and_cuff_both_sides(self):
        surface = ArmSurface()
        for hood in (False, True):
            for aspect in (.98, 1.36):
                for n in range(6):
                    with self.subTest(hood=hood, aspect=aspect, count=n):
                        pose = _count(n, aspect)
                        self.assertTrue(surface.draw(pose, hood))
                        layer = surface.layer
                        w, h = layer.width(), layer.height()
                        alpha = bytes(layer.constBits())[3::4]
                        # Mirror each half so increasing x points toward the face.
                        clip = max(0, round((w-aspect*h)/2))
                        for offset in (0, 15):
                            def row(y):
                                start = y*w
                                if offset:
                                    return alpha[start+w//2:start+w][::-1]
                                return alpha[start:start+w//2]

                            wrist_x = round(w/2 - pose[offset+1]*h)
                            wrist_y = round((1-pose[offset+2])*h)
                            # Sample above the knuckles, below the little fingertip.
                            for y in (wrist_y-round(.243*h), wrist_y-round(.252*h)):
                                spans = list(re.finditer(rb'[\x80-\xff]+', row(y)))
                                self.assertEqual(len(spans), min(n, 4))
                                for span in spans:
                                    self.assertGreater(len(span[0]), .016*h)
                                for a, b in zip(spans, spans[1:]):
                                    self.assertGreater(b.start()-a.end(), .006*h)
                            # Five opens the thumb toward the centre of the frame.
                            inward = wrist_x+round(.135*h)
                            thumb = any(max(row(y)[inward:], default=0) >= 128
                                        for y in range(wrist_y-round(.20*h), wrist_y, 3))
                            self.assertEqual(thumb, n == 5)
                            # The palm, wrist and cuff must stay joined. Check the
                            # hand itself against the crop used in narrow windows.
                            for y in range(0, wrist_y):
                                strip = row(y)
                                self.assertLess(max(strip[:clip+2]), 128)
                                self.assertLess(max(strip[-2:]), 128)
                                if y < 5:
                                    self.assertLess(max(strip), 128)
                            for y in range(wrist_y-round(.13*h), wrist_y+round(.1*h)):
                                self.assertGreaterEqual(max(row(y)), 128)

    def test_thumb_opposition_has_no_texture_pop(self):
        surface = ArmSurface()
        for hood in (False, True):
            pose = list(_count(4))
            images = []
            for extension in (.47999, .48001):
                pose[12] = pose[27] = extension
                self.assertTrue(surface.draw(pose, hood))
                layer = surface.layer
                # A very small pose change can alter rasterization along
                # edges. It must not swap materials on the entire thumb.
                images.append(bytes(layer.constBits())[2::4])
            changes = sum(abs(a-b) > 8 for a, b in zip(*images))
            self.assertLess(changes, 250, (hood, changes))


if __name__ == '__main__':
    unittest.main()
