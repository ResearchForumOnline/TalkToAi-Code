"""Package a pinned official ZMath emit-c artifact into the portable C++17 header.

Requires only Python standard library. --compiler optionally re-exports and
checks byte-for-byte against the original compiler output. No end-user data.
"""
from pathlib import Path
import argparse, hashlib, os, re, subprocess, sys, tempfile

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'arithmetic.zm'
EMITTED=HERE/'arithmetic.c'
OUTPUT=HERE/'zmath_calculate.hpp'
ZM_SHA='899407e4d79dfc7db46019b2fe15fff2623252872511752efdde09348a61010a'
C_SHA='877cfac0d63335937e42c60672335857145fb22faea067a545ab711222266a10'
VERSION='ZMath Code 0.1.9-preview.1 windows/amd64'
COMPILER='ac264c82ed4d32eb7d1b7e2496c8e5ac63a435d1c01600510dcfdab8115386d7'

def digest(data):
    return hashlib.sha256(data).hexdigest()

def verified(path,h):
    assert path.resolve(strict=True)==path and path.is_file()
    b=path.read_bytes()
    assert digest(b)==h,(path.name,digest(b))
    return b

def emit(exe):
    exe=exe.absolute()
    assert exe.name.lower()=='zmath.exe'
    verified(exe,COMPILER)
    with tempfile.TemporaryDirectory(dir=HERE,prefix='export-') as tmp:
        env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','SYSTEMDRIVE')}
        for key in ('USERPROFILE','HOME','TMP','TEMP','TMPDIR','APPDATA','LOCALAPPDATA','XDG_CACHE_HOME'):
            env[key]=tmp
        def invoke(*args):
            r=subprocess.run([str(exe),*args],env=env,cwd=tmp,timeout=30,stdin=subprocess.DEVNULL,
                             capture_output=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            assert not r.stderr
            return r.stdout.decode('ascii').strip()
        assert invoke('--version')==VERSION
        assert invoke('check',str(SOURCE)).startswith('OK 4 ')
        invoke('emit-c',str(SOURCE),'-o','arithmetic.c')
        assert verified(Path(tmp)/'arithmetic.c',C_SHA)==verified(EMITTED,C_SHA)
    verified(exe,COMPILER)

def extract(code):
    div=code[code.index('static inline I divop('):code.index('static inline I shift(')]
    # No error exit is linked into the host. f2 independently checks its divisor.
    div=div.replace('if(!b)stop("division by zero");','if(!b)return invalid;')
    body=code[code.index('static I f0(I r0){'):code.index('static I f3(I r0,I r1,I r2){')]
    # These acyclic leaves do not need a VM instruction budget. Preserve
    # every reachable calculation and branch, even compiler choices of casts.
    blocks=body.split('static I f')[1:]
    assert len(blocks)==3
    def omit_budget(m):
        label=m.group(1)
        return label+':\n' if label in targets else ''
    body=''
    for block in blocks:
        targets=set(re.findall(r'goto (L[0-9]+);',block))
        body+='static I f'+re.sub(r'^(?:(L[0-9]+): )?charge\([0-9]+\);\n',omit_budget,block,flags=re.M)
    cpp=(div+body).replace('static inline I ','inline I ').replace('static I ','inline I ')
    for old,new in [('I','zm_int'),('U','zm_uint')]:
        cpp=re.sub(r'\b'+old+r'\b',new,cpp)
    assert cpp.count('inline zm_int ')==4 and all(x not in cpp for x in
        ('charge','static ','stop(','exit(','print','malloc','main(','#','W[','LABEL['))
    return cpp.rstrip()

def main():
    if not (__debug__ and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise SystemExit('Use python -I -S -B export.py')
    parser=argparse.ArgumentParser()
    parser.add_argument('--compiler',type=Path)
    opts=parser.parse_args()
    verified(SOURCE,ZM_SHA)
    raw=verified(EMITTED,C_SHA)
    if opts.compiler: emit(opts.compiler)
    template=(HERE/'adapter.template').read_text('utf8')
    assert template.count('@@KERNEL@@')==1
    payload=template.replace('@@KERNEL@@',extract(raw.decode('utf8'))).encode('utf8')
    if OUTPUT.exists():
        assert OUTPUT.resolve()==OUTPUT and OUTPUT.read_bytes()==payload,'Changed local header. Build in a clean folder.'
    else:
        with OUTPUT.open('xb') as f:
            assert f.write(payload)==len(payload)
    print(OUTPUT.name,len(payload),digest(payload))
if __name__=='__main__':
    main()
