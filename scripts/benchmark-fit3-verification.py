"""Compare launch checks using an installed Fit 3 file. Read-only, no server or download."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zchip_weights import Fit3Mismatch, _RANGES, verify_fit3
from local_inference_zm import zmath_call


# Original 9.9.5 single-reader verifier.
def serial(weights, check, *, warm=False):
    regions = _RANGES[1:2] if warm else _RANGES
    check()
    with weights.open('rb') as gguf:
        for offset, remaining, expected, name in regions:
            gguf.seek(offset)
            digest = sha256()
            while remaining:
                check()
                block = gguf.read(min(remaining, 4 * 1024 * 1024))
                if not block:
                    raise Fit3Mismatch('Incomplete Fit 3 file. Reinstall it under Models.')
                digest.update(block)
                remaining -= len(block)
            if digest.hexdigest() != expected:
                raise Fit3Mismatch(f'Fit 3 verification failed for {name}. Reinstall it under Models.')
    check()


def compare(path, pairs):
    if not path.is_file() or path.stat().st_size != 30_130_932_032:
        raise ValueError('Expected the original 30,130,932,032-byte Fit 3 IQ3_S file')
    sizes = [part[1] for part in _RANGES]
    runs = []
    for i in range(-1, pairs):
        order = [('serial', serial), ('current', verify_fit3)]
        if i % 2:
            order.reverse()
        row = {}
        for label, verify in order:
            start = time.perf_counter()
            verify(path, lambda: None)
            row[label] = time.perf_counter() - start
        if i >= 0:
            runs.append(row)
    return {'work': 'Fit 3 launch verification only, warmed filesystem cache',
            'regions': len(sizes), 'bytes_per_run': sum(sizes),
            'split': zmath_call('verification_split', sizes, os.cpu_count() or 1),
            'median_seconds': {k: median(r[k] for r in runs) for k in runs[0]},
            'pairs_seconds': runs}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gguf', type=Path)
    parser.add_argument('--pairs', type=int, default=8)
    options = parser.parse_args()
    if not 2 <= options.pairs <= 50:
        parser.error('Choose 2 to 50 pairs')
    print(json.dumps(compare(options.gguf, options.pairs), indent=2))
