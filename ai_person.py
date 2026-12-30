"""Zero's local AI Person workspace. Video, speech and the conversation run independently."""
from collections import deque
from functools import lru_cache, partial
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
from live_voice import LiveVoice, Phrases
from call_self_view import SelfView
import live_gestures
import task_checklist
import connection_requests
from call_speech import zmath_call as speech_decision
from local_inference_zm import zmath_call as inference_rule
from call_agents import AGENTS, agent_key, requested_agent
from chat_intent import (chat_web_query, media_clarification, media_request, neutral_greeting,
                         requests_new_blender_scene, spoken_portrait_brief)
from chat_web import lookup_chat_web, public_source_url
from github_connector import clean_run_links, workflow_report, workflow_request
from model_library import DEFAULT_LOCAL_MODEL, QWEN_LOCAL_MODEL
from qwen4_runtime import EDITIONS, NATIVE_QWEN_MODELS, QWEN4_LABEL, QWEN4_MODEL
from model_library import DEFAULT_LOCAL_LARGE_MODEL
from quantum_math import quantum_reply
from evidence_graph import evidence_reply
from person_stage import MOODS, PersonStage
from person_video import GESTURES
from session_store import atomic_write
from voice_call_bar import CallBar
import zchip_math
from zero_character import (CALL_MODELS, IDENTITY, INTRO, NAMES, ORIGINAL, PERSON_MODEL, ZERO, ZERO_MODEL,
                            introduction, requested_character, review_needed)


AGENT_PROFILE = Path(__file__).resolve().parent/'assets'/'zero-avatar'/'agent.json'
_ZERO_ADDRESS = re.compile(r'^\s*(?:(?:hi|hey|hello)\s+)?(?:(?:agent )?zero|ai person)\b[\s,:!–—-]+', re.I)
_WEB_CAPABILITIES = re.compile(
    r"(?:(?:can you|are you able to) (?:search|browse) the (?:web|internet)|"
    r"do you have (?:web|internet) access)[.!?]*", re.I,
)
_PERSON_INTRO = ('I’m the original AI person in TalkToAi Code. My expressions and gestures are animated '
                 'on your device. I can’t see you.')
_CALL_ABILITIES = 'I can help you debug code, explain ZMath or practise an interview with you.'
_GESTURE_TIP = 'With Motion on, try asking me to show three fingers.'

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
        match = re.match(r'^\[(?:(?:look|looks|looking|act|feel)\s+)?([a-z_]+)\]\s*', value, re.I)
        if match:
            cue = match[1].lower()
            if cue in MOODS or cue in GESTURES or cue in live_gestures.LABELS:
                return cue, value[match.end():]
        return None, self.buffer


def _local_call_models(records):
    return [r for r in records if not r.get("remote_host") and not r.get("remote_model")
            and not r["name"].lower().endswith((":cloud", "-cloud"))]


def pick_model(choice, records, hardware, residency, *, qwen4_ready=False, character=ORIGINAL):
    from auto_tune import measured_bytes
    from routing import matching_model
    from runtime_diagnostics import resident_model
    if choice in EDITIONS or choice in CALL_MODELS:
        return choice
    if choice in (DEFAULT_LOCAL_MODEL,QWEN_LOCAL_MODEL,QWEN4_MODEL,'qwen3.5:9b','qwen3:8b'):
        return choice
    # Filter remote records before ranking. Manual pins above never go
    # through the automatic hardware and residency comparison.
    records = _local_call_models(records)
    preferred = ZERO_MODEL if character == ZERO else PERSON_MODEL
    sizes = {}
    for row in records:
        name = row['name']
        if not any(v in name.lower() for v in ('embed','rerank','whisper',':cloud','-cloud')):
            sizes.setdefault(name, measured_bytes(row.get('size')) or 10**15)
    names = list(sizes)
    qwen = matching_model(names, QWEN_LOCAL_MODEL)
    resident = (resident_model(residency, qwen) or {}) if qwen else {}
    vram = max((measured_bytes(g.get('vram_bytes')) for g in hardware.get('gpus', [])),
               default=measured_bytes(hardware.get('vram_bytes')))
    # The dedicated personas can overuse a signature. Prefer the installed
    # generalist when both exist. The avatar itself remains the caller's choice.
    candidates = ('qwen3.5:9b' if 'qwen3.5:9b' in sizes else None,
                  preferred if choice == 'auto' and preferred in sizes else None,
                  QWEN4_MODEL if qwen4_ready else None, qwen,
                  matching_model(names, 'qwen3.5:9b') or matching_model(names, 'qwen3:8b'),
                  matching_model(names, DEFAULT_LOCAL_MODEL) or min(names, key=sizes.get, default=DEFAULT_LOCAL_MODEL))
    slot = inference_rule('call_model', [int(bool(n)) for n in candidates], measured_bytes(hardware.get('ram_bytes')),
                          vram, int(bool(hardware.get('unified_memory'))), measured_bytes(resident.get('size')),
                          measured_bytes(resident.get('size_vram')))
    return candidates[slot] if 0 <= slot < len(candidates) and candidates[slot] else candidates[-1]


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
    if choice == 'auto':
        records = _local_call_models(records)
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
    r"^\s*(?:(?:please|(?:agent )?zero|ai person|can you|could you|would you)\W+)*(?:repeat|quote|echo|say again|say that again|say after me)\b", re.I)
_TOOL_DEMO = re.compile(
    r"(?:^|[,.!?]\s*|\b(?:please|so|zero|can you|could you)\s+)(?:try|use|show me|demonstrate|demo)\s+"
    r"(?:out\s+)?(?:(?:some|a|one|your|the|a few|one of your)\s+)?tools?\b"
    r"(?:\s+(?:out|please|now|or something|for me))?[\s.!?,]*(?:explore a (?:little )?bit[.!?]*)?$", re.I)


def _words(text):
    text = re.sub(r'^\s*\[(?:(?:look|looks|looking|act|feel)\s+)?(' +
                  '|'.join((*MOODS, *GESTURES, *live_gestures.LABELS)) + r')\]\s*', '', text, flags=re.I)
    return ' '.join(re.findall(r'\w+', text.casefold()))


_REPEAT_FEEDBACK = re.compile(
    r"(?:(?:zero|but|okay|so)[, ]+)*(?:why (?:are|do) you|you(?:'re| are| need to stop)?|please stop|stop)\s+"
    r"(?:just |still )?(?:keep\s+)?repeat(?:ing|ed)?(?:\s+(?:the same (?:things?|answers?|replies|reply|"
    r"words?|stuff|line|phrase|response)|yourself|that|it))?"
    r"(?:\s+(?:again|and|over|are|you|how|broken|why|it|is|what's|wrong)|[,.!? ])*$", re.I)


# Some local fine-tunes change a greeting, name or finger cue, then reproduce
# the rest of a previous answer. Compare the ending after at most five opening
# words. A new ending or a change of quantity or polarity is significant.
_OPENING = 5
_FACTS = re.compile(r"\b(?:\w*\d\w*|no|not|never|yes|cannot|t|left|right|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b")


def _opening_facts(words):
    # In a call only the local renderer can confirm a hand pose. Changing a
    # claimed pose before repeating a long monologue is still a loop.
    words = re.sub(r'^(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten) fingers? up\b', '', words)
    words = re.sub(r'\b(?:agent|hello|hey|hi|i m|i am) zero\b', '', words)
    return _FACTS.findall(words)


def _same_ending(answer, previous):
    current, old = answer.split(), previous.split()
    longer = max(len(current), len(old))
    if min(len(current), len(old)) < 8 or abs(len(current) - len(old)) > _OPENING:
        return False
    shared = 0
    for left, right in zip(reversed(current), reversed(old)):
        if left != right:
            break
        shared += 1
    return (longer - shared <= _OPENING and zchip_math.call_overlap(shared, longer)
            and _opening_facts(answer) == _opening_facts(previous))


class _RecentReplies:
    """Use the same test for live speech, restored calls and loop feedback."""
    def __init__(self):
        self.exact = set()
        self.recent = deque(maxlen=10)

    def add(self, answer):
        size = len(answer.split())
        if size >= 4:
            self.exact.add(answer)
            if size >= 8:
                self.recent.append(answer)

    def matches(self, answer):
        return answer in self.exact or any(_same_ending(answer, old) for old in self.recent)

    def possible_prefix(self, prefix):
        if any(old.startswith(prefix) for old in self.exact):
            return True
        if not self.recent:
            return False
        # End on a partial token if necessary. Once no alignment can match,
        # release the buffered words and stream the rest with no further delay.
        parts = prefix.split(' ', _OPENING)
        if len(parts) <= _OPENING:
            return True
        tail = parts[-1]
        for old in self.recent:
            start = 0
            for _ in range(2 * _OPENING + 1):
                if old.startswith(tail, start):
                    return True
                start = old.find(' ', start) + 1
                if not start:
                    break
        return False


