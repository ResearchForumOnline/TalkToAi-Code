"""Prepare the in-app gesture performance from Zero's original 1080p25 wave.

Build tool only. Uses OpenCV and NumPy on supplied footage. Playback requires Qt.
The full original shoulder, sleeve and elbow performance are kept. We track the
wrist in a fixed performer-specific region, matte the open hand for the glove
and store the wrist, angle and size with each independently decodable frame.
"""
from pathlib import Path
import json
import sys

import cv2 as cv
import numpy as np


def prepare(source, target):
    cap = cv.VideoCapture(str(source))
    if not cap.isOpened() or cap.get(cv.CAP_PROP_FPS) != 25:
        raise ValueError('Use the original friendly-wave 1920×1080 at 25 fps')
    cap.set(cv.CAP_PROP_POS_FRAMES, 43)
    rows, data = [], bytearray()
    # Interpolate a few manual keys while the arm is foreshortened.
    turns = [(49, -11), (51, -2), (54, 12), (56, 18), (60, 4),
             (66, 15), (69, 7), (73, 14), (77, 6), (85, 14),
             (90, 10), (97, 14), (128, 14), (132, 21), (135, 38)]
    sizes = [(49, 1.18), (55, 1.36), (64, 1.46), (85, 1.68),
             (127, 1.68), (132, 1.52), (135, 1.26)]
    for frame_no in range(43, 136):
        ok, raw = cap.read()
        if not ok or raw.shape != (1080, 1920, 3):
            raise ValueError('Unexpected wave source at frame %d' % frame_no)
        take = raw[:900, 420:1500].copy()
        if frame_no == 43:
            # A clean background patch before Zero's hand enters the shot.
            clean = cv.GaussianBlur(cv.resize(take[:310, :418], (422, 900)), (55, 55), 0)
        if frame_no < 49:
            continue
        b, g, r = cv.split(take[:, :411].astype('int16'))
        mask = ((r > 67) & (r - g > 14) & (r - b > 14) & (g > 37)).astype('uint8')
        n, labels, stats, _ = cv.connectedComponentsWithStats(mask)
        if n < 2:
            raise ValueError('No wrist at %d' % frame_no)
        region = 1 + int(np.argmax(stats[1:, 4]))
        x, y, w, h, area = stats[region]
        if area < 8000:
            raise ValueError('Wrist tracking failed at %d' % frame_no)
        bottom = int(y + h)
        _, xs = np.where(labels[bottom - 32:bottom - 7] == region)
        wx, wy = float(np.median(xs)), bottom - 16
        wx, wy = {49:(155,571), 134:(85,665), 135:(62,752)}.get(frame_no, (wx,wy))
        angle = float(np.interp(frame_no, *zip(*turns)))
        scale = float(np.interp(frame_no, *zip(*sizes)))
        # Feather into the original negative space. Preserve the moving jacket.
        matte = np.zeros((900, 422), np.uint8)
        matte[:, :411] = (labels == region) * 255
        matte = cv.dilate(matte, cv.getStructuringElement(cv.MORPH_ELLIPSE,(19,19)))
        matte = cv.GaussianBlur(matte, (17,17), 0)[:, :, None] / 255.
        take[:, :422] = take[:, :422] * (1-matte) + clean * matte
        ok, jpg = cv.imencode('.jpg', take, [cv.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            raise ValueError('JPEG encoding failed')
        rows.append([len(data), len(jpg), round(wx,1), int(wy), round(angle,1), round(scale,3)])
        data.extend(jpg)
    cap.release()
    target.mkdir(exist_ok=True, parents=True)
    (target/'gesture.frames').write_bytes(data)
    (target/'gesture.json').write_text(json.dumps(rows, separators=(',',':'))+'\n', encoding='utf8')
    print(len(rows),'frames,',len(data),'bytes')


if __name__ == '__main__':
    cv.setNumThreads(1)
    prepare(Path(sys.argv[1]), Path(__file__).resolve().parents[1]/'assets'/'zero-video')
