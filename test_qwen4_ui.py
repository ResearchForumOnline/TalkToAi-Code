"""Exercise the large-model button and both native composer paths."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import agent_core
import model_library_dialog as ui
import studio
import test_chat_ui
import test_model_library_dialog
from providers import ProviderProfile, configure_request, forget_session_api_key, store_api_key
from qwen4_runtime import QWEN4_FILES, QWEN4_MODEL, QWEN4_REPO, QWEN4_REVISION


class Qwen4UITests(unittest.TestCase):
    def test_native_hidden_reasoning_reports_one_activity_signal_without_its_text(self):
        from conversation import conversational_reply
        from provider_stream import StreamResult
        frame = {'choices':[{'delta':{'reasoning_content':'private local reasoning'}}]}
        result = StreamResult()
        signal = list(result.chat_events(frame, False, report_local_activity=True))
        self.assertEqual(signal, [{'_local_reasoning_started':True}])
        self.assertEqual(list(result.chat_events(frame, False, report_local_activity=True)), [])
        self.assertEqual(list(StreamResult().chat_events(frame, False)), [])
        events = []
        stream = signal + [{'_heartbeat':True, 'silent_seconds':15},
                           {'message':{'content':'Ready'}, 'done':True, 'done_reason':'stop'}]
        conversational_reply('http://127.0.0.1:18291/v1', QWEN4_MODEL, [{'role':'user','content':'Say ready'}],
                             threading.Event(), lambda kind, data: events.append((kind,data)), {'effort':'low'},
                             lambda *_: iter(stream))
        self.assertTrue(any(kind == 'model_wait' and data['phase'] == 'model_processing' for kind,data in events))
        self.assertNotIn('private local reasoning', repr(events))

    def test_native_scene_drafts_use_the_complete_scene_schema_and_file_budget(self):
        import scene_kit
        from test_scene_pipeline import Harness, response

        profile = ProviderProfile('Qwen4', 'http://127.0.0.1:18291/v1', QWEN4_MODEL,
                                  engine='llama.cpp', max_output_tokens=4096, cost_tier='self_hosted')
        with tempfile.TemporaryDirectory() as folder, patch('qwen4_runtime.owns_local_profile', return_value=True):
            payloads, _ = Harness().run_sequence(folder, [response('{}')], text='Create a 3D scene of a golden temple.',
                                                 effort='low', blender=None, rounds=1, provider=profile)
        payload = payloads[0]
        request = configure_request(profile, dict(payload), payload['options'])
        self.assertEqual(request['response_format']['json_schema']['schema'], scene_kit.SCENE_FORMAT)
        self.assertNotIn('format', request)
        self.assertNotIn('tools', request)
        self.assertGreater(request['max_tokens'], 1536)
        self.assertLessEqual(request['max_tokens'], profile.max_output_tokens)
        self.assertEqual(configure_request(profile, {'format':'json'}, {})['response_format'], {'type':'json_object'})
        self.assertEqual(request['reasoning_budget_tokens'], request['max_tokens'] // 8)
        for level, expected in [('high', 1024), ('xhigh', 1365)]:
            options = {'reasoning_effort':level, 'num_predict':4096, 'native_file_draft':True}
            budgeted = configure_request(profile, {'format':scene_kit.SCENE_FORMAT}, options)
            self.assertEqual(budgeted['chat_template_kwargs']['reasoning_effort'], level)
            self.assertEqual(budgeted['reasoning_budget_tokens'], expected)
        self.assertNotIn('reasoning_budget_tokens', configure_request(profile, {'format':scene_kit.SCENE_FORMAT}, {}))
        self.assertNotIn('reasoning_budget_tokens', configure_request(profile, {}, {'reasoning_effort':'high'}))

    def test_native_progress_reports_real_processed_and_cached_token_counts(self):
        from provider_stream import _prompt_progress
        self.assertEqual(_prompt_progress({'prompt_progress':{'total':640,'processed':420,'cache':390}}),
                         'Reading the conversation · 420 / 640 input tokens · 390 reused')
        self.assertEqual(_prompt_progress({'prompt_progress':{'total':20,'processed':21,'cache':0}}), '')

    def test_real_gguf_template_supports_only_off_low_high_and_xhigh(self):
        profile = ProviderProfile('Qwen4', 'http://127.0.0.1:18291/v1', QWEN4_MODEL, engine='llama.cpp',
                                  cost_tier='self_hosted')
        for options, expected in [({}, 'high'), ({'reasoning_effort':'medium'}, 'low'),
                                  ({'reasoning_effort':'max'}, 'xhigh'), ({'reasoning_effort':'off'}, 'off'),
                                  ({'reasoning_effort':'xhigh','reasoning_ceiling':'medium'}, 'low')]:
            with self.subTest(options=options):
                request = configure_request(profile, {}, options)
                self.assertEqual(request['chat_template_kwargs']['reasoning_effort'], expected)
                if expected == 'off':
                    self.assertIs(request['chat_template_kwargs']['enable_thinking'], False)

    def test_preset_verifies_selected_root_then_selects_large_without_ollama(self):
        case = test_model_library_dialog.ModelDialogTests()
        case.setUpClass()
        self.addCleanup(case.doCleanups)
        case.setUp()
        with patch.object(ui, 'prepare_qwen4', return_value=case.root / 'first.gguf') as setup, \
                patch.object(ui, 'require_model_runtime') as ollama:
            case.dialog.qwen4_button.click()
            case.run_worker()
            self.assertEqual(setup.call_args.args[0], case.root)
            case.selected.assert_called_once_with(QWEN4_MODEL, 'local_large')
            ollama.assert_not_called()
            self.assertEqual(case.dialog.progress.value(), 100)
            case.dialog._finished(('files', QWEN4_REPO, QWEN4_REVISION, list(QWEN4_FILES), QWEN4_FILES[0].name))
            case.dialog.install.setChecked(True)
            with patch.object(case.dialog, '_setup_qwen4') as from_hub:
                case.dialog.download.click()
                from_hub.assert_called_once()

    def test_real_composers_dispatch_and_replay_code_evidence_through_the_native_profile(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, self.headers.get('Authorization'), body))
                if body.get('tools') and not any(m.get('role') == 'tool' for m in body['messages']):
                    message = {'role':'assistant', 'content':'', 'tool_calls':[{'id':'read-1', 'type':'function',
                               'function':{'name':'read_file', 'arguments':json.dumps({'path':'evidence.txt'})}}]}
                else:
                    message = {'role':'assistant', 'content':'Read Qwen4 fixture evidence.' if body.get('tools') else '5'}
                data = json.dumps({'choices':[{'message':message, 'finish_reason':'tool_calls' if message.get('tool_calls') else 'stop'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.05}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        case = test_chat_ui.ChatUITests()
        case.setUpClass()
        self.addCleanup(case.doCleanups)
        case.setUp()
        window = case.w
        self.assertEqual(window.config['local_large_model'], studio.QWEN4_RESEARCH_MODEL)
        self.assertEqual(window.config['local_model'], studio.DEFAULT_LOCAL_MODEL)
        url = f'http://127.0.0.1:{server.server_port}/v1'
        profile = ProviderProfile('Qwen4', url, QWEN4_MODEL, engine='llama.cpp', cost_tier='self_hosted')
        store_api_key(profile, 'fixture-private-key')
        self.addCleanup(forget_session_api_key, profile)
        case.enterContext(patch.object(studio, 'qwen4_weights', return_value=case.root/'installed.gguf'))
        native = case.enterContext(patch.object(window, 'qwen4_profile', return_value=(profile,
                                  {'url':url, 'model':QWEN4_MODEL, 'route':'local_large', 'engine':'llama.cpp', 'reason':'fixture'})))
        window._select_downloaded_model(QWEN4_MODEL, 'local_large')
        case.submit('What is 2 + 3?')
        case.wait_for(lambda: not window.busy, timeout=15)
        self.assertEqual(window.task['messages'][-1]['content'], '5')
        window.switch_workspace('code')
        window.task['project'] = str(case.root)
        (case.root/'evidence.txt').write_text('Qwen4 fixture evidence', encoding='utf-8')
        case.enterContext(patch.object(window, 'prepare_task_target', return_value=True))
        case.enterContext(patch.object(studio, 'run_agent', agent_core.run_agent_zero))
        case.enterContext(patch.object(agent_core, 'load_project_instructions', return_value=''))
        case.submit('Inspect the project and report the contents of the evidence file.')
        case.wait_for(lambda: not window.busy, timeout=15)
        self.assertIn('Read Qwen4 fixture evidence.', window.transcript.toPlainText())
        self.assertTrue(any(any(m.get('role') == 'tool' and 'Qwen4 fixture evidence' in str(m.get('content'))
                                for m in req['messages']) for _, _, req in requests))
        self.assertTrue(all(path == '/v1/chat/completions' and key == 'Bearer fixture-private-key'
                            and req['model'] == QWEN4_MODEL for path, key, req in requests))
        self.assertEqual(native.call_count, 2)
        self.assertIsNone(agent_core.ACTIVE_PROVIDER)
        case.local.assert_not_called()

    def test_read_only_workers_only_accept_an_app_owned_native_session(self):
        from qwen4_runtime import _live_profiles, owns_local_profile
        url = 'http://127.0.0.1:18290/v1'
        trusted = ProviderProfile('Qwen4', url, QWEN4_MODEL, engine='llama.cpp', cost_tier='self_hosted')
        other = ProviderProfile('Another endpoint', url, QWEN4_MODEL, engine='llama.cpp', cost_tier='self_hosted')
        self.assertFalse(owns_local_profile(other, url, QWEN4_MODEL))
        process = Mock()
        process.poll.return_value = None
        _live_profiles[trusted] = process
        self.addCleanup(_live_profiles.pop, trusted, None)
        self.assertTrue(owns_local_profile(trusted, url, QWEN4_MODEL))
        self.assertFalse(owns_local_profile(trusted, url+'/mistyped', QWEN4_MODEL))
        self.assertFalse(owns_local_profile(trusted, url, 'unrelated-model'))
        self.assertFalse(owns_local_profile(other, url, QWEN4_MODEL))
        process.poll.return_value = 1
        self.assertFalse(owns_local_profile(trusted, url, QWEN4_MODEL))
