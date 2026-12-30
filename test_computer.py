import json
import os
import sys
import tempfile
import threading
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch
from computer_tools import ComputerSession, ComputerTools, _observed_action, compact_observation


class ComputerTests(unittest.TestCase):
    def setUp(self):
        if os.name != 'nt':
            # The desktop is already a mock. Supply the Windows-only exception
            # type so these tests can also exercise the action routing on Linux.
            class NoPatternInterfaceError(Exception):
                pass

            uia_defines = ModuleType('pywinauto.uia_defines')
            uia_defines.NoPatternInterfaceError = NoPatternInterfaceError
            self.enterContext(patch.dict(sys.modules, {'pywinauto.uia_defines': uia_defines}))
        self.desktop=MagicMock();self.window=MagicMock();self.control=MagicMock()
        self.desktop.window.return_value.wrapper_object.return_value=self.window
        self.window.descendants.return_value=[self.control]
        self.window.window_text.return_value='Fixture'
        self.control.window_text.return_value='Player name'
        self.control.element_info.control_type='Edit'
        self.control.element_info.element.CurrentIsPassword=False
        rect=self.control.rectangle.return_value
        rect.left=0;rect.top=0;rect.right=100;rect.bottom=40
        rect.width.return_value=100;rect.height.return_value=40
        self.window.rectangle.return_value=rect
        self.window.capture_as_image.return_value.size=(100,40)
        self.window.handle=123;self.desktop.windows.return_value=[self.window]
        self.temp_project=tempfile.TemporaryDirectory()
        self.cancel=threading.Event();self.engine=ComputerTools(self.temp_project.name,self.cancel,self.desktop)
        self.engine.execute('windows')

    def tearDown(self):
        self.temp_project.cleanup()

    def inspect(self):
        result=self.engine.execute('inspect','123')
        controls=json.loads(result)['controls']
        self.control_id=controls[0]['id'] if controls else None
        return result

    def test_find_window_and_verify_without_echoing_private_values(self):
        result=json.loads(self.engine.execute('find_window','IXTU','edit'))
        self.assertTrue(result['observed'])
        key=result['controls'][0]['id']
        self.control.iface_text.DocumentRange.GetText.return_value='Private\r\ncontent'
        self.assertEqual(json.loads(self.engine.execute('verify_text',key,'Private\ncontent')),{'observed':True})
        self.assertEqual(json.loads(self.engine.execute('verify_text',key,'Wrong')),{'observed':False})
        self.control.element_info.element.CurrentIsPassword=True
        with self.assertRaisesRegex(ValueError,'password'):
            self.engine.execute('verify_text',key,'Wrong')

    def test_window_search_refuses_ambiguity_and_clears_stale_controls(self):
        self.inspect()
        other=MagicMock(handle=124)
        other.window_text.return_value='Fixture 2'
        self.desktop.windows.return_value=[self.window,other]
        result=json.loads(self.engine.execute('find_window','Fixture'))
        self.assertEqual(result['count'],2)
        self.assertFalse(result['observed'])
        with self.assertRaises(ValueError):
            self.engine.execute('fill',self.control_id,'Wrong window')
        self.assertFalse(json.loads(self.engine.execute('find_window','Missing'))['observed'])

    def test_worker_reports_new_window_state_after_a_single_input(self):
        self.inspect()
        old = self.control_id
        report = json.loads(_observed_action(self.engine, 'fill', old, 'Builder'))
        self.control.set_edit_text.assert_called_once_with('Builder')
        self.assertTrue(report['input_delivered'])
        self.assertEqual(report['input_method'],'uia_value')
        self.assertEqual(report['window_after']['title'], 'Fixture')
        self.assertNotEqual(report['window_after']['controls'][0]['id'], old)
        with self.assertRaises(ValueError):
            self.engine.execute('click', old)

    def test_fill_compares_the_same_control_and_returns_only_a_verdict(self):
        self.control.element_info.runtime_id=[1,2,3]
        self.control.element_info.element.CurrentHasKeyboardFocus=True
        self.control.iface_text.DocumentRange.GetText.return_value='New draft'
        self.inspect()
        report=json.loads(_observed_action(self.engine,'fill',self.control_id,'New draft'))
        self.assertTrue(report['text_verified'])
        self.assertTrue(report['window_after']['controls'][0]['focused'])
        self.assertNotIn('New draft',str(report))
        self.inspect()
        report=json.loads(_observed_action(self.engine,'fill',self.control_id,'Different draft'))
        self.assertFalse(report['text_verified'])
        self.assertNotIn('New draft',str(report))
        self.inspect()
        def replace(_):self.control.element_info.runtime_id=[4,5]
        self.control.set_edit_text.side_effect=replace
        self.assertIsNone(json.loads(_observed_action(self.engine,'fill',self.control_id,'New draft'))['text_verified'])

    def test_inspect_then_fill_requires_reobservation(self):
        result=json.loads(self.inspect())
        self.assertEqual(result['controls'][0]['name'],'Player name')
        self.engine.execute('fill',self.control_id,'Builder')
        self.control.set_edit_text.assert_called_once_with('Builder')
        with self.assertRaises(ValueError):self.engine.execute('click',self.control_id)

    def test_set_checked_uses_observed_state_and_never_repeats_the_toggle(self):
        self.control.element_info.control_type = 'CheckBox'
        self.control.get_toggle_state.return_value = 0
        self.assertEqual(json.loads(self.inspect())['controls'][0]['checked'], 'off')
        self.control.toggle.side_effect = lambda: setattr(self.control.get_toggle_state, 'return_value', 1)
        receipt = json.loads(self.engine.execute('set_checked', self.control_id, 'on'))
        self.assertEqual((receipt['changed'], receipt['observed']), (True, True))
        self.control.toggle.assert_called_once()
        self.inspect()
        receipt = json.loads(self.engine.execute('set_checked', self.control_id, 'on'))
        self.assertEqual((receipt['changed'], receipt['observed']), (False, True))
        self.control.toggle.assert_called_once()

    def test_cancel_prevents_input(self):
        self.inspect();self.cancel.set()
        with self.assertRaises(InterruptedError):self.engine.execute('click',self.control_id)
        self.control.click_input.assert_not_called()

    def test_already_checked_reports_no_delivery(self):
        self.control.element_info.control_type='CheckBox'
        self.control.get_toggle_state.return_value=1
        self.inspect()
        report=json.loads(_observed_action(self.engine,'set_checked',self.control_id,'on'))
        self.assertFalse(report['input_delivered'])
        self.assertNotIn('input_method', report)
        self.assertTrue(report['observed'])
        self.control.toggle.assert_not_called()

    def test_password_controls_not_exposed(self):
        self.control.element_info.element.CurrentIsPassword=True
        self.assertEqual(json.loads(self.inspect())['controls'],[])

    def test_requires_observed_control(self):
        self.inspect()
        with self.assertRaises(ValueError):self.engine.execute('click','99')
        self.control.click_input.assert_not_called()

    def test_select_and_wait_are_available(self):
        self.inspect();self.engine.execute('select',self.control_id,'Windowed')
        self.control.select.assert_called_once_with('Windowed')
        self.assertIn('Waited',self.engine.execute('wait','','0'))

    def test_win32_integer_focus_state_is_observed_and_rechecked_after_focus(self):
        self.control.element_info.runtime_id=[2,4]
        self.control.element_info.element.CurrentHasKeyboardFocus=1
        self.assertTrue(json.loads(self.inspect())['controls'][0]['focused'])
        report=json.loads(_observed_action(self.engine,'focus',self.control_id,''))
        self.assertTrue(report['focus_verified'])
        self.control.element_info.element.CurrentHasKeyboardFocus=0
        report=json.loads(_observed_action(self.engine,'focus','Player name',''))
        self.assertFalse(report['focus_verified'])

    def test_radio_selection_uses_the_item_pattern_only_once(self):
        self.control.element_info.control_type='RadioButton'
        self.control.element_info.runtime_id=[1,2]
        self.control.is_selected.return_value=1
        self.inspect()
        result=json.loads(_observed_action(self.engine,'select',self.control_id,''))
        self.assertTrue(result['selection_verified'])
        self.control.select.assert_called_once_with()
        with self.assertRaisesRegex(ValueError,'omit the value'):
            _observed_action(self.engine,'select','Player name','Another item')
        self.control.select.assert_called_once_with()

    def test_selection_verdict_is_private_and_tracks_the_same_control(self):
        self.control.element_info.control_type='ComboBox'
        self.control.element_info.runtime_id=[5,7]
        self.control.selected_text.return_value='Private option'
        self.inspect()
        result=json.loads(_observed_action(self.engine,'select',self.control_id,'Private option'))
        self.assertTrue(result['selection_verified'])
        self.assertNotIn('Private option',str(result))
        result=json.loads(_observed_action(self.engine,'select','Player name','Other option'))
        self.assertFalse(result['selection_verified'])
        self.control.select.side_effect=lambda _:setattr(self.control.element_info,'runtime_id',[6,7])
        result=json.loads(_observed_action(self.engine,'select','Player name','Private option'))
        self.assertIsNone(result['selection_verified'])

    def test_post_action_provider_failure_keeps_the_delivery_receipt(self):
        self.inspect()
        self.window.descendants.side_effect=LookupError('Provider disappeared')
        result=json.loads(_observed_action(self.engine,'click',self.control_id,''))
        self.assertTrue(result['input_delivered'])
        self.assertIn('Do not',result['next'])
        self.control.invoke.assert_called_once_with()

    def test_wait_for_reports_the_visible_control_without_another_input(self):
        self.inspect()
        self.control.window_text.side_effect = ['Preparing', 'Ready']
        result = json.loads(self.engine.execute('wait_for', '', 'Ready'))
        self.assertTrue(result['observed'])
        self.assertEqual(result['controls'][0]['name'], 'Ready')
        self.control.invoke.assert_not_called()

    def test_slow_result_precheck_never_sends_the_click(self):
        self.control.element_info.control_type = 'Button'
        self.control.element_info.name = 'Submit'
        for delay in ('enumerate', 'read_last', 'finish'):
            with self.subTest(delay=delay):
                now = [100.]
                def enumerate_controls():
                    def controls():
                        yield self.control
                        if delay == 'finish':
                            now[0] += 3.25
                    if delay == 'enumerate':
                        now[0] += 3.25
                    return controls()
                def visible():
                    if delay == 'read_last':
                        now[0] += 3.25
                    return True
                with patch('computer_tools.time.monotonic', side_effect=lambda: now[0]):
                    self.inspect()
                    with patch.object(self.window, 'descendants', side_effect=enumerate_controls), \
                            patch.object(self.control, 'is_visible', side_effect=visible), \
                            patch.object(self.control, 'invoke', side_effect=AssertionError('Late click')) as click, \
                            self.assertRaisesRegex(ValueError, 'No input sent'):
                        _observed_action(self.engine, 'click_and_wait', self.control_id, 'Saved')
                    click.assert_not_called()

    def test_wait_for_filters_exact_labels_before_the_snapshot_limit(self):
        self.control.element_info.control_type = 'Text'
        self.control.element_info.name = 'Ready'
        similar = MagicMock()
        similar.element_info.control_type = 'Text'
        similar.element_info.name = 'Already synchronized'
        similar.element_info.element.CurrentIsPassword = False
        similar.rectangle.return_value = self.control.rectangle.return_value
        self.window.descendants.return_value = [similar, similar, self.control]
        with patch('computer_tools._MAX_CONTROLS', 2):
            filtered = json.loads(self.engine.execute('inspect', '123', 'Ready'))
            self.assertTrue(filtered['scan_truncated'])
            with patch.object(self.cancel, 'wait', side_effect=AssertionError('Result already visible')):
                receipt = json.loads(self.engine.execute('wait_for', '', 'rEaDy'))
        self.assertTrue(receipt['observed'])
        self.assertEqual([r['name'] for r in receipt['controls']], ['Ready'])
        key = receipt['controls'][0]['id']
        self.assertTrue(json.loads(self.engine.execute('verify_text', key, 'Ready'))['observed'])

    def test_wait_for_treats_scroll_filter_as_literal_text(self):
        self.control.element_info.control_type = 'Text'
        self.control.element_info.name = '@scroll'
        with patch.object(self.control, 'iface_scroll', None):
            self.assertEqual(json.loads(self.engine.execute('inspect', '123', '@scroll'))['controls'], [])
            with patch.object(self.cancel, 'wait', side_effect=AssertionError('Result already visible')):
                receipt = json.loads(self.engine.execute('wait_for', '', '@scroll'))
        self.assertTrue(receipt['observed'])
        self.assertEqual(receipt['controls'][0]['name'], '@scroll')
        self.control.scroll.assert_not_called()

    def test_late_result_cannot_confirm_a_click_or_rearm_input(self):
        self.control.element_info.control_type = 'Button'
        self.control.element_info.name = 'Submit'
        now = [100.]
        def submit():
            self.control.element_info.name = 'Saved'
        def delayed_poll(seconds):
            now[0] += 7
            return False
        self.control.invoke.side_effect = submit
        with patch('computer_tools.time.monotonic', side_effect=lambda: now[0]), \
                patch.object(self.cancel, 'wait', side_effect=delayed_poll):
            self.inspect()
            result = json.loads(_observed_action(self.engine, 'click_and_wait', self.control_id, 'Saved'))
        self.assertTrue(result['input_delivered'])
        self.assertFalse(result['observed'])
        self.assertFalse(self.engine.controls or self.engine.observed)
        self.assertIn('Do not repeat', result['next'])
        self.control.invoke.assert_called_once_with()

    def test_slow_provider_cannot_publish_stale_controls_after_the_wait_deadline(self):
        self.inspect()
        self.control.element_info.name = 'Finished'
        now = [100.]
        def stalled():
            now[0] += 7
            return True
        self.control.is_visible.side_effect = stalled
        with patch('computer_tools.time.monotonic', side_effect=lambda: now[0]):
            result = json.loads(self.engine.execute('wait_for', '', 'Finished'))
        self.assertFalse(result['observed'])
        self.assertFalse(self.engine.controls or self.engine.observed)
        self.assertNotIn('controls', result)
        self.control.invoke.assert_not_called()

    def test_wait_uses_only_the_remaining_poll_budget(self):
        self.inspect()
        now = [100.]
        def slow_list():
            now[0] += 5.96
            return [self.control]
        def sleep(seconds):
            now[0] += seconds
            return False
        self.window.descendants.reset_mock()
        self.window.descendants.side_effect = slow_list
        with patch('computer_tools.time.monotonic', side_effect=lambda: now[0]), \
                patch.object(self.cancel, 'wait', side_effect=sleep):
            result = json.loads(self.engine.execute('wait_for', '', 'Missing'))
        self.assertFalse(result['observed'])
        self.assertAlmostEqual(now[0], 106.)
        self.window.descendants.assert_called_once_with()

    def test_scroll_cancellation_in_the_last_provider_call_takes_precedence(self):
        self.control.element_info.control_type = 'Pane'
        for known in (False, True):
            with self.subTest(position_available=known):
                self.cancel.clear()
                self.inspect()
                self.control.scroll.reset_mock()
                positions = iter([10, 20, 20, 20] if known else [None])
                def sample(control):
                    value = next(positions)
                    if known and sample.calls == 3:
                        self.cancel.set()
                    sample.calls += 1
                    return {'vertical': value}
                sample.calls = 0
                self.control.scroll.side_effect = None if known else lambda *a, **kw: self.cancel.set()
                with patch('computer_tools._scroll_info', side_effect=sample), \
                        patch.object(self.cancel, 'wait', return_value=False), \
                        self.assertRaises(InterruptedError):
                    self.engine.execute('scroll', self.control_id, 'down,line,1')
                self.control.scroll.assert_called_once_with('down', 'line', count=1, retry_interval=0)

    def test_click_prefers_accessibility_invoke(self):
        self.inspect();self.engine.execute('click',self.control_id)
        self.control.invoke.assert_called_once_with()
        self.control.click_input.assert_not_called()

    def test_receipt_identifies_accessibility_and_pointer_delivery(self):
        from pywinauto.uia_defines import NoPatternInterfaceError
        self.inspect()
        result=json.loads(_observed_action(self.engine,'click',self.control_id,''))
        self.assertEqual(result['input_method'],'uia_invoke')
        self.control.invoke.side_effect=NoPatternInterfaceError()
        result=json.loads(_observed_action(self.engine,'click','Player name',''))
        self.assertEqual(result['input_method'],'mouse')
        self.control.click_input.assert_called_once_with()

    def test_foreground_denial_describes_the_accessible_alternative(self):
        self.inspect()
        gui=MagicMock()
        gui.GetForegroundWindow.return_value=456
        self.engine.native=True
        with patch.dict(sys.modules,{'win32gui':gui,'pywintypes':MagicMock()}):
            with self.assertRaisesRegex(ValueError,'accessible control'):
                self.engine._activate()
        self.window.type_keys.assert_not_called()
        self.control.click_input.assert_not_called()

    def test_filtered_inspect_cannot_turn_existing_text_into_a_new_result(self):
        status=MagicMock()
        status.window_text.return_value='Saved'
        status.element_info.control_type='Text'
        status.element_info.element.CurrentIsPassword=False
        self.window.descendants.return_value=[self.control,status]
        snapshot=json.loads(self.engine.execute('inspect','123','Edit'))
        self.assertEqual(len(snapshot['controls']),1)
        with self.assertRaisesRegex(ValueError,'already visible'):
            _observed_action(self.engine,'click_and_wait',snapshot['controls'][0]['id'],'Saved')
        self.control.invoke.assert_not_called()

    def test_click_and_wait_requires_a_complete_baseline(self):
        self.inspect()
        with patch('computer_tools._MAX_SCANNED_CONTROLS',0):
            with self.assertRaisesRegex(ValueError,'No input sent'):
                _observed_action(self.engine,'click_and_wait',self.control_id,'Saved')
        self.control.invoke.assert_not_called()

    def test_click_and_wait_delivers_once_and_observes_actual_change(self):
        self.inspect()
        self.control.invoke.side_effect=lambda:setattr(self.control.window_text,'return_value','Saved')
        result=json.loads(_observed_action(self.engine,'click_and_wait',self.control_id,'Saved'))
        self.assertTrue(result['observed'])
        self.assertTrue(result['input_delivered'])
        self.control.invoke.assert_called_once_with()

    def test_click_only_falls_back_for_missing_invoke_pattern(self):
        from pywinauto.uia_defines import NoPatternInterfaceError
        self.control.invoke.side_effect=NoPatternInterfaceError()
        self.inspect();self.engine.execute('click',self.control_id)
        self.window.set_focus.assert_called_once_with()
        self.control.click_input.assert_called_once_with()

    def test_unknown_invoke_failure_never_repeats_input(self):
        self.control.invoke.side_effect=RuntimeError('Provider failed after an uncertain action')
        self.inspect()
        with self.assertRaises(RuntimeError):self.engine.execute('click',self.control_id)
        self.control.click_input.assert_not_called()

    def test_previous_snapshot_id_cannot_target_new_control(self):
        self.inspect();old_id=self.control_id
        self.inspect()
        self.assertNotEqual(old_id,self.control_id)
        with self.assertRaisesRegex(ValueError,'latest inspect'):
            self.engine.execute('click',old_id)
        self.control.invoke.assert_not_called()
        self.engine.execute('click',self.control_id)
        self.control.invoke.assert_called_once_with()

    def test_exact_window_title_and_control_name_allow_safe_refresh(self):
        snapshot=json.loads(self.engine.execute('inspect','fixture'))
        self.assertEqual(snapshot['handle'],'123')
        self.engine.execute('fill','player name','Builder')
        self.control.set_edit_text.assert_called_once_with('Builder')
        refreshed=json.loads(self.engine.execute('inspect'))
        self.assertNotEqual(snapshot['controls'][0]['id'],refreshed['controls'][0]['id'])

    def test_duplicate_control_names_require_current_id(self):
        self.window.descendants.return_value=[self.control,self.control]
        self.inspect()
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            self.engine.execute('click','Player name')
        self.control.invoke.assert_not_called()

    def test_new_duplicate_or_replacement_of_unique_name_requires_reinspection(self):
        self.control.element_info.runtime_id=[3,2,1]
        self.inspect()
        other=MagicMock()
        other.window_text.return_value='Player name'
        other.element_info.control_type='Edit'
        other.element_info.runtime_id=[1,2,3]
        other.element_info.element.CurrentIsPassword=False
        self.window.descendants.return_value=[other,self.control]
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            self.engine.execute('fill','Player name','Wrong')
        self.window.descendants.return_value=[other]
        with self.assertRaisesRegex(ValueError,'changed identity'):
            self.engine.execute('fill','Player name','Wrong')
        self.control.set_edit_text.assert_not_called()
        other.set_edit_text.assert_not_called()

    def test_incomplete_scan_requires_explicit_control_id(self):
        self.window.descendants.return_value = [self.control, self.control]
        with patch('computer_tools._MAX_SCANNED_CONTROLS', 1):
            snapshot = json.loads(self.inspect())
        self.assertTrue(snapshot['scan_truncated'])
        with self.assertRaisesRegex(ValueError, 'scan was incomplete'):
            self.engine.execute('fill', 'Player name', 'Builder')
        self.control.set_edit_text.assert_not_called()
        self.engine.execute('fill', self.control_id, 'Builder')
        self.control.set_edit_text.assert_called_once_with('Builder')

    def test_changed_control_id_or_label_blocks_delivery(self):
        self.control.element_info.runtime_id=[3,4,1]
        self.inspect()
        self.control.element_info.runtime_id[2]=2
        with self.assertRaisesRegex(ValueError,'changed identity'):
            self.engine.execute('fill',self.control_id,'Builder')
        self.control.set_edit_text.assert_not_called()
        self.inspect()
        self.control.window_text.return_value='Different form'
        with self.assertRaisesRegex(ValueError,'changed identity'):
            self.engine.execute('click','Player name')
        self.control.invoke.assert_not_called()

    def test_mouse_fallback_checks_accessibility_occlusion(self):
        self.inspect()
        unrelated=MagicMock()
        unrelated.element_info.parent=None
        self.desktop.from_point.return_value=unrelated
        with self.assertRaisesRegex(ValueError,'covered'):
            self.engine._control_at_point(self.control,10,10)
        self.desktop.from_point.return_value=self.control
        self.engine._control_at_point(self.control,10,10)

    def test_disabled_control_reported_and_input_rejected(self):
        self.control.is_enabled.return_value=False
        result=json.loads(self.inspect())
        self.assertFalse(result['controls'][0]['enabled'])
        with self.assertRaisesRegex(ValueError,'hidden or disabled'):
            self.engine.execute('fill',self.control_id,'Builder')
        self.control.set_edit_text.assert_not_called()

    def test_control_hidden_after_inspect_is_rejected(self):
        self.inspect();self.control.is_visible.return_value=False
        with self.assertRaisesRegex(ValueError,'hidden or disabled'):
            self.engine.execute('click',self.control_id)
        self.control.invoke.assert_not_called()

    def test_control_changed_to_password_after_inspect_is_rejected(self):
        self.inspect();self.control.element_info.element.CurrentIsPassword=True
        with self.assertRaisesRegex(ValueError,'password field'):
            self.engine.execute('fill',self.control_id,'Builder')
        self.control.set_edit_text.assert_not_called()

    def test_failed_control_inspection_does_not_leave_actionable_id(self):
        self.control.rectangle.side_effect=RuntimeError('Control disappeared')
        result=json.loads(self.inspect())
        self.assertEqual(result['controls'],[])
        self.assertEqual(self.engine.controls,{})

    def test_cancel_while_listing_windows_drops_every_handle(self):
        self.inspect()
        def cancel():
            self.cancel.set()
            return [self.window]
        self.desktop.windows.side_effect=cancel
        with self.assertRaises(InterruptedError):
            self.engine.execute('windows')
        self.assertFalse(self.engine.handles or self.engine.controls or self.engine.observed)

    def test_cancel_during_final_inspection_check_is_not_actionable(self):
        count=0
        rect=self.window.rectangle.return_value
        def check():
            nonlocal count
            count+=1
            if count==2:self.cancel.set()
            return rect
        self.window.rectangle.side_effect=check
        with self.assertRaises(InterruptedError):
            self.engine.execute('inspect','123')
        self.assertFalse(self.engine.controls or self.engine.observed)

    def test_point_click_deadline_runs_from_capture_not_file_write(self):
        clock=[50.]
        with patch('computer_tools.time.monotonic', side_effect=lambda: clock[0]):
            self.inspect()
            image=self.window.capture_as_image.return_value
            image.save.side_effect=lambda _:clock.__setitem__(0,64.)
            self.engine.execute('screenshot')
            self.assertEqual(self.engine.pixel_observed,50.)
            clock[0]=81.
            with self.assertRaisesRegex(ValueError,'fresh screenshot'):
                self.engine.execute('click_point','','30,20')
            self.window.click_input.assert_not_called()

    def test_expired_or_interrupted_screen_image_cannot_be_reused(self):
        clock=[100.]
        with patch('computer_tools.time.monotonic', side_effect=lambda: clock[0]):
            self.inspect()
            image=self.window.capture_as_image.return_value
            self.engine.execute('screenshot')
            image.save.side_effect=lambda _:clock.__setitem__(0,130.)
            with self.assertRaisesRegex(ValueError,'fresh screenshot'):
                self.engine.execute('screenshot')
            self.assertFalse(self.engine.pixel_observed or self.engine.pixel_image)
            image.save.side_effect=lambda _:self.cancel.set()
            with self.assertRaises(InterruptedError):
                self.engine.execute('screenshot')
            self.assertFalse(self.engine.pixel_observed or self.engine.pixel_image)
            self.cancel.clear()
            image.save.side_effect=lambda _:setattr(self.window.rectangle.return_value,'right',110)
            with self.assertRaisesRegex(ValueError,'moved or resized'):
                self.engine.execute('screenshot')
            self.assertFalse(self.engine.pixel_observed or self.engine.pixel_image)
            self.window.click_input.assert_not_called()

    def test_expired_capture_never_reaches_png_writer(self):
        self.inspect()
        image=self.window.capture_as_image.return_value
        now=[105.]
        def take():
            now[0]+=33.
            return image
        self.window.capture_as_image.side_effect=take
        with patch('computer_tools.time.monotonic', side_effect=lambda: now[0]):
            with self.assertRaisesRegex(ValueError,'fresh screenshot'):
                self.engine.execute('screenshot')
        image.save.assert_not_called()
        self.assertFalse(self.engine.pixel_observed or self.engine.pixel_image)

    def test_point_click_requires_recent_screenshot_of_same_window(self):
        self.inspect()
        with self.assertRaisesRegex(ValueError,'fresh screenshot'):
            self.engine.execute('click_point','','30,20')
        self.inspect()
        image=json.loads(self.engine.execute('screenshot'))
        self.assertEqual(image['coordinate_system'],'window-relative x,y')
        self.engine.execute('click_point','','30,20')
        self.window.click_input.assert_called_once_with(coords=(30,20))

    def test_point_click_rejects_window_move_and_expired_image(self):
        self.inspect()
        self.engine.execute('screenshot')
        rect=self.window.rectangle.return_value
        rect.right=140
        with self.assertRaisesRegex(ValueError,'moved or resized'):
            self.engine.execute('click_point','','30,20')
        self.window.click_input.assert_not_called()
        rect.right=100
        self.inspect()
        self.engine.execute('screenshot')
        self.engine.pixel_observed-=31
        with self.assertRaisesRegex(ValueError,'fresh screenshot'):
            self.engine.execute('click_point','','30,20')
        self.window.click_input.assert_not_called()

    def test_preview_click_matches_the_actual_jpeg_and_full_size_evidence(self):
        import base64
        import io
        from PIL import Image
        from agent_core import image_for_model
        rect=self.window.rectangle.return_value
        for width,height in ((2560,1440),(1681,1051),(1001,1800),(100,40)):
            with self.subTest(size=(width,height)):
                rect.left=-2600
                rect.right=rect.left+width
                rect.bottom=height
                rect.width.return_value=width
                rect.height.return_value=height
                self.window.capture_as_image.return_value=Image.new('RGB',(width,height))
                self.inspect()
                shot=json.loads(self.engine.execute('screenshot'))
                with Image.open(shot['artifact']) as original:
                    self.assertEqual(original.size,(width,height))
                data=base64.b64decode(image_for_model(shot['artifact']))
                with Image.open(io.BytesIO(data)) as preview:
                    w,h=preview.size
                self.assertEqual([w,h],shot['preview_size'])
                x,y=w-1,h//3
                self.engine.execute('click_point','',f'{x},{y}')
                self.window.click_input.assert_called_with(coords=(int((x+.5)*width/w),int((y+.5)*height/h)))

    def test_refuses_full_resolution_coordinates_outside_preview(self):
        rect=self.window.rectangle.return_value
        rect.right=rect.width.return_value=1920
        rect.bottom=rect.height.return_value=1080
        self.window.capture_as_image.return_value.size=(1920,1080)
        self.inspect()
        self.engine.execute('screenshot')
        with self.assertRaisesRegex(ValueError,'preview'):
            self.engine.execute('click_point','','1300,100')
        self.window.click_input.assert_not_called()

    def test_failed_recapture_invalidates_even_a_recent_screenshot(self):
        self.inspect()
        self.engine.execute('screenshot')
        self.window.capture_as_image.return_value.size=(50,20)
        with self.assertRaisesRegex(ValueError,'dimensions'):
            self.engine.execute('screenshot')
        with self.assertRaisesRegex(ValueError,'fresh screenshot'):
            self.engine.execute('click_point','','30,20')
        self.window.click_input.assert_not_called()

    def test_input_spends_observation_during_first_minute_after_boot(self):
        with patch('computer_tools.time.monotonic',return_value=34):
            self.inspect()
            self.engine.execute('key','','tab')
            with self.assertRaisesRegex(ValueError,'Inspect'):
                self.engine.execute('key','','tab')
        self.window.type_keys.assert_called_once()

    def test_bounded_control_reports_keep_entire_ids_and_verdicts(self):
        controls=[{'id':f'snapshot:{i}','name':'Page '+str(i),'type':'Pane','enabled':True}
                  for i in range(249)]
        controls.append({'id':'snapshot:249','name':'Ready','type':'Button','enabled':True,'focused':True})
        report={'input_delivered':True,'text_verified':False,'window_after':{'title':'Fixture','controls':controls}}
        raw=json.dumps(report)
        for bound in (6000,2400,682):
            raw=compact_observation(raw,bound)
            self.assertLessEqual(len(raw),bound)
            result=json.loads(raw)
            self.assertTrue(result['input_delivered'])
            self.assertFalse(result['text_verified'])
            view=result['window_after']
            self.assertEqual(view['controls'][0]['id'],'snapshot:249')
            self.assertEqual(view['omitted']+len(view['controls']),250)

    def test_point_click_rejects_invalid_or_outside_coordinates(self):
        for point in ('30', 'x,10', '-1,4', '100,20'):
            self.inspect()
            self.engine.execute('screenshot')
            with self.assertRaises(ValueError):
                self.engine.execute('click_point','',point)
        self.window.click_input.assert_not_called()

    def test_scroll_delivers_bounded_pattern_steps_and_consumes_snapshot(self):
        self.inspect();self.engine.execute('scroll',self.control_id,'down,line,3')
        self.assertEqual(self.control.scroll.call_count,3)
        self.control.scroll.assert_called_with('down','line',count=1,retry_interval=0)
        self.window.click_input.assert_not_called()
        with self.assertRaisesRegex(ValueError,'Inspect the target'):
            self.engine.execute('scroll',self.control_id,'down,line,1')

    def test_edit_control_name_is_a_label_and_never_the_stored_text(self):
        self.control.element_info.name = 'Note'
        self.control.window_text.return_value = 'Private user content'
        self.control.iface_text.DocumentRange.GetText.return_value = 'Private user content'
        snap = self.inspect()
        self.assertIn('Note', snap)
        self.assertNotIn('Private user content', snap)
        self.assertTrue(json.loads(self.engine.execute('verify_text','Note','Private user content'))['observed'])
        self.control.window_text.assert_not_called()

    def test_verify_text_checks_the_entire_normalised_value(self):
        self.control.element_info.name = 'Draft'
        self.control.iface_text.DocumentRange.GetText.side_effect = lambda n: ('\r\n'*2500+' hidden suffix')[:n]
        self.inspect()
        self.assertFalse(json.loads(self.engine.execute('verify_text','Draft','\n'*2500))['observed'])

    def test_filled_field_remains_identified_after_provider_relabels(self):
        self.control.element_info.runtime_id = (5,6)
        self.control.element_info.name = 'Field'
        self.control.iface_text.DocumentRange.GetText.return_value = 'Ready'
        self.inspect()
        self.control.set_edit_text.side_effect = lambda _: setattr(self.control.element_info,'name','Field (edited)')
        receipt = json.loads(_observed_action(self.engine,'fill',self.control_id,'Ready'))
        self.assertTrue(receipt['input_delivered'] and receipt['observed'] and receipt['text_verified'])

    def test_geometry_and_title_are_validated_before_invoke_or_value_pattern(self):
        self.window.rectangle.return_value = MagicMock(left=0,top=0,right=640,bottom=480)
        for action in ('click','fill','focus','select'):
            self.inspect()
            self.control.rectangle.return_value.left += 2
            with self.assertRaisesRegex(ValueError,'moved or resized'):
                self.engine.execute(action,self.control_id,'Sample')
        self.inspect()
        self.window.window_text.return_value = 'A different document'
        with self.assertRaisesRegex(ValueError,'title changed'):
            self.engine.execute('click',self.control_id)
        self.control.set_edit_text.assert_not_called()
        self.control.set_focus.assert_not_called()
        self.control.invoke.assert_not_called()
        self.control.select.assert_not_called()

    def test_interrupted_or_moving_inspect_never_publishes_ids(self):
        self.inspect()
        with self.assertRaisesRegex(ValueError,'List windows'):
            self.engine.execute('inspect','unknown')
        with self.assertRaisesRegex(ValueError,'Inspect'):
            self.engine.execute('click',self.control_id)
        self.window.rectangle.side_effect = [
            MagicMock(left=0,top=20,right=120,bottom=160),
            MagicMock(left=0,top=40,right=120,bottom=180)]
        with self.assertRaisesRegex(ValueError,'moved or resized'):
            self.engine.execute('inspect','123')
        self.assertFalse(self.engine.observed)
        self.assertFalse(self.engine.controls)
        self.control.invoke.assert_not_called()

    def test_point_click_checks_local_content_and_ignores_distant_animation(self):
        from PIL import Image
        before = Image.new('RGB',(100,40))
        changed = before.copy()
        changed.putpixel((10,10),(255,0,0))
        self.window.capture_as_image.side_effect = [before,changed,before,changed]
        self.inspect()
        self.engine.execute('screenshot')
        with self.assertRaisesRegex(ValueError,'content at this point changed'):
            self.engine.execute('click_point','','11,11')
        self.window.click_input.assert_not_called()
        self.inspect()
        self.engine.execute('screenshot')
        self.engine.execute('click_point','','85,20')
        self.window.click_input.assert_called_once_with(coords=(85,20))
        self.assertIsNone(self.engine.pixel_image)

    def test_verify_checked_reports_delivery_even_if_provider_reverts_or_detaches(self):
        self.control.element_info.control_type = 'CheckBox'
        self.control.get_toggle_state.return_value = 0
        for detached in (False,True):
            self.inspect()
            if detached:
                self.control.toggle.side_effect = lambda: setattr(self.control.is_visible, 'return_value', False)
            state=json.loads(_observed_action(self.engine,'set_checked',self.control_id,'on'))
            self.assertTrue(state['input_delivered'])
            self.assertFalse(state['changed'] or state['observed'])
        self.assertEqual(self.control.toggle.call_count,2)

    def test_scroll_pane_discovery_movement_stops_at_edge_and_reports_noop(self):
        self.control.element_info.control_type='List'
        pattern=self.control.iface_scroll
        pattern.CurrentVerticallyScrollable=1
        pattern.CurrentVerticalScrollPercent=60.0
        def move(*a,**k):
            pattern.CurrentVerticalScrollPercent += 20
        self.control.scroll.side_effect=move
        snap=json.loads(self.engine.execute('inspect','123','@scroll'))
        self.assertEqual(snap['controls'][0]['scroll_percent'],{'vertical':60.0})
        task=json.loads(_observed_action(self.engine,'scroll',snap['controls'][0]['id'],'down,line,5'))
        self.assertEqual((task['before_percent'],task['after_percent'],task['steps_sent']),(60,100,2))
        self.assertTrue(task['scrolled'] and task['at_edge'] and task['input_delivered'])
        again=json.loads(_observed_action(self.engine,'scroll','Player name','down,page,2'))
        self.assertTrue(again['at_edge'])
        self.assertFalse(again['input_delivered'] or again['scrolled'])
        self.assertEqual(self.control.scroll.call_count,2)
        with self.assertRaisesRegex(ValueError,'@scroll'):
            self.engine.execute('scroll','Player name','right,page,1')
        self.control.wheel_mouse_input.assert_not_called()

    def test_scroll_stalled_provider_does_not_replay(self):
        self.control.element_info.control_type='Pane'
        pattern=self.control.iface_scroll
        pattern.CurrentHorizontallyScrollable=True
        pattern.CurrentHorizontalScrollPercent=20
        self.inspect()
        task=json.loads(_observed_action(self.engine,'scroll',self.control_id,'right,page,4'))
        self.assertEqual(task['steps_sent'],1)
        self.assertTrue(task['input_delivered'])
        self.assertFalse(task['at_edge'] or task['scrolled'] or task['observed'])
        self.assertIn('Inspect',task['next'])

    def test_uncertain_button_click_cannot_be_repeated_from_auto_readback(self):
        self.control.element_info.control_type='Button'
        self.inspect()
        receipt=json.loads(_observed_action(self.engine,'click',self.control_id,''))
        self.assertTrue(receipt['input_delivered'])
        self.assertFalse(receipt['labels_changed'])
        with self.assertRaisesRegex(ValueError,'No second input'):
            _observed_action(self.engine,'click',receipt['window_after']['controls'][0]['id'],'')
        self.control.invoke.assert_called_once()

    def test_filtered_inspection_cannot_bypass_duplicate_guard(self):
        self.control.element_info.control_type='Button'
        self.engine.execute('inspect','123','Button')
        receipt=json.loads(_observed_action(self.engine,'click','Player name',''))
        self.assertNotIn('labels_changed',receipt)
        self.assertIn('Do not repeat',receipt['next'])
        with self.assertRaisesRegex(ValueError,'No second input'):
            _observed_action(self.engine,'click',receipt['window_after']['controls'][0]['id'],'')
        self.control.invoke.assert_called_once()

    def test_enter_after_unconfirmed_button_click_does_not_submit_twice(self):
        self.control.element_info.control_type='Button'
        self.inspect()
        _observed_action(self.engine,'click',self.control_id,'')
        with self.assertRaisesRegex(ValueError,'No second input'):
            _observed_action(self.engine,'key','','Enter')
        self.window.type_keys.assert_not_called()
        self.control.invoke.assert_called_once()

    def test_unconfirmed_wait_cannot_authorize_a_second_submission(self):
        self.control.element_info.control_type = 'Button'
        self.control.window_text.return_value = 'Submit'
        for combined in (True, False):
            with self.subTest(click_and_wait=combined):
                self.control.invoke.reset_mock()
                clock = [100.0]
                def expire(_):
                    clock[0] += 7
                    return False
                with patch('computer_tools.time.monotonic', side_effect=lambda: clock[0]), \
                        patch.object(self.cancel, 'wait', side_effect=expire):
                    self.inspect()
                    if combined:
                        result = json.loads(_observed_action(self.engine, 'click_and_wait', self.control_id, 'Saved'))
                        self.assertTrue(result['input_delivered'])
                        self.assertIn('Do not repeat', result['next'])
                    else:
                        _observed_action(self.engine, 'click', self.control_id, '')
                        result = json.loads(self.engine.execute('wait_for', '', 'Saved'))
                    self.assertFalse(result['observed'])
                    with self.assertRaisesRegex(ValueError, 'Inspect the target window'):
                        _observed_action(self.engine, 'key', '', 'Enter')
                    self.window.type_keys.assert_not_called()
                    # Reading again is safe, even if the previous result was late.
                    self.control.window_text.return_value = 'Saved'
                    self.assertTrue(json.loads(self.engine.execute('wait_for', '', 'Saved'))['observed'])
                    self.control.window_text.return_value = 'Submit'
                    self.control.invoke.assert_called_once_with()

    def test_new_modal_is_a_pending_inspection_not_a_click_confirmation(self):
        self.control.element_info.control_type = 'Button'
        self.control.invoke.side_effect = lambda: setattr(self.window.is_enabled, 'return_value', False)
        self.inspect()
        with patch.object(self.engine, '_owned_windows', side_effect=[
                {90:'Save'}, {}, {90:'Save', 97:'Save'}, {90:'Save',97:'Save'}]), \
                patch.object(self.cancel,'wait',return_value=False):
            receipt = json.loads(_observed_action(self.engine, 'click_and_wait', self.control_id, 'Save'))
        self.assertTrue(receipt['input_delivered'])
        self.assertFalse(receipt['observed'])
        self.assertEqual(receipt['pending_dialog'], {'handle':'97','title':'Save'})
        self.assertIn('Do not repeat', receipt['next'])
        self.assertFalse(self.engine.observed or self.engine.controls)
        self.control.invoke.assert_called_once_with()
        self.window.type_keys.assert_not_called()

    def test_dialog_probe_ignores_stale_unstable_and_ambiguous_windows(self):
        for snapshots in [[{90:'Changed'}]*4, [{8:'A', 9:'A'}], [{8:'A'}, {9:'A'}, {}, {9:'A'}],
                          [{9:'A'},None], [{8:''}]*4]:
            with patch.object(self.engine,'_owned_windows',side_effect=snapshots), \
                    patch.object(self.cancel,'wait',return_value=False):
                self.assertIsNone(self.engine._pending_dialog(123,{90:''}))
        with patch.object(self.engine,'_owned_windows',return_value={9:'Save'}), \
                patch.object(self.cancel,'wait',return_value=True), self.assertRaises(InterruptedError):
            self.engine._pending_dialog(123,{})

    def test_native_owned_window_probe_checks_owner_process_and_modality(self):
        gui = MagicMock()
        gui.EnumWindows.side_effect = lambda visit, arg: [visit(handle, arg) for handle in (5,6,7,8)]
        gui.GetWindow.side_effect = lambda handle, _: 456 if handle==6 else 123
        gui.GetWindowText.return_value = 'Confirm'
        gui.IsWindowEnabled.side_effect = lambda handle: handle != 123
        gui.IsWindowVisible.side_effect = lambda handle: handle != 8
        gui.IsIconic.return_value = False
        with patch.dict(sys.modules, {'win32gui':gui, 'win32con':MagicMock(), 'pywintypes':MagicMock()}), \
                patch.object(self.engine,'native',True), \
                patch.object(self.engine,'_process',side_effect=lambda h:(1,2 if h != 7 else 3)):
            self.engine.window_processes = {123:(1,2)}
            self.assertEqual(self.engine._owned_windows(123,modal=True),{5:'Confirm'})
            gui.IsWindowEnabled.side_effect = None
            gui.IsWindowEnabled.return_value = True
            self.assertIsNone(self.engine._owned_windows(123,modal=True))
            self.assertEqual(self.engine._owned_windows(123),{5:''})

    def test_replacement_window_cannot_supply_a_successful_click_receipt(self):
        self.window.element_info.runtime_id = [1, 2, 3]
        self.control.element_info.control_type = 'Button'
        def replace_window():
            self.window.element_info.runtime_id = [1, 2, 4]
            self.control.window_text.return_value = 'Saved'
        self.control.invoke.side_effect = replace_window
        self.inspect()
        result = json.loads(_observed_action(self.engine, 'click_and_wait', self.control_id, 'Saved'))
        self.assertTrue(result['input_delivered'])
        self.assertFalse(result['observed'])
        self.assertIn('replaced', result['observation_error'])
        with self.assertRaises(ValueError):
            self.engine.execute('key', '', 'Enter')
        self.window.type_keys.assert_not_called()
        self.control.invoke.assert_called_once_with()

    def test_late_field_revert_is_reported_without_retyping(self):
        self.control.element_info.runtime_id=(5,7)
        self.control.iface_text.DocumentRange.GetText.side_effect=['New','Old','Old']
        self.inspect()
        receipt=json.loads(_observed_action(self.engine,'fill',self.control_id,'New'))
        self.assertFalse(receipt['text_verified'] or receipt['observed'])
        self.control.set_edit_text.assert_called_once_with('New')

    def test_only_stable_expected_result_is_returned(self):
        self.inspect()
        self.control.window_text.side_effect=['Ready','Saving','Ready','Ready']
        with patch.object(self.cancel,'wait',return_value=False) as sleeper:
            receipt=json.loads(self.engine._wait_for('', 'Ready', stable=True))
        self.assertTrue(receipt['stable'] and receipt['observed'])
        self.assertEqual(sleeper.call_count,3)

    def test_new_labels_reported_only_after_complete_unfiltered_inspection(self):
        self.control.element_info.control_type='Button'
        self.control.invoke.side_effect=lambda:setattr(self.control.window_text,'return_value','Run again')
        self.inspect()
        task=json.loads(_observed_action(self.engine,'click',self.control_id,''))
        self.assertTrue(task['labels_changed'])
        self.assertTrue(task['window_after']['controls'][0]['appeared'])
        same=json.loads(_observed_action(self.engine,'click','Run again',''))
        self.assertFalse(same['labels_changed'])
        self.assertIn('Do not repeat',same['next'])
        self.engine.execute('inspect','','button')
        filtered=json.loads(_observed_action(self.engine,'click','Run again',''))
        self.assertNotIn('labels_changed',filtered)
        self.assertNotIn('appeared',filtered['window_after']['controls'][0])

    def test_same_label_needs_two_complete_samples_from_the_same_control(self):
        self.control.element_info.control_type = 'Button'
        self.control.element_info.name = 'Submit'
        self.inspect()
        seen = []
        def page():
            seen.append(1)
            info = self.control.element_info
            info.name = 'Saved'
            info.runtime_id = [1, min(len(seen), 2)]
            info.control_type = 'Button' if len(seen) < 3 else 'Text'
            info.automation_id = 'action' if len(seen) < 4 else 'status'
            return [self.control]
        def submit():
            self.window.descendants.side_effect = page
        self.control.invoke.side_effect = submit
        with patch.object(self.cancel,'wait',return_value=False):
            receipt = json.loads(_observed_action(self.engine,'click_and_wait',self.control_id,'Saved'))
        self.assertTrue(receipt['stable'] and receipt['observed'])
        self.assertEqual(len(seen),5)
        self.control.invoke.assert_called_once_with()

    def test_duplicate_or_incomplete_results_do_not_rearm_input(self):
        for partial in (True,False):
            self.control.element_info.control_type = 'Button'
            self.control.element_info.name = 'Submit'
            self.window.descendants.return_value = [self.control]
            self.inspect()
            now = [100.]
            def submit():
                self.control.element_info.name = 'Saved'
                other = self.control
                if partial:
                    other = MagicMock()
                    other.is_visible.side_effect = RuntimeError('disconnected')
                    other.element_info.name = 'Saved'
                    other.element_info.control_type = 'Text'
                    other.element_info.element.CurrentIsPassword = False
                self.window.descendants.return_value = [self.control,other]
            def interval(_):
                now[0] += 2
                return False
            self.control.invoke.reset_mock()
            self.control.invoke.side_effect = submit
            with patch('computer_tools.time.monotonic', side_effect=lambda:now[0]), \
                    patch.object(self.cancel,'wait',side_effect=interval):
                receipt = json.loads(_observed_action(self.engine,'click_and_wait',self.control_id,'Saved'))
            self.assertTrue(receipt['input_delivered'])
            self.assertFalse(receipt['observed'])
            self.assertFalse(self.engine.controls or self.engine.observed)
            self.control.invoke.assert_called_once_with()

    def test_compact_dialog_receipt_keeps_delivery_flag_and_complete_handle(self):
        raw = json.dumps(dict(input_delivered=True,observed=False,expected='Saved'*100,
                              pending_dialog=dict(handle='234',title='private'*100)))
        for size in (164,256,384):
            packed = compact_observation(raw,size)
            self.assertLessEqual(len(packed),size)
            self.assertNotIn('private',packed)
            receipt = json.loads(packed)
            self.assertTrue(receipt['input_delivered'])
            self.assertFalse(receipt['observed'])
            self.assertEqual(receipt['pending_dialog'],dict(handle='234'))
            self.assertIn('Do not repeat',receipt['next'])
        for window in (None, dict(controls=[dict(id='long-id'*70)])):
            nested = json.dumps(dict(json.loads(raw), window_after=window))
            for size in (2,24,32,48,108,164):
                packed = compact_observation(nested,size)
                self.assertLessEqual(len(packed),size)
                receipt = json.loads(packed)
                if size >= 32:
                    self.assertTrue(receipt['input_delivered'])
                if size >= 48:
                    self.assertFalse(receipt['observed'])
                if size >= 108:
                    self.assertEqual(receipt['pending_dialog'],dict(handle='234'))

    def test_scroll_invalid_count_or_direction_never_delivers_input(self):
        for value in ('down,line,0','down,line,6','down,line,500','diagonal,line,2','up,pixel,1','down,line,1.5','down,line'):
            self.inspect()
            with self.assertRaises(ValueError):self.engine.execute('scroll',self.control_id,value)
        self.control.scroll.assert_not_called()
        self.window.scroll.assert_not_called()

    def test_scroll_cancel_between_steps_stops_without_repeating(self):
        self.inspect();self.control.scroll.side_effect=lambda *a,**kw:self.cancel.set()
        with self.assertRaises(InterruptedError):self.engine.execute('scroll',self.control_id,'down,page,5')
        self.assertEqual(self.control.scroll.call_count,1)

    def test_scroll_unsupported_pattern_never_falls_back_to_mouse(self):
        self.inspect();self.control.scroll.side_effect=AttributeError('Not scrollable')
        with self.assertRaises(AttributeError):self.engine.execute('scroll',self.control_id,'down,line,2')
        self.assertEqual(self.control.scroll.call_count,1)
        self.window.click_input.assert_not_called()
        self.control.wheel_mouse_input.assert_not_called()

    def test_window_scroll_rechecks_visibility_between_steps(self):
        self.inspect();self.window.scroll.side_effect=lambda *a,**kw:setattr(self.window.is_visible,'return_value',False)
        with self.assertRaisesRegex(ValueError,'hidden'):
            self.engine.execute('scroll','','right,line,3')
        self.assertEqual(self.window.scroll.call_count,1)

    def test_hidden_or_replaced_window_blocks_keys_and_scroll(self):
        self.inspect();self.window.is_visible.return_value=False
        with self.assertRaisesRegex(ValueError,'hidden'):self.engine.execute('key','','pageup')
        self.window.type_keys.assert_not_called()
        self.window.is_visible.return_value=True
        self.inspect();self.window.handle=456
        with self.assertRaisesRegex(ValueError,'replaced'):self.engine.execute('scroll','','down,page,1')
        self.window.scroll.assert_not_called()

    def test_changed_window_runtime_identity_blocks_input(self):
        self.window.element_info.runtime_id=[1,2,3];self.inspect()
        self.window.element_info.runtime_id[2]=4
        with self.assertRaisesRegex(ValueError,'replaced'):self.engine.execute('key','','home')
        self.window.type_keys.assert_not_called()

    def test_moved_window_blocks_keyboard_navigation(self):
        self.inspect();self.window.rectangle.return_value.left=10
        with self.assertRaisesRegex(ValueError,'moved or resized'):self.engine.execute('key','','ctrl+f')
        self.window.type_keys.assert_not_called()

    def test_navigation_keys_are_exact_and_clipboard_shortcuts_rejected(self):
        for value,expected in [('home','{HOME}'),('end','{END}'),('pageup','{PGUP}'),
                               ('pagedown','{PGDN}'),('shift+tab','+{TAB}'),('ctrl+f','^f'),
                               ('alt+left','%{LEFT}'),('ctrl+tab','^{TAB}')]:
            self.inspect();self.engine.execute('key','',value)
            self.window.type_keys.assert_called_with(expected,set_foreground=True)
        before=self.window.type_keys.call_count
        for value in ('ctrl+c','ctrl+v'):
            self.inspect()
            with self.assertRaisesRegex(ValueError,'Supported keys'):self.engine.execute('key','',value)
        self.assertEqual(self.window.type_keys.call_count,before)


