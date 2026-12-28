"""Conversation-driven neck, spine, gaze and breathing on the playback clock.

Only a scalar level and timestamps enter the listener. A turn updates goals
without rewinding the body, eyes, breath or eyelid state.
"""
import ctypes
from functools import lru_cache
import math
import random
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from person_audio import signal_library
from speech_surface import SpeechSurface,jaw_path
from speech_motion import movement


REST = (1.,) + (0.,)*15


class LiveSpeech:
    """Only material references and the current utterance's articulation."""
    def __init__(self):
        self.art=Path(__file__).resolve().parent/'assets/zero-avatar'
        self.camera=self
        self.motion=self.jaw=()
        self.offset_ms=0
        self.started=0.
        self.interval=.04
        try:
            self.surface=SpeechSurface(self.art)
        except (OSError, ValueError, TypeError, KeyError):
            self.surface=None

    def read(self,index,unused=None):
        if index not in (1,3):
            raise ValueError('Expected neutral or closed eyelid material')
        return QImage(str(self.art/'facial-materials'/f'{index}.jpg'))

    def playback(self,track,now):
        self.started=now
        self.interval=track.interval if track else .04
        self.motion=(track.motion or movement(track)) if track else ()
        if self.motion:
            tail=self.motion[-1]
            steps=max(2,math.ceil(.16/self.interval))
            self.motion+=tuple(tuple(a+(b-a)*i/steps for a,b in zip(tail,REST))
                               for i in range(1,steps))+(REST,)
        self.jaw=jaw_path(self.motion)


def _ease(x):
    x = min(1., max(0., x))
    return x*x*(3.-2.*x)


