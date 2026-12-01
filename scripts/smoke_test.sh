#!/usr/bin/env bash
set -euo pipefail

URL="http://127.0.0.1:18781"
TOKEN="smoke-test-only-not-for-production"
DIR="$(mktemp -d)"
NAME="shorts-factory-ci-smoke"
VOLUME="shorts-factory-ci-data"

cleanup() {
  docker logs "$NAME" --tail 100 2>/dev/null || true
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker volume rm "$VOLUME" >/dev/null 2>&1 || true
  rm -rf "$DIR"
}
trap cleanup EXIT

docker run -d --name "$NAME" -p 127.0.0.1:18781:8080 \
  -e APP_PASSWORD="$TOKEN" -e WHISPER_MODEL=tiny -e JOB_TTL_HOURS=48 \
  -v "$VOLUME":/data shorts-factory-test >/dev/null

ready=0
for _ in $(seq 1 45); do
  if curl -fsS --max-time 3 "$URL/healthz" > "$DIR/health.json" 2>/dev/null; then
    ready=1
    break
  fi
  sleep 2
done
test "$ready" = "1"
# Test the installed speech decoder, without downloading a speech model. PyAV
# 19 removed an argument still used by Faster Whisper 1.2.1; this catches drift.
docker exec -i "$NAME" python - <<'PY'
import array, math, tempfile, wave
from pathlib import Path
from faster_whisper.audio import decode_audio
with tempfile.TemporaryDirectory() as temporary:
    path=Path(temporary)/"speech-decoder.wav"
    with wave.open(str(path),"wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000)
        audio.writeframes(array.array("h", [int(2000*math.sin(i*.2)) for i in range(16000)]).tobytes())
    samples=decode_audio(str(path), sampling_rate=16000)
    assert len(samples)==16000 and abs(samples).max()>.01
print("Installed speech decoder is compatible and preserves audio.")
PY
# Confirm channel branding is private and built-in asset returns a real PNG.
test "$(curl -sS -o /dev/null -w '%{http_code}' "$URL/api/brands")" = "401"
curl -fsS -H "X-Access-Key: $TOKEN" "$URL/api/brands" > "$DIR/brands.json"
python - "$DIR/brands.json" <<'PY'
import json,sys
brands=json.load(open(sys.argv[1]))
assert brands["default"] == "bajo-mundo"
assert any(x["id"]=="bajo-mundo" for x in brands["brands"])
assert any(x["id"]=="bajo-mundo-studio" for x in brands["brands"])
PY
curl -fsS --max-time 60 -H "X-Access-Key: $TOKEN" "$URL/api/brands/bajo-mundo/logo" -o "$DIR/logo.png"
python - "$DIR/logo.png" <<'PY'
from PIL import Image
import sys
with Image.open(sys.argv[1]) as img:
    assert img.mode == "RGBA"
    assert img.size[0] > 100
    alpha = img.getchannel("A")
    assert alpha.getextrema()[0] == 0, "Logo must have transparent background"
PY

python - "$DIR/health.json" <<'PY'
import json, sys
health = json.load(open(sys.argv[1]))
assert health.get("status") == "ok"
assert health.get("ffmpeg") and health.get("ffprobe"), health
PY

curl -fsS --max-time 60 -H "X-Access-Key: $TOKEN" \
  "$URL/api/brands/bajo-mundo-studio/logo" -o "$DIR/studio-logo.png"
python - "$DIR/studio-logo.png" <<'PY'
from PIL import Image
import sys
with Image.open(sys.argv[1]) as picture:
    assert picture.mode == "RGBA"
    assert picture.size == (1000, 340)
    assert picture.getchannel("A").getextrema() == (0, 255)
PY

# A Railway persistent volume includes a protected lost+found directory.
# The jobs-list endpoint and cleanup must skip it, never return 500.
docker exec -u 0 "$NAME" sh -c 'mkdir -p /data/lost+found && chmod 000 /data/lost+found'
code="$(curl -sS -o /dev/null -w '%{http_code}' "$URL/api/jobs")"
test "$code" = "401"
code="$(curl -sS -H "X-Access-Key: $TOKEN" -o "$DIR/jobs-before.json" -w '%{http_code}' "$URL/api/jobs")"
test "$code" = "200"
python - "$DIR/jobs-before.json" <<'PY'
import json, sys
assert json.load(open(sys.argv[1])) == {"jobs": []}
PY

# Verify completed projects are kept by default even when housekeeping runs.
docker exec "$NAME" python -c '
import os, time, uuid
from pathlib import Path
import app
name = uuid.uuid4().hex[:20]
folder = app.BASE / name
folder.mkdir()
(folder / "job.json").write_text("{\"status\":\"completed\"}")
old = time.time() - 10 * 86400
os.utime(folder, (old, old))
app.cleanup_old_jobs()
assert folder.exists(), "Default retention must not remove saved exports"
(folder / "job.json").unlink()
folder.rmdir()
'

# Generate an entirely synthetic test clip; no copyrighted source material.
docker exec "$NAME" ffmpeg -hide_banner -loglevel error -y \
  -f lavfi -i "testsrc2=size=320x180:rate=12:duration=4" \
  -vf "drawtext=text=Original captions:fontcolor=white:fontsize=20:x=95:y=145" \
  -c:v libx264 -pix_fmt yuv420p /tmp/smoke-source.mp4
docker cp "$NAME:/tmp/smoke-source.mp4" "$DIR/source.mp4"

curl -fsS --max-time 30 -H "X-Access-Key: $TOKEN" \
  -F "video=@$DIR/source.mp4" \
  -F "clip_count=1" -F "clip_length=20" \
  -F "layout=blur" -F "captions=none" \
  -F "brand_name=Test Studio" -F "rights=owned" \
  "$URL/api/jobs" > "$DIR/submission.json"

id="$(python - "$DIR/submission.json" <<'PY'
import json, sys
job = json.load(open(sys.argv[1]))
assert job["status"] == "queued", job
print(job["id"])
PY
)"

