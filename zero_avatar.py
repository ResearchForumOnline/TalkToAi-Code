"""Local artwork and live status for Agent Zero."""

from pathlib import Path
import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from activity_bar import describe_tool


ASSETS = Path(__file__).resolve().parent / 'assets' / 'zero-avatar'
STATES = ('idle','waking','connecting','working','typing','waiting','making','complete')
BUILD_TOOLS = {
    'write_file', 'write_file_checked', 'edit_file', 'apply_patch', 'build_native',
    'blender_scene', 'create_project', 'generate_image', 'generate_video',
}


class AvatarPortrait(QWidget):
    """Use the same gaze and breathing controller as the call window."""

    ended = Signal()

    def __init__(self, assets, parent=None):
        super().__init__(parent)
        self.setFixedSize(150, 132)
        self.setAccessibleName('ZERO portrait')
        self.assets = assets
        self.still = QImage(str(assets / 'still.jpg'))
        self.faceless = False
        self.rigs = {}
        self.ready = (assets / 'facial-materials' / '1.jpg').is_file()
        self.state = ''
        self.started = 0.
        self.motion = True
        self.timer = QTimer(self, interval=67)
        self.timer.timeout.connect(self.advance)

    def set_faceless(self, enabled):
        self.faceless = bool(enabled)
        self.sync_playback()
        self.update()

    def play(self, state):
        if state != self.state:
            self.state = state
            self.started = time.monotonic()
        self.sync_playback()
        self.update()

    def set_motion(self, enabled):
        self.motion = enabled
        self.sync_playback()
        self.update()

    def sync_playback(self):
        if self.ready and self.motion and self.isVisible() and not self.window().isMinimized():
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_playback()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def advance(self):
        if self.window().isMinimized():
            self.timer.stop()
            return
        duration = {'waking':1.1,'complete':2.2}.get(self.state)
        if duration and time.monotonic()-self.started > duration:
            self.ended.emit()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        bounds = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(bounds, 10, 10)
        painter.setClipPath(shape)
        painter.fillRect(bounds, QColor('#080911'))
        from live_portrait import Portrait, LiveSpeech
        from math import sin,pi
        now = time.monotonic()
        elapsed = now-self.started if self.motion else 0.
        picture = QImage()
        if self.ready:
            if self.faceless not in self.rigs:
                self.rigs[self.faceless] = Portrait(None if self.faceless else LiveSpeech(),self.faceless)
            rig = self.rigs[self.faceless]
            phase = 'thinking' if self.state in ('working','making','typing') else 'ready'
            pose = list(rig.motion.sample(now,phase)) if self.motion else [0.]*14
            if self.state in ('waking','complete') and elapsed<1.:
                pose[1] -= .094*sin(pi*elapsed)**2
                pose[13] += .5*sin(pi*elapsed)**2
            picture = rig.render(pose,now)
        if self.faceless:
            from faceless_portrait import camera,artwork
            camera(painter,bounds,artwork() if picture.isNull() else picture,elapsed,0.,self.motion,True)
        elif not picture.isNull():
            w = bounds.height()*picture.width()/picture.height()
            painter.drawImage(QRectF((bounds.width()-w)/2,0,w,bounds.height()),picture)
        else:
            painter.drawImage(QRectF(9,0,132,132),self.still)
            if self.ready and self.motion:
                painter.fillRect(bounds,QColor(112,142,255,int(9+8*sin(elapsed*3))))
        shade = QLinearGradient(0, 0, self.width(), 0)
        shade.setColorAt(0, QColor('#080911'))
        shade.setColorAt(.16, QColor(8, 9, 17, 0))
        shade.setColorAt(.84, QColor(8, 9, 17, 0))
        shade.setColorAt(1, QColor('#080911'))
        painter.fillRect(bounds, shade)


