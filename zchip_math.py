"""Exact arithmetic on a complete, bounded prompt using the bundled ZMath core."""
from array import array
import ctypes
import math
from functools import lru_cache
from pathlib import Path
import re
import sys
from threading import Lock

__all__ = ('calculate', 'duration_answer', 'map_pixel', 'call_overlap', 'call_fragment', 'call_reset',
           'v14_command', 'zchip_auto_guide', 'VoiceEnvelope', 'control_coverage')
_LIMIT = 10**18  # Reserved by the ZMath program as the refusal sentinel.
_LOAD_LOCK = Lock()
# In general chat, "What is 2026-12-27?" can be a calendar question.
# Explicit calculation verbs and spaced subtraction remain unambiguous.
_DATE_QUESTION = re.compile(
    r" *what(?: +is|'s) +(?:[0-9]{4}([-/])[0-9]{1,2}\1[0-9]{1,4}|"
    r"[0-9]{1,4}([-/])[0-9]{1,2}\2[0-9]{4}) *(?:\? *)?", re.ASCII | re.IGNORECASE)

_ERRORS = (OSError, AttributeError, ValueError, TypeError, RuntimeError, ctypes.ArgumentError)


def _library_path():
    # PyInstaller onedir keeps native/ under _internal. A missing bundle must
    # never cause a search of the working directory, PATH or the user's home.
    frozen = getattr(sys, 'frozen', False)
    root = Path(getattr(sys, '_MEIPASS', '')) if frozen else Path(__file__).parent
    if not root.is_absolute():
        return None
    suffix = {'win32': '.dll', 'darwin': '.dylib', 'linux': '.so'}.get(sys.platform)
    if suffix is None:
        return None
    path = root.resolve(strict=True) / 'native' / ('zchip_math' + suffix)
    if not path.is_file() or path.resolve(strict=True) != path:
        return None
    return path


@lru_cache(maxsize=1)
def _backend():
    try:
        path = _library_path()
        if path is None:
            return None
        if sys.platform == 'win32':
            # The static Windows build needs only the system runtime.
            lib = ctypes.CDLL(str(path), winmode=0x00000800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
        else:
            lib = ctypes.CDLL(str(path), mode=ctypes.RTLD_LOCAL)
        run = lib.talktoai_zchip_math_v1
        run.argtypes = (ctypes.c_char_p, ctypes.c_size_t)
        run.restype = ctypes.c_int64
        for sample, expected in ((b'2+3*4', 14), (b'0-999999999999999999', 1 - _LIMIT),
                                 (b'7/3', _LIMIT), (b'2+3 extra', _LIMIT)):
            if run(sample, len(sample)) != expected:
                return None
        run.library = lib
        return run
    except _ERRORS:
        return None


def calculate(text: str) -> str | None:
    """Return a canonical integer or None for an unsupported prompt or missing core.

    Pass the complete original prompt. Only printable ASCII up to 256 characters
    is eligible. The native parser enforces exact division and all other limits.
    """
    if (type(text) is not str or not 1 <= len(text) <= 256 or not text.isascii()
            or not text.isprintable() or not any('0' <= c <= '9' for c in text)):
        return None
    if _DATE_QUESTION.fullmatch(text):
        return None
    with _LOAD_LOCK:
        run = _backend()
    if run is None:
        return None
    raw = text.encode('ascii')
    try:
        result = run(raw, len(raw))
    except _ERRORS:
        return None
    if type(result) is int and -_LIMIT < result < _LIMIT:
        return str(result)
    return None


_DURATION_SECONDS = {'second': 1, 'minute': 60, 'hour': 3600, 'day': 86400}
_UNIT = r'(?:seconds?|minutes?|hours?|days?)'
_HOW_MANY = re.compile(
    rf'how many (?P<target>{_UNIT}) (?P<link>are there in|are in|in|or in) '
    rf'(?P<amount>[a-z0-9. -]{{1,48}}) (?P<source>{_UNIT})')
_CONVERT = re.compile(
    rf"(?:convert |what is |what's )?(?P<amount>[a-z0-9. -]{{1,48}}) "
    rf'(?P<source>{_UNIT}) (?:to|in) (?P<target>{_UNIT})')
_SMALL = ('zero one two three four five six seven eight nine ten eleven twelve '
          'thirteen fourteen fifteen sixteen seventeen eighteen nineteen').split()
_CARDINALS = {word: value for value, word in enumerate(_SMALL)}
for _tens, _word in enumerate('twenty thirty forty fifty sixty seventy eighty ninety'.split(), 2):
    _CARDINALS[_word] = _tens * 10
    for _ones in range(1, 10):
        _CARDINALS[_word + ' ' + _SMALL[_ones]] = _tens * 10 + _ones


def _duration_amount(text):
    """Return a nonnegative numerator and denominator, or decline ambiguous speech."""
    if re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,3})?', text):
        whole, _, part = text.partition('.')
        return int(whole + part), 10 ** len(part)
    if text in ('a', 'an'):
        return 1, 1
    if text in ('half a', 'half an'):
        return 1, 2
    if not re.fullmatch(r'[a-z]+(?:[ -][a-z]+)*', text):
        return None
    words = text.replace('-', ' ')
    if words in _CARDINALS:
        return _CARDINALS[words], 1
    hundreds, sep, rest = words.partition(' hundred')
    if sep and hundreds in _SMALL[1:10]:
        base = _CARDINALS[hundreds] * 100
        if not rest:
            return base, 1
        tail = rest.removeprefix(' ').removeprefix('and ')
        if rest.startswith(' ') and _CARDINALS.get(tail, 0):
            return base + _CARDINALS[tail], 1


