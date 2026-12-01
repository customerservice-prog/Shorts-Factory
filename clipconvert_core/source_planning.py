"""Choose complete source streams that fit the processing workspace.

yt-dlp's max_filesize applies to each downloaded stream. A video and its audio
also need room for the merged file, and branding needs a second output. Plan
those phases together before starting a potentially hour-long transfer.
"""
import json
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


MIB = 1024 * 1024
RESERVE_BYTES = 180 * MIB
LONG_VIDEO_SECONDS = 15 * 60


def positive(value):
    if isinstance(value, bool):
        return 0
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else 0
    except (TypeError, ValueError):
        return 0


def resolution(item):
    dimensions = [positive(item.get(key)) for key in ("width", "height")]
    return int(min(value for value in dimensions if value)) if any(dimensions) else 0


def has_video(item):
    return item.get("vcodec") != "none" and bool(
        item.get("vcodec") or item.get("width") or item.get("height") or item.get("ext") in ("mp4", "mkv", "webm", "mov"))


def has_audio(item):
    # An unspecified codec on a combined format is not evidence of silence.
    return item.get("acodec") != "none"


def video_bitrate(item):
    """Conservative planning rates for sources without size/bitrate metadata."""
    edge = resolution(item) or 1080
    rate = next((rate for limit, rate in ((240, 600), (360, 1200), (480, 2000),
                                         (720, 3500), (1080, 6000), (1440, 10000))
                 if edge <= limit), 20000)
    return rate * max(1, (positive(item.get("fps")) or 30) / 30)


def stream_bytes(item, duration):
    exact = positive(item.get("filesize"))
    if exact:
        return math.ceil(exact)
    approximate = positive(item.get("filesize_approx"))
    if approximate:
        return math.ceil(approximate * 1.2)
    bitrate = positive(item.get("tbr"))
    if not bitrate:
        bitrate = positive(item.get("vbr")) if has_video(item) else 0
        if has_video(item) and not bitrate:
            bitrate = video_bitrate(item)
        if has_audio(item):
            bitrate += positive(item.get("abr")) or 320
    return math.ceil(duration * bitrate * 1000 / 8 * 1.2)


def render_bytes(video, duration, audio):
    # A bounded x264 export with its full audio/timeline, including mux overhead.
    rate = max(500, video_bitrate(video)) + (256 if audio else 0)
    return math.ceil(duration * rate * 1000 / 8 * 1.08)


@dataclass(frozen=True)
class SourcePlan:
    formats: tuple
    estimated_bytes: int
    source_limit: int
    output_bytes: int
    resolution: int
    audio_expected: bool


def plan_source(info, source_directory, max_bytes, *, quality=0, output_directory=None,
                reserve_bytes=RESERVE_BYTES):
    """Select one video and its audio using metadata; perform no network I/O."""
    duration = positive(info.get("duration"))
    if not duration:
        raise ValueError("Video duration could not be verified.")
    formats = info.get("formats") or info.get("requested_formats") or [info]
    formats = [item for item in formats if item.get("url")
               and item.get("has_drm") in (None, False, "maybe")]
    videos = [item for item in formats if has_video(item)]
    audio = [item for item in formats if not has_video(item) and has_audio(item)]
    if not videos:
        raise ValueError("No complete video format is available for this source.")
    if quality:
        videos = [item for item in videos if resolution(item) and resolution(item) <= quality]
    elif duration >= LONG_VIDEO_SECONDS:
        # The complete timeline matters more than an unnecessary 4K source.
        # Keep a sole native format usable when the provider offers no alternative.
        bounded = [item for item in videos if 0 < resolution(item) <= 1080]
        if bounded:
            videos = bounded
        normal_fps = [item for item in videos if (positive(item.get("fps")) or 30) <= 30]
        if normal_fps:
            videos = normal_fps
    if not videos:
        raise ValueError("No source format is available at the selected resolution.")

    source_directory = Path(source_directory)
    source_free = shutil.disk_usage(source_directory).free - reserve_bytes
    output_free, same_disk = None, False
    if output_directory is not None:
        output_directory = Path(output_directory)
        output_free = shutil.disk_usage(output_directory).free - reserve_bytes
        same_disk = source_directory.stat().st_dev == output_directory.stat().st_dev
        if same_disk:
            source_free = min(source_free, output_free)

    # Formats are already ordered by yt-dlp, including original-language audio.
    indices = {id(item): index for index, item in enumerate(formats)}
    videos.sort(key=lambda item: (
        resolution(item), min(positive(item.get("fps")) or 30, 30),
        str(item.get("vcodec") or "").startswith(("avc", "h264")),
        indices[id(item)]), reverse=True)
    audio.reverse()
    for video in videos:
        choices = [(video,)] if has_audio(video) else [(video, track) for track in audio]
        # A genuinely silent source is allowed, but never drop an available audio track.
        if not choices and not audio:
            choices = [(video,)]
        for selected in choices:
            expected_audio = any(has_audio(item) for item in selected)
            raw_bytes = sum(stream_bytes(item, duration) for item in selected)
            estimate = math.ceil(raw_bytes * 1.05)
            output = render_bytes(video, duration, expected_audio) if output_directory is not None else 0
            # Merge/fixup writes its output before removing original streams.
            # Reserving two copies also covers progressive HLS container repairs.
            source_limit = min(int(max_bytes), max(0, int(source_free / 2.1)))
            if same_disk:
                source_limit = min(source_limit, max(0, source_free - output))
            elif output_free is not None and output > output_free:
                continue
            if 0 < estimate <= source_limit:
                return SourcePlan(tuple(selected), estimate, source_limit, output,
                                  resolution(video), expected_audio)
    raise ValueError("There is not enough processing space for the full video and audio. "
                     "Save finished exports to free space, or choose a smaller source.")


