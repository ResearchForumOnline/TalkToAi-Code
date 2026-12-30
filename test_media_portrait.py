"""End-to-end tests for the offline 3D portrait and its routing boundaries."""
import hashlib
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from chat_intent import media_clarification, media_request, recent_media_request, scene_creation_brief, self_portrait_mode
import media_generation as media
import media_portrait as portrait
from media_provenance import provenance_caption
from media_runtime import ComfyStartupTimeout
import scene_kit


class PortraitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / 'state'
        self.area = self.state / 'media'
        self.area.mkdir(parents=True)
        self.folder = Path(temp.name) / 'project' / 'media' / 'generated'
        self.cancel = threading.Event()
        self.emit = Mock()

    def generate(self, text):
        return media.generate_media(*media_request(text), self.state, self.cancel, self.emit, self.folder)

    def test_direct_requests_and_explicit_scene_followup(self):
        for prompt in ('Draw a picture of yourself.', 'Draw yourself', 'Make a self-portrait',
                       'Please create a portrait of Agent Zero!', 'Draw your avatar',
                       'Please draw a picture of yourself, sir.', 'Show me a picture of yourself',
                       'Draw me a picture of yourself', 'Create an avatar of yourself',
                       'Create a drawing of yourself', 'Make a self-portrait of you', 'Draw your self',
                       'Draw a picture of yourself locally', 'Draw yourself without Blender'):
            kind, text = media_request(prompt)
            self.assertEqual((kind, self_portrait_mode(text)), ('image', 'auto'), prompt)
        for prompt in ('Draw yourself offline', 'Draw Agent Zero without using ComfyUI',
                       'Make a self portrait offline, please.'):
            self.assertEqual(self_portrait_mode(media_request(prompt)[1]), 'offline', prompt)
        for prompt in ('How do I draw a self-portrait?', 'Yourself', 'Agent Zero',
                       'Write a tutorial about making a portrait', 'Make a 3D self-portrait',
                       'Draw yourself in Blender', 'Draw a picture of yourself as SVG'):
            self.assertIsNone(media_request(prompt), prompt)
        _, prompt = media_request('Draw a picture of yourself.')
        history = [{'role': 'user', 'media_request': {'kind': 'image', 'prompt': prompt}}]
        self.assertEqual(scene_creation_brief('Use Blender instead', history), 'Make a Blender design of yourself')

    def test_opt_out_overrides_running_comfy_and_user_workflow_without_a_probe(self):
        (self.area / 'models.json').write_text('{"image":"custom"}', encoding='utf-8')
        with (patch.object(media, '_local_workflow') as workflow,
              patch.object(portrait, 'generate_portrait') as render):
            for text in ("Draw a picture of yourself, but don't use ComfyUI",
                         'Do not use ComfyUI. Can you draw yourself?',
                         'Please draw yourself without a model?', 'Draw Agent Zero, no Comfy UI please.',
                         'Draw yourself without using the ComfyUI backend.',
                         'Without using ComfyUI, make a self-portrait of yourself.',
                         'Please don’t launch ComfyUI. Draw a picture of yourself, sir!'):
                self.assertEqual(self_portrait_mode(media_request(text)[1]), 'offline', text)
                self.assertIs(self.generate(text), render.return_value)
                render.assert_called_once()
                render.reset_mock()
            workflow.assert_not_called()

    def test_no_generation_for_withdrawn_requests_unsupported_exclusions_or_missing_reference(self):
        saved = {'role':'user','media_request':{'kind':'image','prompt':'a tree'}}
        with (patch.object(media, '_local_workflow') as workflow,
              patch.object(portrait, 'generate_portrait') as render):
            for text in ('Draw a picture of me', 'Draw a portrait of you and me', 'Draw me',
                         'Draw yourself and me', 'Make my portrait', 'Generate a portrait of me',
                         'Draw a cat without ComfyUI', 'Draw yourself in red, no ComfyUI',
                         "Don't draw yourself", "Don’t draw. Can you draw yourself?",
                         'Draw a 3D portrait of yourself, but do not draw anything yet.'):
                self.assertIsNone(media_request(text, previous=('image','a tree')), text)
                self.assertTrue(media_clarification(text), text)
                self.assertFalse(scene_creation_brief(text), text)
                self.assertIsNone(recent_media_request([saved, {'role':'user','content':text}]))
                with self.assertRaises(ValueError, msg=text):
                    media.generate_media('image', text, self.state, self.cancel, self.emit, self.folder)
            self.assertIsNone(recent_media_request([saved, {'role':'user','media_request':
                                                           {'kind':'image','prompt':'a picture of me'}}]))
            with self.assertRaises(ValueError):
                media.generate_media('video', 'yourself without ComfyUI', self.state, self.cancel, self.emit)
            for text in ('How do I draw myself?', 'Write a tutorial on how to draw me.',
                         'Do not draw a conclusion yet.', 'Do not generate any code.',
                         'Draw me a house', 'Draw a person with glasses', 'Create a video game about me'):
                self.assertFalse(media_clarification(text), text)
            workflow.assert_not_called()
            render.assert_not_called()

    def test_prompt_only_or_explicit_hold_cannot_render_or_resume_an_earlier_job(self):
        from chat_intent import chat_requests_tools, recent_media_request
        previous = {'role':'user','media_request':{'kind':'image','prompt':'an owl'}}
        with patch.object(media, '_local_workflow') as workflow, patch.object(portrait,'generate_portrait') as render:
            for text, kind in [
                    ('Create an image of a forest but do not actually generate it','image'),
                    ('Make an image of a waterfall, please do not generate anything yet','image'),
                    ('Make a square video of the sea. I only want the prompt','video'),
                    ('Draw yourself offline, prompt only','image'),
                    ('Make a video of an owl, just give me the prompt','video'),
                    ('Create a picture of an owl, don’t generate it yet','image')]:
                self.assertIsNone(media_request(text,previous=('image','an owl')),text)
                self.assertIsNone(recent_media_request([previous,{'role':'user','content':text}]),text)
                self.assertIsNone(recent_media_request([previous,{'role':'user',
                                  'media_request':{'kind':kind,'prompt':text}}]),text)
                with self.assertRaises(ValueError):
                    media.generate_media(kind,text,self.state,self.cancel,self.emit)
            self.assertFalse(chat_requests_tools('Make a video of a bird. I only want the prompt'))
            self.assertTrue(media_request('Create an image of a forest without windows'))
            workflow.assert_not_called()
            render.assert_not_called()

    def test_video_minutes_never_silently_become_a_default_clip(self):
        with patch.object(media,'_local_workflow') as workflow:
            for text in ['Make a 2-minute video of an owl','Make a 2 minute video of an owl',
                         'Make a video of an owl for 120 seconds','Make a video of an owl for 1 min and 5 sec']:
                kind, prompt = media_request(text)
                self.assertEqual(kind,'video')
                with self.assertRaisesRegex(ValueError, '0.5 to 10 seconds'):
                    media.generate_media(kind,prompt,self.state,self.cancel,self.emit)
            previous = ('video','Make a video of an owl for 3 seconds')
            _, prompt = media_request('Make it 2 minutes',previous=previous)
            self.assertTrue(prompt.endswith('owl for 2 minutes'),prompt)
            with self.assertRaisesRegex(ValueError,'0.5 to 10 seconds'):
                media.video_seconds(prompt)
            self.assertEqual(media.video_seconds('A 0.1 minute clip'),6)
            self.assertEqual(media.video_seconds('5 seconds, actually 7 seconds'),7)
            workflow.assert_not_called()

    def test_unsupported_renderer_exclusions_cannot_launch_a_workflow_or_replay(self):
        with (patch.object(media, '_local_workflow') as workflow,
              patch.object(portrait, 'generate_portrait') as render):
            for text in ("Draw yourself but don't use comfy you i",
                         "Draw a picture of yourself but don't use come for you i",
                         "Draw a cat, but don't use Dream Studio",
                         'Draw yourself, no unknown image engine',
                         'Draw a cat without CloudArtUI',
                         'Draw a tree without stable diffusion',
                         'Do not launch the cloud renderer. Can you draw yourself?',
                         'Do not use the image server. Draw yourself.',
                         'Generate a video of a tree without using the old workflow'):
                self.assertIn('didn’t start', media_clarification(text), text)
                self.assertIsNone(media_request(text, previous=('image','a cat')), text)
                self.assertFalse(scene_creation_brief(text))
                with self.assertRaises(ValueError):
                    media.generate_media('image', text, self.state, self.cancel, self.emit)
            workflow.assert_not_called()
            render.assert_not_called()
        for text in ('How can I draw a tree without using a stylus?', 'Do not open the file.',
                     'Draw a house without windows', 'Draw a cat without using Blender', 'Draw a boat, no sails',
                     'Create an image of a tree with ComfyUI', "Draw yourself but don't use ComfyUI"):
            self.assertFalse(media_clarification(text), text)

    def test_unavailable_service_and_explicit_offline_render_same_mesh(self):
        # A reserved but non-listening port prevents contact with a real server.
        (self.area / 'runtime.json').write_text('{"directory":"unused"}', encoding='utf-8')
        (self.area / 'models.json').write_text('{"image":"lightning"}', encoding='utf-8')
        with socket.socket() as reserved, patch('media_runtime.ensure_running') as launch:
            reserved.bind(('127.0.0.1', 0))
            with patch.object(media, '_BASE', f'http://127.0.0.1:{reserved.getsockname()[1]}'):
                first = self.generate('draw a picture of yourself')
            with patch.object(media, '_open') as connection:
                second = self.generate('Draw yourself offline')
                connection.assert_not_called()
            launch.assert_not_called()
        a, b = Path(first['artifact']), Path(second['artifact'])
        self.assertNotEqual(a, b)
        self.assertEqual(a.parent, self.folder.resolve())
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(set(self.folder.iterdir()), {a, b})
        self.assertIn('ComfyUI', first['message'])
        self.assertNotIn('ComfyUI', second['message'])
        self.assertNotIn('prompt_id', first)
        self.assertEqual(first['backend'], 'local-agent-zero')
        self.assertEqual(first['bytes'], a.stat().st_size)
        self.assertEqual(first['provenance']['sha256'], hashlib.sha256(a.read_bytes()).hexdigest())
        _, scene = scene_kit.template_scene('Make a 3D self-portrait')
        stats = scene_kit.statistics(scene)
        for field in ('objects', 'triangles'):
            self.assertEqual(first['provenance'][field], stats[field])
        caption, detail = provenance_caption(first, a)
        self.assertIn('3D render', caption)
        self.assertNotIn('ComfyUI', detail)
        self.assertIn(first['provenance']['sha256'], detail)
        with Image.open(a) as image:
            self.assertEqual((image.format, image.mode, image.size), ('PNG', 'RGB', (1024, 1280)))
            self.assertEqual((first['width'], first['height']), image.size)
            # Distinctive dark cowl, cool ring and gold dial in the actual frame.
            self.assertLess(max(image.getpixel((490, 490))), 12)
            top = image.crop((425, 80, 625, 155))
            pixels = top.get_flattened_data() if hasattr(top, 'get_flattened_data') else top.getdata()
            self.assertGreater(max(g-r for r, g, b in pixels), 90)
            self.assertGreater(max(r-b for r, g, b in pixels), 30)

    def test_no_fallback_for_styles_other_subjects_video_or_custom_workflows(self):
        with (patch.object(media, '_local_workflow', side_effect=ConnectionError) as workflow,
              patch.object(portrait, 'generate_portrait') as render):
            for prompt in ('Draw yourself in a blue coat', 'Draw a picture of my desk', 'Draw me a portrait of a cat',
                           'Draw a picture of yourself using ComfyUI', 'Draw Agent Zero’s desk',
                           'Draw a house yourself', 'Make a video of yourself for 4 seconds'):
                with self.assertRaises(ConnectionError, msg=prompt):
                    self.generate(prompt)
                self.assertTrue(workflow.call_args.kwargs['launch'])
            (self.area / 'image.workflow.json').write_text('{}', encoding='utf-8')
            with self.assertRaises(ConnectionError):
                self.generate('Draw yourself')
            (self.area / 'image.workflow.json').unlink()
            (self.area / 'models.json').write_text('{"image":"custom"}', encoding='utf-8')
            with self.assertRaises(ConnectionError):
                self.generate('Draw yourself')
            render.assert_not_called()

    def test_busy_service_falls_back_but_stop_and_invalid_api_are_respected(self):
        with patch.object(portrait, 'generate_portrait') as render:
            with patch.object(media, '_request_json', side_effect=ComfyStartupTimeout):
                self.assertIs(self.generate('Draw yourself'), render.return_value)
            render.assert_called_once()
            for error in (InterruptedError, ValueError):
                with patch.object(media, '_request_json', side_effect=error), self.assertRaises(error):
                    self.generate('Draw yourself')
            render.assert_called_once()

    def test_cancel_after_encoding_cleans_only_own_partial_file(self):
        self.folder.mkdir(parents=True)
        earlier = self.folder / 'previous.png'
        earlier.write_bytes(b'keep')
        image = Image.new('RGB', portrait._SIZE)
        save = image.save

        def save_then_cancel(*args, **kwargs):
            save(*args, **kwargs)
            self.cancel.set()

        with (patch.object(portrait, '_render', return_value=(image, {})),
              patch.object(image, 'save', side_effect=save_then_cancel),
              self.assertRaises(InterruptedError)):
            self.generate('Draw yourself offline')
        self.assertEqual(list(self.folder.iterdir()), [earlier])
        self.assertEqual(earlier.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
