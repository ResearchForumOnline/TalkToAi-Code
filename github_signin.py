"""Connect through the official GitHub CLI's browser approval flow."""
import hashlib
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

from github_connector import TOKEN, _api, signed_in_token


DEVICE_URL = 'https://github.com/login/device'
VERSION = '2.106.1'
# SHA-256 values published on the matching cli/cli GitHub release.
ARCHIVES = {
    'windows_amd64.zip': '13a7ffb0aee8d0a172a6749916dd6d7b6b5013d4c3b08ef0533c6be769f61425',
    'windows_arm64.zip': 'b52787c41fe94a0b38b33c703e24214fc74b05181f9f64d3c628e720e6867396',
    'macOS_arm64.zip': '629e8b6ea3d0e915091e65ef6477515c839885eba7c188383dc8773702c746d1',
    'macOS_amd64.zip': '58e9120d5a62718d5e9f467478e58177fe27a5764c421181742bcd10d961a5ba',
    'linux_amd64.tar.gz': '1bbab1a7006c882dcfb729ea48dd592958b0a681b38da26692018f941955266d',
    'linux_arm64.tar.gz': 'b661012cb007e5bb27ddc95946c1a4280d266f93af0c99cae7623b7480b72024',
}
BINARIES = {
    'windows_amd64.zip': '2dba4233aa9e8ae3d4b779ea575d2fcc12641f6ef077fd4febe5e8fb1b895f62',
    'windows_arm64.zip': 'b5e82e2f0bd381a1314e9f9485a9da4beb843344c59ca0baa579fa68651e290e',
    'macOS_arm64.zip': '9b753a3e6951c3facc7abe565d7f27274df7738d99f1c5ac00ab6a4791da6ff8',
    'macOS_amd64.zip': '29c91597cc32aecf61dfc950bee5cfcc11440d31bd2fcdc13d1d291fbc3f9d0a',
    'linux_amd64.tar.gz': 'd7c84653fee9e492ca7da25ba8619635e9d7b6d6d7ce3f1f0e0dea67bb61675c',
    'linux_arm64.tar.gz': '0e0c50a8a5793ae2b65bde9bf55644f90da090dac8f94846f4f260b86093d8b9',
}


def official_cli(state, cancel, status):
    installed = shutil.which('gh')
    if installed:
        return installed
    system = {'win32': 'windows', 'darwin': 'macOS', 'linux': 'linux'}.get(sys.platform)
    from hardware_probe import machine_name
    arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(machine_name().lower())
    archive = f'{system}_{arch}' + ('.tar.gz' if system == 'linux' else '.zip')
    if archive not in ARCHIVES:
        raise ValueError('Install GitHub CLI for this computer or use the fine-grained token option in Connections.')
    folder = Path(state) / 'tools' / 'github-cli' / VERSION
    exe = 'gh.exe' if system == 'windows' else 'gh'
    dest = folder / exe
    if dest.is_file() and not dest.is_symlink():
        with dest.open('rb') as saved:
            sha = hashlib.sha256()
            while chunk := saved.read(1024 * 1024):
                if cancel.is_set():
                    raise InterruptedError()
                sha.update(chunk)
        if sha.hexdigest() == BINARIES[archive]:
            return str(dest)
    folder.mkdir(parents=True, exist_ok=True)
    asset = f'gh_{VERSION}_{archive}'
    url = f'https://github.com/cli/cli/releases/download/v{VERSION}/{asset}'
    status('Downloading the official GitHub CLI for browser sign-in…')
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        download = Path(temporary) / 'archive'
        sha = hashlib.sha256()
        with urlopen(Request(url, headers={'User-Agent': 'TalkToAi-Code'}), timeout=20) as response, download.open('wb') as out:
            while chunk := response.read(256 * 1024):
                if cancel.is_set():
                    raise InterruptedError()
                if out.tell() + len(chunk) > 64 * 1024 * 1024:
                    raise ValueError('GitHub CLI exceeded the expected download size.')
                sha.update(chunk)
                out.write(chunk)
        if sha.hexdigest() != ARCHIVES[archive]:
            raise ValueError('The GitHub CLI download did not match its release checksum. Retry the connection.')
        binary = Path(temporary) / exe
        if archive.endswith('.zip'):
            with ZipFile(download) as zipped:
                name, = (name for name in zipped.namelist() if name == f'bin/{exe}' or name.endswith(f'/bin/{exe}'))
                with zipped.open(name) as source, binary.open('wb') as out:
                    shutil.copyfileobj(source, out)
        else:
            with tarfile.open(download, 'r:gz') as tar:
                member = tar.getmember(f'gh_{VERSION}_{system}_{arch}/bin/gh')
                with tar.extractfile(member) as source, binary.open('wb') as out:
                    shutil.copyfileobj(source, out)
        binary.chmod(0o755)
        if cancel.is_set():
            raise InterruptedError()
        os.replace(binary, dest)
    return str(dest)


