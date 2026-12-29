"""Verify all native call headers and exercise the PCM entry point without a device."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import ctypes as ct
import math
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from time import perf_counter

HERE = Path(__file__).resolve().parent


def load(path):
    lib = ct.CDLL(str(Path(path).resolve(strict=True)))
    function = lib.zero_pcm_stats
    ptr = ct.POINTER(ct.c_double)
    function.argtypes = [ct.c_void_p, ct.c_size_t, ct.c_int, ct.c_int, ct.c_int, ptr, ptr]
    function.restype = ct.c_int

    def stats(data, fmt, channels, rate, *, unaligned=False):
        a, b = ct.c_double(-1), ct.c_double(-1)
        if unaligned:
            backing = ct.create_string_buffer(b'!' + data)
            address = ct.addressof(backing) + 1
            assert address % 2 == 1
        else:
            address = data
        ok = function(address, len(data), fmt, channels, rate, ct.byref(a), ct.byref(b))
        if not ok:
            assert a.value == b.value == -1
            return None
        return a.value, b.value

    return stats


def reference(data, fmt, channels, rate):
    code, width, midpoint, scale = [
        ('B', 1, 128, 128), ('h', 2, 0, 32768),
        ('i', 4, 0, 2147483648), ('f', 4, 0, 1)
    ][fmt]
    count = len(data) // (channels * width) * channels
    if not count:
        return None
    energy = 0.0
    crossings = 0
    previous = [1.0] * channels
    for i, raw in enumerate(memoryview(data)[:width*count].cast(code)):
        v = (raw-midpoint) / scale
        if fmt == 3:
            v = max(-1.0, min(1.0, v)) if math.isfinite(v) else 0.0
        ch = i % channels
        crossings += previous[ch] <= 0.0 < v
        previous[ch] = v
        energy += v*v
    return math.sqrt(energy/count), crossings*rate/count


def compare(got, expected):
    if expected is None:
        assert got is None
    else:
        assert got is not None
        for x, y in zip(got, expected):
            assert math.isclose(x, y, rel_tol=2e-13, abs_tol=1e-15), (x, y)


def check(compiler, library):
    with tempfile.TemporaryDirectory() as work:
        bindings = {'wav16': 'source:u8,original:i16,emit:i16', 'voice': 'pcm8:u8,pcm16:i16,pcm32:i32,pcmf:f32,save_pcm', 'joints': 'submit', 'fingers': 'place,coverage:u16:2d,band:u16:2d',
                    'mouth': 'slot:u8,weight:f32,normalize:f32,sample:f32:2d,project:f32:2d,run:i16:2d'}
        for name, ports in bindings.items():
            source = HERE / (name+'.zm')
            out = Path(work) / (name+'.h')
            subprocess.run([compiler, 'emit-host', source, '-o', out, '--bind', ports], check=True)
            assert out.read_bytes().replace(b'\r\n', b'\n') == (HERE/out.name).read_bytes().replace(b'\r\n', b'\n'), name
            assert subprocess.check_output([compiler, 'run', source]).strip() == b'1', name
            print(f'Verified {out.name} and interpreter example')
    stats = load(library)
    rng = random.Random(140013)
    cases = []
    for channels in range(1, 9):
        for fmt, width in enumerate((1,2,4,4)):
            for n in (0, 1, channels, 1023, 1024, 1025, 1919, 2049, 4095, 4096, 4097, 8201):
                buf = rng.randbytes(n * width + width - 1)
                cases.append((buf, fmt, channels, 48000))
    cases.append((struct.pack('=8f', float('nan'), float('inf'), -float('inf'),
                               -2., 1.5, -0., 0., 0.5), 3, 1, 16000))
    # Check the first crossing at a chunk boundary and a partial final frame.
    cases.append((struct.pack('=h', -1)*4096+struct.pack('=h', 3)*16+b'\0', 1, 3, 44100))
    with ThreadPoolExecutor(4) as pool:
        results = pool.map(lambda a: stats(*a), cases)
        for inp, result in zip(cases, results):
            compare(result, reference(*inp))
    # Typed ports must preserve native-endian, unaligned Qt input, even
    # across a block split in the middle of a 3-, 5-, 6- or 7-channel frame.
    unaligned = 0
    for channels in range(1, 9):
        for fmt, size in enumerate((1, 2, 4, 4)):
            inp = (rng.randbytes(2051 * size + size - 1), fmt, channels, 16000)
            compare(stats(*inp, unaligned=True), reference(*inp))
            unaligned += 1
    for bad in [(-1,1,44100), (4,1,44100), (0,0,48000), (0,9,48000), (0,1,0)]:
        assert stats(bytes(16),*bad) is None
    # Time a typical 20 ms stereo callback after warming the native library.
    live = (rng.randbytes(3840),1,2,48000)
    ref = reference(*live)
    compare(stats(*live),ref)
    start = perf_counter()
    for _ in range(1000):
        compare(stats(*live),ref)
    elapsed = perf_counter()-start
    print(f'{len(cases)} waveform cases, {unaligned} unaligned and 5 invalid inputs passed. '
          f'Mean for 20 ms stereo {elapsed*1000:.1f} microseconds including Python checks.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    parser.add_argument('library', type=Path)
    args = parser.parse_args()
    check(args.compiler.resolve(strict=True), args.library)
