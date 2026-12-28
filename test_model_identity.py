"""Regression examples from a local chat and calls about the selected model."""
import unittest

from model_identity import about_answer, about_question, call_about_question, route_identity


class IdentityTests(unittest.TestCase):
    def test_fit3_details_require_the_native_catalog_route(self):
        for route in ('provider', 'server', 'local', 'inkling', 'auto', 'local_large'):
            with self.subTest(route=route):
                reply = route_identity('Agent Zero', 'spectramind-q', route)
                self.assertEqual('Fit 3' in reply, route == 'local_large')
        last = route_identity('Agent Zero', 'spectramind-q', 'local_large', previous=True)
        self.assertIn('last model', last)
        self.assertNotIn('Fit 3', route_identity('Agent Zero', '', 'auto'))

    def test_training_answer_distinguishes_simulation_and_other_models(self):
        for question in ('so you was trained using quantum research did you know that?',
                         'were you trained with quantum hardware?',
                         'Did you know you were trained using my quantum research?',
                         'How was SpectraMind Q ZChip Fit 3 trained?'):
            self.assertEqual(about_question(question), 'training', question)
            self.assertEqual(call_about_question(question, typed=False), ('training', ''))
        for fit3 in (False, True):
            reply = about_answer('training', '', fit3=fit3)
            self.assertEqual(reply.startswith('Your selected model'), fit3)
            self.assertIn('simulated quantum circuit', reply)
            self.assertNotIn('I was trained', reply)

    def test_controlled_names_and_spoken_without_rewriting_text(self):
        for text in ('what is v14 bit binary?', 'explain V-14-bit binary', 'What is V 14, sir?'):
            self.assertEqual(about_question(text), 'v14')
        speech = 'Explain vee fourteen bit binary'
        self.assertEqual(call_about_question(speech, typed=False), ('v14', ''))
        self.assertEqual(call_about_question(speech, typed=True), (None, ''))
        self.assertEqual(about_question('what is Zero Boundary Algebra?'), 'zba')
        self.assertIn('32 pairs', about_answer('zba', ''))
        self.assertIn('New ZMath Code task', about_answer('zmath', ''))

    def test_unrelated_or_combined_requests_are_left_to_the_model(self):
        for text in ('Explain ZBA and write a program', 'what is V14 in my SQL query?',
                     'What is training?', 'Who trained you?', 'Were you trained on my files?',
                     'What is a 14-bit binary number?', 'Did quantum training improve the score?',
                     'How was Fit 3?', 'Explain the drawbacks of Zero Boundary Algebra',
                     'Were you trained on quantum research? Cite three papers.'):
            self.assertIsNone(about_question(text), text)
            self.assertEqual(call_about_question(text, typed=False), (None, ''), text)

    def test_ambiguous_speech_requires_complete_questions_and_audible_uncertainty(self):
        for text, topic in [('what is siro boundary algebra', 'zba'),
                            ('will you trained using quantum research', 'training'),
                            ('Where you trained using quantum research.', 'training'),
                            ('What is there a boundary algebra?', 'zba'),
                            ('What is Z-Chep?', 'zchip')]:
            self.assertEqual(call_about_question(text, typed=True), (None, ''))
            result, prefix = call_about_question(text, typed=False)
            self.assertEqual(result, topic)
            self.assertTrue(prefix.startswith('Did you mean'))
        for text in ('what is the chap', 'what is that chipper', 'what is siro?',
                     'what is siro boundary algebra and write a program', 'what is Z-Chep doing?',
                     'where you trained using quantum research last year',
                     'is there a boundary algebra?', 'what is there a boundary algebra for this graph?',
                     'will you train using quantum research', 'will you trained using quantum research next year'):
            self.assertEqual(call_about_question(text, typed=False), (None, ''), text)

    def test_intro_never_claims_a_model_and_capabilities_skip_the_biography(self):
        for assistant in ('Agent Zero', 'Quantum Zero'):
            intro = about_answer('intro', assistant)
            self.assertIn(assistant, intro)
            self.assertNotIn('Fit 3', intro)
            capabilities = about_answer('abilities', assistant)
            self.assertNotIn('I’m ' + assistant, capabilities)
            for route, model in [('auto', ''), ('local_large', 'spectramind-q'), ('provider', 'demo')]:
                identity = route_identity(assistant, model, route)
                self.assertIn(assistant, identity)
                self.assertEqual(len({intro, identity, capabilities}), 3)
                self.assertNotIn(identity, capabilities)

    def test_abilities_follow_pc_pilot_setting(self):
        for enabled in (False, True):
            text = about_answer('abilities', 'Agent Zero.', pc_pilot=enabled)
            self.assertEqual('PC Pilot' in text, enabled)
            self.assertIn('local Agent Zero portrait', text)


if __name__ == '__main__':
    unittest.main()