finished=0
for _ in $(seq 1 100); do
  curl -fsS --max-time 5 -H "X-Access-Key: $TOKEN" \
    "$URL/api/jobs/$id" > "$DIR/status.json"
  state="$(python - "$DIR/status.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))["status"])
PY
)"
  if [[ "$state" == "completed" ]]; then
    finished=1
    break
  elif [[ "$state" == "failed" || "$state" == "interrupted" ]]; then
    echo "Job failed:"
    cat "$DIR/status.json"
    exit 1
  fi
  sleep 3
done
test "$finished" = "1"
docker exec "$NAME" sh -c 'test -f "/data/$1/job.json" && test ! -e "/data/$1/source.mp4"' sh "$id"
python -c 'import json,sys; assert json.load(open(sys.argv[1]))["source_available"] is False' "$DIR/status.json"

curl -fsS --max-time 40 -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/files/clip_01.mp4" -o "$DIR/clip_01.mp4"
test -s "$DIR/clip_01.mp4"

# Confirm private thumbnail generation works and returns real JPEG bytes.
code="$(curl -sS -o /dev/null -w '%{http_code}' \
  "$URL/api/jobs/$id/thumbnails/clip_01.mp4")"
test "$code" = "401"
curl -fsS --max-time 45 -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/thumbnails/clip_01.mp4" -o "$DIR/clip_01.jpg"
python - "$DIR/clip_01.jpg" <<'PY'
import sys
from pathlib import Path
payload = Path(sys.argv[1]).read_bytes()
assert len(payload) > 1000, len(payload)
assert payload[:3] == b"\xff\xd8\xff", "Thumbnail is not a JPEG"
print("A real rendered video thumbnail was generated.")
PY
curl -fsS --max-time 20 -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/thumbnails/clip_01.mp4" -o "$DIR/clip_01_cached.jpg"
cmp "$DIR/clip_01.jpg" "$DIR/clip_01_cached.jpg"
code="$(curl -sS -H "X-Access-Key: $TOKEN" -o /dev/null -w '%{http_code}' \
  "$URL/api/jobs/$id/thumbnails/clip_99.mp4")"
