"""Boundaries between the app, its hardware probe and the generated ZMath rules."""
import unittest
from unittest.mock import patch

import auto_tune
import conversation
from local_inference_zm import zmath_call as decide


GIB = 1024**3


class ModelMemory(unittest.TestCase):
    def test_host_rejects_invalid_sizes_before_the_integer_boundary(self):
        for value in (None, True, -1, float('inf'), 'bad', 2**50 + 1, 2**64):
            self.assertEqual(auto_tune.measured_bytes(value), 0)
        self.assertEqual(auto_tune.measured_bytes('1073741824'), GIB)
        self.assertEqual(decide('context_bytes', -1, 8192, 1), -1)
        self.assertEqual(decide('context_bytes', GIB, 8192, 3), -1)
        self.assertEqual(decide('placement', -1, GIB, 0, GIB), -1)
        self.assertEqual(decide('plan_context', GIB, 4*GIB, 1, 12345, 0, 1), -1)

    def test_model_limit_beats_saved_preference_even_with_enough_memory(self):
        hardware = {'ram_bytes': 64*GIB, 'vram_bytes': 32*GIB}
        for ram in (hardware, {}):
            for effort in ('low', 'high', 'max'):
                for limit, expected in ((0, 65536), (20000, 16384), (8192, 8192)):
                    plan = auto_tune.plan(ram, model_bytes=3*GIB, configured_ctx=65536,
                                          context_limit=limit, effort=effort)
                    self.assertEqual(plan.num_ctx, expected)

    def test_small_model_limit_also_applies_to_placement_and_fallback(self):
        size = 3*GIB
        budget = decide('memory_needed', size, 4096)
        ram = (budget*10 + 6)//7
        self.assertEqual(decide('placement', ram, 0, 0, size), 4)
        for hardware, expected in (({}, 'unknown'), ({'ram_bytes': ram}, 'cpu'),
                                   ({'ram_bytes': ram-1}, 'too_large')):
            plan = auto_tune.plan(hardware, model_bytes=size, context_limit=4096,
                                  configured_ctx=65536, effort='max')
            self.assertEqual((plan.num_ctx, plan.placement), (4096, expected))
        self.assertEqual(auto_tune.plan({}, context_limit=3073).num_ctx, 3073)
        self.assertEqual(decide('placement_for_context', ram, 0, 0, size, 0), -1)
        self.assertEqual(decide('placement_for_context', ram, 0, 0, size, 8193), -1)

    def test_gpu_fit_boundary_and_no_double_counting_shared_memory(self):
        size = 6*GIB
        minimum = decide('memory_needed', size, 8192)
        vram = (100 * minimum + 91) // 92
        self.assertEqual(decide('placement', 16*GIB, vram, 0, size), 3)
        self.assertEqual(decide('placement', 16*GIB, vram-1, 0, size), 2)
        self.assertEqual(decide('placement', 16*GIB, 0, 0, size), 1)
        self.assertEqual(decide('placement', 16*GIB, minimum-1, 1, size), 4)
        self.assertEqual(decide('memory_budget', 16*GIB, 24*GIB, 1, minimum), 16*GIB)
        self.assertEqual(decide('download_warning', size, 16*GIB, 7*GIB, 1), size + 3*GIB//2)
        self.assertEqual(decide('download_warning', size, 16*GIB, 7*GIB, 0), 0)


class CallSelection(unittest.TestCase):
    def test_automatic_choice_boundaries_and_malformed_slots(self):
        slots = [0, 0, 1, 1, 1, 1]
        for broken in (slots[:5], [0, 0, 1, 1, 2, 1], [0]*6):
            self.assertEqual(decide('call_model', broken, 64*GIB, 48*GIB, 0, 0, 0), -1)
        for ram, vram, shared, expected in ((48, 5, 1, 2), (48, 32, 0, 2),
                                            (48, 24, 0, 3), (48, 8, 0, 4), (48, 7, 0, 5)):
            self.assertEqual(decide('call_model', slots, ram*GIB, vram*GIB, shared, 0, 0), expected)
        self.assertEqual(decide('call_model', slots, 16*GIB, 8*GIB, 0, 100, 95), 3)
        self.assertEqual(decide('call_model', slots, 16*GIB, 8*GIB, 0, 100, 94), 4)

    def test_remote_and_non_chat_entries_do_not_compete_with_local_persona(self):
        import ai_person as app
        for character, preferred in ((app.ZERO, app.ZERO_MODEL), (app.ORIGINAL, app.PERSON_MODEL)):
            records = [{'name': preferred, 'size': 5*GIB}, {'name': 'embed-test', 'size': 1},
                       {'name': 'qwen3.5:9b', 'remote_host': 'example.invalid'}]
            self.assertEqual(app.pick_model('auto', records, {}, {}, character=character), preferred)
            records.append({'name': 'qwen3.5:9b', 'size': 6*GIB})
            self.assertEqual(app.pick_model('auto', records, {}, {}, character=character), 'qwen3.5:9b')
            with patch.object(app, 'inference_rule', side_effect=AssertionError('re-ranked a manual pin')):
                self.assertEqual(app.pick_model(preferred, records, {}, {}, character=character), preferred)

    def test_probe_with_only_a_summary_can_still_select_a_ready_runner(self):
        import ai_person as app
        hardware = {'ram_bytes': 64*GIB, 'vram_bytes': 32*GIB}
        self.assertEqual(app.pick_model('auto', [], hardware, {}, qwen4_ready=True), app.QWEN4_MODEL)
        self.assertEqual(app.pick_model('auto', [], hardware, {}, qwen4_ready=False), app.DEFAULT_LOCAL_MODEL)


class ConversationMemory(unittest.TestCase):
    def test_keep_complete_contiguous_exchanges_across_kernel_batches(self):
        self.assertEqual(decide('complete_turns', [10, 40, 2], 12), 1)
        self.assertEqual(decide('complete_turns', [0], 10), -1)
        self.assertEqual(decide('complete_turns', [1]*8193, 9999), -1)
        self.assertEqual(conversation._selected_turns([1, 9] + [2]*8193, 16394), (8193, 16386))
        self.assertEqual(conversation._selected_turns([3]*16400, 49200), (16400, 49200))

    def test_recall_never_crowds_out_the_current_or_immediately_prior_message(self):
        self.assertEqual(decide('chat_budget', 4096, 1024, 200), 8248)
        self.assertEqual(decide('chat_budget', 4096, 4097, 0), -1)
        self.assertEqual(decide('recall_budget', 1600, 300, 360, 100, 4500, 3), 0)
        self.assertEqual(decide('recall_budget', 1599, 300, 360, 100, 4500, 4), 0)
        self.assertEqual(decide('recall_budget', 1600, 300, 360, 100, 4500, 4), 320)
        self.assertEqual(decide('prior_reply_room', 1, 2, 1664, 100), 1500)
        self.assertEqual(decide('prior_reply_room', 1, 2, 1663, 100), 0)
        self.assertEqual(decide('prior_reply_room', 1, 3, 3800, 100), 0)

    def test_warm_context_is_bounded_and_remote_context_is_independent(self):
        self.assertEqual(decide('chat_context', 8192, 1024, 8448, 6144), 6144)
        self.assertEqual(decide('chat_context', 8192, 1024, 8449, 6144), 8192)
        self.assertEqual(decide('chat_context', 8192, 1024, 8448, 16384), 4096)
        text = '日本語 • 🪐'
        history = [{'role': 'user', 'content': text}]
        settings = {'num_ctx': 8192, 'resident_context': 6144, 'effort': 'low'}
        for url, expected in (('http://127.0.0.1:11434', 6144), ('https://example.invalid', 4096)):
            request = conversation._conversation_payload('test', history, settings, url=url, system_prompt='Test.')
            self.assertEqual(request['messages'][-1]['content'], text)
            self.assertEqual(request['options']['num_ctx'], expected)
        self.assertEqual(history, [{'role': 'user', 'content': text}])
