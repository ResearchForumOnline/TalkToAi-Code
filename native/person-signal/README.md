# Native call kernels

Four ZMath Code 0.1.13 programs compile into the native call library. The C++ adapter owns buffers, rasterization, texture sampling and platform integration. Each call uses its own state. The same native interfaces work with both characters.

- [voice.zm](voice.zm) normalizes unsigned 8-bit, signed 16- and 32-bit and floating-point PCM. It carries a nonpositive-channel mask, energy and rising zero-crossing count across chunks, including a split inside a multichannel frame. The adapter loads native-endian samples and supplies zero for non-finite floats. The kernel returns RMS and crossings per second.
- [joints.zm](joints.zm) places the wrist, shoulder and elbow and computes sleeve roll and fold for both characters. The hand and portrait renderers consume the same pose. A failed evaluation drops the gesture. The model renderer and display system remain native.
- [fingers.zm](fingers.zm) constructs four joint centres and radii per digit. It bends the three finger segments, spreads the fingers and adjusts the thumb for pointing, curling and clapping. Bone lengths stay constant while the thumb rotates. The host stages a complete hand before drawing its palm and skin or glove.
- [mouth.zm](mouth.zm) combines up to 16 measured speech shapes, projects the 17 by 9 vertex mesh and fades its edges into the cheeks. The same normalized weights drive the geometry and texture blend. A measured jaw target takes priority over the blended travel. The host checks the texture coordinates and waits for a valid mesh before drawing.

## Reproduce the exports

From this folder, create an empty generated directory and run these commands with ZMath Code 0.1.13. Review the generated headers before replacing the checked-in versions. No JIT, shell or runtime compiler runs inside the audio or drawing callbacks.

~~~sh
zmath emit-host voice.zm -o generated/voice.h --bind read_pcm,save_pcm
zmath emit-host joints.zm -o generated/joints.h --bind submit
zmath emit-host fingers.zm -o generated/fingers.h --bind place
zmath emit-host mouth.zm -o generated/mouth.h --bind weight,normalize,sample,project
~~~

## Test the compiled library

Run the following from the repository root. Pass the resulting person_signal.dll, person_signal.dylib or person_signal.so as LIBRARY. These checks generate their own test data without using a microphone, camera, speaker or display.

~~~sh
python scripts/build-person-signal.py TARGET_DIRECTORY
python -I -B native/person-signal/check_voice.py PATH_TO_ZMATH LIBRARY
python -I -B native/person-signal/check_render.py LIBRARY
~~~

The first check regenerates all four headers in a temporary directory, compares their bytes after normalizing line endings, runs the interpreter examples and tests the library against a separate PCM implementation. The second checks projected speech colours and invalid geometry at both supported sizes. It also compares serial and concurrent hand frames for both materials.

Each host operation is bound by the application. It receives a fixed typed argument list. The generated header has no permission to load arbitrary libraries or operate a device directly. V14 uses the original vocabulary credited in [NOTICE](../zmath/ZMath-Code/NOTICE).
