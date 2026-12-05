# Shorts Factory

**Paste a video link → save your finished, branded video.** A standalone, self-hosted editing studio with full-video branding and vertical Shorts, built for the GitHub repository customerservice-prog/Shorts-Factory.

## Features

- Drag-and-drop video upload: MP4, MOV, MKV, WEBM, M4V
- Brand full-length videos, including one-hour recordings up to 8 GB per file by default
- Automatically convert 1–20 supported YouTube/Facebook links and apply the same full-video logo, cleanup, caption and banner settings; only the final branded exports are offered for download
- Simple automatic flow: paste a link, select **Create finished video**, wait, and download the final MP4. Cleanup and captions never require a review step in this flow; advanced controls stay collapsed.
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
- From the main `/convert` screen, choose **Bulk brand · up to 500 links**, or paste 21–500 links into **Convert + brand** and continue. The original list transfers locally to the top-level converter without submitting jobs, with MP4 and Bajo Mundo TV selected. Choose a folder and confirm media rights before starting. A submitted batch now has a direct recovery URL; the branded landing page can also reopen an unfinished branded batch from local conversion history if the tab's recovery marker was lost. Reopening does not resubmit videos, and a remembered folder is reused only when browser permission allows it. Full studio cleanup/captions/banner remain limited to 20 links; bulk branding preserves existing source graphics and audio.
- On Multiple links, enable **Brand every video with Bajo Mundo TV** to select MP4 and apply the existing original logo throughout each of up to 500 distinct authorized source videos. Each verified branded export follows the same artist-folder automatic save, confirmed deletion, durable queue, cancellation, storage pause and retry workflow. Plain MP3/MP4 conversion remains unchanged. Branded MP4s require video re-encoding; source access restrictions still apply, and a failed render never becomes an unbranded ready download. The API accepts `branding: "bajo-mundo"` for MP4 batches (default `"none"`).
- Choose **Convert only · MP3 or MP4** for recordings up to three hours from a supported link or an uploaded file. This path skips studio cleanup, logos, captions and banners. Large files use chunked uploads, up to the configured 8 GB ceiling and available processing space.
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
2. Set **APP_PASSWORD** to a strong unique password for private access. Password protection is enabled by default, and Railway rejects uploads when the password is missing. To deliberately open a temporary studio without a login, set **APP_REQUIRE_PASSWORD=false**. This opens studio APIs, playback, downloads and the embedded converter to anyone with the URL; it preserves the stored password. Set **APP_REQUIRE_PASSWORD=true** and redeploy when enabling private access or connecting your own domain. A domain change alone does not toggle this setting.
3. Attach a **persistent volume mounted at /data** for exports, job history, brand profiles, and the downloaded Whisper model.
4. For CPU transcription and HD video encoding, allocate enough CPU/RAM; aim for **at least 2 GB RAM and 2 vCPU**, depending on the model and source resolution. Jobs can take minutes on smaller services.
5. Set optional variables such as MAX_UPLOAD_MB=750, MAX_FULL_UPLOAD_MB=8192, WHISPER_MODEL=base, WHISPER_THREADS=2, WORKERS=1, JOB_TTL_HOURS=48, and FFMPEG_CRF=22.
6. Use Railway's generated HTTPS domain. /healthz reports the web app and FFmpeg presence.

IMPORTANT: Railway and storage can incur hosting costs. No paid AI API is needed, but the hosting itself is not necessarily free.

## Technical overview

