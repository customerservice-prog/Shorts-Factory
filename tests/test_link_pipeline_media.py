"""Real-media checks for automatic URL conversion -> full-video branding.

Only external source retrieval is replaced with a deterministic local fixture.
The fixture is converted to MP4 by real FFmpeg, and the production pipeline,
branding encoder, probing, API polling and confirmed-save cleanup all run.
"""
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import app as studio
from brand_only import probe_media


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),
                     'FFmpeg and FFprobe required for automatic-pipeline verification')
class AutomaticLinkMediaTests(unittest.TestCase):
    def setUp(self):
        # Each independent test server begins outside the shutdown lifecycle.
        shutdown = patch.object(studio, 'SHUTTING_DOWN', threading.Event())
        shutdown.start()
        self.addCleanup(shutdown.stop)
        self.temp = tempfile.TemporaryDirectory(dir='/workspace' if Path('/workspace').is_dir() else None)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / 'studio'
        self.scratch = self.root / 'temporary-inputs'
        self.base.mkdir()
        self.scratch.mkdir()
        self.original = self.root / 'original.mkv'
        self.fixture_duration = 4.0
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', 'color=c=blue:s=320x600:r=15:d=4',
            '-f', 'lavfi', '-i', 'sine=frequency=660:duration=4',
            '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p',
            '-c:a', 'pcm_s16le', '-shortest', str(self.original),
        ], check=True, capture_output=True, timeout=30)
        self.logo = self.root / 'channel.png'
        logo = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
        ImageDraw.Draw(logo).rectangle((1, 1, 199, 99), fill=(245, 25, 35, 255))
        logo.save(self.logo)
        for owner, name, value in (
            (studio, 'BASE', self.base),
            (studio, 'PASSWORD', 'automatic-pipeline-test'),
            (studio, 'HOSTED', True),
            (studio, 'UPLOAD_DIR', self.scratch),
            (studio.video_uploads, 'DIRECTORY', self.scratch),
            (studio, 'brand_path', lambda _brand_id: self.logo),
            (studio, 'list_brands', lambda: [{'id': 'bajo-mundo', 'name': 'Synthetic channel'}]),
        ):
            patcher = patch.object(owner, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.executor = ThreadPoolExecutor(max_workers=1)
        patcher = patch.object(studio, 'EXECUTOR', self.executor)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.executor.shutdown, wait=True)
        self.headers = {'X-Access-Key': 'automatic-pipeline-test'}
        self.client = TestClient(studio.app)
        self.addCleanup(self.client.close)
        self.converted_paths = []
        self.progress = []
        self.url = 'https://www.facebook.com/watch/?v=123456789012345'
        self.data = {
            'urls': self.url, 'brand_id': 'bajo-mundo',
            'rights_acknowledged': 'true', 'rights': 'owned',
            'audio_rights': 'owned', 'originality': 'original',
            'performance_permission': 'written', 'subtitle_mode': 'none',
            'logo_position': 'top_right', 'logo_size': '30',
            'logo_opacity': '100', 'keep_existing_text': 'true',
        }

    def converted_fixture(self, core, url, directory, progress, check_cancelled, max_bytes, **_kwargs):
        self.assertEqual(url, self.url)
        check_cancelled()
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / 'converted.mp4'
        progress(0.05, 'Retrieving synthetic source')
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-i', str(self.original), '-c:v', 'copy', '-c:a', 'aac',
            '-movflags', '+faststart', str(destination),
        ], check=True, capture_output=True, timeout=30)
        self.assertLess(destination.stat().st_size, max_bytes)
        check_cancelled()
        progress(1.0, 'MP4 conversion complete')
        self.converted_paths.append(destination)
        return {'path': destination, 'title': 'Synthetic pipeline video',
                'duration': self.fixture_duration, 'provider': 'facebook', 'source_audio_expected': True}

    def enqueue(self):
        response = self.client.post('/api/brand-links', data=self.data, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        jobs = response.json()['jobs']
        self.assertEqual(len(jobs), 1)
        return jobs[0]['id']

    def wait_finished(self, job_id):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            response = self.client.get('/api/jobs/' + job_id, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            job = response.json()
            self.progress.append((job.get('stage'), job.get('progress')))
            if job['status'] in ('completed', 'failed', 'cancelled', 'interrupted'):
                # The worker's finally block releases its private workspace.
                # Drain that same single-worker executor before checking disk.
                self.executor.submit(lambda: None).result(timeout=15)
                return self.client.get('/api/jobs/' + job_id, headers=self.headers).json()
            time.sleep(0.05)
        self.fail('Automatic pipeline did not reach a terminal state: ' + json.dumps(job))

    def pixel(self, path):
        result = subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-ss', '0.5',
            '-i', str(path), '-vf', 'crop=2:2:270:30,format=rgb24',
            '-frames:v', '1', '-f', 'rawvideo', 'pipe:1',
        ], check=True, capture_output=True, timeout=25)
        return tuple(result.stdout[:3])

    def assert_source_released(self, job_id):
        self.assertIsNone(studio.read_job(job_id).get('source'))
        self.assertFalse(list(self.scratch.rglob('*')), 'No intermediate download or source copy should remain')
        self.assertTrue(self.original.exists(), 'The fixture represents the untouched remote original')

    def assert_source_retained_for_review(self, job_id):
        source = studio.durable_source(studio.read_job(job_id))
        self.assertIsNotNone(source, 'A private working source enables edits until the final save')
        self.assertTrue(source.exists())
        self.assertEqual(source.parent, studio.job_dir(job_id) / '.work')
        self.assertFalse(list(self.scratch.rglob('*')), 'Loose ephemeral download files must not accumulate')

    def test_conversion_branded_video_and_confirmed_save_cleanup(self):
        import link_pipeline
        core = studio.converter.load()
        before_core_ids = set(core.jobs)
        with patch.object(link_pipeline, 'download_source', self.converted_fixture):
            job_id = self.enqueue()
            result = self.wait_finished(job_id)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(result['stage'], 'completed')
        self.assertEqual(result['source_type'], 'link')
        self.assertEqual(result['available_exports'], 1)
        self.assertEqual(set(core.jobs), before_core_ids, 'The automatic pipeline must not create manual converter jobs')
        self.assertEqual(len(self.converted_paths), 1)
        self.assert_source_retained_for_review(job_id)
        self.assertNotIn('source', result)
        clip = result['clips'][0]
        self.assertTrue(clip['technical']['verified'])
        self.assertTrue(clip['technical']['logo_added'])
        output = studio.job_dir(job_id) / 'outputs' / clip['file']
        before, after = probe_media(self.original), probe_media(output)
        self.assertEqual((after['width'], after['height']), (320, 600))
        self.assertEqual(after['video_codec'], 'h264')
        self.assertEqual(after['audio_codec'], 'aac')
        self.assertTrue(after['has_audio'])
        self.assertAlmostEqual(before['duration'], after['duration'], delta=0.4)
        initial_pixel, branded_pixel = self.pixel(self.original), self.pixel(output)
        self.assertGreater(branded_pixel[0], initial_pixel[0] + 80,
                           'The finished video must visibly contain the channel logo')
        receipt_response = self.client.post('/api/jobs/' + job_id + '/downloads',
            json={'filename': clip['file']}, headers=self.headers)
        self.assertEqual(receipt_response.status_code, 201, receipt_response.text)
        receipt = receipt_response.json()
        download = self.client.get(receipt['download_url'], headers=self.headers)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, output.read_bytes())
        self.assertTrue(output.exists(), 'Transport completion alone must preserve the final export')
        saved = self.client.post(receipt['confirm_url'], json={}, headers=self.headers)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(output.exists(), 'A confirmed saved export must be removed from the server')
        self.assertEqual(saved.json()['job']['available_exports'], 0)
        self.assert_source_released(job_id)

    def test_render_failure_cleans_intermediates_and_keeps_source_url_for_retry(self):
        import link_pipeline

        def failed_encoder(source, destination, *args, **kwargs):
            destination = Path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b'incomplete encoder output')
            raise RuntimeError('Synthetic encoder failure')

        with patch.object(link_pipeline, 'download_source', self.converted_fixture), \
                patch.object(studio, 'brand_full_video', failed_encoder):
            job_id = self.enqueue()
            result = self.wait_finished(job_id)
        self.assertEqual(result['status'], 'failed', result)
        self.assertEqual(result['stage'], 'failed')
        self.assertEqual(result['available_exports'], 0)
        self.assertIn('Synthetic encoder failure', result['note'])
        self.assertEqual(studio.read_job(job_id)['source_url'], self.url)
        self.assert_source_released(job_id)
        self.assertFalse((studio.job_dir(job_id) / 'outputs').exists())
        # Retrying the same source can create a fresh, usable final export.
        with patch.object(link_pipeline, 'download_source', self.converted_fixture):
            retry_id = self.enqueue()
            retried = self.wait_finished(retry_id)
        self.assertNotEqual(retry_id, job_id)
        self.assertEqual(retried['status'], 'completed', retried)
        self.assert_source_retained_for_review(retry_id)

    def test_one_hour_pipeline_preserves_end_marker_audio_and_full_duration(self):
        import array
        import link_pipeline
        self.fixture_duration = 3600.0
        self.data.update({
            'auto_cleanup': 'false', 'cleanup_authorized': 'true', 'cleanup_mode': 'deep',
            'cleanup_regions': json.dumps([{'x': 6.25, 'y': 62.5, 'w': 15, 'h': 100 * 20 / 96,
                                            'start': 3598, 'end': 3600}]),
        })
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', 'color=c=blue:s=160x96:r=2:d=3600',
            '-f', 'lavfi', '-i', 'sine=frequency=660:sample_rate=8000:duration=3600',
            # Draw the old graphic after the end marker. It starts before the
            # repair window, proving both inactive preservation and late repair.
            '-vf', "drawbox=color=yellow:t=fill:enable='gte(t,3598)',"
                   "drawbox=x=10:y=60:w=24:h=20:color=white:t=fill:enable='gte(t,3596)'",
            '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', '-g', '4',
            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '16k',
            '-shortest', str(self.original),
        ], check=True, capture_output=True, timeout=60)
        with patch.object(link_pipeline, 'download_source', self.converted_fixture):
            job_id = self.enqueue()
            result = self.wait_finished(job_id)
        self.assertEqual(result['status'], 'completed', result)
        clip = result['clips'][0]
        output = studio.job_dir(job_id) / 'outputs' / clip['file']
        source, final = probe_media(self.original), probe_media(output)
        self.assertAlmostEqual(final['duration'], 3600, delta=0.6)
        self.assertAlmostEqual(source['duration'], final['duration'], delta=0.6)
        self.assertTrue(final['has_audio'])
        self.assertTrue(clip['technical']['full_length'])
        self.assertTrue(clip['technical']['logo_added'])
        self.assertEqual(clip['technical']['cleanup_region_count'], 1)
        self.assertEqual(clip['technical']['cleanup_mode'], 'deep')
        self.assertEqual((final['width'], final['height']), (160, 96))
        self.assert_source_retained_for_review(job_id)

        def pixel_at(path, timestamp, x=50, y=70):
            frame = subprocess.run([
                'ffmpeg', '-hide_banner', '-loglevel', 'error', '-ss', str(timestamp),
                '-i', str(path), '-vf', f'crop=2:2:{x}:{y},format=rgb24',
                '-frames:v', '1', '-f', 'rawvideo', 'pipe:1',
            ], check=True, capture_output=True, timeout=15)
            self.assertEqual(len(frame.stdout), 12)
            return tuple(frame.stdout[:3])
        start, end = pixel_at(output, 0), pixel_at(output, 3599)
        self.assertGreater(start[2], 150)
        self.assertLess(start[0], 80)
        self.assertGreater(end[0], 150)
        self.assertGreater(end[1], 150)
        self.assertLess(end[2], 100)
        unselected_time = pixel_at(output, 3597, 20, 70)
        self.assertTrue(all(channel > 210 for channel in unselected_time),
                        'The graphic must remain untouched before the selected repair window')
        original_graphic = pixel_at(self.original, 3599, 20, 70)
        repaired_graphic = pixel_at(output, 3599, 20, 70)
        self.assertTrue(all(channel > 210 for channel in original_graphic),
                        'The original must actually contain the late white graphic')
        self.assertGreater(repaired_graphic[0], 150)
        self.assertGreater(repaired_graphic[1], 150)
        self.assertLess(repaired_graphic[2], 100,
                        'The late timed cleanup must remove the graphic before branding')
        sound = subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-ss', '3599', '-i', str(output),
            '-map', '0:a:0', '-t', '0.5', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1',
        ], check=True, capture_output=True, timeout=15)
        samples = array.array('h', sound.stdout)
        self.assertGreater(len(samples), 3000)
        self.assertGreater(sum(abs(value) for value in samples) / len(samples), 500,
                           'The last second must contain the original audio, not a silent or missing tail')


if __name__ == '__main__':
    unittest.main()
