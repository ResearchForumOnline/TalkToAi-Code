"""Exercise the native Chat controls with a simulated microphone and local recognizer."""
import array
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QBuffer, QIODevice, QObject, Signal, Qt
from PySide6.QtMultimedia import QAudioFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from shiboken6 import delete, isValid

import studio
import voice_dialog as voice


class VoiceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        for key, path in [('HOME', root), ('STATE', root), ('SESSION', root/'studio.json'),
                          ('CONNECTIONS', root/'connections.json'), ('PROVIDERS', root/'providers.json')]:
            self.stack.enter_context(patch.object(studio, key, path))
        for method in ('health', 'refresh_mail_status', 'install_tray', '_poll_local_models'):
            self.stack.enter_context(patch.object(studio.Studio, method))
        self.stack.enter_context(patch.object(studio, 'EscapeCancel'))
        self.stack.enter_context(patch.object(voice, '_uses_keyboard_dictation', return_value=False))
        self.permissions = self.stack.enter_context(patch.object(
            voice, '_request_microphone', side_effect=lambda parent, resolved: resolved(True)))
        self.recognize = self.stack.enter_context(patch.object(voice, '_recognize'))
        self.w = studio.Studio()
        self.w.show()
        self.app.processEvents()
        def close():
            if isValid(self.w):
                self.w.allow_quit = True
                self.w.close()
                self.w.deleteLater()
                self.app.processEvents()
        self.stack.callback(close)

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(predicate())

    def test_zero_routes_designs_to_a_new_studio_task_and_preserves_drafts(self):
        w = self.w
        original = w.task
        w.prompt.setPlainText('Keep this unfinished draft')
        for request, expected in (
                ('Hey Zero, make an image of a glass fox.', 'make an image of a glass fox.'),
                ('Zero, create a three D scene of an orbital sculpture in Blender.', 'create a 3D scene of an orbital sculpture in Blender.')):
            w.open_person()
            with patch.object(w, 'send') as send:
                w.person.submit(request)
                send.assert_called_once_with()
            self.assertEqual(w.pages.currentIndex(), 0)
            self.assertEqual(w.prompt.toPlainText(), expected)
            self.assertNotEqual(w.task['id'], original['id'])
            self.assertEqual(w.person.history[-2]['content'], request)
        self.assertEqual(original['draft'], 'Keep this unfinished draft')
        w.open_person()
        w.attachments.append({'name': 'pending.txt'})
        with patch.object(w, 'send') as send:
            w.person.submit('Draw a glass fox.')
            send.assert_not_called()
        self.assertIs(w.pages.currentWidget(), w.person)
        self.assertIn('unsent attachment', w.person.history[-1]['content'])

    def test_native_wave_completion_releases_controls_and_ignores_a_stopped_reply(self):
        from voice_engines import PiperSpeaker
        from PySide6.QtTextToSpeech import QTextToSpeech

        speaker = PiperSpeaker('', '', self.w)
        if sys.platform != 'win32':
            speaker.nativeFinished.connect(speaker._native_finished)
        changes = []
        speaker.stateChanged.connect(changes.append)
        playing, release = threading.Event(), threading.Event()
        def play_sound(data, cancelled, started):
            started()
            if data == b'first recording':
                playing.set()
                if cancelled.wait(3):
                    release.set()
                return False
            return release.wait(3)
        with patch('windows_pcm.play', side_effect=play_sound):
            speaker.active = True
            previous = speaker.playback_id
            speaker._play_windows(b'first recording')
            self.wait(playing.is_set)
            speaker.stop()
            speaker.active = True
            speaker._native_finished(previous, True)
            self.assertTrue(speaker.active)
            speaker._play_windows(b'second recording')
            self.wait(lambda: bool(changes))
        self.assertTrue(release.is_set())
        self.assertEqual(changes, [QTextToSpeech.State.Ready])
        self.assertFalse(speaker.active)

    def microphone(self, data):
        # A device supporting only its common 48 kHz stereo float format.
        native = QAudioFormat()
        native.setSampleFormat(QAudioFormat.SampleFormat.Float)
        native.setSampleRate(48000)
        native.setChannelCount(2)
        device = SimpleNamespace(isNull=lambda:False, preferredFormat=lambda:native,
                                 isFormatSupported=lambda fmt:fmt == native)
        class Source(QObject):
            stateChanged = Signal(object)
            def __init__(self, device, fmt, parent):
                super().__init__(parent)
                self.buffer = QBuffer(self)
                self.buffer.setData(data)
            def start(self):
                self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                return self.buffer
            def error(self):
                return SimpleNamespace(name='NoError')
            def stop(self):
                self.buffer.close()
        self.stack.enter_context(patch('PySide6.QtMultimedia.QMediaDevices.defaultAudioInput',return_value=device))
        return self.stack.enter_context(patch('PySide6.QtMultimedia.QAudioSource',side_effect=Source))

    def click(self, widget):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)

    def test_hands_free_uses_current_chat_and_code_preserves_draft(self):
        w = self.w
        with patch('live_voice.SpeechOutput.warm'), patch.object(voice.VoiceController,'record'), patch.object(w,'send') as send:
            for kind in ('chat','code'):
                w.switch_workspace(kind)
                w.prompt.setPlainText('My unfinished draft')
                self.click(w.call_bar.button)
                self.assertTrue(w.live_call.active)
                self.assertEqual(w.live_task_id,w.task['id'])
                found = []
                def normal_send():
                    found.append((w.task['kind'],w.prompt.toPlainText()))
                    w.prompt.clear()
                send.side_effect=normal_send
                w.live_call.utterance.emit('Use the current conversation.')
                self.assertEqual(found,[(kind,'Use the current conversation.')])
                self.assertEqual(w.prompt.toPlainText(),'My unfinished draft')
                self.click(w.call_bar.button)
                self.assertFalse(w.live_call.active)

    def test_call_stops_when_person_or_another_task_opens(self):
        w = self.w
        with patch('live_voice.SpeechOutput.warm'), patch.object(voice.VoiceController,'record'):
            self.click(w.call_bar.button)
            w.new_task()
            self.assertFalse(w.live_call.active)
            self.click(w.call_bar.button)
            self.click(w.person_button)
            self.assertFalse(w.live_call.active)
            self.assertIs(w.pages.currentWidget(),w.person)
            with patch('ai_person.preload'):
                self.click(w.person.controls.button)
            self.assertTrue(w.person.voice.active)
            w.person.back.emit()
            self.assertFalse(w.person.voice.active)

    def test_video_waits_through_short_phrase_gaps_and_interrupt_is_immediate(self):
        from live_voice import LiveVoice
        live=LiveVoice(self.root,persona=True)
        live.active=live.responding=True
        playback=[]
        live.playback.connect(playback.append)
        with patch.object(live.capture,'record'):
            live._started('first')
            live._quiet()
            self.assertTrue(live.phrase_gap.isActive())
            self.assertEqual(live.phase,'speaking')
            live._started('second')
            self.assertFalse(live.phrase_gap.isActive())
            self.assertEqual(playback,['first','second'])
            live._quiet()
            live.interrupt()
            self.assertFalse(live.phrase_gap.isActive())
            self.assertIsNone(playback[-1])
            self.assertFalse(live.responding)
            live.end()

    def test_speakers_gate_mic_and_headphones_interrupt_inflight_turn(self):
        from live_voice import LiveVoice
        live = LiveVoice(self.root)
        with patch.object(live.output,'warm'), patch.object(live.capture,'record'):
            live.start()
            live.capture.phase='recording'
            cancellations = []
            live.interruptRequested.connect(lambda: cancellations.append(True))
            live.begin_reply()
            self.assertEqual(live.capture.phase,'idle')
            live.headphones = True
            live.capture.phase='recording'
            live._onset()
            live._heard('[BLANK_AUDIO]')
            live._heard('(clears throat)')
            live._heard('[Music] (breathing)')
            self.assertTrue(live.responding)
            live._heard('another question')
            self.assertFalse(live.responding)
            self.assertEqual(cancellations,[True])
            self.assertEqual(live.capture.phase,'recording')
            live.end()
            live._started(object())
            self.assertEqual(live.phase,'idle')

    def test_speaker_echo_is_not_a_new_turn_but_distinct_interruption_is(self):
        from live_voice import LiveVoice
        live = LiveVoice(self.root)
        received = []
        live.utterance.connect(received.append)
        with patch.object(live.output,'warm'), patch.object(live.capture,'record'):
            live.start()
            live.headphones = True
            live.begin_reply()
            live.output.current = (1, 'You are welcome to visit the silver clock tower.')
            live._started(None)
            live.capture.phase = 'recording'
            live._onset()
            live._partial(live.capture.sequence,'you')
            live._heard('you')
            self.app.processEvents()
            self.assertEqual(live.phase,'speaking')
            self.assertEqual(received,[])
            live._onset()
            live._partial(live.capture.sequence,'these purposes our in england')
            self.assertTrue(live.responding)
            live._partial(live.capture.sequence,'stop zero')
            live._heard('Stop Zero, change the subject')
            self.app.processEvents()
            self.assertFalse(live.responding)
            self.assertEqual(received,['change the subject'])
            live.end()

    def test_phrase_stream_preserves_decimals_abbreviations_and_trailing_words(self):
        from live_voice import Phrases
        phrases=Phrases()
        self.assertEqual(phrases.feed('Dr. Hall said 3.'),[])
        self.assertEqual(phrases.feed('5 was right. And'),['Dr. Hall said 3.5 was right.'])
        self.assertEqual(phrases.feed(' we agreed.',final=True),['And we agreed.'])
        self.assertEqual(phrases.feed('Hello! I can'), [])
        self.assertEqual(phrases.feed(' wave.', final=True), ['Hello! I can wave.'])
        self.assertEqual(phrases.feed('Yes!', final=True), ['Yes!'])

    def test_voice_starts_at_a_complete_first_clause_and_preserves_remaining_words(self):
        from live_voice import Phrases
        clause='I would test the model with a familiar object first,'
        opening=Phrases(quick_start=True)
        self.assertEqual(opening.feed(clause+' then '),[clause])
        self.assertEqual(opening.feed('ask about its colour.',final=True),['then ask about its colour.'])
        self.assertEqual(Phrases().feed(clause+' then '),[])

    def test_high_confidence_call_turn_skips_whisper_and_uncertain_turn_refines(self):
        from unittest.mock import Mock, patch
        from voice_dialog import VoiceController
        for score, refine in ((.97,False),(.78,True)):
            capture = Mock(spec=VoiceController)
            capture.sequence, capture.pending_stream, capture.refine_calls = 7, ('audio',), True
            capture.stream = Mock(cue_enabled=False)
            capture.state_dir = Path('.')
            with patch('voice_transcription.find_whisper',return_value='installed'):
                VoiceController.stream_finished(capture,7,'a red bicycle',score)
            if refine:
                capture._start_job.assert_called_once_with(capture=('audio',))
            else:
                capture._start_job.assert_not_called()
                capture._transcribed.assert_called_once_with(7,'a red bicycle','')

    def test_only_ambiguous_complete_call_questions_recheck_a_chip_name(self):
        from unittest.mock import Mock
        from voice_dialog import VoiceController
        capture = VoiceController(self.root)
        capture.refine_calls = True
        words = []
        capture.dictated.connect(words.append)
        with patch.object(capture, '_start_job') as job, patch('voice_transcription.find_whisper', return_value=True):
            for heard, second, expected in [('what is the chap', 'What is Z-Chep?', 'What is Z-Chep?'),
                                            ('what is that chipper', 'What is Z chip?', 'What is Z chip?'),
                                            ('what is that chipper', 'What is the chipper?', 'what is that chipper'),
                                            ('what is the chap', '', 'what is the chap'),
                                            ('what is the chap', 'Open a browser', 'what is the chap')]:
                capture.pending_stream = ('audio',)
                capture._set('transcribing', 'test')
                capture.stream_finished(capture.sequence, heard, 1.)
                job.assert_called_once_with(capture=('audio',))
                job.reset_mock()
                capture._transcribed(capture.sequence, second, '' if second else 'recognizer stopped')
                self.assertEqual(words.pop(), expected)
            for phrase, call, cue in [('what is the chap doing', True, False),
                                      ('what is a wood chipper', True, False),
                                      ('what is the chap', False, False), ('what is that chipper', True, True)]:
                capture.stream = Mock(cue_enabled=cue)
                capture.refine_calls = call
                capture.pending_stream = ('audio',)
                capture._set('transcribing', 'test')
                capture.stream_finished(capture.sequence, phrase, 1.)
                self.assertEqual(words.pop(), phrase)
                job.assert_not_called()
        capture.refine_calls = True
        capture.stream = None
        capture.pending_stream = ('audio',)
        capture._set('transcribing', 'test')
        with patch('voice_transcription.find_whisper', return_value=None):
            capture.stream_finished(capture.sequence, 'what is the chap', .99)
        self.assertEqual(words, ['what is the chap'])

    def test_spoken_software_exclusion_keeps_original_transcript_and_only_uses_offline_portrait(self):
        from chat_intent import media_request, self_portrait_mode
        self.w.open_person()
        page = self.w.person
        with patch.object(page, 'create_in_studio', return_value='Tested offline handoff.') as deliver:
            for heard in ("draw a picture of yourself but don't use comfy you i",
                          "draw a picture of yourself but don't use come for you i"):
                page.submit(heard, typed=False)
                deliver.assert_called_once()
                self.assertEqual(page.history[-2]['content'], heard)
                kind, text = media_request(deliver.call_args.args[0])
                self.assertEqual((kind, self_portrait_mode(text)), ('image', 'offline'))
                deliver.reset_mock()

    def test_record_finish_transcribes_private_file_into_edited_draft(self):
        w = self.w
        self.assertIsNone(w.voice)
        self.permissions.assert_not_called()
        self.assertTrue(w.voice_record_button.isVisible())
        self.assertFalse(w.voice_read_button.isEnabled())
        source = self.microphone(array.array('f', [.25, -.25] * 2400).tobytes())
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        captured = []
        def recognize(path, state, stop, status):
            captured.append(path)
            with wave.open(str(path), 'rb') as audio:
                self.assertEqual((audio.getframerate(),audio.getnchannels(),audio.getsampwidth(),audio.getnframes()),
                                 (48000, 2, 2, 2400))
                self.assertEqual(array.array('h', audio.readframes(1)).tolist(), [8191,-8191])
            self.assertEqual(state, self.root)
            status('Recognizing locally…')
            started.set()
            release.wait(4)
            return 'Spoken message.'
        self.recognize.side_effect = recognize
        w.prompt.setPlainText('Hello')
        self.click(w.voice_record_button)
        self.assertEqual(w.voice_record_button.text(), 'Finish')
        self.assertTrue(w.voice_cancel_button.isVisible())
        self.assertIn('Recording', w.voice_status.text())
        self.click(w.voice_record_button)
        self.wait(lambda:started.is_set() and w.voice_status.text()=='Recognizing locally…')
        self.assertEqual(w.voice_record_button.text(), 'Stop')
        w.prompt.setPlainText('Hello from my keyboard.')
        release.set()
        self.wait(lambda:w.voice.phase=='idle')
        self.assertEqual(w.prompt.toPlainText(),'Hello from my keyboard. Spoken message.')
        self.assertEqual(w.task['draft'], w.prompt.toPlainText())
        self.assertEqual(w.task['messages'], [])
        self.assertFalse(captured[0].exists())
        self.assertFalse(captured[0].parent.exists())
        source.assert_called_once()

    def test_permission_wait_cancel_denial_and_mac_keyboard_fallback(self):
        w = self.w
        waiting = []
        self.permissions.side_effect = lambda parent, result:waiting.append(result)
        with patch.object(voice, '_Microphone') as source:
            self.click(w.voice_record_button)
            self.assertEqual(w.voice.phase, 'permission')
            self.click(w.voice_record_button)
            waiting.pop()(True)
            self.assertEqual(w.voice.phase, 'idle')
            self.click(w.voice_record_button)
            waiting.pop()(False)
            self.assertIn('denied',w.voice_status.text())
            with patch.object(voice,'_uses_keyboard_dictation',return_value=True):
                self.click(w.voice_record_button)
            self.assertIn('Dictation shortcut', w.voice_status.text())
            self.assertTrue(w.prompt.hasFocus())
            source.assert_not_called()

    def test_empty_audio_empty_transcript_and_retry(self):
        w = self.w
        self.microphone(b'')
        self.click(w.voice_record_button)
        self.click(w.voice_record_button)
        self.wait(lambda:'No audio' in w.voice_status.text())
        self.recognize.assert_not_called()
        path = self.root / 'speech.wav'
        path.write_bytes(b'private user file')
        self.recognize.side_effect = ['   ', 'Second try']
        with patch.object(studio.QFileDialog, 'getOpenFileName', return_value=(str(path),'')):
            w.voice_file_action.trigger()
        self.wait(lambda:'No speech' in w.voice_status.text())
        w.transcribe_voice_file(path)
        self.wait(lambda:w.prompt.toPlainText()=='Second try')
        self.assertEqual(path.read_bytes(), b'private user file')

    def test_stop_then_retry_ignores_late_result_and_preserves_import(self):
        w = self.w
        path = self.root / 'keep.wav'
        path.write_bytes(b'keep')
        stop_events, started, release = [], threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def recognize(path, state, stop, status):
            stop_events.append(stop)
            if len(stop_events) == 1:
                started.set()
                release.wait(4)
                status('Obsolete')
                return 'Obsolete'
            return 'New transcript'
        self.recognize.side_effect = recognize
        w.transcribe_voice_file(path)
        self.wait(started.is_set)
        self.click(w.voice_record_button)
        self.assertTrue(stop_events[0].is_set())
        w.transcribe_voice_file(path)
        self.wait(lambda:w.prompt.toPlainText()=='New transcript')
        release.set()
        QTest.qWait(40)
        self.assertEqual(w.prompt.toPlainText(), 'New transcript')
        self.assertEqual(path.read_bytes(), b'keep')

    def test_recording_cancel_and_duration_cap(self):
        w = self.w
        self.microphone(array.array('f', [.2, -.2] * 48001).tobytes())
        self.click(w.voice_record_button)
        self.click(w.voice_cancel_button)
        self.recognize.assert_not_called()
        self.assertEqual(w.voice.phase, 'idle')
        def recognize(path, *args):
            with wave.open(str(path), 'rb') as audio:
                self.assertEqual(audio.getnframes(),48000)
            return 'Capped'
        self.recognize.side_effect = recognize
        with patch.object(voice,'MAX_RECORDING_SECONDS',1):
            self.click(w.voice_record_button)
            self.wait(lambda:w.prompt.toPlainText()=='Capped')

    def test_switching_chats_and_deleting_window_cancel_active_transcription(self):
        w = self.w
        stops = []
        returned = threading.Event()
        def recognize(path, state, stop, status):
            stops.append(stop)
            stop.wait(4)
            if len(stops)==2:
                returned.set()
            return 'Wrong chat'
        self.recognize.side_effect = recognize
        w.transcribe_voice_file(self.root/'one.wav')
        self.wait(lambda:len(stops)==1)
        w.new_task()
        self.assertTrue(stops[0].is_set())
        self.assertEqual(w.prompt.toPlainText(), '')
        w.switch_workspace('code')
        self.assertTrue(w.voice_record_button.isVisible())
        self.assertTrue(w.voice_read_button.isVisible())
        self.assertTrue(w.voice_file_action.isVisible())
        w.switch_workspace('chat')
        w.transcribe_voice_file(self.root/'two.wav')
        self.wait(lambda:len(stops)==2)
        delete(w)
        self.wait(returned.is_set)

    def test_read_aloud_uses_visible_latest_assistant_text_and_can_stop(self):
        w = self.w
        class Speaker(QObject):
            stateChanged = Signal(object)
            spoken = []
            def say(self,text):self.spoken.append(text)
            def stop(self):pass
        w.task['messages'] = [
            {'role':'assistant','content':'An earlier reply.'},
            {'role':'assistant','content':'The **latest** reply.'},
            {'role':'assistant','source':'app','content':'An app status.'},
            {'role':'assistant','source':'chat_partial','content':'Incomplete'},
            {'role':'assistant','source':'chat_error','content':'Interrupted'},
            {'role':'user','content':'Private user message'},
        ]
        w.render()
        self.assertTrue(w.voice_read_button.isEnabled())
        with patch.object(voice,'_create_speaker',side_effect=Speaker):
            self.click(w.voice_read_button)
            self.assertEqual(w.voice_read_button.text(), 'Stop reading')
            self.assertEqual(Speaker.spoken, ['The latest reply.'])
            self.click(w.voice_read_button)
            self.assertEqual(w.voice.phase,'idle')
            self.click(w.voice_read_button)
            w.voice.speaker.stateChanged.emit(SimpleNamespace(name='Ready'))
            self.assertEqual(w.voice_status.text(),'Finished reading.')
        w.voice.stop('')
        with patch.object(voice, '_create_speaker', side_effect=RuntimeError('Install a system voice.')):
            self.click(w.voice_read_button)
            self.assertEqual(w.voice.phase,'idle')
            self.assertIn('Install a system voice',w.voice_status.text())
        self.permissions.assert_not_called()