- FastAPI serves the SPA and manages uploads/jobs. With the default password protection enabled, APIs require X-Access-Key when APP_PASSWORD is configured. An explicit APP_REQUIRE_PASSWORD=false deploy opens access without changing the saved password.
- A single in-process worker runs Faster Whisper for speech transcription and scores sentence-bounded candidate windows using word density, strong openings, thematic words, punctuation and overlap reduction.
- FFmpeg creates vertical videos, branding, subtitles and normalized audio.
- Full-video working sources and stage checkpoints live privately in each job's `.work` directory under DATA_DIR. They remain available during processing and review, and are removed after the final export is confirmed saved. Link jobs can retrieve their original URL again after saving; an uploaded source must be selected again once its temporary copy is removed. Finished exports live under DATA_DIR (default ./data, production /data).
- Choose **Already has subtitles or text** to keep on-screen wording and skip added captions and automatic text cleanup. Graphic-logo removal and the follow banner remain independent choices. A batch can use the setting for individual files.
- Full-length uploads use separate requests for each part. Railway can close an individual upload request after five minutes.
- Opening the studio with the access key authorizes media playback and downloads. Playback and large MP4 downloads can use HTTP byte ranges.
- Processing jobs run locally. Durable full-video jobs resume after an app restart; legacy highlight/reframe jobs can require a retry.
- Full-video editing accepts uploads or supported public YouTube/Facebook links. Link jobs download their own private temporary source, then run the same branding pipeline in the same worker. There is no intermediate download/upload step or separate converter job. Full duration and original audio are preserved. The standalone ClipConvert tools remain available for conversions that do not need studio processing.
- Deep cleanup is the default when automatic cleanup is enabled. It samples 8–60 frames across the whole timeline, prioritizing the start, end and middle within a bounded analysis budget. OCR includes a bright-letter pass for shadowed captions; temporal graphic detection includes persistent nontext badges supported by background motion. Automatic processing chooses bounded, nonoverlapping repairs and preserves uncertain scene content. Optional findings explain skipped areas without interrupting rendering. Explicit manual regions remain authoritative.
- Deep repair uses bounded contextual bitmap patches before cropping, new logos, captions and banners. A color-aware pass continues compatible edges only when sampled surrounding picture supports them. Small codec noise is ignored by the confidence checks, while uncertain texture keeps the original bitmap resolution and estimate. Corners without clean opposite edges retain the original bitmap repair. Only the repair patches are resized; the rest of the image keeps its source resolution. Standard mode retains the lighter rectangular interpolation. Neither method can recover the actual scenery hidden behind a logo or guarantee detection of every changing graphic. Manual cleanup and processed previews remain available for difficult areas.
- Marking the channel logo as already embedded protects its configured position and size from automatic repair and skips a duplicate overlay. Conservative template matching can also recognize distinctive saved logos in another corner. Detection suggestions honor these exemptions; animated, translucent or arbitrarily placed logos can still need manual review. Explicit manual boxes override automatic protection.
- Long-recording speech analysis uses temporary ten-minute audio chunks with overlapping boundaries and source-relative timestamps. It reports progress and checks link cancellation between chunks and speech segments. The original audio is retained in the final video.
- Link extraction uses the embedded converter's URL validation, size-aware media selection, public extraction fallbacks and provider-specific errors. For recordings over 15 minutes, Auto prefers at most 1080p/30 fps when available and can choose a smaller stream to fit available temporary and output disk space. Planning includes separate video/audio streams, merge overhead and the branded output. Missing stream fragments fail instead of silently producing a partial recording. Both container and video duration and expected audio are verified before branding. Private/sign-in-restricted media still requires an original file upload. Link sources retain the existing four-hour maximum and `MAX_FULL_UPLOAD_MB`; the main uploader retains its 8 GB default ceiling, subject to available processing space.
- Full-video jobs persist their queue record and completed download, analysis, caption and render stages. On restart, queued/active jobs resume from the available private source and validated checkpoints. The render checkpoint includes the cleanup renderer revision, actual applied masks and subtitle/logo/banner content, so recovered analysis or an updated repair algorithm cannot reuse an outdated render. Failed and cancelled media are cleaned up; finished/review inputs are held until confirmed saving. Interrupted jobs from older releases still require their source again.
- Studio media stays available until a confirmed save. A prepared download receipt identifies the exact output files and versions in that download. Full downloads and sequential byte ranges must complete before confirmation is accepted. Saving one clip removes that clip and its cached thumbnail/ZIP; the other exports and project history remain. ZIP receipts remove only the included files, preserving any newer exports created afterward.
- Large conversion-only MP3/MP4 files save through 16 MB byte ranges. Receipts track complete file coverage and the exact file generation; interrupted, repeated, missing or stale ranges cannot authorize deletion. The chosen local file must close successfully before server cleanup is confirmed.
- ClipConvert media and SQLite state use `DATA_DIR/clipconvert`, separate from studio projects, original logos, and model caches. Converter-specific settings use the `CLIPCONVERT_` prefix. Set `CLIPCONVERT_PREFER_IPV6=1` only when outbound IPv6 is enabled for this service.

