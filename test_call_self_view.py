"""Exercise the local preview with Qt video frames. No physical camera or audio access."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import patch, Mock
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtMultimedia import QVideoFrame, QVideoSink, QMediaCaptureSession
from call_self_view import SelfView


class CameraViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.stage=QWidget()
        self.stage.resize(600,400)
        self.view=SelfView(self.stage)
        self.notifications=[]
        self.view.warning.connect(self.notifications.append)
        self.stage.show()
        self.app.processEvents()
        self.callbacks=[]
        prompt=patch('call_self_view.request_camera',side_effect=lambda owner,cb:self.callbacks.append(cb))
        prompt.start()
        self.addCleanup(prompt.stop)
        self.addCleanup(self.stage.close)
        self.addCleanup(self.view.stop)

    def synthetic(self):
        v=self.view
        v.toggle()
        v.session=QMediaCaptureSession(v)
        v.sink=QVideoSink(v.session)
        v.session.setVideoSink(v.sink)
        v.deadline=float('inf')
        v.poll.start()
        image=QImage(152,92,QImage.Format_RGB32)
        image.fill(QColor('red'))
        image.setPixelColor(0,0,QColor('green'))
        v.sink.setVideoFrame(QVideoFrame(image))
        v._refresh()
        return v

    def released(self):
        v=self.view
        self.assertFalse(v.isVisible() or v.requested or v.poll.isActive())
        self.assertIsNone(v.camera)
        self.assertIsNone(v.session)
        self.assertIsNone(v.sink)
        self.assertIsNone(v.last_frame)
        self.assertTrue(v.picture.pixmap().isNull())

    def test_no_camera_request_on_start_or_denial(self):
        self.released()
        self.assertEqual(self.callbacks,[])
        self.view.toggle()
        self.callbacks.pop()(False)
        self.released()
        self.assertIn('access is off',self.notifications[0])

    def test_cancel_permission_before_reply(self):
        v=self.view
        v.toggle()
        v.off.click()
        self.callbacks.pop()(True)
        self.released()
        self.assertFalse(self.notifications)

    def test_no_device(self):
        with patch('PySide6.QtMultimedia.QMediaDevices') as device:
            device.defaultVideoInput.return_value.isNull.return_value=True
            self.view.toggle()
            self.callbacks.pop()(True)
        self.released()
        self.assertIn('No camera detected',self.notifications[0])

    def test_latest_frame_mirrored_and_cleared(self):
        v=self.synthetic()
        self.assertEqual(v.picture.pixmap().toImage().pixelColor(151,0),QColor('green'))
        v.off.click()
        self.released()

    def test_hidden_stage_releases_camera_and_ignores_old_error(self):
        v=self.synthetic()
        old=v.generation
        self.stage.hide()
        self.released()
        self.stage.show()
        v.toggle()
        v._fail(old,'late')
        self.assertTrue(v.requested)
        self.assertFalse(self.notifications)

    def test_stalled_frame_releases(self):
        v=self.synthetic()
        v.deadline=0.
        v._refresh()
        self.released()
        self.assertIn('stopped sending',self.notifications[0])

    def test_disconnect_stops_and_clears(self):
        v=self.synthetic()
        v.devices=Mock()
        v.devices.videoInputs.return_value=[]
        v.camera=Mock()
        stop=v.camera.stop
        v._check_device(v.generation,b'old-id')
        stop.assert_called_once_with()
        self.released()
        self.assertIn('disconnected',self.notifications[0])