test "$code" = "404"
# Create a new focused version of a finished clip, without overwriting the old MP4.
cp "$DIR/clip_01.mp4" "$DIR/original-copy.mp4"
code="$(curl -sS -o /dev/null -w '%{http_code}' \
  -F "clip_file=clip_01.mp4" -F "focus=left" -F "rights_confirmed=true" \
  "$URL/api/jobs/$id/reframe")"
test "$code" = "401"
code="$(curl -sS -H "X-Access-Key: $TOKEN" -o /dev/null -w '%{http_code}' \
  -F "clip_file=clip_01.mp4" -F "focus=right" -F "rights_confirmed=false" \
  "$URL/api/jobs/$id/reframe")"
test "$code" = "400"
code="$(curl -sS -H "X-Access-Key: $TOKEN" -o /dev/null -w '%{http_code}' \
  -F "clip_file=clip_01.mp4" -F "focus=left" -F "rights_confirmed=true" \
  "$URL/api/jobs/$id/reframe")"
test "$code" = "409"
curl -fsS -H "X-Access-Key: $TOKEN" \
  -F "clip_file=clip_01.mp4" -F "focus=left" -F "rights_confirmed=true" -F "video=@$DIR/source.mp4" \
  "$URL/api/jobs/$id/reframe" > "$DIR/reframe.json"
python - "$DIR/reframe.json" <<'PY'
import json,sys
response=json.load(open(sys.argv[1]))
assert response["status"] == "queued", response
assert response["file"] == "clip_01_focus_left_01.mp4", response
PY
focused=0
for _ in $(seq 1 90); do
  curl -fsS -H "X-Access-Key: $TOKEN" "$URL/api/jobs/$id" > "$DIR/status.json"
  state="$(python - "$DIR/status.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1])).get("reframe", {}).get("status", "pending"))
PY
)"
  if [[ "$state" == "ready" ]]; then
    focused=1
    break
  elif [[ "$state" == "failed" ]]; then
    cat "$DIR/status.json"
    exit 1
  fi
  sleep 2
done
test "$focused" = "1"
curl -fsS -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/files/clip_01.mp4" -o "$DIR/original-after.mp4"
cmp "$DIR/original-copy.mp4" "$DIR/original-after.mp4"
curl -fsS -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/files/clip_01_focus_left_01.mp4" -o "$DIR/clip_01_focus_left_01.mp4"
test -s "$DIR/clip_01_focus_left_01.mp4"
curl -fsS -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/thumbnails/clip_01_focus_left_01.mp4" \
  -o "$DIR/clip_focus_thumb.jpg"
test -s "$DIR/clip_focus_thumb.jpg"
python - "$DIR/status.json" <<'PY'
import json,sys
job=json.load(open(sys.argv[1]))
assert len(job["clips"]) == 2, job
assert job["clips"][0]["file"] == "clip_01.mp4"
assert job["clips"][1]["file"] == "clip_01_focus_left_01.mp4"
assert job["clips"][1]["technical"]["verified"] is True
PY

curl -fsS --max-time 40 -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$id/files/shorts_factory_export.zip" -o "$DIR/export.zip"
test -s "$DIR/export.zip"

python - "$DIR/export.zip" "$DIR/status.json" <<'PY'
import json, sys, zipfile
job = json.load(open(sys.argv[2]))
assert len(job["clips"]) == 2, job
assert job["review"]["monetization_guaranteed"] is False
assert job["clips"][0]["technical"]["verified"] is True
assert job["brand_id"] == "bajo-mundo"
with zipfile.ZipFile(sys.argv[1]) as zipped:
    assert "clip_01.mp4" in zipped.namelist()
    assert "clip_01_focus_left_01.mp4" in zipped.namelist()
    assert "clips.json" in zipped.namelist()
print("Authenticated upload, video processing, MP4 download and ZIP export passed.")
PY

docker exec "$NAME" ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height -of csv=p=0 \
  "/data/$id/outputs/clip_01.mp4" > "$DIR/dimensions.txt"
