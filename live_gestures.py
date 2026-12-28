"""Interactive arm targets on the call clock. No clip queue or camera cut."""
from collections import deque
import ctypes
from functools import lru_cache
from math import cos, sin, pi
from pathlib import Path
import random
import re

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from hand_actions import spoken_direction
from live_portrait import _bits
from person_audio import signal_library


LABELS = {
    'wave':'Wave', 'wave_left':'Wave with your left hand', 'wave_both':'Wave with both hands',
    'thumbs':'Thumbs up', 'thumbs_left':'Left thumbs up', 'thumbs_both':'Two thumbs up',
    'point':'Point at me', 'point_left':'Point with your left hand', 'clap':'Clap',
    'shrug':'Shrug', 'explain':'Explain with your hands', 'nod':'Nod',
    'listen':'Tilt your head', 'think':'Thinking pose', 'bow':'Bow', 'dance':'Dance',
}
LOOKS = {
    'look_left':'Look to your left', 'look_right':'Look to your right',
    'look_up':'Look up', 'look_down':'Look down', 'look_camera':'Look at the camera',
}
# Actor coordinates: their right is the caller's left. No webcam input.
_SIGHT = {'look_left':(1,0), 'look_right':(-1,0), 'look_up':(0,-1),
          'look_down':(0,1), 'look_camera':(0,0)}
NUMBERS=('one','two','three','four','five')
DURATIONS={'wave':3.25,'thumbs':2.55,'point':2.27,'clap':2.97,'shrug':2.22,
           'explain':3.36,'nod':1.04,'listen':2.6,'think':3.3,'bow':2.15,
           'dance':4.54,'count':3.36,'expression':2.4,'look':2.54}
ALIASES={'hello':'wave','goodbye':'wave','thinking':'think','speaking':'explain','clarify':'listen'}
EXPRESSIONS=('happy','angry','sad','smile','smirk','mardy','curious','sympathetic')


def direction(text):
    """Complete requests only, including side-specific actions in a sequence."""
    if len(text)>216:
        return ()
    from person_video import local_performance
    extras={
        'point':r'point (?:at me|to me|at (?:the )?camera|at (?:the )?screen)(?: with (?:your )?right (?:hand|index finger))?',
        'explain':r'(?:explain|talk|gesture) with (?:both |your )?hands|open your palms',
        'listen':r'tilt your head|listening pose',
        'think':r'(?:show (?:me )?(?:your )?)?thinking pose|look thoughtful',
        'bow':r'bow(?: your head)?|take a bow',
        'thumbs':r'(?:(?:give|show)(?: me)? (?:a )?)?(?:right thumbs? up|thumbs? up with (?:your )?right hand)',
    }
    words=spoken_direction(text)
    parts=re.split(r',?\s+(?:and then|then|and)\s+|,\s*',words)
    if not 1<=len(parts)<=6:
        return ()
    keys=[]
    for part in parts:
        look=re.fullmatch(r'(?:look|turn your head)(?: (?:to|towards?) (?:your |the )?| )(left|right|up|down)',part)
        m=re.fullmatch(r'wave(?: (?:hi|hello|at me|goodbye))?(?: (?:with )?(?:your )?(left|right|both)(?: of your)? hands?)?(?: (?:at me|to me))?',part)
        extra=next((name for name,pattern in extras.items() if re.fullmatch(pattern,part)),None)
        if look:
            keys.append('look_'+look[1])
        elif re.fullmatch(r'(?:look (?:back )?at (?:me|(?:the )?camera)|look straight ahead|face the camera)',part):
            keys.append('look_camera')
        elif extra:
            keys.append(extra)
        elif m:
            keys.append({'both':'wave_both','left':'wave_left'}.get(m[1],'wave'))
        elif re.fullmatch(r'(?:(?:give|show)(?: me)? )?(?:two|both|double) thumbs[ -]up|thumbs up with both hands',part):
            keys.append('thumbs_both')
        elif re.fullmatch(r'(?:give me (?:a )?)?(?:left thumbs? up|thumbs? up with (?:your )?left hand)',part):
            keys.append('thumbs_left')
        elif re.fullmatch(r'point(?: at me)? with (?:your )?left (?:hand|index finger)',part):
            keys.append('point_left')
        elif re.fullmatch(r'clap(?: (?:your )?hands)?(?: for me)?|applaud',part):
            keys.append('clap')
        else:
            sub=local_performance(part)
            if not sub:
                return local_performance(text)
            keys.extend(sub)
    return tuple(keys)


