"""Offscreen motion and silhouette checks. No camera, GPU or actor asset required."""
import math
import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from hand_rig import _RAYS, _arm, _ray, paint_hands


def _render(count=5, left=1., right=0., time=1., target=None):
    img = QImage(720, 540, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    try:
        paint_hands(p, target or QRectF(img.rect()), left=left, right=right,
                    left_count=count, right_count=count, seconds=time)
        if p.hasClipping() or not p.transform().isIdentity() or p.opacity() != 1:
            raise AssertionError('Gesture changed the portrait painter state')
    finally:
        p.end()
    return img


def _silhouette(img, y):
    return [img.pixelColor(x, y).alpha() > 128 for x in range(img.width())]


class HandRigTests(unittest.TestCase):
    def test_padded_fingers_keep_their_width_and_the_cuff_flares(self):
        img = _render(5)
        tips = _silhouette(img, 180)
        changes = [x for x in range(1,len(tips)) if tips[x] != tips[x-1]]
        self.assertEqual(len(changes),8)
        widths = [end-start for start,end in zip(changes[::2],changes[1::2])]
        self.assertGreaterEqual(min(widths),22)
        self.assertGreaterEqual(sum(widths),100)
        cuff = _silhouette(img, 350)
        self.assertGreaterEqual(sum(cuff),96)
        self.assertGreater(sum(cuff),sum(_silhouette(img, 323)))

    def test_black_leather_covers_open_and_folded_hands(self):
        for count in (0, 2, 5):
            img = _render(count, 1, 1)
            # Sample across the rendered palms, fingertips and thumb, excluding sleeves.
            samples = [img.pixelColor(x, y) for x in range(28, 691, 4) for y in range(120, 320, 4)]
            opaque = [colour for colour in samples if colour.alpha() > 245]
            self.assertGreater(len(opaque), 700)
            self.assertTrue(all(c.red() < 144 for c in opaque))
            self.assertLess(sum(c.lightness() for c in opaque) / len(opaque), 55)
            self.assertGreater(max(c.lightness() for c in opaque), 48)

    def test_requested_digits_separate_and_thumb_opens_last(self):
        for n in range(6):
            with self.subTest(count=n):
                img = _render(n)
                band = _silhouette(img, 180)
                tips = sum(b and not a for a,b in zip(band, band[1:]))
                self.assertEqual(tips, min(4, n))
                self.assertEqual(any(_silhouette(img, 234)[474:515]), n == 5)

    def test_own_left_and_right_are_mirrored_and_clear_of_the_face(self):
        for left, right in ((1,0), (0,1), (1,1)):
            img = _render(left=left, right=right)
            band = _silhouette(img, 245)
            self.assertEqual(any(band[480:]), bool(left))
            self.assertEqual(any(band[:240]), bool(right))
            for y in range(85, 305, 10):
                self.assertFalse(any(_silhouette(img, y)[250:470]))

    def test_forearm_is_connected_through_the_lift_and_preserves_the_actor_shoulder(self):
        for i in range(21):
            elbow,wrist,depth = _arm(i/20,1.)
            self.assertAlmostEqual(math.hypot(wrist.x()-elbow.x(),wrist.y()-elbow.y(),depth),255.)
            self.assertGreater(elbow.y(),540)
            self.assertLess(wrist.x(),elbow.x())
        for fraction in (.60,.75,.9,1.):
            img = _render(4,left=fraction)
            rows = [_silhouette(img,y) for y in range(370,540,6)]
            visible = [i for i,row in enumerate(rows) if any(row)]
            self.assertEqual(visible,list(range(visible[0],len(rows))))
            self.assertFalse(any(_silhouette(img,390)[460:535]))
        def centre(y):
            band = _silhouette(img,y)
            return (band.index(True)+len(band)-1-band[::-1].index(True))/2.
        self.assertGreater(centre(520),centre(390)+20)

    def test_bone_lengths_are_fixed_through_the_curl(self):
        for i, (_, _, _, _, lengths) in enumerate(_RAYS):
            for t in (0., .2, .5, .8, 1.):
                joints, _ = _ray(i, t, .4)
                for a,b,expected in zip(joints, joints[1:], lengths):
                    self.assertAlmostEqual(math.dist(a,b), expected)
            self.assertGreater(_ray(i, 1., .4)[0][-1][1], _ray(i, 0., .4)[0][-1][1])

    def test_idle_is_transparent_and_lift_moves_through_the_frame(self):
        self.assertEqual(_render(left=0), _render(left=0, right=0, count=0))
        self.assertFalse(any(_silhouette(_render(left=0), 500)))
        self.assertFalse(any(_silhouette(_render(left=.55), 180)))
        self.assertNotEqual(_render(), _render(time=3.6))
        self.assertNotEqual(_render(2.5), _render(2))
        self.assertNotEqual(_render(2.5), _render(3))
        narrow = _render(4,1,1,target=QRectF(200,90,320,350))
        self.assertFalse(any(_silhouette(narrow, 450)))
        self.assertTrue(any(_silhouette(narrow, 410)))


if __name__ == '__main__':
    unittest.main()
