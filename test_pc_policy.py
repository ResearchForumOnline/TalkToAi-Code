"""Offline PC Pilot tests. All controls, pages, timers and input methods are fixtures."""
import itertools
import json
import sys
import threading
import time
import unittest
from types import ModuleType
from unittest.mock import MagicMock, Mock, patch

from browser_tools import BrowserTools, _CHECK_STATE
from computer_tools import ComputerTools, _observed_action
from pc_policy import checkbox_change, scroll_sample, stable_readback
from pc_policy_zm import zmath_call


class PolicyTests(unittest.TestCase):
    def test_all_243_five_probe_traces_never_confirm_a_transient_result(self):
        for samples in itertools.product((None, False, True), repeat=5):
            with self.subTest(samples=samples):
                probe = Mock(side_effect=samples)
                pause = Mock()
                verdict = stable_readback(probe, pause)
                seen = samples[:probe.call_count]
                self.assertEqual(pause.call_count, len(seen)-1)
                self.assertEqual(verdict is True, seen[-3:] == (True, True, True))
                if None in seen:
                    self.assertIsNone(verdict)
                    self.assertEqual(len(seen), seen.index(None)+1)
                if verdict is False:
                    self.assertEqual(seen[-2:], (False, False))
        self.assertTrue(stable_readback(Mock(side_effect=[False, False, True, True, True]), Mock()))
        self.assertIsNone(stable_readback(Mock(side_effect=[True, True, False, True, True]), Mock()))
        self.assertIsNone(stable_readback(lambda: 1, Mock()))

    def test_field_window_rejects_invalid_or_extended_observations(self):
        for samples in ([], [1, 0, 1, 1, 1, 1], [1, 1, 1, 1], [1, -1, 1], [0, 0, 0, 1], [1, 2]):
            self.assertEqual(zmath_call('field_window', samples), -1, samples)
        self.assertEqual(zmath_call('field_window', [0, 0, 1, 1, 1]), 3)
        self.assertEqual(zmath_call('field_window', [1, 0, 0]), -2)

    def test_all_checkbox_states_only_request_an_unchanged_known_opposite(self):
        for first, latest, desired in itertools.product((-1, 0, 1, 2), repeat=3):
            if any(x not in (0, 1) for x in (first, latest, desired)) or first == desired != latest:
                with self.assertRaises(ValueError):
                    checkbox_change(first, latest, desired)
            else:
                self.assertEqual(checkbox_change(first, latest, desired), first == latest != desired)
        with self.assertRaises(ValueError):
            checkbox_change(0, 0.0, True)

    def test_kernel_boundaries_and_descending_fractional_scroll(self):
        self.assertEqual(zmath_call('main'), 3)
        for args in ((1, 1, 1), (0, 0, 1), (6, 2, 1), (3, 2, -1), (3, 2, 5)):
            self.assertEqual(zmath_call('field_sample', *args), -1)
        for pos in (None, -1, 101, float('nan'), float('inf'), False):
            self.assertEqual(scroll_sample(0, 0, pos, True, 0), -1)
        self.assertEqual(scroll_sample(100, 100, 99.999999, False, 0), 1)
        self.assertEqual(scroll_sample(100, 99.999999, 100, False, 1), -1)
        self.assertEqual(scroll_sample(100, 99.999999, 99.999999, False, 2), 3)
        self.assertEqual(zmath_call('scroll_sample', 1, 1, 3, 0, 0), -1)


def fixture_control(role, name, number):
    item = MagicMock()
    item.element_info.name = name
    item.element_info.control_type = role
    item.element_info.runtime_id = [number]
    item.element_info.element.CurrentIsPassword = False
    item.element_info.element.CurrentHasKeyboardFocus = False
    rect = item.rectangle.return_value
    rect.left, rect.top, rect.right, rect.bottom = 0, 0, 100, 40
    rect.width.return_value, rect.height.return_value = 100, 40
    return item