### Automatic link-processing API

`POST /api/brand-links` accepts form data with `urls` (one supported link per line, up to 20) and the same branding settings as `/api/brand-only`. Access follows the studio password configuration. Settings include the channel logo, position/size/opacity, caption mode/style, follow banner, existing-text mode, cleanup regions, `cleanup_mode` (`deep`, the default, or `standard`) and crops. `workflow_mode=automatic` is the default: submitting the requested cleanup authorizes that edit, without asserting ownership or a completed rights review. `workflow_mode=review` explicitly opts into the advanced review workflow. Equivalent URLs are deduplicated. The response is HTTP 202 with `{"jobs": [...]}`, containing one independent studio job per source.

Poll the existing `GET /api/jobs/{id}` endpoint. Link jobs include `source_type: "link"`, `source_provider`, `source_url`, `stage`, `progress` and `note`. Their stages progress through `queued`, `converting`, `processing` and `completed`; failures/cancellations are terminal. The processing status adds `downloading` to the existing studio statuses. `download_ready` is true only for a completed job with an available technically verified export. Visual advisories do not block automatic delivery or claim the user approved the result. Only final exports appear in `clips` and use the existing download-receipt endpoints.

`POST /api/jobs/{id}/cancel` requests cancellation of a full-video link/upload job or discards its pending review. Queued jobs stop immediately; running jobs expose `cancel_requested: true` until cleanup finishes and the status becomes `cancelled`. Final exports continue to require a completed download followed by save confirmation before server-side removal.

## Copyright and monetization

This tool edits videos; it **does not grant permission to republish a podcast, interview, music, or video**. Cropping, shortening, subtitling, logo overlays, or changing speed generally do not by themselves make reused material original or eligible for monetization. Fair use is fact-specific, and platform rules vary. The rights selector is a reminder, not a legal determination.

For the clearest commercial workflow, use your own content, content you have licensed for the relevant uses, or materials for which you have obtained creator permission. Review generated clips and each platform's current rules before posting.

## Testing

- python -m unittest discover -s tests -v
- python -m py_compile app.py pipeline.py link_pipeline.py
- node --check static/app.js

Tests cover clip selection, captions, branding, source validation, cancellation/restart cleanup and confirmed-save deletion. Real FFmpeg/OCR fixtures verify that Deep removes complete colored badges and captions that change near the end while preserving unmasked content. Edge-repair tests compare average, worst-frame and temporal error against known clean frames, including moving edges, color-only boundaries, grain and repeating textures, corner masks and inactive time windows. A complete 3,600-second low-resolution fixture verifies conversion, branding, timed cleanup during the final two seconds, preservation before that cleanup window, the last video frame, non-silent original audio at 3,599 seconds and full duration. Save-confirmation tests verify temporary-source deletion. Speech tests decode real bounded chunks and use a stub recognizer to verify global timestamps, boundary deduplication and cancellation cleanup. Live provider access, live-browser saving and Whisper speech accuracy require separate representative recordings. `scripts/acceptance_hour.py` performs an opt-in synthetic 60-minute 1080p/30-fps pipeline, ranged-save and deletion benchmark; it does not run in routine CI or establish live provider access.

`scripts/acceptance_conversion.py --source synthetic.mp4 --work-dir /tmp/conversion-acceptance` runs the mounted MP3/MP4 conversion-only APIs against a supplied synthetic three-hour video. It verifies complete audio, unchanged copied MP4 video packets, no studio branding jobs, exact saved bytes and confirmed deletion. The source resolution determines whether the run measures timeline correctness or HD processing capacity.

## Operational limitations

- Highlight ranking is a heuristic and can miss a better quote. Always review the clips.
- Full-frame layout preserves interview participants better than a center crop; neither currently performs automatic speaker/face tracking.
- Word timing depends on the accuracy of the Whisper model. Poor audio, overlapping speakers and music can degrade subtitles.
- The persistent queue uses one application process and a shared media-work slot, not a distributed worker service. There is no GPU inference, platform publishing integration or automatic music licensing.
- Batch ZIPs are generated when requested and take temporary space on the server.


