"""Authenticated editing, recovery and channel-style routes for the studio."""
from copy import deepcopy
from pathlib import Path
import asyncio
import importlib.util
import os
import re
import shutil
import subprocess
import time
import uuid
from functools import lru_cache

from fastapi import Header, HTTPException, Request
from fastapi.responses import FileResponse, Response, JSONResponse

import workflow_support as workflow
from processing_capacity import capacity_status


BOOL_FIELDS = {"logo_already_embedded", "follow_banner", "keep_existing_text", "preserve_existing_subtitles",
               "remove_old_logos", "auto_cleanup", "cleanup_authorized", "review_before_render", "rights_acknowledged"}
INT_FIELDS = {"logo_size", "logo_opacity", "crop_top", "crop_bottom"}
TEXT_FIELDS = {"brand_id", "logo_position", "subtitle_mode", "subtitle_style", "cleanup_mode", "caption_vocabulary",
               "performance_permission", "release_reference", "rights", "audio_rights", "originality", "workflow_mode"}


def boolean(value):
    if isinstance(value, bool):
        return value
    if str(value).lower() in ("true", "1", "on"):
        return True
    if str(value).lower() in ("false", "0", "off", ""):
        return False
    raise ValueError("Choose a valid on/off setting.")


def settings_update(studio, original, form):
    result = deepcopy(original)
    try:
        for key in BOOL_FIELDS:
            if key in form:
                result[key] = boolean(form[key])
        for key in INT_FIELDS:
            if key in form:
                result[key] = int(form[key])
        for key in TEXT_FIELDS:
            if key in form:
                result[key] = str(form[key])
        if result.get("workflow_mode", "automatic") not in ("automatic", "review"):
            raise ValueError("Choose automatic processing or the optional editor.")
        if workflow.automatic_workflow(result):
            result["workflow_mode"] = "automatic"
            result["review_before_render"] = False
        if "preserve_existing_subtitles" in form:
            result["keep_existing_text"] = result["preserve_existing_subtitles"]
        elif "keep_existing_text" in form:
            result["preserve_existing_subtitles"] = result["keep_existing_text"]
        if "cleanup_regions" in form:
            result["cleanup_regions"] = studio.normalize_masks(form["cleanup_regions"])
        if result.get("logo_position", "top_right") not in studio.POSITIONS:
            raise ValueError("Choose a valid logo position.")
        if not (15 <= result.get("logo_size", 30) <= 40 and 60 <= result.get("logo_opacity", 100) <= 100):
            raise ValueError("Choose a logo size of 15–40% and visibility of 60–100%.")
        top, bottom = result.get("crop_top", 0), result.get("crop_bottom", 0)
        if not (0 <= top <= 25 and 0 <= bottom <= 25 and top + bottom <= 40):
            raise ValueError("Crop 0–25% per edge, maximum 40% combined.")
        if result.get("subtitle_mode", "none") not in ("none", "auto") or result.get("subtitle_style", "show") not in ("show", "clean"):
            raise ValueError("Choose supported subtitle settings.")
        studio.validate_cleanup_mode(result.get("cleanup_mode", "deep"))
        result["caption_vocabulary"] = workflow.vocabulary(result.get("caption_vocabulary"))
        if result.get("keep_existing_text") or result.get("preserve_existing_subtitles"):
            result["preserve_existing_subtitles"] = True
            result["subtitle_mode"] = "none"
        if (result.get("auto_cleanup") or result.get("cleanup_regions")) and not result.get("cleanup_authorized"):
            if workflow.automatic_workflow(result):
                result["cleanup_authorized"] = True
            else:
                raise ValueError("Confirm your permission to edit these graphics.")
        if "caption_cues" in form:
            result["caption_cues"] = workflow.normalize_cues(form["caption_cues"], float(result.get("source_duration") or 14400))
            result["captions_edited"] = True
            result["subtitle_mode"] = "auto" if result["caption_cues"] and not result.get("preserve_existing_subtitles") else "none"
        if len(result.get("release_reference", "")) > 300:
            raise ValueError("Keep the permission reference under 300 characters.")
        return result
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