def _missed_question(history):
    """Recover the caller's last unanswered turn when they explicitly report a loop."""
    seen = _RecentReplies()
    pending = missed = None
    for turn in history[-22:-1]:
        if turn.get('role') == 'user':
            missed = pending = None
        if turn.get('failed') or turn.get('superseded') or turn.get('source') == 'app':
            continue
        text = turn.get('content', '')
        if turn.get('role') == 'user':
            pending = None if _ASK_TO_REPEAT.match(text) else text
        elif turn.get('role') == 'assistant' and pending:
            answer = _words(text)
            if not turn.get('interrupted'):
                missed = pending if seen.matches(answer) else None
                seen.add(answer)
            pending = None
    return missed


def _call_context(history, *, omit_intros=False):
    """Build model examples without modifying the conversation or its saved transcript."""
    recent_answers = _RecentReplies()
    scripted_pairs = set()
    context = []
    for i, turn in enumerate(history):
        if turn.get('failed') or turn.get('superseded'):
            continue
        if turn.get('role') == 'assistant':
            # The local call engines can copy an entire scripted exchange into
            # an unrelated answer. Remove only verified, adjacent identity pairs.
            pair = None
            if (omit_intros and i and context and context[-1] is history[i - 1]
                    and context[-1].get('role') == 'user' and not turn.get('interrupted')):
                from model_identity import about_question
                question = context[-1].get('content', '')
                topic = about_question(_ZERO_ADDRESS.sub('', question))
                if topic == 'intro' and turn.get('content') in (INTRO, _PERSON_INTRO):
                    context.pop()
                    continue
                # Deleting just a repeated answer leaves dangling questions
                # that the model adapter merges into the current user prompt.
                # Keep one verbatim pair for greetings and standalone app FAQs.
                if topic or neutral_greeting(question):
                    pair = (question, turn.get('content', ''))
                    if pair in scripted_pairs:
                        context.pop()
                        continue
            answer = _words(turn.get('content', ''))
            if turn.get('interrupted') or recent_answers.matches(answer):
                continue
            recent_answers.add(answer)
            if pair:
                scripted_pairs.add(pair)
        context.append(turn)
    return context


_STOCK_SIGNOFF = re.compile(r"\b(?:learn create build with zero|i (?:m|am) everywhere|"
                             r"(?:the path|the one) that does the most good|blackness given a voice)\b")
_OFFER = re.compile(r"^(?:shall i|want me to|should i|would you like (?:me to|another)|do you want me to)\b")
_CALL_SIGNATURE = re.compile(r"(?:i am|this is) (?:agent zero|(?:the original )?ai person)(?: in talktoai code)?")
_MORE_DETAIL = re.compile(
    r"^(?:shall i|want me to|would you like me to|do you want me to) "
    r"(?:explain|elaborate|go into|say more|tell you more|give you (?:an|another) example)\b")
_REQUESTS_QUESTION = re.compile(
    r"\b(?:ask|questions?|quiz|interview|follow[ -]?up|offer|role[ -]?play|dialogue|script)\b", re.I)
_KEEP_INTRO = re.compile(
    r"\b(?:repeat\w*|again|recite|quote\w*|verbatim|copy|exactly|introduc\w*|code|script|dialogue|"
    r"who (?:and what )?are you|tell me about yourself|your (?:name|avatar))\b", re.I)


# A caller can request identical text without using the word "repeat".
# Keep whole turns, including a prior answer, when the wording or layout
# is part of the task. Limit the span of paired instructions.
_LITERAL_REQUEST = re.compile(
    r"\b(?:quot(?:e\w*|ation\w*)|verbatim|exact words|word[ -]for[ -]word|"
    r"read\b.{0,96}\b(?:aloud|out loud|back)|once\b.{0,96}\bonce|twice|thrice|"
    r"(?:same|identical|matching|separate) (?:lines?|paragraphs?|sentences?|wording|text)|"
    r"(?:[2-9]|two|three|four|five|multiple|both) (?:times|lines|paragraphs|copies))\b", re.I | re.S)
_RECALL_OR_PRIVACY = re.compile(
    r"\b(?:earlier|previous\w*|remember\w*|before|recap|history|summary|summari[sz]\w*|replay|"
    r"first answer|last (?:answer|time)|did (?:you|I) say|quote\w*|verbatim|"
    r"said|transcript|camera|microphone|privacy|hear|see|watch|listen|yourself|avatar|"
    r"(?:who|what) are you|you (?:can|cannot|can['’]t)|poem|lyrics|story|translate\w*)\b", re.I)
_PROTECT_DETAIL = re.compile(
    r"\b(?:but|except|unless|however|although|if|warning\w*|caution\w*|risk\w*|danger\w*|"
    r"must|should|never|not|avoid|unsafe|correct\w*|urgent|emergency|dose\w*)\b|n['’]t\b", re.I)


def _without_replay_tail(answer, history):
    """Remove only a verified suffix of whole past turns, before both audio and captions."""
    if (len(answer) > 1600 or '\n' not in answer
            or any(mark in answer for mark in ('"', '“', '”', chr(96), '>', '*'))):
        return answer
    text = answer.strip()
    # Preserve original separators and punctuation within the fresh part.
    blocks = re.split(r'(\r?\n(?:[ \t]*\r?\n)+)', text)
    parts = [block.strip() for block in blocks[::2]]
    if not 2 <= len(parts) <= 16:
        return answer
    if any(not part or not part[0].isalnum() or '\n' in part or '\r' in part for part in parts):
        return answer
    # A separate failure mode repeats the entire fresh paragraph in the
    # model's final answer. Never infer this from overlapping stream chunks.
    if (parts[0].endswith(('.', '!', '?')) and len(parts[0].split()) >= 6
            and all(part == parts[0] for part in parts[1:])):
        return parts[0]
    if not history:
        return answer
    labels = []
    intro = None
    for part in parts:
        if part in (INTRO, _PERSON_INTRO) and part in history:
            if intro and part != intro:
                return answer
            intro = part
            labels.append(2)
        elif intro and len(part) >= 48 and intro.startswith(part):
            # The token limit can interrupt a second copy of the same intro.
            labels.append(3)
        elif part in history and not _PROTECT_DETAIL.search(part):
            labels.append(1)
        else:
            labels.append(0)
    keep = speech_decision('replay_prefix', labels)
    if keep < 0 or (keep and not parts[keep - 1].endswith(('.', '!', '?'))):
        return answer
    return ''.join(blocks[:2 * keep - 1]).rstrip() if keep else ''


def _phrase_key(text):
    return re.sub(r"\bi m\b", "i am", _words(text))


def _trigrams(words):
    return set(zip(words, words[1:], words[2:]))


def _reused_fragment(key, previous):
    """Detect a whole reply copied from inside a longer previous one."""
    words = key.split()
    if not 6 <= len(words) <= 100:
        return False
    grams = _trigrams(words)
    for old in previous:
        if not zchip_math.call_fragment(len(grams & _trigrams(old.split())), len(grams)):
            continue
        # Only withhold a literal excerpt, or one with a new filler. A changed
        # fact, direction, or word such as "not" may completely reverse meaning.
        excerpt = re.sub(r'^(?:well|alright|okay|sure|so) ', '', key)
        # Restrict matches to whole earlier sentences. Otherwise dropping a
        # leading condition or negation could turn a warning into its opposite.
        if excerpt == old or key == old:
            return True
    return False


def _fragments(text):
    """Index complete sentence boundaries and the whole spoken turn."""
    text = text[:2000]
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    return list(dict.fromkeys(_phrase_key(s) for s in (text, *parts) if s.strip()))


def _stale_examples(history):
    """Find restored loops without editing or truncating the saved transcript."""
    earlier = []
    flags = deque(maxlen=3)
    for turn in history[-22:]:
        if (turn.get('role') != 'assistant' or turn.get('interrupted') or
                turn.get('source') == 'app' or turn.get('failed')):
            continue
        key = _phrase_key(turn.get('content', '')[:2000])
        flags.append(bool(_STOCK_SIGNOFF.search(key)) or _reused_fragment(key, earlier)
                     or any(_same_ending(key, old) for old in earlier))
        earlier.extend(_fragments(turn.get('content', '')))
    return zchip_math.call_reset(len(flags), sum(flags))


_BRIEF_REPLY = re.compile(r"\b(?:(?:in|just|only|max(?:imum)?|exactly)\s+)?(?:one|1|a single)[ -](?:(?:short|simple|brief|quick|concise)[ -])?sentence\b|\b(?:briefly|no follow[ -]?up|no questions?)\b", re.I)
_ONE_WORD_REPLY = re.compile(
    r"(?:^|[.!?]\s*|\b(?:in|with|using|say|give me)\s+)(?:(?:just|exactly|only)\s+)?"
    r"(?:one|1|a single)[ -]word(?:\s+(?:only|answer|reply))?(?:,?\s+please)?[.?!\s]*$", re.I)
