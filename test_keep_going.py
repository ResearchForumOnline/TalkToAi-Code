import copy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import agent_core as core


def response(name=None,args=None,text=''):
    message={'content':text}
    if name:message['tool_calls']=[{'id':'call_'+str(args),'function':{'name':name,'arguments':args or {}}}]
    return {'message':message,'done':True}


class KeepGoingTests(unittest.TestCase):
    def test_until_done_stops_on_identical_command_and_pairs_batch_ids(self):
        item = response('run_command', {'command':'echo hello'})
        item['message']['tool_calls'] = [dict(item['message']['tool_calls'][0],id=f'c{i}') for i in range(4)]
        with patch.object(core.ProjectTools,'execute',return_value='Exit 0\nhello') as execute:
            payloads,events=self.fixture([item],rounds=4,performance={'work_session_minutes':-1})
        self.assertEqual(execute.call_count,2)
        self.assertEqual(len(payloads),1)
        results=[v for k,v in events if k=='message' and v.get('role')=='tool']
        self.assertEqual([m['tool_call_id'] for m in results],['c0','c1','c2','c3'])
        self.assertTrue(results[-1]['skipped'])
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'paused')

    def test_until_done_does_not_pass_off_a_promise_as_work(self):
        first='The earlier experiment was interrupted. I’ll resume the current objective from the observed state, avoid repeating completed actions, and report the result directly.'
        second='I’m not stopping here. I’ll continue the current task, use the next available tool when it adds evidence, and report the result directly.'
        payloads,events=self.fixture([response(text=first),response(text=second)],rounds=4,performance={'work_session_minutes':-1})
        self.assertEqual(len(payloads),2)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'paused')
        self.assertEqual(sum(k=='discard_partial' for k,v in events),2)
        replies=[v['content'] for k,v in events if k=='message']
        self.assertEqual(len(replies),1)
        self.assertIn('No task tools ran',replies[0])
        payloads,events=self.fixture([response(text=first),response('read_file',{'path':'1.txt'}),
                                      response(text='I found the note in 1.txt.')],rounds=4)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'completed')
        self.assertEqual(sum(k=='tool' for k,v in events),1)

    def fixture(self,sequence,rounds=2,keep=True,cancel_at=None,worker=False,improvement=False,check_results=None,running_jobs=None,performance=None,request='Inspect the requested source files'):
        events=[];payloads=[];cancel=threading.Event()
        jobs=Mock() if running_jobs is not None else None
        if jobs is not None:jobs.running.return_value=running_jobs
        checks=iter(check_results) if check_results is not None else None
        original_execute=core.ProjectTools.execute
        def execute(tools,name,args):
            if name=='run_checks' and checks is not None:return next(checks)
            return original_execute(tools,name,args)
        def stream(_url,payload,_cancel,*,local_only=False):
            self.assertEqual(local_only, worker)
            payloads.append(copy.deepcopy(payload))
            self.assertLess(len(payloads),55,'An unchanged test fixture was retried indefinitely')
            item=sequence[min(len(payloads)-1,len(sequence)-1)]
            if cancel_at==len(payloads):cancel.set()
            if isinstance(item,BaseException):raise item
            return iter([item])
        with tempfile.TemporaryDirectory() as folder:
            for i in range(8):Path(folder,f'{i}.txt').write_text(f'Observed source {i}')
            with patch.object(core,'stream_chat',side_effect=stream),patch.object(core,'model_supports_vision',return_value=False),patch.object(core,'AUTO_CONTEXT',False),patch.object(core.ProjectTools,'execute',execute):
                if worker or improvement:
                    tools=core.ProjectTools(folder,True,cancel)
                    try:core._run_agent('fixture','fixture',[{'role':'user','content':request}],folder,True,cancel,
                                       lambda k,v:events.append((k,v)),rounds,performance,tools,worker_mode=worker,improvement_mode=improvement,keep_going=keep)
                    finally:
                        if tools.jobs:tools.jobs.close()
                else:
                    core.run_agent('fixture','fixture',[{'role':'user','content':request}],folder,True,cancel,
                                   lambda k,v:events.append((k,v)),rounds=rounds,keep_going=keep,jobs=jobs,performance=performance)
        return payloads,events

    def test_until_done_continues_past_three_passes_and_respects_stop(self):
        sequence=[response('read_file',{'path':f'{i}.txt'}) for i in range(7)]+[response(text='All seven files were inspected.')]
        for cancel_at,expected in ((None,'completed'),(6,'stopped')):
            with self.subTest(cancel_at=cancel_at):
                payloads,events=self.fixture(sequence,rounds=1,performance={'work_session_minutes':-1},cancel_at=cancel_at)
                self.assertEqual(len(payloads),cancel_at or 8)
                checkpoints=[v for k,v in events if k=='goal_checkpoint']
                self.assertEqual(checkpoints[-1]['state'],expected)
                self.assertTrue(all(v['total_passes'] is None and v['session_minutes']==-1 for v in checkpoints))

    def test_until_done_verifies_real_change_before_accepting_report(self):
        sequence=[response('write_file',{'path':'probe.py','content':'checked = True\n'}),
                  response(text='Premature unverified report.'),response(text='File and checks finished.')]
        payloads,events=self.fixture(sequence,rounds=4,performance={'work_session_minutes':-1},check_results=['Exit 0\nSyntax OK'])
        self.assertEqual([v['name'] for k,v in events if k=='tool'],['write_file','run_checks'])
        self.assertEqual([v['automatic'] for k,v in events if k=='tool' and v['name']=='run_checks'],[True])
        self.assertTrue(any(m.get('tool_name')=='run_checks' and 'Syntax OK' in m['content'] for m in payloads[-1]['messages']))
        self.assertFalse(any(k=='message' and v.get('content')=='Premature unverified report.' for k,v in events))
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'completed')

    def test_until_done_repeated_read_recovers_then_waits_for_real_input(self):
        read=response('read_file',{'path':'0.txt'})
        for replies,last_state in (([read]*4+[response('read_file',{'path':'1.txt'}),response(text='Both sources inspected.')],'completed'),
                                   ([read],'awaiting answer')):
            with self.subTest(state=last_state):
                payloads,events=self.fixture(replies,rounds=32,performance={'work_session_minutes':-1})
                self.assertLessEqual(len(payloads),6)
                self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],last_state)
                self.assertEqual(sum(k=='question_pending' for k,v in events),int(last_state=='awaiting answer'))

    def test_until_done_model_outage_keeps_job_and_does_not_repeat_actions(self):
        payloads,events=self.fixture([response('read_file',{'path':'0.txt'}),ConnectionError('model offline')],performance={'work_session_minutes':-1})
        self.assertLessEqual(len(payloads),3)
        self.assertEqual([v['name'] for k,v in events if k=='tool'],['read_file'])
        self.assertIn('reconnect',[v['question'] for k,v in events if k=='question_pending'][-1])
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'awaiting answer')

    def test_until_done_failed_project_check_runs_once_for_unchanged_source(self):
        sequence=[response('write_file',{'path':'probe.py','content':'checked = True\n'}),response(text='I have finished.')]
        _,events=self.fixture(sequence,rounds=4,performance={'work_session_minutes':-1},check_results=['Exit 1\nFAIL: probe_case'])
        self.assertEqual([v['name'] for k,v in events if k=='tool'],['write_file','run_checks'])
        self.assertIn('verify',[v['question'] for k,v in events if k=='question_pending'][-1])
        states=[v for k,v in events if k=='goal_checkpoint']
        self.assertEqual(states[-1]['verification']['status'],'failed')
        self.assertEqual(states[-1]['state'],'awaiting answer')

    def test_progress_continues_same_history_until_third_pass(self):
        sequence=[response('read_file',{'path':f'{i}.txt'}) for i in range(5)]+[response(text='Inspected the five requested files.')]
        payloads,events=self.fixture(sequence)
        self.assertEqual(len(payloads),6)
        checkpoints=[v for k,v in events if k=='goal_checkpoint']
        self.assertEqual([v['state'] for v in checkpoints],['continuing','continuing','completed'])
        self.assertEqual([v['pass'] for v in checkpoints],[1,2,3])
        self.assertEqual([v['steps'] for v in checkpoints],[2,4,6])
        for payload in payloads:
            pending=set()
            for message in core.provider_messages(payload['messages']):
                if message['role']=='tool':
                    self.assertIn(message['tool_call_id'],pending);pending.remove(message['tool_call_id'])
                else:
                    self.assertFalse(pending)
                    pending.update(c['id'] for c in message.get('tool_calls',[]))
            self.assertFalse(pending)
        self.assertTrue(any('Observed source 0' in m.get('content','') for m in payloads[-1]['messages']))

    def test_unchanged_source_reads_do_not_fuel_all_three_passes(self):
        payloads,events=self.fixture([response('read_file',{'path':'0.txt'})])
        self.assertEqual(len(payloads),4)
        checkpoint=[v for k,v in events if k=='goal_checkpoint'][-1]
        self.assertEqual(checkpoint['state'],'paused')
        self.assertEqual(checkpoint['progress_observations'],0)

    def test_administrative_tools_alone_do_not_count_as_progress(self):
        payloads,events=self.fixture([response('enable_tools',{'group':''})])
        self.assertEqual(len(payloads),2)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['paused'])

    def test_error_prevents_automatic_next_pass(self):
        payloads,events=self.fixture([response('read_file',{'path':'0.txt'}),response('read_file',{'path':'missing.txt'})])
        self.assertEqual(len(payloads),2)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['paused'])

    def test_failed_check_repaired_then_passed_check_allows_next_pass(self):
        sequence=[response('run_checks',{}),response('edit_file',{'path':'0.txt','old_text':'Observed source 0','new_text':'Repaired source'}),
                  response('run_checks',{}),response(text='Repaired and checked the requested source.')]
        payloads,events=self.fixture(sequence,rounds=3,check_results=['Exit 1\nTest failed','Exit 0\nTests passed'])
        self.assertEqual(len(payloads),4)
        checkpoints=[v for k,v in events if k=='goal_checkpoint']
        self.assertEqual([v['state'] for v in checkpoints],['continuing','completed'])
        self.assertEqual(checkpoints[0]['verification']['status'],'passed')
        self.assertEqual(checkpoints[0]['changes'],1)

    def test_failed_check_nudge_targets_diagnosis_and_preserves_batch(self):
        payloads,events=self.fixture([response('run_checks',{}),response(text='Blocked.')],rounds=3,check_results=['Exit 1\nFAIL: validation_case'])
        prompts=[m['content'] for m in payloads[1]['messages'] if m['role']=='user']
        self.assertTrue(any('exact failing test/assertion' in prompt and 'Preserve the tests' in prompt for prompt in prompts))
        self.assertFalse(any(k=='status' and v=='Ready' for k,v in events))

    def test_successful_read_does_not_clear_a_failed_check(self):
        sequence=[response('run_checks',{}),response('read_file',{'path':'0.txt'})]
        payloads,events=self.fixture(sequence,check_results=['Exit 1\nTest failed'])
        self.assertEqual(len(payloads),2)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['paused'])

    def test_edits_after_recovery_require_fresh_pass_before_extension(self):
        sequence=[response('run_checks',{}),response('run_checks',{}),
                  response('edit_file',{'path':'0.txt','old_text':'Observed source 0','new_text':'Later edit'})]
        payloads,events=self.fixture(sequence,rounds=3,check_results=['Exit 1\nTest failed','Exit 0\nTests passed'])
        self.assertEqual(len(payloads),3)
        checkpoint=[v for k,v in events if k=='goal_checkpoint'][-1]
        self.assertEqual(checkpoint['state'],'paused')
        self.assertEqual(checkpoint['verification']['status'],'stale')

    def test_research_evidence_check_is_optional_in_provider_schema(self):
        parameters=core.RESEARCH_TOOLS[0]['function']['parameters']
        self.assertIn('verify_evidence',parameters['properties'])
        self.assertNotIn('verify_evidence',parameters['required'])

    def test_final_prose_cannot_hide_failed_tool_action(self):
        sequence=[response('read_file',{'path':'missing.txt'}),response(text='Everything is complete.')]
        payloads,events=self.fixture(sequence,rounds=8)
        self.assertEqual(len(payloads),3)
        checkpoint=[v for k,v in events if k=='goal_checkpoint'][-1]
        self.assertEqual(checkpoint['state'],'paused')
        self.assertIn('Tool failures remain without verified recovery',checkpoint['blockers'])
        self.assertFalse(any(k=='status' and v=='Ready' for k,v in events))
        self.assertIn('recovery is not verified',payloads[-1]['messages'][-1]['content'])

    def test_completion_review_can_recover_failed_check(self):
        sequence=[response('run_checks',{}),response(text='Done.'),response('run_checks',{}),response(text='Checks pass now.')]
        payloads,events=self.fixture(sequence,rounds=8,check_results=['Exit 1\nFailed','Exit 0\nPassed'])
        self.assertEqual(len(payloads),4)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['completed'])
        self.assertEqual([v for k,v in events if k=='status'][-1],'Ready')

    def test_final_response_with_owned_jobs_is_unfinished_after_one_review(self):
        payloads,events=self.fixture([response(text='The build is complete.')],rounds=8,running_jobs=['job-123'])
        self.assertEqual(len(payloads),2)
        checkpoint=[v for k,v in events if k=='goal_checkpoint'][-1]
        self.assertEqual(checkpoint['state'],'paused')
        self.assertIn('Owned processes still running: job-123',checkpoint['blockers'])
        self.assertFalse(any(k=='status' and v=='Ready' for k,v in events))

    def test_last_available_step_still_cannot_claim_failed_task_completed(self):
        payloads,events=self.fixture([response('read_file',{'path':'missing.txt'}),response(text='Done.')],rounds=2,keep=False)
        self.assertEqual(len(payloads),2)
        self.assertIn('task unfinished',[v for k,v in events if k=='status'][-1])

    def test_complete_response_finishes_without_spending_remaining_passes(self):
        payloads,events=self.fixture([response(text='Finished the requested explanation.')])
        self.assertEqual(len(payloads),1)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['completed'])

    def test_cancel_stops_before_executing_returned_tool(self):
        payloads,events=self.fixture([response('read_file',{'path':'0.txt'})],cancel_at=1)
        self.assertEqual(len(payloads),1)
        self.assertFalse(any(k=='tool' for k,v in events))
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'],['stopped'])

    def test_worker_improvement_and_default_stay_single_pass(self):
        sequence=[response('read_file',{'path':f'{i}.txt'}) for i in range(6)]
        for options in ({'keep':False},{'worker':True},{'improvement':True}):
            payloads,events=self.fixture(sequence,**options)
            self.assertEqual(len(payloads),2)
            self.assertFalse(any(k=='goal_checkpoint' for k,v in events))

    def test_even_continuous_new_observations_stop_at_selected_three_pass_limit(self):
        payloads,events=self.fixture([response('read_file',{'path':f'{i}.txt'}) for i in range(8)])
        self.assertEqual(len(payloads),6)
        self.assertEqual([v['state'] for k,v in events if k=='goal_checkpoint'][-1],'paused')


if __name__=='__main__':unittest.main()
