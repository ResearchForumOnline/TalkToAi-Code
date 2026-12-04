"""Prepare user-supplied performance video and track the actor's face for live lip sync.

Development/import utility. Uses FFmpeg, OpenCV and MediaPipe. Ordinary playback uses Qt.
"""
import argparse
import json
from pathlib import Path
import subprocess

import cv2
import mediapipe as mp
import numpy as np
from PIL import Image


def prepare(input_file, title, output, tracker, ffmpeg):
    output.mkdir(parents=True, exist_ok=True)
    target = output/(title+'.mp4')
    subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-y','-i',str(input_file),'-map','0:v:0','-an',
                    '-vf','scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:(ow-iw)/2:(oh-ih)/2,fps=25',
                    '-c:v','libx264','-threads','2','-preset','fast','-crf','19','-pix_fmt','yuv420p','-movflags','+faststart',str(target)],check=True)
    cap = cv2.VideoCapture(str(target))
    fps = cap.get(cv2.CAP_PROP_FPS)
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    keys = sorted({min(count-1,round((i+.5)*count/8)) for i in range(8)})
    base = np.float32([[50,80],[206,80],[128,249]])
    opts = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=tracker.read_bytes()),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,num_faces=1,min_face_detection_confidence=.45)
    close = mp.tasks.vision.FaceLandmarkerOptions(base_options=opts.base_options,num_faces=1,min_face_detection_confidence=.4)
    poses, refs, last = [], [], None
    with mp.tasks.vision.FaceLandmarker.create_from_options(opts) as model, mp.tasks.vision.FaceLandmarker.create_from_options(close) as detail:
        for i in range(count):
            ok, raw = cap.read()
            if not ok:
                raise RuntimeError(f'Incomplete video at frame {i}')
            rgb = cv2.cvtColor(raw,cv2.COLOR_BGR2RGB)
            h, w = rgb.shape[:2]
            sample = cv2.resize(rgb,(min(w,720),round(h*min(w,720)/w)),interpolation=cv2.INTER_AREA)
            result = model.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=sample),round(i*1000/fps))
            ox = oy = 0
            fw, fh = w, h
            if not result.face_landmarks:
                for fraction in (.46,.29):
                    fw, fh = round(w*fraction),round(h*min(.8,fraction*1.35))
                    ox = (w-fw)//2
                    roi = np.ascontiguousarray(rgb[:fh,ox:ox+fw])
                    result = detail.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=roi))
                    if result.face_landmarks:
                        break
            if result.face_landmarks:
                pts=result.face_landmarks[0]
                world = np.float32([(ox+pts[k].x*fw,oy+pts[k].y*fh) for k in (33,263,152)])
                matrix = cv2.getAffineTransform(base,world)
                # Preserve fast intentional motion, damp the small detector jitter at rest.
                if last is not None and np.max(abs(last[:,2]-matrix[:,2]))<3:
                    matrix = .65*matrix+.35*last
                last = matrix
                poses.append([round(float(v),5) for v in matrix.flat])
            else:
                poses.append(None)
            if i in keys and last is not None:
                face = cv2.warpAffine(rgb,last,(256,256),flags=cv2.WARP_INVERSE_MAP|cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
                refs.append((i,face))
            if i==0:
                Image.fromarray(rgb).save(output/(title+'-poster.jpg'),quality=89)
    cap.release()
    if not refs:
        raise ValueError('No face could be tracked in this clip.')
    Image.fromarray(np.concatenate([image for _,image in refs],axis=1)).save(output/(title+'-faces.jpg'),quality=96)
    (output/(title+'.json')).write_text(json.dumps({'fps':fps,'size':[w,h],'keys':[i for i,_ in refs],
                                                    'frames':poses},separators=(',',':')))
    print(title,count,'tracked',sum(p is not None for p in poses),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('title')
    parser.add_argument('output',type=Path)
    parser.add_argument('tracker',type=Path)
    parser.add_argument('--ffmpeg',default='ffmpeg')
    args=parser.parse_args()
    prepare(args.input,args.title,args.output,args.tracker,args.ffmpeg)
