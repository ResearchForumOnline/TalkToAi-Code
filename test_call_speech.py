"""Exercise the embedded ZMath speech policy and real microphone-free call dispatch."""
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import ai_person
from call_speech import zmath_call
from hand_actions import Hands
from zero_character import ORIGINAL, ZERO


class VoiceTiming(unittest.TestCase):
    def test_verified_replay_suffix_must_be_terminal_and_bounded(self):
        for labels, keep in (([0,2],1), ([0,0,2,1],2), ([0,2,1,1,1,3],1),
                             ([2,1],0), ([0]*15+[2],15)):
            self.assertEqual(zmath_call('replay_prefix',labels),keep)
        for labels in ([], [2], [0,1,1], [0,2,0], [1,2,0,1], [0,2,3], [0,3,2],
                       [0,2,1,3,1], [0,-1,2], [0,2,4], [0]*16+[2]):
            self.assertEqual(zmath_call('replay_prefix',labels),-1)

    def test_stalled_hand_clock_and_presentation_window(self):
        beat, lift, hold = 2_050_000_000, 680_000_000, 4_150_000_000
        first_seen = beat + lift
        before = first_seen + 249_999_999
        self.assertEqual(zmath_call('hand_clock', before, beat, lift, 3, 1, 0), before)
        self.assertEqual(zmath_call('hand_clock', before+1, beat, lift, 3, 1, 0), first_seen + 40_000_000)
        self.assertEqual(zmath_call('hand_clock', 90*10**9, beat, lift, 3, 3, 0), 90*10**9)
        self.assertEqual(zmath_call('hand_clock', 90*10**9, hold, lift, 1, 1, 1), 3_600_000_000)
        self.assertEqual(zmath_call('hand_clock', 0, beat, lift, 3, 1, 1), -1)
        self.assertEqual(zmath_call('hand_clock', 0, beat, lift, 3, 4, 0), -1)
        for when, index in ((first_seen-1, -1), (first_seen, 1), (2*beat-360_000_001, 1),
                            (2*beat-360_000_000, -1), (3*beat, -1)):
            self.assertEqual(zmath_call('hand_presented', when, beat, lift, 3), index)
        self.assertEqual(zmath_call('hand_presented', 0, 0, 0, 0), -1)
        self.assertEqual(zmath_call('hand_presented', 0, 2**63-1, 0, 2**63-1), -1)

    def test_noise_floor_and_release_thresholds_use_strict_comparisons(self):
        self.assertEqual(zmath_call('noise_sample', 1_800_000_000, 0), 81_000_000)
        self.assertEqual(zmath_call('noise_sample', 1_800_000_001, 0), -1)
        self.assertEqual(zmath_call('noise_sample', 2_700_000_000, 10**9), 1_076_500_000)
        self.assertEqual(zmath_call('noise_sample', 2_700_000_001, 10**9), -1)
        self.assertEqual(zmath_call('noise_sample', 10**12+1, 0), -2)
        self.assertEqual(zmath_call('speech_peak', 0, 10**12), 993_000_000_000)
        self.assertEqual(zmath_call('speech_peak', 10**12, -1), -1)
        for noise, peak, threshold in ((0, 0, 1_100_000_000), (10**9, 0, 1_800_000_000),
                                       (0, 10**11, 9_000_000_000), (0, 10**12, 18_000_000_000)):
            self.assertEqual(zmath_call('quiet_frames', threshold, noise, peak, 3), 0)
            self.assertEqual(zmath_call('quiet_frames', threshold-1, noise, peak, 3), 4)

    def test_playback_clock_steers_late_and_early_events_without_jumping(self):
        from person_audio import WordClock
        for goal, expected in ((0, 1.04), (2, 1.18)):
            clock = WordClock([('mouth', goal)])
            clock.hear('mouth', 1.)
            self.assertEqual(clock.at(1.), 1.)
            self.assertEqual(clock.at(1.1), expected)
            ticks = [clock.at(i/60) for i in range(60, 250)]
            self.assertEqual(ticks, sorted(ticks))
            self.assertEqual(clock.at(1.1), expected)
        self.assertEqual(zmath_call('word_time', -1, 0, 0, 0), -1)

    def test_echo_never_becomes_a_prompt_and_only_headphones_may_interrupt(self):
        for flags in product((0, 1), repeat=6):
            persona, speaking, headphones, overlap, filler, stop = flags
            result = zmath_call('voice_turn', list(flags))
            if speaking and persona and filler:
                self.assertEqual(result, 0)
            elif overlap:
                self.assertEqual(result, 1 if stop and speaking and headphones else 0)
            elif speaking and headphones:
                self.assertEqual(result, 4 if persona else 3)
            else:
                self.assertEqual(result, 2)
        for malformed in ([], [0]*5, [0, 1, 1, 0, 0, 2], [-1, 0, 0, 0, 0, 0]):
            self.assertEqual(zmath_call('voice_turn', malformed), 0)