class ZeroAvatar(QFrame):
    motion_changed = Signal(bool)

    def __init__(self, parent=None, *, motion=True, assets=ASSETS):
        super().__init__(parent)
        self.setObjectName('zeroAvatar')
        self.setAccessibleName('Agent Zero live status')
        self.setStyleSheet('''
            QFrame#zeroAvatar {border:1px solid #38425f; border-radius:13px;
              background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #16172b, stop:.6 #111525, stop:1 #090a12);}
            QFrame#zeroAvatar QLabel {background:transparent; border:0;}
            QFrame#zeroAvatar QPushButton {background:#1b2133; border:1px solid #434b66;
              color:#e0e5f5; border-radius:7px; padding:5px 9px;}
            QFrame#zeroAvatar QPushButton:hover {background:#29314a;}
        ''')
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 5, 15, 5)
        row.setSpacing(18)
        self.portrait = AvatarPortrait(assets, self)
        self.portrait.ended.connect(self.next_state)
        row.addWidget(self.portrait)
        copy = QVBoxLayout()
        copy.setContentsMargins(0, 6, 0, 6)
        copy.setSpacing(5)
        copy.addStretch()
        self.title = QLabel('Agent Zero')
        self.title.setStyleSheet('color:#f2effa; font-size:24px; font-weight:700;')
        copy.addWidget(self.title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setStyleSheet('color:#c3ccff; font-size:13px; font-weight:600;')
        copy.addWidget(self.status)
        copy.addStretch()
        row.addLayout(copy, 1)
        self.motion_button = QPushButton()
        self.motion_button.clicked.connect(self.toggle_motion)
        row.addWidget(self.motion_button, 0, Qt.AlignVCenter)
        self.state = 'idle'
        self.label = 'Ready to help'
        self.run_failed = False
        self.after_wake = 'connecting'
        self.set_motion(motion)
        self.display('idle', self.label)

    def set_agent_name(self, name):
        self.title.setText(name)
        self.setAccessibleName(name + ' live status')

    def set_motion(self, enabled):
        self.portrait.set_motion(enabled)
        self.motion_button.setText('Pause motion' if enabled else 'Enable motion')
        if not enabled and self.state in ('waking', 'complete'):
            self.next_state()

    def toggle_motion(self):
        enabled = not self.portrait.motion
        self.set_motion(enabled)
        self.motion_changed.emit(enabled)

    def display(self, state, label):
        self.state, self.label = state, label
        self.status.setText(label)
        self.portrait.play(state)
        if state in ('waking', 'complete') and (not self.portrait.motion or not self.portrait.ready):
            self.next_state()

    def next_state(self):
        if self.state == 'waking':
            self.display(self.after_wake, self.label)
        elif self.state == 'complete':
            self.display('idle', self.label)

    def begin(self, kind):
        self.run_failed = False
        self.after_wake = 'working' if kind in ('local', 'media', 'tuning') else 'connecting'
        label = {'local': 'Running a local program', 'media': 'Creating media',
                 'tuning': 'Checking model performance'}.get(kind, 'Connecting to the selected model')
        self.display('waking', label)

    def event_received(self, kind, data):
        if kind == 'error':
            self.run_failed = True
            self.display('idle', 'This run needs attention')
        if self.run_failed:
            return
        if kind == 'route':
            self.display('working', 'Waiting for the model')
        elif kind == 'delta':
            if data and self.state != 'typing':
                self.display('typing', 'Writing a reply')
        elif kind == 'discard_partial':
            self.display('working', 'Waiting for the model')
        elif kind == 'tool' and isinstance(data, dict):
            name = data.get('name')
            label = 'Waiting for a project reviewer' if name == 'delegate_review' else describe_tool(name, data.get('args'))
            self.display('making' if name in BUILD_TOOLS else 'waiting', label)
        elif kind == 'result':
            self.display('working', 'Tool result received')
        elif kind == 'local_scene_fallback':
            self.display('making', 'Building the scene locally')

    def progress(self, elapsed, step):
        pieces = [self.label]
        if step:
            pieces.append(f'Step {step}')
        pieces.append(f'{elapsed // 60}m {elapsed % 60:02d}s' if elapsed >= 60 else f'{elapsed}s')
        text = '  ·  '.join(pieces)
        if self.status.text() != text:
            self.status.setText(text)

    def finish(self, outcome):
        if self.run_failed:
            outcome = 'This run needs attention'
        self.display('complete' if outcome in ('Reply complete', 'Task complete') else 'idle', outcome)
