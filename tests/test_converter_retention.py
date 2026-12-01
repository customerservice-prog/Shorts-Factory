import tempfile
import asyncio
import json
import os
import threading
import time
import unittest
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from clipconvert_core import app as core
import processing_capacity


class ConverterRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.media = Path(self.temp.name)
        self.now = time.time()
        self.store = Mock()
        for name, value in (("MEDIA", self.media), ("jobs", {}), ("batches", {}),
                            ("download_receipts", {}), ("transfer_refs", defaultdict(int)),
                            ("completed_transfers", set()), ("active_batch_transfers", {}),
                            ("_last_saved", {}), ("contact_quota", {}), ("STORE", self.store),
                            ("TTL", 3600), ("MIN_FREE_MB", 0)):
            patcher = patch.object(core, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add_job(self, key, state="ready", batch_id=None, age=7200):
        jid = key * 32
        folder = self.media / jid
        folder.mkdir()
        path = folder / "converted.mp4"
        path.write_bytes(b"complete media fixture")
        job = {"id": jid, "state": state, "ended": self.now-age, "created": self.now-age,
               "file": str(path), "title": "Fixture", "format": "mp4", "quality": 0,
               "video_id": "https://www.facebook.com/watch/?v=123456789012345"}
        if batch_id:
            job["batch_id"] = batch_id
        core.jobs[jid] = job
        return jid, path

    def test_unsaved_ready_media_and_batch_survive_expiry_but_old_residue_is_removed(self):
        batch_id = "b" * 32
        jid, media = self.add_job("a", batch_id=batch_id)
        saved_id, saved = self.add_job("c", "downloaded", batch_id=batch_id)
        failed_id, residue = self.add_job("d", "error")
        standalone_id, standalone = self.add_job("e")
        core.batches[batch_id] = {"id": batch_id, "state": "complete", "ended": self.now-7200,
                                  "job_ids": [jid, saved_id]}
        with patch.object(core.time, "time", return_value=self.now):
            core.cleanup()
        self.assertTrue(media.is_file())
        self.assertTrue(standalone.is_file())
        self.assertIn(jid, core.jobs)
        self.assertIn(standalone_id, core.jobs)
        self.assertIn(batch_id, core.batches)
        self.assertIn(saved_id, core.jobs, "retain sibling metadata while its batch still has an unsaved video")
        self.assertFalse(residue.exists())
        self.assertNotIn(failed_id, core.jobs, "a ready standalone video must not prevent unrelated residue cleanup")

    def test_missing_ready_file_becomes_retryable_and_metadata_expires_later(self):
        jid, media = self.add_job("a")
        media.unlink()
        with patch.object(core.time, "time", return_value=self.now):
            core.cleanup()
        self.assertEqual(core.jobs[jid]["state"], "error")
        self.assertTrue(core.jobs[jid]["retryable"])
        with patch.object(core.time, "time", return_value=self.now+3601):
            core.cleanup()
        self.assertNotIn(jid, core.jobs)
        self.assertFalse(media.parent.exists())

    def test_confirmed_save_deletes_media_and_all_saved_batch_can_expire(self):
        bid = "b" * 32
        jid, path = self.add_job("a", batch_id=bid)
        core.batches[bid] = {"id": bid, "state": "complete", "ended": self.now-7200,
                             "job_ids": [jid], "format": "mp4", "quality": 0}
        token = core.create_download_receipt([jid], "/api/download/"+jid)
        with self.assertRaises(HTTPException) as pending:
            core.confirm_download_saved(core.DownloadConfirmation(token=token))
        self.assertEqual(pending.exception.status_code, 409)
        self.assertTrue(path.exists())
        content = path.read_bytes()
        with TestClient(core.app, raise_server_exceptions=True) as client:
            response = client.get("/api/download/"+jid, params={"receipt": token})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.content, content)
            self.assertTrue(path.exists(), "sending bytes does not prove a successful save")
            result = core.confirm_download_saved(core.DownloadConfirmation(token=token, bytes=len(content)))
        self.assertTrue(result["deleted"])
        self.assertFalse(path.exists())
        self.assertEqual(core.jobs[jid]["state"], "downloaded")
        with patch.object(core.time, "time", return_value=self.now+7200):
            core.cleanup()
        self.assertNotIn(jid, core.jobs)
        self.assertNotIn(bid, core.batches)

    def test_active_transfer_and_unsaved_media_outlive_receipt_expiry(self):
        jid, path = self.add_job("a")
        core.transfer_refs[jid] = 1
        core.download_receipts["old"] = {"created": self.now-90000, "status": "pending"}
        core.download_receipts["transport_only"] = {"created": self.now-90000, "status": "complete"}
        core.download_receipts["active"] = {"created": self.now-90000, "status": "streaming"}
        with patch.object(core.time, "time", return_value=self.now):
            core.cleanup()
        self.assertTrue(path.exists())
        self.assertIn(jid, core.jobs)
        self.assertNotIn("old", core.download_receipts)
        self.assertNotIn("transport_only", core.download_receipts)
        self.assertIn("active", core.download_receipts)

    def test_raw_file_ranges_require_complete_coverage_and_explicit_saved_confirmation(self):
        jid, path = self.add_job('a')
        original = path.read_bytes()
        client = TestClient(core.app)
        prepared = client.post('/api/downloads/prepare', json={'url':'/api/download/'+jid}).json()
        self.assertEqual(prepared['bytes'], len(original))
        self.assertTrue(prepared['range_supported'])
        self.assertEqual(prepared['chunk_bytes'], 16*1024*1024)
        first = client.get(prepared['download_url'], headers={'Range':'bytes=0-6'})
        self.assertEqual(first.status_code, 206)
        self.assertEqual(first.content, original[:7])
        self.assertEqual(first.headers['content-range'],f'bytes 0-6/{len(original)}')
        self.assertEqual(first.headers['content-length'],'7')
        confirm = {'token':prepared['token'], 'bytes':len(original)}
        self.assertEqual(client.post(prepared['confirm_url'],json=confirm).status_code,409)
        self.assertTrue(path.exists())
        # Restoring persisted metadata retains the successfully served prefix.
        core.download_receipts = json.loads(json.dumps(core.download_receipts))
        rest = client.get(prepared['download_url'],headers={'Range':f'bytes=7-{len(original)-1}'})
        self.assertEqual(rest.status_code,206)
        self.assertEqual(first.content+rest.content,original)
        self.assertTrue(path.exists(),'range completion alone cannot prove a local save')
        self.assertEqual(client.post(prepared['confirm_url'],json=confirm).status_code,200)
        self.assertFalse(path.exists())

    def test_retried_or_out_of_order_ranges_cannot_double_count_or_hide_holes(self):
        jid, path = self.add_job('a')
        size = path.stat().st_size
        client = TestClient(core.app)
        prepared = client.post('/api/downloads/prepare',json={'url':'/api/download/'+jid}).json()
        for span in ('0-3','0-3',f'8-{size-1}'):
            self.assertEqual(client.get(prepared['download_url'],headers={'Range':'bytes='+span}).status_code,206)
        self.assertEqual(client.post(prepared['confirm_url'],json={'token':prepared['token'],'bytes':size}).status_code,409)
        self.assertTrue(path.exists())
        self.assertEqual(client.get(prepared['download_url'],headers={'Range':'bytes=4-7'}).status_code,206)
        record = core.download_receipts[core.receipt_key(prepared['token'])]
        self.assertEqual(record['spans'],[[0,size-1]])
        self.assertEqual(record['bytes'],size)
        self.assertEqual(record['status'],'complete')

    def test_replaced_media_cannot_resume_or_confirm_an_old_range_receipt(self):
        jid, path = self.add_job('a')
        client = TestClient(core.app)
        prepared = client.post('/api/downloads/prepare',json={'url':'/api/download/'+jid}).json()
        self.assertEqual(client.get(prepared['download_url']).status_code,200)
        before = path.stat()
        os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns+1000000))
        self.assertEqual(client.get(prepared['download_url'],headers={'Range':'bytes=0-3'}).status_code,409)
        self.assertEqual(client.post(prepared['confirm_url'],json={'token':prepared['token'],'bytes':before.st_size}).status_code,409)
        self.assertTrue(path.exists())

    def test_range_receipt_cannot_mix_different_conversion_generations(self):
        jid, path = self.add_job('a')
        client = TestClient(core.app)
        prepared = client.post('/api/downloads/prepare',json={'url':'/api/download/'+jid}).json()
        self.assertEqual(client.get(prepared['download_url'],headers={'Range':'bytes=0-6'}).status_code,206)
        core.jobs[jid]['media_generation']='a-new-generation'
        self.assertEqual(client.get(prepared['download_url'],headers={'Range':'bytes=7-'}).status_code,409)
        self.assertEqual(client.post(prepared['confirm_url'],json={'token':prepared['token'],'bytes':path.stat().st_size}).status_code,409)
        self.assertTrue(path.exists())
        self.assertEqual(core.download_receipts[core.receipt_key(prepared['token'])]['status'],'pending')

    def test_disconnected_range_does_not_certify_bytes_or_hold_active_readers(self):
        jid, path = self.add_job('a')
        token = core.create_download_receipt([jid],'/api/download/'+jid)
        response = core.stream_file_after_download(path,'fixture.mp4','video/mp4',jid,
                                                   receipt=token,range_header='bytes=0-6')
        async def disconnected_send(message):
            if message['type']=='http.response.body':raise OSError('simulated broken connection')
        async def receive():
            return {'type':'http.disconnect'}
        async def transfer():
            await response({'type':'http','method':'GET','headers':[],
                            'asgi':{'spec_version':'2.4'}},receive,disconnected_send)
        with self.assertRaises(Exception):asyncio.run(transfer())
        record = core.download_receipts[core.receipt_key(token)]
        self.assertEqual(record['status'],'pending')
        self.assertEqual(record['spans'],[])
        self.assertFalse(core.transfer_refs)
        self.assertTrue(path.exists())

    def test_invalid_ranges_are_rejected_and_zip_keeps_full_stream_semantics(self):
        jid, path = self.add_job('a')
        client = TestClient(core.app)
        prepared = client.post('/api/downloads/prepare',json={'url':'/api/download/'+jid}).json()
        for value in ('bytes=999-1000','bytes=9-2','bytes=-0','bytes=0-1,3-4','garbage'):
            result=client.get(prepared['download_url'],headers={'Range':value})
            self.assertEqual(result.status_code,416,result.text)
        self.assertFalse(core.transfer_refs)
        zipped = client.post('/api/downloads/prepare',json={'url':'/api/download/'+jid+'/folder'}).json()
        self.assertFalse(zipped['range_supported'])
        self.assertIsNone(zipped['bytes'])
        response = client.get(zipped['download_url'],headers={'Range':'bytes=0-6'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['content-type'],'application/zip')
        self.assertTrue(response.content.startswith(b'PK'))
        self.assertTrue(path.exists())

    def test_confirmed_batch_deletion_resumes_after_process_stops_midway(self):
        first, first_path = self.add_job("a")
        second, second_path = self.add_job("b")
        token = core.create_download_receipt([first, second], "fixture-batch")
        key = core.receipt_key(token)
        core.download_receipts[key].update(status="complete", bytes=100)

        def stopped_after_delete(ids, completed):
            shutil.rmtree(self.media / ids[0])
            raise RuntimeError("simulated stop during confirmed cleanup")

        with patch.object(core, "finish_downloads", stopped_after_delete), \
                self.assertRaisesRegex(RuntimeError, "simulated stop"):
            core.confirm_download_saved(core.DownloadConfirmation(token=token, bytes=100))
        self.assertFalse(first_path.exists())
        self.assertTrue(second_path.exists())
        self.assertTrue(core.download_receipts[key]["cleanup_authorized"])
        core.cleanup()
        self.assertFalse(second_path.exists())
        self.assertEqual(core.jobs[first]["state"], "downloaded")
        self.assertEqual(core.jobs[second]["state"], "downloaded")
        self.assertEqual(core.download_receipts[key]["status"], "confirmed")

    def test_recovered_confirmation_never_deletes_a_newer_generation(self):
        jid, path = self.add_job("a")
        token = core.create_download_receipt([jid], "fixture-single")
        record = core.download_receipts[core.receipt_key(token)]
        record.update(status="complete", bytes=100, cleanup_authorized=True)
        core.jobs[jid]["media_generation"] = "a-newer-conversion"
        core.cleanup()
        self.assertTrue(path.exists())
        self.assertEqual(core.jobs[jid]["state"], "ready")
        self.assertEqual(record["status"], "superseded")
        self.assertFalse(record.get("cleanup_authorized"))

    def test_converter_workers_share_the_studio_slot_and_cancel_while_waiting(self):
        jid, path = self.add_job("a", state="queued")
        scheduler = processing_capacity.ProcessingCapacity()
        entered = threading.Event()
        with patch.object(processing_capacity, "_CAPACITY", scheduler), \
                patch.object(core, "convert", side_effect=lambda *args: entered.set()) as conversion:
            with processing_capacity.processing_slot("studio:render", kind="studio"):
                thread = threading.Thread(target=core.run_queued_conversion,
                                          args=(jid, core.jobs[jid]["video_id"], "mp4", 0))
                thread.start()
                deadline = time.monotonic()+3
                while not scheduler.status()["waiting_count"] and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(scheduler.status()["waiting_count"], 1)
                self.assertFalse(entered.is_set())
                core.stop_job(jid)
                thread.join(1)
                self.assertFalse(thread.is_alive(), "queued conversion should cancel before current render finishes")
                self.assertEqual(scheduler.status()["waiting_count"], 0)
                conversion.assert_not_called()
        self.assertEqual(core.jobs[jid]["state"], "cancelled")
        self.assertFalse(path.parent.exists())

    def test_http_upload_cannot_consume_space_owned_by_active_studio_render(self):
        scheduler = processing_capacity.ProcessingCapacity()
        with patch.object(processing_capacity, "_CAPACITY", scheduler), \
                processing_capacity.processing_slot("studio:active", kind="studio"):
            response = TestClient(core.app).post("/api/upload",
                data={"format":"mp4", "rights_confirmed":"true"},
                files={"file":("incoming.mp4", b"fixture"*1024, "video/mp4")})
        self.assertEqual(response.status_code, 429, response.text)
        self.assertEqual(response.headers["retry-after"], "3")
        self.assertEqual(core.jobs, {})
        self.assertEqual(list(self.media.iterdir()), [])

    def upload_fixture(self):
        jid, previous = self.add_job("a", state="queued")
        previous.unlink()
        source = previous.parent / "source.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=12",
                        "-f", "lavfi", "-i", "sine=frequency=660:duration=12",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-threads", "1",
                        "-c:a", "aac", "-t", "12", str(source)],
                       check=True, capture_output=True, timeout=45)
        self.assertGreater(source.stat().st_size, 2*1024*1024)
        return jid, source

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_bounded_upload_rejects_size_truncation_without_touching_ready_sibling(self):
        jid, source = self.upload_fixture()
        other, ready = self.add_job("b")
        with patch.object(core.shutil, "disk_usage", return_value=SimpleNamespace(free=1024*1024)):
            core.convert_upload(jid, ".mp4", "Synthetic capacity fixture", "mp4", 0)
        self.assertEqual(core.jobs[jid]["state"], "error")
        self.assertIn("storage", core.jobs[jid]["error"])
        self.assertFalse(source.parent.exists(), "a truncated export must not be offered as ready")
        self.assertTrue(ready.exists())
        self.assertEqual(core.jobs[other]["state"], "ready")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_bounded_upload_preserves_full_duration_and_sound_when_space_fits(self):
        jid, source = self.upload_fixture()
        with patch.object(core.shutil, "disk_usage", return_value=SimpleNamespace(free=64*1024*1024)):
            core.convert_upload(jid, ".mp4", "Synthetic capacity fixture", "mp4", 0)
        self.assertEqual(core.jobs[jid]["state"], "ready", core.jobs[jid])
        output = Path(core.jobs[jid]["file"])
        core.verify_complete_media(output, 12, video=True, audio=True)
        self.assertFalse(source.exists())
        self.assertTrue(output.exists())


if __name__ == "__main__":
    unittest.main()
