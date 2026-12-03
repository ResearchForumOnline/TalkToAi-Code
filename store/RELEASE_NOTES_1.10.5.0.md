# TalkToAi Code 9.1.5

Microsoft Store package 1.10.5.0

- Agent Zero’s hooded portrait now identifies the Windows installer, shortcuts, app window, system tray and Store package.
- On macOS, look for Agent Zero on the mounted installer and on TalkToAi Code in Applications and the Dock. On Linux, the AppImage, applications menu and running window use the same artwork.
- The Linux package includes the X11 client libraries Qt needs on a minimal desktop. The AppImage can open its window offline.
- Chat can reopen an existing Blender project to add details agreed earlier in the conversation. It reads the scene dimensions, asks the selected model for the additions, saves a separate editable file and reopens that file to check that the original objects and additions are present.
- Chat and Code can read replies using a local Piper voice and transcribe speech using your selected whisper.cpp model. Voice settings accept models on another drive. On Windows, Piper uses native WAV playback and returns control when the spoken reply finishes.
- Ask either workspace for an image or a short video. The app can launch your local ComfyUI installation, find supported Stable Diffusion and Wan models, and save the result under the current project’s `media/generated` folder.
- A slow first response from Ollama’s model inventory now gets a second attempt before the chat reports a connection failure.
