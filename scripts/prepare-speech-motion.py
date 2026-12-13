"""Bake alternate lip positions from the same speaker into the portrait camera.

Run after prepare-call-shots.py with its cached explaining-talking landmarks.
OpenCV is a build dependency only. Each patch contains both the lip texture
and the surrounding skin of its destination frame, so no external face
model, online service or GPU is required at playback.
"""
import argparse
import json
from pathlib import Path
from runpy import run_path

import cv2 as cv
import numpy as np

WIDTH, HEIGHT = 152, 96
POSES = ('closed', 'soft', 'normal', 'open', 'round', 'teeth')


def prepare(opt):
    tool = run_path(str(Path(__file__).with_name('prepare-call-shots.py')))
    marks = tool['landmarks'](opt.source/'explaining-talking-16x9-1080p25.mp4',opt.weights,opt.cache)
    # The portrait master has a fixed 1304 x 978 field of view.
    marks = (marks[:,:,:2]-[316,0])*(1056/1304)
    if marks.shape != (250,24,2) or not np.isfinite(marks).all():
        raise ValueError('Need a complete set of speaking tracks')
    mid = (marks[:,2]+marks[:,3])*.5
    axis = marks[:,3]-marks[:,2]
    roll = np.arctan2(axis[:,1],axis[:,0])
    span = np.linalg.norm(axis,axis=1)
    face = np.linalg.norm(marks[:,0]-marks[:,1],axis=1)
    yaw = (marks[:,11,0]-(marks[:,0,0]+marks[:,1,0])*.5)/face
    height = (marks[:,5,1]-marks[:,4,1])/face
    pitch = (marks[:,11,1]-(marks[:,0,1]+marks[:,1,1])*.5)/face
    # The top lip stays close to the fixed point below the nose. Use
    # the centre line to keep asymmetric vowels from moving the patch.
    mid[:,1] = .55*mid[:,1]+.45*marks[:,4,1]
    y,x = np.mgrid[:HEIGHT,:WIDTH].astype('f')
    r = ((x-WIDTH/2)/(.485*WIDTH))**2+((y-HEIGHT/2-2)/(.495*HEIGHT))**2
    alpha = np.clip((1-r)/.51,0,1)[:,:,None]
    alpha *= alpha*(3-2*alpha)
    ring = ((r>.71) & (r<.97)).astype('f')
    ring /= ring.sum()
    # Keep the video in its original forward order. A small reusable bank for
    # every camera pose supplies mouth closures and vowels at audio time.
    offsets = json.loads((opt.assets/'portrait-index.json').read_bytes())['offsets']
    data = (opt.assets/'portrait.frames').read_bytes()
    patches, origins = [],[]
    for i,(a,b) in enumerate(zip(offsets,offsets[1:])):
        img = cv.imdecode(np.frombuffer(data[a:b],np.uint8),cv.IMREAD_COLOR)
        left, top = np.round(mid[i]-[WIDTH/2, HEIGHT/2-4]).astype(int)
        patches.append(img[top:top+HEIGHT,left:left+WIDTH].copy())
        origins.append((int(left),int(top)))
    packed = bytearray()
    index = []
    for i,target in enumerate(patches):
        ids = []
        angle = abs(roll[i]-roll)
        similarity = 2.0*abs(yaw-yaw[i])+abs(pitch-pitch[i])+.17*angle
        for opening, width in ((0,.56),(.025,.55),(.059,.56),(.095,.56),(.056,.505),(.035,.59)):
            cost = (similarity + 11*abs(height-opening) +
                    (4.6 if width==.505 else 1.6)*abs(span/face-width))
            if opening==0:
                cost[height>.006]+=10.
            ids.append(int(np.argmin(cost)))
        row = [*origins[i],len(packed)]
        for j in ids:
            centre = tuple(mid[j]-origins[j])
            ratio = np.clip(face[i]/face[j],.94,1.06)
            matrix = cv.getRotationMatrix2D(centre,float(np.degrees(roll[j]-roll[i])),float(ratio))
            matrix[:,2] += mid[i]-origins[i]-centre
            aligned = cv.warpAffine(patches[j],matrix,(WIDTH,HEIGHT),flags=cv.INTER_CUBIC,borderMode=cv.BORDER_REFLECT)
            diff = target.astype('f')-aligned
            # Separate warm and cool spill light around the actor's mouth.
            correction = cv.resize(cv.resize(diff,(4,2),interpolation=cv.INTER_AREA),
                                   (WIDTH,HEIGHT),interpolation=cv.INTER_LINEAR)
            mean = np.sum(diff*ring[:,:,None],axis=(0,1))
            patch = target + (aligned+.6*mean+.4*correction-target)*alpha
            ok,jpg = cv.imencode('.jpg',np.clip(patch,0,255).astype(np.uint8),[cv.IMWRITE_JPEG_QUALITY,95])
            if not ok:
                raise RuntimeError('Cannot encode lip position')
            packed.extend(jpg.tobytes())
            row.append(len(packed))
        index.append(row)
    (opt.assets/'articulation.frames').write_bytes(packed)
    (opt.assets/'articulation.json').write_text(json.dumps(dict(poses=POSES,frames=index),
                                                            separators=(',',':')),encoding='utf-8')
    print(len(index),len(packed))


if __name__=='__main__':
    cv.setNumThreads(1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--assets',type=Path,default=Path(__file__).resolve().parents[1]/'assets/zero-avatar')
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--weights',type=Path,required=True)
    prepare(parser.parse_args())
