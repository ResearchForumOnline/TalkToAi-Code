"""Opt-in, local camera mirror on the avatar stage. Nothing enters call history."""
import time

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout


def request_camera(owner, resolved):
    from PySide6.QtCore import QCameraPermission
    app = QCoreApplication.instance()
    permission = QCameraPermission()

    def finish(*_):
        resolved(app.checkPermission(permission) == Qt.PermissionStatus.Granted)

    if app.checkPermission(permission) == Qt.PermissionStatus.Undetermined:
        app.requestPermission(permission, owner, finish)
    else:
        finish()


class SelfView(QFrame):
    warning = Signal(str)

    def __init__(self, stage):
        super().__init__(stage)
        self.hide()
        self.generation = 0
        self.requested = False
        self.session = self.camera = self.sink = self.devices = None
        self.deadline = 0.
        self.last_frame = None
        self.setObjectName('selfPreview')
        self.setStyleSheet('#selfPreview { background:#0b1723; border:1px solid #6ee6ca; border-radius:8px; }')
        self.setAccessibleName('Local camera preview')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5,5,5,5)
        layout.setSpacing(4)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.picture.setFixedSize(152,92)
        self.picture.setAccessibleName('Self view. Camera images stay in this preview.')
        layout.addWidget(self.picture)
        self.off = QPushButton('Stop my camera')
        self.off.clicked.connect(self.stop)
        layout.addWidget(self.off)
        self.adjustSize()
        self.move(8,8)
        self.poll = QTimer(self)
        self.poll.setInterval(67)
        self.poll.timeout.connect(self._refresh)
        stage.installEventFilter(self)

    def eventFilter(self, obj, event):
        if self.requested and event.type() in (QEvent.Hide, QEvent.Close, QEvent.HideToParent):
            self.stop()
        return False

    def toggle(self):
        if self.requested:
            self.stop()
            return
        if not self.parentWidget().isVisible():
            return
        self.generation += 1
        ticket = self.generation
        self.requested = True
        self.picture.setText('Camera permission…')
        self.show()
        self.raise_()
        try:
            request_camera(self, lambda granted: self._permitted(ticket, granted))
        except (ImportError, RuntimeError, OSError, TypeError):
            self._fail(ticket, 'Camera permission is unavailable. You can still call without a camera.')

    def _fail(self, ticket, message):
        if ticket == self.generation and self.requested:
            self.stop()
            self.warning.emit(message)

    def _permitted(self, ticket, granted):
        if ticket != self.generation or not self.requested:
            return
        if not granted:
            self._fail(ticket, 'Camera access is off. Check camera permissions in system settings.')
            return
        if not self.isVisible():
            self.stop()
            return
        try:
            from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
            device = QMediaDevices.defaultVideoInput()
            if device.isNull():
                self._fail(ticket, 'No camera detected. Connect one and try Video options again. Calls work without it.')
                return
            self.picture.setText('Starting camera…')
            self.devices = QMediaDevices(self)
            self.devices.videoInputsChanged.connect(lambda: self._check_device(ticket, device.id()))
            self.session = QMediaCaptureSession(self)
            self.camera = QCamera(device, self.session)
            self.sink = QVideoSink(self.session)
            self.camera.errorOccurred.connect(
                lambda *_: self._fail(ticket, 'Camera unavailable. Check whether another app is using it.'),
                Qt.QueuedConnection)
            self.session.setVideoSink(self.sink)
            self.session.setCamera(self.camera)
            self.deadline = time.monotonic() + 8.
            self.poll.start()
            self.camera.start()
        except (ImportError, OSError, RuntimeError, TypeError):
            self._fail(ticket, 'Could not start the camera. Voice and avatar controls remain available.')

    def _check_device(self, ticket, identifier):
        if ticket != self.generation or self.devices is None:
            return
        if not any(d.id() == identifier for d in self.devices.videoInputs()):
            self._fail(ticket, 'Camera disconnected. Preview stopped.')

    def _refresh(self):
        # Sample only the latest frame. No queue of full-size video frames.
        if not self.requested or self.sink is None:
            return
        if not self.isVisible() or self.window().isMinimized():
            self.stop()
            return
        try:
            frame = self.sink.videoFrame()
            if frame.isValid() and frame != self.last_frame:
                image = frame.toImage()
                if not image.isNull():
                    small = image.scaled(self.picture.size(), Qt.KeepAspectRatio, Qt.FastTransformation)
                    self.picture.setPixmap(QPixmap.fromImage(small.mirrored(True, False)))
                    self.last_frame = frame
                    self.deadline = time.monotonic() + 5.
                    return
            if time.monotonic() >= self.deadline:
                self._fail(self.generation, 'Camera stopped sending frames. Preview closed.')
        except (ValueError, RuntimeError, TypeError):
            self._fail(self.generation, 'Could not display the local camera image.')

    def stop(self):
        if not self.requested:
            return
        self.generation += 1
        self.requested = False
        self.poll.stop()
        self.picture.clear()
        self.last_frame = None
        self.hide()
        if self.camera is not None:
            self.camera.stop()
        if self.session is not None:
            self.session.setVideoSink(None)
            self.session.setCamera(None)
            self.session.deleteLater()
        if self.devices is not None:
            self.devices.deleteLater()
        self.session = self.camera = self.sink = self.devices = None
