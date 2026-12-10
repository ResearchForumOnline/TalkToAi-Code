"""A requested file or 3D scene is delivered, or the user is told exactly why not."""
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_core as core
import scene_kit
from agent_core import SceneBuildError


def response(content='', calls=None, reason='stop'):
    message = {'content': content}
    if calls is not None:
        message['tool_calls'] = calls
    return {'message': message, 'done': True, 'done_reason': reason}


def call(name, **arguments):
    return {'function': {'name': name, 'arguments': arguments}}


def draft(content, path='scene.py'):
    return json.dumps({'path': path, 'content': content})


GOOD = 'import bpy\nbpy.ops.mesh.primitive_uv_sphere_add()\n'
SCENE_REQUEST = 'create an artistic design 3d model winter scene in nottingham england'


class Harness:
    def run_sequence(self, root, sequence, *, text=SCENE_REQUEST, effort='high', blender='blender-fixture',
                     build=None, rounds=16, performance=None, act=True, provider=None, history=None):
        payloads, events = [], []

        def stream(url, payload, cancel):
            payloads.append(copy.deepcopy(payload))
            if not sequence:
                raise AssertionError('Unexpected additional model request')
            return iter([sequence.pop(0)])

        tools = core.ProjectTools(root, act)
        settings = dict(performance or {})
        if effort:
            settings['effort'] = effort
        patches = [patch.object(core, 'stream_chat', side_effect=stream), patch.object(core, 'model_supports_vision', return_value=False),
                   patch.object(core, 'DESKTOP_ACCESS', False), patch.object(core, 'ACTIVE_REMOTE_ALLOWED', False),
                   patch.object(core, 'REMOTE_PILOT', False), patch.object(core, 'ACTIVE_PROVIDER', provider),
                   patch('engine_discovery.find_blender', return_value=blender),
                   patch('engine_discovery.discover_blender', return_value=blender)]
        if build is not None:
            patches.append(patch.object(tools, 'build_blender_scene', side_effect=build))
        for item in patches:
            item.start()
        try:
            turns = list(history or ()) + [{'role': 'user', 'content': text}]
            core._run_agent('fixture', 'fixture', turns, root, act, threading.Event(),
                            lambda kind, value: events.append((kind, value)), rounds, settings, tools, keep_going=True)
        finally:
            for item in reversed(patches):
                item.stop()
        return payloads, events

    @staticmethod
    def replies(events):
        return [value['content'] for kind, value in events if kind == 'message' and value.get('role') == 'assistant']

    def blender(self, root, accept=lambda source: True):
        built = []

        def build(blender, source, timeout=180):
            built.append(source)
            verdict = accept(source)
            if verdict is not True:
                raise SceneBuildError(verdict)
            scene = Path(root, f'blender-scene-{len(built)}.blend')
            scene.write_bytes(b'BLENDER fixture')
            return scene

        return built, build


