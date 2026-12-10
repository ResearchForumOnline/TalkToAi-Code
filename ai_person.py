"""Zero's local AI Person workspace. Video, speech and the conversation run independently."""
from functools import partial
from html import escape
import json
from pathlib import Path
import re
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget, QFileDialog, QInputDialog, QMenu, QToolButton)
from live_voice import LiveVoice
from chat_intent import chat_web_query, media_request, neutral_greeting, requests_new_blender_scene
from chat_web import lookup_chat_web, public_source_url
from model_library import DEFAULT_LOCAL_MODEL, QWEN_LOCAL_MODEL
from qwen4_runtime import EDITIONS, NATIVE_QWEN_MODELS, QWEN4_LABEL, QWEN4_MODEL, QWEN4_RESEARCH_MODEL
from quantum_math import quantum_reply
from evidence_graph import evidence_reply
from person_stage import MOODS, PersonStage
from person_video import GESTURES, actions_for, import_clip, imported
from session_store import atomic_write
from voice_call_bar import CallBar


AGENT_PROFILE = Path(__file__).resolve().parent/'assets'/'zero-avatar'/'agent.json'
_ZERO_ADDRESS = re.compile(r'^\s*(?:(?:hi|hey|hello)\s+)?(?:agent )?zero\b[\s,:!–—-]+', re.I)
_PERSON_CAPABILITIES = re.compile(
    r"(?:(?:who|what) are you|what(?:'s| is) your name|what can you do|"
    r"(?:can you|are you able to) (?:search|browse) the (?:web|internet)|"
    r"do you have (?:web|internet) access)[.!?]*", re.I,
)
_PERSON_INTRO = ('I’m Zero, the AI person in TalkToAi Code. You can talk to me or type a message. '
                 'Ask me to search the web for a public topic and I’ll show the sources in the conversation. '
                 'I can also check small quantum circuits locally.')

def person_prompt():
    profile = json.loads(AGENT_PROFILE.read_text(encoding='utf-8'))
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
            if cue in MOODS or cue in GESTURES:
                return cue, value[match.end():]
        return None, self.buffer


def pick_model(choice, records, hardware, residency, *, qwen4_ready=False):
    from routing import matching_model
    from runtime_diagnostics import resident_model
    if choice in EDITIONS:
        return choice
    if choice in (DEFAULT_LOCAL_MODEL,QWEN_LOCAL_MODEL,QWEN4_MODEL,'qwen3.5:9b','qwen3:8b'):
        return choice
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


def installed_choice(state, choice, qwen4_ready=False):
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
    model = pick_model(choice, records, cached(state), residency, qwen4_ready=qwen4_ready)
    if model in NATIVE_QWEN_MODELS:
        return model,True,{}
    return model, matching_model([r['name'] for r in records], model), resident_model(residency, model) or {}


def preload(state, choice, stop, native_ready=False):
    from agent_core import stream_chat
    from routing import LOCAL_PORT
    try:
        model, installed, resident = installed_choice(state, choice, native_ready)
        if model in NATIVE_QWEN_MODELS or not installed or resident or stop.is_set():
            return
        payload = {'model':model, 'messages':[], 'stream':True, 'keep_alive':'15m', 'options':{'num_ctx':4096}}
        for _ in stream_chat(f'http://127.0.0.1:{LOCAL_PORT}',payload,stop,local_only=True):
            if stop.is_set():
                break
    except (ConnectionError, OSError, ValueError, RuntimeError):
        pass  # A real turn reports runtime/installation errors with its recovery action.


