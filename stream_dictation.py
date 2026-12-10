"""Warm on-device streaming recognition. Fall back to a full utterance if unavailable."""
import base64
import json
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from voice_engines import settings


class StreamDictation(QObject):
    partial = Signal(int, str)
    complete = Signal(int, str, float)
    stopCue = Signal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.errorOccurred.connect(self._failed)
        self.process.finished.connect(self._failed)
        self.sequence = None
        self.cue_enabled = False
        self.buffer = bytearray()
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._failed)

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
        return self.process.write((json.dumps(packet,separators=(',',':'))+'\n').encode()) >= 0

    def audio(self, sequence, block, rate, channels, fmt):
        if self.process.state()==QProcess.NotRunning or self.process.bytesToWrite()>2*1024*1024:
            return
        if sequence!=self.sequence:
            self.sequence = sequence
            self.write(dict(start=sequence,rate=rate,channels=channels,format=fmt,cue=self.cue_enabled))
        self.write(dict(id=sequence,pcm=base64.b64encode(block).decode('ascii')))

    def finish(self, sequence):
        if sequence!=self.sequence or self.process.state()==QProcess.NotRunning:
            return False
        self.deadline.start(2400)
        return self.write(dict(end=sequence))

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
            if not isinstance(packet,dict) or self.sequence is None or packet.get('id')!=self.sequence:
                continue
            if packet.get('stop_cue') and self.cue_enabled:
                self.stopCue.emit(self.sequence)
            elif 'final' in packet:
                sequence, self.sequence = self.sequence, None
                self.deadline.stop()
                confidence = packet.get('confidence', 0)
                if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                    confidence = 0.
                self.complete.emit(sequence, str(packet['final']).strip() if confidence >= .72 else '', confidence)
            elif 'partial' in packet:
                self.partial.emit(self.sequence, str(packet['partial'])[:180])

    def _failed(self, *_):
        sequence, self.sequence = self.sequence, None
        self.deadline.stop()
        if sequence is not None:
            self.complete.emit(sequence, '', 0.)

    def reset(self):
        self.sequence = None
        self.deadline.stop()

    def close(self):
        self.reset()
        if self.process.state()!=QProcess.NotRunning:
            self.process.kill()
            # Reap asynchronously. The UI must be free to repaint and accept another call.
            self.process.finished.connect(self.deleteLater)
        else:
            self.deleteLater()
