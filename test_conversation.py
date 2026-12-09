"""Exercise conversational turns through the real HTTP clients, with local fixtures."""
import json
import threading
import unittest
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import agent_core as core
from api_router import ApiRouter, ProviderHTTPError, ProviderPartialResponseError
from conversation import _conversation_payload
from providers import ProviderProfile
from test_openai_provider import responses_fixture


class LocalChatRetentionTests(unittest.TestCase):
    def test_quantum_review_runs_only_when_requested_and_shows_the_final_answer(self):
        from conversation import conversational_reply
        calls = []
        emitted = []

        def stream(url, payload, cancel):
            calls.append(payload)
            content = ('An independent check would use traffic history.'
                       if len(calls) == 1 else 'Allow a larger travel buffer.')
            yield {'message': {'content': content}}
            yield {'done': True}

        history = [{'role':'user','content':'How long will it take?'},
                   {'role':'assistant','content':'About an hour.'},
                   {'role':'user','content':'Double-check your answer.'}]
        conversational_reply(None, 'fixture', history, threading.Event(), lambda *event: emitted.append(event),
                             {}, stream, focus='quantum')
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]['options']['num_predict'], 384)
        prompt = calls[1]['messages'][0]['content']
        self.assertIn('independent check would use traffic history', prompt)
        self.assertIn('About an hour.', str(calls[1]['messages']))
        self.assertEqual([v for k, v in emitted if k == 'delta'], ['Allow a larger travel buffer.'])
        calls.clear()
        conversational_reply(None, 'fixture', history[:1], threading.Event(), lambda *_: None,
                             {}, stream, focus='quantum')
        self.assertEqual(len(calls), 1)

    def test_old_decisions_and_corrections_reach_the_model_at_multiple_depths(self):
        from copy import deepcopy
        from session_recall import recall
        for depth in (5, 10, 20, 40):
            history = []
            for i in range(depth):
                prompt = f'Discuss label spacing on panel {i}.'
                if i == 0:
                    prompt = 'Design a portable observatory exhibit.'
                elif i == 1:
                    prompt = 'The exhibit codename is COPPER-FINCH.'
                elif i == 2:
                    prompt = 'Correction, the exhibit codename is MAPLE-COMET-73.'
                history.extend([{'role': 'user', 'content': prompt},
                                {'role': 'assistant', 'content': 'Draft layout description. ' * 135}])
            latest = {'role': 'user', 'content': 'Which exhibit codename did we agree?'}
            history.append(latest)
            saved = deepcopy(history)
            events = []
            payload = _conversation_payload('fixture', history, {'num_ctx': 4096, 'session_note': 'Use metric units.'},
                                            memory_event=events.append)
            joined = '\n'.join(m['content'] for m in payload['messages'])
            with self.subTest(depth=depth):
                self.assertTrue(events[0]['pinned'])
                self.assertGreater(events[0]['omitted_turns'], 0)
                self.assertIn('MAPLE-COMET-73', events[0]['excerpts'])
                self.assertIn('portable observatory', joined)
                self.assertIn('Use metric units.', joined)
                self.assertTrue(joined.endswith(latest['content']))
                self.assertEqual(history, saved)
        data = [{'role':'user', 'content':'ATTACHMENTBODY', 'document_refs':[{'id':'1'}]},
                {'role':'user', 'content':'FILETEXT', 'typed_content':'Keep the gallery blue.', 'document_refs':[{'id':'2'}]},
                {'role':'assistant', 'content':'MADEUP'}, {'role':'user', 'content':'AUTOACTION', '_automation_nudge':True}]
        excerpt = recall(data, 'gallery')
        self.assertIn('Keep the gallery blue.', excerpt)
        for excluded in ('ATTACHMENTBODY', 'FILETEXT', 'MADEUP', 'AUTOACTION'):
            self.assertNotIn(excluded, excerpt)

    def test_local_short_chat_reuses_a_sufficient_loaded_context(self):
        history=[{'role':'user','content':'Hello'}]
        settings={'num_ctx':8192,'resident_context':8192,'ollama_keep_alive':'4h'}
        payload=_conversation_payload('demo',history,settings,url='http://127.0.0.1:11434')
        self.assertEqual(payload['options']['num_ctx'],8192)
        self.assertEqual(payload['keep_alive'],'4h')
        for context in (2048,16384,None):
            with self.subTest(context=context):
                cold=_conversation_payload('demo',history,dict(settings,resident_context=context),url='http://127.0.0.1:11434')
                self.assertEqual(cold['options']['num_ctx'],4096)
        server=_conversation_payload('demo',history,settings,url='http://127.0.0.1:11435')
        self.assertEqual(server['keep_alive'],'15m')
        self.assertEqual(server['options']['num_ctx'],4096)


