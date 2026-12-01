"""Delete exported videos only after the browser confirms a completed save."""
import json
import os
import re
import secrets
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import FileResponse


CLIP_NAME = re.compile(r"clip_[0-9]{2}(?:_focus_(?:left|right|fill)_[0-9]{2})?\.mp4")
RECEIPT_TTL = 24 * 3600


class SavedExportResponse(FileResponse):
    """Record only bytes whose complete HTTP response was sent successfully."""

    def __init__(self, *args, owner, job_id, token, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner, self.job_id, self.token = owner, job_id, token

    async def __call__(self, scope, receive, send):
        status, headers, count, ended = None, {}, 0, False
        self.owner.begin(self.job_id, self.token)

        async def tracked_send(message):
            nonlocal status, headers, count, ended
            await send(message)
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = {k.lower(): v for k, v in message.get("headers", [])}
            elif message["type"] == "http.response.body":
                count += len(message.get("body", b""))
                ended = not message.get("more_body", False)

        succeeded = False
        try:
            # Count actual body frames instead of an optional sendfile extension.
            current = {**scope, "extensions": {k: v for k, v in scope.get("extensions", {}).items()
                                                if k != "http.response.pathsend"}}
            await super().__call__(current, receive, tracked_send)
            succeeded = scope.get("method") == "GET" and ended
        finally:
            self.owner.finish(self.job_id, self.token, status, headers, count, succeeded)


class ExportDownloads:
    def __init__(self, job_dir, read_job, save_job, lock):
        self.job_dir, self.read_job, self.save_job, self.lock = job_dir, read_job, save_job, lock
        self.active = {}

    @staticmethod
    def fingerprint(path):
        stat = path.stat()
        return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}

    @staticmethod
    def public_receipt(job_id, token, receipt):
        return {"token": token, "filename": receipt["filename"], "bytes": receipt["bytes"],
                "content_type": receipt["content_type"],
                "download_url": f"/api/jobs/{job_id}/files/{quote(receipt['filename'])}?receipt={token}",
                "confirm_url": f"/api/jobs/{job_id}/downloads/{token}/confirm"}

    def prepare(self, job_id, filename):
        with self.lock:
            job = self.read_job(job_id)
            if job.get("status") != "completed":
                raise HTTPException(409, "Export is not ready.")
            output = self.job_dir(job_id) / "outputs"
            is_zip = filename == job.get("zip_file") and str(filename).endswith(".zip")
            if not isinstance(filename, str) or Path(filename).name != filename:
                raise HTTPException(404, "File not found.")
            selected = [clip for clip in job.get("clips", [])
                        if not clip.get("downloaded") and (is_zip or clip.get("file") == filename)]
            manifest = []
            for clip in selected:
                name = clip.get("file", "")
                if not CLIP_NAME.fullmatch(name):
                    raise HTTPException(409, "An export has an invalid filename.")
                path = output / name
                if path.is_symlink() or not path.is_file():
                    continue
                manifest.append({"file": name, **self.fingerprint(path)})
            if not manifest or (not is_zip and len(manifest) != 1):
                raise HTTPException(404, "This export has already been saved or is unavailable.")
            temporary = None
            if is_zip:
                fd, temporary = tempfile.mkstemp(prefix="shorts-confirmed-download-", suffix=".zip")
                os.close(fd)
                try:
                    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED,
                                         allowZip64=True) as bundle:
                        for item in manifest:
                            bundle.write(output / item["file"], arcname=item["file"])
                        names = {item["file"] for item in manifest}
                        bundle.writestr("clips.json", json.dumps({
                            "source": job.get("filename"), "channel": job.get("channel_name"),
                            "clips": [clip for clip in selected if clip["file"] in names],
                            "warnings": job.get("warnings", []), "review": job.get("review"),
                        }, ensure_ascii=False, indent=2))
                    path = Path(temporary)
                except BaseException:
                    Path(temporary).unlink(missing_ok=True)
                    raise
            else:
                path = output / manifest[0]["file"]
            token = secrets.token_urlsafe(32)
            receipt = {"filename": filename, "bytes": path.stat().st_size, "manifest": manifest,
                       "content_type": "application/zip" if is_zip else "video/mp4",
                       "temporary": temporary, "created_at": time.time(), "spans": [],
                       "complete": False, "confirmed": False}
            receipts = job.setdefault("download_receipts", {})
            self.prune(receipts, job_id)
            receipts[token] = receipt
            self.save_job(job)
            return self.public_receipt(job_id, token, receipt)

    def prune(self, receipts, job_id):
        now = time.time()
        for token, receipt in list(receipts.items()):
            if (now - receipt.get("created_at", 0) <= RECEIPT_TTL or self.active.get((job_id, token))
                    or (receipt.get("cleanup_authorized") and not receipt.get("confirmed"))):
                continue
            if receipt.get("temporary"):
                Path(receipt["temporary"]).unlink(missing_ok=True)
            receipts.pop(token, None)

    def resolve(self, job_id, filename, token):
        with self.lock:
            job = self.read_job(job_id)
            receipt = job.get("download_receipts", {}).get(token)
            if not receipt or receipt.get("filename") != filename:
                raise HTTPException(404, "Download receipt not found. Start the download again.")
            if receipt.get("confirmed"):
                raise HTTPException(410, "This export was saved and its server copy was removed.")
            if time.time() - receipt["created_at"] > RECEIPT_TTL:
                raise HTTPException(410, "This download expired. Start the download again.")
            path = Path(receipt["temporary"]) if receipt.get("temporary") else self.job_dir(job_id) / "outputs" / filename
            if path.is_symlink() or not path.is_file():
                raise HTTPException(404, "The download is unavailable. Start it again.")
            if path.stat().st_size != receipt["bytes"]:
                raise HTTPException(409, "The export changed. Start a new download.")
            if not receipt.get("temporary") and self.fingerprint(path) != {
                    key: receipt["manifest"][0][key] for key in ("size", "mtime_ns")}:
                raise HTTPException(409, "The export changed. Start a new download.")
            return SavedExportResponse(path, filename=filename, media_type=receipt["content_type"],
                headers={"Cache-Control": "private, no-store", "X-Shorts-Receipt": token},
                owner=self, job_id=job_id, token=token)

    def begin(self, job_id, token):
        with self.lock:
            key = (job_id, token)
            self.active[key] = self.active.get(key, 0) + 1

    def finish(self, job_id, token, status, headers, count, succeeded):
        with self.lock:
            key = (job_id, token)
            self.active[key] = max(0, self.active.get(key, 1) - 1)
            if not self.active[key]:
                self.active.pop(key, None)
            if not succeeded:
                return
            try:
                job = self.read_job(job_id)
            except HTTPException:
                return
            receipt = job.get("download_receipts", {}).get(token)
            if not receipt or receipt.get("confirmed"):
                return
            length = receipt["bytes"]
            span = None
            if status == 200 and count == length:
                span = [0, length - 1]
            elif status == 206:
                match = re.fullmatch(rb"bytes (\d+)-(\d+)/(\d+)", headers.get(b"content-range", b""))
                if match:
                    start, end, total = map(int, match.groups())
                    if total == length and 0 <= start <= end < total and count == end - start + 1:
                        span = [start, end]
            if span is None:
                return
            intervals = sorted(receipt.get("spans", []) + [span])
            merged = []
            for start, end in intervals:
                if merged and start <= merged[-1][1] + 1:
                    merged[-1][1] = max(merged[-1][1], end)
                else:
                    merged.append([start, end])
            receipt["spans"] = merged
            receipt["complete"] = merged == [[0, length - 1]]
            self.save_job(job)

    def confirm(self, job_id, token):
        with self.lock:
            job = self.read_job(job_id)
            receipt = job.get("download_receipts", {}).get(token)
            if not receipt:
                raise HTTPException(404, "Download receipt not found.")
            if receipt.get("confirmed"):
                return {"status": "saved", "saved_files": [x["file"] for x in receipt["manifest"]],
                        "remaining_files": self.remaining(job), "already_confirmed": True}
            if job.get("status") != "completed" or job.get("reframe", {}).get("status") in (
                    "queued", "downloading", "analyzing", "rendering", "awaiting_review"):
                raise HTTPException(409, "This project is still processing. Its source and exports were kept.")
            if not receipt.get("complete") or self.active.get((job_id, token)):
                raise HTTPException(409, "The complete download has not finished. Server files were kept.")
            output = self.job_dir(job_id) / "outputs"
            names = {item["file"] for item in receipt["manifest"]}
            for other_token, other in job.get("download_receipts", {}).items():
                if self.active.get((job_id, other_token)) and any(
                        item["file"] in names for item in other.get("manifest", [])):
                    raise HTTPException(409, "Another download is still using these exports. Confirm again when it finishes.")
            for item in receipt["manifest"]:
                path = output / item["file"]
                if path.is_symlink() or (path.exists() and self.fingerprint(path) != {
                        key: item[key] for key in ("size", "mtime_ns")}):
                    raise HTTPException(409, "An export changed after this download. Its newer copy was kept.")
            # Journal the explicit confirmation before deleting the first
            # byte. A process restart midway through cleanup can then resume
            # this exact manifest without asking the browser to save it again.
            receipt["cleanup_authorized"] = True
            self.save_job(job)
            for clip in job.get("clips", []):
                if clip.get("file") not in names:
                    continue
                (output / clip["file"]).unlink(missing_ok=True)
                (output / clip["file"].replace(".mp4", ".jpg")).unlink(missing_ok=True)
                clip.update(downloaded=True, saved_at=int(time.time()))
            # Every cached archive may contain a just-saved export. Remaining
            # videos can always be zipped again from their own files.
            for archive in output.glob("*.zip"):
                archive.unlink(missing_ok=True)
            for other in job.get("download_receipts", {}).values():
                if other.get("temporary") and any(x["file"] in names for x in other.get("manifest", [])):
                    Path(other["temporary"]).unlink(missing_ok=True)
                    other["temporary"] = None
            if not self.remaining(job):
                job["source_cleanup_pending"] = True
                receipt["cleanup_pending"] = True
                try:
                    self.remove_finished_workspace(job)
                except OSError as exc:
                    # Saving succeeded. Persist which outputs were removed so
                    # retrying this same receipt can finish workspace cleanup.
                    self.save_job(job)
                    raise HTTPException(503, "The file was saved, but temporary source cleanup could not finish. Please retry cleanup.") from exc
                receipt.pop("cleanup_pending", None)
            receipt.update(confirmed=True, confirmed_at=time.time())
            receipt.pop("cleanup_authorized", None)
            job["updated_at"] = int(time.time())
            self.save_job(job)
            return {"status": "saved", "saved_files": sorted(names), "remaining_files": self.remaining(job)}

    def remaining(self, job):
        output = self.job_dir(job["id"]) / "outputs"
        return [clip["file"] for clip in job.get("clips", [])
                if not clip.get("downloaded") and (output / clip["file"]).is_file()]

    def remove_finished_workspace(self, job):
        """Release only this completed project's private media/review folders."""
        folder = self.job_dir(job["id"])
        for name in (".work", "review"):
            path = folder / name
            if path.is_symlink():
                path.unlink()  # Never follow a link outside the job directory.
            elif path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        job.update(source=None, pipeline_workspace=None)
        job.pop("source_cleanup_pending", None)

    def cleanup(self, jobs):
        with self.lock:
            for job in jobs:
                pending = [token for token, receipt in job.get("download_receipts", {}).items()
                           if receipt.get("cleanup_authorized") and not receipt.get("confirmed")]
                for token in pending:
                    try:
                        self.confirm(job["id"], token)
                    except (HTTPException, OSError):
                        pass  # Keep newer exports/active readers and retry safely.
                if pending:
                    try:
                        job = self.read_job(job["id"])
                    except HTTPException:
                        continue
                # A validated save can outlive its browser tab. Finish an
                # explicitly authorized cleanup after a transient disk error
                # or restart; never infer a successful save from age alone.
                if (job.get("source_cleanup_pending") and job.get("status") == "completed"
                        and not self.remaining(job)
                        and not any(key[0] == job["id"] for key in self.active)
                        and job.get("reframe", {}).get("status") not in (
                            "queued", "downloading", "analyzing", "rendering", "awaiting_review")):
                    try:
                        self.remove_finished_workspace(job)
                        for receipt in job.get("download_receipts", {}).values():
                            if receipt.pop("cleanup_pending", False):
                                receipt.update(confirmed=True, confirmed_at=time.time())
                        self.save_job(job)
                    except OSError:
                        continue
                receipts = job.get("download_receipts", {})
                count = len(receipts)
                self.prune(receipts, job["id"])
                if len(receipts) != count:
                    self.save_job(job)
