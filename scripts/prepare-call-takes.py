"""Cut short 25 fps gestures from the user's 1080p AI Person performances."""
import argparse
import json
from pathlib import Path
import subprocess


# Source stem, tracking key, first frame, exclusive end frame, crop width, gamma.
# Split the affirmative head movement from the thumbs-up that follows it.
TAKES = {
    'wave': ('friendly-wave', 'wave', 45, 151, 1080, 1.08),
    'nod': ('goodbye-see-you-soon', 'goodbye', 105, 165, 920, 1.08),
    'thumbs': ('agreeing-yes', 'nod', 115, 199, 1080, 1.09),
    'goodbye': ('goodbye-see-you-soon', 'goodbye', 23, 107, 1080, 1.08),
    'hello': ('saying-hello', 'hello', 31, 116, 1024, 1.08),
    'one': ('one-finger', 'one', 27, 179, 1080, 1.07),
    'shrug': ('mardy-nottingham', 'mardy', 51, 179, 1080, 1.08),
    'clarify': ('didnt-catch-that', 'clarify', 0, 81, 1080, 1.03),
    'happy': ('warm-happiness', 'happy', 42, 151, 784, 1.07),
    'sad': ('sad-closeup', 'sad', 30, 137, 1080, 1.06),
    'angry': ('angry-closeup', 'angry', 31, 146, 1080, 1.05),
    'mardy': ('mardy-nottingham', 'mardy', 0, 125, 1080, 1.08),
}


def prepare(source, dest, ffmpeg):
    cuts = dest / 'takes'
    cuts.mkdir(exist_ok=True)
    eyes = json.loads((dest/'eye-cues.json').read_bytes())
    mapped = {}
    for key, (stem, track, start, stop, width, gamma) in TAKES.items():
        x = (1920-width)//2
        path = source / (stem+'-16x9-1080p25.mp4')
        filters = (f'trim=start_frame={start}:end_frame={stop},setpts=PTS-STARTPTS,'
                   f'crop={width}:{width*3//4}:{x}:0,scale=1056:792:flags=lanczos,setsar=1,'
                   f'eq=gamma={gamma}:saturation=0.96')
        subprocess.run([ffmpeg, '-loglevel', 'error', '-threads', '2', '-y', '-i', str(path),
                        '-an', '-map_metadata', '-1', '-filter_threads', '2', '-vf', filters,
                        '-threads', '3', '-c:v', 'libx264', '-crf', '15', '-preset', 'fast',
                        '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(cuts/(key+'.mp4'))],
                       check=True)
        # Transform the existing 960x540 eye tracks with the same in/out points.
        scale = 1056/width
        mapped[key] = [[[round((2*u-x)*scale, 2), round(2*v*scale, 2),
                         round(2*r*scale, 2), round(2*h*scale, 2)]
                        for u, v, r, h in (row or [])] for row in eyes[track][start:stop]]
        print(key, stop-start, flush=True)
    (cuts/'eyes.json').write_text(json.dumps(mapped, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--dest', type=Path, default=Path(__file__).resolve().parents[1]/'assets'/'zero-video')
    args = parser.parse_args()
    prepare(args.source, args.dest, args.ffmpeg)
