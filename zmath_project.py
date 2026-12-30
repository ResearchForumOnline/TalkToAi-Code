"""Standalone ZMath Code programs for the Code workspace.

The CLI's JSON bridge receives only the UTF-8 source reviewed in the dialog
and optional numeric arguments. Never interpolate a shell command, search
the project for an executable, or install a compiler.
"""
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys


GUIDANCE = (
    'The user selected ZMath Code (.zm) for this Code task. Prefer UTF-8 main.zm for a new '
    'standalone numeric program. Respect an explicitly requested language and preserve existing '
    'project languages. Read relevant source first and use the usual checked project edits. '
    'Use spaces for indented blocks and signed 64-bit integers. Example:\n'
    'fn main() -> i64:\n'
    '    let word = v14(5)\n'
    '    assert(valid14(word) == 1)\n'
    '    print("V14", word)\n'
    '    return unv14(word)\n'
    'Use let, if, else, while or for i in range(n). v14 accepts unsigned payloads 0..31. '
    'Use pack5 for signed -16..15. For known ZChip offset-16 weights only, first validate '
    'the word then convert with pack5(unv14(word) - 16). Never infer encoding from bits. '
    'Integer vectors use vec, len(v), zeros(n) and v[i]. Use dot for equal-length integer '
    'vectors and zdot only for equal-length packed ZMath signed vectors. '
    'The bundled CLI is 0.1.16. Native starters in Check or run .zm include device (PCM), '
    'raster (graphics), inference (V14) and views (padded matrices). The CLI equivalent '
    'is zmath new inference MyBlock, substituting the desired starter and a fresh folder. '
    'The VM runs the standalone example. Native builds are separate. '
    'For a native Windows starter use zmath new desktop DigitLab. '
    'Export trusted modules with emit-host FILE.zm -o name.h --bind sample:i16,pixel:u8 '
    'for C17 or C++11. A typed read takes an i64 index. For a strided view such as '
    'activation:f16:2d use i64 row and column indices and specify stride in elements. '
    'Writes append a value argument and return void. Keep device handles in a platform '
    'adapter. Check errors before publishing '
    'buffer writes. For per-operation callbacks, omit the storage suffix. '
    'Keep native access explicit, validate callback results and preserve the VM fallback. '
    'The VM has no shell, network or file APIs. The Check or run .zm dialog works on a single '
    'saved source file without package imports. Let the user approve checks and runs there. '
    'Never install a compiler or execute project binaries because of this preference. '
    'Do not claim compilation or execution without an observed result.'
)

EXAMPLE = '''# Change the payload in main to any whole number from 0 to 31.
fn encode(payload: i64) -> i64:
    assert(payload >= 0 and payload < 32)
    let word = v14(payload)
    assert(valid14(word) == 1)
    assert(unv14(word) == payload)
    print("Payload", payload)
    print("V14 word", word)
    print("Valid after one bit changes", valid14(word ^ 1))
    return word

fn main() -> i64:
    return encode(5)

# Optional ZChip example. Signals are plain signed values.
# Only use words known to be V14 offset-16 weights.
fn score(signals: vec, words: vec) -> i64:
    assert(len(signals) == len(words))
    let inputs = zeros(len(words))
    let weights = zeros(len(words))
    for i in range(len(words)):
        assert(valid14(words[i]) == 1)
        inputs[i] = pack5(signals[i])
        weights[i] = pack5(unv14(words[i]) - 16)
    return zdot(inputs, weights)
'''

INSTRUCTIONS = '''# Try a V14 word

Open **main.zm** in the project editor. Choose **Act** and **Check or run .zm**.
Review the source and compiler. **Check** compiles this snapshot without running
the program. **Run** starts the selected function in the local ZMath VM.

Start with **main** and empty arguments. Expect a payload of 5, a V14 word of
1465 and a validity flag of 0 after one bit changes. The function returns 1465.
Try the **encode** function with argument **21**. It should return 12382.
The assertion rejects values outside 0 through 31.

**Try a ZChip score.** Choose **score** and enter these two vectors under
**Arguments**, including the brackets and the comma between them.

    [3, 2], [1465, 12382]

The first vector has signed signals from -16 to 15. The second contains
V14 words with known ZChip offset-16 encoding. Their unsigned payloads
are 5 and 21. Subtracting 16 gives -11 and 5. The expected dot product
is 3 × (-11) + 2 × 5 = -23. Change 1465 to 1464 to see the assertion
reject a damaged word. Never infer the signed convention from bits alone.

No network connection or model is required.

From a terminal with ZMath Code on your PATH, you can also use

    zmath check main.zm
    zmath run main.zm

**Try a native starter.** With ZMath Code 0.1.16, choose **Native starters…**
in **Check or run .zm**. Create a separate example folder and review the
source. Run **main** without arguments for the small VM test. See the new
folder's README.md for the separate native build and its requirements.
'''

