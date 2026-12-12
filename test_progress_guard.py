import tempfile
import threading
import unittest
from unittest.mock import patch

import agent_core as core
from progress_guard import CommandProgressGuard, DiscoveryProgressGuard


class ProgressGuardTests(unittest.TestCase):
    def test_successful_shell_loop_stops_before_a_third_execution(self):
        cmd=('run_command',{'command':'python -c "print(42)"'})
        payloads,events,executed=self.run_fixture([cmd],command_result='Exit 0\n42\r\n')
        self.assertEqual(len(payloads),3)
        self.assertEqual(executed,['run_command']*2)
        self.assertEqual(sum(k=='tool' for k,v in events),2)
        self.assertEqual(sum(k=='message' and v.get('skipped',False) for k,v in events),1)
        self.assertIn('result was 42',next(v['content'] for k,v in events if k=='message' and v.get('source')=='local'))
        self.assertFalse(any(k=='status' and v=='Ready' for k,v in events))

    def test_command_guard_remembers_alternating_tools_and_resets_on_change(self):
        guard=CommandProgressGuard()
        for n in (1,2):
            for name in ('run_command','remote_run_command','desktop_run_command'):
                args={'command':'check','timeout':n}
                self.assertFalse(guard.blocked(name,args))
                self.assertEqual(guard.observe(name,args,'Exit 0\n7'),n==2)
        self.assertTrue(guard.blocked('remote_run_command',{'command':'check'}))
        guard.observe('edit_file',{},'edited',changed=True)
        for n in range(4):
            self.assertFalse(guard.blocked('run_command',args))
            guard.observe('run_command',args,str(n))
        self.assertEqual(CommandProgressGuard('Run the benchmark 4 times').limit,4)

    def test_identical_discovery_warns_then_bounds_repetition(self):
        guard=DiscoveryProgressGuard('selected/NIGHTFALL')
        for i in range(3):
            self.assertIsNone(guard.before('list_files',{}))
            notice=guard.observe('list_files',{},'project.godot\nscene.gd')
            self.assertEqual(notice is not None,i==2)
        self.assertIn('selected/NIGHTFALL',notice)
        self.assertIn('not task completion',notice)
        self.assertIn('not executed',guard.before('list_files',{}))
        self.assertFalse(guard.paused)
        guard.before('list_files',{})
        self.assertTrue(guard.paused)

    def test_different_results_arguments_and_mutation_reset_counts(self):
        guard=DiscoveryProgressGuard('project')
        for output in ('first','second','third'):
            self.assertIsNone(guard.observe('search_code',{'query':'player'},output))
        self.assertIsNone(guard.observe('search_code',{'query':'enemy'},'third'))
        for _ in range(3):guard.observe('list_files',{},'same')
        self.assertIsNotNone(guard.before('list_files',{}))
        guard.reset()
        self.assertIsNone(guard.before('list_files',{}))
        self.assertIsNone(guard.observe('list_files',{},'same'))

    def test_dynamic_browser_polling_and_source_reads_are_not_blocked(self):
        guard=DiscoveryProgressGuard('project')
        for name in ('browser','poll_process','read_file','read_project_files'):
            for _ in range(10):
                self.assertIsNone(guard.before(name,{}))
                self.assertIsNone(guard.observe(name,{},'same'))
        self.assertFalse(guard.entries)

    def test_signature_cache_is_bounded(self):
        guard=DiscoveryProgressGuard('project')
        for i in range(200):guard.observe('search_code',{'query':str(i)},'none')
        self.assertEqual(len(guard.entries),128)

    def test_repeated_source_reads_observe_external_edits_and_can_request_the_failing_line(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            guard = DiscoveryProgressGuard(folder)
            tools = core.ProjectTools(folder, False)
            path = Path(folder, 'example.py')
            source = ''.join(f'# line {n}\n' for n in range(1, 1200))
            path.write_text(source, encoding='utf-8')
            args = {'path': 'example.py'}
            for attempt in range(3):
                self.assertIsNone(guard.before('read_file', args))
                text = tools.execute('read_file', args)
                self.assertEqual(text, source)
                hint = guard.observe('read_file', args, text)
                self.assertEqual(hint is None, attempt < 2)
            self.assertIn('1-based line number', hint)
            self.assertFalse(guard.paused)
            path.write_text(source.replace('# line 650\n', 'updated = True\n'), encoding='utf-8')
            self.assertIsNone(guard.observe('read_file', args, tools.execute('read_file', args)))
            excerpt = tools.execute('read_file', dict(args, line='650'))
            self.assertIn('650: updated = True', excerpt)
            self.assertEqual(len(excerpt.splitlines()), 9)
            with self.assertRaisesRegex(ValueError, 'outside this file'):
                tools.execute('read_file', dict(args, line='0'))

    def test_latest_traceback_finds_the_exact_frame_in_an_already_read_project_file(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            guard = DiscoveryProgressGuard(folder)
            path = Path(folder) / 'with spaces' / 'example.py'
            reported = (f'Exit 1\nTraceback (most recent call last):\n  File "{path}", line 65, in build\n'
                        '  File "library.py", line 600, in load\nKeyError: color\n')
            guard.record_command(reported, True)
            args = {'path':'with spaces/example.py'}
            current = '\n'.join(f'new source {i}' for i in range(1, 100))
            excerpt = guard.traceback_excerpt('read_file', args, current)
            self.assertIn('65: new source 65', excerpt)
            self.assertNotIn('50: new source', excerpt)
            self.assertEqual(guard.traceback_excerpt('read_file', {'path':'unrelated/example.py'}, current), '')
            self.assertEqual(guard.traceback_excerpt('read_file', dict(args, line='6'), current), '')
            guard.record_command('Exit 0\nDone.', False)
            self.assertEqual(guard.traceback_excerpt('read_file', args, current), '')

    def run_fixture(self,commands,cancel=None,command_result=None):
        payloads=[];events=[];executed=[]
        def stream(_url,payload,_cancel):
            payloads.append(payload)
            name,args=commands[min(len(payloads)-1,len(commands)-1)]
            return iter([{'message':{'tool_calls':[{'function':{'name':name,'arguments':args}}]},'done':True}])
        original=core.ProjectTools.execute
        def execute(tools,name,args):
            executed.append(name)
            if name=='list_files':return 'project.godot\nscene.gd'
            if name=='run_command' and command_result is not None:return command_result
            return original(tools,name,args)
        with tempfile.TemporaryDirectory() as folder,patch.object(core,'stream_chat',side_effect=stream), \
                patch.object(core,'model_supports_vision',return_value=False),patch.object(core.ProjectTools,'execute',execute), \
                patch.object(core,'AUTO_CONTEXT',False),patch.object(core,'research_query',return_value=None):
            core.run_agent('http://fixture','fixture',[{'role':'user','content':'Improve this game'}],folder,True,
                           cancel or threading.Event(),lambda k,v:events.append((k,v)),rounds=9)
        return payloads,events,executed

    def test_agent_pauses_unproductive_loop_without_marking_complete(self):
        payloads,events,executed=self.run_fixture([('list_files',{})])
        self.assertEqual(len(payloads),5)
        self.assertEqual(executed,['list_files']*3)
        self.assertTrue(any(k=='status' and 'task remains unfinished' in v for k,v in events))
        self.assertFalse(any(k=='status' and v=='Ready' for k,v in events))
        self.assertEqual(sum(k=='message' and v.get('role')=='tool' for k,v in events),5)

    def test_agent_file_change_allows_fresh_discovery(self):
        commands=[('list_files',{})]*3+[('write_file',{'path':'new.txt','content':'new'})]+[('list_files',{})]*5
        _,events,executed=self.run_fixture(commands)
        self.assertEqual(executed.count('list_files'),6)
        self.assertIn('write_file',executed)
        self.assertTrue(any(k=='change' for k,v in events))

    def test_shell_results_cannot_reset_unchanged_discovery_loop(self):
        commands=[('list_files',{})]*3+[('run_command',{'command':'dir /s'}),('list_files',{}),('run_command',{'command':'dir /s /b'}),('list_files',{})]
        for outcome in ('Exit 1\nPowerShell syntax error','Exit 0\nSame source listing'):
            payloads,events,executed=self.run_fixture(commands,command_result=outcome)
            self.assertEqual(len(payloads),7)
            self.assertEqual(executed.count('list_files'),3)
            self.assertTrue(any(k=='status' and 'task remains unfinished' in v for k,v in events))

    def test_cancelled_agent_never_executes_discovery(self):
        cancel=threading.Event();cancel.set()
        payloads,_,executed=self.run_fixture([('list_files',{})],cancel)
        self.assertFalse(payloads)
        self.assertFalse(executed)


if __name__=='__main__':unittest.main()
