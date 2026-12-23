"""A continuously decoded performance-video stream, with gesture selection and timed face tracking."""
from collections import deque
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import time

from PySide6.QtCore import QObject, QUrl, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame, QVideoFrameFormat, QVideoSink

from session_store import atomic_write


LIBRARY = Path(__file__).resolve().parent/'assets'/'zero-video'
REACTIONS = LIBRARY/'reactions'
TAKES = LIBRARY/'takes'
SHOTS = ('focus', 'glance', 'attentive', 'acknowledge', 'bright', 'reflect',
         'consider', 'curious', 'angry', 'sad', 'mardy')
GESTURES = {'idle':'Listening','wave':'Wave','one':'One finger','two':'Two fingers','three':'Three fingers',
            'four':'Four fingers','five':'Five fingers','dance':'Dance','happy':'Happy','sad':'Sad','angry':'Angry',
            'mardy':'Mardy','nod':'Nod','thumbs':'Thumbs up','clap':'Clap','shrug':'Shrug',
            'hello':'Say hello','thinking':'Thinking','speaking':'Explaining','clarify':'Didn’t catch that','goodbye':'Say goodbye'}
NUMBERS = dict(zip('12345',('one','two','three','four','five')))


def local_performance(text):
    """Accept a whole motion direction. Leave questions and mixed tasks for the model."""
    if len(text) > 216:
        return ()
    from hand_actions import spoken_direction
    original = text
    text = spoken_direction(text)
    # A weak final consonant can make local dictation turn "then" into
    # "the". Accept that only between two unambiguous gesture verbs.
    text = re.sub(r'\b(wave|nod|shrug|dance) the (?=(?:wave|nod|shrug|dance)\b)', r'\1 then ', text)
    if re.fullmatch(r'where can you dance(?: for me)?',text) and re.search(r'\bzero\b',original,re.I):
        text='dance'
    patterns = {
        'wave': (r'wave(?: (?:hi|hello|goodbye|at me|to me|at the camera|to the camera|your (?:right )?hand))?'
                 r'|give (?:(?:me|us) )?a wave'),
        'nod': r'nod(?: your head| yes)?',
        'thumbs': r'(?:(?:give|show)(?: me)? (?:a )?)?thumbs?[ -]?up',
        'shrug': r'shrug(?: your shoulders)?',
        'dance': r'(?:dance(?: for me)?|(?:do|show me) (?:a |the )?(?:little )?dance)',
        'one': r'(?:show(?: me)?|raise|hold up) (?:1|one|a) finger',
    }
    sequence = []
    for part in re.split(r'(?:,?\s+(?:and then|then|and)\s+|,\s*)', text):
        cue = next((k for k,regex in patterns.items() if re.fullmatch(regex,part)),None)
        if not cue or len(sequence) == 6:
            return ()
        sequence.append(cue)
    return tuple(sequence)


def actions_for(text):
    requests = []
    # Respond to instructions in order. Merely discussing an action leaves the call alone.
    prefix = r"(?:^|\b(?:then|and|please|zero|can you|could you|would you|will you)\b)[\s,!?]*(?:please\s+)?"
    actions = {'wave':r'wave\b','dance':r'(?:dance|do (?:a |the )?(?:little )?dance)\b',
               'thumbs':r'(?:give (?:me )?a |show (?:me )?(?:a )?)?thumbs?[\s-]*up\b','clap':r'clap\b','shrug':r'shrug\b','nod':r'nod\b'}
    for name, pattern in actions.items():
        requests.extend((m.start(),name) for m in re.finditer(prefix+pattern,text,re.I))
    greeting=re.fullmatch(r'[\s,!.]*(?:hi|hey|hello|goodbye|bye|see you soon)(?:[,\s]+zero)?[\s!.?]*',text,re.I)
    if greeting:
        requests.append((0,'goodbye' if re.search(r'\b(?:bye|goodbye|see you)\b',text,re.I) else 'hello'))
    number = re.compile(prefix+r'(?:hold(?:\s+up)?|show(?:\s+me)?|raise|put(?:\s+up)?)\s+(?:(?:your|exactly|just|only)\s+)*(one|two|three|four|five|[1-5]|an?)(?:\s+(?:index|single))?\s+fingers?\b',re.I)
    for match in number.finditer(text):
        word = match[1].lower()
        requests.append((match.start(),NUMBERS.get(word,'one' if word in ('a','an') else word)))
    return [name for _,name in sorted(requests)][:6]


def _clip_records(state):
    try:
        data=json.loads((Path(state)/'ai-person'/'clips.json').read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError,AttributeError):
        return {}


