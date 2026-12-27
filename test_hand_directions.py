"""Pure speech-direction checks. No microphone, renderer, or model needed."""
import unittest

from hand_actions import (Hands, hand_clarification, hand_sequence, keep_requested,
                          last_missed_pose, mixed_gesture, sequence_reference)


class HandDirections(unittest.TestCase):
    def test_open_fingers_and_video_call_addresses(self):
        for request in (
            'Show fingers', 'Show your fingers', 'Show me fingers', 'Show me your fingers',
            'Show me all your fingers', 'Can I see all of your fingers?',
            'AI Person, can you show me your fingers for me please?',
            'Hey, AI Person! Show me your fingers again.',
            'Sir, can you show fingers on both hands?', 'Can you put all your fingers up?',
            'Hold all your fingers up', 'Open both hands', 'Spread your fingers',
            'Show me all ten fingers', 'Show all 10 of your fingers on both hands',
        ):
            self.assertEqual(hand_sequence(request), (Hands(5,5),), request)
        self.assertEqual(hand_sequence('Show me all 5 fingers'), (Hands(None,5),))
        self.assertEqual(hand_sequence('Show me your fingers on your left hand'), (Hands(5),))
        self.assertEqual(hand_sequence('Show all the fingers on your right hand'), (Hands(None,5),))

    def test_hold_up_totals_and_addressed_shorthand(self):
        words='zero one two three four five six seven eight nine ten'.split()
        for count,word in enumerate(words):
            expected=Hands(None,count) if count<=5 else Hands(count-5,5)
            for label in (word,str(count)):
                for request in ('Hold up '+label, 'Hey AI Person, show me '+label,
                                'Agent Zero, can you show me '+label+' please?'):
                    self.assertEqual(hand_sequence(request), (expected,), request)
                self.assertFalse(hand_sequence('Show me '+label))
        self.assertEqual(hand_sequence('Can you hold up two fingers for me please?'), (Hands(None,2),))
        self.assertFalse(hand_sequence('Show me two', Hands()))

    def test_each_hand_and_deliberate_pin(self):
        for n in range(6):
            for request in (f'Show me {n} fingers on each hand',
                            f'Show {n} fingers each', f'Hold up {n} fingers on both hands'):
                self.assertEqual(hand_sequence(request), (Hands(n,n),), request)
        request='Show me all your fingers and keep them up please'
        self.assertEqual(hand_sequence(request), (Hands(5,5),))
        self.assertTrue(keep_requested(request))

    def test_changes_follow_the_last_presented_side(self):
        for first,second,third in ((Hands(2),Hands(4),Hands(None,3)),
                                   (Hands(None,2),Hands(None,4),Hands(3))):
            self.assertEqual(hand_sequence('Show me 2',first), (first,))
            self.assertEqual(hand_sequence('Show me two',first), (first,))
            self.assertEqual(hand_sequence('Now show me four',first), (second,))
            self.assertEqual(hand_sequence('Now three on the other hand',second), (third,))
            self.assertEqual(hand_sequence('Now show me eight',third), (Hands(3,5),))
            steps=hand_sequence('Count to five on your fingers')
            text='Now three on the other hand'
            self.assertEqual(hand_sequence(text,sequence_reference(text,steps,second)), (third,))
        self.assertFalse(hand_sequence('Now three on the other hand'))
        self.assertFalse(hand_sequence('Now three on the other hand',Hands(2,3)))

    def test_correction_before_and_after_the_first_pose_appears(self):
        steps=hand_sequence('Hold up left then right arm')
        for text in ('Now 4', 'Now show me four', 'Now four fingers', 'Now hold up 4 fingers'):
            pending=sequence_reference(text,steps,None)
            visible=sequence_reference(text,steps,steps[0])
            self.assertEqual(hand_sequence(text,pending), (Hands(None,4),), text)
            self.assertEqual(hand_sequence(text,visible), (Hands(4),), text)
        self.assertEqual(sequence_reference('Again',steps,None),steps[0])

    def test_counting_moves_to_second_hand_after_five(self):
        poses=tuple(Hands(None,n) for n in range(1,6))+tuple(Hands(n,5) for n in range(1,6))
        for request in ('Count to ten', 'Count up to 10', 'Count to 10 on both hands',
                        'AI Person, count to ten on your fingers'):
            self.assertEqual(hand_sequence(request), poses, request)
        for request in ('Count to five on your fingers', 'Count using your fingers to five',
                        'Can you please count to 5?'):
            self.assertEqual(hand_sequence(request), poses[:5], request)

    def test_questions_negations_and_explanations_remain_conversational(self):
        for request in (
            'Do not show me all your fingers', 'AI Person, please don’t hold up 4',
            'Can you count to ten in French?', 'Count to ten and then read this',
            'How many fingers am I holding up?', 'Show me two examples',
            'Can you show me your hand tracking code?', 'Show me all my fingers',
            'Show me two photos of your fingers', 'Why should I hold up four fingers?',
            'Write code to show me your fingers', 'AI Person show me 2 + 2',
            'Show your fingers then delete my files', 'Count to five and explain it',
            'Explain with your hands', 'Open your palms', 'Wave with both hands',
        ):
            self.assertFalse(hand_sequence(request,Hands(3)),request)
            self.assertFalse(hand_clarification(request),request)
        text='Show me all your fingers and explain how to count'
        self.assertFalse(hand_sequence(text))
        self.assertFalse(hand_clarification(text))
        self.assertEqual(mixed_gesture(text), (Hands(5,5),))

    def test_invalid_counts_and_retry_boundaries(self):
        for request in ('Count to 0', 'Hold up 11', 'Show 7 fingers with one hand',
                        'Count to ten on your left hand', 'Show 6 fingers on each hand',
                        'Show all 7 fingers', 'Show me two or three fingers',
                        'AI Person, show me 2.5', ' '*320+'hold up 4'):
            self.assertFalse(hand_sequence(request,Hands(1)),request)
        history=[dict(role='user',content='AI Person, show me two'),
                 dict(role='assistant',content='Show all ten fingers'),
                 dict(role='user',content="I can't see them")]
        self.assertEqual(last_missed_pose(history), Hands(None,2))
        history.append(dict(role='user',content='Now explain the solar system'))
        self.assertIsNone(last_missed_pose(history))


if __name__=='__main__':
    unittest.main()
