"""Behavioral checks for durable review/retry, private media and channel defaults."""
import asyncio
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile
from PIL import Image
from processing_capacity import processing_slot

import app as studio
import workflow_support as workflow


class WorkflowApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / 'jobs'
        self.inputs = self.root / 'inputs'
        self.base.mkdir()
        self.inputs.mkdir()
        self.logo = self.root / 'logo.png'
        Image.new('RGBA', (120, 60), 'orange').save(self.logo)
        self.executor = SimpleNamespace(submit=Mock())
        for key, value in [('BASE', self.base), ('UPLOAD_DIR', self.inputs), ('PASSWORD', 'workflow-test'),
                           ('HOSTED', True), ('EXECUTOR', self.executor), ('QUEUED_JOBS', set()),
                           ('brand_path', lambda _id: self.logo),
                           ('list_brands', lambda: [{'id': 'bajo-mundo', 'name': 'Test'}])]:
            item = patch.object(studio, key, value)
            item.start()
            self.addCleanup(item.stop)
        studio.SHUTTING_DOWN.clear()
        self.client = TestClient(studio.app)
        self.addCleanup(self.client.close)
        self.headers = {'X-Access-Key': 'workflow-test'}
        self.settings = {'rights_acknowledged': 'true', 'brand_id': 'bajo-mundo',
                         'workflow_mode': 'review', 'review_before_render': 'true', 'subtitle_mode': 'none'}

    def upload(self, **extra):
        response = self.client.post('/api/brand-only', headers=self.headers,
            data={**self.settings, **extra}, files={'video': ('test.mp4', b'private original bytes', 'video/mp4')})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()['id']

    def review_ready(self, jid):
        studio.update_job(jid, status='awaiting_review', source_duration=10, source_width=320, source_height=180)
        studio.release_queued_job(jid)

    def test_finished_upload_is_private_durable_and_recovers_after_restart(self):
        jid = self.upload()
        job = studio.read_job(jid)
        source = studio.durable_source(job)
        self.assertEqual(source.read_bytes(), b'private original bytes')
        self.assertEqual(list(self.inputs.iterdir()), [])
        studio.release_queued_job(jid)
        self.executor.submit.reset_mock()
        studio.update_job(jid, status='rendering')
        studio.cleanup_stored_sources()
        recovered = studio.read_job(jid)
        self.assertEqual(recovered['status'], 'queued')
        self.assertEqual(recovered['resume_count'], 1)
        self.assertTrue(source.exists())
        self.executor.submit.assert_called_once_with(studio.run_queued_job, jid)

    def test_source_and_captions_require_auth_and_only_review_ready_media_is_served(self):
        jid = self.upload()
        self.assertEqual(self.client.get(f'/api/jobs/{jid}/source').status_code, 401)
        self.assertEqual(self.client.get(f'/api/jobs/{jid}/source', headers=self.headers).status_code, 409)
        self.review_ready(jid)
        self.assertEqual(self.client.get(f'/api/jobs/{jid}/source', headers=self.headers).content, b'private original bytes')
        self.assertEqual(self.client.get(f'/api/jobs/{jid}/captions').status_code, 401)
        self.assertNotIn('source', self.client.get(f'/api/jobs/{jid}', headers=self.headers).json())

    def test_preserve_existing_subtitles_keeps_logo_cleanup_and_banner_independent(self):
        jid = self.upload(preserve_existing_subtitles='true', subtitle_mode='auto', auto_cleanup='true',
                          cleanup_authorized='true', remove_old_logos='true', follow_banner='true')
        job = studio.read_job(jid)
        self.assertEqual(job['subtitle_mode'], 'none')
        self.assertTrue(job['auto_cleanup'])
        self.assertTrue(job['remove_old_logos'])
        self.assertTrue(job['follow_banner'])

    def test_preset_persists_only_style_never_permissions_sources_or_credentials(self):
        payload = {'name': 'My channel', 'set_default': True,
                   'settings': {'logoSize': '32', 'textMode': 'auto', 'captionVocabulary': 'Rochy RD, Bajo Mundo',
                                'rights': 'owned', 'cleanupAuthorized': True, 'rightsAcknowledged': True,
                                'accessKey': 'must-not-persist', 'source_url': 'https://example.invalid',
                                'cleanupRegions': [{'x': 1}], 'followBanner': True}}
        self.assertEqual(self.client.post('/api/channel-presets', json=payload).status_code, 401)
        result = self.client.post('/api/channel-presets', json=payload, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        saved = self.client.get('/api/channel-presets', headers=self.headers).json()
        style = saved['presets'][0]
        self.assertEqual(style['settings'], {'logoSize': '32', 'textMode': 'auto', 'captionVocabulary': 'Rochy RD, Bajo Mundo', 'followBanner': True})
        self.assertEqual(saved['default_id'], style['id'])
        self.assertNotIn('must-not-persist', workflow.presets_path(self.base).read_text())
        self.assertEqual(self.client.delete('/api/channel-presets/' + style['id'], headers=self.headers).json()['presets'], [])

    def test_review_render_keeps_removed_auto_boxes_removed_and_saves_caption_edits(self):
        jid = self.upload(auto_cleanup='true', cleanup_authorized='true')
        self.review_ready(jid)
        cues = [{'start': .5, 'end': 2.5, 'text': 'Corrected artist name'}]
        response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
            data={'cleanup_regions': '[]', 'caption_cues': json.dumps(cues), 'logo_size': '35'})
        self.assertEqual(response.status_code, 202, response.text)
        job = studio.read_job(jid)
        self.assertTrue(job['cleanup_selection_reviewed'])
        self.assertEqual(job['cleanup_regions'], [])
        self.assertEqual(job['caption_cues'], cues)
        self.assertTrue(job['render_requested'])
        self.assertEqual(job['subtitle_mode'], 'auto')
        self.assertEqual(job['logo_size'], 35)
        self.assertEqual(self.client.post(f'/api/jobs/{jid}/render', headers=self.headers).status_code, 409)

    def test_invalid_caption_times_do_not_mutate_or_start_review_job(self):
        jid = self.upload()
        self.review_ready(jid)
        for cue in ({'start': -1, 'end': 2, 'text': 'bad'}, {'start': 1, 'end': 99, 'text': 'bad'},
                    {'start': 2, 'end': 1, 'text': 'bad'}):
            response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
                                       data={'caption_cues': json.dumps([cue])})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(studio.read_job(jid)['status'], 'awaiting_review')

    def test_render_accepted_before_preparation_worker_exits_is_resubmitted(self):
        jid = self.upload()
        studio.update_job(jid, status='awaiting_review', source_duration=10)
        self.executor.submit.reset_mock()
        response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
                                    data={'cleanup_regions': '[]'})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(studio.read_job(jid)['status'], 'queued')
        self.executor.submit.assert_not_called()
        studio.release_queued_job(jid)
        self.executor.submit.assert_called_once_with(studio.run_queued_job, jid)
        self.assertIn(jid, studio.QUEUED_JOBS)

    def test_render_handoff_does_not_restart_cancelled_or_shutting_down_work(self):
        for shutting_down in (False, True):
            with self.subTest(shutting_down=shutting_down):
                jid = self.upload()
                studio.update_job(jid, status='queued', render_requested=True,
                                  cancel_requested=not shutting_down)
                self.executor.submit.reset_mock()
                if shutting_down:
                    studio.SHUTTING_DOWN.set()
                try:
                    studio.release_queued_job(jid)
                finally:
                    studio.SHUTTING_DOWN.clear()
                self.executor.submit.assert_not_called()
                self.assertNotIn(jid, studio.QUEUED_JOBS)

    def test_extensive_automatic_cleanup_pauses_before_encoder_and_keeps_editable_source(self):
        jid = self.upload(review_before_render='false', auto_cleanup='true', cleanup_authorized='true')
        large = {'x': 0, 'y': 0, 'w': 35, 'h': 25, 'start': 0, 'end': 10}
        scan = {'regions': [large], 'analysis_complete': True, 'ocr_available': True,
                'sampled_frames': 8, 'review_candidates': []}
        with patch.object(studio, 'probe_media', return_value={'duration': 10, 'width': 320,
                 'height': 180, 'has_audio': False}), \
                patch.object(studio, 'suggest_text_masks', return_value=scan), \
                patch.object(studio, 'brand_full_video') as encoder:
            studio.process_brand_only(jid)
        job = studio.read_job(jid)
        self.assertEqual(job['status'], 'awaiting_review')
        self.assertTrue(job['cleanup_review']['requires_review'])
        self.assertEqual(job['cleanup_regions_applied'], [])
        self.assertEqual(job['source_scan']['review_candidates'][0]['w'], 35)
        self.assertTrue(studio.durable_source(job).exists())
        encoder.assert_not_called()
        studio.release_queued_job(jid)
        response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
                                    data={'cleanup_regions': '[]'})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertTrue(studio.read_job(jid)['cleanup_selection_reviewed'])

    def test_automatic_cleanup_finishes_with_conservative_plan_and_advisory_findings(self):
        jid = self.upload(workflow_mode='automatic', rights_acknowledged='false',
                          auto_cleanup='true', cleanup_authorized='false')
        small = {'x': 2, 'y': 4, 'w': 12, 'h': 8, 'start': 0, 'end': 10}
        large = {'x': 30, 'y': 50, 'w': 35, 'h': 25, 'start': 0, 'end': 10}
        uncertain = {'x': 70, 'y': 5, 'w': 10, 'h': 10, 'confidence': 85}
        scan = {'regions': [small, large], 'analysis_complete': False, 'ocr_available': True,
                'sampled_frames': 8, 'review_candidates': [uncertain]}
        observed = {}

        def render(_source, target, _logo, **options):
            observed.update(options)
            target.write_bytes(b'verified complete video')
            return {'verified': True, 'captions_added': False, 'cleanup_region_count': 1}

        quality = {'status': 'needs_review', 'visual_certified': False,
                   'findings': [{'code': 'partial_analysis', 'start': 0}]}
        with patch.object(studio, 'probe_media', return_value={'duration': 10, 'width': 320,
                 'height': 180, 'has_audio': False}), \
                patch.object(studio, 'suggest_text_masks', return_value=scan), \
                patch.object(studio, 'brand_full_video', render), \
                patch('quality_review.review_rendered_video', return_value=quality), \
                patch.object(studio, 'risk_review', return_value={'clip_reviews': [{}], 'source_findings': []}):
            studio.process_brand_only(jid)
        job = studio.read_job(jid)
        self.assertEqual(job['status'], 'completed', job['note'])
        self.assertEqual(observed['cleanup_regions'], [small])
        self.assertFalse(job['cleanup_review']['requires_review'])
        self.assertFalse(job['review_approved'])
        self.assertFalse(job['quality_review']['visual_certified'])
        self.assertFalse(job['rights_acknowledged'])
        self.assertTrue(studio.public_job(job)['download_ready'])
        self.assertEqual(self.client.post(f'/api/jobs/{jid}/downloads', headers=self.headers,
                                         json={'filename': 'clip_01.mp4'}).status_code, 201)

    def test_legacy_paused_jobs_resume_once_but_explicit_editor_opt_in_stays_paused(self):
        legacy = self.upload()
        manual = self.upload()
        cancelled = self.upload()
        for jid in (legacy, manual, cancelled):
            self.review_ready(jid)
        old = studio.read_job(legacy)
        old.pop('workflow_mode')
        studio.save_job(old)
        studio.update_job(cancelled, workflow_mode='automatic', cancel_requested=True)
        self.executor.submit.reset_mock()
        studio.cleanup_stored_sources()
        studio.cleanup_stored_sources()
        self.assertEqual(studio.read_job(legacy)['status'], 'queued')
        self.assertEqual(studio.read_job(legacy)['workflow_mode'], 'automatic')
        self.assertFalse(studio.read_job(legacy)['review_before_render'])
        self.assertFalse(studio.read_job(legacy).get('cleanup_selection_reviewed', False))
        self.assertTrue(studio.durable_source(studio.read_job(legacy)).exists())
        self.assertEqual(studio.read_job(manual)['status'], 'awaiting_review')
        self.assertEqual(studio.read_job(cancelled)['status'], 'cancelled')
        self.assertIsNone(studio.durable_source(studio.read_job(cancelled)))
        self.executor.submit.assert_called_once_with(studio.run_queued_job, legacy)

    def test_automatic_stale_captions_regenerate_without_opening_editor(self):
        jid = self.upload(workflow_mode='automatic', subtitle_mode='auto')
        studio.update_job(jid, captions_edited=True,
                          caption_cues=[{'start': 12, 'end': 15, 'text': 'Wrong recording'}])
        words = [{'start': 1, 'end': 2, 'text': 'Current words'}]

        def render(_source, target, _logo, **options):
            target.write_bytes(b'verified complete video')
            return {'verified': True, 'captions_added': True, 'cleanup_region_count': 0}

        with patch.object(studio, 'probe_media', return_value={'duration': 5, 'width': 320,
                 'height': 180, 'has_audio': True}), \
                patch.object(studio, 'transcribe', return_value=(words, 'es')) as transcribe, \
                patch.object(studio, 'brand_full_video', render), \
                patch('quality_review.review_rendered_video', return_value={'status': 'passed', 'findings': []}), \
                patch.object(studio, 'risk_review', return_value={'clip_reviews': [{}], 'source_findings': []}):
            studio.process_brand_only(jid)
        job = studio.read_job(jid)
        self.assertEqual(job['status'], 'completed', job['note'])
        transcribe.assert_called_once()
        cues = workflow.read_json(studio.job_dir(jid) / 'captions.json')['cues']
        self.assertEqual(cues, [{'start': 1, 'end': 2, 'text': 'Current words'}])
        self.assertFalse(job['captions_edited'])
        self.assertTrue(studio.public_job(job)['download_ready'])

    def test_download_ready_requires_completed_verified_and_existing_output(self):
        jid = self.upload(workflow_mode='automatic')
        output = studio.job_dir(jid) / 'outputs'
        output.mkdir()
        path = output / 'clip_01.mp4'
        path.write_bytes(b'verified video')
        studio.update_job(jid, status='completed', quality_review={'status': 'needs_review'},
                          clips=[{'file': 'clip_01.mp4', 'technical': {'verified': True}}])
        self.assertTrue(studio.public_job(studio.read_job(jid))['download_ready'])
        studio.update_job(jid, status='failed')
        self.assertFalse(studio.public_job(studio.read_job(jid))['download_ready'])
        studio.update_job(jid, status='completed', clips=[{'file': 'clip_01.mp4', 'technical': {'verified': False}}])
        self.assertFalse(studio.public_job(studio.read_job(jid))['download_ready'])
        studio.update_job(jid, clips=[{'file': 'clip_01.mp4', 'technical': {'verified': True}}])
        path.unlink()
        self.assertFalse(studio.public_job(studio.read_job(jid))['download_ready'])

    def test_retry_preserves_settings_and_original_export_but_not_its_receipts(self):
        jid = self.upload(logo_size='36', follow_banner='true')
        self.review_ready(jid)
        studio.update_job(jid, status='completed', download_receipts={'old': {}}, clips=[{'file': 'clip_01.mp4'}])
        original = studio.durable_source(studio.read_job(jid))
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertNotEqual(jid, fresh['id'])
        self.assertEqual(fresh['logo_size'], 36)
        self.assertTrue(fresh['follow_banner'])
        self.assertNotIn('download_receipts', fresh)
        self.assertEqual(studio.durable_source(fresh).read_bytes(), original.read_bytes())
        self.assertTrue(original.exists())
        self.assertEqual(studio.read_job(jid)['status'], 'completed')

    def test_saved_link_can_be_regenerated_and_saved_upload_requests_original(self):
        jid = self.upload()
        self.review_ready(jid)
        source = studio.durable_source(studio.read_job(jid))
        source.unlink()
        studio.update_job(jid, status='completed', source=None)
        self.assertEqual(self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers).status_code, 409)
        studio.update_job(jid, source_type='link', source_url='https://youtu.be/dQw4w9WgXcQ')
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['source_url'], 'https://youtu.be/dQw4w9WgXcQ')

    def test_replacement_upload_does_not_inherit_unrelated_caption_text(self):
        jid = self.upload(subtitle_mode='auto')
        self.review_ready(jid)
        cues = [{'start': 1, 'end': 3, 'text': 'Old recording words'}]
        studio.update_job(jid, status='completed', caption_cues=cues, captions_edited=True)
        workflow.atomic_json(studio.job_dir(jid) / 'captions.json', {'cues': cues, 'language': 'es'})
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers,
            files={'video': ('replacement.mp4', b'different recording', 'video/mp4')})
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertNotIn('caption_cues', fresh)
        self.assertNotIn('captions_edited', fresh)
        self.assertNotIn('source_duration', fresh)

    def test_replacement_discards_reviewed_masks_and_requires_fresh_risky_cleanup_review(self):
        jid = self.upload(auto_cleanup='true', cleanup_authorized='true')
        self.review_ready(jid)
        old_mask = {'x': 2, 'y': 3, 'w': 18, 'h': 12}
        studio.update_job(jid, status='completed', cleanup_selection_reviewed=True,
                          cleanup_regions=[old_mask], review_before_render=False)
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers,
            files={'video': ('replacement.mp4', b'different recording', 'video/mp4')})
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertFalse(fresh['cleanup_selection_reviewed'])
        self.assertEqual(fresh['cleanup_regions'], [])
        scan = {'regions': [{'x': 0, 'y': 0, 'w': 35, 'h': 25}],
                'analysis_complete': True, 'ocr_available': True}
        with patch.object(studio, 'probe_media', return_value={'duration': 4, 'width': 320,
                 'height': 180, 'has_audio': False}), \
                patch.object(studio, 'suggest_text_masks', return_value=scan), \
                patch.object(studio, 'brand_full_video') as encoder:
            studio.process_brand_only(fresh['id'])
        self.assertEqual(studio.read_job(fresh['id'])['status'], 'awaiting_review')
        encoder.assert_not_called()

    def test_retained_source_preserves_review_but_client_cannot_forge_it(self):
        jid = self.upload(cleanup_authorized='true')
        self.review_ready(jid)
        old_mask = {'x': 2, 'y': 3, 'w': 18, 'h': 12}
        studio.update_job(jid, status='completed', cleanup_selection_reviewed=True,
                          cleanup_regions=[old_mask], review_before_render=False)
        source = studio.durable_source(studio.read_job(jid))
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertTrue(fresh['cleanup_selection_reviewed'])
        self.assertEqual(fresh['cleanup_regions'], [old_mask])
        self.assertEqual(studio.durable_source(fresh).stat().st_ino, source.stat().st_ino)
        studio.update_job(jid, cleanup_selection_reviewed=False)
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers,
                                    data={'cleanup_selection_reviewed': 'true'})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertFalse(studio.read_job(response.json()['id'])['cleanup_selection_reviewed'])

    def test_saved_link_regeneration_does_not_reuse_old_captions_or_masks(self):
        jid = self.upload(subtitle_mode='auto', cleanup_authorized='true')
        self.review_ready(jid)
        source = studio.durable_source(studio.read_job(jid))
        source.unlink()
        cues = [{'start': 1, 'end': 3, 'text': 'Old recording words'}]
        studio.update_job(jid, status='completed', source=None, source_type='link',
                          source_url='https://youtu.be/dQw4w9WgXcQ', cleanup_selection_reviewed=True,
                          cleanup_regions=[{'x': 2, 'y': 3, 'w': 18, 'h': 12}],
                          caption_cues=cues, captions_edited=True)
        workflow.atomic_json(studio.job_dir(jid) / 'captions.json', {'cues': cues, 'language': 'es'})
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertFalse(fresh['cleanup_selection_reviewed'])
        self.assertEqual(fresh['cleanup_regions'], [])
        self.assertNotIn('captions_edited', fresh)
        self.assertNotIn('caption_cues', fresh)
        self.assertFalse((studio.job_dir(fresh['id']) / 'captions.json').exists())

    def test_retry_mask_changes_require_review_but_explicit_render_can_approve_them(self):
        jid = self.upload(cleanup_authorized='true', review_before_render='false')
        self.review_ready(jid)
        studio.update_job(jid, status='completed', cleanup_selection_reviewed=True,
                          cleanup_regions=[{'x': 2, 'y': 3, 'w': 18, 'h': 12}])
        masks = [{'x': 45, 'y': 40, 'w': 20, 'h': 20}]
        response = self.client.post(f'/api/jobs/{jid}/retry', headers=self.headers,
                                    data={'cleanup_regions': json.dumps(masks)})
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertFalse(fresh['cleanup_selection_reviewed'])
        self.assertTrue(fresh['review_before_render'])
        response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
                                    data={'cleanup_regions': json.dumps(masks)})
        self.assertEqual(response.status_code, 202, response.text)
        rendered = studio.read_job(response.json()['id'])
        self.assertTrue(rendered['cleanup_selection_reviewed'])
        self.assertFalse(rendered['review_before_render'])

    def test_explicit_replacement_cues_use_new_duration_and_pause_for_correction(self):
        jid = self.upload(subtitle_mode='auto', review_before_render='false')
        self.review_ready(jid)
        studio.update_job(jid, status='completed')
        cues = [{'start': 12, 'end': 15, 'text': 'Replacement timing'}]
        response = self.client.post(f'/api/jobs/{jid}/render', headers=self.headers,
            data={'caption_cues': json.dumps(cues), 'cleanup_regions': '[]'},
            files={'video': ('replacement.mp4', b'different recording', 'video/mp4')})
        self.assertEqual(response.status_code, 202, response.text)
        fresh = studio.read_job(response.json()['id'])
        self.assertTrue(fresh['review_before_render'])
        self.assertFalse(fresh['cleanup_selection_reviewed'])
        with patch.object(studio, 'probe_media', return_value={'duration': 5, 'width': 320,
                 'height': 180, 'has_audio': True}), \
                patch.object(studio, 'brand_full_video') as encoder:
            studio.process_brand_only(fresh['id'])
        paused = studio.read_job(fresh['id'])
        self.assertEqual(paused['status'], 'awaiting_review')
        self.assertEqual(paused['source_duration'], 5)
        self.assertTrue(studio.durable_source(paused).exists())
        self.assertEqual(self.client.get(f'/api/jobs/{fresh["id"]}/captions', headers=self.headers).json()['cues'], cues)
        encoder.assert_not_called()

    def test_cancel_review_removes_private_source_but_not_other_jobs(self):
        jid = self.upload()
        other = self.upload()
        self.review_ready(jid)
        source = studio.durable_source(studio.read_job(jid))
        self.assertEqual(self.client.post(f'/api/jobs/{jid}/cancel', headers=self.headers).status_code, 200)
        self.assertFalse(source.exists())
        self.assertTrue(studio.durable_source(studio.read_job(other)).exists())
        studio.run_queued_job(jid)
        self.assertEqual(studio.read_job(jid)['status'], 'cancelled')

    def test_cancelled_replacement_after_move_removes_unrecorded_working_source(self):
        jid = self.upload()
        self.review_ready(jid)
        original = studio.read_job(jid)
        existing = set(self.base.iterdir())
        replacement = UploadFile(io.BytesIO(b'replacement'), filename='replacement.mp4', size=11)

        async def cancel_after_move(operation, *args):
            operation(*args)
            raise asyncio.CancelledError()

        with patch.object(studio.video_uploads, 'finish_file_operation', cancel_after_move):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(studio.clone_brand_job(original, {'video': replacement}))
        self.assertEqual(set(self.base.iterdir()), existing)
        self.assertEqual(list(self.inputs.iterdir()), [])
        self.assertTrue(studio.durable_source(original).exists())

    def test_caption_downloads_preserve_ms_and_escape_markup(self):
        jid = self.upload()
        workflow.atomic_json(studio.job_dir(jid) / 'captions.json', {'language': 'es', 'cues': [
            {'start': 1.125, 'end': 3.999, 'text': '<b>Artist</b> & title'}]})
        srt = self.client.get(f'/api/jobs/{jid}/captions.srt', headers=self.headers)
        self.assertEqual(srt.status_code, 200)
        self.assertIn('00:00:01,125 --> 00:00:03,999', srt.text)
        self.assertIn('&lt;b&gt;', srt.text)
        vtt = self.client.get(f'/api/jobs/{jid}/captions.vtt', headers=self.headers)
        self.assertTrue(vtt.text.startswith('WEBVTT'))
        self.assertIn('00:00:01.125 --> 00:00:03.999', vtt.text)

    def test_review_approval_does_not_claim_visual_certification(self):
        jid = self.upload()
        self.review_ready(jid)
        self.assertEqual(self.client.post(f'/api/jobs/{jid}/review/approve', headers=self.headers).status_code, 409)
        studio.update_job(jid, status='completed', quality_review={'status': 'needs_review', 'visual_certified': False})
        approved = self.client.post(f'/api/jobs/{jid}/review/approve', headers=self.headers).json()
        self.assertTrue(approved['review_approved'])
        self.assertFalse(approved['quality_review']['visual_certified'])

    def test_operational_status_is_private_and_contains_real_capacity_fields(self):
        self.assertEqual(self.client.get('/api/studio-status').status_code, 401)
        status = self.client.get('/api/studio-status', headers=self.headers).json()
        self.assertGreater(status['storage']['free_bytes'], 0)
        self.assertEqual(status['queue']['capacity']['max_active'], 1)
        self.assertIn('ocr', status['checks'])

    def test_busy_processing_preserves_completed_upload_id_for_retry(self):
        with patch.object(studio.video_uploads, 'DIRECTORY', self.inputs):
            created = self.client.post('/api/video-uploads', headers=self.headers,
                                      data={'filename': 'queued.mp4', 'size': 4})
            upload_id = created.json()['upload_id']
            self.assertEqual(self.client.put(f'/api/video-uploads/{upload_id}?offset=0',
                                            headers=self.headers, content=b'data').status_code, 200)
            with processing_slot('another-video'):
                busy = self.client.post('/api/brand-only', headers=self.headers,
                                       data={**self.settings, 'upload_id': upload_id})
            self.assertEqual(busy.status_code, 429, busy.text)
            self.assertIn(upload_id, studio.video_uploads.pending)
            retry = self.client.post('/api/brand-only', headers=self.headers,
                                    data={**self.settings, 'upload_id': upload_id})
            self.assertEqual(retry.status_code, 202, retry.text)
            self.assertNotIn(upload_id, studio.video_uploads.pending)

    def test_render_checkpoint_changes_when_actual_analysis_or_brand_assets_change(self):
        signature = 'same-requested-settings'
        baseline = workflow.render_signature(signature, [], [self.logo, None])
        with_mask = workflow.render_signature(signature, [{'x': 1, 'y': 1, 'w': 10, 'h': 10}], [self.logo, None])
        self.assertNotEqual(baseline, with_mask)
        captions = self.root / 'captions.ass'
        captions.write_text('newly recovered timed captions')
        self.assertNotEqual(baseline, workflow.render_signature(signature, [], [self.logo, captions]))
        with patch('cleanup_render.CLEANUP_RENDER_REVISION', 'next-repair-algorithm'):
            self.assertNotEqual(baseline, workflow.render_signature(signature, [], [self.logo, None]))


if __name__ == '__main__':
    unittest.main()