def imported(state):
    result={}
    for role,record in _clip_records(state).items():
        if role not in GESTURES:
            continue
        if isinstance(record,str):
            folder,name=Path(state)/'ai-person'/'clips',record
        elif isinstance(record,dict) and isinstance(record.get('directory'),str):
            folder,name=Path(record['directory']),record.get('file')
        else:
            continue
        if isinstance(name,str) and re.fullmatch(r'[0-9a-f]{64}\.(mp4|webm|mov|m4v)',name):
            result[role]=folder/name
    return result


def import_clip(state, role, source):
    source=Path(source)
    if role not in GESTURES or source.suffix.lower() not in ('.mp4','.webm','.mov','.m4v') or not source.is_file():
        raise ValueError('Choose a local MP4, WebM or MOV performance video.')
    if not 0<source.stat().st_size<=512*1024**2:
        raise ValueError('Choose a nonempty clip up to 512 MB.')
    from media_setup import library_directory
    from model_storage import library_root, storage_lock
    settings=library_root(Path(state)/'ai-person')
    folder=(library_directory(state,Path(state)/'media')/'person-clips').resolve()
    folder.mkdir(parents=True,exist_ok=True)
    h=hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
        stage=Path(tmp.name)
        try:
            with source.open('rb') as f:
                for block in iter(lambda:f.read(1024*1024),b''):
                    tmp.write(block)
                    h.update(block)
        except BaseException:
            tmp.close()
            stage.unlink(missing_ok=True)
            raise
    name=h.hexdigest()+source.suffix.lower()
    try:
        if not (folder/name).exists():
            stage.replace(folder/name)
        with storage_lock(settings):
            data=_clip_records(state)
            data[role]={'directory':str(folder),'file':name}
            atomic_write(settings/'clips.json',json.dumps(data).encode())
    finally:
        stage.unlink(missing_ok=True)
    return folder/name


class _Stream(QObject):
    def __init__(self,parent):
        super().__init__(parent)
        self.player=QMediaPlayer(self)
        self.sink=QVideoSink(self)
        self.player.setVideoOutput(self.sink)
        self.key=''
        self.meta={}
        self.image=QImage()
        self.msec=0
        self.fresh=False
        self.last_frame=0.


def performance_image(frame):
    if sys.platform != 'win32':
        return frame.toImage()
    image_format = QVideoFrameFormat.imageFormatFromPixelFormat(frame.pixelFormat())
    if image_format == QImage.Format_Invalid:
        # Explicit alternative backends can supply YUV instead of the Windows RGB output.
        return frame.toImage()
    if not frame.map(QVideoFrame.ReadOnly):
        return QImage()
    try:
        # QVideoFrame.toImage() can allocate GPU textures even for CPU-backed RGB.
        # Take ownership of these pixels before Media Foundation recycles the buffer.
        image = QImage(frame.bits(0), frame.width(), frame.height(),
                       frame.bytesPerLine(0), image_format).copy()
    finally:
        frame.unmap()
    fmt = frame.surfaceFormat()
    if fmt.scanLineDirection() == QVideoFrameFormat.BottomToTop:
        image = image.mirrored(False, True)
    angle = fmt.rotation().value
    if angle:
        image = image.transformed(QTransform().rotate(angle))
    return image.mirrored(True, False) if fmt.isMirrored() else image


