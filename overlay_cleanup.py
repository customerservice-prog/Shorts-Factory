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
                               persistent_graphic_regions, rectangle_union, sample_schedule)

MAX_MASKS = 12


def normalize_masks(raw):
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        if len(raw) > 6000:
            raise ValueError("Cleanup selection is too long")
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ValueError("Cleanup regions are not valid JSON") from exc
    if not isinstance(raw, list) or len(raw) > MAX_MASKS:
        raise ValueError("Select no more than twelve cleanup areas")
    result = []
    total_area = 0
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
        total_area += w*h
        x, y = round(x, 2), round(y, 2)
        result.append({"x":x, "y":y,
                       "w":round(min(w, 100 - x),2), "h":round(min(h, 100 - y),2)})
    if total_area > 3000:
        raise ValueError("Cleanup boxes cover too much of the video; use a crop or source re-edit")
    return result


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
        filters.append(f"delogo=x={x}:y={y}:w={w}:h={h}:show=0")
    return filters


def merge_cleanup_regions(manual, automatic):
    """Preserve approved masks and merge automatic overlaps within size bounds."""
    result = normalize_masks(manual)
    for item in automatic or []:
        try:
            incoming = normalize_masks([{key: item[key] for key in ("x", "y", "w", "h")}])[0]
        except (KeyError, TypeError, ValueError):
            continue
        overlaps = set()
        combined = incoming
        while True:
            connected = {index for index, current in enumerate(result)
                         if intersection_area(current, combined) > 0}
            if connected <= overlaps:
                break
            overlaps.update(connected)
            combined = rectangle_union([incoming] + [result[index] for index in overlaps])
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


def suggest_text_masks(source, duration, *, mode="deep", progress=None, check_cancelled=None):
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
    checkpoint()
    clusters = merge_text_observations(observations)
    text_candidates, text_review = [], []
    for cluster in clusters:
        box = cluster["box"]
        repeated = len(cluster["frames"]) >= 2
        single_standard = (not deep and cluster["confidence"] >= 87 and (box["y"] < 22 or box["y"] > 70))
        item = {**box, "type": "text", "confidence": cluster["confidence"], "frames": cluster["frames"]}
        (text_candidates if repeated or single_standard else text_review).append(item)
    text_candidates.sort(key=lambda item: (-len(item["frames"]), -item["confidence"]))
    selected = text_candidates + (graphics if deep else [])
    regions, details = [], []
    for candidate in selected:
        before = list(regions)
        regions = merge_cleanup_regions(regions, [candidate])
        if regions != before:
            details.append({**{key: round(candidate[key], 2) for key in ("x", "y", "w", "h")},
                            "type": candidate["type"], "confidence": candidate["confidence"],
                            "evidence_frames": len(candidate["frames"])})
    review = uncertain + text_review + ([] if deep else graphics)
    review_candidates = []
    for item in review:
        if any(intersection_area(item, region) >= .7 * item["w"] * item["h"] for region in regions):
            continue
        review_candidates.append({**{key: round(item[key], 2) for key in ("x", "y", "w", "h")},
                                  "type": "static_graphic_possible" if item["type"] != "text" else "text_possible",
                                  "confidence": item["confidence"], "evidence_frames": len(item["frames"])})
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
        "text_region_count": sum(item["type"] == "text" for item in details),
        "graphic_region_count": sum(item["type"] == "persistent_graphic" for item in details),
        "suspected_prior_branding": bool(possible_brand or regions or review_candidates),
        "possible_existing_bajo_logo": "bajo" in labels and "mundo" in labels,
        "cleanup_difficulty": "heavy" if area >= 12 or len(regions) >= 8 else ("review" if regions or review_candidates else "unknown"),
        "message": "Sampled text and persistent graphics were checked across the video. Detected extents include stroke padding; ambiguous scene objects remain for review. Some graphics can still be missed.",
        "requires_confirmation": True,
        "method": "whole-timeline OCR, expanded text unions and motion-supported graphic components" if deep else "three-frame OCR with text unions and static-graphic review",
    }


def possible_static_graphic_zones(frames):
    """Compatibility helper: return all graphic evidence as review-only regions."""
    automatic, uncertain = persistent_graphic_regions(frames, list(range(len(frames))))
    return [{**{key: round(item[key], 2) for key in ("x", "y", "w", "h")},
             "type": "static_graphic_possible"} for item in (automatic + uncertain)[:8]]
