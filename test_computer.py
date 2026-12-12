import json
import os
import sys
import tempfile
import threading
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch
from computer_tools import ComputerTools, _observed_action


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

    def test_wait_for_reports_the_visible_control_without_another_input(self):
        self.inspect()
        self.control.window_text.side_effect = ['Preparing', 'Ready']
        result = json.loads(self.engine.execute('wait_for', '', 'Ready'))
        self.assertTrue(result['observed'])
        self.assertEqual(result['controls'][0]['name'], 'Ready')
        self.control.invoke.assert_not_called()

    def test_click_prefers_accessibility_invoke(self):
        self.inspect();self.engine.execute('click',self.control_id)
        self.control.invoke.assert_called_once_with()
        self.control.click_input.assert_not_called()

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
