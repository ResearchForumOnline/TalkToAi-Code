"""Use a single clock for the actor, both wrists, fingers, and lighting."""
from dataclasses import dataclass
from functools import lru_cache
import json
from math import cos, pi
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from call_effects import filmed_eyes
from hand_actions import BEAT, LIFT, HOLD, hand_pose, gesture_length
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
    second_frame: int | None = None
    second_opacity: float = 1.


def _lead(step):
    return 'right' if step.right is not None else 'left' if step.left is not None else None


def _ease(fraction):
    t = min(1., max(0., fraction))
    return t*t*(3.-2.*t)


def _take(steps,index,seconds,active):
    """Follow one continuous lift, hold and release for each visible arm."""
    beat = HOLD if len(steps)==1 else BEAT
    start = end = index
    while start and active(steps[start-1]):
        start -= 1
    while end+1 < len(steps) and active(steps[end+1]):
        end += 1
    duration = (end+1-start)*beat + (LIFT if end == len(steps)-1 else 0.)
    age = seconds-start*beat
    remaining = duration-age
    # Run the lift and lower once. For long sequences the steady hold between
    # two similar poses keeps the face alive without replaying the wave.
    if remaining < .36:
        frame = min(LAST, 127 + int((.36-remaining)*25))
    elif duration < 3.7:
        frame = FIRST + round((127-FIRST)*age/(duration-.36))
    else:
        if age<=3.12:
            frame = FIRST+round(age*25)
        else:
            # Complete the sway at frame 127, the start of the lowering
            # motion. Avoid jumping backwards to it halfway through a cycle.
            hold = duration-.36-3.12
            phase = (age-3.12)/hold
            radius = min(12.,hold*5.)
            frame = 127-round(radius*(1-cos(phase*max(1,round(hold/3.2))*2*pi)))
    return frame,min(_ease(age/.12), _ease(remaining/.13))


def sample(steps, seconds):
    """The leading hand stays up as the other joins a count from five to six."""
    if not steps or seconds >= gesture_length(steps):
        return None
    seconds = max(0., seconds)
    index = min(int(seconds/BEAT), len(steps)-1)
    step = steps[index]
    lead = _lead(step)
    if not lead:
        return None
    frame,alpha = _take(steps,index,seconds,lambda pose:_lead(pose)==lead)
    secondary,opacity = None,1.
    if None not in step:
        secondary,opacity = _take(steps,index,seconds,lambda pose:None not in pose)
    _, pose = hand_pose(steps, seconds)
    counts = [pose[key] if n is not None else None for key,n in zip(('left_count','right_count'),step)]
    return Sample(frame,*counts,alpha,secondary,opacity if secondary!=frame else 1.)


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


@lru_cache(maxsize=1)
def _film():
    # This fixed take is about 8 MB compressed. Avoid reopening the file
    # for every hand on every frame, without caching 87 full-size images.
    last=_index()[-1]
    expected=last[0]+last[1]
    if expected>16*1024*1024:
        raise ValueError('Oversized gesture take')
    with (FOLDER/'gesture.frames').open('rb') as stream:
        data=stream.read(expected+1)
    if len(data)!=expected:
        raise ValueError('Truncated gesture take')
    return data


@lru_cache(maxsize=3)
def _decode(frame):
    pos,length,*wrist = _index()[frame-FIRST]
    image = QImage.fromData(_film()[pos:pos+length],'JPEG')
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
            other = take.second_frame or take.frame
            arm,anchor = _decode(other)
            p.save()
            p.setOpacity(take.second_opacity)
            p.translate(SIZE[0],0)
            p.scale(-1,1)
            p.drawImage(0,0,_arm_copy(arm))
            _glove(p,anchor,take.left,other)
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

    def prepare(self, steps, seconds, agent):
        take = sample(steps,seconds)
        if not take:
            return None
        key = (take.frame,take.left,take.right,take.second_frame,take.second_opacity,agent)
        if key != self.last:
            try:
                self.image = render(take,agent)
            except (OSError, ValueError, IndexError, TypeError):
                self.image = None
            self.last = key
        return take

    def covers_stage(self,take):
        return bool(take and take.opacity>=1. and self.image is not None and not self.image.isNull())

    def paint(self, p, rect, steps, seconds, agent, *, take=None):
        take = take or self.prepare(steps,seconds,agent)
        if not take:
            return False
        if self.image is None or self.image.isNull():
            # A damaged or missing recorded asset must not turn a successful
            # gesture request into an invisible action.
            from hand_rig import paint_hands
            _,pose = hand_pose(steps,seconds)
            paint_hands(p,rect,**pose)
            return not rect.isEmpty() and max(pose['right'],pose['left'])>0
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
        return take.opacity>0 and not target.isEmpty()