def apply_plan(downloader, info, plan):
    """Let yt-dlp construct the selected combined-format metadata correctly."""
    formats = list(plan.formats)
    selector = downloader.build_format_selector("bv+ba/b/bv")
    selected = list(selector({"formats": formats,
                              "has_merged_format": any(has_video(item) and has_audio(item) for item in formats),
                              "incomplete_formats": not any(has_audio(item) for item in formats)}))
    if len(selected) != 1:
        raise ValueError("The source did not provide one complete video and audio selection.")
    # Remove fields from the previous unrestricted Auto selection. In particular,
    # its requested_formats/URL/filesize must not survive a progressive fallback.
    chosen = dict(selected[0])
    for key in ("requested_formats", "requested_downloads", "filepath", "__files_to_merge",
                "_filename", "filesize", "filesize_approx", "url", "format", "format_id",
                "ext", "protocol", "width", "height", "resolution", "fps", "vcodec",
                "acodec", "vbr", "abr", "tbr", "audio_channels", "asr"):
        info.pop(key, None)
    info.update(chosen)


def workspace_bytes(directory):
    total = 0
    for path in Path(directory).rglob("*"):
        try:
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        except FileNotFoundError:
            # Parallel fragment workers may unlink an already-appended fragment
            # between listing and stat; the aggregate .part file owns its bytes.
            continue
    return total


def check_download_space(directory, plan, *, reserve_bytes=RESERVE_BYTES):
    if workspace_bytes(directory) > plan.source_limit:
        raise ValueError("The combined video and audio exceed the available processing space.")
    if shutil.disk_usage(directory).free < reserve_bytes:
        raise ValueError("Temporary processing space is full. Save finished exports and try again.")


def verify_complete_media(path, expected_duration, *, video=True, audio=True):
    """Reject truncated transfers before exposing the source as a finished file."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration",
         "-of", "json", str(path)], capture_output=True, text=True, check=False, timeout=35)
    if result.returncode:
        raise ValueError("The completed media could not be verified.")
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise ValueError("The completed media could not be verified.") from exc
    streams = data.get("streams") or []
    video_track = next((item for item in streams if item.get("codec_type") == "video"), None)
    if video and video_track is None:
        raise ValueError("The completed video is missing its video track.")
    if audio and not any(item.get("codec_type") == "audio" for item in streams):
        raise ValueError("The completed video is missing its original audio.")
    durations = [positive((data.get("format") or {}).get("duration"))]
    if video_track and positive(video_track.get("duration")):
        durations.append(positive(video_track["duration"]))
    if not all(value and abs(value - expected_duration) <= 2 for value in durations):
        raise ValueError("The download did not contain the full original duration. Try converting the source again.")