def account_name(token):
    account = _api('/user', token)
    login = account.get('login') if isinstance(account, dict) else None
    if not isinstance(login, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', login):
        raise ValueError('GitHub could not verify the connected account.')
    return login


def connect(state, cancel, status, show_device, current=''):
    """Return a verified credential to the UI only. CLI output is never logged."""
    try:
        token = current or signed_in_token(interactive=False)
    except (OSError, subprocess.TimeoutExpired):
        token = current
    if token:
        try:
            return token, account_name(token)
        except ValueError:
            pass  # An expired local credential can be replaced by browser sign-in.
    if cancel.is_set():
        raise InterruptedError()
    cli = official_cli(state, cancel, status)
    options = dict(cwd=Path.home(), env={**os.environ, 'GH_PROMPT_DISABLED': '1', 'NO_COLOR': '1',
                   'GH_NO_UPDATE_NOTIFIER': '1'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def saved_token():
        result = subprocess.run([cli, 'auth', 'token', '--hostname', 'github.com'], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=15, **options)
        value = result.stdout.strip()
        return value if result.returncode == 0 and TOKEN.fullmatch(value) else ''

    token = saved_token()
    if token:
        try:
            return token, account_name(token)
        except ValueError:
            pass
    for name in ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_DEBUG'):
        options['env'].pop(name, None)
    status('Waiting for GitHub browser approval…')
    command = [cli, 'auth', 'login', '--web', '--hostname', 'github.com', '--git-protocol', 'https']
    help_text = subprocess.run([cli, 'auth', 'login', '--help'], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=10, **options).stdout
    if '--clipboard' in help_text:
        command.append('--clipboard=false')
    with subprocess.Popen(command,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding='utf-8', errors='replace', **options) as process:
        # Read only the device code. All other process output stays off the bus.
        signals = Queue()
        def read_code():
            for line in process.stdout:
                match = re.search(r'\bone-time code(?::\s*|\s+\()([A-Z0-9]{4}-[A-Z0-9]{4})(?:\)|\s*$)', line, re.I)
                if match:
                    signals.put(match[1])
            signals.put(None)
        reader = threading.Thread(target=read_code, daemon=True)
        reader.start()
        deadline = time.monotonic() + 900
        try:
            while True:
                if cancel.is_set():
                    raise InterruptedError()
                if time.monotonic() >= deadline:
                    raise ValueError('GitHub sign-in expired. Ask to connect again for a new code.')
                try:
                    code = signals.get(timeout=.2)
                except Empty:
                    continue
                if code is None:
                    break
                show_device(code)
            if process.wait(timeout=5):
                raise ValueError('GitHub sign-in was cancelled, expired or declined. Ask to connect again.')
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join(timeout=2)
            process.stdout.close()
    if cancel.is_set():
        raise InterruptedError()
    token = saved_token()
    if not token:
        raise ValueError('GitHub CLI could not retrieve the approved sign-in. Check your system credential store.')
    return token, account_name(token)