class VideoDeck(QObject):
    changed=Signal()
    warning=Signal(str)
    action=Signal(str)
    ended=Signal()

    def __init__(self,state,parent):
        super().__init__(parent)
        self.state=Path(state)
        self.idle,self.performance=_Stream(self),_Stream(self)
        self.current=self.idle
        self.portrait=False
        self.low_power=False
        self.upcoming=deque()
        self.enabled=False
        self.live=False
        self.idle.player.setLoops(QMediaPlayer.Infinite)
        for stream in (self.idle,self.performance):
            stream.sink.videoFrameChanged.connect(lambda frame,s=stream:self._frame(s,frame))
            stream.player.errorOccurred.connect(lambda error,detail,s=stream:self._error(s,detail))
        self.performance.player.mediaStatusChanged.connect(self._status)
        self.custom=imported(self.state)
        self.poster=QImage(str(LIBRARY/'idle-poster.jpg'))

    def path(self,key):
        if key in self.custom:
            file=self.custom[key]
            if file.is_file():
                return file
        key={'thumbs':'nod','shrug':'mardy'}.get(key,key)
        return LIBRARY/(key+'.mp4')

    def available(self,key):
        return key in GESTURES and self.path(key).is_file()

    def camera_path(self,key):
        path=self.path(key)
        if self.portrait and path.parent == LIBRARY:
            take = TAKES/(key+'.mp4')
            if key in GESTURES and take.is_file():
                return take
            close = LIBRARY/'portrait'/path.name
            if close.is_file():
                return close
        return path

    def set_portrait(self, enabled):
        if self.portrait == enabled:
            return
        self.portrait=enabled
        if self.enabled:
            self.interrupt()
            self.start()

    def _load(self,stream,key,shot=None):
        path=REACTIONS/(shot+'.mp4') if shot else self.camera_path(key)
        stream.key=key
        stream.meta={}
        if path.parent == LIBRARY/'portrait':
            stream.meta={'portrait':True,'size':[1056,792]}
        if path.parent == TAKES:
            stream.meta={'portrait':True, 'take':key, 'size':[1056,792]}
        if shot:
            stream.meta={'portrait':True, 'shot':shot}
        if path.parent==LIBRARY:
            try:
                stream.meta=json.loads(path.with_suffix('.json').read_text())
            except (ValueError,OSError):
                pass
        stream.fresh=False
        stream.player.setSource(QUrl.fromLocalFile(str(path)))
        stream.player.play()

    def react(self,shot):
        if (not self.enabled or not self.portrait or shot not in SHOTS
                or self.custom.get('idle') or not (REACTIONS/(shot+'.mp4')).is_file()):
            return False
        self._stop_performance()
        self._load(self.performance,'reaction-'+shot,shot)
        return True

    def start(self):
        self.enabled=True
        if self.live:
            self.idle.player.pause()
        elif self.available('idle'):
            if self.idle.player.source()!=QUrl.fromLocalFile(str(self.camera_path('idle'))):
                self._load(self.idle,'idle')
            else:
                self.idle.player.play()

    def pause(self):
        self.enabled=False
        self.interrupt()
        self.idle.player.pause()

    def _stop_performance(self):
        self.upcoming.clear()
        self.performance.key=''
        self.performance.player.stop()
        self.performance.player.setLoops(1)

    def interrupt(self):
        self._stop_performance()
        self._switch(self.idle)
        if self.enabled and not self.live and self.idle.player.source().isValid():
            self.idle.player.play()

    def perform(self,actions):
        if not self.enabled:
            return []
        accepted=[k for k in actions if k!='idle' and self.available(k)]
        if accepted:
            # Hold the last decoded frame until the replacement clip has a frame.
            self._stop_performance()
            self.upcoming.extend(accepted)
            self._next()
        return accepted

    def _next(self):
        if not self.enabled:
            return
        if self.upcoming:
            self._load(self.performance,self.upcoming.popleft())
        else:
            self.performance.key=''
            self._switch(self.idle)
            if not self.live:
                self.idle.player.play()
            self.ended.emit()

    def _switch(self,target):
        if self.current is not target:
            self.current=target
            self.changed.emit()

    def _frame(self,stream,frame):
        if not self.enabled or not frame.isValid() or (stream is self.performance and not stream.key):
            return
        # Drop excess frames before the expensive RGB conversion. Take the first
        # frame of each new performance immediately, including on a slow device.
        now=time.monotonic()
        if self.low_power and stream.fresh and now-stream.last_frame<.060:
            return
        image=performance_image(frame)
        if image.isNull():
            return
        stream.last_frame=now
        stream.image=image
        stream.msec=frame.startTime()/1000 if frame.startTime()>=0 else stream.player.position()
        if stream is self.performance and not stream.fresh:
            self._switch(stream)
            self.action.emit(stream.key)
            self.idle.player.pause()
        stream.fresh=True
        if stream is self.current:
            self.changed.emit()

    def _status(self,status):
        if self.enabled and self.performance.key and status==QMediaPlayer.EndOfMedia:
            key=self.performance.key
            QTimer.singleShot(0,lambda:self._next() if self.performance.key==key and self.performance.player.mediaStatus()==QMediaPlayer.EndOfMedia else None)

    def _error(self,stream,detail):
        if not self.enabled:
            return
        self.warning.emit('Video playback · '+str(detail))
        if stream is self.performance:
            self._next()

    def face_matrix(self):
        stream=self.current
        meta=stream.meta
        frames=meta.get('frames',[])
        if not stream.fresh or not frames:
            return None
        i=min(len(frames)-1,max(0,round(stream.msec*meta['fps']/1000)))
        m=frames[i]
        return QTransform(m[0],m[3],m[1],m[4],m[2],m[5]) if m else None

    def paint(self,p,target):
        image=self.current.image
        if image.isNull():
            image=self.poster
        if image.isNull():
            return False
        p.drawImage(target,image)
        return True
