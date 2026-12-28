"""Verify the optional release compiler staging without installing or downloading anything."""
import hashlib
import io
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile


class CompilerStageTests(unittest.TestCase):
    def setUp(self):
        self.mod = runpy.run_path(str(Path(__file__).resolve().parent/'scripts/stage-zmath.py'))
        self.name = self.mod['platform_label']()
        self.stage = self.mod['stage']
        self.load = self.mod['extract']
        self.table = self.mod['ARCHIVES']

    def bundle(self, windows, missing=None, incorrect=None):
        label = f"zmath-{self.mod['VERSION']}-" + ('windows-amd64' if windows else 'linux-amd64')
        name = label + ('.zip' if windows else '.tar.gz')
        fake = 'zmath.exe' if windows else 'zmath'
        files = {n: (self.mod['ROOT']/'native/zmath/ZMath-Code'/n).read_bytes()
                 for n in self.mod['NOTICES']}
        files[fake] = b'fixture'
        if missing:
            del files[missing]
        if incorrect:
            files[incorrect] = b'changed notice'
        files['../../unexpected'] = b'ignored'
        buf = io.BytesIO()
        if windows:
            with zipfile.ZipFile(buf,'w') as z:
                for key,data in files.items():
                    info = zipfile.ZipInfo(label+'/'+key)
                    info.external_attr = 0o100644 << 16
                    z.writestr(info,data)
        else:
            with tarfile.open(fileobj=buf,mode='w:gz') as t:
                for key,data in files.items():
                    info = tarfile.TarInfo(label+'/'+key)
                    info.size = len(data)
                    t.addfile(info,io.BytesIO(data))
        payload = buf.getvalue()
        self.table[name] = hashlib.sha256(payload).hexdigest()
        return payload,name

    def test_digest_and_notices_are_required_before_any_execution(self):
        for windows in (False, True):
            data,name = self.bundle(windows)
            self.assertEqual(self.load(data,name),b'fixture')
            with self.assertRaisesRegex(ValueError,'checksum'):
                self.load(data+b'changed',name)
            with self.assertRaisesRegex(ValueError,'Incomplete'):
                self.load(*self.bundle(windows,missing='NOTICE'))
            with self.assertRaisesRegex(ValueError,'notices'):
                self.load(*self.bundle(windows,incorrect='LICENSE-GO'))

    def test_build_fails_if_the_compiler_file_already_differs(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            data,name = self.bundle(self.mod['EXE'].endswith('.exe'))
            source = folder/name
            source.write_bytes(data)
            target = folder/'private'/'bin'
            with patch.dict(self.stage.__globals__, {
                'platform_label':lambda:name.removesuffix('.zip').removesuffix('.tar.gz'),
                'check':lambda exe: self.assertEqual(exe.read_bytes(),b'fixture')}):
                with patch('urllib.request.urlopen',side_effect=AssertionError('Offline')), \
                        patch('subprocess.run') as verify:
                    exe = self.stage(target,source)
                    self.assertIn('check_hosts.py', str(verify.call_args.args[0][-2]))
                    self.assertEqual(verify.call_args.args[0][-1], str(exe.resolve()))
                    self.assertEqual(self.stage(target,source),exe)
                    self.assertFalse((folder/'unexpected').exists())
                    exe.write_bytes(b'keep')
                    with self.assertRaises(FileExistsError):
                        self.stage(target,source)
                    self.assertEqual(exe.read_bytes(),b'keep')

    def test_source_kit_includes_local_native_headers(self):
        import re
        import install_source as kit
        files = set(kit.BUILD_FILES).union(kit.runtime_files())
        for name in files:
            if not name.startswith('native/') or not name.endswith(('.cpp', '.h', '.hpp')):
                continue
            path = kit.ROOT / name
            for include in re.findall(r'^\s*#include\s*"([^"]+)"', path.read_text('utf8'), re.M):
                with self.subTest(source=name, header=include):
                    self.assertIn((Path(name).parent / include).as_posix(), files)

    def test_build_rejects_unknown_target(self):
        with patch.dict(self.stage.__globals__,{'platform_label':lambda:'unsupported'}):
            with self.assertRaisesRegex(ValueError,'No pinned archive'):
                self.stage(Path('unused'),'release')