EXECUTABLE = 'zmath.exe' if os.name == 'nt' else 'zmath'
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}')


@dataclass(frozen=True)
class Compiler:
    path: Path
    digest: str


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or (os.name == 'nt' and path.drive.startswith('\\')):
        raise ValueError('Select an installed ZMath compiler using an absolute local path.')
    return path


def identify_compiler(path, project):
    """Inspect, but never probe by executing a file."""
    candidate = _absolute(path)
    root = Path(project).resolve(strict=True)
    resolved = _absolute(candidate.resolve(strict=True))
    if candidate.is_relative_to(root) or resolved.is_relative_to(root):
        raise ValueError('Choose a trusted compiler installed outside the project.')
    if (candidate.name.casefold() != EXECUTABLE.casefold() or not resolved.is_file()
            or not os.access(resolved, os.X_OK)
            or (os.name == 'nt' and resolved.suffix.lower() != '.exe')
            or resolved.stat().st_size > 256 * 1024 * 1024):
        raise ValueError('Select the installed ZMath executable.')
    digest = hashlib.sha256()
    with resolved.open('rb') as source:
        header = source.read(4)
        if not (header.startswith(b'MZ') if os.name=='nt' else
                header in (b'\x7fELF',b'\xcf\xfa\xed\xfe',b'\xca\xfe\xba\xbe',b'\xca\xfe\xba\xbf')):
            raise ValueError('Select the native ZMath executable. Scripts and wrappers are unsupported.')
        digest.update(header)
        for block in iter(lambda: source.read(256*1024), b''):
            digest.update(block)
    # Keep a user-chosen symlink (e.g. Homebrew) with its canonical CLI name.
    # Every use resolves it again, rechecks project isolation and verifies the hash.
    return Compiler(candidate, digest.hexdigest())


def preferred_compiler(config, project):
    """An explicit selection always wins. Never silently switch on failure."""
    choice = config.get('zmath_compiler')
    if choice:
        if not isinstance(choice, str):
            raise ValueError('Choose your ZMath compiler again.')
        result = identify_compiler(choice, project)
        if result.digest != config.get('zmath_compiler_sha256'):
            raise ValueError('The selected compiler changed. Review it and choose it again.')
        return result
    if getattr(sys,'frozen',False) and getattr(sys,'_MEIPASS',None):
        path = _absolute(sys._MEIPASS) / 'native' / 'zmath' / EXECUTABLE
        if path.is_file() and path.resolve(strict=True) == path:
            return identify_compiler(path,project)
    return None


def compiler_suggestion(project):
    """Only for the user's file picker. Nothing found via PATH runs implicitly."""
    for folder in os.get_exec_path():
        try:
            path = _absolute(folder) / EXECUTABLE
            if path.is_file() and not path.resolve().is_relative_to(project):
                return str(path)
        except (OSError, ValueError, RuntimeError):
            continue
    return ''


# CLI starter, display name, standalone entry file and observed VM result.
NATIVE_STARTERS = {
    'device': ('Device audio', 'pcm.zm',
               'Convert synthetic audio to 16-bit PCM. Expect 960 samples for 480 stereo frames. No sound is played.'),
    'raster': ('Raster graphics', 'raster.zm',
               'Test one triangle. Expect 6 covered pixels. The separate native renderer draws a sunset.'),
    'inference': ('V14 inference', 'block.zm',
                  'Test signed V14 weights and normalization. Expect 1. The native test runs a small feed-forward block with synthetic data.'),
    'views': ('Strided tensor views', 'views.zm',
              'Test a four-element projection. Expect 5. The native test reads padded FP16, BF16 and V14 buffers.'),
}


