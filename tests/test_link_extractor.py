"""Exercise real pinned yt-dlp format selection, process_info and FFmpeg merge.

Only the transport is replaced: no external video or network access is used.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import yt_dlp
import app as studio
import link_pipeline


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class ResolvedLinkExtractorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/workspace' if Path('/workspace').is_dir() else None)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root / 'video.mp4'
        self.audio = self.root / 'audio.m4a'
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', 'color=c=blue:s=160x240:r=10:d=2',
            '-an', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', str(self.video),
        ], check=True, capture_output=True, timeout=20)
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', 'sine=frequency=660:duration=2',
            '-vn', '-c:a', 'aac', str(self.audio),
        ], check=True, capture_output=True, timeout=20)
        self.core = studio.converter.load()
        self.url = 'https://www.facebook.com/watch/?v=123456789012345'
        self.workspace = self.root / 'private'
        self.workspace.mkdir()
        self.metadata = None

    def resolved_info(self, url, options, fmt, quality, notify=None):
        self.assertEqual((url, fmt, quality), (self.url, 'mp4', 0))
        raw = {
            'id': '123456789012345', 'title': 'Resolved synthetic video',
            'extractor': 'facebook', 'extractor_key': 'Facebook',
            'webpage_url': url, 'duration': 2.0,
            'formats': [
                {'format_id': '137', 'url': 'https://example.invalid/video.mp4',
                 'ext': 'mp4', 'vcodec': 'avc1', 'acodec': 'none',
                 'width': 160, 'height': 240, 'fps': 10, 'filesize': self.video.stat().st_size},
                {'format_id': '140', 'url': 'https://example.invalid/audio.m4a',
                 'ext': 'm4a', 'vcodec': 'none', 'acodec': 'mp4a.40.2',
                 'abr': 64, 'filesize': self.audio.stat().st_size},
            ],
        }
        with yt_dlp.YoutubeDL({**options, **self.core.youtube_output_options(fmt, quality)}) as extractor:
            self.metadata = extractor.process_video_result(raw, download=False)
        return self.metadata, {}

    def transport(self, skip_audio=False):
        def transport(downloader, filename, info, *args, **kwargs):
            if info['format_id'] == '140' and skip_audio:
                # HttpFD behaves this way when max_filesize rejects a stream:
                # return failure without a raised DownloadError.
                return False, True
            fixture = self.video if info['format_id'] == '137' else self.audio
            shutil.copyfile(fixture, filename)
            for hook in downloader._progress_hooks:
                hook({'status': 'finished', 'filename': str(filename),
                      'downloaded_bytes': fixture.stat().st_size, 'info_dict': info})
            return True, True
        return transport

    def run_source(self, *, skip_audio=False, check_cancelled=None, progress=None):
        with patch.object(self.core, 'fetch_source_info', self.resolved_info), \
                patch.object(yt_dlp.YoutubeDL, 'dl', self.transport(skip_audio)):
            return link_pipeline.download_source(self.core, self.url, self.workspace,
                progress or Mock(), check_cancelled or Mock(), 10 * 1024 * 1024)

    def test_selected_video_audio_info_is_merged_and_final_path_is_returned(self):
        result = self.run_source()
        self.assertIn('requested_formats', self.metadata)
        self.assertEqual(result['path'], self.workspace / 'source.mp4')
        self.assertEqual(self.metadata['filepath'], str(result['path']))
        self.assertEqual(list(self.workspace.glob('*.mp4')), [result['path']])
        self.assertFalse(list(self.workspace.glob('*.m4a')))
        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json',
                                str(result['path'])], check=True, capture_output=True, text=True, timeout=15)
        self.assertEqual({item['codec_type'] for item in json.loads(probe.stdout)['streams']}, {'video', 'audio'})

    def test_rejected_audio_cannot_publish_the_leftover_video_only_stream(self):
        with self.assertRaisesRegex(ValueError, 'one complete video'):
            self.run_source(skip_audio=True)
        self.assertTrue((self.workspace / 'source.f137.mp4').exists())
        self.assertNotIn('filepath', self.metadata)

    def test_merge_checks_space_for_output_in_addition_to_input_streams(self):
        real_usage = shutil.disk_usage

        def limited_usage(path):
            if (self.workspace / 'source.f140.m4a').exists():
                return SimpleNamespace(free=link_pipeline.RESERVE_BYTES + 100)
            return real_usage(path)

        with patch.object(link_pipeline.shutil, 'disk_usage', limited_usage), \
                patch('yt_dlp.postprocessor.ffmpeg.FFmpegMergerPP.real_run_ffmpeg') as merge:
            with self.assertRaisesRegex(ValueError, 'temporary space to finish'):
                self.run_source()
        merge.assert_not_called()

    def test_postprocessor_cancellation_propagates_without_accepting_output(self):
        def cancel_on_merge(_fraction, note):
            if note.startswith('Combining'):
                raise link_pipeline.PipelineCancelled()
        with self.assertRaises(link_pipeline.PipelineCancelled):
            self.run_source(progress=cancel_on_merge)
        self.assertFalse((self.workspace / 'source.mp4').exists())

    def test_brand_encoder_callback_cancellation_kills_the_running_process(self):
        from brand_only import run_brand_encoder
        encoder = MagicMock()
        encoder.__enter__.return_value = encoder
        encoder.__exit__.return_value = False
        encoder.poll.return_value = None
        encoder.wait.side_effect = subprocess.TimeoutExpired('ffmpeg', 6)

        def start_encoder(command, **kwargs):
            Path(command[command.index('-progress') + 1]).write_text('out_time_us=500000\n')
            return encoder

        with patch('brand_only.subprocess.Popen', start_encoder):
            with self.assertRaises(link_pipeline.PipelineCancelled):
                run_brand_encoder(['ffmpeg', '-unused-fixture-option'], 2,
                                  Mock(side_effect=link_pipeline.PipelineCancelled()))
        encoder.kill.assert_called_once_with()

    def run_basic_conversion(self, *, skip_audio=False, expected_duration=2):
        jid = 'e' * 32
        jobs = {jid: {'id': jid, 'state': 'queued', 'format': 'mp4'}}

        def metadata(*args, **kwargs):
            info, options = self.resolved_info(*args, **kwargs)
            info['duration'] = expected_duration
            return info, options

        with patch.object(self.core, 'MEDIA', self.root), \
                patch.object(self.core, 'jobs', jobs), \
                patch.object(self.core, 'STORE', Mock()), \
                patch.object(self.core, 'fetch_source_info', metadata), \
                patch.object(yt_dlp.YoutubeDL, 'dl', self.transport(skip_audio)):
            self.core.convert(jid, self.url, 'mp4', 0)
        return jobs[jid]

    def test_basic_converter_publishes_only_the_verified_merged_video(self):
        result = self.run_basic_conversion()
        self.assertEqual(result['state'], 'ready', result)
        self.assertEqual(result['audio_codec'], 'aac')
        self.assertTrue(Path(result['file']).is_file())
        self.assertNotIn('.f137.', result['file'])

    def test_basic_converter_rejects_a_skipped_audio_stream_and_removes_fragments(self):
        result = self.run_basic_conversion(skip_audio=True)
        self.assertEqual(result['state'], 'error', result)
        self.assertIn('one complete media', result['error'])
        self.assertFalse((self.root / result['id']).exists())

    def test_basic_converter_accepts_hour_metadata_but_rejects_a_truncated_download(self):
        result = self.run_basic_conversion(expected_duration=3600)
        self.assertEqual(result['state'], 'error', result)
        self.assertIn('full original duration', result['error'])
        self.assertFalse((self.root / result['id']).exists())

    def test_basic_audio_conversion_uses_postprocessed_mp3_path(self):
        jid = 'd' * 32
        jobs = {jid: {'id': jid, 'state': 'queued', 'format': 'mp3'}}

        def metadata(url, options, fmt, quality, notify=None):
            raw = {'id': '123456789012345', 'title': 'Audio fixture', 'duration': 2,
                   'extractor': 'facebook', 'extractor_key': 'Facebook', 'webpage_url': url,
                   'formats': [{'format_id': '140', 'url': 'https://example.invalid/audio.m4a',
                                'ext': 'm4a', 'vcodec': 'none', 'acodec': 'mp4a.40.2',
                                'abr': 64, 'filesize': self.audio.stat().st_size}]}
            with yt_dlp.YoutubeDL({**options, **self.core.youtube_output_options(fmt, quality)}) as extractor:
                return extractor.process_video_result(raw, download=False), {}

        with patch.object(self.core, 'MEDIA', self.root), \
                patch.object(self.core, 'jobs', jobs), \
                patch.object(self.core, 'STORE', Mock()), \
                patch.object(self.core, 'fetch_source_info', metadata), \
                patch.object(yt_dlp.YoutubeDL, 'dl', self.transport()):
            self.core.convert(jid, self.url, 'mp3', 0)
        self.assertEqual(jobs[jid]['state'], 'ready', jobs[jid])
        self.assertEqual(Path(jobs[jid]['file']).suffix, '.mp3')


if __name__ == '__main__':
    unittest.main()
