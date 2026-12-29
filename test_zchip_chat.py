"""Isolated Studio composer tests. Use no windows, network, actual models or application state."""
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import studio
import zchip_math


class Inline:
    """Drive the worker synchronously, leaving UI events queued for the cancellation tests."""
    def __init__(self, *, target, daemon):
        self.start = target


class ZChipGuideTests(unittest.TestCase):
    def test_local_guide_uses_no_model_or_desktop_actions(self):
        for count,label in [(None,'unavailable'),(1,'1 logical processor.'),(4,'4 logical processors.')]:
            with patch('os.cpu_count',return_value=count):
                view=SimpleNamespace(task={},attachments=[],begin_local_run=Mock(),bus=Mock())
                self.assertTrue(studio.Studio.natural_control(view,'  /ZCHIP AUTO '))
                view.begin_local_run.assert_called_once()
                event,end=view.bus.event.emit.call_args_list
                self.assertEqual(event.args[0],'app_reply')
                self.assertEqual(end.args,('finished',None))
                guide=event.args[1]
                self.assertIn(label,guide)
                self.assertIn('Create verified ZIPs',guide)
                self.assertIn('try six',guide)
                self.assertIn('https://github.com/ResearchForumOnline/ZChip',guide)

    def test_guide_is_an_exact_unattached_command(self):
        for task,attachments,text in [({},[],'/zchip auto archive test'),
                                      ({},['file'],'/zchip auto'),
                                      ({'pending_question':'question'},[],'/zchip auto')]:
            view=SimpleNamespace(task=task,attachments=attachments)
            with patch('zchip_math.zchip_auto_guide') as guide, \
                    patch('studio.connection_requests.request',side_effect=LookupError('normal routing')):
                with self.assertRaises(LookupError):
                    studio.Studio.natural_control(view,text)
                guide.assert_not_called()


class ZChipChatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(studio, 'HOME', self.root))
        self.enterContext(patch.object(studio, 'STATE', self.root))
        self.enterContext(patch.object(studio, 'threading', SimpleNamespace(Thread=Inline, Event=threading.Event)))
        for key in ('set_active_provider', 'ensure_local_model', 'ensure_local_runtime', 'ensure_amd_tunnel',
                    'save_document', 'load_documents', 'attachment_context', 'lookup_chat_web', 'run_agent'):
            self.enterContext(patch.object(studio, key))
        studio.load_documents.return_value = ([], [])
        studio.attachment_context.return_value = ('\nDocument', [])
        self.route = self.enterContext(patch.object(studio, 'choose_route', return_value={
            'url':'offline', 'route':'local', 'model':'other'}))
        self.installed = self.enterContext(patch.object(studio, 'qwen4_weights', return_value=self.root/'verified.gguf'))
        self.conversation = self.enterContext(patch.object(studio, 'run_conversation'))
        self.events = []
        self.w = w = SimpleNamespace(
            config={'local_large_model':'spectramind-q', 'local_model':'other', 'auto_tune':False},
            task={'kind':'chat', 'project':str(self.root), 'title':'Chat', 'id':'A', 'messages':[]},
            busy=False, attachments=[], attachment_read=None, specialists={}, stop_report_request='',
            route=Mock(), mode=Mock(), prompt=Mock(), status=Mock(), performance_label=Mock(),
            bus=SimpleNamespace(event=SimpleNamespace(emit=lambda k,d:self.events.append((k,d)))),
            handle_run_control=Mock(return_value=False), handle_checklist=Mock(return_value=False),
            accept_saved_scene=Mock(return_value=False), natural_control=Mock(return_value=False),
            current_task_goal=Mock(return_value=None), server_name=Mock(return_value='server'),
            _qwen4_folder=Mock(return_value=self.root), models_dialog=Mock(), prepare_task_target=Mock(return_value=False),
            set_busy=lambda value:setattr(w, 'busy', value), render=Mock(), persist=Mock(), clear_attachments=Mock(),
            log_run_event=Mock(), zero_avatar=Mock(), begin_checklist=Mock(), _auto_install_openzero=Mock(return_value=False),
            model_performance=Mock(return_value={'num_ctx':8192}), _local_chat_performance=lambda selected,opts:opts,
            _tuned_performance=lambda selected,opts:opts, qwen4_profile=Mock(return_value=(Mock(), {
                'route':'local_large', 'engine':'llama.cpp', 'model':'spectramind-q', 'url':'offline'})))
        for name in ('_qwen4_selected', '_native_large_ready', 'retry_index'):
            setattr(w, name, getattr(studio.Studio, name).__get__(w))
        w.route.currentIndex.return_value = studio.MODEL_ROUTES.index('local_large')
        w.mode.currentText.return_value = 'Act'

    def submit(self, text='Calculate 11 + 7', *, retry=False):
        self.w.prompt.toPlainText.return_value = text
        self.w.prompt.clear.side_effect = lambda:setattr(self.w.prompt.toPlainText, 'return_value', '')
        studio.Studio.send(self.w, retry=retry)
        self.assertFalse([v for k,v in self.events if k=='error'], self.events)

    def deliver(self):
        for kind,data in self.events:
            studio.Studio.handle_event(self.w, kind, data)

    def test_exact_result_uses_real_chat_history_and_no_provider(self):
        w = self.w
        w.task['messages'] = [{'role':'user','content':'Hello'}, {'role':'assistant','content':'Hi'}]
        with patch.object(zchip_math, 'calculate', return_value='18') as calculate:
            self.submit()
        self.installed.assert_called_with(self.root, 'spectramind-q')
        calculate.assert_called_once_with('Calculate 11 + 7')
        self.assertEqual([k for k,v in self.events], ['zmath_reply','finished'])
        self.deliver()
        self.assertFalse(w.busy)
        self.assertTrue(w.chat_response_received)
        self.assertEqual(len(w.task['messages']), 4)
        self.assertEqual(w.task['messages'][-2], {'role':'user','chat_mode':'conversation','content':'Calculate 11 + 7'})
        self.assertEqual(w.task['messages'][-1], {'role':'assistant','content':'18','source':'local','calculator':'ZMath'})
        self.assertNotIn('model_route', w.task)
        self.assertNotIn('chat_retry_index', w.task)
        self.assertIn('ZMath', w.route_description)
        w.persist.assert_called()
        self.route.assert_not_called()
        self.conversation.assert_not_called()
        w.qwen4_profile.assert_not_called()
        studio.run_agent.assert_not_called()
        w.chat_welcome = Mock()
        w.transcript = Mock()
        w.transcript.verticalScrollBar.return_value = SimpleNamespace(value=lambda:0, maximum=lambda:0)
        w.format_chat_turns = w._update_voice_controls = Mock()
        studio.Studio.render(w)
        self.assertIn('TalkToAi · ZMath\n\n18', w.transcript.setMarkdown.call_args.args[0])

    def test_backend_missing_or_unsupported_follows_the_selected_model(self):
        with patch.object(zchip_math, 'calculate', return_value=None):
            self.submit('How much is 5 / 2?')
        self.w.qwen4_profile.assert_called_once()
        self.conversation.assert_called_once()
        self.assertEqual(self.conversation.call_args.args[2][-1]['content'],'How much is 5 / 2?')
        self.assertNotIn('zmath_reply', [k for k,v in self.events])

    def test_composer_does_not_sanitize_a_nonprintable_prompt_into_arithmetic(self):
        with patch.object(zchip_math, 'calculate') as calculate:
            self.submit('7 + 2\n')
        calculate.assert_not_called()
        self.conversation.assert_called_once()

    def test_complete_input_reaches_the_helper_without_normalizing_spaces(self):
        text = '  Calculate 11   + 7?  '
        with patch.object(zchip_math, 'calculate', return_value='18') as calculate:
            self.submit(text)
        calculate.assert_called_once_with(text)
        self.deliver()
        self.assertEqual(self.w.task['messages'][-1]['content'], '18')

    def test_explicit_web_lookup_is_kept_on_the_search_path(self):
        studio.lookup_chat_web.return_value = {'sources':[]}
        with patch.object(studio, 'chat_web_query', return_value='Calculate 11 + 7'), \
                patch.object(zchip_math, 'calculate') as calculate:
            self.submit()
        calculate.assert_not_called()
        studio.lookup_chat_web.assert_called_once()
        self.assertNotIn('zmath_reply', [k for k,v in self.events])

    def test_cancellation_before_dispatch(self):
        def cancel(text):
            self.w.cancel.set()
            return '18'
        with patch.object(zchip_math, 'calculate', side_effect=cancel):
            self.submit()
        self.assertEqual([k for k,v in self.events], ['finished'])
        self.deliver()
        self.assertEqual(self.w.task['chat_retry_index'], 0)
        self.w.qwen4_profile.assert_not_called()

    def test_cancellation_after_dispatch(self):
        with patch.object(zchip_math, 'calculate', return_value='18'):
            self.submit()
        self.w.cancel.set()
        self.deliver()
        self.assertEqual(len(self.w.task['messages']), 1)
        self.assertEqual(self.w.task['chat_retry_index'], 0)

    def test_late_result_from_another_turn_is_discarded(self):
        self.w.cancel = threading.Event()
        self.w.busy = True
        studio.Studio.handle_event(self.w, 'zmath_reply', (threading.Event(), '18'))
        self.assertFalse(self.w.task['messages'])

    def test_unverified_model_is_never_bypassed(self):
        self.installed.return_value = None
        with patch.object(zchip_math, 'calculate') as calculate:
            self.submit()
        calculate.assert_not_called()
        self.w.models_dialog.assert_called_once()
        self.w.prompt.clear.assert_not_called()
        self.assertEqual(self.w.task['messages'], [])

    def test_disallowed_contexts_continue_through_normal_routing(self):
        # Stop each run after routing. Each subcase starts with fresh task state.
        w = self.w
        cases = (
            ('other edition', {'model':studio.QWEN4_MODEL}), ('auto', {'route':'auto'}),
            ('code', {'kind':'code'}), ('quantum', {'workspace':'quantum'}),
            ('specialist', {'agent_focus':'game'}), ('pending', {'pending_question':{'question':'Which?'}}),
            ('task goal', {'task_goal':{'objective':'Work'}}), ('session instruction', {'session_note':'Answer in words'}),
            ('previous tool', {'messages':[{'role':'user','content':'List files','chat_mode':'tools'},
                                           {'role':'assistant','content':'Done'}]}),
            ('prior document', {'messages':[{'role':'user','content':'Read','document_refs':['one']},
                                            {'role':'assistant','content':'Done'}]}),
            ('attached', {'attachments':['one']}), ('retry', {'retry':True}),
            ('control', {'control':True}), ('tools', {'tools':True}),
        )
        with patch.object(zchip_math, 'calculate', return_value='18') as calculate:
            for label, values in cases:
                with self.subTest(label=label):
                    overrides = dict(values)
                    w.busy = False
                    self.events.clear()
                    w.config['local_large_model'] = overrides.pop('model','spectramind-q')
                    w.route.currentIndex.return_value = studio.MODEL_ROUTES.index(overrides.pop('route','local_large'))
                    w.attachments = overrides.pop('attachments', [])
                    w.natural_control.return_value = overrides.pop('control', False)
                    retry = overrides.pop('retry', False)
                    tools = overrides.pop('tools', False)
                    w.task = dict({'kind':'chat','title':'Chat','messages':[], 'id':'A', 'project':str(self.root)}, **overrides)
                    if retry:
                        w.task['messages'] = [{'role':'user','content':'Calculate 11 + 7','chat_mode':'conversation'}]
                    with patch.object(studio, 'chat_requests_tools', return_value=tools):
                        self.submit(retry=retry)
                    calculate.assert_not_called()
                    self.assertNotIn('zmath_reply', [k for k,v in self.events])

    def test_full_prompt_is_required_and_only_canonical_answers_are_used(self):
        with patch.object(zchip_math, 'calculate') as calculate:
            for text in ('question', '7+3\nmore', '2\t+2', '2+2'+' '*254, '7 + 2\u200b'):
                self.assertIsNone(studio._zmath_answer(text))
            calculate.assert_not_called()
            for answer in ('-15', '0', '998'):
                calculate.return_value = answer
                self.assertEqual(studio._zmath_answer('please compute 7 + 3?'),answer)
                calculate.assert_called_with('please compute 7 + 3?')
            for bad in ('01','-0','1.2','1 more','1000000000000000000',1,False,None):
                calculate.return_value = bad
                self.assertIsNone(studio._zmath_answer('2+3'))
            calculate.side_effect = OSError('no library')
            self.assertIsNone(studio._zmath_answer('2+3'))

    def test_comparison_releases_exact_edition_if_it_was_cold(self):
        self.w.route.currentIndex.return_value = studio.MODEL_ROUTES.index('local')
        self.w.qwen4_runtime = Mock()
        self.w.qwen4_runtime.running.return_value = False
        with patch('benchmark_models.compare_routes', return_value={'results':[]}):
            studio.Studio.compare_installed_models(self.w)
        self.w.qwen4_runtime.stop_for_library.assert_called_once_with(self.root,'spectramind-q')

    def test_comparison_preserves_an_already_running_session(self):
        self.w.route.currentIndex.return_value = studio.MODEL_ROUTES.index('local')
        self.w.qwen4_runtime = Mock()
        self.w.qwen4_runtime.running.return_value = True
        with patch('benchmark_models.compare_routes', return_value={'results':[]}):
            studio.Studio.compare_installed_models(self.w)
        self.w.qwen4_runtime.stop_for_library.assert_not_called()

    def test_packaged_exact_core_when_present(self):
        if zchip_math.calculate('2 + 3') is None:
            self.skipTest('Packaged ZMath core unavailable')
        self.submit('What is 18 * (7 + 2)?')
        self.deliver()
        self.assertEqual(self.w.task['messages'][-1]['content'],'162')
        self.w.qwen4_profile.assert_not_called()
        self.assertEqual(studio._zmath_answer('calculate 2026-12-27'), '1987')
        for text in ('3/2','show your work for 1+1','2+3 and edit this file','2,3+1',
                     '2026-12-27', 'What is 2026-12-27?', "WHAT'S 5/11/2026 ?"):
            self.assertIsNone(studio._zmath_answer(text))


if __name__ == '__main__':
    unittest.main()
