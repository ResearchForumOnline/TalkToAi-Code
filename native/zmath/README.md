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

## Desktop compiler in 9.9.0

Official desktop builds include the ZMath Code 0.1.16 CLI alongside the embedded C++ functions. The optional project workbench sends a reviewed standalone source snapshot and integer arguments through the local JSON bridge. It does not run project commands. The ordinary chat and computer-use kernels call the compiled functions directly.

Set TALKTOAI_ZMATH_ARCHIVE to the absolute path of a matching official 0.1.16 release archive for an offline package build. Set it to release to fetch the same pinned archive at build time. Both paths verify the archive digest, notices and CLI bridge. Omit the variable to build without the bundled compiler and select a separate trusted executable in the app.

The signed arithmetic components retain their original build provenance. See the licences and notices in the ZMath-Code folder. The .zm source now also carries the four-word playback envelope and browser control visibility calculations.

## Desktop operations introduced in 9.8.0

[desktop.zm](desktop.zm) compiles into the same native library. The host maps a zero-based preview pixel to its centre in the original window. Out-of-bounds positions are rejected. Agent Zero checks for at least eight shared ending words covering 70% of the longer answer, with separate host checks for changes to meaning. A missing desktop library uses equivalent integer checks for these two operations.

The V14 inspector requires the compiled core. Use **/v14 encode 5** to compare 1465 under zmath-twos5 and 12382 under zchip-offset16. Use **/v14 inspect 0b00010110111001** for a raw word. A valid primary word carries a five-bit payload. Converted values preserve the signed integer by changing bit 4 of the payload and looking up the new primary word. Invalid words are rejected. The inspector never modifies a file or the GGUF.

**/v14 check** verifies the strict interchange table, the minimum pairwise distance of six bits, and all 1,024 pairs of signed values from −16 through 15. The expected count of accepted inputs is 32. The other 16,352 inputs fail strict decoding. A nearest-word hint is diagnostic only. ZChip Auto's storage recovery is a separate operation.

**/v14 dot 3 -4 | -5 2** uses zmath-twos5 inputs on the left and zchip-offset16 weights on the right. The generated kernel multiplies decoded integers. The example gives −15 and −8, summed to −23 before any scaling. These are small, inspectable integer calculations. They do not run or modify a model.

The call guard also uses generated integer functions for phrase coverage. The host normalises text, compares recent answers and preserves changes in numbers and negation before it can request another answer.

To reproduce desktop.hpp, run the following with the pinned Windows ZMath Code compiler.

~~~powershell
python -I -S -B native/zmath/export_desktop.py PATH/TO/zmath.exe
~~~

The exporter verifies the compiler, source and complete C17 output before extracting the bounded operations, tables and integer helpers. Build scripts verify the source and generated header. The bundle test checks all 16,384 words, integer boundaries and overlap parity. See [the interchange specification](https://github.com/ResearchForumOnline/ZMath-Code/blob/a11e48e0aa439a36a1add94d9ed8a9bbdff03c61/docs/ZCHIP-SIGNED.md).

## Model selection, calls and computer use

The desktop app runs three more ZMath Code programs in process. Windows, macOS and Linux packages include the .zm sources and generated Python modules. Using these controls does not require a separate compiler.

- [local_inference.zm](local_inference.zm) estimates model and context memory, chooses among 8K to 64K presets, decides when to warn about a large download and ranks eligible models for **Auto** in calls. It counts shared memory once. A supplied model limit takes priority over a larger saved preset, with 8K as the minimum supported preset. The app finds local models, excludes remote call entries and preserves explicit model choices.
- The same program budgets chat history. It reserves room for the reply, the current question and a pinned note before considering earlier exchanges. It selects consecutive turns newest first, in batches of at most 8,192 costs. For a long preceding response it can allow a shortened answer while preserving its question. It can reuse a suitable local context to avoid a model reload. The rules receive UTF-8 byte counts and integer flags. The app handles text, and the model engine performs tokenization and inference. Memory estimates cannot guarantee that a model will load.
- [call_speech.zm](call_speech.zm) handles repeated fragments and closing offers. The caller supplies sentence boundaries and preserves explicit repeats, quotes and structured replies. The program tracks the ambient noise floor, peak and quiet tail in 20 ms frames, using trillionths of full scale for normalized RMS. It also distinguishes possible playback echo, stop cues, hand commands and ordinary interruptions. The app handles the microphone, actual stop checks and audio playback.
- The call program also steers the mouth clock and controls the hold after a delayed hand gesture. Times are integer nanoseconds. Only a painted, visible frame can confirm a finger count. A delayed count gets its own readable interval without rewinding speech or body motion. Qt owns the frame timer, input, drawing and visibility checks.
- [pc_policy.zm](pc_policy.zm) uses read-only vectors of up to five comparisons to decide when field observations agree, whether a checkbox should change and whether scrolling settled. The host validates the target and owns every action.

## Local quantum circuits

[quantum_pairs.zm](quantum_pairs.zm) generates the 92 patterns for one target bit and up to two controls in an eight-qubit basis. For smaller widths the simulator uses only a prefix. It fills in the fixed bits to find each affected pair once, then caches the index pairs for subsequent gates and measurements. Only indices are cached. Each request starts in the all-zero state.

For example, in `/quantum 3 | h 0 | cx 0 2`, the CX gate visits pairs (1, 5) and (3, 7). Its control is qubit 0 and its target is qubit 2. The app performs complex arithmetic locally on the CPU. It keeps tiny amplitudes and the signs of computed zeros. The dense reference in [test_quantum_pairs.py](../../test_quantum_pairs.py) compares both components of every amplitude, including full 64-gate circuits.

## Reproduce the generated Python modules

Verify the three decision modules and the circuit table using a trusted 0.1.16 compiler. The script compares each output byte for byte. Run from the project root with the desktop dependencies installed.

~~~sh
python -I -B native/zmath/check_hosts.py PATH/TO/zmath
python -m unittest test_quantum_pairs test_agent_focus
python -m unittest test_local_inference test_auto_tune test_conversation
python -m unittest test_pc_policy test_call_speech test_call_fingers test_windows_pcm
~~~

To regenerate, choose an empty output directory and run the corresponding command. Review the differences before replacing the project files. The three emit-host commands refuse to overwrite an existing file. The final command writes the table using shell redirection.

~~~sh
zmath emit-host native/zmath/local_inference.zm -o OUT/local_inference_zm.py
zmath emit-host native/zmath/call_speech.zm -o OUT/call_speech.py
zmath emit-host native/zmath/pc_policy.zm -o OUT/pc_policy_zm.py
zmath run native/zmath/quantum_pairs.zm > OUT/quantum_pairs.py
~~~
