"""Opening phrase, interruption, and worker lifetime without a microphone or model."""
import io
import json
import os
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
import runpy
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from ai_person import PersonPage, _EchoGuard
from call_speech import zmath_call
from live_voice import Phrases, Renderer, SpeechOutput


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
            ('The selected model for AI Person', 'is ai-person-agent-zero:iq4-xs (local Ollama).'),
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

    def test_spoken_initials_keep_identifiers_intact(self):
        from live_voice import _spoken_cost
        self.assertGreater(_spoken_cost('AI Person'), len('AI Person'))
        self.assertGreater(_spoken_cost('USB and GPU'), len('USB and GPU'))
        for word in ('AI-voice', 'myAI', 'AI.bin', 'LLM:tiny', 'GUI', 'STOP', 'ai'):
            self.assertEqual(_spoken_cost(word), len(word))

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
        page.stage.call_agent = 'friendly'
        PersonPage._prepare_call(page)
        page.voice.active = True
        PersonPage._prepare_call(page)
        page.voice.output.warm.assert_called_once_with()
        page.voice.output.prepare_opening.assert_called_once_with('Hey, good to see you!')
        page.warm_model.assert_called_once_with()
        page.voice.start.assert_not_called()


class OpeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        voice = self.voice = SpeechOutput(self.folder, None, persona=True)
        voice.backend, voice.warm_preference = 'kokoro', voice.preference
        self.runner = voice.runner = Mock()
        self.play = self.enterContext(patch.object(voice.player, 'play_file'))
        self.prepared = Mock()
        voice.prepared.connect(self.prepared)
        self.addCleanup(voice.stop, close=True)

    def _clip(self, filename='opening.wav'):
        path = self.folder/filename
        path.write_bytes(b'test')
        return path, object()

    def test_silent_until_approved_even_if_audio_is_complete(self):
        voice, runner = self.voice, self.runner
        voice.prepare_opening('Saturn.')
        voice.prepare_opening('Saturn.')
        runner.jobs.put.assert_called_once_with((1, 'Saturn.'))
        clip = self._clip()
        voice._ready(runner, 1, clip)
        voice._ready(runner, 1, clip)
        self.play.assert_not_called()
        self.prepared.assert_not_called()
        self.assertTrue(clip[0].is_file())
        voice.add('Saturn.')
        self.play.assert_called_once_with(*clip)
        self.prepared.assert_called_once_with(*clip)
        self.assertIsNone(voice.opening)
        self.assertEqual(voice.current, (1,'Saturn.'))
        runner.jobs.put.assert_called_once()

    def test_accept_before_ready_preserves_queue_order(self):
        voice, runner = self.voice, self.runner
        voice.prepare_opening('First.')
        voice.add('First.')
        voice.add('Second.')
        voice.prepare_opening('Cannot run during real speech.')
        voice.finish()
        self.assertEqual(runner.jobs.put.call_count, 2)
        second = self._clip('second.wav')
        voice._ready(runner, 2, second)
        self.play.assert_not_called()
        first = self._clip()
        voice._ready(runner, 1, first)
        self.play.assert_called_once_with(*first)
        voice._end(SimpleNamespace(name='Ready'))
        self.play.assert_called_with(*second)

    def test_mismatch_interruption_and_late_results_stay_silent(self):
        voice, runner = self.voice, self.runner
        voice.prepare_opening('Obsolete.')
        old = self._clip()
        voice._ready(runner, 1, old)
        voice.add('Corrected.')
        runner.retire.assert_called_once_with(1)
        self.assertFalse(old[0].exists())
        self.assertEqual(voice.waiting, {2:'Corrected.'})
        voice.stop()
        voice.prepare_opening('Obsolete again.')
        voice.finish()
        late = self._clip()
        voice._ready(runner, 3, late)
        self.assertFalse(late[0].exists())
        self.play.assert_not_called()
        self.prepared.assert_not_called()
        self.assertFalse(voice.waiting or voice.ready or voice.opening)

    def test_replaced_or_retired_worker_never_releases_a_preview(self):
        voice, runner = self.voice, self.runner
        voice.prepare_opening('First.')
        voice.prepare_opening('Second.')
        runner.retire.assert_called_once_with(1)
        first, second = self._clip('first.wav'), self._clip('second.wav')
        voice._ready(runner, 1, first)
        voice._ready(runner, 2, second)
        voice.stop(close=True)
        voice._ready(runner, 2, second)
        self.assertFalse(first[0].exists() or second[0].exists())
        self.play.assert_not_called()
        self.prepared.assert_not_called()
        self.assertIsNone(voice.opening)

    def test_none_for_other_voices_and_oversize_text(self):
        voice = self.voice
        for backend in ('sapi', 'piper', 'system', 'silent'):
            voice.backend = backend
            voice.prepare_opening('No preview.')
        voice.backend = 'kokoro'
        voice.prepare_opening('x'*113)
        voice.prepare_opening('https://example.org')
        voice.persona = False
        voice.prepare_opening('Reader.')
        self.runner.jobs.put.assert_not_called()

    def test_short_call_prepares_only_one_phrase_without_releasing_a_delta(self):
        events = []
        guard = _EchoGuard('Name one. One word please.', lambda *e:events.append(e),
                           short_call=True, preview=True)
        text = 'Saturn.\n\n\nSaturn.'
        for token in text:
            guard('delta',token)
        self.assertEqual(events,[('voice_preview','Saturn.')])
        guard('message',{'content':text})
        self.assertEqual(events[1:],[('delta','Saturn.'), ('message',{'content':'Saturn.'})])

    def test_requested_repeat_and_non_voice_chat_never_prepare_an_opening(self):
        for prompt, enabled in [('Repeat this.',True), ('Where?',False)]:
            events = []
            guard = _EchoGuard(prompt,lambda *e:events.append(e),short_call=True,preview=enabled)
            guard('delta','North. North.')
            guard('message',{'content':'North. North.'})
            self.assertNotIn('voice_preview',[kind for kind,_ in events])

    def test_discarded_answer_is_not_committed(self):
        events = []
        text = 'We should head straight to the station.'
        guard = _EchoGuard('Where?', lambda *e:events.append(e), [text],
                           short_call=True, preview=True)
        guard('delta',text)
        guard('message',{'content':text})
        self.assertTrue(guard.echo)
        self.assertEqual(events,[('voice_preview',text)])

    def test_preview_can_never_override_a_final_correction(self):
        events = []
        guard = _EchoGuard('Where?',lambda *e:events.append(e),short_call=True,preview=True)
        guard('delta','Turn left.')
        guard('message',{'content':'Turn right.'})
        self.assertEqual(events, [('voice_preview','Turn left.'),('delta','Turn right.'),
                                  ('message',{'content':'Turn right.'})])


