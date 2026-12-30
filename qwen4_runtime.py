"""Verified Qwen4 single-file and split GGUFs and a private llama.cpp server."""
import atexit
from contextlib import contextmanager
import ctypes.util
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from weakref import WeakKeyDictionary
import zipfile

from inkling_models import _usable
from inkling_runtime import _choose_port, _digest, _download_pinned_archive, _log_tail, _request_local_json
from model_library import (MUSE_Q_MODELS, SPECTRAMIND_Q_MODEL, DownloadCancelled, ModelFile, NATIVE_QWEN_MODELS, QWEN4_MODEL,
                           QWEN4_RESEARCH_MODEL, QWEN4_RESEARCH_V1_MODEL, QWEN4_RUNTIME_MODEL, download_files)
from model_storage import _plain, display_path, library_root, storage_lock
from providers import ProviderProfile, forget_session_api_key, store_api_key


QWEN4_LABEL = 'Qwen4 35B A3B'
QWEN4_REPO = 'unsloth/Qwen4-35B-A3B-GGUF'
QWEN4_REVISION = 'a1d33fca9a3f7cab8a959f600ff3afb9a02d3aa3'
QWEN4_CONTEXT = 8192
ENGINE_TAG = 'b12969'
ENGINE_RELEASE = f'https://github.com/ggml-org/llama.cpp/releases/download/{ENGINE_TAG}'
# Official release asset lengths and digests published by ggml-org.
ENGINES = {
    'win-vulkan-x64': (38_595_017, '3fee05b4c7123a20a4a4c314b117ad87c31191565ed5baf84af90ee0766a344f'),
    'win-cpu-x64': (25_598_165, 'c0a96cbe0db84bcaf9f7cd3d45b564320a33b5cfb44f3ddd258faa57fb0fe0e7'),
    'win-cpu-arm64': (13_533_041, '904ac36a348feb6d2be5f3c58b0251d37fd3245f6ef18e658499cf8841952df5'),
    'macos-arm64': (17_066_056, 'e0cc727cd259ab9d6019c42fac923bada1ea6b99399922ee80b0ade3f4ed61f9'),
    'macos-x64': (12_778_284, '4f721762584e9b7d237e82dbec634aad57b80c05ac9723948316ad5f413c3185'),
    'ubuntu-vulkan-x64': (36_504_277, '0c2a4668bb8d1dc2cf968796620966e73faaae23dc652b279cc718fa538e3da0'),
    'ubuntu-x64': (23_769_842, '12681bb29e1691d88f2687f7aaed3fae4a22195fa47c395335b12ec57c0dec86'),
    'ubuntu-arm64': (19_312_648, 'fb1c8c29ffc6c9caa23ada6b3c0263179e74f49a79f6332195ac2c9a6e159a0a'),
}
QWEN4_FILES = (
    ModelFile('UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf', 18_288_935_008,
              '63ad2e3c3a7c34cc35d68f94e57a9de3b809831f869510fc2a31663874f21f74'),
    ModelFile('UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00002-of-00002.gguf', 11_520_258_240,
              '419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4'),
)
EDITIONS = {
    SPECTRAMIND_Q_MODEL: ('SpectraMind Q ZChip · Fit 3', 'shafire/SpectraMind-Q-ZChip-GGUF',
                          '2f5f32af3dc60094c353c0866d1c215429d9804d',
                          (ModelFile('SpectraMind-Q-ZChip-Fit3-UD-IQ3_S.gguf', 30_130_932_032,
                                     '75bba0741abaccc7b28513815943cce13413792bbaf8ab43ef89161b577075bb'),)),
    'muse-q-q4': ('Muse Q Q4_K_M', 'shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF',
                  '253f4db5c9a1497457da633e0e79b8d8e1d6717a',
                  (ModelFile('SpectraMind-Q-Muse-Glimmer-1.5-30B-Q4_K_M.gguf', 18_159_501_888,
                             'f895f711c3ec3c34449bfdd67bce1dcd56999243f50bcf99f2a027a4ad6e1439'),)),
    'muse-q-q5': ('Muse Q Q5_K_M', 'shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF',
                  '253f4db5c9a1497457da633e0e79b8d8e1d6717a',
                  (ModelFile('SpectraMind-Q-Muse-Glimmer-1.5-30B-Q5_K_M.gguf', 20_769_079_872,
                             '55709b248f750907907c630f296dd9743ad5dad6f8656672c129ce96b3e72e28'),)),
    'muse-q-q3': ('Muse Q Q3_K_M', 'shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF',
                  '253f4db5c9a1497457da633e0e79b8d8e1d6717a',
                  (ModelFile('SpectraMind-Q-Muse-Glimmer-1.5-30B-Q3_K_M.gguf', 15_149_552_192,
                             '9f61888968856dda88b73463cbed8515447b40ceff2eadb944a07c66d7bfda78'),)),
    QWEN4_RESEARCH_MODEL: ('TalkToAi Qwen4 Research v2', 'shafire/Qwen4-35B-A3B-TALKTOAICODE-Research-v2-GGUF',
                          '94b8ee2bc7899a7ee3018912f6f18d50e93ac065',
                          (ModelFile('Qwen4-TALKTOAICODE-Research-v2.gguf', 31_343_941_472,
                                     'e741064c73367d850b02d30e7d757fc642990d54cd85d930865238308621ee31'),)),
    QWEN4_RESEARCH_V1_MODEL: ('TalkToAi Qwen4 Research v1', 'shafire/Qwen4-35B-A3B-TALKTOAICODE-Research-GGUF',
                          '374d26cc83f651f17c18aa4c6778040977c46bb6',
                          (ModelFile('Qwen4-TALKTOAICODE-Research-Merged.gguf', 31_343_941_472,
                                     '28ec679e8a52612112a8858b7447ac4919870c41f30ac325ba51aa6118a208b6'),)),
    QWEN4_RUNTIME_MODEL: ('Qwen4 TALKTOAICODE Runtime', 'shafire/Qwen4-35B-A3B-Uncensored-TALKTOAICODE',
                         '21bbb10a344c1c28c8a154759034372a4b7f543e',
                         (ModelFile('Qwen4-35B-A3B-Uncensored-TALKTOAICODE-IQ3_S-1File-Runtime.gguf', 31_088_351_168,
                                    '14cbfbc84adc7171541088dde86b54db70b4c4669c38760b4cdd1d054c922097'),)),
}


