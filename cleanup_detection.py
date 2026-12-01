"""Small CPU-only geometry and temporal evidence helpers for overlay cleanup."""
import math

from PIL import Image, ImageChops, ImageFilter, ImageStat


def rectangle_union(boxes):
    left = min(box["x"] for box in boxes)
    top = min(box["y"] for box in boxes)
    right = max(box["x"] + box["w"] for box in boxes)
    bottom = max(box["y"] + box["h"] for box in boxes)
    return {"x": left, "y": top, "w": right - left, "h": bottom - top}


def intersection_area(a, b):
    return max(0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])) * max(
        0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))


def sample_schedule(duration, mode):
    """Cover both ends and the middle early, then fill the largest time gaps."""
    if mode == "standard":
        return [round(min(max(.05, duration * p), max(.05, duration - .15)), 3)
                for p in (.12, .48, .84)]
    count = min(60, max(8, math.ceil(duration / 60)))
    start, end = min(.15, duration * .03), max(0, duration - min(.15, duration * .03))
    selected = [start, end]
    while len(selected) < count:
        ordered = sorted(selected)
        left, right = max(zip(ordered, ordered[1:]), key=lambda pair: pair[1] - pair[0])
        selected.append((left + right) / 2)
    return [round(stamp, 3) for stamp in selected]


def merge_text_observations(observations):
    """Track text positions and union every observed extent, not just the first."""
    clusters = []
    for frame_id, box, confidence in observations:
        match = None
        for cluster in clusters:
            current = cluster["box"]
            vertical = min(current["y"] + current["h"], box["y"] + box["h"]) - max(current["y"], box["y"])
            horizontal = min(current["x"] + current["w"], box["x"] + box["w"]) - max(current["x"], box["x"])
            same_line = vertical >= min(current["h"], box["h"]) * .45
            if same_line and horizontal >= -1.4:
                match = cluster
                break
        if match is None:
            clusters.append({"box": dict(box), "frames": {frame_id}, "confidence": confidence,
                             "observations": {frame_id: dict(box)}})
        else:
            match["box"] = rectangle_union([match["box"], box])
            match["frames"].add(frame_id)
            match["confidence"] = max(match["confidence"], confidence)
            match["observations"][frame_id] = rectangle_union(
                [match["observations"][frame_id], box]) if frame_id in match["observations"] else dict(box)
    return clusters


def timed_candidate_regions(candidate, sample_times, duration):
    """Map observed positions to local time windows, never across absent samples.

    Boundaries halfway between samples are estimates, not exact scene cuts.
    A changing position gets a separate rectangle rather than erasing the whole
    trail. Identical neighbouring rectangles are compacted into one interval.
    """
    ordered = sorted((stamp, index) for index, stamp in enumerate(sample_times))
    regions = []
    observations = candidate.get("observations") or {}
    for index, (stamp, frame_id) in enumerate(ordered):
        if frame_id not in candidate["frames"]:
            continue
        start = 0 if index == 0 else (ordered[index - 1][0] + stamp) / 2
        end = duration if index + 1 == len(ordered) else (stamp + ordered[index + 1][0]) / 2
        if end - start < .01:
            continue
        box = observations.get(frame_id, candidate.get("box", candidate))
        geometry = {key: round(box[key], 2) for key in ("x", "y", "w", "h")}
        previous = regions[-1] if regions else None
        # A stationary caption line often produces alternating partial-word
        # OCR boxes. Compact its common baseline and left/right/centre anchor;
        # otherwise an hour's identical footer creates dozens of costly FFmpeg
        # branches. Actual displaced positions and absent samples remain split.
        stationary_text = False
        if previous and candidate.get("type") == "text":
            same_baseline = abs(previous["y"] + previous["h"] - geometry["y"] - geometry["h"]) < 1.5
            height_close = abs(previous["h"] - geometry["h"]) < 3
            overlap = intersection_area(previous, geometry) / max(1, min(
                previous["w"] * previous["h"], geometry["w"] * geometry["h"]))
            anchors = (abs(previous["x"] - geometry["x"]),
                       abs(previous["x"] + previous["w"] - geometry["x"] - geometry["w"]),
                       abs(previous["x"] + previous["w"] / 2 - geometry["x"] - geometry["w"] / 2))
            stationary_text = same_baseline and height_close and overlap >= .72 and min(anchors) < 2
        if (previous and abs(previous["end"] - start) < .005 and (stationary_text or
                all(abs(previous[key] - geometry[key]) < .8 for key in ("x", "y", "w", "h")))):
            previous.update(rectangle_union([previous, geometry]), end=round(end, 3))
        else:
            regions.append({**geometry, "start": round(start, 3), "end": round(end, 3)})
    return regions


def _components(binary):
    """Eight-connected components on a modest analysis image, without NumPy."""
    width, height = binary.size
    pixels = bytearray(binary.tobytes())
    components = []
    for start, value in enumerate(pixels):
        if not value:
            continue
        pixels[start] = 0
        stack = [start]
        left = right = start % width
        top = bottom = start // width
        count = 0
        while stack:
            at = stack.pop()
            x, y = at % width, at // width
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            count += 1
            for yy in range(max(0, y - 1), min(height, y + 2)):
                for xx in range(max(0, x - 1), min(width, x + 2)):
                    neighbor = yy * width + xx
                    if pixels[neighbor]:
                        pixels[neighbor] = 0
                        stack.append(neighbor)
        if count >= 20:
            components.append((left, top, right + 1, bottom + 1, count))
    return components


