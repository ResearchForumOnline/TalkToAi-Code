"""Timing, interruption and real rendering tests for the live call camera."""
import math
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from live_portrait import Motion, _renderer
from person_audio import SpeechTrack


class ConversationMotion(unittest.TestCase):
    def test_spoken_handoff_settles_chin_then_shoulders(self):
        for hood in (False, True):
            for fps in (15, 30, 60):
                with self.subTest(hood=hood, fps=fps):
                    live, ended = Motion(hood,seed=2), Motion(hood,seed=2)
                    for i in range(fps):
                        for rig in (live, ended):
                            rig.sample(i/fps,'speaking',.5)
                    # Ending the call has no handoff. Otherwise both rigs
                    # follow the same seeded gaze, posture, blinks and breath.
                    delta = []
                    for i in range(2*fps+1):
                        now = 1+i/fps
                        a = live.sample(now, 'ready' if i==0 else 'listening')
                        b = ended.sample(now, 'idle' if i==0 else 'listening')
                        row = [x-y for x,y in zip(a,b)]
                        self.assertTrue(all(d==0. for j,d in enumerate(row) if j not in (1,7)))
                        delta.append(row)
                    self.assertEqual(delta[0],[0.]*14)
                    pitch, shoulders = ([row[j] for row in delta] for j in (1,7))
                    self.assertTrue(-.023 < min(pitch) < -.014)
                    self.assertTrue(-.0031 < min(shoulders) < -.0018)
                    self.assertLess(pitch.index(min(pitch)), shoulders.index(min(shoulders)))
                    self.assertLess(max(map(abs,delta[-1])),.00001)

    def test_no_settle_for_click_silence_or_playback_gap(self):
        for frames, level, next_phase, delay in (
                (4, .7, 'listening', 0.), (30, 0., 'ready', 0.),
                (30, .7, 'waiting_audio', 0.), (30, .7, 'ready', 5.)):
            rig=Motion(seed=3)
            for i in range(frames):
                rig.sample(i/30,'speaking',level)
            rig.sample(frames/30+delay,next_phase)
            self.assertEqual(rig.settle_at,-math.inf)

    def test_no_short_idle_loop_or_fixed_blink(self):
        motion = Motion(seed=1)
        samples = [motion.sample(i/30, 'listening') for i in range(1800)]
        closed = [i for i,row in enumerate(samples) if row[9]>.89 and samples[i-1][9]<=.89]
        self.assertGreater(len(closed), 7)
        self.assertGreater(len({j-i for i,j in zip(closed,closed[1:])}), 4)
        self.assertEqual(len(set(samples)),len(samples))
        self.assertTrue(all(abs(x)<.21 for row in samples for x in row[:9]))
        self.assertEqual(motion.beat_at,-math.inf)

    def test_acknowledge_a_pause_and_release_attention(self):
        for hood in (False,True):
            a, b = Motion(hood,seed=22), Motion(hood,seed=22)
            for i in range(90):
                t=i/30
                moving=a.sample(t,'listening',.55 if 6<i<46 else 0.)
                quiet=b.sample(t,'listening',0.)
                if i==39:
                    self.assertLess(moving[3],quiet[3]-.011)
                if i==62:
                    self.assertLess(moving[1],quiet[1]-.02)
            self.assertFalse(a.active)
            self.assertAlmostEqual(a.pos[3],b.pos[3],delta=.002)

    def test_turn_transition_and_long_suspend(self):
        rig=Motion(True,seed=4)
        for i in range(64):
            before=rig.sample(i/30,'speaking',.86)
        after=rig.sample(63/30,'listening')
        for x,y in zip(before,after):
            self.assertAlmostEqual(x,y)
        for t in (2.2,300.,300.1):
            sample=rig.sample(t,'muted',1.)
            self.assertTrue(all(math.isfinite(p) for p in sample))
            self.assertFalse(rig.active)

    def test_mic_disabled_and_stress_not_sustained_volume(self):
        rig=Motion(seed=5)
        for i in range(50):
            rig.sample(i/30,'listening',.8,False)
        self.assertFalse(rig.active)
        for i in range(50,150):
            rig.sample(i/30,'speaking',.75)
        self.assertLess(rig.beat_at,2.1)
        for i in range(150,180):
            rig.sample(i/30,'speaking',.91 if i>170 else .02)
        self.assertGreater(rig.beat_at,5.6)


@unittest.skipUnless(_renderer(),'native renderer is checked in desktop packages')
class LiveStage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        from person_stage import PersonStage
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stage=PersonStage(Path(folder.name))
        self.addCleanup(self.stage.close)
        self.stage.resize(800,600)
        self.stage.show()
        self.app.processEvents()
        self.stage.timer.stop()

    def test_live_conversation_never_asks_for_movie_frames(self):
        stage=self.stage
        track=SpeechTrack((('wide',.8),('open',.7))*15,.04)
        for hood in (False,True):
            stage.set_faceless(hood)
            self.assertTrue(stage.live_mode)
            self.assertFalse(hasattr(stage,'deck'))
            with patch('recorded_speech.RecordedSpeech.picture') as clip, patch('zero_motion.frame') as film:
                stage.status('listening','Listening')
                stage.listen_cue()
                stage.input_level(.05)
                stage.grab()
                self.assertTrue(stage.rigs[hood].motion.active)
                stage.status('speaking','Speaking')
                stage.playback(track)
                stage.grab()
                self.assertFalse(hasattr(stage.film,'path'))
                self.assertFalse(stage.rigs[hood].motion.active)
                clip.assert_not_called()
                film.assert_not_called()
                stage.interrupt()
                self.assertFalse(stage.track)

    def test_zero_stays_black_at_every_pose_and_releases_wave(self):
        stage=self.stage
        stage.set_faceless(True)
        rig=stage.rigs[True]
        for i in range(21):
            pose=rig.motion.sample(i/12,'speaking' if i<14 else 'ready',.67 if i%3 else 0.)
            image=rig.render(pose,i/12)
            self.assertFalse(image.isNull())
            self.assertLess(max(image.pixelColor(576,152).getRgb()[:3]),9)
        stage.perform(['wave'])
        self.assertTrue(stage.waving)
        stage.performance.start=time.monotonic()-30
        stage.grab()
        self.assertFalse(stage.priority)
        self.assertFalse(stage.performance.key)
        self.assertTrue(stage.live_mode)

    def test_speech_geometry_and_camera_controls(self):
        stage=self.stage
        rig=stage.rigs[False]
        stage.playback(SpeechTrack((('open',.82),)*20,.04))
        now=stage.track_start+.18
        face=rig.render(stage.pose,now,True)
        quiet=rig.render(stage.pose,now,False)
        self.assertNotEqual(face.copy(472,330,124,100),quiet.copy(472,330,124,100))
        self.assertEqual(face.copy(415,212,210,65),quiet.copy(415,212,210,65))
        stage.set_low_power(True)
        self.assertTrue(stage.live_mode)
        self.assertEqual(stage.timer.interval(),67)
        stage.set_motion(False)
        self.assertFalse(stage.timer.isActive())
        stage.set_motion(True)
        self.assertTrue(stage.live_mode)
        stage.set_responsive(False)
        self.assertTrue(stage.live_mode)
        self.assertFalse(stage.responsive)
