"""Keep large approved filter plans out of the OS command-line argument limit."""
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import brand_only


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class FilterGraphScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / "source.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=128x96:rate=4:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=660:duration=1",
            "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-t", "1", str(cls.source),
        ], capture_output=True, check=True, timeout=30)

    def test_large_graph_reaches_real_ffmpeg_intact_without_a_large_argument(self):
        # Whitespace creates a valid graph above Linux's 128-KiB per-argument
        # limit without requiring hundreds of costly filter contexts in CI.
        large_graph = "[0:v]" + " " * (140 * 1024) + "null[old_graphics_removed]"
        expected = (large_graph + ";[old_graphics_removed]"
                    "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1[base];"
                    "[base]format=yuv420p[outv]")
        destination = self.root / "large-graph.mp4"
        script_paths = []
        encoder = brand_only.run_brand_encoder

        def observe(command, duration, progress):
            self.assertNotIn("-filter_complex", command)
            self.assertTrue(all(len(argument.encode()) < 128 * 1024 for argument in command))
            path = Path(command[command.index("-filter_complex_script") + 1])
            script_paths.append(path)
            self.assertTrue(path.parent.name.startswith("shorts-cleanup-"))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            self.assertGreater(path.stat().st_size, 128 * 1024)
            encoder(command, duration, progress)
            self.assertTrue(path.exists(), "The graph lives through the encoder's entire execution")

        with patch.object(brand_only, "cleanup_filter_graph", return_value=[large_graph]), \
                patch.object(brand_only, "run_brand_encoder", side_effect=observe):
            result = brand_only.brand_full_video(self.source, destination, None)
        self.assertTrue(result["verified"])
        self.assertTrue(result["audio"])
        self.assertEqual((result["width"], result["height"]), (128, 96))
        self.assertAlmostEqual(result["duration"], 1, delta=.1)
        self.assertTrue(destination.is_file())
        self.assertEqual(len(script_paths), 1)
        self.assertFalse(script_paths[0].parent.exists(), "Successful encoding must release the graph workspace")

    def test_error_and_cooperative_cancellation_release_script_and_partial_output(self):
        class Cancelled(RuntimeError):
            pass

        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled):
                destination = self.root / ("cancelled.mp4" if cancelled else "failed.mp4")
                script_paths = []

                def progress(_fraction):
                    raise Cancelled("requested cancellation")

                def interrupted(command, duration, callback):
                    path = Path(command[command.index("-filter_complex_script") + 1])
                    script_paths.append(path)
                    self.assertTrue(path.is_file())
                    self.assertIn("[outv]", path.read_text(encoding="utf-8"))
                    destination.write_bytes(b"partial output")
                    if cancelled:
                        self.assertIs(callback, progress)
                        callback(.5)
                    raise RuntimeError("encoder failed")

                with patch.object(brand_only, "run_brand_encoder", side_effect=interrupted), \
                        self.assertRaises(Cancelled if cancelled else RuntimeError):
                    brand_only.brand_full_video(self.source, destination, None,
                                                progress=progress if cancelled else None)
                self.assertEqual(len(script_paths), 1)
                self.assertFalse(script_paths[0].exists())
                self.assertFalse(script_paths[0].parent.exists())
                self.assertFalse(destination.exists())
                self.assertTrue(self.source.is_file())


if __name__ == "__main__":
    unittest.main()