def edition(model):
    if model == QWEN4_MODEL:
        return QWEN4_LABEL, QWEN4_REPO, QWEN4_REVISION, QWEN4_FILES
    return EDITIONS[model]


def receipt_name(model):
    # Saved route IDs remain stable. A pre-ZChip build keeps its own receipt.
    if model == SPECTRAMIND_Q_MODEL:
        return '.spectramind-q-zchip-fit3-verified.json'
    return '.qwen4-verified.json' if model == QWEN4_MODEL else f'.{model}-verified.json'


QWEN4_EXPORTS = {f'{repo}/{revision}/{file.name}': model
                 for model in NATIVE_QWEN_MODELS for _, repo, revision, files in (edition(model),) for file in files}
_live_profiles = WeakKeyDictionary()
_profiles_lock = threading.Lock()


def _first_shard(root, model=QWEN4_MODEL):
    _, repo, revision, files = edition(model)
    return _usable(root / repo / revision / files[0].name)


def owns_local_profile(profile, url, model):
    """Only a live native server started by this app is eligible for local-only workers."""
    if not isinstance(profile, ProviderProfile) or model not in NATIVE_QWEN_MODELS or profile.model != model or profile.base_url != url:
        return False
    with _profiles_lock:
        process = _live_profiles.get(profile)
        return process is not None and process.poll() is None


