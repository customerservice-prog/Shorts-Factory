"""The temporary open studio mode must cover APIs and embedded media alike."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as studio


class StudioAccessModeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        for item in (
            patch.object(studio, "BASE", Path(temporary.name)),
            patch.object(studio, "HOSTED", True),
            patch.object(studio, "PASSWORD", "access-mode-test-only"),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(studio.app)

    def test_open_mode_works_without_a_password_header_or_existing_cookie(self):
        with patch.object(studio, "PASSWORD_REQUIRED", False):
            config = self.client.get("/api/config")
            self.assertFalse(config.json()["protected"])
            self.assertFalse(config.json()["needs_setup"])
            self.assertNotIn("access-mode-test-only", config.text)
            self.assertEqual(self.client.get("/convert").status_code, 200)
            self.assertEqual(self.client.get("/api/jobs").json(), {"jobs": []})
            brands = self.client.get("/api/brands")
            self.assertEqual(brands.status_code, 200, brands.text)
            self.assertEqual(brands.json()["default"], "bajo-mundo")
            # The converter and its configuration work even before the UI
            # requests the optional playback session cookie.
            converter = self.client.get("/clipconvert/api/config")
            self.assertEqual(converter.status_code, 200, converter.text)
            self.assertEqual(converter.json()["max_duration_seconds"], 10800)
            self.assertEqual(self.client.get("/clipconvert/").status_code, 200)
            self.assertEqual(self.client.post("/api/media-session").status_code, 204)
            self.assertEqual(studio.PASSWORD, "access-mode-test-only")

    def test_open_mode_does_not_report_missing_password_setup_on_hosted_sites(self):
        with patch.object(studio, "PASSWORD", ""), patch.object(studio, "PASSWORD_REQUIRED", False):
            config = self.client.get("/api/config").json()
            self.assertFalse(config["protected"])
            self.assertFalse(config["needs_setup"])
            self.assertEqual(self.client.get("/api/jobs").status_code, 200)
            self.assertEqual(self.client.get("/clipconvert/api/health").status_code, 200)

    def test_reenabling_password_restores_existing_api_and_media_protection(self):
        with patch.object(studio, "PASSWORD_REQUIRED", True):
            self.assertTrue(self.client.get("/api/config").json()["protected"])
            for path in ("/api/jobs", "/api/brands", "/clipconvert/api/health", "/clipconvert/"):
                self.assertEqual(self.client.get(path).status_code, 401, path)
            self.assertEqual(self.client.post("/api/media-session").status_code, 401)
            headers = {"X-Access-Key": "access-mode-test-only"}
            self.assertEqual(self.client.get("/api/jobs", headers=headers).status_code, 200)
            self.assertEqual(self.client.post("/api/media-session", headers=headers).status_code, 204)
            self.assertEqual(self.client.get("/clipconvert/api/health").status_code, 200)
            # A redeploy rotates the session token, so a cookie issued during
            # open access cannot unlock a later password-protected deployment.
            with patch.object(studio, "MEDIA_TOKEN", "new-deployment-test-token"):
                self.assertEqual(self.client.get("/clipconvert/api/health").status_code, 401)

    def test_hosted_missing_password_stays_closed_when_protection_is_required(self):
        with patch.object(studio, "PASSWORD", ""), patch.object(studio, "PASSWORD_REQUIRED", True):
            self.assertTrue(self.client.get("/api/config").json()["needs_setup"])
            self.assertEqual(self.client.get("/api/jobs").status_code, 503)
            self.assertEqual(self.client.get("/clipconvert/api/health").status_code, 503)

    def test_open_mode_keeps_source_and_export_until_complete_save_confirmation(self):
        job_id = "c" * 20
        folder = studio.BASE / job_id
        output, work = folder / "outputs", folder / ".work"
        output.mkdir(parents=True)
        work.mkdir()
        source, exported = work / "source.mp4", output / "clip_01.mp4"
        source.write_bytes(b"original recording")
        exported.write_bytes(b"finished recording" * 64)
        studio.save_job({
            "id": job_id, "mode": "brand_only", "status": "completed",
            "filename": "original.mp4", "source": str(source),
            "pipeline_workspace": str(work),
            "clips": [{"file": "clip_01.mp4", "technical": {"verified": True}}],
        })
        with patch.object(studio, "PASSWORD_REQUIRED", False):
            source_response = self.client.get(f"/api/jobs/{job_id}/source")
            self.assertEqual(source_response.status_code, 200, source_response.text)
            self.assertEqual(source_response.content, b"original recording")
            prepared = self.client.post(f"/api/jobs/{job_id}/downloads", json={"filename": exported.name})
            self.assertEqual(prepared.status_code, 201, prepared.text)
            receipt = prepared.json()
            self.assertEqual(self.client.post(receipt["confirm_url"], json={}).status_code, 409)
            transfer = self.client.get(receipt["download_url"])
            self.assertEqual(transfer.status_code, 200, transfer.text)
            self.assertEqual(len(transfer.content), receipt["bytes"])
            self.assertTrue(source.exists())
            self.assertTrue(exported.exists())
            confirmed = self.client.post(receipt["confirm_url"], json={})
            self.assertEqual(confirmed.status_code, 200, confirmed.text)
            self.assertFalse(exported.exists())
            self.assertFalse(work.exists())

    def test_only_explicit_false_disables_password_requirement(self):
        for configured in (None, "false", " FALSE ", "mistyped"):
            environment = dict(os.environ)
            if configured is None:
                environment.pop("APP_REQUIRE_PASSWORD", None)
            else:
                environment["APP_REQUIRE_PASSWORD"] = configured
            result = subprocess.run(
                [sys.executable, "-c", "import app; print(app.PASSWORD_REQUIRED)"],
                cwd=Path(studio.__file__).parent, env=environment,
                capture_output=True, text=True, check=True, timeout=20,
            )
            self.assertEqual(result.stdout.strip(), str(configured not in ("false", " FALSE ")))


if __name__ == "__main__":
    unittest.main()
