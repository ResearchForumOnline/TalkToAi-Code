"""Offline code authoring, path policy and stdio protocol tests."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import agent_core
from agent_workflow import check_evidence
from attachment_ingest import read_attachment
from chat_intent import requests_project_creation
from project_checks import detect_checks
from project_templates import create_project_template
import zmath_project as zm


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.home/'My project'
        self.root.mkdir()
        self.tools = agent_core.ProjectTools(self.root,True,project_only=True)

    def test_native_starter_paths_are_local_fresh_and_opt_in(self):
        expected = dict(device='pcm.zm', raster='raster.zm', inference='block.zm', views='views.zm')
        self.assertEqual({k:v[1] for k,v in zm.NATIVE_STARTERS.items()},expected)
        for kind in expected:
            folder = zm.starter_target(self.tools,kind)
            self.assertEqual(folder.parent,self.root)
            self.assertFalse(folder.exists())
            folder.mkdir()
            again = zm.starter_target(self.tools,kind)
            self.assertNotEqual(folder,again)
            again.write_text('keep',encoding='utf8')
            self.assertNotEqual(zm.starter_target(self.tools,kind),again)
            self.assertEqual(again.read_text(encoding='utf8'),'keep')
        with self.assertRaises(ValueError):
            zm.starter_target(self.tools,'../views')
        self.tools.act = False
        with self.assertRaises(PermissionError):
            zm.starter_target(self.tools,'device')

    @unittest.skipUnless(os.environ.get('QT_QPA_PLATFORM') == 'offscreen',
                         'Workbench UI regression requires offscreen Qt')
    def test_native_starter_revalidates_destination_and_compiler_before_launch(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest('PySide6 is unavailable')
        from zmath_workbench import ZMathDialog
        app = QApplication.instance() or QApplication([])
        compiler = zm.Compiler(self.home/zm.EXECUTABLE,'a'*64)
        with patch.object(zm,'preferred_compiler',return_value=compiler) as selected:
            dialog = ZMathDialog(self.tools,'',{},lambda _: None)
            self.addCleanup(dialog.reject)
            with patch.object(dialog,'launch') as launch:
                folder = zm.starter_target(self.tools,'views')
                folder.mkdir()
                dialog.create_starter('views',folder)
                launch.assert_not_called()
                fresh = zm.starter_target(self.tools,'views')
                selected.return_value = zm.Compiler(compiler.path,'b'*64)
                dialog.create_starter('views',fresh)
                launch.assert_not_called()
                self.assertIn('compiler changed',dialog.state.text())
                dialog.create_starter('views',fresh)
                launch.assert_called_once_with('starter',['new','views',str(fresh)])
        self.assertIsNotNone(app)

    def test_print_only_program_does_not_display_a_python_null_result(self):
        import json
        from zmath_project import response
        payload = dict(ok=True, value=None, type='void', steps=21, output='V14 result 15\\n')
        ok, message, _ = response('run', json.dumps(payload).encode())
        self.assertTrue(ok)
        self.assertIn('V14 result 15', message)
        self.assertIn('Program finished', message)
        self.assertNotIn('Returned None', message)

    def test_template_carries_real_source_and_does_not_autorun(self):
        with patch('subprocess.Popen',side_effect=AssertionError('unexpected command')):
            starter = create_project_template(self.root,'zmath-code','V14 signals')
            project = self.root/'V14 signals'
            self.assertEqual(starter['entrypoint'],'main.zm')
            self.assertEqual(set(starter['files']),{'main.zm','README.md'})
            program = project/'main.zm'
            self.assertEqual(program.read_text('utf8'),zm.EXAMPLE)
            self.assertIn('v14(payload)',zm.EXAMPLE)
            self.assertIn('1465',zm.INSTRUCTIONS)
            self.assertIn('12382',zm.INSTRUCTIONS)
            self.assertEqual(detect_checks(project)['engine'],'ZMath Code')
            self.assertEqual(detect_checks(project)['commands'],[])
            tools = agent_core.ProjectTools(project,True,project_only=True)
            evidence = tools.execute('run_checks',{})
            self.assertEqual(check_evidence(evidence)['status'],'unverified')
            self.assertIn('Check or run .zm',evidence)
            self.assertIn('main.zm',str(read_attachment(program)))
            with self.assertRaises(FileExistsError):
                create_project_template(self.root,'zmath-code','V14 signals')
        (project/'test_model.py').touch()
        self.assertEqual(detect_checks(project)['engine'],'Python / unittest')

    def test_review_obeys_plan_and_project_boundaries(self):
        (self.home/'outside.zm').write_text(zm.EXAMPLE,'utf8')
        (self.root/'main.zm').write_text(zm.EXAMPLE,'utf8')
        (self.root/'empty.zm').touch()
        self.assertEqual(zm.read_source(self.tools,'main.zm'),zm.EXAMPLE)
        for path in ('../outside.zm',self.root/'main.zm','.git/config.zm',
                     'main.zmb','x.txt:foo.zm','empty.zm'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                zm.read_source(self.tools,path)
        self.tools.act = False
        with self.assertRaises(PermissionError):
            zm.read_source(self.tools,'main.zm')

    def test_never_suggest_or_execute_project_supplied_compiler(self):
        fake = self.root/zm.EXECUTABLE
        fake.write_bytes(b'MZ00' if os.name=='nt' else b'\x7fELF')
        fake.chmod(0o700)
        with patch('os.get_exec_path',return_value=['.',str(self.root)]):
            self.assertEqual(zm.compiler_suggestion(self.root),'')
        with self.assertRaises(ValueError):
            zm.identify_compiler(fake,self.root)
        with self.assertRaises(ValueError):
            zm.identify_compiler(zm.EXECUTABLE,self.root)
        wrapper = self.home/zm.EXECUTABLE
        wrapper.write_text('#!/bin/sh\nexit 0\n','utf8')
        wrapper.chmod(0o700)
        with self.assertRaises(ValueError):
            zm.identify_compiler(wrapper,self.root)

    def test_bundle_choice_never_overrides_explicit_compiler_or_a_changed_file(self):
        package = self.home/'bundle'/'native'/'zmath'
        package.mkdir(parents=True)
        bundled = package/zm.EXECUTABLE
        choice = self.home/zm.EXECUTABLE
        for path in (bundled,choice):
            path.write_bytes(b'MZ00' if os.name=='nt' else b'\x7fELF')
            path.chmod(0o700)
        config = {'zmath_compiler':str(choice),
                  'zmath_compiler_sha256':zm.identify_compiler(choice,self.root).digest}
        with patch.object(sys,'frozen',True,create=True), \
             patch.object(sys,'_MEIPASS',str(package.parent.parent),create=True), \
             patch('subprocess.Popen',side_effect=AssertionError('executed during selection')):
            self.assertEqual(zm.preferred_compiler({},self.root).path,bundled)
            self.assertEqual(zm.preferred_compiler(config,self.root).path,choice)
            choice.write_bytes(choice.read_bytes()+b'changed')
            with self.assertRaisesRegex(ValueError,'changed'):
                zm.preferred_compiler(config,self.root)
            choice.unlink()
            with self.assertRaises(FileNotFoundError):
                zm.preferred_compiler(config,self.root)

    def test_only_single_reviewed_source_and_numeric_arguments_reach_the_bridge(self):
        source = '# {"action":"other"}\n'+zm.EXAMPLE
        data = zm.request('run',source,'encode','21, -5, 0.125, 2e-3')
        self.assertEqual(data.count(b'\n'),1)
        self.assertEqual(json.loads(data),dict(action='run',entry='encode',source=source,
                                                args=[21,-5,.125,.002],language='zm'))
        self.assertEqual(json.loads(zm.request('check',source)),
                         {'action':'check','source':source,'language':'zm'})
        values = json.loads(zm.request('run',source,'score','5, [3, 2], [1465, 12382], -1'))
        self.assertEqual(values['args'],[5,-1])
        self.assertEqual(values['vectors'],[[3,2],[1465,12382]])
        for invalid in ('true','[true]','[[1]]','[0.25]','[{}]','null','NaN',
                        '[9223372036854775808]','[1,2,3], key=2'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                zm.request('run',source,'score',invalid)
        for action, name, values in (('ssh','main',''),('run','foo;ls',''), ('run','main','1;echo'),
                ('run','main','0],"entry":"other"'),('run','main','1e999'),('run','main','"5"'),
                ('run','main',str(2**63)),('run','main',','.join(['1']*33))):
            with self.subTest(values=values), self.assertRaises(ValueError):
                zm.request(action,source,name,values)
        for packet in (b'',b'{}',b'{"ok":true}',b'{"ok":"false"}',b'{"ok":true}\n{}'):
            with self.assertRaises(ValueError):
                zm.response('run',packet)
        failed = b'{"ok":false,"error":"line 2: unknown function","line":2,"value":null}'
        self.assertEqual(zm.response('check',failed),(False,'line 2: unknown function',[]))

    def test_model_receives_the_selected_language_without_permission_changes(self):
        def run(kind,language,active=False):
            seen = []
            events = []
            def stream(url,payload,cancel):
                seen.append(payload['messages'][0]['content'])
                return iter([dict(message={'content':'No changes.'}, done=True,done_reason='stop')])
            with ExitStack() as stack:
                for name in ('DESKTOP_ACCESS','ACTIVE_REMOTE_ALLOWED','REMOTE_PILOT'):
                    stack.enter_context(patch.object(agent_core,name,False))
                stack.enter_context(patch.object(agent_core,'stream_chat',side_effect=stream))
                stack.enter_context(patch.object(agent_core,'model_supports_vision',return_value=False))
                agent_core.run_agent_zero('fixture','fixture',[{'role':'user','content':'Explain this project.'}],
                    self.root,active,threading.Event(),lambda k,v:events.append((k,v)),
                    task_kind=kind,code_language=language,rounds=2)
            self.assertTrue(seen,events)
            self.assertFalse(any(k=='change' for k,v in events))
            return seen[0]
        for kind,language in (('code','auto'),('code','unknown'),('chat','zmath')):
            self.assertNotIn(zm.GUIDANCE,run(kind,language))
        self.assertIn(zm.GUIDANCE,run('code','zmath'))
        self.assertIn(zm.GUIDANCE,run('code','zmath',True))

    def test_agent_saves_checked_file_and_pauses_once_for_local_review(self):
        self.assert_manual_review(0)

    def test_until_done_waits_for_manual_review_without_repairing_untested_source(self):
        self.assert_manual_review(-1)

    def assert_manual_review(self,minutes):
        seen, events = [], []
        def stream(url,payload,cancel):
            seen.append(payload['messages'][0]['content'])
            self.assertLessEqual(len(seen),2,'unnecessary model requests')
            if len(seen) == 1:
                message = {'content':'','tool_calls':[{'function':{'name':'write_file_checked',
                    'arguments':{'path':'main.zm','expected_sha256':'__absent__','content':zm.EXAMPLE}}}]}
            else:
                message = {'content':'Saved main.zm. Review the source before checking.'}
            return iter([dict(message=message,done=True,done_reason='stop')])
        with patch.object(agent_core,'stream_chat',side_effect=stream), \
             patch.object(agent_core,'model_supports_vision',return_value=False):
            agent_core._run_agent('fixture','fixture',[{'role':'user','content':'Create main.zm'}],
                self.root,True,threading.Event(),lambda k,v:events.append((k,v)),
                4,{'work_session_minutes':minutes},self.tools,code_language='zmath',keep_going=True)
        self.assertEqual((self.root/'main.zm').read_text('utf8'),zm.EXAMPLE)
        self.assertEqual([v['name'] for k,v in events if k=='tool'],['write_file_checked'])
        self.assertEqual(len(seen),2)
        self.assertTrue(any(k=='message' and 'Saved main.zm' in v.get('content','') for k,v in events))
        checkpoint = [v for k,v in events if k=='goal_checkpoint'][-1]
        self.assertEqual(checkpoint['verification']['status'],'unverified')
        self.assertIn('Check or run .zm',checkpoint['verification']['summary'])
        self.assertEqual(checkpoint['state'],'paused')
        self.assertNotIn('question_pending',dict(events))

    def test_zmath_project_requests_require_actual_creation_intent(self):
        for p in ('Create main.zm','Write a ZMath Code program','Build a ZMath project'):
            self.assertTrue(requests_project_creation(p),p)
        self.assertFalse(requests_project_creation('Show me how to write main.zm'))
        self.assertFalse(requests_project_creation('What does main.zm do?'))