def download_qwen4(root, cancel, notify, model=QWEN4_MODEL):
    """Fetch the pinned single GGUF or every required shard of the split edition."""
    _, repo, revision, files = edition(model)
    def verified(folder):
        _save_receipt(folder, cancel, model)
    _, paths = download_files(repo, revision, files, root, '', cancel, notify, bounded='parallel', on_verified=verified)
    return paths[0]


def _platform_engine(cpu=False):
    from hardware_probe import machine_name
    machine = machine_name().lower()
    arch = {'aarch64': 'arm64', 'arm64': 'arm64', 'x86_64': 'x64', 'amd64': 'x64'}.get(machine)
    if sys.platform == 'win32':
        vulkan = not cpu and arch == 'x64' and (Path(os.environ.get('SystemRoot', 'C:/Windows')) /
                                                 'System32' / 'vulkan-1.dll').is_file()
        name = f'win-{"vulkan" if vulkan else "cpu"}-{arch}'
    elif sys.platform == 'darwin':
        name = f'macos-{arch}'
    else:
        vulkan = sys.platform.startswith('linux') and not cpu and arch == 'x64' and ctypes.util.find_library('vulkan')
        name = f'ubuntu-{"vulkan-" if vulkan else ""}{arch}' if sys.platform.startswith('linux') else ''
    if name not in ENGINES:
        raise RuntimeError('Qwen4 one-click setup supports Windows, macOS and Linux on x64 or ARM64.')
    return name


def _check(cancel):
    if cancel.is_set():
        raise DownloadCancelled('Qwen4 setup stopped.')


def _stamps(root, model):
    records = []
    _, repo, revision, files = edition(model)
    for file in files:
        path = _plain(root / repo / revision / file.name)
        if not path.is_file():
            return None
        info = path.stat()
        if info.st_size != file.size:
            return None
        records.append([file.sha256, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino])
    return records


def installed_weights(folder, model=QWEN4_MODEL):
    """Check that every model file still matches the verified installation receipt."""
    try:
        root = library_root(folder)
        receipt = _plain(root / receipt_name(model))
        if not receipt.is_file() or receipt.stat().st_size > 4096:
            return None
        stamps = _stamps(root, model)
        if stamps and json.loads(receipt.read_text(encoding='utf-8')) == stamps:
            return _first_shard(root, model)
    except (OSError, ValueError):
        pass
    return None


def _verify_fit3_install(folder, weights, check, *, warm=False):
    from zchip_weights import Fit3Mismatch, verify_fit3
    root = library_root(folder)
    model = SPECTRAMIND_Q_MODEL
    before = _stamps(root, model)
    try:
        verify_fit3(weights, check, warm=warm)
    except Fit3Mismatch:
        # Silent corruption may leave stamps unchanged. Forget only this
        # installation's receipt, so setup hashes the GGUF before reuse.
        try:
            with storage_lock(root):
                if before and _stamps(root, model) == before and installed_weights(root, model) == weights:
                    _plain(root / receipt_name(model)).unlink(missing_ok=True)
        except OSError as error:
            raise ValueError('Fit 3 verification failed. Check library access and retry after other downloads finish.') from error
        raise
    if installed_weights(root, model) != weights:
        raise ValueError('Fit 3 changed during verification. Reinstall it under Models.')


def _runtime_member(name):
    # Select only plain basenames. Archive directory names never become local paths.
    return bool(re.fullmatch(r'llama-server(?:\.exe)?|(?:lib)?(?:ggml|llama(?:-common|-server-impl)?|mtmd|omp|ggml-[\w-]+)'
                             r'(?:[.\d]*\.dylib|\.dll|\.so(?:\.[\d.]+)?)', name))


