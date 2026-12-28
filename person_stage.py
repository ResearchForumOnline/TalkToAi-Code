"""Continuous call camera. Speech and arm targets share a monotonic clock."""
from concurrent.futures import ThreadPoolExecutor
from math import exp, sqrt, inf
import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from call_agents import AGENTS
from call_effects import eye_colour, scene_light
from call_speech import zmath_call as speech_rule
from hand_actions import hand_pose, BEAT, HOLD, LIFT, Hands
from live_gestures import ArmSurface, Gestures, LABELS, DOWN, EXPRESSIONS, LOOKS
from live_portrait import Portrait, LiveSpeech
from person_audio import WordClock
from procedural_person import PortraitMotion, lip_pose, paint_portrait
from zchip_math import VoiceEnvelope
import faceless_portrait


MOODS=('neutral',)+EXPRESSIONS
_NS = 10**9
_LIFT_NS = round(LIFT * _NS)
_BEAT_NS = round(BEAT * _NS)
_HOLD_NS = round(HOLD * _NS)
# The two native rasterizers write to independent buffers and release the
# GIL. Wait for the matching pair on each paint. Never queue stale frames.
_ARM_WORKER=ThreadPoolExecutor(max_workers=1,thread_name_prefix='live-hand')


class PersonStage(QWidget):
    frameDrawn=Signal(float)
    handPresented=Signal(int,object)
    warning=Signal(str)

    def __init__(self,state,parent=None,*,motion=True):
        super().__init__(parent)
        self.setAccessibleName('AI Person · live call')
        self.setMinimumSize(270,250)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.low_power=False
        self.motion=motion
        self.call_agent='zero'
        self.responsive=True
        self.effects=True
        self.hand_steps=()
        self.hand_serial=0
        self.hand_next=0
        self.presented_hand=None
        self.keep_pose=False
        self.gestures=ArmSurface()
        self.performance=Gestures()
        self.arms=DOWN
        self.input_levels=[0.]*12
        self.input_at=-inf
        self.hand_started=0.
        self.procedural=False
        self.faceless=False
        self.voice_light=0.
        self.animation_start=time.monotonic()
        self.portrait_motion=PortraitMotion()
        self.film=LiveSpeech()
        self.rigs={hood:Portrait(self.film,hood) for hood in (False,True)}
        self.pose=(0.,)*14
        self.mood,self.phase,self.label='neutral','ready','Ready to call'
        self.track=None
        self.envelope=None
        self.word_clock=None
        self.track_start=self.last=time.monotonic()
        self.timer=QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.update)
        self.reaction=QTimer(self)
        self.reaction.setSingleShot(True)
        self.reaction.timeout.connect(self._finish_reaction)

    @property
    def priority(self):
        return self.performance.explicit

    @property
    def waving(self):
        return self.performance.key.startswith('wave')

    @property
    def live_mode(self):
        return self.motion and self.rigs[self.faceless].available

    def listen_cue(self):
        if self.motion and self.phase=='listening' and self.responsive:
            self.rigs[self.faceless].motion.cue(time.monotonic())

    def set_responsive(self,enabled):
        self.responsive=bool(enabled)
        if not self.responsive:
            self.rigs[self.faceless].motion.active=False
        self.update()

    def input_level(self,rms):
        if self.phase=='listening' and self.motion and self.isVisible():
            self.input_at=time.monotonic()
            self.input_levels.pop(0)
            self.input_levels.append(min(1.,sqrt(max(0.,float(rms)-.002)*11)))

    def set_effects(self,enabled):
        self.effects=bool(enabled)
        self.update()

    def effect_agent(self):
        if not self.effects or self.faceless:
            return 'zero'
        if self.call_agent=='zero' and self.mood in AGENTS and self.mood!='neutral':
            return self.mood
        return self.call_agent

    def set_lip_offset(self,ms):
        self.film.offset_ms=ms if type(ms) is int and ms in range(-120,121,40) else 0
        self.update()

    def set_low_power(self,enabled):
        self.low_power=bool(enabled)
        self.timer.setInterval(67 if enabled else 33)
        self.update()

    def _clock(self):
        if self.isVisible() and self.motion:
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def showEvent(self,event):
        super().showEvent(event)
        self._clock()

    def _clear_arms(self):
        self.performance.reset()
        self.arms=DOWN
        self.hand_steps=()
        self.presented_hand=None
        self.keep_pose=False
        self.reaction.stop()

    def hideEvent(self,event):
        self._clear_arms()
        self.timer.stop()
        super().hideEvent(event)

    def set_motion(self,enabled):
        self.motion=bool(enabled)
        if not self.motion:
            self._clear_arms()
            self.pose=(0.,)*14
            self.input_levels=[0.]*12
            self.voice_light=0.
        self._clock()

    def set_faceless(self,enabled):
        if self.faceless==bool(enabled):
            return
        self._clear_arms()
        self.playback(None)
        self.faceless=bool(enabled)
        self.mood='neutral'
        self.voice_light=0.
        self.pose=(0.,)*14
        self.animation_start=time.monotonic()
        self.setAccessibleName(('Agent Zero' if enabled else 'AI Person')+' · live call')
        self.update()

    def set_procedural(self,enabled):
        self.procedural=bool(enabled)
        self.portrait_motion=PortraitMotion()
        self.update()

    def perform(self,keys,*,brief=False):
        if not self.motion:
            return []
        accepted=self.performance.play(keys,time.monotonic())
        if accepted:
            if not all(k in LOOKS for k in accepted):
                self.hand_steps=()
                self.keep_pose=False
                self.presented_hand=None
            self.update()
        return accepted

    def _finish_reaction(self):
        self.mood='neutral'
        self.update()

    def show_hands(self,steps,*,keep=False):
        now=time.monotonic()
        self.performance.interrupt(now)
        self.hand_serial+=1
        self.hand_next=0
        self.presented_hand=None
        self.hand_steps=tuple(steps) if self.motion else ()
        self.keep_pose=bool(keep and len(self.hand_steps)==1)
        self.hand_started=now
        self.update()
        return self.hand_serial

    def hand_time(self,now):
        count=len(self.hand_steps)
        beat=_HOLD_NS if count==1 else _BEAT_NS
        while self.hand_next<count and self.hand_steps[self.hand_next]==Hands():
            self.hand_next+=1
        elapsed=round(max(0.,now-self.hand_started)*_NS)
        target=speech_rule('hand_clock',elapsed,beat,_LIFT_NS,count,self.hand_next,int(self.keep_pose))
        if target<0:
            return elapsed/_NS
        if not self.keep_pose and target<elapsed:
            # Rebase only when recovering an unseen pose after a late paint.
            self.hand_started=now-target/_NS
        return target/_NS

    def lower_hands(self):
        self.performance.interrupt(time.monotonic())
        self.hand_steps=()
        self.presented_hand=None
        self.keep_pose=False
        self.update()

    def interrupt(self):
        self.lower_hands()
        self.reaction.stop()
        self.playback(None)

    def expression(self,name,*,brief=False):
        if name not in MOODS or self.faceless:
            return
        self.mood=name
        self.reaction.stop()
        if brief and self.motion:
            self.reaction.start(2400)
        self.rigs[False].motion.expression(name,time.monotonic())
        self.update()

    def status(self,phase,label):
        if self.phase!=phase:
            self.input_levels=[0.]*12
            self.input_at=-inf
        self.phase,self.label=phase,label
        self.update()

    def playback(self,track):
        self.track,self.track_start=track,time.monotonic()
        self.envelope=None
        self.word_clock=WordClock(track.word_marks) if getattr(track,'word_marks',()) else None
        if track and getattr(track,'frames',None):
            # Loud closed consonants drive cloth and emphasis without
            # forcing the lips apart. Shape and energy have separate clocks.
            levels=getattr(track,'envelope',()) or (level for _,level in track.frames)
            self.envelope=VoiceEnvelope(levels,track.interval)
        self.film.playback(None if self.faceless else track,self.track_start)
        self.update()

    def speech_word(self,word):
        if self.word_clock and self.phase=='speaking':
            self.word_clock.hear(word,time.monotonic()-self.track_start)

    def finish_system_speech(self):
        # A quiet event can precede the UI's end-of-phrase timer. An
        # estimate must not animate through that silence, or past Stop.
        if self.word_clock:
            self.playback(None)

    def _speech_time(self,now):
        elapsed=now-self.track_start
        return self.word_clock.at(elapsed) if self.word_clock else elapsed

    def _portrait(self,p,bounds,now,level):
        rig=self.rigs[self.faceless]
        seconds=now-self.animation_start if self.motion else 0.
        speaking=self.phase=='speaking' and self.motion and self.track is not None
        if self.faceless:
            energy=level if self.motion else 0.
            speed=19 if energy>self.voice_light else 7
            self.voice_light+=(energy-self.voice_light)*(1-exp(-speed*max(0.,now-self.last)))
            image=rig.render(self.pose,now,effort=self.voice_light if speaking and self.responsive else 0.,
                             light=self.voice_light if self.effects and not self.low_power else 0.,
                             arms=self.arms
                             ) if self.motion else faceless_portrait.artwork()
            faceless_portrait.camera(p,bounds,image,seconds,self.voice_light,self.motion,self.effects)
            return
        picture = None
        if not self.procedural and rig.available:
            tint=self.effect_agent() if eye_colour(self.effect_agent()) else None
            picture=rig.render(self.pose,self.track_start+self._speech_time(now),speaking,tint,
                               arms=self.arms)
            if picture.isNull():
                rig.available=False
                self.warning.emit('The camera materials could not be loaded. Using the 3D portrait.')
        if picture is None or picture.isNull():
            p.setRenderHint(QPainter.Antialiasing)
            attitude=self.portrait_motion.sample(seconds,self.phase,self.mood,self.motion)
            paint_portrait(p,bounds,seconds=seconds,attitude=attitude,
                           lips=lip_pose(self.track if speaking else None,self._speech_time(now)),
                           motion=self.motion,eye_tint=eye_colour(self.effect_agent()))
            return
        sw=picture.width()*bounds.height()/picture.height()
        if bounds.width()>sw:
            # Continue the actual studio backdrop to the edges of wide windows.
            # Only the outermost column is extended. Keep face and shoulders
            # at the native aspect ratio and shade the far edges gently.
            margin = (bounds.width()-sw)/2
            for left in (True,False):
                x = bounds.left() if left else bounds.right()-margin
                band = QRectF(x, bounds.top(), margin+.5, bounds.height())
                source = QRectF(0 if left else picture.width()-1, 0, 1, picture.height())
                p.drawImage(band, picture, source)
                shade = QLinearGradient(x if left else x+margin, 0, x+margin if left else x, 0)
                shade.setColorAt(0, QColor(5, 11, 16, 100))
                shade.setColorAt(1, QColor(5, 11, 16, 0))
                p.fillRect(band, shade)
        p.drawImage(QRectF(bounds.center().x()-sw/2,bounds.top(),sw,bounds.height()),picture)

    def paintEvent(self,event):
        now=time.monotonic()
        w,h=self.width(),self.height()
        # Keep room for both palms, including in a narrow split view.
        height=min(float(h),w/.98)
        bounds=QRectF(0.,(h-height)*.5,w,height)
        if self.hand_steps and self.performance.transition:
            self.performance.transition=(self.hand_started,self.performance.transition[1])
        elapsed=self.hand_time(now) if self.hand_steps else 0.
        request=hand_pose(self.hand_steps,elapsed) if self.hand_steps else None
        if not request:
            self.hand_steps=()
            self.presented_hand=None
        level=self.input_levels[-1] if self.responsive and self.phase=='listening' and now-self.input_at<.175 else 0.
        if self.track and self.phase=='speaking' and self.motion:
            level=(self.envelope.level(self._speech_time(now)) if self.envelope
                   else self.track.pose(now-self.track_start)[1])
        work=None
        reuse=False
        if self.motion:
            motion=self.rigs[self.faceless].motion
            if self.performance.key in EXPRESSIONS:
                if motion.tone!=self.performance.key:
                    motion.expression(self.performance.key,now)
            body=motion.sample(now,self.phase,level,self.responsive)
            self.pose,self.arms=self.performance.sample(now,w/height,body,
                request[1] if request else None,self.phase,level,self.responsive)
            if max(self.arms[0],self.arms[15])>.001:
                reuse=bool(request and self.gestures.matches(self.arms,self.faceless))
                if not reuse:
                    work=_ARM_WORKER.submit(self.gestures.draw,self.arms,self.faceless)
        p=QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(),QColor('#091116'))
        p.save()
        p.setClipRect(bounds)
        self._portrait(p,bounds,now,level)
        painted=False
        if work is not None or reuse:
            native=bool(reuse or work.result())
            if native and request and not self.performance.transition:
                native=self.gestures.palms_visible(self.arms)
            if native:
                painted=self.gestures.paint(p,bounds)
            else:
                # Also cover a blank arm layer. Draw the requested pose
                # procedurally while keeping the same portrait and clock.
                from hand_rig import paint_hands
                paint_hands(p,bounds,left=self.arms[15],right=self.arms[0],
                            left_count=sum(self.arms[23:28]),right_count=sum(self.arms[8:13]),
                            seconds=now-self.animation_start)
                painted=True
        p.restore()
        label=self.label
        if self.priority:
            key=self.performance.key
            title=LOOKS.get(key,LABELS.get(key,key.title()))
            label=(title if label.strip().casefold() in
                   ('',key.replace('_',' '),title.casefold(),title.casefold().removesuffix(' pose'))
                   else title+'   ·   '+label)
        presented=None
        if request:
            label,pose=request
            if painted and self.isVisible() and not bounds.isEmpty():
                count=len(self.hand_steps)
                beat=_HOLD_NS if count==1 else _BEAT_NS
                index=speech_rule('hand_presented',round(elapsed*_NS),beat,_LIFT_NS,count)
                if 0<=index<count and self.hand_steps[index]!=Hands():
                    presented=self.hand_steps[index]
                    self.hand_next=index+1
            if self.keep_pose:
                label+='   ·   Say “Hands down” to finish'

        if self.effects and self.effect_agent()!='zero':
            animated=self.motion and not self.low_power
            lit=level if animated and self.phase=='speaking' else 0.
            scene_light(p,QRectF(self.rect()),self.effect_agent(),now-self.animation_start if animated else 0.,lit)
        gradient=QLinearGradient(0,h-94,0,h)
        gradient.setColorAt(0,QColor(5,12,16,0))
        gradient.setColorAt(1,QColor(5,12,16,212))
        p.fillRect(0,max(0,h-94),w,94,gradient)
        p.setPen(QColor('#f4f4ee'))
        p.setFont(QFont('Segoe UI',21,QFont.DemiBold))
        agent=AGENTS[self.call_agent]
        p.setPen(QColor(agent.tint if self.call_agent!='zero' else '#f4f4ee'))
        p.drawText(22,h-38,'Agent Zero' if self.faceless else 'AI Person')
        p.setFont(QFont('Segoe UI',10))
        p.setPen(QColor('#d4e6dc'))
        p.drawText(23,h-16,p.fontMetrics().elidedText(label,Qt.ElideRight,max(w-46,1)))
        activity=min(1.,max(0.,(.45-(now-self.input_at))/.275))
        if self.phase=='listening' and self.motion and w>=330 and activity and any(self.input_levels):
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#9bebe1'))
            for i,level in enumerate(self.input_levels):
                radius=1.+level*12*activity
                p.drawRoundedRect(QRectF(w-88+5*i,h-49-radius,3,2*radius),1.5,1.5)
        p.end()
        self.last=now
        if presented is not None and presented!=self.presented_hand:
            self.presented_hand=presented
            self.handPresented.emit(self.hand_serial,presented)
        self.frameDrawn.emit(now)
