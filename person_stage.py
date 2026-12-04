"""Live performance-video display. Speech follows playback time independently of the model."""
import math
import json
import time
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QWidget

from neural_video import NeuralVideo, feather
from person_video import LIBRARY, VideoDeck


MOODS=('neutral','happy','sad','angry','mardy','curious','sympathetic','smile','smirk')
MOOD_CLIPS={'smile':'happy','smirk':'mardy','curious':'thinking','sympathetic':'sad'}
SHAPES=('rest','open','wide','round','teeth')
MOUTH=QRectF(47,142,162,91)


class PersonStage(QWidget):
    frameDrawn=Signal(float)
    warning=Signal(str)
    engineStatus=Signal(str)

    def __init__(self,state,parent=None,*,motion=True):
        super().__init__(parent)
        self.setAccessibleName('Zero · live performance video')
        self.setMinimumSize(270,250)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.deck=VideoDeck(state,self)
        self.deck.changed.connect(self.update)
        self.deck.warning.connect(self.warning)
        self.deck.ended.connect(self._after_action)
        self.neural=NeuralVideo(state,self.deck,self)
        self.neural.changed.connect(self.update)
        self.neural.status.connect(self.engineStatus)
        self.motion=motion
        self.live_gpu=True
        self.original_speech=True
        art = Path(__file__).resolve().parent/'assets'/'zero-avatar'
        self.recorded_mouths = QImage(str(art/'speaking-mouths.webp'))
        try:
            self.recorded_index = json.loads((art/'speaking-mouths.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.recorded_index = {}
        self.aperture = 0.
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
        self.timer.timeout.connect(self.update)
        self.thinking=QTimer(self)
        self.thinking.setSingleShot(True)
        self.thinking.timeout.connect(lambda:self._automatic('thinking') if self.phase=='thinking' else None)

    def _clock(self):
        if self.isVisible() and self.motion:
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
        self.timer.stop()
        self.thinking.stop()
        self.deck.pause()
        self.neural.close()
        super().hideEvent(event)

    def set_motion(self,enabled):
        self.motion=enabled
        if not enabled:
            self.neural.close()
        self._clock()
        if enabled:
            self.warm_video()

    def warm_video(self):
        if self.isVisible() and self.motion and self.live_gpu and not self.original_speech:
            self.neural.start()

    def set_original_speech(self,enabled):
        self.original_speech=enabled
        if enabled:
            self.neural.close()
        else:
            self.warm_video()
        self.update()

    def use_live_gpu(self,enabled):
        self.live_gpu=enabled
        if enabled:
            self.warm_video()
        else:
            self.neural.close()

    def perform(self,keys):
        self.priority=True
        accepted=self.deck.perform(keys)
        self.priority=bool(accepted)
        return accepted

    def _automatic(self,role):
        if self.priority or not self.motion or not self.deck.enabled:
            return
        if role=='idle':
            self.deck.interrupt()
        elif self.deck.performance.key!=role and self.deck.available(role):
            self.deck.perform([role])
            self.deck.performance.player.setLoops(QMediaPlayer.Infinite)

    def _after_action(self):
        self.priority=False
        self._automatic('speaking' if self.phase=='speaking' else 'thinking' if self.phase=='thinking' else 'idle')

    def interrupt(self):
        self.priority=False
        self.deck.interrupt()
        self.neural.reset()
        self.playback(None)

    def expression(self,name):
        if name not in MOODS:
            return
        self.mood=name
        if name!='neutral':
            self.perform([MOOD_CLIPS.get(name,name)])
        else:
            self.interrupt()

    def status(self,phase,label):
        old,self.phase,self.label=self.phase,phase,label
        if phase=='thinking' and old!='thinking':
            self.thinking.start(1100)
        elif phase=='speaking':
            self.thinking.stop()
            self._automatic('speaking')
        elif phase in ('listening','ready','muted','typed','idle'):
            self.thinking.stop()
            if not self.priority and self.deck.performance.key:
                self._automatic('idle')
        self.update()

    def prepare(self,file,track):
        role=self.deck.performance.key if self.priority else 'speaking'
        if self.original_speech:
            return
        self.warm_video()
        self.neural.prepare(file,track,role if role and self.deck.available(role) else 'idle')

    def playback(self,track):
        self.track,self.track_start=track,time.monotonic()
        if track is None:
            self.aperture = 0.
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
            if (self.track and moving.key=='speaking' and moving.fresh
                    and self.deck.path('speaking')==LIBRARY/'speaking.mp4'
                    and self.recorded_index and not self.recorded_mouths.isNull()):
                self._recorded_lips(p,moving.msec,now)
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

    def _recorded_lips(self,p,msec,now):
        index = self.recorded_index
        boxes = index['boxes']
        frame = min(len(boxes)-1,max(0,round(msec*index['fps']/1000)))
        if not boxes[frame]:
            return
        shape,level = self.track.pose(now-self.track_start)
        target = level * {'rest':0.,'teeth':.38,'wide':.62,'round':.82,'open':1.}.get(shape,0.)
        self.aperture += (1-math.exp(-24*max(0.,min(now-self.last,.12))))*(target-self.aperture)
        position = max(0.,min(2.,2*self.aperture))
        low = int(position)
        tw,th = index['tile']
        col = frame%index['columns']
        row = 3*(frame//index['columns'])
        dest = QRectF(*boxes[frame])
        p.save()
        p.drawImage(dest,self.recorded_mouths,QRectF(col*tw,(row+low)*th,tw,th))
        if low<2 and position>low:
            p.setOpacity(position-low)
            p.drawImage(dest,self.recorded_mouths,QRectF(col*tw,(row+low+1)*th,tw,th))
        p.restore()

    def paintEvent(self,event):
        now=time.monotonic()
        p=QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        p.fillRect(self.rect(),QColor('#091116'))
        # Preserve the full height of a performance, including hands and shoes. The supplied
        # widescreen clips have generous space at the sides, so a narrower stage can trim that margin.
        meta=self.deck.current.meta.get('size')
        image=self.deck.current.image
        sw,sh=meta or ([image.width(),image.height()] if not image.isNull() else [960,540])
        scale=min(h/sh,w/(sw*.73))
        p.save()
        p.translate((w-sw*scale)/2,(h-sh*scale)/2)
        p.scale(scale,scale)
        self.deck.paint(p,QRectF(0,0,sw,sh))
        if self.motion:
            self._lips(p,now)
        p.restore()
        gradient=QLinearGradient(0,h-94,0,h)
        gradient.setColorAt(0,QColor(5,12,16,0))
        gradient.setColorAt(1,QColor(5,12,16,212))
        p.fillRect(0,max(0,h-94),w,94,gradient)
        p.setPen(QColor('#f4f4ee'))
        p.setFont(QFont('Segoe UI',21,QFont.DemiBold))
        p.drawText(22,h-38,'Zero')
        p.setFont(QFont('Segoe UI',10))
        p.setPen(QColor('#d4e6dc'))
        p.drawText(23,h-16,p.fontMetrics().elidedText(self.label,Qt.ElideRight,max(w-46,1)))
        p.end()
        self.last=now
        self.frameDrawn.emit(now)
