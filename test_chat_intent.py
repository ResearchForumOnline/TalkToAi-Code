"""Direct requests reach local tools without a manual Chat switch."""

import unittest


class MediaFollowupTests(unittest.TestCase):
    def test_video_reframing_preserves_subject_and_duration(self):
        from chat_intent import media_request, video_aspect
        original = media_request('Make a vertical video of fog in a forest for 3 seconds')
        self.assertEqual(video_aspect(original[1]), '9:16')
        kind, revised = media_request('Make it square', previous=original)
        self.assertEqual(kind, 'video')
        self.assertEqual(video_aspect(revised), '1:1')
        self.assertIn('fog in a forest for 3 seconds', revised)
        self.assertIsNone(video_aspect('Make a video of a portrait of a tree'))

    def test_public_claim_lookup_and_partner_center_intents(self):
        from chat_intent import chat_requests_tools, chat_web_query, partner_package
        self.assertEqual(chat_web_query('Is it true that a public company CEO was fired and rehired?'),
                         'a public company CEO was fired and rehired')
        self.assertIsNotNone(chat_web_query('ExampleCorp CEO was caught and rehired.'))
        self.assertIsNotNone(chat_web_query('Jane Smith was appointed ExampleCorp CEO again.'))
        self.assertIsNone(chat_web_query('Was the CEO fired? Do not search the web.'))
        self.assertIsNone(chat_web_query('Verify whether my company CEO was fired?'))
        self.assertTrue(chat_requests_tools('Can you log into Microsoft Partner Center?'))
        self.assertEqual(partner_package('Upload update.msix to Microsoft Partner Center'), 'update.msix')
        self.assertEqual(partner_package('Submit "release files/update.msix" to Partner Center'), 'release files/update.msix')
        self.assertEqual(partner_package('Submit one.msix or two.msix to Partner Center'), '')

    def test_connector_actions_respect_explanations_and_preview_requests(self):
        from github_connector import github_request
        from store_update import update_request
        self.assertEqual(github_request('Set up my GitHub connection'), ('connect', ''))
        self.assertEqual(github_request('Connect my GitHub and then list my repositories'), ('account', ''))
        self.assertIsNone(github_request('How do I connect GitHub?'))
        self.assertIsNone(github_request('Do not connect my GitHub'))
        self.assertEqual(update_request('Update my MS Store app, but do not publish until testing is done'), 'preview')
        self.assertIsNone(update_request('How do I update Microsoft Store?'))
        self.assertIsNone(update_request('Update the Microsoft Store client'))
        self.assertIsNone(update_request('Update the screenshots on my Microsoft Store listing'))

    def test_retry_uses_subject_and_new_duration_and_ignores_old_clip_length(self):
        from chat_intent import media_request
        from media_generation import video_seconds

        first = media_request('Sir can you make a short video about yourself 4 seconds maybe')
        kind, prompt = media_request('Interesting came out bad try do 10 second video', previous=first)
        self.assertEqual(kind, 'video')
        self.assertIn('about yourself', prompt)
        self.assertEqual(video_seconds(prompt), 10)
        kind, prompt = media_request('Hmm try make a video of a forest with trees for 5 seconds the last 2 videos you gave me were just 2 seconds')
        self.assertEqual(kind, 'video')
        self.assertEqual(video_seconds(prompt), 5)
        self.assertEqual(media_request('So you did make an image can you make an image of a tree in a forest')[0], 'image')

from chat_intent import chat_requests_tools, chat_web_query, media_request, requests_project_creation, wants_browser_lookup, wants_screen_action