def duration_answer(text, *, spoken=False):
    """Convert a complete fixed-duration question. Preserve quotes and compound tasks."""
    if not isinstance(text, str) or not 1 <= len(text) <= 128 or not text.isascii():
        return None
    body = ' '.join(text.lower().split()).removeprefix('please ')
    body = re.sub(r'[?!.]$', '', body).removesuffix(' please')
    match = _HOW_MANY.fullmatch(body)
    # A recognizer can hear "are in" as "or in". Never rewrite chat or history.
    if match and match['link'] == 'or in' and not spoken:
        return None
    match = match or _CONVERT.fullmatch(body)
    if not match or (amount := _duration_amount(match['amount'])) is None:
        return None
    source = match['source'].removesuffix('s')
    target = match['target'].removesuffix('s')
    numerator, denominator = amount
    divisor = denominator * _DURATION_SECONDS[target]
    # Only bounded integers derived from the grammar enter the exact arithmetic core.
    result = calculate(f'{numerator}*{_DURATION_SECONDS[source]}/{divisor}')
    if result is None:
        # Source checkouts can lack a native library. The integer core also
        # declines non-integral quotients. Mark rounded conversions explicitly.
        total = numerator * _DURATION_SECONDS[source]
        whole, remainder = divmod(total, divisor)
        if not remainder:
            result = str(whole)
        else:
            digits, extra = divmod(remainder * 10**9, divisor)
            prefix = 'About ' if extra else ''
            result = prefix + f'{whole}.{digits + int(2 * extra >= divisor):09d}'.rstrip('0')
    return result + ' ' + target + ('.' if result == '1' else 's.')


_MAX_DIMENSION = 2**31 - 1


