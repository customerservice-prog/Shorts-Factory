#!/usr/bin/env python3
"""Opt-in real three-hour MP3/MP4 conversion, save and deletion acceptance.

Supply a synthetic source with video/audio and the expected duration. This
uses the mounted converter API and real FFmpeg, with isolated private storage.
It does not test live YouTube/Facebook retrieval or an operating-system save.
"""
import argparse
import array
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def probe(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                             '-of', 'json', str(path)], capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout)


def video_hash(path):
    result = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path),
                             '-map', '0:v:0', '-c:v', 'copy', '-f', 'hash', '-hash', 'sha256', '-'],
                            capture_output=True, check=True, timeout=120)
    return result.stdout.decode().strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--expected-seconds', type=float, default=10800)
    args = parser.parse_args()
    source, work = args.source.resolve(), args.work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    os.environ.update(DATA_DIR=str(work/'server'), APP_PASSWORD='isolated-conversion-test', HOSTED_MODE='1')
    from fastapi.testclient import TestClient
    import app as studio
    headers = {'X-Access-Key': os.environ['APP_PASSWORD']}
    source_info = probe(source)
    assert abs(float(source_info['format']['duration'])-args.expected_seconds) < 1
    reports = []
    with TestClient(studio.app) as client:
        assert client.get('/clipconvert/api/config').status_code == 401
        config = client.get('/clipconvert/api/config', headers=headers).json()
        assert config['max_duration_seconds'] >= args.expected_seconds
        assert config['max_upload_bytes'] >= source.stat().st_size
        initial_studio_jobs = client.get('/api/jobs', headers=headers).json()
        for fmt in ('mp4', 'mp3'):
            started = time.monotonic()
            upload = client.post('/clipconvert/api/video-uploads', headers=headers,
                                 data={'filename':source.name, 'size':source.stat().st_size})
            assert upload.status_code == 201, upload.text
            upload_id = upload.json()['upload_id']
            offset = 0
            with source.open('rb') as input_file:
                while chunk := input_file.read(config['chunk_bytes']):
                    part = client.put(f'/clipconvert/api/video-uploads/{upload_id}?offset={offset}',
                                      headers=headers, content=chunk)
                    assert part.status_code == 200, part.text
                    offset += len(chunk)
                    assert part.json()['offset'] == offset
            submitted = client.post('/clipconvert/api/upload-complete', headers=headers,
                data={'upload_id':upload_id, 'format':fmt, 'quality':0 if fmt=='mp4' else 128,
                      'rights_confirmed':'true'})
            assert submitted.status_code == 202, submitted.text
            jid = submitted.json()['id']
            print(json.dumps({'stage':'submitted', 'format':fmt, 'id':jid}), flush=True)
            deadline, printed = time.monotonic()+900, 0
            while time.monotonic() < deadline:
                job = client.get('/clipconvert/api/jobs/'+jid, headers=headers).json()
                if time.monotonic()-printed > 15:
                    print(json.dumps({'stage':'processing', 'format':fmt, 'state':job['state'],
                                      'progress':job.get('progress')}), flush=True)
                    printed = time.monotonic()
                if job['state'] in ('ready', 'error', 'stopped'):
                    break
                time.sleep(.5)
            assert job['state']=='ready', job
            core = studio.converter.load()
            output = Path(core.jobs[jid]['file'])
            output_info = probe(output)
            assert abs(float(output_info['format']['duration'])-args.expected_seconds)<1, output_info
            audio = next(stream for stream in output_info['streams'] if stream['codec_type']=='audio')
            assert abs(float(audio['duration'])-args.expected_seconds)<1, audio
            unchanged_video = video_hash(source)==video_hash(output) if fmt=='mp4' else None
            if fmt=='mp4':
                assert unchanged_video, 'Convert-only must not apply branding, cropping or cleanup'
            else:
                assert not any(stream['codec_type']=='video' for stream in output_info['streams'])
            end_audio = subprocess.run(['ffmpeg','-v','error','-nostdin','-ss',str(args.expected_seconds-1),
                '-i',str(output),'-t','0.5','-map','0:a:0','-ac','1','-ar','8000','-f','s16le','-'],
                capture_output=True, check=True, timeout=30).stdout
            samples = array.array('h', end_audio)
            assert samples and max(abs(value) for value in samples)>200, 'Ending audio missing'
            original_hash = hashlib.file_digest(output.open('rb'), 'sha256').hexdigest()
            prepared = client.post('/clipconvert/api/downloads/prepare', headers=headers,
                                  json={'url':'/api/download/'+jid})
            assert prepared.status_code == 200, prepared.text
            receipt = prepared.json()
            assert receipt['range_supported'] is True
            assert receipt['bytes'] == output.stat().st_size
            part_size = receipt['chunk_bytes']
            assert part_size == 16*1024*1024
            saved = work/('saved-three-hour.'+fmt)
            range_count = 0
            with saved.open('wb') as target:
                for start in range(0, receipt['bytes'], part_size):
                    end = min(start+part_size, receipt['bytes'])-1
                    with client.stream('GET', receipt['download_url'],
                            headers={**headers, 'Range':f'bytes={start}-{end}'}) as response:
                        assert response.status_code == 206, response.text
                        assert response.headers['content-range'] == f'bytes {start}-{end}/{receipt["bytes"]}'
                        assert 'attachment' in response.headers['content-disposition']
                        range_count += 1
                        for chunk in response.iter_bytes(1024*1024):
                            target.write(chunk)
                    if start == 0 and end+1 < receipt['bytes']:
                        premature = client.post(receipt['confirm_url'], headers=headers,
                            json={'token':receipt['token'], 'bytes':receipt['bytes']})
                        assert premature.status_code == 409
                        assert output.exists(), 'A partial download allowed deletion'
                target.flush()
                os.fsync(target.fileno())
            assert hashlib.file_digest(saved.open('rb'),'sha256').hexdigest()==original_hash
            assert output.exists(), 'Server removed media before save confirmation'
            confirmed = client.post(receipt['confirm_url'], headers=headers,
                json={'token':receipt['token'], 'bytes':saved.stat().st_size})
            assert confirmed.status_code==200, confirmed.text
            assert not (core.MEDIA/jid).exists(), 'Server conversion media remains after confirmed save'
            assert client.get('/api/jobs', headers=headers).json()==initial_studio_jobs
            report = {'format':fmt, 'duration_seconds':float(output_info['format']['duration']),
                      'elapsed_seconds':round(time.monotonic()-started,2), 'saved_bytes':saved.stat().st_size,
                      'saved_sha256':original_hash, 'video_packets_unchanged':unchanged_video,
                      'ending_audio_present':True, 'server_media_removed':True, 'studio_jobs_created':0,
                      'download_ranges':range_count, 'download_chunk_bytes':part_size}
            reports.append(report)
            print(json.dumps({'stage':'saved_and_removed', **report}), flush=True)
    result = {'result':'passed','synthetic':True,'external_source_access_tested':False,
              'browser_save_tested':False,'source_resolution':[
                  next(x for x in source_info['streams'] if x['codec_type']=='video')['width'],
                  next(x for x in source_info['streams'] if x['codec_type']=='video')['height']],
              'conversions':reports}
    (work/'report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)


if __name__=='__main__':
    main()