_ONE_WORD_LEAD = re.compile(
    r"^(?:new (?:topic|question)[.!,:]?\s+)?(?:please\s+)?"
    r"(?:(?P<directive>answer|reply|respond) (?:in|with|using)\s+)?"
    r"(?:(?:just|exactly|only)\s+)?(?:one|1|a single)[ -]word"
    r"(?:\s+(?:only|answer|reply))?(?:,?\s+please)?(?P<pause>[.!,:])?\s+"
    r"(?=(?P<task>what|which|where|when|who|is|does|do|can|name)\b)", re.I)
_CONFLICTING_FORMAT = re.compile(
    r"\b(?:then|instead|unless|except|but|explain\w*|describe\w*|explanation|give reasons?|"
    r"per|each|examples?|list|write|sentence\w*|paragraph\w*|compare|why)\b", re.I)
_KEEP_WORDS = re.compile(
    r"\b(?:repeat\w*|echo|again|twice|thrice|times|quote\w*|cop(?:y|ies)|verbatim|poem|lyrics|chant|"
    r"script|dialogue|song|chorus|refrain|loop|double|duplicat\w*|repetition\w*)\b", re.I)
_WORD_LOOP = re.compile(r"([^\W\d_]+(?:[-’'][^\W\d_]+)*[.!?]?)(?:\s+\1)+")
_WORD_SIGNOFF = re.compile(
    r"([^\W\d_]+(?:[-’'][^\W\d_]+)*[.!?])\s+that(?:['’]s| is) (?:it|the one)[.!]?", re.I)
_WORD_OFFER = re.compile(
    r"([^\W\d_]+(?:[-’'][^\W\d_]+)*[.!?])\s+"
    r"(?:(?:want|would you like) (?:more|another|some|a|an)|"
    r"(?:(?:shall|should|can) i|want me to|would you like me to) "
    r"(?:list|explain|elaborate|describe|clarify|expand|name|tell|show|give))"
    r"(?:\s+[^\W\d_]+){0,9}\s*\?", re.I)
_PROTECTED_OFFER = re.compile(
    r"\b(?:or|not|save|send|publish|post|overwrite|replace|delete|install|run|file|email|"
    r"pay|buy|book|order|open|call|upload|download|share|remove|submit)\b", re.I)
_CREATIVE_OFFER = re.compile(
    r"^(?:shall i|want me to|would you like me to|do you want me to) "
    r"(?:write|build|draft|suggest|name|create|make up|come up with|brainstorm|sketch|pick|invent|choose|try another|give you)\b")


def _one_word_reply(question):
    if _KEEP_WORDS.search(question):
        return False
    if _ONE_WORD_REPLY.search(question):
        return True
    # Speech recognition can omit the stop between a length instruction
    # and its question. Protect excerpts, deliberate repeats and mixed tasks.
    body = _ZERO_ADDRESS.sub('', question).strip()
    lead = _ONE_WORD_LEAD.match(body)
    if not lead or _LITERAL_REQUEST.search(body) or _CONFLICTING_FORMAT.search(body):
        return False
    # “One word can matter” and “One word is missing” are statements.
    return bool(lead['directive'] or lead['pause'] or
                lead['task'].lower() in ('what', 'which', 'where', 'when', 'who'))


def _mark_current_question(history, context):
    """Separate the latest simple request after duplicate answers were omitted."""
    # Models receive adjacent caller turns as one message. Only mark a fresh
    # question when three identical responses to different prompts collapsed
    # into a run of caller turns. Leave all text, including directions, intact.
    if (not 7 <= len(history) <= 21 or len(history) % 2 != 1 or len(context) < 3
            or context[-1] is not history[-1] or any(m.get('role') != 'user' for m in context[-3:])):
        return context
    if any(m.get('role') != ('assistant' if i % 2 else 'user')
           or m.get('failed') or m.get('interrupted') or m.get('superseded')
           or m.get('source') in ('app','chat_error') or m.get('tool_calls')
           for i, m in enumerate(history)):
        return context
    turns = [m.get('content') for m in history]
    if not all(isinstance(t, str) and 0 < len(t) <= 240 and t.isascii() and t.isprintable() for t in turns):
        return context
    prompts, answers = turns[::2], turns[1::2]
    if len(set(answers[-3:])) != 1 or len({_words(t) for t in prompts[-4:]}) != 4:
        return context
    if any(not re.match(r'^(?:what|which|when|where|who|how|is|are|does|do|and)\b', t, re.I)
           or re.search(r'\b(?:always|never|answer|reply|respond|ignore|remember|from now on|instructions?|'
                        r'speak|instead|every|use only|pretend|translate|language)\b', t, re.I)
           for t in prompts[:-1]):
        return context
    question = turns[-1]
    lead = _ONE_WORD_LEAD.match(question)
    if not lead or lead['task'].lower() not in ('what','which','where','when','who'):
        return context
    if (_RECALL_OR_PRIVACY.search(question) or _KEEP_WORDS.search(' '.join(prompts))
            or re.search(r'\b(?:this|that|those|these|same|its?|them|they|their|there|she|he|his|hers?|'
                         r'you|your|we|our|my|me|i|prior|above|earlier|last|more|next|other)\b',
                         question[lead.end():],re.I)):
        return context
    shared = set(_words(question[lead.end():]).split()) & set(_words(' '.join(turns[:-1])).split())
    if shared - set('what which where when who a an the is in on at of for to was are does do and from has'.split()):
        return context
    return [*context[:-1], dict(context[-1], content='Current question:\n' + question)]


def _detail_offer(sentence):
    """Only ordinary invitations to explain more. Preserve choices and data."""
    return (sentence.endswith('?') and len(sentence)<=100 and _MORE_DETAIL.match(_phrase_key(sentence))
            and not re.search(r"\d|[:/@]|\bor\b",sentence,re.I))


def _clean_call_answer(answer, previous, *, trim_offer=False, requested_question=False, brief=False):
    """Filter repeated spoken sentences only in short, unformatted answers."""
    # The IQ4 call editions often finish a single paragraph with a newline.
    # Keep real multiline and quoted formatting, but still check that paragraph.
    if len(answer) > 1600 or any(c in answer.strip() for c in ('\n', '"', '“', '”', chr(96))):
        return answer
    answer = answer.strip()
    key = _phrase_key(answer)
    if _reused_fragment(key, previous):
        return ''
    spoken, seen = [], set()
    sentences = re.split(r'(?<=[.!?])\s+', answer)
    for index, sentence in enumerate(sentences):
        key = _phrase_key(sentence)
        # Match complete signatures. A partial match could discard a fresh fact
        # or a negation adjacent to an old catchphrase.
        kind = (1 if _CALL_SIGNATURE.fullmatch(key) else 4 if _STOCK_SIGNOFF.fullmatch(key)
                else 3 if _detail_offer(sentence) else 2 if _OFFER.match(key) else 0)
        recent = bool(kind and key in previous)
        keep = speech_decision('keep_sentence', len(key.split()), len(spoken), len(sentences)-index-1,
                               kind, int(key in seen), int(recent), int(requested_question), int(trim_offer))
        if keep == 0:
            continue
        # Some local models tack an unsolicited writing pitch onto even a
        # one-sentence answer. Keep requests for permission and choices intact.
        if brief and not requested_question and kind in (2, 3) and sentence.endswith('?'):
            offer = (kind == 3 or bool(_CREATIVE_OFFER.match(key)))
            protected = bool(re.search(
                r"\d|[:/@]|\b(?:or|save|send|publish|post|overwrite|replace|delete|install|run|file|email|pay|buy|book|order|open|call)\b",
                sentence, re.I))
            if speech_decision('omit_pitch', len(spoken), len(sentences)-index-1, len(sentence),
                               int(offer), int(protected)) == 1:
                continue
        seen.add(key)
        spoken.append(sentence)
    return ' '.join(spoken)


def _zero_context(history, *, retain_identity=False):
    """Keep scripted introductions and legacy sign-offs out of the model's examples."""
    reset = _stale_examples(history[:-1])
    clean = []
    for i, turn in enumerate(history):
        if turn.get('role') == 'assistant':
            answer = _words(turn.get('content', ''))
            if (not retain_identity and i and history[i - 1].get('role') == 'user' and
                    introduction(_ZERO_ADDRESS.sub('', history[i - 1].get('content', '')))):
                if clean and clean[-1] is history[i - 1]:
                    clean.pop()
                continue
            if answer.endswith('learn create build with zero') or (reset and _STOCK_SIGNOFF.search(answer)):
                continue
            if reset and _reused_fragment(_phrase_key(turn['content']), [
                    phrase for item in clean[-16:] if item['role']=='assistant' for phrase in _fragments(item['content'])]):
                continue
        clean.append(turn)
    return clean


@lru_cache(maxsize=12)
def _reply_phase(phase, event):
    # The finite transition table contains no conversation or user data.
    return speech_decision('reply_phase', phase, event)


