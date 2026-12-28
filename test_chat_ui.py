"""Exercise the native composer and real Ollama HTTP client with an isolated loopback server."""
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import studio


class ChatUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for key, path in [('HOME', self.root), ('STATE', self.root), ('SESSION', self.root / 'studio.json'),
                          ('CONNECTIONS', self.root / 'connections.json'), ('PROVIDERS', self.root / 'providers.json')]:
            self.stack.enter_context(patch.object(studio, key, path))
        for method in ('health', 'refresh_mail_status', 'install_tray'):
            self.stack.enter_context(patch.object(studio.Studio, method))
        self.hook = self.stack.enter_context(patch('studio.EscapeCancel')).return_value
        self.hook.arm.return_value = False
        self.w = self.make_window()
        self.local = self.stack.enter_context(patch('studio.ensure_local_model'))
        self.runtime = self.stack.enter_context(patch('studio.ensure_local_runtime'))
        self.tunnel = self.stack.enter_context(patch('studio.ensure_amd_tunnel'))
        self.agent = self.stack.enter_context(patch('studio.run_agent'))

    def test_spectramind_upgrade_only_changes_an_unused_research_default_once(self):
        v2 = studio.QWEN4_RESEARCH_MODEL
        for model, route, installed, seen, expected in [
                (v2, 'auto', None, False, 'spectramind-q'),
                (v2, 'auto', self.root / 'v2.gguf', False, v2),
                (v2, 'local_large', None, False, v2),
                (v2, 'auto', None, True, v2),
                ('my-custom-model', 'auto', None, False, 'my-custom-model')]:
            with self.subTest(model=model, route=route, installed=installed, seen=seen):
                config = dict(qwen4_catalog_seen=True, research_catalog_seen=True,
                              research_v2_catalog_seen=True, spectramind_q_catalog_seen=seen,
                              local_large_model=model, preferred_route=route)
                self.w.config_path.write_text(json.dumps(config), encoding='utf-8')
                with patch.object(studio, 'qwen4_weights', return_value=installed):
                    upgraded = self.make_window()
                self.assertEqual(upgraded.config['local_large_model'], expected)
                self.assertTrue(upgraded.config['spectramind_q_catalog_seen'])

    def test_zero_hands_a_build_to_code_without_running_a_voice_transcript(self):
        self.w.prompt.setPlainText('My unsent notes')
        original=self.w.task
        self.w.open_person()
        page=self.w.person
        link='https://github.com/example/demo/actions/runs/123'
        page.history=[{'role':'assistant','content':'Tests failed','sources':[{'url':link}]}]
        with patch.object(self.w,'send') as send:
            page.submit('Zero, ask Code to investigate this build')
            send.assert_not_called()
        self.assertEqual(self.w.workspace,'code')
        self.assertIsNot(self.w.task,original)
        self.assertEqual(original['draft'],'My unsent notes')
        self.assertEqual(self.w.prompt.toPlainText(),'investigate this build '+link)
        self.assertIn('press Send',page.history[-1]['content'])

    def make_window(self):
        window = studio.Studio()
        window.show()
        self.app.processEvents()
        def close():
            window.allow_quit = True
            window.close()
            window.deleteLater()
            self.app.processEvents()
        self.stack.callback(close)
        return window

    def panel(self,tab='github'):
        from connection_center import ConnectionCenter
        panel=ConnectionCenter(self.w,studio.STATE,studio.PROVIDERS,tab)
        self.stack.callback(panel.close)
        panel.show()
        self.app.processEvents()
        return panel

    def test_connections_in_chat_code_and_calls_route_without_inference(self):
        with patch.object(self.w,'connection_center') as setup:
            for space,phrase,target in [('chat','Set up Astra',('openai','')),
                                       ('code','Browse my GitHub repos',('github','browse')),
                                       ('quantum','Compare IonQ queues for 24 qubits',('ionq','compare:24'))]:
                self.w.workspace=space
                self.w.new_task()
                self.assertFalse(self.w.connections_button.isHidden())
                self.submit(phrase)
                setup.assert_called_with(*target)
                self.assertFalse(self.w.busy)
            self.w.open_person()
            page=self.w.person
            before=list(page.history)
            with patch.object(page.voice,'end') as end:
                page.submit('Zero, connect my GitHub')
                end.assert_called()
            setup.assert_called_with('github','')
            self.assertEqual(page.history,before)
        self.agent.assert_not_called()

    def test_connection_secret_never_enters_chat_draft_or_model(self):
        value='ghp_'+'exampleNOTaRealToken'*2
        with patch.object(self.w,'connection_center') as setup:
            self.w.prompt.setPlainText('my token is '+value)
            self.w.persist()
            self.assertNotIn(value,studio.SESSION.read_text(encoding='utf-8'))
            self.w.send()
            setup.assert_called_once_with('github','token')
            self.assertNotIn(value,str(self.w.task))
            self.assertFalse(self.w.prompt.toPlainText())
            self.w.open_person()
            page=self.w.person
            with patch.object(page,'warn'):
                page.submit(value)
            self.assertNotIn(value,str(page.history))
            self.assertFalse(self.w.busy)
        self.agent.assert_not_called()

    def test_repository_picker_validates_filters_and_hands_off_only_on_request(self):
        from PySide6.QtWidgets import QLineEdit
        panel=self.panel()
        token='github_pat_'+'a'*28
        self.assertTrue(all(f.echoMode()==QLineEdit.Password for f in (panel.token,panel.ai_key,panel.ion_key)))
        panel.token.setText(token)
        with patch('github_signin.account_name',side_effect=ValueError('Access denied')):
            panel.use_token()
            self.wait_for(lambda:panel.pending is None)
        self.assertFalse(getattr(self.w,'github_token',''))
        self.assertNotIn(token,panel.status.text())
        rows=[dict(name='example/demo',language='Python',private=True,url='https://github.com/example/demo')]
        panel.token.setText(token)
        with patch('github_signin.account_name',return_value='octocat'), \
                patch('github_connector.repositories',return_value=rows) as lookup:
            panel.use_token()
            self.wait_for(lambda:panel.pending is None)
            lookup.assert_called_once_with(token,page=1)
        self.assertEqual(self.w.github_token,token)
        self.assertEqual(panel.repos.count(),1)
        self.assertFalse(panel.go.isEnabled())
        panel.token.setText('different_invalid_test_token')
        with patch('github_signin.account_name',side_effect=ValueError('Access denied')):
            panel.use_token()
            self.wait_for(lambda:panel.pending is None)
        self.assertEqual(self.w.github_token,token)
        self.assertEqual(self.w.github_login,'octocat')
        panel.repos.setCurrentRow(0)
        panel.search.setText('absent')
        self.assertFalse(panel.go.isEnabled())
        panel.search.setText('python')
        panel.repos.setCurrentRow(0)
        panel.repo_action.setCurrentIndex(panel.repo_action.findData('failed_workflow'))
        self.assertIsNone(panel.launch)
        panel.go.click()
        self.assertEqual(panel.launch[:3],('repo','failed_workflow',rows[0]['url']))
        self.assertNotIn(token,studio.SESSION.read_text(encoding='utf-8'))
        self.agent.assert_not_called()

    def test_stopped_connection_ignores_late_sign_in(self):
        panel=self.panel()
        started=threading.Event()
        stop=threading.Event()
        def stalled(*args):
            started.set()
            stop.wait(2)
            return 'fake-token','someone'
        with patch('github_signin.connect',side_effect=stalled):
            panel.connect_github()
            self.wait_for(started.is_set)
            old=panel.pending
            panel.stop()
            stop.set()
            panel._done(old,('late','someone'),None)
        self.assertTrue(old.is_set())
        self.assertFalse(getattr(self.w,'github_token',''))
        self.assertTrue(panel.tabs.isEnabled())

    def test_astra_access_check_is_separate_from_selecting_paid_api(self):
        import providers
        panel=self.panel('openai')
        key='example-key-for-access-only'
        panel.ai_key.setText(key)
        panel.effort.setCurrentIndex(panel.effort.findData('max'))
        before=self.w.route.currentIndex()
        with patch.object(providers,'_SESSION_KEYS',{}), \
             patch.object(providers,'list_models',side_effect=[[],[providers.ASTRA_MODEL],[providers.ASTRA_MODEL]]) as models:
            panel.astra(True)
            self.wait_for(lambda:panel.pending is None)
            self.assertIn('did not list',panel.status.text())
            self.assertFalse(providers._SESSION_KEYS)
            panel.astra(False)
            self.wait_for(lambda:panel.pending is None)
            self.assertEqual(self.w.route.currentIndex(),before)
            self.assertFalse(providers._SESSION_KEYS)
            panel.astra(True)
            self.wait_for(lambda:panel.pending is None)
            self.assertEqual(models.call_args.kwargs,{'check_key':key})
            self.assertEqual(self.w.route.currentIndex(),studio.MODEL_ROUTES.index('provider'))
            chosen=next(p for p in self.w.provider_profiles if p.label==self.w.config['active_provider'])
            self.assertEqual(chosen.reasoning_effort,'max')
            self.assertEqual(providers.api_key(chosen),key)
            self.assertNotIn(key,studio.PROVIDERS.read_text(encoding='utf-8'))
            self.assertNotIn(key,self.w.config_path.read_text(encoding='utf-8'))
            self.assertFalse(panel.ai_key.text())
        self.agent.assert_not_called()

    def test_ionq_project_is_session_only_and_separate_from_public_telemetry(self):
        panel=self.panel('ionq')
        key='example-ionq-session-key'
        uid='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        panel.ion_key.setText(key)
        with patch('ionq_telemetry.recent_jobs',return_value=[(uid,'done','qpu.demo','today')]), \
             patch('ionq_telemetry.job_report',return_value='Shots: 500') as report:
            panel.jobs()
            self.wait_for(lambda:panel.pending is None)
            panel.refresh_job()
            self.wait_for(lambda:panel.pending is None)
            report.assert_called_once_with(uid,key)
        self.assertIn('500',panel.readout.toPlainText())
        panel.telemetry.setChecked(True)
        self.assertTrue(self.w.ionq_toggle.isChecked())
        self.assertNotIn(key,self.w.config_path.read_text(encoding='utf-8'))
        self.assertNotIn(uid,str(self.w.task))
        panel.clear_ionq()
        self.assertFalse(self.w.ionq_key)
        self.assertFalse(panel.job.count())

    def test_identity_in_chat_quantum_and_code_with_missing_folder(self):
        missing = self.root / 'deleted-project'
        for workspace in ('chat', 'quantum', 'code'):
            with self.subTest(workspace=workspace):
                self.w.workspace = workspace
                self.w.new_task(project=missing)
                self.w.route.setCurrentIndex(studio.MODEL_ROUTES.index('local_large'))
                self.w.prompt.setPlainText('Sir what LLM are you?')
                self.w.send()
                self.wait_for(lambda: not self.w.busy)
                answer = self.w.task['messages'][-1]['content']
                self.assertIn('spectramind-q', answer)
                self.assertIn('Quantum Zero' if workspace == 'quantum' else 'Agent Zero', answer)
                self.assertFalse(missing.exists())
        self.w.new_task()
        self.assertTrue(Path(self.w.task['project']).is_dir())
        self.assertTrue(Path(self.w.task['project']).is_relative_to(self.root))
        self.agent.assert_not_called()

    def test_local_about_answers_and_v14_do_not_start_a_model(self):
        self.w.workspace = 'chat'
        self.w.new_task()
        self.w.route.setCurrentIndex(studio.MODEL_ROUTES.index('local_large'))
        answers = []
        for text, expected in [('who and what are you?', 'Agent Zero'), ('what llm are you?', 'Fit 3'),
                               ('oh i see so tell me about yourself and what you can do?', 'AI Person'),
                               ('so you was trained using quantum research did you know that?', 'simulated quantum circuit'),
                               ('what is zchip?', 'simulated circuit'), ('what is v14?', '3629'),
                               ('what is v14 bit binary?', '3629'), ('what is zero boundary algebra?', 'six labels'),
                               ('what is zmath code?', 'New ZMath Code task'),
                               ('/v14', 'encode -7')]:
            self.w.prompt.setPlainText(text)
            self.w.send()
            self.wait_for(lambda: not self.w.busy)
            reply = self.w.task['messages'][-1]['content']
            self.assertIn(expected, reply)
            answers.append(reply)
        intro, model, capabilities = answers[:3]
        self.assertNotIn('spectramind-q', intro)
        self.assertIn('spectramind-q', model)
        self.assertNotIn('spectramind-q', capabilities)
        self.assertEqual(len({s.split('. ', 1)[0] for s in answers[:3]}), 3)
        self.agent.assert_not_called()
        self.runtime.assert_not_called()

    def test_only_the_native_fit3_route_adds_local_facts(self):
        from conversation import _conversation_payload
        for route, engine, expected in [('local_large', 'llama.cpp', True), ('provider', 'llama.cpp', False),
                                        ('local_large', 'other', False)]:
            choice = dict(route=route, engine=engine, model='spectramind-q', url='fixture')
            settings = self.w._local_chat_performance(choice, {})
            payload = _conversation_payload(choice['model'], [{'role':'user','content':'Discuss training'}], settings)
            self.assertEqual('simulated circuit' in payload['messages'][0]['content'], expected)

    def test_welcome_drafts_are_editable_and_never_send_or_replace_text(self):
        from PySide6.QtWidgets import QPushButton
        self.w.workspace = 'chat'
        self.w.new_task()
        buttons = {b.text(): b for b in self.w.chat_welcome.findChildren(QPushButton)}
        for label, draft in [('Create an image','Create an image of '),
                             ('Design in Blender','Make a Blender design of Agent Zero'),
                             ('Inspect a V14 word','/v14 inspect 3629')]:
            self.w.prompt.clear()
            buttons[label].click()
            self.assertEqual(self.w.prompt.toPlainText(), draft)
            buttons['Help me write'].click()
            self.assertEqual(self.w.prompt.toPlainText(), draft)
        self.assertFalse(self.w.task['messages'])
        self.assertFalse(self.w.busy)

    def test_agent_zero_scene_reaches_editable_design_after_image_request(self):
        self.w.workspace = 'chat'
        self.w.new_task()
        self.w.mode.setCurrentText('Act')
        self.w.task['messages'] = [
            {'role':'user','source':'app','content':'draw a picture of yourself',
             'media_request':{'kind':'image','prompt':'a picture of yourself'}},
            {'role':'assistant','source':'app','content':'Waiting for ComfyUI.'}]
        for text in ('use Blender instead', 'draw a picture of yourself in Blender'):
            with patch.object(self.w, 'start_media_request') as media, patch.object(self.w, 'start_local_scene') as scene:
                self.w.prompt.setPlainText(text)
                self.w.send()
                media.assert_not_called()
                scene.assert_called_once()
                self.assertIn('Zero', scene.call_args.args[2]['title'])
        self.agent.assert_not_called()

    def test_media_warmup_does_not_recommend_reinstallation(self):
        from media_runtime import ComfyStartupTimeout
        self.w.workspace = 'chat'
        self.w.new_task()
        self.w.mode.setCurrentText('Act')
        with patch('media_generation.generate_media', side_effect=ComfyStartupTimeout('Still loading.')):
            self.w.prompt.setPlainText('draw a picture of yourself')
            self.w.send()
            self.wait_for(lambda: not self.w.busy)
        answer = self.w.task['messages'][-1]['content']
        self.assertIn('Test local engine', answer)
        self.assertIn('Blender instead', answer)
        self.assertNotIn('set up the recommended', answer)

    def test_stopping_reports_real_results_without_scheduling_a_model_turn(self):
        self.w.workspace='code'
        self.w.new_task()
        self.w.begin_local_run('Check my PC')
        self.w.handle_event('message',{'role':'tool','tool_name':'run_command','content':'Exit 0\nprivate-output'})
        self.w.pending_prompt='draft to keep'
        self.w.prompt.setPlainText('ok sir you have been testing for a while you can stop now and tell me how it went so good sir? what are you making lol')
        self.w.send()
        self.assertTrue(self.w.cancel.is_set())
        self.assertTrue(self.w.busy)
        self.assertFalse(self.w.pending_prompt)
        self.w.handle_event('finished',None)
        self.assertFalse(self.w.busy)
        self.assertEqual(self.w.prompt.toPlainText(),'draft to keep')
        result=self.w.task['messages'][-1]['content']
        self.assertIn('stopped the run',result)
        self.assertNotIn('private-output',result)
        self.assertIn('1 tool result',result)
        self.agent.assert_not_called()

    def test_pc_check_and_followups_work_locally_in_all_workspaces(self):
        for workspace in ('chat','quantum','code'):
            self.w.workspace=workspace
            self.w.new_task()
            for text,expected in [
                    ('check tool use etc the envorment check my pc have a look around sir','read-only'),
                    ('ok resume sir','on PATH'),
                    ('you keep stopping whats going on','Nothing is running'),
                    ('it does not say stop or steer your not running and i see your running no commands actions etc try again','on PATH'),
                    ("ok stop if your running which i don't think you are",'Nothing is running')]:
                self.w.prompt.setPlainText(text)
                self.w.send()
                self.assertFalse(self.w.busy)
                self.assertIn(expected,self.w.task['messages'][-1]['content'])
        self.agent.assert_not_called()
        self.local.assert_not_called()

    def test_stop_during_streamed_chat_is_available_by_keyboard_and_button(self):
        self.w.begin_local_run('Tell me a story',kind='conversation')
        self.w.chat_response_received=False
        self.w.partial='Once upon a time'
        self.w.prompt.setPlainText('please stop')
        self.assertTrue(self.w.send_button.isEnabled())
        self.w.send_button.click()
        self.assertTrue(self.w.cancel.is_set())
        self.w.handle_event('finished',None)
        self.assertFalse(self.w.busy)
        self.assertIn('stopped the run',self.w.task['messages'][-1]['content'])
        self.assertFalse(self.w.pending_prompt)
        self.agent.assert_not_called()

    def test_mini_browser_draft_and_late_results_are_isolated(self):
        from mini_browser import page_address
        for bad in ('file:///passwords', 'javascript:alert(1)', 'https://user:secret@host/', 'text about my PC'):
            self.assertFalse(page_address(bad))
        self.assertEqual(page_address('talktoai.org'),'https://talktoai.org')
        self.w.prompt.setPlainText('Open the mini browser')
        self.w.send()
        browser=self.w.mini_browser
        self.w.prompt.setPlainText('Check this page')
        self.w.open_mini_browser()
        self.assertIs(browser,self.w.mini_browser)
        token=browser.token=threading.Event()
        import queue
        browser.commands=queue.Queue()
        data={'url':'https://example.org/docs?token=secret#frag','title':'Docs',
              'links':[{'title':'Home','url':'https://example.org/'},{'title':'Unsafe','url':'file:///bad'}]}
        browser.receive(token,data)
        self.assertEqual(browser.links.count(),1)
        browser.share()
        self.assertTrue(token.is_set())
        self.assertEqual(self.w.prompt.toPlainText(),'Check this page\nhttps://example.org/docs')
        browser.receive(token,data)
        self.assertFalse(browser.url)
        self.agent.assert_not_called()

    @unittest.skipUnless(os.environ.get('TALKTOAI_BROWSER_ACCEPTANCE')=='1','Isolated browser fixture')
    def test_mini_browser_reads_a_real_page_and_follows_links(self):
        from test_browser_workflows import Fixture
        server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        url=f'http://127.0.0.1:{server.server_port}/'
        self.w.open_mini_browser(url=url)
        browser=self.w.mini_browser
        self.wait_for(lambda:not browser.busy,timeout=30)
        self.assertEqual(browser.url,url,browser.status.text())
        self.assertFalse(browser.image.isNull())
        self.assertIn('Original fixture',browser.reader.toPlainText())
        browser.links.itemActivated.emit(browser.links.item(0))
        self.wait_for(lambda:not browser.busy,timeout=15)
        self.assertIn('Report ready',browser.reader.toPlainText())
        browser.navigate('back')
        self.wait_for(lambda:not browser.busy,timeout=15)
        self.assertEqual(browser.url,url)
        worker, stop = browser.worker, browser.token
        browser.close()
        # Cancellation must take effect synchronously. The isolated browser
        # process and its temporary files finish closing on the worker thread.
        self.assertTrue(stop.is_set())
        self.assertIsNone(browser.token)
        self.assertFalse(browser.isVisible())
        self.assertFalse(browser.busy)
        self.assertFalse(browser.url)
        self.assertTrue(browser.image.isNull())
        self.wait_for(lambda: not worker.is_alive(), timeout=90 if os.name == 'nt' else 5)

    def test_controls_do_not_swallow_project_instructions(self):
        from run_control import control_intent, pc_check_request, empty_promise
        for text in ('stop the server', 'stop if the tests fail', "don't stop", 'stop editing and write docs',
                     'check my PC and install Python', 'explain how to stop', 'check the environment variables',
                     'open a file with the text stop', 'check my PC for viruses'):
            self.assertFalse(control_intent(text),text)
            self.assertFalse(pc_check_request(text),text)
        self.assertFalse(empty_promise('I’ll check later. The tests passed.'))
        self.assertFalse(empty_promise('I’ll run it if you tell me which branch?'))
        from conversation import casual_turn
        self.assertTrue(casual_turn('just testing you sir what you think of this system etc speak freely'))
        self.assertFalse(casual_turn('what do you think of this audit? review it in detail'))

    def test_code_reads_page_facts_and_keeps_them_in_history_without_a_model(self):
        import json
        self.w.workspace = 'code'
        self.w.new_task(project=self.root / 'missing')
        self.w.config['web_browser'] = 'brave'
        self.w.config['local_browser_previews'] = False
        url = 'https://example.org/'
        with patch('browser_tools.BrowserTools') as factory:
            session = factory.return_value
            session.execute.return_value = json.dumps({'url':url, 'title':'Example Domain', 'headings':[],
                                                       'headings_truncated':False, 'page':'observed'})
            self.submit('Use the browser to open ' + url + ' and tell me the exact page heading and source URL.')
            self.wait_for(lambda: not self.w.busy and self.w.task['messages'] and
                          self.w.task['messages'][-1]['role'] == 'assistant')
            session.execute.assert_called_once_with('open', url)
            self.assertEqual(factory.call_args.kwargs['browser_name'], 'brave')
            session.close.assert_called_once()
        reply = self.w.task['messages'][-1]['content']
        self.assertIn('Example Domain', reply)
        self.assertIn('no accessible headings', reply)
        self.assertIn(url, reply)
        self.agent.assert_not_called()
        self.local.assert_not_called()

    def test_page_facts_only_route_standalone_read_requests(self):
        from browser_tools import format_page_facts, page_facts_url
        url = 'https://example.org/path?x=1&y=2'
        self.assertEqual(page_facts_url('What is the title of ' + url + '?'), url)
        self.assertEqual(page_facts_url('What is the title of <https://example.org/literal.>?'),
                         'https://example.org/literal.')
        for prompt in ['open ' + url + ' and report the title then publish it',
                       'open ' + url + ' and report the title for https://example.net/',
                       'open https://user:secret@example.org/ and tell me the title',
                       'open the browser and click the heading']:
            self.assertIsNone(page_facts_url(prompt))
        ticks = chr(96) * 3
        quoted = format_page_facts({'title': ticks + '\n[button](file:///hidden)', 'url':url, 'headings':[]})
        self.assertTrue(quoted.startswith(ticks + chr(96) + 'text\n'))
        self.assertTrue(quoted.endswith(ticks + chr(96)))

    def test_quantum_command_checks_probabilities_without_starting_a_model(self):
        self.w.prompt.setPlainText('/quantum 2 | h 0 | cx 0 1')
        self.w.send()
        self.app.processEvents()
        answer = self.w.task['messages'][-1]['content']
        self.assertIn('|00⟩: 50.00000%', answer)
        self.assertIn('|11⟩: 50.00000%', answer)
        self.assertNotIn('|01⟩', answer)
        self.local.assert_not_called()
        self.agent.assert_not_called()

    def test_standalone_greeting_bypasses_personal_history_and_model(self):
        self.w.task['messages'].extend([
            {'role': 'user', 'content': 'I visited Nottingham on holiday.'},
            {'role': 'assistant', 'content': 'Welcome back to Nottingham.'},
        ])
        with patch('studio.run_conversation') as model:
            self.submit('Hello, Zero! How are you?')
            model.assert_not_called()
        greeting = self.w.task['messages'][-1]['content']
        self.assertIn('How’s your day', greeting)
        self.assertNotIn('Nottingham', greeting)
        self.local.assert_not_called()
        self.agent.assert_not_called()

    def server(self):
        # This fixture deliberately implements the Ollama API and its capacity errors.
        self.w.config['local_large_model'] = studio.QWEN_LOCAL_MODEL
        requests = []
        received = threading.Event()
        release = threading.Event()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers['Content-Length'])
                payload = json.loads(self.rfile.read(length))
                requests.append((self.path, payload))
                received.set()
                release.wait(4)
                try:
                    if self.server.memory_failure=='before' and payload['model']==studio.QWEN_LOCAL_MODEL:
                        self.send_response(500)
                        self.end_headers()
                        self.wfile.write(b'{"error":"model requires more system memory (24 GiB) than is available (17 GiB)"}')
                        return
                    if self.server.failure:
                        self.send_error(503, 'Fixture offline')
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson')
                    self.end_headers()
                    for chunk in ('Let’s start ', 'with a short list.'):
                        line = {'message': {'role': 'assistant', 'content': chunk}, 'done': False}
                        self.wfile.write((json.dumps(line) + '\n').encode())
                        if self.server.memory_failure=='after' and payload['model']==studio.QWEN_LOCAL_MODEL:
                            self.wfile.write(b'{"error":"out of memory"}\n')
                            self.wfile.flush()
                            return
                    self.wfile.write(b'{"done":true,"eval_count":7,"eval_duration":1000000000}\n')
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass  # The Stop button intentionally closes the live HTTP socket.

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.failure = False
        server.memory_failure = None
        server.auto_route = 'local'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.stack.callback(thread.join, 2)
        self.stack.callback(server.server_close)
        self.stack.callback(server.shutdown)
        self.stack.callback(release.set)
        def route(config, preference, benchmarks, *, include_server=True):
            if self.w.execution_kind=='conversation' and preference=='auto' and not self.w.config.get('active_ssh_alias'):
                self.assertFalse(include_server)
            key = preference if preference in ('local', 'local_large') else server.auto_route
            return {'route': key, 'url': f'http://127.0.0.1:{server.server_port}',
                    'model': config[key + '_model'], 'reason': 'isolated fixture'}
        self.stack.enter_context(patch('studio.choose_route', side_effect=route))
        return server, requests, received, release

    def wait_for(self, predicate, timeout=4):
        end = time.monotonic() + timeout
        while not predicate() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(predicate(), self.w.status.text())

    def submit(self, text):
        self.w.prompt.setPlainText(text)
        QTest.keyClick(self.w.prompt, Qt.Key_Return)

    def test_run_log_is_visible_saved_and_scoped_to_the_conversation(self):
        w = self.w
        w.begin_local_run('Check an example scene')
        w.handle_event('status', 'Checking requested materials')
        w.handle_event('status', 'Checking requested materials')
        w.handle_event('finished', None)
        QTest.mouseClick(w.run_log_button, Qt.LeftButton)
        self.assertIs(w.right.currentWidget(), w.run_log_view)
        self.assertEqual(w.run_log_view.toPlainText().count('Checking requested materials'), 1)
        saved_id = w.task['id']
        w.new_task()
        self.assertEqual(w.run_log_view.toPlainText(), '')
        reopened = self.make_window()
        reopened.select_task_by_id(saved_id)
        self.assertIn('Checking requested materials', reopened.run_log_view.toPlainText())

    def test_fresh_chat_and_saved_route_survive_restart(self):
        w = self.w
        self.assertEqual(w.workspace, 'chat')
        self.assertTrue(w.chat_space.isChecked())
        self.assertTrue(w.chat_welcome.isVisible())
        self.assertTrue(w.chat_models.isVisible())
        self.assertFalse(hasattr(w,'chat_tools'))
        for widget in (w.right, w.reconnect_button, w.mode, w.step_budget, w.performance_label, w.stop):
            self.assertFalse(widget.isVisible())
        self.assertEqual(w.route.currentIndex(), 0)
        self.assertEqual(w.config['local_model'],studio.DEFAULT_LOCAL_MODEL)
        w.handle_event('local_model_state',{'state':'reachable','models':[]})
        self.assertTrue(w.model_setup.isVisible())
        self.assertIn('OpenZero',w.model_setup_label.text())
        w.handle_event('local_model_state',{'state':'reachable','models':[w.config['local_large_model']]})
        self.assertFalse(w.model_setup.isVisible())
        w.route.setCurrentIndex(3)
        w.route.activated.emit(3)
        restored = self.make_window()
        self.assertEqual(restored.workspace, 'chat')
        self.assertEqual(restored.route.currentIndex(), 3)
        self.assertIn('SpectraMind Q', restored.route.currentText())
        restored.switch_workspace('code')
        self.assertTrue(restored.right.isVisible())
        self.assertTrue(restored.step_budget.isVisible())
        self.assertEqual(self.make_window().workspace, 'code')

    def test_new_folder_and_session_memory_are_persistent_and_separate(self):
        from PySide6.QtWidgets import QDialog, QPlainTextEdit, QPushButton
        w = self.w
        first = w.task['id']
        first_folder = w.task['project']
        project = self.root / 'Exhibit files'
        downloads = self.root / 'Model files'
        project.mkdir()
        downloads.mkdir()
        self.assertTrue(w.project_button.isVisible())
        with patch.object(studio.QFileDialog, 'getExistingDirectory', return_value=str(project)):
            w.project_button.click()
        self.assertEqual(w.task['project'], str(project))
        self.assertEqual(w.task['kind'], 'chat')
        second = w.task['id']
        def edit(dialog):
            editor = next(x for x in dialog.findChildren(QPlainTextEdit) if not x.isReadOnly())
            editor.setPlainText('Keep the exhibit portable.')
            next(b for b in dialog.findChildren(QPushButton) if 'GGUF' in b.text()).click()
            return answer
        with patch.object(QDialog, 'exec', edit), patch.object(studio.QFileDialog, 'getExistingDirectory', return_value=str(downloads)):
            answer = QDialog.Rejected
            w.session_memory_dialog()
            self.assertNotEqual(w.model_download_folder(), downloads)
            self.assertFalse(w.task.get('session_note'))
            answer = QDialog.Accepted
            w.session_memory_dialog()
        restored = self.make_window()
        restored.select_task_by_id(second)
        self.assertEqual(restored.model_download_folder(), downloads)
        self.assertEqual(restored.task['session_note'], 'Keep the exhibit portable.')
        restored.select_task_by_id(first)
        self.assertEqual(restored.task['project'], first_folder)
        self.assertFalse(restored.task.get('session_note'))

    def test_selected_inkling_weights_survive_a_change_of_download_folder(self):
        w = self.w
        initial = self.root / 'First drive'
        future = self.root / 'Second drive'
        weights = initial / 'model.gguf'
        w.config['model_download_root'] = str(initial)
        with patch.object(w, 'inkling_runtime'), patch.object(studio, 'prepared_path',
                side_effect=lambda root, key: weights if root == initial and key == 'q8' else None):
            w._select_downloaded_model('q8', 'inkling')
            w.config['model_download_root'] = str(future)
            self.assertEqual(w._inkling_weights(), weights)

    def test_native_enter_click_stream_and_follow_up(self):
        w = self.w
        _, requests, received, release = self.server()
        avatar_events = []
        update_avatar = w.zero_avatar.event_received

        def record_avatar_event(kind, data):
            update_avatar(kind, data)
            avatar_events.append((kind, w.zero_avatar.state))

        w.task['project'] = str(self.root / 'removed-project')
        with (patch.object(w, 'prepare_task_target') as target, patch('studio.ProjectTools') as tools,
              patch('studio.ProcessJobs') as jobs, patch.object(w.zero_avatar, 'event_received', record_avatar_event)):
            self.submit('Help me plan tomorrow.')
            self.wait_for(lambda: received.is_set() and w.zero_avatar.state == 'working')
            self.assertTrue(w.stop.isEnabled())
            w.prompt.setPlainText('Where should I begin?')
            QTest.keyClick(w.prompt, Qt.Key_Return)
            QTest.mouseClick(w.send_button, Qt.LeftButton)
            self.assertEqual(w.prompt.toPlainText(), 'Where should I begin?')
            self.assertFalse(w.cancel.is_set())
            self.assertEqual(w.pending_prompt, '')
            release.set()
            self.wait_for(lambda: not w.busy)
            self.assertEqual([m['role'] for m in w.task['messages']], ['user','assistant'])
            self.assertIn('Let’s start with a short list.', w.transcript.toPlainText())
            self.assertEqual(w.status.text(), '')
            self.assertIn(('delta', 'typing'), avatar_events)
            self.assertEqual(w.zero_avatar.label, 'Reply complete')
            QTest.mouseClick(w.send_button, Qt.LeftButton)
            self.wait_for(lambda: len(requests) == 2 and not w.busy)
            path, payload = requests[1]
            self.assertEqual(path, '/api/chat')
            self.assertNotIn('tools', payload)
            self.assertEqual([m['role'] for m in payload['messages']], ['system','user','assistant','user'])
            self.assertEqual(payload['messages'][-1]['content'], 'Where should I begin?')
            self.assertNotIn('removed-project', json.dumps(payload))
            target.assert_not_called()
            tools.assert_not_called()
            jobs.assert_not_called()
        self.agent.assert_not_called()
        self.tunnel.assert_not_called()
        self.hook.arm.assert_not_called()

    def test_stop_during_cold_load_and_retry_smaller_model(self):
        w = self.w
        _, requests, received, release = self.server()
        w.route.setCurrentIndex(3)
        self.submit('Help me plan tomorrow.')
        self.wait_for(lambda: received.is_set() and w.run_phase=='Waiting for reply')
        w.started_at -= 20
        w.tick()
        self.assertIn('Stop, then Models', w.status.text())
        self.assertNotIn('shell', w.status.text().lower())
        QTest.mouseClick(w.stop, Qt.LeftButton)
        self.wait_for(lambda: not w.busy, 2)
        self.assertTrue(w.retry_button.isVisible())
        self.assertTrue(w.chat_models.isEnabled())
        self.assertIn('stopped', w.status.text())
        release.set()
        w.route.setCurrentIndex(1)
        QTest.mouseClick(w.retry_button, Qt.LeftButton)
        self.wait_for(lambda: len(requests) == 2 and not w.busy)
        self.assertEqual([r[1]['model'] for r in requests],
                         [w.config['local_large_model'], w.config['local_model']])
        self.assertEqual([m['role'] for m in w.task['messages']], ['user','assistant'])

    def test_retry_failure_preserves_attachment_and_next_draft(self):
        w = self.w
        http, requests, _, release = self.server()
        release.set()
        http.failure = True
        note = self.root / 'notes.txt'
        note.write_text('Remember blue marbles.', encoding='utf-8')
        w.attach_files([str(note)])
        self.submit('Summarize the attached note')
        self.wait_for(lambda: not w.busy)
        self.assertIn('Couldn’t finish', w.transcript.toPlainText())
        self.assertEqual(w.zero_avatar.label, 'This run needs attention')
        self.assertNotIn('App pause report', w.transcript.toPlainText())
        self.assertTrue(w.retry_button.isVisible())
        self.assertEqual(w.prompt.toPlainText(), '')
        http.failure = False
        w.prompt.setPlainText('Another question for later')
        QTest.mouseClick(w.retry_button, Qt.LeftButton)
        self.wait_for(lambda: len(requests) == 2 and not w.busy)
        self.assertEqual(requests[0][1]['messages'], requests[1][1]['messages'])
        self.assertIn('Remember blue marbles.', requests[1][1]['messages'][-1]['content'])
        self.assertEqual(w.prompt.toPlainText(), 'Another question for later')
        self.assertEqual([m['role'] for m in w.task['messages']], ['user','assistant'])
        self.assertFalse(w.retry_button.isVisible())

    def test_long_pdf_can_send_while_indexing_and_query_last_page_again(self):
        from test_document_filing import write_pdf
        _,requests,_,ready = self.server()
        ready.set()
        source = self.root/'filing.pdf'
        write_pdf(source,['Revenue and risk discussion.']*29+['The last note contains the code ORCHID-88.'])
        self.w.attach_files([str(source)])
        self.submit('What does PDF page 30 say?')
        self.wait_for(lambda:len(requests)==1 and not self.w.busy,timeout=12)
        self.assertIn('ORCHID-88',requests[-1][1]['messages'][-1]['content'])
        self.assertEqual(self.w.task['messages'][0]['document_refs'][0]['pages'],30)
        source.unlink()
        self.submit('What code was in the last note?')
        self.wait_for(lambda:len(requests)==2 and not self.w.busy,timeout=12)
        self.assertIn('PDF p. 30',requests[-1][1]['messages'][-1]['content'])
        self.assertIn('ORCHID-88',requests[-1][1]['messages'][-1]['content'])
        self.agent.assert_not_called()

    def test_auto_recovers_from_pre_output_memory_rejection_once_on_this_pc(self):
        w=self.w
        http,requests,_,release=self.server()
        http.auto_route='local_large'
        http.memory_failure='before'
        release.set()
        w.config['auto_install_openzero']=False
        self.submit('Give me a short list')
        self.wait_for(lambda:not w.busy)
        self.assertEqual([r[1]['model'] for r in requests],[studio.QWEN_LOCAL_MODEL,studio.DEFAULT_LOCAL_MODEL])
        self.assertFalse(self.local.call_args.kwargs['allow_default_download'])
        self.assertEqual([m['role'] for m in w.task['messages']],['user','assistant'])
        self.assertEqual(w.task['messages'][1]['auto_model'],'OpenZero 1.7B')
        self.assertIn('OpenZero 1.7B',w.status.text())
        self.assertIn('OpenZero 1.7B',w.transcript.toPlainText())
        self.tunnel.assert_not_called()
        self.assertEqual(w.route.currentIndex(),0)

        w.route.setCurrentIndex(3)
        self.submit('Try with Qwen explicitly')
        self.wait_for(lambda:not w.busy)
        self.assertEqual(len(requests),3)
        self.assertIn('24 GiB',w.transcript.toPlainText())
        self.assertEqual(w.task['messages'][-1]['source'],'chat_error')

        http.memory_failure='after'
        w.route.setCurrentIndex(0)
        self.submit('Start another reply')
        self.wait_for(lambda:not w.busy)
        self.assertEqual(len(requests),4)
        self.assertEqual(w.task['messages'][-2]['source'],'chat_partial')
        self.assertEqual(w.task['messages'][-1]['source'],'chat_error')

    def test_legacy_failed_greeting_retry_and_auto_without_ssh(self):
        w = self.w
        _, requests, _, release = self.server()
        release.set()
        w.task['messages'] = [{'role':'user','content':'hello'},
            {'role':'assistant','source':'app','content':'App pause report\nTask paused after 0 model steps.'},
            {'role':'assistant','content':'Task error: Provider HTTP 400.'}]
        w.route.setCurrentIndex(0)
        with patch('studio.ensure_local_runtime'):
            self.submit('hello')
            self.wait_for(lambda: not w.busy)
        self.assertEqual([m['role'] for m in w.task['messages']], ['user','assistant'])
        self.assertEqual(len(requests), 1)
        self.assertEqual(w.prompt.toPlainText(), '')
        self.tunnel.assert_not_called()

    def test_operational_requests_use_agent_zero_without_a_switch(self):
        w = self.w
        self.server()
        w.task['project'] = str(self.root)
        for text in ('How do I open Blender?', 'Show me how to use a browser', 'Find ideas for my next project'):
            self.assertFalse(studio.chat_requests_tools(text))
        self.submit('Hi, could you open Brave on my computer?')
        self.wait_for(lambda: not w.busy)
        self.assertEqual(self.agent.call_count, 1)
        self.assertEqual(self.agent.call_args.kwargs['task_kind'], 'chat')
        self.assertTrue(self.agent.call_args.args[4])
        self.assertFalse(w.mode.isVisible())
        self.submit('Now open the next one')
        self.wait_for(lambda: not w.busy)
        self.assertEqual(self.agent.call_count, 2)
        w.mode.setCurrentText('Plan')
        self.submit('Review the code implementation, tests and README in this project.')
        self.wait_for(lambda: not w.busy)
        self.assertEqual(self.agent.call_count, 3)
        self.assertFalse(self.agent.call_args.args[4])

    def test_media_uses_its_own_route_and_shows_an_image(self):
        from PIL import Image
        output=self.root/'media'/'generated'/'example.png'
        output.parent.mkdir(parents=True)
        Image.new('RGB',(64,48),'teal').save(output)
        self.w.route.setCurrentIndex(4)
        result={'artifact':str(output),'type':'image','title':'Generated image'}
        with patch('media_generation.generate_media',return_value=result) as generate:
            self.submit('Please create an image of a teal square.')
            self.wait_for(lambda: not self.w.busy)
        self.assertEqual(generate.call_args.args[0],'image')
        self.agent.assert_not_called()
        self.assertTrue(self.w.media_card.isVisible())
        self.assertTrue(self.w.media_preview.isVisible())
        self.assertIn('Saved the image with local ComfyUI',self.w.transcript.toPlainText())
        self.assertEqual('Local media · ComfyUI', self.w.route_description)
        self.assertIsNone(self.w.retry_index())

    def test_agent_zero_portrait_names_the_actual_renderer(self):
        from PIL import Image
        output = self.root / 'media' / 'generated' / 'portrait.png'
        output.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (64, 48), 'navy').save(output)
        result = {'artifact': str(output), 'type': 'image', 'title': 'Agent Zero',
                  'backend': 'local-agent-zero', 'message': 'Saved a local 3D portrait of Agent Zero.'}
        with patch('media_generation.generate_media', return_value=result) as generate:
            self.submit('Draw a picture of yourself.')
            self.wait_for(lambda: not self.w.busy)
        self.assertEqual(generate.call_args.args[0], 'image')
        self.agent.assert_not_called()
        self.assertTrue(self.w.media_preview.isVisible())
        self.assertEqual('Local media · Agent Zero 3D', self.w.route_description)
        transcript = self.w.transcript.toPlainText()
        self.assertIn(result['message'], transcript)
        self.assertNotIn('with local ComfyUI', transcript)
        self.assertTrue(self.w.task['artifacts'][-1]['media_job'])
        self.assertEqual('local-agent-zero', self.w.task['artifacts'][-1]['backend'])

    def test_connect_from_chat_verifies_identity_and_keeps_credentials_off_disk(self):
        from PySide6.QtCore import QUrl
        token = 'test_credential_for_the_connector_only'
        code = 'DEMO-CODE'
        def approved(state, cancel, status, display, current):
            display(code)
            return token, 'octocat'
        with patch('github_signin.connect', side_effect=approved), patch.object(studio.QDesktopServices, 'openUrl') as opened:
            self.submit('Can you connect my GitHub?')
            self.wait_for(lambda: not self.w.busy and getattr(self.w, 'github_token', '') == token)
            opened.assert_called_once_with(QUrl('https://github.com/login/device'))
        self.assertIn('octocat', self.w.transcript.toPlainText())
        self.assertEqual(self.w.status.text(), 'GitHub connected')
        self.assertIsNone(self.w.github_signin_dialog)
        for item in (self.w.transcript.toPlainText(), studio.SESSION.read_text(encoding='utf-8')):
            self.assertNotIn(token, item)
            self.assertNotIn(code, item)
        self.agent.assert_not_called()

    def test_missing_account_connection_resumes_the_original_repository_list(self):
        token = 'local_session_credential'
        row = {'name': 'octocat/hello', 'url': 'https://github.com/octocat/hello'}
        with patch('github_signin.connect', return_value=(token, 'octocat')), \
                patch('github_connector.repositories', return_value=[row]) as listing:
            self.submit('List my GitHub repositories')
            self.wait_for(lambda: not self.w.busy and row['name'] in self.w.transcript.toPlainText())
            listing.assert_called_once_with(token)
            self.assertEqual(self.w.status.text(), 'GitHub request finished')
        self.agent.assert_not_called()

    def test_server_login_from_chat_reuses_the_verified_session_and_keeps_password_private(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox
        from ssh_login_dialog import ServerLoginDialog
        from test_ssh_login import LocalServer
        import ssh_login

        self.assertEqual(self.w.config['access_mode'], 'full_user')
        self.assertTrue(self.w.config['pc_pilot'])
        self.assertEqual(self.w.mode.currentText(), 'Act')
        server = LocalServer()
        self.addCleanup(server.close)
        known = self.root / 'known_hosts'
        known.touch()
        approve = ssh_login.sign_in
        states = []
        def fill():
            dialog = self.app.activeModalWidget()
            if not isinstance(dialog, ServerLoginDialog):
                return
            dialog.auth.setCurrentIndex(dialog.auth.findData('password'))
            states.append((dialog.host.text(), dialog.user.text(), dialog.port.value(), dialog.password.echoMode()))
            dialog.password.setText(server.password)
            timeout = QTimer(dialog)
            timeout.setSingleShot(True)
            timeout.timeout.connect(dialog.reject)
            dialog.finished.connect(timeout.stop)
            timeout.start(5000)
            dialog.connect_button.click()
        with patch('ssh_login.sign_in', side_effect=lambda profile, password, fingerprint: approve(profile, password, fingerprint, str(known))), \
                patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes) as trust:
            QTimer.singleShot(5, fill)
            self.submit(f'Connect to my server at 127.0.0.1 on port {server.port} as qa')
        self.assertEqual(states, [('127.0.0.1', 'qa', server.port, QLineEdit.Password)])
        self.assertIn(server.key.fingerprint, trust.call_args.args[2])
        self.assertEqual(self.w.status.text(), 'SSH connected')
        self.assertIn('Signed in to qa@127.0.0.1', self.w.transcript.toPlainText())
        profile = self.w.active_remote()
        import agent_core
        with patch.object(agent_core, 'ACTIVE_REMOTE_ALLOWED', True), patch.object(agent_core, 'REMOTE_PILOT', True):
            tools = agent_core.ProjectTools(self.root, act=True, remote=profile)
            self.assertIn('TALKTOAI_REMOTE_OK', tools.execute('remote_status', {}))
            self.assertIn('SSH_SESSION_REUSED', tools.execute('remote_run_command', {'command': 'echo SSH_SESSION_REUSED'}))
        self.assertEqual(server.auth_count, 1)
        self.assertEqual(self.w.config['approval_policy'], 'auto_remote')
        self.submit('Disconnect my SSH session')
        self.assertFalse(self.w.config['remote_enabled'])
        self.assertIsNone(ssh_login.active_client(profile))
        for filename in (studio.SESSION, studio.CONNECTIONS, self.w.config_path):
            self.assertNotIn(server.password, filename.read_text(encoding='utf-8'))
        self.agent.assert_not_called()

    def test_ssh_terminal_request_keeps_credentials_out_of_saved_drafts(self):
        from ssh_login_dialog import ServerLoginDialog
        from PySide6.QtWidgets import QDialog
        text = 'Connect to my server password=private-example'
        self.w.prompt.setPlainText(text)
        self.w.autosave_draft()
        self.assertNotIn('private-example', studio.SESSION.read_text(encoding='utf-8'))
        with patch.object(ServerLoginDialog, 'exec', return_value=QDialog.Rejected):
            self.submit(text)
        self.assertNotIn('private-example', self.w.transcript.toPlainText())
        self.agent.assert_not_called()

    def test_store_dry_run_inspects_the_real_archive_and_cannot_continue_to_live_changes(self):
        from zipfile import ZipFile
        package = self.root / 'test builds' / 'Preview.msix'
        package.parent.mkdir()
        with ZipFile(package, 'w') as file:
            file.writestr('AppxManifest.xml', '<Package><Identity Name="Example.Sample" Version="3.1.0.0" Publisher="CN=Example" ProcessorArchitecture="x64"/></Package>')
        with patch.object(self.w, '_send_queued') as browser, patch.object(studio.QDesktopServices, 'openUrl') as opened:
            self.submit(f'Test the Microsoft Store update with "{package}" before publishing.')
            self.wait_for(lambda: not self.w.busy and '3.1.0.0' in self.w.transcript.toPlainText())
            self.assertIn('local test', self.w.transcript.toPlainText())
            self.assertFalse(self.w.continue_store_update())
            self.assertEqual(self.w.status.text(), 'Local package check passed')
            opened.assert_not_called()
            browser.assert_not_called()
            self.submit(f'Update my MS Store app with "{package}"')
            self.wait_for(lambda: not self.w.busy and 'Continue in Partner Center' in self.w.transcript.toPlainText())
            self.w.mode.setCurrentText('Act')
            receipt = {'url':'https://partner.microsoft.com/dashboard/home', 'product':'9TEST0000001', 'certifying':False}
            with patch('partner_browser.PartnerDraft.run', return_value=receipt) as workflow:
                self.assertTrue(self.w.continue_store_update())
                self.wait_for(lambda: not self.w.busy and self.w.task.get('store_receipt') == receipt)
                self.assertFalse(workflow.call_args.args[-1])
            self.assertIn('validated version 3.1.0.0', self.w.transcript.toPlainText())
            self.assertEqual(self.w.status.text(), 'Update draft validated')
            browser.assert_not_called()
        self.agent.assert_not_called()

    def test_github_landing_page_handoff_preserves_the_target_and_user_request(self):
        remote = {'name':'owner/repo', 'url':'https://github.com/owner/repo', 'language':'Python', 'branch':'main'}
        target = {'url':remote['url'], 'branch':'main', 'path':'README.md', 'sha':'a' * 40}
        note = 'Improve the landing page with a setup guide for https://github.com/owner/repo'
        with patch('github_connector.repository', return_value=remote), \
                patch('github_connector.readme_target', return_value=target), \
                patch('github_connector.checkout', return_value=self.root) as clone, \
                patch.object(self.w, '_send_queued') as handoff:
            self.submit(note)
            self.wait_for(lambda: handoff.called)
            self.assertEqual(clone.call_args.kwargs['readme'], target)
            self.assertEqual(self.w.task['github_readme'], target)
            self.assertIn(note, handoff.call_args.args[0])

    def test_github_readme_publish_requires_current_remote_revision(self):
        import base64
        import hashlib
        from threading import Event
        from github_connector import publish_readme

        proposed = b'# Verified repo documentation\n'
        (self.root / 'README.md').write_bytes(proposed)
        target = {'url':'https://github.com/owner/repo', 'branch':'main', 'path':'README.md', 'sha':'a' * 40}
        with patch('github_connector._api', return_value={'sha':'b' * 40}) as api:
            with self.assertRaisesRegex(ValueError, 'remote README changed'):
                publish_readme(target, self.root, 'token', Event())
            api.assert_called_once()
        digest = hashlib.sha1(f'blob {len(proposed)}\0'.encode() + proposed).hexdigest()
        with patch('github_connector._api', side_effect=[
                {'sha':target['sha']}, {'commit':{'sha':'c' * 40}, 'content':{'sha':digest}}]) as api:
            record = publish_readme(target, self.root, 'token', Event())
        update = api.call_args.kwargs['update']
        self.assertEqual(update['sha'], target['sha'])
        self.assertEqual(base64.b64decode(update['content']), proposed)
        self.assertTrue(record['commit_url'].endswith('c' * 40))

    def test_github_build_hands_the_imported_checkout_to_code(self):
        remote = {'name':'owner/repo', 'url':'https://github.com/owner/repo', 'language':'Python', 'branch':'main'}
        with patch('github_connector.repository', return_value=remote), \
                patch('github_connector.checkout', return_value=self.root) as clone, \
                patch.object(self.w, '_send_queued') as build:
            self.submit('I want you to build me this repo https://github.com/owner/repo')
            self.wait_for(lambda: self.w.workspace == 'code' and not self.w.busy)
        self.assertEqual(self.w.task['project'], str(self.root))
        clone.assert_called_once()
        self.assertIn('Verify the build', build.call_args.args[0])

    def test_public_web_question_with_a_tool_free_model_needs_no_project_and_keeps_real_sources(self):
        w = self.w
        _, requests, _, release = self.server()
        release.set()
        w.task['project'] = str(self.root/'missing-project')
        evidence = {'kind':'page', 'sources':[{'title':'Release archive', 'url':'https://godotengine.org/download/archive/',
                                               'snippet':'Fixture release number 99.1 for testing.'}]}
        with patch('studio.lookup_chat_web', return_value=evidence) as lookup, patch.object(w, 'prepare_task_target') as target:
            self.submit('What is the latest Godot release?')
            self.wait_for(lambda: not w.busy)
            self.assertEqual(lookup.call_args.args[0], 'site:godotengine.org Godot Engine latest release')
            target.assert_not_called()
        self.assertEqual(len(requests), 1)
        payload = requests[0][1]
        self.assertNotIn('tools', payload)
        self.assertIn('Fixture release number 99.1', payload['messages'][-1]['content'])
        self.assertIn(evidence['sources'][0]['url'], w.task['messages'][-1]['content'])
        self.assertNotIn('_chat_web', w.task['messages'][0])
        self.agent.assert_not_called()

    def test_tune_runs_from_chat_and_undo_restores_retention(self):
        from local_tuning import Phase, RetentionTrial

        model = studio.DEFAULT_LOCAL_MODEL
        trial = RetentionTrial(model,'60m',Phase.BOUNDARY,
                              f'{model} loaded in 2.74s and 0.03s.','4h','a'*64)
        with patch('local_tuning.measure_retention',return_value=trial) as probe, \
                patch.object(self.w, '_tuning_report', return_value='Fixture hardware report.'):
            self.submit('/tune')
            self.wait_for(lambda: not self.w.busy)
        probe.assert_called_once()
        self.agent.assert_not_called()
        self.assertIn('OpenZero 1.7B', self.w.transcript.toPlainText())
        self.assertIn('four hours', self.w.transcript.toPlainText())
        self.assertEqual('4h', self.w.model_performance()['ollama_keep_alive'])
        self.submit('/tune undo')
        self.assertEqual('60m', self.w.model_performance()['ollama_keep_alive'])
        self.assertIn('Restored the local model retention', self.w.transcript.toPlainText())

    def test_model_poll_can_finish_after_its_qt_signal_is_destroyed(self):
        from shiboken6 import delete

        bus = studio.Bus()
        received = []
        bus.event.connect(lambda kind, data: received.append((kind, data)))
        self.assertTrue(bus.publish('local_model_state', {'models': []}))
        delete(bus)
        self.assertFalse(bus.publish('health', 'Local online'))
        self.assertEqual([('local_model_state', {'models': []})], received)


if __name__ == '__main__':
    unittest.main()
