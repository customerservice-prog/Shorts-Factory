import io
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from cleanup_detection import merge_text_observations, persistent_graphic_regions, sample_schedule
from overlay_cleanup import merge_cleanup_regions, normalize_masks, suggest_text_masks
from brand_only import brand_full_video, probe_media


class DeepCleanupEvidenceTests(unittest.TestCase):
    def test_changing_text_uses_union_of_every_observed_extent(self):
        clusters = merge_text_observations([
            (0, {"x": 40, "y": 80, "w": 15, "h": 6}, 96),
            (1, {"x": 22, "y": 79, "w": 56, "h": 8}, 91),
            (2, {"x": 32, "y": 80, "w": 30, "h": 7}, 94),
        ])
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0]["box"], {"x": 22, "y": 79, "w": 56, "h": 8})
        self.assertEqual(clusters[0]["frames"], {0, 1, 2})

    def test_hour_schedule_covers_endpoints_before_denser_sampling(self):
        stamps = sample_schedule(3600, "deep")
        self.assertEqual(len(stamps), 60)
        self.assertLess(stamps[0], 1)
        self.assertGreater(stamps[1], 3599)
        self.assertAlmostEqual(stamps[2], 1800, delta=1)
        self.assertEqual(len(sample_schedule(3600, "standard")), 3)

    def test_budget_limit_still_covers_beginning_middle_and_end(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            source.touch()
            clock = [0]

            def sample(_source, _stamp, output, _size):
                Image.new("RGB", (160, 90), "black").save(output)
                clock[0] += 45

            with patch("overlay_cleanup._sample_frame", sample), \
                    patch("overlay_cleanup._text_boxes", return_value=([], [])), \
                    patch("overlay_cleanup.time.monotonic", lambda: clock[0]):
                report = suggest_text_masks(source, 3600)
            self.assertTrue(report["scan_budget_exhausted"])
            self.assertEqual(report["sampled_frames"], 3)
            self.assertLess(report["sample_times"][0], 1)
            self.assertGreater(report["sample_times"][-1], 3599)

    def test_manual_and_automatic_masks_merge_without_losing_manual_coverage(self):
        manual = [{"x": 5, "y": 5, "w": 8, "h": 5}]
        merged = merge_cleanup_regions(manual, [{"x": 10, "y": 7, "w": 9, "h": 5}])
        self.assertEqual(merged, [{"x": 5, "y": 5, "w": 14, "h": 7}])
        self.assertEqual(merge_cleanup_regions(manual, [{"x": 0, "y": 0, "w": 99, "h": 99}]), manual)
        self.assertEqual(normalize_masks([{"x": 2, "y": 80, "w": 96, "h": 8}])[0]["w"], 96)

    def test_whole_colored_badge_is_detected_but_static_scene_is_review_only(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index in range(8):
                image = Image.new("RGB", (640, 360), (20 + index * 15, 60 + index * 9, 160 - index * 10))
                drawing = ImageDraw.Draw(image)
                drawing.ellipse((35, 30, 113, 92), fill=(235, 25, 35))
                drawing.polygon([(56, 77), (74, 43), (92, 77)], fill="white")
                path = Path(directory) / f"{index}.png"
                image.save(path)
                paths.append(path)
            automatic, _ = persistent_graphic_regions(paths, list(range(8)))
            covering = [box for box in automatic if box["x"] * 6.4 <= 35 and box["y"] * 3.6 <= 30
                        and (box["x"] + box["w"]) * 6.4 >= 113
                        and (box["y"] + box["h"]) * 3.6 >= 92]
            self.assertTrue(covering, "Mask must include the colored badge, not just its internal symbol")
            static, review = persistent_graphic_regions([paths[0]] * 8, list(range(8)))
            self.assertEqual(static, [], "Stationary scenery alone does not prove an overlaid graphic")
            self.assertTrue(review)

    def test_cancellation_is_not_swallowed_by_best_effort_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            source.touch()
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                suggest_text_masks(source, 3600, check_cancelled=lambda: (_ for _ in ()).throw(RuntimeError("cancelled")))


@unittest.skipUnless(all(shutil.which(name) for name in ("ffmpeg", "ffprobe", "tesseract")),
                     "FFmpeg and Tesseract required for real cleanup quality verification")
class DeepCleanupVideoQualityTests(unittest.TestCase):
    def test_deep_removes_full_badge_and_late_wider_caption_before_new_logo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", 24)
            for index in range(48):
                seconds = index / 12
                background = (round(65 + 35 * math.sin(seconds * 1.7)),
                              round(95 + 30 * math.cos(seconds * 1.4)),
                              round(150 + 45 * math.sin(seconds * .9)))
                image = Image.new("RGB", (640, 360), background)
                drawing = ImageDraw.Draw(image)
                offset = round(45 * math.sin(seconds * 2))
                drawing.rectangle((220 + offset, 120, 300 + offset, 235), fill=(40, 160, 110))
                image.save(root / f"clean_{index:03d}.png")
                drawing.ellipse((35, 30, 113, 92), fill=(235, 25, 35))
                drawing.polygon([(56, 77), (74, 43), (92, 77)], fill="white")
                words = "OLD TV" if seconds < 3.5 else "OLD CHANNEL EVENING NEWS"
                drawing.text((73, 283), words, font=font, fill="black", stroke_width=2, stroke_fill="black")
                drawing.text((70, 280), words, font=font, fill="white")
                image.save(root / f"frame_{index:03d}.png")
            source, reference = root / "source.mp4", root / "reference.mp4"
            for prefix, destination in (("frame", source), ("clean", reference)):
                subprocess.run([
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "12",
                    "-i", str(root / (prefix + "_%03d.png")), "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(destination)
                ], check=True, capture_output=True, timeout=45)
            standard = suggest_text_masks(source, 4, mode="standard")
            deep = suggest_text_masks(source, 4, mode="deep")
            self.assertEqual(deep["sampled_frames"], 8)
            self.assertGreater(deep["text_region_count"], 0)
            self.assertGreater(deep["graphic_region_count"], 0)
            logo = Image.new("RGBA", (200, 70), (0, 0, 0, 0))
            ImageDraw.Draw(logo).rectangle((4, 4, 196, 66), fill=(250, 210, 30))
            logo.save(root / "channel.png")
            for mode, scan in (("standard", standard), ("deep", deep)):
                output = root / (mode + ".mp4")
                result = brand_full_video(source, output, root / "channel.png", cleanup_regions=scan["regions"],
                                          cleanup_mode=mode, logo_size=15)
                self.assertTrue(result["logo_added"])
                self.assertTrue(result["full_length"])
                media = probe_media(output)
                self.assertTrue(media["has_audio"])
                self.assertEqual((media["width"], media["height"]), (640, 360))
                self.assertAlmostEqual(media["duration"], probe_media(source)["duration"], delta=.3)

            def frame(path):
                payload = subprocess.run([
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "3.75", "-i", str(path),
                    "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"
                ], check=True, capture_output=True, timeout=30).stdout
                return Image.open(io.BytesIO(payload)).convert("RGB")

            clean = frame(reference)
            light, thorough = frame(root / "standard.mp4"), frame(root / "deep.mp4")
            def error(image, box):
                return sum(ImageStat.Stat(ImageChops.difference(clean.crop(box), image.crop(box))).mean) / 3
            for label, box in (("whole old colored logo", (35, 30, 114, 93)),
                               ("late expanded caption", (70, 280, 480, 316))):
                with self.subTest(region=label):
                    self.assertLess(error(thorough, box), error(light, box) * .35,
                                    "Deep cleanup must materially reduce old overlay pixels against the clean source")
            self.assertLess(error(thorough, (200, 120, 410, 235)), 4,
                            "Unmasked moving scene must retain its original full-resolution content")


@unittest.skipUnless(all(shutil.which(name) for name in ("ffmpeg", "ffprobe")),
                     "FFmpeg required for boundary repair and failure cleanup verification")
class DeepCleanupBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.addClassCleanup(cls.temporary.cleanup)
        # Every corner and edge, followed by two intentionally overlapping
        # masks. Moving detail makes both altered surroundings and boundary
        # colors visible; a uniform background could conceal these defects.
        cls.boxes = [
            (0, 0, 48, 30), (272, 0, 320, 30),
            (0, 210, 48, 240), (272, 210, 320, 240),
            (136, 0, 184, 24), (136, 216, 184, 240),
            (0, 100, 32, 140), (288, 100, 320, 140),
            (96, 103, 160, 132), (128, 113, 192, 142),
        ]
        cls.regions = [{"x": x / 3.2, "y": y / 2.4,
                        "w": (right - x) / 3.2, "h": (bottom - y) / 2.4}
                       for x, y, right, bottom in cls.boxes]
        for index in range(24):
            image = Image.new("RGB", (320, 240))
            drawing = ImageDraw.Draw(image)
            for y in range(0, 240, 8):
                for x in range(0, 320, 8):
                    shade = ((x // 8 + y // 8 + index // 3) % 2) * 18
                    drawing.rectangle((x, y, x + 7, y + 7),
                                      fill=(40 + shade, 98 + shade, 130 + shade))
            offset = index * 4
            drawing.line((offset, 0, offset + 80, 240), fill=(155, 175, 180), width=2)
            image.save(cls.root / f"clean_{index:03d}.png")
            for x, y, right, bottom in cls.boxes:
                drawing.rectangle((x, y, right - 1, bottom - 1), fill=(235, 12, 28))
            image.save(cls.root / f"source_{index:03d}.png")
        for prefix in ("clean", "source"):
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "12",
                "-i", str(cls.root / (prefix + "_%03d.png")),
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(cls.root / (prefix + ".mp4")),
            ], check=True, capture_output=True, timeout=30)

    @staticmethod
    def frame(path):
        payload = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", "1", "-i", str(path),
            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1",
        ], check=True, capture_output=True, timeout=30).stdout
        return Image.open(io.BytesIO(payload)).convert("RGB")

    def test_frame_boundaries_and_overlap_remove_old_graphics_without_new_color_artifacts(self):
        destination = self.root / "repaired.mp4"
        result = brand_full_video(self.root / "source.mp4", destination, None,
                                  cleanup_regions=self.regions, cleanup_mode="deep")
        self.assertTrue(result["audio"])
        self.assertAlmostEqual(result["duration"], 2, delta=.15)
        self.assertEqual((result["width"], result["height"]), (320, 240))
        clean, source, repaired = [self.frame(path) for path in
                                   (self.root / "clean.mp4", self.root / "source.mp4", destination)]

        def error(image, box):
            return sum(ImageStat.Stat(ImageChops.difference(clean.crop(box), image.crop(box))).mean) / 3

        for box in self.boxes:
            with self.subTest(box=box):
                red = lambda image: sum(r > 180 and r > g + 70 and r > b + 70
                                        for r, g, b in image.crop(box).getdata())
                self.assertLess(red(repaired), red(source) * .05,
                                "Boundary and overlapping old graphics must be erased")
                self.assertLess(error(repaired, box), error(source, box) * .65,
                                "Repair should reduce error against the real underlying moving scene")
        self.assertLess(error(repaired, (65, 165, 255, 195)), 4,
                        "Outside each repair patch, original moving texture must remain intact")
        magenta = sum(r > 180 and b > 180 and r > g + 60 and b > g + 60
                      for r, g, b in repaired.getdata())
        self.assertLess(magenta, 8,
                        "A missing context border must not introduce magenta triangles at frame edges")

    def test_encoder_failure_removes_private_repair_masks_and_partial_output(self):
        destination = self.root / "failed.mp4"
        repair_masks = []

        def fail_encoder(command, _duration, _progress):
            script = Path(command[command.index("-filter_complex_script") + 1])
            self.assertTrue(script.is_file(), "The private graph must remain available during encoding")
            graph = script.read_text(encoding="utf-8")
            repair_masks.extend(Path(path) for path in re.findall(r"removelogo=filename=([^,;]+)", graph))
            self.assertTrue(repair_masks, "Failure must occur after real bitmap generation")
            self.assertTrue(all(path.is_file() for path in repair_masks))
            Path(command[-1]).write_bytes(b"partial output")
            raise RuntimeError("forced encoder failure")

        with patch("brand_only.run_brand_encoder", fail_encoder), \
                self.assertRaisesRegex(RuntimeError, "forced encoder failure"):
            brand_full_video(self.root / "source.mp4", destination, None,
                             cleanup_regions=[{"x": 30, "y": 40, "w": 20, "h": 15}],
                             cleanup_mode="deep")
        self.assertFalse(destination.exists())
        self.assertTrue(all(not path.exists() and not path.parent.exists() for path in repair_masks))
        self.assertTrue((self.root / "source.mp4").is_file(), "Failure must preserve source footage")


if __name__ == "__main__":
    unittest.main()
