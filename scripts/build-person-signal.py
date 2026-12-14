"""Build Zero's PCM analyser and facial animation for the native desktop package."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys


def build(destination):
    source = Path(__file__).resolve().parents[1] / 'native' / 'person-signal'
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    work = destination / 'build'
    cmake = shutil.which('cmake')
    if not cmake and sys.platform == 'win32':
        for root in (Path('C:/Program Files/Microsoft Visual Studio'), Path('C:/Program Files (x86)/Microsoft Visual Studio')):
            found = sorted(root.glob('*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe'))
            if found:
                cmake = str(found[-1])
                break
    suffix = '.dll' if sys.platform == 'win32' else '.dylib' if sys.platform == 'darwin' else '.so'
    library = destination / ('person_signal' + suffix)
    if cmake:
        subprocess.run([cmake, '-S', str(source), '-B', str(work), '-DCMAKE_BUILD_TYPE=Release'], check=True)
        subprocess.run([cmake, '--build', str(work), '--config', 'Release'], check=True)
        subprocess.run([cmake, '--install', str(work), '--config', 'Release', '--prefix', str(destination)], check=True)
    else:
        compiler = shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
        zig = shutil.which('zig')
        if not compiler and not zig:
            raise SystemExit('Install CMake and a C++ compiler to build the desktop package.')
        flags = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared']
        if sys.platform != 'win32':
            flags.append('-fPIC')
        command = [compiler] if compiler else [zig, 'c++']
        subprocess.run([*command, '-std=c++11', '-O2', *flags, str(source / 'person_signal.cpp'), '-o', str(library)], cwd=destination, check=True)
    if not library.is_file():
        raise SystemExit('The native voice library is missing.')
    return library


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    print(build(parser.parse_args().destination))
