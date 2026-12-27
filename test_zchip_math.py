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

    def test_loader_errors_and_bad_abi_decline_once(self):
        for obj in (OSError('load failed'), object(), Mock()):
            with patch.object(math, '_library_path', return_value=_HERE / 'native' / 'unused'), \
                    patch.object(math.ctypes, 'CDLL', side_effect=[obj]) as load:
                math._backend.cache_clear()
                self.assertIsNone(math.calculate('1+2'))
                self.assertIsNone(math.calculate('2+4'))
                load.assert_called_once()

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
                tools += ['cl', 'cmake']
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
            self.check_grammar()
            self.check_abi_limits()
            self.check_integer_oracle()
            self.check_parallel_calls()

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