def install_workflow_routes(app, studio):
    def editable_job(job_id):
        job = studio.read_job(job_id)
        if job.get("mode") != "brand_only":
            raise HTTPException(409, "This editor is for full-length branded videos.")
        if job.get("status") in studio.ACTIVE_JOB_STATUSES:
            raise HTTPException(409, "Wait for this video's current processing step to finish.")
        return job

    async def clone_job(original, form, *, reviewed_plan=False):
        video = form.get("video")
        upload_id = form.get("upload_id")
        replacement = (video is not None and hasattr(video, "filename")) or bool(upload_id)
        # Do not validate new captions against the previous video's duration,
        # or let a replacement inherit its approved masks and transcript.
        context = deepcopy(original)
        if replacement or studio.durable_source(original) is None:
            workflow.reset_source_edits(context)
        record = settings_update(studio, context, form)
        job_id = uuid.uuid4().hex[:20]
        folder = studio.job_dir(job_id)
        folder.mkdir(mode=0o700)
        source = None
        try:
            if replacement:
                with studio.input_copy_capacity(studio.incoming_video_size(video, upload_id)):
                    filename, source = await studio.full_video_source(video if hasattr(video, "filename") else None, upload_id)
                    source = await studio.video_uploads.finish_file_operation(
                        lambda: studio.persist_source(job_id, source, allocation_held=True))
                record.update(filename=filename, source_type="upload")
                record.pop("source_url", None)
            else:
                with studio.LOCK:
                    available = studio.durable_source(studio.read_job(original["id"]))
                    if available:
                        workspace = folder / ".work"
                        workspace.mkdir(mode=0o700)
                        source = workspace / ("source" + available.suffix)
                        # Claim the immutable inode before an earlier download
                        # can remove its final working-copy directory.
                        try:
                            os.link(available, source)
                        except OSError:
                            with studio.input_copy_capacity(available.stat().st_size):
                                shutil.copy2(available, source)
                    elif not record.get("source_url"):
                        raise HTTPException(409, "Choose the original video to retry this saved upload.")
            retained_source = source is not None and not replacement
            if not retained_source:
                workflow.reset_source_edits(record, form)
            elif reviewed_plan:
                record["cleanup_selection_reviewed"] = True
            elif ("cleanup_regions" in form and
                  record.get("cleanup_regions", []) != original.get("cleanup_regions", [])):
                # A generic retry may propose edits, but only the review
                # action can approve a newly selected cleanup plan.
                record["cleanup_selection_reviewed"] = False
                record["review_before_render"] = not workflow.automatic_workflow(record)
            brand = studio.brand_path(record.get("brand_id", "bajo-mundo"))
            if brand is None:
                raise HTTPException(400, "Choose a channel logo.")
            logo = folder / "brand.png"
            shutil.copyfile(brand, logo)
            # A review/retry is a new export. Earlier receipts never apply to it.
            for key in ("download_receipts", "quality_review", "source_scan", "cleanup_regions_applied",
                        "cleanup_review", "source_cleanup_pending", "error_code", "reframe", "retry_attempt", "saved_at", "downloaded_at"):
                record.pop(key, None)
            now = int(time.time())
            record.update(id=job_id, source_job_id=original["id"], source=str(source) if source else None,
                          pipeline_workspace=str(folder / ".work"), logo=None if record.get("logo_already_embedded") else str(logo),
                          status="queued", stage="queued", progress=1, note="Queued with your saved video settings.",
                          created_at=now, updated_at=now, resume_supported=True, resume_count=0, cancel_requested=False,
                          render_requested=False, retryable=True, clips=[], review=None, warnings=[], zip_file=None,
                          review_approved=False)
            old_captions = workflow.read_json(studio.job_dir(original["id"]) / "captions.json", {})
            if old_captions and retained_source and "caption_cues" not in form and record.get("subtitle_mode") == "auto":
                record.update(caption_cues=old_captions.get("cues", []), captions_edited=True,
                              caption_language=old_captions.get("language", ""))
            studio.save_job(record)
            studio.enqueue_job(job_id)
            return studio.public_job(record)
        except (Exception, asyncio.CancelledError):
            if source is not None and source.parent != folder / ".work":
                studio.remove_source(source)
            shutil.rmtree(folder, ignore_errors=True)
            raise

    # Exposed internally for the legacy rebrand button, with the same settings
    # and source handling as the new revision editor.
    studio.clone_brand_job = clone_job

    @app.get("/api/channel-presets")
    def channel_presets(x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        with studio.LOCK:
            return workflow.list_presets(studio.BASE)

    @app.post("/api/channel-presets")
    async def save_channel_preset(request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        try:
            body = await request.json()
            with studio.LOCK:
                return workflow.save_preset(studio.BASE, body.get("name"), body.get("settings"), boolean(body.get("set_default", False)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/channel-presets/{preset_id}")
    def remove_channel_preset(preset_id: str, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        with studio.LOCK:
            return workflow.delete_preset(studio.BASE, preset_id)

    @app.post("/api/jobs/{job_id}/retry", status_code=202)
    async def retry_job(job_id: str, request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        original = editable_job(job_id)
        return await clone_job(original, await request.form())

    @app.post("/api/jobs/{job_id}/render", status_code=202)
    async def render_review(job_id: str, request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        form = await request.form()
        form = dict(form)
        if "cleanup_regions" in form:
            form["cleanup_selection_reviewed"] = True
        with studio.LOCK:
            original = editable_job(job_id)
            if original.get("status") != "awaiting_review":
                original = None
            else:
                record = settings_update(studio, original, form)
                if "cleanup_regions" in form:
                    record["cleanup_selection_reviewed"] = True
                if not studio.durable_source(record):
                    raise HTTPException(409, "The review source is unavailable. Retry the video.")
                reference = studio.brand_path(record.get("brand_id", "bajo-mundo"))
                if reference is None:
                    raise HTTPException(400, "Choose a channel logo.")
                snapshot = studio.job_dir(job_id) / "brand.png"
                shutil.copyfile(reference, snapshot)
                record["logo"] = None if record.get("logo_already_embedded") else str(snapshot)
                record.update(status="queued", stage="queued", progress=1, render_requested=True,
                              review_approved=False, note="Queued to render your reviewed cleanup and captions.")
                studio.save_job(record)
        if original is None:
            changes = dict(form)
            changes["review_before_render"] = "false"
            return await clone_job(editable_job(job_id), changes, reviewed_plan="cleanup_regions" in form)
        studio.enqueue_job(job_id)
        return studio.public_job(record)

    @app.get("/api/jobs/{job_id}/source")
    def source_video(job_id: str, request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect_media(request, x_access_key)
        job = studio.read_job(job_id)
        if job.get("status") not in ("awaiting_review", "completed"):
            raise HTTPException(409, "Wait for the source to finish preparing.")
        path = studio.durable_source(job)
        if path is None:
            raise HTTPException(410, "The working source was removed after saving. Retry the link or upload the original.")
        return FileResponse(path, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/jobs/{job_id}/review/{filename}")
    def review_image(job_id: str, filename: str, request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect_media(request, x_access_key)
        if not re.fullmatch(r"(?:before|after)-[0-9]{1,3}\.jpg", filename):
            raise HTTPException(404, "Review image not found.")
        path = studio.job_dir(job_id) / "review" / filename
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Review image is no longer available.")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job_id}/captions")
    def captions(job_id: str, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        studio.read_job(job_id)
        return workflow.read_json(studio.job_dir(job_id) / "captions.json", {"cues": [], "language": ""})

    @app.get("/api/jobs/{job_id}/captions.{kind}")
    def caption_file(job_id: str, kind: str, request: Request, x_access_key: str | None = Header(default=None)):
        studio.protect_media(request, x_access_key)
        if kind not in ("srt", "vtt"):
            raise HTTPException(404, "Choose SRT or VTT captions.")
        studio.read_job(job_id)
        data = workflow.read_json(studio.job_dir(job_id) / "captions.json", {})
        if not data.get("cues"):
            raise HTTPException(404, "This video has no caption text.")
        return Response(workflow.subtitle_text(data["cues"], kind), media_type="text/vtt" if kind == "vtt" else "application/x-subrip",
                        headers={"Content-Disposition": f'attachment; filename="{job_id}-captions.{kind}"', "Cache-Control": "no-store"})

    @app.post("/api/jobs/{job_id}/review/approve")
    def approve_review(job_id: str, x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        with studio.LOCK:
            job = studio.read_job(job_id)
            if job.get("status") != "completed":
                raise HTTPException(409, "Finish rendering before approving the result.")
            studio.update_job(job_id, review_approved=True, review_approved_at=int(time.time()))
            return studio.public_job(studio.read_job(job_id))

    @lru_cache(maxsize=1)
    def ocr_ready():
        if not shutil.which("tesseract"):
            return False
        try:
            result = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=8)
            return result.returncode == 0 and "eng" in result.stdout and "spa" in result.stdout
        except (OSError, subprocess.SubprocessError):
            return False

    def operational_status():
        usage = shutil.disk_usage(studio.BASE)
        checks = {"ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe")),
                  "ocr": ocr_ready(), "captions": importlib.util.find_spec("faster_whisper") is not None,
                  "storage": os.access(studio.BASE, os.W_OK) and usage.free > 180 * studio.MIB}
        jobs = []
        for folder in studio.iter_job_folders():
            try:
                jobs.append(studio.read_job(folder.name))
            except HTTPException:
                continue
        queued = [job for job in jobs if job.get("status") == "queued"]
        active = [job for job in jobs if job.get("status") in studio.ACTIVE_JOB_STATUSES and job.get("status") != "queued"]
        warnings = []
        if not checks["storage"]:
            warnings.append("Processing space is low. Save finished exports to release their temporary files.")
        if not checks["ocr"]:
            warnings.append("Text analysis needs Tesseract with English and Spanish language data.")
        if not checks["captions"]:
            warnings.append("The speech-caption engine is unavailable.")
        stalled = [job["id"] for job in active if time.time() - job.get("updated_at", time.time()) > 600]
        if stalled:
            warnings.append("A processing stage has not reported progress for over ten minutes.")
        capacity = capacity_status()
        return {"ready": checks["ffmpeg"] and checks["ffprobe"] and checks["storage"],
                "checks": checks, "queue": {"queued": len(queued), "active": capacity["active_count"],
                    "awaiting_review": sum(job.get("status") == "awaiting_review" for job in jobs),
                    "oldest_queued_seconds": max([0] + [int(time.time() - job.get("created_at", time.time())) for job in queued]),
                    "stalled_jobs": stalled, "capacity": capacity},
                "storage": {"free_bytes": usage.free, "total_bytes": usage.total,
                            "reserved_bytes": sum(u.size - u.offset for u in studio.video_uploads.pending.values()),
                            "minimum_free_bytes": 180 * studio.MIB},
                "warnings": warnings, "recent_failures": sum(job.get("status") == "failed" and time.time() - job.get("updated_at", 0) < 86400 for job in jobs)}

    @app.get("/api/studio-status")
    def studio_status(x_access_key: str | None = Header(default=None)):
        studio.protect(x_access_key)
        return operational_status()

    @app.get("/readyz")
    def ready():
        state = operational_status()
        return JSONResponse({"ready": state["ready"], "checks": state["checks"]}, status_code=200 if state["ready"] else 503)