class ScenePipelineTests(Harness, unittest.TestCase):
    def test_previous_answer_quantity_is_checked_against_exported_instances(self):
        import scene_review
        history = [{'role':'user', 'content':'What gate design did we choose?'},
                   {'role':'assistant', 'content':'Five cobalt gates facing east with matching gold trim.'}]
        request = 'Create a 3D scene of a temple in Blender using the features you gave in your previous answer.'
        scene = {'title':'Temple', 'background':'#eeeeee', 'objects':[
            {'name':'Temple cobalt gate','shape':'arch','at':[3,0,2],'color':'#2266cc'},
            {'name':'Temple cobalt gate trim','shape':'box','at':[3,0,4],'color':'#cdaa66'}]}
        for corrected in (True, False):
            with self.subTest(corrected=corrected), tempfile.TemporaryDirectory() as root:
                built, build = self.blender(root)
                edits = ([{'index':i,'repeat':{'count':5,'step':[0,3,0]}} for i in range(2)] if corrected else [])
                patch = {'updates':edits,'add':[],'remove':[]}
                requests, events = self.run_sequence(root, [response(json.dumps(scene)), response(json.dumps(patch))],
                                                     text=request, history=history, build=build)
                self.assertEqual([p['format'] for p in requests], [scene_kit.SCENE_FORMAT, scene_review.REVISION_FORMAT])
                self.assertIn('1 matching instances', requests[1]['messages'][-1]['content'])
                delivery = next(v['scene_delivery'] for k,v in events if k=='message' and 'scene_delivery' in v)
                self.assertEqual(len(built), 1)
                self.assertEqual(delivery['complete'], corrected)
                count_gaps = [s for k,s in delivery['review']['issues'].items() if k.startswith('count_')]
                self.assertEqual(bool(count_gaps), not corrected)

    def test_named_blender_addition_after_topic_changes(self):
        from chat_intent import chat_requests_tools
        request = 'Please improve the old lighthouse in Blender again and save a separate editable file.'
        self.assertTrue(chat_requests_tools(request))
        self.assertFalse(chat_requests_tools('How can I improve my Blender scene?'))
        earlier = [{'role': 'user', 'content': 'My lighthouse is Harbour.blend. Remember to add one blue beacon on its roof.'}]
        for n in range(20):
            earlier.extend([{'role':'user', 'content':f'How does paper weight {n} affect printing?'},
                            {'role':'assistant', 'content':'It changes opacity.'}])
        raw = {'title':'Beacon', 'background':'#181820', 'objects':[
            {'name':'Blue beacon', 'shape':'sphere', 'at':[0,0,7], 'color':'#2868ea','radius':0.4}]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            base = root / 'Harbour.blend'
            base.write_bytes(b'BLENDER original fixture')
            def build(blender, script, *, timeout, base_scene):
                self.assertEqual(base_scene, base)
                self.assertIn('additions_only=True', script)
                target = root / 'beacon-revision.blend'
                target.write_bytes(b'BLENDER model addition fixture')
                return target
            with patch.object(core.ProjectTools, '_engine_command', return_value='Exit 0\nTALKTOAI_BOUNDS=[["Tower",[-2,-2,0],[2,2,6.5]]]'):
                prompts, events = self.run_sequence(root, [response(json.dumps(raw))], text=request,
                                                    history=earlier, build=build)
            self.assertEqual(len(prompts), 1)
            self.assertEqual(prompts[0]['format']['properties']['objects']['minItems'], 1)
            context = prompts[0]['messages'][-1]['content']
            self.assertIn('one blue beacon', context)
            self.assertIn('6.5', context)
            self.assertEqual(base.read_bytes(), b'BLENDER original fixture')
            self.assertEqual(len(self.replies(events)), 1)
            self.assertIn('beacon-revision.blend', self.replies(events)[0])

    def test_silent_scene_stream_retries_once_after_output_and_leaves_cold_load_alone(self):
        seen = []
        def stalled(url, payload, cancel, **kwargs):
            seen.append((payload['stream'], cancel))
            yield {'_heartbeat': True, 'silent_seconds': 220}
            yield {'message': {'content': 'partial'}}
            if len(seen) == 1:
                yield {'_heartbeat': True, 'silent_seconds': 181}
            else:
                yield response('complete')
        cancel = threading.Event()
        with patch.object(core, 'stream_chat', side_effect=stalled), patch.object(core, 'ACTIVE_PROVIDER', None):
            frames = list(core._agent_reply_stream('fixture', {'stream': True}, cancel, scene_data=True))
        self.assertEqual([flag for flag, _ in seen], [True, True])
        self.assertEqual(sum(bool(f.get('scene_stalled')) for f in frames), 1)
        self.assertTrue(seen[0][1].is_set())
        self.assertFalse(cancel.is_set())
        self.assertTrue(frames[-1]['done'])
    def test_temple_revision_after_location_question_and_interruption(self):
        from chat_intent import scene_creation_brief, scene_location_question, scene_max_effort
        from scene_outputs import saved_scene_locations
        import scene_review
        brief = 'make a golden temple 3d design high quality high detail made of gold and surrounding jungle etc, using blender on my pc'
        where = 'location of those files sir?'
        again = 'ok sir same again but try harder now take longer max effort'
        finish = "you stropped sir did you finish? try finish 3d design don't rush high details"
        parts = ['Temple base', 'Temple gate', 'Stairway', 'Columns', 'Sanctum', 'Spire', 'Palm canopy']
        draft_scene = {'title': 'Temple', 'background': '#161d30', 'objects': [
            {'name': name, 'shape': 'box', 'at': [0, i, 1], 'color': '#d4af37'} for i, name in enumerate(parts)]}
        fix = {'updates': [{'index': 0, 'metallic': .9, 'roughness': .24}], 'add': [], 'remove': []}
        with tempfile.TemporaryDirectory() as root:
            tools = core.ProjectTools(root, True, project_only=True)
            saved = Path(root, 'previous.blend')
            saved.write_bytes(b'old edition')
            artifact = json.loads(core.register_output(tools, saved.name))
            receipt = {'brief': brief, 'project': str(tools.root), 'name': saved.name, 'sha256': artifact['sha256']}
            history = [{'role': 'user', 'content': brief}, {'role': 'assistant', 'content': 'Done', 'scene_delivery': receipt},
                       {'role': 'user', 'content': where}, {'role': 'assistant', 'content': 'some irrelevant guessed path'},
                       {'role': 'user', 'content': again}, {'role': 'assistant', 'content': '[Interrupted]'}]
            self.assertTrue(scene_location_question(where))
            self.assertEqual(scene_creation_brief(finish, history), brief)
            self.assertTrue(scene_max_effort(finish, brief, history))
            _, build = self.blender(root)
            payloads, events = self.run_sequence(root, [response(json.dumps(draft_scene)), response(json.dumps(fix))],
                                                text=finish, history=history, build=build)
            self.assertEqual([p['format'] for p in payloads], [scene_kit.SCENE_FORMAT, scene_review.REVISION_FORMAT])
            self.assertIn('metallic material', payloads[-1]['messages'][-1]['content'])
            delivery = next(v for k, v in events if k == 'message' and 'scene_delivery' in v)
            self.assertEqual(delivery['scene_delivery']['review']['issues'], {})
            paths = saved_scene_locations(tools, brief, history + [delivery])
            for record in delivery['scene_delivery']['files']:
                self.assertIn(str(Path(root, record['name']).resolve()), paths)
            self.assertEqual(saved.read_bytes(), b'old edition')
            self.assertNotIn(saved.name, paths)

    def test_cut_off_scene_continues_with_only_new_parts_and_exports_once(self):
        import scene_review
        gate = {'name': 'Temple gate "east" [1]', 'shape': 'arch', 'at': [2, 0, 2], 'color': '#1133cc',
                'repeat': {'count': 5, 'step': [0, 2, 0]}}
        pond = {'name': 'Lotus pond', 'shape': 'sphere', 'at': [-2, 0, 0], 'color': '#227799'}
        prefix = json.dumps({'title': 'Temple with {braces}', 'up_axis': 'Z',
                             'background': '#eeeedd', 'objects': [gate]})[:-2] + ',{"name":"Unfinished'
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            payloads, events = self.run_sequence(root, [response(prefix, reason='length'),
                response(json.dumps({'objects': [gate, pond]}), reason='length')],
                text='Make a 3D scene of a temple in Blender', build=build)
            self.assertEqual(len(payloads), 2)
            self.assertEqual(payloads[1]['format'], scene_review.CONTINUATION_FORMAT)
            self.assertIn('Temple gate', payloads[1]['messages'][-1]['content'])
            self.assertEqual(len(built), 1)
            self.assertIn('Lotus pond', built[0])
            delivery = next(v['scene_delivery'] for k, v in events if k == 'message' and 'scene_delivery' in v)
            self.assertTrue(delivery['complete'])
            self.assertEqual(delivery['review']['authored_groups'], 2)
            self.assertEqual(len(self.replies(events)), 1)

    def test_interrupted_scene_continuation_saves_the_checked_geometry_as_partial(self):
        part = {'name': 'Temple gate', 'shape': 'arch', 'at': [0, 0, 2], 'color': '#1133cc'}
        first = json.dumps({'title': 'Temple', 'background': '#eeeeee', 'objects': [part]})[:-2] + ',{'
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            payloads, events = self.run_sequence(root, [response(first, reason='length'),
                response('{"objects":[{"name":"Interrupted', reason='length')],
                text='Make a 3D scene of a temple in Blender', build=build)
            self.assertEqual((len(payloads), len(built)), (2, 1))
            delivery = next(v['scene_delivery'] for k, v in events if k == 'message' and 'scene_delivery' in v)
            self.assertFalse(delivery['complete'])
            self.assertTrue((Path(root) / delivery['name']).is_file())
            self.assertIn('Temple gate', built[0])

    def test_scene_prefix_requires_a_real_top_level_object_list(self):
        import scene_review
        for text in ('', '{"title":"objects\\": [' , '{"other":{"objects":[{"name":"decoy"}]}, "objects":[',
                     '{"objects":[{"name":"missing fields"}, {'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                scene_review.read_scene_draft(text, True)

    def test_unusable_scene_revision_delivers_the_original_candidate_once(self):
        import scene_review
        scene = {'title': 'Golden temple', 'background': '#112233', 'objects': [
            {'name': 'Temple plinth', 'shape': 'box', 'at': [0, 0, 1], 'color': '#ffc030'}]}
        for second in ('incomplete', json.dumps({'updates': [], 'add': [], 'remove': []})):
            with self.subTest(second=second), tempfile.TemporaryDirectory() as root:
                built, build = self.blender(root)
                payloads, events = self.run_sequence(root, [response(json.dumps(scene)), response(second)],
                    text='Make a high-detail 3D scene of a golden temple in Blender', build=build)
                self.assertEqual(payloads[-1]['format'], scene_review.REVISION_FORMAT)
                self.assertEqual(len(built), 1)
                review = next(v['design_review'] for k, v in events if k == 'verification' and 'design_review' in v)
                self.assertIn('metal', review['issues'])
                self.assertIn('first checked', review['outcome'])

    def test_finish_restores_lunar_brief_and_rejects_a_tower_before_building(self):
        request = 'sir make a blender design max effort explosion on the moon, use all tools'
        continuation = 'ok finish sir you stopped you should of carried on'
        turns = [{'role': 'user', 'content': 'make a 3d design of your choice'},
                 {'role': 'assistant', 'content': 'Created an abstract sculpture.'},
                 {'role': 'user', 'content': request},
                 {'role': 'assistant', 'content': 'Let me create a futuristic tower.'},
                 {'role': 'user', 'content': 'oh sir many errors but did you save any scene .blend ?'},
                 {'role': 'assistant', 'content': 'A file named tower.blend exists.'}]
        wrong = {'title': 'Lunar impact', 'objects': [
            {'shape': 'box', 'name': 'Tower floor', 'at': [0, 0, i], 'color': '#444444'} for i in range(4)]}
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            requests, events = self.run_sequence(root, [response(json.dumps(wrong)) for _ in range(2)],
                                                 text=continuation, history=turns, build=build)
            self.assertTrue(all(item['format'] == scene_kit.SCENE_FORMAT for item in requests))
            self.assertIn(request, requests[0]['messages'][-1]['content'])
            self.assertIn('both the lunar surface', requests[1]['messages'][-1]['content'])
            self.assertEqual(len(built), 1)
            self.assertIn('Lunar crater rim', built[0])
            self.assertIn('Impact dust arc', built[0])
            self.assertIn('Lunar impact flash', self.replies(events)[-1])
            completion = next(value for kind, value in events if kind == 'message' and 'scene_delivery' in value)
            receipt = completion['scene_delivery']
            self.assertEqual(receipt['brief'], request)
            # A verified delivery in this task can be returned after app restart without a model or a second build.
            turns = turns + [{'role': 'user', 'content': continuation}, completion]
            requests, replay = self.run_sequence(root, [], text='finish please', history=turns, build=build)
            self.assertFalse(requests)
            self.assertEqual(len(built), 1)
            self.assertIn('already complete', self.replies(replay)[-1])
            Path(root, receipt['name']).write_bytes(b'changed later')
            self.assertIsNone(core.verified_scene_delivery(request, turns, core.ProjectTools(root, True)))

    def test_unsupported_named_subject_is_not_replaced_by_an_existing_or_random_scene(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'previous.blend').write_bytes(b'unrelated previous file')
            wrong = {'title': 'Violin', 'objects': [{'shape': 'box', 'name': 'Tower'}]}
            _, events = self.run_sequence(root, [response(json.dumps(wrong)) for _ in range(2)],
                                         text='Make a 3D model of a violin', blender=None)
            self.assertEqual(Path(root, 'previous.blend').read_bytes(), b'unrelated previous file')
            self.assertFalse(list(Path(root).glob('*.glb')))
        self.assertIn('no matching design', self.replies(events)[-1])
        self.assertFalse(any(kind == 'artifact' for kind, _ in events))
        self.assertEqual([value['state'] for kind, value in events if kind == 'goal_checkpoint'][-1], 'paused')

    def test_photorealism_request_keeps_a_stylized_starter_partial_across_resume(self):
        prompt = 'sir make a blender design max effort explosion on the moon super reallastic, use all tools'
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            failures = [response(draft('import bpy\nx = (')) for _ in range(2)] + [response('{}'), response('{}')]
            _, events = self.run_sequence(root, list(failures), text=prompt, build=build)
            final = next(value for kind, value in events if kind == 'message' and 'scene_delivery' in value)
            self.assertIn('stylized starting scene', final['content'])
            self.assertFalse(final['scene_delivery']['complete'])
            self.assertEqual([value['state'] for kind, value in events if kind == 'goal_checkpoint'][-1], 'paused')
            turns = [{'role': 'user', 'content': prompt}, final]
            tools = core.ProjectTools(root, True)
            self.assertIsNone(core.verified_scene_delivery(prompt, turns, tools))
            self.assertIsNotNone(core.verified_scene_delivery(prompt, turns, tools, complete=False))
            _, retried = self.run_sequence(root, list(failures), text='finish sir', history=turns, build=build)
            self.assertEqual(len(built), 1)
            self.assertIn('saved starting scene', self.replies(retried)[-1])
            self.assertNotIn(('status', 'Ready'), retried)

    def test_native_build_checks_the_subject_of_reopened_geometry_before_committing(self):
        prompt = 'Create a Blender design of a realistic lunar impact flash.'
        actual_names = ['Tower']
        def build(engine, executable, arguments, timeout):
            directory = Path(arguments[-1]).parent
            (directory / 'verified.blend').write_bytes(b'BLENDER fixture')
            (directory / 'geometry-names.json').write_text(json.dumps(actual_names), encoding='utf-8')
            return 'Exit 0\n'
        with tempfile.TemporaryDirectory() as root:
            tools = core.ProjectTools(root, True)
            with patch.object(tools, '_engine_command', side_effect=build):
                with self.assertRaisesRegex(ValueError, 'both the lunar surface'):
                    tools.build_blender_scene('fixture', GOOD, brief=prompt)
                self.assertFalse(list(Path(root).glob('*.blend')))
                actual_names[:] = ['LunarCraterRim', 'Impact_Flash']
                output = tools.build_blender_scene('fixture', GOOD, brief=prompt)
                self.assertTrue(output.is_file())

    def test_until_done_preserves_stylized_artifact_and_asks_about_requested_realism(self):
        prompt='Make a super realistic Blender scene of an explosion on the moon.'
        with tempfile.TemporaryDirectory() as root:
            built,build=self.blender(root)
            failures=[response(draft('import bpy\nx = (')) for _ in range(2)] + [response('{}'),response('{}')]
            _,events=self.run_sequence(root,failures,text=prompt,build=build,performance={'work_session_minutes':-1})
            delivery=next(v for k,v in events if k=='message' and 'scene_delivery' in v)
            self.assertFalse(delivery['scene_delivery']['complete'])
            self.assertTrue((Path(root)/delivery['scene_delivery']['name']).is_file())
            self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'awaiting answer')
            questions=[v['question'] for k,v in events if k=='question_pending']
            self.assertEqual(len(questions),1)
            self.assertIn('keep the saved stylized scene',questions[0])

    def test_syntax_error_reports_line_and_caret_then_the_correction_builds(self):
        broken = 'import bpy\nbpy.ops.mesh.primitive_cube_add(\nbpy.ops.mesh.primitive_uv_sphere_add()\n'
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            payloads, events = self.run_sequence(root, [response(draft(broken)), response(draft(GOOD))], build=build)
        feedback = payloads[1]['messages'][-1]['content']
        self.assertIn('Python syntax error in scene.py, line 2, column 32', feedback)
        self.assertIn('bpy.ops.mesh.primitive_cube_add(', feedback)
        self.assertIn('^', feedback)
        self.assertNotIn('<', feedback.split('Python syntax error')[1])
        self.assertEqual(built, [GOOD])
        self.assertIn(('status', 'Ready'), events)
        self.assertIn('needed 2 attempts', self.replies(events)[-1])

    def test_the_second_attempt_is_not_an_identical_request(self):
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root)
            payloads, _ = self.run_sequence(root, [response(draft('import bpy\nx = (')), response(draft(GOOD))], build=build)
        self.assertEqual(payloads[0]['options']['temperature'], 0)
        self.assertGreater(payloads[1]['options']['temperature'], 0)

    def test_cut_off_file_is_continued_instead_of_discarded(self):
        body = 'import bpy\n' + ''.join(f'bpy.ops.mesh.primitive_cube_add(location=({i}, 0, 0))\n' for i in range(40))
        whole = draft(body)
        cut = whole[:len(whole) // 2]
        saved = core.whole_lines(core.read_draft(cut, truncated=True).content)
        rest = body[len(saved):]
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            payloads, events = self.run_sequence(root, [response(cut, reason='length'), response(draft(rest))], build=build)
        self.assertEqual(built, [body])
        self.assertIn('Continue from the line after this excerpt', payloads[1]['messages'][-1]['content'])
        self.assertGreaterEqual(payloads[1]['options']['num_predict'], payloads[0]['options']['num_predict'])
        self.assertTrue(any(kind == 'status' and 'Asking the model to continue (1 of 4)' in value for kind, value in events))
        self.assertIn(('status', 'Ready'), events)

    def test_fenced_code_and_wrapped_json_are_accepted(self):
        for reply in ('Here is the scene:\n```python\n' + GOOD + '```\nEnjoy!', 'Sure.\n```json\n' + draft(GOOD) + '\n```'):
            with self.subTest(reply=reply[:20]), tempfile.TemporaryDirectory() as root:
                built, build = self.blender(root)
                _, events = self.run_sequence(root, [response(reply)], build=build)
                self.assertEqual(built, [GOOD])
                self.assertIn(('status', 'Ready'), events)

    def test_calls_the_app_makes_itself_are_removed_before_blender_runs(self):
        script = GOOD + 'bpy.ops.render.render(write_still=True)\nbpy.ops.wm.save_as_mainfile(filepath="x.blend")\n'
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            self.run_sequence(root, [response(draft(script))], build=build)
        self.assertNotIn('bpy.ops.render.render(write_still', built[0].replace('pass  # bpy.ops.render.render() removed', ''))
        self.assertIn('pass  # bpy.ops.wm.save_as_mainfile() removed', built[0])
        compile(built[0], 'scene.py', 'exec')

    def test_blender_runtime_error_is_fed_back_as_the_real_error(self):
        problem = ('Blender ran the script and Python raised: RuntimeError: Operator bpy.ops.object.mode_set.poll() failed, '
                   'context is incorrect\nAt scene.py line 2:\n    bpy.ops.object.mode_set(mode="EDIT")')
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root, accept=lambda source: True if 'mode_set' not in source else problem)
            payloads, events = self.run_sequence(root, [
                response(draft('import bpy\nbpy.ops.object.mode_set(mode="EDIT")\n')), response(draft(GOOD))], build=build)
        self.assertIn('context is incorrect', payloads[1]['messages'][-1]['content'])
        self.assertIn('At scene.py line 2', payloads[1]['messages'][-1]['content'])
        self.assertEqual(len(built), 2)
        self.assertIn(('status', 'Ready'), events)

    def test_failed_scripts_fall_back_to_the_models_scene_description(self):
        design = {'title': 'Frosty square', 'background': '#101830', 'objects': [
            {'shape': 'plane', 'at': [0, 0, 0], 'size': [30, 30, 0], 'color': '#eef4fb'},
            {'shape': 'box', 'at': [0, 0, 1], 'size': [2, 2, 2], 'color': '#b5553c'},
            {'shape': 'cone', 'at': [0, 0, 3], 'radius': 1.6, 'height': 1.5, 'color': '#ffffff'},
            {'shape': 'sphere', 'at': [3, 0, 0.5], 'radius': 0.5, 'color': '#ffffff', 'ring': {'count': 6, 'radius': 4}}]}
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root, accept=lambda source: True if 'build_in_blender' in source else 'Model script failed')
            payloads, events = self.run_sequence(root, [response(draft(GOOD)) for _ in range(4)] + [response(json.dumps(design))],
                                                 build=build)
            produced = sorted(path.name for path in Path(root).iterdir())
        self.assertEqual(len(payloads), 5)
        self.assertEqual(payloads[4]['format'], scene_kit.SCENE_FORMAT)
        self.assertIn('Design the requested 3D scene as data', payloads[4]['messages'][-1]['content'])
        self.assertIn('build_in_blender(SCENE)', built[-1])
        self.assertTrue(any(name.endswith('-preview.png') for name in produced), produced)
        reply = self.replies(events)[-1]
        self.assertIn('Built from the scene design the model wrote', reply)
        self.assertIn('Frosty square', reply)
        self.assertEqual([value['state'] for kind, value in events if kind == 'goal_checkpoint'][-1], 'completed')

    def test_when_every_model_route_fails_the_built_in_generator_still_delivers_and_says_so(self):
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root, accept=lambda source: True if 'build_in_blender' in source else 'Model script failed')
            sequence = [response(draft('import bpy\nx = (')) for _ in range(4)] + [response('not json'), response('{"objects": []}')]
            payloads, events = self.run_sequence(root, sequence, build=build)
        self.assertEqual(len(payloads), 6)
        reply = self.replies(events)[-1]
        self.assertIn('did not produce a working scene in 6 attempts', reply)
        self.assertIn('built-in design, not the model’s own', reply)
        self.assertIn('Winter evening in Nottingham', reply)
        self.assertIn('Python syntax error in scene.py, line 2', reply)
        self.assertIn(('status', 'Ready'), events)
        self.assertFalse(any(kind == 'status' and 'task unfinished' in value for kind, value in events))

    def test_without_blender_the_scene_is_a_checked_glb_with_a_viewer(self):
        design = {'title': 'Portal', 'background': '#000010', 'objects': [
            {'shape': 'torus', 'at': [0, 0, 3], 'radius': 2, 'tube': 0.2, 'color': '#00e5ff', 'glow': 5, 'rotate': [90, 0, 0]},
            {'shape': 'cylinder', 'at': [0, 0, 0], 'radius': 6, 'height': 0.4, 'color': '#222233'},
            {'shape': 'crystal', 'at': [0, 0, 1], 'radius': 0.4, 'height': 2, 'color': '#b388ff', 'ring': {'count': 8, 'radius': 4}},
            {'shape': 'gem', 'at': [0, 0, 3], 'radius': 0.5, 'color': '#ffffff', 'glow': 8}]}
        with tempfile.TemporaryDirectory() as root:
            payloads, events = self.run_sequence(root, [response(json.dumps(design))], blender=None,
                                                 text='make a 3d design anything you want make it wow cool etc extreme effort')
            files = {path.suffix: path for path in Path(root).iterdir() if path.is_file()}
            self.assertEqual(scene_kit.check_glb(files['.glb'].read_bytes())['objects'], 11)
            page = files['.html'].read_text(encoding='utf-8')
        self.assertEqual(len(payloads), 1)
        self.assertNotIn('tools', payloads[0])
        self.assertNotIn('http://', page)
        self.assertNotIn('https://', page)
        self.assertIn('Blender was not found on this computer', self.replies(events)[-1])
        verification = [value for kind, value in events if kind == 'verification'][-1]
        self.assertEqual(verification['status'], 'passed')
        self.assertIn('read back', verification['summary'])
        self.assertTrue(any(kind == 'artifact' and value.get('auto_open') for kind, value in events))

    def test_a_stale_blender_path_in_settings_does_not_end_the_request(self):
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            with patch('engine_discovery.find_blender', side_effect=ValueError('The configured Blender executable does not exist.')):
                tools_events = []
                payloads = []

                def stream(url, payload, cancel):
                    payloads.append(payload)
                    return iter([response(draft(GOOD))])
                tools = core.ProjectTools(root, True)
                with patch.object(core, 'stream_chat', side_effect=stream), patch.object(core, 'model_supports_vision', return_value=False), \
                        patch('engine_discovery.discover_blender', return_value='blender-fixture'), \
                        patch.object(tools, 'build_blender_scene', side_effect=build):
                    core._run_agent('fixture', 'fixture', [{'role': 'user', 'content': SCENE_REQUEST}], root, True,
                                    threading.Event(), lambda kind, value: tools_events.append((kind, value)), 16,
                                    {'effort': 'high'}, tools)
        self.assertEqual(built, [GOOD])
        self.assertIn(('status', 'Ready'), tools_events)

    def test_missing_blender_is_installed_when_the_user_allows_it(self):
        with tempfile.TemporaryDirectory() as root:
            built, build = self.blender(root)
            with patch('engine_install.ensure_engine', return_value='blender-installed') as install:
                payloads, events = self.run_sequence(root, [response(draft(GOOD))], blender=None, build=build,
                                                     performance={'auto_install': True})
        install.assert_called_once()
        self.assertEqual(install.call_args.args[0], 'blender')
        self.assertEqual(built, [GOOD])
        self.assertIn(('status', 'Ready'), events)

    def test_installs_never_run_unless_the_setting_is_on(self):
        with tempfile.TemporaryDirectory() as root, patch('engine_install.ensure_engine') as install:
            self.run_sequence(root, [response('{"objects": []}'), response('{"objects": []}')], blender=None)
        install.assert_not_called()


