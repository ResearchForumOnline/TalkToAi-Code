"""Zero's local AI Person workspace. Video, speech and the conversation run independently."""
from functools import partial
from html import escape
import json
from pathlib import Path
import re
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot, QSize
from PySide6.QtGui import QTextCursor, QIcon, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget, QFileDialog, QInputDialog, QMenu, QToolButton)
from PySide6.QtWidgets import QListWidget, QListWidgetItem
from live_voice import LiveVoice
import zero_motion
import task_checklist
import connection_requests
from call_agents import AGENTS, agent_key, requested_agent
from chat_intent import chat_web_query, media_request, neutral_greeting, requests_new_blender_scene
from chat_web import lookup_chat_web, public_source_url
from github_connector import clean_run_links, workflow_report, workflow_request
from model_library import DEFAULT_LOCAL_MODEL, QWEN_LOCAL_MODEL
from qwen4_runtime import EDITIONS, NATIVE_QWEN_MODELS, QWEN4_LABEL, QWEN4_MODEL
from model_library import DEFAULT_LOCAL_LARGE_MODEL
from quantum_math import quantum_reply
from evidence_graph import evidence_reply
from person_stage import MOODS, PersonStage
from person_video import GESTURES, actions_for, import_clip, imported
from session_store import atomic_write
from voice_call_bar import CallBar
from zero_character import (CALL_MODELS, IDENTITY, NAMES, ORIGINAL, PERSON_MODEL, ZERO, ZERO_MODEL,
                            introduction, requested_character, review_needed)


AGENT_PROFILE = Path(__file__).resolve().parent/'assets'/'zero-avatar'/'agent.json'
_ZERO_ADDRESS = re.compile(r'^\s*(?:(?:hi|hey|hello)\s+)?(?:(?:agent )?zero|ai person)\b[\s,:!–—-]+', re.I)
_PERSON_CAPABILITIES = re.compile(
    r"(?:(?:who|what|who and what) are you|what(?:'s| is) your name|what can you do|"
    r"(?:can you|are you able to) (?:search|browse) the (?:web|internet)|"
    r"do you have (?:web|internet) access)[.!?]*", re.I,
)
_PERSON_INTRO = ('I’m the original AI person in TalkToAi Code. We can bounce ideas around or work through a problem together. '
                 'Ask me to check a GitHub build or search the web and I’ll show the sources here.')

CALL_STYLES = {
    'natural': ('Natural', 'Talk like a friend on a call. React to the last thought with one specific idea.'),
    'quick': ('Quick chat', 'Give one punchy spoken sentence, then leave space for the caller. No preamble.'),
    'playful': ('Playful', 'Be warm and spontaneous. Riff on a detail they mentioned. Use light humour when appropriate.'),
    'deep': ('Deep dive', 'Develop the idea with a specific example and a thoughtful next step. Keep it easy to follow aloud.'),
}


def requested_style(text):
    body = _ZERO_ADDRESS.sub('', text).lower().strip(' ,.!?')
    body = re.sub(r'^(?:please |can you |could you )+', '', body)
    body = re.sub(r' (?:please|sir)$', '', body)
    for style, pattern in (
            ('quick',r'keep (?:it|answers|replies|your (?:answers|replies)) (?:short|brief|shorter)|shorter answers|quick chat'),
            ('playful',r'be (?:a (?:little|bit) )?(?:more )?(?:playful|relaxed|funny)|lighten up|playful'),
            ('deep',r'go (?:into )?more in depth|give (?:me )?(?:more )?detailed (?:answers|replies)|deep dive'),
            ('natural',r'back to normal|talk naturally|natural')):
        if re.fullmatch(r'(?:(?:switch|change|go) to )?(?:' + pattern + r')(?: mode)?',body):
            return style
    return None

_CODE_BRIEF = re.compile(r'^(?:(?:hey|hi) )?(?:zero[,! ]+)?(?:(?:please|can you|could you)[, ]+)*'
                         r'(?:(?:ask|tell) (?:the )?code(?: agent)? to[ ,:]+|'
                         r'(?:start|open|create) a code task(?: to| for)?[ ,:]+)(.+)$',re.I|re.S)


def _recent_sources(history):
    for turn in reversed(history[:-1]):
        if turn.get('role') != 'assistant' or turn.get('interrupted') or not isinstance(turn.get('sources'), list):
            continue
        links = [{'title': str(s.get('title') or s['url'])[:140], 'url':s['url']} for s in turn['sources'][:4]
                 if isinstance(s, dict) and public_source_url(s.get('url'))]
        if links:
            return links
    return []


def _last_run(history):
    for source in _recent_sources(history):
        if re.fullmatch(r'https://github\.com/[\w-]+/[\w.-]+/actions/runs/[1-9]\d*',source['url']):
            return source['url']
    return ''


def _call_tools(body, history, stop, emit, github_context):
    if re.fullmatch(r"(?:(?:can|could|would) you |please )?(?:(?:show|repeat|bring back|read|list)(?: me)? "
                    r"(?:the |your |those |my |last |previous )*(?:sources|links)(?: again)?|"
                    r"where did you (?:find|get|read|see) (?:it|that)|what (?:were|are) your sources)[?.! ]*", body, re.I):
        links = _recent_sources(history)
        if not links:
            return 'We haven’t used any sources yet. What would you like me to look up?'
        from urllib.parse import urlsplit
        hosts = list(dict.fromkeys(urlsplit(s['url']).hostname.removeprefix('www.') for s in links))
        emit('sources', links)
        return 'I’ve brought those links back. They’re from ' + ', '.join(hosts) + '.'
    current, token = github_context
    previous = next((m['github_url'] for m in reversed(history[:-1]) if m.get('role') == 'assistant'
                     and isinstance(m.get('github_url'), str) and m.get('github_url')), '')
    request = workflow_request(body, previous or current)
    if not request and re.fullmatch(r'(?:(?:what|which) (?:job|step)s? failed|why did (?:it|that|the build) fail|'
                                    r'check (?:it|that (?:build|run)) again)[.?! ]*',body,re.I):
        if run := _last_run(history):
            request=('workflow',run)
    if request:
        action, url = request
        emit('status', 'Checking GitHub Actions…')
        try:
            base, summary, links = workflow_report(url, token, stop, failed=action == 'failed_workflow')
        except InterruptedError:
            return ''
        except (ValueError, RuntimeError, OSError) as exc:
            return str(exc)
        if not stop.is_set():
            emit('github_url', base)
            emit('sources', links)
        return summary
    return None

def person_prompt(character=ORIGINAL):
    profile = json.loads(AGENT_PROFILE.read_text(encoding='utf-8'))
    if character == ZERO:
        profile['identity'] = IDENTITY
        profile['performance'] = ('Use only the silent cues explicitly available this turn. '
                                  'Never pretend to see the caller or report an unconfirmed gesture.')
    return '\n'.join(profile[field] for field in ('identity','conversation','performance','awareness'))
MOOD_WORDS = {'happy':r'happy|joyful|delighted|beam', 'smile':r'smile|smiling', 'sad':r'sad|sorrowful|downcast',
              'angry':r'angry|furious|cross', 'mardy':r'mardy|sulky|grumpy|pout', 'curious':r'curious|inquisitive',
              'sympathetic':r'sympathetic|thoughtful|concerned', 'smirk':r'smirk', 'neutral':r'neutral|relaxed|normal'}


def requested_mood(text):
    for mood, words in MOOD_WORDS.items():
        if re.search(r'\b(?:look|act|be|seem|feel|go|appear|sound|show|give|make|do|try|pull|turn)\s+(?:(?:me|us|a|an|your|the|bit|really|very|more|little|best|most)\s+){0,4}(?:'+words+r')\b|\b(?:'+words+r')\s+(?:face|expression|look)\b',text,re.I):
            return mood
    return None


class Direction:
    def __init__(self):
        self.buffer = ''
        self.complete = False

    def feed(self, chunk, *, final=False):
        if self.complete:
            return None, chunk
        self.buffer += chunk
        value = self.buffer.lstrip()
        if not final and (not value or (value.startswith('[') and ']' not in value and len(value)<23)):
            return None, ''
        self.complete = True
        match = re.match(r'^\[(?:(?:look|looks|looking|act|feel)\s+)?([a-z]+)\]\s*', value, re.I)
        if match:
            cue = match[1].lower()
            if cue in MOODS or cue in GESTURES or cue in zero_motion.LABELS:
                return cue, value[match.end():]
        return None, self.buffer


def pick_model(choice, records, hardware, residency, *, qwen4_ready=False, character=ORIGINAL):
    from routing import matching_model
    from runtime_diagnostics import resident_model
    if choice in EDITIONS or choice in CALL_MODELS:
        return choice
    if choice in (DEFAULT_LOCAL_MODEL,QWEN_LOCAL_MODEL,QWEN4_MODEL,'qwen3.5:9b','qwen3:8b'):
        return choice
    if choice == 'auto':
        preferred = ZERO_MODEL if character == ZERO else PERSON_MODEL
        if any(record['name']==preferred for record in records):
            return preferred
    vram = max((int(g.get('vram_bytes') or 0) for g in hardware.get('gpus', [])), default=0)
    unified = hardware.get('unified_memory') and (hardware.get('ram_bytes') or 0)>=48*1024**3
    if qwen4_ready and (vram>=32*1024**3 or unified):
        return QWEN4_MODEL
    names = [r['name'] for r in records if not any(v in r['name'].lower() for v in ('embed','rerank','whisper',':cloud','-cloud'))]
    qwen = matching_model(names, QWEN_LOCAL_MODEL)
    if qwen:
        item = resident_model(residency, qwen) or {}
        if (item.get('size') and (item.get('size_vram') or 0)>=item['size']*.95) or vram>=24*1024**3 or unified:
            return qwen
    if vram >= 8*1024**3 or unified:
        for candidate in ('qwen3.5:9b','qwen3:8b'):
            medium = matching_model(names, candidate)
            if medium:
                return medium
    return matching_model(names, DEFAULT_LOCAL_MODEL) or min(names, key=lambda n: next((r.get('size') or 10**15 for r in records if r['name']==n), 10**15), default=DEFAULT_LOCAL_MODEL)


def installed_choice(state, choice, qwen4_ready=False, native_default=DEFAULT_LOCAL_LARGE_MODEL, *, character=ORIGINAL):
    from hardware_probe import cached
    from routing import LOCAL_PORT, installed_model_records, matching_model
    from runtime_diagnostics import running_probe, resident_model
    if choice in NATIVE_QWEN_MODELS:
        return choice,qwen4_ready,{}
    try:
        records = installed_model_records(timeout=2)
    except ConnectionError:
        records = []
    residency = running_probe(LOCAL_PORT) if records else {}
    model = pick_model(choice, records, cached(state), residency, qwen4_ready=qwen4_ready,character=character)
    if choice == 'auto' and model == QWEN4_MODEL:
        model = native_default
    if model in NATIVE_QWEN_MODELS:
        return model,True,{}
    return model, matching_model([r['name'] for r in records], model), resident_model(residency, model) or {}


