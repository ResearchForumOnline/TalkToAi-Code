"""Build short, headroom-matched reactions from the 1080p Zero performances.

This is an offline production tool. The desktop player needs only Qt. Provide
the source files, MediaPipe face_landmarker.task and FFmpeg, as for the other
performance assets. Reuse tracking with --cache for fast editing.
"""
import argparse
import json
from pathlib import Path
import subprocess

import cv2 as cv
import numpy as np

# in, out, centre, camera width, gamma. Trim walks up to the camera and
# unrelated speech. Preserve source cadence within each shot.
SHOTS = {
    'acknowledge': ('agreeing-yes', 69, 121, 952, 891, 1.03),
    'curious': ('didnt-catch-that', 49, 101, 879, 1440, 1.00),
    'angry': ('angry-closeup', 37, 119, 968, 1240, 1.06),
    'sad': ('sad-closeup', 30, 108, 1015, 1280, 1.06),
    'mardy': ('mardy-nottingham', 11, 95, 947, 1320, 1.12),
    'reflect': ('thinking-it-over', 61, 132, 827, 1100, 1.08),
    'bright': ('saying-hello', 175, 221, 928, 877, 1.05),
    'attentive': ('listening-call', 183, 246, 974, 1064, 1.10),
    'consider': ('mardy-nottingham', 198, 249, 971, 1270, 1.12),
}
POINTS = [33,263,61,291,13,14,159,145,386,374,152,1,10,234,454,468,473,0,17,4,50,280,46,276]


def landmarks(source, weights, cache):
    import mediapipe as mp
    name = cache / (source.name.split('-16x')[0] + '.npy')
    if name.exists():
        return np.load(name, allow_pickle=False)
    video = cv.VideoCapture(str(source))
    w,h = int(video.get(3)),int(video.get(4))
    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(weights)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO, num_faces=1,
        min_face_detection_confidence=.32, min_tracking_confidence=.36)
    rows = []
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as tracker:
        for i in range(int(video.get(7))):
            ok, frame = video.read()
            if not ok:
                raise RuntimeError('Incomplete video')
            rgb = cv.cvtColor(cv.resize(frame,(840,round(840*h/w)),interpolation=cv.INTER_AREA),cv.COLOR_BGR2RGB)
            faces = tracker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb),round(i*1000/video.get(5))).face_landmarks
            rows.append([(faces[0][j].x*w, faces[0][j].y*h, faces[0][j].z*w) for j in POINTS]
                        if faces else np.full((len(POINTS),3),np.nan))
    video.release()
    np.save(name, np.asarray(rows,dtype='f'))
    return np.load(name,allow_pickle=False)


def eyes(points, scale, dx=0, dy=0):
    if not np.isfinite(points).all():
        return []
    width = np.linalg.norm(points[1,:2]-points[0,:2])
    result = []
    for pupil, lid in ((15,6),(16,8)):
        x,y = points[pupil,:2]
        opening = (points[lid+1,1]-points[lid,1])
        if opening < width*.038:
            return []
        result.append([round(float(v*scale),1) for v in (x-dx, y-dy, width*.061, min(width*.060,opening*.42))])
    return result


def produce(options):
    root = options.target
    root.mkdir(parents=True, exist_ok=True)
    options.cache.mkdir(parents=True, exist_ok=True)
    tracks = {}
    for key,(stem,first,last,centre,width,gamma) in SHOTS.items():
        path = options.source / (stem+'-16x9-1080p25.mp4')
        face = landmarks(path,options.weights,options.cache)[first:last]
        if len(face)!=last-first:
            raise ValueError(stem)
        x = int(centre-width/2)//2*2
        width = round(width/8)*8
        height = width*3//4
        y = max(0,min(1080-height, int(np.nanmedian(face[:,0:2,1]) - height*.352)//2*2))
        tracks[key] = [eyes(row,1056/width,x,y) for row in face]
        vf = (f'trim=start_frame={first}:end_frame={last},setpts=PTS-STARTPTS,'
              f'crop={width}:{height}:{x}:{y},scale=1056:792:flags=lanczos,'
              f'eq=gamma={gamma}:saturation=0.94,setsar=1')
        subprocess.run([options.ffmpeg,'-loglevel','error','-y','-threads','2','-i',str(path),
                       '-map','0:v:0','-an','-map_metadata','-1','-filter_threads','2','-vf',vf,
                       '-c:v','libx264','-threads','2','-crf','18','-preset','fast','-pix_fmt','yuv420p',
                       '-movflags','+faststart',str(root/(key+'.mp4'))],check=True)
        print(key, len(face), flush=True)
    if options.renders:
        # These two 49-frame Wan takes use the same camera as the idle master.
        # Remove generation metadata. Present the small blink at video cadence.
        for key in ('focus','glance'):
            source = options.renders/(key+'_00001_.mp4')
            face = landmarks(source,options.weights,options.cache)
            if len(face) != 49:
                raise ValueError(key)
            tracks[key] = [eyes(row,1) for row in face]
            subprocess.run([options.ffmpeg,'-loglevel','error','-y','-i',str(source),
                            '-map','0:v:0','-map_metadata','-1','-an',
                            '-vf','settb=1/25,setpts=N,setsar=1','-r','25','-frames:v','49','-threads','2',
                            '-c:v','libx264','-crf','15','-pix_fmt','yuv420p',
                            '-movflags','+faststart',str(root/(key+'.mp4'))],check=True)
    (root/'eyes.json').write_text(json.dumps(tracks,separators=(',',':')),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--target',type=Path,default=Path(__file__).resolve().parents[1]/'assets/zero-video/reactions')
    parser.add_argument('--weights',type=Path,required=True)
    parser.add_argument('--ffmpeg',default='ffmpeg')
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--renders',type=Path)
    produce(parser.parse_args())
