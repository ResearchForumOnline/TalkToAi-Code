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
VERSION = '0.1.14'
RELEASE = 'https://github.com/ResearchForumOnline/ZMath-Code/releases/download/v' + VERSION + '/'
ARCHIVES = {
    # Checksums of the official archives on GitHub, independent of the build environment.
    'zmath-0.1.14-darwin-amd64.tar.gz': 'c8d2f892814c1325d026d1e14caaf6ae43e1b57a5296670debd1c147f65ce83f',
    'zmath-0.1.14-darwin-arm64.tar.gz': 'a465acdcc34d3706fa3c2b1f5bc898005c7c7c690c4ad2e30528c59daa417f09',
    'zmath-0.1.14-linux-amd64.tar.gz': '2c8aa7151f1618e16fc2492b8185c8e54f15ddfbef63a79a0d13a54f46ba9182',
    'zmath-0.1.14-linux-arm64.tar.gz': 'e8185a84b123c14eaeebec92a0102a20c6778280ba193daf36f77300ca2afd99',
    'zmath-0.1.14-windows-amd64.zip': 'f95836a6adfa5256ba61627229405e545a941461ecbcaa312915a63c7e63a214',
    'zmath-0.1.14-windows-arm64.zip': '1d82bd8e39c523211438c336a4b00ad012e371e364ccd8e01b26a92fd201900c',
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
        request.update(entry='ready', vectors=[[10, 21]],
                       source='fn ready(load: vec) -> i64:\n    return load[len(load) - 1] - load[0]\n')
        answer = json.loads(invoke('bridge', input=(json.dumps(request)+'\n').encode('ascii')))
        if answer.get('ok') is not True or answer.get('value') != 11 or answer.get('type') != 'i64':
            raise RuntimeError('Invalid packaged ZMath vector bridge reply')
        invoke('new', 'views', 'sample')
        if invoke('run', 'sample/views.zm').strip() != b'5':
            raise RuntimeError('Invalid ZMath typed matrix example')
        print(version, 'V14 bridge and typed matrix example passed')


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
    # Verify the checked-in decision modules on every release platform.
    subprocess.run([sys.executable, '-I', '-B', ROOT / 'native/zmath/check_hosts.py',
                    str(dest.resolve())], check=True, timeout=90)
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