class Motion:
    def __init__(self, hood=False, seed=None):
        self.rng = random.Random(seed)
        self.hood = hood
        self.clock = None
        self.phase = ''
        self.pos = [0.]*14
        self.velocity = [0.]*14
        self.focus = (0., 0.)
        self.neck = self.posture = (0.,)*3
        self.breath = self.rng.random()
        self.period = self.rng.uniform(3.3, 5.1)
        self.gaze_at = self.posture_at = self.blink_at = None
        self.look_at = self.beat_at = self.blink = -math.inf
        self.ack_at = self.voice_at = self.onset = -math.inf
        self.energy = self.baseline = self.beat = self.stress = 0.
        self.voiced = 0.
        self.last_voiced = self.settle_at = -math.inf
        self.tone = ''
        self.tone_until = -math.inf
        self.active = False

    def cue(self, now):
        if not self.active:
            self.active = True
            self.onset = now
            self.gaze_at = now
        self.voice_at = now

    def expression(self, name, now):
        self.tone = name
        self.tone_until = now + self.rng.uniform(1.6, 3.1)

    def _accent(self, now, height):
        self.beat_at = now
        self.beat = height*self.rng.uniform(.72, 1.18)
        self.stress = self.rng.uniform(-.026, .026)
        self.ack_at = now + self.rng.uniform(.88, 1.9)

    def sample(self, now, phase, level=0., responsive=True):
        rand = self.rng.uniform
        if self.clock is None:
            self.gaze_at = self.posture_at = now
            self.blink_at = now + rand(.85, 3.4)
            self.clock = now
        dt = max(0., min(.09, now-self.clock))
        self.clock = now
        talking = phase == 'speaking'
        listening = phase == 'listening' and responsive
        reflecting = phase in ('thinking', 'transcribing', 'waiting_audio')
        if phase != self.phase:
            # Let the chin and shoulders settle once at handoff. Waiting for
            # the next synthesized chunk is still part of the same turn.
            if phase in ('ready', 'listening', 'muted', 'typed'):
                if self.voiced >= .32 and now-self.last_voiced < 1.:
                    self.settle_at = now
                self.voiced = 0.
            elif phase != 'waiting_audio':
                self.settle_at = -math.inf
                if not talking or now-self.last_voiced >= 1.:
                    self.voiced = 0.
            self.phase = phase
            self.gaze_at = now + rand(.04, .18)
            self.posture_at = now + rand(.28, .63)
            if reflecting and self.active and now-self.onset > .5 and now > self.ack_at:
                self._accent(now, .064)
            if not listening:
                self.active = False

        # Fast and slow envelopes distinguish stresses from a sustained vowel.
        value = min(1., max(0., level)) if talking or listening else 0.
        if talking and value > .12:
            self.voiced = min(1., self.voiced+dt)
            self.last_voiced = now
        self.energy += (value-self.energy)*(1.-math.exp(-dt*(23 if value>self.energy else 9)))
        self.baseline += (self.energy-self.baseline)*(1.-math.exp(-dt*2.8))
        if listening:
            if value > .21:
                self.cue(now)
            if self.active and now-self.voice_at > .26:
                self.active = False
                if now > self.ack_at and now-self.onset > .72:
                    self._accent(now, .086)
            elif self.active and now > self.ack_at and now-self.onset > 1.55:
                if self.energy-self.baseline > .105:
                    self._accent(now, .049)
        elif talking and now > self.ack_at and self.energy-self.baseline > .115:
            self._accent(now, .038+.047*self.energy)

        if now >= self.gaze_at:
            # Look to a point first, then bring the head around. While
            # thinking the sight line occasionally leaves the camera.
            aside = reflecting or self.rng.random() < (.13 if self.active else .31)
            dx = rand(-1., 1.) if aside else rand(-.26, .26)
            dy = rand(.2, .9) if reflecting else rand(-.4, .35)
            self.focus = (dx, dy)
            self.gaze_at = now + (rand(.48, 1.45) if aside else rand(1.1, 3.4))
            self.look_at = now + rand(.074, .18)
            if aside and abs(dx) > .74 and now-self.blink > 1.5:
                self.blink_at = min(self.blink_at, now+.057)
        if now >= self.look_at and self.look_at >= 0:
            dx, dy = self.focus
            self.neck = (.093*dx+rand(-.023, .023), -.052*dy+rand(-.021, .021),
                         rand(-.045, .045) if self.active or reflecting else rand(-.027, .027))
            self.look_at = -math.inf
        if now >= self.posture_at:
            self.posture = (rand(-.036, .036), rand(-.016, .016), rand(-.012, .012))
            self.posture_at = now + rand(2., 5.7)
        if now >= self.blink_at:
            self.blink = now
            self.blink_at = now + (rand(.28, .4) if self.rng.random() < .065 else rand(2.1, 6.2))
        t = now-self.blink
        lid = _ease(t/.069)*_ease((.198-t)/.108)

        self.breath += dt*(1.12 if talking else 1.)/self.period
        if self.breath >= 1:
            self.breath -= 1.
            self.period = rand(3.2, 5.3)
        chest = _ease(self.breath/.39)*_ease((1.-self.breath)/.61)-.46
        release = now-self.settle_at
        settle = _ease(release/.18)*_ease((.82-release)/.58)
        elapsed = now-self.beat_at
        nod = _ease(elapsed/.16)*_ease((.53-elapsed)/.36)
        recoil = _ease((elapsed-.33)/.22)*_ease((.82-elapsed)/.27)
        accent = self.beat*(nod-.2*recoil)
        attend = float(self.active and listening)
        voice = self.energy if talking else 0.
        tilt, lean, sway = self.posture
        yaw, pitch, roll = self.neck
        mood = self.tone if now < self.tone_until else ''
        smile = .79 if mood in ('smile','happy','smirk') else .12+.15*attend
        brow = (.65 if mood in ('curious','sympathetic') else
                -.6 if mood in ('angry','sad','mardy') else .21*attend)
        emphasis = 1.24 if self.hood else 1.
        target = (
            yaw*emphasis + self.stress*nod,
            pitch - emphasis*(accent + .025*voice + .018*settle) + .009*chest - .018*attend,
            roll + self.stress*nod*.56,
            -.017*attend-.009*voice + .008*chest,
            tilt, lean, sway, .007*chest+.003*voice-.003*settle, lean*.23,
            lid, self.focus[0]*3.7, self.focus[1]*2.25,
            brow + .33*voice+.28*nod, smile,
        )
        # Exact critically damped spring per joint. Frame drops and low-power
        # mode change sampling frequency without changing the biomechanics.
        for i, speed in enumerate((9, 22, 9, 5, 4, 4, 4, 9, 5, 0, 54, 54, 13, 8)):
            if not speed:
                self.pos[i] = target[i]
                continue
            delta = self.pos[i]-target[i]
            impulse = (self.velocity[i]+speed*delta)*dt
            decay = math.exp(-speed*dt)
            self.pos[i] = target[i]+(delta+impulse)*decay
            self.velocity[i] = (self.velocity[i]-speed*impulse)*decay
        return tuple(self.pos)


