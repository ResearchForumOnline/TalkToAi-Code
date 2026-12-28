"""Copy public dependency notices for this locally built direct payload."""
from importlib import metadata
from pathlib import Path
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import urllib.request

# PySide and Qt Multimedia 6.8.3. Keep the attribution files and their
# expected bytes together when updating the bundled Qt wheels.
PYSIDE = 'https://raw.githubusercontent.com/qtproject/pyside-pyside-setup/3ae6c97953d563c33ff630f259716b01b81aa531/LICENSES/'
QT_MULTIMEDIA = 'https://raw.githubusercontent.com/qt/qtmultimedia/2bf1135261bf0c346c88005c2c4d53efc0d2edd9/'
QT_LICENSES = {
    'LGPL-3.0-only.txt': 'da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768',
    'GPL-3.0-only.txt': '8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903',
    'GPL-2.0-only.txt': '8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643',
}
FFMPEG = {
    'src/3rdparty/ffmpeg/qt_attribution.json': 'c3f51abb259f8218b2c1677f1ac2a0f1011b3a2add85e11a8a9bbfa893cbc53e',
    'LICENSES/BSD-3-Clause.txt': '9f0490f18656c6f2435bd14f603ef0c96434d1825615363dce43abb42ed1dcce',
    'LICENSES/MPL-2.0.txt': '66a3107d5ad6a058aab753eaac2047ccb2ed0e39465dd0fe5844da3e300d5172',
    'src/3rdparty/ffmpeg/LICENSE.BSD-2-Clause.txt': 'f32fb3b417a194167cfad068223fc975ba96c5960513a10f66a3c28720aec1df',
    'src/3rdparty/ffmpeg/LICENSE.BSD-Source-Code.txt': '1f1b677d26ab73e159a55c3a914cf12d888e18a9d0d469fedab4aa6e5a48b1c0',
    'src/3rdparty/ffmpeg/LICENSE.BSL-1.0.txt': '84c6ef3ea9e3254a54d0acf5d3e0c61ae011b8fef7dd6940591cf060e6380a8f',
    'src/3rdparty/ffmpeg/LICENSE.IJG.txt': '7658542977bfdced9e1059a6c934ce4281de76d103b831007b825917dc62511a',
    'src/3rdparty/ffmpeg/LICENSE.ISC.txt': 'f2ec607f67bb0dd3053b49835b02110d5cd0f8eb6da3aac4dc0b142a6b299be9',
    'src/3rdparty/ffmpeg/LICENSE.LGPL-2.1-or-later.txt': '1ccf09bf2f598308df4bed9cd8e9657dc5cd0973d2800318f2e241486e2edf3f',
    'src/3rdparty/ffmpeg/LICENSE.MIT.txt': 'b85dcd3e453d05982552c52b5fc9e0bdd6d23c6f8e844b984a88af32570b0cc0',
    'src/3rdparty/ffmpeg/LICENSE.Zlib.txt': 'bfb1112d49db5b1daecdfef24bd7e2f3ea0bafb33aa67aa0ab51e2bf8407c03d',
}
LIMIT = 128 * 1024


def download_notice(url, destination, expected):
    """Retry short outages. Never write missing, partial or unverified terms."""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                data = response.read(LIMIT + 1)
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        else:
            if not data or len(data) > LIMIT or hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f'Invalid license notice from {url}')
            destination.write_bytes(data)
            return
        time.sleep(2 ** attempt)


def package(payload):
    stage = Path(__file__).resolve().parent.parent
    notices = payload / 'LICENSES'
    notices.mkdir(exist_ok=True)
    for name in ['LICENSE', 'THIRD-PARTY-NOTICES.md']:
        shutil.copyfile(stage / name, payload / name)
    packages = ['PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6', 'Pillow', 'pypdf', 'playwright', 'pywinauto', 'comtypes', 'pywin32', 'PyInstaller']
    inventory = []
    for name in packages:
        dist = metadata.distribution(name)
        target = notices / name
        target.mkdir(exist_ok=True)
        copied = []
        for item in dist.files or []:
            rel = str(item).replace('\\', '/')
            if not any(word in rel.lower() for word in ['license', 'copying', 'notice']):
                continue
            source = Path(dist.locate_file(item))
            if not source.is_file():
                continue
            assert source.stat().st_size <= 2 * 1024 * 1024
            destination = target / rel
            assert destination.resolve().is_relative_to(target.resolve())
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            copied.append(rel)
        inventory.append({'package': name, 'version': dist.version, 'license': dist.metadata.get('License'), 'included_notices': copied})
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if python_license.is_file():
        shutil.copyfile(python_license, notices / 'Python-LICENSE.txt')
    for name, expected in QT_LICENSES.items():
        download_notice(PYSIDE + name, notices / name, expected)
    ffmpeg_notices = notices / 'FFmpeg'
    ffmpeg_notices.mkdir(exist_ok=True)
    for relative in FFMPEG:
        download_notice(QT_MULTIMEDIA + relative, ffmpeg_notices / Path(relative).name, FFMPEG[relative])
    attributions = json.loads((ffmpeg_notices / 'qt_attribution.json').read_text(encoding='utf-8'))
    ffmpeg = next(entry for entry in attributions if entry['Id'] == 'ffmpeg')
    inventory.append({'package': 'FFmpeg', 'version': ffmpeg['Version'], 'license': ffmpeg['LicenseId'],
                      'source': ffmpeg['DownloadLocation'], 'attribution_source': QT_MULTIMEDIA + 'src/3rdparty/ffmpeg/qt_attribution.json',
                      'included_notices': [Path(relative).name for relative in FFMPEG]})
    (notices / 'DEPENDENCIES.json').write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
    print('Preserved notices for ' + str(len(inventory)) + ' dependencies plus Python and Qt license terms.')



if __name__ == '__main__':
    root = Path(__file__).resolve().parent.parent
    package(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / 'dist-studio-v6' / 'TalkToAiCode')
