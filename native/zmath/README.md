# ZMath integer arithmetic in TalkToAi Code

`zchip_math.calculate(text)` accepts a complete user question. It returns a
canonical decimal integer string or `None`. Label a successful calculation as
a local ZMath result. A declined question can continue through normal routing.
The calculator never executes a prompt or starts a process.

`arithmetic.zm` defines exact bounded arithmetic. The C++17 adapter recognizes
the full input and invokes that generated arithmetic for every operation.
The C ABI returns a signed 64-bit integer. The reserved value +10^18 signals
a refusal. Python checks the range and formats successful answers.

| Input | Result |
| --- | --- |
| `What is 4 + 6 * 3?` | `22` |
| `subtract 9 from 23` | `14` |
| `8 / (-2)` | `-4` |
| `3 / 2 * 2` | Declined because the first division is inexact |
| `What is 2026-12-27?` | Declined as an ambiguous calendar question |
| `calculate 2026-12-27` | `1987` |

Limits include 256 printable ASCII characters, 18 digits per literal, eight
parenthesis levels and 32 operations including unary negation. Every value
must have magnitude below 10^18. Unary minus is allowed at the start of an
expression or within parentheses. A bare number, extra prose or a second
question causes a refusal. The fixed word forms appear in `adapter.template`.

## Build and test

Use a C++17 compiler and Python from the repository root. The build checks the
approved program and adapter hashes. Windows supports CMake with Visual Studio,
or use `--cxx` to select a compiler executable. Linux and macOS use the system
C++ toolchain. The packaged application needs no compiler or interpreter
installation.

```sh
python scripts/build-zchip-math.py --out-dir build/_internal/native
python -I -S -B test_zchip_math.py --bundle-root build/_internal -v
```

For a source checkout, compile into `native` beside the module. PyInstaller
should place `zchip_math.dll`, `zchip_math.so` or `zchip_math.dylib` in
`native` under its bundle root. Include `native/zmath/arithmetic.zm` and the
complete `native/zmath/ZMath-Code` notice directory. The loader uses an
absolute application path, rejects redirected library paths, and tests the
versioned function before first use. Protect the native library as part of
the application package. The functional check does not authenticate a binary.

## Regenerate the header

The checked-in header derives from the official ZMath Code 0.1.9-preview.1
Windows x64 C17 export. The compiler, full generated C file, CLI and virtual
machine are unnecessary for normal builds. To audit the transformation, copy
`arithmetic.zm`, `adapter.template` and `export.py` into a clean temporary
directory and run the following commands there using that compiler version.

```sh
zmath emit-c arithmetic.zm -o arithmetic.c
python -I -S -B export.py
```

The script checks the original program and C export before extracting the
bounded routines. The generated header's SHA-256 must be
`a4df58748520c56598b1865011973c986318542c1c1093e57825badb8c83f497`.
See [the portable component notice](ZMath-Code/PORTABLE-NOTICE.txt) for the
adaptations and [the upstream notice](ZMath-Code/NOTICE) for attribution.