grep -Fxq "1080,1920" "$DIR/dimensions.txt"

# Full-length branding uses the SAME full synthetic source and does not cut scenes.
code="$(curl -sS -o /dev/null -w '%{http_code}' \
  -F "video=@$DIR/source.mp4" -F "rights_acknowledged=true" \
  "$URL/api/brand-only")"
test "$code" = "401"
# The automatic path needs only the source and chosen style. Do not silently
# approve a paused review in this test: any such pause is now a regression.
curl -fsS -H "X-Access-Key: $TOKEN" \
  -F "video=@$DIR/source.mp4" -F "brand_id=bajo-mundo" \
  -F "logo_position=top_right" \
  -F "logo_size=33" -F "logo_opacity=90" \
  -F "subtitle_mode=none" -F "subtitle_style=show" \
  -F "follow_banner=true" -F "performance_permission=unknown" \
  -F 'cleanup_regions=[{"x":5,"y":5,"w":20,"h":10}]' \
  -F "auto_cleanup=true" \
  -F "rights=unknown" -F "audio_rights=unknown" \
  "$URL/api/brand-only" > "$DIR/brand-submit.json"
brand_id="$(python - "$DIR/brand-submit.json" <<'PY'
import json,sys
job=json.load(open(sys.argv[1]))
assert job["mode"] == "brand_only"
assert job["source_available"] is False
assert job["brand_id"] == "bajo-mundo"
assert job["logo_size"] == 33
assert job["logo_opacity"] == 90
print(job["id"])
PY
)"
full_done=0
for _ in $(seq 1 90); do
  curl -fsS -H "X-Access-Key: $TOKEN" "$URL/api/jobs/$brand_id" > "$DIR/brand-job.json"
  brand_state="$(python - "$DIR/brand-job.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))["status"])
PY
)"
  if [[ "$brand_state" == "completed" ]]; then
    full_done=1
    break
  elif [[ "$brand_state" == "awaiting_review" || "$brand_state" == "failed" ]]; then
    cat "$DIR/brand-job.json"
    exit 1
  fi
  sleep 2
done
test "$full_done" = "1"
python - "$DIR/brand-job.json" <<'PY'
import json,sys
job=json.load(open(sys.argv[1]))
assert job["mode"] == "brand_only"
assert job["workflow_mode"] == "automatic"
assert job["download_ready"] is True
assert not job["review_approved"], "Automatic delivery must not invent a user approval"
assert job["zip_file"] is None, "Do not duplicate MP4 storage for batch branding"
assert len(job["clips"]) == 1
assert job["clips"][0]["technical"]["verified"]
assert job["clips"][0]["technical"]["full_length"]
assert job["clips"][0]["technical"]["follow_banner"]
applied = job["cleanup_regions_applied"]
assert 1 <= len(applied) <= 48, applied
assert job["clips"][0]["technical"]["cleanup_region_count"] == len(applied)
# A manual box now supplements automatic detection. It must remain covered,
# even when the complete scan detects more areas or merges overlapping boxes.
assert any(box["x"] <= 5 and box["y"] <= 5 and box["x"] + box["w"] >= 25
           and box["y"] + box["h"] >= 15 for box in applied), applied
assert job["clips"][0]["technical"]["cleanup_mode"] == "deep"
assert job["source_scan"]["mode"] == "deep"
assert job["source_scan"]["sampled_frames"] == 8, job["source_scan"]
assert job["clips"][0]["technical"]["auto_cleanup_requested"] is True
assert job["cleanup_status"] == "needs_visual_review"
assert job.get("source_scan") is not None
assert job["clips"][0]["technical"]["logo_added"]
assert job["clips"][0]["technical"]["logo_size"] == 33
assert job["clips"][0]["captions"] is False
assert job["review"]["monetization_guaranteed"] is False
assert job["clips"][0]["captions"] is False
assert abs(job["clips"][0]["length"] - 4) < 1.0
PY
curl -fsS -H "X-Access-Key: $TOKEN" \
  "$URL/api/jobs/$brand_id/files/clip_01.mp4" -o "$DIR/brand-full.mp4"
