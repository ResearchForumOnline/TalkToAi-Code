import hashlib
import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from updates import select_release, download_release, version_tuple, is_store_package, REPO

class UpdatesTests(unittest.TestCase):
    def test_store_package_detection(self):
        with patch('updates.sys.platform','linux'):
            self.assertFalse(is_store_package())
        with patch('updates.sys.platform','win32'), patch('updates.ctypes.windll', create=True) as dll:
            dll.kernel32.GetCurrentPackageFullName.return_value=15700
            self.assertFalse(is_store_package())
            dll.kernel32.GetCurrentPackageFullName.return_value=122
            self.assertTrue(is_store_package())
    def release(self):
        tag='v0.3.0-preview'; name='TalkToAi-Code-0.3.0-Windows-Setup.exe'
        return select_release(dict(tag_name=tag,assets=[dict(name=name,browser_download_url=f'{REPO}/releases/download/{tag}/{name}',digest='sha256:'+hashlib.sha256(b'test').hexdigest())]))
    def test_versions_and_assets(self):
        with patch('updates.VERSION','0.2.5'):self.assertTrue(self.release()['newer'])
        with patch('updates.VERSION','0.3.0'):self.assertFalse(self.release()['newer'])
        self.assertGreater(version_tuple('0.10.0'),version_tuple('0.9.0'))
        with self.assertRaises(ValueError):select_release(dict(tag_name='v0.3.0-preview',assets=[]))
    def test_check_release_selects_only_public_stable_installers(self):
        from updates import check_release
        def row(version, **flags):
            name = f'TalkToAi-Code-{version}-Windows-Setup.exe'
            url = f'{REPO}/releases/download/v{version}/{name}'
            return dict(tag_name='v'+version, assets=[dict(name=name, browser_download_url=url)], **flags)
        hidden = [row('99.0.0', prerelease=True), row('98.0.0', draft=True)]
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(hidden).encode())):
            with self.assertRaisesRegex(ValueError, 'No published Windows installer'):
                check_release()
        listed = hidden + [row('9.8.0'), row('9.9.4', prerelease=False, draft=False)]
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(listed).encode())):
            self.assertEqual(check_release()['version'], '9.9.4')

    def test_verified_download(self):
        with tempfile.TemporaryDirectory() as folder, patch('urllib.request.urlopen',return_value=io.BytesIO(b'test')):
            self.assertEqual(Path(download_release(self.release(),folder)).read_bytes(),b'test')
    def test_corruption_discards_file(self):
        with tempfile.TemporaryDirectory() as folder, patch('urllib.request.urlopen',return_value=io.BytesIO(b'corrupt')):
            with self.assertRaises(ValueError):download_release(self.release(),folder)
            self.assertEqual(list(Path(folder).iterdir()),[])
    def test_missing_digest_and_wrong_host_rejected(self):
        release=self.release();release['digest']=None
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):download_release(release,folder)
            release=self.release();release['url']='https://example.com/program.exe'
            with self.assertRaises(ValueError):download_release(release,folder)
