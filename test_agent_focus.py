import unittest

from agent_focus import (
    FOCUS_CHOICES, focus_guidance, needs_project_kind, normalize_focus, resolve_focus,
    shopping_lookup_request,
)


class AgentFocusTests(unittest.TestCase):
    def test_visible_choices_are_stable_and_old_settings_fall_back_to_auto(self):
        self.assertEqual(FOCUS_CHOICES, (
            ('auto', 'Auto'), ('game', 'Games'), ('coding', 'Coding'),
            ('research', 'Research'), ('quantum', 'Quantum Math'), ('writing', 'Writing'), ('shopping', 'Shopping'),
            ('everyday', 'Everyday'),
        ))
        self.assertEqual(normalize_focus('  CODING '), 'coding')
        for value in (None, '', 1, {}, [], 'legacy', 'game development'):
            with self.subTest(value=value):
                self.assertEqual(normalize_focus(value), 'auto')

    def test_explicit_choice_always_overrides_intent_and_project(self):
        for choice, _ in FOCUS_CHOICES[1:]:
            with self.subTest(choice=choice):
                self.assertEqual(resolve_focus(choice, 'Find primary sources on Godot.', project_kind='Godot'), choice)
        self.assertEqual(resolve_focus('legacy', 'Fix the bug in `start.py`.'), 'coding')

    def test_clear_current_tasks_resolve_to_a_specialist(self):
        cases = {
            'Build a 2D game.': 'game',
            'Repair app/scenes/player.native.tscn.': 'game',
            'Fix Unity C# compilation in src/Input.cs.': 'game',
            'Why does project.godot fail to load?': 'game',
            'Write a Python script to replace stale email addresses.': 'coding',
            'Fix src/server.main.ts.': 'coding',
            'Write a function that sorts an array.': 'coding',
            'Fix the C++ runtime error.': 'coding',
            'Find primary sources on Godot collision behavior and write a report.': 'research',
            'Compare published studies about eye tracking.': 'research',
            'Why does the Bell state have two outcomes?': 'quantum',
            'Review sources, compare the evidence, and summarize your findings.': 'research',
            'Review source code for likely errors.': 'coding',
            'Write a short email about the Unity editor.': 'writing',
            'Update `README.md` for Godot.': 'writing',
            'Revise the project draft and flag factual gaps.': 'writing',
        }
        for prompt, expected in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(resolve_focus('auto', prompt), expected)

    def test_casual_mentions_and_extension_lookalikes_stay_everyday(self):
        for prompt in (
            '', 'Hi sir, how are you?', 'I played a game last night.',
            'My research is exciting.', 'Make a game plan for my weekend.',
            'What is your favourite game?', 'What is a writing group?',
            'Check the unity of our story.', 'Could you fix `foo.py.backup`?',
            'What happened to the codex?', 'My friend mentioned Godot.',
            'Could you fix `project.godot.backup`?', 'Check `level.tscn2`.',
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(resolve_focus('auto', prompt), 'everyday')

    def test_engine_context_only_breaks_a_tie_for_a_project_task(self):
        for kind in ('godot', ' Unity '):
            with self.subTest(engine=kind):
                self.assertEqual(resolve_focus('auto', 'Improve this scene.', project_kind=kind), 'game')
                self.assertEqual(resolve_focus('auto', 'Test the project.', project_kind=kind), 'game')
                self.assertEqual(resolve_focus('auto', 'Hi there!', project_kind=kind), 'everyday')
                self.assertEqual(resolve_focus('auto', 'Write my résumé.', project_kind=kind), 'writing')
                self.assertEqual(resolve_focus('auto', 'Fix the API endpoint.', project_kind=kind), 'coding')
        self.assertEqual(resolve_focus('auto', 'Improve this scene.', project_kind='project mentions Godot'), 'everyday')
        self.assertEqual(resolve_focus('auto', 'Improve this scene.'), 'everyday')

    def test_only_unresolved_project_actions_need_an_engine_probe(self):
        for prompt in ('Improve this scene.', 'Test the project.'):
            with self.subTest(prompt=prompt):
                self.assertTrue(needs_project_kind(prompt))
        for prompt in ('Hi there!', 'Write an email about the project.', 'Fix the code in this project.'):
            with self.subTest(prompt=prompt):
                self.assertFalse(needs_project_kind(prompt))

    def test_shopping_recognizes_bounded_public_lookup_tasks(self):
        for prompt in (
            'Find a 2 TB SSD under £100.', 'Compare prices and delivery for this monitor.',
            'Show me good deals on headphones.', 'Which laptop should I buy under $1,000?',
            'Where can I buy this model in blue?', 'What’s the cheapest refurbished tablet?',
            'Can you look up prices for this USB cable?',
        ):
            with self.subTest(prompt=prompt):
                self.assertTrue(shopping_lookup_request(prompt))
                self.assertEqual(resolve_focus('auto', prompt), 'shopping')
                self.assertEqual(resolve_focus('research', prompt), 'research')

    def test_shopping_lookup_excludes_transactions_and_unrelated_tasks(self):
        for prompt in (
            'Please buy this monitor under £100.', 'Compare prices and purchase it.',
            'Find the best deal and add it to my cart.', 'Find prices, then checkout.',
            'Compare headphones deals and add the cheapest to cart.',
            'Find the cheapest SSD and complete the purchase.',
            'Check my delivery address and prices.', 'Show me the price and payment details.',
            'Check the delivery status of my monitor.', 'Compare prices in my spreadsheet.',
            'Look up the current share price.', 'What is a price floor?',
            'Fix prices in the pricing function.', 'Compare the themes of these two novels.',
            'A new laptop arrived.',
        ):
            with self.subTest(prompt=prompt):
                self.assertFalse(shopping_lookup_request(prompt))

    def test_specialists_have_distinct_guidance_and_baseline_adds_nothing(self):
        guidance = {key: focus_guidance(key) for key, _ in FOCUS_CHOICES}
        for key, check in (
            ('game', 'playtest'), ('coding', 'normal entry point'),
            ('research', 'primary sources'), ('writing', 'intended audience'),
            ('quantum', 'normalization'),
            ('shopping', 'current total price'),
        ):
            with self.subTest(focus=key):
                self.assertIn(check, guidance[key])
        self.assertEqual(len(set(guidance.values())), 7)
        self.assertEqual(guidance['auto'], '')
        self.assertEqual(guidance['everyday'], '')
        self.assertEqual(focus_guidance('unknown'), '')

    def test_evidence_solver_respects_dependencies_conflicts_and_exact_ties(self):
        from evidence_graph import EXAMPLE, evidence_reply
        self.assertIsNone(evidence_reply('Explain how I can compare evidence.'))
        result = evidence_reply(EXAMPLE)
        self.assertIn('Best selection: `A`, `C`', result)
        self.assertIn('Score 7.6', result)
        self.assertIn('4 feasible selections out of 8', result)
        self.assertIn('Direct observation', result)
        self.assertIn('share the top score', evidence_reply(
            '/evidence {"budget":1,"claims":[{"id":"A","utility":2,"cost":1,"risk":0},'
            '{"id":"B","utility":2,"cost":1,"risk":0}]}'))
        self.assertIn('two different claims', evidence_reply(EXAMPLE.replace('["C", "A"]', '["C", "Z"]')))

    def test_custom_agent_memory_is_scoped_to_the_selected_agent(self):
        from agent_focus import CustomSpecialist, focus_guidance, saved_specialists
        agent = CustomSpecialist.create('Architect', 'Design exhibit layouts.', 'everyday', 'Use millimeters.')
        self.assertEqual(saved_specialists([vars(agent)])[agent.key], agent)
        self.assertIn('Use millimeters.', focus_guidance(agent))
        self.assertNotIn('Use millimeters.', focus_guidance('quantum'))
        self.assertEqual(next(iter(saved_specialists([{'name':'Old','instructions':'Help plan.'}]).values())).notes, '')

    def test_quantum_verifier_keeps_phase_and_rejects_invalid_gates(self):
        from quantum_math import quantum_reply, simulate
        amplitudes = simulate(1, [('x', (0,)), ('t', (0,)), ('t', (0,))])
        self.assertAlmostEqual(amplitudes[1].imag, 1.)
        self.assertAlmostEqual(amplitudes[1].real, 0.)
        self.assertIn('distinct qubit indices', quantum_reply('/quantum 2 | cx 0 0'))
        self.assertIn('at most 64 gates', quantum_reply('/quantum 1' + ' | h 0' * 65))
        self.assertIsNone(quantum_reply('/quantum-not-a-command'))

    def test_quantum_verifier_checks_rotation_phase_and_entanglement(self):
        from quantum_math import quantum_reply

        bell = quantum_reply('/quantum bell | expect 00=1/2 11=0.5')
        self.assertIn('q0 · P(1) 50.0000% · ⟨Z⟩ 0.000000 · purity 0.500000', bell)
        self.assertIn('Expected probabilities match', bell)
        ghz = quantum_reply('Zero, simulate a 3-qubit GHZ circuit.')
        self.assertIn('|000⟩: 50.00000%', ghz)
        self.assertIn('|111⟩: 50.00000%', ghz)

        for gates, outcome in (
            ('h 0 | rz 0 pi | h 0', '1'),
            ('rx 0 π | ry 0 pi', '0'),
            ('h 0 | x 1 | cp 1 0 pi | h 0 | swap 0 1', '11'),
            ('x 0 | x 1 | ccx 0 1 2 | swap 0 2', '111'),
            ('x 0 | swap 0 2', '100'),
        ):
            with self.subTest(gates=gates):
                reply = quantum_reply(f'/quantum {len(outcome)} | {gates}')
                self.assertIn(f'|{outcome}⟩: 100.00000%', reply)
                self.assertIn('purity 1.000000', reply)

    def test_quantum_verifier_reports_unexpected_outcomes_and_invalid_claims(self):
        from quantum_math import quantum_reply

        self.assertIn('Expected probabilities differ', quantum_reply('/quantum bell | expect 00=1'))
        for circuit, error in (
            ('2 | rz 1 pi/0', 'finite angle'),
            ('1 | ry 0 nan', 'finite angle'),
            ('2 | ccx 0 0 1', 'distinct qubit indices'),
            ('2 | expect 0=1', '2-bit label'),
            ('1 | expect 0=1/2', 'must add up to 1'),
            ('1 | expect 0=1/2 0=1/2', 'appears more than once'),
            ('1 | expect 0=1e99999999', 'decimals or fractions'),
        ):
            with self.subTest(circuit=circuit):
                self.assertIn(error, quantum_reply('/quantum ' + circuit))


if __name__ == '__main__':
    unittest.main()
