"""Per-user native speech tools and an asynchronous Piper reader."""
import json
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QSaveFile, QIODevice, QTemporaryDir, QUrl, Signal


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
            configure(state, values)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(dialog, 'Local voice settings', str(exc))
            return
        dialog.accept()
    buttons.accepted.connect(save)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(590, dialog.sizeHint().height())
    return dialog.exec()


class PiperSpeaker(QObject):
    """Give the voice controller the same completion signals as a system speech engine."""
    stateChanged = Signal(object)

    def __init__(self, executable, model, parent):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        super().__init__(parent)
        self.executable, self.model = str(executable), str(model)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.errorOccurred.connect(lambda *_: self._finish(False))
        self.process = QProcess(self)
        self.process.finished.connect(self._generated)
        self.process.errorOccurred.connect(lambda *_: self._finish(False))
        self.folder = None
        self.active = False

    def say(self, text):
        self.stop()
        self.folder = QTemporaryDir()
        if not self.folder.isValid():
            raise OSError('A temporary folder for the spoken reply is unavailable.')
        self.active = True
        self.process.start(self.executable, ['--model', self.model, '--output-file', self.folder.filePath('reply.wav')])
        self.process.write((text + '\n').encode('utf-8'))
        self.process.closeWriteChannel()

    def _generated(self, code, _status):
        if not self.active:
            return
        file = Path(self.folder.filePath('reply.wav'))
        if code or not file.is_file() or file.stat().st_size <= 44:
            self._finish(False)
            return
        self.player.setSource(QUrl.fromLocalFile(str(file)))
        self.player.play()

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
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.player.stop()
        self.player.setSource(QUrl())
        self.folder = None


def piper_speaker(parent):
    config = settings(parent.state_dir)
    model = os.environ.get('TALKTOAI_PIPER_VOICE') or config.get('piper_voice')
    if not model:
        return None
    program = os.environ.get('TALKTOAI_PIPER_CLI') or config.get('piper_cli') or shutil.which('piper')
    if not program or not Path(program).is_file() or not Path(model).is_file() or not Path(str(model)+'.json').is_file():
        raise ValueError('Open Local voice settings and choose the Piper program, .onnx voice and matching .onnx.json sidecar.')
    return PiperSpeaker(program, model, parent)
