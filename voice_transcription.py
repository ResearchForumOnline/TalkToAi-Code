"""Offline transcription using an installed whisper.cpp CLI or Windows System.Speech."""
from __future__ import annotations

from array import array
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave


WHISPER_SETUP_URL = 'https://github.com/ggml-org/whisper.cpp#quick-start'
WHISPER_MODELS_URL = 'https://huggingface.co/ggerganov/whisper.cpp/tree/main'
MAX_AUDIO_SECONDS = 90
SAMPLE_RATE = 16000
_MAX_WAV_BYTES = MAX_AUDIO_SECONDS * 96000 * 2 * 4 + 1024 ** 2
_MAX_TRANSCRIPT_BYTES = 65536
_TIME_LIMIT = 180
_MISSING_WINDOWS_RECOGNIZER = 42
_MODEL_NAMES = (
    'ggml-tiny.en-q5_1.bin', 'ggml-tiny.en-q8_0.bin', 'ggml-tiny.en.bin',
    'ggml-tiny-q5_1.bin', 'ggml-tiny-q8_0.bin', 'ggml-tiny.bin',
    'ggml-base.en-q5_1.bin', 'ggml-base.en-q8_0.bin', 'ggml-base.en.bin',
    'ggml-base-q5_1.bin', 'ggml-base-q8_0.bin', 'ggml-base.bin',
)
_PROCESS_ENV = {
    'PATH', 'PATHEXT', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'USERPROFILE',
    'HOME', 'USERNAME', 'USER', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMFILES',
    'PROGRAMFILES(X86)', 'PROGRAMDATA', 'COMMONPROGRAMFILES', 'TEMP', 'TMP',
    'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'LD_LIBRARY_PATH', 'DYLD_LIBRARY_PATH',
}
_WINDOWS_COMMAND = r"""
$ErrorActionPreference = 'Stop'
$engine = $null
try {
    Add-Type -AssemblyName System.Speech
    $recognizers = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
    $culture = [System.Globalization.CultureInfo]::CurrentUICulture.Name
    $preferred = if ($culture -eq 'en-GB') { 'en-GB','en-US' } else { 'en-US','en-GB' }
    foreach ($name in $preferred) {
        foreach ($info in $recognizers) {
            if ($info.Culture.Name -ne $name) { continue }
            try {
                $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($info)
                $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
                break
            } catch {
                if ($engine) { $engine.Dispose() }
                $engine = $null
            }
        }
        if ($engine) { break }
    }
    if (-not $engine) { exit 42 }
} catch {
    if ($engine) { $engine.Dispose() }
    exit 42
}
try {
    $engine.SetInputToWaveFile($env:TALKTOAI_VOICE_WAV)
    $parts = [System.Collections.Generic.List[string]]::new()
    # The desktop engine clears AudioFormat at EOF. Recognize() called
    # again after that transition throws instead of returning a null match.
    while ($parts.Count -lt 200 -and $null -ne $engine.AudioFormat) {
        $part = $engine.Recognize()
        if ($null -eq $part) { break }
        if ($part.Text) { $parts.Add($part.Text) }
    }
    [System.IO.File]::WriteAllText(
        $env:TALKTOAI_VOICE_TRANSCRIPT, ($parts -join ' '), [System.Text.UTF8Encoding]::new($false)
    )
} finally {
    $engine.Dispose()
}
"""


def _check_stop(stop_event):
    if stop_event.is_set():
        raise InterruptedError('Voice transcription stopped.')


