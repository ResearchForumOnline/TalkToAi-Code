"""Model selection and repair in the shared Chat and Code model library."""
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QPlainTextEdit

from media_models import PRESETS, preferences
from media_setup import health_report, library_directory, setup, use_custom_workflow
from model_library import format_size


RECOMMENDED = ('lightning', 'wan', 'kokoro', 'whisper-small')
KINDS = {'image':'Images', 'video':'Video', 'speech':'Read aloud', 'dictation':'Dictation'}


class MediaPanel:
    def __init__(self, dialog, page, state):
        self.dialog = dialog
        self.state = Path(state)
        self.controls = []
        self.changed = False
        form = QFormLayout()
        page.addLayout(form)
        self.folder = QLineEdit(str(library_directory(state, dialog.root / 'Media')))
        self.folder.setAccessibleName('Media model folder')
        browse = QPushButton('Choose folder…')
        browse.clicked.connect(self.choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)
        form.addRow('Model drive or folder', folder_row)
        self.model = QComboBox()
        for key, preset in PRESETS.items():
            self.model.addItem(f'{KINDS[preset.kind]} · {preset.name}', key)
        form.addRow('Model', self.model)
        self.accent = QComboBox()
        self.accent.addItem('Heart · American English', 'us')
        self.accent.addItem('Emma · British English', 'gb')
        self.accent.setCurrentIndex(int(preferences(state).get('accent') == 'gb'))
        form.addRow('Kokoro voice', self.accent)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        page.addWidget(self.detail)
        use = QPushButton('Install and use selected model')
        use.clicked.connect(lambda: self.run_setup((self.model.currentData(),)))
        recommended = QPushButton('Set up recommended models')
        recommended.setToolTip('Install SDXL Lightning, Wan video, Kokoro speech and Whisper Small English.')
        recommended.clicked.connect(lambda: self.run_setup(RECOMMENDED))
        actions = QHBoxLayout()
        actions.addWidget(recommended)
        actions.addWidget(use)
        page.addLayout(actions)
        self.summary = QLabel('Recommended for 8 GB graphics memory. Downloads resume in your chosen folder and existing files are verified.')
        self.summary.setWordWrap(True)
        page.addWidget(self.summary)
        row = QHBoxLayout()
        inspect = QPushButton('Check selected model')
        inspect.clicked.connect(self.inspect)
        repair = QPushButton('Repair selected model')
        repair.clicked.connect(lambda: self.run_setup((self.model.currentData(),)))
        row.addWidget(inspect)
        row.addWidget(repair)
        self.probe = QPushButton('Test local engine')
        self.probe.setToolTip('Start or reuse your configured ComfyUI server and check this preset without rendering.')
        self.probe.clicked.connect(self.check_engine)
        row.addWidget(self.probe)
        self.custom = QPushButton('Use saved workflow')
        self.custom.clicked.connect(self.select_custom)
        row.addWidget(self.custom)
        page.addLayout(row)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName('Media setup results')
        self.report.setPlaceholderText('Setup and file checks appear here.')
        page.addWidget(self.report, 1)
        self.controls = [self.folder, browse, self.model, self.accent, use, recommended, inspect, repair, self.probe, self.custom]
        self.model.currentIndexChanged.connect(self.describe)
        self.describe()

    def describe(self):
        key = self.model.currentData()
        preset = PRESETS[key]
        self.detail.setText(f'{preset.description} Model files total {format_size(preset.size)}.')
        self.accent.setEnabled(key == 'kokoro' and self.dialog.cancel is None)
        self.probe.setVisible(preset.kind in ('image', 'video'))
        self.custom.setVisible(preset.kind in ('image', 'video') and
                               (self.state / 'media' / f'{preset.kind}.workflow.json').is_file())

    def check_engine(self):
        from media_generation import check_local_engine
        key = self.model.currentData()
        self.report.clear()

        def work(cancel, notify):
            try:
                report = check_local_engine(key, self.state, cancel, lambda _, message: notify(message, 0, 0))
            except InterruptedError:
                return ('status', 'Local engine check stopped.')
            return ('media', 'ComfyUI found the preset and its required nodes.', report, False)

        self.dialog._start('Checking the configured local ComfyUI server…', work)

    def select_custom(self):
        kind = PRESETS[self.model.currentData()].kind
        try:
            use_custom_workflow(self.state, kind)
            self.dialog._set_status(f'Using the saved {kind} workflow.')
        except (OSError, ValueError) as exc:
            self.dialog._set_status(str(exc), error=True)

    def set_running(self, running):
        for control in self.controls:
            control.setEnabled(not running)
        self.describe()

    def choose_folder(self):
        location = QFileDialog.getExistingDirectory(self.dialog, 'Choose a folder for media models and runtimes', self.folder.text())
        if location:
            self.folder.setText(location)

    def directory(self):
        text = self.folder.text().strip()
        if not text or not Path(text).expanduser().is_absolute():
            self.dialog._set_status('Choose a full path on the drive where you want to keep the media models.', error=True)
            return None
        return Path(text).expanduser().resolve()

    def setup_calls(self):
        from voice_engines import settings
        config = settings(self.state)
        has_recognizer = any(Path(config.get(key) or '.').is_file() for key in ('whisper_cli','whisper_python'))
        has_model = Path(config.get('whisper_model') or '.').is_file()
        multilingual = has_recognizer and has_model and '.en' not in Path(config['whisper_model']).name.lower()
        keys = ('kokoro',) if multilingual else ('kokoro', 'whisper-call')
        self.run_setup(keys, for_calls=True)

    def setup_person_video(self):
        from person_video_models import setup
        root=self.directory()
        if root:
            def install(cancel,notify):
                location=setup(self.state,root,cancel,notify)
                return ('media','Local MuseTalk ready in AI Person.',str(location),True)
            self.dialog._start('Setting up local video · about 3.9 GB of model weights…',install)

    def run_setup(self, keys, *, for_calls=False):
        root = self.directory()
        if not root:
            return
        accent = self.accent.currentData()
        def work(cancel, notify):
            outcomes = []
            for key in keys:
                if for_calls:
                    paths = setup(self.state, root, key, cancel, notify, accent=accent, for_calls=True)
                else:
                    paths = setup(self.state, root, key, cancel, notify, accent=accent)
                outcomes.extend([PRESETS[key].name] + [str(path) for path in paths])
            if for_calls and 'whisper-call' in keys:
                from media_setup import setup_stream_dictation
                try:
                    model = setup_stream_dictation(self.state, root, cancel, notify)
                except (OSError, RuntimeError) as exc:
                    if cancel.is_set():
                        raise
                    outcomes.append('Using Whisper for calls. Live captions could not be installed. '+str(exc))
                else:
                    outcomes.append('English live captions · '+str(model))
            return ('media', 'Ready in Chat and Code.', '\n'.join(outcomes), True)
        self.dialog._start('Setting up media models…', work)

    def inspect(self):
        root = self.directory()
        if not root:
            return
        key = self.model.currentData()
        def work(cancel, notify):
            notify('Checking the selected model against its published checksums…', 0, 0)
            report = health_report(self.state, root, [key], cancel, deep=True)
            lines = [f'{name} · {status}' for name, status in report['models'][key].items()]
            lines.extend(report['issues'])
            summary = 'Setup needs attention.' if report['issues'] else 'Model files verified.'
            return ('media', summary, '\n'.join(lines), False)
        self.dialog._start('Checking local files…', work)
