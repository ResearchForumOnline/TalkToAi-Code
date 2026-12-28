"""Regenerate desktop.hpp with the same pinned ZMath Code compiler as arithmetic.zm."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PINS = {
    'zmath.exe': 'ac264c82ed4d32eb7d1b7e2496c8e5ac63a435d1c01600510dcfdab8115386d7',
    'desktop.zm': '48bb5382c199dbda1951b426928ad94e7e03c91495037929816f23315ccecfff',
    'desktop.c': '14a46c7fb5d9c35da20e57e8f0ab5e1b01f61b5310d7ce73b1b3bb693e4e35b1',
}


def verify(path):
    data = path.read_bytes()
    if sha256(data).hexdigest() != PINS[path.name]:
        raise SystemExit(f'Unreviewed input {path.name}')
    return data


def adapt(code):
    # Keep the compiler's constant-time V14 decoder. C++17 needs positional
    # initializers in place of the C17 designated array elements.
    table = code[:code.index('static const unsigned char P')]
    tags = [0] * 64
    for index, value in re.findall(r'^\[(\d+)\]=(\d+),', code, re.M):
        tags[int(index)] = int(value)
    if sum(bool(t) for t in tags) != 32:
        raise ValueError('Expected 32 primary tags')
    table += 'static const unsigned int tags[64]={\n'
    for i in range(0, 64, 8):
        table += ','.join(map(str, tags[i:i+8])) + ',\n'
    table += '};\n'

    def section(start, end):
        pos = code.index(start)
        return code[pos:code.index(end, pos)]

    helpers = (section('static inline I word(', '#ifdef ZM_TAGS') +
               section('static inline I readrank(', '#else') +
               section('static inline I valid(', '#ifdef ZM_SIGNAL') +
               section('static inline I divop(', 'static inline I shift('))
    helpers = re.sub(r'stop\("[^"]+"\);', 'return -1;', helpers)
    # Only acyclic functions from this exact reviewed export. Omit VM fuel,
    # retain every branch target and keep the host process alive on error.
    body = section('static I f0(I r0,I r1,I r2){', 'static I f5(I r0){')
    body = re.sub(r'^(?:(L\d+): )?charge\(\d+\);\n',
                  lambda m: m[1] + ':\n' if m[1] else '', body, flags=re.M)
    for index, function in enumerate(('map_pixel', 'call_overlap', 'encode_payload',
                                      'read_payload', 'exchange_signed')):
        body = body.replace(f'f{index}(', f'{function}(')
    if any(token in helpers + body for token in ('charge(', 'stop(', 'exit(', 'malloc(', '#')):
        raise ValueError('Unexpected runtime dependency')
    return (
        '// Generated from desktop.zm by ZMath Code 0.1.9-preview.1 and export_desktop.py.\n'
        '// Adapted for C++17 embedding. See ZMath-Code/PORTABLE-NOTICE.txt.\n'
        '#pragma once\n#include <cstdint>\nnamespace zchip_desktop {\n'
        'using I = std::int64_t;\nusing U = std::uint64_t;\n' +
        table + helpers + body.replace('static I ', 'static inline I ') + '}\n'
    )


if __name__ == '__main__':
    compiler = Path(sys.argv[1]).resolve(strict=True)
    verify(compiler)
    source = HERE / 'desktop.zm'
    verify(source)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        output = Path(tmp) / 'desktop.c'
        subprocess.run([compiler, 'emit-c', source, '-o', output], check=True, cwd=tmp, timeout=30)
        data = adapt(verify(output).decode('utf8')).encode('utf8')
    (HERE / 'desktop.hpp').write_bytes(data)
    print('desktop.hpp', sha256(data).hexdigest())
