"""Stage an optional, pinned ZMath CLI for desktop builds. Never used at runtime.

Set TALKTOAI_ZMATH_ARCHIVE to a reviewed archive path for an offline build,
or to 'release' for the official distribution download. The same checks apply.
"""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
from urllib.request import urlopen
import zipfile


ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.1.11'
RELEASE = 'https://github.com/ResearchForumOnline/ZMath-Code/releases/download/v' + VERSION + '/'
ARCHIVES = {
    # Checksums of the official archives on GitHub, independent of the build environment.
    'zmath-0.1.11-darwin-amd64.tar.gz': '723272f29ca875d2a832b082292ed7b12f6948b451e14c909e3d6e305093ecd4',
    'zmath-0.1.11-darwin-arm64.tar.gz': 'e985dc7dfd902f49878920e280aa41b19a371e112f99b035ababfc56891e289f',
    'zmath-0.1.11-linux-amd64.tar.gz': 'e7dc1d06d0565060bef6fda135dcaa7c40fc83e2bfd22d4170f21c9e6766e973',
    'zmath-0.1.11-linux-arm64.tar.gz': 'cf8fb827851952da7202bd45848fd50e2e02b57df1515bd95bb92e27e126dca5',
    'zmath-0.1.11-windows-amd64.zip': '35c8dc25a2cf198601f13c7a24264afe3ad00d64f9f703ea247804d84be331f2',
    'zmath-0.1.11-windows-arm64.zip': 'e382b5f775b92b8e5748df46d51a8dec936ef457e7cce8cde15d8b0f7b535ca3',
}
NOTICES = ('LICENSE', 'NOTICE', 'LICENSE-GO', 'LICENSE-SYS', 'LICENSE-TERM')
LIMIT = 16 * 1024 * 1024
EXE = 'zmath.exe' if os.name == 'nt' else 'zmath'


def platform_label():
    arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64',
            'arm64': 'arm64'}.get(platform.machine().lower())
    system = {'win32': 'windows', 'darwin': 'darwin', 'linux': 'linux'}.get(sys.platform)
    if not arch or not system:
        raise RuntimeError('Unsupported ZMath desktop target')
    return f'zmath-{VERSION}-{system}-{arch}'


def extract(payload, name):
    """Read just the regular file and notices. Archive-controlled paths are never written."""
    if not payload or len(payload) > LIMIT or sha256(payload).hexdigest() != ARCHIVES.get(name):
        raise ValueError('ZMath release archive checksum mismatch')
    windows = name.endswith('.zip')
    label = name.removesuffix('.zip' if windows else '.tar.gz')
    binary = 'zmath.exe' if windows else 'zmath'
    wanted = (binary, *NOTICES)
    using = io.BytesIO(payload)
    found = {}
    with (zipfile.ZipFile(using) if windows else tarfile.open(fileobj=using, mode='r:gz')) as source:
        for info in (source.infolist() if windows else source.getmembers()):
            member = info.filename if windows else info.name
            key = member.removeprefix(label + '/')
            if key not in wanted or member != label + '/' + key:
                continue
            size = info.file_size if windows else info.size
            regular = ((info.external_attr >> 16) & 0o170000) == 0o100000 if windows else info.isfile()
            if key in found or not regular or not 0 < size <= LIMIT:
                raise ValueError('Unexpected compiler member')
            data = source.read(info) if windows else source.extractfile(info).read()
            if len(data) != size:
                raise ValueError('Truncated compiler member')
            found[key] = data
    if set(found) != set(wanted):
        raise ValueError('Incomplete ZMath distribution')
    for filename in NOTICES:
        local = (ROOT / 'native/zmath/ZMath-Code' / filename).read_bytes()
        if found[filename].replace(b'\r\n', b'\n') != local.replace(b'\r\n', b'\n'):
            raise ValueError(f'Update the bundled ZMath notices before building ({filename})')
    return found[binary]


def check(exe):
    """Exercise the actual stdio bridge from a disposable directory outside a project."""
    import tempfile
    exe = Path(exe).resolve(strict=True)
    if not exe.is_file() or not os.access(exe, os.X_OK):
        raise RuntimeError('ZMath executable missing or unavailable')
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR') if k in os.environ}
    with tempfile.TemporaryDirectory() as folder:
        def invoke(*args, **kw):
            return subprocess.run([exe, *args], cwd=folder, capture_output=True, check=True,
                                  timeout=25, env=env, **kw).stdout
        version = invoke('version').decode('ascii').strip()
        if version != 'ZMath Code ' + VERSION + ' ' + platform_label().removeprefix('zmath-'+VERSION+'-').replace('-', '/'):
            raise RuntimeError('Unexpected compiler version or platform')
        request = dict(action='run', language='zm', entry='main', args=[], vectors=[],
                       source='fn main() -> i64:\n    return unv14(v14(21)) - 16\n')
        answer = json.loads(invoke('bridge', input=(json.dumps(request)+'\n').encode('ascii')))
        if answer.get('ok') is not True or answer.get('value') != 5 or answer.get('type') != 'i64':
            raise RuntimeError('Invalid packaged ZMath bridge reply')
        print(version, 'V14 bridge passed')


def stage(folder, archive):
    label = platform_label()
    name = label + ('.zip' if os.name == 'nt' else '.tar.gz')
    if name not in ARCHIVES:
        raise ValueError('No pinned archive for this ZMath target')
    if archive == 'release':
        with urlopen(RELEASE + name, timeout=90) as response:
            if not response.geturl().startswith('https://'):
                raise ValueError('ZMath download must use HTTPS')
            data = response.read(LIMIT + 1)
    else:
        path = Path(archive).expanduser().resolve(strict=True)
        if not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError('Expected a signed-off ZMath release archive')
        data = path.read_bytes()
    compiler = extract(data, name)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / EXE
    if dest.is_symlink():
        raise ValueError('Refusing to stage the compiler on a link')
    if dest.exists():
        if not dest.is_file() or dest.read_bytes() != compiler:
            raise FileExistsError('Use a new ZMath staging directory')
    else:
        with dest.open('xb') as out:
            out.write(compiler)
    dest.chmod(0o755)
    check(dest)
    return dest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument('--out', type=Path)
    args.add_argument('--check', type=Path)
    options = parser.parse_args()
    if options.check:
        check(options.check)
    else:
        stage(options.out, os.environ['TALKTOAI_ZMATH_ARCHIVE'])