def _unit(x):
    return max(0.,min(1.,x))


def _ease(x):
    t=_unit(x)
    return _unit(t*t*t*(10.+t*(6.*t-15.)))


def _blend(a,b,f):
    return tuple(x+(y-x)*f for x,y in zip(a,b))


def _clap(age):
    # The palm heels meet below the chin. Ease the compression at contact,
    # then let the next separation take a slightly different length of time.
    swing=abs(cos((age-.67)*pi*2.15+.13*sin(4.2*(age-.90))))
    # Keep contact for at least one sample even on the 15 fps camera.
    return _unit((swing-.25)/.75)**1.22


# One wrist target: lift, projected lateral and vertical positions, depth,
# radial deviation, flexion, pronation, fan, five extensions, thumb-up, point.
REST=(0.,.237,-.507,.38,.69,.47,-.69,.49,.64,.54,.43,.38,.51,0.,0.)
DOWN=REST+REST


def _arm(amount,now,side,count,kind,age,width,pace,beat,style):
    if amount<=0.:
        return REST
    phase=now+1.76*side+style
    drift=.0051*sin(phase*2.33)+.0029*sin(phase*5.21)
    x=min(.370,width*.5-.213)
    y=.35+.007*sin(phase*2.63)+.004*sin(phase*3.72)
    z=.475+.016*sin(phase*1.9)
    roll=-.051+drift*3
    pitch=.015+.043*sin(phase*2.83)
    turn=-.095+.063*cos(phase*2.11)
    fan=1.11
    digits=[_unit(count-i) for i in range(5)]
    up=point=0.
    if kind=='count':
        # Keep the palm to the side of the face. Small asynchronous wrist
        # corrections follow breathing without sweeping across the camera.
        drift=.0015*sin(phase*1.67)+.00055*sin(phase*3.38)
        x=min(.357,width*.5-.184)
        y=.314+.008*side+.0026*sin(phase*1.53)
        z=.406+.006*cos(phase*1.69)
        roll=-.073+.017*side+drift*2
        pitch=.035+.013*sin(phase*1.58)
        turn=-.16+.021*cos(phase*1.48)
        fan=1.09
    elif kind=='wave':
        # The wrist changes direction before the fingertips. Vary sweep
        # duration and handedness without accumulating integration drift.
        a=(age-.54)*pace*5.76+.10*sin(4.23*age)+side*.36
        power=_ease((age-.27)/.45)*_ease((2.98-age)/.62)
        amplitude=min(1.,max(.32,(width-.91)*2.56))
        x=min(x,width*.5-.207-.047*amplitude)
        wave=sin(a)*power
        x-=.032*sin(a+.75)*power*amplitude
        y+=.018+.013*cos(a-.27)*power
        z+=.022*wave
        roll+=.255*wave*amplitude+.031*style
        pitch+=.08*cos(a-.32)*power
        turn+=.19*sin(a+.31)*power
        fan=1.07+.062*wave
        digits=[.946+.042*sin(a-.21*i)-.008*i for i in range(4)]+[.91+.061*wave]
    elif kind=='thumbs':
        x-=.064
        y+=.003
        z+=.086
        roll=-1.11+drift*4
        turn=-.32
        pitch=.33
        digits=[.008,.015,.02,.024,1.]
        up=1.
    elif kind=='point':
        x-=.104
        y+=.006
        z+=.26+.036*sin(age*4.31)
        turn=-.16
        roll=.29+drift*4
        pitch=.91
        digits=[1.,0.,0.,0.,.03]
        point=1.
    elif kind=='clap':
        distance=_clap(age)
        drift*=distance
        x=.039+.195*distance
        y=.055+.012*side+.032*distance
        z=.505+.024*side+.036*distance
        roll=.049+.24*distance
        turn=-1.53+.62*distance
        pitch=.009+.085*distance
        fan=.29
        digits=[.993,.993,.989,.972,.64]
    elif kind in ('shrug','explain'):
        open_up=kind=='shrug'
        a=age*pace*4.15+side*1.84
        x-=.046 if open_up else .078+.031*cos(a)
        # Accent a spoken word with the leading palm. An unvoiced pose
        # stays below the lips and does not depend on microphone input.
        stress=0. if open_up else beat*(.5+.5*sin(a))
        y=(.234 if open_up else .107+.037*sin(a))+.044*stress
        z+=.079+.076*cos(a)+.049*stress
        roll=(-.72 if open_up else .29+.24*sin(a-.51))
        turn=-.42 if open_up else -.68+.35*cos(a)
        pitch=(-.92 if open_up else -.46+.19*sin(a))
        fan=.83
        digits=[.84+.064*sin(a-i*.42)-.022*i for i in range(4)]+[.85]
    elif kind=='think':
        # Rest the index beside the jaw. Keep the nose and lips in view.
        x=.145+drift
        y=.110+drift
        z=.351
        roll=.54
        turn=-1.91
        pitch=-.4
        digits=[.89,.15,.12,.08,.43]
    elif kind=='dance':
        a=age*5.89+side*pi/2
        x-=.12+.086*sin(a)
        y=.21+.111*cos(a)
        z=.46+.109*sin(a)
        turn=-.9+.54*cos(a)
        roll=.36+.23*sin(a)
        digits=[.08,.09,.13,.14,.32]
    # A curved path brings the forearm forward first. The fingers finish
    # opening just after the elbow reaches its target. No opacity trick.
    arched=sin(pi*amount)
    final=(1.,x+drift,y,z,roll,pitch,turn,fan,*digits,up,point)
    out=list(_blend(REST,final,amount))
    out[1]-=.053*arched
    out[2]+=.108*arched
    out[3]+=.144*arched
    out[4]+=.114*arched
    for i in range(8,13):
        out[i]=_unit(REST[i]+(final[i]-REST[i])*_ease((amount-.08-(i-8)*.044)/.73))
    return tuple(out)


