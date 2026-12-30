"""Windows accessibility integration using pywinauto and Win32 window discovery.

Each input consumes a recent observation; inspect again afterwards.
"""
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from pc_policy import checkbox_change, receipt_sample, scroll_sample, stable_readback


_MAX_CONTROLS = 250
_MAX_SCANNED_CONTROLS = 1200
_CALL_TIMEOUT = 20
INPUT_ACTIONS = frozenset({'click', 'click_point', 'click_and_wait', 'fill', 'select',
                           'set_checked', 'focus', 'activate', 'key', 'scroll'})
_ITEM_ROLES = frozenset({'RadioButton', 'ListItem', 'TabItem', 'TreeItem'})
_EDITABLE = frozenset({'Edit', 'Document', 'ComboBox'})
_SCROLL_ROLES = frozenset({'List', 'Tree', 'Pane', 'Group', 'Document', 'Edit', 'Table', 'DataGrid', 'Window'})
_SCROLL_AXES = (('vertical', 'Vertically', 'Vertical'), ('horizontal', 'Horizontally', 'Horizontal'))


def preview_size(width, height):
    """Actual pixel grid supplied to the model, shared with the JPEG encoder."""
    if width <= 0 or height <= 0:
        raise ValueError('A screenshot must have positive dimensions.')
    if width <= 1280 and height <= 720:
        return width, height
    if width * 720 >= height * 1280:
        return 1280, max(1, round(height * 1280 / width))
    return max(1, round(width * 720 / height)), 720


def _compact_receipt(report, limit):
    """Keep delivery and verification separate even if no control rows fit."""
    receipt = {k:report[k] for k in ('input_delivered','observed','stable','text_verified',
               'selection_verified','focus_verified','scrolled','at_edge') if type(report.get(k)) is bool}
    if type(report.get('steps_sent')) is int:
        receipt['steps_sent'] = report['steps_sent']
    dialog = report.get('pending_dialog')
    handle = dialog.get('handle') if isinstance(dialog, dict) else None
    if isinstance(handle, str) and handle.isascii() and handle.isdecimal() and len(handle)<=20:
        receipt['pending_dialog'] = {'handle':handle}
    if receipt.get('input_delivered') and receipt.get('observed') is not True:
        receipt['next'] = ('Inspect the dialog. Do not repeat input.' if 'pending_dialog' in receipt
                           else 'Inspect the result. Do not repeat input.')
    elif not receipt:
        receipt['next'] = 'Inspect with a specific filter.'
    # Never cut a JSON token or a handle in half. Drop optional evidence in
    # order of priority and keep the delivery flag for the smallest budgets.
    for field in ('next','steps_sent','at_edge','scrolled','focus_verified','selection_verified',
                  'text_verified','stable','pending_dialog','observed','input_delivered'):
        packed = json.dumps(receipt, ensure_ascii=False, separators=(',', ':'))
        if len(packed) <= limit:
            return packed
        receipt.pop(field, None)
    return '{}' if limit >= 2 else ''


def compact_observation(raw, limit):
    """Fit whole, actionable control IDs and verification results in a small context."""
    if len(raw) <= limit:
        return raw
    try:
        report = json.loads(raw)
    except (ValueError, TypeError):
        return raw[:limit]
    if isinstance(report, list):
        report = {'windows': report}
    if not isinstance(report, dict):
        return raw[:limit]
    view = report.get('window_after', report)
    if not isinstance(view, dict):
        return _compact_receipt(report, limit) if 'input_delivered' in report else raw[:limit]
    field = next((key for key in ('controls', 'windows', 'matches') if isinstance(view.get(key), list)), None)
    if not field:
        return _compact_receipt(report, limit) if 'input_delivered' in report else raw[:limit]
    rows = view.pop(field)
    if (not all(isinstance(row, dict) and isinstance(row.get('type', ''), str) for row in rows)
            or not isinstance(view.get('omitted', 0), int) or not isinstance(view.get('title', ''), str)):
        return raw[:limit]
    if field == 'controls':
        # Prioritize active and interactive controls over layout containers.
        roles = {'Button','Edit','CheckBox','ComboBox','RadioButton','TabItem','MenuItem','Hyperlink'}
        rows.sort(key=lambda row: (not row.get('focused'), not row.get('appeared'), not row.get('enabled'),
                                   not row.get('scroll_percent'), row.get('type') not in roles, not row.get('name')))
        view['instruction'] = 'Use listed IDs. Filter inspect by name, type or @scroll.'
    else:
        view['instruction'] = 'Use find_window with a title fragment for more windows.'
    if 'title' in view:
        view['title'] = view['title'][:120]
    view['omitted'] = view.get('omitted', 0) + len(rows)
    view[field] = []
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    space = limit - len(encode(report))
    if space < 0:
        return _compact_receipt(report, limit)
    for row in rows:
        width = len(encode(row)) + 1
        if width <= space:
            view[field].append(row)
            view['omitted'] -= 1
            space -= width
    return encode(report)


def _runtime_id(info):
    value = getattr(info, 'runtime_id', None)
    return tuple(value) if isinstance(value, (tuple, list)) else None


