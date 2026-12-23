"""Drive the filmed actor's face from the current reply's audio clock."""
from dataclasses import dataclass, replace
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import math
from pathlib import Path

from PySide6.QtGui import QImage, QPainter
from speech_motion import movement
from speech_surface import SpeechSurface, jaw_path


@lru_cache(maxsize=1)
def _decoder():
    # One CPU worker for the entire app. No QObject or QWidget crosses threads.
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix='Zero portrait')


def articulation(track):
    """Look ahead one 40 ms tick. Silence and stop consonants close the lips."""
    poses = []
    last = 0.
    for i, (shape, level) in enumerate(track.frames):
        energy = track.envelope[i] if track.envelope else level
        after = track.frames[i+1][1] if i+1 < len(track.frames) else 0.
        value = .63*energy + .18*after + .19*last
        last = energy
        if energy < .05 or (shape == 'rest' and energy < .72):
            pose = 0
        elif value < .25:
            pose = 1
        elif shape == 'round':
            pose = 4
        elif shape == 'teeth':
            pose = 5
        else:
            pose = 3 if value >= (.78 if shape == 'wide' else .66) else 2 if value >= .4 else 1
        poses.append(pose)
    return bytes(poses)


class PortraitTrack:
    """Immutable photographic frames. No file opens or GPU transfers per paint."""
    def __init__(self, folder, offsets):
        self.video = (folder/'portrait.frames').read_bytes()
        if len(self.video) != offsets[-1]:
            raise ValueError('Incomplete camera footage')
        self.offsets = offsets
        self.surface = None
        try:
            self.surface = SpeechSurface(folder, self.video, offsets)
            _decoder().submit(self.surface.prepare)
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError):
            pass  # Legacy bundles and source builds without the native library.
        self.positions = ()
        self.lips = b''
        try:
            index = json.loads((folder/'articulation.json').read_bytes())
            rows = index['frames']
            data = (folder/'articulation.frames').read_bytes()
            if (index['poses'] == ['closed','soft','normal','open','round','teeth']
                    and len(rows) == len(offsets)-1 and rows[0][2] == 0 and rows[-1][-1] == len(data)
                    and all(len(row) == 9 and all(type(x) is int for x in row)
                            and 0 <= row[0] <= 904 and 0 <= row[1] <= 696
                            and all(0 <= a < b <= len(data) for a,b in zip(row[2:],row[3:]))
                            for row in rows)):
                self.positions, self.lips = rows, data
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass  # Older bundles still have the original unmodified video.

    def read(self, frame, pose):
        a,b = self.offsets[frame:frame+2]
        picture = QImage.fromData(self.video[a:b], 'JPEG')
        if self.positions and pose is not None and not picture.isNull():
            row = self.positions[frame]
            a,b = row[2+pose:4+pose]
            tile = QImage.fromData(self.lips[a:b], 'JPEG')
            if tile.width()==152 and tile.height()==96:
                painter = QPainter(picture)
                painter.drawImage(row[0],row[1],tile)
                painter.end()
        return picture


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
        return replace(track, film_plan=plan_frames(track, openness, fps),
                       motion=track.motion or movement(track))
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
        self.camera=None
        self.articulate=True
        self.offset_ms=0
        self.motion=()
        self.jaw=()
        self.poses=b''
        self.ahead={}
        self.first_frame=0
        self.last_frame=None
        self.last_phase=None
        self.take=0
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
                self.camera = PortraitTrack(folder, close)
        except (OSError, TypeError, KeyError, ValueError):
            pass

    def playback(self, track, now, *, live=False):
        self.clear_queue()
        self.poses = articulation(track) if track and self.camera and self.camera.positions else b''
        self.motion = (track.motion or movement(track)) if (
            track and self.camera and self.camera.surface and (track.motion or self.portrait or live)) else ()
        self.interval = track.interval if track else .04
        if self.motion:
            # Keep the camera alive when the next phrase is still buffering.
            # No extra audio or speech cues. Ease even a truncated vowel to
            # neutral instead of holding a last, sometimes wide-open mouth.
            last = self.motion[-1]
            rest = (1.,)+(0.,)*15
            steps = max(2,math.ceil(.16/self.interval))
            self.motion += tuple(tuple(a+(b-a)*i/steps for a,b in zip(last,rest))
                                 for i in range(1,steps))+(rest,)
        self.jaw = jaw_path(self.motion)
        if track is None:
            if self.path:
                self.stopped = now
            self.path = ()
        elif live:
            self.started = now
            self.path = ()
        elif self.openness:
            plan = track.film_plan or plan_frames(track, self.openness, self.fps)
            start = self.cursor if self.path or now - self.stopped < .45 else None
            self.path = plan.sequence(start) if plan else ()
            self.started = now
            if start is not None and self.last_phase is not None:
                self.first_frame = (self.last_phase+1) % (2*len(self.openness)-2)
            else:
                # Start on a front-facing pose, never in the middle of a blink.
                self.first_frame = (1,43,63,218)[self.take % 4] % len(self.openness)
                self.take += 1
            if self._tracked() and self.path:
                self._prefetch(0)

    def clear_queue(self):
        for work in self.ahead.values():
            work.cancel()
        self.ahead.clear()

    def _tracked(self):
        return bool(self.articulate and (self.motion or (self.portrait and self.poses)))

    def _position(self,tick):
        # Keep the head, eyes and camera on the recording's clock. Only
        # articulation moves when the viewer compensates for audio latency.
        # The endpoints of this take differ by over 50 pixels. Reflect the
        # camera at its quiet ends while speech continues forward in time.
        edge = len(self.openness)-1
        frame = edge-abs(edge-(self.first_frame+tick)%(2*edge))
        index = math.floor(((tick+.5)/self.fps + self.offset_ms*.001)/self.interval)
        pose = self.poses[index] if 0<=index<len(self.poses) else 0
        curve = (self.motion[index] if 0<=index<len(self.motion) else
                 (1.,)+(0.,)*15 if self.motion else ())
        jaw = self.jaw[index] if 0<=index<len(self.jaw) else 0.
        return frame,pose,curve,jaw,self.portrait

    def _read(self,frame,pose,curve,jaw,portrait):
        if curve:
            base = (self.camera.read(frame,None) if portrait else QImage.fromData(
                self.data[self.offsets[frame]:self.offsets[frame+1]], 'JPEG'))
            try:
                image = self.camera.surface.draw(base,frame,curve,jaw)
                if image is not None:
                    return image
            except (ValueError,TypeError,IndexError,OverflowError):
                pass
            if not portrait:
                return base
        return self.camera.read(frame,pose)

    def _length(self):
        return len(self.path)+(math.ceil(.72*self.fps) if self.path and self._tracked() else 0)

    def _prefetch(self, start):
        targets = range(start,min(self._length(),start+3))
        wanted = {self._position(t) for t in targets}
        for key in self.ahead.keys()-wanted:
            self.ahead.pop(key).cancel()
        for tick in targets:
            key = self._position(tick)
            if key not in self.ahead:
                self.ahead[key] = _decoder().submit(self._read,*key)

    def _tick(self, now):
        return min(self._length()-1,max(0,int((now-self.started)*self.fps)))

    def presented(self,now):
        return (self.path and self._tracked() and self.last_phase==self.first_frame+self._tick(now)
                and self.close_frame==self._position(self._tick(now)))

    def picture(self, now):
        if not self.path:
            return QImage()
        tick = self._tick(now)
        self.cursor = self.path[min(tick,len(self.path)-1)]
        n = len(self.openness)
        frame = self.cursor if self.cursor < n else 2 * n - 2 - self.cursor
        self.display_index=frame
        tracked = self._tracked()
        if self.camera and (self.portrait or tracked):
            key = self._position(tick) if tracked else (frame,None,(),0.,True)
            frame = key[0]
            if self.close_frame != key:
                work = self.ahead.get(key)
                if (work is not None and not work.done() and tick>0 and
                        self.close_frame and self.close_frame[-1]==self.portrait):
                    # Never jump to a future mouth pose then play backwards.
                    self.display_index = self.last_frame
                    return self.close_image
                # If the entire lookahead window was missed, resynchronise
                # directly with the audio rather than showing a stale frame.
                self.close_image = work.result() if work else self._read(*key)
                self.close_frame = key
                if tracked:
                    self._prefetch(tick+1)
            self.last_frame=self.display_index=frame
            self.last_phase = self.first_frame+tick if tracked else self.cursor
            if not self.close_image.isNull():
                return self.close_image
        if frame != self.frame:
            self.image = QImage.fromData(self.data[self.offsets[frame]:self.offsets[frame + 1]], 'JPEG')
            self.frame = frame
        return self.image
