"""Private link extraction for the full-video Shorts Factory pipeline."""
import math
import shutil
from pathlib import Path


MAX_LINKS = 20
RESERVE_BYTES = 180 * 1024 * 1024


class PipelineCancelled(Exception):
    """A requested cancellation observed at a processing checkpoint."""


def parse_urls(core, text):
    values = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not 1 <= len(values) <= MAX_LINKS:
        raise ValueError(f"Paste between 1 and {MAX_LINKS} video links, one per line.")
    return list(dict.fromkeys(core.source_url(value) for value in values))


def download_source(core, url, directory, progress, check_cancelled, max_bytes):
    """Download into a caller-owned temporary folder without publishing a core job.

    The caller always removes this folder, including incomplete fragments and
    merger output. The shared converter's source rules and extraction fallbacks
    remain the authority for supported public links.
    """
    url = core.source_url(url)
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_cancelled()
    if shutil.disk_usage(directory).free < RESERVE_BYTES:
        raise ValueError("Temporary processing space is full. Try again after current processing finishes.")
    options = {
        "source_address": "::" if core._env("PREFER_IPV6") == "1" else "0.0.0.0",
        "js_runtimes": {"node": {}}, "quiet": True, "no_warnings": True,
        "noplaylist": True, "ignoreerrors": False, "cachedir": False,
        "socket_timeout": 20, "retries": 2, "fragment_retries": 2,
        "concurrent_fragment_downloads": min(8, max(1, int(core._env("DOWNLOAD_FRAGMENTS", "6")))),
        # A fixed basename avoids trusting an extractor's media id as a path.
        "outtmpl": str(directory / "source.%(ext)s"), "restrictfilenames": True,
        "max_filesize": max_bytes,
    }

    def notify(message):
        check_cancelled()
        progress(.03, message)

    info, access_options = core.fetch_source_info(url, options, "mp4", 0, notify=notify)
    check_cancelled()
    if not info or info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise ValueError("Live videos can be processed after they finish.")
    duration = info.get("duration")
    if (not isinstance(duration, (int, float)) or not math.isfinite(duration)
            or not 0 < duration <= core.DURATION_LIMIT["mp4"]):
        raise ValueError("Choose a finished video with a verified duration of up to four hours.")
    estimated = info.get("filesize") or info.get("filesize_approx") or 0
    if estimated and estimated > max_bytes:
        raise ValueError("This source exceeds the supported video size.")
    if estimated and shutil.disk_usage(directory).free < estimated + RESERVE_BYTES:
        raise ValueError("There is not enough temporary space for this video. Try a smaller source.")

    def check_storage():
        check_cancelled()
        written = sum(path.stat().st_size for path in directory.iterdir()
                      if path.is_file() and not path.is_symlink())
        if written > max_bytes:
            raise ValueError("This source exceeds the supported video size.")
        if shutil.disk_usage(directory).free < RESERVE_BYTES:
            raise ValueError("Temporary processing space is full. Try a smaller source.")

    def download_progress(update):
        check_storage()
        if update.get("status") == "downloading":
            downloaded = update.get("downloaded_bytes") or 0
            total = update.get("total_bytes") or update.get("total_bytes_estimate") or 0
            if downloaded > max_bytes or total > max_bytes:
                raise ValueError("This source exceeds the supported video size.")
            fraction = min(.85, .08 + .77 * downloaded / total) if total else .15
            progress(fraction, "Converting your link: downloading the full video and original audio…")
        elif update.get("status") == "finished":
            progress(.88, "Preparing the full video for your channel settings…")

    def merge_progress(update):
        check_cancelled()
        processor = str(update.get("postprocessor") or "")
        if update.get("status") == "started" and (processor == "Merger" or processor.startswith("Fixup")):
            check_storage()
            details = update.get("info_dict") or {}
            inputs = details.get("__files_to_merge") or [details.get("filepath")]
            copy_bytes = sum(Path(path).stat().st_size for path in inputs if path and Path(path).is_file())
            # FFmpeg writes a new output before yt-dlp removes its input
            # streams. Reserve room for that second copy at the actual merge
            # boundary, when the downloaded sizes are known.
            if shutil.disk_usage(directory).free < copy_bytes + RESERVE_BYTES:
                raise ValueError("There is not enough temporary space to finish preparing this video. Try a smaller source.")
        progress(.93, "Combining the original video and audio…")

    options.update(access_options)
    options.update(core.youtube_output_options("mp4", 0))
    options.update(progress_hooks=[download_progress], postprocessor_hooks=[merge_progress])
    with core.yt_dlp.YoutubeDL(options) as downloader:
        downloader.process_info(info)
    check_cancelled()
    # process_info mutates filepath only after a successful download enters
    # postprocessing. A max_filesize skip can return without raising and leave
    # source.f137.mp4 behind; that video-only stream is not a completed merge.
    completed = info.get("filepath")
    path = Path(completed) if completed else None
    if (path is None or path.suffix.lower() not in (".mp4", ".mkv", ".webm", ".mov", ".m4v")
            or path.name != "source" + path.suffix or path.is_symlink()
            or path.resolve().parent != directory.resolve() or not path.is_file()
            or not 0 < path.stat().st_size <= max_bytes):
        raise ValueError("The source did not produce one complete video for processing.")
    progress(1, "Video converted. Applying your channel settings…")
    return {"path": path, "title": str(info.get("title") or "Video")[:180],
            "duration": duration, "provider": "facebook" if core.is_facebook_source(url) else "youtube"}
