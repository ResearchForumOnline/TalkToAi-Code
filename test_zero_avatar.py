import tempfile
import unittest
from pathlib import Path
import time
from unittest.mock import Mock, patch
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from PySide6.QtCore import Qt
import ai_person
from call_motion import Listener, portrait, AGENTS, LIBRARY
from computer_tools import _observed_action
from live_voice import LiveVoice, Phrases
from mini_browser import MiniBrowser
from person_audio import SpeechTrack
from recorded_speech import RecordedSpeech, articulation
import task_checklist as todo


from gesture_performance import FIRST, LAST, _decode, render, sample, Sample
from hand_actions import Hands, BEAT, LIFT
from person_video import local_performance

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zero_avatar import ASSETS, CLIPS, ZeroAvatar


class ZeroAvatarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def widget(self, **options):
        avatar = ZeroAvatar(**options)
        self.addCleanup(avatar.close)
        avatar.show()
        self.app.processEvents()
        return avatar

    def test_assets_decode_and_visible_frames_change(self):
        avatar = self.widget()
        portrait = avatar.portrait
        for state in CLIPS:
            avatar.display(state, state)
            self.assertFalse(portrait.sheet.isNull(), state)
        avatar.display('working', 'Waiting for the model')
        start = portrait.grab().toImage()
        QTest.qWait(220)
        self.assertGreater(portrait.frame, 0)
        self.assertNotEqual(start, portrait.grab().toImage())
        avatar.hide()
        self.assertFalse(portrait.timer.isActive())

    def test_events_and_completion_follow_real_work(self):
        avatar = self.widget()
        avatar.begin('conversation')
        self.assertEqual(avatar.state, 'waking')
        avatar.next_clip()
        self.assertEqual(avatar.state, 'connecting')
        avatar.event_received('route', {})
        avatar.event_received('delta', 'First streamed token')
        self.assertEqual(avatar.state, 'typing')
        self.assertEqual(avatar.status.text(), 'Writing a reply')
        avatar.event_received('discard_partial', '')
        self.assertEqual(avatar.state, 'working')
        avatar.event_received('tool', {'name': 'read_file', 'args': {'path': 'scene.py'}})
        self.assertEqual(avatar.state, 'waiting')
        avatar.event_received('tool', {'name': 'write_file', 'args': {'path': 'scene.py'}})
        self.assertEqual(avatar.state, 'making')
        avatar.progress(65, 2)
        self.assertIn('Step 2', avatar.status.text())
        self.assertIn('1m 05s', avatar.status.text())
        avatar.finish('Task complete')
        self.assertEqual(avatar.state, 'complete')
        avatar.next_clip()
        self.assertEqual(avatar.state, 'idle')
        avatar.begin('model')
        avatar.event_received('error', 'A provider error')
        avatar.finish('Task complete')
        self.assertEqual(avatar.state, 'idle')
        self.assertEqual(avatar.status.text(), 'This run needs attention')

    def test_motion_control_and_missing_clip_use_still(self):
        avatar = self.widget(motion=False)
        flags = []
        avatar.motion_changed.connect(flags.append)
        self.assertFalse(avatar.portrait.timer.isActive())
        self.assertFalse(avatar.portrait.still.isNull())
        avatar.motion_button.click()
        self.assertEqual(flags, [True])
        self.assertTrue(avatar.portrait.timer.isActive())
        with tempfile.TemporaryDirectory() as folder:
            assets = Path(folder)
            (assets / 'still.jpg').write_bytes((ASSETS / 'still.jpg').read_bytes())
            fallback = self.widget(assets=assets)
            fallback.begin('model')
            self.assertEqual(fallback.state, 'connecting')
            self.assertFalse(fallback.portrait.still.isNull())
            self.assertFalse(fallback.portrait.timer.isActive())


