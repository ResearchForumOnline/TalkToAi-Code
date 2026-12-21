import threading
import sys
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QTextBrowser
from appimage_updates import current_image, check_images, download_image, install_image
from updates import PROJECT_WEBSITE, VERSION, REPO, check_release, download_release, is_store_package

class UpdateSignals(QObject):
    result = Signal(object)

class UpdateDialog(QDialog):
    def __init__(self, owner, state):
        super().__init__(owner)
        self.owner=owner; self.state=state; self.release=None
        self.store_package=is_store_package()
        self.image = None if self.store_package else current_image()
        self.source_install=sys.platform!='win32' and self.image is None
        self.installer = None
        self.setWindowTitle('About & updates — TalkToAi Code'); self.resize(640,480)
        self.signals=UpdateSignals(self); self.signals.result.connect(self.completed)
        layout=QVBoxLayout(self)
        platform_name = {'win32': 'Windows', 'darwin': 'macOS', 'linux': 'Linux'}.get(sys.platform, sys.platform)
        layout.addWidget(QLabel(f'TalkToAi Code {VERSION} · {platform_name}'))
        credit = QLabel(f'<a href="{PROJECT_WEBSITE}">TalkToAi.org</a>')
        credit.setWordWrap(True)
        credit.setOpenExternalLinks(True)
        layout.addWidget(credit)
        self.status=QLabel('Microsoft Store manages updates for this installation.' if self.store_package else 'Open GitHub release notes to find the latest download for your platform.' if self.source_install else 'Updates are checked only when you ask. No AI tokens are used.'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.notes=QTextBrowser(); layout.addWidget(self.notes)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.check=QPushButton('Check GitHub for updates'); self.check.setEnabled(not self.store_package and not self.source_install); self.check.clicked.connect(self.start_check); layout.addWidget(self.check)
        self.download=QPushButton('Download & verify AppImage' if self.image else 'Download & verify installer'); self.download.setEnabled(False); self.download.clicked.connect(self.start_download); layout.addWidget(self.download)
        self.install=QPushButton('Replace AppImage and quit' if self.image else 'Install update and quit'); self.install.setEnabled(False); self.install.clicked.connect(self.install_update); layout.addWidget(self.install)
        website=QPushButton('Open GitHub release notes'); website.clicked.connect(lambda:QDesktopServices.openUrl(QUrl(self.release['page'] if self.release else REPO+'/releases'))); layout.addWidget(website)
        close=QPushButton('Close'); close.clicked.connect(self.reject); layout.addWidget(close)

    def start_check(self):
        self.installer = self.release = None
        self.notes.clear()
        self.work(check_images if self.image else check_release)

    def start_download(self):
        fetch = download_image if self.image else download_release
        self.installer = None
        self.work(lambda: fetch(self.release, self.state/'updates'))

    def work(self, operation):
        self.check.setEnabled(False); self.download.setEnabled(False); self.install.setEnabled(False)
        self.status.setText('Working… you can keep using the app.')
        def run():
            try: result=operation()
            except Exception as exc: result=exc
            self.signals.result.emit(result)
        threading.Thread(target=run, daemon=True).start()

    def completed(self, result):
        self.check.setEnabled(not self.store_package and not self.source_install)
        if isinstance(result, Exception):
            self.installer = None
            self.download.setEnabled(False)
            self.install.setEnabled(False)
            self.status.setText('Update failed: '+str(result)); return
        if isinstance(result, dict):
            self.release=result; self.notes.setPlainText(result['notes'])
            self.status.setText(('Update available: ' if result['newer'] else 'You are up to date. Latest published version: ')+result['version'])
            self.download.setEnabled(result['newer'] and not self.store_package)
        else:
            self.installer=result; self.install.setEnabled(not self.store_package)
            self.status.setText('Download verified against GitHub SHA-256. Ready to install.')
            if self.image:
                self.status.setText('Verified GitHub SHA-256. Replace the running AppImage and quit, then reopen it. The old image will be kept beside it as '+self.image.name+'.previous-'+VERSION+'.')

    def install_update(self):
        if self.store_package:
            self.status.setText('Use Microsoft Store to update this installation.'); return
        import subprocess
        if self.owner.busy:
            self.status.setText('Stop or finish the current task before installing.'); return
        if self.image:
            if not self.installer or not self.release:
                self.status.setText('Download and verify the AppImage first.'); return
            self.install.setEnabled(False)
            try:
                self.owner.persist(); self.owner.write_config()
                install_image(self.image, self.installer, self.release)
            except Exception as exc:
                self.status.setText('AppImage update failed: '+str(exc)+'. Check GitHub again or download manually.'); return
            self.owner.quit_app()
            return
        try:
            self.owner.persist(); self.owner.write_config()
            subprocess.Popen([self.installer], cwd=str(Path(self.installer).parent))
        except Exception as exc:
            self.status.setText('Could not start installer: '+str(exc)); return
        self.owner.quit_app()
