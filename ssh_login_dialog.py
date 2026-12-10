"""Server sign-in with native terminal and session-only password options."""
import os
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

import ssh_login
from ssh_tools import SSHProfile, SSHSession


class ServerLoginDialog(QDialog):
    completed = Signal(object, object)

    def __init__(self, parent, request, profiles=(), active=None):
        super().__init__(parent)
        self.setWindowTitle("Connect to a server")
        self.setMinimumWidth(430)
        self.profile = None
        self.used_terminal = False
        self.login = None
        self.pending = False
        self.cancel = threading.Event()
        self.completed.connect(self.receive)
        self.finished.connect(lambda _: self.cancel.set())
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.saved = QComboBox()
        self.saved.addItem("New server", None)
        for profile in profiles:
            self.saved.addItem(profile.label + " · " + profile.connection_id, profile)
        if profiles:
            form.addRow("Saved server", self.saved)
        self.host = QLineEdit()
        self.host.setPlaceholderText("Hostname, IP address or SSH alias")
        self.user = QLineEdit()
        self.user.setPlaceholderText("Username on the server")
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.port.setSpecialValueText("SSH default")
        self.auth = QComboBox()
        self.auth.addItem("SSH key or agent", "key")
        self.auth.addItem("Password for this session", "password")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setMaxLength(2048)
        self.terminal = QComboBox()
        self.terminal.addItem("System terminal", "system")
        if os.name == "nt":
            self.terminal.addItem("PowerShell", "powershell")
            self.terminal.addItem("Command Prompt", "cmd")
        for title, widget in (("Host or IP", self.host), ("Port", self.port), ("Username", self.user),
                              ("Sign-in method", self.auth), ("Password", self.password), ("Terminal", self.terminal)):
            form.addRow(title, widget)
        self.auth.currentIndexChanged.connect(lambda _: form.setRowVisible(self.password, self.auth.currentData() == "password"))
        form.setRowVisible(self.password, False)
        self.remember = QCheckBox("Remember this server address")
        self.remember.setChecked(True)
        layout.addWidget(self.remember)
        self.info = QLabel("Sign in for agent to use this server in Code. Open terminal starts an interactive SSH login.")
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        actions = QHBoxLayout()
        self.connect_button = QPushButton("Sign in for agent")
        self.terminal_button = QPushButton("Open terminal")
        actions.addWidget(self.connect_button)
        actions.addWidget(self.terminal_button)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.connect_button.clicked.connect(lambda: self.start())
        self.terminal_button.clicked.connect(self.open_terminal)
        self.saved.currentIndexChanged.connect(self.select_profile)
        if active and not request.get("host"):
            for index in range(1, self.saved.count()):
                if self.saved.itemData(index).connection_id == active.connection_id:
                    self.saved.setCurrentIndex(index)
                    break
        if request.get("host"):
            self.host.setText(request["host"])
        if request.get("username"):
            self.user.setText(request["username"])
        if request.get("port") and str(request["port"]).isdigit() and int(request["port"]) <= 65535:
            self.port.setValue(int(request["port"]))
        terminal = self.terminal.findData(request.get("terminal", "system"))
        if terminal >= 0:
            self.terminal.setCurrentIndex(terminal)
        if request.get("secret_omitted"):
            self.info.setText("Enter your password in the private Password field or in the SSH terminal.")
        self.host.setFocus()

    def select_profile(self):
        profile = self.saved.currentData()
        self.host.setText(profile.alias if profile else "")
        self.user.setText(profile.username if profile else "")
        self.port.setValue((profile.port or 0) if profile else 0)
        self.password.clear()

    def selection(self):
        selected = self.saved.currentData()
        profile = SSHProfile("", self.host.text(), username=self.user.text(), port=self.port.value() or None)
        if selected and selected.connection_id == profile.connection_id:
            return selected
        return profile

    def open_terminal(self):
        try:
            profile = self.selection()
            SSHSession(profile).open_terminal(self.terminal.currentData())
        except (OSError, ValueError, RuntimeError) as exc:
            self.info.setText(str(exc))
            return
        self.password.clear()
        self.profile = profile
        self.used_terminal = True
        self.accept()

    def start(self, fingerprint=""):
        if self.pending:
            return
        try:
            profile = self.selection()
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        password_mode = self.auth.currentData() == "password"
        password = self.password.text() if password_mode else ""
        if password_mode and not password:
            self.info.setText("Enter the server password to sign in for this session.")
            self.password.setFocus()
            return
        self.profile = profile
        self.pending = True
        for widget in (self.saved, self.host, self.user, self.port, self.auth, self.password,
                       self.connect_button, self.terminal_button):
            widget.setEnabled(False)
        self.info.setText("Connecting to " + profile.connection_id + "…")

        def work():
            login = None
            try:
                if password_mode:
                    login = ssh_login.sign_in(profile, password, fingerprint)
                else:
                    SSHSession(profile).test(reuse_session=False)
                if self.cancel.is_set():
                    if login:
                        login.close()
                    return
                self.completed.emit(login, None)
            except Exception as exc:
                if not self.cancel.is_set():
                    self.completed.emit(None, exc)

        threading.Thread(target=work, daemon=True).start()

    def receive(self, login, error):
        if self.cancel.is_set():
            if login:
                login.close()
            return
        self.pending = False
        for widget in (self.saved, self.host, self.user, self.port, self.auth, self.password,
                       self.connect_button, self.terminal_button):
            widget.setEnabled(True)
        if isinstance(error, ssh_login.HostApprovalRequired):
            answer = QMessageBox.question(self, "Verify server identity",
                f"{error.host}\n\n{error.fingerprint}\n\nDoes this SHA-256 fingerprint match your server?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                self.start(error.fingerprint)
            else:
                self.password.clear()
                self.info.setText("Sign-in cancelled.")
            return
        self.password.clear()
        if error:
            self.info.setText(str(error)[:400] + "\nOpen terminal for interactive authentication.")
            return
        self.login = login
        self.accept()

    def reject(self):
        self.cancel.set()
        self.password.clear()
        super().reject()
