"""Playback-timed coarticulation. No microphone, model loading or file IO."""
import math
from speech_shapes import MEASUREMENTS

# Same order as speech_shapes.MEASUREMENTS.
REST, PRESS, SOFT, MID, AH, OPEN, OH, OO, W, EH, EE, FV, TH, SS, UH, SH = range(16)
_WINDOWS = (REST, OPEN, AH, OH, EH, UH, EE, OO, OH, AH, OH, AH, SOFT,
            W, MID, SS, SH, TH, FV, MID, UH, PRESS)
_PHONES = {p:i for i,letters in (
    (PRESS,'pbm'),(EE,'ijɪy'),(EH,'eɛɜæ'),(OO,'uʊʉ'),(OH,'oɔɒø'),
    (W,'wɹr'),(AH,'aɑɐ'),(OPEN,'ʌ'),(MID,'əɚɝlnɫ'),(SOFT,'tdɾh'),
    (UH,'kgɡŋx'),(SS,'sz'),(SH,'ʃʒʤʧ'),(TH,'θð'),(FV,'fv')) for p in letters}
_LEGACY = {'rest':REST,'wide':EE,'round':OH,'teeth':SS,'open':OPEN}
_BASE = ('rest','rest','open','open','open','open','round','round','round',
         'wide','wide','teeth','teeth','teeth','open','round')


def cues(phones,duration,rate=0):
    """Validate the entire list. Never apply the beginning of a malformed track."""
    if not isinstance(phones,(list,tuple)) or not 0<len(phones)<=4096:
        return ()
    # Certain Windows desktop voices report AudioPosition in 16 kHz clock
    # ticks even for 22.05 kHz WAVs. Duration is already real time. Only
    # rescale when the final silence ends at the actual sample boundary.
    tail=phones[-1]
    scale=1.
    if (rate and rate!=16000 and isinstance(tail,(list,tuple)) and len(tail)==3
            and tail[0]=='#0' and all(type(v) is int and 0<=v<=3600000 for v in tail[1:])):
        _,start,end=tail
        if (abs(end-duration*1000)>40 and
                abs(start*16000/rate+end-start-duration*1000)<30):
            scale=16000/rate
    result=[]
    stress=None
    previous=-1
    for item in phones:
        if not isinstance(item,(list,tuple)) or len(item)!=3:
            return ()
        phone,start,end=item
        if (not isinstance(phone,str) or len(phone)>8 or type(start) is not int or
                type(end) is not int or not 0<=start<=end<=3600000 or start<previous):
            return ()
        previous=start
        if scale!=1.:
            if not phone.startswith('#'):
                return ()
            actual=round(start*scale)
            start,end=actual,actual+end-start
        if end>duration*1000+80:
            return ()
        if phone in ('ˈ','ˌ'):
            stress=start
            continue
        if phone in ('ː','ˑ') and result:
            idx,a,b=result[-1]
            result[-1]=(idx,a,max(b,end))
            continue
        if phone.startswith('#') and phone[1:].isascii() and phone[1:].isdigit():
            number=int(phone[1:])
            if number>=len(_WINDOWS):
                return ()
            shape=_WINDOWS[number]
        else:
            shape=_PHONES.get(phone)
        if shape is not None and end>start:
            result.append((shape,min(start,stress) if stress is not None else start,end))
        stress=None
    return tuple(result)


def _normalise(row):
    total=sum(row)
    if total<.0001:
        return (1.,)+(0.,)*15
    return tuple(w/total for w in row)


