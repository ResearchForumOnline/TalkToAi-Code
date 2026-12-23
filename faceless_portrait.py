"""Continuous framing and voice-driven lighting for Agent Zero."""
from functools import lru_cache
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QRadialGradient


ART = Path(__file__).resolve().parent / 'assets' / 'zero-avatar'


@lru_cache(maxsize=2)
def artwork(name='agent-zero.png'):
    return QImage(str(ART / name)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


def camera(p,bounds,picture,seconds,level,motion,effects):
    """Frame the hood and lapels above the rest pose, leaving room for both arms."""
    if picture.isNull():
        picture=artwork()
    p.fillRect(bounds,Qt.black)
    if picture.isNull():
        return
    w,h=bounds.width(),bounds.height()
    scale=h/(picture.height()*.77)
    sw=picture.width()*scale
    p.drawImage(QRectF(bounds.center().x()-sw/2,bounds.top(),sw,picture.height()*scale),picture)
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
        brush.setColorAt(0., QColor(*rgb, int((12+5*math.sin(phase)+29*max(0., min(1., level))))))
        brush.setColorAt(1., QColor(*rgb, 0))
        p.setBrush(brush)
        p.save()
        margin = min(w/2, .23*h)
        edge = bounds.center().x()+side*margin
        start, end = (bounds.left(), edge) if side<0 else (edge, bounds.right())
        p.setClipRect(QRectF(start, bounds.top(), max(0., end-start), h), Qt.IntersectClip)
        p.drawEllipse(spot, radius, radius)
        p.restore()
    p.restore()
