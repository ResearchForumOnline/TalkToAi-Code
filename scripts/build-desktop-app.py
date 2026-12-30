#!/usr/bin/env python3
"""Build the standalone TalkToAi Code desktop app for Linux or macOS with PyInstaller.

Run it on the platform being built (cross-building is not supported):

    python -m pip install -r requirements-runtime.txt pyinstaller
    python scripts/build-desktop-app.py linux dist-desktop
    python scripts/build-desktop-app.py macos dist-desktop

Linux:  TalkToAi-Code-<version>-Linux-x86_64.tar.gz (app folder, desktop entry,
        icon and install.sh), plus an AppImage when appimagetool is on PATH.
macOS:  TalkToAi Code.app inside TalkToAi-Code-<version>-macOS-<arch>.dmg.
        The app is ad-hoc signed only. Distribution outside your own Mac needs
        a Developer ID signature and notarization with your Apple account:
        set MACOS_SIGN_IDENTITY to sign during the build.

The Windows payload and Store package are built by store/build-payload.ps1
and store/build-msix.ps1.
"""
import argparse
import os
from pathlib import Path
import platform
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import time


ROOT = Path(__file__).resolve().parent.parent
NAME = 'TalkToAiCode'
TITLE = 'TalkToAi Code'
BUNDLE_ID = 'org.talktoai.code'
SAMPLES = ('project.godot', 'main.gd', 'main.gd.uid', 'main.tscn', 'tests/score_test.gd')
# Imported inside functions; listed so every build includes them even if analysis changes.
HIDDEN = ('api_router', 'attachment_ingest', 'anthropic_stream', 'activity_bar', 'auto_tune', 'cpp_tools', 'effort',
          'engine_install', 'file_draft', 'hardware_probe', 'scene_kit', 'scene_lint', 'keyring.backends')
EXCLUDE = ('numpy', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'pywinauto', 'comtypes', 'win32crypt')


def version():
    value = runpy.run_path(str(ROOT / 'updates.py'))['VERSION']
    if not re.fullmatch(r'\d+\.\d+\.\d+', value):
        raise SystemExit('updates.VERSION is not a release version.')
    return value


def run(command, **options):
    print('+', ' '.join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], check=True, **options)


