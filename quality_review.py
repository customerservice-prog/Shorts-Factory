"""Bounded post-render visual checks, with evidence instead of a cleanliness claim.

These checks detect unchanged repaired graphics, repeated old text, incomplete
analysis and obvious damage outside editing regions. They cannot certify every
frame or reconstruct the true picture hidden by an overlay.
"""
import csv
import io
import math
import re
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from brand_only import probe_media
from cleanup_detection import intersection_area, persistent_graphic_regions
from cleanup_preservation import protected_logo_rectangles
from overlay_cleanup import _ocr_languages, _sample_frame, mask_active, normalize_masks


def automatic_cleanup_policy(scan, manual_regions=(), *, already_reviewed=False, unattended=False):
    """Gate ambiguous or expensive automatic repairs before encoding.

    Manual choices are authoritative and are never enlarged, rejected or
    mutated by this policy. A reviewed selection disables automatic additions;
    rerunning a detector cannot silently restore an area the person removed.
    Missing legacy completeness fields are not treated as a failed scan.
    Unattended processing keeps a conservative subset of reliable regions and
    records the remaining uncertainty as advisory information, never a prompt.
    """
    if already_reviewed:
        return {"automatic_regions": [], "requires_review": False, "reasons": [],
                "blocked_regions": [], "policy": "bounded-auto-v1"}
    scan = scan or {}
    manual = normalize_masks(list(manual_regions))
    automatic = normalize_masks(scan.get("regions") or [])
    allowed, blocked, reasons = [], [], []

    def covered(box):
        return any(intersection_area(box, chosen) >= .9 * box["w"] * box["h"] and
                   chosen.get("start", 0) <= box.get("start", 0) and
                   chosen.get("end", 14400) >= box.get("end", 14400) for chosen in manual)

    for box in automatic:
        if covered(box):
            continue  # Explicit manual coverage already owns this operation.
        if box["w"] * box["h"] > 600:
            blocked.append(dict(box))
        else:
            allowed.append(dict(box))
    if blocked:
        reasons.append({"code": "large_auto_region", "count": len(blocked),
                        "message": "Large automatic cleanup areas could damage the picture. Confirm or adjust these areas before rendering."})
    if len(allowed) > 12:
        reasons.append({"code": "complex_auto_regions", "count": len(allowed),
                        "message": "This video needs many separate cleanup windows. Review and simplify them before rendering."})
    events = []
    for box in allowed:
        area = box["w"] * box["h"]
        events.extend(((box.get("start", 0), area), (box.get("end", 14400), -area)))
    active_area = peak_area = 0
    for _stamp, delta in sorted(events):
        active_area += delta
        peak_area = max(active_area, peak_area)
    if peak_area > 1200:
        reasons.append({"code": "large_combined_auto_area", "area_percent": round(peak_area / 100, 2),
                        "message": "Automatic repairs would cover a large part of the picture at once. Review the selected areas."})
    ambiguous = [box for box in scan.get("review_candidates", [])
                 if isinstance(box, dict) and all(key in box for key in ("x", "y", "w", "h"))
                 and box.get("confidence", 0) >= 70 and not covered(box)]
    if ambiguous:
        reasons.append({"code": "uncertain_auto_graphic", "count": len(ambiguous),
                        "message": "Some graphics could be part of the original scene. Choose which areas to repair before rendering."})
    if (scan.get("error") or scan.get("analysis_complete") is False or
            scan.get("ocr_available") is False or scan.get("scan_budget_exhausted") or
            scan.get("unapplied_region_count", 0)):
        reasons.append({"code": "incomplete_auto_analysis",
                        "message": "The automatic analysis could not fully prepare the requested edits. Review the video before rendering."})
    if unattended:
        # Repair repeated graphics first. The original ordering is the stable
        # tie-breaker; the detector already ranks persistent evidence. Do not
        # replace separate boxes with their bounding union: that can erase
        # untouched corners between overlapping detections.
        ranked = sorted(enumerate(allowed), key=lambda entry: (
            -(entry[1].get("end", 14400) - entry[1].get("start", 0)), entry[0]))
        selected = []

        def peak_area(regions):
            events = []
            for box in regions:
                area = box["w"] * box["h"]
                events.extend(((box.get("start", 0), area), (box.get("end", 14400), -area)))
            active = peak = 0
            for _stamp, delta in sorted(events):
                active += delta
                peak = max(peak, active)
            return peak

        for _index, box in ranked:
            proposed = manual + selected + [box]
            overlaps = any(intersection_area(box, chosen) > 0 and
                           max(box.get("start", 0), chosen.get("start", 0)) <
                           min(box.get("end", 14400), chosen.get("end", 14400))
                           for chosen in manual + selected)
            try:
                normalize_masks(proposed)
                bounded = not overlaps and len(selected) < 12 and peak_area(proposed) <= 1200
            except ValueError:
                bounded = False
            if bounded:
                selected.append(box)
            else:
                blocked.append(box)
        if len(selected) < len(allowed) and not any(reason["code"] in (
                "complex_auto_regions", "large_combined_auto_area") for reason in reasons):
            reasons.append({"code": "overlapping_auto_regions", "count": len(allowed) - len(selected),
                            "message": "Overlapping or excessive automatic repairs were skipped to preserve the picture."})
        messages = {
            "large_auto_region": "Large uncertain repair areas were left unchanged to preserve the picture.",
            "complex_auto_regions": "The most persistent graphic areas were selected for automatic cleanup.",
            "large_combined_auto_area": "Simultaneous automatic repairs were limited to preserve the picture.",
            "uncertain_auto_graphic": "Uncertain scene graphics were left unchanged.",
            "incomplete_auto_analysis": "Cleanup used the reliable areas found before analysis finished.",
        }
        reasons = [{**reason, "message": messages.get(reason["code"], reason["message"])} for reason in reasons]
        return {"automatic_regions": selected, "requires_review": False,
                "review_recommended": bool(reasons), "reasons": reasons,
                "blocked_regions": blocked, "policy": "bounded-auto-v2"}
    return {"automatic_regions": allowed, "requires_review": bool(reasons), "reasons": reasons,
            "blocked_regions": blocked, "policy": "bounded-auto-v1"}


