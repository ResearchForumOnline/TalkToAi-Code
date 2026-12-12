"""Build the optional close camera from the original 1080p25 performance masters.

Pass the folder containing the licensed source clips and an FFmpeg executable.
No generated faces or interpolated poses. Keep the original frame numbers so
the recorded speech planner and the wide camera share one audio clock.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile


CAMERAS = {
    'idle': ('listening-call', 1064, 428, 'eq=gamma=1.10:saturation=0.96'),
    'thinking': ('thinking-it-over', 1064, 428, 'eq=gamma=1.06:saturation=0.96'),
    'hello': ('saying-hello', 896, 512, 'eq=gamma=1.08:saturation=0.96'),
    'speaking': ('explaining-talking', 1304, 316, 'eq=gamma=0.90:saturation=0.87'),
}


def prepare(source, assets, ffmpeg):
    clips = assets/'zero-video'/'portrait'
    clips.mkdir(parents=True,exist_ok=True)
    art = assets/'zero-avatar'
    count = len(json.loads((art/'speaking-frames.json').read_bytes())['openness'])
    with tempfile.TemporaryDirectory() as work:
        for key,(stem,width,x,colour) in CAMERAS.items():
            path = source/(stem+'-16x9-1080p25.mp4')
            framing = (f'crop={width}:{width*3//4}:{x}:0,scale=1056:792:flags=lanczos,'
                       f'setsar=1,fps=25,{colour}')
            args=[ffmpeg,'-loglevel','error','-y','-threads','2','-i',str(path),
                  '-map','0:v:0','-an','-map_metadata','-1','-filter_threads','2','-vf',framing]
            subprocess.run(args+['-c:v','libx264','-threads','2','-crf','17','-preset','fast',
                                 '-pix_fmt','yuv420p','-movflags','+faststart',str(clips/(key+'.mp4'))],check=True)
            print(key,flush=True)
            if key != 'speaking':
                continue
            subprocess.run(args+['-threads','2','-q:v','3',str(Path(work)/'%04d.jpg')], check=True)
            files = sorted(Path(work).glob('*.jpg'))
            if len(files) != count:
                raise ValueError('Speech master does not match the audio timing index.')
            offsets = [0]
            with (art/'portrait.frames').open('wb') as bundle:
                for file in files:
                    bundle.write(file.read_bytes())
                    offsets.append(bundle.tell())
            (art/'portrait-index.json').write_text(json.dumps(dict(offsets=offsets)),encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--assets', type=Path, default=Path(__file__).resolve().parents[1]/'assets')
    options=parser.parse_args()
    prepare(options.source,options.assets,options.ffmpeg)
