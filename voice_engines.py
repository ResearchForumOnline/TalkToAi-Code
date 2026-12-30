"""Per-user native speech tools and an asynchronous Piper reader."""
import json
import os
import shutil
import threading
import wave
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QSaveFile, QIODevice, QTemporaryDir, QTimer, QUrl, Signal, Slot, Qt


def settings_path(state):
    return Path(state) / 'voice' / 'engines.json'


def settings(state):
    try:
        data = json.loads(settings_path(state).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def configure(state, values):
    path = settings_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    raw = json.dumps(values, ensure_ascii=False, indent=2).encode('utf-8')
    if not file.open(QIODevice.WriteOnly) or file.write(raw) != len(raw) or not file.commit():
        raise OSError('The local voice settings could not be saved.')


def choose_engines(parent, state):
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                                   QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout)
    dialog = QDialog(parent)
    dialog.setWindowTitle('Local voice settings')
    layout = QVBoxLayout(dialog)
    help_text = QLabel('Choose a Piper voice for Read aloud or a Whisper model for dictation. '
                       'Leave a pair empty to use your system defaults.')
    help_text.setWordWrap(True)
    layout.addWidget(help_text)
    form = QFormLayout()
    layout.addLayout(form)
    existing = settings(state)
    edits = {}
    for key, label, pattern in [('piper_cli','Piper program','Programs (*)'), ('piper_voice','Piper voice','ONNX voices (*.onnx)'),
                                ('whisper_cli','Whisper program','Programs (*)'), ('whisper_model','Whisper model','GGML models (*.bin)')]:
        edit = QLineEdit(existing.get(key, ''))
        edits[key] = edit
        row = QHBoxLayout()
        row.addWidget(edit)
        button = QPushButton('Browse…')
        def browse(_checked=False, field=edit, title=label, files=pattern):
            path, _ = QFileDialog.getOpenFileName(dialog, title, field.text(), files)
            if path:
                field.setText(path)
        button.clicked.connect(browse)
        row.addWidget(button)
        form.addRow(label, row)
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    def save():
        values = {key: edit.text().strip() for key, edit in edits.items() if edit.text().strip()}
        try:
            for key, path in values.items():
                if not Path(path).is_file():
                    raise ValueError('Choose an existing file for ' + key.replace('_', ' ') + '.')
            if 'piper_voice' in values and not Path(values['piper_voice']+'.json').is_file():
                raise ValueError('Place the matching .onnx.json file beside the Piper voice.')
            updated = dict(existing)
            for key, edit in edits.items():
                if key in values:
                    updated[key] = values[key]
                else:
                    updated.pop(key, None)
            if any(values.get(key) != existing.get(key) for key in ('piper_cli', 'piper_voice')):
                updated['reader'] = 'piper'
            if values.get('whisper_cli') != existing.get('whisper_cli'):
                updated.pop('whisper_python', None)
            configure(state, updated)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(dialog, 'Local voice settings', str(exc))
            return
        dialog.accept()
    buttons.accepted.connect(save)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(590, dialog.sizeHint().height())
    return dialog.exec()


