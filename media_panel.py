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
        self.custom = QPushButton('Use saved workflow')
        self.custom.clicked.connect(self.select_custom)
        row.addWidget(self.custom)
        page.addLayout(row)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName('Media setup results')
        self.report.setPlaceholderText('Setup and file checks appear here.')
        page.addWidget(self.report, 1)
        self.controls = [self.folder, browse, self.model, self.accent, use, recommended, inspect, repair, self.custom]
        self.model.currentIndexChanged.connect(self.describe)
        self.describe()

    def describe(self):
        key = self.model.currentData()
        preset = PRESETS[key]
        self.detail.setText(f'{preset.description} Model files total {format_size(preset.size)}.')
        self.accent.setEnabled(key == 'kokoro' and self.dialog.cancel is None)
        self.custom.setVisible(preset.kind in ('image', 'video') and
                               (self.state / 'media' / f'{preset.kind}.workflow.json').is_file())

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

    def run_setup(self, keys):
        root = self.directory()
        if not root:
            return
        accent = self.accent.currentData()
        def work(cancel, notify):
            outcomes = []
            for key in keys:
                paths = setup(self.state, root, key, cancel, notify, accent=accent)
                outcomes.extend([PRESETS[key].name] + [str(path) for path in paths])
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
