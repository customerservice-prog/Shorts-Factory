#!/usr/bin/env python3
"""Opt-in 1080p/30fps one-hour acceptance run; never part of routine CI.

The fixture is synthetic motion, repeated scenes, baked old graphics, AAC audio,
and a distinct final marker. Only external source retrieval is replaced with a
local remux. The studio's queue, cleanup, render, verification and confirmed-save
API execute unchanged. This is not a real-platform or browser-save benchmark.
"""
import argparse
import array
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIB = 1024 * 1024


def emit(stage, **fields):
    print(json.dumps({"stage": stage, **fields}), flush=True)


def command(arguments, *, timeout=300):
    result = subprocess.run(arguments, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-3000:])
    return result.stdout


def ffmpeg(*arguments, timeout=300):
    return command(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    *map(str, arguments)], timeout=timeout)


def info(path):
    from brand_only import probe_media
    return probe_media(path)


def prepare(work):
    source = work / "source-hour.mkv"
    if source.exists():
        meta = info(source)
        if abs(meta["duration"] - 3600) < 1 and (meta["width"], meta["height"]) == (1920, 1080):
            emit("fixture_reused", bytes=source.stat().st_size)
            return source
    if shutil.disk_usage(work).free < 6 * 1024**3:
        raise RuntimeError("At least 6 GB free disk is required for this opt-in run.")
    started = time.monotonic()
    for ending in (False, True):
        name = "ending.mp4" if ending else "scene.mp4"
        overlay = (
            "drawbox=x=40:y=40:w=350:h=130:color=red:t=fill,"
            "drawtext=text='OLD LOGO':x=65:y=76:fontsize=54:fontcolor=white:shadowcolor=black:shadowx=3:shadowy=3,"
            "drawtext=text='PREVIOUS CHANNEL':x=70:y=h-180:fontsize=62:fontcolor=white:shadowcolor=black:shadowx=4:shadowy=4"
        )
        if ending:
            overlay += ",drawbox=x=800:y=480:w=320:h=180:color=yellow:t=fill:enable='gte(t,8)'"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=10",
               "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=10",
               "-vf", overlay, "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
               "-threads", "2", "-pix_fmt", "yuv420p", "-g", "60", "-c:a", "aac", "-b:a", "96k",
               "-t", "10", work / name, timeout=180)
    listing = work / "segments.ffconcat"
    listing.write_text("ffconcat version 1.0\n" + "file 'scene.mp4'\nduration 10\n" * 359 +
                       "file 'ending.mp4'\nduration 10\n")
    ffmpeg("-f", "concat", "-safe", "0", "-i", listing, "-map", "0:v:0", "-map", "0:a:0",
           "-c", "copy", "-t", "3600", source, timeout=180)
    meta = info(source)
    if abs(meta["duration"] - 3600) > 1 or source.stat().st_size > 3 * 1024**3:
        raise RuntimeError("The generated fixture failed the duration/size bound.")
    emit("fixture_prepared", seconds=round(time.monotonic()-started, 2), bytes=source.stat().st_size,
         duration=meta["duration"], resolution=[meta["width"], meta["height"]], fps=30)
    return source


