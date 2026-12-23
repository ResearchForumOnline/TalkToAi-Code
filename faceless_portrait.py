"""Full-frame Agent Zero video and the close-up finger-count camera."""
from functools import lru_cache
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QRadialGradient

from hand_actions import LIFT, gesture_length


ART = Path(__file__).resolve().parent / 'assets' / 'zero-avatar'


@lru_cache(maxsize=2)
def artwork(name='agent-zero.png'):
    return QImage(str(ART / name)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


def _ease(t):
    t = max(0., min(1., t))
    return t*t*(3.-2.*t)


def camera(p, bounds, steps, elapsed, seconds, level, motion, effects, take=None):
    """Cut in above the resting wrists before raised fingers enter the shot."""
    picture, wave, both = take if take else (None, 0., 0.)
    if picture is None or picture.isNull():
        picture = artwork()
        wave = both = 0.
    p.fillRect(bounds, Qt.black)
    if picture.isNull():
        return
    push = 0.
    if steps:
        left = gesture_length(steps) - elapsed
        push = _ease(min(elapsed, left) / (LIFT*.49))
    w, h = bounds.width(), bounds.height()
    scale = h/picture.height() * (1. + .32*push)
    scale -= (wave+both)*max(0., scale-w/(picture.width()*.75))
    sw = picture.width()*scale
    shift = wave*max(0., sw*.45-w*.5)
    y = bounds.top() + max(0., (h-picture.height()*scale)*.5)
    p.drawImage(QRectF(bounds.center().x()-sw/2+shift, y, sw, picture.height()*scale), picture)
    if not motion or not effects:
        return
    # Light the haze outside the hood. Audio amplitude controls the two
    # practical lights, leaving the black centre of the frame untouched.
    p.save()
    p.setPen(Qt.NoPen)
    for side, rgb in ((-1, (148, 39, 248)), (1, (29, 125, 247))):
        phase = seconds*.82 + side
        radius = min(w*.23, h*.31)
        x = bounds.center().x() + side*max(h*.43, w*.345)
        y = bounds.top() + h*(.4+.08*math.sin(phase*.86))
        spot = QPointF(x, y)
        brush = QRadialGradient(spot, radius)
        # Avoid washing the leather glove in a bright patch during a wave.
        gain = (1.-.85*wave) if side < 0 else 1.
        brush.setColorAt(0., QColor(*rgb, int(gain*(12+5*math.sin(phase)+29*max(0., min(1., level))))))
        brush.setColorAt(1., QColor(*rgb, 0))
        p.setBrush(brush)
        p.save()
        margin = min(w/2, .23*h*(1+.32*push))
        edge = bounds.center().x()+shift+side*margin
        start, end = (bounds.left(), edge) if side<0 else (edge, bounds.right())
        p.setClipRect(QRectF(start, bounds.top(), max(0., end-start), h), Qt.IntersectClip)
        p.drawEllipse(spot, radius, radius)
        p.restore()
    p.restore()


def hands(p, bounds, pose):
    """Project the six leather poses on each forearm, mirrored for the right hand."""
    atlas = artwork('agent-zero-hands.png')
    if atlas.isNull():
        from hand_rig import paint_hands
        paint_hands(p, bounds, **pose)
        return
    w, h = bounds.width(), bounds.height()
    t = pose['seconds']
    p.save()
    p.setClipRect(bounds, Qt.IntersectClip)
    for side, arm in ((1, 'left'), (-1, 'right')):
        raised = _ease((pose[arm]-.48)/.52)
        if not raised:
            continue
        count = max(0., min(5., pose[arm+'_count']))
        n = round(count)
        # All six crops pivot at the cuff. The back of each sleeve continues
        # past the edge of the shot, even on narrow portrait windows.
        cx = (218, 629, 1040)[n%3]
        src = QRectF(cx-200, 0 if n<3 else 627, 390, 610)
        span = min(w*.335, h*.43)
        scale = min(h/855., w/994.)
        change = math.sin(math.pi*(count % 1))
        yaw = 1.8*math.sin(t*1.86+side)
        x = bounds.center().x() + side*(span*raised + .005*h*math.sin(t*1.2))
        y = bounds.bottom() + (399 - 600*raised + 22*change + 3*math.sin(t*2.33+side))*scale
        p.save()
        p.translate(x, y)
        p.scale(side*scale, scale)
        p.rotate(8*(1.-raised)+yaw)
        p.drawImage(QRectF(-200, -385, 390, 610), atlas, src)
        p.restore()
    p.restore()