@contextmanager
def _members(archive, windows):
    if windows:
        with zipfile.ZipFile(archive) as package:
            selected = [(item.filename, item.file_size, item) for item in package.infolist()
                        if _runtime_member(item.filename) and not item.is_dir()]
            yield selected, package.open
    else:
        with tarfile.open(archive, 'r:gz') as package:
            prefix = f'llama-{ENGINE_TAG}/'
            entries = {m.name.removeprefix(prefix): m for m in package.getmembers()
                       if m.name.startswith(prefix) and _runtime_member(m.name.removeprefix(prefix))}
            selected = []
            for name, item in entries.items():
                seen = set()
                while item.issym():
                    if item.linkname in seen or item.linkname not in entries:
                        raise ValueError('Invalid shared library link in the Qwen4 runtime archive.')
                    seen.add(item.linkname)
                    item = entries[item.linkname]
                if not item.isfile():
                    raise ValueError('Invalid shared library in the Qwen4 runtime archive.')
                selected.append((name, item.size, item))
            yield selected, package.extractfile


def ensure_engine(folder, cancel, notify, *, cpu=False):
    variant = _platform_engine(cpu)
    size, sha = ENGINES[variant]
    windows = variant.startswith('win-')
    name = f'llama-{ENGINE_TAG}-bin-{variant}.' + ('zip' if windows else 'tar.gz')
    root = _plain(library_root(folder) / f'runtime-{ENGINE_TAG}')
    server_name = 'llama-server.exe' if windows else 'llama-server'
    with storage_lock(root), tempfile.TemporaryDirectory(dir=root, prefix='.prepare-') as tmp:
        stage = Path(tmp)
        archive = _plain(root / name)
        verified = False
        if archive.is_file() and archive.stat().st_size == size:
            with archive.open('rb') as existing:
                verified = _digest(existing, cancel) == sha
        if not verified:
            transfer = stage / 'archive'
            _download_pinned_archive(transfer, name, size, sha, cancel, notify, 'Downloading Qwen4 llama.cpp ' + ENGINE_TAG,
                                     release_url=ENGINE_RELEASE, label='Qwen4')
            transfer.replace(archive)
        engine = _plain(root / variant)
        engine.mkdir(exist_ok=True)
        with _members(archive, windows) as (entries, opener):
            names = {name for name, _, _ in entries}
            if server_name not in names or len(names) != len(entries) or sum(n for _, n, _ in entries) > 512 * 1024**2:
                raise ValueError('The Qwen4 runtime archive has unexpected contents.')
            if any(p.name not in names for p in engine.iterdir()):
                raise ValueError('Unexpected files in the Qwen4 engine directory. Choose a clean model library.')
            for name, length, entry in entries:
                _check(cancel)
                path = _plain(engine / name)
                with opener(entry) as src:
                    if path.is_file() and path.stat().st_size == length:
                        with path.open('rb') as local:
                            if _digest(src, cancel) == _digest(local, cancel):
                                continue
                with opener(entry) as src, (stage / name).open('xb') as out:
                    shutil.copyfileobj(src, out, 1024**2)
                (stage / name).chmod(0o755)
                (stage / name).replace(path)
    return _usable(engine / server_name)


