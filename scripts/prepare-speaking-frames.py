"""Build the full-frame speaking loop and its lip-opening index from the actor's clip."""
import argparse
import json
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np


def prepare(clip, output):
    capture = cv2.VideoCapture(str(clip))
    fps = capture.get(cv2.CAP_PROP_FPS)
    offsets = [0]
    apertures = []
    try:
        with (output / 'speaking.frames').open('wb') as stream, mp.solutions.face_mesh.FaceMesh(max_num_faces=1) as mesh:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                result = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                gap = apertures[-1] if apertures else 0.
                if result.multi_face_landmarks:
                    face = result.multi_face_landmarks[0].landmark
                    def distance(i, j):
                        return np.hypot((face[i].x-face[j].x)*frame.shape[1], (face[i].y-face[j].y)*frame.shape[0])
                    gap = distance(13, 14) / max(1., distance(61, 291))
                apertures.append(gap)
                ok, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
                if not ok:
                    raise ValueError('Frame encoding failed')
                stream.write(jpeg.tobytes())
                offsets.append(stream.tell())
    finally:
        capture.release()
    if len(apertures) < 10:
        raise ValueError('Speaking performance is too short')
    low, high = np.percentile(apertures, [10, 95])
    openness = np.clip((np.array(apertures)-low)/max(.01, high-low), 0., 1.)
    data = dict(fps=fps, offsets=offsets, openness=openness.round(3).tolist())
    (output/'speaking-frames.json').write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clip', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    prepare(args.clip, args.output)
