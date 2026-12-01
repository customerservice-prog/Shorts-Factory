import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageStat

from brand_only import brand_full_video
from cleanup_detection import persistent_graphic_regions, timed_candidate_regions
from cleanup_preservation import recognize_existing_logo
from cleanup_render import cleanup_filter_graph
from overlay_cleanup import merge_cleanup_regions, normalize_masks, suggest_text_masks
from quality_review import automatic_cleanup_policy, review_rendered_video


class TemporalGeometryTests(unittest.TestCase):
    def test_large_automatic_region_is_blocked_but_explicit_manual_override_is_preserved(self):
        box = {"x": 0, "y": 0, "w": 36.25, "h": 24.81, "start": 0, "end": 3600}
        scan = {"regions": [box]}
        result = automatic_cleanup_policy(scan)
        self.assertTrue(result["requires_review"])
        self.assertEqual(result["automatic_regions"], [])
        self.assertEqual(result["blocked_regions"], [box])
        manual = [dict(box)]
        approved = automatic_cleanup_policy(scan, manual)
        self.assertFalse(approved["requires_review"])
        self.assertEqual(manual, [box], "Policy must never alter an explicit user's region or its times")
        self.assertEqual(scan["regions"], [box])

    def test_reviewed_selection_never_restores_rejected_automatic_areas(self):
        scan = {"regions": [{"x": 0, "y": 0, "w": 36, "h": 25}],
                "analysis_complete": False, "review_candidates": [
                    {"x": 70, "y": 10, "w": 9, "h": 19, "confidence": 84}]}
        result = automatic_cleanup_policy(scan, [], already_reviewed=True)
        self.assertFalse(result["requires_review"])
        self.assertEqual(result["automatic_regions"], [])

    def test_policy_keeps_confident_automatic_path_and_counts_overlaps_in_time(self):
        # Missing legacy completeness fields do not fail an otherwise bounded scan.
        box = {"x": 3, "y": 5, "w": 18, "h": 15}
        safe = automatic_cleanup_policy({"regions": [box]})
        self.assertFalse(safe["requires_review"])
        self.assertEqual(safe["automatic_regions"], [box])
        sequence = [{"x": 10, "y": 10, "w": 40, "h": 15, "start": index, "end": index + 1}
                    for index in range(4)]
        self.assertFalse(automatic_cleanup_policy({"regions": sequence})["requires_review"])
        concurrent = [{**item, "start": 0, "end": 1} for item in sequence]
        self.assertIn("large_combined_auto_area", [item["code"] for item in
                      automatic_cleanup_policy({"regions": concurrent})["reasons"]])

    def test_uncertain_or_incomplete_analysis_requires_review_except_explicit_coverage(self):
        uncertain = {"x": 70, "y": 10, "w": 9, "h": 19, "confidence": 84, "start": 1, "end": 3}
        self.assertTrue(automatic_cleanup_policy({"review_candidates": [uncertain]})["requires_review"])
        manual = [{key: uncertain[key] for key in ("x", "y", "w", "h", "start", "end")}]
        self.assertFalse(automatic_cleanup_policy({"review_candidates": [uncertain]}, manual)["requires_review"])
        self.assertTrue(automatic_cleanup_policy({"analysis_complete": False})["requires_review"])
        self.assertTrue(automatic_cleanup_policy({"ocr_available": False})["requires_review"])

    def test_native_shape_in_upper_band_is_reviewed_not_automatically_erased(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index in range(8):
                image = Image.new("RGB", (320, 240), (20 + index * 17, 70 + index * 8, 170 - index * 13))
                draw = ImageDraw.Draw(image)
                # Stable chart element away from a corner, surrounded by
                # changing pixels. Motion alone cannot establish an old logo.
                draw.rectangle((220, 28, 248, 72), fill=(235, 25, 35))
                draw.line((224, 64, 243, 35), fill="white", width=4)
                path = Path(directory) / f"scene-{index}.png"
                image.save(path)
                paths.append(path)
            automatic, review = persistent_graphic_regions(paths, list(range(8)))
            self.assertEqual(automatic, [])
            self.assertTrue(review, "Ambiguous stationary scene content must remain reviewable")

    def test_hour_stationary_caption_ocr_jitter_stays_one_repair_branch(self):
        observations = {index: {"x": 15 if index % 3 else 23, "y": 80 + (index % 2) * .3,
                                "w": 45 if index % 3 else 37, "h": 6}
                        for index in range(60)}
        candidate = {"type": "text", "frames": set(range(60)), "observations": observations}
        masks = timed_candidate_regions(candidate, [index * 60 for index in range(60)], 3600)
        self.assertEqual(len(masks), 1, "A repeated fixed footer must not become sixty repair kernels")
        self.assertEqual((masks[0]["start"], masks[0]["end"]), (0, 3600))
        with tempfile.TemporaryDirectory() as directory:
            graph = ";".join(cleanup_filter_graph(masks, 1920, 1080, directory))
        self.assertEqual(graph.count("removelogo="), 1)
        self.assertIn("removelogo=", graph)
        self.assertEqual(graph.count(":enable='gte(t,0.000)*lt(t,3600.000)'"), 2,
                         "Both expensive repair and final overlay must respect the active interval")

    def test_intermittent_positions_keep_absent_samples_unmodified(self):
        item = {"x": 4, "y": 5, "w": 12, "h": 10, "frames": {1, 2, 4},
                "observations": {1: {"x": 4, "y": 5, "w": 12, "h": 10},
                                 2: {"x": 4, "y": 5, "w": 12, "h": 10},
                                 4: {"x": 70, "y": 5, "w": 12, "h": 10}}}
        regions = timed_candidate_regions(item, [0, 1, 2, 3, 4, 5], 5)
        self.assertEqual(len(regions), 2)
        self.assertEqual((regions[0]["start"], regions[0]["end"]), (.5, 2.5))
        self.assertEqual((regions[1]["start"], regions[1]["end"]), (3.5, 4.5))
        self.assertEqual(regions[1]["x"], 70)

    def test_overlapping_geometry_with_distinct_times_is_not_expanded(self):
        first = {"x": 5, "y": 5, "w": 15, "h": 10, "start": 0, "end": 2}
        later = {"x": 15, "y": 5, "w": 15, "h": 10, "start": 2, "end": 4}
        self.assertEqual(merge_cleanup_regions([first], [later]), [first, later])
        manual = {"x": 5, "y": 5, "w": 15, "h": 10}
        self.assertEqual(merge_cleanup_regions([manual], [first]), [manual])

    def test_timed_bounds_and_concurrent_area_limit(self):
        box = {"x": 5, "y": 5, "w": 15, "h": 10}
        for values in ({"start": 1}, {"start": -1, "end": 2},
                       {"start": 2, "end": 2}, {"start": 0, "end": float("nan")},
                       {"start": 0, "end": 14401}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                normalize_masks([{**box, **values}])
        # Large total coverage is safe when the regions occur at separate times.
        separated = [{"x": 0, "y": 0, "w": 90, "h": 30, "start": n, "end": n + 1}
                     for n in range(15)]
        self.assertEqual(len(normalize_masks(separated)), 15)
        with self.assertRaisesRegex(ValueError, "too much"):
            normalize_masks([{**item, "start": 0, "end": 1} for item in separated])

    def test_preserve_captions_still_removes_old_graphic(self):
        subtitle = {"x": 20, "y": 77, "w": 55, "h": 9}
        badge = {"x": 3, "y": 4, "w": 13, "h": 12}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            source.touch()
            def frame(_source, _time, output, _size):
                Image.new("RGB", (320, 240), "navy").save(output)
            graphics = [{**box, "type": "persistent_graphic", "confidence": 93, "frames": set(range(8))}
                        for box in (subtitle, badge)]
            with patch("overlay_cleanup._sample_frame", frame), \
                    patch("overlay_cleanup._text_boxes", return_value=([(subtitle, 96)], ["existing", "captions"])), \
                    patch("overlay_cleanup.persistent_graphic_regions", return_value=(graphics, [])):
                result = suggest_text_masks(source, 4, remove_text=False, remove_graphics=True)
            self.assertTrue(result["regions"])
            self.assertTrue(all(region["y"] < 30 for region in result["regions"]))
            self.assertEqual(result["text_region_count"], 0)
            self.assertEqual(result["preserved_subtitle_regions"], [subtitle])

    def test_saved_logo_recognized_in_different_corner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logo = Image.new("RGBA", (200, 80), (0, 0, 0, 0))
            draw = ImageDraw.Draw(logo)
            draw.rounded_rectangle((2, 2, 198, 78), radius=8, fill=(230, 30, 50))
            draw.rectangle((16, 13, 58, 65), fill="white")
            draw.polygon(((80, 12), (170, 40), (80, 68)), fill="yellow")
            logo.save(root / "logo.png")
            resized = logo.resize((154, 62), Image.Resampling.LANCZOS)
            paths = []
            for index in range(3):
                image = Image.new("RGB", (640, 360), (40 + index * 20, 80, 130))
                image.paste(resized, (22, 276), resized)  # bottom-left, independently of configured corner
                path = root / f"frame-{index}.png"
                image.save(path)
                paths.append(path)
            found = recognize_existing_logo(paths, [0, 2, 4], root / "logo.png")
            self.assertTrue(found)
            self.assertLess(found[0]["x"], 6)
            self.assertGreater(found[0]["y"], 70)
            self.assertGreaterEqual(found[0]["evidence_frames"], 2)


@unittest.skipUnless(all(shutil.which(name) for name in ("ffmpeg", "ffprobe", "tesseract")),
                     "Real media checks require FFmpeg and Tesseract")
class TemporalRenderAndQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / "source.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=8:duration=4",
            "-vf", "drawbox=x=18:y=18:w=40:h=28:color=red:t=fill:enable='gte(t,1)*lt(t,2)',"
                   "drawbox=x=29:y=22:w=6:h=20:color=white:t=fill:enable='gte(t,1)*lt(t,2)'",
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(cls.source)
        ], check=True, capture_output=True, timeout=30)
        cls.region = {"x": 5, "y": 6, "w": 15, "h": 15, "start": 1, "end": 2}

    @staticmethod
    def frame(path, stamp):
        result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", str(stamp), "-i", str(path), "-frames:v", "1", "-f", "image2pipe",
            "-vcodec", "png", "pipe:1"], check=True, capture_output=True, timeout=15)
        return Image.open(io.BytesIO(result.stdout)).convert("RGB")

    def test_timed_repairs_leave_earlier_and_later_picture_intact(self):
        for mode in ("deep", "standard"):
            with self.subTest(mode=mode):
                target = self.root / (mode + ".mp4")
                brand_full_video(self.source, target, None, cleanup_regions=[self.region], cleanup_mode=mode)
                for stamp in (.5, 2.5):
                    before, after = self.frame(self.source, stamp), self.frame(target, stamp)
                    difference = ImageChops.difference(before, after).crop((16, 14, 65, 52))
                    self.assertLess(sum(ImageStat.Stat(difference).mean) / 3, 5,
                                    "Repair must not erase picture outside its active interval")
                before, after = self.frame(self.source, 1.5), self.frame(target, 1.5)
                difference = ImageChops.difference(before, after).crop((25, 22, 48, 40))
                self.assertGreater(sum(ImageStat.Stat(difference).mean) / 3, 20)

    def test_output_check_flags_unchanged_old_graphic_and_writes_previews(self):
        result = review_rendered_video(self.source, self.source, duration=4,
            cleanup_regions=[self.region], preview_directory=self.root / "review")
        self.assertEqual(result["status"], "needs_review")
        residual = [finding for finding in result["findings"] if finding["code"] == "old_graphic_remains"]
        self.assertTrue(residual, result)
        self.assertTrue(any(1 <= finding["start"] < 2 for finding in residual))
        self.assertFalse(result["visual_certified"])
        self.assertTrue(result["previews"])
        self.assertTrue(all((self.root / "review" / item["after_preview"]).is_file()
                            for item in result["previews"]))

    def test_clean_unchanged_export_passes_sample_checks_without_certification(self):
        result = review_rendered_video(self.source, self.source, duration=4, cleanup_regions=[])
        self.assertEqual(result["status"], "passed")
        self.assertFalse(result["visual_certified"])
        self.assertGreaterEqual(len(result["checked_times"]), 5)

    def test_successful_simple_repair_and_new_logo_pass_sample_checks(self):
        source, output = self.root / "simple-source.mp4", self.root / "simple-repaired.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:size=320x240:rate=8:duration=2",
            "-vf", "drawbox=x=18:y=18:w=40:h=28:color=red:t=fill,drawbox=x=29:y=22:w=6:h=20:color=white:t=fill",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)
        ], check=True, capture_output=True, timeout=20)
        logo = self.root / "new-logo.png"
        Image.new("RGBA", (100, 40), "yellow").save(logo)
        region = {key: self.region[key] for key in ("x", "y", "w", "h")}
        brand_full_video(source, output, logo, logo_size=20, cleanup_regions=[region])
        result = review_rendered_video(source, output, duration=2, cleanup_regions=[region],
                                      logo_path=logo, logo_size=20,
                                      source_scan={"remove_text": True, "remove_graphics": True,
                                                   "analysis_complete": True, "ocr_available": True})
        self.assertEqual(result["status"], "passed", result)
        self.assertFalse(result["visual_certified"])

    def test_output_second_pass_finds_a_graphic_outside_selected_masks(self):
        for index in range(8):
            frame = Image.new("RGB", (320, 240), (25 + index * 18, 70 + index * 8, 170 - index * 13))
            draw = ImageDraw.Draw(frame)
            draw.ellipse((18, 18, 60, 52), fill=(235, 25, 35))
            draw.polygon(((29, 44), (39, 25), (49, 44)), fill="white")
            frame.save(self.root / f"unrepaired-{index}.png")
        source = self.root / "unrepaired.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "2",
                        "-i", str(self.root / "unrepaired-%d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(source)], check=True, capture_output=True, timeout=20)
        result = review_rendered_video(source, source, duration=4, cleanup_regions=[],
                                      source_scan={"remove_graphics": True, "remove_text": False})
        self.assertEqual(result["status"], "needs_review", result)
        self.assertIn("possible_remaining_graphic", [item["code"] for item in result["findings"]])

    def test_failed_analysis_is_explicit_even_if_video_is_playable(self):
        result = review_rendered_video(self.source, self.source, duration=4, cleanup_regions=[],
                                      source_scan={"ocr_available": False, "analysis_complete": False})
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("analysis_unavailable", [item["code"] for item in result["findings"]])
        self.assertIn("analysis_incomplete", [item["code"] for item in result["findings"]])


if __name__ == "__main__":
    unittest.main()
