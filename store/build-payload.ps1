[CmdletBinding()]
param([string]$BuildName = '9.9.11', [string]$OutputDirectory = '', [string]$AssetCollection = '', [switch]$AgentZero)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($BuildName -notmatch '^\d+\.\d+\.\d+(?:-[a-zA-Z0-9]+)?$') { throw 'BuildName must identify the source release.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$work = Join-Path $root ('build-studio-store-' + $BuildName)
$destination = if ($OutputDirectory) { [IO.Path]::GetFullPath($OutputDirectory) } else { Join-Path $root 'dist-studio-store' }
$payload = Join-Path $destination 'TalkToAiCode'
if (Test-Path -LiteralPath $payload) { throw 'Store payload already exists. Preserve and review it before building again.' }
$samples = @()
# Some Windows Python distributions load a bundled CA distrust list on
# every SSLContext creation, including the local model library at startup.
$distrust = python -c "import pathlib,ssl; print(pathlib.Path(ssl.__file__).with_name('codex-rejected-cas.pem'))"
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the Python SSL runtime.' }
if (Test-Path -LiteralPath $distrust -PathType Leaf) {
    $samples += '--add-data', ($distrust + ';.')
}
foreach ($item in @('call-portraits.png','eye-cues.json')) {
    $samples += '--add-data', ((Join-Path $root ('assets/zero-video/' + $item)) + ';assets/zero-video')
}
$samples += '--add-data', ((Join-Path $root 'scripts\person-video-worker.py') + ';scripts')
$samples += '--add-data', ((Join-Path $root 'scripts\call-voice-windows.ps1') + ';scripts')
$signalFolder = Join-Path $work 'person-native'
python (Join-Path $root 'scripts/build-person-signal.py') $signalFolder
if ($LASTEXITCODE -ne 0) { throw 'Native voice analysis build failed.' }
$samples += '--add-binary', ((Join-Path $signalFolder 'person_signal.dll') + ';native')
$zmathFolder = Join-Path $work 'zmath-native'
python (Join-Path $root 'scripts/build-zchip-math.py') --out-dir $zmathFolder
if ($LASTEXITCODE -ne 0) { throw 'Native ZMath build failed.' }
$samples += '--add-binary', ((Join-Path $zmathFolder 'zchip_math.dll') + ';native')
$samples += '--add-data', ((Join-Path $root 'native/zmath/desktop.hpp') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/desktop.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/arithmetic.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/pc_policy.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/call_speech.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/local_inference.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/zmath/quantum_pairs.zm') + ';native/zmath')
$samples += '--add-data', ((Join-Path $root 'native/person-signal/voice.zm') + ';native/person-signal')
$samples += '--add-data', ((Join-Path $root 'native/person-signal/wav16.zm') + ';native/person-signal')
$samples += '--add-data', ((Join-Path $root 'native/person-signal/joints.zm') + ';native/person-signal')
$samples += '--add-data', ((Join-Path $root 'native/person-signal/fingers.zm') + ';native/person-signal')
$samples += '--add-data', ((Join-Path $root 'native/person-signal/mouth.zm') + ';native/person-signal')
$samples += '--add-data', ((Join-Path $root 'native/zmath/ZMath-Code') + ';native/zmath/ZMath-Code')
if ($env:TALKTOAI_ZMATH_ARCHIVE) {
    $compilerFolder = Join-Path $work 'zmath-cli'
    python -I -S -B (Join-Path $root 'scripts/stage-zmath.py') --out $compilerFolder
    if ($LASTEXITCODE -ne 0) { throw 'Pinned compiler verification failed.' }
    $samples += '--add-binary', ((Join-Path $compilerFolder 'zmath.exe') + ';native/zmath')
}
foreach ($relative in @('project.godot','main.gd','main.gd.uid','main.tscn','tests/score_test.gd')) {
    $folder = if ($relative.StartsWith('tests/')) { 'samples/score-arena/tests' } else { 'samples/score-arena' }
    $sampleSource = Join-Path $root ('samples\score-arena\' + $relative)
    $samples += '--add-data', ($sampleSource + ';' + $folder)
}
foreach ($item in @('agent.json','agent-zero.png','hand-materials.png','sleeve-materials.png','still.jpg','speech-camera.json')) {
    $samples += '--add-data', ((Join-Path $root ('assets/zero-avatar/' + $item)) + ';assets/zero-avatar')
}
$samples += '--add-data', ((Join-Path $root 'assets/zero-avatar/facial-materials') + ';assets/zero-avatar/facial-materials')
$samples += '--add-data', ((Join-Path $root 'scripts\media-voice-worker.py') + ';scripts')
$samples += '--add-data', ((Join-Path $root 'CITATION.cff') + ';.')
$samples += '--add-data', ((Join-Path $root 'LICENSE') + ';.')
$samples += '--add-data', ((Join-Path $root 'assets\store\talktoai-code-icon-master.png') + ';assets/store')
$samples += '--icon', (Join-Path $root 'assets\store\agent-zero.ico')
python -m PyInstaller --noconfirm --noconsole --name TalkToAiCode --manifest (Join-Path $root 'store\TalkToAiCode.manifest') --collect-all playwright --collect-submodules pywinauto --hidden-import api_router --hidden-import attachment_ingest --hidden-import anthropic_stream --hidden-import activity_bar --hidden-import auto_tune --hidden-import cpp_tools --hidden-import effort --hidden-import engine_install --hidden-import file_draft --hidden-import hardware_probe --hidden-import scene_kit --hidden-import scene_lint --exclude-module numpy --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --distpath $destination --workpath $work --specpath $work @samples (Join-Path $root 'studio.py')
if ($LASTEXITCODE -ne 0) { throw 'Store executable build failed.' }
python -I -S -B (Join-Path $root 'test_zchip_math.py') --bundle-root (Join-Path $payload '_internal')
if ($LASTEXITCODE -ne 0) { throw 'Packaged ZMath verification failed.' }
if ($env:TALKTOAI_ZMATH_ARCHIVE) {
    python -I -S -B (Join-Path $root 'scripts/stage-zmath.py') --check (Join-Path $payload '_internal/native/zmath/zmath.exe')
    if ($LASTEXITCODE -ne 0) { throw 'Packaged compiler bridge failed.' }
}
if ($AgentZero) {
    Set-Content -LiteralPath (Join-Path $payload '_internal\agent-zero.local') -Value $BuildName -Encoding ascii
}
python (Join-Path $root 'scripts\package-project-python.py') $payload
if ($LASTEXITCODE -ne 0) { throw 'Project Python packaging failed.' }
python (Join-Path $root 'scripts\package-runtime-notices.py') $payload
if ($LASTEXITCODE -ne 0) { throw 'Store dependency notice packaging failed.' }
$assetArgs = if ($AssetCollection) { @('--source', $AssetCollection) } else { @() }
python (Join-Path $root 'scripts\package-game-assets.py') $payload @assetArgs
if ($LASTEXITCODE -ne 0) { throw 'Game asset packaging failed.' }
