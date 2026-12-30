"""Device-free integration tests for call boundaries and optional renderers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ai_person import PersonPage
from hand_actions import Hands
from zero_character import ORIGINAL, ZERO


class StreamingDeadline(unittest.TestCase):
    """Control the clock and QProcess input without recording anyone."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from stream_dictation import StreamDictation
        from PySide6.QtCore import QProcess
        self.now = 30.
        self.enterContext(patch('stream_dictation.time.monotonic', side_effect=lambda: self.now))
        s = self.s = StreamDictation(None)
        self.addCleanup(s.reset)
        s.process = Mock()
        s.process.state.return_value = QProcess.Running
        s.process.bytesAvailable.return_value = s.process.bytesToWrite.return_value = 0
        s.process.write.side_effect = len
        self.results = []
        s.complete.connect(lambda *a: self.results.append(a))
        s.sequence = 7

    def packet(self, body, *, queued=False):
        self.s.process.readAllStandardOutput.return_value = body + b'\n'
        if queued:
            self.s.process.bytesAvailable.return_value = len(body)+1
        else:
            self.s._read()

    def test_late_partial_allows_one_genuine_final(self):
        self.assertTrue(self.s.finish(7))
        self.now += 2.1
        self.packet(b'{"id":7,"partial":"hello"}')
        self.now += .3
        self.s._deadline_elapsed()
        self.assertEqual([], self.results)
        self.assertTrue(1400 <= self.s.deadline.interval() <= 1600)
        self.packet(b'{"id":7,"final":"hello there","confidence":0.96}')
        self.s._deadline_elapsed()
        self.assertEqual([(7, 'hello there', .96)], self.results)
        self.assertFalse(self.s.deadline.isActive())

    def test_only_matching_recent_speech_qualifies(self):
        for msg in (b'{"id":1,"partial":"stale"}', b'{"id":7,"partial":" "}',
                    b'{"id":7,"partial":33}', b'{}'):
            self.s.sequence = 7
            self.assertTrue(self.s.finish(7))
            self.packet(b'{"id":7,"partial":"old"}')
            self.now += 2.4
            self.packet(msg)
            self.s._deadline_elapsed()
            self.assertEqual([(7, '', 0.)], self.results)
            self.results.clear()

    def test_no_indefinite_extension_and_no_late_fallback_duplicate(self):
        self.s.finish(7)
        self.now += 2.4
        self.packet(b'{"id":7,"partial":"test"}')
        self.s._deadline_elapsed()
        self.assertTrue(self.s._extended)
        self.now += 1.5
        self.packet(b'{"id":7,"partial":"test again"}')
        self.s._deadline_elapsed()
        self.packet(b'{"id":7,"final":"discard me","confidence":1}')
        self.s._failed()
        self.assertEqual([(7, '', 0.)], self.results)

    def test_buffered_result_beats_deadline_and_respects_confidence(self):
        self.s.finish(7)
        self.packet(b'{"id":7,"final":"guess","confidence":0.3}', queued=True)
        self.s._deadline_elapsed()
        self.assertEqual([(7, '', .3)], self.results)

    def test_interrupt_cancels_deadline_and_stale_packets(self):
        self.s.finish(7)
        self.s.audio(8, b'\0\0', 16000, 1, 'Int16')
        self.assertFalse(self.s.deadline.isActive())
        self.packet(b'{"id":7,"final":"stale","confidence":1}')
        self.s._deadline_elapsed()
        self.assertEqual([], self.results)
        self.assertEqual(8, self.s.sequence)

    def test_duplicate_finish_and_worker_failure(self):
        self.assertTrue(self.s.finish(7))
        self.assertTrue(self.s.finish(7))
        self.assertEqual(1, self.s.process.write.call_count)
        self.s._failed()
        self.s._deadline_elapsed()
        self.assertEqual([(7, '', 0.)], self.results)

    def test_write_failure_leaves_fallback_to_caller(self):
        self.s.process.write.side_effect = lambda _: -1
        self.assertFalse(self.s.finish(7))
        self.assertFalse(self.s.deadline.isActive())
        self.s._failed()
        self.assertEqual([], self.results)

    def test_overflow_discards_whole_turn_then_recovers(self):
        s = self.s
        block = (b'\0\0',16000,1,'Int16')
        for turn in (8,9):
            if turn == 9:
                s.audio(turn,*block)
            s.process.bytesToWrite.return_value = 2*1024*1024+1
            s.audio(turn,*block)
            s.process.bytesToWrite.return_value = 0
            s.audio(turn,*block)
            self.assertFalse(s.finish(turn))
            self.packet(b'{"id":%d,"final":"wrong tail","confidence":1}' % turn)
            self.assertFalse(s.deadline.isActive())
            self.assertEqual([], self.results)
        s.audio(10,*block)
        self.assertTrue(s.finish(10))
        self.packet(b'{"id":10,"final":"complete","confidence":1}')
        self.assertEqual([(10,'complete',1)], self.results)

    def test_missing_or_truncated_packet_cannot_finalize(self):
        s = self.s
        for turn,failed in enumerate((-1,0,1),8):
            s.process.write.side_effect = lambda line: failed if b'"pcm"' in line else len(line)
            s.audio(turn,b'\0\0',16000,1,'Int16')
            self.assertFalse(s.finish(turn))
            self.packet(b'{"id":%d,"final":"wrong","confidence":1}' % turn)
            self.assertEqual([],self.results)
        count = s.process.write.call_count
        s.audio(11,b'\0\0',16000,1,'Int16')
        self.assertFalse(s.finish(11))
        self.assertEqual(count,s.process.write.call_count)

    def fallback(self):
        from voice_dialog import VoiceController
        c = VoiceController(Path('.'))
        self.addCleanup(c.stop)
        c.hands_free = c.refine_calls = True
        c.sequence, c.stream, c.pending_stream = 7, self.s, (b'pcm', 16000, 1, 'Int16')
        self.s.complete.connect(c.stream_finished)
        self.s.lateFinal.connect(c.stream_late)
        self.words = []
        c.dictated.connect(self.words.append)
        with patch('voice_dialog.threading.Thread.start'):
            self.s.finish(7)
            self.now += 2.4
            self.s._deadline_elapsed()
        self.assertEqual(c.phase, 'transcribing')
        self.assertEqual(c.sequence, 8)
        self.assertIsNotNone(c.cancelled)
        return c

    def test_same_turn_can_win_after_timeout_once(self):
        c = self.fallback()
        stop = c.cancelled
        self.packet(b'{"id":7,"final":"hello","confidence":1}')
        self.assertTrue(stop.is_set())
        self.assertEqual(c.phase, 'idle')
        self.packet(b'{"id":7,"final":"duplicate","confidence":1}')
        c._transcribed(8, 'fallback', '')
        self.assertEqual(['hello'], self.words)

    def test_completed_fallback_cannot_be_overwritten(self):
        c = self.fallback()
        c._transcribed(8, 'fallback', '')
        self.packet(b'{"id":7,"final":"late","confidence":1}')
        self.assertEqual(['fallback'], self.words)

    def test_late_stop_and_uncertain_text_must_wait_for_refinement(self):
        c = self.fallback()
        for word, conf in [('what is the chap', 1.), ('What is that chipper?', 1.),
                           ('low', .83), ('', 1.), ('nan', float('nan'))]:
            c.stream_late(7, word, conf)
        c.stream_late(6, 'old turn', 1.)
        self.s.cue_enabled = True
        self.packet(b'{"id":7,"final":"stop zero","confidence":1}')
        self.assertFalse(c.cancelled.is_set())
        self.assertEqual([], self.words)

    def test_hangup_cancels_both_results(self):
        c = self.fallback()
        c.stop()
        self.packet(b'{"id":7,"final":"late","confidence":1}')
        c._transcribed(8, 'fallback', '')
        self.assertEqual([], self.words)
        self.assertEqual(c.phase, 'idle')


class CallLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        page = self.page = PersonPage(Path(folder), motion=True)
        self.addCleanup(page.close)
        self.voice = page.voice
        self.enterContext(patch.object(page, 'warm_model'))
        self.enterContext(patch.object(self.voice.output, 'warm'))
        self.enterContext(patch('stream_dictation.StreamDictation.open', return_value=None))
        self.enterContext(patch.object(self.voice.capture, 'record', side_effect=self.record))
        self.enterContext(patch('ai_person.reply', return_value=None))
        page.resize(1150, 730)
        page.show()
        self.app.processEvents()
        page.stage.timer.stop()

    def record(self, **kwargs):
        controller = self.voice.capture
        controller.sequence += 1
        controller._set('recording', 'Synthetic input')

    def final(self, text):
        controller = self.voice.capture
        controller._set('transcribing', 'Synthetic recognition')
        controller._transcribed(controller.sequence, text, '')

    def test_typed_call_starts_without_capture_and_requires_explicit_unmute(self):
        with patch('stream_dictation.StreamDictation.open', return_value=None) as recognizer:
            self.page.type_listen.click()
            self.app.processEvents()
            self.assertTrue(self.voice.active and self.voice.muted and self.page.controls.mic.isChecked())
            self.assertTrue(self.page.type_listen.isHidden())
            self.assertEqual(self.voice.capture.phase, 'idle')
            self.voice.begin_reply()
            self.voice._drained()
            self.app.processEvents()
            recognizer.assert_not_called()
            self.voice.capture.record.assert_not_called()
            self.page.controls.mic.click()
            self.assertFalse(self.voice.muted)
            self.assertEqual(self.voice.capture.phase, 'recording')
            recognizer.assert_called_once()
            self.page.toggle_call()
            self.assertFalse(self.voice.active)
            self.assertFalse(self.page.type_listen.isHidden())

    def test_live_caption_does_not_reframe_camera(self):
        self.page._live_words('listening','You · Hi')
        self.app.processEvents()
        size = self.page.stage.size()
        for text in ('You · This is a longer utterance. '*12,'You · Just three words',''):
            self.page._live_words('listening',text)
            self.app.processEvents()
            self.assertEqual(self.page.stage.size(),size)

    def test_final_queued_before_mute_is_retired_even_after_unmute(self):
        self.page.toggle_call()
        self.final('Show four fingers.')
        self.voice.set_muted(True)
        self.voice.set_muted(False)
        QTest.qWait(40)
        self.assertEqual(self.page.history, [])
        self.assertFalse(self.page.stage.hand_steps)
        self.final('Show two fingers.')
        QTest.qWait(40)
        self.assertEqual(len(self.page.history), 2)

    def test_switch_cancels_queued_utterance_and_in_flight_recognizer(self):
        page = self.page
        page.toggle_call()
        self.final('Show three fingers.')
        page.set_character(ZERO)
        QTest.qWait(40)
        self.assertEqual(page.history, [])
        self.assertFalse(page.stage.hand_steps)
        self.assertEqual(self.voice.phase, 'listening')
        old = self.voice.capture.sequence
        self.voice.capture._set('transcribing', 'Synthetic recognition')
        page.set_character(ORIGINAL)
        self.voice.capture._transcribed(old, 'Show two fingers.', '')
        QTest.qWait(40)
        self.assertEqual(page.history, [])
        self.assertEqual(self.voice.phase, 'listening')
        self.assertFalse(self.voice.responding)

    def test_character_drafts_are_independent(self):
        page = self.page
        page.input.setText('Original draft.')
        page.set_character(ZERO)
        self.assertEqual(page.input.text(), '')
        page.input.setText('Zero draft.')
        page.set_character(ORIGINAL)
        self.assertEqual(page.input.text(), 'Original draft.')
        page.new_chat()
        page.set_character(ZERO)
        self.assertEqual(page.input.text(), 'Zero draft.')
        page.set_character(ORIGINAL)
        self.assertEqual(page.input.text(), '')

    def test_short_homophone_only_after_a_spoken_hand_count(self):
        page = self.page
        self.assertFalse(page.call_control('Now for...', spoken=True))
        page.submit('Show three fingers on your left hand.', typed=False)
        self.assertFalse(page.call_control('Now for...'))
        self.assertFalse(page.call_control('Now for another subject.', spoken=True))
        page.submit('Now for...', typed=False)
        self.assertEqual(page.stage.hand_steps, (Hands(4),))
        self.assertEqual(page.history[-2]['content'], 'Now for...')
        page.submit('Switch hands.', typed=False)
        self.assertEqual(page.stage.hand_steps, (Hands(None,4),))

    def test_failed_stream_is_not_complete_or_replayable(self):
        def failed(*args, **kwargs):
            args[4]('delta','A partial sentence')
            raise RuntimeError('Fixture disconnected.')
        with patch('ai_person.reply', side_effect=failed):
            self.page.submit('Explain the weather.')
            self.wait_for_turn()
        self.assertTrue(self.page.history[-1].get('interrupted'))
        self.assertFalse(self.page.retry_button.isHidden())
        self.page.submit('Repeat your last answer')
        self.assertNotIn('partial sentence', self.page.history[-1]['content'])

    def wait_for_turn(self):
        until = time.monotonic() + 4
        while self.page.stop_event and time.monotonic() < until:
            QTest.qWait(10)
        self.assertIsNone(self.page.stop_event)

    def test_delayed_wav_cleanup_does_not_block_next_phrase(self):
        out = self.voice.output
        out.current = 1, 'One phrase.'
        out.playing_file = Path(out.state) / 'still-locked.wav'
        out.input_done = True
        drained = []
        out.drained.connect(lambda:drained.append(True))
        with patch.object(Path,'unlink',side_effect=PermissionError('File still in use')):
            out._end(SimpleNamespace(name='Ready'))
        self.assertEqual(drained,[True])
        self.assertIsNone(out.current)


    def test_renderer_duplicate_does_not_retire_the_active_file(self):
        out = self.voice.output
        out.runner = worker = Mock()
        out.backend = 'kokoro'
        out.current = (19, 'Earlier.')
        out.waiting[20] = 'Next.'
        rendered = Path(out.state) / 'one.wav'
        rendered.write_bytes(b'test')
        prepared = []
        out.prepared.connect(lambda *args: prepared.append(args))
        out._ready(worker, 20, (rendered, None))
        out._ready(worker, 20, (rendered, None))
        self.assertEqual(len(prepared), 1)
        self.assertTrue(rendered.is_file())
        with patch.object(out.player, 'play_file') as play:
            out._end(SimpleNamespace(name='Ready'))
            out._ready(worker, 20, (rendered, None))
            self.assertTrue(rendered.is_file())
            play.assert_called_once_with(rendered, None)
            out._end(SimpleNamespace(name='Ready'))
        self.assertFalse(rendered.exists())

    def test_renderer_fallback_retires_queued_audio_once(self):
        out = self.voice.output
        out.runner = worker = Mock()
        out.backend = 'kokoro'
        out.current = (5, 'Current phrase')
        out.waiting.update({6:'First queued', 7:'Second queued'})
        out.pending.append((8,'Final'))
        wav = Path(out.state) / 'prepared.wav'
        wav.write_bytes(b'test')
        out._ready(worker, 6, (wav, None))
        out._fallback(worker, 'Render failed')
        out._fallback(worker, 'Late failure from the same job')
        self.assertFalse(wav.exists())
        self.assertEqual(list(out.pending), [(6,'First queued'), (7,'Second queued'), (8,'Final')])
        self.assertEqual(out.current, (5,'Current phrase'))
        worker.close.assert_called_once_with()

    def test_cancelled_system_voice_cannot_finish_the_new_reply(self):
        out = self.voice.output
        old = out.system = Mock()
        out.backend = 'system'
        out.current = (1, 'Cancel')
        out.stop()
        self.assertIsNone(out.system)
        old.stop.assert_called_once_with()
        out.system = Mock()
        out.current = (2, 'Keep this')
        out._system_state(SimpleNamespace(name='Ready'), old)
        self.assertEqual(out.current, (2, 'Keep this'))
        out._system_state(SimpleNamespace(name='Ready'), out.system)
        self.assertIsNone(out.current)

    def test_missing_face_layer_renders_backup_in_the_same_paint(self):
        import person_stage
        stage = self.page.stage
        rig = stage.rigs[False]
        with patch.object(rig, 'available', True), \
             patch.object(rig, 'render', return_value=QImage()), \
             patch('person_stage.paint_portrait', wraps=person_stage.paint_portrait) as fallback:
            stage.grab()
            self.assertTrue(fallback.called)

    def test_system_voice_word_events_animate_and_stop_without_a_wav(self):
        stage = self.page.stage
        out = self.voice.output
        self.voice.active = self.voice.responding = self.voice.muted = True
        out.backend = 'system'
        for hood in (False, True):
            with self.subTest(hood=hood):
                stage.set_faceless(hood)
                out.system = Mock()
                out.current = (7, 'Please move slowly. Wait for me.')
                speaking = SimpleNamespace(name='Speaking')
                out._system_state(speaking, Mock())   # retired backend
                self.assertIsNone(stage.track)
                out._system_state(speaking, out.system)
                self.assertEqual(stage.phase, 'speaking')
                self.assertIsNotNone(stage.track)
                self.assertIsNotNone(stage.envelope)
                self.assertEqual(bool(stage.film.motion), not hood)
                out.word.emit('Please')
                self.assertEqual(stage.word_clock.next, 1)
                out._system_state(SimpleNamespace(name='Ready'), out.system)
                self.assertIsNone(stage.track)
                self.assertIsNone(stage.word_clock)
                self.assertFalse(stage.film.motion)
                out.word.emit('move')
                self.assertIsNone(stage.track)

    def test_gaze_during_speech_keeps_held_fingers_and_the_same_voice_clock(self):
        from person_audio import SpeechTrack
        import person_stage
        page, stage = self.page, self.page.stage
        voice = self.voice
        voice.active = voice.responding = voice.muted = True
        target = Hands(2, 4)
        track = SpeechTrack.from_system_text('Keep talking through the hand gesture.')
        now = 507.
        with patch.object(person_stage,'time',SimpleNamespace(monotonic=lambda:now)), \
             patch.object(voice,'interrupt') as stop:
            stage.status('speaking','Speaking')
            stage.playback(track)
            stage.show_hands((target,),keep=True)
            page.last_hands = target
            now += .81
            stage.grab()
            start = stage.track_start
            page.submit('Look to your left')
            now += .78
            stage.grab()
            self.assertGreater(stage.pose[10], 4.9)
            self.assertEqual(stage.arms[8:13], (1,1,1,1,0))
            self.assertEqual(stage.arms[23:28], (1,1,0,0,0))
            self.assertTrue(stage.keep_pose)
            self.assertEqual(page.last_hands, target)
            self.assertIs(stage.track, track)
            self.assertEqual(stage.track_start, start)
            stop.assert_not_called()
            stage.interrupt()
            now += .9
            stage.grab()
            self.assertIsNone(stage.track)
            self.assertFalse(stage.hand_steps)
            self.assertEqual(stage.arms[0]+stage.arms[15], 0.)
