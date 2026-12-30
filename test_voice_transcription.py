"""Portable voice backend tests. Live Windows acceptance uses only prerecorded audio."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

import voice_transcription as voice


def write_wav(path, data, rate=16000, channels=1, width=2):
    with wave.open(str(path), 'wb') as output:
        output.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        output.writeframes(data)


class VoiceTranscriptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.wav = self.root / 'recording.wav'
        self.transcript = self.root / 'result.txt'
        self.cancel = threading.Event()
        write_wav(self.wav, struct.pack('<h', 900) * 160)

    def test_live_gain_lifts_quiet_speech_and_preserves_silence_and_normal_levels(self):
        normalized = self.root / 'normalized.wav'
        for value, expected in ((0, 0), (200, 2400), (-200, -2400), (7000, 7000)):
            with self.subTest(value=value):
                write_wav(self.wav, struct.pack('<h', value) * 160)
                voice.normalize_wav(self.wav, normalized, self.cancel, boost_quiet=True)
                with wave.open(str(normalized), 'rb') as handle:
                    self.assertEqual(struct.unpack('<h', handle.readframes(1))[0], expected)

    def test_normalizes_stereo_pcm_to_16k_mono(self):
        write_wav(self.wav, struct.pack('<hhhhhh', 400, 600, 800, 1000, 1200, 1400),
                  rate=48000, channels=2)
        result = self.root / 'normalized.wav'
        voice.normalize_wav(self.wav, result, self.cancel)
        with wave.open(str(result), 'rb') as handle:
            self.assertEqual(handle.getparams()[:4], (1, 2, 16000, 1))
            self.assertEqual(struct.unpack('<h', handle.readframes(1)), (900,))
        write_wav(self.wav, bytes((128, 132)), rate=8000, width=1)
        voice.normalize_wav(self.wav, result, self.cancel)
        with wave.open(str(result), 'rb') as handle:
            self.assertEqual(struct.unpack('<hhhh', handle.readframes(4)), (0, 512, 1024, 1024))

    def test_rejects_truncated_and_over_duration_pcm(self):
        broken = self.wav.read_bytes()[:-2]
        self.wav.write_bytes(broken)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            voice.normalize_wav(self.wav, self.root / 'normalized.wav', self.cancel)
        write_wav(self.wav, b'\0\0' * 16160)
        with patch.object(voice, 'MAX_AUDIO_SECONDS', 1):
            with self.assertRaisesRegex(ValueError, 'up to 1 seconds'):
                voice.normalize_wav(self.wav, self.root / 'normalized.wav', self.cancel)

    def test_detects_app_local_executable_and_ggml_file(self):
        state = self.root / 'app state'
        directory = state / 'voice'
        binary = directory / 'bin' / ('whisper-cli.exe' if os.name == 'nt' else 'whisper-cli')
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'fixture')
        binary.chmod(0o700)
        model = directory / 'ggml-tiny.en-q5_1.bin'
        with model.open('wb') as data:
            data.write(b'lmgg')
            data.truncate(1024 ** 2)
        with patch.dict(os.environ, {'TALKTOAI_WHISPER_CLI': '', 'TALKTOAI_WHISPER_MODEL': ''}):
            self.assertEqual(voice.find_whisper(state), (binary, model))
        with patch.dict(os.environ, {'TALKTOAI_WHISPER_CLI': str(binary), 'TALKTOAI_WHISPER_MODEL': str(self.wav)}):
            with self.assertRaisesRegex(ValueError, 'Whisper GGML'):
                voice.find_whisper(state)

    def test_short_call_window_has_hard_limits_and_an_override(self):
        cli = Path('whisper-cli.exe')
        model = Path('ggml-base.en-q5_1.bin')
        with patch.dict(os.environ, {'TALKTOAI_WHISPER_FULL_CONTEXT': '0'}):
            for n in (-1, 0, 15999, 56001, 1440000):
                self.assertEqual(voice._call_context(cli, model, n), 0)
            for n in (16000, 24000, 56000):
                self.assertEqual(voice._call_context(cli, model, n), 384)
            for name in ('ggml-small.en.bin', 'ggml-base-q5_1.bin', 'ggml-base.en.bin'):
                self.assertFalse(voice._call_context(cli, Path(name), 32000))
            self.assertFalse(voice._call_context(Path('custom'), model, 32000))
        with patch.dict(os.environ, {'TALKTOAI_WHISPER_FULL_CONTEXT': '1'}):
            self.assertFalse(voice._call_context(cli, model, 32000))

    def test_short_turn_requires_a_clear_ending(self):
        from call_speech import zmath_call
        for mean, tail, expected in ((0, 0, 0), (16383, 0, 0), (16384, 0, 1),
                                     (65535, 256, 0), (65536, 256, 1), (65536, -1, 0),
                                     (1073741824, 0, 1), (1073741825, 0, 0)):
            self.assertEqual(zmath_call('whisper_clean', mean, tail), expected)
        for end in (1000, 7000):
            calls = []
            def run(command, dest, cancel):
                calls.append(command)
                self.assertNotIn('-ac', command)
                dest.write_bytes(b'Original window')
                return 0
            self.assertEqual(self._short_call(run, end=end), 'Original window')
            self.assertEqual(len(calls), 1)

    def _short_call(self, run, live=True, worker=False, end=0):
        binary = self.root / ('python' if worker else 'whisper-cli')
        model = self.root / 'ggml-base.en-q5_1.bin'
        write_wav(self.wav, struct.pack('<h', 7000) * 28800 + struct.pack('<h', end) * 3200)
        config = {'whisper_python': str(binary)} if worker else {}
        with patch('voice_transcription.find_whisper', return_value=(binary, model)), \
             patch('voice_engines.settings', return_value=config), \
             patch.dict(os.environ, {'TALKTOAI_WHISPER_FULL_CONTEXT': '0'}), \
             patch('voice_transcription._run_recognizer', side_effect=run):
            return voice.transcribe_audio(self.wav, self.root, self.cancel, live=live)

    def test_live_cli_short_turn_only(self):
        for live, worker in ((True, False), (False, False), (True, True)):
            calls = []
            def run(command, dest, cancel):
                calls.append(command)
                self.assertEqual('-ac' in command, live and not worker)
                if '-ac' in command:
                    self.assertEqual(command[command.index('-ac')+1], '384')
                    self.assertEqual(command[command.index('-of')+1], str(dest.with_suffix('')))
                dest.write_text('One answer.', encoding='utf-8')
                return 0
            self.assertEqual(self._short_call(run, live, worker), 'One answer.')
            self.assertEqual(len(calls), 1)

    def test_older_cli_and_unusable_output_retry_once_without_stale_text(self):
        for outcome in ('unsupported', 'empty', 'missing', 'invalid'):
            paths = []
            def run(command, dest, cancel):
                self.assertNotIn(dest, paths)
                paths.append(dest)
                if len(paths) == 1:
                    self.assertIn('-ac', command)
                    if outcome == 'unsupported':
                        dest.write_bytes(b'must be ignored')
                        return 2
                    if outcome != 'missing':
                        dest.write_bytes(b'  ' if outcome == 'empty' else b'\xff')
                else:
                    self.assertNotIn('-ac', command)
                    dest.write_bytes(b'Full result')
                return 0
            self.assertEqual(self._short_call(run), 'Full result')
            self.assertEqual(len(paths), 2)
            self.assertFalse(any(dest.exists() for dest in paths))

    def test_cancel_and_timeout_never_restart_a_turn(self):
        for failure in (TimeoutError, InterruptedError):
            self.cancel.clear()
            calls = []
            def run(command, dest, cancel):
                calls.append(command)
                if failure is TimeoutError:
                    raise TimeoutError()
                cancel.set()
                return 2
            with self.assertRaises(failure):
                self._short_call(run)
            self.assertEqual(len(calls), 1)

    def test_transcribe_uses_scoped_temp_files_and_keeps_source(self):
        temporary = []
        original = self.wav.read_bytes()
        notice = []
        binary = self.root / 'whisper-cli'
        weights = self.root / 'ggml-base.en.bin'

        def run(command, transcript, stop_event):
            capture = Path(command[command.index('-f') + 1])
            with wave.open(str(capture), 'rb') as handle:
                self.assertEqual(handle.getparams()[:3], (1, 2, 16000))
            self.assertEqual(command[command.index('-l') + 1], 'en')
            self.assertIn('-ng', command)
            self.assertEqual(stop_event, self.cancel)
            self.assertNotEqual(capture, self.wav)
            temporary.append(transcript.parent)
            transcript.write_bytes('  Generated\n   locally  '.encode('utf-8-sig'))
            return 0

        with patch('voice_transcription.find_whisper', return_value=(binary, weights)), \
             patch('voice_transcription._run_recognizer', side_effect=run):
            self.assertEqual(voice.transcribe_audio(self.wav, self.root, self.cancel, notice.append), 'Generated locally')
        self.assertEqual(self.wav.read_bytes(), original)
        self.assertTrue(not temporary[0].exists())
        self.assertTrue(any('local Whisper' in item for item in notice))

    def test_missing_windows_english_recognizer_reports_offline_setup(self):
        with patch('voice_transcription.find_whisper', return_value=None), \
             patch('voice_transcription._windows_powershell', return_value=self.root / 'powershell.exe'), \
             patch('voice_transcription._run_recognizer', return_value=42):
            with self.assertRaisesRegex(RuntimeError, r'English \(UK or US\) Windows desktop speech recognizer'):
                voice.transcribe_audio(self.wav, self.root, self.cancel)

    def test_cancelled_recording_does_not_find_or_launch_recognizer(self):
        self.cancel.set()
        with patch('voice_transcription.find_whisper') as find:
            with self.assertRaises(InterruptedError):
                voice.transcribe_audio(self.wav, self.root, self.cancel)
        find.assert_not_called()

    def test_real_child_writes_text_without_inheriting_provider_credentials(self):
        script = (
            'import os, sys; from pathlib import Path; '
            'assert "OPENAI_API_KEY" not in os.environ; '
            'sys.stdout.write("x" * 200000); sys.stderr.write("x" * 200000); '
            'Path(sys.argv[1]).write_text("Fixture transcript.", encoding="utf-8")'
        )
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'dummy-fixture-token'}):
            code = voice._run_recognizer([sys.executable, '-c', script, str(self.transcript)], self.transcript, self.cancel)
        self.assertEqual(code, 0)
        self.assertEqual(voice._read_transcript(self.transcript), 'Fixture transcript.')

    def test_real_child_is_stopped_after_recording_cancellation(self):
        signal = self.root / 'started'
        script = ('from pathlib import Path; import sys, time; '
                  'Path(sys.argv[1]).touch(); time.sleep(8); Path(sys.argv[2]).touch()')

        def wait_then_cancel():
            deadline = time.monotonic() + 4
            while not signal.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.cancel.set()

        stopper = threading.Thread(target=wait_then_cancel, daemon=True)
        stopper.start()
        try:
            with self.assertRaises(InterruptedError):
                voice._run_recognizer([sys.executable, '-c', script, str(signal), str(self.transcript)],
                                      self.transcript, self.cancel)
        finally:
            stopper.join(5)
        self.assertTrue(signal.is_file())
        self.assertFalse(self.transcript.exists())

    def test_real_child_timeout_and_invalid_transcript_are_bounded(self):
        with patch.object(voice, '_TIME_LIMIT', .1):
            with self.assertRaisesRegex(TimeoutError, 'shorter recording'):
                voice._run_recognizer([sys.executable, '-c', 'import time; time.sleep(8)'],
                                      self.transcript, self.cancel)
        self.transcript.write_bytes(b'x' * (voice._MAX_TRANSCRIPT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'too much'):
            voice._read_transcript(self.transcript)
        self.transcript.write_bytes(b' \n')
        with self.assertRaisesRegex(ValueError, 'No speech'):
            voice._read_transcript(self.transcript)


@unittest.skipUnless(os.name == 'nt' and os.environ.get('TALKTOAI_NATIVE_VOICE_ACCEPTANCE') == '1',
                     'Live Windows prerecorded speech is opt-in')
class WindowsVoiceAcceptance(unittest.TestCase):
    def test_stock_offline_recognizer_transcribes_synthesized_wav(self):
        # Use the same synthetic English recording on every PC. Windows supplies
        # different default synthesis voices depending on locale and installed packs.
        wav = Path(__file__).parent / 'testdata' / 'voice' / 'zero-english-dictation.wav'
        with tempfile.TemporaryDirectory(prefix='tac-voice-fixture-') as folder:
            with patch('voice_transcription.find_whisper', return_value=None):
                transcript = voice.transcribe_audio(wav, Path(folder), threading.Event())
        expected = 'the blue river flows past the old stone bridge the clock is on the wooden table'
        actual = ' '.join(transcript.lower().replace('.', ' ').replace(',', ' ').split())
        self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
