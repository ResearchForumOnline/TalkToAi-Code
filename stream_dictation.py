"""Warm on-device streaming recognition. Fall back to a full utterance if unavailable."""
import base64
import json
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from voice_engines import settings


class StreamDictation(QObject):
    partial = Signal(int, str)
    complete = Signal(int, str, float)
    lateFinal = Signal(int, str, float)
    stopCue = Signal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.errorOccurred.connect(self._failed)
        self.process.finished.connect(self._failed)
        self.sequence = None
        self._dropped = None
        self._broken_pipe = False
        self._late_sequence = None
        self.cue_enabled = False
        self.buffer = bytearray()
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._deadline_elapsed)
        self._submitted = self._progress = None
        self._extended = False

    @classmethod
    def open(cls, state, parent):
        config = settings(state)
        python, model = config.get('stream_python'), config.get('stream_model')
        whisper = config.get('whisper_model')
        if whisper and '.en' not in Path(whisper).name.lower():
            return None
        if not python or not model or not Path(python).is_file() or not (Path(model)/'am'/'final.mdl').is_file():
            return None
        controller = cls(parent)
        script = Path(__file__).resolve().parent/'scripts'/'media-voice-worker.py'
        controller.process.start(python, ['-u',str(script),'listen',model])
        return controller

    def write(self, packet):
        if self._broken_pipe:
            return False
        line = (json.dumps(packet,separators=(',',':'))+'\n').encode()
        count = self.process.write(line)
        if 0 < count < len(line):
            # A new JSON object would be appended to an incomplete line.
            # Use full recordings until the next worker starts.
            self._broken_pipe = True
        return count == len(line)

    def _drop(self, sequence):
        # Never let the tail of a damaged turn restart as a new question.
        self.reset()
        self._dropped = sequence

    def audio(self, sequence, block, rate, channels, fmt):
        if sequence is None or sequence == self._dropped or self._broken_pipe:
            return
        if sequence == self.sequence and self._submitted is not None:
            return
        if self.process.state()==QProcess.NotRunning or self.process.bytesToWrite()>2*1024*1024:
            return self._drop(sequence)
        if sequence!=self.sequence:
            self.reset()
            self.sequence = sequence
            if not self.write(dict(start=sequence,rate=rate,channels=channels,format=fmt,cue=self.cue_enabled)):
                return self._drop(sequence)
        if not self.write(dict(id=sequence,pcm=base64.b64encode(block).decode('ascii'))):
            self._drop(sequence)

    def finish(self, sequence):
        if sequence is None or sequence!=self.sequence or self.process.state()==QProcess.NotRunning:
            return False
        if self._submitted is not None:
            return True
        if not self.write(dict(end=sequence)):
            self.reset()
            return False
        self._submitted = time.monotonic()
        self.deadline.start(2400)
        return True

    def _deadline_elapsed(self):
        sequence = self.sequence
        if sequence is None or self._submitted is None:
            return
        # A final can already be in Qt's buffer when the timer wins the
        # event-loop race. Give that final precedence over a second decoder.
        if self.process.bytesAvailable():
            self._read()
            if self.sequence != sequence or self._submitted is None:
                return
        # A busy recognizer can still be decoding queued audio at 2.4 s.
        # Grant one short extension only for recent, matching speech after
        # finish. Silence, failed processes and stalled workers get no grace.
        if not self._extended and self._progress is not None:
            stop = min(self._submitted + 4.0, self._progress + 1.8)
            remaining = int(1000 * (stop - time.monotonic()))
            if remaining > 0:
                self._extended = True
                self.deadline.start(min(1600, remaining))
                return
        # The local fallback may take several more seconds under contention.
        # A final already in flight may still win for this exact call turn.
        self.reset()
        self._late_sequence = sequence
        self.complete.emit(sequence, '', 0.)

    def listen_for_stop(self, enabled):
        if self.cue_enabled != enabled:
            self.cue_enabled = enabled
            if self.sequence is not None:
                self.write(dict(cue=enabled,id=self.sequence))

    def _read(self):
        self.buffer.extend(bytes(self.process.readAllStandardOutput()))
        while (end := self.buffer.find(b'\n')) >= 0:
            line = bytes(self.buffer[:end])
            del self.buffer[:end+1]
            try:
                packet = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(packet,dict):
                continue
            if self._late_sequence is not None and packet.get('id') == self._late_sequence:
                if 'final' in packet:
                    sequence, self._late_sequence = self._late_sequence, None
                    confidence = packet.get('confidence')
                    text = packet.get('final')
                    if (type(confidence) in (float, int) and .90 <= confidence <= 1
                            and isinstance(text, str) and text.strip()):
                        self.lateFinal.emit(sequence, text.strip(), confidence)
                continue
            if self.sequence is None or packet.get('id')!=self.sequence:
                continue
            if packet.get('stop_cue') and self.cue_enabled:
                self.stopCue.emit(self.sequence)
            elif 'final' in packet:
                sequence = self.sequence
                self.reset()
                confidence = packet.get('confidence', 0)
                if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                    confidence = 0.
                self.complete.emit(sequence, str(packet['final']).strip() if confidence >= .72 else '', confidence)
            elif 'partial' in packet:
                text = packet['partial']
                if isinstance(text, str):
                    if self._submitted is not None and text.strip():
                        self._progress = time.monotonic()
                    self.partial.emit(self.sequence, text[:180])

    def _failed(self, *_):
        sequence = self.sequence
        self.reset()
        if sequence is not None:
            self.complete.emit(sequence, '', 0.)

    def reset(self):
        self.sequence = None
        self._late_sequence = None
        self._submitted = self._progress = None
        self._extended = False
        self.deadline.stop()

    def close(self):
        self.reset()
        if self.process.state()!=QProcess.NotRunning:
            self.process.kill()
            # Reap asynchronously. The UI must be free to repaint and accept another call.
            self.process.finished.connect(self.deleteLater)
        else:
            self.deleteLater()
