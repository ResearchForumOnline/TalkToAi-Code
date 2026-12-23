"""Agent Zero's local full-frame performances, driven by the call clock."""
from collections import deque
from functools import lru_cache
from pathlib import Path
import re
import zipfile

from PySide6.QtGui import QImage


MOVIE = Path(__file__).resolve().parent / 'assets' / 'zero-avatar' / 'agent-zero.frames'
LABELS = {'wave': 'Wave', 'nod': 'Nod', 'thumbs': 'Thumbs up', 'point': 'Point at me',
          'shrug': 'Shrug', 'explain': 'Explain with your hands', 'listen': 'Tilt your head',
          'think': 'Thinking pose', 'bow': 'Bow'}
ALIASES = {'hello': 'wave', 'goodbye': 'wave'}
# Each shot uses a normalized in/out point. The same neutral desk pose
# connects the end of one performance to the beginning of the next.
SEQUENCES = {
    'wave': (('lift', .85, 0, 1), ('sweep', .42, 0, 1), ('sweep', .36, 1, .09),
             ('sweep', .32, .09, .92), ('sweep', .39, .92, 0), ('lower', .91, 0, 1)),
    'nod': (('nod', .46, 0, .55), ('nod', .55, .55, 0)),
    'bow': (('nod', .86, 0, 1), ('nod', .4, 1, .96), ('nod', .83, .96, 0)),
    'thumbs': (('thumbs', .82, 0, .86), ('thumbs', .77, .86, 1), ('thumbs', .91, 1, 0)),
    'point': (('point', .8, 0, .9), ('point', .52, .9, 1), ('point', .89, 1, 0)),
    'think': (('think', 1.25, 0, .91), ('think', 1.14, .91, 1), ('think', 1.14, 1, 0)),
    'listen': (('listen', 1.34, 0, 1), ('listen', 1.53, 1, 0)),
    'shrug': (('explain', .85, 0, .43), ('explain', .28, .43, .51), ('explain', 1., .51, 0)),
    'explain': (('explain', 1.57, 0, 1), ('settle', 1.12, 0, 1)),
    'rest': (('speak', 3.75, 0, 1),),
    'breathe': (('speak', 2.62, 0, 1),),
    'attend': (('listen', 1.3, 0, .48), ('listen', 1.6, .48, 0)),
    'small_nod': (('nod', .4, 0, .32), ('nod', .56, .32, 0)),
    'lean': (('listen', .91, 0, .75), ('listen', 1.05, .75, 0)),
}


def direction(text):
    """Recognize complete directions without intercepting questions about gestures."""
    if len(text) > 216:
        return ()
    from hand_actions import spoken_direction
    patterns = {
        'wave': r'(?:wave(?: (?:hello|hi|at me|to me|goodbye|your (?:right )?hand))?|give (?:me )?a wave)',
        'thumbs': r'(?:(?:give|show)(?: me)? (?:a )?)?thumbs?[ -]?up',
        'point': r'point (?:at me|to me|at (?:the )?camera|at (?:the )?screen)',
        'shrug': r'shrug(?: your shoulders)?',
        'explain': r'(?:explain|talk|gesture) with (?:both |your )?hands|open your palms',
        'listen': r'tilt your head|listening pose',
        'think': r'(?:show (?:me )?(?:your )?)?thinking pose|look thoughtful',
        'bow': r'bow(?: your head)?|take a bow',
        'nod': r'nod(?: your head| yes)?',
    }
    parts = re.split(r',?\s+(?:and then|then|and)\s+|,\s*', spoken_direction(text))
    if len(parts) > 6:
        return ()
    keys = tuple(next((k for k, pattern in patterns.items() if re.fullmatch(pattern, part)), '')
                 for part in parts)
    return keys if all(keys) else ()


@lru_cache(maxsize=1)
def _index():
    """Retain just the file directory. Only displayed frames are decoded."""
    try:
        archive = zipfile.ZipFile(MOVIE)
        shots = {}
        for name in sorted(archive.namelist()):
            if re.fullmatch(r'[a-z]+/\d{3}\.jpg', name):
                shots.setdefault(name.partition('/')[0], []).append(name)
        return archive, shots
    except (OSError, zipfile.BadZipFile):
        return None, {}