def _bounds(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def _label(control):
    # UIAWrapper.window_text() can return the entire editable document. Prefer
    # the accessible label, even if the provider exposes an empty one.
    info = control.element_info
    name = getattr(info, 'name', None)
    if isinstance(name, str):
        return name
    if name is None and info.control_type in _EDITABLE:
        return ''
    return control.window_text()


def _scroll_info(control):
    """UIA uses -1 for an axis with no available scroll percentage."""
    try:
        pattern = control.iface_scroll
    except Exception:
        return {}
    result = {}
    for key, enabled, axis in _SCROLL_AXES:
        try:
            if getattr(pattern, 'Current' + enabled + 'Scrollable') in (1, -1):
                percent = getattr(pattern, 'Current' + axis + 'ScrollPercent')
                result[key] = percent if type(percent) in (int, float) and 0 <= percent <= 100 else None
        except Exception:
            continue
    return result


@dataclass
class ObservedControl:
    wrapper: object
    name: str
    role: str
    runtime_id: tuple | None
    bounds: tuple
    automation_id: str = ''


class ComputerTools:
    def __init__(self, project, cancel, desktop=None):
        self.project=Path(project);self.cancel=cancel;self.desktop=desktop
        self.window=None;self.controls={};self.observed=0;self.handles=set()
        self.scan_truncated=False
        self.window_bounds=None;self.pixel_observed=0;self.pixel_bounds=None;self.pixel_size=None
        self.window_handle=None;self.window_identity=None
        self.window_title=None
        self.pixel_image=None
        self.filtered=False
        self.pending_activation=None
        self.native=desktop is None
        self.window_processes={}
        self.window_titles={}
        self.last_input_method=None

    def _title(self):
        if self.native:
            import win32gui
            return win32gui.GetWindowText(self.window_handle)
        return self.window.window_text()

    def _forget_snapshot(self):
        self.controls = {}
        self.observed = 0
        self.pixel_observed = 0
        self.pixel_image = self.pixel_bounds = self.pixel_size = None
        self.window_title = self.window_bounds = None
        self.pending_activation = None

    def _validate_window(self):
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        if (not self.window or not self.window.is_visible() or not self.window.is_enabled()
                or self.window.handle != self.window_handle):
            raise ValueError('The observed window is now hidden, disabled or replaced. List windows and inspect again.')
        if self.native and self._process(self.window_handle)!=self.window_processes.get(self.window_handle):
            raise ValueError('The observed window is owned by a different process. List windows and inspect again.')
        if self.window_identity is not None and _runtime_id(self.window.element_info) != self.window_identity:
            raise ValueError('The observed window was replaced. List windows and inspect again.')
        if self.window_title is not None and self._title() != self.window_title:
            raise ValueError('The window title changed since inspection. Inspect the intended window again.')
        rect=self.window.rectangle()
        if (rect.left,rect.top,rect.right,rect.bottom)!=self.window_bounds:
            raise ValueError('The window moved or resized after inspection. Inspect again before acting.')
        # UI Automation calls can block while a stop request is issued.
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        return rect

    def connect(self):
        if self.desktop is None:
            if os.name!='nt':raise RuntimeError('Native computer control requires an interactive Windows desktop.')
            sys.coinit_flags=2
            try:
                from pywinauto import Desktop
                self.desktop=Desktop(backend='uia')
            except (ImportError, OSError) as exc:
                raise RuntimeError('Windows accessibility dependencies could not load. Use the current TalkToAi Code build or reinstall its runtime dependencies.') from exc

    def _process(self, handle):
        import win32process
        return win32process.GetWindowThreadProcessId(handle)

    def _owned_windows(self, owner, *, modal=False):
        """Read direct, same-process owned windows without changing the inspection."""
        if not self.native or owner not in self.window_processes:
            return None
        import pywintypes
        import win32con
        import win32gui
        identity = self.window_processes[owner]
        found = {}

        def collect(handle, _):
            if self.cancel.is_set() or handle == owner:
                return
            try:
                if (win32gui.IsWindowVisible(handle)
                        and win32gui.GetWindow(handle, win32con.GW_OWNER) == owner
                        and self._process(handle)[1] == identity[1]):
                    # Include even untitled or disabled windows in the baseline
                    # so a title or enablement change cannot invent a new modal.
                    if not modal:
                        found[handle] = ''
                    elif win32gui.IsWindowEnabled(handle) and not win32gui.IsIconic(handle):
                        found[handle] = win32gui.GetWindowText(handle)[:200]
            except pywintypes.error:
                pass  # A popup can close while enumerating.

        try:
            if self._process(owner) != identity or (modal and win32gui.IsWindowEnabled(owner)):
                return None
            win32gui.EnumWindows(collect, None)
            if self._process(owner) != identity or (modal and win32gui.IsWindowEnabled(owner)):
                return None
            return found
        except pywintypes.error:
            return None

    def _pending_dialog(self, owner, baseline):
        """A stable new dialog is a request for inspection, never proof of success."""
        if baseline is None:
            return
        previous = None
        for attempt in range(4):
            if self.cancel.is_set() or (attempt and self.cancel.wait(.075)):
                raise InterruptedError('Computer control stopped.')
            current = self._owned_windows(owner, modal=True)
            if self.cancel.is_set():
                raise InterruptedError('Computer control stopped.')
            if current is None:
                return
            new = [(handle, title) for handle, title in current.items() if handle not in baseline]
            if len(new) > 1:
                return
            candidate = new[0] if new and new[0][1].strip() else None
            if candidate and candidate == previous:
                return {'handle':str(candidate[0]), 'title':candidate[1]}
            previous = candidate

    def _windows(self):
        if not self.native:
            return [{'handle':str(window.handle),'title':window.window_text()[:200]}
                    for window in self.desktop.windows() if window.is_visible()][:80]
        import pywintypes
        import win32gui
        windows=[]
        self.window_processes.clear()

        def collect(handle, _):
            if len(windows)>=120 or not win32gui.IsWindowVisible(handle):
                return
            title=win32gui.GetWindowText(handle)
            if title:
                try:identity=self._process(handle)
                except pywintypes.error:return
                self.window_processes[handle]=identity
                windows.append({'handle':str(handle),'title':title[:200],'pid':identity[1],
                                'minimized':bool(win32gui.IsIconic(handle))})

        win32gui.EnumWindows(collect, None)
        if not windows:
            raise RuntimeError('No titled windows were found. Open the target app on the signed-in Windows desktop. A locked or disconnected remote session can prevent control.')
        return windows

    def _activate(self):
        if self.native:
            import pywintypes
            import win32gui
            if win32gui.GetForegroundWindow()==self.window_handle:
                return
        self.window.set_focus()
        if self.native:
            if win32gui.GetForegroundWindow()!=self.window_handle:
                try:win32gui.SetForegroundWindow(self.window_handle)
                except pywintypes.error:pass
            if win32gui.GetForegroundWindow()!=self.window_handle:
                raise ValueError('Windows denied foreground access. No pointer or keyboard input was sent. '
                                 'Inspect the window for an accessible control instead. For physical input, '
                                 'bring the target to the front and inspect it again.')

    def _assert_point_visible(self, x, y):
        if self.native:
            import win32con
            import win32gui
            if win32gui.GetForegroundWindow()!=self.window_handle:
                raise ValueError('The target window lost focus. Activate and inspect it again.')
            point_window=win32gui.WindowFromPoint((x,y))
            if not point_window or win32gui.GetAncestor(point_window, win32con.GA_ROOT)!=self.window_handle:
                raise ValueError('Another window covers the observed point. Activate and inspect the target again.')

    def _control_for_target(self, target, *, recheck_name=False):
        target=str(target).strip()
        if target in self.controls:
            return self.controls[target]
        if self.scan_truncated:
            raise ValueError('The last scan was incomplete. Use a control id from it or inspect with a more specific filter.')
        matches=[item for item in self.controls.values() if target and item.name.casefold()==target.casefold()]
        if len(matches)>1:
            raise ValueError('This control name is ambiguous. Use the intended control id from the latest inspect result.')
        if not matches:
            raise ValueError('Use a control id or unique exact name from the latest inspect result.')
        observed = matches[0]
        if recheck_name:
            # A second control with the same label may appear after inspection.
            # Recheck the entire window, including controls outside the filter.
            current = list(self._visible_matches(target))
            if len(current)>1:
                raise ValueError('This control name became ambiguous. Inspect again and use a control id.')
            same = current and (observed.runtime_id == _runtime_id(current[0].element_info)
                                if observed.runtime_id else current[0].element_info == observed.wrapper.element_info)
            if not same:
                raise ValueError('The named control changed identity. Inspect again and use a control id.')
        return observed

    def _validate_control(self, observed):
        control=observed.wrapper
        if not control.is_visible() or not control.is_enabled():
            raise ValueError('The observed control is now hidden or disabled. Inspect again before acting.')
        info=control.element_info
        if info.element.CurrentIsPassword:
            raise ValueError('The observed control is now a password field. Inspect again before acting.')
        if (observed.runtime_id is not None and _runtime_id(info)!=observed.runtime_id
                or observed.name!=_label(control) or observed.role!=info.control_type
                or observed.automation_id and observed.automation_id!=info.automation_id):
            raise ValueError('The observed control changed identity, name or role. Inspect again before acting.')
        if _bounds(control.rectangle()) != observed.bounds:
            raise ValueError('The control moved or resized after inspection. Inspect again before acting.')
        if self.native and control.top_level_parent().handle != self.window_handle:
            raise ValueError('The control left the inspected window. Inspect the intended window again.')
        return control

    def _control_at_point(self, control, x, y):
        candidate=self.desktop.from_point(x,y).element_info
        for _ in range(24):
            if candidate is None:break
            if candidate==control.element_info:return
            candidate=candidate.parent
        raise ValueError('The observed control is covered at its click point. Inspect again or choose a visible control.')

    def _visible_matches(self, expected):
        """A filtered or stale snapshot cannot establish uniqueness or a new result."""
        deadline = time.monotonic() + 3

        def check_budget(index=0):
            if self.cancel.is_set():
                raise InterruptedError('Computer control stopped.')
            if index >= _MAX_SCANNED_CONTROLS or time.monotonic() >= deadline:
                raise ValueError('Could not inspect the whole window. No input sent. Inspect again and use a control id.')

        self._validate_window()
        items = self.window.iter_descendants() if self.native else self.window.descendants()
        for index, control in enumerate(islice(items, _MAX_SCANNED_CONTROLS + 1)):
            check_budget(index)
            try:
                if control.element_info.element.CurrentIsPassword or not control.is_visible():
                    continue
                present = _label(control).casefold() == expected.casefold()
            except Exception as exc:
                raise ValueError('Controls changed during the label check. No input sent. Inspect again.') from exc
            if present:
                check_budget()
                yield control
        # A slow final label or iterator exhaustion has no following row to
        # check. In particular, it cannot prove a result is still absent.
        check_budget()

    def _verify_choice(self, observed, action, value):
        """Read the selected state on the same control without returning its contents."""
        control = self._validate_control(observed)
        if action == 'focus':
            state = control.element_info.element.CurrentHasKeyboardFocus
        elif observed.role in _ITEM_ROLES:
            state = control.is_selected()
        elif observed.role == 'ComboBox':
            current = control.selected_text()
            return current == value if isinstance(current, str) else None
        else:
            selected = control.get_selection()
            if not isinstance(selected, list):
                return None
            return any(item.name == value for item in selected)
        return bool(state) if state in (0, 1) else None

    def _stable_readback(self, check):
        def probe():
            self._validate_window()
            return check()

        def pause():
            if self.cancel.wait(.15):
                raise InterruptedError('Computer control stopped.')
        return stable_readback(probe, pause)

    def _click_control(self, observed):
        self._activate()
        self._validate_window()
        control=self._validate_control(observed)
        click_point={}
        if self.native:
            area=control.rectangle()
            if _bounds(area)!=observed.bounds:
                raise ValueError('The control moved after inspection. Inspect again before clicking.')
            x,y=(area.left+area.right)//2,(area.top+area.bottom)//2
            self._assert_point_visible(x,y)
            self._control_at_point(control,x,y)
            click_point={'coords':(x,y),'absolute':True}
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        control.click_input(**click_point)
        self.last_input_method='mouse'

    def _set_checked(self, observed, value):
        from pywinauto.uia_defines import NoPatternInterfaceError

        if value not in ('on', 'off') or observed.role != 'CheckBox':
            raise ValueError('Use on or off for a checkbox.')
        control = observed.wrapper
        try:
            state = control.get_toggle_state()
        except (AttributeError, NoPatternInterfaceError):
            raise ValueError('The observed control does not expose a checkbox state.') from None
        if type(state) is not int or state not in (0, 1):
            raise ValueError('The control has an indeterminate or unavailable checkbox state.')
        expected = int(value == 'on')
        self._validate_window()
        self._validate_control(observed)
        # TogglePattern reverses the current value. Re-read it after the
        # potentially slow identity checks in case the app applied a change.
        delivered = checkbox_change(state, control.get_toggle_state(), expected)
        if delivered:
            if self.cancel.is_set():
                raise InterruptedError('Computer control stopped.')
            control.toggle()
            self.last_input_method='uia_toggle'
        def matches():
            actual = self._validate_control(observed).get_toggle_state()
            return actual == expected if type(actual) is int and actual in (0, 1) else None
        try:
            confirmed = self._stable_readback(matches) is True
        except InterruptedError:
            raise
        except Exception:
            confirmed = False  # Disappearance proves neither success nor failure.
        return json.dumps({'requested': value, 'input_delivered': delivered,
                           'changed': delivered and confirmed, 'observed': confirmed,
                           'instruction': 'Inspect the window again before another input.'})

    def _scroll(self, observed, value):
        try:
            direction, amount, count_text = (part.strip().lower() for part in value.split(','))
            count = int(count_text)
        except (AttributeError, TypeError, ValueError):
            raise ValueError('Scroll value must be direction,amount,count, e.g. down,line,3.') from None
        if direction not in ('up', 'down', 'left', 'right') or amount not in ('line', 'page') or not 1 <= count <= 5:
            raise ValueError('Scroll requires up/down/left/right, line/page and count 1 to 5.')
        recipient = observed.wrapper if observed else self.window
        axis = 'vertical' if direction in ('up', 'down') else 'horizontal'
        forward = direction in ('right', 'down')
        position = _scroll_info(recipient)
        if (self.native or position) and axis not in position:
            raise ValueError('This target has no '+axis+' scroll pattern. Inspect with value @scroll and use a listed id.')
        start = current = position.get(axis)
        edge = 100 if forward else 0
        sent = 0
        issue = None
        for _ in range(count):
            if current == edge:
                break
            try:
                self._validate_window()
                if observed:
                    self._validate_control(observed)
                if self.cancel.is_set():
                    raise InterruptedError('Computer control stopped.')
                # The UI Automation pattern operates on this control only. Never
                # redirect a rejected scroll to a parent pane or global wheel.
                recipient.scroll(direction, amount, count=1, retry_interval=0)
                sent += 1
                self.last_input_method = 'uia_scroll'
                if current is None:
                    if self.native:
                        break
                    continue
                # An animated pane can briefly move in the right direction
                # and spring back. Wait for the requested step to settle
                # before sending any further step, including at an edge.
                origin = current
                streak = 0
                for retry in range(6):
                    if retry and self.cancel.wait(.075):
                        raise InterruptedError('Computer control stopped.')
                    self._validate_window()
                    if observed:
                        self._validate_control(observed)
                    previous = current
                    current = _scroll_info(recipient).get(axis)
                    streak = scroll_sample(origin, previous, current, forward, streak)
                    if streak not in (0, 1, 2):
                        break
                if streak != 3:
                    issue = 'Requested movement was not confirmed. Inspect before another scroll.'
                    break
            except InterruptedError:
                raise
            except Exception:
                if not sent or start is None:
                    raise
                current = None
                issue = 'The target changed after a scroll step. Inspect the intended pane before continuing.'
                break
        # A provider can complete the final request or readback after Stop.
        # There may be no next step to observe cancellation.
        if self.cancel.is_set():
            raise InterruptedError('Computer control stopped. Input may already have occurred.')
        moved = current != start if current is not None and start is not None else None
        receipt = {'input_delivered': bool(sent), 'direction': direction, 'steps_sent': sent,
                   'scrolled': moved, 'before_percent': start, 'after_percent': current,
                   'at_edge': current == edge if current is not None else None,
                   'observed': moved is True and issue is None}
        if current == edge and not issue:
            receipt['next'] = 'Reached the requested edge. Do not repeat this scroll.'
        elif issue or moved is None:
            receipt['next'] = issue or 'The provider did not report a position. Check window_after before continuing.'
        return json.dumps(receipt)

    def _select(self, observed, value):
        control = observed.wrapper
        if observed.role in _ITEM_ROLES:
            if value and value != observed.name:
                raise ValueError('For an item or radio button, select its exact id and omit the value.')
            item = control
        elif not self.native:
            control.select(value)
            self.last_input_method = 'uia_selection'
            return
        else:
            # pywinauto ComboBox.select() can retry with physical clicks. Resolve
            # exactly one descendant and use only its SelectionItem pattern.
            if observed.role not in ('ComboBox', 'List', 'Tree', 'Tab') or not value:
                raise ValueError('Use a list or combo with an exact option label, or select an observed item id.')
            matches = []
            for index, child in enumerate(islice(control.iter_descendants(), _MAX_SCANNED_CONTROLS + 1)):
                if self.cancel.is_set():
                    raise InterruptedError('Computer control stopped.')
                if index >= _MAX_SCANNED_CONTROLS:
                    raise ValueError('Too many options to establish a unique match. Inspect and use the item id.')
                info = child.element_info
                if info.control_type in _ITEM_ROLES and not info.element.CurrentIsPassword and _label(child) == value:
                    matches.append(child)
            if len(matches) != 1:
                raise ValueError('No unique option was available. Inspect the expanded list and use the intended item id.')
            item = matches[0]
            self._validate_window()
            self._validate_control(observed)
            if (item.top_level_parent().handle != self.window_handle or not item.is_enabled()
                    or item.element_info.element.CurrentIsPassword or _label(item) != value):
                raise ValueError('The option changed or is unavailable. Inspect the list again.')
        if self.cancel.is_set():
            raise InterruptedError('Computer control stopped.')
        if self.native:
            item.iface_selection_item.Select()
        else:
            item.select()
        self.last_input_method = 'uia_selection'

    def _check_point_target(self, x, y, previous):
        """Compare the intended area, even if the top-level window never moved."""
        if self.native:
            left, top = self.window_bounds[:2]
            self._assert_point_visible(left+x, top+y)
            info = self.desktop.from_point(left+x, top+y).element_info
            for _ in range(32):
                if info is None or info.element.CurrentIsPassword or not info.enabled:
                    raise ValueError('The point is unavailable, disabled or protected. Use a visible control instead.')
                if info.handle == self.window_handle:
                    break
                info = info.parent
            else:
                raise ValueError('Cannot confirm the point belongs to the inspected window. Inspect it again.')
        if previous is None:
            raise ValueError('Take a fresh screenshot before clicking.')
        # Recheck only this small area; animations elsewhere must not cause
        # repeated captures. No second screenshot is saved or sent to the model.
        w, h = previous.size
        region = (max(x-18, 0), max(y-18, 0), min(x+19, w), min(y+19, h))
        current = self.window.capture_as_image()
        if (current is None or current.size != previous.size or
                current.crop(region).tobytes() != previous.crop(region).tobytes()):
            raise ValueError('The content at this point changed. No click sent. Inspect and take a fresh screenshot.')

    def _check_keyboard_focus(self):
        """Do not let a newly focused control consume a key meant for another field."""
        from pywinauto.uia_defines import IUIA
        import win32gui
        if win32gui.GetForegroundWindow() != self.window_handle:
            raise ValueError('The window lost focus. Inspect again before sending keys.')
        if not self.focused_identity:
            raise ValueError('Keyboard focus was not identified during inspection. Inspect and focus a control first.')
        focused = IUIA().iuia.GetFocusedElement()
        if not focused or focused.CurrentIsPassword:
            raise ValueError('No confirmed, non-password control has focus. Inspect and focus a control first.')
        if tuple(focused.GetRuntimeId()) != self.focused_identity:
            raise ValueError('Keyboard focus moved after inspection. No key sent. Inspect the window again.')

    def _wait_for(self, target, value, *, stable=False):
        expected = str(value).strip()
        if not self.window or not expected:
            raise ValueError('Inspect the target window first and provide the expected control text.')
        handle = str(self.window_handle)
        if target and str(target).strip() not in (handle, self.window_titles.get(handle)):
            raise ValueError('Use the currently inspected window for a result check.')
        deadline = time.monotonic() + 6
        previous = None
        identity = self.window_identity
        confirmed = truncated = False
        try:
            while time.monotonic() < deadline:
                if self.cancel.is_set():
                    raise InterruptedError('Computer control stopped.')
                snapshot = self._inspect(handle, expected, wait_until=deadline)
                if self.cancel.is_set():
                    raise InterruptedError('Computer control stopped.')
                if identity is not None and self.window_identity != identity:
                    self.window = None
                    raise ValueError('The inspected window was replaced during the wait. List windows again.')
                truncated = snapshot['scan_truncated']
                # A UIA call can block beyond the budget. Its late result
                # must never confirm a submission or leave an actionable ID.
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                matches = snapshot['controls']
                accept = bool(matches)
                if stable:
                    # Distinct controls can briefly expose the same text during
                    # a page change. Compare the element, not a snapshot ID.
                    control = self.controls.get(matches[0]['id']) if len(matches)==1 else None
                    current = None
                    if control:
                        current = (handle, self.window_identity, control.role,
                                   control.runtime_id, control.automation_id,
                                   None if control.runtime_id else control.bounds)
                    outcome = receipt_sample(previous, current, len(matches), truncated)
                    previous = current if outcome == 1 else None
                    accept = outcome == 2
                    if self.cancel.is_set():
                        raise InterruptedError('Computer control stopped.')
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                if accept:
                    result = json.dumps({'observed':True,'handle':handle,'expected':expected,'controls':matches,
                                         **({'stable':True} if stable else {}),
                                         **({'scan_truncated':True} if truncated else {})})
                    confirmed = True
                    return result
                if self.cancel.wait(min(.2, remaining)):
                    raise InterruptedError('Computer control stopped.')
            return json.dumps({'observed':False,'handle':handle,'expected':expected,
                               'scan_truncated':truncated,
                               'next':'Wait again or inspect the window before sending any input.'})
        finally:
            if not confirmed:
                # Polling refreshes a filtered snapshot internally. Never let a
                # failed poll make an unconfirmed submission actionable again.
                self._forget_snapshot()

    def _inspect(self, target, value, *, wait_until=None):
        """Refresh the selected window, using exact labels for bounded result waits."""
        self._forget_snapshot()
        selector=str(target).strip()
        title_match=False
        if not selector and self.window is not None:
            selector=str(self.window_handle)
        if selector not in self.handles:
            ids=[key for key,title in self.window_titles.items() if selector and title.casefold()==selector.casefold()]
            if len(ids)>1:
                raise ValueError('This window title is ambiguous. Inspect its returned handle.')
            if not ids:
                raise ValueError('List windows first, then inspect a returned handle or exact title.')
            selector=ids[0];title_match=True
        handle=int(selector)
        if self.native and self._process(handle)!=self.window_processes.get(handle):
            raise ValueError('The listed window changed ownership. List windows again.')
        self.window=self.desktop.window(handle=handle).wrapper_object()
        if self.window.handle != handle or not self.window.is_visible() or not self.window.is_enabled():
            self.window=None
            raise ValueError('The listed window is now hidden, disabled or replaced. List windows again.')
        self.window_handle=handle
        self.window_title=self._title()
        if title_match and self.window_title[:200]!=self.window_titles[selector]:
            self.window=None
            raise ValueError('The listed window title changed. List windows again.')
        self.window_identity=_runtime_id(self.window.element_info)
        self.window_bounds=_bounds(self.window.rectangle())
        self.focused_identity=None
        entries=[];snapshot=uuid.uuid4().hex[:12]
        controls={}
        query=str(value).strip().casefold()
        self.filtered=bool(query)
        exact = wait_until is not None
        scroll_only = not exact and query == '@scroll'
        window_scroll=_scroll_info(self.window)
        items=self.window.iter_descendants() if self.native else self.window.descendants()
        deadline = wait_until if exact else time.monotonic() + 8
        truncated=False
        for index,control in enumerate(islice(items,_MAX_SCANNED_CONTROLS+1)):
            if index>=_MAX_SCANNED_CONTROLS or time.monotonic()>=deadline or len(entries)>=_MAX_CONTROLS:
                truncated=True
                break
            if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
            try:
                info=control.element_info
                if info.element.CurrentIsPassword:continue
                role=info.control_type
                name=_label(control)
                # Filter before the row limit. A page of "Already..." rows
                # must not hide a later exact "Ready" result. A wait treats
                # even the @scroll query as literal visible text.
                if exact:
                    if name.casefold() != query:
                        continue
                elif query and not scroll_only and query not in name.casefold() and query not in role.casefold():
                    continue
                if not control.is_visible():continue
                scroll=_scroll_info(control) if role in _SCROLL_ROLES or scroll_only else {}
                if scroll_only and not scroll:continue
                key=f'{snapshot}:{len(entries)}'
                bounds=_bounds(control.rectangle())
                aid=getattr(info,'automation_id',None)
                observed=ObservedControl(control,name,role,_runtime_id(info),bounds,aid if isinstance(aid,str) else '')
                entry = {'id': key, 'name': name[:300], 'type': observed.role,
                         'enabled': bool(control.is_enabled()), 'bounds': list(bounds)}
                if scroll:
                    entry['scroll_percent']=scroll
                try:
                    if info.element.CurrentHasKeyboardFocus == 1:
                        entry['focused'] = True
                        self.focused_identity = observed.runtime_id
                except Exception:
                    pass
                if observed.role == 'CheckBox':
                    try:
                        state = control.get_toggle_state()
                        if type(state) is int and state in (0, 1, 2):
                            entry['checked'] = ('off', 'on', 'mixed')[state]
                    except Exception:
                        pass  # A visible checkbox can lack the Toggle pattern.
                if observed.role in _ITEM_ROLES:
                    try:
                        state=control.is_selected()
                        if state in (0,1):
                            entry['selected']=bool(state)
                    except Exception:
                        pass
                entries.append(entry)
                controls[key] = observed
            except Exception:
                truncated=True
                continue
        self._validate_window()
        self.controls=controls
        self.scan_truncated=truncated
        self.observed=time.monotonic()
        targeting = ('Scan incomplete. Use a control id or inspect with a narrower filter.' if truncated else
                     'Use a control id or unique exact name from this snapshot.')
        return {
            'title': self.window_title[:300], 'handle': str(self.window_handle),
            'window_bounds': list(self.window_bounds), 'controls': entries,
            'scan_truncated': truncated, **({'scroll_percent': window_scroll} if window_scroll else {}),
            'instruction': targeting + ' Input spends it. Inspect again with no target to refresh this window. '
                                       'Point clicks require a fresh screenshot.',
        }

    def execute(self, action, target='', value=''):
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        self.connect()
        if action=='windows':
            self.window=None
            self._forget_snapshot()
            self.handles.clear()
            self.window_titles.clear()
            windows=self._windows()
            if self.cancel.is_set():
                self.window_processes.clear()
                raise InterruptedError('Computer control stopped.')
            self.handles={w['handle'] for w in windows}
            self.window_titles={w['handle']:w['title'] for w in windows}
            return json.dumps(windows)
        if action=='find_window':
            query=str(target).strip().casefold()
            if not query:
                raise ValueError('Give part or all of the window title.')
            windows=json.loads(self.execute('windows'))
            matches=[row for row in windows if query in row['title'].casefold()]
            if len(matches)!=1:
                return json.dumps({'observed':False,'matches':matches[:12],'count':len(matches),
                                   'next':'Inspect a specific handle.' if matches else 'List windows to check the title.'})
            match=matches[0]
            result=json.loads(self.execute('inspect',match['handle'],value))
            if result['title'][:200]!=match['title'] or result['handle']!=match['handle']:
                self.window=None
                self.controls={}
                raise ValueError('The window changed during the search. Find it again.')
            return json.dumps({'observed':True,**result})
        if action=='inspect':
            return json.dumps(self._inspect(target, value))
        if action == 'wait_for':
            return self._wait_for(target, value)
        if action=='wait':
            seconds=float(value or '1')
            if not 0 <= seconds <= 10:raise ValueError('Computer wait must be between 0 and 10 seconds.')
            if self.cancel.wait(seconds):raise InterruptedError('Computer control stopped.')
            return f'Waited {seconds:g} seconds. Inspect the window again.'
        if not self.window or not self.observed or time.monotonic()-self.observed>90:
            raise ValueError('Inspect the target window first; observations expire after 90 seconds or one input.')
        rect=self._validate_window()
        if action=='verify_text':
            observed=self._control_for_target(target, recheck_name=True)
            control=self._validate_control(observed)
            if observed.role not in ('Edit','Document','Text') or not isinstance(value,str) or len(value)>4000:
                raise ValueError('Verify up to 4000 characters on a text, edit or document control.')
            if observed.role == 'Text':
                actual = _label(control)
            else:
                # A CRLF pair consumes two code points. Avoid verifying a
                # truncated prefix as if it were the entire control.
                try:
                    actual=control.iface_text.DocumentRange.GetText(8001)
                except Exception:
                    try:
                        actual=control.get_value()
                    except Exception as exc:
                        raise ValueError('This control does not expose a readable text value.') from exc
            self._validate_window()
            self._validate_control(observed)
            if not isinstance(actual,str):
                raise ValueError('The text could not be verified.')
            # The current contents may be private. Return only the comparison.
            return json.dumps({'observed':actual.replace('\r\n','\n')==value.replace('\r\n','\n')})
        if action=='screenshot':
            # A failed recapture must never leave an older image actionable.
            self.pixel_observed=0;self.pixel_bounds=None;self.pixel_size=None;self.pixel_image=None
            if self.native:self._activate()
            rect=self._validate_window()
            bounds=(rect.left,rect.top,rect.right,rect.bottom)
            if bounds!=self.window_bounds:
                raise ValueError('The window moved or resized after inspection. Inspect again before taking a point-click screenshot.')
            folder=self.project/'.talktoai-code/screenshots';folder.mkdir(parents=True,exist_ok=True)
            path=folder/('computer-'+uuid.uuid4().hex+'.png')
            captured_at=time.monotonic()
            image=self.window.capture_as_image()
            if image is None:
                raise RuntimeError('The window image is unavailable. Restore the target window and inspect again.')
            self._validate_window()
            if image.size != (rect.width(),rect.height()):
                raise ValueError('Screenshot dimensions changed during capture. Inspect the window and capture again.')
            size=preview_size(*image.size)
            # A slow capture or PNG write cannot extend the 30 s click window.
            if time.monotonic()-captured_at >= 30:
                raise ValueError('Screenshot took too long. Take a fresh screenshot before clicking.')
            image.save(path)
            self._validate_window()
            if time.monotonic()-captured_at >= 30:
                raise ValueError('Screenshot took too long. Take a fresh screenshot before clicking.')
            self.pixel_observed=captured_at;self.pixel_bounds=bounds;self.pixel_size=size
            self.pixel_image=image
            return json.dumps({'artifact':str(path),'type':'image','window_bounds':list(bounds),
                               'coordinate_system':'window-relative x,y','title':self.window_title[:200],
                               'preview_size':size,'original_size':image.size,
                               'note':'Use zero-based x,y in the attached preview. PC Pilot scales to the original automatically. Coordinates expire in 30 seconds or on a window move.'})
        if action not in ('click','fill','select','set_checked','focus','activate','key','scroll','click_point'):raise ValueError('Unknown computer action.')
        targets_control=action in ('click','fill','select','set_checked','focus') or (action=='scroll' and target)
        observed=self._control_for_target(target, recheck_name=True) if targets_control else None
        control=self._validate_control(observed) if observed else None
        self.observed=0
        previous_image=self.pixel_image
        self.pixel_image=None
        self.last_input_method=None
        self._validate_window()
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        if action=='click':
            if self.pending_activation == (observed.role, observed.name):
                raise ValueError('The last click is unconfirmed. No second input sent. Use wait_for or inspect the intended window first.')
            # Invoke the observed accessibility control directly when supported.
            # This avoids DPI/occlusion problems with physical coordinates.
            from pywinauto.uia_defines import NoPatternInterfaceError
            invoke=getattr(control,'invoke',None)
            if callable(invoke):
                try:
                    invoke()
                    self.last_input_method='uia_invoke'
                except NoPatternInterfaceError:
                    self._click_control(observed)
            else:
                self._click_control(observed)
        elif action=='fill':
            if self.native:
                if observed.role not in ('Edit', 'Document') or not isinstance(value, str):
                    raise ValueError('Fill requires an editable text or document control.')
                try:
                    pattern = control.iface_value
                except Exception as exc:
                    raise ValueError('The field has no accessible text setter. Inspect a different field.') from exc
                if pattern.CurrentIsReadOnly:
                    raise ValueError('The observed field is read-only.')
                self._validate_control(observed)
                self._validate_window()
                # The wrapper can log submitted text. Call ValuePattern directly.
                pattern.SetValue(value)
            else:
                control.set_edit_text(value)
            self.last_input_method='uia_value'
        elif action=='select':
            self._select(observed, value)
        elif action=='set_checked':return self._set_checked(observed, value)
        elif action=='focus':
            control.set_focus()
            self.last_input_method='uia_focus'
        elif action=='activate':self._activate()
        elif action=='key':
            keys={'enter':'{ENTER}','escape':'{ESC}','tab':'{TAB}','up':'{UP}','down':'{DOWN}',
                  'left':'{LEFT}','right':'{RIGHT}','home':'{HOME}','end':'{END}',
                  'pageup':'{PGUP}','pagedown':'{PGDN}','shift+tab':'+{TAB}',
                  'ctrl+f':'^f','ctrl+tab':'^{TAB}','ctrl+shift+tab':'^+{TAB}',
                  'alt+left':'%{LEFT}','ctrl+home':'^{HOME}','ctrl+end':'^{END}',
                  'ctrl+s':'^s','ctrl+a':'^a','ctrl+z':'^z','f5':'{F5}'}
            if value.lower() not in keys:raise ValueError('Supported keys: '+', '.join(keys))
            if value.lower()=='enter' and self.pending_activation:
                raise ValueError('The last click is unconfirmed. No second input sent. Check the result before pressing Enter.')
            if self.native:
                self._activate()
                self._validate_window()
                self._check_keyboard_focus()
                if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
            self.window.type_keys(keys[value.lower()],set_foreground=not self.native)
            self.last_input_method='keyboard'
        elif action=='scroll':
            return self._scroll(observed, value)
        else:
            if not self.pixel_observed or time.monotonic()-self.pixel_observed>30:
                raise ValueError('Take a fresh screenshot of the inspected window before a point click.')
            rect=self.window.rectangle()
            bounds=(rect.left,rect.top,rect.right,rect.bottom)
            if bounds!=self.pixel_bounds or bounds!=self.window_bounds:
                raise ValueError('The window moved or resized since the screenshot. Inspect and screenshot again.')
            try:
                if not isinstance(value,str):raise ValueError
                parts=value.split(',')
                if len(parts)!=2:raise ValueError
                x,y=(int(part.strip()) for part in parts)
            except (TypeError,ValueError):
                raise ValueError('Point coordinates must be window-relative integer x,y from the latest screenshot.') from None
            width,height=self.pixel_size
            if not (0<=x<width and 0<=y<height):
                raise ValueError(f'Point must be inside the attached {width} by {height} preview.')
            from zchip_math import map_pixel
            x,y=map_pixel(x,width,rect.width()),map_pixel(y,height,rect.height())
            if not (0<=x<rect.width() and 0<=y<rect.height()):
                raise ValueError('Point mapping failed. Inspect and capture the window again.')
            if self.pending_activation:
                for item in self.controls.values():
                    left, top, right, bottom = item.bounds
                    if (self.pending_activation == (item.role, item.name)
                            and left <= rect.left+x < right and top <= rect.top+y < bottom):
                        raise ValueError('The last click is unconfirmed. No second input sent. Inspect the result first.')
            self._check_point_target(x, y, previous_image)
            self._validate_window()
            if self.native:self._assert_point_visible(rect.left+x,rect.top+y)
            if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
            if self.native:self.window.click_input(coords=(rect.left+x,rect.top+y),absolute=True)
            else:self.window.click_input(coords=(x,y))
            self.last_input_method='mouse'
        return 'Input delivered. Inspect the window again to verify the result; input delivery alone does not establish success.'


def _input_receipt(engine):
    """Report how input was delivered separately from the following verification."""
    report = {'input_delivered': True}
    method = getattr(engine, 'last_input_method', None)
    if isinstance(method, str):
        report['input_method'] = method
    return report


def _observed_action(engine, action, target, value):
    if action=='click_and_wait':
        expected=str(value or '').strip()
        if not 1<=len(expected)<=250:
            raise ValueError('Provide the expected visible control text before clicking.')
        if any(c.name.casefold()==expected.casefold() for c in engine.controls.values()):
            raise ValueError('The expected result was already visible. No click sent. Choose a distinct result.')
        if next(engine._visible_matches(expected), None) is not None:
            raise ValueError('The expected result was already visible. No click sent. Choose a distinct result.')
        handle=str(engine.window_handle)
        # Other adapters may support UIA result waits without a Win32 owner graph.
        probe = getattr(engine, '_owned_windows', None)
        baseline = probe(int(handle)) if probe else None
        engine.execute('click',target,'')
        report={**_input_receipt(engine),'observed':False,'expected':expected,'handle':handle}
        try:
            report.update(json.loads(engine._wait_for(handle,expected,stable=True)))
        except InterruptedError:
            raise
        except Exception as exc:
            report['observation_error']=str(exc)[:240]
        if not report['observed']:
            report['next']='Click already sent. Inspect the window or list windows for a new dialog. Do not repeat the click.'
            dialog = engine._pending_dialog(int(handle), baseline) if baseline is not None else None
            if dialog:
                engine._forget_snapshot()
                report.pop('observation_error', None)
                report['pending_dialog'] = dialog
                report['next'] = ('Click already sent. List windows and inspect the new dialog before deciding '
                                  'what to do. Do not repeat the click or assume success.')
        return json.dumps(report)
    # Match the same UI Automation element across snapshots, never a similar name.
    verdict = {'fill':'text_verified', 'select':'selection_verified', 'focus':'focus_verified'}.get(action)
    identity = engine._control_for_target(target).runtime_id if verdict else None
    before = None
    clicked = engine._control_for_target(target) if action == 'click' else None
    pending = engine.pending_activation
    if action in ('click', 'click_point', 'key', 'scroll') and not engine.filtered and not engine.scan_truncated:
        before = {(item.role, item.name) for item in engine.controls.values()}
    result = engine.execute(action, target, value)
    if action not in INPUT_ACTIONS:
        return result
    report = _input_receipt(engine)
    if verdict:
        report[verdict] = None
    if action in ('set_checked','scroll'):
        report.update(json.loads(result))
    try:
        report['window_after'] = json.loads(engine.execute('inspect'))
        if before is not None:
            after = report['window_after']
            for row in after['controls']:
                item = engine.controls[row['id']]
                if item.name and (item.role, item.name) not in before:
                    row['appeared'] = True
            if not after['scan_truncated']:
                report['labels_changed'] = before != {(item.role, item.name) for item in engine.controls.values()}
                if not report['labels_changed'] and action in ('click','click_point'):
                    report['next'] = 'Input sent, no label change detected. Check for a dialog or wait_for. Do not repeat the click.'
        # An unrelated timer can change a label or shift the button. Neither
        # change acknowledges a submission. Auto-inspection after navigation
        # or scrolling also cannot substitute for an explicit result check.
        if clicked and clicked.role in ('Button','Hyperlink','MenuItem'):
            engine.pending_activation = (clicked.role, clicked.name)
            report.setdefault('next','Click delivered. Check for a dialog or wait_for. Do not repeat the click.')
        if verdict and identity:
            ids = [key for key,item in engine.controls.items() if item.runtime_id == identity]
            if len(ids) == 1:
                if action == 'fill':
                    state = engine._stable_readback(
                        lambda: json.loads(engine.execute('verify_text', ids[0], value))['observed'])
                    report['text_verified'] = state
                    report['observed'] = state is True
                else:
                    state = engine._stable_readback(
                        lambda: engine._verify_choice(engine.controls[ids[0]], action, value))
                    report[verdict] = state
                    if state is not None:
                        report['observed'] = state
    except InterruptedError:
        raise
    except Exception as exc:
        # COM providers can disappear after a successful input. Preserve the receipt.
        report['observation_error'] = str(exc)[:240]
        report['next'] = 'List windows and inspect the active window. Do not blindly repeat input.'
    if verdict and report[verdict] is not True:
        report['next'] = 'Inspect the control before any further action. Do not blindly repeat input.'
    if pending and not engine.pending_activation:
        # A failed field edit or an already-correct checkbox has not changed
        # the submitted data. Its automatic snapshot cannot authorize a replay.
        changed = (action in ('fill', 'select', 'set_checked') and report.get('input_delivered')
                   and report.get('observed') is True)
        if not changed:
            engine.pending_activation = pending
    return json.dumps(report)


def _worker(pipe, project):
    import threading
    if os.name=='nt':
        import ctypes
        # The worker's geometry and captures must share the same pixel coordinate space.
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    engine=ComputerTools(project,threading.Event())
    try:
        while True:
            args=pipe.recv()
            if args is None:break
            try:pipe.send((True,_observed_action(engine,*args)))
            except Exception as exc:pipe.send((False,f'{type(exc).__name__}: {exc}'))
    except EOFError:pass
    finally:pipe.close()


class ComputerSession:
    """Isolate potentially hung UI Automation providers from the app and Stop."""
    def __init__(self, project, cancel):
        self.project=project
        self.cancel=cancel
        self.pipe=None
        self.process=None

    def _start(self):
        import multiprocessing
        context=multiprocessing.get_context('spawn')
        self.pipe,child=context.Pipe()
        self.process=context.Process(target=_worker,args=(child,str(self.project)),daemon=True)
        try:
            self.process.start()
            if os.name=='nt':
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(self.process.pid)
        except Exception:
            self.close()
            raise
        finally:
            child.close()

    def _reply_budget(self, deadline):
        # A ready pipe can still contain an expired response. Reject it and
        # retire the worker so its old observation cannot authorize more input.
        if self.cancel.is_set():
            self.close()
            raise InterruptedError('Computer control stopped. Input may already have occurred.')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self.close()
            raise RuntimeError(f'Windows accessibility exceeded {_CALL_TIMEOUT:g} seconds. '
                               'List windows and inspect the target again before retrying. '
                               'Input may already have occurred.')
        return remaining

    def execute(self, action, target='', value=''):
        if self.cancel.is_set():self.close();raise InterruptedError('Computer control stopped.')
        if not self.process or not self.process.is_alive():
            self.close()
            if action not in ('windows','find_window'):raise RuntimeError('The computer worker ended. List windows again before taking any action.')
            self._start()
        if self.cancel.is_set():  # May have changed during startup or is_alive().
            self.close()
            raise InterruptedError('Computer control stopped before dispatch.')
        deadline = time.monotonic() + _CALL_TIMEOUT
        try:
            self.pipe.send((action, target, value))
            remaining = self._reply_budget(deadline)
            while True:
                ready = self.pipe.poll(min(.1, remaining))
                remaining = self._reply_budget(deadline)
                if ready:
                    ok, result = self.pipe.recv()
                    self._reply_budget(deadline)
                    break
        except (EOFError, OSError) as exc:
            if isinstance(exc,InterruptedError):raise
            self.close()
            raise RuntimeError('The computer worker exited. List windows and inspect the target again before retrying; input may already have occurred.') from exc
        if not ok:raise RuntimeError(result)
        return result

    def close(self):
        if self.pipe:
            self.pipe.close()
            self.pipe=None
        if self.process and self.process.pid is not None:
            if self.process.is_alive():self.process.terminate()
            self.process.join(timeout=2)
        self.process=None
