# TalkToAi Code 9.1.4

Microsoft Store package 1.10.4.0

- Start a Chat or Code session in a folder on any drive. Earlier sessions keep their own working folders.
- Open **Memory** to pin a session goal, choose where future GGUF files download and see the paths for your conversation, project and local Ollama library.
- Long conversations retrieve earlier user decisions and corrections from the local transcript. You can inspect the excerpts sent to the selected model. Automatic reply continuations keep the original question in view.

- Ask for another, more detailed version of a Blender scene. The app carries the subject and an explicit Max effort request through an interrupted revision and saves the new version separately.
- Ask where the files are. TalkToAi checks the saved scene receipt and shows full paths for the model, rebuild script and preview. It flags files that changed or are unavailable.
- High-detail structured scenes can use metallic materials, roughness, tapered shapes and repeated architectural details. The app checks the design against the brief, asks for one focused correction when needed, and retains the first valid design if that correction fails.
- Open **Run log** next to the conversation to see the model, elapsed waits, drafting progress, retries, measured generation speed and file checks. Recent entries are saved with each conversation.
- The preview checks depth at each pixel so overlapping surfaces stay visible in the right order. The camera frames the objects independently of a large ground plane, and highlights follow the material finish.
- Blender now accepts model designs using either Y or Z for height. Consistent evidence from platforms and upper parts can recover an undeclared Y-up layout, including the positions of trees, roofs and spires.
- Models can build open archways and curved leaves as editable geometry. These shapes also work in the GLB export and offline viewer.
- A quick, open-ended scene request now uses the selected model. An explicit request for the built-in generator still runs locally without model inference.
- If a local scene stream goes silent for three minutes after output starts, TalkToAi retries it once. The app allows a cold model to finish loading and keeps a checked draft available during revision.
