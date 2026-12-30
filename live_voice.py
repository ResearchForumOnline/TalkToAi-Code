"""Hands-free turns, ordered local speech synthesis and playback for all three workspaces."""
from collections import deque
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt
from voice_dialog import VoiceController
from voice_engines import settings, WavePlayer
from person_audio import SpeechTrack
from call_speech import zmath_call as speech_rule


_IGNORE, _CHECK_STOP, _SUBMIT, _INTERRUPT, _TRY_GESTURE = range(5)


# Count standalone initials commonly pronounced letter by letter. Leave
# ordinary capitals and pieces of a model tag or filename unchanged.
_INITIALS = re.compile(r'(?<![\w./:+-])(?:AI|API|CPU|GPU|LLM|PC|SSD|UI|USB)(?![\w./:+-])')


def _spoken_cost(text):
    return (len(text) + 4 * sum(ch.isdigit() for ch in text)
            + 2 * sum(map(len, _INITIALS.findall(text))))


def _opening_pause(phrase):
    """Score possible first breath groups before queuing the two clips."""
    if not 20 <= len(phrase) <= 192:
        return None
    # A trailing label such as "(local Ollama)" stays with its identifier.
    body = re.sub(r'\s+\([^()]*\)[.!?]?\s*$', '', phrase)
    if any(char in body for char in '()[]{}"/'):
        return None
    if _spoken_cost(phrase) < 60:
        return None
    words = list(re.finditer(r'\S+', phrase))
    # Whole answers with an introductory clause can arrive in a single
    # event. Do not change ordinary short replies or break at an arbitrary
    # word just because the tokenizer happened to end a chunk there.
    best, score = None, 0
    for i in range(4, len(words)-2):
        prev, following = words[i-1][0], words[i][0].casefold()
        if words[i].start() >= len(body):
            break
        if prev.endswith((',', ';', ':', '—')):
            kind = 2
        elif following in ('but','so','because','which','while','when','although','unless','where','before','after'):
            kind = 1
        elif following in ('and', 'or') and ',' in phrase[:words[i-1].end()]:
            kind = 1
        elif i >= 6 and following in ('is', 'uses', 'runs', 'supports'):
            # A long named subject can span a full breath by itself.
            if not any(word[0][0].isupper() for word in words[1:i]):
                continue
            kind = 0
        elif following in ('to', 'with', 'from', 'for', 'by', 'into', 'in'):
            if i < 6 and not any(c.isdigit() for c in phrase[:words[i-1].end()]):
                continue
            kind = 0
        else:
            continue
        pos = words[i-1].end()
        left, right = phrase[:pos], phrase[words[i].start():]
        rank = speech_rule('opening_pause', _spoken_cost(left), _spoken_cost(right),
                           i, len(words)-i, kind)
        if rank > score:
            best, score = pos, rank
    return best


