"""Turn local feedback into an optional, reviewed TalkToAi Code source experiment."""
import configparser
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

SOURCE = 'https://github.com/ResearchForumOnline/TalkToAi-Code'
_IMPORT = 'Open the TalkToAi Code source for a reviewed improvement'
_REQUEST = re.compile(
    r'^(?:(?:please|sir|hey|zero|agent zero|can you|could you|would you|i want you to)[, ]+)*'
    r'(?:(?:improve|upgrade|fix|update) yourself|'
    r'(?:edit|improve|fix|change|upgrade|update|modify) your own (?:source )?code|'
    r'(?:open|start|show) (?:the )?self[- ]improvement(?: dialog)?)'
    r'(?: (?:to|by|so|for|because|with) [^\n]{1,600})?(?:[, ]+(?:please|sir|now))*[.!? ]*$', re.I)


def source_checkout(folder):
    """Identify the expected project, without importing its Python or invoking git."""
    if not folder:
        return False
    try:
        root = Path(folder).resolve(strict=True)
        if getattr(sys, 'frozen', False) and Path(sys.executable).resolve().is_relative_to(root):
            return False
        config = root / '.git' / 'config'
        for file in (config, root/'studio.py', root/'agent_core.py', root/'skynet_mode.py', root/'updates.py'):
            if not file.is_file() or file.resolve() != file:
                return False
        if config.stat().st_size > 256 * 1024:
            return False
        parsed = configparser.RawConfigParser(strict=False)
        parsed.read_string(config.read_text(encoding='utf-8'))
        origin = parsed.get('remote "origin"', 'url').strip().lower().rstrip('/').removesuffix('.git')
        return origin in (SOURCE.lower(), 'git@github.com:researchforumonline/talktoai-code')
    except (OSError, UnicodeError, RuntimeError, configparser.Error):
        return False


_MEDIA = re.compile(r'assets/zero-(?:avatar|video(?:/portrait)?)/[A-Za-z0-9][A-Za-z0-9._-]{0,90}\.(?:mp4|frames)'
                    r'|assets/zero-video/reactions/[a-z]{1,32}\.mp4')
_TEST_MEDIA_BYTES = 96 * 1024 * 1024


