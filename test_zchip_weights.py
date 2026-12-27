"""Exercise the Fit 3 verification path without the download or any network."""
import hashlib
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

import qwen4_runtime as q
import zchip_weights as guard


class Fit3Verification(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.file = self.root / 'test.gguf'
        self.file.write_bytes(b'HEAD__NORM______PROJ')
        self.regions = tuple((i, 4, hashlib.sha256(word).hexdigest(), name)
                             for i, word, name in ((0, b'HEAD', 'header'),
                                                   (6, b'NORM', 'output_hc_norm.weight'),
                                                   (16, b'PROJ', 'attention')))

    def test_edition_contract(self):
        name, repo, rev, (model,) = q.edition(q.SPECTRAMIND_Q_MODEL)
        self.assertIn('ZChip', name)
        self.assertEqual(repo, 'shafire/SpectraMind-Q-ZChip-GGUF')
        self.assertEqual(rev, '2f5f32af3dc60094c353c0866d1c215429d9804d')
        self.assertEqual(model.name, 'SpectraMind-Q-ZChip-Fit3-UD-IQ3_S.gguf')
        self.assertEqual(model.size, 30_130_932_032)
        self.assertEqual(model.sha256, '75bba0741abaccc7b28513815943cce13413792bbaf8ab43ef89161b577075bb')
        self.assertEqual(q.receipt_name(q.SPECTRAMIND_Q_MODEL), '.spectramind-q-zchip-fit3-verified.json')
        self.assertEqual(len(guard._RANGES), 42)
        self.assertEqual(guard._RANGES[1][1], 32768)
        self.assertEqual(guard._RANGES[1][3], 'output_hc_norm.weight')
        self.assertEqual(len({r[3] for r in guard._RANGES}), 42)
        end = 0
        for offset, n, h, key in guard._RANGES:
            self.assertGreaterEqual(offset, end)
            self.assertGreater(n, 0)
            self.assertEqual(len(bytes.fromhex(h)), 32)
            end = offset + n
        self.assertLessEqual(end, model.size)

    def test_corruption_and_reuse(self):
        good = self.file.read_bytes()
        with patch.object(guard, '_RANGES', self.regions):
            for i in (0, 6, 16):
                self.file.write_bytes(good[:i] + bytes([good[i] ^ 1]) + good[i+1:])
                with self.assertRaisesRegex(ValueError, 'verification failed'):
                    guard.verify_fit3(self.file, lambda: None)
                if i == 6:
                    with self.assertRaises(ValueError):
                        guard.verify_fit3(self.file, lambda: None, warm=True)
                else:
                    guard.verify_fit3(self.file, lambda: None, warm=True)
            self.file.write_bytes(good)
            guard.verify_fit3(self.file, lambda: None)
            self.file.write_bytes(good[:-1])
            with self.assertRaisesRegex(ValueError, 'Incomplete'):
                guard.verify_fit3(self.file, lambda: None)

    def test_corruption_forces_reverification_without_deleting_weights(self):
        model = q.SPECTRAMIND_Q_MODEL
        raw = self.file.read_bytes()
        spec = q.ModelFile('test.gguf', len(raw), hashlib.sha256(raw).hexdigest())
        edition = ('Test', 'shafire/example', 'f' * 40, (spec,))
        with (patch.dict(q.EDITIONS, {model: edition}), patch.object(guard, '_RANGES', self.regions)):
            dest = self.root / edition[1] / edition[2] / spec.name
            dest.parent.mkdir(parents=True)
            dest.write_bytes(b'HEAD__FAIL______PROJ')
            other = self.root / '.spectramind-q-verified.json'
            other.write_bytes(b'an older receipt')
            q._save_receipt(q.library_root(self.root), threading.Event(), model)
            weights = q.installed_weights(self.root, model)
            self.assertIsNotNone(weights)
            with self.assertRaisesRegex(guard.Fit3Mismatch, 'output_hc_norm'):
                q._verify_fit3_install(self.root, weights, lambda: None)
            self.assertIsNone(q.installed_weights(self.root, model))
            self.assertEqual(other.read_bytes(), b'an older receipt')
            self.assertEqual(dest.read_bytes(), b'HEAD__FAIL______PROJ')
            q.import_edition(self.file, self.root, model, threading.Event(), Mock())
            guard.verify_fit3(q.installed_weights(self.root, model), lambda: None)
            self.assertEqual(dest.read_bytes(), raw)

    def test_cancel_in_progress(self):
        with patch.object(guard, '_RANGES', self.regions):
            check = Mock(side_effect=[None, None, q.DownloadCancelled('stop')])
            with self.assertRaises(q.DownloadCancelled):
                guard.verify_fit3(self.file, check)

    def test_unverified_file_cannot_launch_server(self):
        service = q.Qwen4Runtime()
        with (patch.object(q, 'installed_weights', return_value=self.file),
              patch.object(service, '_start') as launch,
              self.assertRaises(ValueError)):
            service.profile(self.root, threading.Event(), Mock(), q.SPECTRAMIND_Q_MODEL)
        launch.assert_not_called()

    def test_replaced_file_cannot_launch_server(self):
        service = q.Qwen4Runtime()
        with (patch.object(q, 'installed_weights', side_effect=[self.file, None]),
              patch.object(guard, '_RANGES', self.regions),
              patch.object(service, '_start') as launch,
              self.assertRaisesRegex(ValueError, 'changed')):
            service.profile(self.root, threading.Event(), Mock(), q.SPECTRAMIND_Q_MODEL)
        launch.assert_not_called()

    def test_warm_mismatch_stops_existing_server(self):
        service = q.Qwen4Runtime()
        process = Mock()
        process.poll.return_value = None
        service._session = dict(weights=self.file, process=process, ready=True)
        self.addCleanup(setattr, service, '_session', None)
        self.file.write_bytes(b'HEAD__FAIL______PROJ')
        with (patch.object(q, 'installed_weights', return_value=self.file),
              patch.object(guard, '_RANGES', self.regions),
              patch.object(service, '_stop_locked') as stop,
              patch.object(service, '_start') as launch,
              self.assertRaisesRegex(ValueError, 'output_hc_norm')):
            service.profile(self.root, threading.Event(), Mock(), q.SPECTRAMIND_Q_MODEL)
        stop.assert_called_once()
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
