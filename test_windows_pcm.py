"""Check the Windows worker's ownership contract with no device access."""
import ctypes as ct
import io
import threading
import unittest
from unittest.mock import patch
import wave

import windows_pcm


def silence():
    data = io.BytesIO()
    with wave.open(data, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(bytes(480))
    return data.getvalue()


class Device:
    def __init__(self, *, error='', complete=False):
        self.error, self.complete, self.log = error, complete, []

    def __getattr__(self, api):
        def call(handle, *args):
            action = api.removeprefix('waveOut')
            self.log.append(action)
            if action == self.error:
                return 5
            if action == 'Open':
                self.fmt = args[1]._obj
                handle._obj.value = 303
            else:
                assert handle.value == 303
            if action == 'Write':
                self.header = args[0]._obj
                if self.complete:
                    self.header.flags |= 1
            elif action == 'Reset':
                self.header.flags |= 1
            return 0
        return call


class WindowsPcmTests(unittest.TestCase):
    def test_transient_busy_header_is_retried_before_close(self):
        device = Device()
        stop = threading.Event()
        results = iter([33, 0])
        def unprepare(*_):
            device.log.append('UnprepareHeader')
            return next(results)
        device.waveOutUnprepareHeader = unprepare
        with patch('windows_pcm._driver', return_value=device), patch('windows_pcm.time.sleep') as pause:
            self.assertFalse(windows_pcm.play(silence(), stop, stop.set))
            pause.assert_called_once()
        self.assertEqual(device.log[-4:], ['Reset','UnprepareHeader','UnprepareHeader','Close'])

    def test_stalled_driver_retains_pcm_and_blocks_more_devices_until_reclaimed(self):
        for reset_failed in (False, True):
            device = Device(error='Reset' if reset_failed else '')
            fresh = Device(complete=True)
            stop = threading.Event()
            busy = [True]
            def unprepare(*_):
                device.log.append('UnprepareHeader')
                return 33 if busy[0] else 0
            device.waveOutUnprepareHeader = unprepare
            with patch('windows_pcm._deferred', []), patch('windows_pcm.time.sleep') as pause, \
                    patch('windows_pcm._driver', side_effect=[device, fresh]) as opened:
                with self.assertRaisesRegex(OSError, 'not returned'):
                    windows_pcm.play(silence(), stop, stop.set)
                self.assertEqual(pause.call_count, 3)
                self.assertEqual(len(windows_pcm._deferred), 1)
                _, _, header, data, _ = windows_pcm._deferred[0]
                self.assertEqual(header.data, ct.addressof(data))
                self.assertNotIn('Close', device.log)
                if reset_failed:
                    self.assertNotIn('UnprepareHeader', device.log)
                with self.assertRaisesRegex(OSError, 'earlier speech buffer'):
                    windows_pcm.play(silence(), threading.Event(), lambda:None)
                self.assertEqual(opened.call_count, 1)
                header.flags |= 1
                busy[0] = False
                self.assertTrue(windows_pcm.play(silence(), threading.Event(), lambda:None))
                self.assertEqual(device.log[-2:], ['UnprepareHeader','Close'])
                self.assertEqual(fresh.log[-1], 'Close')
                self.assertFalse(windows_pcm._deferred)

    def test_natural_finish_and_interrupt_release_only_their_own_device(self):
        for cancel in (False, True):
            device = Device(complete=not cancel)
            stop = threading.Event()
            def started():
                device.log.append('Announced')
                if cancel:
                    stop.set()
            with patch('windows_pcm._driver', return_value=device):
                self.assertEqual(windows_pcm.play(silence(), stop, started), not cancel)
            self.assertEqual((device.fmt.channels, device.fmt.bits, device.fmt.rate), (1, 16, 24000))
            self.assertEqual(ct.sizeof(device.fmt), 18)
            self.assertEqual(ct.sizeof(device.header), 48 if ct.sizeof(ct.c_void_p) == 8 else 32)
            self.assertEqual(device.log, ['Open', 'PrepareHeader', 'Write', 'Announced'] +
                             (['Reset'] if cancel else []) + ['UnprepareHeader', 'Close'])

    def test_failed_output_never_starts_face_and_closes_device(self):
        for step, actions in [('Open', ['Open']), ('PrepareHeader', ['Open', 'PrepareHeader', 'Close']),
                              ('Write', ['Open', 'PrepareHeader', 'Write', 'UnprepareHeader', 'Close'])]:
            device = Device(error=step)
            with patch('windows_pcm._driver', return_value=device), self.assertRaises(OSError):
                windows_pcm.play(silence(), threading.Event(), lambda: self.fail('started after failure'))
            self.assertEqual(device.log, actions)

    def test_skip_cancelled_and_truncated_audio_before_device_open(self):
        with patch('windows_pcm._driver') as driver:
            stop = threading.Event()
            stop.set()
            self.assertFalse(windows_pcm.play(silence(), stop, None))
            for data in (silence()[:-40], silence()[:5], b''):
                with self.assertRaises((ValueError, wave.Error, EOFError)):
                    windows_pcm.play(data, threading.Event(), None)
            driver.assert_not_called()
