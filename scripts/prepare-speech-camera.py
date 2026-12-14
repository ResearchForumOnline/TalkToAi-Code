"""Extract the head camera and jaw track from Zero's existing full-resolution portrait.

Production only. Pass MediaPipe's face_landmarker.task. No tracking model,
retraining, network or camera capture is required to run the desktop app.
"""
import argparse
import json
from pathlib import Path

import cv2 as cv
import mediapipe as mp
import numpy as np


def track(folder, weights):
    offsets=json.loads((folder/'portrait-index.json').read_bytes())['offsets']
    data=(folder/'portrait.frames').read_bytes()
    options=mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(weights)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO, num_faces=1,
        output_face_blendshapes=True, output_facial_transformation_matrixes=True)
    marks,poses=[],[]
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as model:
        for i,(a,b) in enumerate(zip(offsets,offsets[1:])):
            frame=cv.imdecode(np.frombuffer(data[a:b],np.uint8),1)
            rgb=cv.cvtColor(frame,cv.COLOR_BGR2RGB)
            result=model.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb),i*40)
            if not result.face_landmarks:
                raise ValueError(f'Missing head pose at frame {i}')
            marks.append([[j.x*1056,j.y*792,j.z*1056] for j in result.face_landmarks[0]])
            poses.append(result.facial_transformation_matrixes[0])
    return np.asarray(marks,dtype='f'),np.asarray(poses,dtype='f')


def cameras(points,poses):
    # A fixed reference distance across the outer eye corners keeps the
    # speaking surface attached to the skull, independent of the old lips.
    basis=np.diag([1.,-1.,-1.])
    rotations=basis @ poses[:,:3,:3] @ basis
    scale=np.linalg.norm(points[:,33]-points[:,263],axis=1)/160.
    head=(points-points[:,2:3]) @ rotations / scale[:,None,None]
    gap=(head[:,14,1]-head[:,13,1]).clip(0,25)
    chin=(head[:,152,1]-128).clip(-3,21)
    jaw=np.clip(.6*gap+.4*chin,0,20)
    origins=points[:,2,:2]
    projection=rotations[:,:2]*scale[:,None,None]
    rows=np.column_stack((origins,projection.reshape(-1,6),jaw))
    if rows.shape!=(250,9) or not np.isfinite(rows).all():
        raise ValueError('Expected 250 tracked frames')
    return rows.round(5).tolist()


if __name__=='__main__':
    cv.setNumThreads(1)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('weights',type=Path)
    parser.add_argument('--assets',type=Path,default=Path(__file__).resolve().parents[1]/'assets/zero-avatar')
    opt=parser.parse_args()
    rows=cameras(*track(opt.assets,opt.weights))
    (opt.assets/'speech-camera.json').write_text(json.dumps(rows,separators=(',',':'))+'\n',encoding='utf-8')
