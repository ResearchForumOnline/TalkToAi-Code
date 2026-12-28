"""The small activity bar at the bottom of the window: what the agent is doing right now.

ActivityFeed is plain Python and holds the text. ActivityBar is a thin Qt view
of it, created only by the app window.
"""
from collections import deque
import json
from pathlib import Path
from urllib.parse import urlsplit
import time


_LIMIT = 96


def _short(text, limit=_LIMIT):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _argument(args, *names):
    for name in names:
        value = args.get(name) if isinstance(args, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


_VERBS = {
    'read_file': ('Reading', 'path'), 'read_project_files': ('Reading files', None), 'list_files': ('Listing', 'path'),
    'search_code': ('Searching the code for', 'query', 'pattern'), 'project_info': ('Inspecting the project', None),
    'project_map': ('Mapping the project', None), 'git_changes': ('Checking changes', None),
    'write_file': ('Writing', 'path'), 'write_file_checked': ('Writing', 'path'), 'edit_file': ('Editing', 'path'),
    'run_checks': ('Running the project checks', None), 'start_process': ('Starting', 'command'),
    'poll_process': ('Watching a running command', None), 'build_native': ('Building', 'path'),
    'install_tool': ('Installing', 'name'), 'web_search': ('Searching the web for', 'query'),
    'research': ('Researching', 'query', 'topic'), 'browser': ('Using the browser', 'url', 'action'),
    'computer': ('Operating the desktop', 'action'), 'ask_user': ('Noting a question', None),
    'update_plan': ('Updating the plan', None), 'blender_scene': ('Building the 3D scene', None),
}


_SURFACE_ACTIONS = {
    'open': 'Opening a page', 'search': 'Searching the web', 'new_tab': 'Opening a new tab',
    'tabs': 'Listing browser tabs', 'switch': 'Switching tabs', 'windows': 'Listing windows',
    'inspect': 'Inspecting controls', 'click': 'Clicking a control', 'click_point': 'Clicking an observed point',
    'select': 'Choosing an option', 'fill': 'Filling a field', 'press': 'Pressing a key', 'key': 'Pressing a key',
    'activate': 'Activating a window', 'focus': 'Focusing a control', 'set_checked': 'Setting a checkbox',
    'wait_for': 'Checking the expected result', 'wait': 'Waiting for the window', 'scroll': 'Scrolling',
    'click_and_wait':'Clicking once and checking the result',
    'back': 'Going back', 'forward': 'Going forward', 'reload': 'Reloading the page', 'screenshot': 'Capturing a screenshot',
    'upload_package': 'Uploading the selected package',
}


def surface_observation(tool, action, result, project, *, failed=False):
    """Only return presentation fields. Page bodies and typed values stay out of the card."""
    browser = tool == 'browser'
    surface = 'Browser' if browser else 'Windows desktop'
    report = {'surface': surface, 'action': _SURFACE_ACTIONS.get(action, 'Using ' + surface),
              'detail': 'Action failed. See the run log.' if failed else 'Tool returned.'}
    if failed:
        return report
    try:
        data = json.loads(result)
    except (TypeError, ValueError):
        return report
    if isinstance(data, list):
        if action == 'windows':
            report['detail'] = f'{len(data)} windows listed'
        return report
    if not isinstance(data, dict):
        return report
    after = data.get('window_after')
    view = after if isinstance(after, dict) else data
    app = _short(view.get('browser') or surface, 40)
    try:
        host = urlsplit(str(view.get('url', ''))).hostname or ''
    except ValueError:
        host = ''
    title = _short(view.get('title') or host, 72)
    report['surface'] = app + (' · ' + title if title else '')
    if 'page' in view and browser:
        report.update(page_observed=True, detail='Page observed' + (' · ' + host if host else ''))
    elif isinstance(view.get('controls'), list):
        count = len(view['controls'])
        noun = 'control' if count == 1 else 'controls'
        report['detail'] = f'{count} visible {noun} observed' + (' · partial list' if view.get('scan_truncated') else '')
    elif isinstance(view.get('tabs'), list):
        report['detail'] = f"{len(view['tabs'])} browser tabs listed"
    if data.get('input_delivered'):
        report['detail'] = ('Input delivered · ' + report['detail'] if after or report.get('page_observed') else
                            'Input delivered · inspect the active ' + ('tab' if browser else 'window') + ' to verify')
    if 'observed' in data:
        report['detail'] = 'Expected state observed' if data['observed'] else 'Expected state not observed'
    for field, label in (('text_verified','Text'), ('selection_verified','Selection'), ('focus_verified','Focus')):
        if field in data:
            state = data[field]
            report['detail'] = (label+' verified' if state is True else label+' did not match' if state is False
                                else 'Could not verify '+label.lower())
    if action == 'click_and_wait' and data.get('input_delivered'):
        report['detail'] = 'Clicked once · ' + report['detail']
    elif action == 'click' and data.get('labels_changed') is False:
        report['detail'] = 'Clicked once · no label change detected'
    if action == 'set_checked' and data.get('observed') and data.get('input_delivered') is False:
        report['detail'] = 'Already in the requested state · no input sent'
    if 'scrolled' in data:
        label = 'Page' if browser and data.get('scroll_scope') != 'control' else 'Pane'
        moved = data['scrolled']
        report['detail'] = (label + ' moved' if moved is True else label + ' stayed in place' if moved is False
                            else 'Scroll sent · position unavailable')
        position = data.get('after_percent')
        if type(position) in (int,float) and 0 <= position <= 100:
            report['detail'] += f' · {position:.0f}%'
        if data.get('at_edge') or data.get('at_end') or data.get('at_start'):
            report['detail'] += ' · reached edge'
    if data.get('type') == 'image' and isinstance(data.get('artifact'), str):
        try:
            path = Path(data['artifact']).resolve(strict=True)
            root = Path(project).resolve() / '.talktoai-code' / 'screenshots'
            if path.is_relative_to(root) and path.suffix.lower() == '.png' and path.stat().st_size <= 24_000_000:
                report.update(screenshot=str(path), detail='Screenshot saved in Evidence')
        except (ValueError, OSError, RuntimeError):
            pass
    return report


def describe_tool(name, args=None):
    """One short line for a tool call, such as "Running: cmake --build build"."""
    name = str(name or 'tool')
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    args = args if isinstance(args, dict) else {}
    if name in ('browser', 'computer'):
        return _SURFACE_ACTIONS.get(args.get('action'), 'Using the browser' if name == 'browser' else 'Using the desktop')
    if name == 'run_command':
        command = _argument(args, 'command')
        return _short('Running: ' + command) if command else 'Running a command'
    if name == 'run_script':
        language = _argument(args, 'language') or 'a'
        code = _argument(args, 'code')
        first = next((line.strip() for line in code.splitlines() if line.strip() and not line.strip().startswith('#')), '')
        return _short(f'Running a {language} script' + (': ' + first if first else ''))
    if name == 'build_native' and not _argument(args, 'path'):
        return 'Building the C/C++ project'
    verb = _VERBS.get(name)
    if verb is None:
        return _short('Using ' + name.replace('_', ' '))
    detail = _argument(args, *[field for field in verb[1:] if field])
    return _short(verb[0] + (' ' + detail if detail else ''))


class ActivityFeed:
    """Current action, its start time, and a short history. Times use a monotonic clock."""

    def __init__(self, clock=time.monotonic, keep=40):
        self.clock = clock
        self.entries = deque(maxlen=keep)
        self.current = None
        self.started = None
        self.actions = 0
        self.busy = False

    def begin(self, text='Starting…'):
        self.busy = True
        self.actions = 0
        self.entries.clear()
        self.tool_running = False
        self._set(text)

    def tool(self, name, args=None):
        self.actions += 1
        self.tool_running = True
        self._set(describe_tool(name, args))

    def status(self, text):
        # Status lines are shown when no tool is running, so a long command stays visible.
        if self.busy and text and (not self.tool_running or not self.current.startswith(('Running', 'Building', 'Installing'))):
            self._set(_short(text))

    def result(self, text=''):
        self.tool_running = False
        if self.current and isinstance(text, str):
            failed = text.startswith('Exit ') and not text.startswith('Exit 0')
            if failed or text.startswith(('Tool error', 'Error')):
                self.entries.append((self.clock(), self.current + ' · failed'))
        if self.current and self.current.startswith(('Running', 'Building', 'Installing')):
            self.current = None

    def finish(self, text=''):
        self.busy = False
        summary = text or (f'Done · {self.actions} action' + ('s' if self.actions != 1 else '') if self.actions else 'Done')
        self._set(summary)

    def _set(self, text):
        self.current = text
        self.started = self.clock()
        self.entries.append((self.started, text))

    def line(self):
        """The text the bar shows now, with the elapsed time of a running action."""
        if not self.current:
            return 'Working…' if self.busy else ''
        if not self.busy:
            return self.current
        seconds = int(self.clock() - (self.started if self.started is not None else self.clock()))
        return self.current + (f' · {seconds // 60}m {seconds % 60:02d}s' if seconds >= 60 else f' · {seconds}s' if seconds >= 3 else '')

    def history(self, count=12):
        return [text for _, text in list(self.entries)[-count:]]


def create_activity_bar(parent=None):
    """The Qt widget. Imported lazily so the feed above needs no Qt."""
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

    class ActivityBar(QFrame):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName('activity_bar')
            self.setAccessibleName('Agent activity')
            self.feed = ActivityFeed()
            self.setStyleSheet('#activity_bar{background:#10241f;border:1px solid #2f6f5f;border-radius:14px;}'
                               '#activity_bar QLabel{color:#d9fff1;background:transparent;}')
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            panel = QVBoxLayout(self)
            panel.setContentsMargins(0, 0, 0, 0)
            panel.setSpacing(0)
            row = QHBoxLayout()
            panel.addLayout(row)
            row.setContentsMargins(12, 2, 12, 2)
            self.light = QLabel('●')
            self.light.setStyleSheet('color:#65bea5;')
            self.text = QLabel()
            self.text.setTextFormat(Qt.PlainText)
            self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(self.light)
            row.addWidget(self.text, 1)
            self.surface_card = QFrame()
            preview_row = QHBoxLayout(self.surface_card)
            preview_row.setContentsMargins(12, 2, 12, 8)
            self.picture = QLabel()
            self.picture.setAccessibleName('Latest observed view')
            self.picture.setFixedSize(150, 84)
            self.picture.setAlignment(Qt.AlignCenter)
            self.picture.hide()
            preview_row.addWidget(self.picture)
            self.observed = QLabel()
            self.observed.setTextFormat(Qt.PlainText)
            self.observed.setWordWrap(True)
            self.observed.setTextInteractionFlags(Qt.TextSelectableByMouse)
            preview_row.addWidget(self.observed, 1)
            self.surface_card.hide()
            panel.addWidget(self.surface_card)
            self.timer = QTimer(self)
            self.timer.setInterval(1000)
            self.timer.timeout.connect(self.refresh)
            self.hide_timer = QTimer(self)
            self.hide_timer.setSingleShot(True)
            self.hide_timer.timeout.connect(self.hide)
            self.hide()

        def begin(self, text='Starting…'):
            self.hide_timer.stop()
            self.clear_surface()
            self.feed.begin(text)
            self.show()
            self.timer.start()
            self.refresh()

        def clear_surface(self):
            self.surface_card.hide()
            self.picture.clear()
            self.picture.hide()
            self.observed.clear()

        def show_surface(self, observation):
            self.clear_surface()
            label = observation['surface'] + '\n' + observation['detail']
            self.observed.setText(label)
            self.surface_card.setAccessibleName(observation['action'] + '. ' + label)
            pixmap = QPixmap()
            if isinstance(observation.get('thumbnail'), bytes):
                pixmap.loadFromData(observation['thumbnail'], 'JPEG')
            elif observation.get('screenshot'):
                pixmap.load(observation['screenshot'])
            if not pixmap.isNull():
                self.picture.setPixmap(pixmap.scaled(self.picture.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.picture.show()
            self.surface_card.show()
            self.feed._set(observation['action'] + ' · ' + observation['detail'])
            self.refresh()

        def event_received(self, kind, data):
            if kind == 'tool' and isinstance(data, dict):
                self.clear_surface()
                name = data.get('name')
                self.feed.tool(name, data.get('args'))
                if name in ('browser', 'computer'):
                    self.observed.setText('Using the browser' if name == 'browser' else 'Using the Windows desktop')
                    self.surface_card.show()
            elif kind == 'status' and isinstance(data, str):
                self.feed.status(data)
            elif kind == 'result':
                self.feed.result(str(data))
            else:
                return
            self.refresh()

        def finish(self, text=''):
            self.feed.finish(text)
            self.timer.stop()
            self.refresh()
            self.hide_timer.start(8000)

        def refresh(self):
            line = self.feed.line()
            metrics = self.text.fontMetrics()
            self.text.setText(metrics.elidedText(line, Qt.ElideRight, max(120, self.text.width())))
            self.setToolTip('\n'.join(self.feed.history()))
            self.light.setStyleSheet('color:#65bea5;' if self.feed.busy else 'color:#6c7f7a;')

    return ActivityBar(parent)
