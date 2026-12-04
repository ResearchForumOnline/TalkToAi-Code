"""Index a recorded speaking performance into mouth poses for the CPU call renderer."""
import argparse
import json
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from PIL import Image


RIM = [61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91]
TILE_W, TILE_H, COLUMNS = 80, 48, 12


def landmarks(frame, mesh):
    h, w = frame.shape[:2]
    face = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).multi_face_landmarks
    if not face:
        return None
    points = np.float32([(p.x*w, p.y*h) for p in face[0].landmark])
    return points


def prepare(clip, folder):
    cap = cv2.VideoCapture(str(clip))
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames, faces = [], []
    with mp.solutions.face_mesh.FaceMesh(max_num_faces=1, refine_landmarks=True) as mesh:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frames.append(frame)
            faces.append(landmarks(frame, mesh))
    cap.release()
    valid = [i for i, face in enumerate(faces) if face is not None]
    if len(valid) < 10:
        raise ValueError('Not enough visible mouth positions in the performance')
    def gap(i):
        p = faces[i]
        return np.linalg.norm(p[13]-p[14])/max(1, np.linalg.norm(p[61]-p[291]))
    openings = np.array([gap(i) for i in valid])
    targets = np.quantile(openings, [.08, .52, .94])
    # Each column depicts a single source frame in three degrees of openness.
    atlas = Image.new('RGBA', (COLUMNS*TILE_W, ((len(frames)+COLUMNS-1)//COLUMNS)*TILE_H*3))
    boxes = []
    for i, p in enumerate(faces):
        if p is None:
            boxes.append(None)
            continue
        x,y,w,h = cv2.boundingRect(p[RIM])
        margin = max(3, round(w*.14))
        x, y = max(0,x-margin), max(0,y-margin)
        w, h = min(frames[i].shape[1]-x,w+2*margin), min(frames[i].shape[0]-y,h+2*margin)
        boxes.append([x,y,w,h])
        for pose,target in enumerate(targets):
            # Adjacent poses share the same lighting, head angle and lip colour.
            score = abs(openings-target) + np.minimum(abs(np.array(valid)-i),80)*.00065
            ref = valid[int(np.argmin(score))]
            src = faces[ref]
            # Keep the real corners anchored; the nose fixes rotation and scale.
            matrix = cv2.getAffineTransform(src[[61,291,2]],p[[61,291,2]]-np.float32([x,y]))
            patch = cv2.warpAffine(frames[ref],matrix,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
            outline = cv2.transform(src[RIM][None],matrix)[0]
            hull = cv2.convexHull(np.vstack([outline,p[RIM]-np.float32([x,y])]).astype(np.int32))
            alpha = np.zeros((h,w),np.uint8)
            cv2.fillConvexPoly(alpha,hull,255,lineType=cv2.LINE_AA)
            alpha = cv2.GaussianBlur(alpha,(0,0),max(.8,w*.022))
            rgba = cv2.cvtColor(patch,cv2.COLOR_BGR2RGBA)
            rgba[:,:,3] = alpha
            tile = Image.fromarray(rgba).resize((TILE_W,TILE_H), Image.Resampling.LANCZOS)
            atlas.paste(tile,((i%COLUMNS)*TILE_W,(3*(i//COLUMNS)+pose)*TILE_H))
    atlas.save(folder/'speaking-mouths.webp',quality=95,method=5)
    (folder/'speaking-mouths.json').write_text(json.dumps(dict(fps=fps,tile=[TILE_W,TILE_H],columns=COLUMNS,boxes=boxes),separators=(',',':')),encoding='utf-8')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clip',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    prepare(args.clip,args.folder)
