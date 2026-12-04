"""Shared call controls for AI Person, Chat and Code."""
import math
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar, QToolButton, QPushButton


class CallBar(QFrame):
    toggle = Signal()
    configure = Signal()

    def __init__(self, parent=None, *, title='Voice mode'):
        super().__init__(parent)
        self.title = title
        self.call = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(7)
        self.button = QPushButton('☎  '+title)
        self.button.setAccessibleName(title)
        self.button.setToolTip('Start a hands-free conversation. Pause after speaking to send your turn.')
        self.button.setObjectName('accent')
        self.button.clicked.connect(self.toggle)
        layout.addWidget(self.button)
        self.mic = QPushButton('Mute mic')
        self.mic.setCheckable(True)
        self.mic.toggled.connect(lambda value: self.call.set_muted(value) if self.call and self.call.active else None)
        layout.addWidget(self.mic)
        self.meter = QProgressBar()
        self.meter.setAccessibleName('Microphone input level')
        self.meter.setRange(0, 60)
        self.meter.setTextVisible(False)
        self.meter.setFixedSize(52, 8)
        layout.addWidget(self.meter)
        self.interrupt = QPushButton('Interrupt')
        self.interrupt.clicked.connect(lambda: self.call.interrupt() if self.call else None)
        layout.addWidget(self.interrupt)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setAccessibleName('Call status')
        layout.addWidget(self.status, 1)
        self.options = QToolButton()
        self.options.setText('Call options')
        self.options.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.options)
        self.headset = menu.addAction('Hands-free interruption · say “Stop Zero”, then speak')
        self.headset.setCheckable(True)
        self.headset.toggled.connect(self._headphones)
        voice = menu.addMenu('Speaking voice')
        self.voices = QActionGroup(self)
        choices = [('Automatic for this computer','auto'), ('Natural · installed voice model','natural')]
        if title == 'Call Zero':
            choices.extend([('Fable · British male','bm_fable'), ('George · British male','bm_george'),
                            ('Lewis · British male','bm_lewis')])
        for name, key in [*choices, ('Fast · device voice','fast')]:
            action = voice.addAction(name)
            action.setCheckable(True)
            action.setData(key)
            self.voices.addAction(action)
            action.setChecked(key=='auto')
        self.voices.triggered.connect(self._voice)
        menu.addAction('Set up local voice and microphone models…', self.configure)
        self.options.setMenu(menu)
        layout.addWidget(self.options)
        self.show_state('idle', '')

    def bind(self, call):
        self.call = call
        call.changed.connect(self.show_state)
        call.micChanged.connect(self._microphone)
        call.capture.levelChanged.connect(self._level)
        call.headphones = self.headset.isChecked()
        call.output.preference = self.voices.checkedAction().data()

    def _voice(self, action):
        if self.call:
            self.call.output.preference = action.data()
            if self.call.active:
                self.call.interrupt()
                self.call.output.warm()

    def _headphones(self, value):
        if self.call:
            self.call.headphones = value
            if value:
                self.call.listen()
            elif self.call.responding and self.call.capture.phase == 'recording':
                self.call.capture.stop('')

    def _microphone(self, live):
        self.meter.setVisible(live)
        if not live:
            self.meter.setValue(0)
        elif self.call.capture.microphone is not None:
            self.meter.setToolTip(self.call.capture.microphone.device.description())
        self.mic.setText('●  Mic on' if live else 'Unmute mic' if self.mic.isChecked() else 'Mute mic')
        self.mic.setToolTip('Mute the live microphone' if live else 'Toggle microphone mute')

    def _level(self, rms):
        self.meter.setValue(max(0, min(60, round(60 + 20 * math.log10(max(rms, .000001))))))

    def show_state(self, phase, label):
        active = bool(self.call and self.call.active)
        self.button.setText('End call' if active else '☎  '+self.title)
        self.button.setAccessibleName('End call' if active else self.title)
        self.mic.setVisible(active)
        if not active:
            self.meter.hide()
        self.interrupt.setVisible(active)
        self.interrupt.setEnabled(bool(active and self.call.responding))
        self.status.setText(label)
        if not active:
            self.mic.setChecked(False)
        self.button.setStyleSheet('background:#672f37;color:white;border:1px solid #ab6166;' if active else '')
