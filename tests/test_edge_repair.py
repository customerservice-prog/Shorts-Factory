"""Real FFmpeg regression checks against clean, moving picture ground truth."""
import math
import random
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

import cleanup_render as repair


# Frozen deployed fa5814a direction rule for a meaningful regression control.
def _revision3_directional_filter(left, top, right, bottom, width, height, region):
    """Continue matching opposite edges, retaining bitmap repair elsewhere.

    Work only on the bounded patch, in 4:4:4 so the colour probes use identical
    coordinates in every plane. Compare all three channels to avoid choosing
    the wrong direction at a chroma-only edge. The same decision is made for
    each output plane. Sampling two pixels beyond the bitmap also avoids its
    antialiasing edge. When neither opposite pair is clean, do no extra work.
    """
    lx, ty, rx, by = left - 2, top - 2, right + 2, bottom + 2
    vertical = ty >= 0 and by < height
    horizontal = lx >= 0 and rx < width
    if not (vertical or horizontal):
        return ""
    difference_v = "+".join(f"abs({plane}(X,{ty})-{plane}(X,{by}))"
                            for plane in ("lum", "cb", "cr"))
    difference_h = "+".join(f"abs({plane}({lx},Y)-{plane}({rx},Y))"
                            for plane in ("lum", "cb", "cr"))
    fill_v = f"(p(X,{ty})*({by}-Y)+p(X,{by})*(Y-{ty}))/{by-ty}"
    fill_h = f"(p({lx},Y)*({rx}-X)+p({rx},Y)*(X-{lx}))/{rx-lx}"
    # A 40/765 combined colour difference allows gentle gradients while
    # rejecting strong conflicting boundaries and leaving the bitmap fallback.
    if vertical and horizontal:
        body = (f"st(0,{difference_v});st(1,{difference_h});"
                f"if(lte(min(ld(0),ld(1)),40),"
                f"if(lte(ld(0),ld(1)),{fill_v},{fill_h}),p(X,Y))")
    else:
        difference, fill = (difference_v, fill_v) if vertical else (difference_h, fill_h)
        body = f"if(lte({difference},40),{fill},p(X,Y))"
    expression = (f"if(between(X,{left},{right})*between(Y,{top},{bottom}),"
                  f"{body},p(X,Y))")
    planes = ":".join(f"{name}='{expression}'" for name in ("lum", "cb", "cr"))
    # Returning to the source chroma format before overlay leaves every pixel
    # outside the selected patch on the untouched full-resolution base stream.
    return (f",scale=iw:ih:flags=neighbor,format=yuv444p,geq={planes}:interpolation=nearest"
            + repair.mask_enable(region) + ",scale=iw:ih:flags=neighbor,format=yuv420p")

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
        if kind in ("wood", "brick"):
            # A textured surface translated across the frame, with fixed
            # grain on the surface rather than unrelated noise each frame.
            rng = random.Random(931 if kind == "wood" else 8402)
            base = Image.new("RGB", (440, 250))
            data = []
            for y in range(250):
                for x in range(440):
                    if kind == "wood":
                        noise = rng.randrange(-18, 19)
                        grain = 20 * math.sin(x * .22 + math.sin(y * .07) * 3) + 13 * math.sin(x * .053 + y * .033)
                        color = (124 + grain + noise, 101 + grain * .7 + noise, 67 + grain * .4 + noise)
                    else:
                        noise = rng.randrange(-13, 14)
                        grain = 9 * math.sin(x / 7) + 5 * math.sin((x + y) / 19)
                        mortar = y % 24 < 3 or (x + (y // 24 % 2) * 28) % 56 < 3
                        color = ((126 + noise, 112 + noise, 94 + noise) if mortar else
                                 (145 + noise + grain, 76 + noise + grain * .5, 47 + noise))
                    data.append(tuple(max(0, min(255, int(value))) for value in color))
            base.putdata(data)
            base = base.filter(ImageFilter.GaussianBlur(.65 if kind == "wood" else .5))
            return [base.crop((index * 5, 20 + index, cls.width + index * 5, cls.height + 20 + index))
                    for index in range(cls.count)]
        frames = []
        noise_rng = random.Random(20261202)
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
            elif kind in ("checker", "diagonal"):
                def surface(x, y):
                    x, y = x + index * 2, y + index
                    if kind == "checker":
                        return (50, 95, 145) if (x // 10 + y // 10) % 2 else (195, 160, 65)
                    return (35, 120, 155) if (x + 2 * y) % 18 < 9 else (210, 180, 70)
                image.putdata([surface(x, y) for y in range(cls.height) for x in range(cls.width)])
            elif kind.startswith("noise"):
                amplitude = int(kind[-1])
                data = []
                for y in range(cls.height):
                    for x in range(cls.width):
                        color = (30, 90, 190) if x < 160 else (210, 170, 50)
                        noise = noise_rng.randint(-amplitude, amplitude)
                        data.append(tuple(value + noise for value in color))
                image.putdata(data)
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
    def render(cls, source, name, *, regions=None, old=False, previous=False, threads=2):
        regions = [cls.region] if regions is None else regions
        if old:
            # The actual previous bitmap-only implementation and its 48-pixel
            # kernel, not just the new renderer with directional work omitted.
            with patch.object(repair, "_DIRECTIONAL_KERNEL", 48), \
                    patch.object(repair, "_directional_filter", return_value=""):
                graph = repair.cleanup_filter_graph(regions, cls.width, cls.height, cls.root / name)
        elif previous:
            with patch.object(repair, "_DIRECTIONAL_KERNEL", 32), \
                    patch.object(repair, "_directional_filter", _revision3_directional_filter):
                graph = repair.cleanup_filter_graph(regions, cls.width, cls.height, cls.root / name)
        else:
            graph = repair.cleanup_filter_graph(regions, cls.width, cls.height, cls.root / name)
        destination = cls.root / (name + ".mkv")
        started = time.monotonic()
        # Complex approved timelines can exceed a single OS argument's size.
        script = cls.root / (name + ".ffgraph")
        script.write_text(";".join(graph), encoding="utf-8")
        cls.ffmpeg("-i", source, "-filter_complex_threads", str(threads), "-filter_complex_script", script,
                   "-map", "[cleaned_source]", "-c:v", "ffv1", "-pix_fmt", "yuv420p", destination)
        return cls.frames(destination), time.monotonic() - started

    @staticmethod
    def error(actual, expected, box):
        values = [sum(ImageStat.Stat(ImageChops.difference(a.crop(box), b.crop(box))).mean) / 3
                  for a, b in zip(actual, expected)]
        return sum(values) / len(values)

    @staticmethod
    def metrics(actual, expected, box, shift=(0, 0)):
        """Signed residuals retain sign flips that absolute-error maps hide."""
        residuals = [[a - b for a, b in zip(frame.crop(box).tobytes(), clean.crop(box).tobytes())]
                     for frame, clean in zip(actual, expected)]
        errors = [sum(map(abs, residual)) / len(residual) for residual in residuals]
        width, height = box[2] - box[0], box[3] - box[1]
        dx, dy = shift
        indexes = [(y * width + x) * 3 + channel for y in range(height - dy)
                   for x in range(width - dx) for channel in range(3)]
        offset = (dy * width + dx) * 3
        temporal = [sum(abs(current[index] - previous[index + offset]) for index in indexes) / len(indexes)
                    for previous, current in zip(residuals, residuals[1:])]
        return {"mae": sum(errors) / len(errors), "worst": max(errors),
                "temporal": sum(temporal) / len(temporal)}

    def test_sharp_edges_gradient_and_motion_improve_against_old_kernel(self):
        for kind in ("vertical", "horizontal", "gradient", "moving", "chroma"):
            with self.subTest(kind=kind):
                clean_path, source = self.source(kind)
                clean = self.frames(clean_path)
                old, _ = self.render(source, kind + "-old", old=True)
                previous, _ = self.render(source, kind + "-previous", previous=True)
                new, _ = self.render(source, kind + "-new")
                old_error = self.error(old, clean, self.logo_box)
                new_error = self.error(new, clean, self.logo_box)
                self.assertLess(new_error, old_error * .75,
                                f"{kind}: new {new_error:.3f}, old {old_error:.3f}")
                self.assertLessEqual(new_error, self.error(previous, clean, self.logo_box) + .05,
                                     "Preserve deployed edge quality within 0.05 RGB levels")
                self.assertEqual(len(new), self.count, "Do not change the video's frame count")

    def test_ambiguous_moving_textures_keep_original_bitmap_quality_and_temporal_behavior(self):
        for kind in ("texture", "wood", "brick", "checker", "diagonal"):
            with self.subTest(kind=kind):
                clean_path, source = self.source(kind)
                clean = self.frames(clean_path)
                old, _ = self.render(source, kind + "-old", old=True)
                new, _ = self.render(source, kind + "-new")
                self.assertEqual(len(new), self.count)
                # These deliberately ambiguous borders must reject the
                # directional guess, not merely accept a looser error limit.
                for frame, original in zip(new, old):
                    self.assertIsNone(ImageChops.difference(frame, original).getbbox())
                shift = (5, 1) if kind in ("wood", "brick") else (2, 1) if kind in ("checker", "diagonal") else (0, 0)
                self.assertEqual(self.metrics(new, clean, self.logo_box, shift),
                                 self.metrics(old, clean, self.logo_box, shift))

    def test_small_luminance_noise_does_not_switch_between_sharp_and_blurred_repairs(self):
        for amplitude in (1, 2, 3):
            with self.subTest(amplitude=amplitude):
                kind = f"noise{amplitude}"
                clean_path, source = self.source(kind)
                clean = self.frames(clean_path)
                old, _ = self.render(source, kind + "-old", old=True)
                previous, _ = self.render(source, kind + "-previous", previous=True)
                new, _ = self.render(source, kind + "-new")
                before, deployed, after = [self.metrics(frames, clean, self.logo_box)
                                           for frames in (old, previous, new)]
                self.assertEqual(len(new), self.count)
                self.assertLess(after["mae"], before["mae"] * .6)
                self.assertLess(after["worst"], before["worst"] * .6)
                self.assertLessEqual(after["temporal"], before["temporal"] + .35,
                                     "Allow sub-level quantization noise, not whole-patch switching")
                self.assertLessEqual(after["temporal"], deployed["temporal"] + .1)

    def test_row_context_is_reset_for_every_frame_and_thread_slice(self):
        texture, edge = self.clean_frames("texture"), self.clean_frames("vertical")
        frames = [texture[index] if index % 2 else edge[index] for index in range(self.count)]
        for image in frames:
            ImageDraw.Draw(image).rectangle((100, 60, 199, 109), fill=(240, 20, 30))
        source = self.encode(frames, "alternating-context")
        reference, _ = self.render(source, "single-thread", threads=1)
        for threads in (2, 4):
            actual, _ = self.render(source, f"threads-{threads}", threads=threads)
            self.assertEqual(len(actual), self.count)
            self.assertTrue(all(ImageChops.difference(a, b).getbbox() is None
                                for a, b in zip(actual, reference)))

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
        self.assertGreaterEqual(repair.CLEANUP_RENDER_REVISION, 4)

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
