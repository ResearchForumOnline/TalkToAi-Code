"""Run optional local speech engines inside the user's media Python environment."""
import argparse
from pathlib import Path
import sys
import tempfile
import wave


def speak(model, voice, output, text):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    voice = Path(voice)
    styles = np.fromfile(voice, dtype='<f4').reshape(-1, 1, 256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(model), sess_options=options, providers=['CPUExecutionProvider'])
    with tempfile.TemporaryDirectory(dir=output.parent) as workspace:
        bank = Path(workspace) / 'voices.npz'
        np.savez(bank, selected=styles)
        reader = Kokoro.from_session(session, str(bank))
        with reader.voices:
            samples, rate = reader.create(text, voice='selected', lang='en-gb' if voice.stem.startswith('b') else 'en-us')
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())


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
    recognition = tasks.add_parser('transcribe')
    recognition.add_argument('model', type=Path)
    recognition.add_argument('recording', type=Path)
    recognition.add_argument('output', type=Path)
    recognition.add_argument('language')
    args = parser.parse_args()
    if args.task == 'speak':
        speak(args.model, args.voice, args.output, sys.stdin.buffer.read().decode('utf-8').strip())
    else:
        transcribe(args.model, args.recording, args.output, args.language)