## Automatic workflow and optional editing

- Both the basic converter and studio retain ready videos until a confirmed save. Age-based housekeeping is limited to expired metadata, failed/cancelled residue and stale receipts; it never removes a ready unsaved video.
- Deep and Standard repairs support optional `start`/`end` seconds. The detector scopes intermittent/changed-position overlays to observed time windows and consolidates stationary OCR jitter. Bounds are inferred from samples, not certified frame-perfect tracking. Uncertain scene objects remain review candidates.
- Finished-video verification checks sampled output frames for old text/graphics, unchanged repair regions and unexpected changes. Results are `passed` or `needs_review`, include before/after images under the configured access policy and always keep `visual_certified=false`. In automatic mode these are optional details; they never require an approval click. Technical duration/audio/encoding failures still stop the job, and automatic delivery never sets a false user-approval flag.
- The optional editor opens each retained source with its own timed masks and editable captions. Reviewed masks are authoritative; rejected automatic boxes are not silently added back. Once a source plan is reviewed, resolved source-scan candidates do not appear again as new output findings. The final scan still checks actual remnants, picture damage and incomplete analysis. Review decisions belong to the retained original: a replacement upload or fresh link download clears inherited masks, captions and approval. In explicit review mode, replacement edits require review against the new source. Automatic jobs continue without that step; caption timing is checked against the actual duration and regenerated if necessary. SRT/VTT captions can be downloaded. A vocabulary supplies speech-model context without promising recognition accuracy.
- Automatic processing handles extensive, uncertain or incomplete detection without pausing. It skips individual automatic regions over 6% of the frame, limits the chosen automatic set to 12 windows and 12% concurrent coverage, and avoids overlapping repairs or enlarged bounding unions. Skipped or uncertain areas remain unchanged, with advisory details available after completion. Explicit manual selections remain subject to the renderer's existing bounds. Only an explicit `workflow_mode=review` job can pause for editing; old pending-review jobs resume automatically after deployment, and old preset pause switches are ignored.
- Existing subtitles, removal of old logos, new captions and the follow banner are independent choices. Conservative matching can protect a selected detailed logo in another corner; it does not recognize every animated/translucent logo.
- Channel presets persist the complete style, but never URLs, cleanup boxes, source-rights confirmations, or access passwords.
- Optional output-folder saving requires browser permission. The client avoids overwriting existing files and saves completed, technically verified MP4s automatically. Visual advisories do not block saving in automatic mode. It records the completed local write before confirming server cleanup. Failed/cancelled writes do not confirm deletion; failed confirmation can be retried without re-saving the video. Keep the browser open until saving finishes. A normal Download button remains available without choosing an automatic-save folder.
- A single shared producer slot and input-allocation lease prevent a new durable input copy from consuming another video's reserved processing space. Additional file uploads wait visibly and can be stopped. Video duration/upload limits remain subject to actual disk capacity; no unsaved output is discarded to admit new work.
- `/api/studio-status` follows the configured access policy and reports queue/worker state, disk space, available cleanup/speech engines and stalled stages. `/healthz` remains liveness; `/readyz` reports lightweight readiness.

### Editing and recovery API

Routes under the configured access policy include `GET/POST /api/channel-presets`, `DELETE /api/channel-presets/{id}`, `POST /api/jobs/{id}/retry`, `POST /api/jobs/{id}/render`, `GET /api/jobs/{id}/source`, `GET /api/jobs/{id}/captions`, `GET /api/jobs/{id}/captions.srt` (or `.vtt`), and `POST /api/jobs/{id}/review/approve`. These editing controls are optional. Completed-job revisions create a new export with separate receipts; earlier downloads cannot remove a newer revision. In explicit review mode, changing masks through a generic retry requires review; automatic retries continue directly. A replacement upload does not inherit unrelated caption text or cleanup approval, and automatic jobs regenerate captions whose inherited timing is invalid for the current source.

For deployment, merge only after the GitHub workflow passes. `railway.json` gives shutdown a 60-second drain window so the active worker can pause and preserve checkpoints. The next container resumes durable full-video jobs; an interrupted render restarts from its preceding completed stage. Original sources and checkpoints remain temporary and are deleted after the final save. An attached volume still means a brief deployment interruption.
