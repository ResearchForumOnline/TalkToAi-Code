"""Interruptible Windows PCM playback. A worker owns each output handle.

Use a private waveOut device for each phrase. The worker keeps the PCM
storage alive until Windows returns its WAVEHDR. No global PlaySound stop,
UI-thread wait, system volume changes or Python callbacks from a driver.
"""
import ctypes as ct
import io
import threading
import time
import wave


class _Format(ct.Structure):
    _pack_ = 1
    _fields_ = [('tag', ct.c_uint16), ('channels', ct.c_uint16),
                ('rate', ct.c_uint32), ('bytes_per_second', ct.c_uint32),
                ('alignment', ct.c_uint16), ('bits', ct.c_uint16), ('extra', ct.c_uint16)]


class _Header(ct.Structure):
    _fields_ = [('data', ct.c_void_p), ('length', ct.c_uint32), ('recorded', ct.c_uint32),
                ('user', ct.c_size_t), ('flags', ct.c_uint32), ('loops', ct.c_uint32),
                ('next', ct.c_void_p), ('reserved', ct.c_size_t)]


def _driver():
    winmm = ct.WinDLL('winmm.dll', winmode=0x800)  # System32
    winmm.waveOutOpen.argtypes = (ct.POINTER(ct.c_void_p), ct.c_uint32, ct.POINTER(_Format),
                                   ct.c_size_t, ct.c_size_t, ct.c_uint32)
    for api in (winmm.waveOutPrepareHeader, winmm.waveOutWrite, winmm.waveOutUnprepareHeader):
        api.argtypes = (ct.c_void_p, ct.POINTER(_Header), ct.c_uint32)
    for api in (winmm.waveOutReset, winmm.waveOutClose):
        api.argtypes = (ct.c_void_p,)
    return winmm


def _require(result):
    if result:
        raise OSError(f'Windows speech output error {result}')


_DONE = 1  # WHDR_DONE
_STILL_PLAYING = 33  # WAVERR_STILLPLAYING
_deferred = []
_deferred_lock = threading.Lock()


def _unprepare(api, device, header, written):
    if written and not header.flags & _DONE:
        return False
    result = api.waveOutUnprepareHeader(device, ct.byref(header), ct.sizeof(header))
    if result == _STILL_PLAYING:
        return False
    _require(result)
    return True


def _reclaim():
    # A driver can still own a buffer after a failed reset. Keep both
    # WAVEHDR and PCM alive until it releases them, without spinning a
    # background thread or opening more devices while one is stuck.
    with _deferred_lock:
        while _deferred:
            api, device, header, data, written = _deferred[-1]
            if not _unprepare(api, device, header, written):
                raise OSError('Windows audio is still returning an earlier speech buffer.')
            _deferred.pop()
            _require(api.waveOutClose(device))


def play(recording, cancelled, started):
    """Run on the speech worker. Return False when cancelled, raise on device errors."""
    if cancelled.is_set():
        return False
    with wave.open(io.BytesIO(recording), 'rb') as stream:
        channels, width, rate, frames = stream.getparams()[:4]
        stride = channels * width
        if (channels not in (1, 2) or width not in (1, 2) or not 8000 <= rate <= 192000
                or not 0 < frames * stride <= len(recording)):
            raise ValueError('Unsupported speech PCM')
        pcm = stream.readframes(frames)
        if len(pcm) != stride * frames:
            raise ValueError('Incomplete speech PCM')
    fmt = _Format(1, channels, rate, stride * rate, stride, 8 * width, 0)
    data = ct.create_string_buffer(pcm, len(pcm))
    header = _Header(ct.addressof(data), len(pcm))
    size = ct.sizeof(header)
    device = ct.c_void_p()
    _reclaim()
    if cancelled.is_set():
        return False
    api = _driver()
    written = deferred = False
    _require(api.waveOutOpen(ct.byref(device), 0xffffffff, ct.byref(fmt), 0, 0, 0))
    try:
        _require(api.waveOutPrepareHeader(device, ct.byref(header), size))
        try:
            if cancelled.is_set():
                return False
            _require(api.waveOutWrite(device, ct.byref(header), size))
            written = True
            try:
                if not cancelled.is_set():
                    started()
                while not header.flags & _DONE:
                    if cancelled.wait(.01):
                        return False
                return not cancelled.is_set()
            finally:
                if not header.flags & _DONE:
                    _require(api.waveOutReset(device))
        finally:
            for pause in (0, .005, .015, .03):
                if pause:
                    time.sleep(pause)
                if _unprepare(api, device, header, written):
                    break
            else:
                with _deferred_lock:
                    _deferred.append((api, device, header, data, written))
                    deferred = True
                raise OSError('Windows audio has not returned the speech buffer.')
    finally:
        if not deferred:
            _require(api.waveOutClose(device))