class ChatIntentTests(unittest.TestCase):
    def test_location_after_edit_uses_the_persisted_delivery(self):
        from chat_intent import scene_creation_brief
        edit = 'Improve the golden temple again in Blender and save an editable copy.'
        history = [
            {'role': 'user', 'content': 'Explain Python lists.'},
            {'role': 'user', 'content': edit},
            {'role': 'assistant', 'content': 'Saved.', 'scene_delivery': {'brief': edit}},
        ]
        where = 'location of those files sir?'
        self.assertEqual(scene_creation_brief(where, history), edit)
        self.assertEqual(scene_creation_brief(where, history + [{'role': 'user', 'content': 'Create a spreadsheet.'}]), '')
        self.assertEqual(scene_creation_brief(where, history[:-1] + [{'role': 'assistant', 'content': edit}]), '')

    def test_scene_location_or_revision_never_crosses_an_unrelated_turn(self):
        from chat_intent import scene_creation_brief, scene_location_question
        from scene_outputs import requests_local_generator
        brief = 'make a 3d design of a temple in Blender'
        history = [{'role': 'user', 'content': brief}, {'role': 'user', 'content': 'Explain Python lists'}]
        for text in ('same again but try harder', 'location of those files sir?', 'finish the scene'):
            self.assertEqual(scene_creation_brief(text, history), '')
        for text in ('where are those files and email them', 'location of a person', 'do not create a scene'):
            self.assertFalse(scene_location_question(text))
        self.assertFalse(requests_local_generator('make a quick 3D scene of your choice'))
        self.assertTrue(requests_local_generator('make a 3D scene using the built-in generator'))

    def test_explicit_scene_overrides_image_verbs_and_retries(self):
        from chat_intent import scene_creation_brief
        for text in ("Use Blender to design a 3D model of yourself", "Please draw a picture of yourself in Blender", "Create an image of a castle using Blender",
                     "Render a picture of a castle in Blender", "Make a Blender design of Agent Zero",
                     "Draw a 3D model of a bird", "Draw yourself in 3D", "Make a 3D self-portrait"):
            self.assertIsNone(media_request(text), text)
            self.assertTrue(chat_requests_tools(text), text)
            self.assertEqual(scene_creation_brief(text), text)
        for text in ("How do I draw a picture in Blender?", "Write a tutorial for a scene in Blender"):
            self.assertFalse(scene_creation_brief(text))
        for text in ("Draw a picture of yourself", "Draw a kitchen blender", "Draw a cat without using Blender"):
            self.assertEqual(media_request(text)[0], "image")
        self.assertIsNone(media_request("Make a video in Blender"))
        self.assertFalse(scene_creation_brief("Make a video in Blender"))
        history = [{'role':'user', 'source':'app', 'media_request':{'kind':'image','prompt':'a picture of yourself'}},
                   {'role':'assistant', 'content':'Try something else'}]
        self.assertEqual(scene_creation_brief('Use Blender instead', history), 'Make a Blender design of yourself')
        self.assertFalse(scene_creation_brief('Use Blender instead', history + [{'role':'user','content':'an unrelated question'}]))
        from chat_intent import recent_media_request
        self.assertIsNone(recent_media_request(history + [{'role':'user','content':'Use Blender instead'}]))
        history[0]['media_request']['prompt'] = 'a castle in /tmp'
        self.assertFalse(scene_creation_brief('Use Blender instead', history))

    def test_scene_resume_stays_with_its_task_and_respects_new_directions(self):
        from chat_intent import requests_new_blender_scene, scene_creation_brief
        brief = 'sir make a blender design of the moon'
        self.assertTrue(requests_new_blender_scene(brief))
        self.assertTrue(requests_new_blender_scene('Build an observatory in Blender'))
        self.assertFalse(requests_new_blender_scene('How do I make an observatory in Blender?'))
        self.assertFalse(requests_new_blender_scene('Write a tutorial for a scene in Blender'))
        history = [{'role': 'user', 'content': brief}, {'role': 'assistant', 'content': 'Build a tower.'}]
        resume = 'been waiting 20 mins i think you might be stuck finish sir'
        self.assertEqual(scene_creation_brief(resume, history), brief)
        for other in ('Please stop and explain.', 'Write a poem about the sea.',
                      'Did you save the scene and then delete its script?'):
            self.assertEqual(scene_creation_brief(resume, history + [{'role': 'user', 'content': other}]), '')
        self.assertEqual(scene_creation_brief('Do not create more files, sir try harder', history), '')

    def test_action_prompts_route_from_everyday_phrasing(self):
        for prompt in (
            'Hi, could you open Brave and show the Downloads page?',
            'Sir please check GitHub for the latest Godot release.',
            'Now click Save.',
            'Look up the current Plymouth weather.',
            'I need you to fix main.py',
            'Start Blender for me.',
            'Review the implementation, tests and README in this project.',
        ):
            with self.subTest(prompt=prompt):
                self.assertTrue(chat_requests_tools(prompt))
        self.assertTrue(wants_browser_lookup('Could you check this on GitHub?'))
        self.assertTrue(wants_screen_action('Please scroll down.'))

    def test_conversation_and_advice_have_no_extra_tool_turn(self):
        for prompt in (
            'Hello',
            'What does website accessibility mean?',
            'How can I close an app window?',
            'Could you show me how to use Brave?',
            'Find me some ideas for a project.',
            'Please give me examples of Blender scenes.',
        ):
            with self.subTest(prompt=prompt):
                self.assertFalse(chat_requests_tools(prompt))
        self.assertFalse(chat_requests_tools('Summarize this PDF about the Brave browser.', attached=True))
        self.assertTrue(chat_requests_tools('Read the attached document and then look up its data on the web.', attached=True))

    def test_concise_command_continues_the_last_tool_turn(self):
        self.assertTrue(chat_requests_tools('Now open the next one', followup=True))
        self.assertFalse(chat_requests_tools('Now open the next one'))
        self.assertFalse(chat_requests_tools('How do I open the next one?', followup=True))
        for text in ('Try again', 'Carry on.', 'hmm oh dear seems you cannot do anything you have full access to this computer do whatever you need etc install come on sir try harder'):
            self.assertTrue(chat_requests_tools(text, followup=True))
            self.assertFalse(chat_requests_tools(text))

    def test_media_requires_creation_intent(self):
        self.assertEqual(media_request('Please create an image of a lighthouse.'), ('image','create an image of a lighthouse.'))
        self.assertEqual(media_request('Hi, make me a short video of a rainy street.'), ('video','make me a short video of a rainy street.'))
        self.assertEqual(media_request('Make a 5-second video of a rainy street.')[0], 'video')
        self.assertEqual(media_request('Create a high quality 480p video of a temple.')[0], 'video')
        self.assertIsNone(media_request('Create a high quality video game about a temple.'))
        self.assertEqual(media_request('Draw a glass house.'), ('image','a glass house.'))
        for prompt in ('How can I create a video?', 'Write a prompt for a photo.', 'Draw up a plan.',
                       'Draw my conclusion.', 'Create an icon in SVG for my game.', 'Create an image'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(media_request(prompt))

    def test_creative_requests_go_to_project_tools_but_text_and_media_keep_their_routes(self):
        for text in ('create soemthing of your choosing to impress me', 'Create something impressive.',
                     'Please make me a little HTML art project.', 'Build a playable game in the browser.',
                     'Create a video game about a frog.', 'Create a small game.'):
            with self.subTest(text=text):
                self.assertTrue(requests_project_creation(text))
                self.assertTrue(chat_requests_tools(text))
        for text in ('How do I create a webpage?', 'Create a poem about HTML', 'Write a story about a browser game.',
                     'Create a video of an interactive game', 'Create an agent named Atlas for HTML',
                     'Make me an HTML project outline', 'Create a script but do not write files.'):
            with self.subTest(text=text):
                self.assertFalse(requests_project_creation(text))
        self.assertIsNone(media_request('Create a video game about a frog.'))

    def test_public_web_query_respects_private_context_and_handles_current_questions(self):
        self.assertEqual(chat_web_query('What is the latest Godot release?'), 'site:godotengine.org Godot Engine latest release')
        self.assertEqual(chat_web_query('Please search the web for lunar eclipses.'), 'lunar eclipses')
        self.assertIsNotNone(chat_web_query('What changed in AI research this week?'))
        self.assertIsNone(chat_web_query('What is the latest stable version?', document_history=True))
        self.assertEqual(chat_web_query('Search the web for lunar eclipses', document_history=True), 'lunar eclipses')
        self.assertIsNone(chat_web_query('Search the web for eclipses', attached=True))
        self.assertFalse(chat_requests_tools('Search the web for Python releases but do not use the internet.'))
        for text in ('Today I want to write a story.', 'What is my current bill?', 'What is the latest release? Offline.',
                     'Look up our confidential repository', 'What is the latest version installed on my PC?',
                     'Search online for C:\\Users\\Alex\\project', 'Search the web for jellyfish then save it to a file'):
            with self.subTest(text=text):
                self.assertIsNone(chat_web_query(text))



class TrySearchTests(unittest.TestCase):
    """"try search the web for nvidia info" once fell through to a reply that said it had no web access."""

    def test_try_before_an_action_is_a_request_for_the_action(self):
        from chat_intent import chat_requests_tools, chat_web_query, request_body, requests_tool_continuation
        for text in ('try search the web for nvidia info', 'try to search the web for nvidia info',
                     'can you try search the web for nvidia info', 'try searching the web for nvidia info'):
            with self.subTest(text=text):
                self.assertTrue(chat_requests_tools(text))
                self.assertEqual(chat_web_query(text), 'nvidia info')
        self.assertEqual(request_body('please try and look up nvidia news'), 'look up nvidia news')
        self.assertEqual(chat_web_query('google nvidia info'), 'nvidia info')
        self.assertEqual(chat_web_query('look online for nvidia earnings'), 'nvidia earnings')
        for text in ('try again', 'try harder', 'sir try again'):
            with self.subTest(text=text):
                self.assertTrue(requests_tool_continuation(text))
                self.assertFalse(chat_requests_tools(text))
        for text in ('try it', 'try this recipe idea', 'try to explain recursion', 'google sheets formula help',
                     'how do i google something'):
            with self.subTest(text=text):
                self.assertFalse(chat_requests_tools(text))
                self.assertIsNone(chat_web_query(text))


if __name__ == '__main__':
    unittest.main()
