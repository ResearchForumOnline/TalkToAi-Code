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
    def test_hangup_never_waits_for_voice_process_creation_or_reaping(self):
        for phase in ('spawn', 'reap'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as folder:
                blocked, release, closed = threading.Event(), threading.Event(), threading.Event()
                child = Mock(stdin=io.BytesIO(),stdout=io.BytesIO())
                child.poll.return_value = None
                def gate():
                    blocked.set()
                    release.wait(4)
                def create(*args, **kwargs):
                    if phase == 'spawn':
                        gate()
                    return child
                if phase == 'reap':
                    child.wait.side_effect = gate
                owner = Mock(persona=True, preference='auto')
                worker = Renderer(owner, Path(folder), 'kokoro', ['fixture'])
                def hangup():
                    worker.close()
                    closed.set()
                with patch('live_voice.subprocess.Popen', side_effect=create):
                    worker.start()
                    closer = threading.Thread(target=hangup, daemon=True)
                    try:
                        self.assertTrue(blocked.wait(3))
                        closer.start()
                        self.assertTrue(closed.wait(1), 'hangup waited for the worker')
                    finally:
                        release.set()
                        worker.join(3)
                        if closer.ident is not None:
                            closer.join(3)
                    self.assertFalse(worker.is_alive() or closer.is_alive())
                    self.assertTrue(child.kill.called)
                    child.wait.assert_called_once_with()
                    self.assertTrue(child.stdin.closed and child.stdout.closed)
                    owner.rendered.emit.assert_not_called()
                    owner.failed.emit.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows PCM worker signals')
    def test_queued_playback_callbacks_ignore_retired_generation(self):
        from voice_engines import WavePlayer
        app = QApplication.instance() or QApplication([])
        player = WavePlayer(None)
        events = []
        player.playbackStarted.connect(lambda track: events.append((track, threading.get_ident())))
        player.stateChanged.connect(lambda state: events.append((state.name, threading.get_ident())))
        def publish(sequence):
            player.nativeStarting.emit(sequence)
            player.nativeFinished.emit(sequence, True)
        def queue(track):
            player.active, player.track = True, track
            worker = threading.Thread(target=publish, args=(player.playback_id,))
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
        queue('retired')
        player.stop()
        queue('current')
        self.assertEqual(events, [])
        app.processEvents()
        main = threading.get_ident()
        self.assertEqual(events, [('current',main), ('Ready',main)])
        self.assertFalse(player.active)

    def test_visible_calls_only_prepare_configured_local_voice_without_playback(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as home, \
                patch('live_voice.voice_backend', return_value=('kokoro',['fixture'])) as choose, \
                patch('live_voice.Renderer') as renderer, patch('ai_person.preload') as model:
            page = PersonPage(Path(home), motion=False)
            voice = page.voice.output
            runner = renderer.return_value
            runner.engine_ready = threading.Event()
            with patch.object(page.voice, 'start') as start, patch.object(voice.player,'play_file') as play:
                try:
                    page._prepare_local_voice()
                    choose.assert_not_called()
                    page.show()
                    app.processEvents()
                    self.assertTrue(page.voice_timer.isActive())
                    page._prepare_local_voice()
                    page._prepare_local_voice()
                    choose.assert_called_once()
                    runner.start.assert_called_once()
                    runner.jobs.put.assert_called_once()
                    self.assertIn('Voice loading', page.info.text())
                    self.assertIn('Model on demand', page.info.text())
                    runner.engine_ready.set()
                    page._wait_status()
                    self.assertIn('Preparing greeting', page.info.text())
                    idx, phrase = voice.opening
                    self.assertTrue(phrase)
                    voice._ready(runner, idx, (Path(home)/'fixture.wav', object()))
                    page._wait_status()
                    self.assertIn('Voice and greeting ready',page.info.text())
                    self.assertFalse(page.voice.active)
                    play.assert_not_called()
                    start.assert_not_called()
                    model.assert_not_called()
                    page._auto_voice_changed(False)
                    self.assertFalse(page.voice_timer.isActive())
                    runner.close.assert_called_once()
                    page._prepare_local_voice()
                    choose.assert_called_once()
                finally:
                    page.close()
                    app.processEvents()

    def test_model_ready_does_not_claim_voice_ready_or_load_twice(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as home, patch('ai_person.threading.Thread') as load:
            page = PersonPage(Path(home), motion=False)
            try:
                page.warm_model()
                pending = page.preload_done
                pending.set()
                with patch.object(page.voice.output,'preparation_status', return_value=('Voice loading',True)):
                    page._warmed(pending,'fixture')
                    self.assertIn('Model ready',page.info.text())
                    self.assertIn('Voice loading',page.info.text())
                    self.assertNotIn('Ready to talk',page.info.text())
                    page.warm_model()
                    self.assertIs(page.preload_done,pending)
                    page._prepared_at -= 61
                    page.warm_model()
                    self.assertIsNot(page.preload_done,pending)
                    page._warmed(pending,'old')
                    self.assertNotIn('old',page.info.text())
                    self.assertEqual(load.call_count,2)
            finally:
                page.leave()
                page.close()
                app.processEvents()

    def test_automatic_preparation_skips_device_speech(self):
        self.app = QApplication.instance() or QApplication([])
        output = SpeechOutput(Path('.'), None, persona=True)
        with patch('live_voice.voice_backend',return_value=('sapi',['fixture'])), patch('live_voice.Renderer') as renderer:
            output.warm(local_voice_only=True)
            self.assertFalse(output.backend)
            renderer.assert_not_called()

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

    def test_join_during_preparation_uses_one_model_load_and_one_voice_worker(self):
        from live_voice import LiveVoice
        self.app = QApplication.instance() or QApplication([])

        page = Mock(stop_event=None, preload_done=None)
        page.stage.call_agent = 'friendly'
        page.voice = Mock(active=False, serial=0)
        page.voice.output = SpeechOutput(Path('.'), None, persona=True)
        self.addCleanup(page.voice.output.stop, close=True)
        page.voice.start.side_effect = lambda **kwargs: LiveVoice.start(page.voice, **kwargs)
        page.warm_model.side_effect = lambda: PersonPage.warm_model(page)
        page.voice.output.preference = 'bm_george'
        with patch('live_voice.voice_backend', return_value=('kokoro', ['configured'])) as choose, \
                patch('live_voice.Renderer') as renderer, \
                patch('ai_person.threading.Thread') as load:
            PersonPage._prepare_call(page)
            pending = page.preload_done
            self.assertFalse(pending.is_set())
            self.assertFalse(page.voice.active)
            PersonPage._typed_call(page)
            self.assertTrue(page.voice.active and page.voice.muted)
            self.assertIs(page.preload_done, pending)
            self.assertIs(page.voice.output.runner, renderer.return_value)
            page.voice._open_recognizer.assert_not_called()
            choose.assert_called_once_with(Path('.'), True, 'bm_george')
            renderer.assert_called_once()
            renderer.return_value.start.assert_called_once()
            load.assert_called_once()
            load.return_value.start.assert_called_once()
            self.assertIsNone(page.voice.output.current)
            self.assertEqual(renderer.return_value.jobs.put.call_count, 1)
            renderer.return_value.close.assert_not_called()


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

    def test_model_digest_matches_standard_sha256_including_embedded_zeroes(self):
        import hashlib
        for sample in (b'', b'\0', b'a\0b\0', bytes(range(256))*1025, b'abc'*700):
            self.assertEqual(self.worker['_sha256_bytes'](sample),hashlib.sha256(sample).hexdigest())

    def test_windows_digest_failure_falls_back_and_releases_the_provider(self):
        import ctypes
        import hashlib
        sample = b'model\0and-more'
        expected = hashlib.sha256(sample).hexdigest()
        engine = SimpleNamespace(
            BCryptOpenAlgorithmProvider=Mock(return_value=0),
            BCryptHash=Mock(return_value=-1),
            BCryptCloseAlgorithmProvider=Mock(return_value=0))
        with patch('os.name','nt'), patch.object(ctypes,'WinDLL',create=True,return_value=engine) as resolve:
            self.assertEqual(self.worker['_sha256_bytes'](sample), expected)
            resolve.assert_called_once_with('bcrypt.dll',winmode=0x800)
            self.assertEqual(engine.BCryptHash.call_args.args[3:5],(sample,len(sample)))
            engine.BCryptCloseAlgorithmProvider.assert_called_once()
            resolve.side_effect = OSError('provider unavailable')
            self.assertEqual(self.worker['_sha256_bytes'](sample), expected)

    def test_model_export_never_edits_an_unverified_graph(self):
        path = Mock()
        path.stat.return_value.st_size = 92361116
        path.read_bytes.return_value = b'wrong model bytes'
        with patch.dict(self.worker, Path=Mock(return_value=path)):
            self.assertIsNone(self.worker['timed_model']('other.onnx'))
            path.read_bytes.assert_called_once()
            path.stat.return_value.st_size -= 1
            self.assertIsNone(self.worker['timed_model']('short.onnx'))
            path.read_bytes.assert_called_once()

    def test_graph_preparation_waits_for_integrity_and_overlaps_voice_import(self):
        verified, opening, importing = threading.Event(),threading.Event(),threading.Event()
        modules = (object(), object(), SimpleNamespace(create_timed=object()))
        prepared = object()

        def verify(_):
            verified.set()
            return b'checked graph'

        def load(raw):
            self.assertTrue(verified.is_set())
            self.assertEqual(raw,b'checked graph')
            opening.set()
            self.assertTrue(importing.wait(2))
            return prepared

        def imports():
            self.assertTrue(opening.wait(2))
            importing.set()
            return modules

        with patch.dict(os.environ, TALKTOAI_CALL_ACTOR='1'), patch('os.cpu_count', return_value=4), \
                patch.dict(sys.modules,onnxruntime=object()), \
                patch.dict(self.worker,timed_model=verify,_load_session=load,_voice_modules=imports):
            self.assertEqual(self.worker['_voice_runtime']('m.onnx',session=True),(modules,prepared))

    def test_untimed_or_rejected_session_uses_the_existing_uncalibrated_reader(self):
        modules = (object(), object(), SimpleNamespace(create_timed=object()))
        for cores in (1,4):
            for result in (None, OSError('read error'), b'checked graph'):
                verify = Mock(side_effect=[result])
                load = Mock(side_effect=RuntimeError('unsupported export'))
                with patch.dict(os.environ,TALKTOAI_CALL_ACTOR='1'),patch('os.cpu_count',return_value=cores), \
                        patch.dict(sys.modules,onnxruntime=object()), \
                        patch.dict(self.worker,timed_model=verify,_load_session=load,_voice_modules=lambda:modules):
                    self.assertEqual(self.worker['_voice_runtime']('m.onnx',session=True),(modules,None))
                verify.assert_called_once_with('m.onnx')
                self.assertEqual(load.call_count, int(result==b'checked graph'))

    def test_worker_pool_unavailable_uses_serial_checked_path(self):
        modules = (object(), object(), SimpleNamespace(create_timed=object()))
        load = Mock(return_value=object())
        with patch.dict(os.environ,TALKTOAI_CALL_ACTOR='1'),patch('os.cpu_count',return_value=4), \
                patch('concurrent.futures.ThreadPoolExecutor.submit', side_effect=RuntimeError('no worker')), \
                patch.dict(self.worker,timed_model=lambda _:b'graph',_load_session=load,_voice_modules=lambda:modules):
            self.assertEqual(self.worker['_voice_runtime']('m.onnx',session=True),(modules,load.return_value))
            load.assert_called_once_with(b'graph')

    def test_standard_reader_and_missing_timing_api_do_not_claim_calibration(self):
        modules = (object(), object(), object())
        for call in ('0','1'):
            verify = Mock(return_value=b'checked graph')
            load = Mock(return_value=object())
            with patch.dict(os.environ,TALKTOAI_CALL_ACTOR=call),patch('os.cpu_count',return_value=4), \
                    patch.dict(sys.modules,onnxruntime=object()), \
                    patch.dict(self.worker,timed_model=verify,_load_session=load,_voice_modules=lambda:modules):
                self.assertEqual(self.worker['_voice_runtime']('m.onnx',session=True),(modules,None))
            if call=='0':
                verify.assert_not_called()
                load.assert_not_called()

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
