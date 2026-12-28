"""Local voice activity detection and playback-timed mouth shapes for AI Person."""
from collections import deque
import ctypes
from dataclasses import dataclass, replace
from functools import lru_cache
import math
from pathlib import Path
import re
import sys
import wave

from call_speech import zmath_call as speech_rule


FORMATS = {'UInt8': ('B', 1, 128.), 'Int16': ('h', 2, 32768.),
           'Int32': ('i', 4, 2147483648.), 'Float': ('f', 4, 1.)}
FRAME_SECONDS = .02
_RMS_SCALE = 10**12  # Trillionths of full scale in call_speech.zm.
_SECOND_NS = 10**9


@lru_cache(maxsize=1)
def signal_library():
    suffix = '.dll' if sys.platform == 'win32' else '.dylib' if sys.platform == 'darwin' else '.so'
    path = Path(__file__).resolve().parent / 'native' / ('person_signal' + suffix)
    try:
        return ctypes.CDLL(str(path))
    except OSError:
        return None


@lru_cache(maxsize=1)
def native_analyser():
    try:
        function=signal_library().zero_pcm_stats
    except AttributeError:
        return None
    function.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
    function.restype = ctypes.c_int
    return function


def pcm_stats(data, sample_format, channels, rate):
    if not data:
        return 0., 0.
    function = native_analyser()
    if function is not None:
        rms, crossings = ctypes.c_double(), ctypes.c_double()
        if function(bytes(data), len(data), tuple(FORMATS).index(sample_format), channels, rate,
                    ctypes.byref(rms), ctypes.byref(crossings)):
            return rms.value, crossings.value
    code, width, full_scale = FORMATS[sample_format]
    usable = len(data) // (width * channels) * width * channels
    samples = memoryview(data)[:usable].cast(code)
    if not samples:
        return 0., 0.
    energy = 0.
    rises = 0
    previous = [0.] * channels
    bias = 128 if code == 'B' else 0
    for i, raw in enumerate(samples):
        value = (raw - bias) / full_scale
        if code == 'f':
            value = max(-1., min(1., value)) if math.isfinite(value) else 0.
        channel = i % channels
        energy += value * value
        rises += i >= channels and previous[channel] <= 0 < value
        previous[channel] = value
    return math.sqrt(energy / len(samples)), rises * rate / len(samples)


class TurnGate:
    """Keep a short lead-in. Count actual PCM frames, independently of device packet size."""
    def __init__(self, rate, channels, sample_format, *, pause=.72, maximum=90):
        self.rate, self.channels, self.format = rate, channels, sample_format
        self.frame_bytes = max(1, round(rate * FRAME_SECONDS)) * channels * FORMATS[sample_format][1]
        self.pause_frames = max(1, round(pause / FRAME_SECONDS))
        self.max_frames = max(1, round(maximum / FRAME_SECONDS))
        self.lead = deque(maxlen=15)
        self.pending = bytearray()
        self.samples = bytearray()
        self.noise = .001
        self.peak = 0.
        self.level = 0.
        self.onset = self.silence = self.recorded = 0
        self.started = self.complete = False

    def feed(self, data):
        if self.complete:
            return
        self.pending.extend(data)
        offset = 0
        while len(self.pending) - offset >= self.frame_bytes:
            frame = bytes(self.pending[offset:offset + self.frame_bytes])
            offset += self.frame_bytes
            self.level, _ = pcm_stats(frame, self.format, self.channels, self.rate)
            level = round(self.level * _RMS_SCALE)
            noise = round(self.noise * _RMS_SCALE)
            if not self.started:
                self.lead.append(frame)
                updated = speech_rule('noise_sample', level, noise)
                self.onset = speech_rule('speech_onset', self.onset, int(updated == -1))
                if updated >= 0:
                    self.noise = updated / _RMS_SCALE
                if self.onset >= 5:
                    self.started = True
                    self.samples.extend(b''.join(self.lead))
                    self.recorded = len(self.lead)
                    self.lead.clear()
                continue
            self.samples.extend(frame)
            self.recorded += 1
            peak = speech_rule('speech_peak', level, round(self.peak * _RMS_SCALE))
            self.peak = max(0, peak) / _RMS_SCALE
            self.silence = speech_rule('quiet_frames', level, noise, peak, self.silence)
            tail = speech_rule('finish_turn', [self.recorded, self.silence, self.pause_frames, self.max_frames])
            if tail != -1:
                self.complete = True
                # Invalid state ends the turn without removing any audio.
                trim = max(0, tail) * self.frame_bytes
                if trim:
                    del self.samples[-trim:]
                break
        del self.pending[:offset]


def speech_units(text):
    units = []
    for group in re.findall(r'oo|ou|ow|ee|ea|ie|[a-z]|\s+', text.casefold()):
        if group in ('oo', 'ou', 'ow', 'o', 'u', 'w', 'q', 'r'):
            shape, weight = 'round', 2
        elif group in ('ee', 'ea', 'ie', 'e', 'i', 'y'):
            shape, weight = 'wide', 2
        elif group in ('f', 'v', 's', 'z', 't', 'd'):
            shape, weight = 'teeth', 1
        elif group in ('m', 'b', 'p'):
            shape, weight = 'rest', 1
        elif group.isspace():
            continue
        else:
            shape, weight = 'open', 2 if group == 'a' else 1
        units.extend([shape] * weight)
    return units or ['open']


