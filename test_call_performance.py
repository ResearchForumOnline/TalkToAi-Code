"""No devices, remote services, clocks or pre-rendered clips required."""
import ctypes
import math
import unittest

from PySide6.QtWidgets import QApplication
from hand_actions import Hands, hand_pose, hand_sequence
from live_gestures import ArmSurface, DOWN, Gestures, LOOKS, direction
from live_portrait import LiveSpeech, Motion, Portrait, _bits, _renderer
from person_audio import SpeechTrack, WordClock
from speech_motion import movement, PRESS, W, OO


NEUTRAL = (0.,)*14


class CallTiming(unittest.TestCase):
    def test_system_track_has_pauses_lip_closures_and_bounded_work(self):
        track = SpeechTrack.from_system_text('Please move slowly. Wait for the moon.')
        frames = movement(track)
        self.assertEqual(tuple(k for k, t in track.word_marks),
                         ('please','move','slowly','wait','for','the','moon'))
        self.assertGreater(max(row[PRESS] for row in frames), .85)
        self.assertGreater(max(row[W]+row[OO] for row in frames), .4)
        wait = round(track.word_marks[3][1] / track.interval)
        self.assertEqual(track.envelope[wait-6:wait], (0.,)*6)
        self.assertEqual(track.envelope[-6:], (0.,)*6)
        self.assertIsNone(SpeechTrack.from_system_text('… !!'))
        for source in ('こんにちは世界。', 'תודה רבה', 'long ' * 10000, 'test'*5000):
            track = SpeechTrack.from_system_text(source)
            self.assertTrue(track.phones)
            self.assertLessEqual(len(track.word_marks), 96)
            self.assertLessEqual(len(track.frames), 96*24)
            self.assertEqual(len(movement(track)), len(track.frames))

    def test_system_word_clock_has_no_jump_at_a_boundary_or_reverse_motion(self):
        track = SpeechTrack.from_system_text('Move the hands. Move them back.')
        clock = WordClock(track.word_marks)
        clock.hear('stray', .01)
        self.assertEqual(clock.next, 0)
        for stamp, word in ((.07, 'Move'), (.2, 'the'), (.64, 'hands.'),
                            (1.31, 'move'), (1.44, 'them'), (1.54, 'back')):
            before = clock.at(stamp)
            clock.hear(word, stamp)
            self.assertAlmostEqual(clock.at(stamp), before)
            rate = (clock.at(stamp+.08)-before)/.08
            self.assertGreater(rate, .3999)
            self.assertLess(rate, 1.8001)
        self.assertEqual(clock.next, 6)
        self.assertAlmostEqual(clock.at(4.), track.word_marks[-1][1]+4.-1.54)

    def test_only_standalone_gaze_requests_control_the_pose(self):
        for key, title in LOOKS.items():
            self.assertFalse(hand_sequence(title))
            self.assertEqual(direction(title), (key,))
        self.assertEqual(direction('Turn your head to your right, then look at me.'),
                         ('look_right','look_camera'))
        for prompt in ('Look up the weather.', 'Where should I look?',
                       'How do I look at the camera?', "Don't look left",
                       'Look left and search my files', 'Look at my camera roll'):
            self.assertFalse(direction(prompt), prompt)

    def test_eyes_lead_head_and_interrupt_releases_gently(self):
        g = Gestures(seed=9)
        for start, key, sign in ((0.,'look_left', 1.), (4.,'look_right',-1.)):
            g.play([key], start)
            first, arms = g.sample(start+.16,1.36,NEUTRAL)
            held, _ = g.sample(start+.66,1.36,NEUTRAL)
            self.assertEqual(arms, DOWN)
            self.assertGreater(sign*first[10], 5)
            self.assertLess(abs(first[0]), .02)
            self.assertGreater(sign*held[0], .16)
            g.interrupt(start+.66)
            self.assertEqual(g.sample(start+.66,1.36,NEUTRAL)[0], held)
            self.assertEqual(g.sample(start+1.4,1.36,NEUTRAL)[0], NEUTRAL)

    def test_single_glance_at_held_hand_then_return_to_caller(self):
        for step, side in ((Hands(4),1), (Hands(None,4),-1)):
            g = Gestures(seed=1)
            for t in (.78,1.92,60.,120.):
                counts = hand_pose((step,),min(2.,t))[1]
                pose, arms = g.sample(t,1.36,NEUTRAL,counts)
                if t < 1:
                    self.assertGreater(pose[10]*side, 3.)
                else:
                    self.assertEqual(pose[10:12], (0.,0.))
                self.assertEqual(arms[0]+arms[15], 1.)

    def test_only_a_requested_explanation_accents_the_leading_hand(self):
        g = Gestures(seed=2)
        g.play(['explain'], 0)
        quiet = g.sample(.93,1.36,NEUTRAL,None,'speaking',0)[1]
        stress = g.sample(.93,1.36,NEUTRAL,None,'speaking',1)[1]
        self.assertGreater(max(stress[i]-quiet[i] for i in (2,17)), .01)
        for phase, enabled in (('listening',True),('speaking',False)):
            self.assertEqual(g.sample(.93,1.36,NEUTRAL,None,phase,1,enabled)[1], quiet)

    def test_thinking_is_distinct_from_a_short_synthesis_gap(self):
        for hood in (False,True):
            m = Motion(hood,seed=7)
            for i in range(19):
                m.sample(i/30, 'speaking', .58)
            eye_target = m.gaze_at
            m.sample(.64,'waiting_audio')
            m.sample(.73,'speaking',.72)
            self.assertEqual(m.gaze_at, eye_target)
            for j in range(12):
                m.sample(.77+j/30,'thinking')
            self.assertGreater(abs(m.focus[0]), .66)
            self.assertGreater(m.focus[1], .4)
            for j in range(9):
                m.sample(1.2+j/30,'listening', .5)
            self.assertLess(abs(m.focus[0]), .2)

    def test_cowl_lags_a_directed_turn_and_releases_on_suspend(self):
        for fps in (15,30,60):
            m = Motion(True,seed=2)
            g = Gestures(seed=5)
            g.play(['look_left'],0.)
            samples = []
            for tick in range(fps+1):
                t = tick / fps
                pose, arms = g.sample(t,1.36,NEUTRAL)
                x = m.drape(t,pose)
                self.assertEqual(x,m.drape(t,pose))
                samples.append(x)
            self.assertTrue(all(math.isfinite(x) and abs(x)<.06 for x in samples))
            self.assertLess(min(samples),-.015)
            self.assertLess(abs(samples[-1]),.002)
            self.assertEqual(m.drape(90.,NEUTRAL),0.)