def preload(state, choice, stop, native_ready=False, native_default=DEFAULT_LOCAL_LARGE_MODEL, native_profile=None,
            character=ORIGINAL):
    from agent_core import stream_chat
    from routing import LOCAL_PORT
    try:
        model, installed, resident = installed_choice(state, choice, native_ready, native_default,character=character)
        if not installed or stop.is_set():
            return
        if model in NATIVE_QWEN_MODELS:
            if native_profile:
                editions = (model,) if model in EDITIONS else ()
                native_profile(stop, lambda *_:None, *editions)
                return model if not stop.is_set() else None
            return
        if resident:
            return model
        # Empty loads can finish before the first prompt has exercised the
        # GPU. Prime the shared prefix with a single local token. Never send
        # caller content to warm-up or speak its output.
        payload = {'model':model, 'messages':[{'role':'system','content':person_prompt(character)},
                   {'role':'user','content':'Reply with OK.'}], 'think':False, 'stream':True,
                   'keep_alive':'5m', 'options':{'num_ctx':8192 if model in CALL_MODELS else 4096, 'num_predict':1}}
        for event in stream_chat(f'http://127.0.0.1:{LOCAL_PORT}',payload,stop,local_only=True):
            if stop.is_set():
                return
            if event.get('done'):
                return model
    except (ConnectionError, OSError, ValueError, RuntimeError):
        pass  # A real turn reports runtime/installation errors with its recovery action.


_ASK_TO_REPEAT = re.compile(
    r"^\s*(?:(?:please|zero|can you|could you|would you)\W+)*(?:repeat|quote|echo|say again|say that again|say after me)\b", re.I)
_TOOL_DEMO = re.compile(
    r"(?:^|[,.!?]\s*|\b(?:please|so|zero|can you|could you)\s+)(?:try|use|show me|demonstrate|demo)\s+"
    r"(?:out\s+)?(?:(?:some|a|one|your|the|a few|one of your)\s+)?tools?\b"
    r"(?:\s+(?:out|please|now|or something|for me))?[\s.!?,]*(?:explore a (?:little )?bit[.!?]*)?$", re.I)


def _words(text):
    text = re.sub(r'^\s*\[(' + '|'.join((*MOODS, *GESTURES, *zero_motion.LABELS)) + r')\]\s*', '', text, flags=re.I)
    return ' '.join(re.findall(r'\w+', text.casefold()))


_REPEAT_FEEDBACK = re.compile(
    r"(?:(?:zero|but|okay|so)[, ]+)*(?:(?:why (?:are|do) you|you(?:'re| are)?|please stop|stop)\s+)"
    r"(?:keep\s+)?repeat(?:ing|ed)?\s+(?:the same (?:thing|answer|reply)|yourself|that)"
    r"(?:\s+(?:again|and|over|are|you|how|broken|why|it|is|what's|wrong)|[,.!? ])*$", re.I)


def _missed_question(history):
    """Recover the caller's last unanswered turn when they explicitly report a loop."""
    seen = set()
    pending = missed = None
    for turn in history[-22:-1]:
        text = turn.get('content', '')
        if turn.get('role') == 'user':
            pending = text
        elif turn.get('role') == 'assistant' and pending:
            answer = _words(text)
            if len(answer.split()) >= 4 and answer in seen:
                missed = pending
            elif not turn.get('interrupted'):
                missed = None
            seen.add(answer)
            pending = None
    return missed


def _call_context(history):
    """Keep the caller's words. A repeated or interrupted answer isn't an example for the next turn."""
    recent_answers = set()
    context = []
    for turn in history:
        if turn.get('failed') or turn.get('superseded'):
            continue
        if turn.get('role') == 'assistant':
            answer = _words(turn.get('content', ''))
            if turn.get('interrupted') or (len(answer.split()) >= 4 and answer in recent_answers):
                continue
            recent_answers.add(answer)
        context.append(turn)
    return context


class _EchoGuard:
    """Stream new words immediately, but hold a matching prefix until it differs."""
    def __init__(self, question, emit, previous=()):
        self.emit = emit
        self.buffer = ''
        self.echo = False
        self.matches = set()
        if not _ASK_TO_REPEAT.match(question):
            for old in previous:
                words = _words(old)
                if len(words.split()) >= 4:
                    self.matches.add(words)
            words = _words(question)
            if len(words.split()) >= 5:
                self.matches.add(words)
        self.checking = bool(self.matches)

    def __call__(self, kind, value):
        if not self.checking or kind not in ('delta', 'message'):
            self.emit(kind, value)
            return
        if kind == 'delta':
            self.buffer += value
            if self.buffer.lstrip().startswith('[') and ']' not in self.buffer and len(self.buffer) < 25:
                return
            prefix = _words(self.buffer)
            if any(old.startswith(prefix) for old in self.matches):
                return
        elif _words(value.get('content', '')) in self.matches:
            self.echo = True
            return
        self.checking = False
        if self.buffer:
            self.emit('delta', self.buffer)
        if kind == 'message':
            self.emit(kind, value)


def _device_demo(state):
    from hardware_probe import cached, describe
    from datetime import datetime
    details = describe(cached(state))
    local_time = datetime.now().astimezone().strftime('%H:%M %Z').strip()
    return f'I checked the local clock. It reads {local_time}.' + (f' The device report lists {details}.' if details else '')


def reply(state, history, choice, stop, emit, *, native_profile=None, native_ready=False, performance_note='', call_style='natural', call_agent='zero', character=ORIGINAL,
          browser_name='auto', search_engine='auto', native_default=DEFAULT_LOCAL_LARGE_MODEL, warm_done=None, github_context=('', '')):
    question=history[-1]['content']
    if stop.is_set():
        return
    body = _ZERO_ADDRESS.sub('', question).strip()
    if _REPEAT_FEEDBACK.fullmatch(body.replace('’', "'")):
        missed = _missed_question(history)
        if missed:
            emit('status', 'Returning to the question that received a repeated answer…')
            question = missed
            body = _ZERO_ADDRESS.sub('', question).strip()
            history = [*history[:-1], dict(history[-1], content=question)]
    agent = AGENTS[agent_key(call_agent)]
    faceless = character == ZERO
    if faceless and (intro := introduction(body)):
        emit('message', {'role':'assistant', 'content':intro})
        return
    local_result = neutral_greeting(question)
    if local_result and agent.prompt:
        local_result = agent.greeting
    local_result = local_result or quantum_reply(question) or evidence_reply(question)
    if not local_result:
        from run_control import pc_check_request, pc_report
        if pc_check_request(body):
            emit('status', 'Checking local hardware and tool availability…')
            local_result = pc_report(state)
    if not local_result:
        local_result = _call_tools(body, history, stop, emit, github_context)
        if stop.is_set():
            return
    if not local_result and _TOOL_DEMO.search(body):
        emit('status', 'Checking the local clock and device report…')
        local_result = _device_demo(state)
    if not local_result and _PERSON_CAPABILITIES.fullmatch(body.replace('’', "'")):
        local_result = _PERSON_INTRO
    if not local_result and re.fullmatch(r"(?:okay[, ]+)?(?:so[, ]+)?(?:tell me )?who you are and what you can do[.!? ]*", body, re.I):
        local_result = _PERSON_INTRO
    if not local_result and re.match(r"^(?:(?:okay|so|but)[, ]+)*what else can you do[.!?](?:\s*(?:it's|it is) not all about\b.*)?$", body.replace('’', "'"), re.I):
        local_result = ('Give me a line of dialogue and we can improvise a scene, or ask me to look up a topic and compare the sources.'
                        + (' You can also describe an image or a video and I’ll open that request in Studio.'
                           if 'creation task in Studio' in performance_note else ''))
    if not local_result and re.fullmatch(r"(?:wow[, ]+)?(?:you |that )?(?:took |take |was )?(?:a (?:really )?long time|really slow|very slow|so slow)(?: to (?:reply|respond|answer))?[.!? ]*", body, re.I):
        prior_turn = next((m for m in reversed(history[:-1]) if m.get('role') == 'assistant'), {})
        elapsed = prior_turn.get('first_text_seconds')
        local_result = (f'The first words of my last reply took {elapsed:.1f} seconds. ' if isinstance(elapsed,(int,float)) else '')
        local_result += 'I can keep the next answer short. Auto in the call’s model menu can choose a smaller local model for faster replies.'
    if local_result == _PERSON_INTRO:
        if faceless:
            local_result = 'I’m Agent Zero. I can search public sources and show you the links here.'
        if agent.prompt:
            local_result += f' You’ve picked my {agent.name} personality.'
    if local_result is not None:
        emit('message', {'role': 'assistant', 'content': local_result})
        return
    from agent_core import stream_chat
    from conversation import conversational_reply
    from routing import LOCAL_PORT, ensure_local_model
    from agent_focus import resolve_focus
    query = chat_web_query(body)
    previous=next((m['content'] for m in reversed(history[:-1]) if m.get('role')=='user'),'')
    if re.fullmatch(r"(?:please )?(?:look (?:that|it) up|(?:search|check|verify|fact[- ]check) (?:that|it)(?: online)?)[?.! ]*",body,re.I):
        query = chat_web_query(previous) if previous else None
        if not query:
            emit('message', {'role':'assistant','content':'Which public topic should I look up?'})
            return
    if not query and previous and re.search(r'\bwhat (?:I|I had) just asked(?: about)?[?.!\s]*$|\bwhat did I (?:just|last) ask(?: (?:you|about)){0,2}[?.!\s]*$',question,re.I):
        if not stop.is_set():
            emit('message',{'role':'assistant','content':'You asked, “'+previous.strip()+'”'})
        return
    if stop.is_set():
        return
    if query:
        emit('status', 'Checking public web sources…')
        try:
            evidence = lookup_chat_web(query, stop, state, browser_name=browser_name, search_engine=search_engine)
        except InterruptedError:
            return
        except (OSError, ValueError, RuntimeError):
            evidence = None
        if stop.is_set():
            return
        if not evidence or not evidence['sources']:
            emit('message', {'role': 'assistant', 'content':
                'I couldn’t verify any public sources. Try a more specific search, or check your connection and web search settings.'})
            return
        history = [*history[:-1], dict(history[-1], _chat_web=evidence)]
        emit('sources', [{'title': source['title'], 'url': source['url']} for source in evidence['sources']])
        emit('status', 'Public sources found. Preparing a reply…')
    model, installed, resident = installed_choice(state, choice, native_ready, native_default,character=character)
    if stop.is_set():
        return
    emit('model', model)
    from model_identity import identity_question, route_identity
    if identity_question(body):
        identity = route_identity(NAMES[character], model, 'local_large' if model in NATIVE_QWEN_MODELS else 'local')
        if not installed:
            identity += ' This model still needs setup in Models.'
        emit('message', {'role':'assistant', 'content': identity})
        return
    if warm_done is not None and not warm_done.is_set():
        emit('status', 'Waiting for the call model to finish loading…')
        while not warm_done.wait(.1):
            if stop.is_set():
                return
        if stop.is_set():
            return
    style = call_style if call_style in CALL_STYLES else 'natural'
    detailed = style == 'deep' or bool(re.search(r'\b(?:detail(?:ed)?|in depth|step by step|think (?:deeply|hard)|at length)\b', body, re.I))
    check = faceless and style != 'quick' and (detailed or review_needed(body))
    url = f'http://127.0.0.1:{LOCAL_PORT}'
    if model in NATIVE_QWEN_MODELS:
        if not native_profile:
            raise ValueError('Open Models → Recommended and set up the selected Qwen4 edition for this call.')
        from agent_core import provider_messages
        from provider_stream import stream_provider
        notify = lambda label, *_: emit('status', label)
        profile, _ = native_profile(stop, notify, model) if model in EDITIONS else native_profile(stop, notify)
        url = profile.base_url
        send = lambda endpoint, payload, cancel: stream_provider(profile, payload, cancel, provider_messages)
    else:
        if not installed:
            if model in CALL_MODELS:
                raise ValueError(f'{model} is unavailable in local Ollama. Check Models or choose Auto for this character.')
            ensure_local_model(model, emit=emit, cancel=stop, allow_default_download=model == DEFAULT_LOCAL_MODEL)
        send = partial(stream_chat, local_only=True)
    if stop.is_set():
        return

    def stream(endpoint, payload, cancel):
        options = dict(payload['options'])
        if model in CALL_MODELS:
            # Keep the KV allocation stable when a chat alternates between quick and checked turns.
            options['num_ctx'] = 8192
        if faceless:
            options.update(temperature=min(options.get('temperature', .7), 0. if check else .25))
        if not detailed and not check:
            options.update(num_predict=min(options['num_predict'], 88 if style=='quick' else 168), reasoning_effort='off')
        return send(endpoint, dict(payload, options=options), cancel)

    performance = {'num_ctx':8192 if detailed or check else 4096, 'resident_context':resident.get('context_length'),
                   'show_sources_separately':True, 'show_thinking':False, 'ollama_keep_alive':'5m'}
    if faceless:
        performance.update(zero_call=True, zero_review=check)
        if check:
            performance['effort'] = 'max'
    prompt = person_prompt(character) + '\n' + performance_note + '\n' + CALL_STYLES['deep' if detailed else style][1]
    if faceless:
        prompt += ('\nGive the final answer directly. Check arithmetic, dependencies and exceptions. '
                   'Respect the requested format exactly. Do not recite your process or use stage directions.')
    elif model in CALL_MODELS:
        prompt += ('\nThe original AI Person is on camera with visible facial expressions. '
                   'This call uses the original character. Follow the actual camera and motion settings.')
    if agent.prompt:
        prompt += (f'\nThe caller chose your {agent.name} personality. ' + agent.prompt +
                   ' Preserve the selected character, actual model identity, available tools and observed results.')
    if not detailed and not check:
        prompt += ('\nStart with a short complete sentence I can speak immediately. '
                   'For casual chat, keep this turn under thirty words. Respond in character. '
                   'Skip catchphrases, lists of options, emoji and commentary about your rules. '
                   'If asked to improvise or show something, give a specific example now.')
    if any(t['role']=='assistant' for t in history[:-1]):
        prompt += '\nVary the opening and move the conversation on. Never repeat your previous opener.'
    focus = 'quantum' if resolve_focus('auto', question) == 'quantum' else None
    previous_answers = [m['content'] for m in history[-20:-1] if m.get('role') == 'assistant']
    guard = _EchoGuard(question, emit, previous_answers)
    conversational_reply(url, model, _call_context(history), stop, guard, performance, stream,
                         focus=focus, system_prompt=prompt)
    if guard.echo and not stop.is_set():
        emit('status', 'The model repeated itself. Trying the latest question with fresh context…')
        # Preserve facts supplied by the caller and this turn's web observations. Replaying
        # the same assistant examples on the retry reinforces the loop in fine-tuned models.
        prior = [m['content'] for m in history[:-1] if m.get('role') == 'user'][-3:]
        retry_turn = dict(history[-1])
        if prior:
            retry_turn['content'] = ('Earlier caller remarks:\n' + '\n'.join(t[:350] for t in prior)
                                     + '\n\nCurrent question:\n' + question)
        retry = _EchoGuard(question, emit, previous_answers)
        conversational_reply(url, model, [retry_turn], stop, retry, performance, stream, focus=focus,
                             system_prompt=prompt+' Address the current question with a concrete idea. Skip introductions.')
        if retry.echo and not stop.is_set():
            raise ValueError('The selected model gave the same answer again. Try a different question or another call model.')


