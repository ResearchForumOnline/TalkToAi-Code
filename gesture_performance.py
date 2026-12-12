"""Use a single clock for the actor, both wrists, fingers, and lighting."""
from dataclasses import dataclass
from functools import lru_cache
import json
from math import sin, pi
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from call_effects import filmed_eyes
from hand_actions import BEAT, LIFT, hand_pose
from hand_rig import _gauntlet, _hand, _held

FOLDER = Path(__file__).resolve().parent/'assets'/'zero-video'
FIRST = 49
LAST = 135
SIZE = (1080, 900)


@dataclass(frozen=True)
class Sample:
    frame: int
    left: float | None
    right: float | None
    opacity: float


def _sides(step):
    return tuple(n is not None for n in step)


def _ease(fraction):
    t = min(1., max(0., fraction))
    return t*t*(3.-2.*t)


def sample(steps, seconds):
    """Keep uninterrupted footage through count changes, cutting only on side changes."""
    if not steps or seconds >= len(steps)*BEAT + LIFT:
        return None
    seconds = max(0., seconds)
    index = min(int(seconds/BEAT), len(steps)-1)
    step = steps[index]
    sides = _sides(step)
    if not any(sides):
        return None
    start = end = index
    while start and _sides(steps[start-1]) == sides:
        start -= 1
    while end+1 < len(steps) and _sides(steps[end+1]) == sides:
        end += 1
    duration = (end+1-start)*BEAT + (LIFT if end == len(steps)-1 else 0.)
    age = seconds-start*BEAT
    remaining = duration-age
    # Run the lift and lower once. For long sequences the steady hold between
    # two similar poses keeps the face alive without replaying the wave.
    if remaining < .36:
        frame = min(LAST, 127 + int((.36-remaining)*25))
    elif duration < 3.7:
        frame = FIRST + round((127-FIRST)*age/(duration-.36))
    else:
        pos = age*25
        frame = FIRST+round(pos) if pos <= 78 else 115+round(12*sin((pos-78)/12+pi/2))
    _, pose = hand_pose(steps, seconds)
    counts = [pose[key] if active else None for key,active in zip(('left_count','right_count'), sides)]
    return Sample(frame, *counts, min(_ease(age/.12), _ease(remaining/.13)))


@lru_cache(maxsize=1)
def _index():
    rows = json.loads((FOLDER/'gesture.json').read_bytes())
    if len(rows) != LAST-FIRST+1:
        raise ValueError('Incomplete gesture index')
    offset = 0
    for pos,length,x,y,angle,scale in rows:
        if not (pos == offset and 0 < length < 1024**2 and 0 < x < 410 and
                0 < y < 900 and -60 <= angle <= 60 and 1 <= scale <= 2):
            raise ValueError('Invalid gesture index')
        offset += length
    if offset != (FOLDER/'gesture.frames').stat().st_size:
        raise ValueError('Incomplete gesture take')
    return rows


@lru_cache(maxsize=3)
def _decode(frame):
    pos,length,*wrist = _index()[frame-FIRST]
    with (FOLDER/'gesture.frames').open('rb') as stream:
        stream.seek(pos)
        image = QImage.fromData(stream.read(length),'JPEG')
    if (image.width(), image.height()) != SIZE:
        raise ValueError('Invalid gesture frame')
    return image, wrist


def _glove(p, wrist, count, frame):
    x,y,angle,scale = wrist
    p.save()
    p.translate(x,y)
    # The source shows the performer's right palm. Mirror the entire take
    # for left-only requests so handedness is independent of camera width.
    p.setPen(Qt.NoPen)
    p.rotate(angle)
    p.scale(-scale*.96,scale*.96)
    opening = min(_ease((frame-48)/7.), _ease((136-frame)/7.))
    if opening == 1. and float(count).is_integer():
        p.drawImage(QRectF(-106,-210,192,234),_held(-1,int(count)))
    else:
        p.setRenderHint(QPainter.Antialiasing)
        _hand(p,-1,opening,count,.75)
    p.drawImage(QRectF(-54,-17,108,75),_gauntlet(-1))
    p.restore()


def _arm_copy(image):
    """Feather the second sleeve inside the jacket without reflecting the face."""
    patch = image.copy(0,0,414,900).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    painter = QPainter(patch)
    try:
        fade = QLinearGradient(321,0,414,0)
        fade.setColorAt(0,QColor(0,0,0,255))
        fade.setColorAt(1,QColor(0,0,0,0))
        painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        painter.fillRect(patch.rect(),fade)
        # Only the lower half needs to reach the lapel. A wider mirror at
        # the top would double the hair at the edge of the portrait.
        fade = QLinearGradient(0,264,0,343)
        fade.setColorAt(0,QColor(0,0,0,0))
        fade.setColorAt(1,QColor(0,0,0,255))
        painter.fillRect(patch.rect(),fade)
    finally:
        painter.end()
    return patch


def render(take,agent):
    raw, wrist = _decode(take.frame)
    image = raw.copy()
    p = QPainter(image)
    try:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if take.left is not None and take.right is not None:
            p.save()
            p.translate(SIZE[0],0)
            p.scale(-1,1)
            p.drawImage(0,0,_arm_copy(raw))
            _glove(p,wrist,take.left,take.frame)
            p.restore()
        _glove(p,wrist,take.right if take.right is not None else take.left,take.frame)
        # The existing eye cues were measured at half resolution, before the square crop.
        p.translate(-420,0)
        p.scale(2,2)
        filmed_eyes(p,'wave',take.frame,agent)
    finally:
        p.end()
    return image if take.right is not None else image.mirrored(True,False)


class GesturePlayer:
    """One last rendered frame per stage. No video decoder thread, GPU or camera."""
    def __init__(self):
        self.last = None
        self.image = None

    def paint(self, p, rect, steps, seconds, agent):
        take = sample(steps,seconds)
        if not take:
            return
        key = (take.frame,take.left,take.right,agent)
        if key != self.last:
            try:
                self.image = render(take,agent)
            except (OSError, ValueError, IndexError, TypeError):
                self.image = None
            self.last = key
        if self.image is None:
            return
        scale = min(rect.width()/SIZE[0],rect.height()/SIZE[1])
        target = QRectF(0,0,SIZE[0]*scale,SIZE[1]*scale)
        target.moveCenter(rect.center())
        p.save()
        p.setOpacity(take.opacity)
        p.fillRect(rect,QColor('#080e18'))
        if target.width()+1 < rect.width():
            # Dim the side lighting, continuing the colours of the filmed set.
            p.drawImage(rect,self.image.scaled(16,12))
            p.fillRect(rect,QColor(6,9,15,143))
        p.drawImage(target,self.image)
        p.restore()