@unittest.skipUnless(_renderer(True),'requires the updated native camera')
class NativePerformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_joints_move_the_raised_sleeve_and_leave_the_other_one_alone(self):
        g = Gestures(seed=8)
        g.play(['wave'], 0.)
        _, arms = g.sample(1., 1.36, NEUTRAL)
        for hood in (True, False):
            rig = Portrait(LiveSpeech(), hood)
            base = rig.render(NEUTRAL,1.)
            moving = rig.render(NEUTRAL,1.,arms=arms)
            self.assertFalse(base.isNull() or moving.isNull())
            w, h = base.width(), base.height()
            y = int(h*(.44 if hood else .59))
            self.assertNotEqual(base.copy(0,y,w//2,h-y), moving.copy(0,y,w//2,h-y))
            self.assertEqual(base.copy(w//2,y,w//2,h-y), moving.copy(w//2,y,w//2,h-y))
            self.assertEqual(base.copy(0,0,w,h//3), moving.copy(0,0,w,h//3))

    def test_clap_makes_contact_below_the_lips_in_low_power_mode(self):
        surface = ArmSurface()
        for hood in (False,True):
            g = Gestures(seed=17)
            g.play(['clap'],0.)
            hits = []
            for tick in range(10,34):
                _,arms = g.sample(tick/15,1.36,NEUTRAL)
                self.assertTrue(surface.draw(arms,hood))
                image = surface.layer
                w,h = image.width(),image.height()
                # Actual layer occupancy at the centre, not a boolean from
                # the gesture clock. Shadows have alpha below 128.
                middle = bytes(image.constBits())[4*(w//2)+3::4*w]
                self.assertLess(max(middle[:h//2]),128)
                if sum(a>=128 for a in middle)>100:
                    hits.append(tick)
            self.assertTrue(any(12<=i<=16 for i in hits), hits)
            self.assertTrue(any(18<=i<=22 for i in hits), hits)
            self.assertTrue(any(26<=i<=30 for i in hits), hits)
            self.assertFalse(set(hits).intersection((17,24)))

    def test_coloured_rim_reacts_to_speech_but_never_lights_the_hood_interior(self):
        rig = Portrait(LiveSpeech(),True)
        quiet = rig.render(NEUTRAL,1.)
        speaking = rig.render(NEUTRAL,1.,light=1.)
        self.assertNotEqual(quiet, speaking)
        self.assertEqual(quiet.copy(533,151,79,65),speaking.copy(533,151,79,65))
        for i in range(15):
            pose = rig.motion.sample(i/15,'speaking', i%3*.4)
            image = rig.render(pose,i/15, effort=.91, light=.88)
            self.assertFalse(image.isNull())
            self.assertLess(max(image.pixelColor(576,162).getRgb()[:3]),8)

    def test_native_packet_bounds_and_selective_blink(self):
        rig = Portrait(LiveSpeech(),False)
        base = rig.render(NEUTRAL,1.)
        shut = rig.render(NEUTRAL[:9]+(1.,)+NEUTRAL[10:], 1.)
        half = rig.render(NEUTRAL[:9]+(.54,)+NEUTRAL[10:],1.)
        self.assertEqual(base.copy(0,315,1056,390), shut.copy(0,315,1056,390))
        for x in (444,560):
            self.assertNotEqual(half.copy(x,230,40,32), shut.copy(x,230,40,32))
            self.assertNotEqual(half.copy(x,230,40,32), base.copy(x,230,40,32))
        # A stationary head used to take a straight-copy shortcut along
        # individual 8-pixel strips, leaving bits of iris on a closed eye.
        for cx,cy in ((464,247),(580,243)):
            for y in range(cy-5,cy+6):
                same = sum(base.pixel(x,y)==shut.pixel(x,y) for x in range(cx-8,cx+9))
                self.assertLess(same, 5, (cx,y))
        for i, value in ((14,-1.),(15,1.1),(16,.2),(17,float('nan')),(18,1.1),(25,.95)):
            args = (ctypes.c_float*26)()
            args[i] = value
            self.assertEqual(rig.draw(_bits(base),_bits(rig.base),_bits(rig.shut),
                                      1056,792,0,args,len(args)),0)
