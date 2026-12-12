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


class PortraitMotion:
    def __init__(self):
        self.last = 0.
        self.values = (0., 0., 0., 0., 0., 0., 1.)

    def sample(self, seconds, phase, mood, motion):
        expression = EXPRESSIONS.get(mood, (0, 0, 1))
        if not motion:
            self.values = (0., 0., 0., 0., *expression)
            self.last = seconds
            return self.values
        yaw = .11 * math.sin(seconds * .85) + (.13 if phase == 'thinking' else 0.)
        pitch = .035 * math.sin(seconds * 1.4) + (.06 if phase == 'listening' else 0.)
        lift = 1.7 * math.sin(seconds * 1.6)
        gaze = 2 * math.sin(seconds * .7) + (3.5 if phase == 'thinking' else 0.)
        dt = max(0., min(.1, seconds - self.last))
        blend = -math.expm1(-9 * dt)
        target = (yaw, pitch, lift, gaze, *expression)
        self.values = tuple(a + (b - a) * blend for a, b in zip(self.values, target))
        self.last = seconds
        return self.values


def paint_portrait(painter, target, *, seconds, attitude, lips, motion, eye_tint=None):
    """Draw facial layers from the same depth coordinates so they track the head."""
    background = QRadialGradient(target.center(), max(target.width(), target.height()) * .63)
    background.setColorAt(0, QColor('#34464a'))
    background.setColorAt(1, QColor('#141d26'))
    painter.fillRect(target, background)
    painter.save()
    scale = min(target.width() / 310, target.height() / 295)
    painter.translate(target.center() + QPointF(0, -6 * scale))
    painter.scale(scale, scale)
    painter.setPen(Qt.NoPen)

    yaw, pitch, lift, gaze, smile, brow, openness = attitude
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

    def surface(start, *segments):
        path = QPainterPath(point(*start))
        for first, second, end in segments:
            path.cubicTo(point(*first), point(*second), point(*end))
        return path

    def draw_surface(brush, path):
        painter.setBrush(brush)
        painter.drawPath(path)

    def curve(start, first, second, end, colour, width):
        painter.setPen(QPen(QColor(colour), width, Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(surface(start, (first, second, end)))
        painter.setPen(Qt.NoPen)

    # The jacket stays planted while the head and neck move above it.
    painter.setBrush(QColor('#243540'))
    painter.drawRoundedRect(QRectF(-113, 91, 226, 91), 40, 40)
    neck = QLinearGradient(point(-26, 75, 2), point(30, 100, 2))
    neck.setColorAt(0, QColor('#ad7562'))
    neck.setColorAt(1, QColor('#69463f'))
    draw_surface(neck, surface((-24, 50, 3), ((-24, 80, 3), (-24, 88, 3), (-30, 96, 1)),
                               ((-19, 116, 0), (19, 116, 0), (30, 96, 1)),
                               ((24, 88, 3), (24, 80, 3), (24, 50, 3))))
    for side in (-1, 1):
        ear = point(side * 66, -13, 1)
        painter.setBrush(QColor('#a16d5e'))
        painter.drawEllipse(ear, 9, 19)
        painter.setBrush(QColor('#885346'))
        painter.drawEllipse(ear, 5, 12)

    face = surface((0, -112, 17), ((43, -112, 12), (67, -88, 3), (67, -42, 3)),
                   ((68, 9, 3), (57, 49, 12), (29, 65, 21)),
                   ((12, 76, 24), (-12, 76, 24), (-29, 65, 21)),
                   ((-57, 49, 12), (-68, 9, 3), (-67, -42, 3)),
                   ((-67, -88, 3), (-43, -112, 12), (0, -112, 17)))
    skin = QLinearGradient(point(-58, -83, 15), point(57, 70, 10))
    skin.setColorAt(0, QColor('#f4c9a9'))
    skin.setColorAt(.48, QColor('#d6a084'))
    skin.setColorAt(1, QColor('#98675a'))
    draw_surface(skin, face)
    painter.save()
    painter.setClipPath(face, Qt.IntersectClip)
    for x, y, radius, colour in ((-34, 5, 32, QColor(255, 208, 165, 120)),
                                 (40, 8, 35, QColor(137, 65, 62, 95)),
                                 (0, 60, 28, QColor(110, 61, 54, 110))):
        light = QRadialGradient(point(x, y, 20), radius)
        light.setColorAt(0, colour)
        light.setColorAt(1, QColor(colour.red(), colour.green(), colour.blue(), 0))
        draw_surface(light, face)
    painter.restore()
    hair = QLinearGradient(point(-36, -118, 20), point(36, -60, 23))
    hair.setColorAt(0, QColor('#51433c'))
    hair.setColorAt(1, QColor('#261e20'))
    draw_surface(hair, surface((-67, -45, 4), ((-76, -92, 7), (-39, -119, 19), (-3, -118, 26)),
                               ((42, -122, 19), (75, -94, 9), (66, -47, 5)),
                               ((55, -61, 18), (42, -81, 27), (24, -85, 29)),
                               ((-5, -73, 32), (-40, -84, 22), (-67, -45, 4))))
    nose = QLinearGradient(point(-11, -36, 33), point(13, 12, 40))
    nose.setColorAt(0, QColor(245, 198, 170, 0))
    nose.setColorAt(.65, QColor(245, 195, 161, 190))
    nose.setColorAt(1, QColor(133, 77, 66, 190))
    draw_surface(nose, surface((0, -39, 33), ((2, -17, 35), (8, -5, 41), (11, 11, 40)),
                               ((6, 18, 43), (-6, 18, 43), (-11, 11, 40)),
                               ((-8, -5, 41), (-2, -17, 35), (0, -39, 33))))

    if motion:
        blink = max(0., 1 - abs(seconds % 4.7 - 4.1) / .15)
        openness *= 1 - .94 * blink
    for side in (-1, 1):
        center = side * 29
        left, right = (center - 13, -30, 27), (center + 13, -30, 27)
        lid = max(.55, 7 * openness)
        eye = surface(left, ((center - 7, -31 - lid, 31), (center + 7, -31 - lid, 31), right),
                      ((center + 6, -29 + lid * .65, 31), (center - 6, -29 + lid * .65, 31), left))
        draw_surface(QColor('#f2e6d9'), eye)
        painter.save()
        painter.setClipPath(eye, Qt.IntersectClip)
        pupil = point(center + gaze, -30, 31)
        for colour, radius in (('#58666b', 6), ('#22282a', 3.1)):
            painter.setBrush(QColor(colour))
            painter.drawEllipse(pupil, radius, radius)
        painter.setBrush(QColor('#fff7e7'))
        painter.drawEllipse(pupil + QPointF(-1.8, -2.1), 1.1, 1.1)
        if eye_tint and lid>1.8:
            from call_effects import light_eye
            light_eye(painter,pupil,6,min(6.,lid),eye_tint)
        painter.restore()
        curve(left, (center - 7, -31 - lid, 31), (center + 7, -31 - lid, 31), right, '#583f38', 1.5)
        curve((side * 14, -47 + brow * .55, 30), (side * 23, -53, 30),
              (side * 34, -53, 27), (side * 44, -46 - brow * .65, 23), '#614737', 3)

    width, opening, teeth = lips
    half = 22 * width
    top, bottom = 34 - 4 * opening, 35 + 23 * opening
    corner = 35 - smile
    mouth = QPainterPath(point(-half, corner, 27))
    mouth.cubicTo(point(-half * .45, top, 35), point(half * .45, top, 35), point(half, corner, 27))
    mouth.cubicTo(point(half * .55, bottom, 35), point(-half * .55, bottom, 35), point(-half, corner, 27))
    draw_surface(QColor('#4d292b'), mouth)
    if teeth > .12 and opening > .08:
        painter.save()
        painter.setClipPath(mouth, Qt.IntersectClip)
        facet(QColor('#e9dbca'), (-half, top - 2, 32), (half, top - 2, 32),
              (half, top + 3 + 5 * teeth, 33), (-half, top + 3 + 5 * teeth, 33))
        painter.restore()
    curve((-half, corner, 27), (-half * .45, top, 35), (half * .45, top, 35), (half, corner, 27),
          '#91574d', 2.1)
    curve((half, corner, 27), (half * .55, bottom, 35), (-half * .55, bottom, 35), (-half, corner, 27),
          '#b77765', 2.6)
    painter.restore()
