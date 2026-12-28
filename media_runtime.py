"""On-demand startup for a local ComfyUI installation selected by the user."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time


_lock = threading.Lock()
_process = None
_process_log = None
# Loading the CUDA libraries and native nodes can take several minutes on a
# cold machine. Bound the wait, not the lifetime of a shared ComfyUI server.
_STARTUP_LIMIT = 360
_STATUS_INTERVAL = 15


class ComfyStartupTimeout(TimeoutError):
    """ComfyUI might still become ready. No generation has been submitted."""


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


def _ready(request_json):
    stats = request_json('/system_stats')
    if not isinstance(stats.get('system'), dict) or not isinstance(stats.get('devices'), list):
        raise ValueError('Port 8188 did not return ComfyUI system information. Check which app is using the port.')


def _startup_hint(log_path):
    """Only show known messages. The log may contain private paths or arbitrary node output."""
    try:
        with log_path.open('rb') as handle:
            handle.seek(max(0, handle.seek(0, os.SEEK_END) - 8192))
            tail = handle.read(8192).lower()
    except OSError:
        return ''
    if any(term in tail for term in (b'address already in use', b'winerror 10048', b'errno 10048')):
        return ' Another process is using port 8188.'
    if b'modulenotfounderror' in tail or b'importerror' in tail:
        return ' A dependency failed to load. Check the selected ComfyUI Python environment.'
    if b'out of memory' in tail or b'outofmemoryerror' in tail:
        return ' ComfyUI ran out of memory. Free up memory before retrying.'
    return ''


def ensure_running(state, cancel, emit, request_json):
    global _process, _process_log
    if cancel.is_set():
        raise InterruptedError('Local media generation stopped.')
    path = config_path(state)
    if not path.is_file():
        return
    values = json.loads(path.read_text(encoding='utf-8'))
    if not values:
        return
    with _lock:
        try:
            _ready(request_json)
            return
        except ConnectionError:
            pass
        except ComfyStartupTimeout:
            # An existing server accepted the connection. Do not launch a
            # competing copy or truncate its log just because it is busy.
            if _process is None or _process.poll() is not None:
                raise
        if _process is None or _process.poll() is not None:
            program, main, directory = _paths(values)
            args = [str(program), str(main), '--listen', '127.0.0.1', '--port', '8188',
                    '--base-directory', str(directory), '--disable-auto-launch']
            if values.get('cpu') is True:
                args.append('--cpu')
            if cancel.is_set():
                raise InterruptedError('Local media generation stopped.')
            log_path = directory / 'talktoai-comfy.log'
            from media_setup import environment
            with log_path.open('wb') as log:
                _process = subprocess.Popen(args, cwd=main.parent, stdin=subprocess.DEVNULL, stdout=log,
                                            stderr=subprocess.STDOUT, env=environment(directory),
                                            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            _process_log = log_path
        process, log_path = _process, _process_log
    emit('status', 'Starting local ComfyUI. The first start can take several minutes…')
    started = time.monotonic()
    next_status = _STATUS_INTERVAL
    while not cancel.wait(.5):
        try:
            _ready(request_json)
            return
        except (ConnectionError, ComfyStartupTimeout):
            if cancel.is_set():
                break
            elapsed = int(time.monotonic() - started)
            code = process.poll()
            if code is not None:
                raise ConnectionError(
                    f'ComfyUI exited during startup (code {code}).{_startup_hint(log_path)} '
                    f'Startup log: {log_path}'
                ) from None
            if elapsed >= _STARTUP_LIMIT:
                raise ComfyStartupTimeout(
                    f'ComfyUI is still running but did not respond within {elapsed} seconds. '
                    f'No job was sent. Retry once it is ready. Startup log: {log_path}'
                ) from None
            if elapsed >= next_status:
                emit('status', f'Waiting for local ComfyUI · {elapsed} seconds. Stop cancels this request.')
                next_status = elapsed + _STATUS_INTERVAL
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
