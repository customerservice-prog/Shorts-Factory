import json
import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app as studio


class EmbeddedConverterTests(unittest.TestCase):
    def setUp(self):
        self.patches = [patch.object(studio, "PASSWORD", "studio-integration-password"),
                        patch.object(studio, "HOSTED", True)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.headers = {"X-Access-Key": "studio-integration-password"}
        self.client = TestClient(studio.app)

    def test_converter_auth_uses_scoped_studio_session_without_password_in_urls(self):
        self.assertEqual(self.client.get("/clipconvert/api/health").status_code, 401)
        locked = self.client.get("/clipconvert/")
        self.assertEqual(locked.status_code, 401)
        self.assertIn("Unlock Shorts Factory", locked.text)
        self.assertEqual(self.client.post("/api/media-session", headers=self.headers).status_code, 204)
        response = self.client.get("/clipconvert/api/health")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ok")
        self.assertIn("confirmed_download_cleanup", response.json()["features"])
        # A converter's own anonymous cookie is not a studio login.
        stranger = TestClient(studio.app)
        stranger.cookies.set("sf_cc_session", "irrelevant", path="/clipconvert/")
        self.assertEqual(stranger.get("/clipconvert/api/health").status_code, 401)

    def test_page_assets_and_navigation_stay_inside_the_mount(self):
        self.client.post("/api/media-session", headers=self.headers)
        page = self.client.get("/clipconvert/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('data-base-path="/clipconvert"', page.text)
        self.assertIn('src="/clipconvert/assets/main.js?', page.text)
        self.assertIn('href="/clipconvert/faq"', page.text)
        self.assertNotIn('src="/assets/', page.text)
        self.assertEqual(page.headers["x-frame-options"], "SAMEORIGIN")
        self.assertIn("frame-ancestors 'self'", page.headers["content-security-policy"])
        self.assertTrue(any("Path=/clipconvert/" in value for value in page.headers.get_list("set-cookie")))
        self.assertEqual(int(page.headers["content-length"]), len(page.content))
        script = self.client.get("/clipconvert/assets/main.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn('fetch("/clipconvert/api/jobs"', script.text)
        self.assertIn("APP_BASE", script.text)
        self.assertNotIn('fetch("/api/', script.text)
        self.assertEqual(self.client.get("/clipconvert/faq").status_code, 200)
        self.assertEqual(self.client.get("/convert").status_code, 200)

    def test_api_links_are_scoped_without_rewriting_user_text(self):
        core = studio.converter.load()
        jid = uuid.uuid4().hex
        folder = core.MEDIA / jid
        folder.mkdir(parents=True)
        path = folder / "test.mp4"
        path.write_bytes(b"media test content")
        core.jobs[jid] = {"id": jid, "state": "ready", "format": "mp4", "quality": 0,
                          "title": "/api/leave-this-user-title-alone", "file": str(path),
                          "created": __import__("time").time(), "ended": __import__("time").time()}
        try:
            response = self.client.get("/clipconvert/api/jobs/" + jid, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.assertEqual(value["download_url"], "/clipconvert/api/download/" + jid)
            self.assertEqual(value["folder_url"], "/clipconvert/api/download/" + jid + "/folder")
            self.assertEqual(value["title"], "/api/leave-this-user-title-alone")
            download = self.client.get(value["download_url"], headers=self.headers)
            self.assertEqual(download.status_code, 200, download.text)
            self.assertEqual(download.content, b"media test content")
            self.assertEqual(download.headers["x-clipconvert-confirm"], "/clipconvert/api/downloads/confirm")
            self.assertTrue(path.exists(), "Transport completion must not delete video bytes")
        finally:
            core.jobs.pop(jid, None)
            core.STORE.drop("job", jid)
            shutil.rmtree(folder, ignore_errors=True)

    def test_converter_storage_and_lifespan_are_isolated_from_studio_jobs(self):
        core = studio.converter.load()
        expected = Path(os.getenv("DATA_DIR", "./data")).resolve() / "clipconvert"
        self.assertEqual(core.MEDIA, expected / "media")
        self.assertEqual(core.STORE.path, expected / "state.sqlite3")
        self.assertNotIn(expected, studio.iter_job_folders())
        self.assertGreaterEqual(studio.MAX_FULL_UPLOAD, 8192 * 1024 * 1024)
        with TestClient(studio.app):
            self.assertIsNotNone(core.maintenance_thread)
            self.assertTrue(core.maintenance_thread.is_alive())
        self.assertFalse(core.maintenance_thread.is_alive())


if __name__ == "__main__":
    unittest.main()
