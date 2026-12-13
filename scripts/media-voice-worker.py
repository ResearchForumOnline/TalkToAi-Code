"""Run optional local speech engines inside the user's media Python environment."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import wave


@contextmanager
def kokoro_reader(model, voice, directory):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    voice = Path(voice)
    styles = np.fromfile(voice, dtype='<f4').reshape(-1, 1, 256)
    options = ort.SessionOptions()
    cores = os.cpu_count() or 2
    options.intra_op_num_threads = (max(1,min(3,cores-1)) if os.getenv('TALKTOAI_CALL_ACTOR')=='1'
                                    else max(1,min(2,cores//2)))
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.add_session_config_entry('session.inter_op.allow_spinning', '0')
    session = ort.InferenceSession(str(model), sess_options=options, providers=['CPUExecutionProvider'])
    with tempfile.TemporaryDirectory(dir=directory) as workspace:
        bank = Path(workspace) / 'voices.npz'
        np.savez(bank, selected=styles)
        reader = Kokoro.from_session(session, str(bank))
        with reader.voices:
            yield reader, 'en-gb' if voice.stem.startswith('b') else 'en-us'


def render(reader, language, output, text):
    import numpy as np
    speed = 1.06 if os.getenv('TALKTOAI_CALL_ACTOR')=='1' else 1.
    samples, rate = reader.create(text, voice='selected', lang=language, speed=speed)
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())


def speak(model, voice, output, text):
    with kokoro_reader(model, voice, output.parent) as (reader, language):
        render(reader, language, output, text)


def serve(model, voice, directory):
    with kokoro_reader(model, voice, directory) as (reader, language):
        print(json.dumps({'ready': True}), flush=True)
        for line in sys.stdin.buffer:
            request = json.loads(line)
            job = request['id']
            if type(job) is not int or job < 0:
                raise ValueError('Invalid speech request identifier')
            try:
                render(reader, language, directory / f'{job}.wav', request['text'])
            except Exception as exc:
                print(json.dumps({'id': job, 'error': str(exc)}), flush=True)
            else:
                print(json.dumps({'id': job, 'ready': True}), flush=True)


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