def pilot(work):
    from brand_only import brand_full_video
    from PIL import Image, ImageDraw
    logo = work / "pilot-logo.png"
    image = Image.new("RGBA", (300, 180), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((0, 0, 299, 179), fill=(255, 220, 0, 255))
    image.save(logo)
    started = time.monotonic()
    result = brand_full_video(work / "scene.mp4", work / "pilot.mp4", logo,
        logo_size=15, position="top_right", cleanup_mode="deep",
        cleanup_regions=[{"x":1.8,"y":3.4,"w":19,"h":13},
                         {"x":3,"y":82,"w":41,"h":10}])
    elapsed = time.monotonic()-started
    data = {"elapsed_seconds": round(elapsed, 2), "source_seconds": 10,
            "projected_hour_render_seconds": round(elapsed*360),
            "preset": os.getenv("BRAND_FFMPEG_PRESET", "veryfast"), "encoder_threads": 2,
            "technical": result}
    (work / "pilot.json").write_text(json.dumps(data, indent=2))
    emit("pilot_complete", **data)
    return data


def run_acceptance(work, source, timeout, resume_job=None, review_fixture=False):
    # Imported only after prepare/pilot, and after isolating all app storage.
    os.environ["DATA_DIR"] = str(work / "server")
    os.environ["APP_PASSWORD"] = "isolated-hour-acceptance"
    os.environ["HOSTED_MODE"] = "1"
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    import app as studio
    import link_pipeline
    expected_duration = info(source)["duration"]

    def local_transport(core, url, directory, progress, check_cancelled, max_bytes, **kwargs):
        check_cancelled()
        destination = Path(directory) / "source.mp4"
        progress(.05, "Remuxing the synthetic one-hour source")
        ffmpeg("-i", source, "-map", "0:v:0", "-map", "0:a:0", "-c", "copy",
               "-movflags", "+faststart", destination, timeout=180)
        if destination.stat().st_size > max_bytes:
            raise RuntimeError("Fixture exceeds app source size limit")
        check_cancelled()
        progress(1, "Local synthetic transport completed")
        return {"path": destination, "title": f"Synthetic {expected_duration:.0f}-second 1080p acceptance",
                "duration": expected_duration, "provider": "facebook",
                "source_audio_expected": True}

    headers = {"X-Access-Key": os.environ["APP_PASSWORD"]}
    started = time.monotonic()
    peak_rss = 0
    review_intervention = None
    with patch.object(link_pipeline, "download_source", local_transport), TestClient(studio.app) as client:
        if resume_job:
            jid = resume_job
        else:
            response = client.post("/api/brand-links", headers=headers, data={
            "urls":"https://www.facebook.com/watch/?v=123456789012345",
            "brand_id":"bajo-mundo", "rights_acknowledged":"true", "rights":"owned",
            "audio_rights":"owned", "originality":"original", "performance_permission":"written",
            "subtitle_mode":"none", "logo_position":"top_right", "logo_size":"15",
            "logo_opacity":"100", "cleanup_authorized":"true", "auto_cleanup":"true",
            "cleanup_mode":"deep", "keep_existing_text":"false", "review_before_render":"false",
            "follow_banner":"false"})
            if response.status_code != 202:
                raise RuntimeError(response.text)
            jid = response.json()["jobs"][0]["id"]
        emit("job_resumed" if resume_job else "job_submitted", id=jid)
        previous, last_print = None, 0
        while time.monotonic()-started < timeout:
            job = client.get("/api/jobs/"+jid, headers=headers).json()
            current = (job.get("status"), job.get("progress"))
            if current != previous or time.monotonic()-last_print >= 30:
                peak_rss = max(peak_rss, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
                emit("processing", elapsed=round(time.monotonic()-started), status=current[0],
                     progress=current[1], note=job.get("note"), child_peak_rss_kib=peak_rss)
                previous, last_print = current, time.monotonic()
            if job.get("status") == "awaiting_review" and review_fixture and review_intervention is None:
                # This is an explicit, recorded fixture review, not a claim
                # that automatic detection correctly understood every chart.
                # Coordinates are the two overlays generated in prepare().
                selected = [{"x":1.9,"y":3.4,"w":18.7,"h":12.8},
                            {"x":3.0,"y":82.0,"w":41.0,"h":10.0}]
                review_intervention = {"reason":job.get("cleanup_review"),
                    "selected_known_fixture_regions":selected,
                    "automatic_finish_without_review":False}
                assert not list((studio.job_dir(jid)/"outputs").glob("*.mp4")), "Risky cleanup rendered before review"
                time.sleep(.25)
                reviewed = client.post("/api/jobs/"+jid+"/render", headers=headers,
                    data={"cleanup_regions":json.dumps(selected), "cleanup_authorized":"true"})
                if reviewed.status_code != 202:
                    raise RuntimeError(reviewed.text)
                emit("fixture_review_submitted", **review_intervention)
                continue
            if job.get("status") in ("completed", "failed", "cancelled", "interrupted", "awaiting_review"):
                break
            time.sleep(2)
        else:
            client.post("/api/jobs/"+jid+"/cancel", headers=headers)
            raise RuntimeError("Acceptance pipeline exceeded its configured deadline")
        if job["status"] != "completed":
            raise RuntimeError(json.dumps(job))
        clip = job["clips"][0]
        output = studio.job_dir(jid) / "outputs" / clip["file"]
        meta = info(output)
        assert (meta["width"], meta["height"]) == (1920,1080), meta
        assert abs(meta["duration"]-expected_duration) <= 1, meta
        assert meta["has_audio"] and meta["video_codec"] == "h264", meta
        assert clip["technical"]["logo_added"], clip
        assert job.get("cleanup_scan", {}).get("sampled_frames", 0) or clip["technical"].get("cleanup_sampled_frames", 0), job
        end_time = max(0, expected_duration-1)
        last_frame = ffmpeg("-ss", end_time, "-i", output, "-vf", "crop=20:20:950:550,format=rgb24",
                            "-frames:v", "1", "-f", "rawvideo", "pipe:1", timeout=30)
        color = [sum(last_frame[channel::3])/len(last_frame[channel::3]) for channel in range(3)]
        assert color[0]>180 and color[1]>180 and color[2]<100, color
        samples = array.array("h", ffmpeg("-ss", end_time, "-i", output, "-map", "0:a:0",
            "-t", "0.5", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1", timeout=30))
        assert samples and max(abs(value) for value in samples)>200, "End audio missing"
        original_hash = hashlib.file_digest(output.open("rb"), "sha256").hexdigest()
        receipt = client.post("/api/jobs/"+jid+"/downloads", headers=headers,
                              json={"filename":clip["file"]})
        if receipt.status_code != 201:
            raise RuntimeError(receipt.text)
        receipt = receipt.json()
        saved = work / "saved-final.mp4"
        with saved.open("wb") as destination:
            for offset in range(0, receipt["bytes"], 16*MIB):
                last = min(receipt["bytes"]-1, offset+16*MIB-1)
                part = client.get(receipt["download_url"], headers={**headers,"Range":f"bytes={offset}-{last}"})
                assert part.status_code == 206, part.text[:200]
                destination.write(part.content)
            destination.flush()
            os.fsync(destination.fileno())
        saved_hash = hashlib.file_digest(saved.open("rb"), "sha256").hexdigest()
        assert saved_hash == original_hash, "Saved file differs from verified export"
        assert output.exists() and (studio.job_dir(jid)/".work").exists(), "Premature server deletion"
        confirmed = client.post(receipt["confirm_url"], headers=headers, json={})
        assert confirmed.status_code == 200, confirmed.text
        assert not output.exists() and not (studio.job_dir(jid)/".work").exists(), "Server video residue remains"
        report = {"result":"passed", "synthetic":True, "external_source_access_tested":False,
                  "browser_save_tested":False, "speech_recognition_tested":False,
                  "synthetic_tone_not_speech":True,
                  "resumed_existing_job":bool(resume_job),
                  "manual_fixture_review":review_intervention,
                  "visual_cleanup_certified":False,
                  "pipeline_elapsed_seconds":job.get("updated_at",0)-job.get("created_at",0),
                  "elapsed_seconds":round(time.monotonic()-started,2), "output":meta,
                  "source_bytes":source.stat().st_size, "saved_bytes":saved.stat().st_size,
                  "saved_sha256":saved_hash, "job":job,
                  "child_peak_rss_kib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                  "python_peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                  "server_media_removed_after_confirmation":True}
        (work/"report.json").write_text(json.dumps(report,indent=2))
        emit("acceptance_complete", **{key:value for key,value in report.items() if key != "job"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--skip-pilot", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="Run just the prepared 10-second ending through the real API")
    parser.add_argument("--job-id", help="Resume validation of an existing job without rendering it again")
    parser.add_argument("--review-fixture", action="store_true",
                        help="Explicitly approve only the two known synthetic overlays if the safety review gate opens")
    parser.add_argument("--timeout-seconds", type=int, default=5400)
    args = parser.parse_args()
    args.work_dir = args.work_dir.resolve()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    source = prepare(args.work_dir)
    if not args.skip_pilot:
        pilot(args.work_dir)
    if not args.prepare_only:
        run_work = args.work_dir / "smoke" if args.smoke else args.work_dir
        run_work.mkdir(exist_ok=True)
        run_acceptance(run_work, args.work_dir/"ending.mp4" if args.smoke else source,
                       args.timeout_seconds, args.job_id, args.review_fixture)


if __name__ == "__main__":
    main()
