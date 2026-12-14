"""A small 3D speech rig registered to Zero's original photographic performance."""
from array import array
import ctypes
from functools import lru_cache
import json
import math
import sys

from PySide6.QtGui import QImage

# The 16 textures come from the same filmed performer. Each measurement is in
# the head's own coordinates. Frame, centre X, half width, commissures Y,
# vermilion border and aperture, then target width, gap, protrusion and jaw.
# Geometry is interpolated BEFORE shading, so edges travel instead of dissolving.
_MEASUREMENTS = (
    (9,    0,46,41, 30,40,40.4,61, 45,  .1, 0, 0),  # relaxed
    (76,  -2,47,48, 36,46,46.3,54, 46,  .1, 1, 1),  # pressed M B P
    (99,  -1,44,44, 33,43,46,62,   44, 2.8, 0, 3),  # parting
    (70,  -1,47,43, 28,41,50,66,   46, 8.0, 0, 7),  # neutral
    (80,  -5,50,42, 30,42,61,79,   50,  23, 0,19),  # A
    (58,   0,47,46, 31,43,57,75,   43,  17, 1,15),  # open
    (122, -2,43,46, 32,41,53,71,   39,  14, 4,12),  # O
    (6,    1,40,45, 34,44,50,72,   34, 8.5, 6, 6),  # U
    (93,  -2,39,43, 29,42,46,67,   35, 3.8, 7, 3),  # W
    (52,  -1,48,43, 27,40,53,72,   48,10.5, 0, 8),  # front vowel
    (212, -1,48,43, 29,41,56,75,   51,11.5, 0, 9),  # spread EE
    (235, -1,47,44, 31,42,55,72,   46, 7.0, 0, 4),  # lower lip against teeth
    (191,  0,44,49, 33,45,59,77,   45,10.0, 0, 8),  # tongue
    (20,   0,46,42, 26,38,47,65,   47, 6.5, 0, 5),  # S
    (126, -2,43,45, 31,42,53,74,   43,11.5, 2,10),  # back vowel
    (45,  -1,44,39, 25,36,38,58,   39, 2.8, 5, 3),  # SH
)
_U = (-1.8,-1.48,-1.2,-1.,-.8,-.6,-.4,-.2,0.,.2,.4,.6,.8,1.,1.2,1.48,1.8)
_COUNT = len(_MEASUREMENTS)
_SIZE = 224


def jaw_path(motion):
    # The heavier jaw lags the much quicker lip seal. A speaker can press
    # the lips together without snapping the chin all the way up in 40 ms.
    travel=[sum(w*row[-1] for w,row in zip(curve,_MEASUREMENTS)) for curve in motion]
    padded=[0.,0.,*travel,0.,0.]
    return tuple(.08*a+.24*b+.42*c+.21*d+.05*e
                 for a,b,c,d,e in zip(padded,padded[1:],padded[2:],padded[3:],padded[4:]))


def _depth(x,y):
    return 3.+.010*x*x+.13*(y-45.)


def _grid(x0,width,corner,top,high,low,bottom):
    """Nine registered cross sections with an explicit inner and outer contour."""
    for u in _U:
        f=min(1.,abs(u))
        x=x0+width*u if f<1 else (x0+math.copysign(width+(abs(u)-1)*(82-width)/.8,u))
        c=f**2.1
        a=high+(corner-high)*c
        b=low+(corner-low)*c
        crest=top+(corner-top)*c-1.5*math.exp(-((f-.24)/.18)**2)
        rim=bottom+(corner-bottom)*c
        # Gradually fan out towards the cheek beyond the two mouth corners.
        fan=max(0.,abs(u)-1)
        crest=min(crest,a-2)-fan*16
        rim=max(rim,b+2)+fan*18
        for y in (5.,(5.+crest)*.5,crest,a-fan*5,max(a+.2,b)+fan*5,rim,(rim+97.)/2,92.,101.):
            yield x,y


