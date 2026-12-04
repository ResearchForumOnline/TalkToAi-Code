"""Local image, video and speech models published at immutable upstream revisions."""
from dataclasses import dataclass
import json
from pathlib import Path

from model_library import ModelFile, download_files


@dataclass(frozen=True)
class MediaPreset:
    name: str
    kind: str
    description: str
    repository: str
    revision: str
    # Each upstream file is paired with its final folder in the selected media library.
    files: tuple

    @property
    def size(self):
        return sum(file.size for file, _ in self.files)

    def paths(self, root):
        return [Path(root) / folder / Path(file.name).name for file, folder in self.files]


PRESETS = {
    'lightning': MediaPreset(
        'SDXL Lightning · 4 steps', 'image', 'Fast 1024 px images on an 8 GB GPU.',
        'ByteDance/SDXL-Lightning', 'c9a24f48e1c025556787b0c58dd67a091ece2e44', (
            (ModelFile('sdxl_lightning_4step.safetensors', 6_938_040_682,
                       'e0d996ee0013e79d9d3561f50fcafb9a17e3ff07b780358e3b66d67932c4d490'), 'models/checkpoints'),
        )),
    'sdxl': MediaPreset(
        'SDXL Base 1.0', 'image', 'Detailed 1024 px images with a longer render.',
        'stabilityai/stable-diffusion-xl-base-1.0', '462165984030d82259a11f4367a4eed129e94a7b', (
            (ModelFile('sd_xl_base_1.0.safetensors', 6_938_078_334,
                       '31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b'), 'models/checkpoints'),
        )),
    'wan': MediaPreset(
        'Wan 2.1 · 1.3B', 'video', 'Short local videos. Choose a quick preview, a regular clip or 480p.',
        'Comfy-Org/Wan_2.1_ComfyUI_repackaged', 'd6258323e18f14c60d37899da97ca555f3118259', (
            (ModelFile('split_files/diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors', 2_838_303_560,
                       'be531024cd9018cb5b48c40cfbb6a6191645b1c792eb8bf4f8c1c6e10f924dc5'), 'models/diffusion_models'),
            (ModelFile('split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors', 6_735_906_897,
                       'c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68'), 'models/text_encoders'),
            (ModelFile('split_files/vae/wan_2.1_vae.safetensors', 253_815_318,
                       '2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b'), 'models/vae'),
        )),
    'lessac': MediaPreset(
        'Piper Lessac · US English', 'speech', 'A high-quality English reader that runs on the CPU.',
        'rhasspy/piper-voices', '9642c3d66c983be64ac78d7c95eaa30aee17f638', (
            (ModelFile('en/en_US/lessac/high/en_US-lessac-high.onnx', 113_895_201,
                       '4cabf7c3a638017137f34a1516522032d4fe3f38228a843cc9b764ddcbcd9e09'), 'voice'),
            (ModelFile('en/en_US/lessac/high/en_US-lessac-high.onnx.json', 4_883,
                       git_sha1='9a525d5a00bddbd71db1dc8d97c543fb20b5dc7e'), 'voice'),
        )),
    'alba': MediaPreset(
        'Piper Alba · Scottish English', 'speech', 'A smaller English reader with a Scottish accent.',
        'rhasspy/piper-voices', '9642c3d66c983be64ac78d7c95eaa30aee17f638', (
            (ModelFile('en/en_GB/alba/medium/en_GB-alba-medium.onnx', 63_221_984,
                       '1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7'), 'voice'),
            (ModelFile('en/en_GB/alba/medium/en_GB-alba-medium.onnx.json', 6_295,
                       git_sha1='c565ce4419b62f4fa428215b8cdc6793b432cc21'), 'voice'),
        )),
    'whisper-call': MediaPreset(
        'Whisper Base Q5 · English calls', 'dictation', 'A compact English recognizer for quick voice turns on a CPU.',
        'ggerganov/whisper.cpp', '5359861c739e955e79d9a303bcbc70fb988958b1', (
            (ModelFile('ggml-base.en-q5_1.bin', 59_721_011,
                       '4baf70dd0d7c4247ba2b81fafd9c01005ac77c2f9ef064e00dcf195d0e2fdd2f'), 'voice'),
        )),
    'whisper-small': MediaPreset(
        'Whisper Small · English', 'dictation', 'English dictation with a balance of accuracy and speed.',
        'ggerganov/whisper.cpp', '5359861c739e955e79d9a303bcbc70fb988958b1', (
            (ModelFile('ggml-small.en.bin', 487_614_201,
                       'c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d'), 'voice'),
        )),
    'whisper-turbo': MediaPreset(
        'Whisper Large V3 Turbo · multilingual', 'dictation', 'Multilingual speech recognition, quantized for local use.',
        'ggerganov/whisper.cpp', '5359861c739e955e79d9a303bcbc70fb988958b1', (
            (ModelFile('ggml-large-v3-turbo-q5_0.bin', 574_041_195,
                       '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2'), 'voice'),
        )),
    'kokoro': MediaPreset(
        'Kokoro 82M · English', 'speech', 'Natural narration on the CPU with American and British voices.',
        'onnx-community/Kokoro-82M-v1.0-ONNX', '1939ad2a8e416c0acfeecc08a694d14ef25f2231', (
            (ModelFile('onnx/model_quantized.onnx', 92_361_116,
                       'fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478'), 'voice/kokoro'),
            (ModelFile('voices/af_heart.bin', 522_240,
                       'd583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b'), 'voice/kokoro'),
            (ModelFile('voices/bf_emma.bin', 522_240,
                       '669fe0647f9dd04fcab92f1439a40eeb4c8b4ab1f82e4996fe3d918ce4a63b73'), 'voice/kokoro'),
            (ModelFile('voices/bm_george.bin', 522_240,
                       'c4b235a4c1f2cd3b939fed08b899ce9385638b763f7b73a59616c4fc9bd6c9bc'), 'voice/kokoro'),
            (ModelFile('voices/bm_fable.bin', 522_240,
                       'f889083196807b4adb15e9204252165f503b8d33d3982e681c52443c49d798f1'), 'voice/kokoro'),
            (ModelFile('voices/bm_lewis.bin', 522_240,
                       'b8f671cef828c30e66fdf0b0756a76bba58f6bb3398cbbf27058642acbcedb97'), 'voice/kokoro'),
        )),
}


def install(preset, root, cancel, notify):
    destinations = {file.name: f'{folder}/{Path(file.name).name}' for file, folder in preset.files}
    _, paths = download_files(preset.repository, preset.revision, [file for file, _ in preset.files],
                              root, '', cancel, notify, destinations=destinations)
    return paths


def preferences(state):
    try:
        values = json.loads((Path(state) / 'media' / 'models.json').read_text(encoding='utf-8'))
        return values if isinstance(values, dict) else {}
    except (OSError, ValueError):
        return {}
