"""Offline checks for the Windows package license downloader."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

notices = runpy.run_path(str(Path(__file__).resolve().parent / 'scripts/package-runtime-notices.py'))
download = notices['download_notice']
URL = 'https://example.invalid/LICENSE'
DATA = b'fixture license'
SHA = sha256(DATA).hexdigest()


class NoticeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / 'terms'
        self.target.write_bytes(b'original')

    def test_recovers_from_short_outage(self):
        outage = HTTPError(URL, 503, 'unavailable', {}, None)
        with patch('time.sleep') as sleep, patch('urllib.request.urlopen',
                side_effect=[outage, TimeoutError(), BytesIO(DATA)]) as fetch:
            download(URL, self.target, SHA)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(self.target.read_bytes(), DATA)

    def test_bounded_failures_do_not_replace_previous_notice(self):
        for code, tries in ((404, 1), (429, 3), (502, 3)):
            with self.subTest(status=code), patch('time.sleep'), patch(
                    'urllib.request.urlopen', side_effect=HTTPError(URL, code, 'error', {}, None)) as fetch:
                with self.assertRaises(HTTPError):
                    download(URL, self.target, SHA)
                self.assertEqual(fetch.call_count, tries)
                self.assertEqual(self.target.read_bytes(), b'original')
        with patch('time.sleep'), patch('urllib.request.urlopen', side_effect=URLError('offline')) as fetch:
            with self.assertRaises(URLError):
                download(URL, self.target, SHA)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(self.target.read_bytes(), b'original')

    def test_rejects_replaced_truncated_or_oversized_terms(self):
        for bad in (b'', b'<html>error', DATA[:-1], b'X' * (notices['LIMIT'] + 1)):
            with patch('urllib.request.urlopen', return_value=BytesIO(bad)) as fetch:
                with self.assertRaises(ValueError):
                    download(URL, self.target, SHA)
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(self.target.read_bytes(), b'original')