@lru_cache(maxsize=8)
def _frame(name):
    try:
        return QImage.fromData(_index()[0].read(name), 'JPG')
    except (KeyError, OSError, zipfile.BadZipFile):
        return QImage()


def frame(shot, fraction):
    files = _index()[1].get(shot)
    if not files:
        return QImage()
    return _frame(files[round(max(0., min(1., fraction)) * (len(files)-1))])


def available(key):
    shots = _index()[1]
    return key in SEQUENCES and all(len(shots.get(s, ())) >= 5 for s, *_ in SEQUENCES[key])


class Performance:
    """An explicit request owns the stage until it ends or is interrupted.

    Ambient reactions are chosen only at a rest boundary. A change of call
    phase never cuts a lifted glove straight back to the desk.
    """
    def __init__(self):
        self.speech_turn = 0
        self.listening_turn = 0
        self.reset()

    def reset(self):
        self.queue = deque()
        self.key = ''
        self.explicit = False
        self.start = 0.
        self.phase = ''
        self.turn = 0
        self.onset = False
        self.last_sample = None

    def play(self, keys, now):
        actions = [ALIASES.get(k, k) for k in keys]
        if not actions or not all(k in LABELS and available(k) for k in actions):
            return []
        self.reset()
        self.explicit = True
        self.queue.extend(actions)
        self._begin(now)
        return actions

    def _begin(self, now):
        self.key = self.queue.popleft()
        self.start = now

    def _ambient(self, phase, responsive, level):
        if self.phase != phase:
            self.phase, self.turn = phase, 0
        turn = self.turn
        self.turn += 1
        if responsive:
            if phase == 'speaking':
                if turn == 0:
                    first = ('explain', 'small_nod', 'lean', 'nod')[self.speech_turn % 4]
                    self.speech_turn += 1
                    return first
                return ('lean', 'breathe', 'nod', 'explain', 'breathe', 'small_nod')[turn % 6]
            if phase == 'thinking':
                return ('think', 'rest', 'attend', 'breathe')[turn % 4]
            if phase == 'listening':
                if self.onset or level > .18:
                    self.onset = False
                    reply = ('listen', 'small_nod', 'attend', 'lean')[self.listening_turn % 4]
                    self.listening_turn += 1
                    return reply
                return ('attend', 'rest', 'breathe')[turn % 3]
        return ('rest', 'attend', 'breathe', 'rest')[turn % 4]

    def sample(self, now, phase, level, responsive=True, counting=False, *, explicit_only=False):
        """Return the frame and two camera margins for the raised hands."""
        dt = 0. if self.last_sample is None else max(0., min(.1, now-self.last_sample))
        self.last_sample = now
        if not self.explicit and not counting and self.key and responsive:
            # Small changes to the rate of a recording emphasize stressed
            # syllables. Never skip the wrist return or run a gesture backwards
            # in response to silence. Commands retain fixed timing.
            if self.phase == phase == 'speaking':
                self.start -= dt*(.38*max(0., min(1., level))-.10)
            elif self.phase != phase:
                self.start -= dt*.48
        if not self.explicit and self.key in ('rest', 'breathe') and not counting:
            if self.phase != phase or (self.onset and phase == 'listening'):
                self.key = ''
        while True:
            if not self.key:
                if explicit_only:
                    return None
                self.start = now
                self.key = 'breathe' if counting else self._ambient(phase, responsive, level)
            t = max(0., now-self.start)
            sequence = SEQUENCES[self.key]
            duration = sum(s[1] for s in sequence)
            if t < duration:
                break
            if self.queue:
                self._begin(self.start+duration)
            else:
                self.explicit = False
                self.key = ''
        # Pull back slightly only on narrow windows while the glove
        # travels to the edge. The head and arm are part of the same film.
        room = min(1., t/.63, (duration-t)/.68)
        room = room*room*(3.-2.*room)
        wave = room if self.key == 'wave' else 0.
        both = room if self.key in ('explain', 'shrug', 'point') else 0.
        for shot, length, first, last in sequence:
            if t <= length:
                return frame(shot, first+(last-first)*t/length), wave, both
            t -= length
        return frame(shot, last), 0., 0.