def _timed(track):
    # A bilabial seal takes priority over its neighbouring vowels. Round
    # vowels can begin shaping the lips during a preceding consonant.
    step=track.interval*1000
    rows=[[0.]*16 for _ in track.frames]
    seals=[0.]*len(rows)
    for idx,a,b in track.phones:
        # Align the middle of the seal within a single output frame of
        # the cue. A second full frame of anticipation clips short vowels.
        lead=42 if idx in (OO,OH,W,SH) else min(20,step/2) if idx==PRESS else 24
        start=a-lead
        stop=b-lead
        span=max(0,stop-start)
        centre=(start+stop)*.5
        radius=74 if idx in (OO,OH,W,EE,AH) else 58
        # The centre plateau follows vowels during length marks, but never
        # holds a trailing consonant over the silence at the end of a phrase.
        hold=max(0.,.5*span-22)
        if idx==PRESS:
            hold=max(hold,24.)
            radius=50
        strength=1.4 if idx in (FV,TH,SS,SH) else 1.
        lo=max(0,int((start-radius)/step)-1)
        hi=min(len(rows),int((stop+radius)/step)+2)
        for i in range(lo,hi):
            distance=max(0.,abs((i+.5)*step-centre)-hold)
            if distance>=radius:
                continue
            weight=(1.+math.cos(math.pi*distance/radius))*.5
            if idx==PRESS:
                seals[i]=max(seals[i],weight)
            else:
                rows[i][idx]+=weight*strength
    motion=[]
    for i,row in enumerate(rows):
        level=track.envelope[i] if track.envelope else track.frames[i][1]
        left=track.envelope[i-1] if track.envelope and i else 0.
        right=track.envelope[i+1] if track.envelope and i+1<len(rows) else 0.
        energy=min(1.,.58*level+.15*left+.27*right)
        s=sum(row)
        if s<.1:
            row[SOFT]+=max(.015,.1-s)*energy
        if energy<.04 and level==0:
            row=[0.]*16
            row[REST]=1.
        else:
            # Open vowels gain range with stress. Do not let a loud nasal
            # force an open jaw or make a quiet fricative disappear.
            for idx in (EE,EH,AH,OPEN,MID,OH,OO,UH):
                w=row[idx]
                if not w:
                    continue
                soft=.52*max(0.,1.-energy*1.35)
                row[idx]-=w*soft
                row[SOFT]+=w*soft
            row[REST]+=max(0.,.18-energy)*4
            if not level and not right:
                row[REST]+=.9
        a=_normalise(row)
        seal=seals[i]
        if seal>.94:
            seal=1.
        if seal:
            a=tuple(seal if j==PRESS else v*(1-seal) for j,v in enumerate(a))
        motion.append(a)
    # A stop must still seal for a full camera sample. On either side,
    # ease through the opening so that a wide vowel never pops in from rest.
    result=[]
    for i,current in enumerate(motion):
        if current[PRESS]==1. or current[REST]==1.:
            result.append(current)
            continue
        before=motion[max(0,i-1)]
        after=motion[min(len(motion)-1,i+1)]
        left=.16+.12*before[PRESS]
        right=.18+.11*after[PRESS]
        blend=[a*left+b*(1-left-right)+c*right for a,b,c in zip(before,current,after)]
        result.append(_normalise([v if v>.016 else 0. for v in blend]))
    return tuple(result)


def _energy(track):
    # Speech engines without duration output retain a continuous articulation
    # curve. Interpolate measured energy, never hard-switch between stills.
    curves=[]
    for i,(shape,level) in enumerate(track.frames):
        energy=track.envelope[i] if track.envelope else level
        row=[0.]*16
        idx=_LEGACY.get(shape,MID)
        if energy<.04:
            row[REST]=1.
        elif idx==REST and energy<.72:
            row[PRESS]=1.
        else:
            if idx==REST:
                idx=MID
            if idx==OPEN and energy>.7:
                idx=AH
            if idx==OH and energy<.5:
                idx=OO
            row[idx]=min(1.,energy**.75)
            row[SOFT]+=1.-row[idx]
        curves.append(row)
    return tuple(tuple(.2*left+.55*mid+.25*right for left,mid,right in
                 zip(curves[max(0,i-1)],current,curves[min(len(curves)-1,i+1)]))
                 for i,current in enumerate(curves))


_GAPS=tuple(measurement[-3] for measurement in MEASUREMENTS)


def _glide(rows,interval):
    """Limit opening speed on both sides of a closure, keeping its exact time.

    Interpolate registered facial poses before drawing. A causal low-pass
    filter would open a sealed mouth on M and move the cue behind playback.
    """
    result=list(rows)
    gaps=[sum(a*b for a,b in zip(row,_GAPS)) for row in rows]
    # Measured in head coordinates at the rig's 160-pixel eye span.
    travel=155.*interval
    for direction in (1,-1):
        order=range(1,len(rows)) if direction==1 else range(len(rows)-2,-1,-1)
        for i in order:
            near=i-direction
            change=gaps[i]-gaps[near]
            if change<=travel:
                continue
            amount=travel/change
            result[i]=tuple(a+amount*(b-a) for a,b in zip(result[near],result[i]))
            gaps[i]=gaps[near]+travel
    return tuple(result)


def movement(track):
    if not track or not track.frames:
        return ()
    return _glide(_timed(track) if track.phones else _energy(track),track.interval)


def simple_shapes(frames,envelope,curves):
    """Use the same audio timing on the other avatar styles."""
    result=[]
    for frame,energy,curve in zip(frames,envelope,curves):
        idx=max(range(len(curve)),key=curve.__getitem__)
        name=_BASE[idx]
        result.append((name,0. if name=='rest' else energy))
    return tuple(result)