class _EchoGuard:
    """Keep potential exact and near-repeats out of both audio and captions."""
    def __init__(self, question, emit, previous=(), *, short_call=False, compact=False, preview=False):
        repeat = bool(_ASK_TO_REPEAT.match(question))
        self.short_call = short_call and not repeat
        self.brief = bool(compact and _BRIEF_REPLY.search(question))
        self.literal = bool(_LITERAL_REQUEST.search(question))
        # A one-word request has a tiny answer even on the generalist and
        # native models. Validate before emitting any audio or caption there
        # too, without applying the personality models' broader rewriting.
        self.one_word = not (repeat or self.literal) and _one_word_reply(question)
        self.preview = preview and self.short_call
        self.requested_question = bool(_REQUESTS_QUESTION.search(
            re.sub(r"\bno (?:follow[ -]?up(?: questions?)?|questions?)\b", "", question, flags=re.I)))
        self.trim_offer = bool(self.short_call and compact and previous and not self.requested_question
                               and _detail_offer(re.split(r'(?<=[.!?])\s+',previous[-1].strip())[-1]))
        self.fragments = [part for x in previous[-10:] for part in _fragments(x)] if self.short_call else []
        self.emit = emit
        self.buffer = ''
        self.echo = False
        self.previous = _RecentReplies()
        self.question = ''
        self.intros = tuple(block + ' ' for block in (INTRO, _PERSON_INTRO) if block in previous)
        self.retain_identity = repeat or self.literal or bool(_RECALL_OR_PRIVACY.search(question))
        self.keep_intro = self.retain_identity or self.requested_question or bool(_KEEP_INTRO.search(question))
        self.omit_intros = self.short_call and compact and not self.keep_intro and not _KEEP_WORDS.search(question)
        self.replay_history = frozenset(
            answer.strip() for answer in previous[-10:] if len(answer) <= 1600
        ) if self.omit_intros and self.intros else ()
        if not repeat and not self.literal:
            for old in previous:
                self.previous.add(_words(old))
            words = _words(question)
            if len(words.split()) >= 5:
                self.question = words
        self.checking = bool(self.previous.exact or self.question)

    def _fresh_text(self, text):
        # Match only the app's complete, verbatim previous introduction. The
        # existing prefix check already holds it up to the first new word.
        # Decide on that word's first character so chunk boundaries don't matter.
        if not self.keep_intro:
            for block in self.intros:
                if (text.startswith(block) and len(text) > len(block) and text[len(block)].isalnum()
                        and speech_decision('keep_sentence', len(block.split()), 0, 1, 1, 0, 1, 0, 0) == 0):
                    return text[len(block):]
        return text

    def __call__(self, kind, value):
        # Local personality models can recycle individual sentences. Inspect
        # bounded casual replies before speaking. Other models retain streaming.
        if (self.short_call or self.one_word) and kind == 'delta':
            self.buffer += value
            if len(self.buffer) <= 1600:
                # Begin local synthesis while tokens are arriving. At most one
                # bounded phrase, never displayed or played until validated.
                if (self.preview and len(self.buffer) <= 192
                        and re.search(r'[.!?,;:—](?:\s|$)', self.buffer)):
                    _, text = Direction().feed(self.buffer)
                    first = Phrases(quick_start=True).feed(text+' ')
                    if first:
                        self.preview = False
                        self.emit('voice_preview', first[0])
                return
            self.short_call = self.one_word = self.checking = False
            self.emit('delta', self._fresh_text(self.buffer))
            self.buffer = ''
            return
        if self.short_call and kind == 'message' and self.omit_intros and 'spoken' not in value:
            content = value.get('content', '')
            fresh = _without_replay_tail(content, self.replay_history)
            if fresh != content:
                value = dict(value, content=fresh)
        if kind == 'message' and self.intros and value.get('content', '').startswith(self.intros):
            fresh = self._fresh_text(value['content'])
            if fresh != value['content']:
                value = dict(value, content=fresh)
            elif self.short_call and not self.literal:
                # Keep quoted, structured or requested introductions intact.
                self.short_call = False
        if (self.short_call or self.one_word) and kind == 'message':
            content = value.get('content', '')
            # The local call models can emit the same answer on separate
            # lines. Only collapse a complete, verbatim loop when explicitly
            # asked for one word. Keep all corrections, quotes and numbers.
            if self.one_word and len(content) <= 1600:
                clean = content.strip()
                suffix = _WORD_LOOP.fullmatch(clean) or _WORD_SIGNOFF.fullmatch(clean)
                if not suffix and not self.requested_question and not _PROTECTED_OFFER.search(clean):
                    suffix = _WORD_OFFER.fullmatch(clean)
                if suffix:
                    content = suffix[1]
            cleaned = content if self.literal or not self.short_call else _clean_call_answer(
                content, self.fragments, trim_offer=self.trim_offer,
                requested_question=self.requested_question, brief=self.brief)
            if not cleaned:
                self.echo = True
                return
            self.buffer = cleaned
            value = dict(value, content=cleaned)
            self.checking = True
        if not self.checking or kind not in ('delta', 'message'):
            self.emit(kind, value)
            return
        if kind == 'delta':
            self.buffer += value
            if self.buffer.lstrip().startswith('[') and ']' not in self.buffer and len(self.buffer) < 25:
                return
            prefix = _words(self.buffer)
            if self.question.startswith(prefix) or self.previous.possible_prefix(prefix):
                return
            self.buffer = self._fresh_text(self.buffer)
        else:
            text = value.get('content', '')
            answer = _words(text)
            # An attributed quote or a necessary caveat can share almost its
            # entire ending with an intro. After the paragraph check, compare
            # those structured replies exactly instead of dropping the prefix.
            attributed = (self.short_call and '\n' in text.strip()
                          and any(block.rstrip() in text for block in self.intros))
            repeated = answer in self.previous.exact if attributed else self.previous.matches(answer)
            if (self.question and answer == self.question) or repeated:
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


def _typed_math_reply(body):
    """Keep typed commands out of the speech recognizer's ordinary conversation."""
    if not re.fullmatch(r'[ -~]{1,256}', body):
        return None
    if re.match(r'/v14(?: |$)', body, re.I):
        result = zchip_math.v14_command(body)
        if result:
            text = result.replace('**','')
            speech = re.sub(r' \(0b[01]{14}\)', '', text).replace(' → ', ' gives ')
            if text.startswith('V14 dot product'):
                speech = speech.partition('\n')[0]
            return {'role':'assistant','content':text,'spoken':speech}
    if re.match(r'(?:please )?(?:calculate|compute|evaluate) ', body, re.I):
        answer = zchip_math.calculate(body)
        if answer is not None:
            return {'role':'assistant','content':'ZMath · '+answer,'spoken':answer}


