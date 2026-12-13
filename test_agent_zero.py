import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import ionq_telemetry as ionq
from github_connector import github_request, workflow_request, workflow_report, clean_run_links
from ai_person import reply

import agent_core
from model_library import QWEN_LOCAL_MODEL
import routing


class AgentZeroTests(unittest.TestCase):
    def test_setup_requires_clear_intent_and_never_sends_credentials(self):
        import connection_requests as setup
        for prompt,expected in [
            ('Can you connect my GitHub?',('github','signin')),
            ('Please connect to my GitHub account sir',('github','signin')),
            ('Go to GitHub and get me a key and set it up',('github','token')),
            ('How do I get a GitHub token?',('github','token')),
            ('Browse my GitHub repos',('github','browse')),
            ('Switch to OpenAI 6.3 Astra',('openai','')),
            ('set up GPT-6.3 Astra',('openai','')),
            ('connect IonQ API for Quantum Zero',('ionq','')),
            ('show my recent IonQ jobs',('ionq','jobs')),
            ('compare IonQ queues for 24 qubits',('ionq','compare:24')),
            ('do not connect my GitHub',None),('explain IonQ telemetry',None),
            ('Review https://github.com/example/demo',None),('Is Astra better than other models?',None)]:
            self.assertEqual(setup.request(prompt),expected,prompt)
        self.assertEqual(setup.request('Connect my GitHub',call=True),('github',''))
        for prefix,kind in [('ghp_','github'),('github_pat_','github'),('sk-proj-','openai'),
                            ('IONQ_API_KEY=','ionq'),('my IonQ key is ','ionq'),('GitHub token: ','github')]:
            body=prefix+'ExampleOnly123456789012345'
            self.assertEqual(setup.pasted_secret(body),kind)
            self.assertEqual(setup.private_draft(body),'')
        self.assertEqual(setup.private_draft('connect GitHub with a token'),'connect GitHub with a token')

    def test_ionq_queue_filter_only_ranks_available_non_degraded_hardware(self):
        base=dict(status='available',qubits=36,average_queue_time=100)
        rows=[dict(base,backend='simulator'),dict(base,backend='qpu.small',qubits=8),
              dict(base,backend='qpu.offline',status='unavailable'),
              dict(base,backend='qpu.unknown',average_queue_time=None),
              dict(base,backend='qpu.degraded',degraded=True),
              dict(base,backend='qpu.one',average_queue_time=120000),
              dict(base,backend='qpu.two',average_queue_time=60000)]
        with patch.object(ionq,'_get',return_value=rows) as get:
            result=ionq.backend_report(minimum=24)
            get.assert_called_once_with('/backends')
            self.assertIn('qpu.two · 1.0 min',result.splitlines()[1])
            self.assertNotIn('simulator',result)
            self.assertNotIn('qpu.small',result)
            self.assertIn('No available',ionq.backend_report(minimum=100))
            with self.assertRaises(ValueError):
                ionq.backend_report(minimum=-1)
            self.assertEqual(get.call_count,2)

    def test_ionq_recent_jobs_omit_circuits_names_and_untrusted_fields(self):
        uid='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        row=dict(id=uid,name='private job',backend='qpu.one',status='running',
                 input='secret circuit',shots=500,predicted_wait_time_ms=120000)
        with patch.object(ionq,'_get',side_effect=[{'jobs':[row,{'id':'../other'}]},row]) as get:
            jobs=ionq.recent_jobs('privateKey')
            self.assertEqual(jobs,[(uid,'running','qpu.one','unknown')])
            get.assert_called_once_with('/jobs?limit=8','privateKey')
            result=ionq.job_report(uid,'privateKey')
            self.assertIn('2.0 min',result)
            self.assertNotIn('private',result)
            self.assertNotIn('secret',result)
            with self.assertRaises(ValueError):
                ionq.job_report('../jobs')
            self.assertEqual(get.call_count,2)

    def test_zero_runs_pc_check_without_starting_a_model_or_installing_anything(self):
        events=[]
        with tempfile.TemporaryDirectory() as root, patch('subprocess.run') as run:
            reply(root,[{'role':'user','content':'Zero, check my PC and tools please'}],None,
                  threading.Event(),lambda k,v:events.append((k,v)))
            run.assert_not_called()
        self.assertIn('read-only check',events[-1][1]['content'])

    def test_workflow_queries_and_email_links(self):
        base='https://github.com/example/demo'
        url=base+'/actions/runs/103/job/8?email_token=private&source=mail'
        self.assertEqual(clean_run_links('Check '+url),'Check '+url.split('?')[0])
        self.assertEqual(github_request('Check '+url),('workflow',base+'/actions/runs/103'))
        self.assertEqual(workflow_request('Check the last failed build for example/demo.'),('failed_workflow',base))
        self.assertEqual(workflow_request('How did the latest build go?',base),('workflow',base))
        self.assertEqual(workflow_request('Check the latest build for TalkToAi Code')[1],
                         'https://github.com/ResearchForumOnline/TalkToAi-Code')
        for question in ('What is GitHub Actions?', 'Cancel the latest build', 'Create a GitHub Actions workflow'):
            self.assertIsNone(workflow_request(question,base))

    def test_zero_checks_actual_failed_steps_without_a_model_and_replays_sources(self):
        history=[{'role':'user','content':'Hey Zero, check the latest build for example/demo'}]
        events={}
        with patch('github_connector._api',side_effect=[
                {'workflow_runs':[{'id':43,'name':'Release apps','conclusion':'failure'}]},
                {'jobs':[{'id':11,'name':'tests','conclusion':'failure','steps':[{'name':'Run tests','conclusion':'failure'}]},
                         {'id':12,'name':'macOS','conclusion':'cancelled'}]}]) as api, \
                patch('ai_person.installed_choice') as model:
            def ask():
                reply('.',history,'auto',threading.Event(),lambda k,v:events.update({k:v}),github_context=('', 'test-token'))
                self.assertNotIn('test-token',str(events))
            ask()
            self.assertIn('at Run tests',events['message']['content'])
            self.assertIn('macOS · cancelled',events['message']['content'])
            self.assertEqual(events['sources'][1]['url'],'https://github.com/example/demo/actions/runs/43/job/11')
            history.extend([dict(events['message'],sources=events['sources']),{'role':'user','content':'Show me those sources again'}])
            events.clear()
            ask()
            self.assertIn('github.com',events['message']['content'])
            self.assertNotIn('https:',events['message']['content'])
            self.assertEqual(len(events['sources']),3)
            self.assertEqual(api.call_count,2)
            model.assert_not_called()
        with patch('ai_person.workflow_report',return_value=('https://github.com/example/demo','Still failed.',[])) as report:
            history[-1]['content']='Which step failed?'
            ask()
            self.assertEqual(report.call_args.args[0],'https://github.com/example/demo/actions/runs/43')

    def test_workflow_query_stops_and_rejects_unrelated_results(self):
        stop=threading.Event()
        url='https://github.com/example/demo/actions/runs/23'
        with patch('github_connector._api',return_value={'id':99}) as api:
            with self.assertRaises(ValueError):
                workflow_report(url,'',stop)
            stop.set()
            with self.assertRaises(InterruptedError):
                workflow_report(url,'',stop)
            api.assert_called_once()

    def test_native_entry_point_supplies_agent_identity(self):
        requests = []

        def stream(_endpoint, payload, _cancel):
            requests.append(payload)
            yield {'message': {'content': 'Fixture response'}, 'done': True}

        with tempfile.TemporaryDirectory() as project, patch.object(agent_core, 'stream_chat', side_effect=stream), \
                patch.object(agent_core, 'model_supports_vision', return_value=False):
            agent_core.run_agent_zero('local-fixture', 'fixture', [{'role': 'user', 'content': 'Explain my fixture'}],
                                      project, False, threading.Event(), lambda *_: None)
        self.assertIs(agent_core.run_agent, agent_core.run_agent_zero)
        self.assertTrue(requests[0]['messages'][0]['content'].startswith('You are Agent Zero'))

    def test_only_the_compact_preset_bootstraps_automatically(self):
        cancelled = threading.Event()
        with patch.object(routing, 'require_local_runtime', return_value='fixture'), \
                patch.object(routing, 'list_models', side_effect=[[], [routing.DEFAULT_LOCAL_MODEL], [], [], []]), \
                patch.object(routing, 'pull_model') as pull:
            self.assertTrue(routing.ensure_local_model(routing.DEFAULT_LOCAL_MODEL, cancel=cancelled,
                                                       allow_default_download=True))
            self.assertEqual(pull.call_args.args[0], routing.DEFAULT_LOCAL_MODEL)
            self.assertIs(pull.call_args.args[1], cancelled)
            with self.assertRaisesRegex(ConnectionError, 'Model downloads'):
                routing.ensure_local_model(QWEN_LOCAL_MODEL, allow_default_download=True)
            with self.assertRaisesRegex(ConnectionError, 'Model downloads'):
                routing.ensure_local_model(routing.DEFAULT_LOCAL_MODEL)
            with self.assertRaisesRegex(ConnectionError, 'Model downloads'):
                routing.ensure_local_model('custom:latest', allow_default_download=True)
            pull.assert_called_once()

    def test_code_requests_use_local_retention_without_changing_the_server_tunnel(self):
        sent = []

        def stream(endpoint, payload, _cancel):
            sent.append((endpoint,payload['keep_alive']))
            yield {'message':{'content':'Fixture response'},'done':True}

        with tempfile.TemporaryDirectory() as project, patch.object(agent_core,'stream_chat',side_effect=stream), \
                patch.object(agent_core,'model_supports_vision',return_value=False):
            for port, settings in ((11434,{}),(11434,{'ollama_keep_alive':'until_released'}),
                                   (11435,{'ollama_keep_alive':'24h'})):
                agent_core.run_agent_zero(f'http://127.0.0.1:{port}','fixture',
                    [{'role':'user','content':'Explain my fixture'}],project,False,threading.Event(),lambda *_:None,
                    performance=settings)
        self.assertEqual([value for _,value in sent],['60m',-1,'15m'])