class LivePersonTests(unittest.TestCase):
    def test_choose_call_agent_by_voice_and_button_without_changing_model(self):
        from ai_person import PersonPage,requested_agent,AGENTS
        from unittest.mock import patch
        app=QApplication.instance() or QApplication([])
        self.assertIsNone(requested_agent('I was happy to talk to an angry agent'))
        self.assertIsNone(requested_agent('Why is the agent sad?'))
        self.assertEqual(requested_agent('Please switch to the extreme friendly agent'),'friendly')
        with tempfile.TemporaryDirectory() as folder,patch('ai_person.reply') as model:
            page=PersonPage(folder,motion=False)
            self.addCleanup(page.close)
            selected=page.choice.currentData()
            for key in AGENTS:
                page.agent_buttons[key].click()
                self.assertEqual(page.stage.call_agent,key)
                self.assertEqual(sum(button.isChecked() for button in page.agent_buttons.values()),1)
            page.submit('Zero, switch to the angry agent.')
            self.assertEqual(page.stage.call_agent,'angry')
            self.assertIn('AI Person · Angry',page.transcript.toPlainText())
            page.submit('Effects off')
            page.submit('Mardy agent')
            self.assertFalse(page.stage.effects)
            self.assertEqual(page.stage.call_agent,'mardy')
            self.assertEqual(page.history[-1]['call_agent'],'mardy')
            self.assertIn('AI Person · Angry',page.transcript.toPlainText())
            restored=PersonPage(folder,motion=False)
            self.addCleanup(restored.close)
            self.assertEqual(restored.choice.currentData(),selected)
            self.assertEqual(restored.stage.call_agent,'mardy')
            self.assertFalse(restored.stage.effects)
            restored.submit('Go back to Zero')
            self.assertEqual(restored.stage.call_agent,'zero')
            model.assert_not_called()

    def test_film_effects_respect_blinks_and_the_selected_camera(self):
        from call_effects import _tracks,filmed_eyes
        from PySide6.QtGui import QImage,QPainter
        tracks=_tracks()
        self.assertEqual(len(tracks),18)
        self.assertGreater(sum(bool(x) for x in tracks['angry']),200)
        self.assertTrue(all(len(v)==250 for v in tracks.values()))
        rows=tracks['portrait/idle']
        def effect(key,n):
            frame=QImage(1056,792,QImage.Format_ARGB32_Premultiplied)
            frame.fill(0)
            painter=QPainter(frame)
            try:
                filmed_eyes(painter,'portrait/idle',n,key)
            finally:
                painter.end()
            return frame
        visible=next(i for i,v in enumerate(rows) if v)
        blink=next(i for i,v in enumerate(rows) if not v)
        image=effect('angry',visible)
        for x,y,radius,height in rows[visible]:
            colour=image.pixelColor(round(x+radius*.6),round(y))
            self.assertGreater(colour.red(),colour.blue())
        self.assertEqual(effect('angry',blink),effect('zero',visible))
        self.assertNotEqual(image,effect('insane',visible))
        self.assertNotEqual(image,effect('angry',-1))

    def test_spoken_restarts_counts_and_followups(self):
        from hand_actions import hand_sequence, hand_pose
        from person_video import local_performance
        self.assertEqual(local_performance('Hey Zero, where can you dance?'),('dance',))
        self.assertFalse(local_performance('Where can you dance in Paris?'))
        for direction in ('Show me two fingers. Put two fingers up.',
                          'I want to see your finger and two fingers put two fingers up.',
                          'Show me 3 fingers, actually two', 'Hey, could you hold too fingers up?'):
            self.assertEqual(hand_sequence(direction),(Hands(None,2),),direction)
        self.assertEqual(hand_sequence('Show me your finger'),(Hands(None,1),))
        self.assertEqual(hand_sequence('Count to five on your hand')[-1],Hands(None,5))
        self.assertEqual(hand_sequence('Count from five to one')[-1],Hands(None,1))
        self.assertEqual(hand_sequence('Count from 3 to 1 with your left hand'),
                         (Hands(3),Hands(2),Hands(1)))
        count=hand_sequence('Show me your fingers like one to turn and stuff like that')
        self.assertEqual([sum(n or 0 for n in item) for item in count],list(range(1,11)))
        before,after=sample(count,5*BEAT-.02),sample(count,5*BEAT+.02)
        self.assertEqual((before.right,after.right),(5,5))
        self.assertGreaterEqual(min(before.opacity,after.opacity),.99)
        self.assertLess(after.second_opacity,.1)
        self.assertIn('6 fingers',hand_pose(count,5*BEAT+1)[0])
        self.assertEqual(sample((Hands(2),),3.7).left,2)
        self.assertIsNone(sample((Hands(2),),5.))
        for s in ("Don't put two fingers up", 'Why do we show two fingers?',
                  'Explain math, show two fingers', 'Show me your fingers and explain that',
                  'count from one to eight on your left hand', 'one to turn'):
            self.assertFalse(hand_sequence(s),s)

    def test_heard_commands_are_visible_without_a_model_or_microphone(self):
        from ai_person import PersonPage
        from PySide6.QtTest import QTest
        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as folder, patch('ai_person.reply') as model:
            page=PersonPage(folder,motion=True)
            try:
                with patch.object(page.voice,'listen'):
                    page.show()
                    app.processEvents()
                    page.voice.active=True
                    page.voice.muted=True
                    def hear(text):
                        before=len(page.history)
                        page.voice._heard(text)
                        until=time.monotonic()+2
                        while len(page.history)==before and time.monotonic()<until:
                            QTest.qWait(10)
                        self.assertEqual(len(page.history),before+2)
                        self.assertEqual(page.history[-1].get('source'),'app')
                    hear('Show me your fingers from one to ten')
                    self.assertEqual(len(page.stage.hand_steps),10)
                    # Paint both beats explicitly. Jumping the clock alone
                    # represents a missed paint, which must retain beat one.
                    page.stage.hand_started=time.monotonic()-1
                    page.stage.grab()
                    self.assertEqual(page.stage.presented_hand,Hands(None,1))
                    page.stage.hand_started=time.monotonic()-BEAT-1
                    page.stage.grab()
                    self.assertEqual(page.stage.presented_hand,Hands(None,2))
                    hear('Switch hands')
                    self.assertEqual(page.stage.hand_steps,(Hands(2),))
                    hear('Let me see your finger and two fingers put two fingers up')
                    self.assertEqual(page.stage.hand_steps,(Hands(2),))
                    page.stage.hand_started=time.monotonic()-1
                    left=page.stage.grab().toImage()
                    self.assertFalse(page.stage.gestures.image.isNull())
                    hear('Now the other hand')
                    self.assertEqual(page.stage.hand_steps,(Hands(None,2),))
                    page.stage.hand_started=time.monotonic()-1
                    self.assertNotEqual(left,page.stage.grab().toImage())
                    hear('Hands down')
                    self.assertFalse(page.stage.hand_steps)
                    self.assertIs(page.hand_button.menu(),page.hands_menu)
                    next(a for a in page.hands_menu.actions() if a.text()=='Count to ten').trigger()
                    self.assertEqual(len(page.stage.hand_steps),10)
                    model.assert_not_called()
            finally:
                page.voice.active=False
                page.close()

    def test_arm_orders_and_finger_counts_are_local_and_interruptible(self):
        from ai_person import PersonPage
        from hand_actions import Hands, hand_sequence, hand_pose, BEAT
        from unittest.mock import patch
        import time
        app=QApplication.instance() or QApplication([])
        self.assertEqual(hand_sequence('Hold up left then right arm'),(Hands(5),Hands(None,5)))
        self.assertEqual(hand_sequence('Show 2 fingers on your left hand and 4 on your right'),(Hands(2,4),))
        self.assertEqual(hand_sequence('Raise both arms'),(Hands(5,5),))
        self.assertEqual(hand_sequence('Hold up 7 fingers'),(Hands(2,5),))
        self.assertEqual(hand_sequence('One finger please'),(Hands(None,1),))
        self.assertEqual(hand_sequence('Make a fist with your left hand'),(Hands(0),))
        self.assertEqual(hand_sequence('Switch hands',Hands(0,4)),(Hands(4,0),))
        self.assertEqual(hand_sequence('Switch hands'),())
        self.assertEqual(hand_sequence('Raise your left arm first, then your right'),(Hands(5),Hands(None,5)))
        self.assertEqual([sum(i or 0 for i in pose) for pose in hand_sequence(
            'Count to ten on your fingers')],list(range(1,11)))
        self.assertEqual(hand_sequence('Count down from five to one')[-1],Hands(None,1))
        counts=hand_sequence('Hold up 1 finger then 2 then 3 then 4 then 5')
        self.assertEqual(counts,tuple(Hands(None,i) for i in range(1,6)))
        self.assertEqual(hand_pose(counts,1.)[1]['right_count'],1)
        self.assertAlmostEqual(hand_pose(counts,BEAT+.23)[1]['right_count'],1.5)
        self.assertIsNone(hand_pose(counts,6*BEAT))
        for question in ('How many fingers am I holding up?', 'Explain left hand rules', 'show me 2',
                         'Show one finger and dance', 'Raise funding', 'Show 4 fingers then delete this'):
            self.assertFalse(hand_sequence(question),question)
        with tempfile.TemporaryDirectory() as directory, patch('ai_person.reply') as model:
            page=PersonPage(directory,motion=False)
            self.addCleanup(page.close)
            page.submit('Hold up one finger')
            self.assertIn('Motion',page.history[-1]['content'])
            page.motion.setChecked(True)
            page.stage.set_procedural(True)
            page.show()
            app.processEvents()
            page.submit('Zero, can you lift your left arm then your right arm?')
            self.assertEqual(page.stage.hand_steps,(Hands(5),Hands(None,5)))
            page.submit('Now four')
            self.assertEqual(page.stage.hand_steps,(Hands(None,4),))
            page.submit('Now the other hand')
            self.assertEqual(page.stage.hand_steps,(Hands(4),))
            page.stage.hand_started=time.monotonic()-1
            self.assertFalse(page.stage.grab().isNull())
            page.submit('Hands down')
            self.assertFalse(page.stage.hand_steps)
            page._tools_menu()
            page._tools_menu()
            page.hand_menus[0].actions()[3].trigger()
            self.assertEqual(page.stage.hand_steps,(Hands(5),Hands(None,5)))
            page.submit('Stop Zero')
            self.assertFalse(page.stage.hand_steps)
            model.assert_not_called()
            page.close()

    def test_call_style_replay_and_live_captions_stay_local(self):
        from ai_person import PersonPage, requested_style
        from unittest.mock import patch
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory, patch('ai_person.reply') as model:
            page=PersonPage(directory,motion=False)
            self.addCleanup(page.close)
            page.show()
            app.processEvents()
            page.history=[{'role':'assistant','content':'A tiny robot with a very big umbrella.'}]
            page.submit('Zero, be more playful please')
            self.assertEqual(page.style_choice.currentData(),'playful')
            page.submit('Say that again')
            self.assertEqual(page.history[-1]['content'],page.history[0]['content'])
            page.submit('Keep it short.')
            self.assertEqual(page.style_choice.currentData(),'quick')
            self.assertIsNone(requested_style('Explain what quick chat means'))
            page._live_words('listening','You · transient words')
            self.assertEqual(page.caption.text(),'You · transient words')
            page.voice.output.current=(3,'The words currently playing.')
            page._live_words('speaking','Speaking')
            page.part='An answer that has not been spoken yet.'
            page.draw_transcript()
            self.assertEqual(page.caption.text(),'AI Person · The words currently playing.')
            page.part=''
            page.voice.output.current=None
            page._live_words('ready','Ready')
            self.assertNotIn('transient words',page.file.read_text(encoding='utf8'))
            page.submit('Stop Zero')
            model.assert_not_called()
            restored=PersonPage(directory,motion=False)
            self.addCleanup(restored.close)
            self.assertEqual(restored.style_choice.currentData(),'quick')
            self.assertEqual(restored.choice.currentData(),page.choice.currentData())

    def test_zero_does_not_assume_a_callers_location(self):
        from ai_person import person_prompt
        prompt = person_prompt()
        self.assertNotIn('Nottingham', prompt)
        self.assertIn('Never infer where the caller lives', prompt)

    def test_zero_checks_circuit_phase_without_starting_a_model(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import Mock, patch
        say = Mock()
        with patch('ai_person.installed_choice') as model:
            reply(Path('.'), [{'role':'user', 'content':'/quantum 1 | h 0 | z 0 | h 0'}], 'auto', Event(), say)
        model.assert_not_called()
        self.assertIn('|1⟩: 100.00000%', say.call_args.args[1]['content'])

    def test_zero_greets_locally_even_with_saved_location_history(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import Mock, patch

        history = [
            {'role': 'user', 'content': 'I once visited Nottingham.'},
            {'role': 'assistant', 'content': 'How is Nottingham?'},
            {'role': 'user', 'content': 'Hey Zero, how’s it going?'},
        ]
        say = Mock()
        with patch('ai_person.installed_choice') as model:
            reply(Path('.'), history, 'auto', Event(), say)
            model.assert_not_called()
        say.assert_called_once()
        self.assertIn('How’s your day', say.call_args.args[1]['content'])
        self.assertNotIn('Nottingham', say.call_args.args[1]['content'])

    def test_zero_can_explain_call_web_search_without_a_model(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import Mock, patch

        say = Mock()
        with patch('ai_person.installed_choice') as model, patch('ai_person.lookup_chat_web') as lookup:
            reply(Path('.'), [{'role': 'user', 'content': 'Zero, can you search the web?'}], 'auto', Event(), say)
        model.assert_not_called()
        lookup.assert_not_called()
        self.assertIn('AI person in TalkToAi Code', say.call_args.args[1]['content'])
        self.assertIn('show the sources', say.call_args.args[1]['content'])

    def test_zero_reports_an_unavailable_search_without_inventing_sources(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import Mock, patch

        say = Mock()
        with patch('ai_person.lookup_chat_web', side_effect=OSError('lookup offline')), \
                patch('ai_person.installed_choice') as model:
            reply(Path('.'), [{'role': 'user', 'content': 'Search the web for Python releases'}], 'auto', Event(), say)
        model.assert_not_called()
        self.assertEqual([call.args[0] for call in say.call_args_list], ['status', 'message'])
        self.assertIn('couldn’t verify', say.call_args.args[1]['content'])

    def test_procedural_head_and_expression_blend_across_state_changes(self):
        from procedural_person import PortraitMotion
        motion = PortraitMotion()
        start = motion.sample(0., 'ready', 'neutral', True)
        transition = motion.sample(.03, 'thinking', 'happy', True)
        self.assertLess(start[0], transition[0])
        self.assertLess(transition[0], .13)
        self.assertGreater(transition[4], 0.)
        self.assertLess(transition[4], 8.)
        self.assertEqual(motion.sample(.04, 'thinking', 'happy', False)[:5], (0., 0., 0., 0., 8))

    def test_call_search_sends_only_the_public_query_and_keeps_links_out_of_speech(self):
        from ai_person import PersonPage
        from unittest.mock import Mock, patch
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            page = PersonPage(directory, web_settings=lambda: {'search_engine': 'bing'})
            self.addCleanup(page.close)
            page.history.append({'role': 'user', 'content': 'Private earlier conversation'})
            page.voice.feed = Mock()
            source = {'title': 'Python releases', 'url': 'https://www.python.org/downloads/',
                      'snippet': 'Python 3.14 is listed.'}
            frames = [{'message': {'content': 'Python.org lists Python 3.14.'}, 'done': True}]
            with patch('ai_person.lookup_chat_web', return_value={'sources': [source]}) as lookup, \
                 patch('ai_person.installed_choice', return_value=('fixture', True, {})), \
                 patch('agent_core.stream_chat', return_value=iter(frames)) as stream:
                page.submit('Hey Zero, search the web for Python releases')
                for _ in range(100):
                    if page.stop_event is None:
                        break
                    QTest.qWait(10)
                self.assertIsNone(page.stop_event)
                self.assertEqual(lookup.call_args.args[0], 'Python releases')
                self.assertEqual(lookup.call_args.kwargs['search_engine'], 'bing')
                payload = stream.call_args.args[1]
                self.assertIn(source['snippet'], payload['messages'][-1]['content'])
                self.assertIn('displays the links', payload['messages'][0]['content'])
            page.voice.feed.assert_called_once_with('Python.org lists Python 3.14.')
            self.assertEqual(page.history[-1]['sources'], [{'title': source['title'], 'url': source['url']}])
            self.assertIn('href="https://www.python.org/downloads/"', page.transcript.toHtml())

    def test_call_search_failures_do_not_invent_results_or_share_private_queries(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import Mock, patch
        emit = Mock()
        with patch('ai_person.lookup_chat_web', return_value={'sources': []}) as lookup, \
             patch('ai_person.installed_choice') as model:
            reply(Path('.'), [{'role': 'user', 'content': 'Search the web for Python releases'}],
                  'auto', Event(), emit)
            model.assert_not_called()
            self.assertIn('couldn’t verify', emit.call_args.args[1]['content'])
            lookup.reset_mock()
            stop = Event()
            model.side_effect = lambda *_, **kwargs: (stop.set() or 'fixture', True, {})
            reply(Path('.'), [{'role': 'user', 'content': 'Search the web for my private file'}],
                  'auto', stop, emit)
            lookup.assert_not_called()

    def test_call_tools_low_power_and_caption_focus(self):
        from ai_person import PersonPage
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            page=PersonPage(directory,motion=False)
            self.addCleanup(page.close)
            page.show()
            app.processEvents()
            page._tools_menu()
            next(a for a in page.tools_menu.actions() if a.text().startswith('Check a GitHub')).trigger()
            self.assertIn('GitHub build',page.input.text())
            self.assertFalse(page.history)
            page.focus_video.click()
            self.assertFalse(page.transcript.isVisible())
            page.warn('Test warning')
            self.assertTrue(page.transcript.isVisible())
            page._event(page.serial,'status','Checking GitHub Actions…')
            page._event(page.serial,'message',{'content':'The build passed.'})
            page._event(page.serial,'finished',None)
            self.assertEqual(page.controls.status.text(),'Ready to call')
            page.history=[dict(role='assistant',content='Hello',model_label='Qwen <v2>',first_text_seconds=1.5)]
            page.draw_transcript()
            self.assertIn('Qwen <v2> · First text in 1.5s',page.transcript.toPlainText())
            page._video_menu()
            next(a for a in page.video_menu.actions() if a.text().startswith('Low power')).trigger()
            self.assertTrue(page.stage.deck.low_power)
            restored=PersonPage(directory,motion=False)
            self.addCleanup(restored.close)
            self.assertEqual(restored.stage.timer.interval(),67)
            restored.stage.set_low_power(False)
            self.assertEqual(restored.stage.timer.interval(),33)

    def test_procedural_avatar_renders_pose_and_keeps_film_as_default(self):
        from ai_person import PersonPage
        from person_audio import SpeechTrack
        from procedural_person import VISEMES, lip_pose
        app = QApplication.instance() or QApplication([])
        track = SpeechTrack((('rest', 0.), ('round', 1.), ('rest', 0.)), .04)
        self.assertEqual(lip_pose(track, .04), VISEMES['rest'])
        self.assertEqual(lip_pose(track, .065), VISEMES['round'])
        self.assertEqual(lip_pose(track, .11), VISEMES['rest'])
        with tempfile.TemporaryDirectory() as directory:
            page = PersonPage(directory, motion=False)
            self.addCleanup(page.close)
            self.assertFalse(page.stage.procedural)
            page._video_menu()
            page.video_menu.actions()[0].trigger()
            self.assertTrue(page.stage.procedural)
            page.resize(1000, 680)
            page.show()
            app.processEvents()
            neutral = page.stage.grab().toImage()
            self.assertFalse(neutral.isNull())
            page.stage.expression('happy')
            self.assertNotEqual(neutral, page.stage.grab().toImage())
            self.assertFalse(page.stage.timer.isActive())
            restored = PersonPage(directory)
            self.addCleanup(restored.close)
            self.assertTrue(restored.stage.procedural)
            restored.stage.set_procedural(False)
            self.assertFalse(restored.stage.procedural)

    def test_film_matches_measured_pauses_without_freezing_or_jumping(self):
        from recorded_speech import plan_frames
        from person_audio import SpeechTrack
        openness = (0., .12, .45, .8, 1., .85, .5, .15, 0., 0.)
        energy = ((0.,) * 5 + (.9,) * 4 + (.25,) * 3) * 9
        track = SpeechTrack((('open', 1.),) * len(energy), .04, energy)
        plan = plan_frames(track, openness, 25)
        path = plan.sequence()
        loop = openness + openness[-2:0:-1]
        held = [(b-a) % len(loop) for a,b in zip(path,path[1:])]
        self.assertLessEqual(max(held), 2)
        self.assertTrue(all(a or b for a,b in zip(held,held[1:])))
        silent = [loop[p] for p,v in zip(path,energy) if v == 0.]
        vowels = [loop[p] for p,v in zip(path,energy) if v == .9]
        self.assertGreater(sum(vowels)/len(vowels)-sum(silent)/len(silent), .45)
        self.assertEqual(plan.sequence(6)[0], 6)

    def test_speech_uses_whole_actor_frames_in_continuous_order(self):
        from person_audio import SpeechTrack
        from PySide6.QtGui import QImage
        from recorded_speech import RecordedSpeech
        film = RecordedSpeech(ASSETS)
        track = SpeechTrack((('open', 1.), ('wide', .6), ('rest', 0.)) * 170, .04)
        film.playback(track, 0.)
        self.assertEqual(len(film.path), len(track.frames))
        self.assertEqual(len(film.openness), 250)
        cycle = 2 * (len(film.openness) - 1)
        self.assertTrue(all((b-a) % cycle <= 2 for a, b in zip(film.path, film.path[1:])))
        self.assertGreater(len(set(film.path)), 200)
        picture = film.picture(1.)
        start, end = film.offsets[film.frame:film.frame+2]
        self.assertEqual(picture.width(), 960)
        self.assertEqual(picture.height(), 540)
        self.assertEqual(picture, QImage.fromData(film.data[start:end], 'JPEG'))
        film.playback(None, 1.1)
        self.assertTrue(film.picture(1.2).isNull())

    def test_windows_rgb_frame_survives_decoder_buffer_reuse(self):
        from unittest.mock import Mock, patch
        from PySide6.QtMultimedia import QVideoFrameFormat
        from PySide6.QtCore import QSize
        from person_video import performance_image
        pixels = bytearray([9, 17, 53, 255, 0, 0, 0, 0])
        fmt = QVideoFrameFormat(QSize(1, 1), QVideoFrameFormat.Format_BGRA8888)
        frame = Mock()
        frame.pixelFormat.return_value = fmt.pixelFormat()
        frame.surfaceFormat.return_value = fmt
        frame.width.return_value = frame.height.return_value = 1
        frame.bits.return_value = memoryview(pixels)
        frame.bytesPerLine.return_value = len(pixels)
        frame.map.return_value = True
        with patch('person_video.sys.platform', 'win32'):
            image = performance_image(frame)
        pixels[:] = bytes(len(pixels))
        self.assertEqual(image.pixelColor(0, 0).getRgb(), (53, 17, 9, 255))
        frame.unmap.assert_called_once()
        frame.toImage.assert_not_called()

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_zero_uses_george_independently_of_the_chat_reader(self):
        from unittest.mock import patch
        from live_voice import voice_backend
        from voice_engines import configure
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model, python, george, emma = [root / name for name in
                ('model.onnx', 'python', 'bm_george.bin', 'bf_emma.bin')]
            for file in (model, python, george, emma):
                file.touch()
            configure(root, dict(reader='kokoro', kokoro_model=str(model),
                                 kokoro_python=str(python), kokoro_voice=str(emma)))
            with patch('live_voice.os.cpu_count', return_value=4):
                self.assertEqual(voice_backend(root, True)[1][-1], str(george))
                self.assertEqual(voice_backend(root, True, 'natural')[1][-1], str(george))
                self.assertEqual(voice_backend(root, False, 'natural')[1][-1], str(emma))
                fable = root/'bm_fable.bin'
                fable.touch()
                self.assertEqual(voice_backend(root, True, 'natural')[1][-1], str(fable))
                self.assertEqual(voice_backend(root, True, 'bm_george')[1][-1], str(george))
                fable.unlink()
                self.assertIn(voice_backend(root, True, 'fast')[0], ('sapi', 'system'))
                emma.unlink()
                self.assertEqual(voice_backend(root, True)[1][-1], str(george))
                george.unlink()
                emma.touch()
                self.assertIn(voice_backend(root, True)[0], ('sapi', 'system'))

    def test_real_videos_decode_and_gestures_play_in_order(self):
        from person_stage import PersonStage
        from person_video import actions_for, LIBRARY
        import json, time
        stage = PersonStage(tempfile.gettempdir(),motion=False)
        stage.set_live(False)  # Explicitly exercise the fallback video deck.
        self.addCleanup(stage.close)
        for key in ('idle','wave','one','dance','happy','sad','angry','mardy','thinking','clarify','speaking','hello','goodbye','nod'):
            self.assertTrue(stage.deck.available(key),key)
            meta=json.loads((LIBRARY/(key+'.json')).read_text())
            self.assertEqual(len(meta['frames']),250,key)
            self.assertEqual(len(meta['keys']),8,key)
            self.assertGreater(sum(m is not None for m in meta['frames']),220,key)
            self.assertFalse(stage._bank(key)[0][1].isNull(),key)
        self.assertEqual(actions_for('Could you wave then hold up one finger and dance?'),['wave','one','dance'])
        self.assertEqual(actions_for('Goodbye, Zero!'),['goodbye'])
        self.assertEqual(actions_for('What does dance mean?'),[])
        stage.show()
        self.app.processEvents()
        self.assertFalse(stage.timer.isActive())
        stage.set_motion(True)
        self.assertTrue(stage.timer.isActive())
        def wait_for(predicate,timeout=8):
            deadline=time.monotonic()+timeout
            while not predicate() and time.monotonic()<deadline:
                QTest.qWait(20)
            self.assertTrue(predicate())
        wait_for(lambda: stage.deck.idle.msec>140)
        initial=stage.deck.idle.image
        self.assertEqual((initial.width(),initial.height()),(1056,792))
        QTest.qWait(280)
        self.assertNotEqual(initial,stage.deck.idle.image)
        self.assertEqual(stage.perform(['wave','one']),['wave','one'])
        player = stage.deck.performance.player
        wait_for(lambda: stage.deck.current.key=='wave' and stage.deck.performance.fresh
                 and player.isSeekable() and player.duration() > 0)
        # Verify the whole gesture, including the actual end-of-media
        # event. Seeking to the last few frames can race decoder startup.
        wait_for(lambda: stage.deck.current.key=='one',timeout=15)
        wait_for(lambda: stage.deck.performance.fresh and stage.deck.performance.msec<4000)
        self.assertFalse(stage.deck.current.image.isNull())
        changes = []
        stage.deck.changed.connect(lambda: changes.append(stage.deck.current is stage.deck.idle))
        for key in ('sad', 'sad', 'happy', 'dance'):
            frame = stage.deck.current.image
            self.assertEqual(stage.perform([key]), [key])
            self.assertIs(stage.deck.current, stage.deck.performance)
            if not stage.deck.current.fresh:
                self.assertEqual(stage.deck.current.image, frame)
                self.assertIsNone(stage.deck.face_matrix())
            wait_for(lambda: stage.deck.performance.fresh and stage.deck.performance.msec > 80)
        self.assertTrue(changes)
        self.assertNotIn(True, changes)
        stage.interrupt()
        self.assertIs(stage.deck.current, stage.deck.idle)
        stage.status('speaking','Speaking')
        self.assertFalse(stage.deck.performance.key)
        from person_audio import SpeechTrack
        stage.playback(SpeechTrack((('wide', .6),) * 20, .04))
        self.assertTrue(stage.film.path)
        self.assertEqual(stage.film.picture(time.monotonic()).width(),1056)
        stage.set_low_power(True)
        self.assertEqual(stage.film.picture(time.monotonic()).width(),960)
        self.assertFalse(stage.deck.portrait)
        stage.set_low_power(False)
        self.assertTrue(stage.deck.portrait)
        self.assertFalse(stage.deck.performance.key)
        stage.status('waiting_audio','Preparing speech…')
        stage.playback(None)
        self.assertIs(stage.deck.current,stage.deck.idle)
        stage.hide()
        self.assertFalse(stage.timer.isActive())

    def test_expression_across_tokens_and_plain_brackets_are_preserved(self):
        from ai_person import Direction, requested_mood
        cue = Direction()
        self.assertEqual(cue.feed(' ['),(None,''))
        self.assertEqual(cue.feed('mar'),(None,''))
        self.assertEqual(cue.feed('dy] Oh,'),('mardy','Oh,'))
        self.assertEqual(cue.feed(' really?'),(None,' really?'))
        self.assertEqual(Direction().feed('[York]'),(None,'[York]'))
        variant = Direction()
        self.assertEqual(variant.feed('[look ma'), (None, ''))
        self.assertEqual(variant.feed('rdy] Hello'), ('mardy', 'Hello'))
        gesture = Direction()
        self.assertEqual(gesture.feed('[wa'),(None,''))
        self.assertEqual(gesture.feed('ve] Hello!'),('wave','Hello!'))
        from ai_person import person_prompt
        self.assertIn('male AI person',person_prompt())
        self.assertEqual(requested_mood('Can you give me a really sad face?'),'sad')
        self.assertIsNone(requested_mood('My friend is angry.'))

    def test_import_respects_media_drive_and_keeps_earlier_clips(self):
        import hashlib, json
        from person_video import LIBRARY, import_clip, imported
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            state=root/'profile'
            media=state/'media'/'models.json'
            media.parent.mkdir(parents=True)
            media.write_text(json.dumps({'directory':str(root/'selected')}))
            old_name=hashlib.sha256(b'previous').hexdigest()+'.mp4'
            previous=state/'ai-person'/'clips'/old_name
            previous.parent.mkdir(parents=True)
            previous.write_bytes(b'previous')
            (previous.parent.parent/'clips.json').write_text(json.dumps({'wave':old_name}))
            clip=import_clip(state,'one',LIBRARY/'one.mp4')
            self.assertEqual(clip.parent,(root/'selected'/'person-clips').resolve())
            self.assertEqual(imported(state),{'wave':previous,'one':clip})
            media.write_text(json.dumps({'directory':str(root/'new-drive')}))
            self.assertEqual(imported(state)['one'],clip)

    def test_auto_model_checks_hardware_and_usable_inventory(self):
        from ai_person import pick_model
        from model_library import DEFAULT_LOCAL_MODEL as small, QWEN_LOCAL_MODEL as large
        records = [dict(name=n,size=s) for n,s in [('nomic-embed-text',1),('model-cloud',2),(small,1_100_000_000),(large,23_000_000_000)]]
        self.assertEqual(pick_model('auto',records,{'gpus':[{'vram_bytes':8*1024**3}]},{}),small)
        self.assertEqual(pick_model('auto',records,{'gpus':[{'vram_bytes':32*1024**3}]},{}),large)
        self.assertEqual(pick_model(large,records,{},{}),large)
        medium = 'qwen3.5:9b'
        installed = records+[dict(name=medium,size=6_600_000_000)]
        self.assertEqual(pick_model('auto',installed,{'gpus':[{'vram_bytes':8*1024**3}]},{}),medium)
        self.assertEqual(pick_model('auto',installed,{'gpus':[{'vram_bytes':4*1024**3}]},{}),small)
        self.assertEqual(pick_model('auto',records[:2],{},{}),small)
        from qwen4_runtime import QWEN4_MODEL
        self.assertEqual(pick_model('auto',records,{'gpus':[{'vram_bytes':32*1024**3}]},{},qwen4_ready=True),QWEN4_MODEL)
        self.assertEqual(pick_model('auto',records,{'gpus':[{'vram_bytes':8*1024**3}]},{},qwen4_ready=True),small)
        self.assertEqual(pick_model(QWEN4_MODEL,records,{},{}),QWEN4_MODEL)

    def test_qwen4_person_uses_only_the_private_native_profile(self):
        from ai_person import reply
        from providers import ProviderProfile
        from qwen4_runtime import QWEN4_MODEL
        import threading
        from unittest.mock import Mock,patch
        profile=ProviderProfile('Local Qwen4','http://127.0.0.1:50321/v1',QWEN4_MODEL)
        native=Mock(return_value=(profile,{}))
        output=[]
        events=[{'message':{'content':'Hello.'},'done':True}]
        with patch('provider_stream.stream_provider',return_value=iter(events)) as stream, patch('agent_core.set_active_provider') as global_provider, patch('routing.ensure_local_model') as pull:
            reply(Path('.'),[{'role':'user','content':'Please wave'}],QWEN4_MODEL,threading.Event(),
                  lambda event,value:output.append((event,value)),native_profile=native,native_ready=True,
                  performance_note='The video player accepted a wave.')
        self.assertIs(stream.call_args.args[0],profile)
        self.assertIn('accepted a wave',stream.call_args.args[1]['messages'][0]['content'])
        self.assertIn(('delta','Hello.'),output)
        global_provider.assert_not_called()
        pull.assert_not_called()

    def test_person_withholds_an_echo_before_speaking(self):
        from ai_person import _EchoGuard
        result=[]
        question='What did the builder ask me?'
        guard=_EchoGuard(question,lambda k,v:result.append((k,v)))
        for chunk in ('[sad]',' What',' did the builder',' ask me?'):
            guard('delta',chunk)
        guard('message',{'content':'[sad] '+question})
        self.assertTrue(guard.echo)
        self.assertEqual(result,[])
        guard=_EchoGuard(question,lambda k,v:result.append((k,v)))
        guard('delta','What')
        guard('delta',' a good question.')
        self.assertEqual(result,[('delta','What a good question.')])

    def test_call_guard_blocks_last_answer_before_speech_and_allows_new_content(self):
        from ai_person import _EchoGuard, _call_context
        previous = 'I am Zero, the AI person in TalkToAi Code.'
        question = 'Give me an example about a bicycle.'
        output = []
        deliver = lambda k,v: output.append((k,v))
        guard = _EchoGuard(question, deliver, [previous])
        for chunk in ('[nod]', ' I am Zero,', ' the AI person in ', 'TalkToAi Code!'):
            guard('delta', chunk)
        guard('message', {'content': previous})
        self.assertTrue(guard.echo)
        self.assertEqual(output, [])
        guard = _EchoGuard(question, deliver, [previous])
        guard('delta', 'I am ')
        self.assertFalse(output)
        guard('delta', 'testing whether the bicycle stays red.')
        self.assertEqual(output, [('delta','I am testing whether the bicycle stays red.')])
        guard = _EchoGuard('Could you repeat that?', deliver, [previous])
        guard('delta', previous)
        self.assertEqual(output[-1], ('delta',previous))
        history = [{'role':'user','content':'Who are you?'},{'role':'assistant','content':previous},
                   {'role':'user','content':'What else?'},{'role':'assistant','content':previous},
                   {'role':'assistant','content':'I am Zero','interrupted':True},{'role':'user','content':question}]
        self.assertEqual(_call_context(history), [history[0],history[1],history[2],history[-1]])
        self.assertEqual(len(history),6)

    def test_repeating_model_is_retried_once_with_caller_context_and_no_old_answer(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import patch
        old = 'I am Zero, the AI person in this application.'
        history = [{'role':'user','content':'My bicycle is red.'},{'role':'assistant','content':old},
                   {'role':'user','content':'What colour did I pick?'}]
        output, payloads = [], []
        def stream(url, payload, stop, **kwargs):
            payloads.append(payload)
            answer = old if len(payloads)==1 else 'You picked red for the bicycle.'
            for word in answer.split():
                yield {'message':{'content':word+' '}}
            yield {'done':True,'done_reason':'stop'}
        with patch('ai_person.installed_choice',return_value=('fixture',True,{})), patch('agent_core.stream_chat',side_effect=stream):
            reply(Path('.'),history,'fixture',Event(),lambda k,v:output.append((k,v)))
        self.assertEqual(len(payloads),2)
        self.assertNotIn(old,str(payloads[1]['messages']))
        self.assertIn('My bicycle is red.',str(payloads[1]['messages']))
        self.assertIn('What colour did I pick?',str(payloads[1]['messages']))
        self.assertIn('\n\nCurrent question:\nWhat colour did I pick?',payloads[1]['messages'][-1]['content'])
        self.assertEqual(''.join(v for k,v in output if k=='delta').strip(),'You picked red for the bicycle.')
        self.assertEqual(len([k for k,_ in output if k=='message']),1)
        self.assertLessEqual(payloads[0]['options']['num_predict'],224)

    def test_call_withholds_both_attempts_if_the_model_keeps_repeating(self):
        from threading import Event
        from unittest.mock import patch
        from ai_person import reply

        repeated = 'I am Zero in this application.'
        history = [{'role':'assistant','content':repeated}, {'role':'user','content':'How would you design that experiment?'}]
        output = []
        def stream(*args, **kwargs):
            yield {'message':{'content':repeated}}
            yield {'done':True, 'done_reason':'stop'}
        with patch('ai_person.installed_choice', return_value=('fixture',True,{})), patch('agent_core.stream_chat', side_effect=stream) as generate:
            with self.assertRaisesRegex(ValueError, 'same answer again'):
                reply(Path('.'), history, 'fixture', Event(), lambda k,v:output.append((k,v)))
        self.assertEqual(generate.call_count, 2)
        self.assertFalse(any(kind in ('delta','message') for kind,_ in output))

    def test_requested_depth_keeps_a_larger_call_response_budget(self):
        from threading import Event
        from unittest.mock import patch
        from ai_person import reply

        budgets = []
        def stream(url, payload, stop, **kwargs):
            budgets.append(payload['options']['num_predict'])
            yield {'message':{'content':'Here is an example.'}}
            yield {'done':True, 'done_reason':'stop'}
        with patch('ai_person.installed_choice', return_value=('fixture',True,{})), patch('agent_core.stream_chat',side_effect=stream):
            for question in ('How does that work?', 'Explain in detail how that works.'):
                reply(Path('.'), [{'role':'user','content':question}], 'fixture', Event(), lambda *_:None)
        self.assertLessEqual(budgets[0], 224)
        self.assertGreater(budgets[1], budgets[0])

    def test_call_cancel_during_warmup_never_starts_generation(self):
        from threading import Event
        from unittest.mock import Mock, patch
        from ai_person import reply

        stop, warming = Event(), Mock()
        warming.is_set.return_value = False
        def cancel_during_wait(timeout):
            stop.set()
            return False
        warming.wait.side_effect = cancel_during_wait
        with patch('ai_person.installed_choice', return_value=('fixture',True,{})), patch('agent_core.stream_chat') as generate:
            reply(Path('.'), [{'role':'user','content':'Why do leaves turn yellow?'}], 'fixture', stop,
                  lambda *_:None, warm_done=warming)
        warming.wait.assert_called_once()
        generate.assert_not_called()

    def test_call_tool_request_runs_an_observed_device_check(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import patch
        output=[]
        with patch('hardware_probe.cached',return_value={'cpu_physical':4,'ram_bytes':16*1024**3}), patch('ai_person.installed_choice') as choose:
            reply(Path('.'),[{'role':'user','content':'So try some tools or something, explore a little bit.'}],
                  'auto',Event(),lambda k,v:output.append((k,v)))
        choose.assert_not_called()
        self.assertIn('4 processor cores',output[-1][1]['content'])
        self.assertIn('local clock',output[-1][1]['content'])

    def test_caller_reporting_a_loop_recovers_the_missed_tool_request(self):
        from ai_person import reply
        from threading import Event
        from unittest.mock import patch
        repeated = 'I am Zero, the AI person in this application.'
        history=[{'role':'user','content':'Who are you?'},{'role':'assistant','content':repeated},
                 {'role':'user','content':'So try some tools or something, explore a little bit.'},
                 {'role':'assistant','content':repeated},{'role':'user','content':'You keep repeating the same thing again and again how you broken.'}]
        events=[]
        with patch('ai_person._device_demo',return_value='I checked the local clock.') as tool, patch('ai_person.installed_choice') as model:
            reply(Path('.'),history,'auto',Event(),lambda k,v:events.append((k,v)))
        tool.assert_called_once()
        model.assert_not_called()
        self.assertEqual(events[-1][1]['content'],'I checked the local clock.')
        self.assertTrue(history[-1]['content'].startswith('You keep repeating'))

    def test_exact_recall_quotes_the_caller_and_keeps_speakers_straight(self):
        import threading
        from ai_person import reply
        from unittest.mock import Mock,patch
        say=Mock()
        history=[{'role':'user','content':'Tell me about the rain.'},{'role':'assistant','content':'It waters the garden.'},
                 {'role':'user','content':'Please hold up one finger and tell me in one short sentence what I just asked about.'}]
        with patch('ai_person.installed_choice') as lookup:
            reply(Path('.'),history,'auto',threading.Event(),say)
        lookup.assert_not_called()
        say.assert_called_once_with('message',{'role':'assistant','content':'You asked, “Tell me about the rain.”'})

    def test_session_survives_close_and_late_tokens_do_not_return(self):
        from ai_person import PersonPage
        with tempfile.TemporaryDirectory() as directory:
            page = PersonPage(directory)
            self.addCleanup(page.close)
            page.history = [{'role':'user','content':'Remember the amber temple'}]
            page._event(page.serial,'delta','[sad] I remember.')
            stale = page.serial
            page.leave()
            page._event(stale,'delta',' This was cancelled.')
            page._event(stale,'finished',None)
            other = PersonPage(directory)
            self.addCleanup(other.close)
            self.assertEqual(other.history[-1],{'role':'assistant','content':'I remember.','interrupted':True})
            self.assertEqual(other.history[0]['content'],'Remember the amber temple')
            other.new_chat()
            self.assertFalse(other.history)
            self.assertEqual(len(list(other.file.parent.glob('conversation-*.json'))),1)

    def test_gate_packet_boundaries_and_silence_do_not_create_turns(self):
        from person_audio import TurnGate
        import struct
        gate=TurnGate(16000,1,'Int16')
        quiet=bytes(gate.frame_bytes)
        voice=struct.pack('<hh',11000,-11000)*(gate.frame_bytes//4)
        gate.feed(quiet*3000)
        self.assertFalse(gate.started)
        self.assertLessEqual(len(gate.lead),15)
        raw = voice*18+quiet*70
        for offset in range(0,len(raw),499):
            gate.feed(raw[offset:offset+499])
        self.assertTrue(gate.started and gate.complete)
        self.assertIn(voice*18,gate.samples)
        self.assertLess(len(gate.samples),len(raw))
        soft = TurnGate(16000, 1, 'Int16')
        soft.feed(quiet * 50)
        soft.feed(struct.pack('<hh', 128, -128) * (soft.frame_bytes//4) * 18)
        soft.feed(quiet * 50)
        self.assertTrue(soft.started and soft.complete)

    def test_speech_track_follows_audio_pauses(self):
        import math, struct, wave
        from person_audio import SpeechTrack, pcm_stats
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'spoken.wav'
            tone=b''.join(struct.pack('<h',int(14200*math.sin(i*.12))) for i in range(3200))
            with wave.open(str(path),'wb') as out:
                out.setparams((1,2,16000,0,'NONE','PCM'))
                out.writeframes(bytes(6400)+tone+bytes(6400))
            native=pcm_stats(tone,'Int16',1,16000)
            with patch('person_audio.native_analyser', return_value=None):
                fallback=pcm_stats(tone,'Int16',1,16000)
            self.assertAlmostEqual(native[0],fallback[0])
            self.assertAlmostEqual(native[1],fallback[1])
            track=SpeechTrack.from_wav(path,'wow')
            self.assertEqual(track.pose(.1),('rest',0))
            self.assertGreater(track.pose(.28)[1],.5)
            self.assertEqual(track.pose(.55),('rest',0))


class PerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_take_is_complete_and_wrist_stays_with_moving_arm(self):
        positions = []
        for k in range(FIRST,LAST+1):
            image,(x,y,angle,scale) = _decode(k)
            self.assertFalse(image.isNull())
            self.assertTrue(0 < x < 300 and 300 < y < 850)
            if positions:
                px,py=positions[-1]
                self.assertLess(abs(x-px),60)
                self.assertLess(abs(y-py),110)
            positions.append((x,y))
        self.assertGreater(positions[0][1]-min(y for x,y in positions),180)
        self.assertGreater(positions[-1][1]-min(y for x,y in positions),290)

    def test_mirror_entire_take_and_keep_face_and_sleeves_intact(self):
        for k in (56,71,102,121):
            filmed,_=_decode(k)
            left=render(Sample(k,4,None,1),'zero')
            right=render(Sample(k,None,4,1),'zero')
            self.assertEqual(left,right.mirrored(True,False))
            two=render(Sample(k,2,4,1),'zero')
            self.assertNotEqual(two,right)
            # The leading sleeve must be the recorded one even with both hands.
            self.assertEqual(filmed.copy(0,620,270,180),two.copy(0,620,270,180))
            self.assertEqual(filmed.copy(420,20,240,355),two.copy(420,20,240,355))
            self.assertNotEqual(two,render(Sample(k,4,2,1),'zero'))

    def test_gesture_track_uses_elapsed_time_through_switches_and_counts(self):
        steps=[Hands(None,1),Hands(None,2),Hands(5),Hands(),Hands(2,4)]
        self.assertEqual(sample(steps,0).opacity,0)
        self.assertGreater(sample(steps,BEAT+.1).frame,sample(steps,BEAT-.1).frame)
        self.assertAlmostEqual(sample(steps,BEAT+.23).right,1.5)
        self.assertIsNone(sample(steps,BEAT*2+.1).right)
        self.assertIsNone(sample(steps,BEAT*3+.1))
        self.assertEqual(sample(steps,BEAT*4+1).left,2)
        self.assertIsNone(sample(steps,BEAT*len(steps)+LIFT))
        sequence=[Hands(None,n) for n in range(1,6)]
        for i in range(280):
            take=sample(sequence,i/25)
            if take:
                self.assertIn(take.frame,range(FIRST,LAST+1))

    def test_shortcuts_require_an_entire_direction(self):
        self.assertEqual(local_performance('Could you wave, then hold up one finger and dance?'),('wave','one','dance'))
        self.assertEqual(local_performance('Show me a dance.'),('dance',))
        for text in ('Why dance?', 'Wave and explain my code','Nod if you agree',
                     'Show one finger and tell me why', 'Do nothing', 'wave, '*7+'nod'):
            self.assertFalse(local_performance(text))

    def test_local_body_gestures_yield_to_stop_and_new_requests(self):
        from ai_person import PersonPage
        with tempfile.TemporaryDirectory() as folder, patch('ai_person.reply') as model:
            page=PersonPage(folder,motion=True)
            try:
                page.show()
                self.app.processEvents()
                page.submit('Wave then hold up one finger and dance')
                self.assertEqual(page.stage.deck.performance.key,'wave')
                self.assertEqual(list(page.stage.deck.upcoming),['one','dance'])
                page.submit('Stop Zero')
                self.assertFalse(page.stage.priority)
                self.assertFalse(page.stage.deck.upcoming)
                page.submit('Show 2 fingers on your right hand and 4 on your left')
                page.stage.hand_started=time.monotonic()-1
                page.stage.grab()
                self.assertFalse(page.stage.gestures.image.isNull())
                page.submit('Hands down')
                self.assertFalse(page.stage.hand_steps)
                page.stage.status('listening','Listening')
                page.stage.input_level(.04)
                self.assertTrue(any(page.stage.input_levels))
                page.stage.status('muted','Muted')
                self.assertFalse(any(page.stage.input_levels))
                model.assert_not_called()
            finally:
                page.close()


class HandInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def page(self):
        home=TemporaryDirectory()
        self.addCleanup(home.cleanup)
        page=ai_person.PersonPage(home.name,motion=True)
        self.addCleanup(page.close)
        page.resize(1152,768)
        page.show()
        self.app.processEvents()
        return page

    def test_spoken_pair_matrix_and_independent_sides(self):
        from hand_actions import hand_sequence
        names='zero one two three four five'.split()
        for a in range(6):
            for b in range(6):
                a_name=names[a]+(' finger' if a==1 else ' fingers')
                b_name=names[b]+(' finger' if b==1 else ' fingers')
                for text in (f'Hold up {a_name} on one hand and {b_name} on the other',
                             f'Show {a} fingers with one hand, {b} with the other one',
                             f'Yes, showing your fingers, {a_name} and {b_name} if you can do it. Right hand, left hand.',
                             f'Left hand {b_name}, right hand {a_name}',
                             f'Please show {b} on the left and {a} on the right',
                             f'Can you raise {a_name} on your right hand and {b_name} on your left at the same time?'):
                    self.assertEqual(hand_sequence(text,Hands(4)),(Hands(b,a),),text)
        self.assertEqual(hand_sequence('Hold up three fingers on each hand'),(Hands(3,3),))
        self.assertEqual(hand_sequence('Show one finger, you showed nothing before'),(Hands(None,1),))
        self.assertEqual(hand_sequence('So one finger you showed nothing before'),(Hands(None,1),))
        self.assertEqual(hand_sequence('Show two fingers on one hand then three on the other'),
                         (Hands(None,2),Hands(3)))
        self.assertEqual(hand_sequence('Can you give me a peace sign?'),(Hands(None,2),))
        self.assertEqual(hand_sequence('Show 3 fingers, no actually 4'),(Hands(None,4),))

    def test_gestures_do_not_swallow_negations_questions_or_tasks(self):
        from hand_actions import hand_sequence,hand_clarification,mixed_gesture,missed_gesture,last_missed_pose
        for text in ('Do not show two fingers on one hand and three on the other',
                     'How many fingers am I holding up on each hand?',
                     'Write a script to show 3 fingers on one hand and 1 on the other',
                     'Show two fingers then delete my project', 'Explain two fingers on each hand',
                     'Tell me why you did not do anything',
                     'Can you show me your hand tracking code?',
                     'Show me two examples of right and left handed people'):
            self.assertFalse(hand_sequence(text,Hands(2,1)),text)
            self.assertFalse(hand_clarification(text),text)
            self.assertFalse(missed_gesture(text),text)
            self.assertFalse(mixed_gesture(text),text)
        for text in ('Show 6 fingers with one hand','Show eleven fingers','Hold up three fingers and seven on the other hand'):
            self.assertFalse(hand_sequence(text),text)
            self.assertTrue(hand_clarification(text),text)
        history=[dict(role='user',content='Show 4 fingers on one hand and 2 on the other'),
                 dict(role='assistant',content='I am showing five fingers.')]
        self.assertEqual(last_missed_pose(history),Hands(2,4))
        history.append(dict(role='user',content='Read the latest news instead'))
        self.assertIsNone(last_missed_pose(history))

    def test_display_receipts_require_real_visible_frames_and_ignore_late_updates(self):
        page=self.page()
        stage=page.stage
        with patch('ai_person.reply') as model:
            page.submit('Hold up two fingers on one hand and three on the other.')
            self.assertIn('Hand request',page.history[-1]['content'])
            old=stage.hand_serial
            stage.hand_started=time.monotonic()-1
            with patch.object(stage.gestures,'paint',return_value=False):
                stage.grab()
                self.assertIsNone(stage.presented_hand)
            stage.grab()
            page.submit('Show four fingers on your left hand')
            page._hand_presented(old,Hands(3,2))
            self.assertNotIn('Displayed',page.history[-1]['content'])
            stage.hand_started=time.monotonic()-1
            stage.grab()
            self.app.processEvents()
            self.assertIn('Displayed',page.history[-1]['content'])
            self.assertEqual(page.shown_hands,Hands(4))
            page.submit('You did not do anything.')
            self.assertTrue(stage.keep_pose)
            self.assertTrue(page.hand_picker.isVisible())
            stage.hand_started=time.monotonic()-100
            stage.grab()
            self.assertEqual(stage.presented_hand,Hands(4))
            page.submit('Hands down')
            self.assertFalse(stage.hand_steps)
            self.assertIsNone(stage.presented_hand)
            self.assertFalse(page.call_control('You did not do anything'))
            model.assert_not_called()

    def test_picker_routes_every_pair_and_lower_without_model(self):
        page=self.page()
        picker=page.hand_picker
        with patch('ai_person.reply') as model:
            page.submit('Show six fingers on one hand')
            self.assertTrue(picker.isVisible())
            self.assertFalse(page.stage.hand_steps)
            self.assertIn('Each hand',page.history[-1]['content'])
            for a in (None,0,1,2,3,4,5):
                for b in (None,0,1,2,3,4,5):
                    pose=Hands(a,b)
                    picker.set_pose(pose)
                    picker.show_button.click()
                    self.assertEqual(page.stage.hand_steps,() if pose==Hands() else (pose,))
            picker.set_pose(Hands(1,4))
            picker._swap()
            picker.keep.setChecked(False)
            picker.show_button.click()
            self.assertEqual(page.stage.hand_steps,(Hands(4,1),))
            self.assertFalse(page.stage.keep_pose)
            page.motion.setChecked(False)
            picker.show_button.click()
            self.assertIn('Motion',page.history[-1]['content'])
            self.assertFalse(page.stage.hand_steps)
            model.assert_not_called()

    def test_gesture_reaches_both_renderers_and_has_a_missing_asset_fallback(self):
        page=self.page()
        stage=page.stage
        with patch('ai_person.reply') as model:
            for procedural,low_power in ((False,False),(True,False),(False,True),(True,True)):
                stage.set_procedural(procedural)
                stage.set_low_power(low_power)
                page.submit('Put three fingers up on the left hand and one on the right hand')
                stage.hand_started=time.monotonic()-1.1
                self.assertFalse(stage.grab().isNull())
                self.assertEqual(stage.presented_hand,Hands(3,1))
                page.submit('Stop Zero')
                self.assertFalse(stage.hand_steps)
            stage.set_procedural(False)
            with patch('gesture_performance.render',side_effect=OSError('unavailable')):
                stage.gestures.last=None
                page.submit('Hold up 2 fingers on each hand')
                stage.hand_started=time.monotonic()-1
                stage.grab()
                self.assertIsNone(stage.gestures.image)
                self.assertEqual(stage.presented_hand,Hands(2,2))
            model.assert_not_called()

    def test_spoken_count_only_when_invited_and_mixed_turn_keeps_gesture(self):
        from hand_actions import offered_count,invites_demo
        from threading import Event
        self.assertTrue(invites_demo('Hey Zero, do some cool stuff, say something'))
        self.assertFalse(invites_demo('Why can people count down from ten on their fingers?'))
        self.assertFalse(offered_count("I can't count down from ten on my fingers."))
        page=self.page()
        page.invited_demo=True
        page.take(None,'Shall we count down from ten on my ')
        self.assertFalse(page.stage.hand_steps)
        page.take(None,'fingers?')
        self.assertEqual(len(page.stage.hand_steps),11)
        self.assertEqual(page.stage.hand_steps[0],Hands(5,5))
        self.assertEqual(page.stage.hand_steps[-1],Hands(None,0))
        page.submit('Hands down')
        page.take(None,'Count down from ten on my fingers?')
        self.assertFalse(page.stage.hand_steps)
        started=Event()
        def answer(state,history,choice,stop,emit,**kwargs):
            emit('delta','[happy] Rain is falling.')
            started.set()
        with patch('ai_person.reply',side_effect=answer):
            page.submit('Show two fingers on one hand and three on the other and tell me a story')
            self.assertTrue(started.wait(3))
            deadline=time.monotonic()+3
            while page.stop_event is not None and time.monotonic()<deadline:
                QTest.qWait(15)
            self.assertIsNone(page.stop_event)
            self.assertEqual(page.stage.hand_steps,(Hands(3,2),))
            self.assertEqual(page.history[-1]['content'],'Rain is falling.')

    def test_frozen_app_hand_acceptance(self):
        from release_checks import _check_hand_video
        self.assertTrue(_check_hand_video())

    def test_delayed_paints_never_skip_the_requested_number(self):
        page=self.page()
        stage=page.stage
        page.submit('Count to five on your fingers')
        with patch.object(stage,'_paint_video',wraps=stage._paint_video) as background:
            for n in range(1,6):
                # Simulate a busy UI thread waking after several intervals.
                stage.hand_started-=10
                stage.grab()
                self.assertEqual(stage.presented_hand,Hands(None,n))
            background.assert_not_called()
        stage.hand_started-=10
        stage.grab()
        self.assertFalse(stage.hand_steps)
        self.assertIsNone(stage.presented_hand)

    def test_switch_during_a_stall_uses_only_the_visible_count(self):
        page=self.page()
        stage=page.stage
        for painted in (0,1,2):
            page.submit('Count to ten on your fingers')
            for number in range(1,painted+1):
                stage.hand_started=time.monotonic()-(number-1)*BEAT-1
                stage.grab()
                self.assertEqual(stage.presented_hand,Hands(None,number))
            # No repaint in the next 12 seconds. A follow-up must not
            # extrapolate from elapsed time, even before the first lift.
            stage.hand_started-=12
            page.submit('Switch hands')
            expected=Hands(max(1,painted))
            self.assertEqual(stage.hand_steps,(expected,))
            stage.hand_started=time.monotonic()-1.1
            stage.grab()
            self.assertEqual(stage.presented_hand,expected)
        page.submit('Show four fingers on the right hand then one on the left hand')
        self.assertEqual(stage.hand_steps,(Hands(None,4),Hands(1)))
        page.submit('Switch hands')
        self.assertEqual(stage.hand_steps,(Hands(4),))
        for direction,expected in (('left then right',Hands(None,4)),('right then left',Hands(4))):
            page.submit('Hold up '+direction+' arm')
            self.assertEqual(len(stage.hand_steps),2)
            page.submit('Now four')
            self.assertEqual(stage.hand_steps,(expected,))
            page.submit('Hold up '+direction+' arm')
            stage.hand_started=time.monotonic()-1
            stage.grab()
            page.submit('Now four')
            self.assertEqual(stage.hand_steps,(Hands(expected.right,expected.left),))

    def test_interruption_does_not_let_a_stale_reply_reclaim_the_hands(self):
        page=self.page()
        with patch.object(page.voice,'listen'),patch('ai_person.reply') as model:
            page.voice.active=True
            page.voice.muted=True
            page.voice.begin_reply()
            old=page.serial
            page.submit('Two fingers on one hand and three on the other hand')
            page._event(old,'delta','[one] Earlier response')
            self.assertEqual(page.stage.hand_steps,(Hands(3,2),))
            self.assertFalse(page.voice.responding)
            self.assertNotIn('Earlier response',page.part)
            page.submit('Hands down')
            page.voice.active=False
            model.assert_not_called()


class SpeechMotionTests(unittest.TestCase):
    def test_camera_carries_on_through_buffering_without_holding_a_vowel(self):
        film=RecordedSpeech(LIBRARY.parent/'zero-avatar')
        film.portrait=True
        track=SpeechTrack((('wide',1.),)*10,.04)
        film.playback(track,0.)
        try:
            self.assertEqual(len(film.path),10)
            self.assertGreater(film._tick(.64),film._tick(.44))
            self.assertNotEqual(film._position(11)[0],film._position(16)[0])
            if film.motion:
                self.assertLess(film._position(10)[2][0],film._position(12)[2][0])
                self.assertEqual(film._position(16)[2][0],1.)
            self.assertFalse(film.picture(.64).isNull())
            self.assertLessEqual(len(film.ahead),3)
            self.assertEqual(film._tick(30),film._tick(1.5))
            phase=film.last_phase
            film.playback(track,.66)
            self.assertEqual(film.first_frame,(phase+1)%(2*len(film.openness)-2))
        finally:
            film.playback(None,.8)
        self.assertFalse(film.ahead)

    def test_measured_opening_travel_is_bounded_between_vowels_and_stops(self):
        from speech_motion import cues, movement, PRESS
        from speech_shapes import MEASUREMENTS
        phones=cues([['a',0,180],['m',180,245],['a',245,410]],.48)
        track=SpeechTrack((('wide',1.),)*12,.04,(1.,)*12,phones=phones)
        rows=movement(track)
        self.assertTrue(any(row[PRESS]==1 for row in rows))
        gaps=[sum(w*m[-3] for w,m in zip(row,MEASUREMENTS)) for row in rows]
        self.assertLessEqual(max(abs(a-b) for a,b in zip(gaps,gaps[1:])),6.21)

    def test_long_replies_keep_camera_continuity_across_phrase_boundaries(self):
        film=RecordedSpeech(LIBRARY.parent/'zero-avatar')
        film.portrait=True
        track=SpeechTrack((('wide',.9),)*20,.04)
        film.playback(track,0.)
        film.first_frame=247
        self.assertEqual([film._position(i)[0] for i in range(6)],[247,248,249,248,247,246])
        film.picture(.161)
        self.assertTrue(film.presented(.18))
        self.assertFalse(film.presented(.205))
        film.playback(None,.2)
        film.playback(track,.29)
        self.assertEqual(film._position(0)[0],246)
        film.playback(None,.4)

    def test_sound_timing_and_windows_clock(self):
        from speech_motion import cues, PRESS, EE, REST, FV, OO, TH
        self.assertEqual(cues([['p',0,40],['ˈ',40,60],['i',60,140],['ː',140,160]],.16),
                         ((PRESS,0,40),(EE,40,160)))
        self.assertEqual(cues([['#21',0,50],['#18',50,80],['#7',80,160],['#17',160,220]],.22,22050),
                         ((PRESS,0,50),(FV,50,80),(OO,80,160),(TH,160,220)))
        # Real SAPI desktop output with 16 kHz positions on a 22.05 kHz WAV.
        self.assertEqual(cues([['#21',137,217],['#0',2521,3271]],2.579,22050),
                         ((PRESS,99,179),(REST,1829,2579)))
        for bad in (None,42,'bad',[],['s'],['b',0,-1],['#25',30,40],['a',0,700],
                    ['b',True,50],['u',2,50],['#1',3,2],['#3',0,float('inf')]):
            self.assertEqual(cues([['b',5,20],bad],.25),())

    def test_short_stops_seal_without_snapping_the_jaw(self):
        from speech_motion import cues, movement, PRESS, REST, OO
        from speech_surface import jaw_path
        phones=cues([['a',0,155],['b',155,180],['u',180,330],['p',330,372],['a',372,500]],.64)
        levels=(1.,)*12+(0.,)*4
        track=SpeechTrack((('wide',1.),)*16,.04,levels,phones=phones)
        rows=movement(track)
        for row in rows:
            self.assertEqual(len(row),16)
            self.assertGreaterEqual(min(row),0.)
            self.assertAlmostEqual(sum(row),1.)
        self.assertEqual(rows[3][PRESS],1.)
        self.assertEqual(rows[7][PRESS],1.)
        self.assertGreater(rows[5][OO],.7)
        self.assertEqual(rows[-1][REST],1.)
        jaw=jaw_path(rows)
        self.assertGreater(jaw[3],1.)
        self.assertLess(max(abs(a-b) for a,b in zip(jaw,jaw[1:])),8.1)
        self.assertEqual(movement(SpeechTrack((),.04)),())

    def test_voice_track_carries_measured_cues_into_both_cameras(self):
        from recorded_speech import prepare_film_track
        from speech_motion import PRESS
        from array import array
        import wave
        with TemporaryDirectory() as d:
            path=Path(d)/'speech.wav'
            with wave.open(str(path),'wb') as wav:
                wav.setparams((1,2,16000,0,'NONE','NONE'))
                wav.writeframes(array('h',([5100]*40+[-5100]*40)*120).tobytes())
            track=SpeechTrack.from_wav(path,'eeeee',phones=[['m',0,180],['u',180,400],['f',400,600]])
            self.assertEqual(track.motion[1][PRESS],1.)
            self.assertEqual(track.pose(.05),('rest',0.))
            self.assertEqual(track.pose(.26)[0],'round')
            plain=SpeechTrack.from_wav(path,'eeeee',phones=[['a',800,880]])
            self.assertFalse(plain.phones)
            self.assertEqual(len(prepare_film_track(plain).motion),len(plain.frames))
        film=RecordedSpeech(LIBRARY.parent/'zero-avatar')
        film.portrait=True
        film.playback(prepare_film_track(track),0.)
        before=film._position(1)
        film.offset_ms=120
        self.assertEqual(film._position(1)[0],before[0])
        self.assertNotEqual(film._position(1)[1],before[1])
        self.assertEqual(film.picture(.2).width(),1056)
        film.portrait=False
        self.assertEqual(film.picture(.2).width(),960)
        film.playback(None,.3)
        self.assertFalse(film.motion or film.ahead or film.jaw)

    def test_surface_moves_the_lower_face_only_and_rejects_bad_input(self):
        from person_audio import native_analyser
        from PySide6.QtGui import QImage
        film=RecordedSpeech(LIBRARY.parent/'zero-avatar')
        camera=film.camera
        if not native_analyser():
            # Source-only jobs still exercise the legacy camera and its tiles.
            self.assertIsNone(camera.surface)
            self.assertNotEqual(camera.read(1,0),camera.read(1,3))
            return
        self.assertIsNotNone(camera.surface)
        for k in (1,77,211):
            frame=camera.read(k,None)
            x,y=map(round,camera.surface.rows[k][:2])
            a=camera.surface.draw(frame,k,[0,1]+[0]*14)
            b=camera.surface.draw(frame,k,[0]*4+[1]+[0]*11)
            self.assertNotEqual(a.copy(x-52,y+25,105,52),b.copy(x-52,y+25,105,52))
            self.assertNotEqual(a.copy(x-30,y+105,60,40),b.copy(x-30,y+105,60,40))
            self.assertEqual(a.copy(0,0,1056,y-50),frame.copy(0,0,1056,y-50))
            self.assertEqual(frame,camera.read(k,None))
        for weights in ([0]*16,[1.]+[0]*14,[float('nan')]*16,[-1]*16):
            self.assertIsNone(camera.surface.draw(frame,0,weights))
        self.assertIsNone(camera.surface.draw(QImage(96,96,QImage.Format_RGB32),0,[1]+[0]*15))

    def test_lip_sync_menu_preview_is_local_and_delay_is_saved(self):
        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            page=ai_person.PersonPage(directory,motion=True)
            self.addCleanup(page.close)
            page._video_menu()
            page._video_menu()
            menu=page.speech_menu
            self.assertIn(menu.menuAction(),page.video_menu.actions())
            self.assertFalse(menu.actions()[0].isEnabled())
            next(a for a in menu.actions() if '80 ms later' in a.text()).trigger()
            self.assertEqual(page.stage.film.offset_ms,-80)
            restored=ai_person.PersonPage(directory,motion=True)
            self.addCleanup(restored.close)
            self.assertEqual(restored.stage.film.offset_ms,-80)
            restored.stage.set_lip_offset('120')
            self.assertEqual(restored.stage.film.offset_ms,0)
            with patch.object(page,'voice',Mock(active=True,responding=False)) as voice:
                page._test_speech()
                voice.feed.assert_called_once()
                voice.finish.assert_called_once()
                voice.responding=True
                page._test_speech()
                voice.feed.assert_called_once()
            self.assertFalse(page.history)
            app.processEvents()


class ResponsiveCallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reactions_are_single_and_debounced(self):
        listener = Listener()
        listener.start(0)
        listener.start(.2)
        self.assertIsNone(listener.sample(.25, 'zero'))
        self.assertEqual(listener.sample(.43, 'zero'), 'focus')
        self.assertIsNone(listener.sample(10, 'zero'))
        listener.start(2)
        self.assertIsNone(listener.sample(3,'zero'))
        listener.start(6)
        listener.reset()
        self.assertIsNone(listener.sample(7,'zero'))

    def test_performance_library_is_complete(self):
        root = LIBRARY/'reactions'
        shots = json.loads((root/'eyes.json').read_bytes())
        self.assertEqual(set(shots), {p.stem for p in root.glob('*.mp4')})
        for agent in AGENTS:
            self.assertGreater(portrait(agent).width(), 100)
            listener = Listener()
            for t in (0,6,12):
                listener.start(t)
                self.assertTrue(shots[listener.sample(t+1,agent)])

    def test_photographic_speech_is_forward_and_recovers_if_ticks_skip(self):
        film = RecordedSpeech(LIBRARY.parent/'zero-avatar')
        self.assertEqual(len(film.camera.positions),len(film.openness))
        film.portrait = True
        track = SpeechTrack((('wide',.9),('rest',0.),('round',.9),('teeth',.8))*18,.04)
        self.assertEqual(articulation(track)[1:4], bytes([0,4,5]))
        film.playback(track,0)
        for tick in [0,1,2,3,12,24,37]:
            self.assertLessEqual(len(film.ahead),3)
            for future in film.ahead.values():
                future.result(timeout=5)
            image = film.picture(tick/25 + .0001)
            self.assertEqual(image.width(),1056)
            if tick:
                self.assertGreater(film.display_index,previous)
            previous = film.display_index
        film.playback(None,2)
        self.assertFalse(film.ahead)
        self.assertTrue(film.picture(3).isNull())

    def test_heard_noise_does_not_supersede_a_question(self):
        voice = Mock(headphones=True,responding=True,overlap=False)
        voice.output.persona = True
        voice._playback_nearby.return_value = False
        with patch('live_voice.QTimer') as timer:
            LiveVoice._heard(voice,'Mm.')
            timer.singleShot.assert_called_once()
        voice.interrupt.assert_not_called()
        history = [{'role':'user','content':'Good morning'},
                   {'role':'user','content':'Mm.', 'superseded':True},
                   {'role':'assistant','content':'Timed out', 'failed':True}]
        self.assertEqual(ai_person._call_context(history),history[:1])

    def test_first_audio_starts_before_end_of_long_sentence(self):
        phrases = Phrases(quick_start=True)
        text = 'The quickest way to get started is to test a short message with the microphone.'
        chunks = phrases.feed(text)
        self.assertTrue(chunks)
        self.assertEqual(' '.join(chunks+phrases.feed('',final=True)),text)

    def test_manual_edit_save_and_handoff_only_outstanding_work(self):
        with TemporaryDirectory() as root:
            draft = Mock(return_value='Draft ready')
            page = ai_person.PersonPage(root,motion=False,code_draft=draft)
            try:
                page.submit('Make a to-do list: inspect the app, run tests and publish the update')
                self.assertEqual(page.items.count(),3)
                page.submit('Mark item two done')
                self.assertEqual(page.items.item(1).checkState(),Qt.Checked)
                page.items.item(0).setCheckState(Qt.Checked)
                page.submit('Add write notes to my to-do list')
                page.submit('What is next on my to-do list?')
                self.assertIn('publish the update',page.history[-1]['content'])
                self.assertEqual(page.items.count(),4)
                page.load()
                self.assertEqual(page.items.item(0).checkState(),Qt.Checked)
                self.assertEqual(page.items.item(1).checkState(),Qt.Checked)
                draft.assert_not_called()
                page.submit('Ask Code to work on my to-do list')
                draft.assert_called_once()
                brief = draft.call_args.args[0]
                self.assertNotIn('run tests',brief)
                self.assertIn('write notes',brief)
                page.new_chat()
                self.assertFalse(page.items.count())
            finally:
                page.close()

    def test_action_lists_do_not_overwrite_existing_work(self):
        task = todo.restore_call('.')
        self.assertIsNone(todo.call_command(task,"What's next?"))
        self.assertFalse(todo.call_plan(task,'How are you?'))
        plan = todo.call_plan(task,'Inspect the files. Then run tests. Also write notes.')
        self.assertEqual(len(plan['steps']),3)
        self.assertEqual(todo.call_command(task,'Mark the first one done'),('done',1))
        self.assertEqual(todo.call_command(task,'Untick the second item'),('undo',2))
        self.assertEqual(todo.call_command(task,"What's next?"),('next',''))
        self.assertEqual(todo.call_command(task,'Add tea to my list'),('add','tea'))
        self.assertIsNone(todo.call_command(task,'Show the first finger'))
        self.assertFalse(todo.call_plan(task,'Inspect X then check Y'))
        self.assertIs(todo.saved(task),plan)
        restored = todo.restore_call('.', [{'step':'test', 'status':'running','watch':'command'}])
        self.assertEqual(todo.saved(restored)['steps'][0],{'step':'test','status':'pending','watch':''})

    def test_browser_find_wraps_in_both_directions_and_clears(self):
        window = MiniBrowser(None,Path('.'),None)
        try:
            window.reader.setPlainText('A page\nword\nA page')
            window.search_text.setText('page')
            self.assertEqual(window.match_count.text(),'Line 1')
            window.find_text(True)
            self.assertEqual(window.match_count.text(),'Line 3')
            window.find_text()
            self.assertEqual(window.match_count.text(),'Line 1')
            window.search_text.setText('absent')
            self.assertEqual(window.match_count.text(),'No matches')
            window.reset_view()
            self.assertFalse(window.search_text.text())
        finally:
            window.close()

    def test_known_or_unobservable_result_never_repeats_desktop_input(self):
        engine = Mock(window_handle=71,controls={'c1':SimpleNamespace(name='Finished')})
        with self.assertRaises(ValueError):
            _observed_action(engine,'click_and_wait','c2','finished')
        engine.execute.assert_not_called()
        engine.execute.side_effect = ['ok',RuntimeError('Window changed')]
        result = json.loads(_observed_action(engine,'click_and_wait','c2','Ready'))
        self.assertTrue(result['input_delivered'])
        self.assertFalse(result['observed'])
        self.assertIn('Do not repeat',result['next'])
        self.assertEqual([call.args[0] for call in engine.execute.call_args_list],['click','wait_for'])


if __name__ == '__main__':
    unittest.main()
