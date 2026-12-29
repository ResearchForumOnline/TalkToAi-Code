"""Opening phrase, interruption, and worker lifetime without a microphone or model."""
import io
import json
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
import runpy
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ai_person import PersonPage
from call_speech import zmath_call
from live_voice import Phrases, Renderer


class SpeechLatencyTests(unittest.TestCase):
    def test_opening_balance(self):
        rank = lambda *args: zmath_call('opening_pause', *args)
        self.assertGreater(rank(35, 35, 8, 5, 2), rank(35, 35, 8, 5, 0))
        for args in ((35, 35, 8, 5, -1), (5000, 35, 8, 5, 1),
                     (26, 28, 4, 4, 1), (35, 41, 3, 7, 1), (27, 95, 4, 8, 2)):
            self.assertEqual(rank(*args), 0)

    def test_quick_first_clause(self):
        for opening, rest in (
            ('V14 uses 14 bits', 'to encode one of 32 possible values.'),
            ('The selected model for Agent Zero', 'is agent-zero:iq4-xs (local Ollama).'),
            ('The first time you open the editor,', 'choose a local project and press Run.'),
            ('I can help you debug code, explain ZMath', 'or practise an interview with you.'),
        ):
            text = opening+' '+rest
            for step in (1, 5, len(text)):
                phrases, clips = Phrases(quick_start=True), []
                for i in range(0, len(text), step):
                    clips.extend(phrases.feed(text[i:i+step]))
                clips.extend(phrases.feed('', final=True))
                self.assertEqual(clips, [opening, rest], (step, text))
            self.assertEqual(Phrases().feed(text, final=True), [text])

    def test_long_model_subject(self):
        opening = 'The optional SpectraMind Q ZChip Fit 3 model'
        rest = 'uses weights adjusted in a simulated circuit experiment.'
        self.assertEqual(Phrases(quick_start=True).feed(opening+' '+rest, final=True),
                         [opening, rest])

    def test_avoid_short_or_quoted_splits(self):
        for text in ('You are welcome, and have a nice day.',
                     'My favourite example is "one, two, and three steps to the left".'):
            self.assertEqual(Phrases(quick_start=True).feed(text, final=True), [text])

    def test_only_cancel_stale_kokoro_jobs(self):
        for backend in ('kokoro', 'sapi'):
            renderer = Renderer(None, None, backend, [])
            pipe = io.BytesIO()
            renderer.process = SimpleNamespace(stdin=pipe)
            renderer.inflight = 3
            renderer.retire(2)
            self.assertEqual(pipe.getvalue(), b'')
            renderer.retire(3)
            renderer.retire(3)
            self.assertEqual(renderer.discard_through, 3)
            messages = list(map(json.loads, pipe.getvalue().splitlines()))
            self.assertEqual(messages, [{'cancel': 3}] if backend == 'kokoro' else [])

    def test_explicit_warmup_without_starting_call(self):
        page = Mock(stop_event=None)
        page.voice.active = False
        PersonPage._prepare_call(page)
        page.voice.active = True
        PersonPage._prepare_call(page)
        page.voice.output.warm.assert_called_once_with()
        page.warm_model.assert_called_once_with()
        page.voice.start.assert_not_called()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parent/'scripts/media-voice-worker.py'
        self.worker = runpy.run_path(str(script))['serve'].__globals__

    def test_replay_cache_scope_and_eviction(self):
        rendered = []

        def render(reader, language, output, text):
            rendered.append(text)
            output.write_bytes(text.encode())
            return [text]

        with tempfile.TemporaryDirectory() as folder, patch.dict(self.worker, render=render):
            cache = self.worker['_CallAudio']()
            for number, text in enumerate('abcdefagba'):
                path = Path(folder)/f'{number}.wav'
                self.assertEqual(cache.synthesize(None, 'en', path, text), [text])
                self.assertEqual(path.read_bytes(), text.encode())
            self.assertEqual(''.join(rendered), 'abcdefgb')
            self.worker['_CallAudio']().synthesize(None, 'en', path, 'a')
            self.assertEqual(len(rendered), 9)
            for _ in range(2):
                cache.synthesize(None, 'en', path, 'x'*193)
            self.assertEqual(len(rendered), 11)

    def test_interrupt_and_reuse_engine(self):
        stopped = threading.Event()

        class Options:
            terminate = False

            def __setattr__(self, name, value):
                super().__setattr__(name, value)
                if value:
                    stopped.set()

        def run(outputs, inputs, options):
            if inputs == 'cancel':
                stopped.wait(2)
                if options.terminate:
                    raise RuntimeError('cancelled')
            return [inputs]

        reader = SimpleNamespace(sess=SimpleNamespace(run=run))

        def render(reader, language, output, text):
            cues = reader.sess.run(None, text)
            output.write_bytes(b'pcm')
            return cues

        requests = [{'id': 1, 'text': 'cancel'}, {'cancel': 1}, {'id': 2, 'text': 'next'}]
        pipe = SimpleNamespace(buffer=[json.dumps(msg).encode() for msg in requests])
        engine = lambda *_: nullcontext((reader, 'en'))
        capture = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(capture), \
                patch.dict(sys.modules, onnxruntime=SimpleNamespace(RunOptions=Options)), \
                patch.object(sys, 'stdin', pipe), patch.dict(self.worker, kokoro_reader=engine, render=render):
            self.worker['serve'](None, None, Path(folder))
        messages = list(map(json.loads, capture.getvalue().splitlines()))
        self.assertEqual(messages, [{'ready': True}, {'id': 1, 'ready': False, 'cancelled': True},
                                    {'id': 2, 'ready': True, 'phones': ['next']}])
