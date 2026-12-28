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