class _EchoGuard:
    """Hold a matching prefix until the model starts answering or finishes echoing."""
    def __init__(self,question,emit):
        self.question=self.words(question)
        self.emit=emit
        self.buffer=''
        self.checking=len(self.question.split())>=5 and not re.search(r'\b(?:repeat|echo|quote|say after me)\b',question,re.I)
        self.echo=False

    @staticmethod
    def words(text):
        text=re.sub(r'^\s*\[(?:'+ '|'.join(MOODS) +r')\]\s*','',text,flags=re.I)
        return ' '.join(re.findall(r'\w+',text.casefold()))

    def __call__(self,kind,value):
        if self.checking and kind=='delta':
            self.buffer+=value
            if self.buffer.lstrip().startswith('[') and ']' not in self.buffer and len(self.buffer)<23:
                return
            if self.question.startswith(self.words(self.buffer)):
                return
            self.checking=False
            self.emit('delta',self.buffer)
        elif self.checking and kind=='message':
            if self.words(value.get('content',''))==self.question:
                self.echo=True
                return
            if self.buffer:
                self.emit('delta',self.buffer)
            self.emit(kind,value)
        else:
            self.emit(kind,value)


def reply(state, history, choice, stop, emit, *, native_profile=None, native_ready=False, performance_note='',
          browser_name='auto', search_engine='auto'):
    question=history[-1]['content']
    if stop.is_set():
        return
    body = _ZERO_ADDRESS.sub('', question).strip()
    local_result = neutral_greeting(question) or quantum_reply(question) or evidence_reply(question)
    if not local_result and _PERSON_CAPABILITIES.fullmatch(body.replace('’', "'")):
        local_result = _PERSON_INTRO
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
    model, installed, resident = installed_choice(state, choice, native_ready)
    if stop.is_set():
        return
    emit('model', model)
    from model_identity import identity_question, route_identity
    if identity_question(body):
        identity = route_identity('Zero', model, 'local_large' if model in NATIVE_QWEN_MODELS else 'local')
        if not installed:
            identity += ' This model still needs setup in Models.'
        emit('message', {'role':'assistant', 'content': identity})
        return
    stream=partial(stream_chat, local_only=True)
    url=f'http://127.0.0.1:{LOCAL_PORT}'
    if model in NATIVE_QWEN_MODELS:
        if not native_profile:
            raise ValueError('Open Models → Recommended and install Qwen4 35B A3B to use it for this call.')
        from agent_core import provider_messages
        from provider_stream import stream_provider
        notify = lambda label,*_:emit('status',label)
        profile,_ = native_profile(stop, notify, model) if model in EDITIONS else native_profile(stop, notify)
        url=profile.base_url
        def stream(url, payload, cancel):
            options=dict(payload.get('options') or {})
            detailed=re.search(r'\b(?:detail(?:ed)?|in depth|step by step|think (?:deeply|hard)|at length)\b',history[-1]['content'],re.I)
            if not detailed:
                options.update(reasoning_effort='off',num_predict=min(options.get('num_predict') or 384,384))
            return stream_provider(profile,dict(payload,options=options),cancel,provider_messages)
    elif not installed:
        ensure_local_model(model, emit=emit, cancel=stop, allow_default_download=model==DEFAULT_LOCAL_MODEL)
    if stop.is_set():
        return
    performance = {'num_ctx':8192, 'resident_context':resident.get('context_length'), 'show_sources_separately':True,
                   'show_thinking':False, 'effort':'balanced'}
    prompt=person_prompt()+'\n'+performance_note
    focus='quantum' if resolve_focus('auto', question)=='quantum' else None
    guard=_EchoGuard(question,emit)
    conversational_reply(url,model,history,stop,guard,performance,stream,focus=focus,system_prompt=prompt)
    if guard.echo and not stop.is_set():
        emit('status','Trying your question again…')
        retry=_EchoGuard(question,emit)
        conversational_reply(url,model,history,stop,retry,performance,stream,
                             focus=focus,system_prompt=prompt+' Answer the latest request in your own words. Your previous attempt only repeated it.')
        if retry.echo and not stop.is_set():
            raise ValueError('The model repeated the question twice. Rephrase it or select another local model.')


class _Events(QObject):
    event = Signal(int, str, object)
    imported = Signal(str, str)