docker exec "$NAME" ffprobe -v error -show_entries \
  format=duration:stream=codec_type,width,height -of json \
  "/data/$brand_id/outputs/clip_01.mp4" > "$DIR/brand-probe.json"
python - "$DIR/brand-probe.json" <<'PY'
import json,sys
media=json.load(open(sys.argv[1]))
video=next(x for x in media["streams"] if x["codec_type"]=="video")
assert (video["width"],video["height"])==(320,180),video
assert abs(float(media["format"]["duration"])-4)<.6
PY

# Existing saved video can create a fresh independent rebrand job.
code="$(curl -sS -o /dev/null -w '%{http_code}' \
 -F "source_rights_confirmed=true" "$URL/api/jobs/$brand_id/clean-rebrand")"
test "$code" = "401"
code="$(curl -sS -o /dev/null -w '%{http_code}' -H "X-Access-Key: $TOKEN" \
 -F "source_rights_confirmed=false" "$URL/api/jobs/$brand_id/clean-rebrand")"
test "$code" = "400"
curl -fsS -H "X-Access-Key: $TOKEN" \
 -F "source_rights_confirmed=true" -F "auto_cleanup=true" -F "video=@$DIR/source.mp4" \
 "$URL/api/jobs/$brand_id/clean-rebrand" > "$DIR/rebrand-submit.json"
rebrand_id="$(python - "$DIR/rebrand-submit.json" <<'PY'
import json,sys
j=json.load(open(sys.argv[1]))
assert j["source_job_id"]
assert j["brand_id"] == "bajo-mundo"
assert j["auto_cleanup"] is True
print(j["id"])
PY
)"
test "$rebrand_id" != "$brand_id"
rebrand_ok=0
for _ in $(seq 1 100); do
  curl -fsS -H "X-Access-Key: $TOKEN" \
    "$URL/api/jobs/$rebrand_id" > "$DIR/rebrand-job.json"
  state="$(python - "$DIR/rebrand-job.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))["status"])
PY
)"
  if [[ "$state" == "completed" ]]; then
    rebrand_ok=1; break
  elif [[ "$state" == "awaiting_review" || "$state" == "failed" ]]; then
    cat "$DIR/rebrand-job.json"; exit 1
  fi
  sleep 2
done
test "$rebrand_ok" = "1"
python - "$DIR/rebrand-job.json" <<'PY'
import json,sys
j=json.load(open(sys.argv[1]))
assert j["clips"][0]["technical"]["verified"]
assert j["source_scan"]["requires_confirmation"] is True
assert j["clips"][0]["technical"]["auto_cleanup_requested"] is True
assert j["clips"][0]["technical"]["full_length"]
PY
test -s "$DIR/brand-full.mp4"

# Existing subtitles remain while graphic removal and the banner stay independent.
source_size="$(wc -c < "$DIR/source.mp4" | tr -d ' ')"
upload="$(curl -fsS -H "X-Access-Key: $TOKEN" \
  -F "filename=captioned.mp4" -F "size=$source_size" "$URL/api/video-uploads")"
upload_id="$(python -c 'import json,sys; print(json.load(sys.stdin)["upload_id"])' <<< "$upload")"
upload_url="$URL/api/video-uploads/$upload_id?offset=0"
for _ in 1 2; do
  curl -fsS -H "X-Access-Key: $TOKEN" -H 'Content-Type: application/octet-stream' \
    -X PUT --data-binary @"$DIR/source.mp4" \
    "$upload_url" > "$DIR/upload-progress.json"
  python -c 'import json,sys; assert json.load(open(sys.argv[1]))["offset"] == int(sys.argv[2])' \
    "$DIR/upload-progress.json" "$source_size"
done
curl -fsS -H "X-Access-Key: $TOKEN" \
  -F "upload_id=$upload_id" -F "rights_acknowledged=true" \
  -F "subtitle_mode=auto" -F "follow_banner=true" -F "auto_cleanup=true" \
  -F "cleanup_authorized=true" \
  -F "keep_existing_text=true" "$URL/api/brand-only" > "$DIR/existing-text-submit.json"
