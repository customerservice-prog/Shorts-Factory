# Shorts Factory

**Paste a video link → save your finished, branded video.** A standalone, self-hosted editing studio with full-video branding and vertical Shorts, built for the GitHub repository customerservice-prog/Shorts-Factory.

## Features

- Drag-and-drop video upload: MP4, MOV, MKV, WEBM, M4V
- Brand full-length videos, including one-hour recordings up to 8 GB per file by default
- Automatically convert 1–20 supported YouTube/Facebook links and apply the same full-video logo, cleanup, caption and banner settings; only the final branded exports are offered for download
- Local speech transcription with Faster Whisper (no paid LLM API key)
- Speech-aware highlight ranking and non-overlapping clip selection
- Choose 1–10 clips, targeting 20, 30, 45 or 60 seconds
- 1080 × 1920 vertical MP4/H.264 exports with AAC audio and loudness normalization
- Two framings: blurred/full-frame interview and center crop
- Animated word-highlight captions (ASS karaoke) or classic captions
- Optional custom logo upload or text watermark
- In-app progress, clip preview, individual downloads and a ZIP batch export
- Private access key, automatic cleanup, and persistent job history (with a volume)
- A dedicated ClipConvert page at `/convert`, with the converter engine running inside the same service at `/clipconvert/`
- Confirmed-save cleanup: finished video files are removed only after the browser saves them successfully, or the user explicitly confirms a native download

**Not included:** automatic posting, social account connections, copyright detection/clearance, ad monetization approval or guaranteed viral highlights. Clip ranking uses local transcription and transparent heuristics, not proprietary engagement-prediction data.

## Run locally

Requires Python 3.11+, Node 22+, FFmpeg with libass and drawtext support, and enough CPU/RAM to render video. The Docker image includes Node and FFmpeg.

1. Clone the repository and install the dependencies:
   
   - python -m venv .venv
   - source .venv/bin/activate (on Windows: .venv\Scripts\activate)
   - pip install -r requirements.txt
2. Set APP_PASSWORD to a long private password (recommended).
3. Start the app with: uvicorn app:app --host 127.0.0.1 --port 8080
4. Open http://127.0.0.1:8080

Or build and run the included Dockerfile:

- docker build -t shorts-factory .
- docker run --rm -p 8080:8080 -v shorts-factory-data:/data -e APP_PASSWORD=change-me shorts-factory

The first transcription may download a Whisper model. Processing runs locally, but downloading the pretrained model initially requires internet access. Videos are never submitted to a paid AI API by this app.

## Deploy on Railway

1. Create a Railway project, add a service from this GitHub repository (branch main). Railway uses Dockerfile via railway.json.
2. Set **APP_PASSWORD** to a strong unique password before allowing visitors to upload files. The app rejects uploads on Railway when this value is missing.
3. Attach a **persistent volume mounted at /data** for exports, job history, brand profiles, and the downloaded Whisper model.
4. For CPU transcription and HD video encoding, allocate enough CPU/RAM; aim for **at least 2 GB RAM and 2 vCPU**, depending on the model and source resolution. Jobs can take minutes on smaller services.
5. Set optional variables such as MAX_UPLOAD_MB=750, MAX_FULL_UPLOAD_MB=8192, WHISPER_MODEL=base, WHISPER_THREADS=2, WORKERS=1, JOB_TTL_HOURS=48, and FFMPEG_CRF=22.
6. Use Railway's generated HTTPS domain. /healthz reports the web app and FFmpeg presence.

IMPORTANT: Railway and storage can incur hosting costs. No paid AI API is needed, but the hosting itself is not necessarily free.

## Technical overview

