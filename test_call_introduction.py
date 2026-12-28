"""Call identity and capability follow-ups without a model, device or network."""
from threading import Event
import unittest
from unittest.mock import patch

from ai_person import reply
from zero_character import INTRO, ORIGINAL, PERSON_MODEL, ZERO, ZERO_MODEL


class CallIntroductionTests(unittest.TestCase):
    def setUp(self):
        for target in ('conversation.conversational_reply', 'routing.ensure_local_model',
                       'ai_person.lookup_chat_web', 'ai_person.workflow_report', 'run_control.pc_report'):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def ask(self, history, question, character, typed, model='spectramind-q', **options):
        history.append(dict(role='user', content=question))
        events = []
        reply('.', history, model, Event(), lambda *e: events.append(e),
              character=character, typed=typed, native_ready=True, **options)
        messages = [data for kind, data in events if kind == 'message']
        self.assertEqual(len(messages), 1, events)
        self.assertEqual(history[-1]['content'], question)
        history.append(messages[0])
        return messages[0]['content']

    def test_four_questions_have_distinct_local_answers_in_both_characters(self):
        for character in (ZERO, ORIGINAL):
            for typed in (True, False):
                with self.subTest(character=character, typed=typed):
                    history = []
                    intro, model, abilities, chip = [
                        self.ask(history, question, character, typed) for question in (
                            'who and what are you?', 'what llm are you?',
                            'oh i see so tell me about yourself and what you can do?', 'what is zchip?')]
                    self.assertEqual(len({intro, model, abilities, chip}), 4)
                    if character == ZERO:
                        self.assertEqual(intro, INTRO)
                    else:
                        self.assertIn('original AI person', intro)
                    self.assertIn('spectramind-q', model)
                    self.assertIn('Fit 3', model)
                    self.assertIn('three fingers', abilities)
                    self.assertNotIn('TalkToAi Code', abilities)
                    self.assertNotIn('spectramind-q', abilities)
                    self.assertIn('simulated', chip)

    def test_short_llm_followup_names_the_selected_model_without_reintroducing_the_character(self):
        for character in (ZERO, ORIGINAL):
            for typed in (True, False):
                for question in ('what LLM?', 'WHICH llm!'):
                    with self.subTest(character=character, typed=typed, question=question):
                        history = []
                        intro = self.ask(history, 'Who are you?', character, typed)
                        answer = self.ask(history, question, character, typed)
                        self.assertIn('spectramind-q', answer)
                        self.assertNotIn(intro, answer)
                        self.assertEqual(history[-2]['content'], question)

    def test_brief_v14_explanation_preserves_the_question_and_uses_the_codebook(self):
        for character in (ZERO, ORIGINAL):
            for typed, name in ((True, 'V14'), (False, 'vee fourteen')):
                history = []
                question = f'Explain {name} in one sentence.'
                answer = self.ask(history, question, character, typed)
                self.assertEqual(answer, 'V14 uses 14 bits to encode one of 32 possible values.')
                self.assertEqual(history[-1]['spoken'], answer)
                self.assertEqual(history[-2]['content'], question)

    def test_personality_and_other_followups_stay_distinct(self):
        with patch('ai_person.installed_choice') as lookup:
            for character, model in ((ZERO, ZERO_MODEL), (ORIGINAL, PERSON_MODEL)):
                history = []
                lookup.return_value = (model, True, {})
                answer = self.ask(history, 'Oh I see, so tell me about yourself and what you can do.',
                                  character, False, model, call_agent='friendly')
                self.assertIn('Friendly', answer)
                more = self.ask(history, 'What else can you do?', character, True, model)
                self.assertNotEqual(answer, more)
                lookup.assert_not_called()
                self.assertIn(model, self.ask(history, 'Which model are you using?', character, True, model))
                lookup.reset_mock()

    def test_a_question_about_a_specific_problem_is_not_an_introduction(self):
        with patch('ai_person.installed_choice', side_effect=RuntimeError('normal model route')):
            for question in ('What can you do about a slow Python loop?',
                             'Tell me about yourself and what you can do to fix my code.'):
                with self.assertRaisesRegex(RuntimeError, 'normal model route'):
                    self.ask([], question, ZERO, True)