def _persistent_group(images, frame_ids):
    width, height = images[0].size
    low = high = images[0]
    edge = images[0].convert("L").filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(3))
    for image in images[1:]:
        low, high = ImageChops.darker(low, image), ImageChops.lighter(high, image)
        edge = ImageChops.darker(edge, image.convert("L").filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(3)))
    channels = ImageChops.subtract(high, low).split()
    motion = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    global_motion = ImageStat.Stat(motion).mean[0]
    stable = motion.point(lambda value: 255 if value < 24 else 0)
    seed = ImageChops.multiply(stable, edge.point(lambda value: 255 if value >= 28 else 0))
    # Connect the strokes of one symbol, but do not merge entire corner zones.
    connected = seed.filter(ImageFilter.MaxFilter(7))
    # A colored badge can have a low-contrast outer boundary in some frames.
    # Grow an internal stable symbol into its bounded stable-color component so
    # the whole badge is removed, not just the white lettering inside it.
    solid_components = [item for item in _components(stable) if
                        5 <= item[2] - item[0] <= width * .38 and
                        5 <= item[3] - item[1] <= height * .25 and
                        (item[2] - item[0]) * (item[3] - item[1]) <= width * height * .085]
    candidates = []
    for left, top, right, bottom, count in _components(connected):
        for a, b, c, d, _ in solid_components:
            overlap = max(0, min(right, c) - max(left, a)) * max(0, min(bottom, d) - max(top, b))
            if overlap >= .3 * min((right - left) * (bottom - top), (c - a) * (d - b)):
                left, top, right, bottom = min(left, a), min(top, b), max(right, c), max(bottom, d)
        w, h = right - left, bottom - top
        area = w * h / (width * height)
        if not (w >= 5 and h >= 5 and w <= width * .38 and h <= height * .25
                and .0008 <= area <= .085 and .18 <= w / h <= 10):
            continue
        # A stable object in the top band can be ordinary scene content (charts,
        # signs or a person's clothing). Unattended bitmap removal needs both a
        # horizontal edge and a vertical edge: genuine corner-overlay evidence.
        # Other shapes remain timestamped review candidates, not erased pixels.
        peripheral = ((left < width * .18 or right > width * .82) and
                      (top < height * .22 or bottom > height * .80))
        pad = max(5, round(min(width, height) * .025))
        outer = (max(0, left - pad), max(0, top - pad), min(width, right + pad), min(height, bottom + pad))
        inner_area = w * h
        outer_area = (outer[2] - outer[0]) * (outer[3] - outer[1])
        ring_motion = (ImageStat.Stat(motion.crop(outer)).sum[0]
                       - ImageStat.Stat(motion.crop((left, top, right, bottom))).sum[0]) / max(1, outer_area - inner_area)
        stable_fraction = ImageStat.Stat(stable.crop((left, top, right, bottom))).mean[0] / 255
        near_edge = left < width * .16 or right > width * .84 or top < height * .15 or bottom > height * .85
        strong = peripheral and ((ring_motion >= 16 and global_motion >= 9 and stable_fraction >= .42) or (
            near_edge and area <= .025 and global_motion >= 25 and stable_fraction >= .7 and ring_motion >= 7))
        # Include stroke outlines and compression halos beyond the component.
        padding = max(3, round(min(width, height) * .012))
        x0, y0 = max(0, left - padding), max(0, top - padding)
        x1, y1 = min(width, right + padding), min(height, bottom + padding)
        box = {"x": x0 / width * 100, "y": y0 / height * 100,
               "w": (x1 - x0) / width * 100, "h": (y1 - y0) / height * 100}
        candidates.append({**box, "type": "persistent_graphic", "frames": set(frame_ids),
                           "confidence": round(min(97, 62 + ring_motion / 3 + stable_fraction * 12)),
                           "automatic": strong, "ring_motion": round(ring_motion, 1)})
    return candidates


def persistent_graphic_regions(frame_paths, frame_times):
    """Find bounded stationary graphics supported by motion around their edges.

    A static scene alone is insufficient evidence. It is retained for review,
    as are plausible graphics without sufficient changing surrounding pixels.
    """
    ordered = sorted((stamp, index, path) for index, (stamp, path) in enumerate(zip(frame_times, frame_paths)))
    images = []
    original_ids = []
    for _, original_id, path in ordered:
        with Image.open(path) as image:
            converted = image.convert("RGB")
            converted.thumbnail((480, 480), Image.Resampling.LANCZOS)
            images.append(converted.copy())
            original_ids.append(original_id)
    if len(images) < 3 or any(image.size != images[0].size for image in images):
        return [], []
    groups = [list(range(len(images))) ]
    if len(images) >= 9:
        groups.extend([list(range(start, min(len(images), start + math.ceil(len(images) / 3))))
                       for start in range(0, len(images), math.ceil(len(images) / 3))])
    # Local evidence catches a badge that appears for only part of a recording
    # or moves to a different corner; broad whole-video stability alone missed
    # these. Cap comparisons for hour-long sources.
    if len(images) >= 6:
        stride = max(1, math.ceil((len(images) - 2) / 16))
        groups.extend([list(range(start, start + 3)) for start in range(0, len(images) - 2, stride)])
    combined = []
    for ids in groups:
        if len(ids) < 3:
            continue
        for candidate in _persistent_group([images[index] for index in ids], [original_ids[index] for index in ids]):
            previous = next((item for item in combined if intersection_area(item, candidate)
                             >= .35 * min(item["w"] * item["h"], candidate["w"] * candidate["h"])), None)
            if previous:
                previous.update(rectangle_union([previous, candidate]))
                previous["frames"].update(candidate["frames"])
                previous["automatic"] |= candidate["automatic"]
                previous["confidence"] = max(previous["confidence"], candidate["confidence"])
            else:
                combined.append(candidate)
    combined.sort(key=lambda item: (-item["confidence"], -len(item["frames"])))
    return ([item for item in combined if item["automatic"]],
            [item for item in combined if not item["automatic"]][:8])
