# Native call kernels

Five ZMath Code 0.1.16 programs compile into the native call library. ZMath handles audio analysis, projection, gesture geometry and the parts of the rasterizer that select which pixels to visit. C++ owns buffers, draws the selected pixels, samples textures and connects to the platform. Each call uses its own state. The same native interfaces work with both characters.

- [wav16.zm](wav16.zm) prepares integer PCM WAVs for local transcription. It reads interleaved channels and combines signed mixing, time weighting and peak measurement in one pass. Only quiet live input requires a second gain pass. The ordinary 16 kHz mono PCM16 path still bypasses conversion when gain is off.
- [voice.zm](voice.zm) normalizes unsigned 8-bit, signed 16- and 32-bit and floating-point PCM. It carries a nonpositive-channel mask, energy and rising zero-crossing count across chunks, including a split inside a multichannel frame. The adapter loads native-endian samples and supplies zero for non-finite floats. The kernel returns RMS and crossings per second.
- [joints.zm](joints.zm) places the wrist, shoulder and elbow and computes sleeve roll and fold for both characters. The hand and portrait renderers consume the same pose. A failed evaluation drops the gesture. The model renderer and display system remain native.
- [fingers.zm](fingers.zm) constructs four joint centres and radii per digit. It bends the three finger segments, spreads the fingers and adjusts the thumb for pointing, curling and clapping. Bone lengths stay constant while the thumb rotates. The host stages a complete hand before drawing its palm and skin or glove.
- [mouth.zm](mouth.zm) combines up to 16 measured speech shapes, projects the 17 by 9 vertex mesh and fades its edges into the cheeks. A measured jaw target takes priority over the blended travel. The kernel checks all active coordinates, including the texture coordinates, before the host draws the first pixel.

## Audio buffers

The analyser borrows unsigned bytes directly. It copies wider samples into aligned native storage, so a Qt packet may begin on an odd address. A block contains at most 1,024 complete samples. Each block binds only the matching typed view. ZMath shifts one bit of history per sample to keep the last sign for each of up to eight interleaved channels. The oldest bit corresponds to the current channel, including at a block boundary. Only one callback per block is needed to return the accumulated energy, crossing count and history. The host ignores an incomplete final frame.

## Raster coverage

The hand renderer records conservative triangle bounds for each group of eight rows. The ZMath filter pass expands those bounds for the shadow footprint and the adjacent rows needed by the vertical blur, aligns them to the mask tiles and emits an exclusive right edge. The three filtering passes can then skip empty parts of the image. The vertical pass clears stale columns when a band widens.

During jaw motion, ZMath intersects each screen row with the active area in face coordinates. It writes up to 390 triples containing the row, first pixel and exclusive end pixel. The intersection has an extra margin for float rounding. A transform outside the normal camera range uses the original bounding rectangle. The native sampler still tests each candidate pixel before deforming the face.

## Speech mesh buffers

The renderer binds the existing floating-point rig directly as 16 rows of 766 elements. Each row contains jaw travel and 153 five-component vertices (XYZ and UV). The byte slot table maps the active weights back to their original rig rows. Inactive rows are never read. The weight input and normalization output share a private float array so geometry and texture blending use the same rounded weights.

The kernel writes a private 153 by 3 float buffer containing screen X, screen Y and opacity. Both two-dimensional ports use element counts and explicit row strides. Every call checks the indexed rows and columns through the generated host code. The adapter discards the staged mesh on error and leaves the destination frame unchanged. These views are borrowed for one synchronous invocation. No device access or persistent pointers are needed.

## Reproduce the exports

From this folder, create an empty generated directory and run these commands with ZMath Code 0.1.16. Review the generated headers before replacing the checked-in versions. No JIT, shell or runtime compiler runs inside the audio or drawing callbacks.

~~~sh
zmath emit-host wav16.zm -o generated/wav16.h --bind source:u8,original:i16,emit:i16
zmath emit-host voice.zm -o generated/voice.h --bind pcm8:u8,pcm16:i16,pcm32:i32,pcmf:f32,save_pcm
zmath emit-host joints.zm -o generated/joints.h --bind submit
zmath emit-host fingers.zm -o generated/fingers.h --bind place,coverage:u16:2d,band:u16:2d
zmath emit-host mouth.zm -o generated/mouth.h --bind slot:u8,weight:f32,normalize:f32,sample:f32:2d,project:f32:2d,run:i16:2d
~~~

## Test the compiled library

Run the following from the repository root. Pass the resulting person_signal.dll, person_signal.dylib or person_signal.so as LIBRARY. These checks generate their own test data without using a microphone, camera, speaker or display.

~~~sh
python scripts/build-person-signal.py TARGET_DIRECTORY
python -I -B native/person-signal/check_voice.py PATH_TO_ZMATH LIBRARY
python -I -B native/person-signal/check_render.py LIBRARY
~~~

The first check regenerates all five headers in a temporary directory, compares their bytes after normalizing line endings, runs the interpreter examples and tests the library against a separate PCM implementation, including deliberately unaligned buffers and partial frames. The second checks both supported sizes, sparse layer IDs, invalid geometry, the last UV in the final rig row and concurrent speech rendering. A gradient test checks the jaw warp in both directions. Both hand materials are tested in serial and concurrent calls, and the union of disjoint hand layers is compared with their combined rendering.

Each host operation is bound by the application. It receives a fixed typed argument list. The generated header has no permission to load arbitrary libraries or operate a device directly. V14 uses the original vocabulary credited in [NOTICE](../zmath/ZMath-Code/NOTICE).
