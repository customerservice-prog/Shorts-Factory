"""Small durable records for channel recipes, processing checkpoints and captions."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from pathlib import Path


PRESET_KEYS = {
    "brandId", "logoPosition", "logoSize", "logoOpacity", "logoAlreadyEmbedded",
    "textMode", "subtitleStyle", "followBanner", "autoCleanup", "cleanupMode",
    "cropTop", "cropBottom", "preserveExistingSubtitles", "removeOldLogos",
    "captionVocabulary", "reviewBeforeRender",
}
SIGNATURE_KEYS = (
    "brand_id", "logo_position", "logo_size", "logo_opacity", "logo_already_embedded",
    "subtitle_mode", "subtitle_style", "follow_banner", "keep_existing_text",
    "preserve_existing_subtitles", "remove_old_logos", "auto_cleanup", "cleanup_mode",
    "cleanup_regions", "cleanup_selection_reviewed", "crop_top", "crop_bottom", "caption_vocabulary", "caption_cues",
)


def automatic_workflow(job):
    """Only an explicit editor opt-in may interrupt the normal video flow.

    Older records inherited ``review_before_render`` from saved channel
    settings. That legacy flag must not strand them in the former editor.
    """
    return job.get("workflow_mode") != "review"


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, allow_nan=False)
            output.flush()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def vocabulary(value):
    value = str(value or "").strip()
    if len(value) > 1500:
        raise ValueError("Keep the channel vocabulary under 1,500 characters.")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)


def presets_path(base):
    return Path(base) / "channel-presets.json"


def list_presets(base):
    data = read_json(presets_path(base), {})
    return {"presets": data.get("presets", []), "default_id": data.get("default_id")}


def save_preset(base, name, settings, set_default=False):
    name = " ".join(str(name or "").split())[:70]
    if not name or not isinstance(settings, dict):
        raise ValueError("Name your channel style and choose its settings.")
    # Per-source permissions, URLs, manual masks and access credentials never
    # become inherited channel defaults.
    clean = {key: value for key, value in settings.items() if key in PRESET_KEYS}
    if any(not isinstance(value, (str, int, float, bool, type(None))) for value in clean.values()):
        raise ValueError("Channel settings must be simple values.")
    clean["captionVocabulary"] = vocabulary(clean.get("captionVocabulary"))
    if len(json.dumps(clean, allow_nan=False)) > 12000:
        raise ValueError("Channel settings are too large.")
    data = list_presets(base)
    current = next((item for item in data["presets"] if item["name"].casefold() == name.casefold()), None)
    if current is None and len(data["presets"]) >= 25:
        raise ValueError("Remove an unused style before adding more than 25.")
    item = {"id": current["id"] if current else uuid.uuid4().hex[:20],
            "name": name, "settings": clean, "updated_at": int(time.time())}
    data["presets"] = [old for old in data["presets"] if old["id"] != item["id"]] + [item]
    if set_default or not data["default_id"]:
        data["default_id"] = item["id"]
    atomic_json(presets_path(base), data)
    return {**data, "preset": item}


def delete_preset(base, preset_id):
    data = list_presets(base)
    data["presets"] = [item for item in data["presets"] if item["id"] != preset_id]
    if data["default_id"] == preset_id:
        data["default_id"] = None
    atomic_json(presets_path(base), data)
    return data


def processing_signature(job):
    source = Path(job.get("source") or "")
    stamp = source.stat()
    data = {key: job.get(key) for key in SIGNATURE_KEYS}
    data["source"] = [stamp.st_size, stamp.st_mtime_ns]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def reset_source_edits(job, supplied=()):
    """Forget decisions about unavailable footage while keeping channel style.

    Explicitly supplied masks/cues are proposals for the new source, not proof
    that those edits have already been reviewed on that source.
    """
    for key in ("source_duration", "source_original_duration", "source_resolution",
                "source_width", "source_height", "source_title", "source_scan",
                "cleanup_scan", "cleanup_regions_applied", "cleanup_review"):
        job.pop(key, None)
    job.update(cleanup_selection_reviewed=False, render_requested=False, review_approved=False)
    if "cleanup_regions" not in supplied:
        job["cleanup_regions"] = []
    if "caption_cues" not in supplied:
        for key in ("caption_cues", "captions_edited", "caption_language", "caption_count", "transcript"):
            job.pop(key, None)
    if (not automatic_workflow(job) and
            (("cleanup_regions" in supplied and job.get("cleanup_regions")) or
            ("caption_cues" in supplied and job.get("caption_cues")))):
        job["review_before_render"] = True
    return job


def checkpoint_read(folder, name, signature):
    data = read_json(Path(folder) / ".work" / (name + ".json"), {})
    return data.get("result") if data.get("signature") == signature else None


def checkpoint_write(folder, name, signature, result):
    atomic_json(Path(folder) / ".work" / (name + ".json"),
                {"signature": signature, "result": result, "created": int(time.time())})


def render_signature(settings_signature, masks, files):
    # Requested settings alone are insufficient: a resumed scan can discover
    # more masks, or previously unavailable speech recognition can recover.
    fingerprints = [hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).is_file() else None
                    for path in files]
    from cleanup_render import CLEANUP_RENDER_REVISION
    return hashlib.sha256(json.dumps({"version": 3, "cleanup_renderer": CLEANUP_RENDER_REVISION,
        "settings": settings_signature,
        "masks": masks, "files": fingerprints}, sort_keys=True).encode()).hexdigest()


def normalize_cues(raw, duration=14400):
    if isinstance(raw, str):
        if len(raw) > 2_000_000:
            raise ValueError("Caption edits are too large.")
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ValueError("Caption edits must contain valid timed text.") from exc
    if not isinstance(raw, list) or len(raw) > 40000:
        raise ValueError("Choose a list of no more than 40,000 caption cues.")
    result, previous = [], -1.0
    for cue in raw:
        if not isinstance(cue, dict):
            raise ValueError("Each caption needs start, end and text.")
        try:
            start, end = float(cue["start"]), float(cue["end"])
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError("Caption times must be numbers in seconds.") from exc
        text = str(cue.get("text") or "").strip()
        if (not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end <= duration + .1
                or start < previous or len(text) > 500):
            raise ValueError("Caption times must be ordered within the video, with up to 500 characters per cue.")
        previous = start
        if text:
            result.append({"start": round(start, 3), "end": round(min(end, duration), 3), "text": text})
    return result


def words_to_cues(words):
    cues, group = [], []
    for word in words:
        if group and (len(group) >= 8 or word["end"] - group[0]["start"] > 4.5
                      or word["start"] - group[-1]["end"] > .6):
            cues.append({"start": group[0]["start"], "end": group[-1]["end"],
                         "text": " ".join(item["text"] for item in group)})
            group = []
        group.append(word)
    if group:
        cues.append({"start": group[0]["start"], "end": group[-1]["end"],
                     "text": " ".join(item["text"] for item in group)})
    return cues


def cues_to_words(cues):
    words = []
    for cue in cues:
        pieces = cue["text"].split()
        step = (cue["end"] - cue["start"]) / max(1, len(pieces))
        words.extend({"start": cue["start"] + i * step,
                      "end": cue["start"] + (i + 1) * step, "text": text}
                     for i, text in enumerate(pieces))
    return words


def subtitle_text(cues, kind="srt"):
    def stamp(seconds):
        total = max(0, round(float(seconds) * 1000))
        hours, total = divmod(total, 3600000)
        minutes, total = divmod(total, 60000)
        sec, ms = divmod(total, 1000)
        return f"{hours:02}:{minutes:02}:{sec:02}{'.' if kind == 'vtt' else ','}{ms:03}"
    blocks = ["WEBVTT\n"] if kind == "vtt" else []
    for index, cue in enumerate(cues, 1):
        # Do not let user text introduce subtitle markup or timing records.
        text = cue["text"].replace("-->", "→").replace("\r", " ").replace("\n", " ")
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        prefix = "" if kind == "vtt" else str(index) + "\n"
        blocks.append(prefix + stamp(cue["start"]) + " --> " + stamp(cue["end"]) + "\n" + text)
    return "\n\n".join(blocks) + "\n"
