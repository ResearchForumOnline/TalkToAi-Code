"""Run optional local speech engines inside the user's media Python environment."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import wave


def _sha256_bytes(raw):
    """Hash all model bytes. Use the Windows system implementation where available."""
    if os.name == 'nt' and len(raw) <= 0xffffffff:
        try:
            import ctypes as ct
            # Restrict the search to System32, independent of the media folder.
            provider = ct.WinDLL('bcrypt.dll', winmode=0x800)
            handle = ct.c_void_p()
            open_alg = provider.BCryptOpenAlgorithmProvider
            open_alg.argtypes = (ct.POINTER(ct.c_void_p), ct.c_wchar_p, ct.c_wchar_p, ct.c_uint32)
            close_alg = provider.BCryptCloseAlgorithmProvider
            close_alg.argtypes = (ct.c_void_p, ct.c_uint32)
            calculate = provider.BCryptHash
            calculate.argtypes = (ct.c_void_p, ct.c_void_p, ct.c_uint32,
                                  ct.c_char_p, ct.c_uint32, ct.c_void_p, ct.c_uint32)
            if open_alg(ct.byref(handle), 'SHA256', None, 0) == 0:
                try:
                    digest = ct.create_string_buffer(32)
                    if calculate(handle, None, 0, raw, len(raw), digest, 32) == 0:
                        return digest.raw.hex()
                finally:
                    close_alg(handle, 0)
        except (AttributeError, ImportError, OSError, ValueError):
            pass
    return hashlib.sha256(raw).hexdigest()


def timed_model(model):
    """Expose Kokoro's per-token frame count for our exact quantised release.

    This export uses the duration internally before CumSum, but only returns
    waveform. Append a GraphProto Cast and output in memory. No extra pass,
    disk writes or ONNX build tools in the user's media environment.
    """
    path = Path(model)
    if path.stat().st_size != 92361116:
        return None
    raw = path.read_bytes()
    if _sha256_bytes(raw) != 'fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478':
        return None
    # Encoded by onnx.helper.make_node('Cast', ['/encoder/Gather_output_0'],
    # ['duration'], to=TensorProto.INT64) and the matching INT64[tokens]
    # make_tensor_value_info. Graph starts at 29 in this pinned ModelProto.
    output = (b'\n5\n\x18/encoder/Gather_output_0\x12\x08duration"\x04Cast*\t\n\x02to\x18\x07\xa0\x01\x02'
              b'b\x1c\n\x08duration\x12\x10\n\x0e\x08\x07\x12\n\n\x08\x12\x06tokens')
    end = 29 + 92360917
    return b''.join((raw[:25], b'\xaa\xa2\x85,', memoryview(raw)[29:end], output, raw[end:]))


def _voice_modules():
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro
    return np, ort, Kokoro


def _voice_runtime(model, *, session=False):
    """Overlap graph validation, package imports and creation of the timed session."""
    if os.getenv('TALKTOAI_CALL_ACTOR') != '1':
        return _voice_modules(), None

    def verified():
        try:
            return timed_model(model)
        except Exception:
            return None

    def prepare(timed):
        if not session or not timed:
            return timed
        try:
            return _load_session(timed)
        except Exception:
            return None

    prepared = None
    if (os.cpu_count() or 1) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                pending = pool.submit(verified)
            except (RuntimeError, OSError):
                pending = None
            if session and pending is not None:
                # Import the C extensions on the main thread. Then load ORT's
                # verified graph while Kokoro imports its phonemizer.
                import onnxruntime
                try:
                    prepared = pool.submit(lambda: prepare(pending.result()))
                except (RuntimeError, OSError):
                    pass
            modules = _voice_modules()
    else:
        pending = None
        modules = _voice_modules()
    if not hasattr(modules[2], 'create_timed'):
        return modules, None
    if prepared is not None:
        return modules, prepared.result()
    return modules, prepare(pending.result() if pending is not None else verified())


def _load_session(source):
    import onnxruntime as ort
    options = ort.SessionOptions()
    cores = os.cpu_count() or 2
    options.intra_op_num_threads = (max(1,min(3,cores-1)) if os.getenv('TALKTOAI_CALL_ACTOR')=='1'
                                    else max(1,min(2,cores//2)))
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.add_session_config_entry('session.inter_op.allow_spinning', '0')
    return ort.InferenceSession(source, sess_options=options, providers=['CPUExecutionProvider'])


@contextmanager
def kokoro_reader(model, voice, directory):
    (np, _, Kokoro), session = _voice_runtime(model, session=True)
    voice = Path(voice)
    styles = np.fromfile(voice, dtype='<f4').reshape(-1, 1, 256)
    calibrated = session is not None
    if session is None:
        session = _load_session(str(model))
    with tempfile.TemporaryDirectory(dir=directory) as workspace:
        bank = Path(workspace) / 'voices.npz'
        np.savez(bank, selected=styles)
        # Kokoro 0.6 validates the source path even for a memory session.
        # Leave ORT's own reload settings intact.
        if getattr(session,'_model_path',None) is None:
            class VoiceSession:
                _model_path = str(model)
                def __getattr__(self, name):
                    return getattr(session, name)
            try:
                reader = Kokoro.from_session(VoiceSession(), str(bank))
            except Exception:
                calibrated = False
                session = _load_session(str(model))
                reader = Kokoro.from_session(session, str(bank))
        else:
            reader = Kokoro.from_session(session, str(bank))
        with reader.voices:
            # The padded timing output of the pinned export trails acoustic
            # releases by about two 25 ms steps. Never offset other exports.
            reader.call_preroll_ms = 50 if calibrated else 0
            yield reader, 'en-gb' if voice.stem.startswith('b') else 'en-us'


def render(reader, language, output, text):
    import numpy as np
    speed = 1.06 if os.getenv('TALKTOAI_CALL_ACTOR')=='1' else 1.
    cues = []
    if (os.getenv('TALKTOAI_CALL_ACTOR')=='1' and getattr(reader,'has_timings',False)
            and hasattr(reader,'create_timed')):
        try:
            samples, rate, spoken = reader.create_timed(text, voice='selected',lang=language,speed=speed)
            offset = getattr(reader,'call_preroll_ms',0)
            cues = [[s.phoneme,max(0,round(s.start*1000)-offset),
                     max(0,round(s.end*1000)-offset)] for s in spoken]
        except (AttributeError, IndexError, TypeError, ValueError, RuntimeError):
            samples, rate = reader.create(text, voice='selected', lang=language, speed=speed)
    else:
        samples, rate = reader.create(text, voice='selected', lang=language, speed=speed)
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())
    return cues


def speak(model, voice, output, text):
    with kokoro_reader(model, voice, output.parent) as (reader, language):
        render(reader, language, output, text)


class _CallSession:
    """Attach a fresh cancellation handle to each phrase, including its sub-batches."""
    def __init__(self, session):
        self.session = session
        self.options = None

    def __getattr__(self, name):
        return getattr(self.session, name)

    def run(self, outputs, inputs):
        return self.session.run(outputs, inputs, self.options)


class _CallAudio:
    """Keep a few exact replays in memory for this renderer and voice only."""
    def __init__(self):
        from collections import OrderedDict
        self.clips = OrderedDict()

    def synthesize(self, reader, language, output, text):
        key = hashlib.sha256(text.encode('utf-8')).digest()
        if key in self.clips:
            self.clips.move_to_end(key)
            samples, cues = self.clips[key]
            output.write_bytes(samples)
            return cues
        cues = render(reader, language, output, text)
        # Every cache hit still gets a new file and fresh animation state.
        # Bound both waveform bytes and metadata. Never persist a text index.
        if (len(text) <= 192 and output.stat().st_size <= 480*1024
                and len(cues) <= 512 and len(json.dumps(cues)) <= 32*1024):
            self.clips[key] = output.read_bytes(), cues
            if len(self.clips) > 6:
                self.clips.popitem(last=False)
        return cues


def serve(model, voice, directory):
    from concurrent.futures import ThreadPoolExecutor

    with kokoro_reader(model, voice, directory) as (reader, language):
        import onnxruntime as ort
        # The pipe stays responsive while inference is busy. Only the worker
        # thread calls Kokoro, so styles, timing and session state stay ordered.
        session = None
        if hasattr(reader, 'sess') and hasattr(ort, 'RunOptions'):
            session = _CallSession(reader.sess)
            reader.sess = session
        audio = _CallAudio()

        def speak_one(job, text, options):
            if session is not None:
                session.options = options
            try:
                cues = audio.synthesize(reader, language, directory / f'{job}.wav', text)
            except Exception as exc:
                result = {'id': job, 'error': str(exc)}
            else:
                result = {'id': job, 'ready': True, 'phones': cues}
            if options is not None and options.terminate:
                result = {'id': job, 'ready': False, 'cancelled': True}
            print(json.dumps(result), flush=True)

        active = options = None
        with ThreadPoolExecutor(max_workers=1) as worker:
            print(json.dumps({'ready': True}), flush=True)
            for line in sys.stdin.buffer:
                request = json.loads(line)
                if 'cancel' in request:
                    if type(request['cancel']) is int and request['cancel'] == active and options is not None:
                        options.terminate = True
                    continue
                job = request['id']
                if type(job) is not int or job < 0:
                    raise ValueError('Invalid speech request identifier')
                if active is not None:
                    # The parent waits for an acknowledgement before sending
                    # more work. Bound queued input even for a different caller.
                    task.result()
                active = job
                options = ort.RunOptions() if session is not None else None
                task = worker.submit(speak_one, job, request['text'], options)
            if active is not None:
                task.result()


def listen(model):
    import base64
    import numpy as np
    from vosk import KaldiRecognizer, Model, SetLogLevel
    SetLogLevel(-1)
    network = Model(str(model))
    recognizer = cue_reader = None
    sequence = last = None
    sentences, confidence = [], []
    def segment(result):
        text = result.get('text','').strip()
        if text:
            sentences.append(text)
        confidence.extend(float(word['conf']) for word in result.get('result',[]) if 'conf' in word)
    for line in sys.stdin.buffer:
        packet = json.loads(line)
        if 'start' in packet:
            sequence = packet['start']
            rate, channels, fmt = packet['rate'],packet['channels'],packet['format']
            recognizer = KaldiRecognizer(network, rate)
            cue_reader = KaldiRecognizer(network, rate, '["stop zero", "[unk]"]') if packet.get('cue') else None
            recognizer.SetWords(True)
            sentences, confidence, last = [], [], ''
        elif 'cue' in packet and recognizer is not None and packet.get('id')==sequence:
            cue_reader = KaldiRecognizer(network, rate, '["stop zero", "[unk]"]') if packet['cue'] else None
        elif 'pcm' in packet and recognizer is not None and packet.get('id')==sequence:
            raw = base64.b64decode(packet['pcm'])
            dtype = {'UInt8':'u1','Int16':'=i2','Int32':'=i4','Float':'=f4'}[fmt]
            values = np.frombuffer(raw,dtype=dtype)
            if fmt!='Int16' or channels!=1:
                values = values.astype(np.float32).reshape(-1,channels).mean(axis=1)
                if fmt=='UInt8':
                    values = (values-128)*256
                elif fmt=='Int32':
                    values /= 65536
                elif fmt=='Float':
                    values *= 32768
                values = np.clip(values,-32768,32767).astype('<i2')
            pcm = values.tobytes()
            if cue_reader is not None:
                ended = cue_reader.AcceptWaveform(pcm)
                cue = json.loads(cue_reader.Result() if ended else cue_reader.PartialResult())
                if ' stop zero ' in ' '+cue.get('text',cue.get('partial',''))+' ':
                    print(json.dumps({'id':sequence,'stop_cue':True}),flush=True)
                    cue_reader = None
            if recognizer.AcceptWaveform(pcm):
                segment(json.loads(recognizer.Result()))
                partial = ' '.join(sentences)
            else:
                partial = ' '.join([*sentences,json.loads(recognizer.PartialResult()).get('partial','')]).strip()
            if partial and partial!=last:
                last = partial
                print(json.dumps({'id':sequence,'partial':partial}),flush=True)
        elif 'end' in packet and recognizer is not None and packet['end']==sequence:
            segment(json.loads(recognizer.FinalResult()))
            print(json.dumps({'id':sequence,'final':' '.join(sentences),'confidence':sum(confidence)/max(len(confidence),1)}),flush=True)
            recognizer = sequence = None


def transcribe(model, recording, output, language):
    from pywhispercpp.model import Model

    recognizer = Model(str(model), n_threads=4, print_progress=False, print_realtime=False,
                       print_timestamps=False, language=language)
    segments = recognizer.transcribe(str(recording))
    output.write_text(' '.join(segment.text.strip() for segment in segments).strip(), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    tasks = parser.add_subparsers(dest='task', required=True)
    speech = tasks.add_parser('speak')
    speech.add_argument('model', type=Path)
    speech.add_argument('voice', type=Path)
    speech.add_argument('output', type=Path)
    live = tasks.add_parser('serve')
    live.add_argument('model', type=Path)
    live.add_argument('voice', type=Path)
    live.add_argument('directory', type=Path)
    listener = tasks.add_parser('listen')
    listener.add_argument('model', type=Path)
    recognition = tasks.add_parser('transcribe')
    recognition.add_argument('model', type=Path)
    recognition.add_argument('recording', type=Path)
    recognition.add_argument('output', type=Path)
    recognition.add_argument('language')
    args = parser.parse_args()
    if args.task == 'speak':
        speak(args.model, args.voice, args.output, sys.stdin.buffer.read().decode('utf-8').strip())
    elif args.task == 'serve':
        serve(args.model, args.voice, args.directory)
    elif args.task == 'listen':
        listen(args.model)
    else:
        transcribe(args.model, args.recording, args.output, args.language)