def pyinstaller(target, work, icon=None):
    separator = os.pathsep
    build_signal = runpy.run_path(str(ROOT / 'scripts/build-person-signal.py'))['build']
    signal_library = build_signal(work / 'person-native')
    build_zmath = runpy.run_path(str(ROOT / 'scripts/build-zchip-math.py'))['build']
    math_library = build_zmath(work / 'zmath-native')
    data = [f'{ROOT / "samples/score-arena" / name}{separator}samples/score-arena' + ('/tests' if name.startswith('tests/') else '')
            for name in SAMPLES]
    data.append(f'{ROOT / "assets/store/talktoai-code-icon-master.png"}{separator}assets/store')
    for name in ('agent.json','agent-zero.png','hand-materials.png','sleeve-materials.png','still.jpg','speech-camera.json'):
        data.append(f'{ROOT / "assets/zero-avatar" / name}{separator}assets/zero-avatar')
    data.append(f'{ROOT / "assets/zero-avatar/facial-materials"}{separator}assets/zero-avatar/facial-materials')
    for name in ('call-portraits.png','eye-cues.json'):
        data.append(f'{ROOT / "assets/zero-video" / name}{separator}assets/zero-video')
    data.append(f'{ROOT / "scripts/person-video-worker.py"}{separator}scripts')
    data.append(f'{ROOT / "scripts/media-voice-worker.py"}{separator}scripts')
    if sys.platform == 'win32':
        data.append(f'{ROOT / "scripts/call-voice-windows.ps1"}{separator}scripts')
    data.extend(f'{ROOT / name}{separator}.' for name in ('CITATION.cff', 'LICENSE'))
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--name', NAME,
               '--distpath', target, '--workpath', work / 'build', '--specpath', work,
               '--collect-all', 'playwright', '--add-binary', f'{signal_library}{separator}native']
    data.append(f'{ROOT / "native/zmath/desktop.hpp"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/desktop.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/arithmetic.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/pc_policy.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/call_speech.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/local_inference.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/zmath/quantum_pairs.zm"}{separator}native/zmath')
    data.append(f'{ROOT / "native/person-signal/voice.zm"}{separator}native/person-signal')
    data.append(f'{ROOT / "native/person-signal/wav16.zm"}{separator}native/person-signal')
    data.append(f'{ROOT / "native/person-signal/joints.zm"}{separator}native/person-signal')
    data.append(f'{ROOT / "native/person-signal/fingers.zm"}{separator}native/person-signal')
    data.append(f'{ROOT / "native/person-signal/mouth.zm"}{separator}native/person-signal')
    data.append(f'{ROOT / "native/zmath/ZMath-Code"}{separator}native/zmath/ZMath-Code')
    command += ['--add-binary', f'{math_library}{separator}native']
    zmath_archive = os.environ.get('TALKTOAI_ZMATH_ARCHIVE')
    if zmath_archive:
        stage = runpy.run_path(str(ROOT / 'scripts/stage-zmath.py'))['stage']
        zmath_cli = stage(work / 'zmath-cli', zmath_archive)
        command += ['--add-binary', f'{zmath_cli}{separator}native/zmath']
    for module in HIDDEN:
        command += ['--hidden-import', module]
    for module in EXCLUDE:
        command += ['--exclude-module', module]
    for item in data:
        command += ['--add-data', item]
    if icon:
        command += ['--icon', icon]
    if sys.platform == 'darwin':
        command += ['--osx-bundle-identifier', BUNDLE_ID]
        if os.environ.get('MACOS_SIGN_IDENTITY'):
            command += ['--codesign-identity', os.environ['MACOS_SIGN_IDENTITY']]
    command.append(ROOT / 'studio.py')
    run(command, cwd=ROOT)
    native_root = (target / f'{NAME}.app' / 'Contents' / 'Frameworks'
                   if sys.platform == 'darwin' else target / NAME / '_internal')
    run([sys.executable, '-I', '-S', '-B', ROOT / 'test_zchip_math.py',
         '--bundle-root', native_root], cwd=ROOT)
    if zmath_archive:
        run([sys.executable, '-I', '-S', '-B', ROOT / 'scripts/stage-zmath.py',
             '--check', native_root / 'native/zmath/zmath'], cwd=ROOT)


def macos_icon(work):
    """Make an .icns from the master PNG with the system's own sips and iconutil."""
    source = ROOT / 'assets/store/talktoai-code-icon-master.png'
    iconset = work / f'{NAME}.iconset'
    iconset.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = size * scale
            name = f'icon_{size}x{size}' + ('@2x' if scale == 2 else '') + '.png'
            run(['sips', '-z', pixels, pixels, source, '--out', iconset / name], stdout=subprocess.DEVNULL)
    icns = work / f'{NAME}.icns'
    run(['iconutil', '-c', 'icns', iconset, '-o', icns])
    return icns


def disk_image(*args):
    """Retry transient volume locks on hosted runners without forcing unmounts."""
    for wait in (3, 7, 14, None):
        try:
            run(['hdiutil', *args], stderr=subprocess.PIPE, text=True,
                env=dict(os.environ, LC_ALL='C'))
            return
        except subprocess.CalledProcessError as error:
            detail=(error.stderr or '').strip()
            print(detail, file=sys.stderr, flush=True)
            if wait is None or 'resource busy' not in detail.lower():
                raise
            print(f'Disk image is busy. Retrying {args[0]} in {wait}s.',flush=True)
            time.sleep(wait)