class SentencePolicy(unittest.TestCase):
    def test_voice_decisions_preserve_lead_in_and_quiet_tail(self):
        for score in range(5):
            self.assertEqual(zmath_call('speech_onset', score, 1), score+1)
            self.assertEqual(zmath_call('speech_onset', score, 0), max(0, score-2))
        for score, active in ((5,1), (-1,1), (1,3)):
            self.assertEqual(zmath_call('speech_onset', score, active), -1)
        for recorded in (5, 34, 35, 36, 37, 4499, 4500, 4501):
            for quiet in range(min(recorded, 45)+1):
                expected = max(0, quiet-9) if recorded >= 4500 or quiet >= 36 else -1
                self.assertEqual(zmath_call('finish_turn', [recorded, quiet, 36, 4500]), expected)
        for counts in ([], [10, 2, 6], [0, 0, 1, 1], [4, 5, 6, 7], [4, -1, 2, 3],
                       [4, 2, 0, 8], [4, 2, 7, 0], [4, 2, 7, 8, 9]):
            self.assertEqual(zmath_call('finish_turn', counts), -2)

    def test_zmath_boundaries_and_fail_open(self):
        keep = lambda *args: zmath_call('keep_sentence', *args)
        self.assertEqual(keep(3, 1, 0, 0, 1, 0, 0, 0), 1)
        self.assertEqual(keep(4, 1, 0, 0, 1, 0, 0, 0), 0)
        self.assertEqual(keep(6, 0, 1, 1, 0, 1, 0, 0), 0)
        self.assertEqual(keep(6, 0, 0, 1, 0, 1, 0, 0), 1)
        self.assertEqual(keep(7, 1, 0, 3, 0, 0, 0, 1), 0)
        self.assertEqual(keep(7, 1, 0, 3, 0, 0, 1, 1), 1)
        self.assertEqual(keep(5, 1, 0, 4, 0, 1, 0, 0), 0)
        for index, maximum in enumerate((1600, 1600, 1600, 4, 1, 1, 1, 1)):
            for invalid in (-1, maximum + 1):
                args = [0] * 8
                args[index] = invalid
                self.assertEqual(keep(*args), -1)
        with self.assertRaises(ValueError):
            keep(True, 0, 0, 0, 0, 0, 0, 0)
        with patch('ai_person.speech_decision', return_value=-1):
            self.assertEqual(ai_person._clean_call_answer('Keep this sentence intact.', []),
                             'Keep this sentence intact.')

    def test_stale_identity_and_signoff_never_swallow_fresh_facts(self):
        previous = 'I’m Agent Zero in TalkToAi Code. The ball is blue. Learn, Create, Build with Zero.'
        fact = 'The ball is red.'
        text = 'I am Agent Zero in TalkToAi Code. ' + fact + ' Learn, Create, Build with Zero.'
        for step in (1, 5, len(text)):
            events = []
            guard = ai_person._EchoGuard('What colour now?', lambda *event: events.append(event),
                                         [previous], short_call=True)
            for offset in range(0, len(text), step):
                guard('delta', text[offset:offset + step])
            guard('message', dict(role='assistant', content=text))
            self.assertFalse(guard.echo)
            self.assertEqual(''.join(x for k, x in events if k == 'delta'), fact)
            self.assertEqual([x['content'] for k, x in events if k == 'message'], [fact])
        fragments = ai_person._fragments(previous)
        for original in ('I am not Agent Zero in TalkToAi Code. The ball is red.',
                         'I am Agent Zero in a different program. The ball is red.',
                         'This is a quote. “I am Agent Zero in TalkToAi Code.”',
                         'I am Agent Zero in TalkToAi Code.\nThe ball is red.',
                         'Please do not use the motto Learn, Create, Build with Zero.'):
            self.assertEqual(ai_person._clean_call_answer(original, fragments), original)

    def test_complete_intro_before_fresh_answer_keeps_stream_and_caption_together(self):
        for intro in (ai_person.INTRO, ai_person._PERSON_INTRO):
            fact = 'The ferry leaves at 7, not 6. Use the left exit.'
            for short in (False, True):
                for step in (1, 7, len(intro), len(intro)+1, len(intro)+2, 500):
                    events = []
                    guard = ai_person._EchoGuard('When is the ferry?', lambda *e: events.append(e),
                                                 [intro], short_call=short, compact=short)
                    answer = intro + ' ' + fact
                    for offset in range(0, len(answer), step):
                        guard('delta', answer[offset:offset+step])
                        if not short and offset+step > len(intro)+1:
                            self.assertTrue(events, 'Do not wait for the end of a new sentence')
                        self.assertNotIn(intro, ''.join(v for k, v in events if k == 'delta'))
                    message = {'content':answer, 'role':'assistant', 'model':'selected'}
                    guard('message', message)
                    self.assertFalse(guard.echo)
                    self.assertEqual(''.join(v for k, v in events if k == 'delta'), fact)
                    self.assertEqual([v for k, v in events if k == 'message'], [dict(message, content=fact)])
                    self.assertEqual(message['content'], answer)

    def test_intro_requires_a_verbatim_previous_block_and_plain_continuation(self):
        for intro in (ai_person.INTRO, ai_person._PERSON_INTRO):
            fact = 'The ferry leaves at 7.'
            full = intro + ' ' + fact
            for short in (False, True):
                def check(prompt, previous, answer, expected):
                    events = []
                    guard = ai_person._EchoGuard(prompt, lambda *e: events.append(e), previous,
                                                 short_call=short, compact=short)
                    for letter in answer:
                        guard('delta', letter)
                    guard('message', {'content':answer})
                    self.assertEqual(''.join(v for k, v in events if k == 'delta'), expected)
                    self.assertEqual([v['content'] for k, v in events if k == 'message'], [expected])

                for question in ('Please repeat that.', 'Quote your last answer.', 'Say that again.',
                                 'Could you recite the introduction verbatim?', 'Write a script.',
                                 'Who are you, and what time is it?'):
                    check(question, [intro], full, full)
                check('What time?', [], full, full)
                check('What time?', ['Earlier. ' + intro], full, full.split('. ', 1)[1] if short else full)
                changed = 'I’m a different speaker. ' + intro.split('. ', 1)[1] + ' ' + fact
                check('What time?', [intro], changed, changed)
                for answer in ('“' + full + '”', chr(96) + full + chr(96), 'He said “' + full + '”',
                               intro + '\n' + fact, intro + ' “Here is a quote.”', intro + ' ' + chr(96) + 'x=3' + chr(96)):
                    check('What time?', [intro], answer, answer)
                check('What time?', [intro], intro + ' 7, not 6.', '7, not 6.')
                with patch('ai_person.speech_decision', return_value=-1):
                    check('What time?', [intro], full, full)

    def test_intro_on_message_only_and_large_stream(self):
        intro = ai_person.INTRO
        fact = 'The first bus runs at 6. ' + ' '.join(map(str, range(550)))
        text = intro + ' ' + fact
        for short in (True, False):
            for chunks in ([], [text[:1600], text[1600:1601], text[1601:]]):
                events = []
                guard = ai_person._EchoGuard('When is the first bus?', lambda *e: events.append(e),
                                             [intro], short_call=short, compact=short)
                for chunk in chunks:
                    guard('delta', chunk)
                guard('message', {'content':text})
                self.assertEqual([v['content'] for k, v in events if k == 'message'], [fact])
                if chunks:
                    self.assertEqual(''.join(v for k, v in events if k == 'delta'), fact)

    def test_live_call_unasked_pitches_and_permissions(self):
        def heard(answer, prompt='Suggest one robot name in one short sentence.'):
            events = []
            guard = ai_person._EchoGuard(prompt, lambda *e: events.append(e), short_call=True, compact=True)
            for part in answer:
                guard('delta', part)
            guard('message', {'content': answer})
            spoken = ''.join(v for k, v in events if k == 'delta')
            self.assertEqual([v['content'] for k, v in events if k == 'message'], [spoken])
            return spoken
        text = 'Wobble sounds friendly.'
        pitch = 'Shall I write the name into your script?'
        self.assertEqual(heard(text+' '+pitch), text)
        self.assertEqual(heard(text+' Want me to build the introduction line next?', 'Explain briefly.'), text)
        self.assertEqual(heard(text+' Want me to pick one?'), text)
        self.assertEqual(heard(pitch), pitch)
        for question in ('What should I name it?', 'Ask a question in one short sentence.'):
            self.assertEqual(heard(text+' '+pitch, question), text+' '+pitch)
        for end in ('Shall I write to your file?', 'Shall I write A or B?', 'Shall I suggest 3 names?',
                    'Do you want me to save it?', 'Which is your favourite?', 'Shall I call them?'):
            self.assertEqual(heard(text+' '+end), text+' '+end)

    def test_answer_requests_and_normal_question_survive(self):
        old = 'Would you like me to explain more?'
        text = 'The water is cold. ' + old
        self.assertEqual(ai_person._clean_call_answer(text, ai_person._fragments(old)), 'The water is cold.')
        self.assertEqual(ai_person._clean_call_answer(text, ai_person._fragments(old),
                                                       requested_question=True, trim_offer=True), text)
        fresh = 'The water is cold. Is the lake frozen?'
        self.assertEqual(ai_person._clean_call_answer(fresh, [], trim_offer=True), fresh)


class CallSpeechFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_typed_and_recognized_turns_then_local_speech_replay(self):
        for character in (ZERO, ORIGINAL):
            for typed in (True, False):
                with self.subTest(character=character, typed=typed), ExitStack() as stack:
                    state = Path(stack.enter_context(TemporaryDirectory()))
                    for target in ('conversation.conversational_reply', 'ai_person.lookup_chat_web',
                                   'ai_person.workflow_report', 'run_control.pc_report', 'routing.ensure_local_model'):
                        stack.enter_context(patch(target, side_effect=AssertionError(target)))
                    page = ai_person.PersonPage(state, motion=True)
                    stack.callback(page.close)
                    page.set_character(character)
                    page.choice.setCurrentIndex(page.choice.findData('spectramind-q'))
                    stack.enter_context(patch.object(page, '_native_available', return_value=True))
                    stack.enter_context(patch.object(page, 'warm_model'))
                    stack.enter_context(patch.object(page.voice.output, 'warm'))
                    record = stack.enter_context(patch.object(page.voice.capture, 'record'))
                    phrases = []
                    stack.enter_context(patch.object(page.voice.output, 'add', side_effect=phrases.append))
                    stack.enter_context(patch.object(page.voice.output, 'finish', side_effect=page.voice._drained))
                    page.type_listen.click()
                    self.assertTrue(page.voice.active and page.voice.muted)

                    def turn(text):
                        phrases.clear()
                        if typed:
                            page.input.setText(text)
                            page.send_button.click()
                        else:
                            page.voice.utterance.emit(text)
                        deadline = time.monotonic() + 5
                        while page.stop_event and time.monotonic() < deadline:
                            self.app.processEvents()
                            time.sleep(.005)
                        self.assertIsNone(page.stop_event)
                        self.assertEqual(page.history[-1]['role'], 'assistant', page.notice.text())
                        return ' '.join(phrases)

                    intro = turn('Hello, who are you?')
                    self.assertIn('Agent Zero' if character == ZERO else 'original AI person', intro)
                    model = turn('what llm are you?')
                    abilities = turn('oh i see so tell me about yourself and what you can do?')
                    product = turn('what is zchip?')
                    caption = page.history[-1]['content']
                    self.assertEqual(len({intro, model, abilities, product}), 4)
                    self.assertNotIn('finger', intro)
                    self.assertIn('spectramind-q', model)
                    self.assertIn('three fingers', abilities)
                    self.assertIn('simulated', product)
                    self.assertIn('/v14', caption)
                    self.assertNotIn('/v14', product)
                    self.assertFalse(page.stage.hand_steps)
                    self.assertEqual(turn('Show three fingers.'), '')
                    self.assertEqual(page.stage.hand_steps, (Hands(None, 3),))
                    for request in ('Could you repeat that?', 'Say that again'):
                        self.assertEqual(turn(request), product)
                        self.assertEqual(page.history[-1]['content'], caption)
                    self.assertNotEqual(turn('Can you search the web?'), intro)
                    self.assertNotEqual(turn('Tell me who you are and what you can do.'), intro)
                    record.assert_not_called()
