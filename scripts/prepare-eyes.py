"""Rebuild optional video effect cues. Only the bundled silent clips are read.

Build environment: mediapipe 0.10.21 and opencv-python. No tracker, camera or
face detection runtime is used by the desktop app. Coordinates are video pixels.
"""
from math import hypot
from pathlib import Path
import json

import cv2
import mediapipe as mp


ROOT = Path(__file__).resolve().parents[1]/'assets'/'zero-video'


def measure(face, w, h, iris, a, b, top, bottom):
    def point(i):
        return (face[i].x*w, face[i].y*h)
    def distance(i,j):
        x,y = point(i)
        u,v = point(j)
        return hypot(x-u,y-v)
    x,y = point(iris)
    radius = distance(iris+1,iris+3)/2.
    opening = distance(top,bottom)
    width = distance(a,b)
    if (not .8 < radius < 32 or not 2.1*radius < width < 9*radius or
            opening < width*.115 or not 0 < x < w or not 0 < y < h):
        return None
    return [round(n,1) for n in (x,y,radius,min(radius,opening*.49))]


def cues(file):
    capture = cv2.VideoCapture(str(file))
    face_track = json.loads(file.with_suffix('.json').read_bytes())['frames'] if file.parent==ROOT else []
    values = []
    try:
        with mp.solutions.face_mesh.FaceMesh(max_num_faces=1,refine_landmarks=True,
                min_detection_confidence=.4,min_tracking_confidence=.55) as mesh:
            while True:
                ok,image = capture.read()
                if not ok:
                    break
                h,w = image.shape[:2]
                x0=y0=0
                if face_track and (matrix:=face_track[len(values)]):
                    a,b,x,c,d,y = matrix
                    cx,cy = round(a*128+b*83+x),round(c*128+d*83+y)
                    radius = int(max(50, 235*max(a,d)))
                    x0,y0 = max(0,cx-radius),max(0,cy-radius)
                    image=image[y0:cy+radius,x0:cx+radius]
                    h,w = image.shape[:2]
                result = mesh.process(cv2.cvtColor(image,cv2.COLOR_BGR2RGB))
                pair = None
                if result.multi_face_landmarks:
                    face = result.multi_face_landmarks[0].landmark
                    right = measure(face,w,h,468,33,133,159,145)
                    left = measure(face,w,h,473,362,263,386,374)
                    if right and left and 4*left[2] < left[0]-right[0] < 17*left[2]:
                        pair = [right,left]
                        for eye in pair:
                            eye[0]+=x0
                            eye[1]+=y0
                values.append(pair)
    finally:
        capture.release()
    if len(values)!=250:
        raise ValueError(f'Unexpected duration for {file.name}')
    return values


if __name__=='__main__':
    cv2.setNumThreads(1)
    data = {}
    for path in sorted(ROOT.rglob('*.mp4')):
        key=path.relative_to(ROOT).with_suffix('').as_posix()
        data[key] = cues(path)
        print(key,sum(bool(pair) for pair in data[key]),flush=True)
    (ROOT/'eye-cues.json').write_text(json.dumps(data,separators=(',',':')),encoding='utf-8')