existing_text_id="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$DIR/existing-text-submit.json")"
for _ in $(seq 1 45); do
  curl -fsS -H "X-Access-Key: $TOKEN" \
    "$URL/api/jobs/$existing_text_id" > "$DIR/existing-text.json"
  state="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["status"])' "$DIR/existing-text.json")"
  if [[ "$state" == "completed" || "$state" == "failed" || "$state" == "awaiting_review" ]]; then break; fi
  sleep 2
done
python - "$DIR/existing-text.json" <<'PY'
import json, sys
job = json.load(open(sys.argv[1]))
assert job["status"] == "completed", job
assert job["source_available"], "The private source remains editable until the final save"
technical = job["clips"][0]["technical"]
assert technical["logo_added"]
assert not technical["captions_added"]
assert technical["follow_banner"]
assert technical["auto_cleanup_requested"]
assert job["source_scan"]["remove_text"] is False
assert job["source_scan"]["remove_graphics"] is True
PY
docker exec "$NAME" sh -c '
  for workspace in /tmp/shorts-factory-inputs-*; do
    test ! -e "$workspace/$1.mp4" || exit 1
  done
' sh "$upload_id"
curl -fsS -c "$DIR/media.cookies" -H "X-Access-Key: $TOKEN" \
  -X POST "$URL/api/media-session" -o /dev/null
range_status="$(curl -sS -b "$DIR/media.cookies" -H 'Range: bytes=0-511' \
  -o "$DIR/export-prefix.mp4" -w '%{http_code}' \
  "$URL/api/jobs/$existing_text_id/files/clip_01.mp4?inline=true")"
test "$range_status" = "206"
test "$(wc -c < "$DIR/export-prefix.mp4")" -eq 512

# OCR suggestions require authentication and never modify the source.
curl -fsS --max-time 90 -H "X-Access-Key: $TOKEN" \
  -F "video=@$DIR/source.mp4" "$URL/api/cleanup/suggest" > "$DIR/suggestions.json"
python - "$DIR/suggestions.json" <<'PY'
import json,sys
data=json.load(open(sys.argv[1]))
assert data["requires_confirmation"] is True
assert isinstance(data["regions"], list)
PY

# Real cleanup still-frame rendering must differ from the old logo frame.
python - "$DIR/cleanup-frame.jpg" <<'PY'
import sys
from PIL import Image,ImageDraw
image=Image.new("RGB",(500,700),(22,62,205))
ImageDraw.Draw(image).rectangle((60,70,190,150), fill=(235,25,15))
image.save(sys.argv[1],quality=94)
PY
test "$(curl -sS -o /dev/null -w '%{http_code}' \
  -F "frame=@$DIR/cleanup-frame.jpg" \
  "$URL/api/cleanup/preview")" = "401"
test "$(curl -sS -H "X-Access-Key: $TOKEN" -o /dev/null -w '%{http_code}' \
  -F "frame=@$DIR/cleanup-frame.jpg" \
  -F 'cleanup_regions=[{"x":10,"y":9,"w":34,"h":14}]' \
  "$URL/api/cleanup/preview")" = "400"
curl -fsS -H "X-Access-Key: $TOKEN" \
  -F "frame=@$DIR/cleanup-frame.jpg" \
  -F 'cleanup_regions=[{"x":10,"y":9,"w":34,"h":14}]' \
  -F "cleanup_authorized=true" \
  -F "brand_id=bajo-mundo" \
  "$URL/api/cleanup/preview" -o "$DIR/cleanup-after.jpg"
python - "$DIR/cleanup-frame.jpg" "$DIR/cleanup-after.jpg" <<'PY'
import sys
from PIL import Image
with Image.open(sys.argv[1]) as before, Image.open(sys.argv[2]) as after:
    assert after.size == (500,700)
    red=before.getpixel((110,105))
    corrected=after.getpixel((110,105))
    assert red[0]>red[2]+70,(red,corrected)
    assert corrected[2]>corrected[0],(red,corrected)
