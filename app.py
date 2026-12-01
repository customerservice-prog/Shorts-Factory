import asyncio
import errno
import hmac
import json
import logging
import os
import zipfile
from copy import deepcopy
import re
import shutil
import subprocess
import secrets
import tempfile
import threading
import time
import uuid
import importlib.util
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.requests import ClientDisconnect

from pipeline import make_shorts, generate_thumbnail, probe_video, render_clip
from branding import BRAND_DIR, PROFILE_ID, brand_path, list_brands, save_brand
from review import PLATFORMS, AUDIO_RIGHTS, ORIGINALITY, inspect_export, risk_review
from brand_only import LONG_VIDEO_SECONDS, POSITIONS, brand_full_video, probe_media
from show_style import create_subtitle_file, create_follow_banner
from overlay_cleanup import mask_active, merge_cleanup_regions, normalize_masks, suggest_text_masks
from cleanup_render import validate_cleanup_mode
from cleanup_preservation import automatic_regions_around_protected_logo
from cleanup_preview import preview_frame
from pipeline import transcribe
import video_uploads
import link_pipeline
from export_downloads import ExportDownloads
from clipconvert_integration import NamespacedConverter
from processing_capacity import (processing_slot, capacity_status, input_allocation,
                                 CapacityBusy, InsufficientInputSpace)
import workflow_support as workflow

BASE = Path(os.getenv("DATA_DIR", "./data")).resolve()
BASE.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = video_uploads.DIRECTORY
STATIC = Path(__file__).resolve().parent / "static"
MIB = 1024 * 1024
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "750")) * MIB
MAX_FULL_UPLOAD = max(MAX_UPLOAD, int(os.getenv("MAX_FULL_UPLOAD_MB", "8192")) * MIB)
MEDIA_COOKIE = "shorts_media_access"
MEDIA_TOKEN = secrets.token_urlsafe(32)
PASSWORD = os.getenv("APP_PASSWORD", "")
# Temporary open access is an explicit deployment choice. Preserve the saved
# password so the same service can be locked again without replacing a secret.
PASSWORD_REQUIRED = os.getenv("APP_REQUIRE_PASSWORD", "true").strip().lower() != "false"
HOSTED = bool(os.getenv("RAILWAY_PROJECT_ID") or os.getenv("RENDER") or os.getenv("HOSTED_MODE"))
EXECUTOR = ThreadPoolExecutor(max_workers=max(1, min(2, int(os.getenv("WORKERS", "1")))))
LOCK = threading.RLock()
THUMB_LOCK = threading.Lock()
ALLOWED_VIDEOS = video_uploads.VIDEO_EXTENSIONS
ALLOWED_LOGOS = {".png", ".webp", ".jpg", ".jpeg"}
ACTIVE_JOB_STATUSES = ("queued", "downloading", "analyzing", "rendering")
LOGGER = logging.getLogger("uvicorn.error")
SHUTTING_DOWN = threading.Event()
QUEUED_JOBS = set()


class ProcessingPaused(Exception):
    """Leave private source/checkpoints available for the next container."""


@asynccontextmanager
async def lifespan(_app):
    SHUTTING_DOWN.clear()
    await asyncio.to_thread(cleanup_stored_sources)
    sweeper = asyncio.create_task(video_uploads.expire_idle_uploads())
    download_sweeper = asyncio.create_task(expire_download_receipts())
    try:
        async with converter.lifespan():
            yield
    finally:
        SHUTTING_DOWN.set()
        sweeper.cancel()
        download_sweeper.cancel()
        with suppress(asyncio.CancelledError):
            await sweeper
        with suppress(asyncio.CancelledError):
            await download_sweeper


app = FastAPI(title="Shorts Factory", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)


def protect(x_access_key: str | None):
    if not PASSWORD_REQUIRED:
        return
    if HOSTED and not PASSWORD:
        raise HTTPException(503, "Administrator must set APP_PASSWORD before processing uploads.")
    if PASSWORD and not hmac.compare_digest(x_access_key or "", PASSWORD):
        raise HTTPException(401, "Incorrect access password.")