class Gestures:
    """The same hand state survives a change of request, speech or camera size."""
    def __init__(self,seed=None):
        self.rng=random.Random(seed)
        self.reset()

    def reset(self):
        self.key=''
        self.start=0.
        self.queue=deque()
        self.last=DOWN
        self.transition=None
        self.release=None
        self.offset=(0.,)*14
        self.style=self.rng.uniform(-1,1)
        self.pace=1.

    @property
    def explicit(self):
        return bool(self.key)

    def interrupt(self,now):
        self.queue.clear()
        self.key=''
        if any(self.offset):
            self.release=(now,self.offset)
        if self.last!=DOWN:
            self.transition=(now,self.last)

    def _begin(self,now):
        self.key=self.queue.popleft() if self.queue else ''
        self.start=now
        self.pace=self.rng.uniform(.91,1.1)
        self.style=self.rng.uniform(-1.,1.)

    def play(self,keys,now):
        accepted=[k for k in keys if k in LABELS or k in LOOKS or k in NUMBERS or k in ALIASES or k in EXPRESSIONS][:6]
        if accepted:
            self.interrupt(now)
            self.queue.extend(ALIASES.get(k,k) for k in accepted)
            self._begin(now)
        return accepted

    def sample(self,now,width,pose,counts=None,phase='ready',level=0.,responsive=True):
        body=list(pose)
        kind=''
        age=0.
        lift=0.
        while self.key:
            age=max(0.,now-self.start)
            kind=('count' if self.key in NUMBERS else 'expression' if self.key in EXPRESSIONS
                  else self.key.split('_')[0])
            duration=DURATIONS[kind]
            if age<duration:
                lift=_ease(age/.69)*_ease((duration-age)/.64)
                break
            self._begin(self.start+duration)
            kind=''
        if counts is not None:
            kind='count'
        # Speech continues to drive the portrait. Never invent a hand
        # movement from microphone level or attach a wave to an answer.
        arm_time=now
        if kind=='count' and counts is not None and not self.transition:
            # Sample tiny stabilising movements at 12 Hz. Lift and finger
            # extensions below still use the exact animation clock.
            arm_time=int(now*12)/12
        arms=()
        for side,name in ((1,'right'),(-1,'left')):
            amount,count=0.,5.
            if counts is not None:
                amount=counts[name]
                count=counts[name+'_count']
            elif self.key in NUMBERS:
                amount=lift if side==1 else 0.
                count=NUMBERS.index(self.key)+1
            elif kind in ('shrug','clap','dance','explain') or self.key.endswith('_both'):
                amount=lift
            elif (kind in ('wave','thumbs','point','think') and
                  side==(-1 if self.key.endswith('_left') else 1)):
                amount=lift
            # When switching from a raised hand, aim directly at the new
            # pose. The crossfade below supplies the approach to that pose.
            if self.transition and amount>0 and (counts is not None or age<.69):
                start,old=self.transition
                if old[0 if side==1 else 15]>.55 and now-start<.69:
                    amount=1.
            emphasis = level if responsive and phase=='speaking' else 0.
            arms+=_arm(amount,arm_time,side,count,kind,age,width,self.pace,emphasis,self.style)
        if self.transition:
            start,old=self.transition
            f=_ease((now-start)/.53)
            if f<1:
                arms=_blend(old,arms,f)
            elif now-start>=.69:
                self.transition=None
        self.last=arms
        # Clavicle and neck counterbalance the raised limbs.
        total=arms[0]+arms[15]
        bias=arms[0]-arms[15]
        body[6]+=.008*bias
        body[8]-=.009*bias
        body[7]+=.003*total
        body[2]+=.023*bias
        base=tuple(body)
        if kind=='nod':
            body[1]-=.148*sin(pi*age/1.04)**2
        elif kind=='bow':
            body[1]-=.128*lift
            body[3]-=.064*lift
        elif kind=='listen':
            body[2]+=.106*lift
            body[0]-=.051*lift
        elif kind=='think':
            body[1]-=.062*lift
            body[2]-=.086*lift
            body[10]+=lift*3.3
            body[11]-=lift*2.1
        elif kind=='clap':
            close=1.-_clap(age)
            body[3]-=.032*lift*close
            body[7]+=.005*lift*close
            body[1]-=.022*lift*close
        elif kind=='shrug':
            body[7]+=.025*lift
            body[12]+=.51*lift
        elif kind=='dance':
            body[6]+=.04*sin(age*5.89)*lift
            body[2]+=.095*sin(age*5.89-.52)*lift
            body[7]+=.016*cos(age*11.78)*lift
        elif kind=='wave':
            body[13]+=.51*lift
            body[12]+=.32*lift
            body[5]-=.019*lift*bias
            body[2]+=.025*lift*bias

        if self.key in LOOKS:
            # Direct the eyes first, then neck, then upper back. Leave the
            # voice clock and any held finger target running independently.
            dx,dy=_SIGHT[self.key]
            eyes=_ease(age/.15)*_ease((duration-age)/.42)
            head=_ease((age-.085)/.43)*_ease((duration-age)/.55)
            body[10]+=(5.2*dx-body[10])*eyes
            body[11]+=(3.55*dy-body[11])*eyes
            body[0]+=(.174*dx-body[0])*head
            body[1]+=(-.12*dy-body[1])*head
            body[2]-=.024*dx*head
            body[4]+=.046*dx*lift
            body[3]-=.016*dy*lift
        elif kind in ('count','explain') and responsive:
            # A single glance follows the raised hand, then returns to
            # the caller even when a pose stays pinned for minutes.
            t=counts.get('seconds',0.) if counts is not None else age
            aim=_ease((t-.36)/.15)*_ease((1.27-t)/.32)
            turn=_ease((t-.43)/.31)*_ease((1.41-t)/.45)
            dx=(arms[15+1]*arms[15]-arms[1]*arms[0])*2.1
            body[10]+=dx*5.6*aim
            body[11]+=2.9*aim
            body[0]+=dx*.13*turn
            body[1]-=.061*turn
            body[4]+=dx*.028*turn
        if self.release:
            start,offset=self.release
            decay=1.-_ease((now-start)/.36)
            if not decay:
                self.release=None
            else:
                body=[value+decay*delta for value,delta in zip(body,offset)]
        self.offset=tuple(v-b for v,b in zip(body,base))
        for i in range(9):
            body[i]=max(-.28,min(.28,body[i]))
        for i in (10,11):
            body[i]=max(-7.5,min(7.5,body[i]))
        return tuple(body),arms