class WorkerTests(unittest.TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parent/'scripts/media-voice-worker.py'
        self.worker = runpy.run_path(str(script))['serve'].__globals__

    def test_multicore_call_imports_overlap_verification_and_wait_for_approval(self):
        began, importing = threading.Event(), threading.Event()
        exports = SimpleNamespace(create_timed=object())
        modules = (object(), object(), exports)

        def verify(model):
            began.set()
            if not importing.wait(2):
                return None
            return b'approved'

        def load_modules():
            self.assertTrue(began.wait(2))
            importing.set()
            return modules

        with patch.dict(os.environ, TALKTOAI_CALL_ACTOR='1'), patch('os.cpu_count', return_value=4), \
                patch.dict(self.worker, timed_model=verify, _voice_modules=load_modules):
            self.assertEqual(self.worker['_voice_runtime']('voice.onnx'), (modules, b'approved'))

    def test_missing_export_or_failed_verification_never_supplies_calibration(self):
        for count in (1, 4):
            for engine in (object(), SimpleNamespace(create_timed=object())):
                modules = (object(), object(), engine)
                for check in (Mock(return_value=None), Mock(side_effect=OSError('failed read'))):
                    with patch.dict(os.environ, TALKTOAI_CALL_ACTOR='1'), \
                            patch('os.cpu_count',return_value=count), \
                            patch.dict(self.worker, timed_model=check, _voice_modules=lambda:modules):
                        self.assertEqual(self.worker['_voice_runtime']('unknown.onnx'), (modules, None))

    def test_single_core_stays_serial_and_non_call_skips_optional_export(self):
        for call in ('0','1'):
            order = []
            modules = (object(), object(), SimpleNamespace(create_timed=object()))

            def imports():
                order.append('import')
                return modules

            def verify(path):
                order.append('verify')
                return b'approved'

            with patch.dict(os.environ, TALKTOAI_CALL_ACTOR=call), patch('os.cpu_count', return_value=1), \
                    patch.dict(self.worker, timed_model=verify, _voice_modules=imports):
                runtime = self.worker['_voice_runtime']('voice.onnx')
            self.assertEqual(order, ['import','verify'] if call=='1' else ['import'])
            self.assertEqual(runtime, (modules,b'approved' if call=='1' else None))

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