def _wave_data(path):
    if not path.is_file():
        raise FileNotFoundError('The voice recording could not be found.')
    if path.stat().st_size > _MAX_WAV_BYTES:
        raise ValueError('The WAV recording is too large for local transcription.')
    try:
        with wave.open(str(path), 'rb') as handle:
            channels, width, rate, frames, compression, _ = handle.getparams()
            if compression != 'NONE' or channels not in (1, 2) or width not in (1, 2, 3, 4) or not 8000 <= rate <= 96000:
                raise ValueError('Use an uncompressed mono or stereo PCM WAV recording at 8–96 kHz.')
            if not frames:
                raise ValueError('The recording is empty. Record a short speech sample and try again.')
            if frames > MAX_AUDIO_SECONDS * rate:
                raise ValueError(f'Voice transcription accepts recordings up to {MAX_AUDIO_SECONDS} seconds.')
            data = handle.readframes(frames)
            if len(data) != frames * channels * width:
                raise ValueError('The WAV recording is incomplete. Record it again before transcribing.')
    except (wave.Error, EOFError):
        raise ValueError('The recording is not a supported PCM WAV file.') from None
    return data, channels, width, rate


def _mono_samples(data, channels, width):
    if width == 1:
        values = ((sample - 128) << 8 for sample in data)
    elif width == 3:
        offset = 1 if sys.byteorder == 'little' else 0
        values = (int.from_bytes(data[index:index + 2], sys.byteorder, signed=True)
                  for index in range(offset, len(data), 3))
    else:
        samples = array('h' if width == 2 else 'i')
        samples.frombytes(data)
        if channels == 1 and width == 2:
            return samples
        values = iter(samples) if width == 2 else (sample >> 16 for sample in samples)
    if channels == 2:
        return array('h', ((left + right) // 2 for left, right in zip(values, values)))
    return array('h', values)


def _resample(samples, rate, stop_event):
    if rate == SAMPLE_RATE:
        return samples
    result = array('h')
    count = max(1, len(samples) * SAMPLE_RATE // rate)
    input_end = len(samples) * SAMPLE_RATE
    for index in range(count):
        if index % 4096 == 0:
            _check_stop(stop_event)
        left = index * rate
        first, fraction = divmod(left, SAMPLE_RATE)
        if rate < SAMPLE_RATE:
            following = samples[min(first + 1, len(samples) - 1)]
            result.append((samples[first] * (SAMPLE_RATE - fraction) + following * fraction) // SAMPLE_RATE)
            continue
        right = min(left + rate, input_end)
        last = (right - 1) // SAMPLE_RATE
        total = sum(
            samples[part] * (min(right, (part + 1) * SAMPLE_RATE) - max(left, part * SAMPLE_RATE))
            for part in range(first, last + 1)
        )
        result.append(total // (right - left))
    return result


@lru_cache(maxsize=1)
def _wav_kernels():
    """Use the existing bundled call library. Older builds retain the portable path."""
    if sys.byteorder != 'little' or array('h').itemsize != 2:
        return None
    try:
        import ctypes as ct
        # Match person_audio.signal_library without importing the speech stack
        # for a standalone transcription. ctypes retains the library on each function.
        suffix = '.dll' if sys.platform == 'win32' else '.dylib' if sys.platform == 'darwin' else '.so'
        path = Path(__file__).resolve().parent / 'native' / ('person_signal' + suffix)
        lib = ct.CDLL(str(path))
        convert, boost = lib.zero_wav_resample, lib.zero_wav_boost
    except (ImportError, AttributeError, OSError):
        return None
    convert.argtypes = [ct.c_char_p, ct.c_size_t, ct.c_int, ct.c_int, ct.c_int,
                        ct.c_size_t, ct.c_size_t, ct.c_void_p]
    boost.argtypes = [ct.c_void_p, ct.c_size_t, ct.c_int]
    convert.restype = boost.restype = ct.c_int
    return convert, boost


def _native_wav(data, channels, width, rate, stop_event, boost_quiet):
    """Fuse channel conversion, time weighting and peak measurement without a mono copy."""
    kernels = _wav_kernels()
    if not kernels:
        return None
    convert, boost = kernels
    frames = len(data) // (channels * width)
    size = max(1, frames * SAMPLE_RATE // rate)
    result = array('h', [0]) * size
    address, _ = result.buffer_info()  # The array stays alive and is never resized.
    peak = 0
    for start in range(0, size, 4096):
        _check_stop(stop_event)
        level = convert(data, len(data), channels, width, rate, start, min(4096, size-start),
                        address + 2*start)
        if not 0 <= level <= 32768:
            return None
        peak = max(peak, level)
    if boost_quiet and 0 < peak < 4096:
        for start in range(0, size, 4096):
            _check_stop(stop_event)
            if boost(address + 2*start, min(4096, size-start), peak) != 1:
                return None
    return result.tobytes()


def normalize_wav(wav_path, output_path, stop_event, *, boost_quiet=False):
    """Write a verified 16 kHz mono PCM16 WAV and return its sample count."""
    _check_stop(stop_event)
    data, channels, width, rate = _wave_data(Path(wav_path))
    conversion = (channels, width, rate) != (1, 2, SAMPLE_RATE)
    native = _native_wav(data, channels, width, rate, stop_event, boost_quiet) if conversion or boost_quiet else None
    if native is not None:
        data = native
    elif conversion:
        samples = _resample(_mono_samples(data, channels, width), rate, stop_event)
        data = samples.tobytes()
    if native is None and boost_quiet and data:
        samples = array('h')
        samples.frombytes(data)
        if sys.byteorder == 'big':
            samples.byteswap()
        peak = max(abs(min(samples)), abs(max(samples)))
        if 0 < peak < 4096:
            gain = min(12., 8192. / peak)
            boosted = array('h', (round(sample * gain) for sample in samples))
            if sys.byteorder == 'big':
                boosted.byteswap()
            data = boosted.tobytes()
    _check_stop(stop_event)
    with wave.open(str(output_path), 'wb') as output:
        output.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        output.writeframes(data)
    return len(data) // 2


def _explicit_path(variable):
    setting = os.environ.get(variable, '').strip()
    if not setting:
        return None
    path = Path(setting).expanduser()
    if not path.is_absolute() or not path.is_file():
        raise ValueError(f'{variable} must point to an existing local file by its full path.')
    return path.resolve()


def _executable(path):
    return path.is_file() and (path.suffix.lower() == '.exe' if os.name == 'nt' else os.access(path, os.X_OK))


def _model_file(path):
    if path.suffix.lower() != '.bin' or not path.is_file():
        return False
    try:
        if not 1024 ** 2 <= path.stat().st_size <= 1024 ** 3:
            return False
        with path.open('rb') as handle:
            return handle.read(4) == b'lmgg'
    except OSError:
        return False


def find_whisper(state):
    """Return a verified local executable path and a GGML model path when available."""
    voice = Path(state) / 'voice'
    binary = _explicit_path('TALKTOAI_WHISPER_CLI')
    model = _explicit_path('TALKTOAI_WHISPER_MODEL')
    from voice_engines import settings
    chosen = settings(state)
    if not binary and chosen.get('whisper_cli'):
        binary = Path(chosen['whisper_cli']).expanduser()
    if not binary and chosen.get('whisper_python'):
        binary = Path(chosen['whisper_python']).expanduser()
    if not model and chosen.get('whisper_model'):
        model = Path(chosen['whisper_model']).expanduser()
    if binary and not _executable(binary):
        raise ValueError('Choose a native whisper-cli executable in Local voice settings or set TALKTOAI_WHISPER_CLI.')
    if model and not _model_file(model):
        raise ValueError('Choose a Whisper GGML .bin model in Local voice settings or set TALKTOAI_WHISPER_MODEL.')
    if not binary:
        executable = 'whisper-cli.exe' if os.name == 'nt' else 'whisper-cli'
        candidates = [voice / 'bin' / executable, voice / executable]
        cli = shutil.which(executable)
        if cli:
            candidates.append(Path(cli))
        if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
            candidates.append(Path(os.environ['LOCALAPPDATA']) / 'Microsoft/WinGet/Links' / executable)
        if os.name != 'nt':
            candidates.extend([Path('/opt/homebrew/bin') / executable, Path('/usr/local/bin') / executable,
                               Path.home() / '.local/bin' / executable])
        binary = next((path.resolve() for path in candidates if _executable(path)), None)
    if not model:
        directories = (voice, voice / 'models', Path.home() / '.cache/whisper.cpp/models')
        model = next((path.resolve() for folder in directories
                      for name in _MODEL_NAMES if _model_file(path := folder / name)), None)
    return (binary, model) if binary and model else None


def _windows_powershell():
    if os.name != 'nt':
        return None
    system_root = Path(os.environ.get('SystemRoot', r'C:\Windows'))
    command = system_root / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    return command if command.is_file() else None


def _run_recognizer(command, transcript, stop_event, *, extra_env=None):
    _check_stop(stop_event)
    environment = {key: value for key, value in os.environ.items() if key.upper() in _PROCESS_ENV}
    if extra_env:
        environment.update(extra_env)
    process = subprocess.Popen(
        command, cwd=transcript.parent, env=environment, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    deadline = time.monotonic() + _TIME_LIMIT
    try:
        while process.poll() is None:
            _check_stop(stop_event)
            if time.monotonic() >= deadline:
                raise TimeoutError('Local speech recognition took too long. Try a shorter recording.')
            try:
                if transcript.stat().st_size > _MAX_TRANSCRIPT_BYTES:
                    raise ValueError('The recognizer produced too much transcript output.')
            except FileNotFoundError:
                pass
            stop_event.wait(.05)
    finally:
        if process.poll() is None:
            if os.name == 'nt':
                # Windows launchers can start a second process that owns the recording directory.
                taskkill = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe'
                try:
                    subprocess.run([str(taskkill), '/PID', str(process.pid), '/T', '/F'],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                process.kill()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                raise RuntimeError('The local recognizer did not exit after Stop.') from None
    _check_stop(stop_event)
    return process.returncode


def _read_transcript(path):
    try:
        with path.open('rb') as handle:
            data = handle.read(_MAX_TRANSCRIPT_BYTES + 1)
    except FileNotFoundError:
        raise RuntimeError('The local recognizer did not write a transcript. Check its installation.') from None
    if len(data) > _MAX_TRANSCRIPT_BYTES:
        raise ValueError('The recognizer produced too much transcript output.')
    try:
        text = ' '.join(data.decode('utf-8-sig').split())
    except UnicodeDecodeError:
        raise ValueError('The local recognizer returned unreadable text.') from None
    if not text:
        raise ValueError('No speech was recognized. Record again and speak clearly near the microphone.')
    return text


def _setup_message(state, windows=False):
    path = Path(state) / 'voice'
    windows_hint = 'Install an English (UK or US) Windows desktop speech recognizer, or ' if windows else ''
    return (f'{windows_hint}choose whisper.cpp and a GGML speech model in Local voice settings, or put a Tiny or Base model in {path}. '
            f'Whisper setup: {WHISPER_SETUP_URL}')


def _call_context(binary, model, samples):
    """Keep the full window for other models, custom launchers and longer turns."""
    if (binary.name.lower() not in ('whisper-cli', 'whisper-cli.exe')
            or model.name.lower() != 'ggml-base.en-q5_1.bin'
            or os.environ.get('TALKTOAI_WHISPER_FULL_CONTEXT') == '1'):
        return 0
    from call_speech import zmath_call
    return zmath_call('whisper_context', samples)


def _quiet_ending(normalized):
    """Use the pause at the end of a hands-free turn as a local noise estimate."""
    from call_speech import zmath_call
    with wave.open(str(normalized), 'rb') as source:
        samples = array('h')
        samples.frombytes(source.readframes(source.getnframes()))
    if sys.byteorder == 'big':
        samples.byteswap()
    tail = samples[-(SAMPLE_RATE * 160 // 1000):]
    if not tail:
        return False
    mean = sum(v * v for v in samples) // len(samples)
    end = sum(v * v for v in tail) // len(tail)
    return zmath_call('whisper_clean', mean, end) == 1


def _short_turn(command, transcript, stop_event, context):
    # Some older CLI builds accept unknown flags but create no transcript.
    # Keep the retry on a separate output stem so stale text cannot win.
    quick = transcript.with_name('short.txt')
    args = command.copy()
    args[args.index('-of') + 1] = str(quick.with_suffix(''))
    code = _run_recognizer(args + ['-ac', str(context)], quick, stop_event)
    _check_stop(stop_event)
    if not code and quick.is_file():
        try:
            text = _read_transcript(quick)
        except ValueError:
            if quick.stat().st_size > _MAX_TRANSCRIPT_BYTES:
                raise
        else:
            _check_stop(stop_event)
            return text
    return None


def transcribe_audio(wav_path, state, stop_event, status=lambda _message: None, *, live=False):
    """Transcribe a private, prerecorded PCM WAV and return text for review."""
    _check_stop(stop_event)
    whisper = find_whisper(state)
    system_speech = _windows_powershell() if whisper is None else None
    if whisper is None and system_speech is None:
        raise RuntimeError(_setup_message(state, os.name == 'nt'))
    with tempfile.TemporaryDirectory(prefix='talktoai-voice-', ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        normalized, transcript = root / 'input.wav', root / 'transcript.txt'
        samples = normalize_wav(wav_path, normalized, stop_event, boost_quiet=live)
        if whisper:
            binary, model = whisper
            from voice_engines import settings
            config = settings(state)
            if live and '.en' in model.name.lower():
                candidates = [config.get('call_whisper_model'), model.with_name('ggml-base.en-q5_1.bin'), model.with_name('ggml-base.en.bin')]
                model = next((Path(p) for p in candidates if p and Path(p).is_file()), model)
            language = 'en' if re.search(r'\.en(?:-|\.bin\Z)', model.name, re.I) else 'auto'
            status('Transcribing with local Whisper…')
            worker_python = config.get('whisper_python')
            context = 0
            if worker_python and Path(worker_python) == binary:
                worker = Path(__file__).resolve().parent / 'scripts' / 'media-voice-worker.py'
                command = [str(binary), str(worker), 'transcribe', str(model), str(normalized), str(transcript), language]
            else:
                if live:
                    context = _call_context(binary, model, samples)
                command = [
                    str(binary), '-m', str(model), '-f', str(normalized), '-otxt', '-of',
                    str(transcript.with_suffix('')), '-l', language, '-t', str(min(6, os.cpu_count() or 1)),
                    '-ng', '-np', '-nt', *(['-bs','1','-bo','1'] if live else []),
                ]
            try:
                if context and _quiet_ending(normalized):
                    text = _short_turn(command, transcript, stop_event, context)
                    if text is not None:
                        return text
                    _check_stop(stop_event)
                code = _run_recognizer(command, transcript, stop_event)
            except OSError as exc:
                if isinstance(exc, (InterruptedError, TimeoutError)):
                    raise
                raise RuntimeError('Could not start the local whisper-cli. Keep its required libraries with the executable.') from None
            if code:
                raise RuntimeError(f'Local Whisper exited with code {code}. Check the model file and CLI installation.')
        else:
            status('Transcribing with Windows offline English speech recognition…')
            code = _run_recognizer([
                str(system_speech), '-NoProfile', '-NoLogo', '-NonInteractive', '-Command', _WINDOWS_COMMAND,
            ], transcript, stop_event, extra_env={
                'TALKTOAI_VOICE_WAV': str(normalized), 'TALKTOAI_VOICE_TRANSCRIPT': str(transcript),
            })
            if code == _MISSING_WINDOWS_RECOGNIZER:
                raise RuntimeError(_setup_message(state, windows=True))
            if code:
                raise RuntimeError('The Windows offline speech engine could not read this recording. Try recording again or use Whisper.')
        _check_stop(stop_event)
        return _read_transcript(transcript)
