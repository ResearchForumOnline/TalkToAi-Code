"""Interpret direct run controls outside the model and report only recorded work."""
from collections import Counter
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys


def _words(text):
    if not isinstance(text, str) or len(text) > 320 or any(ch in text for ch in '\n`/\\=;'):
        return ''
    text = re.sub(r'[,.!?…\s]+', ' ', text.lower().replace('’', "'")).strip()
    text = re.sub(r'^(?:(?:ok|okay|please|sir|so|zero|hey|thanks|can you|could you|would you) )+', '', text)
    return re.sub(r'(?: (?:please|now|sir|thanks|thank you|lol))+$', '', text)


def control_intent(text):
    """Match requests addressed to this run, never process names or quoted code."""
    body = _words(text)
    if not body:
        return ''
    if re.fullmatch(
            r"(?:(?:you have|you've) been (?:testing|running|working) for a while )?"
            r"(?:you can )?(?:stop|cancel|pause|halt)(?: (?:now|here|this|that|it|please|sir|working|running|"
            r"testing|(?:this |the |your )?(?:task|run|reply|experiment|current task)|what you're doing))*"
            r"(?: if (?:your|you are|you're) (?:still )?running(?: which i don't think you are)?)?"
            r"(?:(?: and| then)? (?:tell me|show me|report|summari[sz]e|give me) "
            r"(?:how it went|how it['s]* going|what you did|what happened|what you found|"
            r"what you were doing|(?:the |a )?(?:results?|summary|progress|update))"
            r"(?: so good sir)?(?: what are you making)?)?", body):
        return 'stop'
    if re.fullmatch(
            r"(?:you keep stopping )?(?:(?:what's|whats|what is) going on|why (?:did you stop|do you keep stopping)|"
            r"are you (?:still )?(?:running|working|stuck|done)|what (?:have you done|did you (?:do|find|run)|"
            r"are you (?:doing|working on))|how (?:did it go|is (?:it going so far|progress|the task going))|"
            r"(?:show me |give me )?(?:a |the )?(?:progress update|task status|run status|status update))", body):
        return 'status'
    if re.fullmatch(r"(?:resume|continue|carry on|keep going|try again|go on|give it another try)"
                    r"(?: (?:the task|this task|working|from where you stopped))?", body):
        return 'resume'
    if body.endswith(' try again') and re.search(r'\b(?:no commands|no actions|nothing (?:ran|happened))\b', body):
        if not re.search(r'\b(?:instead|install|delete|edit|push|publish|send|start|run|never|don.t)\b', body):
            return 'resume'
    return ''


def pc_check_request(text):
    body = _words(text)
    allowed = set('check test try inspect scan look at around have take my the this your local tools tool '
                  'use tooling setup etc and on out a pc computer machine system hardware environment '
                  'envorment enviroment sir please also'.split())
    return bool(re.match(r'^(?:check|test|try|inspect|scan|look around|(?:have|take) a look)\b', body)
                and set(body.split()) <= allowed
                and re.search(r'\b(?:pc|computer|machine|environment|envorment|enviroment|system hardware)\b', body))


def pc_report(folder):
    """Fast local checks. No command execution, network, file inventory or rescan."""
    if sys.platform == 'win32':
        # platform.system() and release() can issue a native WMI query.
        facts = [f'Windows (build {sys.getwindowsversion().build})']
    else:
        facts = [platform.system() + ' ' + platform.release()]
    if threads := os.cpu_count():
        facts.append(f'{threads} CPU threads')
    try:
        disk = shutil.disk_usage(folder)
        facts.append(f'{disk.free / 2**30:.1f} GiB free on the app data drive')
    except OSError:
        pass
    try:
        saved = json.loads((Path(folder) / 'hardware.json').read_text(encoding='utf-8'))
        ram = saved.get('ram_bytes', 0)
        vram = saved.get('vram_bytes', 0)
        if ram:
            facts.append(f'{ram / 2**30:.0f} GiB RAM (saved scan)')
        if vram:
            facts.append(f'{vram / 2**30:.0f} GiB graphics memory (saved scan)')
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    tools = [('Git', 'git'), ('Python', 'python3' if os.name != 'nt' else 'python'),
             ('Node.js', 'node'), ('Ollama', 'ollama'), ('FFmpeg', 'ffmpeg')]
    found = [name for name, command in tools if shutil.which(command)]
    available = ', '.join(found) if found else 'none of Git, Python, Node.js, Ollama or FFmpeg'
    return ('I ran a quick read-only check. ' + ', '.join(facts) + '.\n\n'
            'I found ' + available + ' on PATH. I didn’t launch them, install anything or change your files.')


