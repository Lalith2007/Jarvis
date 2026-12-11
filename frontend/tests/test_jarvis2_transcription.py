"""Protected transcription policy. No real microphone, checkpoint, or outbound calls."""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy  # Load once before patch.dict restores sys.modules in each test.

ENTRY = Path(__file__).resolve().parents[1] / 'electron/macos/jarvis2-studio.py'
SPEC = importlib.util.spec_from_file_location('jarvis2_studio', ENTRY)
studio = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(studio)


class TranscriptionTests(unittest.TestCase):
    clip = b'RIFF\x00\x00\x00\x00WAVE' + bytes(32)

    def run_clip(self, *, vad, decoder, pcm=b'\x00\x40\x00\xc0'):
        modules = {'numpy': numpy, 'mlx_whisper': SimpleNamespace(transcribe=decoder),
                   'faster_whisper.vad': SimpleNamespace(get_speech_timestamps=vad)}
        with patch.dict(sys.modules, modules), patch.object(subprocess, 'run') as ffmpeg:
            ffmpeg.return_value = subprocess.CompletedProcess([], 0, stdout=pcm)
            result = studio.transcribe_english(self.clip, Path('/synthetic/checkpoint'))
            args, kwargs = ffmpeg.call_args
            self.assertIn('-protocol_whitelist', args[0])
            self.assertIn('pipe:0', args[0])
            self.assertEqual(kwargs['input'], self.clip)
            return result

    def test_passes_original_waveform_and_explicit_english_options(self):
        def decode(samples, **options):
            self.assertEqual(samples.tolist(), [0.5, -0.5])
            self.assertEqual(options, {
                'path_or_hf_repo': '/synthetic/checkpoint', 'language': 'en', 'task': 'transcribe',
                'word_timestamps': False, 'condition_on_previous_text': False,
                'initial_prompt': 'JARVIS, Athena, Hermes, OmniVoice.',
            })
            return {'text': '  Athena, Athena. Check Hermes and JARVIS.  '}

        self.assertEqual(self.run_clip(vad=lambda *_a: [{'start': 0, 'end': 1}], decoder=decode),
                         'Athena, Athena. Check Hermes and JARVIS.')

    def test_skips_whisper_when_vad_finds_no_speech(self):
        def unexpected_decode(*_a, **_kw):
            self.fail('Non-speech must not reach Whisper')

        self.assertEqual(self.run_clip(vad=lambda *_a: [], decoder=unexpected_decode), '')

    def test_refuses_audio_at_decode_duration_cap(self):
        with self.assertRaises(ValueError):
            self.run_clip(vad=lambda *_a: self.fail('VAD ran on oversized audio'),
                          decoder=lambda *_a: self.fail('Whisper ran on oversized audio'),
                          pcm=bytes(31 * 16000 * 2))


if __name__ == '__main__':
    unittest.main()