def build_macos(destination, work, release):
    if sys.platform != 'darwin':
        raise SystemExit('Build the macOS app on macOS.')
    target = work / 'dist'
    icon = macos_icon(work)
    pyinstaller(target, work, icon)
    app = target / f'{NAME}.app'
    plist = app / 'Contents' / 'Info.plist'
    for key, value in (('CFBundleName', TITLE), ('CFBundleDisplayName', TITLE), ('CFBundleShortVersionString', release),
                       ('CFBundleVersion', release), ('LSMinimumSystemVersion', '12.0'),
                       ('NSHumanReadableCopyright', 'Copyright 2026 TalkToAI contributors. https://talktoai.org'),
                       ('NSMicrophoneUsageDescription', 'Record a voice message for local transcription when you choose Record.'),
                       ('NSCameraUsageDescription', 'Show a local preview when you choose Preview my camera during a call.'),
                       ('NSHighResolutionCapable', 'true')):
        kind = 'bool' if value == 'true' else 'string'
        subprocess.run(['/usr/libexec/PlistBuddy', '-c', f'Delete :{key}', plist], stderr=subprocess.DEVNULL)
        run(['/usr/libexec/PlistBuddy', '-c', f'Add :{key} {kind} {value}', plist])
    named = target / f'{TITLE}.app'
    with plist.open('rb') as stream:
        icon_name = Path(plistlib.load(stream)['CFBundleIconFile']).with_suffix('.icns').name
    if (app / 'Contents/Resources' / icon_name).read_bytes() != icon.read_bytes():
        raise SystemExit('The macOS app bundle is missing the Agent Zero icon.')
    app.rename(named)
    if not os.environ.get('MACOS_SIGN_IDENTITY'):
        run(['codesign', '--force', '--deep', '--sign', '-', named])
    image = destination / f'TalkToAi-Code-{release}-macOS-{platform.machine()}.dmg'
    staging = work / 'dmg'
    staging.mkdir()
    shutil.move(str(named), staging / named.name)
    (staging / 'Applications').symlink_to('/Applications')
    shutil.copy(icon, staging / '.VolumeIcon.icns')
    writable = work / 'installer.dmg'
    mount = work / 'mounted'
    mount.mkdir()
    disk_image('create', '-volname', TITLE, '-srcfolder', staging, '-ov', '-format', 'UDRW', writable)
    disk_image('attach', '-nobrowse', '-mountpoint', mount, writable)
    try:
        run(['xcrun', 'SetFile', '-a', 'C', mount])
    finally:
        disk_image('detach', mount)
    disk_image('convert', writable, '-format', 'UDZO', '-ov', '-o', image)
    disk_image('verify', image)
    return image


DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=TalkToAi Code
Comment=Local-first AI coding studio
Exec={exec}
Icon={icon}
Terminal=false
Categories=Development;IDE;
StartupWMClass=TalkToAiCode
"""

INSTALL_SH = """#!/usr/bin/env bash
# Install TalkToAi Code for this user: ~/.local/opt, a launcher in ~/.local/bin and a menu entry.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target="$HOME/.local/opt/talktoai-code"
rm -rf "$target.new"
mkdir -p "$HOME/.local/opt" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp -a "$here/TalkToAiCode" "$target.new"
rm -rf "$target"
mv "$target.new" "$target"
ln -sf "$target/TalkToAiCode" "$HOME/.local/bin/talktoai-code"
cp "$here/talktoai-code.png" "$HOME/.local/share/icons/hicolor/256x256/apps/talktoai-code.png"
sed "s|@EXEC@|$target/TalkToAiCode|" "$here/talktoai-code.desktop" > "$HOME/.local/share/applications/talktoai-code.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$HOME/.local/share/applications" || true
echo "TalkToAi Code is installed. Open it from your applications menu or run: talktoai-code"
"""


def bundle_xcb_libraries(frozen, work):
    """Resolve the actual Qt X11 plugin and ship its client libraries even on minimal desktops."""
    internal = frozen / '_internal'
    qt = internal / 'PySide6/Qt'
    environment = dict(os.environ, LD_LIBRARY_PATH=os.pathsep.join(map(str, (internal, qt / 'lib'))))
    plugin = str(qt / 'plugins/platforms/libqxcb.so')
    dependencies = subprocess.check_output(['ldd', plugin], text=True, env=environment)
    # PyInstaller can finish successfully while a host without the optional X11
    # packages leaves its xcb plugin unloadable. Stage missing Debian libraries
    # in the build directory without installing anything on the user's system.
    packages = {'libxcb-icccm.so.4': 'libxcb-icccm4', 'libxcb-keysyms.so.1': 'libxcb-keysyms1',
                'libxcb-shape.so.0': 'libxcb-shape0', 'libxcb-xinerama.so.0': 'libxcb-xinerama0',
                'libxcb-cursor.so.0': 'libxcb-cursor0'}
    needed = [name for name in packages if re.search(r'^\s*' + re.escape(name) + r' => not found', dependencies, re.M)]
    if needed and shutil.which('apt-get') and shutil.which('dpkg-deb'):
        cache = work / 'xcb-runtime'
        cache.mkdir()
        run(['apt-get', 'download', *(packages[name] for name in needed)], cwd=cache)
        for archive in cache.glob('*.deb'):
            run(['dpkg-deb', '--extract', archive, cache / 'root'])
        for name in needed:
            library = next((cache / 'root/usr/lib').rglob(name))
            shutil.copy2(library, internal / name)
            notice = cache / 'root/usr/share/doc' / packages[name] / 'copyright'
            if notice.is_file():
                notices = internal / 'licenses' / packages[name]
                notices.mkdir(parents=True, exist_ok=True)
                shutil.copy2(notice, notices / 'copyright')
        dependencies = subprocess.check_output(['ldd', plugin], text=True, env=environment)
    for line in dependencies.splitlines():
        if '=> not found' in line:
            raise SystemExit('The Qt X11 build dependency is missing: ' + line.strip())
        match = re.match(r'\s*(lib(?:xcb[\w-]*|xkbcommon[\w-]*)\.so\.\d+) => (/\S+)', line)
        if match and not (internal / match[1]).is_file():
            shutil.copy2(match[2], internal / match[1])


def build_linux(destination, work, release):
    if not sys.platform.startswith('linux'):
        raise SystemExit('Build the Linux app on Linux.')
    target = work / 'dist'
    pyinstaller(target, work)
    bundle_xcb_libraries(target / NAME, work)
    folder = work / f'TalkToAi-Code-{release}-Linux'
    folder.mkdir()
    shutil.move(str(target / NAME), folder / NAME)
    shutil.copy(ROOT / 'assets/store/icon-256.png', folder / 'talktoai-code.png')
    (folder / 'talktoai-code.desktop').write_text(DESKTOP_ENTRY.format(exec='@EXEC@', icon='talktoai-code'), encoding='utf-8')
    installer = folder / 'install.sh'
    installer.write_text(INSTALL_SH, encoding='utf-8')
    installer.chmod(0o755)
    shutil.copy(ROOT / 'LICENSE', folder / 'LICENSE')
    archive = destination / f'TalkToAi-Code-{release}-Linux-{platform.machine()}.tar.gz'
    with tarfile.open(archive, 'w:gz') as bundle:
        bundle.add(folder, arcname=folder.name)
    made = [archive]
    tool = shutil.which('appimagetool')
    if tool:
        appdir = work / 'AppDir'
        shutil.copytree(folder / NAME, appdir / 'usr' / 'bin')
        shutil.copy(folder / 'talktoai-code.png', appdir / 'talktoai-code.png')
        (appdir / '.DirIcon').symlink_to('talktoai-code.png')
        (appdir / 'talktoai-code.desktop').write_text(DESKTOP_ENTRY.format(exec=NAME, icon='talktoai-code'), encoding='utf-8')
        launcher = appdir / 'AppRun'
        launcher.write_text('#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")/usr/bin/TalkToAiCode" "$@"\n', encoding='utf-8')
        launcher.chmod(0o755)
        image = destination / f'TalkToAi-Code-{release}-{platform.machine()}.AppImage'
        run([tool, appdir, image], env=dict(os.environ, ARCH=platform.machine()))
        if os.environ.get('CI') == 'true':
            run(['bash', ROOT / 'scripts/check-appimage-offline.sh', image])
        made.append(image)
    return made


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('platform', choices=('linux', 'macos'))
    parser.add_argument('destination')
    options = parser.parse_args()
    release = version()
    destination = Path(options.destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    work = destination / f'.work-{options.platform}'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        made = build_macos(destination, work, release) if options.platform == 'macos' else build_linux(destination, work, release)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for item in made if isinstance(made, list) else [made]:
        print(item)


if __name__ == '__main__':
    main()