def _desktop_backend():
    """Resolve the desktop routines only from the validated arithmetic bundle."""
    with _LOAD_LOCK:
        run = _backend()
        if run is None:
            return None
        # Cache on this loader instance so switching bundles in tests also
        # drops the desktop functions. An old arithmetic DLL remains usable.
        if 'desktop' not in vars(run):
            lib = run.library
            try:
                for name, count in (('map_pixel', 3), ('call_overlap', 2), ('v14_encode', 1),
                                    ('v14_read', 1), ('v14_exchange', 1), ('call_fragment', 2),
                                    ('call_reset', 2), ('bit_distance', 2), ('mixed_product', 2)):
                    fn = getattr(lib, 'talktoai_' + name + '_v1')
                    fn.argtypes = (ctypes.c_int64,) * count
                    fn.restype = ctypes.c_int64
                if not (lib.talktoai_map_pixel_v1(1, 2, 8) == 6
                        and lib.talktoai_call_overlap_v1(35, 36) == 1
                        and lib.talktoai_call_overlap_v1(7, 7) == 0
                        and lib.talktoai_v14_encode_v1(5) == 1465
                        and lib.talktoai_v14_read_v1(12382) == 21
                        and lib.talktoai_v14_exchange_v1(1465) == 12382
                        and lib.talktoai_v14_exchange_v1(0) == -1
                        and lib.talktoai_call_fragment_v1(4, 5) == 1
                        and lib.talktoai_call_fragment_v1(3, 4) == 0
                        and lib.talktoai_call_reset_v1(3, 2) == 1
                        and lib.talktoai_bit_distance_v1(0, 16383) == 14
                        and lib.talktoai_mixed_product_v1(1465, 3629) == -80
                        and lib.talktoai_mixed_product_v1(0, 3629) == 257):
                    raise ValueError('Unexpected desktop core response')
                coverage = getattr(lib, 'talktoai_control_coverage_v1', None)
                if coverage is not None:
                    coverage.argtypes = (ctypes.c_int64,)*2
                    coverage.restype = ctypes.c_int64
                run.desktop = lib
            except _ERRORS:
                run.desktop = None
        return run.desktop


class VoiceEnvelope:
    """Frame-rate independent speech emphasis from the audio playback clock.

    The native lane stores primary V14 words with unsigned 0..31 levels.
    Keep the compact payload separately so an older desktop library or a
    rejected word can produce exactly the same sample without a discontinuity.
    """
    _SCALE = 31 * 8 * 1024

    def __init__(self, levels, interval):
        self.interval = interval if interval > 0 and math.isfinite(interval) else 0.
        self._native = None
        self._words = None
        samples = bytes(round(min(1., max(0., level)) * 31) for level in levels)
        self._payload = b'\0\0' + samples + b'\0\0\0'
        self.duration = len(samples)*self.interval
        backend = _desktop_backend()
        if backend is None:
            return
        try:
            run = backend.talktoai_voice_level_v1
            run.argtypes = (ctypes.c_int64,)*5
            run.restype = ctypes.c_int64
            table = tuple(backend.talktoai_v14_encode_v1(i) for i in range(32))
            if (any(not 0 <= word < 16384 or backend.talktoai_v14_read_v1(word) != i
                    for i,word in enumerate(table))
                    or run(table[0],table[31],table[0],table[0],0) != 5*31*1024
                    or run(0,table[0],table[0],table[0],0) != -1):
                return
            self._words = array('H', (table[n] for n in self._payload))
            self._native = run
        except _ERRORS:
            pass

    def level(self, seconds):
        if not 0 <= seconds < self.duration:
            return 0.
        # Timestamps mark the centre of each analysis block. The two
        # overlapping filters meet at exactly the same subframe boundary.
        t = seconds/self.interval + .5
        i = int(t)
        phase = round((t-i)*1024)
        if self._native:
            value = self._native(*self._words[i:i+4],phase)
            if 0 <= value <= self._SCALE:
                return value/self._SCALE
        a,b,c,d = self._payload[i:i+4]
        return ((a+5*b+2*c)*(1024-phase) + (b+5*c+2*d)*phase)/self._SCALE


def map_pixel(position: int, image_size: int, window_size: int) -> int:
    """Project a preview pixel centre to the captured window. Never clamp a bad click."""
    if (any(type(v) is not int for v in (position, image_size, window_size))
            or not 0 <= position < image_size <= _MAX_DIMENSION
            or not 1 <= window_size <= _MAX_DIMENSION):
        raise ValueError('Pixel or dimensions outside the captured image.')
    lib = _desktop_backend()
    if lib is None:
        return ((2 * position + 1) * window_size) // (2 * image_size)
    pixel = lib.talktoai_map_pixel_v1(position, image_size, window_size)
    if not 0 <= pixel < window_size:
        raise ValueError('Invalid mapped window coordinate. Capture the window again.')
    return pixel