class PublicEvidenceTests(unittest.TestCase):
    def test_public_snapshot_caches_queue_units_and_has_no_authentication(self):
        rows = [{'backend':'qpu.test','status':'available','qubits':3,'average_queue_time':120000,
                 'last_updated':'2026-12-10T12:00:00Z'}]
        with patch.object(ionq, '_snapshot', None), patch.object(ionq, '_get', return_value=rows) as get:
            result = ionq.backend_report()
            self.assertIn('average queue 2.0 min', result)
            self.assertEqual(result, ionq.backend_report())
            get.assert_called_once_with('/backends')

    def test_job_lookup_checks_identity_and_only_reads_explicit_job(self):
        job = '00000000-1234-4000-8000-000000000000'
        with patch.object(ionq, '_get', return_value={'id':job,'status':'completed','backend':'simulator'}) as get:
            self.assertIn('completed', ionq.job_report(job, 'test-key'))
            get.assert_called_once_with('/jobs/' + job, 'test-key')
            with self.assertRaises(ValueError):
                ionq.job_report('../jobs', 'test-key')
            get.assert_called_once()

    def test_github_followups_keep_the_named_repository(self):
        repo = 'https://github.com/ResearchForumOnline/TalkToAi-Code'
        self.assertEqual(github_request('show open issues in repo ResearchForumOnline/TalkToAi-Code'), ('issues', repo))
        self.assertEqual(github_request('what is the latest release?', repo), ('release', repo))
        self.assertEqual(github_request('build this project', repo), ('build', repo))

    def test_call_reports_actual_selected_model_and_does_not_start_inference(self):
        publish = Mock()
        with patch('ai_person.installed_choice', return_value=('my-local-model', True, {})):
            reply('.', [{'role':'user','content':'Zero, which model are you using?'}], 'auto',
                  threading.Event(), publish)
        self.assertIn('my-local-model', publish.call_args.args[1]['content'])