def _word_observations(path):
    with Image.open(path) as image:
        width, height = image.size
    result = subprocess.run(["tesseract", str(path), "stdout", "-l", _ocr_languages(),
                             "--psm", "11", "tsv"], capture_output=True, text=True,
                            check=True, timeout=12)
    words = []
    for row in csv.DictReader(io.StringIO(result.stdout), delimiter="\t"):
        value = re.sub(r"[^\w]", "", (row.get("text") or "").casefold())
        try:
            if len(value) < 3 or float(row.get("conf", -1)) < 62:
                continue
            x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        words.append({"text": value, "x": x / width * 100, "y": y / height * 100,
                      "w": w / width * 100, "h": h / height * 100})
    return words


def _output_region(box, crop_top, crop_bottom):
    retained = 100 - crop_top - crop_bottom
    top, bottom = max(crop_top, box["y"]), min(100 - crop_bottom, box["y"] + box["h"])
    if retained <= 0 or bottom <= top:
        return None
    return {"x": box["x"], "y": (top - crop_top) / retained * 100,
            "w": box["w"], "h": (bottom - top) / retained * 100}


def _pixel_box(box, image):
    return (max(0, round(box["x"] * image.width / 100)),
            max(0, round(box["y"] * image.height / 100)),
            min(image.width, round((box["x"] + box["w"]) * image.width / 100)),
            min(image.height, round((box["y"] + box["h"]) * image.height / 100)))


def _mean_difference(before, after, mask=None):
    return sum(ImageStat.Stat(ImageChops.difference(before, after), mask=mask).mean) / 3


def _edge_energy(image):
    edges = image.convert("L").filter(ImageFilter.FIND_EDGES)
    if edges.width > 4 and edges.height > 4:
        edges = edges.crop((2, 2, edges.width - 2, edges.height - 2))
    return ImageStat.Stat(edges).mean[0]


def _review_times(duration, masks, scan, maximum=12):
    times = [min(.2, duration / 4), max(0, duration - .2), duration / 2]
    for box in masks + list((scan or {}).get("review_candidates") or []):
        start, end = box.get("start", 0), box.get("end", duration)
        if isinstance(start, (float, int)) and isinstance(end, (float, int)) and start <= end:
            times.append(min(duration - .05, max(0, (start + end) / 2)))
    times.extend(duration * fraction for fraction in (.12, .35, .65, .85))
    unique = []
    for stamp in times:
        if math.isfinite(stamp) and not any(abs(stamp - old) < min(.25, duration / 50) for old in unique):
            unique.append(round(stamp, 3))
        if len(unique) >= maximum:
            break
    return unique


