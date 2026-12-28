"""Model capability must govern coordinate control, even with Desktop access."""

import json
import os
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import agent_core as core


class ComputerRouteTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows-only PC Pilot schema')
    def test_click_requires_the_current_preview_and_cannot_chain_blind_inputs(self):
        delivered,errors=[],[]
        def execute(tools,name,args):
            self.assertEqual(name,'computer')
            delivered.append(args['action'])
            if args['action']=='screenshot':
                return json.dumps({'type':'image','artifact':str(tools.root/'mock.png')})
            return json.dumps({'input_delivered':True})
        turns=iter((['screenshot','click_point'],['click_point','click'],['click_point'],[]))
        def stream(url,payload,cancel):
            actions=next(turns)
            message={'content':'Finished.'}
            if actions:
                message={'content':'','tool_calls':[
                    {'id':'step-'+str(i)+'-'+str(len(payload['messages'])),
                     'function':{'name':'computer','arguments':{'action':a,'value':'10,15'}}}
                    for i,a in enumerate(actions)]}
            yield {'message':message,'done':True,'eval_count':1,'eval_duration':1000000000}
        with tempfile.TemporaryDirectory() as project, patch.object(core,'stream_chat',side_effect=stream), \
                patch.object(core.ProjectTools,'execute',execute), patch.object(core,'image_for_model',return_value='image'), \
                patch.object(core,'model_supports_vision',return_value=True),patch.object(core,'DESKTOP_ACCESS',True), \
                patch.object(core,'PC_PILOT',True),patch.object(core,'AUTO_CONTEXT',False),patch.object(core,'ACTIVE_PROVIDER',None):
            core.run_agent('fixture','fixture',[{'role':'user','content':'Inspect a window using PC Pilot.'}],
                           project,True,threading.Event(),lambda kind,value: errors.append(value) if kind=='result' else None,
                           rounds=5,performance={'num_ctx':32768})
        self.assertEqual(delivered,['screenshot','click_point'])
        self.assertEqual(sum('No unambiguous preview' in e for e in errors),2)
        self.assertEqual(sum('Skipped a second desktop input' in e for e in errors),1)

    def test_model_receives_intact_controls_in_a_short_context(self):
        controls=[{'id':str(i),'type':'Pane','enabled':True,'name':'Item '+str(i)} for i in range(100)]
        controls[-1]['focused']=True
        raw=json.dumps({'controls':controls,'title':'Fixture'})
        messages=[{'role':'system','content':'Fixture'},{'role':'user','content':'Inspect a window.'},
                  {'role':'assistant','tool_calls':[{'id':'c','function':{'name':'computer','arguments':{'action':'inspect'}}}]},
                  {'role':'tool','tool_name':'computer','tool_call_id':'c','content':raw}]
        result=core.context_window(messages,9000)
        view=json.loads(result[-1]['content'])
        self.assertEqual(view['controls'][0]['id'],'99')
        self.assertGreater(view['omitted'],0)
        self.assertEqual(messages[-1]['content'],raw)

    def test_compact_browser_context_retains_actionable_ref_and_verification(self):
        rows=[f'- link "Row {i}" [ref=s12345678:e{i}]' for i in range(500)]
        rows.append('- button "Submit" [ref=s12345678:e500] [in-view]')
        data={'page':'\n'.join(rows)+'\n\nVisible page text\nStatus pending',
              'roles':{'button':1,'link':500},'observed':False,'input_delivered':True,
              'next':'Check the result. Do not repeat the click.'}
        raw=json.dumps(data)
        messages=[{'role':'system','content':'Fixture'},{'role':'user','content':'Check the form.'},
                  {'role':'assistant','tool_calls':[{'id':'b','function':{'name':'browser','arguments':{'action':'inspect'}}}]},
                  {'role':'tool','tool_name':'browser','tool_call_id':'b','content':raw}]
        output=core.context_window(messages,4500)[-1]['content']
        self.assertLessEqual(len(output),1500)
        view=json.loads(output)
        self.assertTrue(view['input_delivered'] and not view['observed'])
        self.assertIn('Submit" [ref=s12345678:e500]',view['page'])
        self.assertIn('Status pending',view['page'])
        self.assertEqual(view['roles'],data['roles'])
        self.assertEqual(messages[-1]['content'],raw)

    def test_agent_pauses_on_three_identical_browser_captures_with_observed_facts(self):
        events, captures = [], []
        original = core.ProjectTools.execute
        def execute(tools, name, args):
            if name != 'browser' or args.get('action') != 'screenshot':
                return original(tools, name, args)
            captures.append(args)
            return json.dumps({'type':'image', 'artifact':str(tools.root / 'fixture.png'),
                               'title':'Fixture title', 'url':'https://example.org/', 'headings':[],
                               'unchanged_captures':len(captures)-1})
        def stream(url, payload, cancel):
            self.assertLess(len(captures), 3)
            yield {'message':{'content':'', 'tool_calls':[{'id':'capture-' + str(len(captures)),
                    'function':{'name':'browser','arguments':{'action':'screenshot'}}}]},
                   'done':True,'eval_count':1,'eval_duration':1000000000}
        with tempfile.TemporaryDirectory() as project, patch.object(core, 'stream_chat', side_effect=stream), \
             patch.object(core.ProjectTools, 'execute', execute), patch.object(core, 'model_supports_vision', return_value=False), \
             patch.object(core, 'AUTO_CONTEXT', False), patch.object(core, 'ACTIVE_PROVIDER', None):
            core.run_agent('fixture', 'fixture', [{'role':'user','content':'Use the browser to inspect the visual result.'}],
                           project, True, threading.Event(), lambda kind,value: events.append((kind,value)),
                           rounds=5, performance={'num_ctx':32768})
        self.assertEqual(len(captures), 3)
        self.assertEqual(sum(kind == 'artifact' for kind, _ in events), 1)
        answers = [m['content'] for kind,m in events if kind == 'message' and m.get('source') == 'local']
        self.assertIn('Fixture title', answers[-1])
        self.assertIn('no accessible headings', answers[-1])
        self.assertIn(('status','Paused on an unchanged browser page. The observation is saved.'), events)

    @unittest.skipUnless(os.name == 'nt', 'Windows-only PC Pilot coordinate input')
    def test_text_model_point_click_is_blocked_before_computer_session_starts(self):
        with tempfile.TemporaryDirectory() as project:
            tools = core.ProjectTools(project, True, threading.Event())
            tools.desktop = object()
            with self.assertRaisesRegex(PermissionError, 'vision-capable model'):
                tools.execute('computer', {'action': 'click_point', 'value': '20,20'})
            self.assertIsNone(tools.computer)

            tools.vision_enabled = True
            tools.computer = Mock()
            tools.computer.execute.return_value = 'Input delivered.'
            self.assertEqual(tools.execute('computer', {'action': 'click_point', 'value': '20,20'}),
                             'Input delivered.')
            tools.computer.execute.assert_called_once_with('click_point', '', '20,20')

    @unittest.skipIf(os.name == 'nt', 'Portable native-control gate')
    def test_portable_native_control_is_blocked_before_computer_session_starts(self):
        with tempfile.TemporaryDirectory() as project:
            tools = core.ProjectTools(project, True, threading.Event())
            tools.desktop = object()
            tools.vision_enabled = True
            with self.assertRaisesRegex(PermissionError, 'interactive Windows desktop'):
                tools.execute('computer', {'action': 'windows'})
            self.assertIsNone(tools.computer)

    @unittest.skipUnless(os.name == 'nt', 'Windows PC Pilot schema')
    def test_tool_schema_offers_point_click_only_to_vision_models(self):
        for supports_vision in (False, True):
            payloads = []

            def stream(_url, payload, _cancel):
                payloads.append(payload)
                if len(payloads) == 1:
                    yield {'message': {'content': '', 'tool_calls': [
                        {'id': 'desktop-pack', 'function': {'name': 'enable_tools',
                                                            'arguments': {'group': 'desktop'}}}]},
                           'done': True, 'eval_count': 1, 'eval_duration': 1000000000}
                    return
                yield {'message': {'content': 'Finished.'}, 'done': True,
                       'eval_count': 1, 'eval_duration': 1000000000}

            with tempfile.TemporaryDirectory() as project, \
                 patch.object(core, 'stream_chat', side_effect=stream), \
                 patch.object(core, 'model_supports_vision', return_value=supports_vision), \
                 patch.object(core, 'DESKTOP_ACCESS', True), \
                 patch.object(core, 'PC_PILOT', True), \
                 patch.object(core, 'AUTO_CONTEXT', False), \
                 patch.object(core, 'ACTIVE_PROVIDER', None):
                core.run_agent('fixture', 'fixture', [{'role': 'user', 'content': 'Inspect a window.'}],
                               project, True, threading.Event(), lambda *_: None,
                               rounds=2, performance={'num_ctx': 32768})
            computer = [item for item in payloads[1]['tools'] if item['function']['name'] == 'computer']
            self.assertEqual(len(computer), 1)
            self.assertTrue(any(item['function']['name']=='computer' for item in payloads[0]['tools']))
            self.assertEqual(computer[0]['function']['parameters']['required'], ['action'])
            action_hint = computer[0]['function']['parameters']['properties']['action']['description']
            self.assertEqual('click_point' in action_hint, supports_vision)


if __name__ == '__main__':
    unittest.main()
