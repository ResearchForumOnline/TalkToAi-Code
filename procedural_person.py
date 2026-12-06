"""CPU-rendered portrait with a projected face rig and audio-timed lip poses."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen, QPolygonF, QRadialGradient


# Mouth width, jaw opening and upper-teeth visibility.
VISEMES = {'rest': (1., 0., 0.), 'open': (.95, 1., .2), 'wide': (1.25, .52, .45),
           'round': (.59, .76, 0.), 'teeth': (1.11, .34, 1.)}
# Smile, brow tilt and eye openness.
EXPRESSIONS = {'happy': (8, 2, .82), 'smile': (6, 1, .9), 'smirk': (4, 4, .92),
               'sad': (-5, 5, .73), 'sympathetic': (-2, 5, .93), 'angry': (-3, -7, .72),
               'mardy': (-6, -3, .65), 'curious': (1, 5, 1.15)}


def lip_pose(track, elapsed):
    if track is None or elapsed < 0 or elapsed >= len(track.frames) * track.interval:
        return VISEMES['rest']
    frame = elapsed / track.interval
    sample = int(frame)

    def pose(index):
        name, level = track.frames[index]
        if name == 'rest':
            return VISEMES['rest']
        width, opening, teeth = VISEMES.get(name, VISEMES['open'])
        return 1 + (width - 1) * level, opening * level, teeth * level

    before = pose(sample - 1) if sample else VISEMES['rest']
    after = pose(sample)
    fraction = min(1., (frame - sample) * 2)
    blend = fraction * fraction * (3 - 2 * fraction)
    return tuple(a + (b - a) * blend for a, b in zip(before, after))


def paint_portrait(painter, target, *, seconds, phase, mood, lips, motion):
    """Draw facial layers from the same depth coordinates so they track the head."""
    background = QRadialGradient(target.center(), max(target.width(), target.height()) * .63)
    background.setColorAt(0, QColor('#203f4d'))
    background.setColorAt(1, QColor('#0a141c'))
    painter.fillRect(target, background)
    painter.save()
    scale = min(target.width() / 310, target.height() / 295)
    painter.translate(target.center() + QPointF(0, -6 * scale))
    painter.scale(scale, scale)
    painter.setPen(Qt.NoPen)

    yaw = pitch = lift = 0.
    if motion:
        yaw = .14 * math.sin(seconds * .95) + (.16 if phase == 'thinking' else 0.)
        pitch = .05 * math.sin(seconds * 1.6) + (.07 if phase == 'listening' else 0.)
        lift = 2.5 * math.sin(seconds * 1.8)
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    cos_pitch, sin_pitch = math.cos(pitch), math.sin(pitch)

    def point(x, y, z=0):
        horizontal = x * cos_yaw + z * sin_yaw
        depth = z * cos_yaw - x * sin_yaw
        vertical = y * cos_pitch - depth * sin_pitch
        depth = y * sin_pitch + depth * cos_pitch
        perspective = 340 / (340 - depth)
        return QPointF(horizontal * perspective, vertical * perspective + lift)

    def facet(colour, *vertices):
        painter.setBrush(colour)
        painter.drawPolygon(QPolygonF([point(*vertex) for vertex in vertices]))

    def curve(start, first, second, end, colour, width):
        path = QPainterPath(point(*start))
        path.cubicTo(point(*first), point(*second), point(*end))
        painter.setPen(QPen(QColor(colour), width, Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        painter.setPen(Qt.NoPen)

    # The jacket stays planted while the head and neck move above it.
    painter.setBrush(QColor('#284450'))
    painter.drawRoundedRect(QRectF(-113, 91, 226, 91), 40, 40)
    facet(QColor('#5b797d'), (-25, 55, 2), (25, 55, 2), (30, 98, 0), (0, 111, 2), (-30, 98, 0))
    painter.setBrush(QColor('#366675'))
    painter.drawRoundedRect(QRectF(-41, 116, 82, 4), 2, 2)
    for side in (-1, 1):
        ear = point(side * 66, -13, 1)
        painter.setBrush(QColor('#52777b'))
        painter.drawEllipse(ear, 11, 21)

    skin = QLinearGradient(point(-55, -105, 15), point(55, 64, 10))
    skin.setColorAt(0, QColor('#bee2d7'))
    skin.setColorAt(.52, QColor('#87bcb6'))
    skin.setColorAt(1, QColor('#527e85'))
    facet(skin, (-58, -86, 5), (-28, -111, 18), (29, -111, 18), (58, -86, 5),
          (67, -40, 3), (59, 24, 7), (36, 59, 17), (0, 74, 23), (-36, 59, 17),
          (-59, 24, 7), (-67, -40, 3))
    facet(QColor('#416672'), (-58, -86, 6), (-28, -111, 19), (29, -111, 19), (58, -86, 6),
          (63, -66, 7), (34, -82, 29), (-19, -78, 29), (-61, -57, 7))
    facet(QColor('#6fa6a7'), (67, -39, 4), (50, -11, 24), (39, 48, 23), (59, 24, 8))
    facet(QColor('#acd4ca'), (-66, -39, 4), (-44, -13, 24), (-25, 22, 31), (-59, 24, 8))
    facet(QColor('#6c9e9e'), (0, -40, 31), (10, 12, 41), (0, 18, 45), (-10, 12, 41))

    smile, brow, openness = EXPRESSIONS.get(mood, (0, 0, 1))
    if motion:
        blink = max(0., 1 - abs(seconds % 4.3 - 3.8) / .13)
        openness *= 1 - .94 * blink
    for side in (-1, 1):
        eye = point(side * 29, -30, 29)
        painter.setBrush(QColor('#244047'))
        painter.drawEllipse(eye, 14, max(1., 7 * openness))
        if openness > .21:
            painter.setBrush(QColor('#c5fff0'))
            gaze = point(side * 29 + (4 if phase == 'thinking' else 0), -31, 30)
            painter.drawEllipse(gaze, 3.8, min(5., 6 * openness))
        curve((side * 14, -47 + brow * .55, 30), (side * 23, -53, 30),
              (side * 34, -53, 27), (side * 44, -46 - brow * .65, 23), '#31575d', 3)

    width, opening, teeth = lips
    half = 22 * width
    top, bottom = 34 - 4 * opening, 35 + 23 * opening
    corner = 35 - smile
    mouth = QPainterPath(point(-half, corner, 27))
    mouth.cubicTo(point(-half * .45, top, 35), point(half * .45, top, 35), point(half, corner, 27))
    mouth.cubicTo(point(half * .55, bottom, 35), point(-half * .55, bottom, 35), point(-half, corner, 27))
    painter.setBrush(QColor('#233d43'))
    painter.drawPath(mouth)
    if teeth > .12 and opening > .08:
        painter.save()
        painter.setClipPath(mouth, Qt.IntersectClip)
        facet(QColor('#e1f1e9'), (-half, top - 2, 32), (half, top - 2, 32),
              (half, top + 3 + 5 * teeth, 33), (-half, top + 3 + 5 * teeth, 33))
        painter.restore()
    painter.restore()
