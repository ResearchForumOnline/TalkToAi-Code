"""Synthetic call transcripts, without a microphone, model or audio device."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ai_person
from ai_person import _EchoGuard, _call_context, _missed_question
from hand_actions import Hands, hand_sequence, mixed_gesture, hand_clarification
from zero_character import ZERO, ZERO_MODEL


ENDING = 'the bicycle by the station has a light and a bell on its handlebars.'


class RepetitionTests(unittest.TestCase):
    def test_portrait_limits_do_not_trigger_model_or_tools(self):
        with patch('ai_person.installed_choice') as model, patch('ai_person._call_tools') as tools:
            for typed in (False, True):
                for question in ('Zero, draw me.', 'Do not draw anything.', 'Draw a cat without ComfyUI.'):
                    events = []
                    ai_person.reply('.', [dict(role='user',content=question)], ZERO_MODEL, Event(),
                                    lambda *e:events.append(e), typed=typed, character=ZERO)
                    self.assertEqual(len(events),1,question)
                    self.assertEqual(events[0][0],'message')
                    self.assertEqual(events[0][1].get('source'),'local')
            model.assert_not_called()
            tools.assert_not_called()

    def test_type_and_listen_recognizes_literal_product_names_without_model_inference(self):
        from model_identity import call_about_question
        with patch('ai_person.installed_choice',return_value=(ZERO_MODEL,True,{})), \
             patch('agent_core.stream_chat',side_effect=AssertionError('No model lookup for product FAQs')):
            for question, topic in [('What is Z Chip?', 'zchip'), ('Can you explain Z-Chip?', 'zchip'),
                                    ('Explain V 14 binary', 'v14'), ("What's V-14?", 'v14'),
                                    ('Tell me about Z Math Code', 'zmath'), ('Explain Z-Math', 'zmath')]:
                self.assertEqual(call_about_question(question,typed=True),(topic,''),question)
                events=[]
                user=dict(role='user',content=question)
                ai_person.reply('.', [user], ZERO_MODEL, Event(), lambda *e:events.append(e),
                                typed=True,character=ZERO)
                answer=next(v['content'] for k,v in events if k=='message')
                self.assertIn(topic,answer.casefold())
                self.assertEqual(user['content'],question)
        for words in ('Explain Z Chip and run my script','Explain Z-Chip.py','What is a Z chip?',
                      'Tell me about your maths','What is Zee Chip?', 'Explain V fourteen', 'Explain Z-Moth'):
            self.assertEqual(call_about_question(words,typed=True),(None,''),words)

    def test_compact_turns_keep_selected_agent_guardrails_and_actual_follow_up(self):
        from zero_character import PERSON_MODEL, ORIGINAL
        history = [dict(role='user',content='My little blue boat is called Willow.'),
                   dict(role='assistant',content='Willow has a keel.'),
                   dict(role='user',content='What color did I say it was?')]
        def request(model, character, **options):
            with patch('ai_person.installed_choice',return_value=(model,True,{})), \
                 patch('agent_core.stream_chat',return_value=[dict(message={'content':'Blue.'},done=True)]) as send:
                ai_person.reply('.',history,model,Event(),lambda *_:None,character=character,**options)
            return send.call_args.args[1]
        for model, character in [(ZERO_MODEL,ZERO),(PERSON_MODEL,ORIGINAL)]:
            payload=request(model,character)
            prompt=payload['messages'][0]['content']
            self.assertIn('Avoid guessed percentages',prompt)
            self.assertIn('cannot see the caller',prompt)
            self.assertIn('little blue boat',str(payload['messages']))
            self.assertEqual(payload['messages'][-1]['content'],history[-1]['content'])
            self.assertEqual(payload['model'],model)
            deep=request(model,character,call_style='deep')['messages'][0]['content']
            self.assertNotIn('Avoid guessed percentages',deep)
            self.assertLess(len(prompt),len(deep))
            custom=request(model,character,call_agent='friendly')['messages'][0]['content']
            self.assertIn('especially friendly',custom)
            self.assertNotIn('Avoid guessed percentages',custom)

    def test_one_word_call_repairs_the_model_answer_before_any_audio_or_caption(self):
        question = 'Name one planet famous for its rings. Answer in one word.'
        observed = 'Saturn.\n\n\nSaturn.'
        for output, expected in ((observed, 'Saturn.'), ('Sí.\r\nSí.\nSí.', 'Sí.'),
                                 ('Hello hello', 'Hello hello'), ('Yes! Yes!', 'Yes!'),
                                 ('Saturn Saturn', 'Saturn'), ('No. Yes.', 'No. Yes.'),
                                 ('Saturn.\nJupiter.', 'Saturn.\nJupiter.'),
                                 ('“Saturn.”\n“Saturn.”', '“Saturn.”\n“Saturn.”'),
                                 ('42\n42', '42\n42'), ('Very good.\nVery good.', 'Very good.\nVery good.')):
            for size in (0, 1, 3, len(output)):
                events = []
                guard = _EchoGuard(question, lambda *e:events.append(e),
                                   ['Saturn.'], short_call=True, compact=True)
                if size:
                    for i in range(0, len(output), size):
                        guard('delta', output[i:i+size])
                self.assertEqual(events, [])
                guard('message', {'role':'assistant', 'content':output})
                self.assertFalse(guard.echo)
                self.assertEqual(events, [('delta',expected),
                                          ('message',{'role':'assistant','content':expected})])

    def test_one_word_rule_preserves_intentional_repetition(self):
        answer = 'Go!\nGo!'
        for question in ('What should the crowd chant?', 'Repeat one word.',
                         'Quote the lines exactly in one word.', 'Say it twice using one word.',
                         'Write one word per line.', 'Write a poem with one word.'):
            events = []
            guard = _EchoGuard(question, lambda *e:events.append(e), short_call=True, compact=True)
            guard('delta',answer)
            guard('message',{'content':answer})
            self.assertEqual(''.join(text for kind,text in events if kind=='delta'),answer,question)
            self.assertEqual(events[-1],('message',{'content':answer}))

    def test_one_word_model_turn_for_both_call_characters(self):
        from zero_character import ORIGINAL, PERSON_MODEL
        history = [dict(role='user', content='What is its largest moon? One word please.')]
        chunks = ['Titan', '.', '\n\n', '\n', 'Ti', 'tan.']
        stream = [dict(message={'content':part}, done=i==len(chunks)-1)
                  for i,part in enumerate(chunks)]
        for character, model in ((ZERO, ZERO_MODEL), (ORIGINAL, PERSON_MODEL)):
            events = []
            with patch('ai_person.installed_choice',return_value=(model,True,{})), \
                    patch('agent_core.stream_chat',return_value=stream) as generate:
                ai_person.reply('.',history,model,Event(),lambda *e:events.append(e),
                                character=character)
            self.assertEqual(generate.call_count,1)
            prompt = generate.call_args.args[1]['messages'][0]['content']
            self.assertIn('Answer with just one word.',prompt)
            self.assertIn('Avoid guessed percentages.',prompt)
            self.assertNotIn('one or two natural spoken sentences',prompt)
            self.assertEqual([s for k,s in events if k=='delta'],['Titan.'])
            self.assertEqual([v['content'] for k,v in events if k=='message'],['Titan.'])

    def test_consecutive_offers_preserve_real_questions_replay_and_facts(self):
        previous='Willow is a sailboat. Want me to explain how the keel works?'
        answer='The hull is blue.'
        offer='Shall I explain how deep it sits?'
        def guarded(text, question='What color is it?', *, compact=True, old=previous):
            events=[]
            guard=_EchoGuard(question, lambda *e:events.append(e), [old],
                             short_call=True,compact=compact)
            for letter in text:
                guard('delta',letter)
            guard('message',{'content':text})
            self.assertFalse(guard.echo,text)
            spoken=''.join(v for k,v in events if k=='delta')
            self.assertEqual([v['content'] for k,v in events if k=='message'],[spoken])
            return spoken
        full=answer+' '+offer
        self.assertEqual(guarded(full+'\n'),answer)
        self.assertEqual(guarded(full+'\r\n',old='A red hull. '+offer),answer)
        self.assertEqual(guarded(full,compact=False),full)
        self.assertEqual(guarded(full,old='Willow is a boat.'),full)
        self.assertEqual(guarded(full,'Please ask me a follow-up question.'),full)
        self.assertEqual(guarded(full,'Please repeat that.'),full)
        self.assertEqual(guarded(offer),offer)
        for suffix in ('Shall I explain rule 12?', 'Is the red one yours?', 'Shall I call them?',
                       'Shall I explain port or starboard?', 'Do you want me to save it?',
                       'The sail is not blue.', 'The depth is 2.6 metres.', 'The chance is 90%.'):
            text=answer+' '+suffix
            self.assertEqual(guarded(text+'\n'),text)
        formatted=answer+'\n'+offer
        self.assertEqual(guarded(formatted),formatted)

    def test_spoken_product_names_keep_uncertainty_visible(self):
        from model_identity import call_about_question
        for body, topic in [('Can you explain Z chip?', 'zchip'), ('What is zee chip?', 'zchip'),
                            ('Explain Zed Math Code', 'zmath'), ('What is V fourteen binary?', 'v14')]:
            self.assertEqual(call_about_question(body, typed=False), (topic, ''))
        for body, name in [('What is Zen Chimp?', 'ZChip'), ('What is Z-Chimp?', 'ZChip'),
                           ('What is Z-Chep?', 'ZChip'),
                           ('What is Z-Moth?', 'ZMath')]:
            self.assertEqual(call_about_question(body, typed=True), (None, ''))
            history = [dict(role='user', content=body)]
            events = []
            with patch('ai_person.installed_choice', return_value=(ZERO_MODEL, True, {})):
                ai_person.reply('.', history, 'auto', Event(), lambda *e: events.append(e), typed=False)
            self.assertEqual(history[-1]['content'], body)
            answer = events[-1][1]
            self.assertTrue(answer['spoken'].startswith(f'Did you mean {name}? '))
            self.assertIn('optional' if name=='ZChip' else 'language', answer['content'])
            self.assertNotIn('/v14', answer['spoken'])

    def test_ordinary_speech_is_not_a_product_question(self):
        from model_identity import call_about_question
        for body in ('What is a chip?', 'What is a chimp?', 'What is Zen?',
                     'What is Zen Chimp eating?', 'Explain a microchip', 'What is "Zen Chimp"?',
                     'What is a moth?', 'Explain Z Chip and run my script', 'Open Z-Moth.txt'):
            self.assertEqual(call_about_question(body, typed=False), (None, ''), body)

    def test_call_distinguishes_the_actual_model_from_the_optional_edition(self):
        for model, lead in [('spectramind-q', 'Your selected'), (ZERO_MODEL, 'The optional')]:
            with patch('ai_person.installed_choice',return_value=(model, True, {})):
                events = []
                ai_person.reply('.', [dict(role='user',content='what is ZChip?')], 'auto',
                                Event(), lambda *e: events.append(e), typed=False)
                answer = events[-1][1]
                self.assertTrue(answer['content'].startswith(lead))
                self.assertNotIn('/v14', answer['spoken'])

    def test_typed_zmath_shortcuts_use_concise_speech_and_skip_the_model(self):
        events = []
        def send(text):
            ai_person.reply('.', [dict(role='user',content=text)], 'auto', Event(), lambda *e: events.append(e))
            return events[-1][1]
        with patch('ai_person.installed_choice') as choose, \
             patch('zchip_math.calculate',return_value='15'), \
             patch('zchip_math.v14_command',return_value='V14 → 1465 (0b00010110111001)'):
            for verb in ('Calculate','Compute','Evaluate'):
                self.assertEqual(send(verb+' 8 + 7')['spoken'], '15')
            result = send('/v14 encode 5')
            self.assertIn('0b',result['content'])
            self.assertNotIn('0b',result['spoken'])
            self.assertIn('1465',result['spoken'])
            choose.assert_not_called()

    def test_voice_and_non_math_turns_do_not_trigger_typed_commands(self):
        with patch('ai_person.installed_choice',return_value=(ZERO_MODEL, True, {})), \
             patch('agent_core.stream_chat',return_value=[dict(message=dict(content='Hello there.'),done=True)]), \
             patch('zchip_math.calculate') as compute, patch('zchip_math.v14_command') as inspect:
            for text in ('Calculate 8 + 7','/v14 encode 5'):
                ai_person.reply('.', [dict(role='user',content=text)], 'auto', Event(), lambda *_:None, typed=False)
            for text in ('8 + 7','Calculate 8 + 7\nThen do something', 'Compute '+'8'*300):
                self.assertIsNone(ai_person._typed_math_reply(text))
            compute.assert_not_called()
            inspect.assert_not_called()

    def send(self, previous, answer, question='Where is the key?', step=1):
        events = []
        guard = _EchoGuard(question, lambda k, v: events.append((k, v)), [previous])
        for i in range(0, len(answer), step):
            guard('delta', answer[i:i+step])
        guard('message', {'role':'assistant', 'content':answer})
        if guard.echo:
            self.assertEqual(events, [])
        else:
            self.assertEqual(''.join(v for k,v in events if k == 'delta'), answer)
            self.assertEqual([k for k,v in events].count('message'), 1)
        return guard.echo

    def test_changed_openings_do_not_leak_into_speech(self):
        for first, second in (('Well, ', '[look happy] Hey, Agent Zero! '),
                              ('Two fingers up! ', 'Four fingers up. '),
                              ('Three fingers up! ', 'Alright. '),
                              ('Hey, ', 'Here is what I think. ')):
            for step in (1, 7, 200):
                with self.subTest(first=first, second=second, step=step):
                    self.assertTrue(self.send(first + ENDING, second + ENDING, step=step))

    def test_preserve_numbers_negation_new_endings_and_explicit_replay(self):
        for first, second in (('At 6, ', 'At 7, '), ('Yes. ', 'No! '),
                              ('Turn left, ', 'Turn right, '),
                              ('One mile away, ', 'Two miles away, ')):
            self.assertFalse(self.send(first + ENDING, second + ENDING))
        self.assertFalse(self.send('Well, ' + ENDING, 'Well, ' + ENDING + ' The key is in the bag.'))
        self.assertFalse(self.send(ENDING, ENDING, question='Agent Zero, please repeat that.'))
        self.assertFalse(self.send('At home I have a blue bicycle.', 'In town I have a blue bicycle.'))

    def test_distinct_response_is_streamed_before_completion(self):
        events = []
        guard = _EchoGuard('Why?', lambda k, v: events.append((k,v)), [ENDING])
        guard('delta', 'You can turn the dial clockwise to make the light brighter.')
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], 'delta')

    def test_context_and_loop_feedback_use_the_same_rule_without_mutation(self):
        history = [dict(role='user',content='Describe the bicycle.'),
                   dict(role='assistant',content='Sure, ' + ENDING),
                   dict(role='user',content='Where is the key?'),
                   dict(role='assistant',content='Okay, so ' + ENDING),
                   dict(role='user',content='You keep repeating the same things.')]
        self.assertEqual(_missed_question(history), 'Where is the key?')
        self.assertEqual(_call_context(history), history[:3] + history[4:])
        self.assertEqual(len(history), 5)
        self.assertIsNotNone(ai_person._REPEAT_FEEDBACK.fullmatch(history[-1]['content']))
        self.assertIsNone(ai_person._REPEAT_FEEDBACK.fullmatch('You keep repeating that. Now tell me a story.'))

    def test_retry_removes_stale_turns_and_changes_sampling(self):
        history = [dict(role='user',content='My key is brass.'),
                   dict(role='assistant',content='Sure, ' + ENDING),
                   dict(role='user',content='This was interrupted.',superseded=True),
                   dict(role='user',content='What is the key made of?')]
        payloads, events = [], []
        def generate(url, payload, stop, **kwargs):
            payloads.append(payload)
            answer = 'Okay, ' + ENDING if len(payloads)==1 else 'Brass.'
            for char in answer:
                yield {'message':{'content':char}}
            yield {'done':True, 'done_reason':'stop'}
        with patch('ai_person.installed_choice',return_value=(ZERO_MODEL, True, {})), \
             patch('agent_core.stream_chat',side_effect=generate):
            ai_person.reply('.', history, 'auto', Event(), lambda *e: events.append(e), character=ZERO)
        self.assertEqual(len(payloads), 2)
        self.assertGreater(payloads[1]['options']['temperature'], payloads[0]['options']['temperature'])
        self.assertIn('My key is brass.',str(payloads[1]['messages']))
        self.assertNotIn('interrupted.',str(payloads[1]['messages']))
        self.assertNotIn(ENDING,str(payloads[1]['messages']))
        self.assertEqual(''.join(v for k,v in events if k=='delta'), 'Brass.')
        self.assertEqual([v['content'] for k,v in events if k=='message'], ['Brass.'])

    def test_interrupted_and_failed_turns_are_not_examples(self):
        history = [dict(role='user', content='One more time?', failed=True),
                   dict(role='assistant', content=ENDING, interrupted=True),
                   dict(role='user', content='Where did I leave it?')]
        self.assertEqual(_call_context(history), history[-1:])
        with patch('ai_person.installed_choice',return_value=(ZERO_MODEL, True, {})), \
             patch('agent_core.stream_chat', return_value=[dict(message=dict(content=ENDING), done=True)]) as stream:
            ai_person.reply('.', history, 'auto', Event(), lambda *args: None, character=ZERO)
        stream.assert_called_once()

    def test_auto_prefers_a_local_generalist_with_manual_pin_and_cloud_exclusion(self):
        from zero_character import PERSON_MODEL, ORIGINAL
        q = 'qwen3.5:9b'
        for role, model in ((ZERO, ZERO_MODEL), (ORIGINAL, PERSON_MODEL)):
            records = [{'name':model}, {'name':q}]
            self.assertEqual(ai_person.pick_model('auto',records,{},{},character=role),q)
            self.assertEqual(ai_person.pick_model(model,records,{},{},character=role),model)
            for field in ('remote_host','remote_model'):
                remote = dict(name=q, **{field:'remote'})
                self.assertEqual(ai_person.pick_model('auto',[records[0],remote],{},{},character=role),model)
                self.assertNotIn(ai_person.pick_model('auto',[remote],{'gpus':[{'vram_bytes':16*1024**3}]},
                                                     {},character=role),[q])

    def test_personality_guard_handles_sentences_and_all_chunk_sizes(self):
        before = 'The train is blue. It stops by the river just before noon. Shall I keep going?'
        events=[]
        def guarded(text, size=1, question='What else?'):
            events.clear()
            guard = _EchoGuard(question, lambda *e:events.append(e), [before], short_call=True)
            for i in range(0,len(text),size):
                guard('delta',text[i:i+size])
            guard('message',dict(content=text))
            return guard.echo,''.join(v for k,v in events if k=='delta')
        for size in (1,7,42,500):
            self.assertEqual(guarded('It stops by the river just before noon!',size), (True,''))
            self.assertEqual(guarded('It arrives at five. It arrives at five. Shall I keep going?',size),
                             (False,'It arrives at five.'))
        self.assertEqual(guarded(before, question='Please repeat that'), (False,before))
        self.assertEqual(guarded('A '+('cat '*510)), (False,'A '+('cat '*510)))
        old=ai_person._fragments('Do not open the door while the alarm is ringing.')
        self.assertFalse(ai_person._reused_fragment('open the door while the alarm is ringing',old))
        rows=['You are by the tree.', 'I’m everywhere. Learn, Create, Build with Zero.',
              'I am Zero. I am everywhere. Learn, Create, Build with Zero.']
        self.assertEqual(ai_person._clean_call_answer(rows[1],ai_person._fragments(rows[2])), '')
        self.assertTrue(ai_person._stale_examples([dict(role='assistant',content=s) for s in rows]))

    def test_mixed_question_keeps_full_turn_but_sends_only_question_to_the_model(self):
        question = 'Show me two fingers and tell me what you can do.'
        original = [dict(role='user',content=question)]
        with patch('ai_person.installed_choice',return_value=('qwen3.5:9b',True,{})), \
             patch('agent_core.stream_chat',return_value=[dict(message=dict(content='I can help plan a trip.'),done=True)]) as stream:
            ai_person.reply('.',original,'auto',Event(),lambda *_:None,character=ZERO,
                            performance_note='Hand animation requested locally.')
        self.assertEqual(original[0]['content'],question)
        self.assertEqual(stream.call_args.args[1]['messages'][-1]['content'],'tell me what you can do.')

    def test_mixed_and_ambiguous_hand_requests(self):
        self.assertEqual(mixed_gesture('Show me like three fingers and do some stuff you can do.'),
                         (Hands(None,3),))
        self.assertEqual(hand_sequence('You never put one finger up. Try to show me two fingers.'), (Hands(None,2),))
        request = 'You did not hold up one finger. Try to show me free fingers or four.'
        self.assertFalse(hand_sequence(request))
        self.assertIn('one number',hand_clarification(request))
        for text in ('Never show me like two fingers.', 'You never put two fingers up.',
                     'Why did you never show two fingers?', 'Show me two fingers or tell a story.'):
            self.assertFalse(hand_sequence(text),text)
            self.assertFalse(hand_clarification(text),text)


class CallIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_mixed_pose_and_retried_answer_are_presented_once(self):
        with TemporaryDirectory() as profile:
            page = ai_person.PersonPage(Path(profile), motion=True, zero_edition=True)
            try:
                page.resize(1100, 710)
                page.show()
                self.app.processEvents()
                page.history = [dict(role='user',content='What can you do?'),
                                dict(role='assistant',content='Well, ' + ENDING)]
                streams = iter(['Alright, ' + ENDING, 'I can help you plan a cycling route.'])
                def generate(*args, **kwargs):
                    for char in next(streams):
                        yield {'message':{'content':char}}
                    yield {'done':True}
                with patch('ai_person.installed_choice',return_value=(ZERO_MODEL, True, {})), \
                     patch('agent_core.stream_chat',side_effect=generate), patch.object(page.voice,'feed') as speech:
                    page.submit('Show me like two fingers and tell me what else you can do.')
                    self.assertEqual(page.stage.hand_steps, (Hands(None,2),))
                    page.stage.hand_started = time.monotonic() - 1
                    page.stage.grab()
                    self.assertEqual(page.stage.presented_hand, Hands(None,2))
                    for _ in range(300):
                        if page.stop_event is None:
                            break
                        QTest.qWait(10)
                    self.assertIsNone(page.stop_event)
                    self.assertEqual(len(page.history),4)
                    self.assertEqual(page.history[-1]['content'], 'I can help you plan a cycling route.')
                    self.assertEqual(''.join(c.args[0] for c in speech.call_args_list), page.history[-1]['content'])
            finally:
                page.close()