@contextmanager
def fixture(replies):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            index = len(received)
            received.append((self.path, request))
            status, content_type, body = replies[index]
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .025}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


CHAT_RESPONSE = (200, 'application/json', {'choices': [{
    'message': {'role': 'assistant', 'content': 'Hello!'}, 'finish_reason': 'stop'}]})
OLLAMA_RESPONSE = (200, 'application/x-ndjson', b'{"message":{"content":"Hi"}}\n'
                   b'{"message":{"content":"!"},"done":true,"eval_count":2,"eval_duration":1000000000}\n')


class ConversationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(core, 'ACTIVE_PROVIDER', None))
        stack.enter_context(patch.object(core, 'ACTIVE_PROVIDER_POOL', ()))
        stack.enter_context(patch('providers.api_key', return_value=''))
        stack.enter_context(patch('api_router.DEFAULT_ROUTER', ApiRouter()))
        self.events = []
        self.cancel = threading.Event()

    def run_turn(self, url, history=None):
        core.run_conversation(url, 'qwen3.6:35b', history or [{'role': 'user', 'content': 'hello'}],
                              self.cancel, lambda kind, value: self.events.append((kind, value)))

    def test_openzero_template_boundary_is_clean_in_stream_and_transcript(self):
        from model_library import DEFAULT_LOCAL_MODEL
        for separator in ('\n\n', '\r\n\r\n'):
            wire = '</think>' + separator + 'Hello! Type </think> in the code example.'
            frames = [json.dumps({'message': {'content': ch}}) for ch in wire] + ['{"done":true}']
            with self.subTest(separator=separator), fixture([(200, 'application/x-ndjson', '\n'.join(frames).encode())]) as (url, _):
                events = []
                core.run_conversation(url, DEFAULT_LOCAL_MODEL, [{'role':'user','content':'hello'}],
                                      self.cancel, lambda kind, value: events.append((kind, value)))
                expected = 'Hello! Type </think> in the code example.'
                self.assertEqual(''.join(v for k, v in events if k == 'delta'), expected)
                self.assertEqual([v['content'] for k, v in events if k == 'message'], [expected])

    def test_openzero_prefix_filter_preserves_literal_text_and_other_models(self):
        from model_library import DEFAULT_LOCAL_MODEL
        for model, text in ((DEFAULT_LOCAL_MODEL, '</thin'), (DEFAULT_LOCAL_MODEL, '</think> is an HTML-like tag.'),
                            ('other-model', '</think>\n\nexample')):
            frames = [{'message': {'content': ch}} for ch in text] + [{'done':True}]
            body = '\n'.join(json.dumps(frame) for frame in frames).encode()
            with self.subTest(model=model, text=text), fixture([(200, 'application/x-ndjson', body)]) as (url, _):
                reply = ''.join(frame.get('message', {}).get('content', '') for frame in
                                core._http_stream(url, {'model':model, 'think':False}, self.cancel))
                self.assertEqual(reply, text)

    def test_greeting_and_followup_use_no_tools_or_project_context(self):
        history = [{'role': 'user', 'content': 'My dog is Ada.'}, {'role': 'assistant', 'content': 'Hello, Ada!'},
                   {'role': 'assistant', 'source': 'app', 'content': 'private app report'},
                   {'role': 'assistant', 'source': 'chat_error', 'content': 'private chat error'},
                   {'role': 'tool', 'content': 'private workspace output'},
                   {'role': 'assistant', 'content': 'Task error: private legacy diagnostic'},
                   {'role': 'user', '_automation_nudge': True, 'content': 'private code nudge'},
                   {'role': 'user', 'content': 'What was her name?', 'display_content': 'local filename'}]
        with fixture([OLLAMA_RESPONSE]) as (url, received), \
                patch.object(core, 'ProjectTools', side_effect=AssertionError('Chat opened a workspace')), \
                patch.object(core, 'ProcessJobs', side_effect=AssertionError('Chat started a task')):
            self.run_turn(url, history)
        path, request = received[0]
        self.assertEqual(path, '/api/chat')
        self.assertEqual(request['model'], 'qwen3.6:35b')
        self.assertNotIn('tools', request)
        self.assertIs(request['think'], False)
        self.assertEqual(request['options']['num_ctx'], 4096)
        request_json = json.dumps(request)
        for fixture_text in ('private app report', 'private chat error', 'private workspace output',
                             'private legacy diagnostic', 'private code nudge'):
            self.assertNotIn(fixture_text, request_json)
        self.assertNotIn('local filename', request_json)
        self.assertEqual([item['content'] for item in request['messages'][1:]],
                         ['My dog is Ada.', 'Hello, Ada!', 'What was her name?'])
        self.assertLess(len(request_json), 1400)
        self.assertEqual([v for k, v in self.events if k == 'delta'], ['Hi', '!'])
        self.assertEqual([v for k, v in self.events if k == 'message'], [{'role': 'assistant', 'content': 'Hi!'}])
        self.assertEqual(next(v for k, v in self.events if k == 'metrics')['tokens_per_second'], 2)

    def test_writing_focus_uses_same_agent_and_ordinary_tool_free_chat(self):
        with fixture([OLLAMA_RESPONSE]) as (url, received):
            core.run_conversation(url, 'qwen3.6:35b', [{'role':'user','content':'Write a short thank-you letter.'}],
                                  self.cancel, lambda kind, value: self.events.append((kind, value)), focus='writing')
        payload = received[0][1]
        self.assertEqual(payload['model'], 'qwen3.6:35b')
        self.assertIn('You are Agent Zero', payload['messages'][0]['content'])
        self.assertIn('Work as an editor and writer', payload['messages'][0]['content'])
        self.assertNotIn('tools', payload)

    def test_history_respects_budget_without_silently_truncating_current_message(self):
        older = [{'role': 'user', 'content': 'old' * 9000}, {'role': 'assistant', 'content': 'old result'}]
        latest = {'role': 'user', 'content': 'Read this: attached excerpt'}
        payload = _conversation_payload('model', older + [latest], {})
        self.assertEqual(payload['messages'][1:], [latest])
        with self.assertRaisesRegex(ValueError, 'split the attachment'):
            _conversation_payload('model', [older[0]], {})
        long = _conversation_payload('model', [{'role': 'user', 'content': 'a' * 9000}], {})
        self.assertEqual(long['options']['num_ctx'], 8192)

    def test_older_ollama_rejects_false_think_field_and_preserves_prompt(self):
        error = (400, 'application/json', {'error': 'unknown field "think"'})
        with fixture([error, OLLAMA_RESPONSE]) as (url, received):
            self.run_turn(url)
        first, second = [request for _, request in received]
        self.assertIs(first.pop('think'), False)
        self.assertEqual(first, second)

    def test_ollama_memory_and_runner_errors_do_not_expose_private_provider_text(self):
        cases = [('model requires more system memory (21.0 GiB) than is available (8.5 GiB)', '21.0 GiB', True),
                 ('llama runner process has terminated', 'runner stopped', True),
                 ('unspecified service problem', 'request failed', False)]
        for detail, expected, openzero in cases:
            with self.subTest(detail=detail):
                with fixture([(500, 'application/json', {'error': detail + ' PRIVATE_LOCAL_PATH'})]) as (url, _):
                    with self.assertRaises(RuntimeError) as error:
                        self.run_turn(url)
                message = str(error.exception)
                self.assertIn(expected, message)
                self.assertEqual('OpenZero' in message, openzero)
                self.assertNotIn('PRIVATE_LOCAL_PATH', message)
                self.assertNotIn('memory', message if not openzero else '')
                self.assertEqual(isinstance(error.exception, core.OllamaCapacityError), expected == '21.0 GiB')

    def test_only_explicit_memory_error_before_output_can_trigger_recovery(self):
        memory_error = b'{"error":"CUDA error: out of memory"}\n'
        for initial, retryable in [
            (b'{"message":{},"done":false}\n', True),
            (b'{"message":{"content":"Hello"},"done":false}\n', False),
            (b'{"message":{"thinking":"Working"},"done":false}\n', False),
            (b'{"message":{"tool_calls":[{"function":{"name":"fixture"}}]},"done":false}\n', False),
        ]:
            with self.subTest(first=initial):
                self.events.clear()
                with fixture([(200, 'application/x-ndjson', initial + memory_error)]) as (url, received):
                    with self.assertRaises(RuntimeError) as error:
                        self.run_turn(url)
                    self.assertEqual(len(received), 1)
                self.assertEqual(isinstance(error.exception, core.OllamaCapacityError), retryable)
                self.assertFalse(any(k == 'message' for k, _ in self.events))

    def test_ambiguous_buffer_error_and_echoed_input_do_not_enable_retry(self):
        for body in [{'error': 'failed to allocate compute buffer: invalid dimensions'},
                     {'error': 'invalid request', 'input': 'out of memory'}]:
            with self.subTest(body=body):
                with fixture([(500, 'application/json', body)]) as (url, received):
                    with self.assertRaises(RuntimeError) as error:
                        self.run_turn(url)
                self.assertNotIsInstance(error.exception, core.OllamaCapacityError)
                self.assertEqual(len(received), 1)

    def test_remote_chat_repairs_only_rejected_options_before_output(self):
        errors = [(422, 'application/json', {'detail': [{'loc': ['body', 'temperature'],
                  'type': 'extra_forbidden', 'msg': 'Extra inputs are not permitted'}]}),
                  (400, 'application/json', {'error': {'code': 'unsupported_parameter', 'param': 'max_tokens',
                   'message': "Use 'max_completion_tokens' instead."}})]
        with fixture([*errors, CHAT_RESPONSE]) as (url, received):
            core.set_active_provider(ProviderProfile('Own API', url + '/v1', 'text-model', max_output_tokens=1900))
            self.run_turn(url)
        first, second, third = [request for _, request in received]
        self.assertEqual([path for path, _ in received], ['/v1/chat/completions'] * 3)
        self.assertNotIn('tools', first)
        self.assertIn('temperature', first)
        self.assertNotIn('temperature', second)
        self.assertEqual(second['max_tokens'], third['max_completion_tokens'])
        self.assertEqual(third['max_completion_tokens'], 1900)
        self.assertEqual(first['messages'], third['messages'])
        self.assertEqual([v['content'] for k, v in self.events if k == 'message'], ['Hello!'])

    def test_responses_chat_sends_conversation_without_tool_options(self):
        response = {'type': 'response.completed', 'response': {'status': 'completed', 'output': [
            {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Hi from Responses.'}]}]}}
        selected = ProviderProfile('Own OpenAI', 'https://api.openai.com/v1', 'gpt-5', max_output_tokens=1536)
        core.set_active_provider(selected)
        delta = {'type': 'response.output_text.delta', 'delta': 'Hi '}
        with responses_fixture([(200, [delta, response])]) as received:
            self.run_turn('unused')
        path, request = received[0]
        self.assertEqual(path, '/v1/responses')
        self.assertNotIn('tools', request)
        self.assertNotIn('parallel_tool_calls', request)
        self.assertFalse(request['store'])
        self.assertEqual(request['input'][-1], {'role': 'user', 'content': 'hello'})
        self.assertEqual([v for k, v in self.events if k == 'delta'], ['Hi ', 'from Responses.'])
        self.assertEqual([v['content'] for k, v in self.events if k == 'message'], ['Hi from Responses.'])

    def test_opaque_rejection_and_partial_disconnect_never_replay(self):
        for response, exception in [
            ((400, 'application/json', {'error': {'message': 'private text and PRIVATE_KEY'}}), ProviderHTTPError),
            ((200, 'text/event-stream', b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'),
             ProviderPartialResponseError),
        ]:
            with self.subTest(response=response[0]):
                self.events.clear()
                with fixture([response]) as (url, received):
                    core.set_active_provider(ProviderProfile('Fixture', url, 'text-model'))
                    with self.assertRaises(exception) as error:
                        self.run_turn(url)
                self.assertEqual(len(received), 1)
                self.assertNotIn('PRIVATE_KEY', str(error.exception))
                self.assertFalse(any(k == 'message' for k, _ in self.events))

    def test_cutoff_answer_and_real_wait_activity(self):
        def events(*_args):
            yield {'_heartbeat': True, 'silent_seconds': 15}
            yield {'message': {'content': 'Part one.'}}
            yield {'_heartbeat': True, 'silent_seconds': 15}
            yield {'done': True, 'done_reason': 'length', 'eval_duration': None, 'eval_count': None}
        with patch.object(core, 'stream_chat', events):
            self.run_turn('fixture')
        waits = [v for k, v in self.events if k == 'model_wait']
        self.assertTrue(all(v['conversation'] for v in waits))
        self.assertEqual(waits[-1]['phase'], 'waiting_for_next_output')
        self.assertEqual([v for k, v in self.events if k == 'message'],
                         [{'role': 'assistant', 'content': 'Part one.', 'finish_reason': 'length'}])

    def test_cancellation_never_commits_a_partial_reply(self):
        def events(*_args):
            yield {'message': {'content': 'Beginning'}}
            self.cancel.set()
            yield {'done': True}
        with patch.object(core, 'stream_chat', events):
            self.run_turn('fixture')
        self.assertFalse(any(k == 'message' for k, _ in self.events))
        self.assertIn(('status', 'Stopped'), self.events)

    def test_tool_rejection_only_switches_to_enabled_model_and_retains_schema(self):
        denied = (400, 'application/json', {'error': {'message': 'This model does not support function calling'}})
        payload = {'stream': True, 'messages': [{'role': 'user', 'content': 'Inspect my project'}],
                   'tools': [core.schema('list_files', 'List files', {})]}
        with fixture([denied, denied]) as (url, primary_received), fixture([CHAT_RESPONSE]) as (fallback_url, fallback_received):
            primary = ProviderProfile('Primary', url, 'text-only')
            fallback = ProviderProfile('Local fallback', fallback_url, 'tool-model', fallback_enabled=True, cost_tier='self_hosted')
            router = ApiRouter()
            with patch('api_router.key_ready', return_value=True):
                with self.assertRaisesRegex(ProviderHTTPError, 'This model cannot use function tools'):
                    list(router.stream(primary, [fallback], payload, self.cancel, core._provider_stream))
                self.assertFalse(fallback_received)
                primary.fallback_enabled = True
                result = list(router.stream(primary, [fallback], payload, self.cancel, core._provider_stream))
            self.assertEqual(len(primary_received), 2)
            self.assertEqual(fallback_received[0][1]['tools'], payload['tools'])
            self.assertEqual(result[-1]['api_model'], 'tool-model')
            self.assertEqual(router.remaining(primary), 0)

    def test_repeated_tool_call_ids_never_reach_execution_or_another_model(self):
        function = {'id': 'same', 'type': 'function', 'function': {'name': 'list_files', 'arguments': '{}'}}
        response = (200, 'application/json', {'choices': [{'message': {'tool_calls':
            [dict(function, index=0), dict(function, index=1)]}, 'finish_reason': 'tool_calls'}]})
        with fixture([response]) as (url, received):
            profile = ProviderProfile('Primary', url, 'tool-model', fallback_enabled=True)
            events = []
            with self.assertRaises(ProviderPartialResponseError):
                for event in core._provider_stream(profile, {'messages': [], 'tools': [core.schema('list_files', 'List files', {})]}, self.cancel):
                    events.append(event)
        self.assertEqual(len(received), 1)
        self.assertFalse(any(event.get('message', {}).get('tool_calls') for event in events))



class CarryOnTests(unittest.TestCase):
    """A reply cut off by the length limit is carried on, and stays in view for the next message."""

    def reply(self, replies, history, performance):
        payloads, events = [], []

        def stream(url, payload, cancel):
            payloads.append(payload)
            yield from replies.pop(0)

        from conversation import conversational_reply
        conversational_reply('http://127.0.0.1:11434', 'fixture', history, threading.Event(),
                             lambda kind, value: events.append((kind, value)), performance, stream)
        return payloads, events

    @staticmethod
    def part(text, reason):
        return [{'message': {'content': text}}, {'done': True, 'done_reason': reason, 'eval_count': 3, 'eval_duration': 1e9}]

    def test_cut_off_reply_is_carried_on_at_high_effort_and_arrives_as_one_message(self):
        history = [{'role': 'user', 'content': 'Explain it fully.'}]
        payloads, events = self.reply([self.part('First part.', 'length'), self.part('Second part', 'length'),
                                       self.part(' and the end.', 'stop')], history, {'effort': 'high'})
        self.assertEqual(len(payloads), 3)
        self.assertEqual(payloads[1]['messages'][-2:], [{'role': 'assistant', 'content': 'First part.'},
                                                        {'role': 'user', 'content': payloads[1]['messages'][-1]['content']}])
        self.assertIn('exactly where it stopped', payloads[1]['messages'][-1]['content'])
        self.assertEqual(payloads[2]['messages'][-2]['content'], 'First part. Second part')
        self.assertEqual([value for kind, value in events if kind == 'message'],
                         [{'role': 'assistant', 'content': 'First part. Second part and the end.'}])
        self.assertEqual(''.join(value for kind, value in events if kind == 'delta'), 'First part. Second part and the end.')
        self.assertEqual(payloads[0]['options']['num_predict'], 3072)
        self.assertEqual(history, [{'role': 'user', 'content': 'Explain it fully.'}])

    def test_the_number_of_automatic_continuations_is_bounded_by_the_effort_level(self):
        low = [self.part('a', 'length'), self.part('b', 'length'), self.part('c', 'length')]
        payloads, events = self.reply(low, [{'role': 'user', 'content': 'Go'}], {'effort': 'low'})
        self.assertEqual(len(payloads), 2)
        self.assertEqual([value for kind, value in events if kind == 'message'][-1],
                         {'role': 'assistant', 'content': 'ab', 'finish_reason': 'length'})
        standard, _ = self.reply([self.part('a', 'length')], [{'role': 'user', 'content': 'Go'}], {})
        self.assertEqual(len(standard), 1)
        self.assertEqual(standard[0]['options']['num_predict'], 1536)

    def test_automatic_continuation_keeps_the_subject_and_session_note(self):
        history = []
        for i in range(17):
            subject = 'The atelier ceiling uses cobalt glass.' if i == 6 else f'Gallery layout view {i}'
            history.extend([{'role':'user', 'content':subject}, {'role':'assistant', 'content':'Rendered layout. ' * 180}])
        history.append({'role':'user', 'content':'Describe the atelier ceiling.'})
        payloads, _ = self.reply([self.part('Ceiling details.', 'length'), self.part('Finish.', 'stop')],
                                 history, {'effort':'high', 'num_ctx':4096, 'session_note':'Use centimetres.'})
        for payload in payloads:
            sent = repr(payload['messages'])
            self.assertIn('cobalt glass', sent)
            self.assertIn('Use centimetres.', sent)
            self.assertNotIn('_recall_query', sent)

    def test_code_is_joined_without_inserted_spaces(self):
        _, events = self.reply([self.part('```python\nfoo.', 'length'), self.part('bar()\n```', 'stop')],
                               [{'role': 'user', 'content': 'Code'}], {'effort': 'high'})
        self.assertEqual([value for kind, value in events if kind == 'message'][-1]['content'], '```python\nfoo.bar()\n```')

    def test_a_reply_that_spent_its_limit_on_reasoning_is_retried_once_with_less(self):
        silent = [{'done': True, 'done_reason': 'length', 'eval_count': 0, 'eval_duration': 1}]
        payloads, events = self.reply([list(silent), self.part('Answer.', 'stop')], [{'role': 'user', 'content': 'Hi'}],
                                      {'effort': 'high', 'show_thinking': True})
        self.assertEqual(payloads[1]['options']['reasoning_ceiling'], 'low')
        self.assertFalse(payloads[1]['think'])
        self.assertEqual([value for kind, value in events if kind == 'message'][-1]['content'], 'Answer.')
        with self.assertRaisesRegex(RuntimeError, 'output limit before writing a reply'):
            self.reply([list(silent), list(silent)], [{'role': 'user', 'content': 'Hi'}], {'effort': 'high'})

    def test_the_end_of_a_long_reply_stays_in_view_for_continue(self):
        long_reply = ''.join(f'Paragraph {number} of the long answer.\n' for number in range(1500))
        history = [{'role': 'user', 'content': 'Write the long answer.'},
                   {'role': 'assistant', 'content': long_reply, 'finish_reason': 'length'},
                   {'role': 'user', 'content': 'continue'}]
        payload = _conversation_payload('model', history, {})
        kept = payload['messages'][1:]
        self.assertEqual([message['role'] for message in kept], ['user', 'assistant', 'user'])
        self.assertEqual(kept[0]['content'], 'Write the long answer.')
        self.assertTrue(kept[1]['content'].startswith('[The earlier part of this reply is not shown here.]\nParagraph '))
        self.assertTrue(kept[1]['content'].endswith('Paragraph 1499 of the long answer.\n'))
        self.assertLess(len(kept[1]['content']), 20000)
        self.assertEqual(kept[2]['content'], 'continue')

    def test_effort_and_local_tuning_reach_only_the_right_kind_of_model(self):
        performance = {'effort': 'low', 'ollama_options': {'top_k': 20, 'stop': ['x'], 'num_ctx': 1}}
        local = _conversation_payload('model', [{'role': 'user', 'content': 'Hi'}], performance, url='http://127.0.0.1:11434')
        self.assertEqual(local['options']['top_k'], 20)
        self.assertNotIn('stop', local['options'])
        self.assertNotEqual(local['options']['num_ctx'], 1)
        remote = _conversation_payload('model', [{'role': 'user', 'content': 'Hi'}], performance, url='https://api.openai.com/v1')
        self.assertNotIn('top_k', remote['options'])
        self.assertEqual(remote['options']['reasoning_effort'], 'low')
        captured = []
        with patch.object(core, '_http_stream', side_effect=lambda url, payload, cancel: captured.append(payload) or iter(())), \
                patch.object(core, 'ACTIVE_PROVIDER', None):
            list(core.stream_chat('http://127.0.0.1:11434', local, threading.Event()))
        self.assertNotIn('reasoning_effort', captured[0]['options'])
        self.assertEqual(captured[0]['options']['top_k'], 20)


if __name__ == '__main__':
    unittest.main()