def _project(cam,x,y,z):
    a,b,c,d,e,f,g,h,_=cam
    return a+c*x+d*y+e*z, b+f*x+g*y+h*z


def _geometry(row,cam,left,top):
    idx,cx,span,corner,upper,a,b,lower,width,gap,push,jaw=row
    src=_grid(cx,span,corner,upper,a,b,lower)
    high=41.5+(.45*(a-41.5)) + (.7 if push else 0)
    if idx==76:
        high=44.
    low=high+gap
    crest=high-max(7.,min(12.,a-upper))
    rim=low+max(11.,min(19.,lower-b))
    if idx==235:
        rim=low+12
    dst=_grid(0.,width,44.+(corner-44.)*.56,crest,high,low,rim)
    yield jaw
    for (sx,sy),(x,y) in zip(src,dst):
        u,v=_project(cam,sx,sy,_depth(sx,sy))
        focus=max(0.,1.-(x/63.)**2)*max(0.,1.-((y-46.)/44.)**2)
        yield from (x,y,_depth(x,y)-push*focus,u-left,v-top)


def _float_buffer(values):
    values=array('f',values)
    return (ctypes.c_float*len(values)).from_buffer(values)


@lru_cache(maxsize=1)
def _renderer():
    from person_audio import signal_library
    if sys.byteorder!='little':
        return None
    try:
        render=signal_library().zero_face_surface
    except AttributeError:
        return None
    render.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_int,ctypes.c_int,
                     ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_float),
                     ctypes.c_size_t,ctypes.POINTER(ctypes.c_float),ctypes.POINTER(ctypes.c_float),
                     ctypes.c_float]
    render.restype=ctypes.c_int
    return render


class SpeechSurface:
    def __init__(self,folder,source,offsets):
        self.render=_renderer()
        if not self.render:
            raise ValueError('Native facial animation unavailable')
        raw=(folder/'speech-camera.json').read_bytes()
        rows=json.loads(raw)
        if (len(rows)!=len(offsets)-1 or len(rows)!=250 or any(
            len(row)!=9 or not all(math.isfinite(v) and abs(v)<1200 for v in row)
            or not 400<row[0]<660 or not 250<row[1]<410
            or not all(abs(v)<1.25 for v in row[2:8]) or not 0<=row[-1]<=25 for row in rows)):
            raise ValueError('Invalid facial animation data')
        self.cameras=[_float_buffer(row) for row in rows]
        self.source=source
        self.offsets=offsets
        self.textures=None
        self.geometry=None
        self.rows=rows

    def prepare(self):
        if self.textures is not None:
            return
        patches=[]
        vertices=[]
        for row in _MEASUREMENTS:
            i=row[0]
            a,b=self.offsets[i:i+2]
            im=QImage.fromData(self.source[a:b],'JPEG')
            if (im.width(),im.height())!=(1056,792):
                raise ValueError('Missing facial texture')
            camera=self.rows[i]
            x,y=_project(camera,0.,49.,4.)
            left,top=round(x)-_SIZE//2,round(y)-_SIZE//2
            tile=im.copy(left,top,_SIZE,_SIZE).convertToFormat(QImage.Format_RGB32)
            patches.append(bytes(tile.constBits()))
            vertices.extend(_geometry(row,camera,left,top))
        self.geometry=_float_buffer(vertices)
        self.textures=b''.join(patches)

    def draw(self,image,frame,weights,jaw=-1.):
        if len(weights)!=_COUNT or not 0<=frame<len(self.cameras):
            return None
        self.prepare()
        # Keep both storage owners alive until the native rasterisation ends.
        src=image.convertToFormat(QImage.Format_RGB32)
        dst=src.copy()
        p=ctypes.addressof(ctypes.c_ubyte.from_buffer(dst.bits()))
        q=ctypes.addressof(ctypes.c_ubyte.from_buffer(src.bits()))
        if self.render(p,q,src.width(),src.height(),self.textures,len(self.textures),
                       self.geometry,len(self.geometry),self.cameras[frame],_float_buffer(weights),jaw):
            return dst
        return None
