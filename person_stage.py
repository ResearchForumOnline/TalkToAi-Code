"""Live performance-video display. Speech follows playback time independently of the model."""
import math
import time
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QWidget

from neural_video import NeuralVideo, feather
from person_video import LIBRARY, VideoDeck
from procedural_person import PortraitMotion, lip_pose, paint_portrait
from recorded_speech import RecordedSpeech
from live_portrait import Portrait
from gesture_performance import GesturePlayer
from call_agents import AGENTS
from call_motion import Listener, portrait
from call_effects import eye_colour, filmed_eyes, scene_light
import faceless_portrait
import zero_motion


MOODS=('neutral','happy','sad','angry','mardy','curious','sympathetic','smile','smirk')
MOOD_CLIPS={'smile':'happy','smirk':'mardy','curious':'thinking','sympathetic':'sad'}
SHAPES=('rest','open','wide','round','teeth')
MOUTH=QRectF(47,142,162,91)


class PersonStage(QWidget):
    frameDrawn=Signal(float)
    handPresented=Signal(int,object)
    warning=Signal(str)
    engineStatus=Signal(str)

    def __init__(self,state,parent=None,*,motion=True):
        super().__init__(parent)
        self.setAccessibleName('AI Person · live performance video')
        self.setMinimumSize(270,250)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.deck=VideoDeck(state,self)
        self._frame_dirty=True
        self.low_power=False
        self.deck.changed.connect(self._frame_ready)
        self.deck.warning.connect(self.warning)
        self.deck.ended.connect(self._after_action)
        self.neural=NeuralVideo(state,self.deck,self)
        self.neural.changed.connect(self._frame_ready)
        self.neural.status.connect(self.engineStatus)
        self.motion=motion
        self.call_agent='zero'
        self.responsive=True
        self.listener=Listener()
        self.effects=True
        self.hand_steps=()
        self.hand_serial=0
        self.hand_next=0
        self.presented_hand=None
        self.keep_pose=False
        self.gestures=GesturePlayer()
        self.input_levels=[0.]*12
        self.input_at=-math.inf
        self.hand_started=0.
        self.procedural=False
        self.faceless=False
        self.performance=zero_motion.Performance()
        self.voice_light=0.
        self.animation_start=time.monotonic()
        self.portrait_motion=PortraitMotion()
        self.live_gpu=True
        self.original_speech=True
        art = Path(__file__).resolve().parent/'assets'/'zero-avatar'
        self.film = RecordedSpeech(art)
        self.live_motion=True
        self.rigs={hood:Portrait(self.film,hood) for hood in (False,True)}
        self.pose=(0.,)*14
        self.close_camera=True
        self._camera()
        self.mood,self.phase,self.label='neutral','ready','Ready to call'
        self.priority=False
        self.track=None
        self.track_start=self.word_at=self.last=time.monotonic()
        self.word_text=''
        self.mouths={}
        self.strength={shape:0. for shape in SHAPES[1:]}
        self.timer=QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.thinking=QTimer(self)
        self.thinking.setSingleShot(True)
        self.thinking.timeout.connect(lambda:self._automatic('thinking') if self.phase=='thinking' else None)
        self.reaction = QTimer(self)
        self.reaction.setSingleShot(True)
        self.reaction.timeout.connect(self._finish_reaction)

    def _frame_ready(self):
        self._frame_dirty=True

    def _tick(self):
        if self.faceless or self.live_mode:
            self.update()
            return
        if self.phase=='listening' and self.listener.onset is not None:
            shot=self.listener.sample(time.monotonic(),self.call_agent)
            if shot and self._can_react() and not self.deck.performance.key:
                self.deck.react(shot)
        # Video and lip sync share one presentation clock. Idle video only
        # repaints when a new decoded frame is ready.
        if (self.phase=='speaking' and self.original_speech and self.film.path
                and not self.priority and not self.hand_steps and not self.procedural
                and self.film.presented(time.monotonic())):
            return
        if self._frame_dirty or self.procedural or self.phase=='speaking' or self.hand_steps:
            self._frame_dirty=False
            self.update()

    def _can_react(self):
        return (self.responsive and self.isVisible() and self.motion and self.filmed
                and self.deck.portrait and not self.priority and not self.hand_steps)

    def listen_cue(self):
        if self.live_mode:
            if self.phase=='listening' and self.responsive:
                self.rigs[self.faceless].motion.cue(time.monotonic())
            return
        if self.faceless and self.phase=='listening' and self.responsive and self.motion:
            self.performance.onset=True
        if self.phase=='listening' and self._can_react():
            self.listener.start(time.monotonic())

    def set_responsive(self,enabled):
        self.responsive=self.film.articulate=bool(enabled)
        self.film.clear_queue()
        self.listener.reset()
        if not enabled and self.deck.performance.meta.get('shot') and self.deck.performance.key:
            self.interrupt()
        self.update()

    def input_level(self, rms):
        # Only keep twelve display amplitudes. Capture and VAD keep their own clock.
        if self.phase=='listening' and self.motion and self.isVisible():
            self.input_at=time.monotonic()
            self.input_levels.pop(0)
            self.input_levels.append(min(1., math.sqrt(max(0.,float(rms)-.002)*11)))
            self._frame_dirty=True

    def set_effects(self,enabled):
        self.effects=bool(enabled)
        self.update()

    def effect_agent(self):
        if not self.effects or self.faceless:
            return 'zero'
        if self.call_agent=='zero' and self.mood in AGENTS and (self.priority or self.procedural):
            return self.mood
        return self.call_agent

    def set_lip_offset(self,ms):
        self.film.offset_ms=ms if type(ms) is int and ms in range(-120,121,40) else 0
        self.film.clear_queue()
        self.update()

    def set_low_power(self,enabled):
        self.low_power=self.deck.low_power=bool(enabled)
        self._camera()
        self.timer.setInterval(67 if enabled else 15 if not self.live_mode and self.track and self.original_speech
                               and self.filmed else 33)
        if enabled:
            self.neural.close()
        else:
            self.warm_video()
        self.update()

    def _clock(self):
        self.deck.live=self.live_mode and self.filmed
        if self.isVisible() and self.motion:
            if self.filmed:
                self.deck.start()
            self.timer.start()
        else:
            self.deck.pause()
            self.timer.stop()
        self.update()

    def showEvent(self,event):
        super().showEvent(event)
        self._clock()
        QTimer.singleShot(0,self.warm_video)

    def hideEvent(self,event):
        if self.faceless:
            self.performance.reset()
            self.priority=False
        self.hand_steps=()
        self.presented_hand=None
        self.keep_pose=False
        self.listener.reset()
        self.film.clear_queue()
        self.timer.stop()
        self.thinking.stop()
        self.reaction.stop()
        self.deck.pause()
        self.neural.close()
        super().hideEvent(event)

    def set_motion(self,enabled):
        self.motion=enabled
        if not enabled:
            if self.faceless:
                self.performance.reset()
                self.priority=False
            self.hand_steps=()
            self.presented_hand=None
            self.keep_pose=False
            self.listener.reset()
            self.film.clear_queue()
            self.neural.close()
        self._clock()
        if enabled:
            self.warm_video()

    def warm_video(self):
        if self.isVisible() and self.motion and self.live_gpu and not self.low_power and not self.original_speech and self.filmed:
            self.neural.start()

    @property
    def filmed(self):
        return not (self.procedural or self.faceless)

    @property
    def live_mode(self):
        return (self.motion and self.live_motion and self.rigs[self.faceless].available
                and (self.faceless or (self.filmed and self.original_speech and self.close_camera
                     and not self.deck.custom.keys() & {'idle','thinking','speaking'})))

    def set_live(self,enabled):
        self.live_motion=bool(enabled)
        self.deck.live=self.live_mode and self.filmed
        if not self.priority:
            self.deck.interrupt()
            self.performance.reset()
        if self.filmed and self.original_speech:
            self.film.playback(self.track,self.track_start,live=self.live_mode)
        self._clock()

    def set_faceless(self, enabled):
        enabled = bool(enabled)
        if self.faceless == enabled:
            return
        self.interrupt()
        self.faceless = enabled
        self.mood = 'neutral'
        self.voice_light = 0.
        # Retain the original character's camera choice for the return trip.
        self.set_procedural(self.procedural)

    def set_procedural(self, enabled):
        self.procedural=enabled
        name='3D avatar' if enabled else 'live performance video'
        self.setAccessibleName('Agent Zero · faceless video' if self.faceless else 'AI Person · '+name)
        self.priority=False
        self.reaction.stop()
        if not self.filmed:
            self.deck.pause()
            self.neural.close()
            self.film.playback(None,time.monotonic())
            self.animation_start=time.monotonic()
            self.portrait_motion=PortraitMotion()
        self._clock()
        if self.filmed:
            if self.original_speech:
                self.film.playback(self.track,self.track_start,live=self.live_mode)
            self._after_action()
            self.warm_video()

    def _camera(self):
        enabled = self.close_camera and self.original_speech and not self.low_power
        if self.film.portrait!=enabled:
            self.film.clear_queue()
        self.film.portrait = enabled
        self.deck.live=self.live_mode and self.filmed
        self.deck.set_portrait(enabled)
        self._frame_dirty=True

    def set_close_camera(self, enabled):
        self.close_camera=bool(enabled)
        self._camera()
        self.set_live(self.live_motion)
        self.update()

    def set_original_speech(self,enabled):
        self.original_speech=enabled
        self._camera()
        self._clock()
        if not self.filmed:
            return
        if enabled:
            self.neural.close()
            self.film.playback(self.track, self.track_start,live=self.live_mode)
        else:
            self.film.playback(None, time.monotonic())
            self.warm_video()
        if self.phase=='speaking':
            self._automatic('speaking')
        self.update()

    def use_live_gpu(self,enabled):
        self.live_gpu=enabled
        if enabled:
            self.warm_video()
        else:
            self.neural.close()

    @property
    def waving(self):
        return self.faceless and self.performance.key=='wave'

    def perform(self,keys,*,brief=False):
        self.hand_steps=()
        if self.faceless:
            if not self.motion:
                return []
            accepted=self.performance.play(keys,time.monotonic())
            self.priority=self.performance.explicit
            self.update()
            return accepted
        if self.procedural:
            return []
        self.reaction.stop()
        self.priority=True
        accepted=self.deck.perform(keys)
        self.priority=bool(accepted)
        if accepted and brief:
            self.reaction.start(2400)
        return accepted

    def _finish_reaction(self):
        if self.procedural:
            self.mood='neutral'
            self.update()
            return
        self.priority = False
        self.deck.interrupt()
        self._after_action()

    def _automatic(self,role):
        if self.live_mode or not self.filmed or self.priority or not self.motion or not self.deck.enabled:
            return
        if role=='speaking' and self.film.path and self.original_speech and self.deck.path('speaking')==LIBRARY/'speaking.mp4':
            if self.deck.performance.key:
                self.deck.interrupt()
            self.deck.idle.player.pause()
        elif role=='idle':
            self.deck.interrupt()
        elif (role=='thinking' and self._can_react() and 'thinking' not in self.deck.custom
                and not self.deck.performance.key and self.deck.react('reflect')):
            return
        elif self.deck.performance.key!=role and self.deck.available(role):
            self.deck.perform([role])
            self.deck.performance.player.setLoops(QMediaPlayer.Infinite)

    def _after_action(self):
        self.priority=False
        self.reaction.stop()
        if self.phase=='speaking':
            self._automatic('speaking')
        elif self.phase=='thinking' and not self._can_react():
            self._automatic('thinking')

    def show_hands(self,steps,*,keep=False):
        self.interrupt()
        self.hand_serial+=1
        self.hand_next=0
        self.presented_hand=None
        self.hand_steps=tuple(steps) if self.motion else ()
        self.keep_pose=bool(keep and len(self.hand_steps)==1)
        self.hand_started=time.monotonic()
        self.update()
        return self.hand_serial

    def hand_time(self,now):
        from hand_actions import BEAT,HOLD,LIFT,Hands
        elapsed=max(0.,now-self.hand_started)
        if self.keep_pose and elapsed>=3.12:
            # Rock gently through the steady part of the filmed hold. Never
            # replay the lift or lowering when the caller wants a longer look.
            return 3.12+.65-abs((elapsed-3.12)%1.3-.65)
        # A busy event loop may wake after a whole beat. Never skip a
        # requested number just because its first paint arrived late.
        beat=HOLD if len(self.hand_steps)==1 else BEAT
        while self.hand_next<len(self.hand_steps) and self.hand_steps[self.hand_next]==Hands():
            self.hand_next+=1
        if self.hand_next<len(self.hand_steps) and elapsed>=(self.hand_next+1)*beat-.95:
            elapsed=self.hand_next*beat+LIFT+.04
            self.hand_started=now-elapsed
        return elapsed

    def interrupt(self):
        self.performance.reset()
        self.hand_steps=()
        self.presented_hand=None
        self.keep_pose=False
        self.listener.reset()
        self.thinking.stop()
        self.priority=False
        self.reaction.stop()
        self.deck.interrupt()
        self.neural.reset()
        self.playback(None)

    def expression(self,name,*,brief=False):
        if self.live_mode and brief:
            self.rigs[self.faceless].motion.expression(name,time.monotonic())
            return
        if self.faceless:
            return
        self.hand_steps=()
        if name not in MOODS:
            return
        self.mood=name
        if self.procedural:
            self.reaction.stop()
            if brief and self.motion:
                self.reaction.start(2400)
            self.update()
        elif name!='neutral':
            shot={'smile':'bright','smirk':'consider','sympathetic':'attentive',
                  'happy':'bright','curious':'curious'}.get(name,name)
            if (brief and self._can_react() and MOOD_CLIPS.get(name,name) not in self.deck.custom
                    and self.deck.react(shot)):
                self.priority=True
                self.reaction.start(2300)
                return
            self.perform([MOOD_CLIPS.get(name,name)],brief=brief)
        else:
            self.interrupt()

    def status(self,phase,label):
        old,self.phase,self.label=self.phase,phase,label
        if old!=phase:
            self.input_levels=[0.]*12
            self.listener.reset()
        if phase=='thinking' and old!='thinking':
            self.thinking.start(1100)
        elif phase=='speaking':
            self.thinking.stop()
            if self.reaction.isActive() and self.responsive:
                self.priority=False
                self.reaction.stop()
        elif phase in ('listening','ready','muted','typed','idle','waiting_audio','transcribing'):
            self.thinking.stop()
            if old!=phase and not self.priority and (self.deck.performance.key or old=='speaking'):
                self._automatic('idle')
        self.update()

    def prepare(self,file,track):
        role=self.deck.performance.key if self.priority else 'speaking'
        if self.original_speech or not self.filmed or self.low_power or not self.live_gpu or not self.motion:
            return
        self.warm_video()
        self.neural.prepare(file,track,role if role and self.deck.available(role) else 'idle')

    def playback(self,track):
        self.track,self.track_start=track,time.monotonic()
        # A 40 ms timer can round to 47 ms on Windows. Sample the playback
        # clock more often but request only one paint per 25 fps frame.
        filmed = track and self.original_speech and self.filmed
        self.timer.setInterval(67 if self.low_power else 15 if filmed and not self.live_mode else 33)
        if self.original_speech and self.filmed:
            self.film.playback(track, self.track_start,live=self.live_mode)
            self.update()
        if self.phase=='speaking' and track is not None:
            self._automatic('speaking')
        if self.filmed and not self.low_power and self.live_gpu and not self.original_speech:
            self.neural.playback(track)
        self.word_text=''

    def word(self,word):
        self.word_at,self.word_text=time.monotonic(),word

    def _bank(self,key):
        if key not in self.mouths:
            path=self.deck.path(key)
            atlas=QImage(str(LIBRARY/(path.stem+'-lips.webp'))) if path.parent==LIBRARY else QImage()
            tiles=[]
            if not atlas.isNull():
                for col in range(atlas.width()//162):
                    tiles.append([feather(atlas.copy(col*162,row*91,162,91)) for row in range(5)])
            self.mouths[key]=tiles
        return self.mouths[key]

    def _lips(self,p,now):
        moving=self.deck.current
        if self.original_speech:
            return
        matrix=self.deck.face_matrix()
        if matrix is None or (self.track is None and (not self.word_text or now-self.word_at>.42)):
            return
        p.save()
        p.setWorldTransform(matrix,True)
        neural=self.neural.mouth()
        if neural is not None:
            first,next_frame,mix=neural
            p.drawImage(MOUTH,first)
            if next_frame is not None and mix>0:
                p.setOpacity(mix)
                p.drawImage(MOUTH,next_frame)
        else:
            bank=self._bank(moving.key)
            if bank and moving.meta.get('keys'):
                if self.track:
                    shape,level=self.track.pose(now-self.track_start)
                else:
                    from person_audio import speech_units
                    units=speech_units(self.word_text)
                    age=now-self.word_at
                    shape=units[min(len(units)-1,int(age*20))]
                    level=max(0.,.8-1.8*age)
                keys=moving.meta.get('keys',[])
                frame=moving.msec*moving.meta['fps']/1000
                i=min(range(min(len(bank),len(keys))),key=lambda j:abs(keys[j]-frame))
                p.drawImage(MOUTH,bank[i][0])
                speed=1-math.exp(-26*max(0.,min(.1,now-self.last)))
                for j,name in enumerate(SHAPES[1:],1):
                    self.strength[name]+=speed*((level if name==shape else 0.)-self.strength[name])
                    if self.strength[name]>.012:
                        p.setOpacity(min(1.,self.strength[name]))
                        p.drawImage(MOUTH,bank[i][j])
        p.restore()

    def paintEvent(self,event):
        now=time.monotonic()
        p=QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        p.fillRect(self.rect(),QColor('#091116'))
        bounds=QRectF(self.rect())
        elapsed=self.hand_time(now) if self.hand_steps else 0.
        take=(self.gestures.prepare(self.hand_steps,elapsed,self.effect_agent())
              if self.hand_steps and self.filmed else None)
        level = self.input_levels[-1] if self.phase=='listening' and now-self.input_at<.175 else 0.
        if self.track and self.phase=='speaking' and self.motion:
            level = self.track.pose(now-self.track_start)[1]
        if self.live_mode:
            self.pose=self.rigs[self.faceless].motion.sample(now,self.phase,level,self.responsive)
        if self.faceless:
            self.voice_light += (level-self.voice_light)*(1-math.exp(-12*max(0.,now-self.last)))
            take=(self.performance.sample(now,self.phase,self.voice_light,self.responsive,bool(self.hand_steps),
                                          explicit_only=self.live_mode)
                  if self.motion and (self.performance.explicit or not self.live_mode) else None)
            if take is None and self.live_mode:
                take=self.rigs[True].render(self.pose,now),0.,0.
            self.priority=self.performance.explicit
            faceless_portrait.camera(p,bounds,self.hand_steps,elapsed,now-self.animation_start,
                                     self.voice_light,self.motion,self.effects,take)
        elif self.procedural:
            p.setRenderHint(QPainter.Antialiasing)
            track = self.track if self.motion and self.phase=='speaking' else None
            seconds=now-self.animation_start
            attitude=self.portrait_motion.sample(seconds,self.phase,self.mood,self.motion)
            paint_portrait(p, QRectF(self.rect()), seconds=seconds, attitude=attitude,
                           lips=lip_pose(track,now-self.track_start), motion=self.motion,
                           eye_tint=eye_colour(self.effect_agent()))
        elif not self.gestures.covers_stage(take):
            bounds=self._paint_video(p,now,w,h)
        label=self.label
        if self.faceless and self.priority:
            label=zero_motion.LABELS[self.performance.key]+'   ·   '+label
        presented=None
        if self.hand_steps:
            from hand_actions import hand_pose,BEAT,HOLD,LIFT,Hands
            frame=hand_pose(self.hand_steps, elapsed)
            if frame:
                label, pose=frame
                if self.faceless:
                    faceless_portrait.hands(p,bounds,pose)
                    painted=max(pose['left'],pose['right'])>.99
                elif self.procedural:
                    from hand_rig import paint_hands
                    paint_hands(p,bounds,**pose)
                    painted=max(pose['left'],pose['right'])>0
                else:
                    painted=self.gestures.paint(p,bounds,self.hand_steps,elapsed,self.effect_agent(),take=take)
                beat=HOLD if len(self.hand_steps)==1 else BEAT
                index=int(elapsed/beat)
                if (painted and index<len(self.hand_steps) and LIFT<=elapsed-index*beat<beat-.36
                        and self.hand_steps[index]!=Hands() and self.isVisible() and not bounds.isEmpty()):
                    presented=self.hand_steps[index]
                    self.hand_next=index+1
                if self.keep_pose:
                    label+='   ·   Say “Hands down” to finish'
            else:
                self.hand_steps=()
                self.presented_hand=None
        if self.effects and self.effect_agent()!='zero':
            animated=self.motion and not self.low_power
            level=self.track.pose(now-self.track_start)[1] if animated and self.track and self.phase=='speaking' else 0.
            scene_light(p,QRectF(self.rect()),self.effect_agent(),now-self.animation_start if animated else 0.,level)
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
        if self.phase=='listening' and self.motion and w>=330 and any(self.input_levels):
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#9bebe1'))
            for i,level in enumerate(self.input_levels):
                radius=1.+level*12
                p.drawRoundedRect(QRectF(w-88+5*i,h-49-radius,3,2*radius),1.5,1.5)
        p.end()
        self.last=now
        if presented is not None and presented!=self.presented_hand:
            self.presented_hand=presented
            self.handPresented.emit(self.hand_serial,presented)
        self.frameDrawn.emit(now)

    def _paint_video(self,p,now,w,h):
        # Preserve the full height of a performance, including hands and shoes. The supplied
        # widescreen clips have generous space at the sides, so a narrower stage can trim that margin.
        filmed = (self.motion and self.original_speech and self.phase=='speaking'
                  and not self.priority and self.deck.path('speaking')==LIBRARY/'speaking.mp4')
        live=self.live_mode and not self.priority
        if live:
            tint=self.effect_agent() if eye_colour(self.effect_agent()) else None
            picture=self.rigs[False].render(self.pose,now,filmed,tint)
            if picture.isNull():
                self.set_live(False)
        else:
            picture = self.film.picture(now) if filmed else QImage()
        meta=self.deck.current.meta
        if (self.responsive and not self.deck.custom.get('idle') and
                (not self.motion or (self.deck.current.image.isNull() and picture.isNull()))):
            still=portrait(self.call_agent)
            if not still.isNull():
                factor=min(h/still.height(),w/(still.width()*.68))
                sw,sh=still.width()*factor,still.height()*factor
                where=QRectF((w-sw)/2,(h-sh)/2,sw,sh)
                p.drawImage(where,still)
                return where.intersected(QRectF(self.rect()))
        image=self.deck.current.image if picture.isNull() else picture
        close = (meta.get('portrait') if picture.isNull() else (live or self.film.portrait) and picture.width()==1056)
        sw,sh=(image.width(),image.height()) if not image.isNull() else (960,540)
        if not close and picture.isNull() and meta.get('size') and not meta.get('portrait'):
            sw,sh=meta['size']
        greeting = picture.isNull() and meta.get('take') in ('hello','wave','goodbye')
        scale=min(h/sh,w/(sw*(.94 if greeting else .63 if close else .73)))
        if close and not image.isNull() and w > sw*scale:
            # A softly lit surround for widescreen layouts, without stretching the performer.
            p.save()
            p.setOpacity(.42)
            p.drawImage(QRectF(0,0,w,h),image.scaled(18,14))
            p.restore()
        p.save()
        p.translate((w-sw*scale)/2,(h-sh*scale)/2)
        p.scale(scale,scale)
        target = QRectF(0,0,sw,sh)
        if picture.isNull():
            self.deck.paint(p,target)
            if self.motion:
                self._lips(p,now)
        else:
            p.drawImage(target,picture)
        if not live and eye_colour(self.effect_agent()):
            stream=self.deck.current
            if not picture.isNull():
                key='speaking'
                index=self.film.display_index
            elif stream.fresh and (meta.get('portrait') or meta.get('frames')):
                key=stream.key
                index=round(stream.msec*.025)
                if meta.get('shot'):
                    key='reaction/'+meta['shot']
                    close=False
                elif meta.get('take'):
                    key='take/'+meta['take']
                    close=False
            else:
                key,index='',None
            if key:
                filmed_eyes(p,('portrait/' if close else '')+key,index,self.effect_agent())
        p.restore()
        return QRectF((w-sw*scale)/2,(h-sh*scale)/2,sw*scale,sh*scale).intersected(QRectF(self.rect()))
