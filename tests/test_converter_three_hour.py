import asyncio
from collections import defaultdict
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from clipconvert_core import app as core
from clipconvert_core.audio_planning import plan_audio_source
import processing_capacity
import video_uploads


class ThreeHourConverterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.media, self.staging = self.root/'media', self.root/'staging'
        self.media.mkdir()
        self.staging.mkdir()
        for target, name, value in (
            (core, 'MEDIA', self.media), (core, 'jobs', {}), (core, 'batches', {}),
            (core, 'download_receipts', {}), (core, 'transfer_refs', defaultdict(int)),
            (core, 'completed_transfers', set()), (core, 'active_batch_transfers', {}),
            (core, '_last_saved', {}), (core, 'contact_quota', {}), (core, 'STORE', Mock()),
            (core, 'MIN_FREE_MB', 0), (core, 'active_processes', {}),
            (video_uploads, 'DIRECTORY', self.staging), (video_uploads, 'pending', {}),
            (processing_capacity, '_CAPACITY', processing_capacity.ProcessingCapacity()),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(core.app)
        self.addCleanup(self.client.close)

    def stage(self, name='source.mp4', content=b'fixture'):
        begun = self.client.post('/api/video-uploads', data={'filename': name, 'size': len(content)})
        self.assertEqual(begun.status_code, 201, begun.text)
        upload_id = begun.json()['upload_id']
        part = self.client.put(f'/api/video-uploads/{upload_id}?offset=0', content=content)
        self.assertEqual(part.status_code, 200, part.text)
        return upload_id

    def submit(self, upload_id, fmt='mp4'):
        return self.client.post('/api/upload-complete', data={
            'upload_id': upload_id, 'format': fmt, 'quality': 0, 'rights_confirmed': 'true'})

    def add_source(self, key='a'):
        jid = key * 32
        folder = self.media/jid
        folder.mkdir()
        source = folder/'source.mp4'
        source.write_bytes(b'not-a-real-media-fixture')
        core.jobs[jid] = {'id': jid, 'state': 'queued', 'format': 'mp4', 'quality': 0,
                          'created': time.time(), 'progress': 0}
        return jid, source

    def test_config_matches_writer_and_three_hour_limit_does_not_reduce_studio(self):
        config = self.client.get('/api/config').json()
        self.assertEqual(config['chunk_bytes'], video_uploads.CHUNK_SIZE)
        self.assertEqual(config['max_duration_seconds'], 10800)
        self.assertGreater(config['max_upload_bytes'], config['multipart_upload_bytes'])
        self.assertEqual(core.DURATION_LIMIT['mp4'], 14400)
        self.assertEqual(video_uploads.video_suffix('source.MKV'), '.mkv')
        with self.assertRaises(Exception):
            video_uploads.video_suffix('audio.mp3')  # studio video-only default remains

    def test_chunked_audio_submission_is_idempotent_and_skips_studio(self):
        upload_id = self.stage('audio.wav')
        with patch.object(core, 'run_queued_upload') as worker:
            response = self.submit(upload_id, 'mp3')
            self.assertEqual(response.status_code, 202, response.text)
            again = self.submit(upload_id, 'mp3')
        self.assertEqual(again.json()['id'], response.json()['id'])
        self.assertEqual(len(core.jobs), 1)
        self.assertNotIn(upload_id, video_uploads.pending)
        jid = response.json()['id']
        self.assertEqual((self.media/jid/'source.wav').read_bytes(), b'fixture')
        self.assertEqual(response.json()['format'], 'mp3')
        self.assertEqual(self.submit(upload_id, 'mp4').status_code, 409)

    def test_partial_source_cannot_complete_and_permission_is_required(self):
        begun = self.client.post('/api/video-uploads', data={'filename':'source.mp4','size':7})
        upload_id = begun.json()['upload_id']
        self.assertEqual(self.submit(upload_id).status_code, 409)
        response = self.client.post('/api/upload-complete', data={'upload_id':upload_id,'format':'mp4'})
        self.assertEqual(response.status_code, 400)
        self.assertIn(upload_id, video_uploads.pending)
        self.assertFalse(core.jobs)

    def test_upload_admission_reserves_the_same_headroom_as_chunk_writes(self):
        size = 1024*1024
        reserve = video_uploads.UPLOAD_RESERVE_BYTES
        with patch.object(video_uploads.shutil,'disk_usage',return_value=SimpleNamespace(free=size+reserve-1)):
            rejected = self.client.post('/api/video-uploads',data={'filename':'large.mp4','size':size})
        self.assertEqual(rejected.status_code,507)
        self.assertFalse(video_uploads.pending,'reject before accepting an upload that cannot finish')
        self.assertEqual(list(self.staging.iterdir()),[])
        with patch.object(video_uploads.shutil,'disk_usage',return_value=SimpleNamespace(free=size+reserve)):
            accepted = self.client.post('/api/video-uploads',data={'filename':'fits.mp4','size':size})
            self.assertEqual(accepted.status_code,201,accepted.text)
            second = self.client.post('/api/video-uploads',data={'filename':'second.mp4','size':size})
            self.assertEqual(second.status_code,507,'unfinished declared uploads also reserve their remaining bytes')

    def test_busy_chunk_preserves_offset_and_refreshes_lease_completed_heartbeat_is_allowed(self):
        begun = self.client.post('/api/video-uploads', data={'filename':'source.mp4','size':7})
        upload_id = begun.json()['upload_id']
        video_uploads.pending[upload_id].last_activity = 0
        with processing_capacity.processing_slot('studio:active'):
            busy = self.client.put(f'/api/video-uploads/{upload_id}?offset=0', content=b'fixture')
        self.assertEqual(busy.status_code, 429, busy.text)
        self.assertEqual(video_uploads.pending[upload_id].offset, 0)
        self.assertGreater(video_uploads.pending[upload_id].last_activity, 0)
        self.assertEqual(video_uploads.pending[upload_id].path.stat().st_size, 0)
        self.assertEqual(self.client.put(f'/api/video-uploads/{upload_id}?offset=0', content=b'fixture').status_code, 200)
        with processing_capacity.processing_slot('studio:active'):
            heartbeat = self.client.put(f'/api/video-uploads/{upload_id}?offset=7', content=b'')
        self.assertEqual(heartbeat.json(), {'offset':7})

    def test_final_admission_failure_preserves_staged_id_and_bytes(self):
        upload_id = self.stage()
        staged = video_uploads.pending[upload_id].path
        for error, status in ((processing_capacity.CapacityBusy('Busy'),429),
                              (processing_capacity.InsufficientInputSpace('Full'),507)):
            with patch.object(core, 'input_allocation', side_effect=error):
                response = self.submit(upload_id)
            self.assertEqual(response.status_code, status, response.text)
            self.assertIn(upload_id, video_uploads.pending)
            self.assertEqual(staged.read_bytes(), b'fixture')
            self.assertFalse(core.jobs)
        with patch.object(core, 'run_queued_upload'):
            self.assertEqual(self.submit(upload_id).status_code, 202)

    def test_three_hour_uploads_allow_codec_padding_but_reject_longer_media_before_encode(self):
        for index, (fmt, duration, accepted) in enumerate((
            ('mp4',10800,True), ('mp3',10800.128,True), ('mp4',10803,False), ('mp3',14400,False))):
            jid, source = self.add_source(str(index))
            metadata = {'format':{'duration':str(duration)}, 'streams':[
                {'codec_type':'video','codec_name':'h264'}, {'codec_type':'audio','codec_name':'aac'}]}
            def encoded(command, output, *args, **kwargs):
                output.write_bytes(b'x'*2048)
            with patch.object(core.subprocess, 'run', return_value=SimpleNamespace(returncode=0,stdout=json.dumps(metadata))), \
                    patch.object(core, 'run_conversion_ffmpeg', side_effect=encoded) as encoder, \
                    patch.object(core, 'verify_complete_media') as complete, \
                    patch.object(core, 'mp4_audio_info', return_value={'codec_name':'aac','channels':2}), \
                    patch.object(core, 'ensure_mp4_audio', return_value={}), \
                    patch.object(core, 'quality_label', return_value='fixture'):
                core.convert_upload(jid, '.mp4', 'Three hour boundary', fmt, 0)
            self.assertEqual(core.jobs[jid]['state'], 'ready' if accepted else 'error', core.jobs[jid])
            self.assertEqual(encoder.called, accepted)
            self.assertEqual(complete.called, accepted)
            if not accepted:self.assertIn('3 hours',core.jobs[jid]['error'])

    def test_link_three_hour_boundary_is_checked_before_source_download(self):
        for index, fmt in enumerate(('mp3','mp4')):
            jid, _ = self.add_source(str(index))
            with patch.object(core, 'fetch_source_info', return_value=({'duration':10803},{})), \
                    patch.object(core, 'pause_if_low_capacity'), patch.object(core.yt_dlp,'YoutubeDL') as downloader:
                core.convert(jid,'https://www.youtube.com/watch?v=abcdefghijk',fmt,0)
            self.assertEqual(core.jobs[jid]['state'], 'error')
            self.assertIn('3 hours',core.jobs[jid]['error'])
            downloader.assert_not_called()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_silent_uploaded_mp4_remains_valid(self):
        jid, source = self.add_source()
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=96x64:r=2:d=3',
                        '-c:v','libx264','-threads','1','-an',str(source)],capture_output=True,check=True,timeout=20)
        core.convert_upload(jid,'.mp4','Silent source','mp4',0)
        self.assertEqual(core.jobs[jid]['state'],'ready',core.jobs[jid])
        core.verify_complete_media(Path(core.jobs[jid]['file']),3,video=True,audio=False)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_original_silent_tail_is_preserved_and_mp3_keeps_its_actual_audio_length(self):
        for key, fmt in (('a','mp4'),('b','mp3')):
            jid, source = self.add_source(key)
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=96x64:r=2:d=5',
                            '-f','lavfi','-i','sine=frequency=660:duration=2',
                            '-c:v','libx264','-threads','1','-c:a','aac',str(source)],
                           capture_output=True,check=True,timeout=20)
            core.convert_upload(jid,'.mp4','Original silent tail',fmt,0)
            self.assertEqual(core.jobs[jid]['state'],'ready',core.jobs[jid])
            output = Path(core.jobs[jid]['file'])
            core.verify_complete_media(output,5 if fmt=='mp4' else 2,video=fmt=='mp4',audio=True,
                                       expected_audio_end=2)
            self.assertEqual(core.jobs[jid]['duration'],5 if fmt=='mp4' else 2)

    def test_three_hour_mp3_plan_prefers_audio_and_allows_bounded_larger_video_fallback(self):
        gib = 1024**3
        combined = {'url':'https://example.com/v','format_id':'video','ext':'mp4','vcodec':'h264',
                    'acodec':'aac','filesize':5*gib,'height':1080}
        audio = {'url':'https://example.com/a','format_id':'audio','ext':'m4a','vcodec':'none',
                 'acodec':'aac','filesize':200*1024**2}
        with patch('clipconvert_core.audio_planning.shutil.disk_usage', return_value=SimpleNamespace(free=12*gib)):
            preferred = plan_audio_source({'duration':10800,'formats':[combined,audio]},self.media,8*gib,4*gib)
            fallback = plan_audio_source({'duration':10800,'formats':[combined]},self.media,8*gib,4*gib)
        self.assertEqual(preferred.formats,(audio,))
        self.assertEqual(fallback.formats,(combined,))
        self.assertGreater(fallback.source_limit,4*gib)
        self.assertLess(fallback.output_bytes,500*1024**2)
        with patch('clipconvert_core.audio_planning.shutil.disk_usage', return_value=SimpleNamespace(free=6*gib)):
            with self.assertRaisesRegex(ValueError,'processing space'):
                plan_audio_source({'duration':10800,'formats':[combined]},self.media,8*gib,4*gib)
        self.assertGreater(core.conversion_timeout(10800),900)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_real_local_source_download_is_extracted_to_complete_mp3(self):
        # Exercise yt-dlp's selected-format path and the actual registered
        # FFmpeg extraction without requiring a public provider or login.
        fixture = self.root/'fixture.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=s=96x64:r=2:d=4',
                        '-f','lavfi','-i','sine=frequency=660:duration=4','-c:v','libx264','-threads','1',
                        '-c:a','aac','-t','4',str(fixture)],capture_output=True,check=True,timeout=20)
        class QuietHandler(SimpleHTTPRequestHandler):
            def log_message(self, *args):pass
        server = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietHandler,directory=str(self.root)))
        worker = threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        direct = f'http://127.0.0.1:{server.server_port}/fixture.mp4'
        stream = {'url':direct,'format_id':'combined','ext':'mp4','vcodec':'h264','acodec':'aac',
                  'height':64,'width':96,'filesize':fixture.stat().st_size,'protocol':'http'}
        info = {'id':'localfixture','title':'Local synthetic media','duration':4,'extractor':'generic',
                'extractor_key':'Generic','formats':[stream],**stream}
        jid, unused = self.add_source()
        unused.unlink()
        core.jobs[jid]['format'] = 'mp3'
        with patch.object(core,'fetch_source_info',return_value=(info,{})):
            core.convert(jid,'https://www.youtube.com/watch?v=abcdefghijk','mp3',128)
        self.assertEqual(core.jobs[jid]['state'],'ready',core.jobs[jid])
        output = Path(core.jobs[jid]['file'])
        self.assertEqual(output.suffix,'.mp3')
        core.verify_complete_media(output,4,video=False,audio=True)
        self.assertEqual(list(output.parent.iterdir()),[output])
        self.assertFalse(core.active_processes)

    def test_cancelled_file_copy_is_joined_before_caller_can_clean_storage(self):
        async def exercise():
            entered, release, finished = threading.Event(), threading.Event(), threading.Event()
            def copy():
                entered.set()
                release.wait(3)
                finished.set()
            task = asyncio.create_task(video_uploads.finish_file_operation(copy))
            while not entered.is_set():await asyncio.sleep(.005)
            task.cancel()
            await asyncio.sleep(.01)
            self.assertFalse(task.done(), 'cancellation cannot abandon the writer')
            release.set()
            with self.assertRaises(asyncio.CancelledError):await task
            self.assertTrue(finished.is_set())
        asyncio.run(exercise())


if __name__ == '__main__':
    unittest.main()
