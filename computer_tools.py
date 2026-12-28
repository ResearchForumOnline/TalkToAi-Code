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


_MAX_CONTROLS = 250
_MAX_SCANNED_CONTROLS = 1200
_CALL_TIMEOUT = 20
INPUT_ACTIONS = frozenset({'click', 'click_point', 'click_and_wait', 'fill', 'select',
                           'set_checked', 'focus', 'activate', 'key', 'scroll'})
_ITEM_ROLES = frozenset({'RadioButton', 'ListItem', 'TabItem', 'TreeItem'})


def preview_size(width, height):
    """Actual pixel grid supplied to the model, shared with the JPEG encoder."""
    if width <= 0 or height <= 0:
        raise ValueError('A screenshot must have positive dimensions.')
    if width <= 1280 and height <= 720:
        return width, height
    if width * 720 >= height * 1280:
        return 1280, max(1, round(height * 1280 / width))
    return max(1, round(width * 720 / height)), 720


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
        return raw[:limit]
    field = next((key for key in ('controls', 'windows', 'matches') if isinstance(view.get(key), list)), None)
    if not field:
        return raw[:limit]
    rows = view.pop(field)
    if (not all(isinstance(row, dict) and isinstance(row.get('type', ''), str) for row in rows)
            or not isinstance(view.get('omitted', 0), int) or not isinstance(view.get('title', ''), str)):
        return raw[:limit]
    if field == 'controls':
        # Prioritize active and interactive controls over layout containers.
        roles = {'Button','Edit','CheckBox','ComboBox','RadioButton','TabItem','MenuItem','Hyperlink'}
        rows.sort(key=lambda row: (not row.get('focused'), not row.get('enabled'),
                                   row.get('type') not in roles, not row.get('name')))
        view['instruction'] = 'Use listed IDs. Inspect with a name or type filter for more controls.'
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
        summary = {k:report[k] for k in ('input_delivered','observed','text_verified') if k in report}
        summary['next'] = 'Result too long. Inspect with a specific filter before any more input.'
        return encode(summary)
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


@dataclass
class ObservedControl:
    wrapper: object
    name: str
    role: str
    runtime_id: tuple | None
    bounds: tuple