@lru_cache(maxsize=1)
def _renderer():
    try:
        draw = signal_library().zero_live_bust
    except AttributeError:
        return None
    draw.argtypes = [ctypes.c_void_p]*3+[ctypes.c_int]*3+[
        ctypes.POINTER(ctypes.c_float), ctypes.c_int]
    draw.restype = ctypes.c_int
    return draw


def _bits(image):
    return ctypes.addressof(ctypes.c_ubyte.from_buffer(image.bits()))


def _lips(film, now):
    t = (now-film.started+.001*film.offset_ms)/film.interval
    i = math.floor(t)
    if i < 0 or i >= len(film.motion):
        return REST, 0.
    j, f = min(i+1, len(film.motion)-1), t-i
    return (tuple(a+(b-a)*f for a,b in zip(film.motion[i], film.motion[j])),
            film.jaw[i]+(film.jaw[j]-film.jaw[i])*f)


class Portrait:
    def __init__(self, film, hood=False):
        self.film = film
        self.motion = Motion(hood)
        self.hood = hood
        self.draw = _renderer()
        self.available = bool(self.draw and (hood or (film.camera and film.camera.surface)))
        self.base = self.rest = self.shut = None

    def _load(self):
        if self.hood:
            from faceless_portrait import artwork
            self.base = artwork().scaled(1152, 648, Qt.IgnoreAspectRatio,
                                         Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
            return not self.base.isNull()
        camera = self.film.camera
        self.base = camera.read(1, None).convertToFormat(QImage.Format_RGB32)
        self.shut = camera.read(3, None).convertToFormat(QImage.Format_RGB32)
        if (self.base.width(), self.base.height()) != (1056, 792) or self.base.size()!=self.shut.size():
            return False
        self.rest = camera.surface.draw(self.base, 1, REST, 0.)
        return self.rest is not None

    def render(self, pose, now, speaking=False, tint=None):
        if not self.available or (self.base is None and not self._load()):
            self.available = False
            return QImage()
        src = self.base
        if not self.hood:
            src = self.rest
            if speaking and self.film.motion:
                weights, jaw = _lips(self.film, now)
                src = self.film.camera.surface.draw(self.base, 1, weights, jaw) or self.rest
            if tint and pose[9] < .9:
                from call_effects import filmed_eyes
                src = src.copy()
                painter = QPainter(src)
                painter.setOpacity(1.-pose[9])
                filmed_eyes(painter, 'portrait/speaking', 1, tint)
                painter.end()
        dst = QImage(src.size(), QImage.Format_RGB32)
        if self.draw(_bits(dst), _bits(src), None if self.hood else _bits(self.shut),
                     src.width(), src.height(), int(self.hood),
                     (ctypes.c_float*14)(*pose), len(pose)):
            return dst
        self.available = False
        return QImage()
