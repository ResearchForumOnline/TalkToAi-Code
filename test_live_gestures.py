"""Real call controls, timing, anatomy packets and offscreen native output."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from hand_actions import Hands, hand_pose, hand_sequence
from live_gestures import ArmSurface, DOWN, Gestures, LABELS, _renderer, direction
from person_audio import SpeechTrack

NEUTRAL=(0.,)*14


class Controls(unittest.TestCase):
    def test_menu_and_speech_agree(self):
        for key,title in LABELS.items():
            self.assertFalse(hand_sequence(title))
            self.assertEqual(direction(title),(key,))
        self.assertEqual(direction('Can you wave with both hands, then clap and nod please?'),
                         ('wave_both','clap','nod'))
        for text in ("Don't wave", 'How do I clap in my game?', 'Wave and check my build',
                     'Show me a wave function', 'Nod, '*7+'wave'):
            self.assertFalse(direction(text),text)

    def test_sides_and_no_fixed_wave(self):
        moves=[]
        g=Gestures(25)
        for i,key in enumerate(('wave','wave_left','wave_both','wave')):
            g.play([key],10*i)
            pose,arms=g.sample(10*i+1.04,1.33,NEUTRAL)
            self.assertEqual((arms[0],arms[15]),((1,0),(0,1),(1,1),(1,0))[i])
            self.assertNotEqual(pose,NEUTRAL)
            moves.append(arms[4:13])
            self.assertEqual(g.sample(10*i+4,1.33,NEUTRAL)[1],DOWN)
        self.assertNotEqual(moves[0],moves[3])

    def test_holding_a_count_and_interruption(self):
        g=Gestures(47)
        counts=hand_pose((Hands(3,2),),1.2)[1]
        first=g.sample(0.,1.,NEUTRAL,counts)[1]
        later=g.sample(100.,1.,NEUTRAL,counts)[1]
        self.assertNotEqual(first,later)
        self.assertEqual(later[8:13],(1,1,0,0,0))
        self.assertEqual(later[23:28],(1,1,1,0,0))
        g.play(['thumbs','wave'],100.)
        self.assertEqual(g.sample(100.,1.,NEUTRAL)[1],later)
        for i in range(1,31):
            arms=g.sample(100+i/30,1.,NEUTRAL)[1]
            self.assertEqual(arms[0],1.)
        self.assertEqual(arms[13],1.)
        g.interrupt(101.)
        self.assertFalse(g.queue)
        self.assertEqual(g.sample(101.,1.,NEUTRAL)[1],arms)
        self.assertEqual(g.sample(101.79,1.,NEUTRAL)[1],DOWN)

    def test_ordinary_speech_keeps_arms_at_rest_even_when_loud(self):
        for responsive,phase,volume in ((True,'listening',.8),(False,'speaking',.8),
                                        (True,'speaking',.1),(True,'speaking',.92)):
            g=Gestures(11)
            samples=[g.sample(n/30,1.3,NEUTRAL,None,phase,volume,responsive)[1]
                     for n in range(130)]
            self.assertTrue(all(s==DOWN for s in samples))
            g.play(['wave'],5.)
            self.assertEqual(g.sample(6.,1.3,NEUTRAL,None,phase,volume,responsive)[1][0],1.)


@unittest.skipUnless(_renderer(),'build the native renderer first')
class Renderer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_each_gesture_renders_without_movies(self):
        rig=ArmSurface()
        with patch('zero_motion.frame') as movie, patch('gesture_performance.render') as filmed:
            for hood in (False,True):
                for key in LABELS:
                    g=Gestures(51)
                    g.play([key],0.)
                    body,arms=g.sample(.85,1.,NEUTRAL)
                    self.assertNotEqual(body,NEUTRAL,key)
                    if key in ('nod','bow','listen'):
                        self.assertEqual(arms,DOWN)
                        continue
                    self.assertTrue(rig.draw(arms,hood),key)
                    first=rig.layer.copy()
                    self.assertTrue(rig.draw(g.sample(1.13,1.,NEUTRAL)[1],hood))
                    self.assertNotEqual(first,rig.layer,key)
            movie.assert_not_called()
            filmed.assert_not_called()

    def test_native_bounds(self):
        surface=ArmSurface()
        for i,value in ((0,1.2),(1,float('nan')),(3,1.2),(6,float('inf')),(26,-.1)):
            data=list(DOWN)
            data[i]=value
            self.assertFalse(surface.draw(data,False))
        self.assertFalse(surface.draw(DOWN[:-1],True))
        self.assertTrue(surface.draw(DOWN,True))
        self.assertFalse(any(bytes(surface.layer.constBits())))

    def test_wave_during_a_reply_does_not_change_the_voice_clock(self):
        from ai_person import PersonPage
        with tempfile.TemporaryDirectory() as home:
            page=PersonPage(Path(home),motion=True)
            try:
                page.show()
                self.app.processEvents()
                stage=page.stage
                page.voice.active=True
                page.voice.muted=True
                page.voice.begin_reply()
                stage.status('speaking','Speaking')
                track=SpeechTrack((('open',.7),)*90,.04)
                stage.playback(track)
                initial=stage.track_start
                with patch.object(page.voice,'interrupt') as stop:
                    page.submit('Wave with both hands')
                    stage.performance.start=time.monotonic()-.94
                    stage.grab()
                    self.assertEqual((stage.arms[0],stage.arms[15]),(1.,1.))
                    page.submit('Show four fingers on your left hand')
                    self.assertEqual(stage.hand_steps,(Hands(4),))
                    page.submit('Hands down')
                    self.assertFalse(stage.hand_steps)
                    self.assertIs(stage.track,track)
                    self.assertEqual(stage.track_start,initial)
                    stop.assert_not_called()
            finally:
                page.voice.active=False
                page.close()
