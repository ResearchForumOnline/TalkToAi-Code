"""Exact arithmetic on a complete, bounded prompt using the bundled ZMath core."""
import ctypes
from functools import lru_cache
from pathlib import Path
import re
import sys
from threading import Lock

__all__ = ('calculate',)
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
