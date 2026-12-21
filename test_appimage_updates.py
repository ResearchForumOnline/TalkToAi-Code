import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import appimage_updates as au

HEADER = b'\x7fELF\x02\x01\x01\x00AI\x02' + bytes(7) + b'\x3e\x00'
IMAGE = HEADER + b'example payload'

def sample(v='99.0.1', data=IMAGE):
    name = f'TalkToAi-Code-{v}-x86_64.AppImage'
    return dict(tag_name='v'+v, assets=[dict(name=name, size=len(data),
        browser_download_url=f'{au.REPO}/releases/download/v{v}/{name}',
        digest='sha256:'+hashlib.sha256(data).hexdigest())])

class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.release = au.select_image(sample())
        self.path = self.root/'My program.AppImage'
        self.path.write_bytes(HEADER+b'old')
        self.path.chmod(0o700)

    def test_releases(self):
        self.assertTrue(self.release['newer'])
        self.assertFalse(au.select_image(sample(au.VERSION))['newer'])
        for mutate in [dict(prerelease=True),dict(draft=True),dict(tag_name='v1.0.1-rc'),dict(assets=[])]:
            with self.assertRaises(ValueError):
                au.select_image(sample() | mutate)
        for key,val in [('digest','sha256:123'),('size',-5),('size',True),('browser_download_url','https://example.org/'),('name','other.exe')]:
            entry = sample()
            entry['assets'][0][key] = val
            with self.assertRaises(ValueError):
                au.select_image(entry)
        entries = [sample(),sample('100.0.0')|dict(prerelease=True),sample('88.1.0')]
        with patch('urllib.request.urlopen',return_value=io.BytesIO(json.dumps(entries).encode())):
            self.assertEqual(au.check_images(),self.release)

    def fetch(self, data, info=None, host='release-assets.githubusercontent.com'):
        response=io.BytesIO(data)
        response.geturl=lambda: 'https://'+host+'/asset'
        with patch('urllib.request.urlopen',return_value=response):
            return Path(au.download_image(info or self.release,self.root))

    def test_download(self):
        self.assertEqual(self.fetch(IMAGE).read_bytes(),IMAGE)
        for chunk in [IMAGE[:-1], IMAGE + b'X', IMAGE[:-1]+b'Z']:
            with self.assertRaises(ValueError):
                self.fetch(chunk)
        with self.assertRaises(ValueError):
            self.fetch(IMAGE,host='example.org')
        data=bytes(len(IMAGE))
        with self.assertRaises(ValueError):
            self.fetch(data,au.select_image(sample(data=data)))
        with self.assertRaises(ValueError):
            self.fetch(IMAGE,au.select_image(sample(au.VERSION)))
        self.assertFalse(list(self.root.glob('*.part')))

    @unittest.skipUnless(os.name=='posix','POSIX installation semantics')
    def test_identification(self):
        exe = self.root/'usr/bin/TalkToAiCode'
        exe.parent.mkdir(parents=True)
        exe.touch()
        with patch('sys.platform','linux'),patch('platform.machine',return_value='x86_64'),patch('sys.frozen',True,create=True),patch('sys.executable',str(exe)),patch.dict(os.environ,APPIMAGE=str(self.path),APPDIR=str(self.root)):
            self.assertEqual(au.current_image(),self.path)
            with patch('sys.frozen',False):
                self.assertIsNone(au.current_image())

    @unittest.skipUnless(os.name=='posix','POSIX installation semantics')
    def test_install(self):
        staged=self.fetch(IMAGE)
        old=self.path.read_bytes()
        with patch('appimage_updates.current_image',return_value=self.path):
            self.root.chmod(0o777)
            with self.assertRaises(PermissionError):
                au.install_image(self.path,staged,self.release)
            self.root.chmod(0o700)
            staged.write_bytes(old)
            with self.assertRaises(ValueError):
                au.install_image(self.path,staged,self.release)
            staged=self.fetch(IMAGE)
            with patch('os.replace',side_effect=OSError('busy')),self.assertRaises(OSError):
                au.install_image(self.path,staged,self.release)
            self.assertEqual(self.path.read_bytes(),old)
            backup=au.install_image(self.path,staged,self.release)
            self.assertEqual(backup.read_bytes(),old)
            self.assertEqual(self.path.read_bytes(),IMAGE)
            self.assertTrue(os.access(self.path,os.X_OK))
            with self.assertRaises(FileExistsError):
                au.install_image(self.path,staged,self.release)
            self.assertEqual(backup.read_bytes(),old)

    def test_unrecognized_appimage(self):
        with patch('appimage_updates.current_image',return_value=None),self.assertRaises(ValueError):
            au.install_image(self.path,self.fetch(IMAGE),self.release)