class WindowRegressionTests(unittest.TestCase):
    def setUp(self):
        self.uia = ModuleType('pywinauto.uia_defines')
        self.uia.NoPatternInterfaceError = type('NoPatternInterfaceError', (Exception,), {})
        self.uia.IUIA = Mock()
        self.gui = Mock()
        self.gui.GetForegroundWindow.return_value = 123
        self.enterContext(patch.dict(sys.modules, {'pywinauto.uia_defines':self.uia, 'win32gui':self.gui}))
        self.item = fixture_control('Button', 'Send', 1)
        self.clock = fixture_control('Text', 'Elapsed 42 seconds', 2)
        self.window = fixture_control('Window', 'Fixture', 3)
        self.window.handle = 123
        self.window.window_text.return_value = 'Fixture'
        self.window.descendants.return_value = [self.item, self.clock]
        desktop = MagicMock()
        desktop.window.return_value.wrapper_object.return_value = self.window
        desktop.windows.return_value = [self.window]
        self.engine = ComputerTools('.', threading.Event(), desktop)
        self.pause = self.enterContext(patch.object(self.engine.cancel, 'wait', return_value=False))
        self.engine.execute('windows')

    def inspect(self):
        return json.loads(self.engine.execute('inspect', '123'))['controls'][0]['id']

    def first_click(self):
        def update_timer():
            self.clock.element_info.name = 'Elapsed 43 seconds'
            self.item.rectangle.return_value.top = 2
        self.item.invoke.side_effect = update_timer
        state = json.loads(_observed_action(self.engine, 'click', self.inspect(), ''))
        self.assertTrue(state['labels_changed'] and state['input_delivered'])
        self.assertIn('Do not repeat', state['next'])
        return state['window_after']['controls'][0]['id']

    def test_changed_clock_and_moved_button_do_not_release_the_guard(self):
        new_id = self.first_click()
        with self.assertRaisesRegex(ValueError, 'No second input'):
            _observed_action(self.engine, 'click', new_id, '')
        self.item.invoke.assert_called_once()

    def test_focus_readback_does_not_authorize_a_duplicate_enter(self):
        new_id = self.first_click()
        self.item.element_info.element.CurrentHasKeyboardFocus = True
        _observed_action(self.engine, 'focus', new_id, '')
        with self.assertRaisesRegex(ValueError, 'No second input'):
            _observed_action(self.engine, 'key', '', 'Enter')
        self.window.type_keys.assert_not_called()

    def test_mapped_point_on_pending_button_requires_explicit_inspection(self):
        self.first_click()
        self.engine.pixel_size = (100, 40)
        self.engine.pixel_observed = time.monotonic()
        self.engine.pixel_bounds = self.engine.window_bounds
        self.engine.pixel_image = Mock()
        with self.assertRaisesRegex(ValueError, 'No second input'):
            self.engine.execute('click_point', '', '45,20')
        self.window.capture_as_image.assert_not_called()
        self.window.click_input.assert_not_called()

    def test_already_correct_checkbox_cannot_clear_a_pending_submission(self):
        flag = fixture_control('CheckBox', 'Copy', 4)
        flag.get_toggle_state.return_value = 1
        self.window.descendants.return_value.append(flag)
        self.first_click()
        state = json.loads(_observed_action(self.engine, 'set_checked', 'Copy', 'on'))
        self.assertTrue(state['observed'])
        self.assertFalse(state['input_delivered'])
        with self.assertRaisesRegex(ValueError, 'No second input'):
            _observed_action(self.engine, 'click', 'Send', '')
        self.item.invoke.assert_called_once()

    def test_unobserved_focus_is_not_permission_to_type_in_a_new_control(self):
        self.inspect()
        with self.assertRaisesRegex(ValueError, 'not identified'):
            self.engine._check_keyboard_focus()
        self.uia.IUIA.assert_not_called()
        self.item.element_info.element.CurrentHasKeyboardFocus = True
        self.inspect()
        focused = self.uia.IUIA.return_value.iuia.GetFocusedElement.return_value
        focused.CurrentIsPassword = False
        focused.GetRuntimeId.return_value = [2]
        with self.assertRaisesRegex(ValueError, 'focus moved'):
            self.engine._check_keyboard_focus()
        self.window.type_keys.assert_not_called()

    def test_field_reverting_on_third_read_is_not_confirmed_or_retyped(self):
        self.item.element_info.control_type = 'Edit'
        self.item.iface_text.DocumentRange.GetText.side_effect = ['draft', 'draft', 'private', 'private']
        receipt = json.loads(_observed_action(self.engine, 'fill', self.inspect(), 'draft'))
        self.assertTrue(receipt['input_delivered'])
        self.assertIs(receipt['text_verified'], False)
        self.assertNotIn('private', str(receipt))
        self.item.set_edit_text.assert_called_once_with('draft')

    def test_already_reached_checkbox_state_cannot_be_reversed_by_a_race(self):
        self.item.element_info.control_type = 'CheckBox'
        self.item.get_toggle_state.side_effect = [0, 0, 1, 1, 1, 1, 1]
        state = json.loads(_observed_action(self.engine, 'set_checked', self.inspect(), 'on'))
        self.assertTrue(state['observed'])
        self.assertFalse(state['input_delivered'] or state['changed'])
        self.item.toggle.assert_not_called()

    def test_disappearing_or_changing_checkbox_state_never_triggers_a_toggle(self):
        self.item.element_info.control_type = 'CheckBox'
        for last in (0, 2, None):
            self.item.get_toggle_state.side_effect = [1, 1, last]
            with self.assertRaisesRegex(ValueError, 'changed or is unavailable'):
                self.engine.execute('set_checked', self.inspect(), 'on')
        self.item.toggle.assert_not_called()

    def test_temporary_edge_does_not_confirm_or_repeat_a_scroll(self):
        self.item.element_info.control_type = 'List'
        pattern = self.item.iface_scroll
        pattern.CurrentVerticallyScrollable = 1
        pattern.CurrentVerticalScrollPercent = 20
        self.item.scroll.side_effect = lambda *a, **kw: setattr(pattern, 'CurrentVerticalScrollPercent', 100)
        self.pause.side_effect = lambda _: setattr(pattern, 'CurrentVerticalScrollPercent', 20)
        state = json.loads(_observed_action(self.engine, 'scroll', self.inspect(), 'down,line,4'))
        self.assertTrue(state['input_delivered'])
        self.assertFalse(state['observed'] or state['at_edge'] or state['scrolled'])
        self.assertIn('Inspect', state['next'])
        self.item.scroll.assert_called_once()

    def test_unsettled_scroll_stops_after_six_reads_without_replay(self):
        self.item.element_info.control_type = 'List'
        pattern = self.item.iface_scroll
        pattern.CurrentVerticallyScrollable = 1
        pattern.CurrentVerticalScrollPercent = 20
        def advance(*args, **kwargs):
            pattern.CurrentVerticalScrollPercent += 1
        self.item.scroll.side_effect = self.pause.side_effect = advance
        state = json.loads(_observed_action(self.engine, 'scroll', self.inspect(), 'down,line,4'))
        self.assertFalse(state['observed'])
        self.assertTrue(state['scrolled'])
        self.assertEqual(self.pause.call_count, 5)
        self.item.scroll.assert_called_once()