def control_coverage(visible: int, total: int) -> int:
    """Return the percentage visible, rounded down. Invalid areas return -1."""
    if (type(visible) is not int or type(total) is not int or total <= 0
            or not 0 <= visible <= total <= _MAX_DIMENSION):
        return -1
    run = getattr(_desktop_backend(), 'talktoai_control_coverage_v1', None)
    if run is None:
        return (100 * visible) // total
    return run(visible, total)


def call_overlap(shared_words: int, longer_words: int) -> bool:
    """Test whether a repeated ending covers at least 70% of the longer reply."""
    if (type(shared_words) is not int or type(longer_words) is not int
            or not 0 <= shared_words <= longer_words <= _MAX_DIMENSION):
        return False
    lib = _desktop_backend()
    if lib is None:
        return shared_words >= 8 and shared_words * 10 >= longer_words * 7
    return lib.talktoai_call_overlap_v1(shared_words, longer_words) == 1


def call_fragment(hits: int, total: int) -> bool:
    """A six-word or longer phrase mostly covered by previously seen trigrams."""
    if type(hits) is not int or type(total) is not int or not 0 <= hits <= total <= _MAX_DIMENSION:
        return False
    lib = _desktop_backend()
    return (hits >= 4 and hits * 5 >= total * 4 if lib is None
            else lib.talktoai_call_fragment_v1(hits, total) == 1)


def call_reset(attempts: int, incidents: int) -> bool:
    """Discard unhelpful examples after two bad turns in the most recent three."""
    if type(attempts) is not int or type(incidents) is not int or not 0 <= incidents <= attempts <= 3:
        return False
    lib = _desktop_backend()
    return incidents >= 2 if lib is None else lib.talktoai_call_reset_v1(attempts, incidents) == 1


_V14_USAGE = (
    'ZMath · V14\n\n'
    'Use **/v14 encode -7** for a signed value from −16 to 15. '
    'Use **/v14 inspect 3629** for a raw word in decimal, or prefix exactly 14 bits with 0b. '
    'Use **/v14 dot 3 -4 | -5 2** for two signed vectors of equal length (up to 16 values). '
    'Use **/v14 check** for an offline check of all 16,384 inputs. Both signed conventions are shown.'
)


def zchip_auto_guide():
    """Explain the independent ZIP companion without installing or launching it."""
    import os
    count = os.cpu_count()
    if count is None:
        capacity = 'The logical processor count is unavailable here.'
    else:
        unit = 'processor' if count == 1 else 'processors'
        capacity = f'This computer reports {count} logical {unit}.'
    return (
        '**ZChip Auto · verified ZIP files**\n\n'
        'In ZChip Auto 0.3.7 or later on Windows x64, right-click its tray icon and choose '
        '**Create verified ZIPs**. Add your files and leave **Automatic** selected. '
        'Keep the originals until you have checked the ZIPs.\n\n'
        f'{capacity} The number of workers describes concurrent ZIP tasks. '
        'A small file may use one. On longer files Automatic can choose two or four. '
        'With spare CPU capacity it can try six and keep six only if the measured trial '
        'beats four within the resource limits. If other work needs more CPU, try two.\n\n'
        'This guide does not start an archive or change any PC settings. '
        '[ZChip Auto project and downloads](https://github.com/ResearchForumOnline/ZChip)'
    )


