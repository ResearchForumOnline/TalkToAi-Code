"""Final microphone transcripts during an AI Person reply, without any audio devices."""
import unittest
from unittest.mock import Mock, patch

from hand_actions import Hands, hand_sequence
from live_voice import LiveVoice, Phrases


class CallPhrasingTests(unittest.TestCase):
    def test_pause_at_the_comma_instead_of_breaking_short_phrases(self):
        first = 'Keep the soil consistently moist but not waterlogged,'
        rest = "as basil really doesn't like having its roots sit in standing water."
        text = first + ' ' + rest
        for size in (1, 2, 7, len(text)):
            with self.subTest(chunk_size=size):
                voice = Mock(active=True, responding=True, phrases=Phrases(quick_start=True))
                for start in range(0, len(text), size):
                    LiveVoice.feed(voice, text[start:start + size])
                voice.output.add.assert_called_once_with(first)
                LiveVoice.finish(voice)
                self.assertEqual([c.args[0] for c in voice.output.add.call_args_list], [first, rest])

    def test_keep_adjectives_and_short_conjunctions_together(self):
        phrases = Phrases(quick_start=True)
        first = 'Ripe strawberries are typically a bright, deep red color.'
        second = 'Try them with cream and a few mint leaves for dessert.'
        spoken = [p for char in first + ' ' + second for p in phrases.feed(char)]
        self.assertEqual(spoken + phrases.feed('', final=True), [first, second])

    def test_long_unpunctuated_stream_starts_at_clause_before_finish(self):
        phrases = Phrases(quick_start=True)
        first = 'Cats often purr to communicate contentment and comfort'
        rest = 'when they feel safe with you'
        self.assertEqual(phrases.feed(first + ' ' + rest), [first])
        self.assertEqual(phrases.feed('.', final=True), [rest + '.'])


class Call:
    """Use the real echo, stop and interruption rules with silent I/O."""
    _heard = LiveVoice._heard
    _playback_nearby = LiveVoice._playback_nearby
    interrupt = LiveVoice.interrupt
    _stop_cue = LiveVoice._stop_cue
    set_phase = LiveVoice.set_phase
    listen = LiveVoice.listen

    def __init__(self):
        self.serial = 23
        self.active = self.headphones = self.responding = self.mic_available = True
        self.muted = self.overlap = self.speech_played = False
        self.quiet_at = 0.
        self.output = Mock(persona=True, current=None)
        self.capture = Mock(phase='transcribing', stream=None, sequence=3)
        self.phase = 'thinking'
        self.phrase_gap = Mock()
        self.utterance = Mock()
        self.interruptRequested = Mock()
        self.changed = Mock()
        self.poses = []
        self.hand_command = Mock(side_effect=self.direct)

    def direct(self, text):
        steps = hand_sequence(text)
        self.poses.extend(steps)
        return bool(steps)

    def hear(self, text):
        queued = []
        with (patch('live_voice.QTimer') as timer,
              patch('live_voice.time.monotonic', return_value=100.)):
            timer.singleShot.side_effect = lambda delay, callback: queued.append(callback)
            self._heard(text)
            # VoiceController reports idle after emitting its final transcript.
            self.capture.phase = 'idle'
            for callback in queued:
                callback()


class LiveHandVoiceTests(unittest.TestCase):
    def assert_continues(self, call):
        self.assertTrue(call.responding)
        self.assertEqual(call.serial, 23)
        call.output.stop.assert_not_called()
        call.interruptRequested.emit.assert_not_called()
        call.utterance.emit.assert_not_called()

    def test_clean_hand_request_does_not_cancel_pending_reply(self):
        call = Call()
        call.hear('  Show two fingers.  ')
        self.assertEqual(call.poses, [Hands(None, 2)])
        self.assert_continues(call)
        call.capture.record.assert_called_once_with(hands_free=True)

    def test_hand_request_in_clean_speech_gap_keeps_streaming(self):
        call = Call()
        call.phase = 'waiting_audio'
        call.speech_played = True
        call.quiet_at = 98.
        call.hear('Show three fingers on your left hand')
        self.assertEqual(call.poses, [Hands(3, None)])
        self.assert_continues(call)
        call.capture.record.assert_called_once_with(hands_free=True)

    def test_audio_overlap_echo_and_acoustic_tail_are_ignored(self):
        for overlap, current, quiet_at in ((True, None, 90.), (False, (8, 'A sentence'), 90.),
                                            (False, (8, 'Show two fingers'), 90.), (False, None, 99.8)):
            with self.subTest(overlap=overlap, current=current, quiet_at=quiet_at):
                call = Call()
                call.speech_played = True
                call.overlap, call.output.current, call.quiet_at = overlap, current, quiet_at
                call.hear('Show two fingers')
                call.hand_command.assert_not_called()
                self.assert_continues(call)

    def test_noise_and_backchannels_cannot_trigger_gestures(self):
        for text in ('Mm.', '[music]', '(breath)', '…', '  '):
            with self.subTest(text=text):
                call = Call()
                call.hear(text)
                call.hand_command.assert_not_called()
                self.assert_continues(call)

    def test_non_gestures_still_interrupt_and_start_a_new_turn(self):
        for text in ('Explain the solar system', 'Show two fingers and explain why the sky is blue'):
            with self.subTest(text=text):
                call = Call()
                call.hear(text)
                self.assertFalse(call.poses)
                call.interruptRequested.emit.assert_called_once_with()
                call.utterance.emit.assert_called_once_with(text)

    def test_stop_zero_takes_priority_even_with_a_gesture(self):
        call = Call()
        call.hear('Stop Zero, show two fingers')
        call.hand_command.assert_not_called()
        call.interruptRequested.emit.assert_called_once_with()
        call.utterance.emit.assert_called_once_with('show two fingers')

    def test_stop_zero_while_playing_and_during_its_own_echo(self):
        for phrase, stops in (('This is a reply.', True), ('Say Stop Zero', False)):
            with self.subTest(phrase=phrase):
                call = Call()
                call.speech_played = True
                call.output.current = (4, phrase)
                call.hear('Stop Zero')
                call.hand_command.assert_not_called()
                self.assertEqual(call.responding, not stops)
                self.assertEqual(call.interruptRequested.emit.call_count, int(stops))
                call.utterance.emit.assert_not_called()

    def test_negative_language_and_long_input_never_reach_the_hook(self):
        for text in ("Don't show any fingers", 'Don’t wave', 'Never show two fingers',
                     'No, keep talking', 'Do not show two fingers', 'Hold up ' + '1'*320):
            with self.subTest(text=text):
                call = Call()
                call.hear(text)
                call.hand_command.assert_not_called()
                call.utterance.emit.assert_called_once_with(text)

    def test_desktop_call_and_unregistered_persona_keep_original_routing(self):
        for desktop in (True, False):
            call = Call()
            if desktop:
                call.output.persona = False
            else:
                call.hand_command = None
            call.hear('Show two fingers')
            self.assertFalse(call.poses)
            call.interruptRequested.emit.assert_called_once_with()
            call.utterance.emit.assert_called_once_with('Show two fingers')

    def test_hook_requires_active_unmuted_reply_and_headphones(self):
        for name, value in (('headphones', False), ('active', False),
                            ('muted', True), ('responding', False)):
            with self.subTest(name=name):
                call = Call()
                setattr(call, name, value)
                call.hear('Show two fingers')
                call.hand_command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