PY
# Convert-only uses chunked inputs and produces MP3/MP4 without studio jobs.
docker exec "$NAME" ffmpeg -hide_banner -loglevel error -nostdin -y \
  -i /tmp/smoke-source.mp4 -f lavfi -i "sine=frequency=660:duration=4" \
  -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -t 4 /tmp/converter-source.mp4
docker cp "$NAME:/tmp/converter-source.mp4" "$DIR/converter-source.mp4"
python - "$URL" "$TOKEN" "$DIR" <<'PY'
import json,os,subprocess,sys,time
from pathlib import Path
import httpx
base,password,directory=sys.argv[1:]
root=Path(directory)
source=root/"converter-source.mp4"
with httpx.Client(base_url=base,headers={"X-Access-Key":password},timeout=120) as client:
    config=client.get('/clipconvert/api/config').json()
    assert config['max_duration_seconds']==10800,config
    assert config['max_upload_bytes']>=8192*1024*1024,config
    before={j['id'] for j in client.get('/api/jobs').json()['jobs']}
    for fmt in ('mp3','mp4'):
        start=client.post('/clipconvert/api/video-uploads',data={'filename':source.name,'size':source.stat().st_size})
        assert start.status_code==201,start.text
        staged=start.json()['upload_id']
        offset=0
        with source.open('rb') as input_file:
            while chunk:=input_file.read(config['chunk_bytes']):
                part=client.put(f'/clipconvert/api/video-uploads/{staged}?offset={offset}',content=chunk)
                offset+=len(chunk)
                assert part.status_code==200 and part.json()['offset']==offset,part.text
        submit=client.post('/clipconvert/api/upload-complete',data={
            'upload_id':staged,'format':fmt,'quality':0 if fmt=='mp4' else 128,'rights_confirmed':'true'})
        assert submit.status_code==202,submit.text
        jid=submit.json()['id']
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            job=client.get('/clipconvert/api/jobs/'+jid).json()
            if job['state'] in ('ready','error','stopped'):break
            time.sleep(.25)
        assert job['state']=='ready',job
        prepared=client.post('/clipconvert/api/downloads/prepare',json={'url':'/api/download/'+jid})
        assert prepared.status_code==200,prepared.text
        receipt=prepared.json()
        transfer=client.get(receipt['download_url'])
        assert transfer.status_code==200 and 'attachment' in transfer.headers['content-disposition']
        saved=root/('converted-only.'+fmt)
        with saved.open('wb') as target:
            target.write(transfer.content);target.flush();os.fsync(target.fileno())
        media=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-show_format',
                                        '-of','json',str(saved)],capture_output=True,check=True).stdout)
        assert abs(float(media['format']['duration'])-4)<.6,media
        assert any(s['codec_type']=='audio' for s in media['streams']),media
        if fmt=='mp4':
            video=next(s for s in media['streams'] if s['codec_type']=='video')
            assert (video['width'],video['height'])==(320,180),video
        else:
            assert not any(s['codec_type']=='video' for s in media['streams'])
        confirmed=client.post(receipt['confirm_url'],json={'token':receipt['token'],'bytes':saved.stat().st_size})
        assert confirmed.status_code==200,confirmed.text
        assert client.get('/clipconvert/api/jobs/'+jid).json()['state']=='downloaded'
        assert client.get('/clipconvert/api/download/'+jid).status_code==404
    assert {j['id'] for j in client.get('/api/jobs').json()['jobs']}==before
print('Convert-only MP3/MP4 chunk upload, final media, save and deletion passed.')
PY

# The mounted converter uses the studio login; a saved export is removed only
# after acknowledgement. Run this after all reframe/source checks above.
python - "$URL" "$TOKEN" "$id" <<'PY'
import http.cookiejar
import io
import json
import sys
import urllib.error
import urllib.request
import zipfile

