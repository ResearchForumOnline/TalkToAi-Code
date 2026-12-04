"""Match the pace of intact filmed frames to a local reply's actual audio clock."""
import json
import math
from pathlib import Path

from PySide6.QtGui import QImage


def frame_sequence(track, openness, fps, start=None):
    # Reflect at the ends of the footage so long replies don't jump across a cut.
    loop = list(range(len(openness))) + list(range(len(openness) - 2, 0, -1))
    cycle = len(loop)
    count = math.ceil(len(track.frames) * (track.interval * fps))
    if not count:
        return []
    widths = {'rest': 0., 'teeth': .4, 'wide': .65, 'round': .8, 'open': 1.}
    targets = []
    for tick in range(count):
        shape, level = track.pose(tick / fps)
        targets.append(widths.get(shape, .6) * level)

    def cost(position, tick, stride):
        lookahead = min(12, count - tick)
        error = 0.
        for offset in range(lookahead):
            idx = loop[(position + round(offset * stride / 4)) % cycle]
            error += (targets[tick + offset] - openness[idx]) ** 2
        return error / lookahead + .008 * abs(4 - stride)

    position = start if start is not None else min(range(len(openness)), key=lambda i: cost(i, 0, 4))
    path = []
    for tick in range(0, count, 4):
        # Within each four-frame interval progress by three, four or five source
        # frames. Even during a vowel change the actor's eyes and head keep moving.
        stride = min((4, 3, 5), key=lambda step: cost(position, tick, step))
        path.extend((position + round(i * stride / 4)) % cycle for i in range(min(4, count - tick)))
        position += stride
    return path


class RecordedSpeech:
    def __init__(self, folder):
        self.offsets = self.openness = self.path = ()
        self.data = b''
        self.fps = 25.
        self.image = QImage()
        self.frame = self.cursor = None
        self.stopped = -1.
        try:
            folder = Path(folder)
            meta = json.loads((folder/'speaking-frames.json').read_text(encoding='utf-8'))
            data = (folder/'speaking.frames').read_bytes()
            offsets, openness, fps = meta['offsets'], meta['openness'], float(meta['fps'])
            if (len(openness) < 2 or len(offsets) != len(openness) + 1 or offsets[0] != 0
                    or offsets[-1] != len(data) or not 1 <= fps <= 60
                    or not all(0 <= a < b for a, b in zip(offsets, offsets[1:]))
                    or not all(0 <= value <= 1 for value in openness)):
                return
            self.data, self.offsets, self.openness, self.fps = data, offsets, openness, fps
        except (OSError, TypeError, KeyError, ValueError):
            pass

    def playback(self, track, now):
        if track is None:
            if self.path:
                self.stopped = now
            self.path = ()
        elif self.openness:
            self.path = frame_sequence(track, self.openness, self.fps,
                                       self.cursor if now - self.stopped < .45 else None)
            self.started = now

    def picture(self, now):
        if not self.path:
            return QImage()
        tick = min(len(self.path) - 1, max(0, int((now - self.started) * self.fps)))
        self.cursor = self.path[tick]
        n = len(self.openness)
        frame = self.cursor if self.cursor < n else 2 * n - 2 - self.cursor
        if frame != self.frame:
            self.image = QImage.fromData(self.data[self.offsets[frame]:self.offsets[frame + 1]], 'JPEG')
            self.frame = frame
        return self.image