# System voices can announce word boundaries without providing audio samples.
# These are approximate mouth targets. Measured visemes take precedence.
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_SOUNDS = re.compile(r'oo|ou|ow|ee|ea|ie|sh|ch|th|ph|[a-z]')
_DIGRAPHS = {'oo':'u','ou':'o','ow':'o','ee':'i','ea':'i','ie':'i',
             'sh':'ʃ','ch':'ʧ','th':'θ','ph':'f','c':'k','q':'k','x':'s'}


class WordClock:
    """Adjust estimated articulation to word onsets without rewinding a jaw."""
    def __init__(self, marks):
        self.marks = marks
        self.next = 0
        self.origin = self.offset = self.goal = 0.

    def at(self, elapsed):
        # Repeated paints at a timestamp must produce the same mouth position.
        ticks = speech_rule('word_time', round(elapsed * _SECOND_NS), round(self.origin * _SECOND_NS),
                            round(self.offset * _SECOND_NS), round(self.goal * _SECOND_NS))
        return max(0, ticks) / _SECOND_NS

    def hear(self, word, elapsed):
        match = _WORD.search(word[:96].casefold())
        if not match or elapsed < self.origin:
            return
        for i in range(self.next, min(len(self.marks), self.next+5)):
            token,stamp = self.marks[i]
            if token == match[0]:
                self.next = i+1
                self.offset = self.at(elapsed)-elapsed
                self.origin = elapsed
                self.goal = stamp-elapsed
                return


@dataclass(frozen=True)
class SpeechTrack:
    frames: tuple
    interval: float
    envelope: tuple = ()
    film_plan: object = None
    phones: tuple = ()
    motion: tuple = ()
    word_marks: tuple = ()

    def pose(self, seconds):
        index = int(max(0., seconds) / self.interval)
        if index >= len(self.frames):
            return 'rest', 0.
        return self.frames[index]

    @classmethod
    def from_system_text(cls, text):
        """Bounded fallback for speech engines without an audio track."""
        from speech_motion import cues
        frames, levels, phones, marks = [], [], [], []
        text = text[:1024].casefold()
        words = list(_WORD.finditer(text))[:96]
        for i, word in enumerate(words):
            token = word[0][:64]
            marks.append((token, len(frames)*.04))
            units = speech_units(token)
            sounds = [_DIGRAPHS.get(s,s) for s in _SOUNDS.findall(token)[:18]]
            if not sounds:
                # Unknown script or a number. Estimate an open/close rhythm
                # from its length without asserting a specific pronunciation.
                sounds = ['ə','t'] * min(8,max(1,(len(token)+1)//2))
            weights = [1.6 if s in 'aeiouy' else 1.1 if s in 'pbmfv' else .86 for s in sounds]
            count = min(18, 3+round(.88*sum(weights)))
            start = len(frames)*40
            span = 40*count/sum(weights)
            cursor = 0.
            for sound,weight in zip(sounds,weights):
                end = cursor+span*weight
                phones.append((sound,start+round(cursor),start+round(end)))
                cursor = end
            for j in range(count):
                pos = (j+.5)/count
                shape = units[int(pos*len(units))]
                strength = (.39+.30*math.sin(math.pi*pos))*(.72 if shape=='rest' else 1.)
                frames.append((shape,0. if shape=='rest' else strength))
                levels.append(strength)
            next_start = words[i+1].start() if i+1<len(words) else len(text)
            gap = text[word.end():min(next_start,word.end()+10)]
            pause = 6 if re.search(r'[.!?…。！？]',gap) else 3 if re.search(r'[,;:，、]',gap) else 0
            frames.extend([('rest',0.)]*pause)
            levels.extend([0.]*pause)
        if not frames:
            return None
        return cls(tuple(frames),.04,tuple(levels),phones=cues(phones,len(frames)*.04),
                   word_marks=tuple(marks))

    @classmethod
    def from_wav(cls, path, text, *, phones=None):
        levels = []
        with wave.open(str(path)) as wav:
            rate, channels = wav.getframerate(), wav.getnchannels()
            fmt = {1: 'UInt8', 2: 'Int16', 4: 'Int32'}.get(wav.getsampwidth())
            if fmt is None or not 1 <= channels <= 8 or not 8000 <= rate <= 192000:
                return cls((), .04)
            samples = max(1, round(rate * .04))
            duration = wav.getnframes()/rate
            interval = samples / rate
            while block := wav.readframes(samples):
                levels.append(pcm_stats(block, fmt, channels, rate))
        if not levels:
            return cls((), interval)
        sorted_levels = sorted(level for level, _ in levels)
        upper = max(.035, sorted_levels[int(.9 * (len(levels) - 1))])
        floor = max(.003, upper * .045)
        voiced = max(1, sum(level > floor for level, _ in levels))
        units = speech_units(text)
        result = []
        envelope = []
        position = 0
        for level, frequency in levels:
            if level <= floor:
                result.append(('rest', 0.))
                envelope.append(0.)
                continue
            shape = units[min(len(units) - 1, position * len(units) // voiced)]
            if frequency > 2900:
                shape = 'teeth'
            position += 1
            opening = min(1., (level / upper) ** .65)
            result.append((shape, opening if shape != 'rest' else 0.))
            # Keep the measured energy even when the text estimate places a
            # closed consonant here. A spelling estimate must not mute a vowel.
            envelope.append(opening)
        from speech_motion import cues, movement, simple_shapes
        track=cls(tuple(result),interval,tuple(envelope),phones=cues(phones,duration,rate))
        if not track.phones:
            return track
        curves=movement(track)
        return replace(track,motion=curves,frames=simple_shapes(track.frames,track.envelope,curves))
