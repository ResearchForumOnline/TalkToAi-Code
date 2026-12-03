"""On-demand startup for a local ComfyUI installation selected by the user."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time


_lock = threading.Lock()
_process = None


def config_path(state):
    return Path(state) / 'media' / 'runtime.json'


def _paths(values):
    keys = ('python', 'main', 'directory')
    if not isinstance(values, dict) or not all(isinstance(values.get(k), str) and values[k].strip() for k in keys):
        raise ValueError('Choose all three paths in Local media settings.')
    program, main, directory = (Path(values[k]).expanduser().resolve() for k in keys)
    if not program.is_file() or not main.is_file() or main.name != 'main.py' or not directory.is_dir():
        raise ValueError('Choose the ComfyUI Python program, its main.py and an existing data folder in Local media settings.')
    return program, main, directory


def ensure_running(state, cancel, emit, request_json):
    path = config_path(state)
    if not path.is_file():
        return
    values = json.loads(path.read_text(encoding='utf-8'))
    if not values:
        return
    with _lock:
        try:
            request_json('/system_stats')
            return
        except ConnectionError:
            pass
        global _process
        if _process is None or _process.poll() is not None:
            program, main, directory = _paths(values)
            args = [str(program), str(main), '--listen', '127.0.0.1', '--port', '8188',
                    '--base-directory', str(directory), '--disable-auto-launch']
            if cancel.is_set():
                raise InterruptedError('Local media generation stopped.')
            log_path = directory / 'talktoai-comfy.log'
            environment = os.environ.copy()
            for key, folder in [('HF_HOME', 'huggingface'), ('TORCH_HOME', 'torch'), ('XDG_CACHE_HOME', 'xdg')]:
                environment.setdefault(key, str(directory / 'cache' / folder))
            with log_path.open('wb') as log:
                _process = subprocess.Popen(args, cwd=main.parent, stdin=subprocess.DEVNULL, stdout=log,
                                            stderr=subprocess.STDOUT, env=environment,
                                            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        process = _process
    emit('status', 'Starting ComfyUI on this computer…')
    deadline = time.monotonic() + 150
    while not cancel.wait(.5):
        try:
            request_json('/system_stats')
            return
        except ConnectionError:
            if process.poll() is not None or time.monotonic() >= deadline:
                log = Path(values['directory']) / 'talktoai-comfy.log'
                raise ConnectionError(f'ComfyUI did not start. Its startup log is at {log}.') from None
    raise InterruptedError('Local media generation stopped.')


def choose_runtime(parent, state):
    from PySide6.QtCore import QIODevice, QSaveFile
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                                   QLineEdit, QMessageBox, QPushButton, QVBoxLayout)
    dialog = QDialog(parent)
    dialog.setWindowTitle('Local media settings')
    layout = QVBoxLayout(dialog)
    text = QLabel('Start your ComfyUI installation when you ask for an image or video. '
                  'If you already run ComfyUI on port 8188, leave these fields empty.')
    text.setWordWrap(True)
    layout.addWidget(text)
    path = config_path(state)
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    form = QFormLayout()
    layout.addLayout(form)
    edits = {}
    for key, title in [('python','ComfyUI Python'), ('main','ComfyUI main.py'), ('directory','Folder containing models')]:
        field = QLineEdit(saved.get(key, ''))
        edits[key] = field
        row = QHBoxLayout()
        row.addWidget(field)
        browse = QPushButton('Browse…')
        def select(_checked=False, field=field, key=key, title=title):
            if key == 'directory':
                value = QFileDialog.getExistingDirectory(dialog, title, field.text())
            else:
                value, _ = QFileDialog.getOpenFileName(dialog, title, field.text())
            if value:
                field.setText(value)
        browse.clicked.connect(select)
        row.addWidget(browse)
        form.addRow(title, row)
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    def save():
        values = {k:v.text().strip() for k,v in edits.items()}
        try:
            if any(values.values()):
                _paths(values)
            else:
                values = {}
            path.parent.mkdir(parents=True, exist_ok=True)
            file = QSaveFile(str(path))
            data = json.dumps(values, ensure_ascii=False).encode('utf-8')
            if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
                raise OSError('Could not save the local media settings.')
        except (ValueError, OSError) as exc:
            QMessageBox.warning(dialog, 'Local media settings', str(exc))
            return
        dialog.accept()
    buttons.accepted.connect(save)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(590, dialog.sizeHint().height())
    dialog.exec()