class ComputerTools:
    def __init__(self, project, cancel, desktop=None):
        self.project=Path(project);self.cancel=cancel;self.desktop=desktop
        self.window=None;self.controls={};self.observed=0;self.handles=set()
        self.scan_truncated=False
        self.window_bounds=None;self.pixel_observed=0;self.pixel_bounds=None;self.pixel_size=None
        self.window_handle=None;self.window_identity=None
        self.native=desktop is None
        self.window_processes={}
        self.window_titles={}
        self.last_input_method=None

    def _validate_window(self):
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        if (not self.window or not self.window.is_visible() or not self.window.is_enabled()
                or self.window.handle != self.window_handle):
            raise ValueError('The observed window is now hidden, disabled or replaced. List windows and inspect again.')
        if self.native and self._process(self.window_handle)!=self.window_processes.get(self.window_handle):
            raise ValueError('The observed window is owned by a different process. List windows and inspect again.')
        if self.window_identity is not None and _runtime_id(self.window.element_info) != self.window_identity:
            raise ValueError('The observed window was replaced. List windows and inspect again.')
        rect=self.window.rectangle()
        if (rect.left,rect.top,rect.right,rect.bottom)!=self.window_bounds:
            raise ValueError('The window moved or resized after inspection. Inspect again before acting.')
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
        self.window.set_focus()
        if self.native:
            import pywintypes
            import win32gui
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

    def _control_for_target(self, target):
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
        return matches[0]

    def _validate_control(self, observed):
        control=observed.wrapper
        if not control.is_visible() or not control.is_enabled():
            raise ValueError('The observed control is now hidden or disabled. Inspect again before acting.')
        info=control.element_info
        if info.element.CurrentIsPassword:
            raise ValueError('The observed control is now a password field. Inspect again before acting.')
        if (observed.runtime_id is not None and _runtime_id(info)!=observed.runtime_id
                or observed.name!=control.window_text()[:300] or observed.role!=info.control_type):
            raise ValueError('The observed control changed identity, name or role. Inspect again before acting.')
        return control

    def _control_at_point(self, control, x, y):
        candidate=self.desktop.from_point(x,y).element_info
        for _ in range(24):
            if candidate is None:break
            if candidate==control.element_info:return
            candidate=candidate.parent
        raise ValueError('The observed control is covered at its click point. Inspect again or choose a visible control.')

    def _check_before_click(self, expected):
        """A filtered or stale snapshot cannot establish that a result is new."""
        self._validate_window()
        items = self.window.iter_descendants() if self.native else self.window.descendants()
        deadline = time.monotonic() + 3
        for index, control in enumerate(islice(items, _MAX_SCANNED_CONTROLS + 1)):
            if self.cancel.is_set():
                raise InterruptedError('Computer control stopped.')
            if index >= _MAX_SCANNED_CONTROLS or time.monotonic() >= deadline:
                raise ValueError('Could not inspect the whole window before clicking. No click sent.')
            try:
                if control.element_info.element.CurrentIsPassword or not control.is_visible():
                    continue
                present = control.window_text().casefold() == expected.casefold()
            except Exception as exc:
                raise ValueError('Controls changed during the result check. No click sent. Inspect again.') from exc
            if present:
                raise ValueError('The expected result was already visible. No click sent. Choose a distinct result.')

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

        if value not in ('on', 'off'):
            raise ValueError('Use on or off for a checkbox.')
        control = observed.wrapper
        try:
            state = control.get_toggle_state()
        except (AttributeError, NoPatternInterfaceError):
            raise ValueError('The observed control does not expose a checkbox state.') from None
        if type(state) is not int or state not in (0, 1):
            raise ValueError('The control has an indeterminate or unavailable checkbox state.')
        expected = int(value == 'on')
        changed = state != expected
        if changed:
            if self.cancel.is_set():
                raise InterruptedError('Computer control stopped.')
            control.toggle()
            self.last_input_method='uia_toggle'
            self._validate_control(observed)
            state = control.get_toggle_state()
        return json.dumps({'requested': value, 'changed': changed, 'observed': state == expected,
                           'instruction': 'Inspect the window again before another input.'})

    def execute(self, action, target='', value=''):
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        self.connect()
        if action=='windows':
            self.window=None;self.controls={};self.observed=0
            self.window_bounds=None;self.pixel_observed=0;self.pixel_bounds=None
            self.handles.clear()
            self.window_titles.clear()
            windows=self._windows()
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
            self.observed=0;self.controls={}
            self.window_bounds=None;self.pixel_observed=0;self.pixel_bounds=None
            handle=int(selector)
            if self.native and self._process(handle)!=self.window_processes.get(handle):
                raise ValueError('The listed window changed ownership. List windows again.')
            self.window=self.desktop.window(handle=handle).wrapper_object()
            if not self.window.is_visible() or not self.window.is_enabled():
                self.window=None
                raise ValueError('The listed window is now hidden or disabled. List windows again.')
            if title_match and self.window.window_text()[:200]!=self.window_titles[selector]:
                self.window=None
                raise ValueError('The listed window title changed. List windows again.')
            self.window_handle=self.window.handle
            self.window_identity=_runtime_id(self.window.element_info)
            entries=[];snapshot=uuid.uuid4().hex[:12]
            query=str(value).strip().casefold()
            items=self.window.iter_descendants() if self.native else self.window.descendants()
            deadline=time.monotonic()+8
            truncated=False
            for index,control in enumerate(islice(items,_MAX_SCANNED_CONTROLS+1)):
                if index>=_MAX_SCANNED_CONTROLS or time.monotonic()>deadline or len(entries)>=_MAX_CONTROLS:
                    truncated=True
                    break
                if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
                try:
                    info=control.element_info
                    if info.element.CurrentIsPassword:continue
                    name=control.window_text()[:300]
                    if query and query not in name.casefold() and query not in info.control_type.casefold():continue
                    if not control.is_visible():continue
                    key=f'{snapshot}:{len(entries)}'
                    bounds=_bounds(control.rectangle())
                    observed=ObservedControl(control,name,info.control_type,_runtime_id(info),bounds)
                    entry = {'id': key, 'name': name, 'type': observed.role,
                             'enabled': bool(control.is_enabled()), 'bounds': list(bounds)}
                    try:
                        if info.element.CurrentHasKeyboardFocus == 1:
                            entry['focused'] = True
                    except Exception:
                        pass
                    if observed.role == 'CheckBox':
                        try:
                            state = control.get_toggle_state()
                            if type(state) is int and state in (0, 1, 2):
                                entry['checked'] = ('off', 'on', 'mixed')[state]
                        except Exception:
                            pass  # A visible checkbox can lack the Toggle pattern.
                    entries.append(entry)
                    self.controls[key] = observed
                except Exception:
                    truncated=True
                    continue
            self.scan_truncated=truncated
            self.observed=time.monotonic()
            window_rect=self.window.rectangle()
            self.window_bounds=(window_rect.left,window_rect.top,window_rect.right,window_rect.bottom)
            targeting = ('Scan incomplete. Use a control id or inspect with a narrower filter.' if truncated else
                         'Use a control id or unique exact name from this snapshot.')
            return json.dumps({'title':self.window.window_text(),'handle':str(self.window_handle),'window_bounds':list(self.window_bounds),'controls':entries,'scan_truncated':truncated,
                               'instruction':targeting+' Input spends it. Inspect again with no target to refresh this window. Point clicks require a fresh screenshot.'})
        if action == 'wait_for':
            expected = str(value).strip()
            if not self.window or not expected:
                raise ValueError('Inspect the target window first and provide the expected control text.')
            handle = str(self.window_handle)
            if target and str(target).strip() not in (handle, self.window_titles.get(handle)):
                raise ValueError('Use the currently inspected window for a result check.')
            deadline = time.monotonic() + 6
            while True:
                snapshot = json.loads(self.execute('inspect', handle, expected))
                matches = [item for item in snapshot['controls'] if item['name'].casefold() == expected.casefold()]
                if matches:
                    return json.dumps({'observed':True, 'handle':handle, 'expected':expected, 'controls':matches})
                if time.monotonic() >= deadline:
                    return json.dumps({'observed':False, 'handle':handle, 'expected':expected,
                                       'scan_truncated':snapshot['scan_truncated']})
                if self.cancel.wait(.2):
                    raise InterruptedError('Computer control stopped.')
        if action=='wait':
            seconds=float(value or '1')
            if not 0 <= seconds <= 10:raise ValueError('Computer wait must be between 0 and 10 seconds.')
            if self.cancel.wait(seconds):raise InterruptedError('Computer control stopped.')
            return f'Waited {seconds:g} seconds. Inspect the window again.'
        if not self.window or not self.observed or time.monotonic()-self.observed>90:
            raise ValueError('Inspect the target window first; observations expire after 90 seconds or one input.')
        rect=self._validate_window()
        if action=='verify_text':
            observed=self._control_for_target(target)
            control=self._validate_control(observed)
            if observed.role not in ('Edit','Document','Text') or not isinstance(value,str) or len(value)>4000:
                raise ValueError('Verify up to 4000 characters on a text, edit or document control.')
            try:
                actual=control.iface_text.DocumentRange.GetText(4001)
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
            self.pixel_observed=0;self.pixel_bounds=None;self.pixel_size=None
            if self.native:self._activate()
            rect=self._validate_window()
            bounds=(rect.left,rect.top,rect.right,rect.bottom)
            if bounds!=self.window_bounds:
                raise ValueError('The window moved or resized after inspection. Inspect again before taking a point-click screenshot.')
            folder=self.project/'.talktoai-code/screenshots';folder.mkdir(parents=True,exist_ok=True)
            path=folder/('computer-'+uuid.uuid4().hex+'.png')
            image=self.window.capture_as_image()
            if image is None:
                raise RuntimeError('The window image is unavailable. Restore the target window and inspect again.')
            self._validate_window()
            if image.size != (rect.width(),rect.height()):
                raise ValueError('Screenshot dimensions changed during capture. Inspect the window and capture again.')
            size=preview_size(*image.size)
            image.save(path)
            self.pixel_observed=time.monotonic();self.pixel_bounds=bounds;self.pixel_size=size
            return json.dumps({'artifact':str(path),'type':'image','window_bounds':list(bounds),
                               'coordinate_system':'window-relative x,y','title':self.window.window_text()[:200],
                               'preview_size':size,'original_size':image.size,
                               'note':'Use zero-based x,y in the attached preview. PC Pilot scales to the original automatically. Coordinates expire in 30 seconds or on a window move.'})
        if action not in ('click','fill','select','set_checked','focus','activate','key','scroll','click_point'):raise ValueError('Unknown computer action.')
        targets_control=action in ('click','fill','select','set_checked','focus') or (action=='scroll' and target)
        observed=self._control_for_target(target) if targets_control else None
        control=self._validate_control(observed) if observed else None
        self.observed=0
        self.last_input_method=None
        if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
        if action=='click':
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
            control.set_edit_text(value)
            self.last_input_method='uia_value'
        elif action=='select':
            if observed.role in _ITEM_ROLES:
                if value and value!=observed.name:
                    raise ValueError('For an item or radio button, select its exact id and omit the value.')
                control.select()
            else:
                control.select(value)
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
            if self.native:
                self._activate()
                self._validate_window()
            self.window.type_keys(keys[value.lower()],set_foreground=True)
            self.last_input_method='keyboard'
        elif action=='scroll':
            # Use the observed UI Automation scroll pattern, never global mouse wheel input.
            try:
                direction,amount,count_text=(part.strip().lower() for part in value.split(','))
                count=int(count_text)
            except (AttributeError,TypeError,ValueError):
                raise ValueError('Scroll value must be direction,amount,count; e.g. down,line,3.') from None
            if direction not in ('up','down','left','right') or amount not in ('line','page') or not 1<=count<=5:
                raise ValueError('Scroll requires up/down/left/right, line/page and count 1 to 5.')
            recipient=control if control is not None else self.window
            for _ in range(count):
                self._validate_window()
                if observed:
                    self._validate_control(observed)
                elif not recipient.is_visible() or not recipient.is_enabled():
                    raise ValueError('The observed scroll target is now hidden or disabled. Inspect again.')
                if self.cancel.is_set():raise InterruptedError('Computer control stopped.')
                recipient.scroll(direction,amount,count=1,retry_interval=0)
                self.last_input_method='uia_scroll'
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
        engine._check_before_click(expected)
        handle=str(engine.window_handle)
        engine.execute('click',target,'')
        report={**_input_receipt(engine),'observed':False,'expected':expected,'handle':handle}
        try:
            report.update(json.loads(engine.execute('wait_for',handle,expected)))
        except InterruptedError:
            raise
        except Exception as exc:
            report['observation_error']=str(exc)[:240]
        if not report['observed']:
            report['next']='Click already sent. Inspect the window or list windows for a new dialog. Do not repeat the click.'
        return json.dumps(report)
    # Match the same UI Automation element across snapshots, never a similar name.
    verdict = {'fill':'text_verified', 'select':'selection_verified', 'focus':'focus_verified'}.get(action)
    identity = engine._control_for_target(target).runtime_id if verdict else None
    result = engine.execute(action, target, value)
    if action not in INPUT_ACTIONS:
        return result
    report = _input_receipt(engine)
    if verdict:
        report[verdict] = None
    if action == 'set_checked':
        report.update(json.loads(result))
        report['input_delivered'] = report['changed']
    try:
        report['window_after'] = json.loads(engine.execute('inspect'))
        if verdict and identity:
            ids = [key for key,item in engine.controls.items() if item.runtime_id == identity]
            if len(ids) == 1:
                if action == 'fill':
                    check = json.loads(engine.execute('verify_text', ids[0], value))
                    report['text_verified'] = check['observed']
                else:
                    state = engine._verify_choice(engine.controls[ids[0]], action, value)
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

    def execute(self, action, target='', value=''):
        if self.cancel.is_set():self.close();raise InterruptedError('Computer control stopped.')
        if not self.process or not self.process.is_alive():
            self.close()
            if action not in ('windows','find_window'):raise RuntimeError('The computer worker ended. List windows again before taking any action.')
            self._start()
        deadline=time.monotonic()+_CALL_TIMEOUT
        try:
            self.pipe.send((action,target,value))
            while not self.pipe.poll(.1):
                if self.cancel.is_set():
                    self.close()
                    raise InterruptedError('Computer control stopped. Input may already have occurred.')
                if time.monotonic()>deadline:
                    self.close()
                    raise RuntimeError('Windows accessibility exceeded 20 seconds. List windows and inspect the target again before retrying; input may already have occurred.')
            if self.cancel.is_set():
                self.close()
                raise InterruptedError('Computer control stopped. Input may already have occurred.')
            ok,result=self.pipe.recv()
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