class WorkerReceiptTests(unittest.TestCase):
    """Drive the session boundary without spawning a process or sending OS input."""

    def setUp(self):
        self.now = 100.
        self.enterContext(patch('computer_tools.time.monotonic', side_effect=lambda: self.now))
        self.stop = threading.Event()
        self.session = ComputerSession('.', self.stop)
        self.worker = self.session.process = MagicMock(pid=17)
        self.worker.is_alive.return_value = True
        self.pipe = self.session.pipe = MagicMock()
        self.pipe.poll.return_value = True
        self.pipe.recv.return_value = (True, 'fixture result')

    def check_closed(self):
        self.pipe.close.assert_called_once_with()
        self.worker.terminate.assert_called_once_with()
        self.worker.join.assert_called_once_with(timeout=2)
        self.assertIsNone(self.session.pipe)
        self.assertIsNone(self.session.process)

    def test_stop_during_worker_check_prevents_dispatch(self):
        def worker_ready():
            self.stop.set()
            return True
        self.worker.is_alive.side_effect = worker_ready
        with self.assertRaises(InterruptedError):
            self.session.execute('scroll', 'fixture', 'down,page,1')
        self.pipe.send.assert_not_called()
        self.check_closed()

    def test_reply_becoming_ready_after_deadline_is_not_accepted(self):
        def delayed(timeout):
            self.now += 21
            return True
        self.pipe.poll.side_effect = delayed
        with self.assertRaisesRegex(RuntimeError, 'exceeded 20 seconds'):
            self.session.execute('inspect', '123')
        self.pipe.send.assert_called_once_with(('inspect', '123', ''))
        self.pipe.recv.assert_not_called()
        self.check_closed()

    def test_stop_while_reading_reply_discards_it_without_replay(self):
        def read():
            self.stop.set()
            return True, 'late reply'
        self.pipe.recv.side_effect = read
        with self.assertRaises(InterruptedError):
            self.session.execute('click', 'fixture')
        self.pipe.send.assert_called_once_with(('click', 'fixture', ''))
        self.check_closed()

    def test_wait_budget_includes_receiving_the_reply(self):
        def read():
            self.now += 21
            return True, 'late reply'
        self.pipe.recv.side_effect = read
        with self.assertRaisesRegex(RuntimeError, 'exceeded 20 seconds'):
            self.session.execute('wait_for', '123', 'Saved')
        self.check_closed()

    def test_last_poll_respects_remainder_and_keeps_a_timely_worker(self):
        def poll(timeout):
            if self.pipe.poll.call_count == 1:
                self.now += 19.98
                return False
            self.assertAlmostEqual(timeout, .02)
            return True
        self.pipe.poll.side_effect = poll
        self.assertEqual(self.session.execute('inspect', '123'), 'fixture result')
        self.pipe.send.assert_called_once_with(('inspect', '123', ''))
        self.pipe.close.assert_not_called()
        self.worker.terminate.assert_not_called()