class BrowserRegressionTests(unittest.TestCase):
    def setUp(self):
        api = ModuleType('playwright.sync_api')
        api.Error = type('Error', (Exception,), {})
        self.enterContext(patch.dict(sys.modules, {'playwright.sync_api':api}))
        self.page = MagicMock()
        self.page.is_closed.return_value = False
        self.page.url = 'https://fixture.invalid/'
        self.tools = BrowserTools('.', threading.Event())
        self.tools.start = Mock()
        self.tools.page = self.page
        self.tools.context = MagicMock()
        self.item = MagicMock()
        self.tools._target = Mock(return_value=self.item)
        self.tools._after_action = Mock(side_effect=lambda _: self.snapshot('Elapsed 43 seconds', self.new_ref))
        self.new_ref = 'e1'
        self.snapshot('Elapsed 42 seconds', 'e1')

    def snapshot(self, label, ref):
        self.tools.observed_page = self.page
        self.tools.observed_url = self.page.url
        self.tools.observed_labels = {'Send', label}
        self.tools.resolved_ref = ref
        self.tools.observed_refs = {'id': (ref, 'button', 'Send', False)}
        return '{}'

    def test_unrelated_change_and_new_dom_ref_do_not_allow_duplicate_click_or_enter(self):
        self.new_ref = 'e9'
        self.item.evaluate.side_effect = [False, None, False, None]
        state = json.loads(self.tools.execute('click', 'Send'))
        self.assertIn('Do not repeat', state['next'])
        with self.assertRaisesRegex(ValueError, 'No second input'):
            self.tools.execute('click', 'Send')
        self.item.click.assert_called_once()
        self.snapshot('Elapsed 44 seconds', 'e9')
        with self.assertRaisesRegex(ValueError, 'No second input'):
            self.tools.execute('press', 'Enter')
        self.page.keyboard.press.assert_not_called()

    def test_explicit_inspection_allows_a_new_deliberate_action(self):
        self.item.evaluate.side_effect = [False, None, False, None]
        self.tools.execute('click', 'Send')
        self.tools.execute('inspect')
        self.tools.execute('click', 'Send')
        self.assertEqual(self.item.click.call_count, 2)

    def test_field_third_read_reverts_no_second_input_or_echo(self):
        self.item.evaluate.side_effect = [False, True, True, False, False]
        state = json.loads(self.tools.execute('fill', 'Send', 'private'))
        self.assertTrue(state['input_delivered'])
        self.assertFalse(state['observed'] or state['text_verified'])
        self.assertNotIn('private', str(state))
        self.item.fill.assert_called_once()

    def test_switch_set_by_other_handler_is_not_clicked(self):
        values = iter([False, True, True, True, True])
        self.item.evaluate.side_effect = lambda code: next(values) if code == _CHECK_STATE else False
        state = json.loads(self.tools.execute('set_checked', 'Send', 'on'))
        self.assertTrue(state['observed'])
        self.assertFalse(state['input_delivered'] or state['changed'])
        self.item.click.assert_not_called()
        self.item.set_checked.assert_not_called()

    def test_cancel_during_readback_stops_before_another_probe(self):
        self.page.wait_for_timeout.side_effect = lambda _: self.tools.cancel.set()
        compare = Mock(return_value=True)
        with self.assertRaises(InterruptedError):
            self.tools._stable_readback(self.page, compare)
        compare.assert_called_once()


if __name__ == '__main__':
    unittest.main()
