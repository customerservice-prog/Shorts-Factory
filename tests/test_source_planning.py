"""Hour-length planning uses combined streams and actual filesystem capacity."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yt_dlp

from clipconvert_core import source_planning as planning


MIB = 1024 * 1024
GIB = 1024 * MIB


def video(name, height, size, fps=30, audio=False):
    return {"format_id": name, "url": "https://example.invalid/" + name + ".mp4",
            "ext": "mp4", "height": height, "width": height * 16 // 9,
            "fps": fps, "vcodec": "avc1", "acodec": "mp4a" if audio else "none",
            "filesize": size, "protocol": "https"}


def audio(size=60 * MIB):
    return {"format_id": "audio", "url": "https://example.invalid/audio.m4a",
            "ext": "m4a", "vcodec": "none", "acodec": "mp4a", "abr": 128,
            "filesize": size, "protocol": "https"}


class SourcePlanningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "source"
        self.output = Path(self.temp.name) / "output"
        self.source.mkdir()
        self.output.mkdir()
        self.info = {"id": "hour", "title": "One full hour", "duration": 3600,
                     "formats": [audio(), video("720", 720, 900 * MIB),
                                 video("1080", 1080, 2 * GIB), video("2160", 2160, 6 * GIB, 60)]}

    def plan(self, **kwargs):
        with patch.object(planning.shutil, "disk_usage", return_value=SimpleNamespace(free=5 * GIB)):
            return planning.plan_source(self.info, self.source, 8 * GIB,
                                        output_directory=self.output, **kwargs)

    def test_one_hour_selects_complete_720p_when_1080_merge_and_render_share_five_gib(self):
        plan = self.plan()
        self.assertEqual([item["format_id"] for item in plan.formats], ["720", "audio"])
        self.assertTrue(plan.audio_expected)
        self.assertLess(plan.estimated_bytes + plan.output_bytes + planning.RESERVE_BYTES, 5 * GIB)
        self.assertLess(plan.source_limit, 8 * GIB)
        self.assertEqual(self.info["duration"], 3600)

    def test_separate_temporary_and_export_filesystems_can_fit_full_hour_1080p(self):
        def filesystem(path, *args, **kwargs):
            return SimpleNamespace(st_dev=1 if path == self.source else 2)
        with patch.object(Path, "stat", filesystem):
            plan = self.plan()
        self.assertEqual(plan.resolution, 1080)
        self.assertNotIn("2160", [item["format_id"] for item in plan.formats])

    def test_individually_small_streams_cannot_exceed_the_combined_source_limit(self):
        self.info["formats"] = [video("video", 720, 650 * MIB), audio(100 * MIB)]
        with self.assertRaisesRegex(ValueError, "full video and audio"):
            planning.plan_source(self.info, self.source, 700 * MIB)

    def test_unknown_size_uses_bitrate_and_sums_audio(self):
        source = video("video", 720, 0)
        source.update(tbr=2000)
        track = audio(0)
        track.update(tbr=128)
        self.info["formats"] = [source, track]
        with patch.object(planning.shutil, "disk_usage", return_value=SimpleNamespace(free=5 * GIB)):
            result = planning.plan_source(self.info, self.source, 2 * GIB)
        expected = 3600 * (2000 + 128) * 1000 / 8 * 1.2 * 1.05
        self.assertAlmostEqual(result.estimated_bytes, expected, delta=3)
        self.assertGreater(result.estimated_bytes, planning.stream_bytes(source, 3600))

    def test_known_progressive_fallback_clears_stale_unbounded_stream_selection(self):
        progressive = video("complete", 720, 400 * MIB, audio=True)
        self.info.update(formats=[progressive], requested_formats=[video("old", 2160, 6 * GIB), audio()],
                         filesize=6 * GIB, url="https://example.invalid/old.mp4")
        plan = self.plan()
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "check_formats": False}) as downloader:
            planning.apply_plan(downloader, self.info, plan)
        self.assertNotIn("requested_formats", self.info)
        self.assertEqual(self.info["format_id"], "complete")
        self.assertEqual(self.info["filesize"], 400 * MIB)
        self.assertEqual(self.info["url"], progressive["url"])

    def test_explicit_resolution_cap_and_silent_video_are_preserved(self):
        self.info["formats"] = [video("720", 720, 100 * MIB), video("1080", 1080, 200 * MIB)]
        plan = self.plan(quality=720)
        self.assertEqual(plan.resolution, 720)
        self.assertFalse(plan.audio_expected)

    def test_nonfinite_duration_cannot_enter_size_arithmetic(self):
        for value in (float("inf"), float("nan"), True, -1):
            with self.subTest(value=value):
                self.info["duration"] = value
                with self.assertRaisesRegex(ValueError, "duration"):
                    self.plan()

    def test_combined_actual_files_are_checked_even_when_each_stream_is_smaller(self):
        (self.source / "source.f137.mp4").write_bytes(b"v" * 60)
        (self.source / "source.f140.m4a.part").write_bytes(b"a" * 50)
        plan = planning.SourcePlan((), 100, 100, 0, 720, True)
        with self.assertRaisesRegex(ValueError, "combined video and audio"):
            planning.check_download_space(self.source, plan)


class MediaCompletenessTests(unittest.TestCase):
    def metadata(self, audio_stream=None, *, duration=10800, format_start=0):
        streams = [{"codec_type": "video", "duration": str(duration)}]
        if audio_stream is not None:
            streams.append({"codec_type": "audio", **audio_stream})
        return {"format": {"duration": str(duration), "start_time": str(format_start)},
                "streams": streams}

    def verify(self, metadata, *, audio=True, expected_audio_end=None, expected_duration=10800, video=True):
        result = SimpleNamespace(returncode=0, stdout=json.dumps(metadata))
        with patch.object(planning.subprocess, "run", return_value=result) as probe:
            planning.verify_complete_media("fixture.mp4", expected_duration, video=video, audio=audio,
                                           expected_audio_end=expected_audio_end)
            self.assertEqual(probe.call_count, 1)

    def test_three_hour_video_cannot_hide_thirty_second_audio(self):
        with self.assertRaisesRegex(ValueError, "full original audio"):
            self.verify(self.metadata({"duration": "30"}))
        self.verify(self.metadata({"duration": "10800"}))

    def test_delayed_audio_and_container_offsets_preserve_the_original_ending(self):
        self.verify(self.metadata({"start_time": "12", "duration": "10795"}, format_start=7))
        self.verify(self.metadata({"start_time": "-0.023", "duration": "10800.046"}))
        self.verify(self.metadata({"duration": "10799.95"}))

    def test_known_source_audio_extent_preserves_an_intentional_silent_video_tail(self):
        source = self.metadata({"start_time": "12", "duration": "7200"}, format_start=7)
        extent = planning.audio_extent(source)
        self.assertEqual(extent, {"duration": 7200, "end": 7205})
        self.verify(source, expected_audio_end=extent["end"])
        incomplete = self.metadata({"start_time": "12", "duration": "7000"}, format_start=7)
        with self.assertRaisesRegex(ValueError, "full original audio"):
            self.verify(incomplete, expected_audio_end=extent["end"])
        self.assertIsNone(planning.audio_extent(self.metadata({})))
        self.assertIsNone(planning.audio_extent(self.metadata()))

    def test_mp3_expectation_is_original_audio_duration_not_silent_video_tail(self):
        source = self.metadata({"start_time": "5", "duration": "7200"})
        extent = planning.audio_extent(source)
        output = {"format": {"duration": "7200.04", "start_time": "0.025"},
                  "streams": [{"codec_type": "audio", "duration": "7200.04", "start_time": "0.025"}]}
        self.verify(output, video=False, expected_duration=extent["duration"])
        output["format"]["duration"] = output["streams"][0]["duration"] = "7000"
        with self.assertRaisesRegex(ValueError, "full original duration"):
            self.verify(output, video=False, expected_duration=extent["duration"])

    def test_duration_timestamp_ticks_are_checked_when_seconds_are_missing(self):
        self.verify(self.metadata({"duration": "N/A", "duration_ts": str(10800 * 48000),
                                   "time_base": "1/48000"}))
        with self.assertRaisesRegex(ValueError, "full original audio"):
            self.verify(self.metadata({"duration_ts": str(30 * 48000), "time_base": "1/48000"}))

    def test_silent_video_is_allowed_only_when_audio_is_not_expected(self):
        self.verify(self.metadata(), audio=False)
        with self.assertRaisesRegex(ValueError, "missing its original audio"):
            self.verify(self.metadata())

    def test_missing_audio_duration_decodes_bounded_tail_instead_of_certifying_metadata(self):
        metadata = SimpleNamespace(returncode=0, stdout=json.dumps(self.metadata({})))
        for decoded_seconds, passes in ((6, True), (1, False)):
            with self.subTest(decoded_seconds=decoded_seconds):
                decoded = SimpleNamespace(returncode=0, stdout=b"\0" * (8000 * 2 * decoded_seconds))
                with patch.object(planning.subprocess, "run", side_effect=[metadata, decoded]) as probe:
                    if passes:
                        planning.verify_complete_media("fixture.webm", 10800)
                    else:
                        with self.assertRaisesRegex(ValueError, "full original audio"):
                            planning.verify_complete_media("fixture.webm", 10800)
                    command = probe.call_args.args[0]
                    self.assertEqual(command[command.index("-ss") + 1], "10794.000000")
                    self.assertEqual(command[command.index("-t") + 1], "7.000000")
                    self.assertEqual(probe.call_args.kwargs["timeout"], 35)

    def test_unavailable_tail_decode_does_not_report_an_unverified_file_as_complete(self):
        metadata = SimpleNamespace(returncode=0, stdout=json.dumps(self.metadata({})))
        with patch.object(planning.subprocess, "run", side_effect=[metadata, subprocess.TimeoutExpired("ffmpeg", 35)]):
            with self.assertRaisesRegex(ValueError, "audio could not be verified"):
                planning.verify_complete_media("fixture.webm", 10800)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_matroska_tail_decode_rejects_missing_sound_at_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            for sound_duration in (2, 8):
                path = Path(folder) / (str(sound_duration) + ".mkv")
                subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=blue:size=160x96:rate=2:duration=8",
                    "-f", "lavfi", "-i", "sine=frequency=660:duration=" + str(sound_duration),
                    "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1",
                    "-c:a", "libopus", "-t", "8", str(path)],
                    check=True, capture_output=True, timeout=20)
                if sound_duration == 8:
                    planning.verify_complete_media(path, 8)
                else:
                    with self.assertRaisesRegex(ValueError, "full original audio"):
                        planning.verify_complete_media(path, 8)
                    # The same short track is valid when the original source
                    # was known to end its sound here and continue silently.
                    planning.verify_complete_media(path, 8, expected_audio_end=2)


if __name__ == "__main__":
    unittest.main()
