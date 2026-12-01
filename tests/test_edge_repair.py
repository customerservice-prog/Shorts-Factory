"""Real FFmpeg regression checks against clean, moving picture ground truth."""
import math
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageStat

import cleanup_render as repair


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for edge repair verification")
class EdgeRepairTests(unittest.TestCase):
    width, height, count = 320, 180, 12
    region = {"x": 31.25, "y": 100 / 3, "w": 31.25, "h": 250 / 9}
    logo_box = (100, 60, 200, 110)

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.addClassCleanup(cls.temporary.cleanup)

    @staticmethod
    def ffmpeg(*arguments, payload=None):
        return subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, arguments)],
            input=payload, capture_output=True, check=True, timeout=45).stdout

    @classmethod
    def encode(cls, frames, name):
        path = cls.root / f"{name}.mkv"
        cls.ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{cls.width}x{cls.height}",
                   "-r", "12", "-i", "pipe:0", "-c:v", "ffv1", "-pix_fmt", "yuv420p", path,
                   payload=b"".join(frame.tobytes() for frame in frames))
        return path

    @classmethod
    def frames(cls, path):
        raw = cls.ffmpeg("-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1")
        size = cls.width * cls.height * 3
        return [Image.frombytes("RGB", (cls.width, cls.height), raw[offset:offset + size])
                for offset in range(0, len(raw), size)]

    @classmethod
    def clean_frames(cls, kind):
        frames = []
        for index in range(cls.count):
            image = Image.new("RGB", (cls.width, cls.height))
            draw = ImageDraw.Draw(image)
            if kind in ("vertical", "moving", "chroma"):
                left, right = ((210, 30, 50), (30, 122, 50)) if kind == "chroma" else ((30, 90, 190), (210, 170, 50))
                position = 160 if kind != "moving" else 140 + round(30 * math.sin(index / 2))
                draw.rectangle((0, 0, position - 1, cls.height - 1), fill=left)
                draw.rectangle((position, 0, cls.width - 1, cls.height - 1), fill=right)
            elif kind == "horizontal":
                draw.rectangle((0, 0, cls.width - 1, 84), fill=(30, 190, 90))
                draw.rectangle((0, 85, cls.width - 1, cls.height - 1), fill=(210, 50, 170))
            elif kind == "texture":
                image.putdata([((x * 5 + y * 7 + index * 13) % 180 + 30,
                                (x * 13 + y * 3 + index * 9) % 180 + 30,
                                (x * 3 + y * 11 + index * 7) % 180 + 30)
                               for y in range(cls.height) for x in range(cls.width)])
            else:
                image.putdata([(int(30 + x * .5), int(40 + x * .25 + y * .3), int(180 - y * .5))
                               for y in range(cls.height) for x in range(cls.width)])
            frames.append(image)
        return frames

    @classmethod
    def source(cls, kind, timed=False):
        clean = cls.clean_frames(kind)
        dirty = [image.copy() for image in clean]
        for index, image in enumerate(dirty):
            if not timed or 3 <= index < 8:
                draw = ImageDraw.Draw(image)
                draw.rectangle((100, 60, 199, 109), fill=(240, 20, 30))
                draw.text((105, 75), "OLD LOGO", fill="white")
        return cls.encode(clean, kind + "-clean"), cls.encode(dirty, kind + "-dirty")

    @classmethod
    def render(cls, source, name, *, regions=None, old=False):
        regions = [cls.region] if regions is None else regions
        if old:
            # The actual previous bitmap-only implementation and its 48-pixel
            # kernel, not just the new renderer with directional work omitted.
            with patch.object(repair, "_DIRECTIONAL_KERNEL", 48), \
                    patch.object(repair, "_directional_filter", return_value=""):
                graph = repair.cleanup_filter_graph(regions, cls.width, cls.height, cls.root / name)
        else:
            graph = repair.cleanup_filter_graph(regions, cls.width, cls.height, cls.root / name)
        destination = cls.root / (name + ".mkv")
        started = time.monotonic()
        cls.ffmpeg("-i", source, "-filter_complex_threads", "2", "-filter_complex", ";".join(graph),
                   "-map", "[cleaned_source]", "-c:v", "ffv1", "-pix_fmt", "yuv420p", destination)
        return cls.frames(destination), time.monotonic() - started

    @staticmethod
    def error(actual, expected, box):
        values = [sum(ImageStat.Stat(ImageChops.difference(a.crop(box), b.crop(box))).mean) / 3
                  for a, b in zip(actual, expected)]
        return sum(values) / len(values)

    def test_sharp_edges_gradient_and_motion_improve_against_old_kernel(self):
        for kind in ("vertical", "horizontal", "gradient", "moving", "chroma"):
            with self.subTest(kind=kind):
                clean_path, source = self.source(kind)
                clean = self.frames(clean_path)
                old, _ = self.render(source, kind + "-old", old=True)
                new, _ = self.render(source, kind + "-new")
                old_error = self.error(old, clean, self.logo_box)
                new_error = self.error(new, clean, self.logo_box)
                self.assertLess(new_error, old_error * .75,
                                f"{kind}: new {new_error:.3f}, old {old_error:.3f}")
                self.assertEqual(len(new), self.count, "Do not change the video's frame count")

    def test_ambiguous_moving_texture_does_not_materially_regress(self):
        clean_path, source = self.source("texture")
        clean = self.frames(clean_path)
        old, _ = self.render(source, "texture-old", old=True)
        new, _ = self.render(source, "texture-new")
        self.assertLessEqual(self.error(new, clean, self.logo_box),
                             self.error(old, clean, self.logo_box) * 1.08 + .5,
                             "The faster fallback must not buy speed by damaging complex texture")

    def test_timing_and_unselected_picture_are_unchanged(self):
        _, source = self.source("moving", timed=True)
        original = self.frames(source)
        selected = [{**self.region, "start": .25, "end": .65}]
        new, _ = self.render(source, "timed", regions=selected)
        for index, (actual, expected) in enumerate(zip(new, original)):
            if not 3 <= index < 8:
                self.assertIsNone(ImageChops.difference(actual, expected).getbbox(),
                                  "Inactive intervals must bypass all cleanup")
            for box in ((0, 0, 90, 180), (210, 0, 320, 180), (0, 0, 320, 50), (0, 120, 320, 180)):
                self.assertIsNone(ImageChops.difference(actual.crop(box), expected.crop(box)).getbbox(),
                                  "Only the selected repair patch may change")

    def test_corner_without_opposite_context_keeps_exact_original_bitmap_path(self):
        source = self.encode(self.clean_frames("texture"), "corner-source")
        regions = [{"x": 0, "y": 0, "w": 20, "h": 15}]
        old, _ = self.render(source, "corner-old", regions=regions, old=True)
        new, _ = self.render(source, "corner-new", regions=regions)
        self.assertTrue(all(ImageChops.difference(a, b).getbbox() is None for a, b in zip(old, new)))
        self.assertEqual(repair._directional_filter(0, 0, 20, 20, 32, 32, {}), "")

    def test_expensive_pass_and_final_composite_are_bounded_and_time_gated(self):
        region = {**self.region, "start": 1, "end": 2}
        graph = ";".join(repair.cleanup_filter_graph([region], 1920, 1080, self.root / "bounded"))
        self.assertEqual(graph.count("geq="), 1)
        self.assertEqual(graph.count(":enable='gte(t,1.000)*lt(t,2.000)'"), 3)
        with Image.open(self.root / "bounded" / "repair-00.png") as bitmap:
            self.assertLessEqual(bitmap.width, 420)
            self.assertLessEqual(bitmap.height, 128)
        self.assertIn("scale=iw:ih:flags=neighbor", graph)
        self.assertGreaterEqual(repair.CLEANUP_RENDER_REVISION, 3)

    def test_conflicting_edges_keep_bitmap_pixels_without_chroma_roundtrip_damage(self):
        image = Image.new("RGB", (32, 32), (80, 120, 180))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 4, 31, 7), fill="red")
        draw.rectangle((0, 24, 31, 27), fill="blue")
        draw.rectangle((4, 8, 7, 23), fill="green")
        draw.rectangle((24, 8, 27, 23), fill="magenta")
        original = self.ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "32x32",
                               "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1",
                               payload=image.tobytes())
        filtered = self.ffmpeg("-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "32x32",
                               "-i", "pipe:0", "-vf", repair._directional_filter(8, 8, 23, 23, 32, 32, {})[1:],
                               "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1", payload=original)
        self.assertEqual(filtered, original,
                         "Conflicting directions must retain the bitmap, including its chroma samples")


if __name__ == "__main__":
    unittest.main()