- FastAPI backend serves the SPA, manages uploads/jobs, and requires X-Access-Key when APP_PASSWORD is configured.
- A single in-process worker runs Faster Whisper for speech transcription and scores sentence-bounded candidate windows using word density, strong openings, thematic words, punctuation and overlap reduction.
- FFmpeg creates vertical videos, branding, subtitles and normalized audio.
- Original video uploads stay in temporary space during processing. To reframe or rebrand a saved job, select the original from your device. Finished exports live under DATA_DIR (default ./data, production /data).
- Choose **Already has subtitles or text** to keep on-screen wording and skip added captions. In full-video mode this also skips the follow banner and automatic text cleanup. A batch can use the setting for individual files.
- Full-length uploads use separate requests for each part. Railway can close an individual upload request after five minutes.
- Opening the studio with the access key authorizes media playback and downloads. Playback and large MP4 downloads can use HTTP byte ranges.
- Processing jobs are local; active jobs interrupted by an app restart cannot be resumed.
- Full-video editing accepts uploads or supported public YouTube/Facebook links. Link jobs download their own private temporary source, then run the same branding pipeline in the same worker. There is no intermediate download/upload step or separate converter job. Full duration and original audio are preserved. The standalone ClipConvert tools remain available for conversions that do not need studio processing.
- Deep cleanup is the default when automatic cleanup is enabled. It samples 8–60 frames across the whole timeline, prioritizing the start, end and middle within a bounded analysis budget. OCR includes a bright-letter pass for shadowed captions; temporal graphic detection includes persistent nontext badges supported by background motion. Complete observed text extents and approved manual areas are merged instead of dropping automatic regions when a manual box exists. Uncertain graphics remain marked for review.
- Deep repair uses bounded contextual bitmap patches before cropping, new logos, captions and banners. Only the repair patches are resized; the rest of the image keeps its source resolution. Standard mode retains the lighter rectangular interpolation. Neither method can recover the actual scenery hidden behind a logo or guarantee detection of every changing graphic. Manual cleanup and processed previews remain available for difficult areas.
- Marking the channel logo as already embedded protects its configured position and size from automatic repair and skips a duplicate overlay. Detection suggestions honor that exemption too. It is a placement exemption, not recognition of every instance of the channel logo; explicit manual boxes still override it.
- Long-recording speech analysis uses temporary ten-minute audio chunks with overlapping boundaries and source-relative timestamps. It reports progress and checks link cancellation between chunks and speech segments. The original audio is retained in the final video.
- Link extraction uses the embedded converter's URL validation, size-aware media selection, public extraction fallbacks and provider-specific errors. For recordings over 15 minutes, Auto prefers at most 1080p/30 fps when available and can choose a smaller stream to fit available temporary and output disk space. Planning includes separate video/audio streams, merge overhead and the branded output. Missing stream fragments fail instead of silently producing a partial recording. Both container and video duration and expected audio are verified before branding. Private/sign-in-restricted media still requires an original file upload. Link sources retain the existing four-hour maximum and `MAX_FULL_UPLOAD_MB`; the main uploader retains its 8 GB default ceiling, subject to available processing space.
- Temporary link sources, download fragments and render intermediates are removed on success, failure and cancellation. Cancellation is observed at the next processing checkpoint. On restart, unfinished link work is marked interrupted and its temporary files are removed; the saved source URL can be submitted again.
- Studio media stays available until a confirmed save. A prepared download receipt identifies the exact output files and versions in that download. Full downloads and sequential byte ranges must complete before confirmation is accepted. Saving one clip removes that clip and its cached thumbnail/ZIP; the other exports and project history remain. ZIP receipts remove only the included files, preserving any newer exports created afterward.
- ClipConvert media and SQLite state use `DATA_DIR/clipconvert`, separate from studio projects, original logos, and model caches. Converter-specific settings use the `CLIPCONVERT_` prefix. Set `CLIPCONVERT_PREFER_IPV6=1` only when outbound IPv6 is enabled for this service.

### Automatic link-processing API

`POST /api/brand-links` accepts authenticated form data with `urls` (one supported link per line, up to 20) and the same branding/rights settings as `/api/brand-only`. Settings include the channel logo, position/size/opacity, caption mode/style, follow banner, existing-text mode, cleanup permission/regions, `cleanup_mode` (`deep`, the default, or `standard`), crops and rights acknowledgements. Equivalent URLs are deduplicated. The response is HTTP 202 with `{"jobs": [...]}`, containing one independent studio job per source.

Poll the existing `GET /api/jobs/{id}` endpoint. Link jobs include `source_type: "link"`, `source_provider`, `source_url`, `stage`, `progress` and `note`. Their stages progress through `queued`, `converting`, `processing` and `completed`; failures/cancellations are terminal. The processing status adds `downloading` to the existing studio statuses. Only verified final exports appear in `clips` and can use the existing download-receipt endpoints.

`POST /api/jobs/{id}/cancel` requests cancellation of an active link job. Queued jobs stop immediately; running jobs expose `cancel_requested: true` until cleanup finishes and the status becomes `cancelled`. Final exports continue to require a completed download followed by save confirmation before server-side removal.

## Copyright and monetization

This tool edits videos; it **does not grant permission to republish a podcast, interview, music, or video**. Cropping, shortening, subtitling, logo overlays, or changing speed generally do not by themselves make reused material original or eligible for monetization. Fair use is fact-specific, and platform rules vary. The rights selector is a reminder, not a legal determination.

For the clearest commercial workflow, use your own content, content you have licensed for the relevant uses, or materials for which you have obtained creator permission. Review generated clips and each platform's current rules before posting.

## Testing

- python -m unittest discover -s tests -v
- python -m py_compile app.py pipeline.py link_pipeline.py
- node --check static/app.js

Tests cover clip selection, captions, branding, source validation, cancellation/restart cleanup and confirmed-save deletion. Real FFmpeg/OCR fixtures verify that Deep removes complete colored badges and captions that change near the end while preserving unmasked content. A complete 3,600-second low-resolution fixture verifies conversion, branding, the last video frame, non-silent original audio at 3,599 seconds, full duration and temporary-source deletion. Speech tests decode real bounded chunks and use a stub recognizer to verify global timestamps, boundary deduplication and cancellation cleanup. Live provider access, high-resolution processing speed and Whisper speech accuracy require a permitted real source.

## Operational limitations

- Highlight ranking is a heuristic and can miss a better quote. Always review the clips.
- Full-frame layout preserves interview participants better than a center crop; neither currently performs automatic speaker/face tracking.
- Word timing depends on the accuracy of the Whisper model. Poor audio, overlapping speakers and music can degrade subtitles.
- No queue persistence across server restarts, GPU support, platform upload integration or automatic brand music licensing.
- Batch ZIPs are generated when requested and take temporary space on the server.
