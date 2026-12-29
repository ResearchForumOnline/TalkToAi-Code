"""Exercise the Fit 3 verification path without the download or any network."""
import hashlib
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

import zchip_weights as guard


class Fit3Pipeline(unittest.TestCase):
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

    def test_zmath_split_is_balanced_and_never_splits_a_region(self):
        from local_inference_zm import zmath_call
        def split(values, cpus=2):
            return zmath_call('verification_split', values, cpus)
        mib = 1 << 20
        self.assertEqual(split([32*mib, 32*mib]), 1)
        for invalid in ([], [32*mib], [32*mib, 32*mib-1], [65*mib, 1], [1, 1 << 41],
                        [-1, 80*mib], [0, 80*mib]):
            self.assertEqual(split(invalid), 0)
        sizes = [region[1] for region in guard._RANGES]
        self.assertEqual(split(sizes, 1), 0)
        self.assertEqual(split(sizes, 16), min(range(1, len(sizes)), key=lambda i:
                         max(sum(sizes[:i]), sum(sizes[i:]))))

    def test_parallel_verification_retains_every_range_and_caller_cancellation(self):
        caller = threading.get_ident()
        seen = []
        def check():
            seen.append(threading.get_ident())
        with patch.object(guard, '_RANGES', self.regions), patch(
                'local_inference_zm.zmath_call', return_value=1):
            good = self.file.read_bytes()
            guard.verify_fit3(self.file, check)
            self.assertEqual(set(seen), {caller})
            for index in (0, 6, 16):
                with self.subTest(index=index):
                    self.file.write_bytes(good[:index]+b'!'+good[index+1:])
                    with self.assertRaises(guard.Fit3Mismatch):
                        guard.verify_fit3(self.file, check)
            self.file.write_bytes(good[:-1])
            with self.assertRaisesRegex(guard.Fit3Mismatch, 'Incomplete'):
                guard.verify_fit3(self.file, check)
            self.file.write_bytes(good)
            with self.assertRaises(InterruptedError):
                guard.verify_fit3(self.file, Mock(side_effect=[None, InterruptedError()]))
            self.assertFalse(any(t.name.startswith('Fit3-check') for t in threading.enumerate()))

    def test_different_handles_cannot_validate_an_installation(self):
        with patch.object(guard, '_RANGES', self.regions), patch(
                'local_inference_zm.zmath_call', return_value=1), patch(
                'os.path.samestat', return_value=False), self.assertRaisesRegex(guard.Fit3Mismatch, 'changed'):
            guard.verify_fit3(self.file, lambda: None)

    def test_warm_path_remains_single_reader(self):
        with patch.object(guard, '_RANGES', self.regions), patch(
                'local_inference_zm.zmath_call', side_effect=AssertionError('unnecessary planning')):
            guard.verify_fit3(self.file, lambda: None, warm=True)
