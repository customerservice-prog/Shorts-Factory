"""Protect a configured existing channel logo from automatic graphic repair.

This is a placement exemption, not logo recognition. The selected profile's
canvas aspect ratio, size and corner must describe the existing logo. Both its
original placement and its placement under the current crop settings are
protected; a new crop itself can still remove source pixels.
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageStat, UnidentifiedImageError

from brand_only import POSITIONS
from cleanup_render import _even_bounds
from overlay_cleanup import normalize_masks


def protected_logo_rectangles(*, logo_path, frame_width, frame_height,
                              position="top_right", logo_size=30,
                              crop_top=0, crop_bottom=0):
    """Return source-pixel rectangles matching full-video logo placement.

    The full renderer chooses logo width and margin from the original width,
    rounds logo height to an even value with FFmpeg's ``scale=W:-2``, then
    places it on the cropped, even-sized frame. Inverse crop mapping brings
    that rectangle back to the coordinates used by cleanup masks. The original
    uncropped rectangle also remains protected when new crop settings are used.
    """
    if (any(type(value) is not int or value < 96 for value in (frame_width, frame_height))
            or position not in POSITIONS):
        raise ValueError("Existing-logo preservation requires valid video dimensions and placement.")
    if type(logo_size) is not int or not 15 <= logo_size <= 40:
        raise ValueError("Existing-logo preservation requires a logo size from 15% to 40%.")
    if (any(type(value) is not int or not 0 <= value <= 25 for value in (crop_top, crop_bottom))
            or crop_top + crop_bottom > 40):
        raise ValueError("Existing-logo preservation requires valid edge crop settings.")
    try:
        path = Path(logo_path)
        if not path.is_file() or path.is_symlink():
            raise ValueError("Selected channel logo is unavailable.")
        with Image.open(path) as logo:
            image_width, image_height = logo.size
        if image_width <= 0 or image_height <= 0:
            raise ValueError("Selected channel logo has invalid dimensions.")
    except (TypeError, OSError, UnidentifiedImageError) as exc:
        raise ValueError("Selected channel logo is unavailable for preservation.") from exc

    logo_width = max(58, min(1200, int(frame_width * logo_size / 100)))
    # FFmpeg's -2 dimension uses nearest rounding to a multiple of two.
    logo_height = max(2, 2 * ((image_height * logo_width + image_width) // (2 * image_width)))
    margin = max(12, int(frame_width * .035))
    base_width = frame_width // 2 * 2
    rectangles = []
    for top_crop, bottom_crop in ((0, 0), (crop_top, crop_bottom)):
        if top_crop or bottom_crop:
            cropped_height = frame_height * (100 - top_crop - bottom_crop) // 200 * 2
            source_offset = frame_height * top_crop // 200 * 2
        else:
            cropped_height = frame_height // 2 * 2
            source_offset = 0
        left = margin if position.endswith("left") else base_width - logo_width - margin
        top = margin if position.startswith("top") else cropped_height - logo_height - margin
        # Only the visible portion of an unusually tall logo can be protected.
        rectangle = (max(0, left), source_offset + max(0, top),
                     min(base_width, left + logo_width),
                     source_offset + min(cropped_height, top + logo_height))
        if rectangle[2] <= rectangle[0] or rectangle[3] <= rectangle[1]:
            raise ValueError("Selected logo placement does not intersect the video.")
        if rectangle not in rectangles:
            rectangles.append(rectangle)
    return rectangles


def automatic_regions_around_protected_logo(automatic, *, logo_path, frame_width,
                                           frame_height, position="top_right",
                                           logo_size=30, crop_top=0, crop_bottom=0):
    """Exclude automatic repairs that could touch a configured existing logo.

    Keep manual selections separate: they are an explicit override. Because
    rectangle-union merging can grow a safe box across a protected area, callers
    should filter their merged candidate list, then restore original manual
    selections with ``merge_cleanup_regions(manual, safe_candidates)``.

    Missing logo geometry raises ValueError so the caller can skip automatic
    repair and report that preservation could not be established. Input masks
    are never modified. Repair padding/even alignment is checked conservatively
    for both cleanup modes; a two-pixel guard covers overlay chroma alignment.
    """
    masks = normalize_masks(automatic)
    if not masks:
        return []
    protected = protected_logo_rectangles(logo_path=logo_path, frame_width=frame_width,
        frame_height=frame_height, position=position, logo_size=logo_size,
        crop_top=crop_top, crop_bottom=crop_bottom)
    retained = []
    for mask in masks:
        x, y, width, height = _even_bounds(mask, frame_width, frame_height)
        if any(x < right + 2 and x + width > left - 2 and
               y < bottom + 2 and y + height > top - 2
               for left, top, right, bottom in protected):
            continue
        retained.append(mask)
    return retained


def recognize_existing_logo(frame_paths, frame_times, logo_path):
    """Conservatively recognize a saved, opaque detailed logo in any corner.

    This supplements configured placement protection. It does not claim to
    identify recolored, animated, translucent or substantially different logos.
    Two sampled frames must match; plain colored assets are not distinctive
    enough for automatic recognition. Results preserve evidence timestamps.
    """
    if len(frame_paths) < 2:
        return []
    try:
        with Image.open(logo_path) as opened:
            template = opened.convert("RGBA")
    except (OSError, ValueError):
        return []
    alpha = template.getchannel("A").point(lambda value: 255 if value >= 240 else 0)
    if ImageStat.Stat(alpha).mean[0] < 255 * .12:
        return []
    if max(ImageStat.Stat(template.convert("RGB"), mask=alpha).stddev) < 35:
        return []
    sample_ids = sorted(set((0, len(frame_paths) // 2, len(frame_paths) - 1)))
    observations = []
    for frame_id in sample_ids:
        with Image.open(frame_paths[frame_id]) as opened:
            frame = opened.convert("RGB")
            frame.thumbnail((480, 480), Image.Resampling.LANCZOS)
        width, height = frame.size
        margin = round(width * .035)
        best = None
        for percent in range(15, 41):
            logo_width = max(8, round(width * percent / 100))
            logo_height = max(4, round(template.height * logo_width / template.width))
            if logo_height + margin >= height:
                continue
            scaled = template.resize((logo_width, logo_height), Image.Resampling.LANCZOS)
            opaque = scaled.getchannel("A").point(lambda value: 255 if value >= 245 else 0)
            rgb = scaled.convert("RGB")
            for left in (margin, width - logo_width - margin):
                for top in (margin, height - logo_height - margin):
                    for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                        x, y = left + dx, top + dy
                        patch = frame.crop((x, y, x + logo_width, y + logo_height))
                        error = sum(ImageStat.Stat(ImageChops.difference(rgb, patch), mask=opaque).mean) / 3
                        if error <= 16 and (best is None or error < best[0]):
                            best = (error, {"x": x / width * 100, "y": y / height * 100,
                                            "w": logo_width / width * 100, "h": logo_height / height * 100})
        if best:
            observations.append((frame_id, best[1], best[0]))
    results = []
    for frame_id, box, error in observations:
        matching = [(other_id, other_error) for other_id, other, other_error in observations
                    if all(abs(other[key] - box[key]) <= 2 for key in ("x", "y", "w", "h"))]
        if len(matching) < 2 or any(all(abs(previous[key] - box[key]) <= 2
                                      for key in ("x", "y", "w", "h")) for previous in results):
            continue
        results.append({**{key: round(value, 2) for key, value in box.items()},
                        "confidence": round(100 - max(value for _, value in matching)),
                        "evidence_frames": len(matching),
                        "start": min(frame_times[index] for index, _ in matching),
                        "end": max(frame_times[index] for index, _ in matching)})
    return results
