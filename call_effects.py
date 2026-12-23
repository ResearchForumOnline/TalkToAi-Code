"""Optional local lighting for the AI Person stage. No capture devices."""
from functools import lru_cache
import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient

from call_agents import AGENTS


@lru_cache(maxsize=1)
def _tracks():
    try:
        data=json.loads((Path(__file__).resolve().parent/'assets'/'zero-video'/'eye-cues.json').read_bytes())
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}


def eye_colour(agent):
    return {'angry':'#ff2318','insane':'#d243ff'}.get(agent)


def _tint(colour,alpha):
    value=QColor(colour)
    value.setAlpha(max(0,min(255,int(alpha))))
    return value


def _glow(p,center,radius,hue,alpha):
    glow=QRadialGradient(center,radius)
    for at,weight in ((0,1),(.31,.62),(.7,.10),(1,0)):
        glow.setColorAt(at,_tint(hue,alpha*weight))
    p.setBrush(glow)
    p.drawEllipse(center,radius,radius)


def light_eye(p,center,radius,opening,hue,strength=1.):
    p.save()
    p.setPen(Qt.NoPen)
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(p.opacity()*strength*min(1.,opening/radius*1.65))
    _glow(p,center,radius*3.0,hue,116)
    p.translate(center)
    p.scale(radius,opening)
    iris=QRadialGradient(QPointF(),1.06)
    for pos, colour in ((0,'#fffbeb'),(.17,'#ffd6be'),(.47,hue),(.79,hue),(1,_tint(hue,0))):
        iris.setColorAt(pos,QColor(colour))
    p.setBrush(iris)
    p.drawEllipse(QPointF(),1.06,1.06)
    p.restore()


@lru_cache(maxsize=1)
def _reaction_eyes():
    try:
        from person_video import REACTIONS
        rows=json.loads((REACTIONS/'eyes.json').read_bytes())
        return rows if isinstance(rows,dict) else {}
    except (OSError,ValueError):
        return {}


@lru_cache(maxsize=1)
def _take_eyes():
    try:
        from person_video import TAKES
        return json.loads((TAKES/'eyes.json').read_bytes())
    except (OSError, ValueError):
        return {}


def filmed_eyes(p,key,index,agent):
    hue=eye_colour(agent)
    if not hue:
        return
    rows=(_take_eyes().get(key.split('/',1)[1],()) if key.startswith('take/')
          else _reaction_eyes().get(key.split('/',1)[1],()) if key.startswith('reaction/')
          else _tracks().get(key,()))
    if not isinstance(index,int) or not 0<=index<len(rows) or not rows[index]:
        return
    # Fade into a blink. Missing positions never inherit the previous frame.
    fade=1.
    for d in (-2,-1,1,2):
        if 0<=index+d<len(rows) and not rows[index+d]:
            fade=min(fade,.35*abs(d))
    for x,y,r,opening in rows[index]:
        light_eye(p,QPointF(x,y),r,opening,hue,fade)


def scene_light(p,bounds,key,seconds,level):
    """Slow edge lighting. Voice amplitude controls its intensity, never a flash."""
    if key=='zero' or key not in AGENTS or bounds.isEmpty():
        return
    tint=AGENTS[key].tint
    p.save()
    p.setPen(Qt.NoPen)
    p.translate(bounds.topLeft())
    w,h=bounds.width(),bounds.height()
    gain=1+.07*math.sin(seconds*1.35)+min(.18,max(0.,level*.18))
    edges=QLinearGradient(0,0,w,0)
    for at,alpha in ((0,58),(.18,9),(.32,0),(.68,0),(.84,12),(1,74)):
        edges.setColorAt(at,_tint(tint,alpha*gain))
    p.fillRect(0,0,int(w),int(h),edges)
    flow=seconds*.38
    for side in (-1,1):
        x=w*(.5+side*.51)
        y=h*(.43+.27*math.sin(flow+side))
        _glow(p,QPointF(x,y),min(w*.42,h*.6),tint,74*gain)
    if key in ('angry','happy','insane','curious','sad'):
        for i in range(24):
            progress=(i*.61803+seconds*(.06+.012*(i%5)))%1
            edge=.018+(i*.413)% .17 + .012*math.sin(i+seconds*.85)
            x=w*(edge if i%2 else 1-edge)
            alpha=math.sin(progress*math.pi)*gain
            if key=='sad':
                y=h*progress
                p.setPen(QPen(_tint(tint,104*alpha),1.1))
                p.drawLine(QPointF(x,y),QPointF(x-2,y+h*.023))
            else:
                point=QPointF(x,h*(1-progress))
                r=(.8+.38*(i%5))*min(1.5,h/550.)
                _glow(p,point,4*r,tint,74*alpha)
                p.setBrush(_tint('#ffedd2' if key=='happy' else tint,207*alpha))
                p.drawEllipse(point,r,r)
    p.restore()
