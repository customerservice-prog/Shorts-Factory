import math
import shutil
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pipeline


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required for bounded speech decoding")
class LongTranscriptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/workspace" if Path("/workspace").is_dir() else None)
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "speech.wav"
        # Real, seekable audio longer than the long-recording threshold. The
        # speech model is stubbed, but FFmpeg actually decodes each chunk.
        second = array("h", [round(1200 * math.sin(index * math.tau / 10)) for index in range(1000)])
        with wave.open(str(self.source), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(1000)
            for _ in range(1210):
                audio.writeframesraw(second.tobytes())

    def recognize_with(self, model, **kwargs):
        with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=lambda *_a, **_k: model)}), \
                patch.object(pipeline, "_MODEL", model):
            return pipeline.transcribe(self.source, duration=1210, **kwargs)

    def test_bounded_audio_keeps_global_word_times_and_one_boundary_copy(self):
        chunks, paths, progress = [], [], []
        utterances = [(1, 1.3, "beginning"), (599.7, 600.1, "boundary"),
                      (601, 601.4, "after"), (1209, 1209.5, "ending")]

        def recognize(path, **_options):
            offset = (0, 599, 1199)[len(chunks)]
            with wave.open(path, "rb") as audio:
                length = audio.getnframes() / audio.getframerate()
                chunks.append(length)
                self.assertEqual((audio.getframerate(), audio.getnchannels()), (16000, 1))
                self.assertLessEqual(length, 602)
                self.assertNotEqual(audio.readframes(20), bytes(40), "Decoded original audio must remain present")
            paths.append(Path(path))
            timed = [SimpleNamespace(start=start-offset, end=end-offset, word=text)
                     for start, end, text in utterances if offset <= start and end <= offset + length]
            segment = SimpleNamespace(words=timed, end=length, start=0, text="")
            return iter([segment]), SimpleNamespace(language="es")

        words, language = self.recognize_with(SimpleNamespace(transcribe=recognize), progress=progress.append)
        self.assertEqual(chunks, [601, 602, 11])
        self.assertEqual([word["text"] for word in words], [item[2] for item in utterances])
        self.assertAlmostEqual(words[-1]["end"], 1209.5)
        self.assertEqual(language, "es")
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 1)
        self.assertTrue(all(not path.exists() for path in paths), "Decoded analysis chunks must be removed")

    def test_cancellation_removes_current_analysis_chunk(self):
        paths = []
        cancelled = False

        def recognize(path, **_options):
            nonlocal cancelled
            paths.append(Path(path))
            cancelled = True
            return iter([SimpleNamespace(words=[], text="", start=0, end=1)]), SimpleNamespace(language="es")

        def checkpoint():
            if cancelled:
                raise RuntimeError("cancelled by user")

        with self.assertRaisesRegex(RuntimeError, "cancelled by user"):
            self.recognize_with(SimpleNamespace(transcribe=recognize), check_cancelled=checkpoint)
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].exists())


if __name__ == "__main__":
    unittest.main()