class Phrases:
    """Wait for sentence/clause boundaries across arbitrary token splits."""
    def __init__(self, *, quick_start=False):
        self.text = ''
        self.quick_start = self.call = quick_start

    def feed(self, part, *, final=False):
        self.text += part
        out = []
        while self.text:
            split = None
            for match in re.finditer(r'[.!?]+[”"’)]*(?=\s)|\n+|[,;:—](?=\s)', self.text):
                prefix = self.text[:match.end()]
                if match.group()[0] in ',;:—' and len(prefix) < (44 if self.call else 86):
                    continue
                # Render a short greeting with its next clause so it cannot end
                # while the voice is still synthesizing the rest of the sentence.
                if re.fullmatch(r'(?:hi|hello|hey|sure|okay|yes|no|thanks)[.!]+', prefix.strip(), re.I):
                    continue
                if re.search(r'\b(?:Mr|Mrs|Ms|Dr|St|Prof|e\.g|i\.e|[A-Z])\.$', prefix):
                    continue
                split = match.end()
                break
            # Every chunk restarts the voice's intonation. Give punctuation a
            # chance to arrive before guessing a break in a long spoken turn.
            limit = 72 if self.quick_start and not final else 112 if self.call else 190
            if split is None and self.quick_start and limit < len(self.text) <= 96:
                split = _opening_pause(self.text)
            if split is None and self.call and len(self.text) > limit:
                offset = 32 if self.quick_start else 48
                clause = re.search(r'\s+(?=(?:but|so|because|which|while|when|although|unless|where)\s)',
                                   self.text[offset:limit], re.I)
                if clause:
                    split = offset + clause.start()
            if split is None and len(self.text) > limit:
                # Leave enough context for the next call clip to stand alone.
                split = self.text.rfind(' ', limit // 2, limit - (12 if self.call else 5))
                if split < 0:
                    split = None
            if split is None:
                if not final:
                    break
                split = len(self.text)
            if self.quick_start:
                split = _opening_pause(self.text[:split]) or split
            phrase, self.text = self.text[:split].strip(), self.text[split:].lstrip()
            if phrase:
                self.quick_start = False
                out.append(phrase)
        return out


def spoken_text(text):
    text = re.sub(r'\[([^\]\n]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    return re.sub(r'\s+', ' ', re.sub(r'[*#\x60]', '', text)).strip()


def spoken_summary(text, *, compact=False):
    text = str(text)
    if compact and text.lstrip().startswith('{'):
        try:
            details = json.loads(text)
        except (ValueError, RecursionError):
            details = None
        if isinstance(details, dict) and {'project', 'engine', 'checks'} <= details.keys():
            return 'The project details are in the conversation.'
    text = re.sub(r'\x60{3}[\s\S]*?(?:\x60{3}|$)', ' The code is in the conversation. ', text)
    if compact and len(text)>700:
        sentences = Phrases().feed(text, final=True)
        result = ''
        for sentence in sentences:
            if len(result)+len(sentence)>610:
                break
            result += ' '+sentence
        text = (result.strip() or text[:570].rsplit(' ',1)[0])+'. The full result is in the conversation.'
    return spoken_text(text)


def voice_backend(state, persona, preference='auto'):
    values = settings(state)
    def files(keys):
        return all(isinstance(values.get(k), str) and Path(values[k]).is_file() for k in keys)

    voice = None
    if preference != 'fast' and (persona or values.get('reader') == 'kokoro') and files(('kokoro_python', 'kokoro_model')):
        if persona:
            names = ('bm_fable', 'bm_george', 'bm_lewis')
            if preference in names:
                names = (preference, *(name for name in names if name != preference))
            folder = Path(values['kokoro_model']).parent
            voice = next((folder / (name+'.bin') for name in names if (folder / (name+'.bin')).is_file()), None)
        elif files(('kokoro_voice',)):
            voice = Path(values['kokoro_voice'])

    low_core_windows = os.name == 'nt' and (os.cpu_count() or 1) <= 4
    if preference == 'fast' or (preference == 'auto' and low_core_windows and not (persona and voice)):
        if os.name=='nt':
            from voice_transcription import _windows_powershell
            shell = _windows_powershell()
            script = Path(__file__).resolve().parent/'scripts'/'call-voice-windows.ps1'
            if shell and script.is_file():
                return 'sapi', [str(shell),'-NoProfile','-NoLogo','-NonInteractive','-Command',script.read_text(encoding='utf-8')]
        return 'system', []
    if voice is not None:
        worker = Path(__file__).resolve().parent/'scripts'/'media-voice-worker.py'
        return 'kokoro', [values['kokoro_python'], '-u', str(worker), 'serve', values['kokoro_model'], str(voice)]
    if not persona and files(('piper_cli','piper_voice')):
        return 'piper', [values['piper_cli'], '--model', values['piper_voice']]
    return 'system', []


def _discard_wav(path):
    # A media backend can release its file handle after reporting Ready.
    # Keep the queue moving. The renderer's private directory is also
    # cleaned up when its worker exits.
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class Renderer(threading.Thread):
    """One warmed engine per call. Only two phrases are ever scheduled ahead."""
    def __init__(self, owner, state, backend, argv):
        super().__init__(daemon=True)
        self.owner, self.state, self.backend, self.argv = owner, state, backend, argv
        # Snapshot GUI-owned settings before entering the worker. A voice
        # selection change starts a new renderer and retires the previous one.
        self.persona = bool(getattr(owner, 'persona', False))
        self.device_voice = getattr(owner, 'preference', None) == 'fast'
        self.jobs = queue.Queue()
        self.cancel = threading.Event()
        self.engine_ready = threading.Event()
        self.lock = threading.Lock()
        self.process = None
        self.discard_through = 0
        self.pipe_lock = threading.Lock()
        self.inflight = None

    def retire(self, through):
        """Stop stale neural synthesis without paying to load the voice again."""
        if through <= self.discard_through:
            return
        self.discard_through = through
        if self.backend != 'kokoro':
            return
        with self.pipe_lock:
            current = self.inflight
            if current is None or current > through:
                return
            try:
                self.send(self.process, {'cancel': current})
            except (OSError, ValueError):
                # Process exit is already handled by the reader.
                pass

    @staticmethod
    def send(process, message):
        process.stdin.write((json.dumps(message)+'\n').encode())
        process.stdin.flush()

    def close(self):
        self.cancel.set()
        self.jobs.put(None)
        with self.lock:
            process = self.process
        # Only the worker waits for process exit and closes pipes. The GUI
        # must be able to hang up even if CreateProcess or wait is blocked.
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass

    def spawn(self, args, env=None):
        if self.cancel.is_set():
            raise InterruptedError()
        process = subprocess.Popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        with self.lock:
            self.process = process
        # close() may have run before the process was published. The
        # worker's finally block must still terminate and reap that child.
        if self.cancel.is_set():
            raise InterruptedError()
        return process

    def read(self, process):
        while not self.cancel.is_set():
            line = process.stdout.readline()
            if not line:
                raise OSError('The local speech engine closed.')
            try:
                value = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(value, dict) and ('ready' in value or 'error' in value):
                return value
        raise InterruptedError()

    def run(self):
        from media_setup import library_directory
        try:
            directory = library_directory(self.state, self.state) / 'call-audio'
            directory.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=directory, ignore_cleanup_errors=True) as scratch:
                try:
                    process = None
                    if self.backend == 'kokoro':
                        process = self.spawn([*self.argv, scratch],
                            dict(os.environ,TALKTOAI_CALL_ACTOR=str(int(self.persona))))
                    elif self.backend == 'sapi':
                        process = self.spawn(self.argv,dict(os.environ,TALKTOAI_CALL_AUDIO=scratch,
                            TALKTOAI_CALL_ACTOR=str(int(self.persona)),
                            TALKTOAI_DEVICE_VOICE='1' if self.device_voice else '0'))
                    if process and not self.read(process).get('ready'):
                        raise OSError('The local voice could not start.')
                    if process and not self.cancel.is_set():
                        self.engine_ready.set()
                    while not self.cancel.is_set():
                        job = self.jobs.get()
                        if job is None:
                            break
                        identifier, text = job
                        if identifier <= self.discard_through:
                            continue
                        file = Path(scratch) / f'{identifier}.wav'
                        phones = None
                        if process is not None:
                            self.send(process, {'id':identifier, 'text':text})
                            with self.pipe_lock:
                                self.inflight = identifier
                                if self.backend == 'kokoro' and identifier <= self.discard_through:
                                    self.send(process, {'cancel': identifier})
                            try:
                                reply = self.read(process)
                            finally:
                                with self.pipe_lock:
                                    self.inflight = None
                            if identifier <= self.discard_through and reply.get('id') == identifier:
                                _discard_wav(file)
                                continue
                            if reply.get('id') != identifier or not reply.get('ready'):
                                raise OSError(reply.get('error', 'The local voice returned an invalid response.'))
                            if self.persona and self.backend in ('kokoro','sapi'):
                                phones = reply.get('phones')
                        else:
                            one = self.spawn([*self.argv, '--output-file', str(file)])
                            one.communicate(text.encode('utf-8'))
                            if one.returncode:
                                raise OSError('Piper could not render this phrase.')
                        if identifier <= self.discard_through:
                            _discard_wav(file)
                            continue
                        track = SpeechTrack.from_wav(file, text, phones=phones) if phones else SpeechTrack.from_wav(file, text)
                        if self.persona and not self.cancel.is_set():
                            from dataclasses import replace
                            from speech_motion import movement
                            track = replace(track,motion=track.motion or movement(track))
                        if not self.cancel.is_set():
                            self.owner.rendered.emit(self, identifier, (file, track))
                finally:
                    child = self.process
                    if child is not None:
                        try:
                            if child.poll() is None:
                                child.kill()
                        except ProcessLookupError:
                            pass
                        finally:
                            child.wait()
                            child.stdin.close()
                            child.stdout.close()
        except Exception as exc:
            if not self.cancel.is_set():
                try:
                    self.owner.failed.emit(self, str(exc))
                except RuntimeError:
                    pass


class SpeechOutput(QObject):
    started = Signal(object)
    prepared = Signal(object,object)
    word = Signal(str)
    quiet = Signal()
    drained = Signal()
    problem = Signal(str)
    rendered = Signal(object, int, object)
    failed = Signal(object, str)

    def __init__(self, state, parent, *, persona=False):
        super().__init__(parent)
        self.state, self.persona = Path(state), persona
        self.player = WavePlayer(self)
        self.player.playbackStarted.connect(self.started)
        self.player.stateChanged.connect(self._end)
        self.rendered.connect(self._ready, Qt.QueuedConnection)
        self.failed.connect(self._fallback, Qt.QueuedConnection)
        self.runner = self.system = None
        self.backend = ''
        self.preference = 'auto'
        self.warm_preference = None
        self.pending = deque()
        self.waiting, self.ready = {}, {}
        self.opening = None
        self.serial = 0
        self.current = None
        self.input_done = False
        self.ready_for_playback = None
        self.sync_timer = QTimer(self)
        self.sync_timer.setSingleShot(True)
        self.sync_timer.setInterval(30)
        self.sync_timer.timeout.connect(self._pump)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._timeout)

    def warm(self, *, local_voice_only=False):
        """Optionally prepare only an already configured neural voice, silently."""
        if self.backend and self.preference != self.warm_preference:
            self.stop(close=True)
        if self.backend:
            return
        backend, args = voice_backend(self.state, self.persona, self.preference)
        if local_voice_only and backend != 'kokoro':
            return
        self.warm_preference = self.preference
        self.backend = backend
        if self.backend != 'system':
            self.runner = Renderer(self, self.state, self.backend, args)
            self.runner.start()

    def preparation_status(self):
        """Return a truthful readiness label and whether another poll is needed."""
        if self.runner and self.preference == self.warm_preference:
            if not self.runner.engine_ready.is_set():
                return 'Voice loading', True
            if self.opening and self.opening[0] not in self.ready:
                return 'Voice ready · Preparing greeting', True
            return ('Voice and greeting ready' if self.opening else 'Voice ready'), False
        if self.backend == 'system':
            return 'System voice on first reply', False
        return 'Voice unavailable' if self.backend == 'silent' else 'Voice on demand', False

    def prepare_opening(self, text):
        """Render at most one possible first clip. Only add() can authorize playback."""
        if (self.backend != 'kokoro' or not self.persona or not self.runner or self.pending
                or self.current or self.waiting or self.input_done):
            return
        text = spoken_text(text)
        if not text or len(text) > 112 or not any(c.isalnum() for c in text):
            return
        if self.opening and text == self.opening[1]:
            return
        self._forget_opening()
        self.serial += 1
        self.opening = self.serial, text
        self.runner.jobs.put(self.opening)

    def _forget_opening(self):
        if self.opening:
            identifier, _ = self.opening
            self.opening = None
            if self.runner:
                self.runner.retire(identifier)
            clip = self.ready.pop(identifier, None)
            if clip:
                _discard_wav(clip[0])

    def add(self, text):
        if not (text := spoken_text(text)):
            return
        self.warm()
        if self.opening:
            identifier, expected = self.opening
            if text == expected:
                self.opening = None
                self.waiting[identifier] = text
                if identifier in self.ready:
                    self.prepared.emit(*self.ready[identifier])
                self._pump()
                return
            self._forget_opening()
        self.serial += 1
        self.pending.append((self.serial, text))
        self._pump()

    def _pump(self):
        if self.backend == 'system':
            if self.pending and self.current is None:
                self.current = self.pending.popleft()
                try:
                    from PySide6.QtTextToSpeech import QTextToSpeech, QVoice
                    if self.system is None:
                        self.system = QTextToSpeech(self)
                        if self.persona:
                            available = self.system.availableVoices()
                            voice = next((v for v in available if v.gender()==QVoice.Male), None)
                            if voice is None:
                                self.system.deleteLater()
                                self.system = None
                                raise RuntimeError('Set up a male voice under Call options → Set up local voice and microphone models.')
                            self.system.setVoice(voice)
                        # A cancelled backend may still post its final Qt events.
                        self.system.stateChanged.connect(
                            lambda state, voice=self.system: self._system_state(state, voice))
                        self.system.sayingWord.connect(
                            lambda word, *_, voice=self.system:
                            self.word.emit(word) if voice is self.system and self.current else None)
                    if self.system.state()==QTextToSpeech.State.Error:
                        raise RuntimeError('No system speech voice is available.')
                    self.deadline.start(60000)
                    self.system.say(self.current[1])
                except Exception as exc:
                    self._unavailable(str(exc))
                return
        elif self.runner:
            while self.pending and len(self.waiting)<2:
                job = self.pending.popleft()
                self.waiting[job[0]] = job[1]
                self.runner.jobs.put(job)
            if self.waiting and self.current is None:
                first = next(iter(self.waiting))
                if first in self.ready:
                    file, track = self.ready[first]
                    if self.ready_for_playback and not self.ready_for_playback(track):
                        self.sync_timer.start()
                        return
                    self.ready.pop(first)
                    self.current = first, self.waiting.pop(first)
                    self.deadline.stop()
                    self.playing_file = file
                    self.player.play_file(file, track)
                    return
                if not self.deadline.isActive():
                    self.deadline.start(60000)
        if self.input_done and self.current is None and not self.pending and not self.waiting:
            self.input_done = False
            self.drained.emit()

    def finish(self):
        self._forget_opening()
        self.input_done = True
        self._pump()

    @Slot(object, int, object)
    def _ready(self, runner, job, result):
        held = self.opening and job == self.opening[0]
        if runner is not self.runner or (job not in self.waiting and not held) or job in self.ready:
            # A repeated delivery can reference the very same WAV. Its current
            # owner must finish using it before it is removed.
            file = result[0]
            if (file != getattr(self, 'playing_file', None)
                    and not any(f == file for f, _ in self.ready.values())):
                _discard_wav(file)
            return
        self.ready[job] = result
        if held:
            return
        self.prepared.emit(*result)
        self._pump()

    def _system_state(self, state, voice):
        if voice is not self.system or self.current is None:
            return
        if state.name == 'Speaking':
            self.started.emit(SpeechTrack.from_system_text(self.current[1]) if self.persona else None)
        elif state.name in ('Error', 'Ready'):
            self._end(state)

    def _end(self, state):
        if self.current is None:
            return
        self.current = None
        self.deadline.stop()
        if getattr(self, 'playing_file', None):
            _discard_wav(self.playing_file)
            self.playing_file = None
        self.quiet.emit()
        if state.name == 'Error':
            self._unavailable('Check your audio output or set up a local voice.')
        else:
            self._pump()

    def _timeout(self):
        if self.runner:
            self._fallback(self.runner, 'The voice engine timed out.')
        else:
            self._unavailable('The system voice timed out.')

    @Slot(object, str)
    def _fallback(self, runner, message):
        if runner is not self.runner:
            return
        self.runner = self.opening = None
        self.pending.extendleft(reversed(list(self.waiting.items())))
        self.waiting.clear()
        for file, _track in self.ready.values():
            _discard_wav(file)
        self.ready.clear()
        self.backend = 'system'
        self.deadline.stop()
        runner.close()
        self.problem.emit(message+' Switching to the system voice.')
        self._pump()

    def _unavailable(self, detail):
        self.stop()
        self.backend = 'silent'
        self.problem.emit(detail+' Replies remain in the transcript.')
        self.drained.emit()

    def stop(self, *, close=False):
        discard_runner = close or self.preference != self.warm_preference
        if self.runner and not discard_runner:
            # Retire queued IDs and interrupt the in-flight neural phrase.
            self.runner.retire(self.serial)
        self.sync_timer.stop()
        self.deadline.stop()
        self.input_done = False
        self.current = self.opening = None
        self.pending.clear()
        self.waiting.clear()
        for file, _track in self.ready.values():
            _discard_wav(file)
        self.ready.clear()
        self.player.stop()
        if getattr(self, 'playing_file', None):
            _discard_wav(self.playing_file)
            self.playing_file = None
        if self.system is not None:
            system, self.system = self.system, None
            system.stop()
            system.deleteLater()
        # A renderer with no queued work can speak the next turn without loading again.
        if self.runner and discard_runner:
            runner, self.runner = self.runner, None
            runner.close()
        if not self.runner:
            self.backend = ''
        self.quiet.emit()


class LiveVoice(QObject):
    """Speaker mode gates the microphone during replies. Headphones enable voice interruption."""
    changed = Signal(str, str)
    utterance = Signal(str)
    interruptRequested = Signal()
    playback = Signal(object)
    word = Signal(str)
    warning = Signal(str)
    micChanged = Signal(bool)

    def __init__(self, state, parent=None, *, persona=False):
        super().__init__(parent)
        self.capture = VoiceController(state, self)
        self.capture.refine_calls = persona
        # Optional video-call hook. A true result means the full direction
        # was handled locally. It must leave all other input untouched.
        self.hand_command = None
        self.output = SpeechOutput(state, self, persona=persona)
        self.capture.dictated.connect(self._heard)
        self.capture.speechStarted.connect(self._onset)
        self.capture.changed.connect(self._input)
        self.output.started.connect(self._started)
        self.output.word.connect(self.word)
        self.output.quiet.connect(self._quiet)
        self.output.drained.connect(self._drained)
        self.output.problem.connect(self.warning)
        self.active = self.headphones = self.responding = self.muted = False
        self.phase = 'idle'
        self.phrases = Phrases(quick_start=self.output.persona)
        self.serial = 0
        self.mic_available = True
        self.speech_played = False
        self.quiet_at = 0.
        self.overlap = False
        self.phrase_gap = QTimer(self)
        self.phrase_gap.setSingleShot(True)
        self.phrase_gap.timeout.connect(self._between_phrases)

    def _quiet(self):
        self.quiet_at = time.monotonic()
        if self.output.persona and self.active and self.responding and self.phase == 'speaking':
            # Don't cut from speaking to idle and back for every punctuation break.
            self.phrase_gap.start(680 if self.output.pending or self.output.waiting else 340)
            return
        self._between_phrases()

    def _between_phrases(self):
        if self.active and self.responding and self.phase == 'speaking':
            self.set_phase('waiting_audio', 'Preparing speech…')
        self.playback.emit(None)

    def _stop_cue(self, sequence):
        if not (self.active and self.headphones and self.responding and sequence==self.capture.sequence):
            return
        if self.output.current and re.search(r'\bstop zero\b', self.output.current[1], re.I):
            return
        self.interrupt(keep_mic=True)
        self.capture.stop('')
        self.overlap = False
        self.speech_played = False
        self.set_phase('listening','Go ahead')
        QTimer.singleShot(250, self.listen)

    def _playback_nearby(self):
        return self.speech_played and (self.output.current is not None or time.monotonic()-self.quiet_at < 1.2)

    def set_phase(self, phase, label):
        self.phase = phase
        self.changed.emit(phase, label)

    def start(self, *, muted=False):
        if self.active:
            return
        self.serial += 1
        self.active, self.mic_available, self.muted = True, True, muted
        self.speech_played = False
        self.overlap = False
        if not muted:
            self._open_recognizer()
        self.output.warm()
        if muted:
            self.set_phase('muted', 'Microphone off · type to hear replies')
        else:
            self.listen()

    def _open_recognizer(self):
        if self.capture.stream:
            return
        from stream_dictation import StreamDictation
        self.capture.stream = StreamDictation.open(self.output.state, self.capture)
        if self.capture.stream:
            self.capture.stream.complete.connect(self.capture.stream_finished)
            self.capture.stream.lateFinal.connect(self.capture.stream_late)
            self.capture.stream.partial.connect(self._partial)
            self.capture.stream.stopCue.connect(self._stop_cue)

    def _partial(self, sequence, text):
        if self.active and sequence==self.capture.sequence and self.capture.phase=='recording':
            if self.overlap:
                if re.search(r'\bstop zero\b',text,re.I):
                    self._stop_cue(sequence)
                return
            self.set_phase('listening','You · '+text)

    def listen(self):
        if self.active and self.mic_available and not self.muted and self.capture.phase=='idle' and (not self.responding or self.headphones):
            self.capture.record(hands_free=True)

    def set_muted(self, value):
        self.muted = value
        if value:
            self.capture.stop('')
            if not self.responding:
                self.set_phase('muted', 'Microphone muted')
        else:
            self.mic_available = True
            if self.active:
                self._open_recognizer()
            self.listen()

    def _input(self, phase, message):
        self.micChanged.emit(self.active and phase=='recording')
        if not self.active:
            return
        if phase=='idle':
            if not message or message.startswith('Added to your draft'):
                return
            if message.startswith('No speech was recognized'):
                QTimer.singleShot(100, self.listen)
            else:
                self.mic_available = False
                self.warning.emit(message)
                if not self.responding:
                    self.set_phase('typed', 'Type to talk · microphone unavailable')
        elif not self.responding:
            label = {'recording':'Listening', 'permission':'Opening microphone…', 'transcribing':'Transcribing…'}.get(phase, message)
            self.set_phase('listening' if phase=='recording' else phase, label)

    def _onset(self):
        if not self.active:
            return
        self.overlap = self.headphones and self._playback_nearby()
        if self.overlap or self.responding:
            return
        self.set_phase('listening', 'You’re speaking')

    def _heard(self, text):
        near_output = self.overlap or self.headphones and self._playback_nearby()
        self.overlap = False
        # Whisper can caption a cough, a breath or room noise in brackets.
        # Those captions are observations, never new conversation turns.
        if not text.strip() or re.fullmatch(r'(?:\s*(?:\[[^\]\n]*\]|\([^()\n]*\)|[♪♫….,!?*-]))+\s*', text):
            QTimer.singleShot(0, self.listen)
            return
        # Only observations reach the rule. The controller owns the original
        # transcript, current capture sequence and all device operations.
        filler = re.fullmatch(r'\s*(?:m{2,}|u+m+|u+h+|h+m+|mm[- ]?hmm+)[\s.,!…]*', text, re.I)
        stop_cue = re.search(r'\bstop zero\b', text, re.I)
        action = speech_rule('voice_turn', [int(bool(flag)) for flag in
                             (self.output.persona, self.responding, self.headphones, near_output, filler, stop_cue)])
        if action == _CHECK_STOP:
            self._stop_cue(self.capture.sequence)
            return
        if action not in (_SUBMIT, _INTERRUPT, _TRY_GESTURE):
            QTimer.singleShot(0, self.listen)
            return
        if action in (_INTERRUPT, _TRY_GESTURE):
            # A caller can direct the hands while waiting for a reply or
            # between phrases. Never forward anything overlapping playback.
            if (action == _TRY_GESTURE and self.active and not self.muted
                    and self.hand_command is not None and len(text) <= 320
                    and not re.search(r"\b(?:stop|cancel|pause|halt|no|not|never|don['’]?t)\b", text, re.I)
                    and self.hand_command(text.strip()) is True):
                QTimer.singleShot(0, self.listen)
                return
            self.interrupt(keep_mic=True)
        if self.headphones:
            # Recognition can return the interrupted audio tail with the fresh request.
            text = re.sub(r'^\s*stop[\s,]+zero\b[\s,!.:;-]*','',text,flags=re.I).strip()
            if not text:
                QTimer.singleShot(0,self.listen)
                return
        # Dictation is emitted just before the recognizer returns to idle.
        # A mute, switch or new recording can retire this input between the
        # signal and the queued submission without ending the entire call.
        serial, sequence = self.serial, self.capture.sequence
        def submit():
            if self.active and self.serial == serial and self.capture.sequence == sequence:
                self.utterance.emit(text)
        QTimer.singleShot(0, submit)

    def begin_reply(self):
        if not self.active:
            return
        if not self.headphones and self.capture.phase != 'idle':
            self.capture.stop('')
        self.phrases = Phrases(quick_start=self.output.persona)
        self.responding = True
        self.set_phase('thinking', 'Thinking')
        if self.headphones:
            QTimer.singleShot(0, self.listen)

    def feed(self, text):
        if self.active and self.responding and self.output.backend != 'silent':
            for phrase in self.phrases.feed(text):
                self.output.add(phrase)

    def finish(self):
        if self.active and self.responding:
            if self.output.backend != 'silent':
                for phrase in self.phrases.feed('', final=True):
                    self.output.add(phrase)
            self.output.finish()

    def _started(self, track):
        self.phrase_gap.stop()
        if self.active and self.responding:
            self.speech_played = True
            if self.headphones and self.capture.phase in ('recording', 'transcribing'):
                self.overlap = True
            if self.capture.stream:
                self.capture.stream.listen_for_stop(self.headphones)
            self.set_phase('speaking', 'Speaking · say “Stop Zero” to interrupt' if self.headphones and not self.muted else 'Speaking')
            self.playback.emit(track)

    def _drained(self):
        if not self.active or not self.responding:
            return
        self.responding = False
        if self.phrase_gap.isActive():
            self.phrase_gap.stop()
            self.playback.emit(None)
        if self.capture.stream:
            self.capture.stream.listen_for_stop(False)
        self.set_phase('muted' if self.muted else 'ready', 'Microphone muted' if self.muted else 'Ready')
        if self.speech_played and not self.muted:
            # Drop any unfinished capture of our loudspeaker (also invalidates
            # pending recognition). Reopen after the short acoustic tail.
            self.capture.stop('')
            self.overlap = False
            serial = self.serial
            QTimer.singleShot(300, lambda: self._resume_after_playback(serial))
        elif self.capture.phase=='recording':
            self.set_phase('listening', 'Listening')
        else:
            QTimer.singleShot(0, self.listen)

    def _resume_after_playback(self, serial):
        if self.active and self.serial == serial and not self.responding:
            self.speech_played = False
            self.listen()

    def interrupt(self, *, keep_mic=False, resume=True):
        if not self.active:
            return
        self.phrase_gap.stop()
        self.serial += 1
        if self.capture.stream:
            self.capture.stream.listen_for_stop(False)
        was_responding, self.responding = self.responding, False
        self.phrases = Phrases(quick_start=self.output.persona)
        self.output.stop()
        if was_responding:
            self.interruptRequested.emit()
        if not keep_mic:
            self.capture.stop('')
            self.speech_played = self.overlap = False
            if self.muted:
                self.set_phase('muted','Microphone muted')
            elif self.mic_available:
                if resume:
                    self.listen()
            else:
                self.set_phase('typed','Type to talk · microphone unavailable')

    def end(self):
        self.phrase_gap.stop()
        self.serial += 1
        self.active = self.responding = False
        self.capture.stop('')
        if self.capture.stream:
            self.capture.stream.close()
            self.capture.stream = None
        self.output.stop(close=True)
        self.set_phase('idle', 'Call ended')