def last_objective(history):
    for item in reversed(history):
        if item.get('role') != 'user' or item.get('_automation_nudge'):
            continue
        text = item.get('typed_content', item.get('content', ''))
        if not control_intent(text):
            return text
    return ''


def numeric_result(value):
    match = re.fullmatch(r'Exit 0\s+([-+]?[\d.]{1,40}(?:e[-+]?\d{1,3})?)\s*', value, re.I)
    return match[1] if match else ''


def work_report(history, *, stopped=False):
    """Use the latest task with actual results. Never echo command lines or arbitrary stdout."""
    intro = 'I stopped the run.' if stopped else 'Nothing is running in this conversation.'
    results = []
    for item in reversed(history):
        if item.get('pc_report'):
            if not results:
                return intro + ' The last PC check finished without running commands or installing anything.'
            break
        if item.get('role') == 'tool':
            results.append(item)
        elif item.get('role') == 'user' and (results or stopped or not control_intent(item.get('content', ''))):
            break
    if not results:
        return intro + ' I have no tool results for that request.'
    names = Counter(m.get('tool_name', 'tool') for m in results)
    commands = [str(m.get('content', '')) for m in results
                if m.get('tool_name') in ('run_command', 'desktop_run_command', 'remote_run_command')
                and not m.get('skipped')]
    noun = 'tool result' if len(results)==1 else 'tool results'
    lines = [intro, f'The last run recorded {len(results)} {noun}.']
    if commands:
        failed = sum(bool(re.match(r'Exit (?!0\b)-?\d+', s)) for s in commands)
        noun = 'shell command' if len(commands)==1 else 'shell commands'
        lines.append(f'{len(commands)} {noun} returned results. {failed} reported a nonzero exit code.')
        repeated, count = Counter(commands).most_common(1)[0]
        if count > 1:
            value = numeric_result(repeated)
            lines.append(f'The same output came back {count} times' + (f' ({value}).' if value else '.'))
        packages = set()
        for s in commands:
            for line in re.findall(r'^Successfully installed ([^\r\n]+)', s, re.M):
                packages.update(p for p in line.split() if re.fullmatch(r'[\w.-]{1,50}-\d[\w.]{0,20}', p))
        if packages:
            lines.append('The installer reported installing ' + ', '.join(sorted(packages)[:6]) + '.')
    if not any(names[k] for k in ('edit_file', 'write_file', 'write_file_checked', 'desktop_write_file')):
        lines.append('No editor changes were recorded for that run.')
    return ' '.join(lines)


def empty_promise(text):
    """Recognise short commitments that contain no result, question or concrete blocker."""
    if not text or len(text) > 550 or '`' in text or '?' in text:
        return False
    body = ' '.join(text.lower().replace('’', "'").split())
    if re.search(r"\b(?:because|but|blocked|missing|requires?|error|unable|can't|cannot|couldn't|failed|found|passed|saved)\b", body):
        return False
    return bool(re.fullmatch(
        r"(?:(?:the earlier (?:experiment|task|run) was interrupted|i'm not stopping here|sure|okay|ok|alright|"
        r"of course|got it|sorry[^.!?]{0,60})[.! ,]+)*"
        r"(?:i(?:'ll| will|'m going to| am going to)|let me|i'm|i am) (?:now |first |just )?"
        r"(?:resume|continu(?:e|ing)|carry on|tak(?:e|ing) a look|look(?:ing)? (?:at|around|into)|"
        r"inspect(?:ing)?|check(?:ing)?|run(?:ning)?|try(?:ing)?|start(?:ing)?|us(?:e|ing)|get(?:ting)? back to|"
        r"work(?:ing)? on|proceed(?:ing)?|open(?:ing)?|search(?:ing)?|test(?:ing)?)\b[^.!?]*[.!…]*", body))