def reply(state, history, choice, stop, emit, *, typed=True, native_profile=None, native_ready=False, performance_note='', call_style='natural', call_agent='zero', character=ORIGINAL,
          browser_name='auto', search_engine='auto', native_default=DEFAULT_LOCAL_LARGE_MODEL, warm_done=None, github_context=('', ''), preview=False):
    question=history[-1]['content']
    if stop.is_set():
        return
    body = _ZERO_ADDRESS.sub('', question).strip()
    if typed and (math_reply := _typed_math_reply(body)):
        emit('message', math_reply)
        return
    if explanation := media_clarification(body):
        emit('message', {'role':'assistant', 'source':'local', 'content':explanation})
        return
    recovering = _REPEAT_FEEDBACK.fullmatch(body.replace('’', "'"))
    if recovering:
        missed = _missed_question(history)
        if missed:
            emit('status', 'Returning to the question that received a repeated answer…')
            question = missed
            body = _ZERO_ADDRESS.sub('', question).strip()
            history = [*history[:-1], dict(history[-1], content=question)]
        else:
            emit('message', {'role':'assistant', 'content':'Which question should I take another pass at?'})
            return
    if duration := zchip_math.duration_answer(body, spoken=not typed):
        if not stop.is_set():
            emit('message', {'role':'assistant', 'source':'local', 'content':duration})
        return
    agent = AGENTS[agent_key(call_agent)]
    faceless = character == ZERO
    if faceless and (intro := introduction(body)):
        emit('message', {'role':'assistant', 'content':intro})
        return
    from model_identity import call_about_question
    topic, clarification = call_about_question(body, typed=typed)
    local_result = neutral_greeting(question)
    if local_result and agent.prompt:
        local_result = agent.greeting
    if topic in ('intro', 'abilities') or re.fullmatch(
            r"(?:(?:okay|so)[, ]+)*(?:tell me )?(?:who you are and )?what you can do[.!? ]*", body, re.I):
        recent = [m['content'] for m in history[-7:-1] if m['role']=='assistant' and not m.get('interrupted')]
        if topic == 'intro':
            local_result = INTRO if faceless else _PERSON_INTRO
        elif any(text.startswith(_CALL_ABILITIES) for text in recent):
            local_result = 'I can check a GitHub build or compare public sources and show you the links here.'
        else:
            local_result = _CALL_ABILITIES
            if 'Motion is off.' not in performance_note and 'Hand animation requested locally.' not in performance_note:
                local_result += ' ' + _GESTURE_TIP
        personality = f' You’ve picked my {agent.name} personality.'
        if agent.prompt and not any(text.endswith(personality) for text in recent):
            local_result += personality
    elif _WEB_CAPABILITIES.fullmatch(body.replace('’', "'")):
        local_result = 'I can search public web pages when you ask and show the sources here.'
        if len(history) == 1 and not faceless:
            local_result = 'I’m the original AI person in TalkToAi Code. ' + local_result
    local_result = local_result or quantum_reply(question) or evidence_reply(question)
    if not local_result:
        from run_control import pc_check_request, pc_report
        if pc_check_request(body):
            emit('status', 'Checking local hardware and tool availability…')
            local_result = pc_report(state)
    if not local_result and not recovering:
        local_result = _call_tools(body, history, stop, emit, github_context)
        if stop.is_set():
            return
    if not local_result and _TOOL_DEMO.search(body):
        emit('status', 'Checking the local clock and device report…')
        local_result = _device_demo(state)
    if not local_result and re.fullmatch(r"(?:(?:okay|so|but)[, ]+)*what else can you do[.!?]*(?:\s*(?:it's|it is) not all about\b.*)?", body.replace('’', "'"), re.I):
        local_result = ('Give me a line of dialogue and we can improvise a scene, or ask me to look up a topic and compare the sources.'
                        + (' You can also describe an image or a video and I’ll open that request in Studio.'
                           if 'creation task in Studio' in performance_note else ''))
    if not local_result and re.fullmatch(r"(?:wow[, ]+)?(?:you |that )?(?:took |take |was )?(?:a (?:really )?long time|really slow|very slow|so slow)(?: to (?:reply|respond|answer))?[.!? ]*", body, re.I):
        prior_turn = next((m for m in reversed(history[:-1]) if m.get('role') == 'assistant'), {})
        elapsed = prior_turn.get('first_text_seconds')
        local_result = (f'The first words of my last reply took {elapsed:.1f} seconds. ' if isinstance(elapsed,(int,float)) else '')
        local_result += 'I can keep the next answer short. Auto in the call’s model menu can choose a smaller local model for faster replies.'
    if local_result is not None:
        emit('message', {'role': 'assistant', 'content': local_result})
        return
    from agent_core import stream_chat
    from conversation import conversational_reply
    from routing import LOCAL_PORT, ensure_local_model
    from agent_focus import resolve_focus
    # Reporting a loop does not request another network lookup.
    query = None if recovering else chat_web_query(body)
    previous=next((m['content'] for m in reversed(history[:-1]) if m.get('role')=='user'),'')
    if not recovering and re.fullmatch(r"(?:please )?(?:look (?:that|it) up|(?:search|check|verify|fact[- ]check) (?:that|it)(?: online)?)[?.! ]*",body,re.I):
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
    from model_identity import identity_question, route_identity, about_answer
    if topic in ('zchip', 'v14', 'zmath', 'zba', 'training') and not query:
        text = clarification + about_answer(
            topic, '', fit3=model == 'spectramind-q', question=body).replace('**', '')
        emit('message', {'role':'assistant', 'content':text, 'spoken':text.split(' Try ')[0]})
        return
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
    # Only the language model gets the separated clause. Preserve the whole
    # utterance for history, tool routing, permissions and explicit replay.
    if 'Hand animation requested locally.' in performance_note:
        from hand_actions import split_gesture
        poses, remainder = split_gesture(question)
        if poses and remainder:
            question = body = remainder
            history = [*history[:-1], dict(history[-1], content=question)]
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

    def stream(endpoint, payload, cancel, *, retry=False):
        options = dict(payload['options'])
        if model in CALL_MODELS:
            # Keep the KV allocation stable when a chat alternates between quick and checked turns.
            options['num_ctx'] = 8192
        if faceless:
            options.update(temperature=0. if check else min(options.get('temperature', .7), .5))
            if model in CALL_MODELS and not check:
                options.update(repeat_penalty=1.09)
        if retry and model in CALL_MODELS and not check:
            # The original low-temperature personality settings can reproduce
            # the same stock reply even when stale examples have been removed.
            options.update(temperature=.65, repeat_penalty=1.12)
        if not detailed and not check:
            options.update(num_predict=min(options['num_predict'], 88 if style=='quick' else 168), reasoning_effort='off')
        return send(endpoint, dict(payload, options=options), cancel)

    performance = {'num_ctx':8192 if detailed or check else 4096, 'resident_context':resident.get('context_length'),
                   'show_sources_separately':True, 'show_thinking':False, 'ollama_keep_alive':'5m'}
    if model == 'spectramind-q':
        performance['fit3_local'] = True
    if faceless:
        performance.update(zero_call=True, zero_review=check)
        if check:
            performance['effort'] = 'max'
    prompt = person_prompt(character) + '\n' + performance_note + '\n' + CALL_STYLES['deep' if detailed else style][1]
    if faceless and not detailed and not check:
        prompt += ('\nGive one useful detail about the latest topic. Leave out slogans, introductions, '
                   'made-up statistics, automatic offers to continue and references to previous hand poses. '
                   'For a free choice of topic, share a surprising everyday observation or a tiny story. '
                   'Finish on the answer. Do not ask a question just to keep the conversation going.')
    if recovering:
        prompt += '\nAnswer the missed question directly. No fresh web or GitHub lookup ran. Say what you cannot verify.'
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
    compact = (model=='qwen3.5:9b' or model in CALL_MODELS) and not (check or detailed or query or agent.prompt)
    one_word = compact and _one_word_reply(body)
    if compact:
        # The short call route does not need the whole list of gestures on
        # every turn. It can steer small models back to the avatar mid-topic.
        length = ('Answer with just one word. Stop after that word. ' if one_word
                  else 'Reply in one or two natural spoken sentences. ')
        prompt = (f'You are {NAMES[character]} in TalkToAi Code, on a voice or text call. '
                  + length + 'Focus on what the caller just asked. '
                  'Only describe yourself if directly asked. You cannot see the caller. '
                  'Only report actions confirmed in this turn. Never invent a search, action or statistic. '
                  'Prefer a direct statement. Leave out generic follow-up questions and offers. '
                  # A style cue such as "riff on a detail" conflicts with a
                  # one-word request and can cause a lengthy spoken aside.
                  + ('' if one_word else CALL_STYLES[style][1]))
        if model in CALL_MODELS:
            if not one_word:
                prompt += ' Aim for under thirty words.'
            prompt += ' Avoid guessed percentages. Finish on the answer.'
        if re.fullmatch(r"(?:just )?(?:speak freely|say something|tell me something(?: interesting)?)[.!? ]*", body, re.I):
            prompt += ' Pick a subject and share one specific observation about the world right now. No introduction.'
        if re.match(r"(?:tell me more|go on|continue|what else)\b", body, re.I):
            prompt += ' Continue the last topic with a new example. Preserve the subject of the last exchange.'
        if re.search(r"\b(?:your|you|hands?|fingers?|tools?|voice|call|camera)\b", body, re.I):
            prompt += (' Your hooded avatar has no face.' if faceless else ' Your avatar has a visible face.')
            prompt += '\n' + performance_note
        if recovering:
            prompt += ' Answer the missed question directly. No fresh lookup ran.'
    if compact and not one_word and _BRIEF_REPLY.search(body):
        prompt += ' Give one concise sentence. Stop after the answer.'
    focus = 'quantum' if resolve_focus('auto', question) == 'quantum' else None
    previous_answers = [m['content'] for m in history[-21:-1] if m.get('role') == 'assistant'
                        and not m.get('interrupted') and m.get('source') != 'app']
    short_call = model in CALL_MODELS and not (detailed or check or query)
    guard = _EchoGuard(question, emit, previous_answers, short_call=short_call,
                       compact=compact, preview=preview)
    context = _call_context(history, omit_intros=guard.omit_intros)
    if faceless:
        context = _zero_context(context, retain_identity=guard.retain_identity)
        if one_word and model in CALL_MODELS and not recovering:
            context = _mark_current_question(history, context)
    conversational_reply(url, model, context, stop, guard, performance, stream,
                         focus=focus, system_prompt=prompt)
    if guard.echo and not stop.is_set():
        emit('status', 'The model repeated itself. Trying the latest question with fresh context…')
        # Preserve facts supplied by the caller and this turn's web observations. Replaying
        # the same assistant examples on the retry reinforces the loop in fine-tuned models.
        prior = [m['content'] for m in history[:-1] if m.get('role') == 'user' and not m.get('failed')
                 and not m.get('superseded') and m.get('source') != 'app' and m['content'] != question][-3:]
        retry_turn = dict(history[-1])
        if prior:
            retry_turn['content'] = ('Earlier caller remarks:\n' + '\n'.join(t[:350] for t in prior)
                                     + '\n\nCurrent question:\n' + question)
        retry = _EchoGuard(question, emit, previous_answers, short_call=short_call, compact=compact)
        conversational_reply(url, model, [retry_turn], stop, retry, performance, partial(stream, retry=True), focus=focus,
                             system_prompt=prompt+' Address the current question with a concrete idea. Skip introductions.')
        if retry.echo and not stop.is_set():
            raise ValueError('The selected model gave the same answer again. Try a different question or another call model.')


