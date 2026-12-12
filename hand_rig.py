"""Articulated, CPU-rendered arm gestures for the two Zero portraits."""
from functools import lru_cache
from math import atan2, cos, degrees, hypot, sin
from random import Random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient


@lru_cache(maxsize=1)
def _grain():
    # One leather grain tile, attached to the garment as the joints move.
    rng = Random(8143)
    bits = bytearray()
    for _ in range(96*96):
        light = rng.random() < .25
        tint = 235 if light else 8
        bits.extend((tint, tint, tint, rng.randrange(15 if light else 52)))
    return QBrush(QImage(bits, 96, 96, QImage.Format_RGBA8888).convertToFormat(QImage.Format_ARGB32_Premultiplied))


def _unit(x):
    return min(1., max(0., x))


def _ease(x):
    t = _unit(x)
    return t * t * (3. - 2. * t)


def _ramp(x0, y0, x1, y1, colours):
    brush = QLinearGradient(x0, y0, x1, y1)
    for pos, colour in colours:
        brush.setColorAt(pos, QColor(colour))
    return brush


def _stroke(p, colour, width, start, first, second, end):
    path = QPainterPath(start)
    path.cubicTo(first, second, end)
    p.strokePath(path, QPen(QColor(colour), width, Qt.SolidLine, Qt.RoundCap))


def _glow(p, point, w, h, colour):
    """A soft elliptical highlight or contact shadow."""
    p.save()
    p.translate(point)
    p.scale(w, h)
    brush = QRadialGradient(QPointF(), 1.)
    tint = QColor(colour)
    brush.setColorAt(0, tint)
    tint.setAlpha(0)
    brush.setColorAt(1, tint)
    p.setBrush(brush)
    p.drawEllipse(QPointF(), 1., 1.)
    p.restore()


def _sleeve(p, start, end, top, bottom, side, cuff=False):
    """A fitted leather sleeve. The near end of the forearm carries the cuff."""
    delta = end - start
    h = max(1., hypot(delta.x(), delta.y()))
    p.save()
    p.translate(start)
    p.rotate(-degrees(atan2(delta.x(), delta.y())))
    p.scale(1., h/190.)
    p.drawImage(QRectF(-66,-22,132,256), _leather(top,bottom,side,cuff))
    p.restore()


