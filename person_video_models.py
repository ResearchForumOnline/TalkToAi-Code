"""Pinned local neural video weights, kept on the user's selected media drive."""
from pathlib import Path

from model_library import ModelFile, download_files


MUSE_FILES = (
    ('madebyollin/taesd','614f76814bbe30edbe2e627ace1c2234c81a2c0e','tiny-vae',(
        ModelFile('config.json',597,git_sha1='accadb8be0fabedda0082b4d83b698f4835a8a80'),
        ModelFile('diffusion_pytorch_model.safetensors',9793292,'db169d69145ec4ff064e49d99c95fa05d3eb04ee453de35824a6d0f325513549'))),
    ('TMElyralab/MuseTalk','c9ac4cdcedcae22c186fbbf67261961e246c4760','unet',(
        ModelFile('musetalkV15/musetalk.json',748,git_sha1='b822db87e503a283fbbee73617f89dcd294cb91c'),
        ModelFile('musetalkV15/unet.pth',3400074924,'7ebf6c98c181e20838e4c0054e96e944ac60d5d692cc01db42839fe11b787007'))),
    ('stabilityai/sd-vae-ft-mse','31f26fdeee1355a5c34592e401dd41e45d25a493','vae',(
        ModelFile('config.json',547,git_sha1='0db26717579be63eb0ddbf15b43faa43700dfe5a'),
        ModelFile('diffusion_pytorch_model.safetensors',334643276,'a1d993488569e928462932c8c38a0760b874d166399b14414135bd9c42df5815'))),
    ('openai/whisper-tiny','169d4a4341b33bc18d8881c4b69c2e104e1cc0af','whisper',(
        ModelFile('config.json',1983,git_sha1='417aa9de49a132dd3eb6a56d3be2718b15f08917'),
        ModelFile('preprocessor_config.json',184990,git_sha1='c2048dfa9fd94a052e62e908d2c4dfb18534b4d2'),
        ModelFile('model.safetensors',151061672,'7ebd0e69e78190ffe1438491fa05cc1f5c1aa3a4c4db3bc1723adbb551ea2395'))),
)


def install_muse(root, cancel, notify):
    directory = Path(root)/'models'/'musetalk'
    for repo, revision, group, files in MUSE_FILES:
        download_files(repo,revision,files,directory/group,'',cancel,notify,
                       destinations={file.name:Path(file.name).name for file in files},bounded=True)
    return directory


def setup(state, root, cancel, notify):
    import subprocess
    import sys
    from media_setup import _imports, _python, _read, _run, _save, _torch_index, _uv, environment, _NO_WINDOW
    from model_storage import storage_lock
    if sys.platform=='darwin':
        raise ValueError('Real-time MuseTalk currently uses NVIDIA CUDA. The bundled performance videos and speech animation run on this device.')
    root,state=Path(root),Path(state)
    root.mkdir(parents=True,exist_ok=True)
    runtime=root/'runtime'
    with storage_lock(runtime):
        program=_python(runtime/'comfy-env')
        if not _imports(program,'torch, transformers, PIL, numpy',root):
            folder=runtime/'person-env'
            program=_python(folder)
            uv=_uv(root,cancel)
            if not _imports(program,'sys',root):
                _run([uv,'venv','--python','3.12','--managed-python','--allow-existing',folder],root,cancel,notify,'Preparing the video environment on this drive')
            if not _imports(program,'torch',root):
                _run([uv,'pip','install','--python',program,*_torch_index(),'torch==2.14.1','torchvision==0.29.1'],root,cancel,notify,'Installing the local GPU runtime')
        check=subprocess.run([str(program),'-c','import torch; print(int(torch.cuda.is_available()))'],env=environment(root),capture_output=True,text=True,timeout=60,creationflags=_NO_WINDOW)
        if check.returncode or check.stdout.strip()!='1':
            raise ValueError('CUDA is unavailable. The bundled videos and speech animation already run locally.')
        if not _imports(program,'diffusers, transformers, PIL, numpy',root):
            _run([_uv(root,cancel),'pip','install','--python',program,'diffusers==0.37.1','transformers==5.25.1','pillow','numpy','safetensors'],root,cancel,notify,'Installing local neural video support')
    directory=install_muse(root,cancel,notify)
    with storage_lock(state/'media'):
        file=state/'voice'/'engines.json'
        config=_read(file)
        config.update(person_video_models=str(directory),person_video_python=str(program))
        _save(file,config)
    return directory
