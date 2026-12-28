"""Exact arithmetic on a complete, bounded prompt using the bundled ZMath core."""
import ctypes
from functools import lru_cache
from pathlib import Path
import re
import sys
from threading import Lock

__all__ = ('calculate', 'map_pixel', 'call_overlap', 'v14_command')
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
                                    ('v14_read', 1), ('v14_exchange', 1)):
                    fn = getattr(lib, 'talktoai_' + name + '_v1')
                    fn.argtypes = (ctypes.c_int64,) * count
                    fn.restype = ctypes.c_int64
                if not (lib.talktoai_map_pixel_v1(1, 2, 8) == 6
                        and lib.talktoai_call_overlap_v1(35, 36) == 1
                        and lib.talktoai_call_overlap_v1(7, 7) == 0
                        and lib.talktoai_v14_encode_v1(5) == 1465
                        and lib.talktoai_v14_read_v1(12382) == 21
                        and lib.talktoai_v14_exchange_v1(1465) == 12382
                        and lib.talktoai_v14_exchange_v1(0) == -1):
                    raise ValueError('Unexpected desktop core response')
                run.desktop = lib
            except _ERRORS:
                run.desktop = None
        return run.desktop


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


def call_overlap(shared_words: int, longer_words: int) -> bool:
    """Test whether a repeated ending covers at least 70% of the longer reply."""
    if (type(shared_words) is not int or type(longer_words) is not int
            or not 0 <= shared_words <= longer_words <= _MAX_DIMENSION):
        return False
    lib = _desktop_backend()
    if lib is None:
        return shared_words >= 8 and shared_words * 10 >= longer_words * 7
    return lib.talktoai_call_overlap_v1(shared_words, longer_words) == 1


_V14_USAGE = (
    'ZMath · V14\n\n'
    'Use **/v14 encode -7** for a signed value from −16 to 15. '
    'Use **/v14 inspect 3629** for a raw word in decimal, or prefix exactly 14 bits with 0b. '
    'Both signed conventions are shown because a word alone cannot identify its mapping.'
)


def v14_command(text: str) -> str | None:
    """Explicit offline inspection. Unknown text never becomes a program or model request."""
    if not re.match(r'^/v14(?:\s|$)', text, re.I):
        return None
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
        return f'{value} is not a valid primary V14 word. No conversion was made.'
    other = lib.talktoai_v14_exchange_v1(value)
    return (f'ZMath · V14 word **{show(value)}** carries payload {payload}.\n\n'
            f'- zmath-twos5 reads {(payload ^ 16) - 16}\n'
            f'- zchip-offset16 reads {payload - 16}\n\n'
            f'To preserve the signed value when switching conventions, use {show(other)}.')