class CheckTurn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch.dict(os.environ, {'TALKTOAI_CALL_RECHECK':'1'}):
            self.c = c = voice.VoiceController(Path('.'))
        self.addCleanup(c.stop)
        c.hands_free = c.refine_calls = True
        c.sequence = 70
        c.phase = 'transcribing'
        c.stream = Mock(cue_enabled=False)
        c.pending_stream = (b'x'*64,16000,1,'Int16')
        self.words = []
        c.dictated.connect(self.words.append)
        self.locate = self.enterContext(patch('voice_transcription.find_whisper',return_value=('binary','model')))
        self.thread = self.enterContext(patch('voice_dialog.threading.Thread'))

    def send(self, text='turn one', score=1.0):
        self.c.stream_finished(70,text,score)

    def test_opt_in(self):
        self.send()
        self.assertEqual(self.words, [])
        self.thread.return_value.start.assert_called_once()
        self.c._transcribed(71,'refined','')
        self.assertEqual(self.words,['refined'])

    def test_default_fast(self):
        self.c.review_finals=False
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_plain_dictation(self):
        self.c.hands_free=False
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_missing_whisper(self):
        self.locate.return_value=None
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_broken_local_path(self):
        self.locate.side_effect=OSError('missing')
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_fallback_after_error(self):
        self.send()
        self.c._transcribed(71,'','failure')
        self.assertEqual(self.words,['turn one'])

    def test_only_one_turn_when_result_repeats(self):
        self.send()
        self.send()
        self.c._transcribed(71,'corrected','')
        self.c._transcribed(71,'duplicate','')
        self.assertEqual(self.words,['corrected'])

    def test_stop_cue(self):
        self.send('Please STOP ZERO.')
        self.assertEqual(self.words,['Please STOP ZERO.'])
        self.thread.assert_not_called()

    def test_overlapping_output(self):
        self.c.stream.cue_enabled=True
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_hangup_cancels_pending(self):
        self.send()
        flag=self.c.cancelled
        self.c.stop()
        self.c._transcribed(71,'delayed','')
        self.assertTrue(flag.is_set())
        self.assertEqual(self.words,[])

    def test_delayed_final_is_backup_only(self):
        self.send('',0.)
        self.c.stream_late(70,'first',.98)
        self.c.stream_late(70,'second',.97)
        self.assertEqual(self.words,[])
        self.c._transcribed(71,'','failure')
        self.assertEqual(self.words,['first'])

    def test_stale_delayed_final_ignored(self):
        self.send('',0.)
        self.c.stream_late(69,'old',1.0)
        self.assertEqual(self.c.stream_fallback,'')
        self.c._transcribed(71,'current','')
        self.assertEqual(self.words,['current'])

    def test_no_undelivered_audio_accepted(self):
        self.c.pending_stream=None
        self.send()
        self.assertEqual(self.words,[])
        self.thread.assert_not_called()

    def test_other_voice_controller(self):
        self.c.refine_calls=False
        self.send()
        self.assertEqual(self.words,['turn one'])
        self.thread.assert_not_called()

    def test_late_stop_is_immediate(self):
        self.send('',0.)
        self.c.stream_late(70,'stop zero',1.)
        self.assertEqual(self.words, ['stop zero'])
        self.c._transcribed(71,'old answer','')
        self.assertEqual(self.words, ['stop zero'])


class CallPreferences(unittest.TestCase):
    def test_menu_saves_and_restores_only_when_idle(self):
        from ai_person import PersonPage
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'TALKTOAI_CALL_RECHECK':'0'}):
            page = PersonPage(folder, motion=False)
            try:
                page._tools_menu()
                action, = [a for a in page.tools_menu.actions() if 'Recheck clear' in a.text()]
                self.assertFalse(action.isChecked())
                action.trigger()
                self.assertTrue(page.voice.capture.review_finals)
                page.voice.capture.review_finals = False
                page.load()
                self.assertTrue(page.voice.capture.review_finals)
                page.voice.capture.phase = 'transcribing'
                page._tools_menu()
                action, = [a for a in page.tools_menu.actions() if 'Recheck clear' in a.text()]
                self.assertFalse(action.isEnabled())
                page._review_speech_changed(False)
                self.assertTrue(page.voice.capture.review_finals)
            finally:
                page.voice.capture.phase = 'idle'
                page.close()
                app.processEvents()