base, password, job_id = sys.argv[1:]
browser = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def request(path, method="GET", payload=None, key=False, status=200):
    headers = {"X-Access-Key": password} if key else {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        response = browser.open(req, timeout=45)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        body = response.read()
        assert response.status == status, (path, response.status, body[:300])
        return body

assert b'id="converterFrame"' in request("/convert")
request("/clipconvert/api/health", status=401)
request("/api/media-session", method="POST", key=True, status=204)
health = json.loads(request("/clipconvert/api/health"))
assert health["status"] == "ok", health
assert "confirmed_download_cleanup" in health["features"], health
assert b'data-base-path="/clipconvert"' in request("/clipconvert/")

job_path = f"/api/jobs/{job_id}"
before = json.loads(request(job_path, key=True))
assert before["available_exports"] == 2, before
receipt = json.loads(request(job_path + "/downloads", method="POST",
                             payload={"filename": "clip_01.mp4"}, status=201))
request(receipt["confirm_url"], method="POST", payload={}, status=409)
saved_bytes = request(receipt["download_url"])
assert len(saved_bytes) == receipt["bytes"]
assert json.loads(request(job_path, key=True))["available_exports"] == 2
saved = json.loads(request(receipt["confirm_url"], method="POST", payload={}))
assert saved["saved_files"] == ["clip_01.mp4"], saved
assert saved["job"]["available_exports"] == 1, saved
assert saved["job"]["status"] == "completed", saved
request(job_path + "/files/clip_01.mp4", status=404)
assert request(job_path + "/files/clip_01_focus_left_01.mp4")
assert json.loads(request(receipt["confirm_url"], method="POST", payload={}))[
    "already_confirmed"] is True
with zipfile.ZipFile(io.BytesIO(request(job_path + "/files/shorts_factory_export.zip"))) as archive:
    assert "clip_01.mp4" not in archive.namelist()
    assert "clip_01_focus_left_01.mp4" in archive.namelist()
print("Mounted ClipConvert authentication and confirmed-save cleanup passed.")
PY

# Open access is explicit and reversible. Keep the same saved password while
# checking that a fresh client needs no login for the studio or converter.
docker rm -f "$NAME" >/dev/null
docker run -d --name "$NAME" -p 127.0.0.1:18781:8080 \
  -e APP_PASSWORD="$TOKEN" -e APP_REQUIRE_PASSWORD=false -e HOSTED_MODE=1 \
  -e WHISPER_MODEL=tiny -v "$VOLUME":/data shorts-factory-test >/dev/null
ready=0
for _ in $(seq 1 30); do
  if curl -fsS --max-time 3 "$URL/healthz" >/dev/null 2>&1; then
    ready=1; break
  fi
  sleep 1
done
test "$ready" = "1"
python - "$URL" "$brand_id" <<'PY'
import sys
import httpx
base,job_id=sys.argv[1:]
with httpx.Client(base_url=base,timeout=60) as client:
    config=client.get('/api/config').json()
    assert config['protected'] is False and config['needs_setup'] is False,config
    for path in ('/convert','/api/jobs','/api/brands','/clipconvert/','/clipconvert/api/config'):
        response=client.get(path)
        assert response.status_code==200,(path,response.status_code,response.text[:200])
    assert client.post('/api/media-session').status_code==204
    path=f'/api/jobs/{job_id}'
    before=client.get(path).json()
    assert before['download_ready'] and before['source_available'],before
    prepared=client.post(path+'/downloads',json={'filename':'clip_01.mp4'})
    assert prepared.status_code==201,prepared.text
    receipt=prepared.json()
    assert client.post(receipt['confirm_url'],json={}).status_code==409
    transferred=client.get(receipt['download_url'])
    assert transferred.status_code==200 and len(transferred.content)==receipt['bytes']
    assert client.get(path).json()['source_available']
    confirmed=client.post(receipt['confirm_url'],json={})
    assert confirmed.status_code==200,confirmed.text
    assert confirmed.json()['job']['available_exports']==0
    assert confirmed.json()['job']['source_available'] is False
    assert client.get(path+'/files/clip_01.mp4').status_code==404
print('Password-free studio, converter and confirmed-save cleanup passed.')
PY
echo "Shorts Factory container smoke test passed."