@lru_cache(maxsize=4)
def _leather(top, bottom, side, cuff):
    """Light each sleeve once. The moving joints set its projected length."""
    h = 190.
    image = QImage(264, 512, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.scale(2.,2.)
    p.translate(66,22)
    shape = QPainterPath(QPointF(-top, 0))
    if cuff:
        shape.cubicTo(-top, -top*.53, top*.94, -top*.53, top, 0)
    else:
        shape.cubicTo(-top*.26, -top*.23, top*.94, -top*.07, top, top)
    shape.cubicTo(top*1.16, h*.45, bottom*.94, h*.76, bottom, h)
    shape.cubicTo(bottom*.9, h+bottom*.88, -bottom*.94, h+bottom*.88, -bottom, h)
    shape.cubicTo(-bottom*.98, h*.74, -top*1.06, h*.42, -top, 0)
    rim = '#1f6f8e' if side < 0 else '#6e5144'
    p.fillPath(shape, _ramp(-bottom, 0, bottom, 0, [
        (0, '#050608'), (.14, '#18191f'), (.23, '#090911'), (.39, '#050608'),
        (.62, '#1c1e25'), (.73, '#111217'), (.85, '#282a30'), (.97, '#07080b'), (1, rim)]))
    p.setClipPath(shape, Qt.IntersectClip)
    _glow(p, QPointF(top*.22, top*.35), top, top*.77, '#4367707b')
    if not cuff:
        for dy, colour in ((4, '#81595a56'), (6, '#d5030508'), (14, '#bd030508'), (16, '#7942434e')):
            _stroke(p, colour, 1.6, QPointF(-top, dy), QPointF(-top*.27, -top*.21+dy),
                    QPointF(top*.71, -top*.09+dy), QPointF(top, top+dy))
        _glow(p, QPointF(top*.5, h*.36), top*.93, h*.43, '#98000205')
    for t, lift in ((.25, .05), (.58, -.04), (.68, .03), (.8, -.13), (.96, .06)):
        y = h*t
        r = top + t*(bottom-top)
        a, b, c, d = (QPointF(-r*.67, y+r*lift), QPointF(.15*r, y+r*.27),
                      QPointF(.5*r, y-r*.12), QPointF(1.14*r, y-r*.21))
        b += QPointF(0, r*lift)
        d += QPointF(0, r*lift*4)
        _stroke(p, '#9d020108', 3.7, a, b, c, d)
        _stroke(p, '#3269727e', 1.15, *(q-QPointF(0, 2.4) for q in (a, b, c, d)))
        _glow(p, QPointF(r*.52, y-5), r*.58, 4., '#39565866')
    if cuff:
        p.fillRect(QRectF(-top*1.2, -top, top*2.4, top+min(29., h*.46)),
                   _ramp(-top, 0, top, 0, [(0, '#212028'), (.15, '#070810'),
                                          (.65, '#303038'), (.91, '#08090d'), (1, rim)]))
        hem = min(28., h*.46)
        for off, colour in ((0, '#030509'), (-1.6, '#5a55575a'), (-4, '#a508080b')):
            _stroke(p, colour, 1.15, QPointF(-top, hem+off), QPointF(-top*.43, hem+off-3),
                    QPointF(top*.52, hem+off+3), QPointF(top, hem+off))
        snap = QPointF(top*.46, hem*.43)
        p.setBrush(QColor('#07080a'))
        p.drawEllipse(snap, 4.7, 4.7)
        p.setBrush(_ramp(snap.x()-4, snap.y()-4, snap.x()+3, snap.y()+3,
                         [(0, '#bbb7ad'), (.29, '#6d7074'), (.64, '#181b1e'), (1, '#676669')]))
        p.drawEllipse(snap, 3.6, 3.6)
    p.fillPath(shape, _grain())
    p.end()
    return image


# Radial to ulnar. Each ray has a knuckle, spread angle, width and three
# phalange lengths. The little finger starts below the transverse arch.
_RAYS = (
    (-34, 87, -.211, 12.6, (39, 23, 17)),
    (-10, 91, -.016, 13.0, (43, 26, 18)),
    (14, 88, .163, 12.5, (40, 24, 17)),
    (36, 80, .38, 11.1, (31, 18, 14)),
)


def _ray(index, opening, t):
    x, y, spread, radius, bones = _RAYS[index]
    z = 0.
    curl = 1. - opening
    spread = spread * opening + (1.5-index)*.06*curl + .008*sin(t*1.5+index)
    # Flex at the MCP first. PIP and DIP close around the palm with the distal
    # joint following the middle joint rather than rotating as a rigid stick.
    flex = .035 + curl * (1.14 + index*.035) + .022*sin(t*1.2+index)
    bend = (0., .04 + 1.46*_ease(curl*1.15), .018 + .99*_ease(curl*1.08))
    joints = [(x, y, z)]
    for length, angle in zip(bones, bend):
        flex += angle
        x += length*sin(spread)*cos(flex)
        y += length*cos(spread)*cos(flex)
        z += length*sin(flex)
        joints.append((x, y, z))
    return joints, radius


_GLOVE = ((0., '#46a2c4'), (.055, '#244661'), (.16, '#10151d'), (.32, '#07090d'),
          (.48, '#101218'), (.67, '#292b31'), (.76, '#55555b'), (.85, '#242327'),
          (.94, '#161418'), (1., '#88654b'))


def _seam(p, a, b, c, d):
    """Double-turned leather with a fine, recessed line of stitching."""
    path = QPainterPath(a)
    path.cubicTo(b, c, d)
    p.strokePath(path, QPen(QColor('#d4040508'), 2.1))
    path.translate(0, -.85)
    p.strokePath(path, QPen(QColor('#6468737d'), .66))
    path.translate(0, -1.5)
    thread = QPen(QColor('#8a777779'), .65)
    thread.setDashPattern([2.5, 2.5])
    p.strokePath(path, thread)


def _pad(p, path, top, bottom, *, stitched=False):
    """A raised, bevelled leather panel with a recessed welt."""
    light = QLinearGradient(top, bottom)
    for at, col in ((0., '#828387'),(.14, '#42454a'),(.36, '#24282e'),
                    (.67, '#17191f'),(.90, '#0c0d11'),(1., '#37383b')):
        light.setColorAt(at, QColor(col))
    p.strokePath(path, QPen(QColor('#060709'), 2.6))
    p.fillPath(path, light)
    if stitched:
        thread = QPen(QColor('#b2999b9e'), .75)
        thread.setDashPattern([2.2,2.1])
        p.strokePath(path, thread)


def _digit(p, project, joints, radius, side, curl, thumb=False):
    """Fit the leather shells to the phalanges as the fingers flex."""
    points = [project(*q) for q in joints]
    factors = (1.32, 1.12, .99, .91) if thumb else (1., .99, .94, .86)
    for i, (base, tip) in enumerate(zip(points, points[1:])):
        delta = tip-base
        h = hypot(delta.x(), delta.y())
        r, s = factors[i]*radius+.45, factors[i+1]*radius+.45
        p.save()
        p.translate(base)
        angle = atan2(delta.x(), -delta.y())
        p.rotate(degrees(angle))
        light = 1 if side*cos(angle) > 0 else -1
        leather = _ramp(-r*light, 0, r*light, 0, _GLOVE)
        path = QPainterPath(QPointF(-r, 0))
        path.cubicTo(-r*1.08, -h*.41, -s*1.10, -h*.75, -s, -h)
        path.cubicTo(-s, -h-s*1.32, s*.97, -h-s*1.35, s, -h)
        path.cubicTo(s*1.12, -h*.65, r*1.06, -h*.4, r, 0)
        path.cubicTo(r, r, -r, r, -r, 0)
        p.fillPath(path, leather)
        p.setClipPath(path, Qt.IntersectClip)
        _stroke(p, '#a8050608', .85, QPointF(-r*.7, 0), QPointF(-r*.7, -h*.4),
                QPointF(-s*.75, -h*.8), QPointF(-s*.68, -h))
        _stroke(p, '#6854626d', .52, QPointF(-r*.64, 0), QPointF(-r*.64, -h*.4),
                QPointF(-s*.69, -h*.8), QPointF(-s*.62, -h))
        if i:
            _glow(p, QPointF(0, 1), r*1.36, r*.79, '#c8030407')
            _stroke(p, '#d0000104', 1.24, QPointF(-r*.9, -1.8), QPointF(-r*.5, 1.4),
                    QPointF(r*.25, 1.4), QPointF(r*.92, -.7))
            _stroke(p, '#855d656b', .9, QPointF(-r*.81, -2), QPointF(-r*.4, -.2),
                    QPointF(r*.3, -.5), QPointF(r*.89, -1.6))
            _stroke(p, '#a6020305', .7, QPointF(-r*.66, -4), QPointF(-r*.14, -2),
                    QPointF(r*.3, -3.7), QPointF(r*.74, -3.1))
        _glow(p, QPointF(.08*s, -h-s*.28), s*1.12, s, '#93040609')
        _glow(p, QPointF(.3*s*light, -h-s*.54), .87*s, .61*s,
              '#8f90929c' if curl > .64 else '#748b929b')
        if h > 8.:
            cap = QPainterPath()
            pad_y = -h - (.59*s if i == 2 else -.75*s)
            pad_h = -pad_y - (4 if i else 1)
            if pad_h > 4:
                cap.addRoundedRect(QRectF(-.69*s,pad_y,1.38*s,pad_h),s*.42,s*.42)
                _pad(p,cap,QPointF(.41*s*light,pad_y),QPointF(-.29*s*light,pad_y+pad_h))
        if i == 2:
            _stroke(p, '#9b07090d', .89, QPointF(-s*.85, -h-.29*s), QPointF(-s*.52, -h-s),
                    QPointF(s*.7, -h-s*.86), QPointF(s*.92, -h-.31*s))
        p.fillPath(path, _grain())
        p.restore()


def _palm(p, project, side):
    path = QPainterPath(project(-33, -17))
    for a, b, c in (
            ((-33, 8),(-51, 21),(-52, 54)), ((-51, 71),(-46, 84),(-44, 91)),
            ((-26, 99),(9, 99),(38, 90)), ((53, 87),(50, 63),(48, 48)),
            ((48, 24),(35, 9),(34, -17)), ((5, -21),(-15, -21),(-33, -17))):
        path.cubicTo(project(*a),project(*b),project(*c))
    base = QLinearGradient(project(-51*side, 45), project(51*side, 45))
    for pos, value in _GLOVE:
        base.setColorAt(pos, QColor(value))
    p.fillPath(path, base)
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    _glow(p, project(3, 56), 44, 39, '#ec050609')
    _glow(p, project(27, 47), 14, 36, '#52293340')
    _glow(p, project(0, 85), 41, 17, '#79363e49')
    patch = QPainterPath(project(-21,62))
    patch.cubicTo(project(-5,59),project(23,49),project(31,56))
    patch.cubicTo(project(30,35),project(18,21),project(15,18))
    patch.cubicTo(project(4,14),project(0,16),project(-5,17))
    patch.cubicTo(project(-5,38),project(-11,52),project(-21,62))
    _pad(p, patch, project(-6,62),project(11,16),stitched=True)
    guard = QPainterPath(project(35,59))
    guard.cubicTo(project(43,65),project(47,58),project(43,40))
    guard.cubicTo(project(38,27),project(32,19),project(23,18))
    guard.cubicTo(project(15,18),project(32,30),project(35,59))
    _pad(p,guard,project(31,56),project(42,26),stitched=True)
    for pts in (((-37, 69),(-8, 71),(-6, 25),(-14, 13)),
                ((-20, 62),(-5,58),(24,47),(34,62)),
                ((-27, 7),(-9, 9),(8, 6),(26, 10))):
        _seam(p, *(project(*q) for q in pts))
    for i in range(3):
        y = 31 + i*6
        _stroke(p, '#9b050609', 1., project(6,y),project(11,y-1),project(17,y+1),project(22,y+4))
        _stroke(p, '#62545c63', .69, project(6,y+1),project(11,y),project(17,y+2),project(22,y+5))
    _glow(p, project(0, -13), 43, 22, '#db040508')
    p.fillPath(path, _grain())
    p.restore()


def _hand(p, side, amount, count, t):
    """Positive local y points up, z points toward the lens."""
    yaw = .075 + .14*(1-amount) + .035*sin(t*.89)
    pitch = .035 + (1-amount)*.53 + .021*cos(t*1.14)
    cy, sy, cp, sp = cos(yaw), sin(yaw), cos(pitch), sin(pitch)

    def project(x,y,z=0.):
        depth = y*sp+z*cp
        scale = 760. / (760. - depth*cy + x*sy)
        return QPointF((x*cy+depth*sy)*scale, (z*sp-y*cp)*scale)

    openings = [_ease(count-i)*_ease((amount-.15-i*.035)/.71) for i in range(5)]
    rays = [_ray(i, openings[i], t) for i in range(4)]
    # The extended fingers recede behind the palmar pads. Folded fingers
    # occlude those pads, then the thumb crosses in front of the knuckles.
    for i,(joints,radius) in enumerate(rays):
        if openings[i] > .58:
            _digit(p, project, joints, radius, side, 1-openings[i])
    _palm(p, project, side)
    for i,(joints,radius) in enumerate(rays):
        if openings[i] > .58:
            x,y,z = joints[0]
            _glow(p, project(x,y,z), radius*1.14, 12, '#ee101317')
            pad = QPainterPath()
            centre = project(x,y-10,z)
            pad.addRoundedRect(QRectF(centre.x()-radius*.8,centre.y()-8,radius*1.6,16),6,6)
            _pad(p,pad,project(x,y-2,z),project(x,y-18,z))
            _stroke(p, '#ea020305', 1.2, project(x-radius*.72,y+1), project(x-3,y-1.2),
                    project(x+2,y-1), project(x+radius*.54,y+.6))
            _stroke(p, '#cd06080b', 1., project(x-radius*.82,y-3), project(x-6,y-15),
                    project(x+6,y-15), project(x+radius*.82,y-3))
    for i in (3,2,1,0):
        joints,radius = rays[i]
        if openings[i] <= .58:
            _glow(p, project(joints[1][0], 63), radius*1.6, 28, '#e8000103')
            _digit(p, project, joints, radius, side, 1-openings[i])
    # Saddle opposition rolls the thumb across the palm in a closed fist.
    spread = openings[4]
    bend = min(openings[:4])
    folded = [(-22,30,6),(-41,46,34),(-25,57,59),(-5+13*bend,65,65)]
    extended = [(-22,30,6),(-49,49,8),(-68,68,14),(-83,90,20)]
    thumb = [tuple(a+spread*(b-a) for a,b in zip(l,r)) for l,r in zip(folded,extended)]
    _digit(p, project, thumb, 14.3, side, 1-spread, True)
    _glow(p, project(-23,32), 17, 21, '#ee191b22')
    _glow(p, project(-29,37), 12, 19, '#8b4b525c')


@lru_cache(maxsize=2)
def _gauntlet(side):
    """Flared protective cuff with rolled piping, a buckle and a leather pull tab."""
    image = QImage(216, 150, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.scale(2,2)
    p.translate(54,18)
    body = QPainterPath(QPointF(-36,-7))
    body.cubicTo(-17,-13,15,-8,34,-10)
    body.cubicTo(43,-8,42,13,43,18)
    body.lineTo(48,43)
    body.cubicTo(43,54,-40,55,-46,45)
    body.lineTo(-41,12)
    body.quadTo(-46,-4,-36,-7)
    p.fillPath(body,_ramp(-46*side,0,46*side,0,_GLOVE))
    p.strokePath(body,QPen(QColor('#08090d'),2.3))
    p.save()
    p.setClipPath(body)
    for y in (-2,30,37,45):
        _seam(p,QPointF(-46,y-2),QPointF(-18,y+6),QPointF(21,y+6),QPointF(48,y-3))
    p.fillPath(body,_grain())
    p.restore()
    # The broad tension strap passes over the sleeve, held in a brushed metal loop.
    belt = QPainterPath(QPointF(-42,4))
    belt.cubicTo(-13,11,12,6,42,2)
    belt.lineTo(45,23)
    belt.cubicTo(23,27,-14,30,-43,24)
    belt.closeSubpath()
    p.strokePath(belt,QPen(QColor('#050607'),4))
    p.fillPath(belt,_ramp(-43*side,0,43*side,0,_GLOVE))
    p.fillPath(belt,_grain())
    _seam(p,QPointF(-41,22),QPointF(-19,26),QPointF(21,24),QPointF(43,20))
    p.rotate(-5)
    rim = _ramp(0,3,1,32,[(0,'#a6a3a0'),(.14,'#525256'),(.56,'#151821'),
                             (.87,'#87878d'),(1,'#29292c')])
    p.setBrush(rim)
    p.drawRoundedRect(QRectF(-29,2,14,27),3,3)
    p.setBrush(QColor('#060709'))
    p.drawRoundedRect(QRectF(-25,5,7,21),1.5,1.5)
    tab = QPainterPath()
    tab.addRoundedRect(QRectF(-21,7,50,18),4,4)
    _pad(p,tab,QPointF(-2,7),QPointF(-2,25),stitched=True)
    for x in (11,16,21):
        p.setBrush(QColor('#070709'))
        p.drawRoundedRect(QRectF(x,11,2.2,10),1.,1.)
    p.setBrush(rim)
    p.drawEllipse(QPointF(-10,16),4.,4.)
    p.setBrush(QColor('#14161c'))
    p.drawEllipse(QPointF(-10,16),2.5,2.5)
    p.end()
    return image


@lru_cache(maxsize=12)
def _held(side, count):
    """Reuse the final joint pose during a hold. Wrist and elbow still move."""
    image = QImage(384, 468, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.scale(2., 2.)
    p.translate(106, 210)
    _hand(p, side, 1., count, .75)
    p.end()
    return image


def paint_hands(painter, target: QRectF, *, left: float, right: float,
                left_count: int, right_count: int, seconds: float):
    """Draw raised arms in the actor's coordinates. Zero elevation leaves the frame untouched."""
    if target.isEmpty() or max(left, right) <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setClipRect(target, Qt.IntersectClip)
    painter.setPen(Qt.NoPen)
    painter.translate(target.center().x(), target.top())
    frame_scale = target.height()/540
    painter.scale(frame_scale, frame_scale)
    available = target.width()/(2*frame_scale)
    scale = min(1.08, available/262.)
    for side, level, count in ((1, left, left_count), (-1, right, right_count)):
        if level <= 0:
            continue
        amount = _unit(level)
        t = seconds + side*.64
        painter.save()
        painter.scale(side*scale, 1)
        painter.setOpacity(painter.opacity()*_ease(amount/.28))
        # Bend the elbow through the camera plane. The forearm becomes
        # foreshortened at mid-lift, then the hand settles beside the cheek.
        reach = min(233., available/scale-59.)
        shoulder = QPointF(142+6*amount, 357-14*amount)
        elbow = QPointF(181+28*amount+21*sin(amount*3.14), 555-37*amount+3*cos(t*.8))
        angle = .09+amount*2.84
        wrist = QPointF(elbow.x()+(reach-elbow.x())*amount+3*sin(t*.91),
                         elbow.y()+198*cos(angle)+3.6*sin(t*1.27))
        _sleeve(painter, shoulder, elbow, 45., 56., side)
        _sleeve(painter, wrist+QPointF(0,17), elbow, 33., 53., side, cuff=True)
        painter.translate(wrist)
        hand_scale = 1. + sin(angle)*.065
        painter.scale(hand_scale, hand_scale*scale)
        painter.rotate(-3.8 + 3*sin(t*.88) + 11*(1-amount))
        count = max(0., min(5., float(count)))
        if amount >= .999 and count.is_integer():
            painter.drawImage(QRectF(-106, -210, 192, 234), _held(side, int(count)))
        else:
            _hand(painter, side, amount, count, t*(1.-amount)+.75*amount)
        painter.drawImage(QRectF(-54,-18,108,75), _gauntlet(side))
        painter.restore()
    painter.restore()
