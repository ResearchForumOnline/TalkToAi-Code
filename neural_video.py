"""Coordinate local MuseTalk frame generation with speech playback, without blocking either clock."""
import base64
from collections import deque
import json
from pathlib import Path
import time

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from voice_engines import settings


def feather(image):
    """Premultiply an elliptical transition into the neural mouth patch just once."""
    if image.isNull():
        return image
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QRadialGradient
    image=image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    w,h=image.width(),image.height()
    p=QPainter(image)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.scale(w,h)
    mask=QRadialGradient(QPointF(.5,.49),.51)
    mask.setColorAt(0,QColor(255,255,255,255))
    mask.setColorAt(.7,QColor(255,255,255,255))
    mask.setColorAt(1,QColor(255,255,255,0))
    from PySide6.QtCore import QRectF
    p.fillRect(QRectF(0,0,1,1),mask)
    p.end()
    return image


class NeuralVideo(QObject):
    status=Signal(str)
    changed=Signal()

    def __init__(self,state,deck,parent):
        super().__init__(parent)
        self.state,self.deck=Path(state),deck
        self.process=None
        self.ready=False
        self.buffer=bytearray()
        self.jobs={}
        self.queue=deque()
        self.inflight=None
        self.current=None
        self.clock=0.
        self.measured_fps=20.
        self.diagnostic=''
        self.watchdog=QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(self._timeout)

    def start(self):
        if self.process is not None:
            return
        config=settings(self.state)
        python,models=config.get('person_video_python'),config.get('person_video_models')
        if not python or not models or not Path(python).is_file():
            return
        from person_video import LIBRARY
        script=Path(__file__).resolve().parent/'scripts'/'person-video-worker.py'
        self.process=QProcess(self)
        proc=self.process
        env=QProcessEnvironment.systemEnvironment()
        env.insert('HF_HUB_OFFLINE','1')
        env.insert('PYTHONDONTWRITEBYTECODE','1')
        env.insert('OPENBLAS_NUM_THREADS','1')
        env.insert('OMP_NUM_THREADS','2')
        env.insert('MKL_NUM_THREADS','2')
        env.insert('PYTHONUTF8','1')
        env.insert('HF_HUB_DISABLE_PROGRESS_BARS','1')
        env.insert('HF_HOME',str(Path(models).parent.parent/'cache'/'hf'))
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(lambda:self._read(proc) if proc is self.process else None)
        proc.readyReadStandardError.connect(lambda:self._stderr(proc))
        proc.errorOccurred.connect(lambda *_:self._lost(proc))
        proc.finished.connect(lambda *_:self._lost(proc))
        proc.start(python,['-u',str(script),models,str(LIBRARY)])
        self.watchdog.start(120000)
        self.status.emit('Warming local MuseTalk video')

    def _stderr(self,proc):
        tail=bytes(proc.readAllStandardError()).decode('utf-8',errors='replace').strip()
        if tail and proc is self.process:
            self.diagnostic=tail.splitlines()[-1][:180]

    def prepare(self,file,track,prefer=None):
        if not self.ready or self.process is None or track is None:
            return
        clip=prefer or self.deck.current.key or 'idle'
        from person_video import LIBRARY
        path=self.deck.path(clip)
        if path.parent!=LIBRARY or not (LIBRARY/(path.stem+'-faces.jpg')).is_file():
            return
        clip=path.stem
        key=id(track)
        self.jobs[key]={'track':track,'frames':{},'clip':clip,'path':str(file),'finished':False,'sent':0.,'count':0}
        self.queue.append(key)
        self._pump()

    def _pump(self):
        if self.inflight is not None or not self.ready or self.process is None:
            return
        while self.queue:
            key=self.queue.popleft()
            job=self.jobs.get(key)
            if not job or not Path(job['path']).is_file():
                continue
            self.inflight=key
            job['sent']=time.monotonic()
            fps=max(4,min(25,int(self.measured_fps*.86)))
            at=self.deck.current.msec/1000 if self.deck.current.key==job['clip'] else 0
            self.process.write((json.dumps(dict(id=key,wave=job['path'],clip=job['clip'],at=at,fps=fps))+'\n').encode())
            self.watchdog.start(60000)
            break

    def playback(self,track):
        previous=self.current
        self.current=id(track) if track is not None else None
        self.clock=time.monotonic()
        if previous is not None and previous!=self.current:
            self.jobs.pop(previous,None)

    def ready_for_audio(self,track):
        job=self.jobs.get(id(track))
        if not self.ready or not job or job['count']>=4 or job['finished']:
            return True
        now=time.monotonic()
        # Speech is the master clock. Late GPU frames can join a playing
        # phrase. Until they arrive the local mouth bank covers the sound.
        return now-job.setdefault('playback_wait',now)>=.18

    def mouth(self):
        job=self.jobs.get(self.current)
        if not job or job['clip']!=self.deck.path(self.deck.current.key).stem:
            return None
        elapsed=time.monotonic()-self.clock
        frames=job['frames']
        if not frames:
            return None
        times=sorted(frames)
        before=next((t for t in reversed(times) if t<=elapsed),None)
        if before is None or elapsed-before>.29:
            return None
        after=next((t for t in times if t>elapsed),None)
        mix=min(1.,(elapsed-before)/(after-before)) if after is not None else 0.
        return frames[before],frames.get(after),mix

    def _read(self,proc):
        self.buffer.extend(bytes(proc.readAllStandardOutput()))
        while (pos:=self.buffer.find(b'\n'))>=0:
            line=bytes(self.buffer[:pos]); del self.buffer[:pos+1]
            try:
                packet=json.loads(line)
            except (ValueError,UnicodeError):
                continue
            if 'loading' in packet:
                self.watchdog.start(120000)
                self.status.emit(str(packet['loading']))
                continue
            if packet.get('ready'):
                self.ready=True
                self.watchdog.stop()
                self.status.emit('MuseTalk ready on this GPU')
                self._pump()
                continue
            key=packet.get('id')
            job=self.jobs.get(key)
            if 'done' in packet or 'error' in packet:
                if job:
                    job['finished']=True
                if key==self.inflight:
                    self.inflight=None
                    self.watchdog.stop()
                if job and job['count'] and job['sent']:
                    throughput=job['count']/max(.01,time.monotonic()-job['sent'])
                    self.measured_fps=.35*self.measured_fps+.65*throughput
                if 'error' in packet:
                    self.status.emit('Performance video · '+str(packet['error'])[:180])
                self._pump()
            elif job and 'jpeg' in packet:
                image=QImage.fromData(base64.b64decode(packet['jpeg']),'JPEG')
                if not image.isNull():
                    job['frames'][float(packet['t'])]=feather(image)
                    job['count']+=1
                    self.changed.emit()

    def _timeout(self):
        self.close()
        self.status.emit('Using performance video · neural renderer timed out')

    def _lost(self,proc):
        if proc is self.process:
            self._stderr(proc)
            detail=self.diagnostic or proc.errorString()
            self.close()
            self.status.emit('Using performance video · '+detail)

    def reset(self):
        self.queue.clear()
        self.jobs.clear()
        self.current=None

    def close(self):
        proc,self.process=self.process,None
        self.ready=False
        self.watchdog.stop()
        self.reset()
        self.inflight=None
        self.diagnostic=''
        self.buffer.clear()
        if proc is not None:
            if proc.state()!=QProcess.NotRunning:
                proc.finished.connect(proc.deleteLater)
                proc.kill()
            else:
                proc.deleteLater()
