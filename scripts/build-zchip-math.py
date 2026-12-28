"""Build the packaged ZMath integer calculator with a C++17 toolchain."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


_SOURCE = Path(__file__).resolve().parents[1] / 'native' / 'zmath'
_PINNED = {
    'desktop.zm': 'f180f25dd064a3eb6fed4ae17039f2d8d35953897c7bfa5740b09817d4ecb373',
    'desktop.hpp': '8e1a29bb933daa2f0a7f316656e61581e5990ee9e40d7fe7274074b836c64d10',
    'arithmetic.zm': '899407e4d79dfc7db46019b2fe15fff2623252872511752efdde09348a61010a',
    'zmath_calculate.hpp': 'a4df58748520c56598b1865011973c986318542c1c1093e57825badb8c83f497',
}


def build(destination, cxx=None):
    for name, digest in _PINNED.items():
        if hashlib.sha256((_SOURCE / name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f'Unexpected ZMath input {name}. Revalidate the generated adapter.')
    for name in ('LICENSE', 'LICENSE-GO', 'LICENSE-SYS', 'LICENSE-TERM', 'NOTICE',
                 'PORTABLE-NOTICE.txt'):
        if not (_SOURCE / 'ZMath-Code' / name).is_file():
            raise SystemExit(f'Missing ZMath redistribution file {name}.')
    compiler = cxx or os.environ.get('CXX')
    # The Windows CI image can discover Visual Studio through CMake even
    # outside a developer prompt. An explicit compiler always takes priority.
    cmake = shutil.which('cmake') if sys.platform == 'win32' and not compiler else None
    if compiler:
        compiler = shutil.which(str(compiler))
    else:
        compiler = (shutil.which('cl') if sys.platform == 'win32' else None)
        compiler = compiler or shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    zig = shutil.which('zig') if not compiler and not cmake and not cxx and not os.environ.get('CXX') else None
    if not compiler and not cmake and not zig:
        raise SystemExit('Choose a C++17 compiler with --cxx.')
    # Keep the driver name (clang++ and clang can be links to the same file).
    if compiler:
        compiler = str(Path(compiler).absolute())
    source = str(_SOURCE / 'zchip_math.cpp')
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    windows = sys.platform == 'win32'
    mac = sys.platform == 'darwin'
    library = destination / ('zchip_math' + ('.dll' if windows else '.dylib' if mac else '.so'))
    with tempfile.TemporaryDirectory(dir=destination, prefix='zmath-') as temp:
        binary = Path(temp) / library.name
        env = dict(os.environ, TMP=temp, TEMP=temp, TMPDIR=temp)
        if cmake:
            work = str(Path(temp) / 'build')
            subprocess.run([cmake, '-S', str(_SOURCE), '-B', work, '-DCMAKE_BUILD_TYPE=Release'],
                           check=True, cwd=temp, env=env)
            subprocess.run([cmake, '--build', work, '--config', 'Release'],
                           check=True, cwd=temp, env=env)
            subprocess.run([cmake, '--install', work, '--config', 'Release', '--prefix', temp],
                           check=True, cwd=temp, env=env)
        elif zig:
            flags = ['-dynamiclib'] if mac else ['-shared']
            flags += ['-static', '-s'] if windows else ['-fPIC']
            subprocess.run([zig, 'c++', '-std=c++17', '-O2', *flags, source, '-o', str(binary)],
                           check=True, cwd=temp, env=env)
        elif windows and Path(compiler).stem.lower() in ('cl', 'clang-cl'):
            args = ['/nologo', '/std:c++17', '/O2', '/EHsc', '/utf-8', '/LD', '/MT',
                    source, '/Fe:' + str(binary)]
        else:
            args = ['-std=c++17', '-O2', '-fvisibility=hidden', '-fvisibility-inlines-hidden',
                    '-dynamiclib' if mac else '-shared']
            if windows:
                target = subprocess.check_output([compiler, '-dumpmachine'], cwd=temp, env=env,
                                                 text=True).strip().lower()
                if 'msvc' in target:
                    args += ['-fms-runtime-lib=static']
                else:
                    args += ['-static', '-Wl,--no-insert-timestamp', '-s']
            else:
                args += ['-fPIC']
            args += [source, '-o', str(binary)]
        if not cmake and not zig:
            subprocess.run([compiler, *args], check=True, cwd=temp, env=env)
        if not binary.is_file() or not binary.stat().st_size:
            raise SystemExit('Compiler produced no ZMath library.')
        binary.replace(library)
    return library


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', nargs='?', help='Native library output directory')
    parser.add_argument('--out-dir', help='Native library output directory')
    parser.add_argument('--cxx', help='C++17 compiler executable')
    options = parser.parse_args()
    if bool(options.destination) == bool(options.out_dir):
        parser.error('provide one output directory, positional or with --out-dir')
    print(build(options.out_dir or options.destination, options.cxx))
