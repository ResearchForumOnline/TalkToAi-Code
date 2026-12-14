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


FORMATS = {'UInt8': ('B', 1, 128.), 'Int16': ('h', 2, 32768.),
           'Int32': ('i', 4, 2147483648.), 'Float': ('f', 4, 1.)}
FRAME_SECONDS = .02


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
            if not self.started:
                self.lead.append(frame)
                if self.level > max(.0018, self.noise * 2.7):
                    self.onset += 1
                else:
                    self.onset = max(0, self.onset - 2)
                    self.noise += .045 * (min(self.level, .08) - self.noise)
                if self.onset >= 5:
                    self.started = True
                    self.samples.extend(b''.join(self.lead))
                    self.recorded = len(self.lead)
                    self.lead.clear()
                continue
            self.samples.extend(frame)
            self.recorded += 1
            self.peak = max(self.level, self.peak * .993)
            release = max(.0011, self.noise * 1.8, min(.018, self.peak * .09))
            self.silence = self.silence + 1 if self.level < release else 0
            if self.silence >= self.pause_frames or self.recorded >= self.max_frames:
                self.complete = True
                # Leave a short speech tail for the recognizer, not the entire turn-taking pause.
                trim = max(0, self.silence - 9) * self.frame_bytes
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


@dataclass(frozen=True)
class SpeechTrack:
    frames: tuple
    interval: float
    envelope: tuple = ()
    film_plan: object = None
    phones: tuple = ()
    motion: tuple = ()

    def pose(self, seconds):
        index = int(max(0., seconds) / self.interval)
        if index >= len(self.frames):
            return 'rest', 0.
        return self.frames[index]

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
