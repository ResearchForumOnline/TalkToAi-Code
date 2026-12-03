# Local voice, image and video

Use these tools in either **Chat** or **Code**. Each tool uses the programs and models you install on your own computer. Choose a drive with room for model weights and pick a project folder for the files you create.

## One-click setup

Open **Models → Media**, choose the folder that should hold your models and runtimes, then click **Set up recommended models**. The selection for an 8 GB graphics card includes SDXL Lightning for 1024 px images, Wan 2.1 1.3B for video, Kokoro for narration and Whisper Small for English dictation. Allow about 18 GB for these weights plus space for the runtimes. You can install just one model or change your selection at any time. This setup uses public downloads without account credentials. [SDXL Lightning](https://huggingface.co/ByteDance/SDXL-Lightning) · [Wan 2.1](https://github.com/Wan-Video/Wan2.1) · [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) · [Whisper](https://github.com/ggml-org/whisper.cpp)

For a longer image render, choose SDXL Base 1.0. For a larger short video, include **480p** in the prompt. Under **Kokoro voice**, choose Heart for American English or Emma for British English. Whisper Large V3 Turbo supports multilingual dictation. A saved custom ComfyUI workflow can be reselected with **Use saved workflow**. [SDXL Base](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) · [Quantized Whisper models](https://huggingface.co/ggerganov/whisper.cpp)

**Check selected model** verifies the files on disk. **Repair selected model** resumes missing weights and restores the runtime and profile settings for that selection. Source users can run `python scripts/self-heal.py --help`. The command can inspect the local chat runtime, verify model checksums, and recover a damaged conversation file from a validated previous save. Use `--state` to select the profile and `--folder` to select a drive.

## Speak and listen

1. Select **Record**, speak, then select **Finish**. Check the transcript in the message box before sending. **More → Transcribe WAV** also accepts an existing recording. When running from source on macOS, use keyboard Dictation in the message box.
2. Select **Read aloud** beneath the conversation to hear the latest reply. Select **Stop reading** to end playback.
3. To choose a neural voice, install Piper and download a voice’s `.onnx` file and its matching `.onnx.json` file into the same folder. Under **More → Local voice settings**, choose the Piper executable and the `.onnx` file. The voice catalog includes language, sample and license information. [Piper installation](https://github.com/OHF-Voice/piper1-gpl) · [Piper voice catalog](https://huggingface.co/rhasspy/piper-voices)
4. For local recognition, select the whisper.cpp `whisper-cli` executable and a GGML `.bin` model in the same dialog. For English, `ggml-small.en.bin` offers a larger alternative to Tiny and Base. Model size affects memory, accuracy and speed. [whisper.cpp](https://github.com/ggml-org/whisper.cpp) · [Speech models](https://huggingface.co/ggerganov/whisper.cpp/tree/main)

## Create an image or video

Install ComfyUI and its dependencies for your graphics hardware. Under **More → Local media settings**, select its Python executable, its `main.py` file and the data folder containing `models`. TalkToAi Code can then launch ComfyUI when needed. If you already run it at `127.0.0.1:8188`, you can use that installation directly. [ComfyUI installation](https://docs.comfy.org/installation/system_requirements)

| What to create | Files inside your ComfyUI data folder |
| --- | --- |
| Image | Place `v1-5-pruned-emaonly.safetensors` or `sd_xl_base_1.0.safetensors` in `models/checkpoints`. [Stable Diffusion 1.5](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5) · [SDXL Base](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) |
| Short video | Place `wan2.1_t2v_1.3B_fp16.safetensors` in `models/diffusion_models`, `umt5_xxl_fp8_e4m3fn_scaled.safetensors` in `models/text_encoders` and `wan_2.1_vae.safetensors` in `models/vae`. [Wan setup and model downloads](https://comfyanonymous.github.io/ComfyUI_examples/wan/) |

Try “Create an image of a golden temple in the jungle at sunrise.” For motion, try “Create a video of palm leaves swaying beside the temple.” Add “quick preview” for a smaller nine-frame clip. The regular Wan preset produces 33 frames. The app shows progress, opens the finished image or clip from the conversation and saves the file in `media/generated` beneath the project used for that request.

Users with a custom native ComfyUI workflow can keep it as the default for image or video requests. [Using an API workflow](DESKTOP-9.0.1.md#create-an-image-or-video)