def review_rendered_video(source, output, *, duration, cleanup_regions, source_scan=None,
                          cleanup_selection_reviewed=False,
                          crop_top=0, crop_bottom=0, logo_path=None,
                          logo_position="top_right", logo_size=30, captions_added=False,
                          follow_banner=False, progress=None, check_cancelled=None,
                          preview_directory=None, time_budget=90):
    """Return sampled quality status, timestamped findings and private previews.

    ``passed`` means the sampled checks found no exception. ``visual_certified``
    always remains false. Preview values are filenames, for an authenticated
    application route to serve; no filesystem paths are exposed to clients.

    ``cleanup_selection_reviewed`` resolves the original source candidates and
    repair-limit decisions only, including an intentionally empty selection.
    It never disables inspection of the rendered output. The caller may set it
    only for the immutable source whose selection was reviewed; replacing that
    source or downloading it again must invalidate the reviewed selection.
    """
    masks = normalize_masks(cleanup_regions)
    duration = float(duration)
    if not math.isfinite(duration) or not 0 < duration <= 14400:
        raise ValueError("Quality review requires a finite full-video duration")
    source_scan = source_scan or {}
    checkpoint = check_cancelled or (lambda: None)
    findings, checked, previews = [], [], []
    started = time.monotonic()
    preview_root = Path(preview_directory) if preview_directory else None
    if preview_root:
        preview_root.mkdir(parents=True, exist_ok=True)

    def add(code, message, stamp=0, region=None, end=None, **extra):
        if any(item["code"] == code and abs(item["start"] - stamp) < .1 and
               item.get("region") == region for item in findings):
            return
        finding = {"code": code, "severity": "review", "message": message,
                   "start": round(stamp, 3), "end": round(end if end is not None else min(duration, stamp + 1), 3)}
        if region is not None:
            finding["region"] = {key: round(region[key], 2) for key in ("x", "y", "w", "h")}
        finding.update(extra)
        findings.append(finding)

    if source_scan.get("error") or source_scan.get("ocr_available") is False:
        add("analysis_unavailable", "Some requested logo or text analysis could not run. Review the output before saving.")
    if source_scan.get("scan_budget_exhausted") or source_scan.get("analysis_complete") is False:
        add("analysis_incomplete", "The source scan did not inspect every planned sample. Short-lived graphics may remain.")
    # A person has already accepted, adjusted or rejected these source-plan
    # candidates. Repeating their provenance as new output findings would force
    # the same review after every render. Keep the candidates for sampling and
    # keep all independent remnant, damage and incomplete-review checks below.
    if not cleanup_selection_reviewed:
        if source_scan.get("unapplied_region_count", 0):
            add("repair_limit", "Some detected regions exceeded the safe repair limits and were left for review.")
        for candidate in source_scan.get("review_candidates", [])[:6]:
            add("uncertain_source_graphic", "A possible old graphic needs a visual check at this point.",
                max(0, min(duration, candidate.get("start", 0))), candidate,
                end=max(0, min(duration, candidate.get("end", duration))))

    protect = []
    if logo_path:
        source_info = probe_media(source)
        rectangles = protected_logo_rectangles(logo_path=logo_path,
            frame_width=source_info["width"], frame_height=source_info["height"],
            position=logo_position, logo_size=logo_size, crop_top=crop_top, crop_bottom=crop_bottom)
        left, top, right, bottom = rectangles[-1]
        box = {"x": left / source_info["width"] * 100, "y": top / source_info["height"] * 100,
               "w": (right - left) / source_info["width"] * 100,
               "h": (bottom - top) / source_info["height"] * 100}
        mapped = _output_region(box, crop_top, crop_bottom)
        if mapped:
            protect.append(mapped)
    for existing in source_scan.get("recognized_existing_logo_regions", []):
        mapped = _output_region(existing, crop_top, crop_bottom)
        if mapped:
            protect.append(mapped)

    times = _review_times(duration, masks, source_scan)
    ocr_checked = 0
    unchanged_text = []
    output_frames = []
    with tempfile.TemporaryDirectory(prefix="shorts-output-review-") as temporary:
        for index, stamp in enumerate(times):
            checkpoint()
            if time.monotonic() - started >= max(1, time_budget):
                add("review_incomplete", "The finished-video review reached its time limit; unchecked moments remain.", stamp)
                break
            if progress:
                progress(index / len(times), "Checking the finished video at " + str(round(stamp)) + " seconds…")
            before_file, after_file = Path(temporary) / f"before-{index}.png", Path(temporary) / f"after-{index}.png"
            try:
                _sample_frame(source, stamp, before_file, 960)
                _sample_frame(output, stamp, after_file, 960)
                with Image.open(before_file) as opened:
                    before = opened.convert("RGB")
                with Image.open(after_file) as opened:
                    after = opened.convert("RGB")
                if crop_top or crop_bottom:
                    before = before.crop((0, round(before.height * crop_top / 100), before.width,
                                          round(before.height * (100 - crop_bottom) / 100)))
                before = before.resize(after.size, Image.Resampling.LANCZOS)
                before.save(before_file)
            except (OSError, ValueError, subprocess.SubprocessError):
                add("unreadable_review_frame", "The finished video could not be checked at this timestamp.", stamp)
                continue
            checkpoint()
            checked.append(stamp)
            output_frames.append(after_file)
            active = [(mask, _output_region(mask, crop_top, crop_bottom))
                      for mask in masks if mask_active(mask, stamp)]
            active = [(original, mapped) for original, mapped in active if mapped]
            exclusions = list(protect)
            if captions_added:
                exclusions.append({"x": 0, "y": 57, "w": 100, "h": 43})
            if follow_banner and stamp < 3:
                exclusions.append({"x": 0, "y": 0, "w": 100, "h": 34})
            before_words = after_words = []
            if active or source_scan.get("remove_text"):
                try:
                    before_words, after_words = _word_observations(before_file), _word_observations(after_file)
                    ocr_checked += 1
                except (OSError, ValueError, subprocess.SubprocessError):
                    add("review_ocr_unavailable", "Text-remnant checking was unavailable for this frame.", stamp)
            if source_scan.get("remove_text"):
                for word in before_words:
                    if any(intersection_area(word, box) > .2 * word["w"] * word["h"] for box in exclusions):
                        continue
                    if any(word["text"] == seen["text"] and intersection_area(word, seen)
                           > .4 * word["w"] * word["h"] for seen in after_words):
                        unchanged_text.append((stamp, word))
            for original, region in active:
                if any(intersection_area(region, box) >= .25 * region["w"] * region["h"] for box in exclusions):
                    continue  # New graphics must not be mistaken for old branding.
                coordinates = _pixel_box(region, after)
                if coordinates[2] - coordinates[0] < 4 or coordinates[3] - coordinates[1] < 4:
                    continue
                old, new = before.crop(coordinates), after.crop(coordinates)
                # Analysis frames may be upscaled from a small recording;
                # antialiasing lowers average edge energy even when a colored
                # badge is plainly unchanged. Retained local contrast supplies
                # independent evidence without flagging a uniform empty area.
                old_contrast = max(ImageStat.Stat(old).stddev)
                unchanged = (_mean_difference(old, new) < 5 and
                             (_edge_energy(old) > 2.5 or old_contrast > 18))
                residual_words = [word["text"] for word in before_words
                    if intersection_area(word, region) >= .6 * word["w"] * word["h"] and
                    any(word["text"] == seen["text"] and
                        intersection_area(word, seen) > .3 * word["w"] * word["h"] for seen in after_words)]
                if unchanged or residual_words:
                    add("old_graphic_remains", "The repaired area still resembles the old graphic" +
                        (" or contains matching old text." if residual_words else "."), stamp, original,
                        observed_text=sorted(set(residual_words))[:6])
                if region["w"] * region["h"] >= 500 and _edge_energy(old) > 18 and _edge_energy(new) < 2:
                    add("large_repair_blur", "A large repaired area lost substantial picture detail. Check for visible smearing.", stamp, original)

            outside = Image.new("L", after.size, 255)
            draw = ImageDraw.Draw(outside)
            for region in [mapped for _, mapped in active] + exclusions:
                x0, y0, x1, y1 = _pixel_box(region, after)
                draw.rectangle((max(0, x0 - 10), max(0, y0 - 10), min(after.width, x1 + 10),
                                min(after.height, y1 + 10)), fill=0)
            if ImageStat.Stat(outside).mean[0] > 255 * .15 and _mean_difference(before, after, outside) > 14:
                add("unexpected_picture_change", "Picture content outside the selected edits changed unexpectedly.", stamp)
            if preview_root:
                before_name, after_name = f"before-{index:02d}.jpg", f"after-{index:02d}.jpg"
                for picture, name in ((before, before_name), (after, after_name)):
                    thumbnail = picture.copy()
                    thumbnail.thumbnail((640, 640), Image.Resampling.LANCZOS)
                    thumbnail.save(preview_root / name, quality=82)
                previews.append({"start": stamp, "before_preview": before_name, "after_preview": after_name})
                for finding in findings:
                    if abs(finding["start"] - stamp) < .1:
                        finding.update(before_preview=before_name, after_preview=after_name)
        # A second detection pass on different output samples can find a mark
        # the source scan missed. Exclude the channel's new graphics, preserved
        # captions and regions already checked above. Treat detections as review
        # evidence, never as permission to remove an arbitrary scene object.
        if source_scan.get("remove_graphics") and len(output_frames) >= 3:
            checkpoint()
            if time.monotonic() - started < max(1, time_budget):
                graphics, _uncertain = persistent_graphic_regions(output_frames, checked)
                for candidate in graphics[:8]:
                    exclusions = list(protect)
                    if captions_added:
                        exclusions.append({"x": 0, "y": 57, "w": 100, "h": 43})
                    for box in source_scan.get("preserved_subtitle_regions", []):
                        mapped = _output_region(box, crop_top, crop_bottom)
                        if mapped:
                            exclusions.append(mapped)
                    if any(intersection_area(candidate, box) > .15 * min(
                            candidate["w"] * candidate["h"], box["w"] * box["h"])
                           for box in exclusions):
                        continue
                    stamps = [checked[index] for index in candidate["frames"]]
                    if follow_banner and all(stamp < 3 for stamp in stamps):
                        continue
                    # Findings use original source coordinates for revision.
                    region = {"x": candidate["x"], "y": crop_top + candidate["y"] * (100 - crop_top - crop_bottom) / 100,
                              "w": candidate["w"], "h": candidate["h"] * (100 - crop_top - crop_bottom) / 100}
                    if any(intersection_area(region, mask) > .7 * region["w"] * region["h"]
                           and all(mask_active(mask, stamp) for stamp in stamps) for mask in masks):
                        continue
                    add("possible_remaining_graphic", "A persistent graphic is still visible in the finished video. Check whether it is part of the scene or an old overlay.",
                        min(stamps), region, end=max(stamps))
            else:
                add("review_incomplete", "The output graphic scan reached its time limit.")
        for stamp, word in unchanged_text:
            matches = [other_stamp for other_stamp, other in unchanged_text
                       if other["text"] == word["text"] and abs(other["x"] - word["x"]) < 4
                       and abs(other["y"] - word["y"]) < 4]
            if len(matches) < 2:
                continue
            region = {"x": word["x"], "y": crop_top + word["y"] * (100 - crop_top - crop_bottom) / 100,
                      "w": word["w"], "h": word["h"] * (100 - crop_top - crop_bottom) / 100}
            if any(finding["code"] in ("old_graphic_remains", "possible_remaining_text")
                   and finding.get("observed_text") == [word["text"]] for finding in findings):
                continue
            add("possible_remaining_text", "Repeated original text is still visible in the finished video.",
                min(matches), region, end=max(matches), observed_text=[word["text"]])
    checkpoint()
    if not checked:
        add("review_unavailable", "No finished-video frames could be checked.")
    for finding in findings:
        if previews and "before_preview" not in finding:
            midpoint = (finding["start"] + finding["end"]) / 2
            preview = min(previews, key=lambda item: abs(item["start"] - midpoint))
            finding.update(before_preview=preview["before_preview"], after_preview=preview["after_preview"],
                           preview_time=preview["start"])
    if progress:
        progress(1, "Finished-video sample checks completed.")
    return {"status": "needs_review" if findings else "passed", "visual_certified": False,
            "checked_times": sorted(checked), "planned_samples": len(times),
            "ocr_checked_frames": ocr_checked, "findings": findings, "previews": previews,
            "summary": ("Some sampled moments need review." if findings else
                        "The sampled output checks found no exception. Unchecked frames and undetected graphics are not certified.")}
