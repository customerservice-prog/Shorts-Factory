import asyncio
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app as studio


class ConfirmedExportSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/workspace" if Path("/workspace").is_dir() else None)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        for name, value in (("BASE", self.base), ("PASSWORD", "studio-test-password"), ("HOSTED", True)):
            patcher = patch.object(studio, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(studio.app)
        self.headers = {"X-Access-Key": "studio-test-password"}
        self.jid = "a" * 20
        self.output = self.base / self.jid / "outputs"
        self.output.mkdir(parents=True)
        self.clips = []
        for index in range(1, 45):
            name = f"clip_{index:02}.mp4"
            (self.output / name).write_bytes((f"original export {index} ".encode()) * 400)
            self.clips.append({"file": name, "title": f"Export {index}", "length": 30})
        self.job = {"id": self.jid, "status": "completed", "filename": "original.mp4",
                    "clips": self.clips, "zip_file": "shorts_factory_export.zip"}
        studio.save_job(self.job)
        studio.downloads.active.clear()

    def prepare(self, filename="clip_01.mp4"):
        response = self.client.post(f"/api/jobs/{self.jid}/downloads", json={"filename": filename}, headers=self.headers)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def confirm(self, receipt):
        return self.client.post(receipt["confirm_url"], json={}, headers=self.headers)

    def retained_workspace(self):
        folder = self.base / self.jid
        work, review = folder / ".work", folder / "review"
        work.mkdir()
        review.mkdir()
        source = work / "source.mp4"
        source.write_bytes(b"original retained for restart and cleanup revisions")
        (work / "captions.json").write_text('{"language":"es"}')
        (review / "before.jpg").write_bytes(b"review frame")
        self.job.update(source=str(source), pipeline_workspace=str(work))
        studio.save_job(self.job)
        return source, work, review

    def test_final_confirmed_save_removes_recovery_source_and_review_frames(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare(self.job["zip_file"])
        transfer = self.client.get(receipt["download_url"], headers=self.headers)
        self.assertEqual(transfer.status_code, 200)
        self.assertTrue(source.exists(), "a transfer alone cannot remove the retained original")
        result = self.confirm(receipt)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(work.exists())
        self.assertFalse(review.exists())
        self.assertFalse(result.json()["job"]["source_available"])
        self.assertIsNone(studio.read_job(self.jid)["pipeline_workspace"])

    def test_partial_save_keeps_recovery_source_for_unsaved_siblings(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare("clip_01.mp4")
        self.assertEqual(self.client.get(receipt["download_url"], headers=self.headers).status_code, 200)
        result = self.confirm(receipt)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(source.is_file())
        self.assertTrue(review.is_dir())
        self.assertEqual(len(result.json()["remaining_files"]), 43)

    def test_processing_again_cannot_confirm_and_remove_its_source(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare(self.job["zip_file"])
        self.assertEqual(self.client.get(receipt["download_url"], headers=self.headers).status_code, 200)
        studio.update_job(self.jid, status="rendering")
        result = self.confirm(receipt)
        self.assertEqual(result.status_code, 409)
        self.assertTrue(source.exists())
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 44)

    def test_workspace_cleanup_failure_can_be_retried_after_saved_outputs_are_removed(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare(self.job["zip_file"])
        self.assertEqual(self.client.get(receipt["download_url"], headers=self.headers).status_code, 200)
        with patch("export_downloads.shutil.rmtree", side_effect=OSError("temporary filesystem failure")):
            first = self.confirm(receipt)
        self.assertEqual(first.status_code, 503)
        self.assertTrue(source.exists())
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 0)
        second = self.confirm(receipt)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertFalse(work.exists())
        self.assertFalse(review.exists())

    def test_saved_source_cleanup_recovers_after_browser_reload_or_server_restart(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare(self.job["zip_file"])
        self.assertEqual(self.client.get(receipt["download_url"], headers=self.headers).status_code, 200)
        with patch("export_downloads.shutil.rmtree", side_effect=OSError("temporary filesystem failure")):
            self.assertEqual(self.confirm(receipt).status_code, 503)
        recovered = studio.read_job(self.jid)
        self.assertTrue(recovered["source_cleanup_pending"])
        self.assertTrue(source.exists())
        self.assertFalse(list(self.output.glob("*.mp4")))
        # A new download manager has no browser/process-memory receipt state.
        from export_downloads import ExportDownloads
        manager = ExportDownloads(studio.job_dir, studio.read_job, studio.save_job, studio.LOCK)
        manager.cleanup([recovered])
        self.assertFalse(work.exists())
        self.assertFalse(review.exists())
        final = studio.read_job(self.jid)
        self.assertNotIn("source_cleanup_pending", final)
        self.assertIsNone(final["source"])
        self.assertTrue(final["download_receipts"][receipt["token"]]["confirmed"])

    def test_confirmation_journal_recovers_process_failure_midway_through_deletion(self):
        source, work, review = self.retained_workspace()
        receipt = self.prepare(self.job["zip_file"])
        self.assertEqual(self.client.get(receipt["download_url"], headers=self.headers).status_code, 200)
        original_unlink = Path.unlink
        first = self.output / "clip_01.mp4"

        def crash_after_first(path, *args, **kwargs):
            result = original_unlink(path, *args, **kwargs)
            if path == first:
                raise RuntimeError("simulated process stopped after its first deletion")
            return result

        with patch.object(Path, "unlink", crash_after_first), self.assertRaisesRegex(RuntimeError, "process stopped"):
            studio.downloads.confirm(self.jid, receipt["token"])
        self.assertFalse(first.exists())
        self.assertTrue(source.exists())
        recovered = studio.read_job(self.jid)
        self.assertTrue(recovered["download_receipts"][receipt["token"]]["cleanup_authorized"])
        from export_downloads import ExportDownloads
        manager = ExportDownloads(studio.job_dir, studio.read_job, studio.save_job, studio.LOCK)
        # The authorization journal must survive an outage longer than a
        # normal browser receipt; it is still needed to remove saved media.
        recovered["download_receipts"][receipt["token"]]["created_at"] = 1
        manager.prune(recovered["download_receipts"], self.jid)
        self.assertIn(receipt["token"], recovered["download_receipts"])
        manager.cleanup([recovered])
        self.assertFalse(list(self.output.glob("*.mp4")))
        self.assertFalse(work.exists())
        self.assertFalse(review.exists())
        self.assertTrue(studio.read_job(self.jid)["download_receipts"][receipt["token"]]["confirmed"])

    def test_full_stream_is_kept_until_confirmed_and_only_saved_export_is_removed(self):
        (self.output / "clip_01.jpg").write_bytes(b"thumbnail")
        (self.output / self.job["zip_file"]).write_bytes(b"stale archive")
        receipt = self.prepare()
        self.assertEqual(self.confirm(receipt).status_code, 409)
        response = self.client.get(receipt["download_url"], headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.content), receipt["bytes"])
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 44)
        saved = self.confirm(receipt)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["saved_files"], ["clip_01.mp4"])
        self.assertEqual(saved.json()["job"]["available_exports"], 43)
        self.assertEqual(saved.json()["job"]["status"], "completed")
        self.assertTrue(saved.json()["job"]["clips"][0]["downloaded"])
        self.assertNotIn("download_receipts", saved.json()["job"])
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 43)
        self.assertFalse((self.output / "clip_01.jpg").exists())
        self.assertFalse((self.output / self.job["zip_file"]).exists())
        self.assertEqual(self.confirm(receipt).status_code, 200)
        # A new ZIP contains only the 43 exports that have not been saved.
        zipped = self.client.get(f"/api/jobs/{self.jid}/files/{self.job['zip_file']}", headers=self.headers)
        with zipfile.ZipFile(io.BytesIO(zipped.content)) as archive:
            self.assertNotIn("clip_01.mp4", archive.namelist())
            self.assertEqual(sum(name.endswith(".mp4") for name in archive.namelist()), 43)

    def test_range_download_requires_contiguous_complete_coverage(self):
        receipt = self.prepare()
        first = self.client.get(receipt["download_url"], headers={**self.headers, "Range": "bytes=0-31"})
        self.assertEqual(first.status_code, 206)
        self.assertEqual(self.confirm(receipt).status_code, 409)
        last = self.client.get(receipt["download_url"], headers={**self.headers, "Range": f"bytes=32-{receipt['bytes'] - 1}"})
        self.assertEqual(last.status_code, 206)
        self.assertEqual(len(first.content) + len(last.content), receipt["bytes"])
        self.assertEqual(self.confirm(receipt).status_code, 200)
        self.assertTrue((self.output / "clip_02.mp4").exists())

    def test_head_and_failed_send_never_authorize_deletion(self):
        receipt = self.prepare()
        self.assertEqual(self.client.head(receipt["download_url"], headers=self.headers).status_code, 200)
        self.assertEqual(self.confirm(receipt).status_code, 409)
        response = studio.downloads.resolve(self.jid, "clip_01.mp4", receipt["token"])
        async def fail_send(_message):
            raise OSError("browser disconnected before the first byte")
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}
        with self.assertRaises(OSError):
            asyncio.run(response({"type": "http", "method": "GET", "headers": [], "extensions": {},
                                  "asgi": {"spec_version": "2.4"}}, receive, fail_send))
        self.assertFalse(studio.downloads.active)
        self.assertEqual(self.confirm(receipt).status_code, 409)
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 44)

    def test_interrupted_legacy_zip_removes_temporary_archive_and_keeps_exports(self):
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        for fail_at in ("http.response.start", "http.response.body"):
            with self.subTest(fail_at=fail_at):
                response = studio.archive_on_demand(self.job, self.output, self.job["zip_file"])
                temporary = Path(response.path)
                self.assertTrue(temporary.is_file())

                async def send(message):
                    if message["type"] == fail_at:
                        raise OSError("Browser disconnected")

                with self.assertRaises(OSError):
                    asyncio.run(response({"type": "http", "method": "GET", "headers": [],
                                          "extensions": {}, "asgi": {"spec_version": "2.4"}}, receive, send))
                self.assertFalse(temporary.exists(), "Interrupted ZIP transfers must release their temporary copy")
                self.assertEqual(len(list(self.output.glob("*.mp4"))), 44)
                self.assertEqual(studio.read_job(self.jid)["status"], "completed")

    def test_newer_generation_is_never_removed_by_older_receipt(self):
        receipt = self.prepare()
        self.client.get(receipt["download_url"], headers=self.headers)
        target = self.output / "clip_01.mp4"
        old = target.stat()
        target.write_bytes(b"replacement" * 800)
        os.utime(target, ns=(old.st_atime_ns, old.st_mtime_ns + 1_000_000_000))
        self.assertEqual(self.confirm(receipt).status_code, 409)
        self.assertTrue(target.read_bytes().startswith(b"replacement"))

    def test_zip_receipt_only_removes_its_snapshot_and_temporary_archive(self):
        receipt = self.prepare(self.job["zip_file"])
        stored = studio.read_job(self.jid)["download_receipts"][receipt["token"]]
        temporary = Path(stored["temporary"])
        response = self.client.get(receipt["download_url"], headers=self.headers)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(sum(name.endswith(".mp4") for name in archive.namelist()), 44)
        self.assertTrue(temporary.exists())
        latest = studio.read_job(self.jid)
        latest["clips"].append({"file": "clip_45.mp4", "title": "New export"})
        (self.output / "clip_45.mp4").write_bytes(b"not in downloaded archive")
        studio.save_job(latest)
        result = self.confirm(receipt)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["remaining_files"], ["clip_45.mp4"])
        self.assertFalse(temporary.exists())
        self.assertEqual(len(list(self.output.glob("*.mp4"))), 1)

    def test_receipts_require_login_and_tokens_are_scoped_to_the_export(self):
        self.assertEqual(self.client.post(f"/api/jobs/{self.jid}/downloads", json={"filename": "clip_01.mp4"}).status_code, 401)
        receipt = self.prepare()
        wrong = receipt["download_url"].replace("clip_01.mp4", "clip_02.mp4")
        self.assertEqual(self.client.get(wrong, headers=self.headers).status_code, 404)
        opened = self.client.post("/api/media-session", headers=self.headers)
        self.assertEqual(opened.status_code, 204)
        cookies = opened.headers.get_list("set-cookie")
        self.assertTrue(any("Path=/clipconvert" in value for value in cookies))
        self.assertTrue(any("Path=/api/jobs/" in value for value in cookies))
        self.assertEqual(self.client.get(receipt["download_url"]).status_code, 200)
        self.assertEqual(self.client.post(receipt["confirm_url"], json={}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
