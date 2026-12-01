import tempfile
import unittest
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from PIL import Image

import app as studio
import link_pipeline


class AutomaticLinkApiTests(unittest.TestCase):
    def setUp(self):
        # These tests invoke workers directly without entering ASGI lifespan.
        shutdown = patch.object(studio, "SHUTTING_DOWN", threading.Event())
        shutdown.start()
        self.addCleanup(shutdown.stop)
        self.temp = tempfile.TemporaryDirectory(dir="/workspace" if Path("/workspace").is_dir() else None)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base, self.scratch = self.root / "jobs", self.root / "inputs"
        self.base.mkdir()
        self.scratch.mkdir()
        self.logo = self.root / "brand.png"
        self.logo.write_bytes(b"copied channel logo")
        self.executor = SimpleNamespace(submit=Mock())
        for name, value in (("BASE", self.base), ("UPLOAD_DIR", self.scratch),
                            ("PASSWORD", "pipeline-test"), ("HOSTED", True),
                            ("EXECUTOR", self.executor), ("brand_path", lambda _id: self.logo),
                            ("list_brands", lambda: [{"id": "bajo-mundo", "name": "Test channel"}])):
            item = patch.object(studio, name, value)
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(studio.app)
        self.addCleanup(self.client.close)
        self.headers = {"X-Access-Key": "pipeline-test"}
        self.data = {"urls": "https://www.facebook.com/watch/?v=123456789012345",
                     "rights_acknowledged": "true", "brand_id": "bajo-mundo"}

    def submit(self, **fields):
        response = self.client.post("/api/brand-links", data={**self.data, **fields}, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["jobs"][0]

    def test_link_auth_and_all_source_urls_are_validated_before_creating_jobs(self):
        self.assertEqual(self.client.post("/api/brand-links", data=self.data).status_code, 401)
        for urls in ("", "http://127.0.0.1/private", self.data["urls"] + "\nhttps://example.com/video",
                     "\n".join([self.data["urls"]] * 21)):
            with self.subTest(urls=urls[:50]):
                response = self.client.post("/api/brand-links", data={**self.data, "urls": urls}, headers=self.headers)
                self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(list(self.base.iterdir()), [])
        self.executor.submit.assert_not_called()

    def test_missing_source_recovery_resets_review_captions_and_checkpoints_before_download(self):
        job = self.submit(cleanup_authorized='true')
        jid = job['id']
        folder = studio.job_dir(jid)
        workspace = folder / '.work'
        workspace.mkdir()
        for name in ('scan.json', 'speech.json', 'render.json'):
            (workspace / name).write_text('{}')
        (folder / 'captions.json').write_text('{"cues": []}')
        (folder / 'show_captions.ass').write_text('old captions')
        studio.update_job(jid, source=str(workspace / 'missing.mp4'), source_duration=10,
                          cleanup_selection_reviewed=True, cleanup_regions=[{'x': 2, 'y': 3, 'w': 18, 'h': 12}],
                          captions_edited=True, caption_cues=[{'start': 1, 'end': 3, 'text': 'Old words'}])

        def download(_core, _url, directory, _progress, _check, _limit, **_kwargs):
            current = studio.read_job(jid)
            self.assertFalse(current['cleanup_selection_reviewed'])
            self.assertEqual(current['cleanup_regions'], [])
            self.assertNotIn('captions_edited', current)
            self.assertFalse((folder / 'captions.json').exists())
            self.assertFalse(any((workspace / name).exists() for name in ('scan.json', 'speech.json', 'render.json')))
            path = directory / 'fresh.mp4'
            path.write_bytes(b'fresh original')
            return {'path': path, 'title': 'Fresh recording', 'duration': 4}

        with patch.object(link_pipeline, 'download_source', download), \
                patch.object(studio, 'probe_media', return_value={'duration': 4, 'video_duration': 4,
                                                                 'has_audio': True}), \
                patch.object(studio, 'process_brand_only') as process:
            studio.process_brand_link(jid)
        process.assert_called_once_with(jid)
        self.assertEqual(studio.read_job(jid)['source_duration'], 4)

    def test_existing_settings_validation_and_keep_text_behavior_apply_to_links(self):
        for fields in ({"workflow_mode": "invented"}, {"logo_size": "60"},
                       {"subtitle_style": "invented"},
                       {"cleanup_mode": "unrecognized"}):
            response = self.client.post("/api/brand-links", data={**self.data, **fields}, headers=self.headers)
            self.assertEqual(response.status_code, 400, response.text)
        job = self.submit(subtitle_mode="auto", follow_banner="true", auto_cleanup="true", keep_existing_text="true", cleanup_authorized="true")
        self.assertEqual(job["subtitle_mode"], "none")
        self.assertTrue(job["auto_cleanup"])
        self.assertTrue(job["follow_banner"])
        self.assertTrue(job["preserve_existing_subtitles"])
        self.assertEqual(job["mode"], "brand_only")
        self.assertEqual(job["source_type"], "link")
        self.assertNotIn("source", job)
        self.assertNotIn("pipeline_workspace", job)
        self.assertEqual(job["clips"], [])
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/files/clip_01.mp4", headers=self.headers).status_code, 409)

    def test_automatic_link_submission_needs_no_checkboxes_or_inherited_review_setting(self):
        job = self.submit(rights_acknowledged='false', auto_cleanup='true', review_before_render='true')
        self.assertEqual(job['workflow_mode'], 'automatic')
        self.assertFalse(job['review_before_render'])
        self.assertFalse(job['rights_acknowledged'])
        self.assertEqual(job['rights'], 'unknown')
        self.assertEqual(job['audio_rights'], 'unknown')
        self.assertTrue(job['cleanup_authorized'])
        self.assertFalse(job['download_ready'])

    def test_deep_cleanup_merges_manual_areas_and_preserves_marked_channel_logo(self):
        Image.new("RGBA", (200, 100), "green").save(self.logo)
        manual = {"x": 5, "y": 50, "w": 8, "h": 5}
        old_graphic = {"x": 30, "y": 75, "w": 14, "h": 6}
        own_logo = {"x": 70, "y": 8, "w": 8, "h": 6}
        job = self.submit(auto_cleanup="true", cleanup_authorized="true",
                          cleanup_regions=json.dumps([manual]), logo_already_embedded="true")
        self.assertEqual(job["cleanup_mode"], "deep")
        observed = {}

        def source(_core, _url, directory, _progress, _check, _limit, **_kwargs):
            path = directory / "source.mp4"
            path.write_bytes(b"private source")
            return {"path": path, "title": "Clean and preserve", "duration": 4}

        def render(_source, destination, logo, **options):
            observed.update(options)
            self.assertIsNone(logo, "An existing correct logo must not receive a duplicate")
            destination.write_bytes(b"final cleaned branded export")
            return {"captions_added": False, "cleanup_region_count": len(options["cleanup_regions"])}

        scan = {"regions": [old_graphic, own_logo], "sampled_frames": 8, "mode": "deep"}
        with patch.object(link_pipeline, "download_source", source), \
                patch.object(studio, "probe_media", return_value={"duration": 4, "width": 1000,
                                                                 "height": 800, "has_audio": True}), \
                patch.object(studio, "suggest_text_masks", return_value=scan) as detector, \
                patch.object(studio, "brand_full_video", render), \
                patch.object(studio, "risk_review", return_value={"clip_reviews": [{}], "source_findings": []}):
            studio.process_brand_link(job["id"])
        result = studio.read_job(job["id"])
        self.assertEqual(result["status"], "completed", result["note"])
        self.assertEqual(observed["cleanup_mode"], "deep")
        self.assertEqual(observed["cleanup_regions"], [manual, old_graphic])
        self.assertEqual(detector.call_args.kwargs["mode"], "deep")
        self.assertTrue(result["source_scan"]["existing_logo_protected"])
        self.assertEqual(result["source_scan"]["protected_region_count"], 1)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_batch_deduplicates_and_enqueues_independent_final_jobs(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        response = self.client.post("/api/brand-links", headers=self.headers,
            data={**self.data, "urls": url + "\nhttps://youtu.be/dQw4w9WgXcQ\n" + self.data["urls"]})
        self.assertEqual(response.status_code, 202, response.text)
        jobs = response.json()["jobs"]
        self.assertEqual(len(jobs), 2)
        self.assertEqual({job["source_provider"] for job in jobs}, {"youtube", "facebook"})
        self.assertEqual(self.executor.submit.call_count, 2)
        for call in self.executor.submit.call_args_list:
            self.assertIs(call.args[0], studio.run_queued_job)

    def test_cancelled_queued_job_never_extracts_media(self):
        job = self.submit()
        url = f"/api/jobs/{job['id']}/cancel"
        self.assertEqual(self.client.post(url).status_code, 401)
        response = self.client.post(url, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "cancelled")
        with patch.object(link_pipeline, "download_source") as download:
            studio.process_brand_link(job["id"])
        download.assert_not_called()
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_partial_extraction_failure_is_classified_and_cleaned(self):
        job = self.submit()
        core = studio.converter.load()

        def fail(_core, _url, directory, progress, check, _limit, **_kwargs):
            (directory / "source.mp4.part").write_bytes(b"partial media")
            progress(.2, "Downloading source")
            self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}", headers=self.headers).status_code, 409)
            raise core.yt_dlp.utils.DownloadError("This video is only available for registered users.")

        with patch.object(link_pipeline, "download_source", fail):
            studio.process_brand_link(job["id"])
        result = studio.read_job(job["id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["stage"], "failed")
        self.assertEqual(result["error_code"], "facebook_login_required")
        self.assertFalse(result["retryable"])
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertIsNone(result["source"])

    def test_cancellation_during_extraction_cleans_partial_video(self):
        job = self.submit()

        def cancel(_core, _url, directory, progress, check, _limit, **_kwargs):
            (directory / "source.mp4.part").write_bytes(b"partial media")
            response = self.client.post(f"/api/jobs/{job['id']}/cancel", headers=self.headers)
            self.assertTrue(response.json()["cancel_requested"])
            check()

        with patch.object(link_pipeline, "download_source", cancel):
            studio.process_brand_link(job["id"])
        result = studio.read_job(job["id"])
        self.assertEqual((result["status"], result["stage"]), ("cancelled", "cancelled"))
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertFalse((studio.job_dir(job["id"]) / "outputs").exists())

    def test_restart_removes_only_link_workspace_and_partial_export(self):
        job = self.submit()
        workspace = self.scratch / ("link-" + job["id"] + "-private")
        workspace.mkdir()
        (workspace / "source.mp4").write_bytes(b"interrupted source")
        unrelated = self.scratch / "unrelated.mp4"
        unrelated.write_bytes(b"another upload")
        outputs = studio.job_dir(job["id"]) / "outputs"
        outputs.mkdir()
        (outputs / "clip_01.mp4").write_bytes(b"partial export")
        studio.update_job(job["id"], status="downloading", stage="converting", pipeline_workspace=str(workspace), resume_supported=False)
        studio.cleanup_stored_sources()
        result = studio.read_job(job["id"])
        self.assertEqual(result["status"], "interrupted")
        self.assertFalse(workspace.exists())
        self.assertFalse(outputs.exists())
        self.assertEqual(unrelated.read_bytes(), b"another upload")
        self.assertIsNone(result["pipeline_workspace"])

    def test_cancel_at_render_completion_never_exposes_the_finished_file(self):
        job = self.submit()

        def source(_core, _url, directory, _progress, _check, _limit, **_kwargs):
            path = directory / "source.mp4"
            path.write_bytes(b"complete private source")
            return {"path": path, "title": "Cancel at completion", "duration": 4, "provider": "facebook"}

        def render(_source, destination, _logo, **_options):
            destination.write_bytes(b"finished but cancelled export")
            studio.update_job(job["id"], cancel_requested=True)
            return {"captions_added": False}

        with patch.object(link_pipeline, "download_source", source), \
                patch.object(studio, "probe_media", return_value={"duration": 4, "width": 320,
                                                                 "height": 600, "has_audio": True}), \
                patch.object(studio, "brand_full_video", render):
            studio.process_brand_link(job["id"])
        result = self.client.get(f"/api/jobs/{job['id']}", headers=self.headers).json()
        self.assertEqual((result["status"], result["stage"]), ("cancelled", "cancelled"))
        self.assertEqual(result["available_exports"], 0)
        self.assertFalse((studio.job_dir(job["id"]) / "outputs").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_extractor_reuses_shared_validation_and_keeps_sources_private(self):
        core = studio.converter.load()
        folder = self.scratch / "private-source"
        folder.mkdir()
        observed = {}

        class Downloader:
            def __init__(self, options):
                observed.update(options)
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def build_format_selector(self, _spec):
                return lambda context: [dict(context["formats"][0])]
            def process_info(self, info):
                (folder / "source.mp4").write_bytes(b"complete source")
                info["filepath"] = str(folder / "source.mp4")

        metadata = {"title": "Source title", "duration": 10, "url": "https://example.invalid/source.mp4",
                    "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a", "width": 640, "height": 360}
        ids = set(core.jobs)
        with patch.object(core, "fetch_source_info", return_value=(metadata, {})) as fetch, \
                patch.object(core.yt_dlp, "YoutubeDL", Downloader):
            result = link_pipeline.download_source(core, self.data["urls"], folder, Mock(), Mock(), 8192 * 1024 * 1024)
        self.assertEqual(result["path"], folder / "source.mp4")
        self.assertEqual(result["provider"], "facebook")
        self.assertTrue(observed["noplaylist"])
        self.assertEqual(observed["outtmpl"], str(folder / "source.%(ext)s"))
        self.assertEqual(fetch.call_args.args[2:4], ("mp4", 0))
        self.assertEqual(set(core.jobs), ids)

    def test_full_audio_container_cannot_hide_a_truncated_source_video(self):
        job = self.submit()

        def source(_core, _url, directory, _progress, _check, _limit, **_kwargs):
            path = directory / "source.mp4"
            path.write_bytes(b"partial video with full-length audio")
            return {"path": path, "title": "One hour", "duration": 3600,
                    "source_audio_expected": True, "provider": "facebook"}

        with patch.object(link_pipeline, "download_source", source), \
                patch.object(studio, "probe_media", return_value={"duration": 3600,
                                  "video_duration": 15, "has_audio": True}), \
                patch.object(studio, "process_brand_only") as render:
            studio.process_brand_link(job["id"])
        result = studio.read_job(job["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("incomplete", result["note"])
        self.assertIsNone(result["source"])
        self.assertEqual(list(self.scratch.iterdir()), [])
        render.assert_not_called()

    def test_convert_only_supports_long_uploads_and_keeps_branding_optional(self):
        response = self.client.get("/clipconvert/", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('data-format="mp3"', response.text)
        self.assertIn('data-format="mp4"', response.text)
        self.assertNotIn('For videos over 100 MB', response.text)
        self.assertIn('Full recordings up to 3 hours', response.text)
        self.assertIn('id="uploadSizeLimit"', response.text)


if __name__ == "__main__":
    unittest.main()
