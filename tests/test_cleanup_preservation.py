import copy
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cleanup_preservation import automatic_regions_around_protected_logo, protected_logo_rectangles
from brand_only import brand_full_video
from overlay_cleanup import merge_cleanup_regions


class ExistingLogoPreservationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.logo = Path(self.directory.name) / "channel.png"
        Image.new("RGBA", (200, 100), (40, 200, 90, 255)).save(self.logo)
        self.settings = dict(logo_path=self.logo, frame_width=1000, frame_height=800,
                             logo_size=30, position="top_right")

    def test_all_corners_match_renderer_width_margin_and_aspect(self):
        expected = {
            "top_left": (35, 35, 335, 185),
            "top_right": (665, 35, 965, 185),
            "bottom_left": (35, 615, 335, 765),
            "bottom_right": (665, 615, 965, 765),
        }
        for position, rectangle in expected.items():
            with self.subTest(position=position):
                self.assertEqual(protected_logo_rectangles(**{**self.settings, "position": position}),
                                 [rectangle])
                left, top, _, _ = rectangle
                own = {"x": (left + 10) / 10, "y": (top + 10) / 8, "w": 5, "h": 5}
                other = {"x": 45, "y": 45, "w": 8, "h": 5}
                self.assertEqual(automatic_regions_around_protected_logo([own, other],
                                 **{**self.settings, "position": position}), [other])

    def test_new_crop_protects_original_and_inverse_cropped_positions(self):
        cropped = {**self.settings, "position": "bottom_left", "crop_top": 10, "crop_bottom": 20}
        self.assertEqual(protected_logo_rectangles(**cropped),
                         [(35, 615, 335, 765), (35, 455, 335, 605)])
        old_placement = {"x": 5, "y": 80, "w": 6, "h": 5}
        new_placement = {"x": 5, "y": 60, "w": 6, "h": 5}
        other = {"x": 80, "y": 40, "w": 8, "h": 5}
        self.assertEqual(automatic_regions_around_protected_logo(
            [old_placement, new_placement, other], **cropped), [other])
        self.assertEqual(protected_logo_rectangles(**{**cropped, "position": "top_right"}),
                         [(665, 35, 965, 185), (665, 115, 965, 265)])

    def test_even_dimensions_and_logo_width_clamps_match_renderer(self):
        Image.new("RGBA", (201, 101), "green").save(self.logo)
        self.assertEqual(protected_logo_rectangles(**{**self.settings, "frame_width": 321,
            "frame_height": 601, "position": "bottom_right", "crop_top": 10, "crop_bottom": 15}),
            [(212, 540, 308, 588), (212, 450, 308, 498)])
        Image.new("RGBA", (200, 100), "green").save(self.logo)
        self.assertEqual(protected_logo_rectangles(**{**self.settings, "frame_width": 96,
            "frame_height": 96, "logo_size": 15}), [(26, 12, 84, 42)])
        self.assertEqual(protected_logo_rectangles(**{**self.settings, "frame_width": 7680,
            "frame_height": 4320, "logo_size": 40}), [(6212, 268, 7412, 868)])

    def test_repair_padding_cannot_cross_into_logo(self):
        # The raw box ends at x=663 before the logo's x=665 edge; the actual
        # repair expands to an even x=666 edge and must still be excluded.
        near = {"x": 64.3, "y": 5, "w": 2, "h": 5}
        far = {"x": 60, "y": 5, "w": 2, "h": 5}
        before = copy.deepcopy([near, far])
        self.assertEqual(automatic_regions_around_protected_logo([near, far], **self.settings), [far])
        self.assertEqual([near, far], before, "Protection must not mutate caller selections")

    def test_merged_region_is_checked_and_manual_override_is_restored(self):
        manual = [{"x": 50, "y": 0, "w": 10, "h": 30}]
        automatic = [{"x": 50, "y": 0, "w": 45, "h": 2}]
        # Each raw region misses the logo; their bounding union would erase it.
        self.assertEqual(automatic_regions_around_protected_logo(automatic, **self.settings), automatic)
        combined = merge_cleanup_regions(manual, automatic)
        safe = automatic_regions_around_protected_logo(combined, **self.settings)
        self.assertEqual(safe, [])
        self.assertEqual(merge_cleanup_regions(manual, safe), manual)
        explicit_override = [{"x": 70, "y": 8, "w": 8, "h": 6}]
        safe = automatic_regions_around_protected_logo(
            merge_cleanup_regions(explicit_override, automatic), **self.settings)
        restored = merge_cleanup_regions(explicit_override, safe)
        self.assertIn(explicit_override[0], restored, "A manual mask remains an explicit override")

    def test_missing_logo_or_invalid_geometry_never_silently_disables_protection(self):
        automatic = [{"x": 70, "y": 8, "w": 8, "h": 6}]
        for change in ({"logo_path": None}, {"logo_path": self.logo.with_name("missing.png")},
                       {"frame_width": 0}, {"position": "center"}, {"logo_size": 99},
                       {"crop_top": 25, "crop_bottom": 25}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                automatic_regions_around_protected_logo(automatic, **{**self.settings, **change})
        self.logo.write_text("invalid image")
        with self.assertRaises(ValueError):
            automatic_regions_around_protected_logo(automatic, **self.settings)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_protected_rectangle_matches_actual_cropped_brand_renderer_pixels(self):
        root = Path(self.directory.name)
        source, output = root / "source.mp4", root / "branded.mp4"
        Image.new("RGBA", (73, 41), (20, 240, 20, 255)).save(self.logo)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=320x600:r=5:d=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source)],
            check=True, capture_output=True, timeout=30)
        brand_full_video(source, output, self.logo, position="bottom_right",
                         logo_size=30, crop_top=10, crop_bottom=20)
        image_bytes = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(output), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
            check=True, capture_output=True, timeout=30).stdout
        with Image.open(io.BytesIO(image_bytes)) as image:
            image = image.convert("RGB")
        mask = Image.new("L", image.size)
        mask.putdata([255 if g > r + 70 and g > b + 70 else 0 for r, g, b in image.getdata()])
        actual = mask.getbbox()
        self.assertIsNotNone(actual)
        settings = {**self.settings, "frame_width": 320, "frame_height": 600,
                    "position": "bottom_right", "crop_top": 10, "crop_bottom": 20}
        left, top, right, bottom = protected_logo_rectangles(**settings)[-1]
        expected = (left, top - 60, right, bottom - 60)
        for measured, configured in zip(actual, expected):
            self.assertAlmostEqual(measured, configured, delta=2)
        actual_source_box = {"x": actual[0] / 3.2, "y": (actual[1] + 60) / 6,
                             "w": (actual[2] - actual[0]) / 3.2,
                             "h": (actual[3] - actual[1]) / 6}
        self.assertEqual(automatic_regions_around_protected_logo([actual_source_box], **settings), [])


if __name__ == "__main__":
    unittest.main()