def test_media(root):
    """Freeze committed media for disposable test environments only, never for editing."""
    if not source_checkout(root):
        return None
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    # Read Git blobs instead of following paths in a working tree. Local untracked
    # videos, symlinks and modified files cannot enter the fixture set.
    def git(*args):
        try:
            return subprocess.run(['git', *args], cwd=root, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=20, check=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
        except (OSError,subprocess.SubprocessError):
            raise ValueError('Could not read the committed TalkToAi test assets. Check Git and the source folder.') from None
    tree = git('ls-tree','-rzl','--full-tree','HEAD','--','assets/zero-video','assets/zero-avatar')
    fixtures = {}
    total = 0
    for row in tree.split(b'\0'):
        metadata, _, name = row.partition(b'\t')
        path = os.fsdecode(name)
        if not _MEDIA.fullmatch(path):
            continue
        mode, kind, digest, size = metadata.split()
        if mode not in (b'100644', b'100755') or kind != b'blob':
            raise ValueError('A committed test clip is not a regular file.')
        total += int(size)
        if (len(fixtures) >= 64 or total > _TEST_MEDIA_BYTES or int(size) > 40*1024*1024 or
                not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', digest)):
            raise ValueError('TalkToAi test clips exceed the bounded fixture allowance.')
        blob = git('cat-file','blob',digest.decode('ascii'))
        if len(blob) != int(size):
            raise ValueError('A committed test clip changed while being read.')
        fixtures[path] = blob
    return fixtures


def stage_media(evaluation, fixtures):
    """Fixtures are additional to the editable inventory and never enter the candidate."""
    if len(fixtures) > 64 or sum(map(len, fixtures.values())) > _TEST_MEDIA_BYTES:
        raise ValueError('The committed test assets exceed the 96 MiB test allowance.')
    for name, data in fixtures.items():
        dest = evaluation / name
        if not _MEDIA.fullmatch(name) or dest.resolve() != dest or len(data) > 40*1024*1024:
            raise ValueError('Unexpected test asset destination.')
        dest.parent.mkdir(exist_ok=True,parents=True)
        with dest.open('xb') as stream:
            stream.write(data)


def media_unchanged(evaluation, fixtures):
    for name, expected in fixtures.items():
        path = evaluation / name
        try:
            if path.resolve() != path or not path.is_file() or path.stat().st_size != len(expected):
                return False
            with path.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').digest() != hashlib.sha256(expected).digest():
                    return False
        except (OSError, RuntimeError):
            return False
    return True


def source_checks(tools):
    """Use full discovery with headless Qt in a disposable profile on this child only."""
    from effort import effort_from
    tools.effort = effort_from({'effort':'high'})
    prefix = ("$env:CI='true'\n$env:QT_QPA_PLATFORM='offscreen'\n"
              "$env:TALKTOAI_CODE_HOME=Join-Path (Get-Location).Path '.talktoai-code/test-profile'\n"
              "$env:GIT_CONFIG_COUNT='0'\n" if os.name == 'nt' else
              'CI=true QT_QPA_PLATFORM=offscreen TALKTOAI_CODE_HOME="$PWD/.talktoai-code/test-profile" GIT_CONFIG_COUNT=0 ')
    command = prefix + 'python -m unittest discover -s . -v' + ('\nexit $LASTEXITCODE' if os.name == 'nt' else '')
    output = tools.execute('run_command',{'command':command})
    if not re.search(r'^Ran [1-9]\d* tests? in ',output,re.M):
        output += '\nUNVERIFIED: full Python test discovery did not report a test count.'
    if 'ModuleNotFoundError' in output:
        output += '\nUse a Python environment on PATH with the source requirements-runtime.txt dependencies.'
    return output


def proposal(task, request=''):
    """Only fixed categories leave the detector. Never quote messages, tool data or paths."""
    signs = []
    previous, repeats = '', set()
    last_tool, matches = None, 0
    for message in task.get('messages', [])[-250:]:
        content = message.get('content')
        if not isinstance(content, str) or not content.strip():
            continue
        if message.get('role') == 'assistant' and not message.get('tool_calls') and message.get('source') != 'app':
            current = ' '.join(content[:2048].lower().split())
            if len(current) >= 25 and current == previous:
                repeats.add('reply')
            previous = current
        elif message.get('role') == 'tool' and not message.get('skipped'):
            pair = (message.get('tool_name'), content)
            matches = matches + 1 if pair == last_tool else 1
            if matches >= 3:
                repeats.add('tool')
            last_tool = pair
    if 'tool' in repeats:
        signs.append('The same tool returned identical output at least three times in succession.')
    if 'reply' in repeats:
        signs.append('Two consecutive replies started with the same text.')
    metrics = task.get('last_metrics') or {}
    first, rate = metrics.get('first_token_seconds'), metrics.get('tokens_per_second')
    slow = (type(first) in (int, float) and first >= 10) or (type(rate) in (int, float) and 0 < rate < 4)
    if slow:
        signs.append('The last response took at least 10 seconds to start or ran below 4 tokens per second.')
    if (task.get('goal_checkpoint') or {}).get('state') == 'paused':
        signs.append('The last saved task checkpoint was paused.')
    topics = (
        (r'voice|video|calls?|microphone', 'Check AI Person interruptions and speech playback with a simulated call.'),
        (r'browser|computer use|desktop', 'Check that computer and browser actions report the observed result after input.'),
        (r'speed|slow|faster|latency', 'Measure time to first reply and reduce avoidable delays without changing the chosen model.'),
        (r'repeat(?:ed|ing|s)?|repetition|echo', 'Prevent identical replies to distinct follow-up questions without suppressing valid answers.'),
        (r'tools?|stuck|stall(?:s|ing)?|loop(?:s|ing)?', 'Prevent repeated tool actions when nothing has changed and report actual progress.'),
    )
    fallback = 4 if 'tool' in repeats else 3 if 'reply' in repeats else 2 if slow else None
    default = topics[fallback][1] if fallback is not None else 'Make it clear when a task is running, paused or finished.'
    goal = next((line for pattern,line in topics if re.search(r'\b(?:'+pattern+r')\b', request, re.I)), default)
    return signs, ('Improve TalkToAi Code. ' + goal + '\nUse synthetic examples. Reproduce the issue, make one focused '
                   'source change and compare the relevant checks before and after. Keep existing protections and '
                   'tests intact. Report the diff and any limitations. Leave installation and publication to the user.')


def _review(parent, signs, goal, selected):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout
    dialog = QDialog(parent)
    dialog.setWindowTitle('Improve TalkToAi Code')
    dialog.resize(610, 460)
    layout = QVBoxLayout(dialog)

    def note(text):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    note('From this conversation\n' + ('\n'.join('• ' + line for line in signs) if signs else
         'No clear pattern found. Describe one change below.'))
    note('This draft uses local signals only. It excludes conversation text, file paths and tool output.')
    label = note('&Improvement goal')
    editor = QPlainTextEdit()
    editor.setAccessibleName('Improvement goal')
    editor.setPlainText(goal)
    label.setTextFormat(Qt.AutoText)
    label.setBuddy(editor)
    layout.addWidget(editor, 1)
    note('Selected source folder\n' + str(selected) if selected else
         'The next step opens or imports the official public source using GitHub.\n' + SOURCE)
    note('Full checks need Git and Python with the packages in requirements-runtime.txt on PATH. '
         'Checks use the committed video clips. No packages are installed automatically.')
    note('You choose whether to start Skynet Mode next. It tests a separate copy with your account permissions. '
         'Your selected model may receive source and your edited goal. Review the diff before applying changes '
         'to the checkout. You can restore the last applied candidate. This does not update the installed app.')
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
    next_button = buttons.addButton('Review in Skynet Mode…' if selected else 'Open GitHub source…',
                                    QDialogButtonBox.AcceptRole)
    next_button.setObjectName('accent')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    counter = note('')
    def update():
        size = len(editor.toPlainText().strip())
        counter.setText(f'{size:,} / 4,000 characters')
        next_button.setEnabled(0 < size <= 4000)
    editor.textChanged.connect(update)
    update()
    editor.setFocus()
    return editor.toPlainText().strip() if dialog.exec() == QDialog.Accepted else ''


def _launch(studio, goal, restore):
    if studio.busy or not source_checkout(studio.task.get('project')):
        studio.status.setText('Select the TalkToAi Code source checkout first.')
        return
    if studio.task.get('kind') != 'code':
        studio.workspace = 'code'
        studio.new_task(project=studio.task['project'])
        restore = ''
    studio.prompt.setPlainText(goal)
    studio.start_skynet()
    if studio.prompt.toPlainText() == goal or (not studio.prompt.toPlainText() and not _REQUEST.fullmatch(restore.strip())):
        studio.prompt.setPlainText(restore)


def handle(studio, text=''):
    """Direct, deliberate requests only. Empty text is reserved for the menu."""
    if text and (len(text) > 800 or not _REQUEST.fullmatch(text.strip())):
        return False
    if studio.busy or not studio.task or studio.attachments or studio.attachment_read or studio.task.get('pending_question'):
        if text:
            return False
        studio.status.setText('Finish the current request and remove attachments before proposing a change.')
        return True
    task = studio.task
    selected = task.get('project') if source_checkout(task.get('project')) else ''
    signs, goal = proposal(task, text)
    edited = _review(studio, signs, goal, selected)
    if not edited or studio.busy or studio.task is not task:
        return True
    if selected:
        _launch(studio, edited, studio.prompt.toPlainText())
    else:
        studio.start_github_request(_IMPORT, 'import', SOURCE, from_settings=True)
        studio._self_improvement_checkout = (studio.cancel, edited)
    return True


def after_checkout(studio, action, request):
    """Only resume the exact import initiated by this dialog, never another checkout."""
    pending = getattr(studio, '_self_improvement_checkout', None)
    if action != 'import' or request != _IMPORT or not pending or pending[0] is not studio.cancel:
        return False
    studio._self_improvement_checkout = None
    if not studio.cancel.is_set():
        _launch(studio, pending[1], '')
    return True
