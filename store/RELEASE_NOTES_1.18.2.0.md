# TalkToAi Code 9.9.2

## Three questions, three answers

In Chat, ask “Who and what are you?”, “What LLM are you?” and “What can you do?” one after another. The assistant introduces itself once, identifies the selected model when asked and describes available tools without repeating the model information. Auto distinguishes a previous model from a selection that has yet to be made.

In AI Person calls, try “Tell me about yourself and what you can do.” Both characters can give a short answer without waiting for model generation.

## Code in ZMath

Choose **Code language → ZMath Code (.zm)** on a Code task, or use **New ZMath Code task** from the command menu. Auto remains the default. Each task remembers its language.

In Act mode, create a ZMath project and open **Check or run .zm**. Review the source and the compiler before pressing Check or Run. The packaged desktop app includes the ZMath Code compiler for local use. A compiler you select yourself takes priority. Run the starter's **score** function with **[3, 2], [1465, 12382]**. The result is **−23**.

## Calls and computer use

- Agent Zero and AI Person coordinate speech emphasis, gaze and gestures with the playback clock. Hands and sleeves move together. Type and listen keeps the microphone off.
- The call checks for repeated speech as answers stream. Interrupting or changing character stops outdated playback. A model can still give a wrong answer or repeat an idea.
- PC Pilot rechecks targets after the page changes. It waits for text to settle and checks whether an action reached the control before considering another attempt. Existing permissions remain in place.
- The call recogniser can double-check two ambiguous spoken forms of “What is Z Chip?” with local Whisper when installed. It keeps unrelated speech intact. The second pass may take a few extra seconds.
- The app recognises more spoken forms of Zero Boundary Algebra and the Fit 3 training question. Ambiguous names get a clarification.

## An offline portrait

Ask **Draw a picture of yourself**. If the image engine is unavailable, TalkToAi can render an Agent Zero portrait locally from a 3D scene. The result identifies the renderer. Ask **Draw a picture of yourself in Blender** for an editable 3D project. For a local still, say **Draw yourself offline**. TalkToAi recognises more spoken requests to avoid ComfyUI and asks for clarification on unfamiliar renderer exclusions. Other image requests still use your chosen image workflow.

SpectraMind Q ZChip Fit 3 remains the recommended large model. Its weights are a separate download. No model download is required to run the ZMath starter.