def v14_command(text: str) -> str | None:
    """Explicit offline inspection. Unknown text never becomes a program or model request."""
    if not re.match(r'^/v14(?:\s|$)', text, re.I):
        return None
    if len(text) > 256 or not text.isascii() or not text.isprintable():
        return _V14_USAGE
    # Only signed decimal inputs. The separator cannot invoke a shell or a tool.
    vector = r'(-?\d{1,2}(?: +-?\d{1,2}){0,15})'
    dot = re.fullmatch(r'/v14 +dot +'+vector+r' *\| *'+vector, text, re.I)
    if dot:
        x, w = ([int(n) for n in part.split()] for part in dot.groups())
        if len(x) != len(w) or not all(-16 <= n <= 15 for n in x+w):
            return _V14_USAGE
        lib = _desktop_backend()
        if lib is None:
            return 'The local ZMath V14 core is unavailable. Check the desktop installation.'
        inputs = [lib.talktoai_v14_encode_v1(n & 31) for n in x]
        weights = [lib.talktoai_v14_encode_v1(n + 16) for n in w]
        products = [lib.talktoai_mixed_product_v1(a,b) for a,b in zip(inputs,weights)]
        if any(p != a*b for p,a,b in zip(products,x,w)):
            return 'V14 dot product failed verification. Check the bundled ZMath library.'
        return (f'V14 dot product → **{sum(products)}**\n\n'
                f'- Input words (zmath-twos5) → {", ".join(map(str,inputs))}\n'
                f'- Weight words (zchip-offset16) → {", ".join(map(str,weights))}\n'
                f'- Products → {", ".join(map(str,products))}')
    if re.fullmatch(r'/v14 +check', text, re.I):
        lib = _desktop_backend()
        if lib is None:
            return 'The local ZMath V14 core is unavailable. Check the desktop installation.'
        words = [lib.talktoai_v14_encode_v1(i) for i in range(32)]
        reverse = {word:i for i,word in enumerate(words)}
        if (len(reverse) != 32 or min(words) < 0 or max(words) >= 16384 or
                any(lib.talktoai_v14_read_v1(word) != reverse.get(word, -1) for word in range(16384)) or
                any(lib.talktoai_v14_exchange_v1(word) != words[i ^ 16] for i,word in enumerate(words))):
            return 'V14 self-check failed. Check the bundled ZMath library.'
        if any(lib.talktoai_mixed_product_v1(words[a & 31],words[b + 16]) != a*b
               for a in range(-16,16) for b in range(-16,16)):
            return 'V14 self-check failed. A signed product did not match.'
        distance = min(lib.talktoai_bit_distance_v1(a,b) for i,a in enumerate(words) for b in words[:i])
        if distance != 6:
            return 'V14 self-check failed. Unexpected minimum distance between primary words.'
        return ('V14 self-check passed for all 16,384 inputs. 32 primary words, 16,352 rejected inputs. '
                'All 1,024 mixed products matched. The minimum bit distance is 6.')
    match = re.fullmatch(r'/v14 +(encode|inspect) +(-?[0-9]{1,5}|0b[01]{14})', text, re.I)
    if not match:
        return _V14_USAGE
    operation, token = match.groups()
    value = int(token, 2) if token.lower().startswith('0b') else int(token)
    lib = _desktop_backend()
    if lib is None:
        return 'The local ZMath V14 core is unavailable. Check the desktop installation.'

    def show(word):
        return f'{word} (0b{word:014b})'

    if operation.lower() == 'encode':
        if not -16 <= value <= 15 or token.lower().startswith('0b'):
            return _V14_USAGE
        word = lib.talktoai_v14_encode_v1(value & 31)
        converted = lib.talktoai_v14_exchange_v1(word)
        return (f'ZMath · V14 for **{value}**\n\n'
                f'- zmath-twos5 → {show(word)}\n'
                f'- zchip-offset16 → {show(converted)}')
    payload = lib.talktoai_v14_read_v1(value)
    if payload < 0:
        hint = ''
        if 0 <= value < 16384:
            words = [lib.talktoai_v14_encode_v1(i) for i in range(32)]
            distance, nearest = min((lib.talktoai_bit_distance_v1(value,w),w) for w in words)
            if 1 <= distance <= 2:
                hint = f' The nearest primary word is {show(nearest)}, {distance} bit' + ('s' if distance > 1 else '') + ' away.'
        return f'{value} is not a valid primary V14 word. No conversion was made.' + hint
    other = lib.talktoai_v14_exchange_v1(value)
    return (f'ZMath · V14 word **{show(value)}** carries payload {payload}.\n\n'
            f'- zmath-twos5 reads {(payload ^ 16) - 16}\n'
            f'- zchip-offset16 reads {payload - 16}\n\n'
            f'To preserve the signed value when switching conventions, use {show(other)}.')
