"""End-to-end AI Person call checks with real frames and synthetic transcripts."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import ai_person
from hand_actions import Hands, hand_pose, LIFT, HOLD
from live_gestures import DOWN, Gestures, _renderer


class FingerCall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        page = self.page = ai_person.PersonPage(Path(profile.name), motion=True)
        self.addCleanup(page.close)
        page.resize(1100, 710)
        page.show()
        self.app.processEvents()
        self.stage = page.stage
        self.stage.timer.stop()
        self.addCleanup(setattr, page.voice, 'active', False)

    def test_actual_transcript_path_and_followups_during_an_answer(self):
        voice = self.page.voice
        voice.active = voice.headphones = True
        voice.muted = False
        with (patch.object(voice, 'listen'), patch.object(voice, '_playback_nearby', return_value=False),
              patch.object(voice, 'interrupt') as interrupt, patch('ai_person.reply') as remote):
            voice.begin_reply()
            serial = voice.serial
            for text, expected in (('AI Person, show me all your fingers please', Hands(5, 5)),
                                   ('Show me two fingers on your left hand', Hands(2)),
                                   ('Now show me four', Hands(4)),
                                   ('Now three on the other hand', Hands(None, 3))):
                self.page.invited_demo = True
                voice._heard(text)
                self.assertEqual(self.stage.hand_steps, (expected,), text)
                self.stage.hand_started = time.monotonic() - 1
                self.stage.grab()
                self.assertEqual(self.stage.presented_hand, expected)
                self.assertFalse(self.page.invited_demo)
                self.assertEqual(voice.serial, serial)
                self.assertTrue(voice.responding)
            voice._heard('Hands down')
            self.assertFalse(self.stage.hand_steps)
            self.assertFalse(voice.hand_command('Write a script to show three fingers'))
            self.assertFalse(voice.hand_command('Switch to Agent Zero'))
            interrupt.assert_not_called()
            remote.assert_not_called()

    def test_no_wave_on_connection_and_no_unsolicited_model_gestures(self):
        page = self.page
        with patch.object(page, 'warm_model'), patch.object(page.voice, 'start'):
            page.toggle_call()
        self.assertFalse(self.stage.waving)
        for cue in ('wave', 'wave_both', 'one', 'thumbs', 'explain'):
            page.take(cue, '')
            self.assertFalse(self.stage.priority, cue)
            self.assertFalse(self.stage.hand_steps, cue)
        page.invited_demo = True
        page.take('wave', '')
        self.assertTrue(self.stage.waving)
        self.assertFalse(page.invited_demo)

    def test_readable_hold_after_late_paint_and_next_count(self):
        stage = self.stage
        self.page.submit('Show me 2 fingers')
        stage.hand_started = time.monotonic() - HOLD + .12
        stage.grab()
        self.assertEqual(stage.presented_hand, Hands(None, 2))
        self.assertLess(time.monotonic() - stage.hand_started, LIFT + .85)
        self.page.submit('Now three')
        for step in range(1, 9):
            stage.hand_started = time.monotonic() - step/10
            stage.grab()
            self.assertGreater(stage.arms[0], .99, 'raised wrist dropped between two counts')
            self.assertEqual(stage.arms[15], 0)
        self.assertEqual(stage.presented_hand, Hands(None, 3))

    def test_held_pose_survives_regular_turn_until_hands_down(self):
        page = self.page
        with patch('ai_person.reply', return_value=None):
            page.submit('Show me two fingers and keep them up')
            self.assertTrue(self.stage.keep_pose)
            page.submit('What is the capital of Italy?')
            self.assertEqual(self.stage.hand_steps, (Hands(None, 2),))
            self.stage.hand_started = time.monotonic() - 60
            self.stage.grab()
            self.assertEqual(self.stage.presented_hand, Hands(None, 2))
            page.submit('Hands down')
            self.assertFalse(self.stage.hand_steps)

    @unittest.skipUnless(_renderer(), 'requires the native hand renderer')
    def test_blank_native_layer_uses_the_procedural_backup(self):
        self.page.submit('Show me all your fingers')
        stage = self.stage
        stage.hand_started = time.monotonic() - 1.
        draw = stage.gestures.draw
        def blank(*args):
            self.assertTrue(draw(*args))
            stage.gestures.layer.fill(0)
            return True
        import hand_rig
        with (patch.object(stage.gestures, 'draw', side_effect=blank),
              patch.object(hand_rig, 'paint_hands', wraps=hand_rig.paint_hands) as backup):
            stage.grab()
            backup.assert_called_once()
            self.assertEqual(stage.presented_hand, Hands(5, 5))


class ArmStability(unittest.TestCase):
    def test_hold_reuses_subpixel_motion_while_digit_changes_render_immediately(self):
        g = Gestures(25)
        pose = hand_pose((Hands(2, 4),), 1.)[1]
        frames = [g.sample(10+n/30, 1.2, (0.,)*14, pose)[1] for n in range(30)]
        self.assertLessEqual(len(set(frames)), 13)
        self.assertGreaterEqual(len(set(frames)), 10)
        self.assertLess(max(a[1] for a in frames)-min(a[1] for a in frames), .005)
        self.assertLess(max(a[2] for a in frames)-min(a[2] for a in frames), .006)
        new = hand_pose((Hands(2, 3),), 1.)[1]
        self.assertNotEqual(frames[-1], g.sample(10+29/30, 1.2, (0.,)*14, new)[1])

    def test_sustained_speech_never_drives_an_arm_and_requested_wave_settles(self):
        g = Gestures(33)
        for k in range(1500):
            self.assertEqual(g.sample(k/30, 1., (0.,)*14, None, 'speaking', (k%9)/8., True)[1], DOWN)
        g.play(['wave'], 50.)
        self.assertGreater(g.sample(51., 1., (0.,)*14)[1][0], .99)
        self.assertEqual(g.sample(55., 1., (0.,)*14)[1], DOWN)


if __name__ == '__main__':
    unittest.main()