@app.post("/api/media-session")
def open_media_session(request: Request, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.set_cookie(MEDIA_COOKIE, MEDIA_TOKEN, httponly=True, secure=request.url.scheme == "https",
                        samesite="strict", path="/api/jobs/")
    response.set_cookie(MEDIA_COOKIE, MEDIA_TOKEN, httponly=True, secure=request.url.scheme == "https",
                        samesite="strict", path="/clipconvert")
    return response


def protect_media(request: Request, x_access_key: str | None = None):
    if HOSTED and not PASSWORD:
        protect(None)
    cookie = request.cookies.get(MEDIA_COOKIE, "")
    if cookie and hmac.compare_digest(cookie.encode(), MEDIA_TOKEN.encode()):
        return
    protect(x_access_key if x_access_key is not None else request.headers.get("x-access-key"))


@app.post("/api/video-uploads", status_code=201)
async def begin_video_upload(filename: str = Form(..., max_length=512), size: int = Form(...),
                             x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    return {"upload_id": video_uploads.begin(filename, size, MAX_FULL_UPLOAD)}


@app.put("/api/video-uploads/{upload_id}")
async def write_video_upload(upload_id: str, offset: int, request: Request,
                             x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    try:
        return {"offset": await video_uploads.write(upload_id, offset, request)}
    except ClientDisconnect:
        return Response(status_code=499)


@app.delete("/api/video-uploads/{upload_id}", status_code=204)
async def cancel_video_upload(upload_id: str, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    await video_uploads.discard(upload_id)
    return Response(status_code=204)


def job_dir(job_id: str) -> Path:
    if len(job_id) != 20 or not all(c in "0123456789abcdef" for c in job_id):
        raise HTTPException(404, "Job not found")
    return BASE / job_id


def record_path(job_id: str) -> Path:
    return job_dir(job_id) / "job.json"


def read_job(job_id: str) -> dict:
    try:
        return json.loads(record_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise HTTPException(404, "Job not found")


def save_job(job: dict):
    with LOCK:
        target = record_path(job["id"])
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)


def update_job(job_id: str, **fields):
    with LOCK:
        job = read_job(job_id)
        job.update(fields)
        job["updated_at"] = int(time.time())
        save_job(job)


def public_job(job: dict) -> dict:
    public = {key: value for key, value in job.items()
              if key not in ("source", "logo", "download_receipts", "pipeline_workspace", "caption_cues")}
    output = job_dir(job["id"]) / "outputs"
    public["clips"] = [{**clip, "available": not clip.get("downloaded", False)
                        and (output / clip.get("file", "")).is_file()}
                       for clip in job.get("clips", [])]
    public["available_exports"] = sum(clip["available"] for clip in public["clips"])
    if job.get("mode") == "brand_only":
        public["workflow_mode"] = "automatic" if workflow.automatic_workflow(job) else "review"
        # A visual advisory never changes whether a verified file is ready.
        # Actual codec, complete duration and audio checks run in the encoder.
        public["download_ready"] = bool(job.get("status") == "completed" and any(
            clip["available"] and clip.get("technical", {}).get("verified") is True
            for clip in public["clips"]))
    source = job.get("source")
    public["source_available"] = bool(
        job.get("status") in ("completed", "awaiting_review") and source and Path(source).is_file()
    )
    public["can_retry"] = job.get("mode") == "brand_only" and job.get("status") not in ACTIVE_JOB_STATUSES
    return public


downloads = ExportDownloads(job_dir, read_job, save_job, LOCK)


async def expire_download_receipts():
    while True:
        await asyncio.sleep(300)
        def sweep():
            with LOCK:
                current = []
                for folder in iter_job_folders():
                    try:
                        current.append(read_job(folder.name))
                    except HTTPException:
                        continue
                downloads.cleanup(current)
        await asyncio.to_thread(sweep)


def iter_job_folders(newest_first: bool = False) -> list[Path]:
    """Read only our own 20-character hex job folders.

    Railway persistent disks can contain system-owned folders such as
    lost+found, which are not readable by the unprivileged app process.
    Never probe inside them or let one unreadable folder break the API.
    """
    discovered = []
    for folder in BASE.iterdir():
        name = folder.name
        if len(name) != 20 or any(c not in "0123456789abcdef" for c in name):
            continue
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            record = folder / "job.json"
            if not record.is_file():
                continue
            discovered.append((folder.stat().st_mtime, folder))
        except OSError:
            continue
    discovered.sort(key=lambda entry: entry[0], reverse=newest_first)
    return [folder for _, folder in discovered]


def cleanup_old_jobs():
    # Existing Railway services may still define JOB_TTL_HOURS=48.
    # NEVER delete finished projects on that setting alone.
    # Automatic cleanup requires a separate, explicit, opt-in switch.
    if os.getenv("AUTODELETE_FINISHED_JOBS", "false").lower() not in ("true", "1"):
        return
    ttl_hours = int(os.getenv("JOB_TTL_HOURS", "0"))
    if ttl_hours <= 0:
        return
    age_limit = ttl_hours * 3600
    for folder in iter_job_folders():
        try:
            job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
            if (job.get("status") in ACTIVE_JOB_STATUSES or
                    job.get("reframe", {}).get("status") in ACTIVE_JOB_STATUSES):
                continue
            if time.time() - folder.stat().st_mtime > age_limit:
                shutil.rmtree(folder)
        except (OSError, ValueError):
            continue


def remove_source(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        LOGGER.warning("Could not remove a Shorts Factory source upload", exc_info=True)
        return False


def cleanup_stored_sources():
    """Recover durable jobs, and release obsolete inputs from older versions."""
    removed = 0
    resume = []
    for folder in iter_job_folders():
        try:
            job = read_job(folder.name)
        except HTTPException:
            continue
        updates = {}
        source = Path(job.get("source") or "")
        if job.get("resume_supported") and job.get("mode") == "brand_only":
            automatic_pending = (job.get("status") == "awaiting_review" and
                                 workflow.automatic_workflow(job))
            if job.get("status") in ACTIVE_JOB_STATUSES or automatic_pending:
                if job.get("cancel_requested"):
                    shutil.rmtree(folder / ".work", ignore_errors=True)
                    shutil.rmtree(folder / "outputs", ignore_errors=True)
                    updates.update(status="cancelled", source=None, pipeline_workspace=None,
                                   note="Cancelled processing files were removed.")
                elif durable_source(job) or job.get("source_url"):
                    updates.update(status="queued", stage="queued", progress=1,
                                   resume_count=int(job.get("resume_count", 0)) + 1,
                                   note="Finishing your video automatically." if automatic_pending else
                                        "Resuming this video after a server restart.")
                    if automatic_pending:
                        updates.update(workflow_mode="automatic", review_before_render=False,
                                       render_requested=True)
                    resume.append(job["id"])
                else:
                    updates.update(status="interrupted", retryable=True,
                                   note="The working source is unavailable. Choose Retry and upload the original.")
            if updates:
                update_job(folder.name, **updates)
            # Completed/review sources are held only until the final save.
            continue
        if source.suffix in ALLOWED_VIDEOS and source == folder / ("source" + source.suffix):
            if remove_source(source):
                removed += 1
                updates["source"] = None
        if job.get("source_type") == "link" and job.get("pipeline_workspace"):
            clean_link_workspace(job)
            updates.update(source=None, pipeline_workspace=None)
            if job.get("status") != "completed":
                shutil.rmtree(folder / "outputs", ignore_errors=True)
        # Processing runs in this process. Jobs left active by a previous
        # container can no longer make progress.
        if job.get("status") in ACTIVE_JOB_STATUSES:
            if job.get("source_type") == "link":
                clean_link_workspace(job)
                shutil.rmtree(folder / "outputs", ignore_errors=True)
                updates.update(status="interrupted", stage="failed", source=None,
                               pipeline_workspace=None, retryable=True,
                               note="Processing interrupted by a restart. Submit the link again.")
            else:
                updates.update(status="interrupted", note="Processing interrupted by a restart. Upload again.")
        reframe = job.get("reframe", {})
        if reframe.get("status") in ACTIVE_JOB_STATUSES:
            updates["reframe"] = {**reframe, "status": "failed",
                                  "error": "Processing interrupted by a restart. Try again."}
        if updates:
            try:
                update_job(folder.name, **updates)
            except OSError:
                LOGGER.warning("Could not update an interrupted Shorts Factory job", exc_info=True)
    if removed:
        LOGGER.info("Removed %d previously stored original uploads", removed)
    for job_id in resume:
        enqueue_job(job_id)


def durable_source(job):
    value = job.get("source")
    if not value:
        return None
    source = Path(value)
    workspace = job_dir(job["id"]) / ".work"
    if (source.suffix.lower() in ALLOWED_VIDEOS and source.is_file() and not source.is_symlink()
            and source.resolve().parent == workspace.resolve()):
        return source
    return None


@contextmanager
def input_copy_capacity(byte_count, job_key=None):
    try:
        with input_allocation(BASE, byte_count, job_key=job_key, reserve_bytes=180 * MIB):
            yield
    except CapacityBusy as exc:
        raise HTTPException(429, "Waiting for the current video to release processing space. Your queued upload can be retried.",
                            headers={"Retry-After": "3"}) from exc
    except InsufficientInputSpace as exc:
        raise HTTPException(507, "Save finished exports to release space before uploading the next video.") from exc


def incoming_video_size(video, upload_id):
    if upload_id is not None:
        upload = video_uploads.get(upload_id)
        upload.last_activity = time.monotonic()
        return upload.size
    return int(getattr(video, "size", None) or MAX_FULL_UPLOAD)


def persist_source(job_id, source, *, allocation_held=False):
    """Move a finished upload into its job's private recoverable workspace."""
    source = Path(source)
    folder = job_dir(job_id) / ".work"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / ("source" + source.suffix.lower())
    if source.resolve() == target.resolve():
        return target
    copy_bytes = source.stat().st_size if source.stat().st_dev != folder.stat().st_dev else 0
    if allocation_held:
        shutil.move(str(source), str(target))
    else:
        with input_copy_capacity(copy_bytes, job_key="studio:" + job_id):
            shutil.move(str(source), str(target))
    return target


def enqueue_job(job_id):
    with LOCK:
        if job_id in QUEUED_JOBS:
            return
        QUEUED_JOBS.add(job_id)
        try:
            future = EXECUTOR.submit(run_queued_job, job_id)
        except Exception:
            QUEUED_JOBS.discard(job_id)
            raise
        future.add_done_callback(lambda _future: release_queued_job(job_id))


def release_queued_job(job_id):
    with LOCK:
        QUEUED_JOBS.discard(job_id)
        if SHUTTING_DOWN.is_set():
            return
        try:
            job = read_job(job_id)
        except HTTPException:
            return
        # Review becomes visible just before its preparation worker exits.
        # A render accepted during that interval is already durable, but its
        # first enqueue sees the old worker registration. Hand it over now.
        if (job.get("status") == "queued" and job.get("render_requested")
                and not job.get("cancel_requested")):
            enqueue_job(job_id)


def run_queued_job(job_id):
    try:
        with processing_slot("studio:" + job_id, kind="studio",
                             check_cancelled=lambda: require_link_running(job_id),
                             on_wait=lambda: update_job(job_id, status="queued", note="Waiting for the current video to release processing space…")):
            job = read_job(job_id)
            if job.get("source_type") == "link":
                process_brand_link(job_id)
            elif job.get("mode") == "brand_only":
                process_brand_only(job_id)
            else:
                process(job_id)
    except ProcessingPaused:
        update_job(job_id, status="queued", stage="queued", note="Processing will resume after the server update.")
    except link_pipeline.PipelineCancelled:
        job = read_job(job_id)
        clean_link_workspace(job)
        update_job(job_id, status="cancelled", stage="cancelled", source=None, pipeline_workspace=None,
                   note="Cancelled. Temporary video files were removed.")
    except Exception:
        LOGGER.exception("Queued video failed before a processing stage could report its result")
        job = read_job(job_id)
        clean_link_workspace(job)
        cancelled = job.get("cancel_requested") or job.get("status") == "cancelled"
        update_job(job_id, status="cancelled" if cancelled else "failed", stage="cancelled" if cancelled else "failed",
                   source=None, pipeline_workspace=None, retryable=True,
                   note="Cancelled. Temporary video files were removed." if cancelled else "This processing job could not start. Retry the video.")


def process(job_id: str):
    job = read_job(job_id)
    source = Path(job["source"]) if job.get("source") else None
    try:
        def progress(percent: int, status: str, note: str):
            update_job(job_id, progress=max(0, min(100, int(percent))), status=status, note=note)
        result = make_shorts(job, job_dir(job_id), progress)
        remove_source(source)
        update_job(job_id, source=None, progress=100, status="completed",
                   note="Your shorts are ready.", clips=result["clips"],
                   warnings=result["warnings"], transcript=result["transcript"],
                   zip_file=result["zip_file"], review=result["review"])
    except Exception as exc:
        remove_source(source)
        shutil.rmtree(job_dir(job_id) / "outputs", ignore_errors=True)
        update_job(job_id, source=None, status="failed", note=str(exc)[:500], progress=0)


def require_link_running(job_id: str):
    if SHUTTING_DOWN.is_set():
        raise ProcessingPaused()
    job = read_job(job_id)
    if job.get("cancel_requested") or job.get("status") == "cancelled":
        raise link_pipeline.PipelineCancelled()


def clean_link_workspace(job: dict):
    """Only remove this pipeline's own temporary extraction directory."""
    value = job.get("pipeline_workspace")
    if not value:
        return
    path = Path(value)
    durable = job_dir(job["id"]) / ".work"
    if path == durable and not durable.is_symlink():
        shutil.rmtree(durable, ignore_errors=True)
        return
    current_root = path.parent.resolve() == UPLOAD_DIR.resolve()
    previous_root = (path.parent.name.startswith("shorts-factory-inputs-")
                     and path.parent.parent.resolve() == Path(tempfile.gettempdir()).resolve())
    if path.name.startswith("link-" + job["id"] + "-") and (current_root or previous_root):
        if path.is_symlink():
            path.unlink(missing_ok=True)
        else:
            shutil.rmtree(path, ignore_errors=True)


def process_brand_link(job_id: str):
    """Persist stage boundaries so a restart can continue a long branding job."""
    job = read_job(job_id)
    workspace = job_dir(job_id) / ".work"
    try:
        require_link_running(job_id)
        core = converter.load()
        workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
        update_job(job_id, pipeline_workspace=str(workspace), resume_supported=True)
        path = durable_source(job)
        if path is None:
            if (job.get("source") or job.get("source_duration") or
                    job.get("source_original_duration") or job.get("cleanup_selection_reviewed")):
                # A fresh download is not the immutable source whose edits
                # were reviewed earlier, even if the provider URL is the same.
                with LOCK:
                    current = workflow.reset_source_edits(read_job(job_id))
                    current["source"] = None
                    save_job(current)
                    job = current
                for name in ("scan.json", "speech.json", "render.json"):
                    (workspace / name).unlink(missing_ok=True)
                for name in ("captions.json", "show_captions.ass"):
                    (job_dir(job_id) / name).unlink(missing_ok=True)
            update_job(job_id, status="downloading", stage="converting", progress=2,
                       note="Checking your video link…", error_code=None, retryable=True)

            def progress(fraction, note):
                require_link_running(job_id)
                latest = read_job(job_id)
                update_job(job_id, progress=max(latest.get("progress", 0), min(39, 2 + int(fraction * 37))), note=note)

            for attempt in range(3):
                try:
                    source = link_pipeline.download_source(core, job["source_url"], workspace, progress,
                        lambda: require_link_running(job_id), MAX_FULL_UPLOAD, output_directory=BASE)
                    break
                except (link_pipeline.PipelineCancelled, ProcessingPaused):
                    raise
                except Exception as exc:
                    details = core.conversion_error(job["source_url"], exc)
                    if not details.get("retryable") or attempt == 2:
                        raise
                    require_link_running(job_id)
                    update_job(job_id, retry_attempt=attempt + 1,
                               note="The source connection was interrupted. Retrying automatically…")
            require_link_running(job_id)
            path = Path(source["path"])
            if path.is_symlink() or path.resolve().parent != workspace.resolve() or not path.is_file():
                raise ValueError("The converted source is unavailable for processing.")
            downloaded = probe_media(path)
            tolerance = max(2, min(5, source["duration"] * .001))
            video_duration = downloaded.get("video_duration")
            if (downloaded["duration"] + tolerance < source["duration"] or
                    (isinstance(video_duration, (int, float)) and video_duration > 0
                     and video_duration + tolerance < source["duration"])):
                raise ValueError("The source download was incomplete. Retry the link or upload the original full video.")
            if source.get("source_audio_expected") and not downloaded["has_audio"]:
                raise ValueError("The original audio did not finish downloading. Retry the link or upload the original video.")
            update_job(job_id, source=str(path), filename=source["title"][:140] + ".mp4",
                       source_title=source["title"], source_duration=downloaded["duration"],
                       source_original_duration=source["duration"], source_resolution=source.get("source_resolution"))
        update_job(job_id, stage="processing", status="analyzing", progress=40,
                   note="Source ready. Applying your channel settings…")
        process_brand_only(job_id)
    except ProcessingPaused:
        update_job(job_id, status="queued", stage="queued", note="Processing will resume after the server update.")
    except link_pipeline.PipelineCancelled:
        shutil.rmtree(job_dir(job_id) / "outputs", ignore_errors=True)
        update_job(job_id, status="cancelled", stage="cancelled", progress=0,
                   note="Processing cancelled. Temporary video files were removed.", retryable=True)
    except Exception as exc:
        latest = read_job(job_id)
        shutil.rmtree(job_dir(job_id) / "outputs", ignore_errors=True)
        if latest.get("cancel_requested"):
            update_job(job_id, status="cancelled", stage="cancelled", progress=0,
                       note="Processing cancelled. Temporary video files were removed.", retryable=True)
        else:
            details = converter.load().conversion_error(job["source_url"], exc)
            update_job(job_id, status="failed", stage="failed", progress=0,
                       note=details["error"], error_code=details["error_code"], retryable=details["retryable"])
    finally:
        latest = read_job(job_id)
        if latest.get("status") in ("failed", "cancelled"):
            clean_link_workspace({"id": job_id, "pipeline_workspace": str(workspace)})
            update_job(job_id, source=None, pipeline_workspace=None)


def process_brand_only(job_id: str):
    """Preserve all source footage while applying the selected full-video settings."""
    job = read_job(job_id)
    source = Path(job["source"]) if job.get("source") else None
    linked = job.get("source_type") == "link"

    def report(**fields):
        require_link_running(job_id)
        if linked:
            if "progress" in fields:
                fields["progress"] = 40 + int(fields["progress"] * .6)
            fields.setdefault("stage", "completed" if fields.get("status") == "completed" else "processing")
        update_job(job_id, **fields)

    try:
        require_link_running(job_id)
        if source is None:
            raise ValueError("The working source is unavailable. Retry with the original video.")
        source = persist_source(job_id, source)
        update_job(job_id, source=str(source), pipeline_workspace=str(source.parent), resume_supported=True)
        job = read_job(job_id)
        automatic = workflow.automatic_workflow(job)
        signature = workflow.processing_signature(job)
        report(status="rendering", progress=8,
                   note="Branding full video; keeping all original seconds and audio...")
        folder = job_dir(job_id)
        outputs = folder / "outputs"
        outputs.mkdir(exist_ok=True)
        target = outputs / "clip_01.mp4"
        before = probe_media(job["source"])
        cleanup_mode = validate_cleanup_mode(job.get("cleanup_mode", "deep"))
        auto_scan = None
        cleanup_policy = {}
        approved_masks = list(job.get("cleanup_regions", []))
        processing_warnings = []
        if job.get("auto_cleanup"):
            report(status="analyzing", progress=9,
                   note="Scanning across the original video for old logos, text and branded graphics…")
            try:
                def scan_progress(fraction, note):
                    report(status="analyzing", progress=9 + int(fraction * 15), note=note)

                auto_scan = workflow.checkpoint_read(folder, "scan", signature)
                if auto_scan is None:
                    auto_scan = suggest_text_masks(job["source"], before["duration"],
                        mode=cleanup_mode, progress=scan_progress,
                        check_cancelled=lambda: require_link_running(job_id),
                        remove_text=not (job.get("preserve_existing_subtitles") or job.get("keep_existing_text")),
                        remove_graphics=job.get("remove_old_logos", True),
                        protected_logo_path=folder / "brand.png" if job.get("logo_already_embedded") else None)
                    workflow.checkpoint_write(folder, "scan", signature, auto_scan)
                from quality_review import automatic_cleanup_policy
                cleanup_policy = automatic_cleanup_policy(auto_scan, approved_masks,
                    already_reviewed=bool(job.get("cleanup_selection_reviewed")), unattended=automatic)
                if cleanup_policy["blocked_regions"]:
                    auto_scan["review_candidates"] = list(auto_scan.get("review_candidates", [])) + [
                        {**region, "confidence": 100, "reason": "large_automatic_area",
                         "message": "This area was left unchanged to preserve the picture." if automatic else
                                    "This large automatic area needs your review before repair."}
                        for region in cleanup_policy["blocked_regions"]]
                processing_warnings.extend(reason["message"] for reason in cleanup_policy["reasons"])
                if automatic and (cleanup_policy["blocked_regions"] or cleanup_policy["reasons"]):
                    LOGGER.info("Automatic cleanup for %s selected %d regions, skipped %d regions and recorded %d advisories",
                                job_id, len(cleanup_policy["automatic_regions"]),
                                len(cleanup_policy["blocked_regions"]), len(cleanup_policy["reasons"]))
                # Manual selections supplement the full-video scan. Previously
                # a single manual box silently discarded every automatic region.
                if job.get("cleanup_authorized") and not job.get("cleanup_selection_reviewed"):
                    combined = (normalize_masks(approved_masks + cleanup_policy["automatic_regions"])
                                if automatic else merge_cleanup_regions(approved_masks, cleanup_policy["automatic_regions"]))
                    if job.get("logo_already_embedded"):
                        reference = folder / "brand.png"
                        try:
                            if not reference.is_file():
                                reference = brand_path(job["brand_id"])
                            safe = automatic_regions_around_protected_logo(combined,
                                logo_path=reference, frame_width=before["width"], frame_height=before["height"],
                                position=job["logo_position"], logo_size=job.get("logo_size", 30),
                                crop_top=job["crop_top"], crop_bottom=job["crop_bottom"])
                            auto_scan["existing_logo_protected"] = True
                            auto_scan["protected_region_count"] = len(combined) - len(safe)
                            approved_masks = (normalize_masks(approved_masks + [box for box in safe if box not in approved_masks])
                                              if automatic else merge_cleanup_regions(approved_masks, safe))
                        except (OSError, ValueError):
                            processing_warnings.append(
                                "The selected existing logo could not be located from its profile. Automatic repairs were skipped to preserve it; manual cleanup areas still apply.")
                            auto_scan["existing_logo_protected"] = False
                    else:
                        approved_masks = combined
                if auto_scan.get("review_candidates") and not job.get("cleanup_selection_reviewed"):
                    processing_warnings.append(
                        "Uncertain graphics were preserved because they could be part of the original scene." if automatic else
                        "Some graphics could not be distinguished reliably from the scene. Check the final video and mark any remaining areas for cleanup.")
                if auto_scan.get("possible_existing_bajo_logo") and not job.get("logo_already_embedded"):
                    processing_warnings.append(
                        "The source may already have Bajo Mundo branding. Check for duplicate logos.")
                if auto_scan.get("cleanup_difficulty") == "heavy":
                    processing_warnings.append(
                        "This source has extensive on-screen text; automatic cleanup may visibly smear the picture.")
                if (not approved_masks and auto_scan.get("suspected_prior_branding")
                        and not job.get("cleanup_selection_reviewed")):
                    processing_warnings.append(
                        "No reliable cleanup areas were found; uncertain graphics were preserved." if automatic else
                        "Old branding may still be visible. No reliable cleanup area was found; mark the remaining graphic manually.")
                report(source_scan=auto_scan,
                           cleanup_regions_applied=approved_masks, cleanup_mode=cleanup_mode)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                auto_scan = {"error": "scan_unavailable"}
                from quality_review import automatic_cleanup_policy
                cleanup_policy = automatic_cleanup_policy(auto_scan, approved_masks,
                    already_reviewed=bool(job.get("cleanup_selection_reviewed")), unattended=automatic)
                processing_warnings.append(
                    "Automatic overlay analysis failed. Unwanted logos may remain; inspect before publishing.")
                report(source_scan={"error":"scan_unavailable"},
                           cleanup_regions_applied=approved_masks, cleanup_mode=cleanup_mode)
        if job.get("captions_edited"):
            try:
                job["caption_cues"] = workflow.normalize_cues(job.get("caption_cues", []), before["duration"])
            except ValueError as exc:
                if automatic:
                    # Stale edits cannot force an automatic replacement into
                    # an editor or place captions beyond this video's ending.
                    job.update(caption_cues=[], captions_edited=False, caption_language="")
                    update_job(job_id, caption_cues=[], captions_edited=False, caption_language="")
                    signature = workflow.processing_signature(job)
                    processing_warnings.append("Caption timing was regenerated for this video's duration.")
                else:
                    workflow.atomic_json(folder / "captions.json", {
                        "cues": job.get("caption_cues", []), "language": job.get("caption_language", "")})
                    report(status="awaiting_review", stage="awaiting_review", progress=24,
                           source_duration=before["duration"], source_width=before["width"], source_height=before["height"],
                           note="Review caption timing for this video: " + str(exc))
                    return
        captions_path = None
        follow_banner = None
        language = ""
        words = []
        if job.get("subtitle_mode") == "auto":
            if not before["has_audio"]:
                processing_warnings.append("Source has no audio; automatic subtitles were skipped.")
            else:
                report(status="analyzing", progress=25,
                           note="Detecting speech for synchronized captions (not changing footage)...")
                try:
                    def caption_progress(fraction):
                        report(status="analyzing", progress=25 + int(fraction * 19),
                               note=f"Creating speech captions: {min(100, int(fraction * 100))}% of the video analyzed…")

                    previous_speech = workflow.checkpoint_read(folder, "speech", signature)
                    if job.get("captions_edited"):
                        words = workflow.cues_to_words(job.get("caption_cues", []))
                        language = job.get("caption_language", "")
                    elif previous_speech is not None:
                        words, language = previous_speech["words"], previous_speech["language"]
                    else:
                        words, language = transcribe(source, duration=before["duration"],
                            progress=caption_progress, vocabulary=job.get("caption_vocabulary", ""),
                            check_cancelled=lambda: require_link_running(job_id))
                        workflow.checkpoint_write(folder, "speech", signature, {"words": words, "language": language})
                    if words:
                        candidate = folder / "show_captions.ass"
                        count = create_subtitle_file(
                            candidate, words, before["width"], before["height"],
                            style=job.get("subtitle_style", "show")
                        )
                        if count:
                            captions_path = candidate
                        else:
                            processing_warnings.append("No usable speech timestamps; captions not added.")
                    else:
                        processing_warnings.append(
                            "No reliable spoken words detected; left original audio unchanged without invented captions."
                        )
                    if language and language != "es":
                        processing_warnings.append(
                            "Detected language: " + language +
                            ". Captions reflect detected speech; no Spanish translation was performed."
                        )
                except (link_pipeline.PipelineCancelled, ProcessingPaused):
                    raise
                except Exception:
                    processing_warnings.append(
                        "Automatic subtitles were unavailable. Video was still exported without invented captions."
                    )
        cues = job.get("caption_cues", []) if job.get("captions_edited") else workflow.words_to_cues(words)
        workflow.atomic_json(folder / "captions.json", {"cues": cues, "language": language})
        report(source_duration=before["duration"], source_width=before["width"], source_height=before["height"],
               caption_count=len(cues), caption_language=language, cleanup_review=cleanup_policy)
        forced_review = bool(cleanup_policy.get("requires_review"))
        if not automatic and (forced_review or (job.get("review_before_render") and not job.get("render_requested"))):
            report(status="awaiting_review", progress=44, stage="awaiting_review",
                   note=("Automatic cleanup found uncertain or extensive areas. Review the selected repairs before rendering."
                         if forced_review else "Review this video's cleanup areas and captions, then render your MP4."),
                   warnings=processing_warnings)
            return
        if job.get("follow_banner"):
            follow_banner = create_follow_banner(folder / "follow_banner.png")
        report(status="rendering", progress=46,
               note="Repairing old graphic areas, then applying your channel logo and selected captions…"
                    if approved_masks else "Applying your channel logo and selected captions…")
        encode_progress = 46

        def report_render(fraction):
            nonlocal encode_progress
            require_link_running(job_id)
            percent = 46 + int(fraction * 46)
            if percent > encode_progress:
                encode_progress = percent
                report(progress=percent, note="Rendering the full-length MP4…")

        # One shared producer owns the capacity; the private source is already
        # present on the volume and is included in its current free space.
        output_budget = shutil.disk_usage(BASE).free - 128 * MIB
        if output_budget < 52 * MIB:
            raise ValueError("Download and remove finished exports to free space for a new MP4.")
        render_signature = workflow.render_signature(signature, approved_masks,
                                                     [captions_path, job.get("logo"), follow_banner])
        technical = workflow.checkpoint_read(folder, "render", render_signature)
        if not target.is_file() or (technical and target.stat().st_size != technical.get("checkpoint_size")):
            technical = None
        if technical is None:
            technical = brand_full_video(
            job["source"], target, job["logo"],
            position=job["logo_position"],
            crop_top=job["crop_top"], crop_bottom=job["crop_bottom"],
            logo_size=job.get("logo_size", 30),
            logo_opacity=job.get("logo_opacity", 100),
            subtitle_file=captions_path, follow_banner=follow_banner,
            cleanup_regions=approved_masks,
            cleanup_mode=cleanup_mode,
            max_output_bytes=output_budget if before["duration"] >= LONG_VIDEO_SECONDS else None,
            progress=report_render
            )
            technical["checkpoint_size"] = target.stat().st_size
            workflow.checkpoint_write(folder, "render", render_signature, technical)
        technical["source_cleanliness"] = (
            "needs_visual_review" if approved_masks or
            (auto_scan and auto_scan.get("suspected_prior_branding")) else
            "not_certified"
        )
        technical["auto_cleanup_requested"] = bool(job.get("auto_cleanup"))
        technical["cleanup_sampled_frames"] = (auto_scan or {}).get("sampled_frames", 0)
        report(progress=93, note="Checking the finished picture, cleanup areas, duration and audio…")
        from quality_review import review_rendered_video
        try:
            quality = review_rendered_video(source, target, duration=before["duration"],
                cleanup_regions=approved_masks, source_scan=auto_scan,
                cleanup_selection_reviewed=bool(job.get("cleanup_selection_reviewed")),
                crop_top=job["crop_top"], crop_bottom=job["crop_bottom"],
                logo_path=job.get("logo"), logo_position=job["logo_position"],
                logo_size=job.get("logo_size", 30), captions_added=technical["captions_added"],
                follow_banner=bool(job.get("follow_banner")),
                check_cancelled=lambda: require_link_running(job_id), preview_directory=folder / "review")
        except (ProcessingPaused, link_pipeline.PipelineCancelled):
            raise
        except Exception:
            LOGGER.warning("Finished-video review unavailable", exc_info=True)
            quality = {"status": "needs_review", "checked_times": [], "visual_certified": False,
                       "findings": [{"code": "review_unavailable", "severity": "warning", "start": 0,
                                     "message": "The finished-picture check could not complete. Review the video before saving."}]}
        if (job.get("auto_cleanup") and (auto_scan or {}).get("error")) or (
                job.get("subtitle_mode") == "auto" and before["has_audio"] and not technical["captions_added"]):
            quality["status"] = "needs_review"
            quality.setdefault("findings", []).append({"code": "requested_step_incomplete", "severity": "warning",
                "start": 0, "message": "A requested cleanup or caption step was unavailable. Review or retry this video."})
        for finding in [*quality.get("findings", []), *quality.get("previews", [])]:
            for key in ("before_preview", "after_preview"):
                if finding.get(key):
                    finding[key] = "/api/jobs/" + job_id + "/review/" + Path(finding[key]).name
        clip = {
            "file": "clip_01.mp4",
            "title": Path(job["filename"]).stem[:120],
            "start": 0, "end": round(before["duration"], 3),
            "length": round(before["duration"], 3),
            "highlight_score": 0, "captions": technical["captions_added"],
            "subtitle_language": language if technical["captions_added"] else None,
            "captions_need_review": technical["captions_added"],
            "layout": "original", "technical": technical,
            "full_length": True, "brand_id": job["brand_id"]
        }
        review = risk_review(job, [clip], words, language, before["duration"], before["has_audio"])
        clip["review"] = review["clip_reviews"][0]
        review["source_findings"].append({
            "level": "review", "title": "Own-camera footage is not automatically music-cleared",
            "detail": "Even when you filmed it, the performer, songwriters, publishers or labels may control music and performance rights. Written permission and platform review may still be required."
        })
        if job.get("performance_permission", "unknown") == "unknown":
            review["status"] = "high_risk"
            review["source_findings"].append({
                "level": "high", "title": "Artist/performance release not confirmed",
                "detail": "Get permission for commercial publishing and editing from the relevant performer/rightsholder; also verify recording and composition rights separately."
            })
        if auto_scan and auto_scan.get("suspected_prior_branding"):
            review["source_findings"].append({
                "level": "high", "title": "Possible previous branding detected",
                "detail": "Automatic detection cannot prove removal of all old logos, picture-in-picture boxes, or on-video text. Inspect the rendered result; if heavily covered, use unbranded camera footage."
            })
            review["status"] = "high_risk"
        if technical.get("cleanup_region_count", 0):
            review["source_findings"].append({
                "level": "review",
                "title": "Old graphic areas repaired; check the full video",
                "detail": "Interpolated pixels can smear moving scenes or leave text remnants. Watch for distorted faces and rights/attribution obligations before publishing."
            })
        if technical["captions_added"]:
            review["source_findings"].append({
                "level": "review", "title": "Proofread auto captions before posting",
                "detail": "Speech recognition can mishear Dominican slang, names and music. Watch the whole video and correct mistakes before distribution."
            })
        with LOCK:
            require_link_running(job_id)
            report(status="completed", progress=100,
                   note="Your finished video is ready to download." if automatic else
                        ("Finished video needs your review." if quality["status"] == "needs_review" else "Full-length branded video ready."),
                   clips=[clip], review=review, zip_file=None,
                   quality_review=quality, review_approved=False,
                   cleanup_status=technical["source_cleanliness"],
                   transcript=" ".join(w["text"] for w in words)[:60000],
                   clip_length=round(before["duration"], 3),
                   warnings=processing_warnings + [
                       "Filming, adding subtitles, or applying a logo does not establish music rights or Facebook monetization eligibility."
                   ])
    except ProcessingPaused:
        update_job(job_id, status="queued", stage="queued", note="Processing will resume after the server update.")
    except link_pipeline.PipelineCancelled:
        remove_source(source)
        shutil.rmtree(job_dir(job_id) / "outputs", ignore_errors=True)
        update_job(job_id, source=None, status="cancelled", stage="cancelled", progress=0,
                   note="Processing cancelled. Temporary video files were removed.", retryable=True)
    except Exception as exc:
        remove_source(source)
        shutil.rmtree(job_dir(job_id) / "outputs", ignore_errors=True)
        if read_job(job_id).get("cancel_requested") or read_job(job_id).get("status") == "cancelled":
            update_job(job_id, source=None, status="cancelled", stage="cancelled", progress=0,
                       note="Processing cancelled. Temporary video files were removed.", retryable=True)
        else:
            update_job(job_id, source=None, status="failed", progress=0,
                       **({"stage": "failed", "error_code": "processing_failed", "retryable": True} if linked else {}),
                       note="Unable to brand the video: " + str(exc)[:350])
    finally:
        latest = read_job(job_id)
        if latest.get("status") in ("failed", "cancelled"):
            clean_link_workspace(latest)
            update_job(job_id, source=None, pipeline_workspace=None)


@app.post("/api/brand-links", status_code=202)
@app.post("/api/brand-only", status_code=202)
async def submit_brand_only(
    request: Request,
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    urls: str | None = Form(None, max_length=43000),
    brand_id: str = Form("bajo-mundo"),
    logo_position: str = Form("top_right"),
    logo_size: int = Form(30),
    logo_opacity: int = Form(100),
    logo_already_embedded: bool = Form(False),
    subtitle_mode: str = Form("none"),
    subtitle_style: str = Form("show"),
    follow_banner: bool = Form(False),
    keep_existing_text: bool = Form(False),
    preserve_existing_subtitles: bool = Form(False),
    remove_old_logos: bool = Form(True),
    workflow_mode: str = Form("automatic"),
    review_before_render: bool = Form(False),
    caption_vocabulary: str = Form("", max_length=1500),
    performance_permission: str = Form("unknown"),
    release_reference: str = Form(""),
    cleanup_regions: str = Form("[]"),
    cleanup_authorized: bool = Form(False),
    auto_cleanup: bool = Form(False),
    cleanup_mode: str = Form("deep"),
    crop_top: int = Form(0),
    crop_bottom: int = Form(0),
    rights: str = Form("unknown"),
    audio_rights: str = Form("unknown"),
    originality: str = Form("unknown"),
    rights_acknowledged: bool = Form(False),
    x_access_key: str | None = Header(default=None),
):
    protect(x_access_key)
    if workflow_mode not in ("automatic", "review"):
        raise HTTPException(400, "Choose automatic processing or the optional editor.")
    automatic = workflow_mode == "automatic"
    if automatic:
        review_before_render = False
        # Starting this requested cleanup is the editing instruction. It does
        # not assert ownership or mark any rights acknowledgement as verified.
        cleanup_authorized = bool(cleanup_authorized or auto_cleanup or cleanup_regions not in ("[]", ""))
    if not rights_acknowledged and not automatic:
        raise HTTPException(400, "Acknowledge that branding does not grant monetization or reposting rights.")
    if logo_position not in POSITIONS:
        raise HTTPException(400, "Choose a valid logo position.")
    if subtitle_mode not in ("none", "auto") or subtitle_style not in ("show", "clean"):
        raise HTTPException(400, "Unsupported show subtitle settings.")
    if performance_permission not in ("unknown", "written", "not_applicable"):
        raise HTTPException(400, "Invalid performance-rights selection.")
    if len(release_reference) > 300:
        raise HTTPException(400, "Release reference is too long.")
    try:
        validate_cleanup_mode(cleanup_mode)
        masks = normalize_masks(cleanup_regions)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if keep_existing_text or preserve_existing_subtitles:
        preserve_existing_subtitles = True
        subtitle_mode = "none"
    try:
        caption_vocabulary = workflow.vocabulary(caption_vocabulary)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if (masks or auto_cleanup) and not cleanup_authorized:
        raise HTTPException(400, "Confirm your permission before automatic or manual graphic removal.")
    if not (15 <= logo_size <= 40 and 60 <= logo_opacity <= 100):
        raise HTTPException(400, "Watermark size or opacity is outside safe limits.")
    if not (0 <= crop_top <= 25 and 0 <= crop_bottom <= 25 and
            crop_top + crop_bottom <= 40):
        raise HTTPException(400, "Edge crop limit is 25% per side or 40% combined.")
    if rights not in ("unknown", "owned", "licensed", "commentary"):
        raise HTTPException(400, "Unsupported footage rights selection.")
    if audio_rights not in AUDIO_RIGHTS or originality not in ORIGINALITY:
        raise HTTPException(400, "Unsupported audio rights or originality selection.")
    try:
        logo_path = brand_path(brand_id)
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(400, "Selected logo profile is unavailable.") from exc
    if logo_path is None:
        raise HTTPException(400, "Select a channel profile that has a logo.")
    link_urls = []
    if urls is not None or request.url.path == "/api/brand-links":
        if video is not None or upload_id is not None:
            raise HTTPException(400, "Choose video links or a file upload for this submission.")
        try:
            link_urls = link_pipeline.parse_urls(converter.load(), urls)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    if shutil.disk_usage(BASE).free < 180 * MIB:
        raise HTTPException(507, "Download and remove finished exports to free space for a new MP4.")
    channel = next((x["name"] for x in list_brands() if x["id"] == brand_id), "Selected channel")

    def create_record(filename, source=None, source_url=None):
        job_id = uuid.uuid4().hex[:20]
        folder = job_dir(job_id)
        folder.mkdir(mode=0o700, parents=True)
        logo_snapshot = folder / "brand.png"
        try:
            # Keep selected geometry stable for existing-logo protection too.
            shutil.copyfile(logo_path, logo_snapshot)
            now = int(time.time())
            record = {
                "id": job_id, "filename": filename[:140],
                "created_at": now, "updated_at": now, "status": "queued",
                "progress": 1, "note": "Queued for fast full-length branding",
                "mode": "brand_only", "clip_count": 1, "clip_length": 0,
                "layout": "original", "captions": "none", "brand_name": "",
                "rights": rights, "audio_rights": audio_rights,
                "originality": originality, "target_platform": "facebook_reels",
                "rights_evidence": "", "brand_id": brand_id, "channel_name": channel,
                "logo_position": logo_position,
                "logo_size": logo_size, "logo_opacity": logo_opacity,
                "logo_already_embedded": logo_already_embedded,
                "subtitle_mode": subtitle_mode, "subtitle_style": subtitle_style,
                "follow_banner": follow_banner,
                "keep_existing_text": keep_existing_text,
                "preserve_existing_subtitles": preserve_existing_subtitles,
                "remove_old_logos": remove_old_logos,
                "workflow_mode": workflow_mode,
                "review_before_render": review_before_render,
                "caption_vocabulary": caption_vocabulary,
                "resume_supported": True,
                "rights_acknowledged": bool(rights_acknowledged),
                "performance_permission": performance_permission,
                "release_reference": release_reference.strip(),
                "cleanup_regions": masks,
                "cleanup_authorized": bool(cleanup_authorized),
                "auto_cleanup": bool(auto_cleanup),
                "cleanup_mode": cleanup_mode,
                "crop_top": crop_top, "crop_bottom": crop_bottom,
                "source": str(source) if source is not None else None,
                "logo": None if logo_already_embedded else str(logo_snapshot),
                "review": None, "clips": [], "warnings": [],
                "zip_file": None, "transcript": ""
            }
            if source_url:
                core = converter.load()
                record.update(source_type="link", source_url=source_url,
                              source_provider="facebook" if core.is_facebook_source(source_url) else "youtube",
                              stage="queued", cancel_requested=False, retryable=True,
                              note="Queued to convert your link and apply your channel settings")
            save_job(record)
            return record
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    if link_urls:
        records = []
        try:
            for url in link_urls:
                filename = "Facebook video.mp4" if converter.load().is_facebook_source(url) else "YouTube video.mp4"
                records.append(create_record(filename, source_url=url))
        except Exception:
            for record in records:
                shutil.rmtree(job_dir(record["id"]), ignore_errors=True)
            raise
        cleanup_old_jobs()
        for record in records:
            enqueue_job(record["id"])
        return {"jobs": [public_job(record) for record in records]}

    source = None
    record = None
    try:
        # Claim storage before consuming a resumable upload ID. A 429 can then
        # retry the same completed upload without uploading its bytes again.
        with input_copy_capacity(incoming_video_size(video, upload_id)):
            filename, source = await full_video_source(video, upload_id)
            record = create_record(filename, source=source)
            source = await video_uploads.finish_file_operation(
                lambda: persist_source(record["id"], source, allocation_held=True))
            update_job(record["id"], source=str(source), pipeline_workspace=str(source.parent), source_type="upload")
            record = read_job(record["id"])
        cleanup_old_jobs()
        enqueue_job(record["id"])
        return public_job(record)
    except (Exception, asyncio.CancelledError):
        if source is not None:
            remove_source(source)
        if record is not None:
            shutil.rmtree(job_dir(record["id"]), ignore_errors=True)
        raise


@app.post("/api/jobs/{job_id}/cancel")
def cancel_link_processing(job_id: str, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    with LOCK:
        job = read_job(job_id)
        if job.get("mode") != "brand_only":
            raise HTTPException(409, "This job does not support full-video processing cancellation.")
        if job.get("status") == "cancelled":
            return public_job(job)
        if job.get("status") not in (*ACTIVE_JOB_STATUSES, "awaiting_review"):
            raise HTTPException(409, "Processing has already finished.")
        update_job(job_id, cancel_requested=True,
                   note="Stopping processing and removing temporary files…")
        if job["status"] in ("queued", "awaiting_review"):
            clean_link_workspace(job)
            update_job(job_id, source=None, pipeline_workspace=None, status="cancelled", stage="cancelled", progress=0,
                       note="Processing cancelled. Temporary video files were removed.")
        return public_job(read_job(job_id))



@app.post("/api/jobs/{job_id}/clean-rebrand", status_code=202)
async def clean_rebrand_saved_source(
    job_id: str,
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    source_rights_confirmed: bool = Form(False),
    auto_cleanup: bool = Form(True),
    cleanup_mode: str = Form("deep"),
    x_access_key: str | None = Header(default=None),
):
    """Create a NEW non-destructive Bajo Mundo TV export from an existing upload.

    Explicit editing rights confirmation required. A video with old baked-in
    graphics can still need manual cleanup; nothing is certified or published.
    """
    protect(x_access_key)
    try:
        validate_cleanup_mode(cleanup_mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not source_rights_confirmed:
        raise HTTPException(400, "Confirm you have permission to edit and rebrand the source.")
    original = read_job(job_id)
    if original.get("status") != "completed":
        raise HTTPException(409, "The source project is not completed.")
    # Revisions keep the source job's channel settings and can retrieve its
    # original link again after a confirmed save removed the working input.
    defaults = {"mode": "brand_only", "logo_position": "top_right", "logo_size": 30,
                "logo_opacity": 100, "brand_id": "bajo-mundo", "subtitle_mode": "none",
                "subtitle_style": "show", "crop_top": 0, "crop_bottom": 0,
                "cleanup_regions": [], "follow_banner": False}
    original = {**defaults, **original, "mode": "brand_only"}
    changes = {"video": video, "upload_id": upload_id, "cleanup_authorized": True,
               "auto_cleanup": auto_cleanup, "cleanup_mode": cleanup_mode}
    return await clone_brand_job(original, changes)


@app.post("/api/cleanup/preview")
async def processed_cleanup_frame(
    frame: UploadFile = File(...),
    timestamp: float = Form(0),
    cleanup_regions: str = Form("[]"),
    cleanup_authorized: bool = Form(False),
    cleanup_mode: str = Form("deep"),
    brand_id: str = Form("bajo-mundo"),
    logo_position: str = Form("top_right"),
    logo_size: int = Form(24),
    logo_opacity: int = Form(100),
    logo_already_embedded: bool = Form(False),
    crop_top: int = Form(0),
    crop_bottom: int = Form(0),
    x_access_key: str | None = Header(default=None),
):
    """Generate a real after-cleanup still from the selected browser video frame.

    Not an endorsement of source rights, quality or perfect reconstruction.
    Images are discarded after rendering; no uploaded video is stored.
    """
    protect(x_access_key)
    try:
        validate_cleanup_mode(cleanup_mode)
        masks=normalize_masks(cleanup_regions)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    if masks and not cleanup_authorized:
        raise HTTPException(400,"Confirm you have permission to modify the selected graphics.")
    try:
        logo=None if logo_already_embedded else brand_path(brand_id)
        if logo is None and not logo_already_embedded:
            raise ValueError("No logo selected")
        data=await frame.read(5_000_001)
        result=await asyncio.to_thread(
            preview_frame,data,masks,logo,position=logo_position,
            logo_size=logo_size,logo_opacity=logo_opacity,
            crop_top=crop_top,crop_bottom=crop_bottom,cleanup_mode=cleanup_mode,timestamp=timestamp
        )
    except (ValueError,OSError,RuntimeError) as exc:
        raise HTTPException(422,str(exc)[:240]) from exc
    return Response(
        result,media_type="image/jpeg",
        headers={"Cache-Control":"no-store","X-Cleanup-Applied":str(sum(mask_active(mask, timestamp) for mask in masks)),
                 "X-Preview-Notice":"Single frame, not a full-video quality certification"}
    )


@app.post("/api/cleanup/suggest")
async def suggest_old_graphic_areas(
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    cleanup_mode: str = Form("deep"),
    preserve_existing_subtitles: bool = Form(False),
    remove_old_logos: bool = Form(True),
    logo_already_embedded: bool = Form(False),
    brand_id: str = Form("bajo-mundo"),
    logo_position: str = Form("top_right"),
    logo_size: int = Form(30),
    crop_top: int = Form(0),
    crop_bottom: int = Form(0),
    x_access_key: str | None = Header(default=None),
):
    """Inspect text and persistent graphics across the complete source timeline."""
    protect(x_access_key)
    try:
        validate_cleanup_mode(cleanup_mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _, source = await full_video_source(video, upload_id)
    try:
        info = await asyncio.to_thread(probe_media, source)
        scan = await asyncio.to_thread(suggest_text_masks, source, info["duration"], mode=cleanup_mode,
                                      remove_text=not preserve_existing_subtitles, remove_graphics=remove_old_logos,
                                      protected_logo_path=brand_path(brand_id) if logo_already_embedded else None)
        if logo_already_embedded:
            settings = dict(logo_path=brand_path(brand_id), frame_width=info["width"],
                frame_height=info["height"], position=logo_position, logo_size=logo_size,
                crop_top=crop_top, crop_bottom=crop_bottom)
            scan["regions"] = automatic_regions_around_protected_logo(scan.get("regions", []), **settings)
            review = []
            for candidate in scan.get("review_candidates", []):
                # Suggested boxes can become applied selections in the editor.
                # Apply the same exemption before either list reaches the UI.
                coords = {key: candidate[key] for key in ("x", "y", "w", "h")}
                if automatic_regions_around_protected_logo([coords], **settings):
                    review.append(candidate)
            scan["review_candidates"] = review
            scan["existing_logo_protected"] = True
        return scan
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(422, "Analysis unavailable; mark unwanted graphics manually.") from exc
    finally:
        remove_source(source)


@app.get("/healthz")
def health():
    return {"status": "ok", "ffmpeg": shutil.which("ffmpeg") is not None,
            "ffprobe": shutil.which("ffprobe") is not None}


@app.get("/api/config")
def config():
    return {"protected": PASSWORD_REQUIRED and (bool(PASSWORD) or HOSTED),
            "needs_setup": PASSWORD_REQUIRED and HOSTED and not bool(PASSWORD),
            "max_upload_mb": MAX_UPLOAD // MIB,
            "max_full_upload_mb": MAX_FULL_UPLOAD // MIB,
            "video_upload_chunk_bytes": video_uploads.CHUNK_SIZE,
            "engine": "Local Whisper + FFmpeg"}


@app.get("/api/brands")
def get_brands(x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    return {"brands": list_brands(), "default": "bajo-mundo"}


@app.get("/api/brands/{brand_id}/logo")
def brand_logo(brand_id: str, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    try:
        path = brand_path(brand_id)
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(404, "Channel logo not available") from exc
    if not path:
        raise HTTPException(404, "No logo for this channel")
    return FileResponse(path, media_type="image/png",
                        headers={"Cache-Control": "private, max-age=1800",
                                 "X-Content-Type-Options": "nosniff"})


@app.post("/api/brands", status_code=201)
async def create_brand_profile(
    name: str = Form(...), logo: UploadFile = File(...),
    x_access_key: str | None = Header(default=None),
):
    protect(x_access_key)
    extension = Path(logo.filename or "").suffix.lower()
    if extension not in ALLOWED_LOGOS:
        raise HTTPException(400, "Upload a PNG, WEBP, JPG or JPEG channel logo.")
    with tempfile.TemporaryDirectory(dir=str(BASE)) as temporary:
        source = Path(temporary) / ("brand" + extension)
        await save_upload(logo, source, 8 * 1024 * 1024)
        try:
            return save_brand(name, source)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


@app.get("/api/jobs")
def list_jobs(x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    jobs = []
    for folder in iter_job_folders(newest_first=True):
        try:
            jobs.append(public_job(read_job(folder.name)))
        except HTTPException:
            pass
        if len(jobs) >= 100:
            break
    return {"jobs": jobs}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    return public_job(read_job(job_id))


async def save_upload(upload: UploadFile, path: Path, limit: int):
    total = 0
    try:
        with path.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise HTTPException(413, "File is larger than the allowed upload size.")
                output.write(chunk)
    except (Exception, asyncio.CancelledError):
        path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    if total == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "The uploaded file was empty.")


async def save_video_upload(video: UploadFile, limit: int = MAX_UPLOAD) -> Path:
    suffix = video_uploads.video_suffix(video.filename or "")
    if video.size is not None and video.size > limit:
        raise HTTPException(413, f"Choose a video up to {limit // MIB:,} MB.")
    if video.size is not None and shutil.disk_usage(UPLOAD_DIR).free < video.size:
        raise HTTPException(507, "Temporary upload space is full. Try again after processing finishes.")
    source = UPLOAD_DIR / (uuid.uuid4().hex + suffix)
    try:
        await save_upload(video, source, limit)
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(507, "Temporary upload space is full. Try again after processing finishes.") from exc
        raise
    return source


async def full_video_source(video: UploadFile | None, upload_id: str | None) -> tuple[str, Path]:
    if (video is None) == (upload_id is None):
        raise HTTPException(400, "Choose one video to upload.")
    if video is not None:
        return video.filename or "Video", await save_video_upload(video, MAX_FULL_UPLOAD)
    return await video_uploads.take(upload_id)


async def source_for_edit(job: dict, video: UploadFile | None, upload_id: str | None = None) -> Path:
    if upload_id is not None:
        _, source = await full_video_source(video, upload_id)
        return source
    if video is not None:
        return await save_video_upload(video, MAX_FULL_UPLOAD)
    original = Path(job.get("source") or "")
    if original.suffix not in ALLOWED_VIDEOS or not original.is_file() or original.is_symlink():
        raise HTTPException(409, "Select the original video from your device and try again.")
    source = UPLOAD_DIR / (uuid.uuid4().hex + original.suffix)
    try:
        await asyncio.to_thread(shutil.copyfile, original, source)
    except (OSError, asyncio.CancelledError):
        remove_source(source)
        raise
    return source


@app.post("/api/jobs", status_code=202)
async def create_job(
    video: UploadFile = File(...),
    logo: UploadFile | None = File(default=None),
    clip_count: int = Form(default=5),
    clip_length: int = Form(default=45),
    layout: str = Form(default="fill"),
    captions: str = Form(default="pop"),
    keep_existing_text: bool = Form(False),
    brand_name: str = Form(default=""),
    brand_id: str = Form(default="bajo-mundo"),
    cover_old_brand: str = Form(default="none"),
    rights: str = Form(default="unknown"),
    audio_rights: str = Form(default="unknown"),
    originality: str = Form(default="unknown"),
    target_platform: str = Form(default="youtube_shorts"),
    rights_evidence: str = Form(default=""),
    x_access_key: str | None = Header(default=None),
):
    protect(x_access_key)
    if clip_count not in range(1, 11):
        raise HTTPException(400, "Choose 1 to 10 clips.")
    if clip_length not in (20, 30, 45, 60, 90):
        raise HTTPException(400, "Unsupported clip length.")
    if layout not in ("blur", "fill", "left", "right"):
        raise HTTPException(400, "Unsupported video layout.")
    if captions not in ("pop", "classic", "none"):
        raise HTTPException(400, "Unsupported caption style.")
    if rights not in ("owned", "licensed", "commentary", "unknown"):
        raise HTTPException(400, "Unsupported source-rights selection.")
    if audio_rights not in AUDIO_RIGHTS or originality not in ORIGINALITY or target_platform not in PLATFORMS:
        raise HTTPException(400, "Unsupported rights or platform review settings.")
    if cover_old_brand not in ("none", "top_left", "top_right", "bottom_left", "bottom_right"):
        raise HTTPException(400, "Unsupported previous logo location.")
    if cover_old_brand != "none" and rights not in ("owned", "licensed"):
        raise HTTPException(400, "Replacing previous branding requires rights to this footage.")
    if len(rights_evidence) > 500:
        raise HTTPException(400, "The rights reference is too long.")
    if target_platform == "tiktok_rewards" and clip_length < 90:
        clip_length = 90  # Automatic target to exceed the 60-second threshold.
    try:
        selected_logo = brand_path(brand_id)
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(400, "Channel brand unavailable. Choose another logo.") from exc
    selected_channel = next((brand["name"] for brand in list_brands()
                             if brand["id"] == brand_id), "Custom channel")
    logo_suffix = Path(logo.filename or "").suffix.lower() if logo and logo.filename else ""
    if logo_suffix and logo_suffix not in ALLOWED_LOGOS:
        raise HTTPException(400, "The logo must be PNG, WEBP, JPG, or JPEG.")
    clip_name = (video.filename or "Video")[:140]
    job_id = uuid.uuid4().hex[:20]
    directory = job_dir(job_id)
    directory.mkdir(parents=True)
    source_path = None
    try:
        source_path = await save_video_upload(video)
        logo_path = selected_logo
        if logo and logo_suffix:
            logo_path = directory / ("brand" + logo_suffix)
            await save_upload(logo, logo_path, 8 * 1024 * 1024)
        now = int(time.time())
        job = {
            "id": job_id, "filename": clip_name, "created_at": now, "updated_at": now,
            "status": "queued", "progress": 2, "note": "Waiting for video processor...",
            "clip_count": clip_count, "clip_length": clip_length, "layout": layout,
            "captions": "none" if keep_existing_text else captions,
            "brand_name": "" if keep_existing_text else brand_name.strip()[:55],
            "keep_existing_text": keep_existing_text,
            "rights": rights, "source": str(source_path),
            "logo": str(logo_path) if logo_path else None,
            "brand_id": brand_id if not (logo and logo_suffix) else "custom-upload",
            "cover_old_brand": cover_old_brand,
            "channel_name": selected_channel if not (logo and logo_suffix) else "Uploaded channel logo",
            "audio_rights": audio_rights, "originality": originality,
            "target_platform": target_platform, "rights_evidence": rights_evidence.strip(),
            "review": None, "clips": [],
            "warnings": [], "zip_file": None, "transcript": "",
        }
        save_job(job)
        cleanup_old_jobs()
        enqueue_job(job_id)
        return public_job(job)
    except (Exception, asyncio.CancelledError):
        if source_path is not None:
            remove_source(source_path)
        shutil.rmtree(directory, ignore_errors=True)
        raise



def _reframe_worker(job_id: str, source: Path, source_filename: str, focus: str, output_name: str):
    """Focused variants share the same capacity as full-video/converter jobs."""
    try:
        with processing_slot("reframe:" + job_id, kind="reframe",
                             check_cancelled=lambda: require_link_running(job_id)):
            _render_reframe(job_id, source, source_filename, focus, output_name)
    except Exception:
        remove_source(source)
        with suppress(HTTPException):
            update_job(job_id, reframe={"status": "failed", "file": output_name,
                                       "focus": focus, "source_clip": source_filename,
                                       "error": "The processor restarted before this edit began. Retry the focused version."})


def _render_reframe(job_id: str, source: Path, source_filename: str, focus: str, output_name: str):
    """Non-destructive edit of an existing saved clip from its original footage."""
    folder = job_dir(job_id)
    out_dir = folder / "outputs"
    temporary = out_dir / ("_pending_" + output_name)
    destination = out_dir / output_name
    try:
        update_job(job_id, reframe={"status": "rendering", "file": output_name,
                                    "focus": focus, "source_clip": source_filename})
        job = read_job(job_id)
        original = next(c for c in job["clips"] if c["file"] == source_filename)
        duration, has_audio = probe_video(source)
        if duration + .05 < float(original["end"]):
            raise RuntimeError("Select the original upload; this video ends before the selected clip.")
        captions_name = "captions_" + source_filename[5:7] + ".ass"
        captions_path = folder / captions_name
        subtitle = captions_path if original.get("captions") and captions_path.is_file() else None
        logo = Path(job["logo"]) if job.get("logo") else None
        if logo is not None and not logo.is_file():
            raise RuntimeError("The original selected logo is no longer available")
        render_clip(source, temporary,
                    float(original["start"]), float(original["end"]), focus,
                    subtitle, job.get("brand_name", ""), logo, has_audio,
                    job.get("cover_old_brand", "none"))
        technical = inspect_export(temporary,
                                   float(original["end"]) - float(original["start"]),
                                   has_audio)
        temporary.replace(destination)
        with LOCK:
            latest = read_job(job_id)
            old_clip = next(c for c in latest["clips"] if c["file"] == source_filename)
            variant = {key: deepcopy(value) for key, value in old_clip.items()
                       if key not in ("file", "technical", "review", "downloaded", "saved_at", "available")}
            variant.update({"file": output_name, "technical": technical,
                            "layout": focus, "source_clip": source_filename,
                            "title": old_clip.get("title", "Highlight") + " · " + focus + " focus"})
            if "review" not in latest or not latest["review"]:
                latest["review"] = risk_review(
                    latest, latest["clips"], [], "", duration, has_audio)
            # Keep original per-clip audit details, add a real manual composition check.
            report = deepcopy(old_clip.get("review") or
                              (latest["review"].get("clip_reviews") or [{}])[0])
            report["file"] = output_name
            report["clip"] = len(latest["clips"]) + 1
            report["status"] = "manual_review_required"
            report.setdefault("checks", []).append({
                "level": "review", "title": "Check the new focus and embedded overlays",
                "detail": "This crop changes the visible composition, not source rights. "
                          "Watch the complete result for cut-off faces, existing captions "
                          "and channel marks before publishing."
            })
            variant["review"] = report
            new_clips = latest["clips"] + [variant]
            review = latest["review"]
            review.setdefault("clip_reviews", []).append(report)
            # Keep only the MP4s. The archive is built outside /data
            # when the user actually requests a ZIP download.
            zip_name = latest.get("zip_file") or "shorts_factory_export.zip"
            latest.update({"clips": new_clips, "review": review, "zip_file": zip_name,
                           "reframe": {"status": "ready", "file": output_name, "focus": focus,
                                       "source_clip": source_filename},
                           "updated_at": int(time.time())})
            # ZIP can be regenerated from the saved clips on demand.
            (out_dir / zip_name).unlink(missing_ok=True)
            save_job(latest)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        with LOCK:
            try:
                update_job(job_id, reframe={
                    "status": "failed", "file": output_name, "focus": focus,
                    "source_clip": source_filename,
                    "error": "Could not create this focused version. " + str(exc)[:180]
                })
            except HTTPException:
                pass
    finally:
        remove_source(source)


@app.post("/api/jobs/{job_id}/reframe", status_code=202)
async def reframe_saved_clip(
    job_id: str,
    video: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    clip_file: str = Form(...),
    focus: str = Form(...),
    rights_confirmed: bool = Form(False),
    x_access_key: str | None = Header(default=None),
):
    protect(x_access_key)
    if not rights_confirmed:
        raise HTTPException(400, "Confirm you own or are permitted to re-edit this footage.")
    if focus not in ("left", "right", "fill"):
        raise HTTPException(400, "Choose left, right or full-frame focus.")
    if not re.fullmatch(r"clip_[0-9]{2}\.mp4", clip_file):
        raise HTTPException(400, "Reframe one original clip at a time.")
    job = read_job(job_id)
    if job.get("status") != "completed":
        raise HTTPException(409, "Clip is not ready")
    source = await source_for_edit(job, video, upload_id)
    try:
        with LOCK:
            job = read_job(job_id)
            if job.get("status") != "completed":
                raise HTTPException(409, "Clip is not ready")
            if not any(c.get("file") == clip_file for c in job.get("clips", [])):
                raise HTTPException(404, "Original clip not found")
            if job.get("reframe", {}).get("status") in ("queued", "rendering"):
                raise HTTPException(409, "A focused version is already processing.")
            if len(job.get("clips", [])) >= 20:
                raise HTTPException(409, "Maximum of 20 versions in this project.")
            # Pick a new filename while the job is locked.
            for version in range(1, 100):
                candidate = f"{clip_file[:-4]}_focus_{focus}_{version:02}.mp4"
                if not (job_dir(job_id) / "outputs" / candidate).exists():
                    break
            else:
                raise HTTPException(409, "Too many focused versions.")
            update_job(job_id, reframe={
                "status": "queued", "file": candidate,
                "source_clip": clip_file, "focus": focus
            })
            try:
                EXECUTOR.submit(_reframe_worker, job_id, source, clip_file, focus, candidate)
            except RuntimeError:
                update_job(job_id, reframe={"status": "failed", "error": "Try again after the server restarts."})
                raise HTTPException(503, "The video processor is restarting. Try again shortly.")
    except Exception:
        remove_source(source)
        raise
    return {"status": "queued", "file": candidate,
            "detail": "A new focused copy is being rendered; original clip is unchanged."}


class TemporaryArchiveResponse(FileResponse):
    """Release an on-demand ZIP even when response delivery is interrupted."""

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)


def archive_on_demand(job: dict, output_dir: Path, filename: str):
    """Build a downloadable ZIP outside /data, without permanently duplicating MP4s."""
    fd, temporary = tempfile.mkstemp(prefix="shorts-download-", suffix=".zip")
    os.close(fd)
    path = Path(temporary)
    try:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as bundle:
            available = []
            for clip in job.get("clips", []):
                if clip.get("downloaded"):
                    continue
                name = clip.get("file", "")
                if not re.fullmatch(r"clip_[0-9]{2}(?:_focus_(?:left|right|fill)_[0-9]{2})?\.mp4", name):
                    raise HTTPException(409, "An export has an invalid filename.")
                video = output_dir / name
                if not video.is_file() or video.is_symlink():
                    raise HTTPException(409, "An exported clip is missing. Archive unavailable.")
                bundle.write(video, arcname=name)
                available.append(clip)
            if not available:
                raise HTTPException(409, "These exports have already been saved. No server videos remain.")
            bundle.writestr("clips.json", json.dumps({
                "source": job.get("filename"),
                "rights_selected": job.get("rights"),
                "channel": job.get("channel_name"),
                "brand_id": job.get("brand_id"),
                "previous_brand_cover": job.get("cover_old_brand", "none"),
                "clips": available,
                "warnings": job.get("warnings", []),
                "review": job.get("review"),
                "note": "Export does not establish copyright clearance or monetization eligibility.",
            }, ensure_ascii=False, indent=2))
        return TemporaryArchiveResponse(path, filename=filename, media_type="application/zip")
    except Exception:
        path.unlink(missing_ok=True)
        raise


@app.get("/api/jobs/{job_id}/files/{filename}")
@app.head("/api/jobs/{job_id}/files/{filename}")
def get_output(job_id: str, filename: str, request: Request, inline: bool = False,
               receipt: str | None = None, x_access_key: str | None = Header(default=None)):
    protect_media(request, x_access_key)
    if receipt:
        if inline:
            raise HTTPException(400, "A saved-file receipt is only for a download.")
        return downloads.resolve(job_id, filename, receipt)
    job = read_job(job_id)
    if job.get("status") != "completed":
        raise HTTPException(409, "Export is not ready")
    allowed = {c["file"] for c in job.get("clips", [])} | {job.get("zip_file")}
    if filename not in allowed or not filename:
        raise HTTPException(404, "File not found")
    file_path = job_dir(job_id) / "outputs" / filename
    if filename.endswith(".zip") and not file_path.is_file():
        return archive_on_demand(job, file_path.parent, filename)
    if not file_path.is_file():
        raise HTTPException(404, "File not found")
    download_name = filename
    if job.get("mode") == "brand_only" and filename == "clip_01.mp4":
        base_name = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(job.get("filename", "video")).stem)
        channel_name = re.sub(r"[^A-Za-z0-9_-]+", "_", job.get("channel_name", "Bajo_Mundo_TV"))
        download_name = (base_name[:85].strip("_") or "video") + "_" + (channel_name[:35].strip("_") or "Branded") + ".mp4"
    return FileResponse(file_path, filename=download_name, headers={"Cache-Control": "private, no-store"},
                        content_disposition_type="inline" if inline and filename.endswith(".mp4") else "attachment",
                        media_type="application/zip" if filename.endswith(".zip") else "video/mp4")


class ExportDownloadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=160)


@app.post("/api/jobs/{job_id}/downloads", status_code=201)
def prepare_export_download(job_id: str, payload: ExportDownloadRequest, request: Request,
                            x_access_key: str | None = Header(default=None)):
    protect_media(request, x_access_key)
    return downloads.prepare(job_id, payload.filename)


@app.post("/api/jobs/{job_id}/downloads/{token}/confirm")
def confirm_export_download(job_id: str, token: str, request: Request,
                            x_access_key: str | None = Header(default=None)):
    protect_media(request, x_access_key)
    # A thumbnail being rendered must finish before acknowledgement deletes its
    # cached image, otherwise that render could recreate the image after cleanup.
    with THUMB_LOCK:
        result = downloads.confirm(job_id, token)
    return {**result, "job": public_job(read_job(job_id))}


@app.get("/api/jobs/{job_id}/thumbnails/{clip_filename}")
def get_thumbnail(job_id: str, clip_filename: str, x_access_key: str | None = Header(default=None)):
    """Authenticated, cached posters for current AND previously finished jobs."""
    protect(x_access_key)
    job = read_job(job_id)
    if job.get("status") != "completed":
        raise HTTPException(409, "Video is not yet ready")
    if not re.fullmatch(r"clip_[0-9]{2}(?:_focus_(?:left|right|fill)_[0-9]{2})?\.mp4", clip_filename):
        raise HTTPException(404, "Clip not found")
    clip = next((c for c in job.get("clips", []) if c.get("file") == clip_filename), None)
    if clip is None:
        raise HTTPException(404, "Clip not found")
    output_dir = job_dir(job_id) / "outputs"
    video = output_dir / clip_filename
    cover = output_dir / clip_filename.replace(".mp4", ".jpg")
    if not video.is_file():
        raise HTTPException(404, "Clip file is missing")
    if not cover.is_file():
        with THUMB_LOCK:
            if not cover.is_file():
                temporary = output_dir / (cover.stem + "_pending.jpg")
                try:
                    generate_thumbnail(video, temporary, float(clip.get("length") or 20))
                    temporary.replace(cover)
                except (OSError, RuntimeError, ValueError) as exc:
                    temporary.unlink(missing_ok=True)
                    raise HTTPException(422, "Thumbnail preview could not be generated") from exc
    return FileResponse(cover, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600",
                                 "X-Content-Type-Options": "nosniff"})


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str, x_access_key: str | None = Header(default=None)):
    protect(x_access_key)
    with LOCK:
        job = read_job(job_id)
        if job["status"] in ACTIVE_JOB_STATUSES or job.get("reframe", {}).get("status") in ACTIVE_JOB_STATUSES:
            raise HTTPException(409, "Cannot delete an active processing job")
        if any(key[0] == job_id for key in downloads.active):
            raise HTTPException(409, "Wait for this project's download to finish before deleting it.")
        for receipt in job.get("download_receipts", {}).values():
            if receipt.get("temporary"):
                Path(receipt["temporary"]).unlink(missing_ok=True)
        shutil.rmtree(job_dir(job_id))
    return {"deleted": True}


@app.get("/convert", include_in_schema=False)
def converter_page():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


converter = NamespacedConverter(protect_media)
from workflow_routes import install_workflow_routes
import sys
install_workflow_routes(app, sys.modules[__name__])
app.mount("/clipconvert", converter, name="clipconvert")
app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")