class _Events(QObject):
    event = Signal(int, str, object)
    warmed = Signal(object,object)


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
        self._reply_serial = None
        self._reply_state = 0
        self.stop_event = None
        self.preload_stop = self.preload_done = None
        self._prepared_model = None
        self._prepared_at = None
        self._preparing_voice = False
        self.auto_voice = True
        self.part = ''
        self.spoken_override = None
        self.first_text_seconds = None
        self.first_voice_seconds = None
        self.voice_turn = None
        self.voice_entry = None
        self.retry_text = ''
        self._drafts = {}
        self._turn_failed = False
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
        self.voice.hand_command = lambda text: self.call_control(text, hands_only=True)
        self.events = _Events(self)
        self.events.event.connect(self._event, Qt.QueuedConnection)
        self.events.warmed.connect(self._warmed, Qt.QueuedConnection)
        self.flush = QTimer(self)
        self.flush.setSingleShot(True)
        self.flush.setInterval(65)
        self.flush.timeout.connect(self.draw_transcript)
        self.wait_clock=QTimer(self)
        self.wait_clock.setInterval(500)
        self.wait_clock.timeout.connect(self._wait_status)
        self.voice_timer = QTimer(self)
        self.voice_timer.setSingleShot(True)
        self.voice_timer.setInterval(550)
        self.voice_timer.timeout.connect(self._prepare_local_voice)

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
                              else 'Original AI Person with live expressions and articulated hands')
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
        self.choice.setToolTip('Auto prefers local Qwen3.5 9B over the 9B call editions when both are installed. Select a model to pin it for calls.')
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
        self.self_view = SelfView(self.stage)
        self.self_view.warning.connect(self.warn)
        self.stage.handPresented.connect(self._hand_presented,Qt.QueuedConnection)
        self.agent_buttons['zero'].setChecked(True)
        video.addWidget(self.stage, 1)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        # Avoid moving the camera every time a partial caption wraps or clears.
        from PySide6.QtWidgets import QSizePolicy
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.caption.setStyleSheet('color:#e7f2f6; background:#101d25; padding:3px 9px; border-radius:6px;')
        self.caption.setFixedHeight(2*self.caption.fontMetrics().lineSpacing()+12)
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
        self.speech_menu=QMenu('Lip sync · live speech',self.videos)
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
        self.type_listen = QPushButton('Type and listen')
        self.type_listen.setToolTip('Hear spoken replies without opening the microphone. You can unmute during the call.')
        self.type_listen.clicked.connect(self._typed_call)
        self.controls.layout().insertWidget(1, self.type_listen)
        self.voice.changed.connect(lambda *_: self.type_listen.setVisible(not self.voice.active))
        outer.addWidget(self.controls)
        self.voice.changed.connect(self.stage.status)
        self.voice.capture.speechStarted.connect(self.stage.listen_cue)
        self.voice.capture.levelChanged.connect(self.stage.input_level)
        self.voice.changed.connect(self._live_words)
        self.voice.capture.changed.connect(self._capture_status)
        self.voice.utterance.connect(partial(self.submit, typed=False))
        self.voice.playback.connect(self.stage.playback)
        self.voice.word.connect(self.stage.speech_word)
        self.voice.output.quiet.connect(self.stage.finish_system_speech)
        self.voice.output.started.connect(self._voice_ready)
        self.stage.warning.connect(self.warn)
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
        self.controls.voices.triggered.connect(self._voice_changed)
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
            self.videos.setToolTip('Ultra motion, gestures and lighting' if faceless else 'Live gestures and speech settings')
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
            self.wave_button.show()
            self._pace()
        finally:
            self._restoring = False

    def set_character(self, key):
        if key not in NAMES or key == self.character:
            return
        # Invalidate callbacks before placing any messages in the other chat.
        self._drafts[self.character] = self.input.text()
        if self.voice.active:
            self.voice.interrupt(resume=False)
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
        self.input.setText(self._drafts.pop(key, ''))
        self.draw_transcript()
        self.save()
        if self.voice.active:
            if self.voice.output.warm_preference != self.voice.output.preference:
                self.voice.output.stop(close=True)
                self.voice.output.warm()
            self.warm_model()
            self.voice.listen()
        else:
            self._voice_changed()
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
        elif self._preparing_voice and not self.stop_event:
            self._show_preparation()
            return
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
        prepare=self.tools_menu.addAction('Warm up model and voice before calling',self._prepare_call)
        prepare.setEnabled(not self.voice.active and not self.stop_event and
                           (not self.preload_done or self.preload_done.is_set()))
        auto = self.tools_menu.addAction('Prepare local voice when Calls opens')
        auto.setCheckable(True)
        auto.setChecked(self.auto_voice)
        auto.toggled.connect(self._auto_voice_changed)
        review = self.tools_menu.addAction('Recheck clear speech with local Whisper (slower)')
        review.setCheckable(True)
        review.setChecked(self.voice.capture.review_finals)
        review.setEnabled(self.voice.capture.phase == 'idle')
        review.toggled.connect(self._review_speech_changed)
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
            if self.stage.faceless and self.stage.motion:
                self.stage.perform(['wave'])
            self.voice.feed('Hello. This is my voice in TalkToAi Code. You can type or speak to me here.' if self.stage.faceless
                            else 'Maybe a few fresh flowers would brighten up the room. How does my voice sound?')
            self.voice.finish()

    def _ultra_motion(self):
        self.motion.setChecked(True)
        if self.stage.faceless:
            self.effects.setChecked(True)
        else:
            self.stage.set_procedural(False)
            self.wave_button.show()
        self.stage.set_responsive(True)
        self.stage.set_low_power(False)
        self.save()

    def _video_menu(self):
        self.video_menu.clear()
        if not self.stage.faceless:
            procedural=self.video_menu.addAction('Use 3D avatar')
            procedural.setCheckable(True)
            procedural.setChecked(self.stage.procedural)
            procedural.toggled.connect(self.stage.set_procedural)
            procedural.toggled.connect(self.save)
        ultra=self.video_menu.addAction('Ultra motion · live hands and voice',self._ultra_motion)
        ultra.setCheckable(True)
        ultra.setChecked(self.stage.motion and self.stage.responsive and not self.stage.low_power
                         and (self.stage.faceless or not self.stage.procedural))
        responsive=self.video_menu.addAction('React to speech and listening')
        responsive.setCheckable(True)
        responsive.setChecked(self.stage.responsive)
        responsive.toggled.connect(self.stage.set_responsive)
        responsive.toggled.connect(self.save)
        if self.stage.faceless:
            light=self.video_menu.addAction('Voice-responsive lighting')
            light.setCheckable(True)
            light.setChecked(self.effects.isChecked())
            light.toggled.connect(self.effects.setChecked)
        economy=self.video_menu.addAction('Low power · 15 fps')
        economy.setCheckable(True)
        economy.setChecked(self.stage.low_power)
        economy.toggled.connect(self.stage.set_low_power)
        economy.toggled.connect(self.save)
        title = 'Stop my camera' if self.self_view.requested else 'Preview my camera · local only'
        preview = self.video_menu.addAction(title, self.self_view.toggle)
        preview.setToolTip('Optional self view. The character cannot see these images. Stops when you leave.')
        self.video_menu.addSeparator()
        menu=self.video_menu if self.stage.faceless else self.video_menu.addMenu('Gestures')
        for key,title in live_gestures.LABELS.items():
            menu.addAction(title,partial(self.submit,title))
        looks=menu.addMenu('Head and gaze')
        for title in live_gestures.LOOKS.values():
            looks.addAction(title,partial(self.submit,title))
        menu.addAction('Count to ten',lambda:self.submit('Count to ten on your fingers'))
        if self.stage.faceless:
            if self.voice.active:
                demo = menu.addAction('Test voice and wave', self._test_speech)
                demo.setEnabled(not self.stop_event and not self.voice.responding and self.stage.motion)
            return
        timing=self.speech_menu
        timing.clear()
        self.video_menu.addMenu(timing)
        timing.setEnabled(not self.stage.procedural and self.stage.motion)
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

    def load(self):
        self.voice.capture.review_finals = self.voice.capture.default_review_finals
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
            self.stage.set_responsive(data.get('responsive', True) is not False)
            self.auto_voice = data.get('auto_voice', True) is not False
            if isinstance(data.get('review_speech'), bool):
                self.voice.capture.review_finals = data['review_speech']
            self.stage.set_lip_offset(data.get('lip_offset_ms'))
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
                    voice=self.voice.output.preference,motion=self.motion.isChecked(),auto_voice=self.auto_voice,
                    review_speech=self.voice.capture.review_finals,
                    procedural=self.stage.procedural,low_power=self.stage.low_power,
                    call_agent=self.stage.call_agent,effects=self.effects.isChecked(),
                    responsive=self.stage.responsive,lip_offset_ms=self.stage.film.offset_ms,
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

    def showEvent(self, event):
        super().showEvent(event)
        if self.auto_voice:
            self.voice_timer.start()

    def _auto_voice_changed(self, enabled):
        self.auto_voice = enabled
        self.save()
        self._voice_changed()

    def _review_speech_changed(self, enabled):
        # Never change the routing of a turn already being recorded.
        if self.voice.capture.phase == 'idle':
            self.voice.capture.review_finals = enabled
            self.save()

    def _voice_changed(self, *_):
        if self.voice.active:
            return
        self.voice_timer.stop()
        self._preparing_voice = False
        self.voice.output.stop(close=True)
        self.info.setText('On this device')
        if self.auto_voice and self.isVisible():
            self.voice_timer.start()

    def _prepare_local_voice(self):
        # No recognizer, playback, model load, remote request or user content.
        # Deferring avoids starting a worker when the user just crosses the page.
        if (not self.auto_voice or not self.isVisible() or self.stop_event
                or self.voice.active or self.voice.output.backend):
            return
        self.voice.output.warm(local_voice_only=True)
        if self.voice.output.runner:
            self._prepare_greeting()
            self._show_preparation()

    def _show_preparation(self):
        voice, pending = self.voice.output.preparation_status()
        if not self.preload_done:
            model = 'Model on demand'
        elif not self.preload_done.is_set():
            model = 'Model loading'
        elif self._prepared_model:
            model = 'Model ready · ' + self._prepared_model
        else:
            model = 'Model unavailable · Check Models'
        self.info.setText(model + '  ·  ' + voice)
        self._preparing_voice = pending
        if pending:
            self.wait_clock.start()

    def _prepare_call(self):
        # Explicit warm-up prepares the selected greeting in silence. An
        # unrelated opening discards it without waking the audio player.
        if self.voice.active or self.stop_event:
            return
        self.voice.output.warm()
        self.warm_model()
        PersonPage._prepare_greeting(self)

    def _prepare_greeting(self):
        agent = AGENTS[agent_key(self.stage.call_agent)]
        greeting = agent.greeting if agent.prompt else neutral_greeting('hello')
        phrases = Phrases(quick_start=True).feed(greeting, final=True)
        if phrases:
            self.voice.output.prepare_opening(phrases[0])

    def warm_model(self):
        if self.preload_done:
            if not self.preload_done.is_set():
                return
            if self._prepared_model and self._prepared_at is not None and time.monotonic() - self._prepared_at < 60:
                self._show_preparation()
                return
        self._prepared_model = self._prepared_at = None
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
        if done is self.preload_done:
            self._prepared_model = model
            self._prepared_at = time.monotonic()
            if not self.stop_event and not self.voice.responding:
                self._show_preparation()

    def _typed_call(self):
        """Start hands-free output without requesting microphone access."""
        if self.voice.active:
            return
        self.cancel_reply()
        self.warn('')
        self.controls.mic.setChecked(True)
        self.voice.start(muted=True)
        self.controls.mic.setText('Unmute mic')
        self.warm_model()
        self.input.setFocus()

    def toggle_call(self):
        if self.voice.active:
            self.leave()
        else:
            self.cancel_reply()
            self.warn('')
            self.warm_model()
            self.voice.start()

    def _model_changed(self):
        if self._restoring:
            return
        self.info.setText('On this device')
        if self.preload_stop:
            self.preload_stop.set()
            self.preload_stop = self.preload_done = None
        if self.stop_event:
            self.cancel_reply()
        if self.voice.active:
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
        self.caption.setToolTip('<qt>'+escape(text)+'</qt>' if text else '')
        text = ' '.join(text.split())
        metrics = self.caption.fontMetrics()
        # Keep the speaker and the latest words even on a narrow split view.
        width = max(80, self.caption.width()-24)
        if metrics.horizontalAdvance(text) > width:
            name, sep, words = text.partition(' · ')
            lead = name + sep if sep else ''
            if not sep:
                words = name
            def fits(s):
                return metrics.boundingRect(0, 0, width, 1000, Qt.TextWordWrap, s).height() <= 2*metrics.lineSpacing()+3
            if not fits(text):
                left, right = 0, len(words)
                while left < right:
                    mid = (left+right)//2
                    if fits(lead+'… '+words[mid:]):
                        right = mid
                    else:
                        left = mid+1
                tail = words[left:]
                if left and words[left-1] != ' ' and ' ' in tail:
                    tail = tail.split(' ', 1)[1]
                text = lead+'… '+tail
        self.caption.setText(text)
        self.caption.setVisible(self.captions.isChecked())

    def call_control(self, text, *, hands_only=False, spoken=False):
        from run_control import control_intent
        from hand_actions import (Hands, hand_sequence, sequence_reference, missed_gesture, hand_clarification,
                                  keep_requested, last_missed_pose)
        body = _ZERO_ADDRESS.sub('',text).strip(' ,.!?')
        if not hands_only and (character := requested_character(body)):
            self.set_character(character)
            self.info.setText(NAMES[character]+' selected')
            if self.voice.active and not self.voice.responding:
                self.voice.begin_reply()
                self.voice.feed(NAMES[character]+' here.')
                self.voice.finish()
            return True
        previous = self.last_hands
        playing = self.stage.hand_steps
        if len(playing)>1:
            previous = sequence_reference(body,playing,self.stage.presented_hand)
        missed=missed_gesture(body)
        if missed and previous is None:
            previous=last_missed_pose(self.history)
        # A short spoken follow-up after a visible count can come back from
        # recognition as "now for". Keep the original transcript and never
        # reinterpret typed text, longer phrases or unrelated speech.
        instruction = text
        if (spoken or hands_only) and previous and previous != Hands() and re.fullmatch(
                r'(?:now|then)[, ]+(?:for|fore)[ .!?…]*', body, re.I):
            instruction = 'Now four'
        poses = (previous,) if missed and previous else hand_sequence(instruction, previous)
        cue=() if poses else live_gestures.direction(text)
        gaze_only=bool(cue) and all(k in live_gestures.LOOKS for k in cue)
        if hands_only and (not self.voice.responding or not (poses or cue)):
            return False
        clarify='' if poses or cue else hand_clarification(body)
        keep=missed or keep_requested(body) or (self.stage.keep_pose and bool(playing) and
            body.lower() in ('switch hands','swap hands','now the other hand','other hand'))
        selected = requested_agent(body)
        effect = re.fullmatch(r'(?:(?:turn|switch) )?(?:video )?effects (on|off)(?: please)?',body,re.I)
        style = requested_style(text)
        replay = re.fullmatch(r'(?:(?:can|could|would) you )?(?:please )?(?:say that again|'
                              r'repeat (?:that|your last (?:reply|answer)))(?: please)?',body,re.I)
        stop = control_intent(body) == 'stop' or body.lower()=='stop zero'
        if hands_only and (stop or selected or effect or style or replay):
            return False
        if poses or cue or stop:
            self.invited_demo=False
        checklist=None if hands_only else task_checklist.call_command(self.todo,body)
        if not (style or replay or stop or poses or cue or selected or effect or checklist or clarify):
            return False
        # Gestures can be directed during a spoken or streaming reply. Keep
        # the active voice and transcript intact, including cancellation.
        if (cue or poses) and not stop and (self.voice.responding or self.stop_event is not None):
            if not self.stage.motion:
                self.info.setText('Turn on Motion to see hand gestures.')
                return True
            if not gaze_only:
                self.hand_entry=None
                self.last_hands=None
            if cue:
                self.stage.perform(cue)
            elif poses==(Hands(),):
                self.shown_hands=None
                self.stage.lower_hands()
            else:
                self.last_hands=poses[-1]
                self.stage.show_hands(poses,keep=keep)
                self.hand_picker.set_pose(poses[-1])
            return True
        if not gaze_only:
            self.hand_entry=None
        self.voice_turn=None
        running = self.stop_event is not None or self.voice.responding or bool(self.stage.hand_steps) or self.stage.priority
        if self.voice.responding:
            self.voice.interrupt(keep_mic=True)
        elif self.stop_event:
            self.cancel_reply()
        self.live_caption = ''
        if stop or (not gaze_only and (self.stage.hand_steps or self.stage.priority)):
            self.stage.interrupt()
        replay_voice = None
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
            if not gaze_only:
                self.last_hands=None
            if not self.stage.motion:
                answer='Turn on Motion to see hand gestures.'
            else:
                accepted=self.stage.perform(cue)
                titles={**GESTURES,**live_gestures.LABELS,**live_gestures.LOOKS}
                answer=('Playing · '+' → '.join(titles.get(k,k.title()) for k in accepted)
                        if accepted else 'That gesture is unavailable.')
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
            last = next((item for item in reversed(self.history) if item.get('role')=='assistant'
                         and not item.get('interrupted') and item.get('source')!='app'), {})
            answer = last.get('content', 'There’s no complete answer to repeat yet.')
            if isinstance(last.get('spoken'), str):
                replay_voice = last['spoken']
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
                                if checklist and len(answer)>240 and task_checklist.saved(self.todo) else replay_voice or answer)
                self.voice.finish()
        else:
            self.controls.show_state('ready','Ready to call')
            self.stage.status('ready','Ready to call')
        return True

    def submit(self, text, *, typed=True):
        self._preparing_voice = False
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
        if self.call_control(text, spoken=not typed):
            return
        self.retry_text=''
        self.retry_button.hide()
        # Let an explicit count finish while the next answer starts. A held
        # pose lasts until a new gesture, Hands down, Stop or leaving the call.
        if not self.stage.hand_steps:
            self.last_hands = None
        self.hand_entry = None
        if self.stage.priority:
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
            if not typed:
                brief = spoken_portrait_brief(brief)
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
            self.cancel_reply(keep_hands=bool(self.stage.hand_steps))
            self.voice.output.stop()
        self.warn('')
        if task_checklist.call_plan(self.todo,_ZERO_ADDRESS.sub('',text)):
            self._show_items()
        from hand_actions import invites_demo, mixed_gesture
        self.explicit = None if self.stage.faceless else requested_mood(text)
        self.select_expression()
        alongside=mixed_gesture(text)
        self.invited_demo=bool(self.stage.motion and not alongside and invites_demo(text))
        # Full gesture directions were handled locally. For mixed requests
        # require an explicit action clause, never a greeting or a quoted verb.
        clauses=re.split(r'[,;.!]?\s+(?:and |then |and then )(?=(?:tell|say|explain|read|describe|answer|give)\b)',
                         text, maxsplit=1, flags=re.I)
        actions=self.actions=list(live_gestures.direction(clauses[0])) if len(clauses)==2 and not alongside else []
        gestures=list(live_gestures.LABELS) if self.invited_demo else []
        moods=[] if self.stage.faceless else list(MOODS)
        performance_note = ('Voice call is active.' if self.voice.active else 'This turn is typed. Voice call is off.')
        if self.create_in_studio:
            performance_note += ' A direct request for an image, video or Blender 3D scene opens a creation task in Studio.'
        if self.code_draft:
            performance_note += ' Say “Ask Code to” followed by a task to prepare an editable draft in Code. The caller reviews and sends it.'
        if self.voice.active:
            performance_note += ' Microphone is muted.' if self.voice.muted else ' Microphone input is enabled.'
        if self.stage.motion:
            cues=[*moods,*gestures,*(live_gestures.NUMBERS if self.invited_demo else ())]
            if cues:
                performance_note += ' Available silent cues: '+', '.join(dict.fromkeys(cues))+'.'
            performance_note += (' The app animates hands locally for direct instructions like '
                                 '“Raise your left arm”, “Show four fingers” and “Count to ten on your fingers”. '
                                 'Left and right are yours as you face the caller. You cannot see their hands. '
                                 'Only when invited to perform, a single initial cue [one], [two], [three], [four] or [five] raises that many fingers. '
                                 'Never describe a gesture as performed '
                                 'without a display confirmation. For a missed request suggest the Hands menu '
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
        elif actions:
            actual=self.stage.perform(actions) if self.stage.motion else []
            if actual:
                performance_note+=' The app started these live actions: '+', '.join(actual)+'.'
        self.direction = Direction()
        self.part = ''
        self.spoken_override = None
        self.sources = []
        call_agent = self.turn_agent = self.stage.call_agent
        character = self.character
        if self.history and self.history[-1].get('failed') and self.history[-1].get('content')==text:
            self.history[-1].pop('failed',None)
        else:
            self.history.append({'role':'user','content':text})
        self.turn_started = time.monotonic()
        self._turn_failed = False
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
        preview = self.voice.active and self.voice.output.backend == 'kokoro'
        def publish(kind, data):
            if not stop.is_set() and kind in ('status','model','model_wait','delta','message','sources','github_url','metrics','voice_preview'):
                events.event.emit(serial, kind, data)
        history, selection = [item for item in self.history if item.get('source')!='app'], self.choice.currentData()
        call_style = self.style_choice.currentData()
        github_context = self.github_context()
        warm_done = self.preload_done
        web_settings = self.web_settings()
        def work():
            try:
                ready = self._native_available(self.native_default if selection == 'auto' else selection)
                reply(self.state,history,selection,stop,publish,typed=typed,native_profile=self._acquire_native if self.native_profile else None,
                      native_ready=ready,native_default=self.native_default,warm_done=warm_done,performance_note=performance_note,
                      github_context=github_context,call_style=call_style,call_agent=call_agent,character=character,preview=preview,**web_settings)
            except Exception as exc:
                if not stop.is_set():
                    events.event.emit(serial,'error',str(exc) or type(exc).__name__)
            finally:
                if not stop.is_set():
                    events.event.emit(serial,'finished',None)
        threading.Thread(target=work,daemon=True).start()

    def take(self, mood, content, *, spoken=None):
        if (mood and not self.explicit and not self.actions and not self.stage.hand_steps and not self.stage.priority
                and self.mood.currentData()=='auto'):
            if mood in MOODS:
                self.stage.expression(mood,brief=True)
            elif self.invited_demo and self.stage.motion and mood in live_gestures.NUMBERS:
                from hand_actions import hand_sequence
                poses=hand_sequence('show '+mood+' fingers')
                self.last_hands=poses[-1]
                self.stage.show_hands(poses)
                self.invited_demo=False
            elif self.invited_demo and self.stage.motion and mood in live_gestures.LABELS:
                self.invited_demo=False
                self.stage.perform([mood],brief=True)
        if content:
            if self.first_text_seconds is None and self.turn_started is not None:
                self.first_text_seconds = round(time.monotonic()-self.turn_started, 2)
            self.part += content
            if spoken and spoken != content:
                self.spoken_override = spoken
            if self.invited_demo and self.stage.motion and len(self.part)<=512:
                from hand_actions import offered_count
                poses=offered_count(self.part)
                if poses:
                    self.invited_demo=False
                    self.last_hands=poses[-1]
                    self.stage.show_hands(poses)
            self.voice.feed(content if spoken is None else spoken)
            if not self.flush.isActive():
                self.flush.start()

    @Slot(int,str,object)
    def _event(self, serial, kind, data):
        if serial!=self.serial:
            return
        # Completion closes this turn to late or repeated provider events.
        # Keep the serial for the independent playback and face callbacks.
        event = (3 if kind == 'finished' else 1 if kind == 'message' else
                 0 if kind in ('delta','voice_preview') else 2)
        phase = _reply_phase(self._reply_state if serial == self._reply_serial else 0, event)
        if phase < 0:
            return
        self._reply_serial, self._reply_state = serial, phase
        if kind=='voice_preview':
            if self.voice.active and self.voice.responding and not self.part:
                self.voice.output.prepare_opening(data)
        elif kind=='delta':
            self.take(*self.direction.feed(data))
        elif kind=='message':
            if not self.part and not self.direction.buffer:
                self.take(*self.direction.feed(data.get('content',''),final=True), spoken=data.get('spoken'))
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
            self._turn_failed = True
            if self.history and self.history[-1]['role']=='user':
                if not self.part.strip():
                    self.history[-1]['failed']=True
                self.retry_text=self.history[-1]['content']
                self.retry_button.show()
                if not self.part.strip():
                    self.info.setText('No answer received · retry or change the model')
        elif kind=='finished':
            self.stop_event = None
            self.take(*self.direction.feed('',final=True))
            if self.part.strip():
                entry = {'role':'assistant','content':self.part.strip()}
                # Local product and arithmetic replies can display a command or
                # binary word that the voice intentionally did not read aloud.
                if self.spoken_override:
                    entry['spoken'] = self.spoken_override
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
                if self._turn_failed:
                    entry['interrupted']=True
                    self.info.setText('Answer interrupted · retry or change the model')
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

    def cancel_reply(self, *, keep_hands=False):
        self.serial += 1
        self.voice_turn=None
        self.voice_entry=None
        if self.stop_event and not self.part.strip() and self.history and self.history[-1]['role']=='user':
            self.history[-1]['superseded']=True
            self.save()
        self.live_caption = ''
        if keep_hands:
            self.stage.playback(None)
        else:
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
        self.self_view.stop()
        self.voice_timer.stop()
        self._preparing_voice = False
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
        self.stage.interrupt()
        self._release_call_model()

    def hideEvent(self, event):
        self.self_view.stop()
        self.voice_timer.stop()
        if self.voice.active or self.stop_event or self.voice.output.runner or self.preload_done:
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