def starter_target(tools, kind):
    """Only offer a fresh top-level directory. Never reuse a file, directory or link."""
    if not tools.act:
        raise PermissionError('Switch to Act mode to create a native starter.')
    if kind not in NATIVE_STARTERS:
        raise ValueError('Choose a listed native starter.')
    for number in range(1,101):
        folder = 'ZMath-' + kind + (f'-{number}' if number > 1 else '')
        target = tools.root / folder
        if not os.path.lexists(target) and tools.path(folder) == target:
            return target
    raise FileExistsError('Choose a different project or move an existing starter folder.')


def read_source(tools, relative):
    if not tools.act:
        raise PermissionError('Switch to Act mode to check or run project source.')
    relative = Path(relative)
    if (relative.is_absolute() or relative.drive or '..' in relative.parts
            or relative.suffix.lower() != '.zm' or ':' in str(relative)):
        raise ValueError('Choose a .zm source file inside this project.')
    path = tools.path(relative)
    if tools.root / relative != path or not path.is_file():
        raise ValueError('Open a regular project .zm file directly, avoiding links.')
    text = tools.execute('read_file', {'path':str(relative)}).removeprefix('\ufeff')
    if not text.strip() or '\0' in text:
        raise ValueError('Choose a nonempty UTF-8 ZMath source file.')
    return text


def request(action, source, entry='main', arguments=''):
    """One bounded JSON line. The program cannot choose another bridge action."""
    if action not in ('check','run'):
        raise ValueError('Choose Check or Run.')
    data = {'action':action, 'source':source, 'language':'zm'}
    if action == 'run':
        if not _NAME.fullmatch(entry):
            raise ValueError('Enter a function name, for example main.')
        if len(arguments)>1024:
            raise ValueError('Use up to 1024 characters for the arguments.')
        try:
            fields = json.loads('['+arguments+']')
        except (ValueError,RecursionError):
            raise ValueError('Use comma-separated numbers or integer vectors, e.g. 5, [1, 2].') from None
        if len(fields)>32:
            raise ValueError('Use up to 32 arguments.')
        def integer(value):
            return type(value) is int and -(1<<63) <= value < 1<<63
        # The CLI consumes scalar and vector arguments from separate lists
        # in declaration order. Re-encode validated numbers only.
        values, vectors = [], []
        for value in fields:
            if isinstance(value,list):
                if not all(integer(x) for x in value):
                    raise ValueError('Use vectors of signed 64-bit integers only.')
                vectors.append(value)
            elif type(value) is int and not integer(value):
                raise ValueError('Integers must fit a signed 64-bit value.')
            elif type(value) in (int,float) and math.isfinite(value):
                values.append(value)
            else:
                raise ValueError('Use finite numbers or integer vectors.')
        data.update(entry=entry,args=values)
        if vectors:
            data['vectors'] = vectors
    return json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8')+b'\n'


def response(action, packet):
    """Display only compiler diagnostics or an actual successful reply."""
    try:
        obj = json.loads(packet.decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError('The compiler returned an unreadable response.') from None
    if not isinstance(obj,dict) or type(obj.get('ok')) is not bool:
        raise ValueError('Expected a ZMath bridge response.')
    if not obj['ok']:
        return False,str(obj.get('error') or 'The compiler reported an error.')[:3000],[]
    if action == 'check':
        names = obj.get('functions')
        if not isinstance(names,list) or not names or not all(isinstance(s,str) for s in names):
            raise ValueError('The compiler did not return a function list.')
        return True, 'Check passed. No program ran.\nFunctions  ' + ', '.join(names), names
    if action != 'run' or 'value' not in obj or not isinstance(obj.get('output'),str):
        raise ValueError('The compiler did not return a program result.')
    output = obj['output']
    if len(output)>16000:
        output = output[:16000]+'\n[Output shortened]'
    is_void = obj.get('type') == 'void' and obj['value'] is None
    result = 'Program finished' if is_void else f"Returned {obj['value']}"
    if not is_void and obj.get('type'):
        result += f"  ({obj['type']})"
    if type(obj.get('steps')) is int:
        result += f"   ·   {obj['steps']} VM steps"
    return True,(output.rstrip()+'\n\n' if output else '') + result,[]