class FileDraftTests(Harness, unittest.TestCase):
    def test_long_page_is_written_from_two_parts(self):
        page = '<!DOCTYPE html>\n<html>\n<body>\n' + ''.join(f'<p>Line {i}</p>\n' for i in range(60)) + '</body>\n</html>\n'
        whole = json.dumps({'path': 'index.html', 'content': page})
        cut = whole[:len(whole) * 2 // 3]
        saved = core.whole_lines(core.read_draft(cut, truncated=True).content)
        with tempfile.TemporaryDirectory() as root:
            _, events = self.run_sequence(root, [
                response("I'll create the page."), response(cut, reason='length'),
                response(json.dumps({'path': 'index.html', 'content': page[len(saved):]})),
                response('Saved index.html and checked its structure.')], text='Create a web page')
            self.assertEqual(Path(root, 'index.html').read_text(encoding='utf-8'), page)
        self.assertIn(('status', 'Ready'), events)

    def test_paths_outside_the_project_are_never_written_by_any_reply_shape(self):
        with tempfile.TemporaryDirectory() as root:
            _, events = self.run_sequence(root, [
                response("I'll create the page."),
                response('{"path": "../escaped.html", "content": "<body>\\npartial\\nmore', reason='length'),
                response(json.dumps({'path': '../escaped.html', 'content': '</body>\n'})),
                response(json.dumps({'path': '.hidden/x.html', 'content': '<body>x</body>'})),
                response('```html\n<body>y</body>\n```'),
                response(json.dumps({'path': 'C:\\Windows\\x.html', 'content': '<body>z</body>'}))],
                text='Create a web page')
            self.assertEqual([path.name for path in Path(root).iterdir() if path.name != '.talktoai-code'], [])
            self.assertFalse(Path(root).parent.joinpath('escaped.html').exists())
        self.assertFalse(any(kind == 'change' for kind, _ in events))
        self.assertNotIn(('status', 'Ready'), events)

    def test_a_continuation_cannot_redirect_the_file_it_is_finishing(self):
        page = '<!DOCTYPE html>\n<html>\n<body>\n<p>one</p>\n<p>two</p>\n</body>\n</html>\n'
        whole = json.dumps({'path': 'index.html', 'content': page})
        cut = whole[:whole.index('<p>two')]
        saved = core.whole_lines(core.read_draft(cut, truncated=True).content)
        with tempfile.TemporaryDirectory() as root:
            self.run_sequence(root, [
                response("I'll create the page."), response(cut, reason='length'),
                response(json.dumps({'path': 'other/elsewhere.html', 'content': page[len(saved):]})),
                response(calls=[call('run_checks')]), response('Saved the page and checked its structure.')],
                text='Create a web page')
            self.assertEqual(Path(root, 'index.html').read_text(encoding='utf-8'), page)
            self.assertFalse(Path(root, 'other').exists())

    def test_failure_tells_the_user_what_happened(self):
        with tempfile.TemporaryDirectory() as root:
            _, events = self.run_sequence(root, [response("I'll create the page.")] + [response('I cannot.') for _ in range(4)],
                                          text='Create a web page', effort='high')
        reply = self.replies(events)[-1]
        self.assertIn('did not return a complete file in 4 attempts', reply)
        self.assertIn('The reply did not contain the file', reply)
        self.assertTrue(any(kind == 'status' and 'task unfinished' in value for kind, value in events))

    def test_cut_off_write_tool_call_becomes_a_continuable_file_reply(self):
        script = "print('hello')\n"
        with tempfile.TemporaryDirectory() as root:
            payloads, events = self.run_sequence(root, [
                response(calls=[call('write_file', path='tool.py', content='print(')], reason='length'),
                response(json.dumps({'path': 'tool.py', 'content': script})),
                response(calls=[call('run_checks')]),
                response('Saved tool.py; its syntax check passed.')], text='Improve this project')
            self.assertEqual(Path(root, 'tool.py').read_text(encoding='utf-8'), script)
        self.assertNotIn('tools', payloads[1])
        self.assertIn('"tool.py"', payloads[1]['messages'][-1]['content'])
        self.assertFalse(any(kind == 'tool' and value['args'].get('content') == 'print(' for kind, value in events))

    def test_standard_effort_keeps_the_earlier_limits(self):
        with tempfile.TemporaryDirectory() as root:
            payloads, events = self.run_sequence(root, [
                response("I'll create the page."),
                response(json.dumps({'path': 'index.html', 'content': '<body>partial</body>'}), reason='length'),
                response(json.dumps({'path': '../escaped.html', 'content': '<body>also invalid</body>'}))],
                text='Create a web page', rounds=4, effort=None)
            self.assertFalse(Path(root, 'index.html').exists())
        self.assertEqual(len(payloads), 3)
        self.assertEqual(payloads[1]['options']['num_predict'], 3072)


class QuestionTests(Harness, unittest.TestCase):
    def test_question_does_not_stop_the_run_when_the_user_chose_to_carry_on(self):
        question = 'What name should I use in the greeting?'
        with tempfile.TemporaryDirectory() as root:
            payloads, events = self.run_sequence(root, [
                response(calls=[call('ask_user', question=question)]),
                response(calls=[call('write_file', path='hello.py', content="print('Hello')\n")]),
                response('Created hello.py using a generic greeting because no name was given.')],
                text='Create a Python script that prints a greeting.', performance={'questions': 'continue'})
            self.assertTrue(Path(root, 'hello.py').is_file())
        self.assertIn(('question_open', {'question': question}), events)
        self.assertNotIn(('status', 'Waiting for your answer'), events)
        answer = next(message for message in payloads[1]['messages'] if message.get('tool_name') == 'ask_user')
        self.assertIn('Do not guess about anything destructive', answer['content'])
        shown = next(value for kind, value in events if kind == 'message' and value.get('tool_calls'))
        self.assertIn(question, shown['content'])

    def test_question_still_waits_by_default_and_after_three_unanswered_ones(self):
        question = 'Which file?'
        with tempfile.TemporaryDirectory() as root:
            _, events = self.run_sequence(root, [response(calls=[call('ask_user', question=question)])],
                                          text='Fix the project')
            self.assertIn(('status', 'Waiting for your answer'), events)
            _, events = self.run_sequence(root, [response(calls=[call('ask_user', question=question + str(i))]) for i in range(4)],
                                          text='Fix the project', performance={'questions': 'continue'})
        self.assertIn(('status', 'Waiting for your answer'), events)
        self.assertEqual(sum(kind == 'question_open' for kind, _ in events), 3)


class BudgetTests(Harness, unittest.TestCase):
    def test_file_reply_gets_room_and_a_short_system_prompt(self):
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root)
            payloads, _ = self.run_sequence(root, [response(draft(GOOD))], build=build, performance={'num_ctx': 32768})
        self.assertEqual(payloads[0]['options']['num_predict'], 8192)
        system = payloads[0]['messages'][0]['content']
        self.assertLess(len(system), 2500)
        self.assertIn('TalkToAi operating policy', system)
        self.assertEqual(payloads[0]['format'], core.NEW_FILE_FORMAT)

    def test_small_context_gets_the_largest_reply_that_fits(self):
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root)
            payloads, _ = self.run_sequence(root, [response(draft(GOOD))], build=build, performance={'num_ctx': 8192})
        self.assertGreater(payloads[0]['options']['num_predict'], 3072)
        self.assertLess(payloads[0]['options']['num_predict'], 8192)

    def test_step_budget_extends_itself_while_work_progresses(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'a.txt').write_text('one', encoding='utf-8')
            Path(root, 'b.txt').write_text('two', encoding='utf-8')
            payloads, events = [], []
            sequence = [response(calls=[call('read_file', path='a.txt')]), response(calls=[call('read_file', path='b.txt')]),
                        response('Both files were read.')]

            def stream(url, payload, cancel):
                payloads.append(payload)
                return iter([sequence.pop(0)])
            with patch.object(core, 'stream_chat', side_effect=stream), patch.object(core, 'model_supports_vision', return_value=False):
                core._run_agent('fixture', 'fixture', [{'role': 'user', 'content': 'What do a.txt and b.txt say?'}], root, False,
                                threading.Event(), lambda kind, value: events.append((kind, value)), 2, {'effort': 'high'},
                                core.ProjectTools(root, False))
        self.assertEqual(len(payloads), 3)
        self.assertIn(('status', 'Ready'), events)
        self.assertTrue(any(kind == 'status' and 'continuing automatically' in value for kind, value in events))

    def test_api_models_are_not_sent_local_options(self):
        provider = type('Profile', (), {'supports_vision': False, 'label': 'API', 'model': 'fixture'})()
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root)
            payloads, _ = self.run_sequence(root, [response('', reason='length'), response(draft(GOOD))], build=build,
                                            provider=provider, performance={'ollama_options': {'num_thread': 6}})
        self.assertNotIn('format', payloads[0])
        self.assertNotIn('num_thread', payloads[0]['options'])
        self.assertEqual(payloads[1]['options']['reasoning_ceiling'], 'low')

    def test_local_tuning_options_reach_the_local_model_only_from_the_allowed_list(self):
        with tempfile.TemporaryDirectory() as root:
            _, build = self.blender(root)
            payloads, _ = self.run_sequence(root, [response(draft(GOOD))], build=build,
                                            performance={'ollama_options': {'num_thread': 6, 'num_ctx': 99, 'stop': ['x']}})
        self.assertEqual(payloads[0]['options']['num_thread'], 6)
        self.assertNotEqual(payloads[0]['options']['num_ctx'], 99)
        self.assertNotIn('stop', payloads[0]['options'])


if __name__ == '__main__':
    unittest.main()