@lru_cache(maxsize=1)
def _renderer():
    try:
        draw=signal_library().zero_live_arms
    except AttributeError:
        return None
    draw.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_int,ctypes.c_int,
                   ctypes.c_void_p,ctypes.c_int,ctypes.c_int,
                   ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,
                   ctypes.POINTER(ctypes.c_float),ctypes.c_int]
    draw.restype=ctypes.c_int
    return draw


@lru_cache(maxsize=2)
def materials(name='hand'):
    art=Path(__file__).resolve().parent/'assets/zero-avatar'/(name+'-materials.png')
    return QImage(str(art)).convertToFormat(QImage.Format_RGB32)


class ArmSurface:
    def __init__(self):
        self.layer=QImage()
        self.depth=None
        self._drawn=None

    def matches(self,arms,hood):
        return self._drawn==(arms,hood) and not self.layer.isNull()

    def palms_visible(self,arms):
        # A native success code alone does not establish that the layer
        # contains a palm. Inspect the projected centre of each raised hand.
        if self.layer.isNull():
            return False
        h=self.layer.height()
        for base,side in ((0,-1),(15,1)):
            if arms[base]<.99:
                continue
            x=round(self.layer.width()*.5+side*arms[base+1]*h)
            y=round((1.-arms[base+2]-.093)*h)
            if not self.layer.valid(x,y) or self.layer.pixelColor(x,y).alpha()<128:
                return False
        return True

    def draw(self,arms,hood):
        self._drawn=None
        if not _renderer() or len(arms)!=30:
            return False
        if self.layer.isNull():
            self.layer=QImage(1088,800,QImage.Format_ARGB32_Premultiplied)
            self.depth=(ctypes.c_float*(1088*800))()
        tex=materials()
        coat=materials('sleeve')
        ok=bool(not tex.isNull() and not coat.isNull() and _renderer()(_bits(self.layer),ctypes.addressof(self.depth),
                    self.layer.width(),self.layer.height(),_bits(tex),tex.width(),tex.height(),
                    _bits(coat),coat.width(),coat.height(),hood,(ctypes.c_float*30)(*arms),len(arms)))
        if ok:
            self._drawn=(tuple(arms),hood)
        return ok

    def paint(self,p,bounds):
        if self.layer.isNull():
            return False
        h=bounds.height()
        p.save()
        p.setClipRect(bounds)
        p.drawImage(QRectF(bounds.center().x()-.68*h,bounds.top(),1.36*h,h),self.layer)
        p.restore()
        return True
