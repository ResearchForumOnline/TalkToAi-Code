"""Device-free WAV checks. Run on the bundled call library or a portable-only checkout."""
from array import array
import ctypes as ct
from pathlib import Path
import random
import struct
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
import wave

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_transcription as voice


def reference(raw, channels, width, rate, boost):
    samples = voice._resample(voice._mono_samples(raw, channels, width), rate, Event())
    if boost:
        peak = max(abs(min(samples)), abs(max(samples)))
        if 0 < peak < 4096:
            gain = min(12., 8192./peak)
            samples = array('h', (round(x*gain) for x in samples))
    return samples.tobytes()


def wav(path, raw, channels=1, width=2, rate=16000):
    with wave.open(str(path), 'wb') as f:
        f.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        f.writeframes(raw)


class PortableWavTests(unittest.TestCase):
    def test_plain_native_format_keeps_direct_path(self):
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder)/'src.wav', Path(folder)/'dst.wav'
            wav(src, bytes(range(120)))
            with patch.object(voice, '_wav_kernels', side_effect=AssertionError('no conversion needed')):
                voice.normalize_wav(src, dst, Event())
            self.assertEqual(dst.read_bytes(), src.read_bytes())

    def test_missing_kernel_or_rejected_block_falls_back_without_data_loss(self):
        raw = struct.pack('<hhhh', -2, -1, 1, 2)*37
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder)/'src.wav', Path(folder)/'dst.wav'
            wav(src, raw, 2, 2, 44100)
            for kernels in (None, (lambda *a:-1, lambda *a:0), (lambda *a:1, lambda *a:0)):
                with patch.object(voice, '_wav_kernels', return_value=kernels):
                    voice.normalize_wav(src, dst, Event(), boost_quiet=True)
                with wave.open(str(dst)) as f:
                    self.assertEqual(f.readframes(f.getnframes()), reference(raw, 2, 2, 44100, True))

    def test_live_recognizer_receives_normalized_samples_in_private_temp(self):
        raw = struct.pack('<hhhhhh', -701, -612, 48, 51, 102, 83)*97
        expected = reference(raw, 2, 2, 48000, True)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root/'small.wav'
            wav(src, raw, 2, 2, 48000)
            before = src.read_bytes()
            paths = []
            def inspect(command, transcript, stop_event):
                path = transcript.parent/'input.wav'
                paths.append(path)
                with wave.open(str(path)) as audio:
                    self.assertEqual(audio.getparams()[:3], (1,2,16000))
                    self.assertEqual(audio.readframes(audio.getnframes()), expected)
                transcript.write_text('local fixture', encoding='utf8')
                return 0
            with patch.object(voice, 'find_whisper', return_value=(root/'runner', root/'demo.bin')), \
                    patch.object(voice, '_run_recognizer', side_effect=inspect):
                self.assertEqual(voice.transcribe_audio(src, root, Event(), live=True), 'local fixture')
            self.assertFalse(paths[0].exists())
            self.assertEqual(src.read_bytes(), before)


@unittest.skipUnless(voice._wav_kernels(), 'Build the current native call library to check the ZMath path')
class WavKernelTests(unittest.TestCase):
    def test_every_width_channel_and_ratio(self):
        random_bytes = random.Random(61402).randbytes
        for width in (1,2,3,4):
            for channels in (1,2):
                for rate in (8000, 11025, 15999, 16000, 16001, 22050, 24000, 32000, 44100,
                             48000, 88200, 95999, 96000):
                    for frames in (1,2,3,257,1543):
                        raw = random_bytes(width*channels*frames)
                        with self.subTest(width=width, channels=channels, rate=rate, frames=frames):
                            self.assertEqual(voice._native_wav(raw,channels,width,rate,Event(),True),
                                             reference(raw,channels,width,rate,True))

    def test_negative_floor_and_global_peak_across_blocks(self):
        for peak in (0, 1, 17, 682, 683, 977, 1023, 2048, 3891, 4095, 4096, 32767, 32768):
            sequence = ([-1, 0, 1, -1, -2, 1]*1500 if peak else [0]*9000)
            for n in (255, 256, 257, 4095, 4096, 4097, 8332):
                raw = array('h', sequence[:n-1]+[-peak]).tobytes()
                self.assertEqual(voice._native_wav(raw,1,2,16000,Event(),True),
                                 reference(raw,1,2,16000,True))
        stereo = struct.pack('<hhhhhh', -32768, 32767, -2, -1, 1, 2)*4099
        for rate in (44100, 48000, 96000):
            self.assertEqual(voice._native_wav(stereo,2,2,rate,Event(),False),reference(stereo,2,2,rate,False))

    def test_cancel_both_passes_keeps_existing_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, dst = root/'input.wav', root/'output.wav'
            raw = struct.pack('<hh', 23, -397)*5000
            wav(src,raw)
            for calls in (3, 6):
                dst.write_bytes(b'previous')
                with patch.object(voice, '_check_stop', side_effect=[None]*(calls-1)+[InterruptedError()]):
                    with self.assertRaises(InterruptedError):
                        voice.normalize_wav(src,dst,Event(),boost_quiet=True)
                self.assertEqual(dst.read_bytes(),b'previous')

    def test_native_invalid_ranges_do_not_publish_partial_data(self):
        convert, boost = voice._wav_kernels()
        raw = b'\xff\xff'*5000
        dst = ct.create_string_buffer(b'Z'*8194)
        out = ct.addressof(dst)+1
        before = dst.raw
        for args in ((0,2,16000,0,1), (1,0,16000,0,1), (1,2,7999,0,1), (1,2,96001,0,1),
                     (1,2,16000,0,0), (1,2,16000,0,4097), (1,2,16000,4999,2),
                     (1,2,16000,ct.c_size_t(-1).value,2)):
            self.assertEqual(convert(raw,len(raw),*args,out),-1)
            self.assertEqual(dst.raw,before)
        self.assertEqual(convert(raw,len(raw)-1,1,2,16000,0,1,out),-1)
        self.assertEqual(convert(None,2,1,2,16000,0,1,out),-1)
        self.assertEqual(convert(raw,2,1,2,16000,0,1,None),-1)
        self.assertEqual(dst.raw,before)
        self.assertEqual(convert(raw,len(raw),1,2,16000,0,4096,out),1)
        self.assertEqual(dst.raw[1:8193],raw[:8192])
        self.assertEqual(dst.raw[0],ord('Z'))
        self.assertEqual(dst.raw[8193],ord('Z'))
        ct.memmove(out+8190,struct.pack('<h',-200),2)
        before = dst.raw
        self.assertEqual(boost(out,4096,100),0)
        self.assertEqual(dst.raw,before)
        self.assertEqual(boost(out,4096,200),1)


if __name__ == '__main__':
    unittest.main()