class WavePlayer(QObject):
    """Play a local WAV and notify the face when sound actually starts."""
    stateChanged = Signal(object)
    nativeFinished = Signal(int, bool)
    nativeStarting = Signal(int)
    playbackStarted = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.track = None
        self.native_playback = None
        self.playback_id = 0
        self.player = None
        if os.name == 'nt':
            # The Windows playback worker never owns the face or Qt timers.
            # Queue both signals on this object's thread in the order emitted.
            self.nativeFinished.connect(self._native_finished, Qt.QueuedConnection)
            self.nativeStarting.connect(self._announce, Qt.QueuedConnection)
        else:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.player.mediaStatusChanged.connect(self._media_status)
            self.player.playbackStateChanged.connect(self._player_state)
            self.player.errorOccurred.connect(lambda *_: self._finish(False))
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._finish(False))
        self.active = False

    def play_file(self, file, track=None):
        if self.native_playback is not None:
            WavePlayer.stop(self)
        self.active = True
        self.track = track
        try:
            with wave.open(str(file)) as recording:
                duration = recording.getnframes() / recording.getframerate()
            if duration <= 0:
                raise ValueError('Empty speech audio.')
            self.deadline.start(round(1000 * duration) + 15000)
            if self.player is None:
                self._play_windows(file.read_bytes())
            else:
                self.player.setSource(QUrl.fromLocalFile(str(file)))
                self.player.play()
        except (OSError, EOFError, ValueError, wave.Error):
            self._finish(False)

    def _player_state(self, state):
        if state.name == 'PlayingState':
            self._announce(self.playback_id)

    @Slot(int)
    def _announce(self, playback_id):
        if self.active and playback_id == self.playback_id and self.track is not None:
            track, self.track = self.track, None
            self.playbackStarted.emit(track)

    def _play_windows(self, recording):
        from windows_pcm import play as play_pcm
        current = self.playback_id
        stopped = self.native_playback = threading.Event()
        def play():
            try:
                success = play_pcm(recording, stopped, lambda: self.nativeStarting.emit(current))
            except (RuntimeError, OSError, ValueError, EOFError, wave.Error):
                success = False
            if not stopped.is_set():
                try:
                    self.nativeFinished.emit(current, success)
                except RuntimeError:
                    pass  # The application closed during playback.
        threading.Thread(target=play, daemon=True).start()

    @Slot(int, bool)
    def _native_finished(self, playback_id, success):
        if self.active and self.playback_id == playback_id:
            self.native_playback = None
            self._finish(success)

    def _media_status(self, status):
        if status.name == 'EndOfMedia':
            self._finish(True)

    def _finish(self, success):
        from PySide6.QtTextToSpeech import QTextToSpeech
        if self.active:
            self.stop()
            self.stateChanged.emit(QTextToSpeech.State.Ready if success else QTextToSpeech.State.Error)

    def stop(self):
        self.active = False
        self.track = None
        self.playback_id += 1
        self.deadline.stop()
        if self.native_playback is not None:
            self.native_playback.set()
            self.native_playback = None
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())


class PiperSpeaker(WavePlayer):
    def __init__(self, executable, model, parent, *, kokoro_voice=None):
        super().__init__(parent)
        self.executable, self.model = str(executable), str(model)
        self.kokoro_voice = kokoro_voice
        self.process = QProcess(self)
        self.process.finished.connect(self._generated)
        self.process.errorOccurred.connect(lambda *_: self._finish(False))
        self.folder = None

    def say(self, text):
        self.stop()
        self.folder = QTemporaryDir()
        if not self.folder.isValid():
            raise OSError('A temporary folder for the spoken reply is unavailable.')
        self.active = True
        self.deadline.start(max(60000, min(300000, len(text) * 100)))
        output = self.folder.filePath('reply.wav')
        if self.kokoro_voice:
            worker = Path(__file__).resolve().parent / 'scripts' / 'media-voice-worker.py'
            arguments = [str(worker), 'speak', self.model, self.kokoro_voice, output]
        else:
            arguments = ['--model', self.model, '--output-file', output]
        self.process.start(self.executable, arguments)
        self.process.write((text + '\n').encode('utf-8'))
        self.process.closeWriteChannel()

    def _generated(self, code, _status):
        if not self.active:
            return
        file = Path(self.folder.filePath('reply.wav'))
        if code or not file.is_file():
            self._finish(False)
            return
        self.play_file(file)

    def stop(self):
        super().stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.folder = None


def piper_speaker(parent):
    config = settings(parent.state_dir)
    if config.get('reader') == 'kokoro' and not os.environ.get('TALKTOAI_PIPER_VOICE'):
        paths = [config.get(key, '') for key in ('kokoro_python', 'kokoro_model', 'kokoro_voice')]
        if not all(isinstance(value, str) and Path(value).is_file() for value in paths):
            raise ValueError('Open Models → Media and choose Repair selected model for Kokoro.')
        return PiperSpeaker(paths[0], paths[1], parent, kokoro_voice=paths[2])
    model = os.environ.get('TALKTOAI_PIPER_VOICE') or config.get('piper_voice')
    if not model:
        return None
    program = os.environ.get('TALKTOAI_PIPER_CLI') or config.get('piper_cli') or shutil.which('piper')
    if not program or not Path(program).is_file() or not Path(model).is_file() or not Path(str(model)+'.json').is_file():
        raise ValueError('Open Local voice settings and choose the Piper program, .onnx voice and matching .onnx.json sidecar.')
    return PiperSpeaker(program, model, parent)
