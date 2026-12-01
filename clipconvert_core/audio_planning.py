"""Bound complete audio conversions before spending disk space on a source."""
import math
import shutil
from .source_planning import SourcePlan, has_audio, has_video, positive, stream_bytes


def audio_output_bytes(duration, bitrate_kbps):
    duration = positive(duration)
    bitrate = positive(bitrate_kbps)
    if not duration or not bitrate:
        raise ValueError("Audio duration and quality could not be verified.")
    return math.ceil(duration * bitrate * 1000 / 8 * 1.08) + 1024 * 1024


def plan_audio_source(info, directory, max_source_bytes, max_output_bytes, *, bitrate_kbps=320,
                      reserve_bytes=200 * 1024 * 1024):
    """Prefer audio-only; permit a smaller combined source when necessary.

    A provider's combined video source can be larger than the MP3 download
    limit. Its own bounded source allowance and the extraction output are
    planned together; already-ready files are never deleted to make room.
    """
    duration = positive(info.get("duration"))
    output = audio_output_bytes(duration, bitrate_kbps)
    if output > max_output_bytes:
        raise ValueError("The full audio exceeds the selected download size limit. Choose a lower audio quality.")
    free = shutil.disk_usage(directory).free - reserve_bytes
    source_limit = min(int(max_source_bytes), max(0, int(min(free / 2.1, free - output))))
    formats = info.get("formats") or info.get("requested_formats") or [info]
    available = [item for item in formats if item.get("url") and has_audio(item)
                 and item.get("has_drm") in (None, False, "maybe")]
    # yt-dlp has already sorted formats, including original-language audio.
    audio_only = [item for item in reversed(available) if not has_video(item)]
    # Video quality is irrelevant when only its original audio is requested.
    combined = sorted((item for item in available if has_video(item)),
                      key=lambda item: stream_bytes(item, duration))
    for item in audio_only + combined:
        estimate = math.ceil(stream_bytes(item, duration) * 1.05)
        if 0 < estimate <= source_limit:
            return SourcePlan((item,), estimate, source_limit, output, 0, True)
    if not available:
        raise ValueError("This source has no available audio track to convert.")
    raise ValueError("There is not enough processing space for the full source and MP3. "
                     "Save completed videos or choose a smaller source, then retry.")


def apply_audio_plan(downloader, info, plan):
    selector = downloader.build_format_selector("ba/b")
    selected = list(selector({"formats": list(plan.formats),
                              "has_merged_format": any(has_video(item) for item in plan.formats),
                              "incomplete_formats": False}))
    if len(selected) != 1:
        raise ValueError("The source did not provide one complete audio selection.")
    for key in ("requested_formats", "requested_downloads", "filepath", "__files_to_merge",
                "_filename", "filesize", "filesize_approx", "url", "format", "format_id",
                "ext", "protocol", "width", "height", "resolution", "fps", "vcodec",
                "acodec", "vbr", "abr", "tbr", "audio_channels", "asr"):
        info.pop(key, None)
    info.update(selected[0])
