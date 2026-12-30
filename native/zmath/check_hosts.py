"""Compare the shipped decision modules with a clean compiler export."""
from pathlib import Path
import subprocess
import sys
import tempfile


def check(compiler):
    here = Path(__file__).resolve().parent
    root = here.parent.parent
    version = subprocess.check_output([compiler, 'version'], timeout=15)
    if not version.startswith(b'ZMath Code 0.1.16 '):
        raise SystemExit('Use ZMath Code 0.1.16 for these host files.')
    with tempfile.TemporaryDirectory(prefix='zmath-host-') as tmp:
        for name, host in [('call_speech', 'call_speech.py'), ('pc_policy', 'pc_policy_zm.py'),
                           ('local_inference', 'local_inference_zm.py')]:
            source = here / (name + '.zm')
            out = Path(tmp) / host
            subprocess.run([compiler, 'check', source], check=True, timeout=15)
            subprocess.run([compiler, 'emit-host', source, '-o', out], check=True, timeout=15)
            if out.read_bytes() != (root / host).read_bytes():
                raise SystemExit(f'{host} differs from a fresh {source.name} export')
            print(f'Verified {host}')
    # The simulator shares one precomputed set of basis orbits. Generate
    # the data offline so a circuit never needs to start a compiler.
    pairs = here / 'quantum_pairs.zm'
    subprocess.run([compiler, 'check', pairs], check=True, timeout=15)
    plan = subprocess.check_output([compiler, 'run', pairs], timeout=15)
    if plan != (root / 'quantum_pairs.py').read_bytes():
        raise SystemExit('quantum_pairs.py differs from a fresh quantum_pairs.zm export')
    print('Verified quantum_pairs.py')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass a trusted ZMath Code executable path.')
    check(str(Path(sys.argv[1]).resolve(strict=True)))