class PersonPage(QWidget):
    back = Signal()
    models = Signal()
    setup = Signal()
    setupVideo = Signal()

    def __init__(self, state, parent=None, *, motion=True, native_profile=None, native_ready=None, native_release=None,
                 create_in_studio=None, web_settings=None, native_default=QWEN4_MODEL):
        super().__init__(parent)
        self.state = Path(state)
        self.native_default = native_default if native_default in NATIVE_QWEN_MODELS else QWEN4_RESEARCH_MODEL
        self.native_profile = native_profile
        self.native_ready = native_ready or (lambda:False)
        self.native_release = native_release
        self.create_in_studio = create_in_studio
        self.web_settings = web_settings or dict
        self.file = self.state/'ai-person'/'conversation.json'
        self.history = []
        self.serial = 0
        self.stop_event = None
        self.preload_stop = None
        self.part = ''
        self.sources = []
        self.direction = Direction()
        self.explicit = None
        self.actions=[]
        self.voice = LiveVoice(state, self, persona=True)
        self.events = _Events(self)
        self.events.event.connect(self._event, Qt.QueuedConnection)
        self.events.imported.connect(self._clip_imported, Qt.QueuedConnection)
        self.flush = QTimer(self)
        self.flush.setSingleShot(True)
        self.flush.setInterval(65)
        self.flush.timeout.connect(self.draw_transcript)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 16)
        outer.setSpacing(12)
        header = QHBoxLayout()
        back = QPushButton('‹  Studio')
        back.clicked.connect(self.back)
        header.addWidget(back)
        heading = QLabel('AI Person')
        heading.setStyleSheet('font-size:25px;font-weight:650;padding-left:12px;')
        header.addWidget(heading, 1)
        self.choice = QComboBox()
        self.choice.setAccessibleName('Conversation model')
        for title, model in [('Auto · local model', 'auto'), ('OpenZero 1.7B',DEFAULT_LOCAL_MODEL),
                             ('Qwen3.5 9B','qwen3.5:9b'), ('Qwen3 8B','qwen3:8b'),
                             (QWEN4_LABEL+' · Local large',QWEN4_MODEL),('Qwen3.6 35B A3B',QWEN_LOCAL_MODEL)]:
            self.choice.addItem(title, model)
        for key, (label, *_) in EDITIONS.items():
            self.choice.addItem(label, key)
        header.addWidget(self.choice)
        models = QPushButton('Models')
        models.clicked.connect(self.models)
        header.addWidget(models)
        outer.addLayout(header)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split, 1)
        left = QWidget()
        video = QVBoxLayout(left)
        video.setContentsMargins(0,0,9,0)
        self.stage = PersonStage(state,motion=motion)
        video.addWidget(self.stage, 1)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setAccessibleName('Live call captions')
        self.caption.hide()
        video.addWidget(self.caption)
        controls = QHBoxLayout()
        controls.addWidget(QLabel('Expression'))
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
        self.video_menu.aboutToShow.connect(self._video_menu)
        self.videos.setMenu(self.video_menu)
        controls.addWidget(self.videos)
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
        split.addWidget(left)
        right = QFrame()
        side = QVBoxLayout(right)
        side.setContentsMargins(15,0,0,0)
        title = QHBoxLayout()
        subtitle = QLabel('Conversation')
        subtitle.setStyleSheet('font-size:18px;font-weight:600;')
        title.addWidget(subtitle,1)
        new = QPushButton('New chat')
        new.clicked.connect(self.new_chat)
        title.addWidget(new)
        side.addLayout(title)
        self.info = QLabel('On this device')
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        self.info.setObjectName('muted')
        side.addWidget(self.info)
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(True)
        self.transcript.setAccessibleName('Conversation with Zero')
        self.transcript.setPlaceholderText('Your conversation with Zero appears here.')
        self.transcript.setStyleSheet('QTextBrowser { background:#101c24; border-radius:10px; padding:12px; }')
        side.addWidget(self.transcript,1)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet('color:#ffdaa0;')
        self.notice.hide()
        side.addWidget(self.notice)
        compose = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText('Message Zero or ask to search the web…')
        self.input.setAccessibleName('Message Zero')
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
        self.voice.capture.changed.connect(self._capture_status)
        self.voice.utterance.connect(self.submit)
        self.voice.playback.connect(self.stage.playback)
        self.voice.word.connect(self.stage.word)
        self.voice.output.prepared.connect(self.stage.prepare)
        self.voice.output.ready_for_playback = self.stage.neural.ready_for_audio
        self.stage.warning.connect(self.warn)
        self.stage.engineStatus.connect(self.controls.status.setToolTip)
        self.voice.interruptRequested.connect(self.cancel_reply)
        self.voice.warning.connect(self.warn)
        self.load()
        self.captions.toggled.connect(self.save)
        self.choice.currentIndexChanged.connect(self.save)
        self.controls.headset.toggled.connect(self.save)
        self.controls.voices.triggered.connect(self.save)
        self.motion.toggled.connect(self.save)
        self.draw_transcript()

    def _video_menu(self):
        self.video_menu.clear()
        procedural = self.video_menu.addAction('Use 3D avatar')
        procedural.setCheckable(True)
        procedural.setChecked(self.stage.procedural)
        procedural.toggled.connect(self.stage.set_procedural)
        procedural.toggled.connect(self.save)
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
        label,ok=QInputDialog.getItem(self,'Performance video','When should Zero play this clip?',list(GESTURES.values()),0,False)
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
        self.stage.mouths.pop(key,None)
        if self.stage.isVisible() and self.stage.motion:
            self.stage.deck.start()
            if key!='idle':
                self.stage.perform([key])

    def load(self):
        try:
            data = json.loads(self.file.read_text(encoding='utf-8'))
            if not isinstance(data,dict) or not isinstance(data.get('messages'),list):
                raise ValueError('Invalid conversation')
            self.history = [m for m in data['messages'] if isinstance(m,dict) and m.get('role') in ('user','assistant') and isinstance(m.get('content'),str)]
            self.choice.setCurrentIndex(max(0,self.choice.findData(data.get('model','auto'))))
            self.controls.headset.setChecked(data.get('headphones') is True)
            self.captions.setChecked(data.get('captions', True) is not False)
            for action in self.controls.voices.actions():
                if action.data()==data.get('voice','auto'):
                    action.setChecked(True)
                    self.voice.output.preference = action.data()
            if isinstance(data.get('motion'), bool):
                self.motion.setChecked(data['motion'])
            self.stage.use_live_gpu(data.get('live_gpu',True) is not False)
            self.stage.set_original_speech(data.get('original_speech',True) is not False)
            self.stage.set_procedural(data.get('procedural') is True)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, UnicodeError):
            self.warn('The saved conversation could not be read. The previous file will be kept.')
            if self.file.is_file():
                self.file = self.file.with_name(f'conversation-recovered-{time.time_ns()}.json')

    def save(self, *_):
        data = dict(messages=self.history,model=self.choice.currentData(),captions=self.captions.isChecked(),headphones=self.controls.headset.isChecked(),
                    voice=self.voice.output.preference,motion=self.motion.isChecked(),live_gpu=self.stage.live_gpu,
                    original_speech=self.stage.original_speech,procedural=self.stage.procedural)
        try:
            atomic_write(self.file,json.dumps(data,ensure_ascii=False).encode('utf-8'))
        except OSError as exc:
            self.warn('Could not save this conversation. '+str(exc))

    def warn(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def new_chat(self):
        self.leave()
        if self.history:
            try:
                self.file.rename(self.file.with_name(f'conversation-{time.time_ns()}.json'))
            except OSError as exc:
                self.warn('Could not archive the previous conversation. '+str(exc))
                return
        self.history = []
        self.file = self.state/'ai-person'/'conversation.json'
        self.input.clear()
        self.warn('')
        self.stage.expression('neutral')
        self.draw_transcript()
        self.save()

    def select_expression(self):
        self.stage.expression(self.mood.currentData() if self.mood.currentData()!='auto' else self.explicit or 'neutral')

    def toggle_call(self):
        if self.voice.active:
            self.leave()
        else:
            self.cancel_reply()
            self.warn('')
            self.preload_stop = threading.Event()
            threading.Thread(target=preload,args=(self.state,self.choice.currentData(),self.preload_stop,self._native_available(self.choice.currentData())),daemon=True).start()
            self.voice.start()
            if self.stage.motion:
                self.stage.warm_video()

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

    def submit(self, text):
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
        self.explicit = requested_mood(text)
        self.select_expression()
        actions=self.actions=actions_for(text)
        from person_stage import MOOD_CLIPS
        gestures=[key for key in GESTURES if not self.stage.procedural
                  and key not in ('idle','thinking','speaking','hello','goodbye','clarify') and self.stage.deck.available(key)]
        moods=[key for key in MOODS if self.stage.procedural or key=='neutral' or MOOD_CLIPS.get(key,key) in gestures]
        performance_note = ('Voice call is active.' if self.voice.active else 'This turn is typed. Voice call is off.')
        if self.create_in_studio:
            performance_note += ' A direct request for an image, video or Blender 3D scene opens a creation task in Studio.'
        if self.voice.active:
            performance_note += ' Microphone is muted.' if self.voice.muted else ' Microphone input is enabled.'
        if self.stage.motion:
            performance_note += ' Available silent cues: '+', '.join(dict.fromkeys([*moods,*gestures]))+'.'
        else:
            performance_note += ' Motion is off. Respond in words only.'
        if self.stage.procedural and set(actions)-{'hello','goodbye'}:
            performance_note += ' The 3D portrait performs facial expressions. Filmed mode is needed for body gestures.'
            self.warn('Switch off the 3D avatar in Video options for filmed gestures.')
        elif not self.stage.procedural and actions:
            actual=self.stage.perform(actions)
            missing=[GESTURES[a] for a in actions if a not in actual]
            if actual:
                performance_note+=' The video player accepted these visible actions: '+', '.join(GESTURES[a] for a in actual)+'.'
            if missing:
                performance_note+=' The video could not perform '+', '.join(missing)+'.'
                self.warn('Add a performance under Video options for '+', '.join(missing)+'.')
        self.direction = Direction()
        self.part = ''
        self.sources = []
        self.history.append({'role':'user','content':text})
        self.save()
        self.draw_transcript()
        self.serial += 1
        serial = self.serial
        stop = self.stop_event = threading.Event()
        if self.voice.active:
            self.voice.begin_reply()
        else:
            self.stage.status('thinking','Thinking')
        events = self.events
        def publish(kind, data):
            if not stop.is_set() and kind in ('status','model','delta','message','sources'):
                events.event.emit(serial, kind, data)
        history, selection = list(self.history), self.choice.currentData()
        if selection == 'auto' and self.native_default in EDITIONS and self._native_available(self.native_default):
            from hardware_probe import cached
            hardware = cached(self.state)
            if pick_model('auto', [], hardware, {}, qwen4_ready=True) == QWEN4_MODEL:
                selection = self.native_default
        ready = self._native_available(selection)
        web_settings = self.web_settings()
        def work():
            try:
                reply(self.state,history,selection,stop,publish,native_profile=self.native_profile,
                      native_ready=ready,performance_note=performance_note,**web_settings)
            except Exception as exc:
                if not stop.is_set():
                    events.event.emit(serial,'error',str(exc) or type(exc).__name__)
            finally:
                if not stop.is_set():
                    events.event.emit(serial,'finished',None)
        threading.Thread(target=work,daemon=True).start()

    def take(self, mood, content):
        if mood and not self.explicit and not self.actions and self.mood.currentData()=='auto':
            if mood in MOODS:
                self.stage.expression(mood,brief=True)
            elif self.stage.motion and mood not in ('speaking','hello','goodbye','clarify','thinking','idle') and self.stage.deck.available(mood):
                self.stage.perform([mood],brief=True)
        if content:
            self.part += content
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
            title = {DEFAULT_LOCAL_MODEL:'OpenZero 1.7B',QWEN_LOCAL_MODEL:'Qwen3.6 35B A3B',QWEN4_MODEL:QWEN4_LABEL, **{k:v[0] for k,v in EDITIONS.items()}}.get(data,data)
            self.info.setText('On this device  ·  '+title)
        elif kind=='status':
            self.controls.status.setText(str(data))
        elif kind=='sources':
            self.sources = data
        elif kind=='error':
            self.warn(data)
        elif kind=='finished':
            self.stop_event = None
            self.take(*self.direction.feed('',final=True))
            if self.part.strip():
                entry = {'role':'assistant','content':self.part.strip()}
                if self.sources:
                    entry['sources'] = self.sources
                self.history.append(entry)
            self.part = ''
            self.sources = []
            self.save()
            self.draw_transcript()
            if self.voice.active:
                self.voice.finish()
            else:
                self.stage.status('ready','Ready to call')

    def cancel_reply(self):
        self.serial += 1
        self.stage.interrupt()
        if self.stop_event:
            self.stop_event.set()
        self.stop_event = None
        if self.part.strip():
            self.history.append({'role':'assistant','content':self.part.strip(),'interrupted':True})
            self.save()
        self.part = ''
        self.sources = []
        self.draw_transcript()

    def leave(self):
        if self.preload_stop:
            self.preload_stop.set()
            self.preload_stop = None
        self.cancel_reply()
        self.voice.end()
        self.stage.neural.close()
        self.stage.playback(None)
        if self.native_release:
            self.native_release()

    def hideEvent(self, event):
        if self.voice.active or self.stop_event:
            self.leave()
        elif self.native_release:
            self.native_release()
        super().hideEvent(event)

    def draw_transcript(self):
        latest = self.history[-1] if self.history else {}
        caption = self.part or latest.get('content', '')
        prefix = 'Zero' if self.part or latest.get('role') == 'assistant' else 'You'
        tail = caption[-190:].split(' ', 1)[-1] if len(caption) > 190 else caption
        self.caption.setText(prefix + ' · ' + tail)
        self.caption.setVisible(bool(tail and self.captions.isChecked()))
        bar = self.transcript.verticalScrollBar()
        bottom = bar.value() >= bar.maximum()-3
        pos = bar.value()
        entries = self.history[-80:] + ([{'role':'assistant','content':self.part}] if self.part else [])
        html = []
        for entry in entries:
            mine = entry['role']=='user'
            title, color = ('You','#acdacf') if mine else ('Zero','#e4bb82')
            text = escape(entry['content']).replace('\n','<br>')
            interrupted = ' · interrupted' if entry.get('interrupted') else ''
            html.append(f'<p style="margin-top:12px;color:{color}"><b>{title}</b>{interrupted}</p><p style="color:#edf0ed">{text}</p>')
            sources = entry.get('sources')
            if not mine and isinstance(sources, list):
                links = []
                for source in sources[:4]:
                    url = public_source_url(source.get('url')) if isinstance(source, dict) else None
                    if url:
                        label = escape(str(source.get('title') or url)[:140])
                        links.append(f'<a href="{escape(url)}">{label}</a>')
                if links:
                    html.append('<p>Sources<br>' + '<br>'.join(links) + '</p>')
        self.transcript.setHtml(''.join(html))
        bar.setValue(bar.maximum() if bottom else pos)