class _Events(QObject):
    event = Signal(int, str, object)
    warmed = Signal(object,object)
    imported = Signal(str, str)


class PersonPage(QWidget):
    back = Signal()
    models = Signal()
    setup = Signal()
    setupVideo = Signal()

    def __init__(self, state, parent=None, *, motion=True, native_profile=None, native_ready=None, native_release=None,
                 create_in_studio=None, web_settings=None, native_default=DEFAULT_LOCAL_LARGE_MODEL, github_context=None, code_draft=None, connections=None,
                 zero_edition=False):
        super().__init__(parent)
        self.state = Path(state)
        self.native_default = native_default if native_default in NATIVE_QWEN_MODELS else DEFAULT_LOCAL_LARGE_MODEL
        self.native_profile = native_profile
        self.native_ready = native_ready or (lambda:False)
        self.native_release = native_release
        self.create_in_studio = create_in_studio
        self.web_settings = web_settings or dict
        self.connections=connections
        self.github_context = github_context or (lambda: ('', ''))
        self.turn_repo = ''
        self._restoring = False
        self.zero_edition = zero_edition
        self._initial_motion = motion
        self.character_file = self.state/'ai-person'/'active-character.txt'
        try:
            selected = self.character_file.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            selected = ZERO if zero_edition else ORIGINAL
        self.character = selected if selected in NAMES else ORIGINAL
        self.file = self._conversation_file()
        self.todo=task_checklist.restore_call(self.state)
        self.history = []
        self.serial = 0
        self.stop_event = None
        self.preload_stop = self.preload_done = None
        self.part = ''
        self.first_text_seconds = None
        self.first_voice_seconds = None
        self.voice_turn = None
        self.voice_entry = None
        self.retry_text = ''
        self.loading_started = None
        self.live_caption = ''
        self.turn_agent = 'zero'
        self.code_draft=code_draft
        self.turn_metrics = {}
        self.turn_model_label = None
        self.turn_started = None
        self._rendered_key = self._rendered_part = None
        self._native_in_call = False
        self.sources = []
        self.direction = Direction()
        self.explicit = None
        self.actions=[]
        self.invited_demo=False
        self.voice = LiveVoice(state, self, persona=True)
        self.events = _Events(self)
        self.events.event.connect(self._event, Qt.QueuedConnection)
        self.events.warmed.connect(self._warmed, Qt.QueuedConnection)
        self.events.imported.connect(self._clip_imported, Qt.QueuedConnection)
        self.flush = QTimer(self)
        self.flush.setSingleShot(True)
        self.flush.setInterval(65)
        self.flush.timeout.connect(self.draw_transcript)
        self.wait_clock=QTimer(self)
        self.wait_clock.setInterval(500)
        self.wait_clock.timeout.connect(self._wait_status)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 16)
        outer.setSpacing(12)
        header = QHBoxLayout()
        back = QPushButton('‹  Studio')
        back.clicked.connect(self.back)
        header.addWidget(back)
        from call_motion import portrait
        from faceless_portrait import artwork
        self.character_group = QButtonGroup(self)
        self.character_buttons = {}
        for key, label in NAMES.items():
            button = QPushButton(label)
            button.setCheckable(True)
            button.setAccessibleName('Call character · '+label)
            button.setToolTip('Faceless hood, black leather gloves and Agent Zero' if key == ZERO
                              else 'Original AI Person with filmed and 3D expressions')
            photo = artwork().copy(470,0,732,680) if key == ZERO else portrait('zero')
            button.setIcon(QIcon(QPixmap.fromImage(photo)))
            button.setIconSize(QSize(36,32))
            button.setStyleSheet('QPushButton{padding:4px 13px;font-size:15px;font-weight:600;}'
                                 'QPushButton:checked{background:#1d414c;border-color:#8ce5cd;color:#edfffb;}')
            self.character_group.addButton(button)
            self.character_buttons[key] = button
            header.addWidget(button)
            button.clicked.connect(lambda checked=False, k=key:self.set_character(k))
        header.addStretch(1)
        self.focus_video = QPushButton('Focus video')
        self.focus_video.setCheckable(True)
        self.focus_video.setToolTip('Hide the conversation while keeping captions and call controls.')
        header.addWidget(self.focus_video)
        self.style_choice = QComboBox()
        self.last_hands = None
        self.hand_entry = None
        self.shown_hands = None
        self.style_choice.setAccessibleName('Call style')
        self.style_choice.setToolTip('Change the reply style. Say “Keep it short” or “Be more playful”.')
        for key,(label,_) in CALL_STYLES.items():
            self.style_choice.addItem(label,key)
        header.addWidget(self.style_choice)
        self.choice = QComboBox()
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(18)
        self.choice.setMinimumWidth(198)
        self.choice.setMaximumWidth(330)
        self.choice.setAccessibleName('Conversation model')
        self.choice.setToolTip('Auto chooses a local model for this computer. A selected model stays pinned for calls.')
        for title, model in [('Auto · responsive local calls', 'auto'), ('OpenZero 1.7B',DEFAULT_LOCAL_MODEL),
                             ('Qwen3.5 9B','qwen3.5:9b'), ('Qwen3 8B','qwen3:8b'),
                             (QWEN4_LABEL+' · Original',QWEN4_MODEL),('Qwen3.6 35B A3B',QWEN_LOCAL_MODEL)]:
            self.choice.addItem(title, model)
        for tag, label in CALL_MODELS.items():
            self.choice.addItem(label, tag)
        for key, (label, *_) in EDITIONS.items():
            self.choice.addItem(label, key)
        header.addWidget(self.choice)
        models = QPushButton('Models')
        models.clicked.connect(self.models)
        header.addWidget(models)
        outer.addLayout(header)
        strip=QHBoxLayout()
        strip.setSpacing(5)
        strip.addWidget(QLabel('Tone'))
        self.agent_group=QButtonGroup(self)
        self.agent_buttons={}
        for key,agent in AGENTS.items():
            button=QPushButton('Default' if key=='zero' else agent.name)
            photo=portrait(key)
            if not photo.isNull():
                button.setIcon(QIcon(QPixmap.fromImage(photo)))
                button.setIconSize(QSize(32,24))
            button.setCheckable(True)
            button.setToolTip(agent.description)
            button.setAccessibleName(agent.name+' agent')
            button.setStyleSheet('QPushButton{font-size:12px;font-weight:600;padding:4px 9px;'
                                 'min-height:16px;border-radius:11px;background:#172735;color:'+agent.tint+';}'
                                 'QPushButton:checked{color:#111a23;background:'+agent.tint+';}'
                                 'QPushButton:hover,QPushButton:focus{border:1px solid '+agent.tint+';}')
            self.agent_group.addButton(button)
            self.agent_buttons[key]=button
            strip.addWidget(button)
            button.clicked.connect(lambda checked=False,k=key:self.set_agent(k))
        strip.addStretch(1)
        self.effects=QCheckBox('Effects')
        self.effects.setToolTip('Match the agent with automatic video effects. Off keeps the original lighting.')
        self.effects.setChecked(True)
        strip.addWidget(self.effects)
        outer.addLayout(strip)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split, 1)
        left = QWidget()
        video = QVBoxLayout(left)
        video.setContentsMargins(0,0,9,0)
        self.stage = PersonStage(state,motion=motion)
        self.stage.handPresented.connect(self._hand_presented,Qt.QueuedConnection)
        self.agent_buttons['zero'].setChecked(True)
        video.addWidget(self.stage, 1)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setAccessibleName('Live call captions')
        self.caption.hide()
        video.addWidget(self.caption)
        controls = QHBoxLayout()
        self.expression_label = QLabel('Expression')
        controls.addWidget(self.expression_label)
        self.mood = QComboBox()
        self.mood.setAccessibleName('Facial expression')
        self.mood.addItem('Automatic','auto')
        for name in MOODS:
            self.mood.addItem(name.title(),name)
        self.mood.currentIndexChanged.connect(self.select_expression)
        controls.addWidget(self.mood)
        self.videos = QToolButton()
        self.videos.setText('Video options')
        self.videos.setPopupMode(QToolButton.InstantPopup)
        self.video_menu=QMenu(self.videos)
        self.speech_menu=QMenu('Lip sync · filmed speech',self.videos)
        self.video_menu.aboutToShow.connect(self._video_menu)
        self.videos.setMenu(self.video_menu)
        controls.addWidget(self.videos)
        self.wave_button = QToolButton()
        self.wave_button.setText('Wave')
        self.wave_button.setToolTip('Wave to the caller with your right hand')
        self.wave_button.clicked.connect(lambda:self.submit('Wave'))
        controls.addWidget(self.wave_button)
        self.hand_button=QToolButton()
        self.hand_button.setText('Hands')
        self.hand_button.setAccessibleName('Hands and counting')
        self.hand_button.setToolTip('Show fingers, count or switch hands. Left and right are the character’s own.')
        self.hand_button.setPopupMode(QToolButton.InstantPopup)
        self.hands_menu=QMenu('Hands and counting',self.hand_button)
        self.hand_button.setMenu(self.hands_menu)
        self._build_hands_menu()
        controls.addWidget(self.hand_button)
        self.captions = QCheckBox('Captions')
        self.captions.setChecked(True)
        self.captions.toggled.connect(self.draw_transcript)
        controls.addWidget(self.captions)
        controls.addStretch()
        self.motion = QCheckBox('Motion')
        self.motion.setChecked(motion)
        self.motion.toggled.connect(self.stage.set_motion)
        controls.addWidget(self.motion)
        video.addLayout(controls)
        from hand_controls import HandsPicker
        self.hand_picker=HandsPicker()
        self.hand_picker.requested.connect(self.submit)
        video.addWidget(self.hand_picker)
        split.addWidget(left)
        right = QFrame()
        self.focus_video.toggled.connect(right.setHidden)
        self.focus_video.toggled.connect(lambda on:self.focus_video.setText('Show chat' if on else 'Focus video'))
        side = QVBoxLayout(right)
        side.setContentsMargins(15,0,0,0)
        title = QHBoxLayout()
        subtitle = QLabel('Conversation')
        subtitle.setStyleSheet('font-size:18px;font-weight:600;')
        title.addWidget(subtitle,1)
        self.tools = QToolButton()
        self.tools.setText('Call tools')
        self.tools.setPopupMode(QToolButton.InstantPopup)
        self.tools_menu=QMenu(self.tools)
        self.tools.setMenu(self.tools_menu)
        self.tools_menu.aboutToShow.connect(self._tools_menu)
        title.addWidget(self.tools)
        new = QPushButton('New chat')
        new.clicked.connect(self.new_chat)
        title.addWidget(new)
        side.addLayout(title)
        self.info = QLabel('On this device')
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        self.info.setObjectName('muted')
        side.addWidget(self.info)
        self.list_toggle = QPushButton()
        self.list_toggle.setCheckable(True)
        self.list_toggle.setChecked(True)
        self.list_toggle.setToolTip('Check items to update your list. This does not run any actions.')
        self.list_toggle.hide()
        side.addWidget(self.list_toggle)
        self.items = QListWidget()
        self.items.setAccessibleName('To-do list for this call')
        self.items.setMaximumHeight(146)
        self.items.hide()
        self.items.itemChanged.connect(self._check_item)
        self.list_toggle.toggled.connect(self.items.setVisible)
        side.addWidget(self.items)
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(True)
        self.transcript.setStyleSheet('QTextBrowser { background:#101c24; border-radius:10px; padding:12px; }')
        side.addWidget(self.transcript,1)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet('color:#ffdaa0;')
        self.notice.hide()
        side.addWidget(self.notice)
        self.retry_button = QPushButton('Retry last question')
        self.retry_button.clicked.connect(self._retry)
        self.retry_button.hide()
        side.addWidget(self.retry_button)
        compose = QHBoxLayout()
        self.input = QLineEdit()
        self.send_button = QPushButton('Send')
        self.input.returnPressed.connect(self.send_input)
        self.send_button.clicked.connect(self.send_input)
        compose.addWidget(self.input,1)
        compose.addWidget(self.send_button)
        side.addLayout(compose)
        split.addWidget(right)
        split.setSizes([640,420])
        self.controls = CallBar(title='Call Zero')
        self.controls.bind(self.voice)
        self.controls.toggle.connect(self.toggle_call)
        self.controls.configure.connect(self.setup)
        outer.addWidget(self.controls)
        self.voice.changed.connect(self.stage.status)
        self.voice.capture.speechStarted.connect(self.stage.listen_cue)
        self.voice.capture.levelChanged.connect(self.stage.input_level)
        self.voice.changed.connect(self._live_words)
        self.voice.capture.changed.connect(self._capture_status)
        self.voice.utterance.connect(self.submit)
        self.voice.playback.connect(self.stage.playback)
        self.voice.output.started.connect(self._voice_ready)
        self.voice.word.connect(self.stage.word)
        self.voice.output.prepared.connect(self.stage.prepare)
        self.voice.output.ready_for_playback = self.stage.neural.ready_for_audio
        self.stage.warning.connect(self.warn)
        self.stage.engineStatus.connect(self.controls.status.setToolTip)
        self.voice.interruptRequested.connect(self.cancel_reply)
        self.voice.warning.connect(self.warn)
        self._restore_character()
        self.effects.toggled.connect(self.stage.set_effects)
        self.effects.toggled.connect(self.save)
        self.captions.toggled.connect(self.save)
        self.style_choice.currentIndexChanged.connect(self.save)
        self.style_choice.currentIndexChanged.connect(self._pace)
        self._pace()
        self.choice.currentIndexChanged.connect(self._model_changed)
        self.controls.headset.toggled.connect(self.save)
        self.controls.voices.triggered.connect(self.save)
        self.motion.toggled.connect(self.save)
        self.draw_transcript()

    def _pace(self):
        self.voice.capture.turn_pause={'quick':.38,'deep':.72}.get(self.style_choice.currentData(),.50)

    def _conversation_file(self):
        filename = 'agent-zero.json' if self.character == ZERO else 'conversation.json'
        return self.state/'ai-person'/filename

    @property
    def speaker(self):
        return NAMES[self.character]

    def _restore_character(self):
        from call_motion import portrait
        self._restoring = True
        try:
            faceless = self.character == ZERO
            self.character_buttons[self.character].setChecked(True)
            self.stage.set_faceless(faceless)
            self.expression_label.setVisible(not faceless)
            self.mood.setVisible(not faceless)
            self.videos.setToolTip('Ultra motion, gestures and lighting' if faceless else 'Camera and performance settings')
            self.mood.setCurrentIndex(0)
            self.effects.setToolTip('Voice-responsive rim lighting' if faceless else 'Match the selected tone with video effects.')
            for key, button in self.agent_buttons.items():
                button.setIcon(QIcon() if faceless else QIcon(QPixmap.fromImage(portrait(key))))
                button.setToolTip(AGENTS[key].name+' delivery' if faceless else AGENTS[key].description)
            self.controls.title = 'Call '+self.speaker
            if not self.voice.active:
                self.controls.show_state('ready','Ready to call')
                self.stage.status('ready','Ready to call')
            self.input.setPlaceholderText('Message '+self.speaker+' or ask to search the web…')
            self.input.setAccessibleName('Message '+self.speaker)
            self.transcript.setAccessibleName('Conversation with '+self.speaker)
            self.transcript.setPlaceholderText('Your conversation with '+self.speaker+' appears here.')
            self.file = self._conversation_file()
            self.load()
            self.wave_button.setVisible(faceless or self.stage.filmed)
            self._pace()
        finally:
            self._restoring = False

    def set_character(self, key):
        if key not in NAMES or key == self.character:
            return
        # Invalidate callbacks before placing any messages in the other chat.
        if self.voice.responding:
            self.voice.interrupt()
        self.cancel_reply()
        if self.preload_stop:
            self.preload_stop.set()
            self.preload_stop = self.preload_done = None
        self.wait_clock.stop()
        self._release_call_model()
        self.save()
        self.character = key
        self.history = []
        self.last_hands = self.hand_entry = self.shown_hands = None
        self.hand_picker.hide()
        self.explicit = self.voice_entry = self.turn_model_label = None
        self.direction = Direction()
        self.actions = []
        self.retry_text = ''
        self.retry_button.hide()
        self.info.setText('On this device')
        self.warn('')
        self._restore_character()
        self.draw_transcript()
        self.save()
        if self.voice.active:
            if self.voice.output.warm_preference != self.voice.output.preference:
                self.voice.output.stop(close=True)
                self.voice.output.warm()
            self.warm_model()
        self.input.setFocus()

    def _list_title(self):
        rows=(task_checklist.saved(self.todo) or {}).get('steps',[])
        count=sum(row['status']=='completed' for row in rows)
        self.list_toggle.setText(f'To-do list   ·   {count} of {len(rows)} checked')
        self.list_toggle.setVisible(bool(rows))
        self.items.setVisible(bool(rows) and self.list_toggle.isChecked())

    def _show_items(self):
        rows=(task_checklist.saved(self.todo) or {}).get('steps',[])
        self.items.clear()
        for n,row in enumerate(rows,1):
            item=QListWidgetItem(f"{n}. {row['step']}")
            item.setCheckState(Qt.Checked if row['status']=='completed' else Qt.Unchecked)
            item.setToolTip(row['step'])
            self.items.addItem(item)
        self._list_title()

    def _check_item(self,item):
        index=self.items.row(item)
        if index>=0:
            task_checklist.apply(self.todo,('done' if item.checkState()==Qt.Checked else 'undo',index+1))
            self._list_title()
            self.save()

    def _wait_status(self):
        now=time.monotonic()
        if self.preload_done and not self.preload_done.is_set() and self.loading_started is not None:
            elapsed=now-self.loading_started
            label='Starting the local model'
        elif self.stop_event and self.turn_started is not None and self.first_text_seconds is None:
            elapsed=now-self.turn_started
            label='Waiting for '+self.turn_model_label if self.turn_model_label else 'Working on your question'
        elif self.voice_turn==self.serial and self.voice.responding and self.first_voice_seconds is None:
            elapsed=now-self.turn_started
            label='Rendering the first spoken phrase'
        else:
            self.wait_clock.stop()
            return
        if elapsed>=3:
            tip=' · Local gestures still work' if elapsed>=8 else ''
            self.info.setText(f'{label} · {int(elapsed)}s{tip}')

    def _voice_ready(self, _track):
        if (self.voice_turn!=self.serial or self.first_voice_seconds is not None
                or not self.voice.active or not self.voice.responding or self.turn_started is None):
            return
        self.first_voice_seconds=round(time.monotonic()-self.turn_started,2)
        self.info.setText(f'{self.turn_model_label or "On this device"}  ·  Voice started in {self.first_voice_seconds:g}s')
        if self.voice_entry is not None:
            self.voice_entry['first_voice_seconds']=self.first_voice_seconds
            self.save()
            self.draw_transcript()

    def _retry(self):
        if self.retry_text and not self.stop_event:
            self.submit(self.retry_text)

    def set_agent(self, key, *, restore=False):
        key=agent_key(key)
        self.agent_buttons[key].setChecked(True)
        self.stage.call_agent=key
        agent=AGENTS[key]
        if not restore:
            if (self.mood.currentData()=='auto' and self.stage.motion and not self.stage.hand_steps
                    and not self.stop_event and not self.voice.responding):
                self.stage.expression(agent.mood,brief=True)
            self.save()
        self.stage.update()

    def _choose_hands(self):
        if self.last_hands is not None:
            self.hand_picker.set_pose(self.last_hands)
        self.hand_picker.show()
        self.hand_picker.right.setFocus()

    def _hand_presented(self,serial,pose):
        # A queued command is not proof that the caller's window rendered it.
        if serial!=self.stage.hand_serial or not self.stage.hand_steps:
            return
        self.shown_hands=pose
        entry=self.hand_entry
        if entry is not None and self.history and self.history[-1] is entry:
            self.hand_entry=None
            entry['content']='Displayed · '+pose.description()
            if self.stage.keep_pose:
                entry['content']+=' · Say “Hands down” to finish.'
            self.save()
            self.draw_transcript()

    def _build_hands_menu(self):
        hands=self.hands_menu
        self.hand_menus=[hands]
        hands.setToolTip('The character faces you. Their right hand appears on your left.')
        for side in ('left','right','both'):
            title = 'Both hands' if side == 'both' else f'{side.title()} hand'
            menu = hands.addMenu(title)
            self.hand_menus.append(menu)
            for n in range(6):
                label = 'Fist' if not n else f'{n} finger' + ('s' if n != 1 else '')
                prompt = f'Show {n} fingers on {side} hand' + ('s' if side == 'both' else '')
                menu.addAction(label,lambda checked=False,p=prompt:self.submit(p))
        for title,prompt in [('Left arm, then right','Raise your left arm then your right arm'),
                             ('Count to five','Count to five on your fingers'),
                             ('Count to ten','Count to ten on your fingers'),
                             ('Count down','Count down from five to one'),('Lower hands','Hands down')]:
            hands.addAction(title,lambda checked=False,p=prompt:self.submit(p))
        hands.addSeparator()
        hands.addAction('Set both hands…',self._choose_hands)
        hands.addAction('Right 2 · Left 3',lambda:self.submit('Show two fingers on one hand and three on the other'))
        hands.addAction('Right 2 · Left 1',lambda:self.submit('Show two fingers on the right hand and one on the left'))
        swap = hands.addAction('Switch hands',lambda:self.submit('Switch hands'))
        repeat = hands.addAction('Hold that pose again',lambda:self.submit('Repeat that gesture'))
        def refresh():
            swap.setEnabled(bool(self.last_hands))
            repeat.setEnabled(bool(self.last_hands))
        hands.aboutToShow.connect(refresh)
        refresh()

    def _tools_menu(self):
        self.tools_menu.clear()
        self.tools_menu.addMenu(self.hands_menu)
        self.tools_menu.addSeparator()
        if self.connections:
            self.tools_menu.addAction('Connections…',lambda:self.submit('Open connections'))
        prepare=self.tools_menu.addAction('Warm up model before calling',self.warm_model)
        prepare.setEnabled(not self.voice.active and not self.stop_event and
                           (not self.preload_done or self.preload_done.is_set()))
        self.tools_menu.addSeparator()
        def draft(prompt):
            self.input.setText(prompt)
            self.input.setFocus()
            self.input.setCursorPosition(len(prompt))
        self.tools_menu.addAction('New to-do list…',lambda:draft('Make a to-do list: '))
        self.tools_menu.addAction('Show my list',lambda:self.submit('Show my to-do list'))
        if task_checklist.saved(self.todo):
            self.tools_menu.addAction('Next item',lambda:self.submit('What’s next on my to-do list?'))
            if self.code_draft:
                self.tools_menu.addAction('Draft remaining items in Code',lambda:self.submit('Ask Code to work on my to-do list'))
        for title,prompt in [('Search the web…','Search the web for '),
                             ('Check a GitHub build…','Check the latest GitHub build for '),
                             ('Last failed build…','Check the last failed build for ')]:
            self.tools_menu.addAction(title,lambda checked=False,p=prompt:draft(p))
        if self.create_in_studio:
            self.tools_menu.addAction('Create an image…',lambda:draft('Make an image of '))
            self.tools_menu.addAction('Create a video…',lambda:draft('Make a 5 second video of '))
        if self.code_draft:
            self.tools_menu.addAction('Ask Code to…',lambda:draft('Ask Code to '))
            run=self._recent_run()
            if run:
                self.tools_menu.addAction('Investigate build in Code',lambda:self.submit('Ask Code to investigate this build '+run))
        self.tools_menu.addSeparator()
        self.tools_menu.addAction('Check TalkToAi Code builds',lambda:self.submit('Check the latest build for TalkToAi Code'))
        self.tools_menu.addAction('Check this computer',lambda:self.submit('Check my PC and tools'))
        self.tools_menu.addAction('Repeat the last answer',lambda:self.submit('Say that again'))
        again=self.tools_menu.addAction('Show sources again',lambda:self.submit('Show me those sources again'))
        again.setEnabled(bool(_recent_sources([*self.history,{}])))

    def _recent_run(self):
        return _last_run([*self.history,{}])

    def _speech_timing(self,ms):
        self.stage.set_lip_offset(ms)
        self.save()

    def _test_speech(self):
        if self.voice.active and not self.stop_event and not self.voice.responding:
            self.voice.begin_reply()
            self.voice.feed('Maybe. Blue balloons, five red flowers, and a really big smile.')
            self.voice.finish()

    def _ultra_motion(self):
        self.motion.setChecked(True)
        if self.stage.faceless:
            self.effects.setChecked(True)
        else:
            self.stage.set_procedural(False)
            self.wave_button.show()
            self.stage.set_original_speech(True)
            self.stage.set_close_camera(True)
        self.stage.set_responsive(True)
        self.stage.set_live(True)
        self.stage.set_low_power(False)
        self.save()

    def _live_option(self):
        option = self.video_menu.addAction('Live motion · follow the conversation')
        option.setCheckable(True)
        option.setEnabled(self.stage.rigs[self.stage.faceless].available)
        option.setChecked(self.stage.live_motion and option.isEnabled())
        option.toggled.connect(self.stage.set_live)
        option.toggled.connect(self.save)

    def _video_menu(self):
        self.video_menu.clear()
        if self.stage.faceless:
            ultra = self.video_menu.addAction('Ultra motion · 30 fps', self._ultra_motion)
            ultra.setCheckable(True)
            ultra.setChecked(self.stage.live_mode and self.stage.effects and self.stage.responsive
                             and not self.stage.low_power)
            self._live_option()
            self.video_menu.addSeparator()
            reactions = self.video_menu.addAction('React to speech and listening')
            reactions.setCheckable(True)
            reactions.setChecked(self.stage.responsive)
            reactions.toggled.connect(self.stage.set_responsive)
            reactions.toggled.connect(self.save)
            light = self.video_menu.addAction('Voice-responsive lighting')
            light.setCheckable(True)
            light.setChecked(self.effects.isChecked())
            light.toggled.connect(self.effects.setChecked)
            economy = self.video_menu.addAction('Low power · 15 fps')
            economy.setCheckable(True)
            economy.setChecked(self.stage.low_power)
            economy.toggled.connect(self.stage.set_low_power)
            economy.toggled.connect(self.save)
            self.video_menu.addSeparator()
            for key, title in zero_motion.LABELS.items():
                action = self.video_menu.addAction(title, partial(self.submit, title))
                action.setEnabled(zero_motion.available(key))
            self.video_menu.addAction('Count to ten', lambda:self.submit('Count to ten on your fingers'))
            return
        procedural = self.video_menu.addAction('Use 3D avatar')
        procedural.setCheckable(True)
        procedural.setChecked(self.stage.procedural)
        procedural.toggled.connect(self.stage.set_procedural)
        procedural.toggled.connect(self.wave_button.setHidden)
        procedural.toggled.connect(self.save)
        ultra = self.video_menu.addAction('Ultra motion · HD video and timed speech', self._ultra_motion)
        ultra.setCheckable(True)
        ultra.setChecked(self.stage.live_mode and self.stage.filmed and self.stage.original_speech
                         and self.stage.close_camera and self.stage.responsive and not self.stage.low_power)
        self._live_option()
        gestures = self.video_menu.addMenu('Gestures')
        gestures.setEnabled(self.stage.filmed)
        for title in ('Wave','Nod','Thumbs up','Shrug','Dance'):
            gestures.addAction(title, partial(self.submit, title))
        self.video_menu.addSeparator()
        camera=self.video_menu.addAction('Portrait camera · closer HD framing')
        camera.setCheckable(True)
        camera.setChecked(self.stage.close_camera)
        camera.setToolTip('Uses the original close-up performances. Low power and GPU lip sync use wide video.')
        camera.toggled.connect(self.stage.set_close_camera)
        camera.toggled.connect(self.save)
        responsive=self.video_menu.addAction('Responsive portrait · listening reactions and speech detail')
        responsive.setCheckable(True)
        responsive.setChecked(self.stage.responsive)
        responsive.toggled.connect(self.stage.set_responsive)
        responsive.toggled.connect(self.save)
        timing=self.speech_menu
        timing.clear()
        self.video_menu.addMenu(timing)
        timing.setEnabled(self.stage.responsive and self.stage.original_speech and
                          not self.stage.procedural and self.stage.motion)
        demo=timing.addAction('Test lip sync' if self.voice.active else 'Start a call to test lip sync',
                              self._test_speech)
        demo.setEnabled(self.voice.active and not self.stop_event and not self.voice.responding)
        timing.addSeparator()
        for ms in (0,40,80,120,-40,-80,-120):
            label='Automatic timing' if not ms else f'Move lips {abs(ms)} ms '+('earlier' if ms>0 else 'later')
            action=timing.addAction(label)
            action.setCheckable(True)
            action.setChecked(ms==self.stage.film.offset_ms)
            action.triggered.connect(lambda _,value=ms:self._speech_timing(value))
        economy=self.video_menu.addAction('Low power · 15 fps, pause GPU lip sync')
        economy.setCheckable(True)
        economy.setChecked(self.stage.low_power)
        economy.toggled.connect(self.stage.set_low_power)
        economy.toggled.connect(self.save)
        self.video_menu.addSeparator()
        original=self.video_menu.addAction('Use audio-paced filmed performance')
        original.setCheckable(True)
        original.setChecked(self.stage.original_speech)
        original.toggled.connect(self.stage.set_original_speech)
        original.toggled.connect(self.save)
        self.video_menu.addAction('Set up local MuseTalk video…',self.setupVideo)
        gpu=self.video_menu.addAction('Use live GPU lip sync when installed')
        gpu.setCheckable(True)
        gpu.setChecked(self.stage.live_gpu)
        gpu.setEnabled(not self.stage.low_power)
        economy.toggled.connect(gpu.setDisabled)
        gpu.toggled.connect(self.stage.use_live_gpu)
        gpu.toggled.connect(self.save)
        self.video_menu.addAction('Import a performance video…',self.choose_clip)
        if self.stage.procedural:
            original.setEnabled(False)
            gpu.setEnabled(False)
            return
        self.video_menu.addSeparator()
        for key,title in GESTURES.items():
            if key!='idle' and self.stage.deck.available(key):
                self.video_menu.addAction(title,lambda checked=False,k=key:self.stage.perform([k]))

    def choose_clip(self):
        self.leave()
        roles=list(GESTURES)
        label,ok=QInputDialog.getItem(self,'Performance video','When should AI Person play this clip?',list(GESTURES.values()),0,False)
        if not ok:
            return
        path,_=QFileDialog.getOpenFileName(self,'Choose a performance video','','Video (*.mp4 *.webm *.mov *.m4v)')
        if not path:
            return
        key=roles[list(GESTURES.values()).index(label)]
        self.videos.setEnabled(False)
        self.warn('Importing performance video…')
        def copy():
            try:
                import_clip(self.state,key,path)
            except (OSError,ValueError) as exc:
                self.events.imported.emit(key,str(exc))
            else:
                self.events.imported.emit(key,'')
        threading.Thread(target=copy,daemon=True).start()

    @Slot(str,str)
    def _clip_imported(self,key,error):
        self.videos.setEnabled(True)
        self.warn(error)
        if error:
            return
        self.stage.deck.custom=imported(self.state)
        self.stage.set_live(self.stage.live_motion)
        self.stage.mouths.pop(key,None)
        if self.stage.isVisible() and self.stage.motion and self.stage.filmed:
            self.stage.deck.start()
            if key!='idle':
                self.stage.perform([key])

    def load(self):
        try:
            data = json.loads(self.file.read_text(encoding='utf-8')) if self.file.exists() else {'messages':[]}
            if not isinstance(data,dict) or not isinstance(data.get('messages'),list):
                raise ValueError('Invalid conversation')
            self.history = [m for m in data['messages'] if isinstance(m,dict) and m.get('role') in ('user','assistant') and isinstance(m.get('content'),str)]
            self.todo=task_checklist.restore_call(self.state,data.get('todo'))
            self._show_items()
            default = (ZERO_MODEL if self.character == ZERO else PERSON_MODEL) if self.zero_edition else 'auto'
            self.choice.setCurrentIndex(max(0,self.choice.findData(data.get('model',default))))
            self.style_choice.setCurrentIndex(max(0,self.style_choice.findData(data.get('call_style','natural'))))
            self.set_agent(data.get('call_agent'),restore=True)
            self.effects.setChecked(data.get('effects', True) is not False)
            self.stage.set_effects(self.effects.isChecked())
            self.controls.headset.setChecked(data.get('headphones') is True)
            self.captions.setChecked(data.get('captions', True) is not False)
            for action in self.controls.voices.actions():
                if action.data()==data.get('voice','bm_george' if self.character==ZERO else 'auto'):
                    action.setChecked(True)
                    self.voice.output.preference = action.data()
            self.motion.setChecked(data['motion'] if isinstance(data.get('motion'), bool) else self._initial_motion)
            self.stage.set_low_power(data.get('low_power') is True)
            self.stage.set_close_camera(data.get('close_camera', True) is not False)
            self.stage.set_responsive(data.get('responsive', True) is not False)
            self.stage.set_live(data.get('live_motion', True) is not False)
            self.stage.set_lip_offset(data.get('lip_offset_ms'))
            self.stage.use_live_gpu(data.get('live_gpu',True) is not False)
            self.stage.set_original_speech(data.get('original_speech',True) is not False)
            self.stage.set_procedural(data.get('procedural') is True)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, UnicodeError):
            self.warn('The saved conversation could not be read. The previous file will be kept.')
            if self.file.is_file():
                self.file = self.file.with_name(f'{self.file.stem}-recovered-{time.time_ns()}.json')

    def save(self, *_):
        if self._restoring:
            return
        data = dict(messages=self.history,model=self.choice.currentData(),call_style=self.style_choice.currentData(),
                    captions=self.captions.isChecked(),headphones=self.controls.headset.isChecked(),
                    voice=self.voice.output.preference,motion=self.motion.isChecked(),live_gpu=self.stage.live_gpu,
                    original_speech=self.stage.original_speech,procedural=self.stage.procedural,low_power=self.stage.low_power,
                    close_camera=self.stage.close_camera,call_agent=self.stage.call_agent,effects=self.effects.isChecked(),
                    responsive=self.stage.responsive,lip_offset_ms=self.stage.film.offset_ms,
                    live_motion=self.stage.live_motion,
                    todo=(task_checklist.saved(self.todo) or {}).get('steps',[]))
        try:
            atomic_write(self.file,json.dumps(data,ensure_ascii=False).encode('utf-8'))
            if getattr(self,'_saved_character',None) != self.character:
                atomic_write(self.character_file, self.character.encode('utf-8'))
                self._saved_character = self.character
        except OSError as exc:
            self.warn('Could not save this conversation. '+str(exc))

    def warn(self, text):
        if text:
            self.focus_video.setChecked(False)
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def new_chat(self):
        self.leave()
        self.last_hands = None
        self.shown_hands = self.hand_entry = None
        self.hand_picker.hide()
        if self.history:
            try:
                self.file.rename(self.file.with_name(f'{self.file.stem}-{time.time_ns()}.json'))
            except OSError as exc:
                self.warn('Could not archive the previous conversation. '+str(exc))
                return
        self.history = []
        self.todo=task_checklist.restore_call(self.state)
        self._show_items()
        self.retry_text=''
        self.retry_button.hide()
        self.file = self._conversation_file()
        self.input.clear()
        self.info.setText('On this device')
        self.focus_video.setChecked(False)
        self.warn('')
        self.stage.expression('neutral')
        self.draw_transcript()
        self.save()

    def select_expression(self):
        self.stage.expression(self.mood.currentData() if self.mood.currentData()!='auto' else self.explicit or 'neutral')

    def warm_model(self):
        if self.preload_done and not self.preload_done.is_set():
            return
        self.preload_stop = threading.Event()
        done = self.preload_done = threading.Event()
        self.loading_started=time.monotonic()
        self.wait_clock.start()
        choice, stop, default = self.choice.currentData(), self.preload_stop, self.native_default
        character = self.character
        self.info.setText('Warming up the call model… You can start talking now.')
        def warm():
            model=None
            try:
                ready = self._native_available(default if choice == 'auto' else choice)
                model=preload(self.state, choice, stop, ready, default,
                              self._acquire_native if self.native_profile else None,character=character)
            except (OSError, ValueError, RuntimeError, InterruptedError):
                pass
            finally:
                done.set()
                if not stop.is_set():
                    self.events.warmed.emit(done,model)
        threading.Thread(target=warm, daemon=True).start()

    @Slot(object,object)
    def _warmed(self,done,model):
        if done is self.preload_done and not self.stop_event:
            self.info.setText('Ready to talk  ·  '+model if model else 'Warm-up unavailable. Check the selected model in Models.')

    def toggle_call(self):
        if self.voice.active:
            self.leave()
        else:
            self.cancel_reply()
            self.warn('')
            self.warm_model()
            self.voice.start()
            if self.stage.motion:
                self.stage.warm_video()
                if self.stage.faceless or (self.stage.filmed and self.stage.deck.portrait):
                    self.stage.perform(['hello'])

    def _model_changed(self):
        if self._restoring:
            return
        self.info.setText('On this device')
        if self.preload_stop:
            self.preload_stop.set()
            self.preload_stop = self.preload_done = None
        if self.stop_event:
            self.cancel_reply()
        if self.voice.responding:
            self.voice.interrupt()
        self._release_call_model()
        self.save()
        if self.voice.active:
            self.warm_model()

    def _acquire_native(self, stop, notify, *edition):
        if stop.is_set():
            raise InterruptedError()
        self._native_in_call = True
        return self.native_profile(stop, notify, *edition)

    def _release_call_model(self):
        if self._native_in_call and self.native_release:
            self.native_release()
        self._native_in_call = False

    def set_native_default(self, model):
        # Refresh Auto after an install without overwriting a pinned call choice.
        self.native_default = model if model in NATIVE_QWEN_MODELS else DEFAULT_LOCAL_LARGE_MODEL

    def _native_available(self, choice):
        if choice in EDITIONS:
            return self.native_ready(choice) if self.native_profile else False
        return self.native_ready()

    def send_input(self):
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.submit(text)

    def _capture_status(self,phase,message):
        if self.voice.active and phase=='idle' and message.startswith('No speech was recognized'):
            self.controls.status.setToolTip('No words recognized. Watch the microphone level and try again.')

    def _live_words(self, phase, label):
        # Partial dictation is transient. Only the final utterance enters history.
        if phase == 'listening' and label.startswith('You · '):
            self.live_caption = label
        elif phase == 'speaking' and self.voice.output.current:
            self.live_caption = self.speaker+' · ' + self.voice.output.current[1]
        elif phase != 'waiting_audio' or not self.voice.responding:
            self.live_caption = ''
        self._show_caption()

    def _show_caption(self):
        latest = self.history[-1] if self.history else {}
        caption = self.part or latest.get('content', '')
        prefix = self.speaker if self.part or latest.get('role') == 'assistant' else 'You'
        tail = caption[-190:].split(' ', 1)[-1] if len(caption) > 190 else caption
        text = self.live_caption or (prefix + ' · ' + tail if tail else '')
        self.caption.setText(text if len(text)<=210 else text[:6]+'… '+text[-194:])
        self.caption.setVisible(bool(text and self.captions.isChecked()))

    def call_control(self, text):
        from run_control import control_intent
        from hand_actions import (Hands, hand_sequence, sequence_reference, missed_gesture, hand_clarification,
                                  keep_requested, last_missed_pose)
        body = _ZERO_ADDRESS.sub('',text).strip(' ,.!?')
        if character := requested_character(body):
            self.set_character(character)
            self.info.setText(NAMES[character]+' selected')
            if self.voice.active and not self.voice.responding:
                self.voice.begin_reply()
                self.voice.feed(NAMES[character]+' here.')
                self.voice.finish()
            return True
        from person_video import local_performance
        previous = self.last_hands
        playing = self.stage.hand_steps
        if len(playing)>1:
            previous = sequence_reference(body,playing,self.stage.presented_hand)
        missed=missed_gesture(body)
        if missed and previous is None:
            previous=last_missed_pose(self.history)
        poses = (previous,) if missed and previous else hand_sequence(body, previous)
        cue = () if poses or (self.stage.procedural and not self.stage.faceless) else local_performance(text)
        if self.stage.faceless and not poses:
            cue = zero_motion.direction(text) or cue
        if cue and self.stage.filmed and not all(self.stage.deck.available(k) for k in cue):
            cue = ()
        clarify='' if poses or cue else hand_clarification(body)
        keep=missed or keep_requested(body) or (self.stage.keep_pose and bool(playing) and
            body.lower() in ('switch hands','swap hands','now the other hand','other hand'))
        selected = requested_agent(body)
        effect = re.fullmatch(r'(?:(?:turn|switch) )?(?:video )?effects (on|off)(?: please)?',body,re.I)
        style = requested_style(text)
        replay = re.fullmatch(r'(?:please )?(?:say that again|repeat (?:that|your last (?:reply|answer)))(?: please)?',body,re.I)
        stop = control_intent(body) == 'stop' or body.lower()=='stop zero'
        checklist=task_checklist.call_command(self.todo,body)
        if not (style or replay or stop or poses or cue or selected or effect or checklist or clarify):
            return False
        self.hand_entry=None
        self.voice_turn=None
        running = self.stop_event is not None or self.voice.responding or bool(self.stage.hand_steps) or self.stage.priority
        if self.voice.responding:
            self.voice.interrupt(keep_mic=True)
        elif self.stop_event:
            self.cancel_reply()
        self.live_caption = ''
        if stop or self.stage.hand_steps or self.stage.priority:
            self.stage.interrupt()
        if checklist:
            answer=task_checklist.call_answer(self.todo,checklist,self.history)
            self.list_toggle.setChecked(True)
            self._show_items()
            self.focus_video.setChecked(False)
        elif selected:
            self.set_agent(selected)
            answer='Back to my usual tone.' if selected=='zero' else AGENTS[selected].greeting
        elif effect:
            self.effects.setChecked(effect[1].lower()=='on')
            answer='Effects on.' if self.effects.isChecked() else 'Effects off.'
        elif cue:
            self.last_hands=None
            if self.stage.faceless and any(k not in zero_motion.LABELS for k in cue):
                answer='That sequence is unavailable for Agent Zero. Try “Wave, then nod” or open Video options.'
            elif not self.stage.motion:
                answer='Turn on Motion to see recorded gestures.'
            else:
                accepted=self.stage.perform(cue)
                titles=zero_motion.LABELS if self.stage.faceless else GESTURES
                answer=('Playing · '+' → '.join(titles[k] for k in accepted)
                        if accepted else 'The video player is not ready. Try enabling Motion again.')
        elif poses:
            if poses == (Hands(),):
                self.last_hands = None
                self.shown_hands = None
                answer = 'Hands down.'
            elif not self.stage.motion:
                answer = 'Turn on Motion to see hand gestures.'
            else:
                self.last_hands = poses[-1]
                self.stage.show_hands(poses,keep=keep)
                self.hand_picker.set_pose(poses[-1])
                if keep:
                    self.hand_picker.show()
                if len(poses)>3 and all(poses[i]!=poses[i-1] for i in range(1,len(poses))):
                    totals=[sum(n or 0 for n in step) for step in poses]
                    answer = 'Finger count · ' + ' → '.join(map(str,totals))
                else:
                    answer = 'Hand request · ' + ' → '.join(step.description() for step in poses)
        elif clarify:
            self.last_hands = None
            self._choose_hands()
            answer=clarify
        elif style:
            self.style_choice.setCurrentIndex(self.style_choice.findData(style))
            answer = {'natural':'Back to normal.', 'quick':'Short and sweet. Got it.',
                      'playful':'Deal. I’ll loosen up a bit.', 'deep':'Sure, I’ll go into more detail.'}[style]
        elif stop:
            self.last_hands = None
            self.shown_hands = None
            answer = 'Stopped.' if running else 'I’m here. Nothing is running in this call.'
        else:
            answer = next((item['content'] for item in reversed(self.history) if item.get('role')=='assistant'
                           and not item.get('interrupted') and item.get('source')!='app'), 'There’s no complete answer to repeat yet.')
        self.history.extend([{'role':'user','content':text,'source':'app'},
                             {'role':'assistant','content':answer,'source':'app','call_agent':self.stage.call_agent}])
        if len(poses)==1 and self.stage.hand_steps:
            self.hand_entry=self.history[-1]
        self.save()
        self.draw_transcript()
        if self.voice.active:
            if stop or poses or cue:
                self.voice.set_phase('ready','Stopped' if stop else 'Ready')
                QTimer.singleShot(0,self.voice.listen)
            else:
                self.voice.begin_reply()
                self.voice.feed(answer.split('. ',1)[0]+'. The list is on screen.'
                                if checklist and len(answer)>240 and task_checklist.saved(self.todo) else answer)
                self.voice.finish()
        else:
            self.controls.show_state('ready','Ready to call')
            self.stage.status('ready','Ready to call')
        return True

    def submit(self, text):
        section=connection_requests.pasted_secret(text)
        setup=(section,'token' if section=='github' else '') if section else connection_requests.request(
            _ZERO_ADDRESS.sub('',text),call=True)
        if section or (setup and self.connections):
            self.leave()
            self.input.clear()
            self.retry_text=''
            self.retry_button.hide()
            if section:
                self.warn('Key removed before sending. Use a private field in Connections.')
            if self.connections:
                self.connections(*setup)
            return
        text = clean_run_links(text)
        if self.call_control(text):
            return
        self.retry_text=''
        self.retry_button.hide()
        self.last_hands = None
        self.hand_entry = None
        if self.stage.hand_steps or self.stage.priority:
            self.stage.interrupt()
        self.turn_repo = ''
        match=_CODE_BRIEF.fullmatch(text.strip()) if self.code_draft else None
        if match and match[1].strip():
            if self.stop_event or self.voice.responding:
                self.cancel_reply()
                self.voice.interrupt()
            brief=match[1].strip()
            if re.fullmatch(r'work on (?:my|the) to[ -]?do list[.?! ]*',brief,re.I):
                remaining=[row['step'] for row in (task_checklist.saved(self.todo) or {}).get('steps',[])
                           if row['status']!='completed']
                if not remaining:
                    self.warn('There are no remaining items to draft.')
                    return
                brief='Work on these items in order and verify the results.\n'+'\n'.join('- '+s for s in remaining)
            if re.search(r'\b(?:this|that) (?:build|run|workflow)\b',brief,re.I) and 'https://' not in brief:
                run=self._recent_run()
                if run:
                    brief+=' '+run
            self.history.append({'role':'user','content':text})
            detail=self.code_draft(brief)
            self.history.append({'role':'assistant','content':detail})
            self.save()
            self.draw_transcript()
            if self.voice.active:
                QTimer.singleShot(0,self.voice.listen)
            return
        if self.create_in_studio:
            brief = re.sub(r'^\s*(?:hey\s+)?zero[\s,:!–—-]+', '', text, flags=re.I).strip()
            # Voice recognizers may spell the format out rather than returning "3D".
            brief = re.sub(r'\b(?:three[ -]d|3 d)\b', '3D', brief, flags=re.I)
            if media_request(brief) or requests_new_blender_scene(brief):
                if self.stop_event or self.voice.responding:
                    self.cancel_reply()
                    self.voice.interrupt()
                self.history.append({'role':'user','content':text})
                detail = self.create_in_studio(brief)
                self.history.append({'role':'assistant','content':detail})
                self.save()
                self.draw_transcript()
                if self.voice.active:
                    QTimer.singleShot(0, self.voice.listen)
                return
        if self.stop_event or self.voice.responding:
            self.cancel_reply()
            self.voice.output.stop()
        self.warn('')
        if task_checklist.call_plan(self.todo,_ZERO_ADDRESS.sub('',text)):
            self._show_items()
        from hand_actions import invites_demo, mixed_gesture
        self.explicit = None if self.stage.faceless else requested_mood(text)
        self.select_expression()
        alongside=mixed_gesture(text)
        self.invited_demo=bool(self.stage.motion and not alongside and invites_demo(text))
        # The bundled performance videos contain just one numbered clip.
        # Do not play a partial match from a longer finger instruction.
        actions=self.actions=[a for a in actions_for(text) if a not in ('one','two','three','four','five')]
        from person_stage import MOOD_CLIPS
        gestures=[key for key in GESTURES if self.stage.filmed
                  and key not in ('idle','thinking','speaking','hello','goodbye','clarify') and self.stage.deck.available(key)]
        moods=[key for key in MOODS if self.stage.procedural or key=='neutral' or MOOD_CLIPS.get(key,key) in gestures]
        if self.stage.faceless:
            gestures, moods = [k for k in zero_motion.LABELS if zero_motion.available(k)], []
        performance_note = ('Voice call is active.' if self.voice.active else 'This turn is typed. Voice call is off.')
        if self.create_in_studio:
            performance_note += ' A direct request for an image, video or Blender 3D scene opens a creation task in Studio.'
        if self.code_draft:
            performance_note += ' Say “Ask Code to” followed by a task to prepare an editable draft in Code. The caller reviews and sends it.'
        if self.voice.active:
            performance_note += ' Microphone is muted.' if self.voice.muted else ' Microphone input is enabled.'
        if self.stage.motion:
            performance_note += ' Available silent cues: '+', '.join(dict.fromkeys([*moods,*gestures,'one','two','three','four','five']))+'.'
            performance_note += (' The app animates black-gloved hands locally for direct instructions like '
                                 '“Raise your left arm”, “Show four fingers” and “Count to ten on your fingers”. '
                                 'Left and right are yours as you face the caller. You cannot see their hands. '
                                 'Only when invited to perform, a single initial cue [one], [two], [three], [four] or [five] raises that many fingers. '
                                 'Never describe a gesture as performed '
                                 'without a player confirmation. For a missed request suggest the Hands menu '
                                 'or a short direction such as “Show two fingers”.')
            if self.shown_hands and not alongside:
                performance_note+=' Last hand pose rendered earlier in this call: '+self.shown_hands.description()+'.'
        else:
            performance_note += ' Motion is off. Respond in words only.'
        if alongside and self.stage.motion:
            self.last_hands=alongside[-1]
            self.stage.show_hands(alongside)
            performance_note+=(' Hand animation requested locally. Answer the rest of the question '
                               'without narrating the gesture or claiming it was visible.')
        elif self.stage.faceless:
            actual=self.stage.perform(actions) if actions and self.stage.motion else []
            if actual:
                performance_note += ' The app started these actions: '+', '.join(actual)+'.'
            elif actions:
                performance_note += ' The requested action was unavailable.'
            performance_note += ' No face or lip sync. Do not invent actions outside the list.'
        elif self.stage.procedural and set(actions)-{'hello','goodbye'}:
            performance_note += ' The 3D portrait performs facial expressions. Filmed mode is needed for body gestures.'
            self.warn('Switch off the 3D avatar in Video options for filmed gestures.')
        elif not self.stage.procedural and actions:
            actual=self.stage.perform(actions,brief=actions in (['hello'],['goodbye']))
            missing=[GESTURES[a] for a in actions if a not in actual]
            if actual:
                performance_note+=' The video player accepted these visible actions: '+', '.join(GESTURES[a] for a in actual)+'.'
            if missing:
                performance_note+=' The video could not perform '+', '.join(missing)+'.'
                self.warn('Add a performance under Video options for '+', '.join(missing)+'.')
        self.direction = Direction()
        self.part = ''
        self.sources = []
        call_agent = self.turn_agent = self.stage.call_agent
        character = self.character
        if self.history and self.history[-1].get('failed') and self.history[-1].get('content')==text:
            self.history[-1].pop('failed',None)
        else:
            self.history.append({'role':'user','content':text})
        self.turn_started = time.monotonic()
        self.turn_metrics = {}
        self.turn_model_label = None
        self.first_text_seconds = None
        self.first_voice_seconds = None
        self.voice_entry = None
        self.save()
        self.draw_transcript()
        self.serial += 1
        serial = self.serial
        self.voice_turn = serial if self.voice.active else None
        self.wait_clock.start()
        stop = self.stop_event = threading.Event()
        if self.voice.active:
            self.voice.begin_reply()
        else:
            self.stage.status('thinking','Thinking')
        events = self.events
        def publish(kind, data):
            if not stop.is_set() and kind in ('status','model','model_wait','delta','message','sources','github_url','metrics'):
                events.event.emit(serial, kind, data)
        history, selection = [item for item in self.history if item.get('source')!='app'], self.choice.currentData()
        call_style = self.style_choice.currentData()
        github_context = self.github_context()
        warm_done = self.preload_done
        web_settings = self.web_settings()
        def work():
            try:
                ready = self._native_available(self.native_default if selection == 'auto' else selection)
                reply(self.state,history,selection,stop,publish,native_profile=self._acquire_native if self.native_profile else None,
                      native_ready=ready,native_default=self.native_default,warm_done=warm_done,performance_note=performance_note,
                      github_context=github_context,call_style=call_style,call_agent=call_agent,character=character,**web_settings)
            except Exception as exc:
                if not stop.is_set():
                    events.event.emit(serial,'error',str(exc) or type(exc).__name__)
            finally:
                if not stop.is_set():
                    events.event.emit(serial,'finished',None)
        threading.Thread(target=work,daemon=True).start()

    def take(self, mood, content):
        if (mood and not self.explicit and not self.actions and not self.stage.hand_steps
                and self.mood.currentData()=='auto'):
            if self.stage.live_mode:
                self.stage.expression(mood,brief=True)
            elif mood in MOODS:
                self.stage.expression(mood,brief=True)
            elif self.stage.motion and mood in ('one','two','three','four','five'):
                from hand_actions import hand_sequence
                poses=hand_sequence('show '+mood+' fingers')
                self.last_hands=poses[-1]
                self.stage.show_hands(poses)
                self.invited_demo=False
            elif self.stage.motion and self.stage.faceless and mood in zero_motion.LABELS:
                self.stage.perform([mood],brief=True)
            elif self.stage.motion and self.stage.filmed and mood not in ('speaking','hello','goodbye','clarify','thinking','idle') and self.stage.deck.available(mood):
                self.stage.perform([mood],brief=True)
        if content:
            if self.first_text_seconds is None and self.turn_started is not None:
                self.first_text_seconds = round(time.monotonic()-self.turn_started, 2)
            self.part += content
            if self.invited_demo and self.stage.motion and len(self.part)<=512:
                from hand_actions import offered_count
                poses=offered_count(self.part)
                if poses:
                    self.invited_demo=False
                    self.last_hands=poses[-1]
                    self.stage.show_hands(poses)
            self.voice.feed(content)
            if not self.flush.isActive():
                self.flush.start()

    @Slot(int,str,object)
    def _event(self, serial, kind, data):
        if serial!=self.serial:
            return
        if kind=='delta':
            self.take(*self.direction.feed(data))
        elif kind=='message':
            if not self.part and not self.direction.buffer:
                self.take(*self.direction.feed(data.get('content',''),final=True))
            self.take(*self.direction.feed('',final=True))
        elif kind=='model':
            title = {DEFAULT_LOCAL_MODEL:'OpenZero 1.7B',QWEN_LOCAL_MODEL:'Qwen3.6 35B A3B',QWEN4_MODEL:QWEN4_LABEL, **CALL_MODELS, **{k:v[0] for k,v in EDITIONS.items()}}.get(data,data)
            self.turn_model_label = title
            self.info.setText('On this device  ·  '+title)
        elif kind=='model_wait':
            if data.get('phase')=='waiting_for_first_response' and data.get('elapsed_seconds',0)>=8 and self.turn_model_label:
                self.info.setText(f"{self.turn_model_label}  ·  Waiting {int(data['elapsed_seconds'])}s for first text")
        elif kind=='status':
            self.controls.status.setText(str(data))
        elif kind=='metrics':
            self.turn_metrics = {k:data[k] for k in ('load_seconds','prompt_seconds','tokens_per_second')
                                 if isinstance(data.get(k),(float,int))}
        elif kind=='sources':
            self.focus_video.setChecked(False)
            self.sources = data
        elif kind=='github_url':
            self.turn_repo = data
        elif kind=='error':
            self.warn(data)
            if not self.part.strip() and self.history and self.history[-1]['role']=='user':
                self.history[-1]['failed']=True
                self.retry_text=self.history[-1]['content']
                self.retry_button.show()
                self.info.setText('No answer received · retry or change the model')
        elif kind=='finished':
            self.stop_event = None
            self.take(*self.direction.feed('',final=True))
            if self.part.strip():
                entry = {'role':'assistant','content':self.part.strip()}
                if self.turn_agent!='zero':
                    entry['call_agent']=self.turn_agent
                if self.first_text_seconds is not None:
                    entry['first_text_seconds'] = self.first_text_seconds
                    if self.turn_model_label:
                        self.info.setText(f'{self.turn_model_label}  ·  First text in {self.first_text_seconds:g}s')
                if self.sources:
                    entry['sources'] = self.sources
                if self.turn_repo:
                    entry['github_url'] = self.turn_repo
                    self.info.setText('Checked GitHub Actions  ·  Open the run below')
                elif self.sources and not self.turn_model_label:
                    self.info.setText('Sources from this conversation')
                elif not self.turn_model_label and (not self.preload_done or self.preload_done.is_set()):
                    self.info.setText('On this device')
                if self.turn_model_label:
                    entry['model_label'] = self.turn_model_label
                    if self.turn_metrics:
                        entry['timings']=self.turn_metrics
                if self.first_voice_seconds is not None:
                    entry['first_voice_seconds']=self.first_voice_seconds
                self.voice_entry=entry
                self.history.append(entry)
            self.part = ''
            self.sources = []
            self.save()
            self.draw_transcript()
            if self.voice.active:
                self.voice.finish()
            else:
                self.controls.show_state('ready','Ready to call')
                self.stage.status('ready','Ready to call')

    def cancel_reply(self):
        self.serial += 1
        self.voice_turn=None
        self.voice_entry=None
        if self.stop_event and not self.part.strip() and self.history and self.history[-1]['role']=='user':
            self.history[-1]['superseded']=True
            self.save()
        self.live_caption = ''
        self.stage.interrupt()
        if self.stop_event:
            self.stop_event.set()
        self.stop_event = None
        if self.part.strip():
            entry={'role':'assistant','content':self.part.strip(),'interrupted':True}
            if self.turn_agent!='zero':
                entry['call_agent']=self.turn_agent
            self.history.append(entry)
            self.save()
        self.part = ''
        self.sources = []
        self.draw_transcript()

    def leave(self):
        self.hand_entry=None
        self.shown_hands=None
        self.last_hands=None
        self.hand_picker.hide()
        self.wait_clock.stop()
        if self.preload_stop:
            self.preload_stop.set()
            self.preload_stop = self.preload_done = None
        self.cancel_reply()
        self.info.setText('On this device')
        self.voice.end()
        if self.stage.faceless:
            self.stage.interrupt()
        self.stage.neural.close()
        self.stage.playback(None)
        self._release_call_model()

    def hideEvent(self, event):
        if self.voice.active or self.stop_event:
            self.leave()
        else:
            self._release_call_model()
        super().hideEvent(event)

    def draw_transcript(self):
        latest = self.history[-1] if self.history else {}
        self._show_caption()
        bar = self.transcript.verticalScrollBar()
        bottom = bar.value() >= bar.maximum()-3
        pos = bar.value()
        history_key = (len(self.history), id(latest) if self.history else None)
        if (self.part and self._rendered_part and self._rendered_key == history_key
                and self.part.startswith(self._rendered_part)):
            suffix = self.part[len(self._rendered_part):]
            if suffix:
                cursor = QTextCursor(self.transcript.document())
                cursor.movePosition(QTextCursor.End)
                cursor.insertText(suffix)
                self._rendered_part = self.part
            bar.setValue(bar.maximum() if bottom else pos)
            return
        self._rendered_key, self._rendered_part = history_key, self.part
        entries = self.history[-80:] + ([{'role':'assistant','content':self.part,'call_agent':self.turn_agent}] if self.part else [])
        html = []
        for entry in entries:
            mine = entry['role']=='user'
            title, color = ('You','#acdacf') if mine else (self.speaker,'#e4bb82')
            key=agent_key(entry.get('call_agent'))
            if not mine and key!='zero':
                title += ' · '+AGENTS[key].name
                color = AGENTS[key].tint
            text = escape(entry['content']).replace('\n','<br>')
            interrupted = ' · interrupted' if entry.get('interrupted') else ''
            html.append(f'<p style="margin-top:12px;color:{color}"><b>{title}</b>{interrupted}</p><p style="color:#edf0ed">{text}</p>')
            if not mine and isinstance(entry.get('model_label'),str):
                detail = escape(entry['model_label'][:100])
                seconds = entry.get('first_text_seconds')
                if isinstance(seconds,(float,int)):
                    detail += f' · First text in {seconds:g}s'
                voice_seconds=entry.get('first_voice_seconds')
                if isinstance(voice_seconds,(float,int)):
                    detail += f' · Voice in {voice_seconds:g}s'
                stats=entry.get('timings')
                if isinstance(stats,dict) and isinstance(stats.get('tokens_per_second'),(float,int)) and stats['tokens_per_second']>0:
                    detail+=f" · {stats['tokens_per_second']:g} tokens/s"
                html.append(f'<p style="font-size:small;color:#9cb6ca">{detail}</p>')
            sources = entry.get('sources')
            if not mine and isinstance(sources, list):
                links = []
                for source in sources[:4]:
                    url = public_source_url(source.get('url')) if isinstance(source, dict) else None
                    if url:
                        label = escape(str(source.get('title') or url)[:140])
                        links.append(f'<a style="color:#78ddec" href="{escape(url)}">{label}</a>')
                if links:
                    html.append('<p>Sources<br>' + '<br>'.join(links) + '</p>')
        self.transcript.setHtml(''.join(html))
        bar.setValue(bar.maximum() if bottom else pos)
