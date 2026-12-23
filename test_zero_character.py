import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from ai_person import PersonPage, person_prompt, pick_model, reply
from conversation import conversational_reply
from hand_actions import BEAT, Hands
from person_audio import SpeechTrack
from zero_character import (ZERO, ORIGINAL, INTRO, PERSON_MODEL, ZERO_MODEL,
                            clean_stream, introduction, requested_character)
from zero_checks import arithmetic, schedule
import zero_motion


class CharacterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def page(self, **options):
        page = PersonPage(self.state, **options)
        self.addCleanup(page.close)
        return page

    def test_load_legacy_and_keep_histories_models_and_tones_separate(self):
        old = self.state/'ai-person'/'conversation.json'
        old.parent.mkdir()
        old.write_text(json.dumps(dict(messages=[dict(role='user',content='Earlier text')],
            model='qwen3:8b',call_agent='angry',procedural=True)))
        page = self.page()
        self.assertEqual(page.character, ORIGINAL)
        self.assertTrue(page.stage.procedural)
        page.character_buttons[ZERO].click()
        self.assertEqual(page.speaker, 'Agent Zero')
        self.assertFalse(page.history)
        self.assertEqual(page.choice.currentData(), 'auto')
        records = [dict(name=tag) for tag in (PERSON_MODEL, ZERO_MODEL)]
        self.assertEqual(pick_model('auto',records,{},{},character=ZERO), ZERO_MODEL)
        self.assertEqual(pick_model('auto',records,{},{},character=ORIGINAL), PERSON_MODEL)
        page.submit('Show three fingers on your left hand')
        page.set_agent('calm')
        page.choice.setCurrentIndex(page.choice.findData(PERSON_MODEL))
        page.submit('Switch to AI Person')
        self.assertEqual(page.history, [dict(role='user',content='Earlier text')])
        self.assertEqual(page.choice.currentData(), 'qwen3:8b')
        self.assertEqual(page.stage.call_agent, 'angry')
        self.assertTrue(page.stage.procedural)
        page.submit('Switch back to Agent Zero')
        restored = self.page()
        self.assertEqual(restored.character, ZERO)
        self.assertEqual(restored.choice.currentData(), PERSON_MODEL)
        self.assertEqual(restored.stage.call_agent, 'calm')
        self.assertEqual(len(restored.history), 2)
        restored.new_chat()
        self.assertEqual(restored.file.name, 'agent-zero.json')
        self.assertEqual(json.loads(old.read_text())['messages'][0]['content'],'Earlier text')

    def test_switch_rejects_a_late_reply_and_keeps_original_camera(self):
        page = self.page(motion=False)
        page.stop_event = threading.Event()
        old_stop, serial = page.stop_event, page.serial
        page.part = 'Interrupted original answer'
        page.set_character(ZERO)
        self.assertTrue(old_stop.is_set())
        page._event(serial, 'delta', 'stale words')
        page._event(serial, 'finished', None)
        self.assertFalse(page.history)
        self.assertFalse(page.part)
        self.assertTrue(page.stage.faceless)
        page.set_character(ORIGINAL)
        self.assertTrue(page.history[-1]['interrupted'])
        self.assertEqual(page.history[-1]['content'], 'Interrupted original answer')
        self.assertTrue(page.stage.filmed)

    def test_camera_never_uses_eyes_lips_or_human_clips(self):
        page = self.page(zero_edition=True)
        page.resize(1260,820)
        page.show()
        self.app.processEvents()
        stage = page.stage
        self.assertEqual(page.choice.currentData(), ZERO_MODEL)
        self.assertFalse(stage.deck.enabled)
        page._video_menu()
        self.assertFalse(any('lip' in a.text().lower() for a in page.video_menu.actions()))
        self.assertTrue(page.mood.isHidden())
        stage.status('speaking','Speaking')
        stage.playback(SpeechTrack((('wide',.7),)*20,.04))
        with patch.object(stage, '_paint_video') as video, patch('person_stage.filmed_eyes') as eyes, \
                patch('person_stage.paint_portrait') as mesh, patch.object(stage.neural, 'start') as gpu:
            for key in page.agent_buttons:
                page.set_agent(key)
                stage.expression('smile')
                stage.warm_video()
                frame = stage.grab().toImage()
                self.assertLess(max(frame.pixelColor(frame.width()//2,frame.height()//4).getRgb()[:3]), 9)
            for method in (video,eyes,mesh,gpu):
                method.assert_not_called()
        self.assertFalse(stage.perform(['dance']))
        page.submit('Wave')
        self.assertTrue(stage.waving)
        page.submit('Hands down')
        self.assertFalse(stage.waving)
        page.set_character(ORIGINAL)
        self.assertEqual(page.choice.currentData(), PERSON_MODEL)
        self.assertTrue(page.stage.deck.enabled)

    def test_whole_frame_wave_then_nod_stop_and_reduced_motion(self):
        page = self.page(zero_edition=True)
        page.resize(1190,760)
        page.show()
        self.app.processEvents()
        stage = page.stage
        page.submit('Zero, wave, then nod please')
        self.assertTrue(stage.waving)
        self.assertFalse(stage.hand_steps)
        self.assertTrue(stage.priority)
        self.assertEqual(list(stage.performance.queue), ['nod'])
        def at(t):
            stage.performance.start = time.monotonic()-t
            return stage.grab().toImage()
        self.assertNotEqual(at(.8), at(1.25))
        at(3.5)
        self.assertEqual(stage.performance.key, 'nod')
        at(1.1)
        self.assertFalse(stage.priority)
        page.submit('Thumbs up')
        self.assertEqual(stage.performance.key, 'thumbs')
        page.submit('Stop Zero')
        self.assertFalse(stage.priority)
        page.submit('Wave')
        page.motion.setChecked(False)
        self.assertFalse(stage.waving)
        self.assertFalse(stage.priority)
        page.submit('Wave')
        self.assertIn('Motion', page.history[-1]['content'])
        self.assertEqual(at(.1), at(1.1))
        stage.set_low_power(True)
        page.effects.setChecked(False)
        page._video_menu()
        page.video_menu.actions()[0].trigger()
        self.assertTrue(stage.motion and stage.responsive and stage.effects)
        self.assertEqual(stage.timer.interval(),33)
        page.wave_button.click()
        self.assertTrue(stage.waving)
        page.set_character(ORIGINAL)
        self.assertFalse(stage.waving)
        self.assertFalse(page.wave_button.isHidden())

    def test_original_close_gestures_use_distinct_takes_and_default_voices(self):
        import person_video
        from call_effects import _take_eyes
        page = self.page(zero_edition=True)
        self.assertEqual(page.voice.output.preference,'bm_george')
        page.set_character(ORIGINAL)
        self.assertEqual(page.voice.output.preference,'auto')
        stage = page.stage
        saved = stage.deck.camera_path('idle')
        for key, size in {'wave':106,'nod':60,'thumbs':84,'goodbye':84,'hello':85}.items():
            path = stage.deck.camera_path(key)
            self.assertEqual(path,person_video.TAKES/(key+'.mp4'))
            self.assertTrue(path.is_file())
            self.assertEqual(len(_take_eyes()[key]),size)
        self.assertEqual(person_video.local_performance('Wave, then give me a thumbs up'), ('wave','thumbs'))
        self.assertEqual(person_video.local_performance('Wave the nod.'), ('wave','nod'))
        self.assertEqual(person_video.local_performance('Could you wave at the camera?'), ('wave',))
        self.assertFalse(person_video.local_performance('Wave the flag, then explain the code.'))
        self.assertFalse(person_video.local_performance('Why do people nod then wave?'))
        stage.set_low_power(True)
        self.assertEqual(stage.deck.camera_path('wave'), person_video.LIBRARY/'wave.mp4')
        page._ultra_motion()
        self.assertEqual(stage.deck.camera_path('idle'),saved)
        stage.deck.custom['wave'] = saved
        self.assertEqual(stage.deck.camera_path('wave'),saved)
        page.set_character(ZERO)
        self.assertEqual(page.voice.output.preference,'bm_george')

    def test_all_gesture_buttons_and_video_frames(self):
        page = self.page(zero_edition=True)
        page._video_menu()
        menu = {a.text():a for a in page.video_menu.actions()}
        for key, title in zero_motion.LABELS.items():
            self.assertTrue(menu[title].isEnabled(), title)
            menu[title].trigger()
            self.assertEqual(page.stage.performance.key, key)
            self.assertFalse(page.stage.hand_steps)
            self.assertTrue(page.call_control('Stop Zero'))
        for key, sequence in zero_motion.SEQUENCES.items():
            self.assertTrue(zero_motion.available(key))
            for shot, _, start, end in sequence:
                a,b = zero_motion.frame(shot,start),zero_motion.frame(shot,end)
                self.assertGreaterEqual(a.width(),704)
                self.assertFalse(b.isNull())
        self.assertFalse(zero_motion.direction('How do I wave in my game?'))
        self.assertFalse(zero_motion.direction('Wave and check this build'))
        self.assertEqual(zero_motion.direction('Can you give me a thumbs up and then take a bow?'),
                         ('thumbs','bow'))

    def test_live_reactions_wait_for_requested_action(self):
        film = zero_motion.Performance()
        film.sample(0.,'listening',.25)
        self.assertEqual(film.key,'listen')
        film.play(['wave'],1.)
        film.sample(1.8,'speaking',.9)
        self.assertEqual(film.key,'wave')
        film.sample(4.5,'speaking',.5)
        self.assertFalse(film.explicit)
        self.assertEqual(film.key,'explain')
        film.sample(8.,'thinking',0.)
        self.assertEqual(film.key,'think')
        film.reset()
        film.sample(9.,'speaking',.8,counting=True)
        self.assertEqual(film.key,'breathe')
        self.assertFalse(film.play(['wave','dance'],10.))
        self.assertFalse(film.explicit)

    def test_render_every_count_and_switch_sides(self):
        page = self.page(zero_edition=True)
        page.resize(1250,800)
        page.show()
        self.app.processEvents()
        page.submit('Count to ten on your fingers')
        stage = page.stage
        self.assertEqual(len(stage.hand_steps),10)
        for i in range(10):
            stage.hand_started = time.monotonic()-BEAT*i-1.1
            frame = stage.grab().toImage()
            self.assertEqual(stage.presented_hand, Hands(i-4 if i>=5 else None, min(i+1,5)))
            self.assertFalse(frame.isNull())
        page.submit('Show two fingers on your right hand and three on your left')
        self.assertEqual(stage.hand_steps, (Hands(3,2),))
        page.submit('Switch hands')
        self.assertEqual(stage.hand_steps, (Hands(2,3),))
        page.submit('Hands down')
        self.assertFalse(stage.hand_steps)
        page.motion.setChecked(False)
        page.submit('Show four fingers')
        self.assertFalse(stage.hand_steps)
        self.assertIn('Motion', page.history[-1]['content'])

    def test_prompt_identity_and_runtime_model_are_distinct(self):
        self.assertIn('no face', person_prompt(ZERO))
        self.assertIn('visible face', person_prompt(ORIGINAL))
        self.assertIn('black leather gloves', introduction('Zero, who and what are you?'))
        self.assertIsNone(introduction('Who are you working with?'))
        self.assertIsNone(requested_character('Does Agent Zero ever switch to AI Person?'))
        with patch('ai_person.installed_choice') as lookup:
            for character in (ORIGINAL, ZERO):
                say = Mock()
                reply('.', [dict(role='user',content='Who and what are you?')], ZERO_MODEL,
                      threading.Event(), say, character=character)
                self.assertEqual(say.call_args.args[1]['content']==INTRO, character==ZERO)
            lookup.assert_not_called()
            lookup.return_value = (PERSON_MODEL, True, {})
            reply('.', [dict(role='user',content='Which model are you using?')], PERSON_MODEL,
                  threading.Event(), say, character=ZERO)
            self.assertIn(PERSON_MODEL, say.call_args.args[1]['content'])
        for tag in (ZERO_MODEL,PERSON_MODEL):
            self.assertEqual(pick_model(tag,[],{},{}),tag)


class VerificationTests(unittest.TestCase):
    def test_only_bounded_arithmetic_and_known_nodes(self):
        self.assertEqual(str(arithmetic('1-(5/6)**2')), '11/36')
        self.assertEqual(arithmetic('2.4 * 5'), 12)
        for bad in ['print(1)', 'x+1', '2**100000', '1/0','1'*300, '2**(2**16)']:
            with self.assertRaises((ValueError,ArithmeticError)):
                arithmetic(bad)
        self.assertEqual(schedule({'Prep':[], 'App':['Prep'], 'Site':['Prep']},'Prep, App, Site'),
                         [['Prep'],['App','Site']])
        for bad in [{'A':['B'],'B':['A']},{'A':[],'B':['C']},{'unknown':[],'B':[]}]:
            with self.assertRaises(ValueError):
                schedule(bad,'A B')

    def test_zero_stream_filters_split_markup_before_speech(self):
        chunks = ['Hello <th','ink>hidden','</thi','nk>world. </th','ink> Mo','reo','ver, nu','ance! 2 < 5.']
        events = [dict(message=dict(content=s)) for s in chunks]+[dict(done=True)]
        clean = list(clean_stream(events,spoken=True))
        self.assertEqual(''.join(e['message']['content'] for e in clean), 'Hello world.  also, detail! 2 < 5.')
        self.assertTrue(clean[-1]['done'])

    def test_local_check_is_used_without_streaming_a_draft(self):
        requests, emitted = [], []
        def stream(url, payload, stop):
            requests.append(payload)
            value = '{"expression":"2/7 * 3/4"}' if 'format' in payload else '3/14'
            yield {'message':{'content':value},'done':True}
        conversational_reply('http://127.0.0.1:11434', ZERO_MODEL,
            [{'role':'user','content':'Calculate 2/7 times 3/4'}], threading.Event(),
            lambda *event:emitted.append(event), {}, stream)
        self.assertEqual(len(requests),2)
        self.assertIn('= 3/14',requests[1]['messages'][0]['content'])
        self.assertEqual([value for key,value in emitted if key=='delta'],['3/14'])


if __name__ == '__main__':
    unittest.main()