def _check_version(exe):
    try:
        version = subprocess.run([str(exe), '--version'], cwd=exe.parent, env=_environment(exe.parent, ''),
                                 capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError('The Qwen4 llama.cpp runner could not start on this operating system. ' + str(exc)) from exc
    output = (version.stdout + version.stderr).decode(errors='replace')
    if version.returncode or not re.search(r'\bbuild 12969\b', output):
        raise RuntimeError('The Qwen4 llama.cpp runner could not start on this operating system. '+output.strip()[-300:])


def import_edition(source, folder, model, cancel, notify):
    """Verify a previously downloaded single-file edition inside the selected library."""
    _, repo, revision, files = EDITIONS[model]
    item, = files
    root = library_root(folder)
    source = Path(source).resolve(strict=True)
    if not source.is_file() or source.stat().st_size != item.size:
        raise ValueError('This file does not match the published model size.')
    _check(cancel)
    with storage_lock(root), tempfile.TemporaryDirectory(dir=root, prefix='.verify-edition-') as tmp:
        existing = installed_weights(root, model)
        if existing and source.samefile(existing):
            return existing
        stage = Path(tmp) / item.name
        linked = True
        try:
            os.link(source, stage)
        except OSError:
            linked = False
            if shutil.disk_usage(root).free < item.size:
                raise ValueError('Select a model folder with enough free space to copy this GGUF.')
        # v1 and v2 have exactly the same size. Check the bytes even for renamed
        # imports, and hash while copying so another drive needs only one pass.
        from contextlib import nullcontext
        label = ('Verifying ' if linked else 'Copying and verifying ') + item.name
        notify(label, 0, item.size)
        digest = hashlib.sha256()
        done = 0
        last = time.monotonic()
        with (stage if linked else source).open('rb') as src, (nullcontext() if linked else stage.open('xb')) as dst:
            while data := src.read(8 * 1024 * 1024):
                _check(cancel)
                done += len(data)
                if done > item.size:
                    raise ValueError('The selected file changed during verification.')
                digest.update(data)
                if dst is not None:
                    dst.write(data)
                if time.monotonic() - last >= .15 or done == item.size:
                    notify(label, done, item.size)
                    last = time.monotonic()
        _check(cancel)
        if done != item.size or digest.hexdigest() != item.sha256:
            raise ValueError('The local GGUF does not match the published SHA-256 for ' + edition(model)[0] + '.')
        if existing:
            return existing
        target = _plain(root / repo / revision / item.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        _check(cancel)
        stage.replace(target)
        _save_receipt(root, cancel, model)
    return _usable(target)


def prepare_qwen4(folder, cancel, notify, model=QWEN4_MODEL):
    # Validate the operating system and runner before downloading either model shard.
    exe = ensure_engine(folder, cancel, notify)
    try:
        _check_version(exe)
    except RuntimeError:
        _check(cancel)
        if _platform_engine() == _platform_engine(cpu=True):
            raise
        notify('The GPU runner could not start. Checking the Qwen4 CPU runner.', 0, 0)
        _check_version(ensure_engine(folder, cancel, notify, cpu=True))
    _check(cancel)
    current = installed_weights(folder, model)
    if current is not None:
        return current
    return download_qwen4(folder, cancel, notify, model)


def _save_receipt(root, cancel, model=QWEN4_MODEL):
    stamps = _stamps(root, model)
    if not stamps:
        raise ValueError('A verified model file moved during installation. Retry setup.')
    with tempfile.NamedTemporaryFile(dir=root, prefix='.qwen4-', delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_text(json.dumps(stamps), encoding='utf-8')
        _check(cancel)
        temp.replace(_plain(root / receipt_name(model)))
    finally:
        temp.unlink(missing_ok=True)


def _command(executable, weights, port, cpu, model=QWEN4_MODEL):
    args = [str(executable), '-m', str(weights), '--alias', model, '--host', '127.0.0.1',
            '--port', str(port), '--no-webui', '--no-slots', '--jinja', '--parallel', '1',
            '--ctx-size', str(QWEN4_CONTEXT), '-b', '256', '-ub', '128',
            '--reasoning-effort', 'low' if model in MUSE_Q_MODELS else 'high', '--no-warmup', '--log-verbosity', '4',
            '--top-k', '20', '--top-p', '0.95', '--min-p', '0.0', '--temp', '1.0']
    if model == SPECTRAMIND_Q_MODEL or model in MUSE_Q_MODELS:
        args.append('--offline')
    if model in MUSE_Q_MODELS:
        # Leave more room for the desktop on an 8 GB display GPU.
        args.extend(['--cache-ram', '0'])
        return args + (['--device', 'none', '-ngl', '0'] if cpu else ['--fit', 'on', '--fit-target', '1408'])
    # b12969 classifies per_layer_token_embd as an input-layer tensor, always on
    # the CPU. A manual override disables llama.cpp's automatic GPU fitting.
    return args + (['--device', 'none', '-ngl', '0'] if cpu else ['--fit', 'on', '--fit-target', '1024'])


def _environment(folder, key):
    keep = {'systemroot', 'systemdrive', 'windir', 'home', 'userprofile', 'localappdata',
            'appdata', 'tmp', 'temp', 'lang', 'lc_all', 'xdg_runtime_dir'}
    env = {k: v for k, v in os.environ.items() if k.lower() in keep}
    if os.name == 'nt':
        from inkling_runtime import _engine_environment
        env.update(_engine_environment(key))
    else:
        env['PATH'] = os.defpath
        env['LD_LIBRARY_PATH' if sys.platform != 'darwin' else 'DYLD_LIBRARY_PATH'] = str(folder)
    env['LLAMA_API_KEY'] = key
    return env


def _healthy(port, key, model=QWEN4_MODEL):
    try:
        health = _request_local_json(port, '/health', key)
        if not isinstance(health, dict) or health.get('status') != 'ok':
            return False
        listing = _request_local_json(port, '/v1/models', key)
        models = listing.get('data') if isinstance(listing, dict) else None
        return isinstance(models, list) and any(isinstance(m, dict) and m.get('id') == model for m in models)
    except (OSError, ValueError, HTTPException):
        return False


class Qwen4Runtime:
    """Keep one local server across turns, reclaim it on route changes or exit."""
    def __init__(self):
        self._launch = threading.Lock()
        self._guard = threading.RLock()
        self._epoch = 0
        self._session = None
        self._starting_weights = None
        atexit.register(self.stop)

    def stop_for_library(self, folder, model=QWEN4_MODEL):
        """Release the exact model being removed, including a launch still in progress."""
        weights = _first_shard(library_root(folder), model)
        with self._guard:
            if self._starting_weights == weights or (self._session and self._session['weights'] == weights):
                self.stop()

    def diagnostic(self, folder, model=QWEN4_MODEL):
        weights = installed_weights(folder, model)
        state = 'Ready to load' if weights else 'Setup required in Models and setup'
        with self._guard:
            session = self._session
            if session and session['process'].poll() is None:
                state = 'Listening on '+session['route']['url'] if session['ready'] else 'Loading'
                if session['ready']:
                    state += '\n'+session['route']['reason']
        label, _, _, files = edition(model)
        return (f'{label} · llama.cpp {ENGINE_TAG}\n{state}\n'
                f'Model library: {display_path(folder)}\n'
                f'{len(files)} GGUF file(s) · {sum(f.size for f in files)/1e9:.1f} GB · {QWEN4_CONTEXT:,} tokens per session.')

    def running(self):
        with self._guard:
            return bool(self._session and self._session['ready'] and self._session['process'].poll() is None)

    def stop(self):
        with self._guard:
            self._epoch += 1
            self._stop_locked()

    def _stop_locked(self):
        session, self._session = self._session, None
        if not session:
            return
        process = session['process']
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
        finally:
            session['log'].close()
            with _profiles_lock:
                _live_profiles.pop(session['profile'], None)
            forget_session_api_key(session['profile'])

    def profile(self, folder, cancel, notify, model=QWEN4_MODEL):
        """Return a ready ProviderProfile plus route; caller selects it for the turn."""
        with self._guard:
            epoch = self._epoch
        def check():
            _check(cancel)
            if self._epoch != epoch:
                raise DownloadCancelled('Qwen4 startup stopped.')
        while not self._launch.acquire(timeout=.2):
            check()
        try:
            with self._guard:
                check()
                self._starting_weights = _first_shard(library_root(folder), model)
            weights = installed_weights(folder, model)
            if weights is None:
                raise ValueError(f'Open Models → Recommended and install {edition(model)[0]}.')
            with self._guard:
                check()
                session = self._session
                warm = bool(session and session['weights'] == weights and session['ready']
                            and session['process'].poll() is None)
            if model == SPECTRAMIND_Q_MODEL:
                if not warm:
                    notify('Checking ZChip Fit 3 attention weights and output scales…', 0, 0)
                try:
                    _verify_fit3_install(folder, weights, check, warm=warm)
                except (OSError, ValueError):
                    with self._guard:
                        if session and self._session is session and session['weights'] == weights:
                            self._stop_locked()
                    raise
            with self._guard:
                check()
                if warm and session is self._session and session['process'].poll() is None:
                    return session['profile'], session['route']
                self._stop_locked()
            if warm and model == SPECTRAMIND_Q_MODEL:
                # A process that exited during the warm check now needs a cold check.
                _verify_fit3_install(folder, weights, check)
            try:
                return self._start(folder, weights, cancel, notify, check, model=model, cpu=False)
            except (OSError, RuntimeError) as exc:
                check()
                if _platform_engine() == _platform_engine(cpu=True) and sys.platform != 'darwin':
                    raise
                notify('GPU startup did not finish. Trying Qwen4 on the CPU. ' + str(exc), 0, 0)
                return self._start(folder, weights, cancel, notify, check, model=model, cpu=True)
        finally:
            with self._guard:
                self._starting_weights = None
            self._launch.release()

    def _start(self, folder, weights, cancel, notify, check, *, cpu, model):
        label = edition(model)[0]
        exe = ensure_engine(folder, cancel, notify, cpu=cpu)
        port, key = _choose_port(), secrets.token_urlsafe(32)
        env = _environment(exe.parent, key)
        hidden = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        url = f'http://127.0.0.1:{port}/v1'
        profile = ProviderProfile(label, url, model, engine='llama.cpp', api_mode='chat_completions',
                                  cost_tier='self_hosted', max_output_tokens=4096)
        route = {'route': 'local_large', 'url': url, 'model': model, 'display_model': label,
                 'engine': 'llama.cpp', 'reason': f'Local llama.cpp {ENGINE_TAG} · {label}'}
        with self._guard:
            check()
            log = tempfile.TemporaryFile(dir=exe.parent.parent)
            try:
                proc = subprocess.Popen(_command(exe, weights, port, cpu, model), cwd=exe.parent, env=env,
                                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=hidden)
            except BaseException:
                log.close()
                raise
            session = self._session = dict(weights=weights, port=port, key=key, process=proc, log=log,
                                           profile=profile, route=route, ready=False)
        try:
            notify(f'Loading {label} with llama.cpp {ENGINE_TAG}. The first load may take several minutes.', 0, 0)
            started = time.monotonic()
            deadline, next_update = started + 480, started + 15
            while time.monotonic() < deadline:
                check()
                with self._guard:
                    check()
                    if proc.poll() is not None:
                        log.seek(0, 2)
                        log.seek(max(0, log.tell() - 3200))
                        tail = log.read().decode(errors='replace').replace(key, '[private]')
                        raise RuntimeError(f'{label} could not start. ' + ' '.join(tail.strip().splitlines()[-3:])[-600:])
                if _healthy(port, key, model):
                    with self._guard:
                        check()
                        try:
                            output = _log_tail(log, 256_000)
                            offload = re.search(rb'offloaded (\d+)/(\d+) layers to GPU', output)
                            if offload:
                                route['reason'] += ' · '+ '/'.join(n.decode() for n in offload.groups())+' GPU layers'
                        except OSError:
                            pass
                        session['ready'] = True
                        store_api_key(profile, key)
                        with _profiles_lock:
                            _live_profiles[profile] = proc
                        return profile, route
                if time.monotonic() >= next_update:
                    seconds = int(time.monotonic() - started)
                    notify(f'Loading {label} · {seconds}s elapsed. Waiting for the local model server.', 0, 0)
                    next_update = time.monotonic() + 15
                cancel.wait(.25)
            raise TimeoutError(f'{label} took too long to load. Free RAM or choose a smaller local model.')
        except BaseException:
            with self._guard:
                if self._session is session:
                    self._stop_locked()
            raise
