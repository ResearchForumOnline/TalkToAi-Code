"""Install and repair the selected media stack entirely inside its chosen folder."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from zipfile import ZipFile

from model_library import DownloadCancelled
from model_storage import library_root, storage_lock
from session_store import atomic_write


_COMFY_COMMIT = '4ff9e8438fef74e5953a852e9ce22b738f0c837a'
_UV = {
    ('darwin', 'x86_64'): (
        'https://files.pythonhosted.org/packages/81/b1/b0e5808e05acb54aa118c625d9f7b117df614703b0cbb89d419d03d117f3/uv-0.9.18-py3-none-macosx_10_12_x86_64.whl',
        20439572, 'd91abfd2649987996e3778729140c305ef0f6ff5909f55aac35c3c372544a24f'),
    ('darwin', 'arm64'): (
        'https://files.pythonhosted.org/packages/b7/0b/9487d83adf5b7fd1e20ced33f78adf84cb18239c3d7e91f224cedba46c08/uv-0.9.18-py3-none-macosx_11_0_arm64.whl',
        18952907, 'cf33f4146fd97e94cdebe6afc5122208eea8c55b65ca4127f5a5643c9717c8b8'),
    ('linux', 'arm64'): (
        'https://files.pythonhosted.org/packages/58/92/c8f7ae8900eff8e4ce1f7826d2e1e2ad5a95a5f141abdb539865aff79930/uv-0.9.18-py3-none-manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64.whl',
        20772495, 'edf965e9a5c55f74020ac82285eb0dfe7fac4f325ad0a7afc816290269ecfec1'),
    ('linux', 'x86_64'): (
        'https://files.pythonhosted.org/packages/31/91/1042d0966a30e937df500daed63e1f61018714406ce4023c8a6e6d2dcf7c/uv-0.9.18-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl',
        22229626, '3332188fd8d96a68e5001409a52156dced910bf1bc41ec3066534cffcd46eb68'),
    ('win32', 'x86_64'): (
        'https://files.pythonhosted.org/packages/11/0b/50e13ebc1eedb36d88524b7740f78351be33213073e3faf81ac8925d0c6e/uv-0.9.18-py3-none-win_amd64.whl',
        22181193, 'c82b0e2e36b33e2146fba5f0ae6906b9679b3b5fe6a712e5d624e45e441e58e9'),
}
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def _cancelled(cancel):
    if cancel.is_set():
        raise DownloadCancelled('Media setup stopped.')


def _save(path, values):
    atomic_write(path, json.dumps(values, indent=2, ensure_ascii=False).encode('utf-8'))


def _read(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def environment(root):
    env = os.environ.copy()
    for name in ('HF_HOME', 'TORCH_HOME', 'UV_CACHE_DIR', 'PIP_CACHE_DIR', 'XDG_CACHE_HOME', 'NUMBA_CACHE_DIR'):
        env[name] = str(root / 'cache' / name.lower())
    for name in ('TEMP', 'TMP', 'TMPDIR'):
        env[name] = str(root / 'temp')
    (root / 'temp').mkdir(parents=True, exist_ok=True)
    env.update(UV_PYTHON_INSTALL_DIR=str(root / 'runtime' / 'python'), UV_PYTHON_BIN_DIR=str(root / 'runtime' / 'bin'),
               UV_NO_CONFIG='1', PIP_DISABLE_PIP_VERSION_CHECK='1', PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
    if getattr(sys, 'frozen', False) and os.name != 'nt':
        if 'LD_LIBRARY_PATH_ORIG' in env:
            env['LD_LIBRARY_PATH'] = env.pop('LD_LIBRARY_PATH_ORIG')
        else:
            env.pop('LD_LIBRARY_PATH', None)
    return env


def _verified_archive(url, size, sha, destination, cancel):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size == size:
        with destination.open('rb') as handle:
            if hashlib.file_digest(handle, 'sha256').hexdigest() == sha:
                return destination
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        partial = Path(stream.name)
    try:
        digest = hashlib.sha256()
        total = 0
        with urlopen(url, timeout=30) as response, partial.open('wb') as stream:
            while block := response.read(1024 * 1024):
                _cancelled(cancel)
                total += len(block)
                if total > size:
                    raise ValueError('The runtime download exceeded the published file size.')
                stream.write(block)
                digest.update(block)
        if total != size or digest.hexdigest() != sha:
            raise ValueError('Runtime archive verification failed. Run Repair selected model to retry.')
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination


def _uv(root, cancel):
    tools = root / 'runtime' / 'tools'
    tools.mkdir(parents=True, exist_ok=True)
    name = 'uv.exe' if os.name == 'nt' else 'uv'
    target = tools / name
    from hardware_probe import machine_name
    architecture = machine_name().lower()
    architecture = {'amd64':'x86_64', 'aarch64':'arm64'}.get(architecture, architecture)
    wheel = _UV.get((sys.platform, architecture))
    if not wheel:
        raise OSError('Automatic media setup is unavailable on this platform. Use Local voice or Local media settings.')
    archive = _verified_archive(*wheel, root / 'cache' / 'uv-0.9.18.whl', cancel)
    with ZipFile(archive) as zipped:
        member = next(i for i in zipped.infolist() if i.filename.endswith('/scripts/' + name))
        with zipped.open(member) as stream:
            content = stream.read()
    if not target.is_file() or target.stat().st_size != len(content) or target.read_bytes() != content:
        atomic_write(target, content)
    target.chmod(0o755)
    return target


def _run(args, root, cancel, notify, label, timeout=1800):
    _cancelled(cancel)
    notify(label, 0, 0)
    log = root / 'runtime' / 'setup.log'
    with log.open('ab') as output:
        output.write(('\n' + label + '\n').encode())
        output.flush()
        child = subprocess.Popen([str(x) for x in args], cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, env=environment(root), creationflags=_NO_WINDOW)
        deadline = time.monotonic() + timeout
        try:
            while child.poll() is None:
                if cancel.wait(.2):
                    raise DownloadCancelled('Media setup stopped.')
                if time.monotonic() > deadline:
                    raise TimeoutError(f'{label} timed out. See {log}.')
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        if child.returncode:
            raise RuntimeError(f'{label} failed (exit {child.returncode}). Details are in {log}.')


def _python(folder):
    return folder / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def _imports(program, module, root):
    if not program.is_file():
        return False
    try:
        check = subprocess.run([str(program), '-c', 'import ' + module], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
                               cwd=root, env=environment(root), creationflags=_NO_WINDOW)
        return check.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _comfy_source(root, cancel):
    existing = root / 'runtime' / 'ComfyUI'
    required = ('main.py', 'requirements.txt', 'nodes.py', 'comfy/model_management.py')
    if all((existing / name).is_file() for name in required):
        return existing
    target = root / 'runtime' / ('ComfyUI-' + _COMFY_COMMIT[:12])
    if all((target / name).is_file() for name in required):
        return target
    archive = _verified_archive('https://codeload.github.com/Comfy-Org/ComfyUI/zip/' + _COMFY_COMMIT,
                                13826314, 'd090106100f7caed8eb40e0ce7ae5e370903fb3024fceb710f4043eb318472ed',
                                root / 'cache' / 'comfyui-4ff9e843.zip', cancel)
    with tempfile.TemporaryDirectory(dir=target.parent) as work, ZipFile(archive) as zipped:
        zipped.extractall(work)  # The complete official source archive was hashed above.
        source = next(Path(work).glob('*/main.py')).parent
        if target.exists():
            shutil.copytree(source, target, dirs_exist_ok=True)
        else:
            source.replace(target)
    return target


def _torch_index():
    if sys.platform not in ('win32', 'linux'):
        return []
    try:
        output = subprocess.check_output(['nvidia-smi', '--query-gpu=driver_version', '--format=csv,noheader'],
                                         timeout=6, text=True, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        cuda = int(output.split('.')[0]) >= 580
    except (OSError, ValueError, subprocess.SubprocessError):
        cuda = False
    return ['--index-url', 'https://download.pytorch.org/whl/' + ('cu130' if cuda else 'cpu')]


def prepare(root, key, cancel, notify):
    from media_models import PRESETS
    kind = PRESETS[key].kind
    runtime = root / 'runtime'
    with storage_lock(library_root(runtime)):
        vision = kind in ('image', 'video')
        source = _comfy_source(root, cancel) if vision else None
        folder = runtime / ('comfy-env' if vision else 'voice-env')
        program = _python(folder)
        native = runtime / 'whisper' / ('Release/whisper-cli.exe' if os.name == 'nt' else 'bin/whisper-cli')
        if kind == 'dictation' and native.is_file():
            try:
                subprocess.run([str(native), '--help'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=8, check=True, creationflags=_NO_WINDOW)
                return {'whisper_cli':str(native)}
            except (OSError, subprocess.SubprocessError):
                pass
        module = ('torch, comfyui_frontend_package, av, safetensors' if vision else
                  'kokoro_onnx' if key == 'kokoro' else 'pywhispercpp.model' if kind == 'dictation' else 'piper')
        piper = program.with_name('piper.exe' if os.name == 'nt' else 'piper')
        missing_piper = key in ('alba', 'lessac') and not piper.is_file()
        if missing_piper or not _imports(program, module, root):
            uv = _uv(root, cancel)
            if not _imports(program, 'sys', root):
                _run([uv, 'venv', '--python', '3.12', '--managed-python', '--allow-existing', folder],
                     root, cancel, notify, 'Preparing Python on the selected drive')
            install = [uv, 'pip', 'install', '--python', program]
            if vision:
                _run(install + _torch_index() + ['torch==2.14.1','torchvision==0.29.1'], root, cancel, notify,
                     'Installing the local image and video runtime')
                _run(install + ['-r', source / 'requirements.txt'], root, cancel, notify, 'Installing ComfyUI dependencies')
            else:
                package = 'kokoro-onnx==0.6.1' if key == 'kokoro' else 'pywhispercpp==1.5.1' if kind == 'dictation' else 'piper-tts==1.8.0'
                reinstall = ['--reinstall-package', 'piper-tts'] if missing_piper else []
                _run(install + reinstall + [package], root, cancel, notify, 'Installing ' + package)
            if not _imports(program, module, root):
                raise RuntimeError(f'The runtime did not pass its import check. Details are in {runtime / "setup.log"}.')
        if vision:
            probe = subprocess.check_output([str(program), '-c', 'import torch; print(int(torch.cuda.is_available() or torch.backends.mps.is_available()))'],
                                            env=environment(root), cwd=root, creationflags=_NO_WINDOW, timeout=45, text=True)
            return {'python':str(program), 'main':str(source / 'main.py'), 'directory':str(root), 'cpu':probe.strip() == '0'}
        if key == 'kokoro':
            return {'kokoro_python':str(program)}
        if kind == 'dictation':
            return {'whisper_python':str(program)}
        if not piper.is_file():
            raise FileNotFoundError('The Piper executable is missing from the media Python environment.')
        return {'piper_cli':str(piper)}


def setup(state, directory, key, cancel, notify, *, accent='us', for_calls=False):
    from media_models import PRESETS, install
    if key not in PRESETS or accent not in ('us', 'gb'):
        raise ValueError('Choose a listed model and voice.')
    state, root = Path(state), Path(directory).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    preset = PRESETS[key]
    paths = install(preset, root, cancel, notify)
    notify('Checking the runtime for ' + preset.name, 0, 0)
    engine = prepare(root, key, cancel, notify)
    _cancelled(cancel)
    with storage_lock(library_root(state / 'media')):
        if preset.kind in ('image', 'video'):
            _save(state / 'media' / 'runtime.json', engine)
        else:
            file = state / 'voice' / 'engines.json'
            voice = _read(file)
            if key == 'kokoro':
                voice.update(engine, reader=(voice.get('reader') or 'kokoro') if for_calls else 'kokoro', kokoro_model=str(paths[0]),
                             kokoro_voice=str(paths[2 if accent == 'gb' else 1]))
            elif preset.kind == 'speech':
                voice.update(engine, reader='piper', piper_voice=str(paths[0]))
            elif for_calls and voice.get('whisper_model'):
                voice['call_whisper_model'] = str(paths[0])
            else:
                voice.pop('whisper_cli', None)
                voice.pop('whisper_python', None)
                voice.update(engine, whisper_model=str(paths[0]))
            _save(file, voice)
        file = state / 'media' / 'models.json'
        options = _read(file)
        options['directory'] = str(root)
        if not for_calls or preset.kind not in options:
            options[preset.kind] = key
        folders = options.get('folders')
        options['folders'] = dict(folders) if isinstance(folders, dict) else {}
        options['folders'][key] = str(root)
        if key == 'kokoro':
            options['accent'] = accent
        _save(file, options)
    return paths


def setup_stream_dictation(state, root, cancel, notify):
    root, state = Path(root), Path(state)
    name = 'vosk-model-small-en-us-0.15'
    folder = root/'voice'/name
    with storage_lock(library_root(root/'runtime')):
        notify('Installing the offline English live-caption model',0,0)
        archive = _verified_archive('https://alphacephei.com/vosk/models/'+name+'.zip',41205931,
            '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498',root/'cache'/(name+'.zip'),cancel)
        folder.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(archive) as bundle:
            with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
                for item in bundle.infolist():
                    _cancelled(cancel)
                    if item.is_dir():
                        continue
                    relative = Path(item.filename).relative_to(name)
                    target = folder/relative
                    if target.is_file() and target.stat().st_size==item.file_size:
                        import zlib
                        with target.open('rb') as old:
                            check = 0
                            while block := old.read(1024*1024):
                                check = zlib.crc32(block, check)
                        if check & 0xffffffff == item.CRC:
                            continue
                    fresh = Path(bundle.extract(item,scratch))
                    target.parent.mkdir(parents=True,exist_ok=True)
                    fresh.replace(target)
        python = _python(root/'runtime'/'voice-env')
        if not _imports(python,'vosk, numpy',root):
            uv = _uv(root,cancel)
            _run([uv,'pip','install','--python',python,'vosk==0.3.45','numpy>=1.24,<3'],root,cancel,notify,'Installing the offline streaming recognizer')
        if not _imports(python,'vosk, numpy',root):
            raise RuntimeError('The live-caption engine could not start. Whisper dictation is available.')
    with storage_lock(library_root(state/'media')):
        file = state/'voice'/'engines.json'
        voice = _read(file)
        voice.update(stream_python=str(python),stream_model=str(folder))
        _save(file,voice)
    return folder


def library_directory(state, fallback):
    saved = _read(Path(state) / 'media' / 'models.json')
    previous = _read(Path(state) / 'media' / 'runtime.json')
    return Path(saved.get('directory') or previous.get('directory') or fallback).expanduser()


def use_custom_workflow(state, kind):
    area = Path(state) / 'media'
    if kind not in ('image', 'video') or not (area / f'{kind}.workflow.json').is_file():
        raise FileNotFoundError('Save an API workflow in Local media settings before selecting it.')
    with storage_lock(library_root(area)):
        options = _read(area / 'models.json')
        options[kind] = 'custom'
        _save(area / 'models.json', options)


def health_report(state, directory, keys, cancel, *, deep=False):
    from media_models import PRESETS
    from model_library import _file_digest, _hash_existing
    from session_store import decode_tasks

    state, root = Path(state), Path(directory)
    report = {'directory':str(root), 'models':{}, 'issues':[], 'verification':'checksum' if deep else 'file size'}
    if root.is_dir():
        report['available_gib'] = round(shutil.disk_usage(root).free / (1024 ** 3), 1)
    else:
        report['issues'].append('Media folder has not been created.')
    for key in keys:
        preset = PRESETS[key]
        files = {}
        for (item, _folder), path in zip(preset.files, preset.paths(root)):
            _cancelled(cancel)
            try:
                result = 'present' if path.stat().st_size == item.size else 'size differs'
                if deep and result == 'present':
                    digest, expected = _file_digest(item)
                    _hash_existing(path, digest, cancel)
                    result = 'verified' if digest.hexdigest() == expected else 'checksum differs'
            except FileNotFoundError:
                result = 'missing'
            except OSError as exc:
                result = str(exc)
            files[path.name] = result
            if result not in ('present', 'verified'):
                report['issues'].append(f'{preset.name} · {path.name} · {result}')
        report['models'][key] = files
    media = _read(state / 'media' / 'runtime.json')
    voice = _read(state / 'voice' / 'engines.json')
    runtime_paths = {k: media[k] for k in ('python', 'main') if media.get(k)}
    runtime_paths.update({k:v for k,v in voice.items() if k.endswith(('_python','_cli')) and v})
    report['runtime_paths'] = {k: Path(v).is_file() for k,v in runtime_paths.items()}
    report['issues'].extend(k + ' is missing.' for k, present in report['runtime_paths'].items() if not present)
    history = state / 'studio.json'
    try:
        report['saved_chats'] = len(decode_tasks(history.read_bytes()))
    except FileNotFoundError:
        report['saved_chats'] = 'No saved conversation file in this profile.'
    except (UnicodeError, ValueError):
        report['issues'].append('Conversation history needs recovery. Check the previous save with --recover-chats.')
    return report
