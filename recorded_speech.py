"""Match the pace of intact filmed frames to a local reply's actual audio clock."""
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import math
from pathlib import Path

from PySide6.QtGui import QImage


@dataclass(frozen=True)
class FilmPlan:
    cycle: int
    start: int
    steps: tuple

    def sequence(self, start=None):
        position = self.start if start is None else start % self.cycle
        path = [position]
        held = False
        for row in self.steps:
            choice = row[position]
            step = (1 + (choice >> 2)) if held else (choice & 3)
            position = (position + step) % self.cycle
            path.append(position)
            held = step == 0
        return path


def plan_frames(track, openness, fps):
    if not track.frames or len(openness) < 2:
        return None
    # Reflect at the edge of the take. The actor can advance one or two
    # frames, or hold one frame once. Neither teleports nor long freezes fit.
    loop = tuple(openness) + tuple(openness[-2:0:-1])
    cycle = len(loop)
    count = math.ceil(len(track.frames) * (track.interval * fps))
    widths = {'rest': .73, 'teeth': .69, 'wide': .94, 'round': .88, 'open': 1.}
    targets = []
    for tick in range(count):
        index = min(len(track.frames)-1, int((tick+.5)/(fps*track.interval)))
        shape, level = track.frames[index]
        energy = track.envelope[index] if track.envelope else level
        targets.append(energy * widths.get(shape, .9))

    # Work backwards through the actual phrase. Keep both the best next step
    # and the best moving step, for use if the previous frame already held.
    free = locked = [(value-targets[-1])**2 for value in loop]
    rows = []
    for target in reversed(targets[:-1]):
        wrap = free + free[:2]
        next_free = []
        next_locked = []
        row = bytearray(cycle)
        for pos, value in enumerate(loop):
            step, moving_cost = 1, wrap[pos+1]
            if wrap[pos+2]+.055 < moving_cost:
                step, moving_cost = 2, wrap[pos+2]+.055
            hold_cost = locked[pos]+.055
            hold = hold_cost < moving_cost
            error = (value-target)**2
            next_locked.append(error+moving_cost)
            next_free.append(error+(hold_cost if hold else moving_cost))
            row[pos] = (0 if hold else step) | ((step-1) << 2)
        free, locked = next_free, next_locked
        rows.append(bytes(row))
    start = min(range(cycle), key=free.__getitem__)
    return FilmPlan(cycle, start, tuple(reversed(rows)))


@lru_cache(maxsize=1)
def _bundled_index():
    meta = json.loads((Path(__file__).parent/'assets/zero-avatar/speaking-frames.json').read_text(encoding='utf-8'))
    return meta['openness'], float(meta['fps'])


def prepare_film_track(track):
    # Called on the voice worker before it tells the GUI the audio is ready.
    try:
        openness, fps = _bundled_index()
        return replace(track, film_plan=plan_frames(track, openness, fps))
    except (OSError, ValueError, TypeError, KeyError):
        return track


class RecordedSpeech:
    def __init__(self, folder):
        self.offsets = self.openness = self.path = ()
        self.data = b''
        self.fps = 25.
        self.image = QImage()
        self.frame = self.cursor = None
        self.stopped = -1.
        self.portrait=False
        self.close_offsets=()
        self.close_path=None
        self.close_image=QImage()
        self.close_frame=None
        self.display_index=None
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
            camera = folder/'portrait.frames'
            close = json.loads((folder/'portrait-index.json').read_bytes())['offsets']
            if (len(close) == len(offsets) and close[0] == 0 and close[-1] == camera.stat().st_size
                    and all(type(a) is int and 0 < b-a < 1024*1024 for a,b in zip(close,close[1:]))):
                self.close_path, self.close_offsets = camera, close
        except (OSError, TypeError, KeyError, ValueError):
            pass

    def playback(self, track, now):
        if track is None:
            if self.path:
                self.stopped = now
            self.path = ()
        elif self.openness:
            plan = track.film_plan or plan_frames(track, self.openness, self.fps)
            start = self.cursor if self.path or now - self.stopped < .45 else None
            self.path = plan.sequence(start) if plan else ()
            self.started = now

    def picture(self, now):
        if not self.path:
            return QImage()
        tick = min(len(self.path) - 1, max(0, int((now - self.started) * self.fps)))
        self.cursor = self.path[tick]
        n = len(self.openness)
        frame = self.cursor if self.cursor < n else 2 * n - 2 - self.cursor
        self.display_index=frame
        if self.portrait and self.close_path:
            if self.close_frame != frame:
                # Read just one frame. Keep the additional HD footage off the heap.
                try:
                    start,end = self.close_offsets[frame:frame+2]
                    with self.close_path.open('rb') as handle:
                        handle.seek(start)
                        self.close_image = QImage.fromData(handle.read(end-start),'JPEG')
                    self.close_frame = frame
                except OSError:
                    self.close_path=None
                    self.close_image=QImage()
            if not self.close_image.isNull():
                return self.close_image
        if frame != self.frame:
            self.image = QImage.fromData(self.data[self.offsets[frame]:self.offsets[frame + 1]], 'JPEG')
            self.frame = frame
        return self.image
