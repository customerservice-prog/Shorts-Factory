"""Find complete overlay extents before repairing authorized source footage.

Sampled OCR and temporal graphics evidence cannot reconstruct missing scenery
or prove that every logo was found. The caller enforces cleanup authorization.
"""
import csv
import io
import json
import math
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from cleanup_detection import (intersection_area, merge_text_observations,
                               persistent_graphic_regions, rectangle_union, sample_schedule,
                               timed_candidate_regions)

MAX_MASKS = 12
MAX_TIMED_MASKS = 48
MAX_CLEANUP_SECONDS = 4 * 3600


def normalize_masks(raw):
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        if len(raw) > 16000:
            raise ValueError("Cleanup selection is too long")
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ValueError("Cleanup regions are not valid JSON") from exc
    if not isinstance(raw, list) or len(raw) > MAX_TIMED_MASKS:
        raise ValueError("Select no more than forty-eight timed cleanup areas")
    result = []
    untimed = 0
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Cleanup area is invalid")
        try:
            x, y, w, h = (float(item[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError("Cleanup area requires x, y, width, height") from exc
        if not all(math.isfinite(v) for v in (x,y,w,h)):
            raise ValueError("Cleanup positions must be finite")
        if not (0 <= x <= 100 and 0 <= y <= 100 and
                2 <= w <= 96 and 2 <= h <= 40 and
                x + w <= 100.0001 and y + h <= 100.0001):
            raise ValueError("Cleanup area is outside allowed frame bounds")
        x, y = round(x, 2), round(y, 2)
        normalized = {"x":x, "y":y,
                      "w":round(min(w, 100 - x),2), "h":round(min(h, 100 - y),2)}
        if "start" in item or "end" in item:
            try:
                start, end = (float(item[key]) for key in ("start", "end"))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Timed cleanup requires both start and end seconds") from exc
            if (not all(math.isfinite(value) for value in (start, end)) or
                    not 0 <= start < end <= MAX_CLEANUP_SECONDS or end - start < .01):
                raise ValueError("Cleanup times must be ordered within the four-hour video limit")
            normalized.update(start=round(start, 3), end=round(end, 3))
        else:
            untimed += 1
        result.append(normalized)
    if untimed > MAX_MASKS:
        raise ValueError("Select no more than twelve full-video cleanup areas")
    # Different moments may use different positions. Limit the picture erased
    # at any instant, not the sum of areas that never coexist on screen.
    events = []
    for box in result:
        area = box["w"] * box["h"]
        events.extend(((box.get("start", 0), area),
                       (box.get("end", MAX_CLEANUP_SECONDS), -area)))
    active_area = peak_area = 0
    for _stamp, delta in sorted(events):
        active_area += delta
        peak_area = max(peak_area, active_area)
    if peak_area > 3000:
        raise ValueError("Cleanup boxes cover too much of the video; use a crop or source re-edit")
    return result


def mask_active(mask, seconds):
    return mask.get("start", 0) <= seconds < mask.get("end", MAX_CLEANUP_SECONDS)


def mask_enable(mask):
    if "start" not in mask:
        return ""
    return f":enable='gte(t,{mask['start']:.3f})*lt(t,{mask['end']:.3f})'"


def _same_window(a, b):
    return (a.get("start"), a.get("end")) == (b.get("start"), b.get("end"))


def delogo_filters(masks, width, height):
    """Build bounded FFmpeg filters in ORIGINAL source pixel coordinates."""
    approved = normalize_masks(masks)
    filters = []
    for mask in approved:
        x = max(1, int(width * mask["x"] / 100))
        y = max(1, int(height * mask["y"] / 100))
        w = max(5, int(width * mask["w"] / 100))
        h = max(5, int(height * mask["h"] / 100))
        if x + w >= width:
            w = width - x - 1
        if y + h >= height:
            h = height - y - 1
        if w < 5 or h < 5:
            raise ValueError("Cleanup area too close to the edge")
        filters.append(f"delogo=x={x}:y={y}:w={w}:h={h}:show=0" + mask_enable(mask))
    return filters


def merge_cleanup_regions(manual, automatic):
    """Preserve approved masks and merge automatic overlaps within size bounds."""
    result = normalize_masks(manual)
    for item in automatic or []:
        try:
            incoming = normalize_masks([item])[0]
        except (KeyError, TypeError, ValueError):
            continue
        overlaps = set()
        combined = incoming
        while True:
            connected = {index for index, current in enumerate(result)
                         if _same_window(current, combined) and intersection_area(current, combined) > 0}
            if connected <= overlaps:
                break
            overlaps.update(connected)
            combined = {**rectangle_union([incoming] + [result[index] for index in overlaps]),
                        **{key: incoming[key] for key in ("start", "end") if key in incoming}}
        # An untimed manual rectangle already covers this timed candidate. Do
        # not duplicate it or expand manual coverage into surrounding scenery.
        if any("start" not in current and intersection_area(current, incoming)
               >= incoming["w"] * incoming["h"] - .01 for current in result):
            continue
        candidate = [current for index, current in enumerate(result) if index not in overlaps] + [combined]
        try:
            result = normalize_masks(candidate)
        except ValueError:
            # Never discard an approved manual area to make room for a guess.
            continue
    return result


def _sample_frame(source, seconds, out, max_size=960):
    subprocess.run([
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{seconds:.3f}", "-i", str(source),
        "-vf", f"scale={max_size}:{max_size}:force_original_aspect_ratio=decrease",
        "-frames:v", "1", str(out)
    ], capture_output=True, check=True, timeout=20)


@lru_cache(maxsize=1)
def _ocr_languages():
    try:
        listed = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                                text=True, check=True, timeout=10).stdout.splitlines()
        return "eng+spa" if "spa" in listed else "eng"
    except (OSError, subprocess.SubprocessError):
        return "eng+spa"


def _text_boxes(frame, deep):
    from PIL import Image
    sources = [frame]
    with Image.open(frame) as image:
        width, height = image.size
        if deep:
            gray = image.convert("L")
            bright_fraction = sum(gray.histogram()[181:]) / (width * height)
            if .0005 < bright_fraction < .4:
                # Video subtitles often have black shadows that defeat OCR on
                # the original colored frame. Isolate bright letter interiors
                # on white, then keep padding from the source-coordinate box.
                bright = frame.with_name(frame.stem + "-bright.png")
                gray.point(lambda value: 0 if value > 180 else 255).save(bright)
                sources.append(bright)
    lines, labels = {}, []
    for variant, source in enumerate(sources):
        completed = subprocess.run([
            "tesseract", str(source), "stdout", "-l", _ocr_languages(),
            "--psm", "11", "tsv"
        ], capture_output=True, text=True, timeout=15, check=True)
        for word in csv.DictReader(io.StringIO(completed.stdout), delimiter="\t"):
            text = (word.get("text") or "").strip()
            try:
                confidence = float(word.get("conf", -1))
                x, y, w, h = (int(word[key]) for key in ("left", "top", "width", "height"))
                if confidence < (48 if deep else 58) or len(text) < 2 or w < 5:
                    continue
                labels.append(text.lower())
                key = (variant, word["block_num"], word["par_num"], word["line_num"])
                lines.setdefault(key, []).append((x, y, w, h, confidence))
            except (ValueError, TypeError, KeyError):
                continue
    boxes = []
    for entries in lines.values():
        text_height = max(entry[3] for entry in entries)
        padding = max(8, min(24, round(text_height * .42))) if deep else 8
        left = max(0, min(entry[0] for entry in entries) - padding)
        top = max(0, min(entry[1] for entry in entries) - padding)
        right = min(width, max(entry[0] + entry[2] for entry in entries) + padding)
        bottom = min(height, max(entry[1] + entry[3] for entry in entries) + padding)
        box = {"x": left / width * 100, "y": top / height * 100,
               "w": (right - left) / width * 100, "h": (bottom - top) / height * 100}
        if 2 <= box["w"] <= 96 and 2 <= box["h"] <= 25:
            boxes.append((box, round(sum(entry[4] for entry in entries) / len(entries))))
    return boxes, labels


def suggest_text_masks(source, duration, *, mode="deep", progress=None, check_cancelled=None,
                       remove_text=True, remove_graphics=True, protected_logo_path=None):
    """Sample the whole timeline for text and motion-supported fixed graphics.

    Every proposed extent includes observed stroke/shadow edges. The detector
    cannot reconstruct occluded scenery or prove that all branding was found.
    Explicit cleanup permission is still enforced by the caller.
    """
    source = Path(source)
    if not source.is_file():
        raise ValueError("Video is missing")
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video duration is invalid")
    if mode not in ("deep", "standard"):
        raise ValueError("Choose deep or standard cleanup")
    deep = mode == "deep"
    schedule = sample_schedule(duration, mode)
    observations, recognized_words, frame_paths, sampled_times = [], [], [], []
    started = time.monotonic()
    budget = 125 if deep else 55
    exhausted = False
    ocr_frames = 0
    checkpoint = check_cancelled or (lambda: None)
    with tempfile.TemporaryDirectory(prefix="shorts-cleanup-scan-") as temporary:
        for index, stamp in enumerate(schedule):
            checkpoint()
            if frame_paths and time.monotonic() - started >= budget:
                exhausted = True
                break
            if progress:
                progress(.9 * index / len(schedule), f"Inspecting cleanup sample {index + 1} of {len(schedule)} across the video…")
            frame = Path(temporary) / f"frame_{index}.png"
            try:
                _sample_frame(source, stamp, frame, 960 if deep else 640)
                if not frame.is_file():
                    continue
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            checkpoint()
            frame_id = len(frame_paths)
            frame_paths.append(frame)
            sampled_times.append(stamp)
            try:
                boxes, labels = _text_boxes(frame, deep)
                recognized_words.extend(labels)
                observations.extend((frame_id, box, confidence) for box, confidence in boxes)
                ocr_frames += 1
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
        checkpoint()
        if progress:
            progress(.93, "Comparing persistent graphic shapes and merging complete text extents…")
        graphics, uncertain = persistent_graphic_regions(frame_paths, sampled_times)
        known_logo_regions = []
        if protected_logo_path:
            from cleanup_preservation import recognize_existing_logo
            known_logo_regions = recognize_existing_logo(frame_paths, sampled_times, protected_logo_path)
    checkpoint()
    clusters = merge_text_observations(observations)
    text_candidates, text_review = [], []
    for cluster in clusters:
        box = cluster["box"]
        repeated = len(cluster["frames"]) >= 2
        single_standard = (not deep and cluster["confidence"] >= 87 and (box["y"] < 22 or box["y"] > 70))
        item = {**box, "type": "text", "confidence": cluster["confidence"], "frames": cluster["frames"],
                "observations": cluster["observations"]}
        (text_candidates if repeated or single_standard else text_review).append(item)
    text_candidates.sort(key=lambda item: (-len(item["frames"]), -item["confidence"]))
    # Preserve lower-central caption lines independently of channel graphics.
    # This conservative guard also protects manual subtitles we cannot identify
    # semantically. Text inside a small corner badge is still part of that logo.
    protected_subtitles = [cluster["box"] for cluster in clusters if
                           not remove_text and cluster["box"]["y"] >= 52 and
                           cluster["box"]["w"] >= 15 and
                           cluster["box"]["x"] < 72 and
                           cluster["box"]["x"] + cluster["box"]["w"] > 28]
    def allowed(candidate):
        if any(intersection_area(candidate, box) > .15 * min(
                candidate["w"] * candidate["h"], box["w"] * box["h"])
               for box in protected_subtitles + known_logo_regions):
            return False
        return True

    selected = ([item for item in text_candidates if allowed(item)] if remove_text else []) + (
        [item for item in graphics if allowed(item)] if deep and remove_graphics else [])
    regions, details = [], []
    dropped_regions = 0
    for candidate in selected:
        for timed in timed_candidate_regions(candidate, sampled_times, duration):
            before = list(regions)
            regions = merge_cleanup_regions(regions, [timed])
            if regions != before:
                details.append({**timed, "type": candidate["type"],
                                "confidence": candidate["confidence"],
                                "evidence_frames": len(candidate["frames"])})
            elif not any(intersection_area(timed, existing) >= .98 * timed["w"] * timed["h"]
                         and existing.get("start", 0) <= timed["start"]
                         and existing.get("end", duration) >= timed["end"] for existing in regions):
                dropped_regions += 1
    review = ([item for item in uncertain + ([] if deep else graphics) if allowed(item)]
              if remove_graphics else []) + ([item for item in text_review if allowed(item)] if remove_text else [])
    review_candidates = []
    for item in review:
        if any(intersection_area(item, region) >= .7 * item["w"] * item["h"] for region in regions):
            continue
        review_candidates.append({**{key: round(item[key], 2) for key in ("x", "y", "w", "h")},
                                  "type": "static_graphic_possible" if item["type"] != "text" else "text_possible",
                                  "confidence": item["confidence"], "evidence_frames": len(item["frames"]),
                                  "start": min(sampled_times[index] for index in item["frames"]),
                                  "end": max(sampled_times[index] for index in item["frames"])})
        if len(review_candidates) >= 8:
            break
    labels = " ".join(recognized_words)
    possible_brand = any(word in labels for word in ("buho", "búho", "show tv", "suscrib", "subscribe", "youtube", "canal", "follow", "síguenos"))
    area = sum(item["w"] * item["h"] for item in regions) / 100
    if progress:
        progress(1, "Cleanup scan complete. Preparing the detected areas before adding channel graphics…")
    return {
        "regions": regions, "review_candidates": review_candidates, "region_details": details,
        "mode": mode, "sampled_frames": len(frame_paths), "sample_times": sorted(sampled_times),
        "duration_seconds": round(duration, 3), "planned_samples": len(schedule),
        "scan_budget_exhausted": exhausted, "ocr_frames": ocr_frames,
        "analysis_complete": not exhausted and len(frame_paths) == len(schedule) and ocr_frames == len(frame_paths),
        "ocr_available": ocr_frames > 0,
        "timed_cleanup": True, "temporal_boundaries_estimated": True,
        "unapplied_region_count": dropped_regions,
        "remove_text": bool(remove_text), "remove_graphics": bool(remove_graphics),
        "preserved_subtitle_regions": protected_subtitles,
        "recognized_existing_logo_regions": known_logo_regions,
        "text_region_count": sum(item["type"] == "text" for item in details),
        "graphic_region_count": sum(item["type"] == "persistent_graphic" for item in details),
        "suspected_prior_branding": bool(possible_brand or regions or review_candidates),
        "possible_existing_bajo_logo": "bajo" in labels and "mundo" in labels,
        "cleanup_difficulty": "heavy" if area >= 12 or len(regions) >= 8 else ("review" if regions or review_candidates else "unknown"),
        "message": "Sampled text and persistent graphics were checked across the video. Detected extents include stroke padding; ambiguous scene objects remain for review. Some graphics can still be missed.",
        "requires_confirmation": True,
        "method": "whole-timeline OCR, timed text positions and local motion-supported graphic components" if deep else "three-frame OCR with timed regions and static-graphic review",
    }


def possible_static_graphic_zones(frames):
    """Compatibility helper: return all graphic evidence as review-only regions."""
    automatic, uncertain = persistent_graphic_regions(frames, list(range(len(frames))))
    return [{**{key: round(item[key], 2) for key in ("x", "y", "w", "h")},
             "type": "static_graphic_possible"} for item in (automatic + uncertain)[:8]]
