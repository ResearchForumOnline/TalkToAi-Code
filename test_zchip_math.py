"""Offline tests for the complete-prompt ZMath binding and its native adapter."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

_HERE = Path(__file__).resolve().parent
_BUNDLE = None
if __name__ == '__main__':
    sys.path.insert(0, str(_HERE))
    if sys.argv[1:2] == ['--bundle-root']:
        _BUNDLE = Path(sys.argv[2]).resolve(strict=True)
        del sys.argv[1:3]

import zchip_math as math


class BindingTests(unittest.TestCase):
    def setUp(self):
        math._backend.cache_clear()
        self.addCleanup(math._backend.cache_clear)

    def test_refuse_ineligible_before_loading(self):
        with patch.object(math, '_backend', side_effect=AssertionError('backend accessed')):
            for text in (None, True, 42, b'1+2', '', '    ', 'no digits', '9+2' + ' ' * 254,
                         '1+1\n', '1\t+2', '1\x00+2', '2+3\x7f', '2+３', '2+\ud800'):
                self.assertIsNone(math.calculate(text))

    def test_missing_bundle_never_searches_elsewhere(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', directory, create=True), \
                patch.object(math.ctypes, 'CDLL') as load:
            for root in (directory, '', '.', 'relative/path'):
                sys._MEIPASS = root
                math._backend.cache_clear()
                self.assertIsNone(math.calculate('1+2'))
            load.assert_not_called()

    def test_resolve_package_only(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', directory, create=True):
            native = Path(directory).resolve() / 'native'
            native.mkdir()
            for platform, suffix in (('win32', '.dll'), ('linux', '.so'), ('darwin', '.dylib')):
                path = native / ('zchip_math' + suffix)
                path.touch()
                with patch.object(sys, 'platform', platform):
                    self.assertEqual(math._library_path(), path)
            with patch.object(sys, 'platform', 'unsupported'):
                self.assertIsNone(math._library_path())

    def test_portable_fallback_and_unsafe_sizes(self):
        with patch.object(math, '_desktop_backend', return_value=None):
            self.assertEqual(math.map_pixel(639, 1280, 3840), 1918)
            self.assertFalse(math.call_overlap(7, 7))
            self.assertTrue(math.call_overlap(14, 20))
            self.assertFalse(math.call_overlap(13, 20))
            self.assertIn('unavailable', math.v14_command('/v14 encode 3'))
        for values in ((True, 2, 3), (1, 1, 1), (-1, 2, 3), (1, 2, 0), (0, 2**31, 2)):
            with self.assertRaises(ValueError):
                math.map_pixel(*values)
        self.assertFalse(math.call_overlap(8, 7))
        self.assertIsNone(math.v14_command('Explain /v14'))
        self.assertIsNone(math.v14_command('/v140'))
        self.assertIn('Use **/v14', math.v14_command('/v14 encode -2 and print a file'))

    def test_loader_errors_and_bad_abi_decline_once(self):
        for obj in (OSError('load failed'), object(), Mock()):
            with patch.object(math, '_library_path', return_value=_HERE / 'native' / 'unused'), \
                    patch.object(math.ctypes, 'CDLL', side_effect=[obj]) as load:
                math._backend.cache_clear()
                self.assertIsNone(math.calculate('1+2'))
                self.assertIsNone(math.calculate('2+4'))
                load.assert_called_once()

    def test_desktop_motion_and_coverage_without_updated_bundle(self):
        for backend in (None, object()):
            with patch.object(math, '_desktop_backend', return_value=backend):
                self.assertEqual(math.control_coverage(1, 3), 33)
                for pair in ((True, 1), (0, 0), (0, -1), (0, 2**31), (0, 1.), (2, 1), (-1, 1)):
                    self.assertEqual(math.control_coverage(*pair), -1)
                track = math.VoiceEnvelope([0., 1., 0.], .04)
                self.assertIsNone(track._native)
                self.assertEqual(track.level(.02), 2/8)
                self.assertEqual(track.level(.06), 5/8)
                self.assertEqual(track.level(.10), 1/8)
                for time in (-1., .12, .21, float('nan'), float('inf')):
                    self.assertEqual(track.level(time), 0.)
                self.assertEqual(math.VoiceEnvelope([], 0.).level(0.), 0.)
                self.assertEqual(math.VoiceEnvelope([1], float('nan')).level(.1), 0.)

    def test_invalid_native_responses(self):
        for result in (10**18, -10**18, 2**63-1, True, '3', None, OSError('failure')):
            with patch.object(math, '_backend', return_value=Mock(side_effect=[result])):
                self.assertIsNone(math.calculate('1+2'))


class NativeTests(unittest.TestCase):
    def test_packaged_calculator(self):
        if _BUNDLE is None:
            # Run a single child for the whole suite. Windows can then unload
            # the DLL before the temporary directory is removed.
            tools = ['clang++', 'g++', 'c++']
            if sys.platform == 'win32':
                tools += ['cl', 'cmake', 'zig']
            if not os.environ.get('CXX') and not any(map(shutil.which, tools)):
                self.skipTest('Provide CXX or pass --bundle-root with the compiled library.')
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp) / '_internal'
                python = [sys.executable, '-I', '-S', '-B']
                subprocess.run([*python, str(_HERE / 'scripts' / 'build-zchip-math.py'),
                                '--out-dir', str(root / 'native')], check=True, cwd=temp)
                subprocess.run([*python, str(Path(__file__).resolve()), '--bundle-root',
                                str(root), 'NativeTests'], check=True, cwd=temp)
            return
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', str(_BUNDLE), create=True):
            math._backend.cache_clear()
            self.addCleanup(math._backend.cache_clear)
            self.assertIsNotNone(math._backend(), 'The requested native calculator failed to load.')
            self.check_desktop()
            self.check_v14_levels()
            self.check_grammar()
            self.check_abi_limits()
            self.check_integer_oracle()
            self.check_parallel_calls()

    def check_desktop(self):
        lib = math._desktop_backend()
        self.assertIsNotNone(lib, "Missing or incompatible desktop ZMath core")
        for image, window in ((1, 1), (1280, 3840), (720, 1249), (873, 420), (17, 2**31-1)):
            for i in range(image):
                self.assertEqual(math.map_pixel(i, image, window), ((2*i + 1) * window) // (2*image))
        self.assertEqual(lib.talktoai_map_pixel_v1(0, 0, 1), -1)
        self.assertEqual(lib.talktoai_map_pixel_v1(2**31-2, 2**31-1, 2**31-1), 2**31-2)
        for total in (1, 19, 200, 2**31 - 1):
            for visible in (0, 1, total // 3, total - 1, total):
                expected = visible * 100 // total
                self.assertEqual(math.control_coverage(visible, total), expected)
                self.assertEqual(lib.talktoai_control_coverage_v1(visible, total), expected)
        for pair in ((0, 0), (2, 1), (-1, 1), (2**31, 2**31), (0, 2**63-1)):
            self.assertEqual(lib.talktoai_control_coverage_v1(*pair), -1)
        for longer in range(151):
            for shared in range(longer+1):
                self.assertEqual(math.call_overlap(shared, longer), shared >= 8 and shared*10 >= longer*7)
        for total in range(25):
            for hits in range(total+1):
                self.assertEqual(math.call_fragment(hits, total), hits >= 4 and hits * 5 >= total * 4)
        for turns in range(4):
            for n in range(turns+1):
                self.assertEqual(math.call_reset(turns, n), n >= 2)
        for a,b in ((-1, 4), (0, 16384), (2**63-1, 123)):
            self.assertEqual(lib.talktoai_bit_distance_v1(a, b), -1)
        self.assertIn('passed for all 16,384', math.v14_command('/v14 check'))
        self.assertIn('1 bit away', math.v14_command('/v14 inspect 3628'))
        self.assertIn('2 bits away', math.v14_command('/v14 inspect 3630'))
        self.assertNotIn('away', math.v14_command('/v14 inspect 16384'))
        # Primary table from Quantum Seal V. Compare with an independent
        # fixture for every possible 14-bit input, including invalid aliases.
        primary = (3629,7257,6325,4461,733,1465,2929,5857,6458,2894,4002,1658,5578,4782,7270,502,
                   15882,9114,11602,10806,14726,12382,13490,9926,10525,13453,14917,15649,11921,10057,9125,12753)
        self.assertIn('→ **-23**', math.v14_command('/v14 dot 3 -4 | -5 2'))
        self.assertIn('→ **4096**', math.v14_command('/v14 dot '+ ' '.join(['-16']*16)+' | '+' '.join(['-16']*16)))
        for malformed in ('3 | -5 2','3 2 | 1 16','32 | 5','3 | echo 1', '3 | 5\n', '3 | -16|4'):
            self.assertIn('Use **/v14', math.v14_command('/v14 dot '+malformed))
        for a in range(-16,16):
            for b in range(-16,16):
                self.assertEqual(lib.talktoai_mixed_product_v1(primary[a&31],primary[b+16]), a*b)
        self.assertEqual(lib.talktoai_mixed_product_v1(0, 12382), 257)
        self.assertEqual(lib.talktoai_mixed_product_v1(12382, 0), 257)
        reverse = {w:i for i,w in enumerate(primary)}
        for word in range(-1, 16385):
            if 0 <= word < 16384:
                self.assertEqual(lib.talktoai_bit_distance_v1(word, 3629), (word ^ 3629).bit_count())
            val = reverse.get(word, -1)
            self.assertEqual(lib.talktoai_v14_read_v1(word), val)
            converted = primary[val ^ 16] if val >= 0 else -1
            self.assertEqual(lib.talktoai_v14_exchange_v1(word), converted)
        for value in range(-16, 16):
            encoded = math.v14_command(f'/v14 encode {value}')
            self.assertIn(f'0b{primary[value & 31]:014b}', encoded)
            self.assertIn(f'0b{primary[value + 16]:014b}', encoded)
        self.assertIn('zchip-offset16 reads -16', math.v14_command('/v14 inspect 3629'))
        self.assertIn('zmath-twos5 reads 5', math.v14_command('/v14 inspect 0b00010110111001'))
        self.assertIn('No conversion', math.v14_command('/v14 inspect 0'))
        self.assertIn('Use **/v14', math.v14_command('/v14 encode -17'))

    def check_v14_levels(self):
        samples = [i/31 for i in range(32)] + [1., 0., 1., 0., 0.]
        track = math.VoiceEnvelope(samples, .04)
        self.assertIsNotNone(track._native)
        for i, code in enumerate(track._words[2:34]):
            self.assertEqual(math._desktop_backend().talktoai_v14_read_v1(code), i)
        with patch.object(math, '_desktop_backend', return_value=None):
            portable = math.VoiceEnvelope(samples, .04)
        for i in range(37 * 40):
            self.assertEqual(track.level(i / 1000), portable.level(i / 1000))
        for i in range(len(track._words)-4):
            end = track._native(*track._words[i:i+4], 1024)
            self.assertEqual(end, track._native(*track._words[i+1:i+5], 0))
        for phase in (-1, 1025, 2**31):
            self.assertEqual(track._native(*track._words[:4], phase), -1)
        for slot in range(4):
            words = track._words[:4]
            words[slot] = 0  # An invalid primary word, distinct from encoded silence.
            self.assertEqual(track._native(*words, 641), -1)
        track._words[7] = 0
        self.assertEqual(track.level(.226), portable.level(.226))

    def check_grammar(self):
        accepted = {
            'What is 4 + 6 * 3?': '22', '  how MUCH   is 9 - 12  ? ': '-3',
            'evaluate 20 / 2 * 3': '30', 'solve (4+6)*3': '30', '8 / (-2)': '-4',
            'please calculate -0*99': '0', "What's the quotient of 24 and 4?": '6',
            'multiply 8 by 9': '72', 'subtract 9 from 23': '14', 'half of 18': '9',
            'the absolute difference between 6 and 10': '4', 'square of 13': '169',
            'calculate 2026-12-25': '1989', 'What is 2026 - 12 - 27?': '1987', '0-999999999999999999': '-999999999999999999',
            '999999999999999999*1': '999999999999999999', '1+2' + ' '*253: '3',
            '('*8 + '1+2' + ')'*8: '3', '1+'*32 + '1': '33',
        }
        for text, expected in accepted.items():
            self.assertEqual(math.calculate(text), expected, text)
        refused = (
            '42', '-42', '(-42)', '1 +', '8 / -2', '1+++2', '1+2??', '9**2', '7/2',
            '3/2*2', '7/0', '4/(2-2)', 'half of 3', '6%2', '4.0+1', '005+2', '1e4+2',
            '2026-12-25', '4/5/2026', 'What is 2026-12-27?', "  WHAT'S  5/11/2026 ? ",
            'answer 2+3', 'What is 6*7? Explain why.',
            '2+3; show files', 'calculate __import__("os")', '1+2 // comment', '2+3=5',
            '1+2\n3+4', '1+2\x00extra', '1+2' + ' '*254, '('*9 + '1+2' + ')'*9,
            '1+'*33 + '1', '999999999999999999+1-1', '1000000000000000000-1',
            '0-999999999999999999-1', '999999999999999999*2', 'square of 1000000000',
        )
        for text in refused:
            self.assertIsNone(math.calculate(text), text)

    def check_abi_limits(self):
        run = math._backend()
        self.assertEqual(run(None, 1), 10**18)
        self.assertEqual(run(b'1+2', 0), 10**18)
        for raw in (b'1+2\x00extra', b'1+2\n', b'1+2\xff', b'1+2' + b' '*254):
            self.assertEqual(run(raw, len(raw)), 10**18)

    def check_integer_oracle(self):
        rng = random.Random(721036)
        for i in range(512):
            bound = 10**9 if i % 2 else 10**18
            a, b = (rng.randrange(1-bound, bound) for _ in range(2))
            if i % 4 == 1:
                a *= b
            division = a // b if b and a % b == 0 else None
            for op, value in (('+', a+b), ('-', a-b), ('*', a*b), ('/', division)):
                text = f'calculate ({a}) {op} ({b})'
                expected = str(value) if value is not None and abs(value) < 10**18 else None
                self.assertEqual(math.calculate(text), expected, text)

    def check_parallel_calls(self):
        math._backend.cache_clear()
        with patch.object(math.ctypes, 'CDLL', wraps=math.ctypes.CDLL) as load, \
                ThreadPoolExecutor(max_workers=4) as pool:
            prompts = [f'{i}*17-23' for i in range(128)]
            self.assertEqual(list(pool.map(math.calculate, prompts)),
                             [str(i*17-23) for i in range(128)])
            load.assert_called_once()


if __name__ == '__main__':
    unittest.main()
