"""Share a public runtime file list between the source kit and its installer."""
import os
import runpy
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
EXCLUDE = {'install_source.py', 'installer.py', 'release_checks.py', 'automation_smoke.py', 'render_workspace_preview.py'}
ICON = 'assets/store/talktoai-code-icon-master.png'
BUILD_FILES = (
    'scripts/build-person-signal.py', 'scripts/build-zchip-math.py',
    'native/person-signal/CMakeLists.txt', 'native/person-signal/person_signal.cpp',
    'native/person-signal/face_surface.h', 'native/person-signal/live_hands.h', 'native/person-signal/live_portrait.h',
    'native/person-signal/voice.h', 'native/person-signal/mouth.h',
    'native/person-signal/wav16.h', 'native/person-signal/wav16.zm',
    'native/person-signal/joints.h', 'native/person-signal/fingers.h',
    'native/zmath/CMakeLists.txt', 'native/zmath/zchip_math.cpp',
)


def runtime_files():
    yield from ('LICENSE', 'THIRD-PARTY-NOTICES.md', 'requirements-runtime.txt', ICON)
    yield from (p.name for p in ROOT.glob('*.py') if not p.name.startswith('test_') and p.name not in EXCLUDE)
    for folder, names in {
        'assets/zero-avatar': ('agent.json', 'agent-zero.png', 'hand-materials.png', 'sleeve-materials.png',
                               'still.jpg', 'speech-camera.json'),
        'assets/zero-video': ('call-portraits.png', 'eye-cues.json'),
        'scripts': ('person-video-worker.py', 'media-voice-worker.py'),
        'samples/score-arena': ('project.godot', 'main.gd', 'main.gd.uid', 'main.tscn', 'tests/score_test.gd'),
        'native/zmath': ('arithmetic.zm', 'zmath_calculate.hpp', 'desktop.zm', 'desktop.hpp'),
        'native/zmath/ZMath-Code': ('LICENSE', 'LICENSE-GO', 'LICENSE-SYS', 'LICENSE-TERM', 'NOTICE', 'PORTABLE-NOTICE.txt'),
    }.items():
        yield from (f'{folder}/{name}' for name in names)
    textures = ROOT / 'assets/zero-avatar/facial-materials'
    frames = [p for p in textures.glob('*.jpg') if p.stem.isdecimal()]
    if not frames:
        raise SystemExit('Missing AI Person facial materials.')
    yield from (p.relative_to(ROOT).as_posix() for p in frames)


def native_libraries(work):
    # Build for the user's architecture. Source archives never carry binaries
    # picked up from a developer's machine or an earlier installation.
    if os.environ.get('CXX') or any(map(shutil.which, ('clang++', 'g++', 'c++', 'zig'))):
        return [runpy.run_path(str(ROOT / 'scripts' / name))['build'](work)
                for name in ('build-zchip-math.py', 'build-person-signal.py')]
    suffix = '.dll' if sys.platform == 'win32' else '.dylib' if sys.platform == 'darwin' else '.so'
    local = [ROOT / 'native' / (name + suffix) for name in ('zchip_math', 'person_signal')]
    if not all(p.is_file() for p in local):
        print('Native components unavailable. For ZMath, V14 and native call animation, '
              'install a C++17 compiler and rerun this installer.', file=sys.stderr)
    return [Path(shutil.copy2(p, work)) for p in local if p.is_file()]


def install(target):
    target = Path(target).expanduser().resolve()
    if target == ROOT or ROOT in target.parents:
        raise SystemExit('Install destination must be outside the source folder.')
    native = target / 'native'
    native.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=native) as work:
        libraries = native_libraries(Path(work))
        for relative in runtime_files():
            destination = target / ('app-icon.png' if relative == ICON else relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, destination)
        for library in libraries:
            # An open desktop process can still be using the previous library.
            library.replace(native / library.name)
    print('Copied runtime source to', target)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python install_source.py DESTINATION')
    install(sys.argv[1])
