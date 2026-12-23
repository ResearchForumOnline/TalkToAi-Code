"""Copy only public runtime files into a per-user installation."""
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
if len(sys.argv)!=2:
    raise SystemExit('Usage: python install_source.py DESTINATION')
target=Path(sys.argv[1]).expanduser().resolve()
if target==ROOT or ROOT in target.parents:
    raise SystemExit('Install destination must be outside the source folder.')
target.mkdir(parents=True,exist_ok=True)
for source in ROOT.glob('*.py'):
    if source.name.startswith('test_') or source.name in {'install_source.py','installer.py','release_checks.py','automation_smoke.py','render_workspace_preview.py'}:
        continue
    shutil.copy2(source,target/source.name)
shutil.copy2(ROOT/'requirements-runtime.txt',target/'requirements-runtime.txt')
shutil.copy2(ROOT / 'assets/store/talktoai-code-icon-master.png', target / 'app-icon.png')
for folder,names in {
    'zero-avatar':('agent.json','agent-zero.png','hand-materials.png','sleeve-materials.png','still.jpg','speech-camera.json'),
    'zero-video':('call-portraits.png','eye-cues.json'),
}.items():
    dst=target/'assets'/folder
    dst.mkdir(parents=True,exist_ok=True)
    for name in names:
        shutil.copy2(ROOT/'assets'/folder/name,dst/name)
textures=Path('assets/zero-avatar/facial-materials')
shutil.copytree(ROOT/textures,target/textures,dirs_exist_ok=True)
suffix='.dll' if sys.platform=='win32' else '.dylib' if sys.platform=='darwin' else '.so'
library=Path('native')/('person_signal'+suffix)
if (ROOT/library).is_file():
    (target/library).parent.mkdir(exist_ok=True)
    shutil.copy2(ROOT/library,target/library)
for worker in ('person-video-worker.py', 'media-voice-worker.py'):
    source = ROOT / 'scripts' / worker
    if source.is_file():
        (target / 'scripts').mkdir(exist_ok=True)
        shutil.copy2(source, target / 'scripts' / worker)
for relative in ('project.godot','main.gd','main.gd.uid','main.tscn','tests/score_test.gd'):
    source=ROOT/'samples'/'score-arena'/relative
    destination=target/'samples'/'score-arena'/relative
    destination.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(source,destination)
print('Copied runtime source to',target)
