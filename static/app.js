(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let accessKey = "";
  let config = null;
  let jobs = [];
  let activeJobId = null;
  let selectedJobId = null;
  let layout = "fill";
  let channelProfiles = [];
  let brandPreviewUrl = null;
  let fullVideoPreviewUrl = null;
  let fullVideoPreviewRequest = 0;
  let brandBatchFiles = [];
  let brandBatchBusy = false;
  let batchUploadController = null;
  let brandSourceMode = "file";
  let pipelineCancelBusy = false;
  let linkBatchIds = [];
  let cleanupRegions = [];
  let cleanupSuggestions = [];
  let cleanupVideoUrl = null;
  let cleanupDrag = null;
  let cleanupBeforeImageUrl = null;
  let cleanupAfterImageUrl = null;
  let cleanupRenderRevision = 0;
  let cleanupPreviewBusy = false;
  let currentPreview = null;
  let toastTimer = null;
  let studioUnlocked = false;
  let currentPage = window.location.pathname.replace(/\/$/, "") === "/convert" ? "convert" : "create";
  let converterOpening = null;
  let converterMode = "brand";
  let currentDownload = null;
  let cleanupFileIndex = 0;
  let cleanupRegionsByFile = [];
  let channelPresets = [];
  let presetsLoaded = false;
  let capacityLastChecked = 0;
  let autoSaveState = {enabled:false, jobs:{}};
  let autoSaveStore = null;
  let autoSaveBusy = false;
  let autoSavePaused = false;
  let reviewJobId = null;
  let reviewRegions = [];
  let reviewCandidates = [];
  let selectedReviewCandidate = null;
  let reviewCues = [];
  let reviewCuePage = 0;
  let reviewLoadedId = null;
  let reviewDrag = null;
  let reviewFrameUrls = [];
  let qualityFrameUrls = [];
  let qualityFingerprint = "";

  let renderedResultsKey = "";
  let renderedHistoryKey = "";
  let selectedClipIndex = 0;
  let previewRequestNumber = 0;
  let pendingCompletionId = null;
  let lastDisplayedClipFile = null;
  let lastReframeSeen = null;
  let reframeSubmitting = false;
  // New uploads are the default workspace; saved exports open only on request.
  let showingNewProject = true;
  const thumbs = new Map();
  const pendingThumbs = new Map();
  const pad = (number) => String(number).padStart(2, "0");
  function clock(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const minutes = Math.floor(total / 60);
    return (minutes >= 60 ? Math.floor(minutes / 60) + ":" + pad(minutes % 60) : minutes) + ":" + pad(total % 60);
  }
  function thumbnailKey(jobId, file) { return jobId + "/" + file; }

  async function thumbnailUrl(jobId, filename) {
    const key = thumbnailKey(jobId, filename);
    if (thumbs.has(key)) return thumbs.get(key);
    if (pendingThumbs.has(key)) return pendingThumbs.get(key);
    const work = (async () => {
      const response = await api("/api/jobs/" + encodeURIComponent(jobId) +
        "/thumbnails/" + encodeURIComponent(filename));
      const blob = await response.blob();
      if (!blob.type.includes("image/") || !blob.size) throw new Error("Thumbnail is unavailable");
      const url = URL.createObjectURL(blob);
      thumbs.set(key, url);
      return url;
    })();
    pendingThumbs.set(key, work);
    try { return await work; }
    finally { pendingThumbs.delete(key); }
  }

  function applyThumbnail(image) {
    const jobId = image.dataset.thumbJob;
    const file = image.dataset.clipThumb;
    if (!jobId || !file) return;
    thumbnailUrl(jobId, file).then((url) => {
      if (image.isConnected && image.dataset.thumbJob === jobId && image.dataset.clipThumb === file) {
        image.src = url;
        image.classList.add("thumb-loaded");
      }
    }).catch(() => { if (image.isConnected) image.classList.add("thumb-unavailable"); });
  }
  function hydrateThumbnails(root) {
    root.querySelectorAll("img[data-clip-thumb]").forEach(applyThumbnail);
  }
  function clearVideoPreview() {
    previewRequestNumber++;
    const video = $("featuredVideo");
    video.onerror = null;
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.classList.add("hidden");
    $("featuredPoster").classList.remove("hidden");
    $("stageBackdrop").classList.remove("hidden");
    $("stageLoading").classList.add("hidden");
    $("stagePlayWrap").classList.remove("hidden");
  }

  let sourcePreviewUrl = null;

  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);

  function toast(message) {
    const bar = $("toast");
    bar.textContent = message;
    bar.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => bar.classList.add("hidden"), 6500);
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (accessKey) headers.set("X-Access-Key", accessKey);
    const response = await fetch(path, { ...options, headers, cache: "no-store" });
    if (!response.ok) {
      let message = "Request failed (" + response.status + ")";
      try {
        const body = await response.json();
        message = typeof body.detail === "string" ? body.detail : message;
      } catch (_) {}
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return response;
  }

  async function withVideoUpload(form, file, submit, onProgress = () => {}, signal = undefined, options = {}) {
    const limit = config?.max_full_upload_mb ?? config?.max_upload_mb;
    if (limit && file.size > limit * 1048576) {
      throw new Error(file.name + " exceeds the " + fullVideoLimitLabel() + " limit.");
    }
    const chunkSize = config?.video_upload_chunk_bytes;
    if (!chunkSize || file.size <= chunkSize && !options.stageSmall) {
      form.append("video", file, file.name);
      return submit();
    }
    const metadata = new FormData();
    metadata.append("filename", file.name);
    metadata.append("size", String(file.size));
    let id;
    while (true) {
      try { id = (await (await api("/api/video-uploads", {method: "POST", body: metadata, signal})).json()).upload_id; break; }
      catch (error) {
        if (error.status !== 429 || !options.waitForCapacity || signal?.aborted) throw error;
        $("brandBatchStatus").textContent = "Waiting for temporary processing space before uploading “" + file.name + "”…";
        await waitCancelable(3000, signal);
        await waitForProcessingCapacity(file, signal);
      }
    }
    const path = "/api/video-uploads/" + encodeURIComponent(id);
    try {
      let offset = 0;
      while (offset < file.size) {
        const end = Math.min(offset + chunkSize, file.size);
        const body = file.slice(offset, end);
        for (let attempt = 0; ;) {
          if(signal?.aborted)throw new DOMException("Upload queue stopped.","AbortError");
          try {
            const response = await api(path + "?offset=" + offset, {method: "PUT", body, signal});
            const progress = await response.json();
            if (progress.offset !== end) throw new Error("Upload progress was out of sync.");
            offset = end;
            onProgress(Math.floor(offset * 100 / file.size));
            break;
          } catch (error) {
            if (error.name === "AbortError" || signal?.aborted) throw error;
            if(options.waitForCapacity && [429,507].includes(error.status)){
              $("brandBatchStatus").textContent=error.status===507?
                "Upload paused for space. Save finished videos in My exports; this file will resume automatically. You can stop queued uploads.":
                "Upload paused while another video uses the processing space. This file will resume automatically; you can stop queued uploads.";
              await waitCancelable(3000,signal);continue;
            }
            if (attempt === 2 || error.status === 507 || (error.status && error.status < 500 && error.status !== 408)) throw error;
            await waitCancelable(500 * (++attempt), signal);
          }
        }
      }
      form.append("upload_id", id);
      return await submit();
    } catch (error) {
      await api(path, {method: "DELETE"}).catch(() => {});
      throw error;
    }
  }

  function fullVideoLimitLabel() {
    const limit = config?.max_full_upload_mb ?? config?.max_upload_mb;
    return limit ? (limit >= 1024 && limit % 1024 === 0 ? limit / 1024 + " GB" : limit + " MB") : "";
  }

  const presets = {
    quick: { count: 6, length: "20", captions: "pop" },
    balanced: { count: 5, length: "45", captions: "pop" },
    story: { count: 3, length: "60", captions: "classic" }
  };


  async function loadBrands(selectedId = "bajo-mundo") {
    const response = await api("/api/brands");
    const data = await response.json();
    channelProfiles = data.brands || [];
    const select = $("brandProfile");
    const safe = channelProfiles.some(p => p.id === selectedId) ? selectedId : "bajo-mundo";
    select.replaceChildren();
    for (const brand of channelProfiles) {
      const option = document.createElement("option");
      option.value = brand.id; option.textContent = brand.name;
      select.appendChild(option);
    }
    const custom = document.createElement("option");
    custom.value = "new"; custom.textContent = "+ Add another channel";
    select.appendChild(custom); select.value = safe;
    const batch = $("brandOnlyProfile"), old = batch.value;
    batch.replaceChildren();
    for (const brand of channelProfiles.filter(item => item.logo_url)) {
      const option = document.createElement("option");
      option.value = brand.id; option.textContent = brand.name;
      batch.appendChild(option);
    }
    batch.value = channelProfiles.some(p => p.id === old && p.logo_url) ? old :
      (channelProfiles.some(p => p.id === safe && p.logo_url) ? safe : "bajo-mundo");
    await updateBrandPreview();
    await updateFullVideoPreview(true);
  }

  async function updateBrandPreview() {
    const id = $("brandProfile").value;
    const isNew = id === "new";
    $("newBrandControls").classList.toggle("hidden", !isNew);
    const brand = channelProfiles.find(p => p.id === id);
    $("brandPreviewName").textContent = isNew ? "New channel" : brand?.name || "No logo";
    $("brandPreviewDescription").textContent = isNew ? "Save this profile before generating" :
      id === "none" ? "Exports will not display a channel logo" : "Added automatically to new exports";
    if (brandPreviewUrl) { URL.revokeObjectURL(brandPreviewUrl); brandPreviewUrl = null; }
    $("brandPreviewImg").hidden = true;
    $("brandPreviewImg").removeAttribute("src");
    $("brandPreviewFallback").hidden = false;
    $("brandPreviewFallback").textContent = id === "none" ? "—" : "TV";
    if (brand?.logo_url) {
      try {
        const response = await api(brand.logo_url);
        const url = URL.createObjectURL(await response.blob());
        if ($("brandProfile").value !== id) { URL.revokeObjectURL(url); return; }
        brandPreviewUrl = url;
        $("brandPreviewImg").src = url; $("brandPreviewImg").hidden = false;
        $("brandPreviewFallback").hidden = true;
      } catch (_) {
        $("brandPreviewDescription").textContent = "Logo preview unavailable. Choose another channel.";
      }
    }
  }

  async function saveChannelProfile() {
    if (!$("logoFile").files[0]) return toast("Choose a new channel logo first.");
    if (!$("newChannelName").value.trim()) return toast("Enter the channel name.");
    $("saveBrandBtn").disabled = true;
    try {
      const form = new FormData();
      form.append("name", $("newChannelName").value.trim());
      form.append("logo", $("logoFile").files[0]);
      const response = await api("/api/brands", { method: "POST", body: form });
      const saved = await response.json();
      $("logoFile").value = "";
      $("newChannelName").value = "";
      $("logoLabel").textContent = "Transparent PNG recommended";
      $("logoSymbol").textContent = "＋";
      await loadBrands(saved.id);
      toast("Channel profile saved. The next export will use its logo.");
    } catch (error) {
      toast("Unable to save channel: " + error.message);
    } finally {
      $("saveBrandBtn").disabled = false;
    }
  }

  function renderPublishingReview(job) {
    const review = job.review;
    $("reviewFlags").replaceChildren();
    if (!review) {
      $("reviewStatus").textContent = "Older export · not audited";
      $("clipReview").textContent = "This export predates the automated checks. Copyright and monetization were not verified.";
      return;
    }
    $("reviewStatus").textContent = review.status === "high_risk" ?
      "High risk · review first" : "Manual review required";
    for (const finding of review.source_findings || []) {
      const wrap = document.createElement("div");
      wrap.className = "review-flag " + (finding.level || "review");
      const heading = document.createElement("strong"); heading.textContent = finding.title;
      const detail = document.createElement("p"); detail.textContent = finding.detail;
      wrap.append(heading, detail);
      $("reviewFlags").appendChild(wrap);
    }
    renderSelectedReview(job);
  }

  function renderSelectedReview(job) {
    const destination = $("clipReview");
    destination.replaceChildren();
    const report = job?.review?.clip_reviews?.[selectedClipIndex];
    const clip = job?.clips?.[selectedClipIndex];
    if (!report || !clip) {
      destination.textContent = "No per-clip audit available for this export.";
      return;
    }
    const headline = document.createElement("h4");
    headline.textContent = "Clip " + pad(selectedClipIndex + 1) + " · technical + content review";
    destination.appendChild(headline);
    const tech = document.createElement("p");
    tech.textContent = clip.technical?.verified ?
      "TECHNICAL PASS — " + clip.technical.width + " × " + clip.technical.height +
      " H.264" + (clip.technical.audio ? " · Audio preserved" : " · No audio") +
      " · " + clock(clip.technical.duration) +
      (job.mode === "brand_only" ? " · Complete video preserved" : "") +
      ". This is not a monetization approval." :
      "Technical export has not been verified.";
    destination.appendChild(tech);
    if (job.mode === "brand_only") {
      const quality = document.createElement("p");
      quality.className = "cleanup-quality " +
        (clip.technical?.cleanup_region_count ? "needs-review" : "unknown");
      const regions = clip.technical?.cleanup_region_count || 0;
      quality.textContent = regions ?
        "CLEANUP ATTEMPTED — " + regions +
          " on-video area(s) reconstructed. This DOES NOT certify old logos are gone. Watch every second before publishing." :
        "NO VERIFIED GRAPHIC REMOVAL — Existing embedded branding may still be present. A new Bajo Mundo logo does not clean the footage.";
      destination.appendChild(quality);
    }
    const list = document.createElement("ul");
    const findings = report.checks || [];
    for (const flag of findings) {
      const line = document.createElement("li");
      line.textContent = flag.title + " — " + flag.detail;
      list.appendChild(line);
    }
    if (!findings.length) {
      const li = document.createElement("li");
      li.textContent = "No additional automatic warnings detected. Manual rights and originality review still required.";
      list.appendChild(li);
    }
    destination.appendChild(list);
  }

  function updatePreflight() {
    const checks = $("preflightChecks");
    const state = $("preflightState");
    if (!checks || !state) return;
    checks.replaceChildren();
    const file = $("videoFile").files[0];
    const flags = [];
    if (!file) {
      state.textContent = "Choose a video";
      checks.textContent = "Select a video to see the pre-export checks.";
      return;
    }
    const preview = $("sourcePreview");
    const seconds = Number.isFinite(preview.duration) ? preview.duration : 0;
    const platform = $("targetPlatform").value;
    const selectedLength = Number($("clipLength").value);
    const frame = preview.videoWidth && preview.videoHeight ?
      preview.videoWidth + " × " + preview.videoHeight : "Dimensions pending";
    flags.push(["info", "Source: " + frame + (seconds ? " · " + clock(seconds) : "")]);
    const title = file.name.toLowerCase();
    if (/official[\s_-]*(music[\s_-]*)?video|video[\s_-]*oficial|visualizer|lyric[\s_-]*video/.test(title)) {
      flags.push(["warning", "This appears to be an existing music video; independently confirm all footage, composition and recording rights."]);
    }
    if ($("rights").value === "unknown") {
      flags.push(["warning", "Footage rights have not been verified."]);
    } else if ($("rights").value === "commentary") {
      flags.push(["warning", "Commentary exceptions and platform originality require human review."]);
    }
    if ($("audioRights").value === "unknown") {
      flags.push(["warning", "Music and audio rights have not been verified."]);
    }
    if (["minimal", "unknown"].includes($("originality").value)) {
      flags.push(["warning", "A logo, crop or captions alone cannot establish originality for monetization."]);
    }
    if (seconds && seconds < selectedLength) {
      flags.push(["warning", "The source is shorter than your requested " + selectedLength + "s target; the result may be shorter."]);
    }
    if (platform === "tiktok_rewards" && seconds && seconds <= 60) {
      flags.push(["warning", "The source is too short to produce a video over 60 seconds for TikTok Creator Rewards."]);
    }
    if (preview.videoWidth && preview.videoHeight && preview.videoWidth > preview.videoHeight * 1.3 && layout === "fill") {
      flags.push(["info", "Wide source: fill will crop the sides. Use left/right focus if the source is split-screen."]);
    }
    if ($("coverOldBrand").value !== "none") {
      flags.push(["warning", "Covering an old corner logo is permitted only on footage you are authorized to rebrand."]);
    }
    for (const [level, message] of flags) {
      const item = document.createElement("div");
      item.className = "preflight-item " + level;
      item.textContent = message;
      checks.appendChild(item);
    }
    state.textContent = flags.some(flag => flag[0] === "warning") ?
      "Publishing review needed" : "Technical preview ready";
  }

  function updateSummary() {
    const count = Number($("clipCount").value);
    const length = Number($("clipLength").value);
    $("clipCountText").textContent = count + (count === 1 ? " clip" : " clips");
    $("outputSummary").textContent = count + " vertical " + (count === 1 ? "clip" : "clips") + " · ~" + length + "s each";
    const matched = Object.entries(presets).find(([, p]) => p.count === count &&
      Number(p.length) === length && p.captions === $("captions").value);
    document.querySelectorAll("[data-preset]").forEach((button) => {
      const selected = !!matched && button.dataset.preset === matched[0];
      button.classList.toggle("selected", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    updatePreflight();
  }

  function resetSource() {
    $("videoFile").value = "";
    if (sourcePreviewUrl) {
      $("sourcePreview").pause();
      $("sourcePreview").removeAttribute("src");
      $("sourcePreview").load();
      URL.revokeObjectURL(sourcePreviewUrl);
      sourcePreviewUrl = null;
    }
    $("sourceCard").classList.add("hidden");
    $("dropzone").classList.remove("hidden", "dragging");
    $("generateBtn").disabled = true;
    $("generateText").textContent = "Choose a video to start";
    updatePreflight();
  }

  function setFile(file) {
    if (!file) return;
    const allowed = /\.(mp4|mov|mkv|webm|m4v)$/i.test(file.name);
    if (!allowed) {
      resetSource();
      return toast("Choose MP4, MOV, MKV, WEBM or M4V video.");
    }
    if (!file.size) {
      resetSource();
      return toast("That file is empty. Choose a different video.");
    }
    if (config && file.size > config.max_upload_mb * 1024 * 1024) {
      resetSource();
      return toast("That video is over the " + config.max_upload_mb + " MB limit.");
    }
    const dt = new DataTransfer();
    dt.items.add(file);
    $("videoFile").files = dt.files;
    if (sourcePreviewUrl) URL.revokeObjectURL(sourcePreviewUrl);
    sourcePreviewUrl = URL.createObjectURL(file);
    const preview = $("sourcePreview");
    preview.pause();
    preview.src = sourcePreviewUrl;
    preview.onloadedmetadata = () => {
      if (!Number.isFinite(preview.duration)) return;
      const seconds = Math.round(preview.duration);
      const duration = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
      $("sourceMeta").textContent = duration + " min:sec · " + (file.size / 1048576).toFixed(1) + " MB";
      updatePreflight();
    };
    preview.onerror = () => {
      $("sourceMeta").textContent = (file.size / 1048576).toFixed(1) + " MB · Preview unavailable (file may still process)";
    };
    $("sourceName").textContent = file.name;
    $("sourceMeta").textContent = (file.size / 1048576).toFixed(1) + " MB · Checking preview…";
    $("sourceCard").classList.remove("hidden");
    $("dropzone").classList.add("hidden");
    $("generateBtn").disabled = false;
    $("generateText").textContent = "Generate my shorts";
    updateSummary();
  }

  function setupUploads() {
    $("browseBtn").addEventListener("click", (e) => { e.stopPropagation(); $("videoFile").click(); });
    $("dropzone").addEventListener("click", (e) => { if (!e.target.closest("button")) $("videoFile").click(); });
    $("dropzone").addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("videoFile").click(); }
    });
    $("videoFile").addEventListener("change", (e) => setFile(e.target.files[0]));
    $("replaceBtn").addEventListener("click", () => $("videoFile").click());
    document.querySelectorAll("[data-preset]").forEach((button) => {
      button.addEventListener("click", () => {
        const recipe = presets[button.dataset.preset];
        if (!recipe) return;
        $("clipCount").value = String(recipe.count);
        $("clipLength").value = recipe.length;
        if ($("captions").value !== "existing") $("captions").value = recipe.captions;
        updateSummary();
      });
    });
    $("clipLength").addEventListener("change", updateSummary);
    $("captions").addEventListener("change", () => {
      $("brandName").disabled = $("captions").value === "existing";
      updateSummary();
    });
    for (const eventName of ["dragenter", "dragover"]) {
      $("dropzone").addEventListener(eventName, (e) => {
        e.preventDefault(); e.stopPropagation(); $("dropzone").classList.add("dragging");
      });
    }
    $("dropzone").addEventListener("dragleave", (e) => {
      e.preventDefault(); $("dropzone").classList.remove("dragging");
    });
    $("dropzone").addEventListener("drop", (e) => {
      e.preventDefault(); e.stopPropagation();
      setFile(e.dataTransfer.files[0]);
    });
    $("logoPick").addEventListener("click", () => $("logoFile").click());
    $("logoFile").addEventListener("change", (e) => {
      const file = e.target.files[0];
      if (!file) return;
      if (!/\.(png|jpe?g|webp)$/i.test(file.name)) {
        $("logoFile").value = "";
        return toast("Use a PNG, JPG or WEBP image for your logo.");
      }
      $("logoLabel").textContent = file.name;
      const image = document.createElement("img");
      image.alt = "Logo selected";
      image.src = URL.createObjectURL(file);
      image.onload = () => URL.revokeObjectURL(image.src);
      $("logoSymbol").replaceChildren(image);
    });
    $("clipCount").addEventListener("input", updateSummary);
    updateSummary();
    document.querySelectorAll("[data-layout]").forEach((button) => {
      button.addEventListener("click", () => {
        layout = button.dataset.layout;
        document.querySelectorAll("[data-layout]").forEach((b) => b.classList.toggle("active", b === button));
        updatePreflight();
      });
    });
    $("brandProfile").addEventListener("change", () => { updateBrandPreview(); updatePreflight(); });
    for (const id of ["rights", "audioRights", "originality", "targetPlatform", "coverOldBrand"]) {
      $(id).addEventListener("change", updatePreflight);
    }
    $("saveBrandBtn").addEventListener("click", saveChannelProfile);
    $("targetPlatform").addEventListener("change", () => {
      if ($("targetPlatform").value === "tiktok_rewards" && Number($("clipLength").value) < 90) {
        $("clipLength").value = "90";
        updateSummary();
        toast("Target switched to 90 seconds for TikTok Creator Rewards. Source must support clips longer than 60 seconds.");
      }
    });
    $("createForm").addEventListener("submit", create);
  }

  async function create(event) {
    event.preventDefault();
    const video = $("videoFile").files[0];
    if (!video) return toast("Please choose a video first.");
    if (config?.needs_setup) return toast("Set APP_PASSWORD in your server environment first.");
    if ($("brandProfile").value === "new") return toast("Save your new channel logo before creating clips.");
    if ($("coverOldBrand").value !== "none" && !["owned", "licensed"].includes($("rights").value)) {
      return toast("Replacing an old logo requires owned or licensed footage."); }
    const form = new FormData();
    form.append("video", video);
    form.append("brand_id", $("brandProfile").value);
    form.append("cover_old_brand", $("coverOldBrand").value);
    form.append("audio_rights", $("audioRights").value);
    form.append("originality", $("originality").value);
    form.append("target_platform", $("targetPlatform").value);
    form.append("rights_evidence", $("rightsEvidence").value);
    form.append("clip_count", $("clipCount").value);
    form.append("clip_length", $("clipLength").value);
    form.append("layout", layout);
    const keepExistingText = $("captions").value === "existing";
    form.append("captions", keepExistingText ? "none" : $("captions").value);
    form.append("keep_existing_text", String(keepExistingText));
    form.append("brand_name", $("brandName").value);
    form.append("rights", $("rights").value);
    const button = $("generateBtn");
    const old = button.innerHTML;
    button.disabled = true;
    button.textContent = "Uploading video...";
    $("activePanel").classList.remove("hidden");
    document.body.classList.remove("show-editor");
    $("results").classList.add("hidden");
    $("progressHeadline").textContent = "Uploading source video...";
    $("progressNote").textContent = "Do not close this page until upload completes.";
    $("progressPercent").textContent = "0%";
    $("progressFill").style.width = "2%";
    try {
      const response = await api("/api/jobs", { method: "POST", body: form });
      const job = await response.json();
      activeJobId = job.id;
      selectedJobId = job.id;
      pendingCompletionId = job.id;
      showingNewProject = false;
      renderedResultsKey = "";
      toast("Video uploaded. Your processing job has started.");
      await refreshJobs();
      $("activePanel").scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (error) {
      $("activePanel").classList.add("hidden");
      toast(error.message);
    } finally {
      button.disabled = !$("videoFile").files.length;
      button.innerHTML = old;
    }
  }

  function statusLabel(status, fullVideo) {
    return ({
      queued: "Queued", downloading: "Converting link", analyzing: fullVideo ? "Analyzing video" : "Finding highlights",
      rendering: fullVideo ? "Rendering video" : "Editing shorts",
      completed: "Ready", awaiting_review: "Preparing your video", failed: "Failed", interrupted: "Interrupted", cancelled: "Cancelled"
    })[status] || "Unknown";
  }

  function isJobActive(job) {
    return Boolean(job && ["queued", "downloading", "analyzing", "rendering"].includes(job.status));
  }

  function clipAvailable(clip) {
    return Boolean(clip && clip.available !== false && clip.downloaded !== true);
  }

  function availableExports(job) {
    return (job?.clips || []).filter(clipAvailable).length;
  }

  function jobDownloadReady(job) {
    return job?.mode !== "brand_only" || (job.status === "completed" && job.download_ready !== false);
  }

  function cleanupOutcome(job) {
    if (!job || job.mode !== "brand_only") return null;
    const scan = job.source_scan || {};
    const applied = Array.isArray(job.cleanup_regions_applied) ? job.cleanup_regions_applied.length :
      Number(job.clips?.[0]?.technical?.cleanup_region_count) || 0;
    const reviewed = Array.isArray(scan.review_candidates) ? scan.review_candidates.length : 0;
    const rawSamples = Number(scan.sampled_frames ?? scan.sample_count);
    const samples = Number.isInteger(rawSamples) && rawSamples > 0 ? rawSamples : 0;
    const mode = scan.mode || scan.cleanup_mode || job.cleanup_mode;
    const label = mode === "deep" ? "Deep cleanup" : mode === "standard" ? "Standard cleanup" : "Cleanup";
    const facts = [];
    const plannedSamples = Number(scan.planned_samples);
    if (samples) facts.push(scan.scan_budget_exhausted && Number.isInteger(plannedSamples) && plannedSamples > samples ?
      samples + " of " + plannedSamples + " planned frames sampled." : samples + " frames sampled across the video.");
    if (applied) facts.push(applied + (applied === 1 ? " area repaired before branding." : " areas repaired before branding."));
    if (reviewed) facts.push(reviewed + (reviewed === 1 ? " uncertain area flagged for review." : " uncertain areas flagged for review."));
    if (job.preserve_existing_subtitles || job.keep_existing_text) {
      facts.push("Existing subtitles were preserved; logo cleanup and the banner use their own settings.");
    }
    if (scan.error) return {title: "Cleanup scan needs review", summary: facts.join(" ") || "The automatic scan did not finish.",
      note: "Old graphics may remain. Review the finished video before publishing."};
    if (!samples && !applied && !reviewed && !Object.keys(scan).length) {
      if (job.auto_cleanup === false) return {title: "Automatic cleanup was off", summary: "No automatic graphic repairs were requested.", note: "The source may still contain its original graphics."};
      return null;
    }
    return {title: scan.scan_budget_exhausted ? label + " · limited scan" : applied ? label + " applied" : label + " scan completed",
      summary: facts.join(" ") || "No automatic repairs were reported.",
      note: scan.scan_budget_exhausted ? "The scan reached its time limit. Review the full video for graphics that remain." :
        applied ? "Review repaired areas for blur or graphics that remain." : "A scan does not confirm that every old graphic was removed."};
  }

  function renderCleanupOutcome(job) {
    const outcome = cleanupOutcome(job);
    $("cleanupOutcome").classList.toggle("hidden", !outcome && job?.mode !== "brand_only");
    renderQualityReview(job);
    if (!outcome) return;
    $("cleanupOutcomeTitle").textContent = outcome.title;
    $("cleanupOutcomeSummary").textContent = outcome.summary;
    $("cleanupOutcomeNote").textContent = outcome.note;
  }

  function renderProgress(job) {
    const panel = $("activePanel");
    if (!job || job.status === "completed") {
      panel.classList.add("hidden");
      return;
    }
    panel.classList.remove("hidden");
    const fromLink = job.source_type === "link";
    $("progressHeadline").textContent = job.status === "failed" ? "Processing needs attention" :
      job.status === "interrupted" ? "Processing was interrupted" :
      job.status === "cancelled" ? "Processing cancelled" :
      fromLink && job.status === "downloading" ? "Converting your video link" :
      fromLink ? "Creating your full branded video" :
      job.mode === "brand_only" ? "Branding your full video" : "Creating your shorts";
    $("progressNote").textContent = job.status === "awaiting_review" && job.workflow_mode !== "review" ?
      "Continuing automatic cleanup and branding…" : job.error || job.note || "Processing...";
    $("progressPercent").textContent = (job.progress || 0) + "%";
    $("progressFill").style.width = (job.progress || 0) + "%";
    ["step1", "step2", "step3", "step4"].forEach((id, index) => {
      $(id).textContent = fromLink ? ["01 · CONVERT", "02 · CLEAN & BRAND", "03 · RENDER", "04 · FINAL MP4"][index] :
        job.mode === "brand_only" ? ["01 · UPLOAD", "02 · CLEAN & BRAND", "03 · RENDER", "04 · EXPORT"][index] :
          ["01 · UPLOAD", "02 · FIND HIGHLIGHTS", "03 · EDIT", "04 · EXPORT"][index];
      const thresholds = fromLink ? [2, 40, 67, 96] : [2, 12, 40, 96];
      $(id).classList.toggle("reached", (job.progress || 0) >= thresholds[index]);
    });
    $("pipelineCancel").hidden = job.mode !== "brand_only" || (!isJobActive(job) && job.status !== "awaiting_review");
    $("pipelineCancel").disabled = pipelineCancelBusy || Boolean(job.cancel_requested);
    $("pipelineCancel").textContent = job.cancel_requested ? "Cancelling this video…" : "Cancel this video";
    $("pipelineNewVideo").hidden = !fromLink || isJobActive(job);
    const retryable = ["failed", "interrupted", "cancelled"].includes(job.status);
    $("pipelineRetry").hidden = !retryable;
    $("pipelineReview").hidden = job.status !== "awaiting_review" || job.workflow_mode !== "review";
    $("pipelineRetry").textContent = fromLink && job.retryable !== false ? "Retry with these settings" : "Upload original and retry";
    $("pipelineRetryUploadLabel").hidden = !retryable || (fromLink && job.retryable !== false);
    $("pipelineProgressHint").textContent = fromLink && isJobActive(job) ?
      (linkBatchIds.includes(job.id) && linkBatchIds.length > 1 ? linkBatchIds.length + " videos queued. Follow every video in My exports." :
        "Cleanup, captions and your logo are applied automatically. Your finished MP4 will appear here.") : "";
  }

  function historyMarkup(job) {
    const date = new Date((job.created_at || 0) * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    const canDelete = !isJobActive(job);
    const first = (job.clips || []).find(clipAvailable);
    const poster = first ? '<img class="history-poster" data-thumb-job="' + esc(job.id) +
      '" data-clip-thumb="' + esc(first.file) + '" alt="Video thumbnail" loading="lazy">' : '<span>▶</span>';
    const fullVideo = job.mode === "brand_only";
    return '<article class="history-item"><span class="history-file-icon">' + poster + '</span>' +
      '<div class="history-details"><strong title="' + esc(job.filename) + '">' + esc(job.filename) + '</strong>' +
      '<p>' + esc(date) + (fullVideo ?
      ' · Full video' + (job.source_type === "link" ? ' · ' + (job.source_provider === "facebook" ? "Facebook" : "YouTube") : '') + (job.clip_length ? ' · ' + clock(job.clip_length) : '') :
      ' · ' + esc((job.clips || []).length || job.clip_count) +
      ' clips · ' + esc(job.clip_length) + 's target') + '</p></div>' +
      '<span class="status-tag ' + esc(job.status) + '">' + esc(job.status === "completed" && !availableExports(job) ? "Saved on computer" : statusLabel(job.status, fullVideo)) +
      (fullVideo && isJobActive(job) ? ' · ' + esc(job.progress || 0) + '%' : '') + '</span>' +
      '<button type="button" data-view="' + esc(job.id) + '">' + (job.status === "completed" ? "Open studio ↗" : "View status") + '</button>' +
      (canDelete ? '<button type="button" class="delete-btn" data-delete="' + esc(job.id) + '" aria-label="Delete project">×</button>' : "") +
      '</article>';
  }

  function renderHistory() {
    const fingerprint = jobs.map((j) => j.id + "/" + j.status + "/" + j.updated_at + "/" + availableExports(j)).join("|");
    if (fingerprint === renderedHistoryKey) return;
    renderedHistoryKey = fingerprint;
    const html = jobs.length ? jobs.map(historyMarkup).join("") :
      '<div class="empty-history"><span>▦</span><strong>No projects yet</strong><p>Upload a video above and your edited shorts will appear here.</p></div>';
    $("historyList").innerHTML = html;
    $("libraryList").innerHTML = html;
    $("navCount").textContent = jobs.length;
    hydrateThumbnails($("historyList"));
    hydrateThumbnails($("libraryList"));
  }

  function buildClipCard(job, clip, index) {
    const duration = clock(clip.length);
    const startTime = clock(clip.start);
    const count = pad(index + 1);
    const captions = clip.captions ? "Captioned" : "No captions";
    if (!clipAvailable(clip)) {
      return '<article class="clip-card saved-clip"><div class="saved-clip-art" aria-hidden="true">✓</div><div class="clip-info">' +
        '<div class="clip-number">SAVED TO YOUR COMPUTER</div><h3>' + esc(clip.title) + '</h3>' +
        '<p>The server copy was removed after saving.</p></div></article>';
    }
    return '<article class="clip-card" data-card="' + index + '">' +
      '<button type="button" class="clip-cover" data-select="' + index + '" aria-label="Preview short ' + count + '">' +
      '<span class="cover-placeholder">▣</span><img data-thumb-job="' + esc(job.id) + '" data-clip-thumb="' + esc(clip.file) +
      '" alt="Actual video frame of short ' + count + '" loading="lazy">' +
      '<span class="clip-cover-top">' + (job.mode === "brand_only" ? "VIDEO " : "SHORT ") + count + '</span>' +
      '<span class="clip-cover-play">▶</span>' +
      '<span class="clip-cover-length">' + duration + '</span>' +
      '</button><div class="clip-info">' +
      '<div class="clip-number">' + (job.mode === "brand_only" ? "FULL VIDEO " : "HIGHLIGHT ") + count +
      (index === 0 ? '<span class="top-pick">✦ TOP PICK</span>' : "") + '</div>' +
      '<h3 title="' + esc(clip.title) + '">' + esc(clip.title) + '</h3>' +
      '<div class="clip-stats"><span>◷ ' + startTime + ' in source</span><span>▣ ' + captions + '</span></div>' +
      '<div class="clip-buttons"><button type="button" data-preview="' + esc(clip.file) + '">▶ Watch clip</button>' +
      '<button class="download" type="button" data-download="' + esc(clip.file) + '"' + (jobDownloadReady(job) ? '' : ' disabled') + '>↓ MP4</button></div></div></article>';
  }

  function buildQueueItem(job, clip, index) {
    if (!clipAvailable(clip)) {
      return '<div class="queue-item saved-queue-item"><span class="saved-queue-icon" aria-hidden="true">✓</span>' +
        '<span class="queue-text"><small>SAVED TO YOUR COMPUTER</small><strong>' + esc(clip.title) + '</strong>' +
        '<em>Server copy removed</em></span></div>';
    }
    return '<button type="button" class="queue-item" data-select="' + index +
      '" aria-label="Select short ' + pad(index + 1) + '">' +
      '<span class="queue-poster"><img data-thumb-job="' + esc(job.id) +
      '" data-clip-thumb="' + esc(clip.file) + '" alt="" loading="lazy"><span>▶</span></span>' +
      '<span class="queue-text"><small>' + (job.mode === "brand_only" ? "VIDEO " : "SHORT ") + pad(index + 1) + ' · ' + clock(clip.length) + '</small>' +
      '<strong>' + esc(clip.title) + '</strong><em>From ' + clock(clip.start) + ' · ' +
      (clip.captions ? "Captions on" : "No captions") + '</em></span>' +
      '<span class="queue-arrow">↗</span></button>';
  }

  function renderResults(job) {
    if (!job || job.status !== "completed") {
      $("results").classList.add("hidden");
      return;
    }
    renderCleanupOutcome(job);
    showingNewProject = false;
    const fingerprint = job.id + "/" + job.source_available + "/" + job.download_ready + "/" +
      (job.clips || []).map(c => c.file + "/" + clipAvailable(c)).join("|");
    const previousFile = selectedJobId === job.id ? lastDisplayedClipFile : null;
    selectedJobId = job.id;
    if (renderedResultsKey === fingerprint && !$("results").classList.contains("hidden")) return;
    const changedJob = !renderedResultsKey.startsWith(job.id + "/");
    renderedResultsKey = fingerprint;
    $("results").classList.remove("hidden");
    document.body.classList.add("has-results");
    document.body.classList.remove("show-editor");
    $("editorHeadline").textContent = "Create highlight clips instead";
    const fullVideo = job.mode === "brand_only";
    $("results").classList.toggle("simple-result", fullVideo);
    const notesParent = fullVideo ? $("cleanupOutcome") : $("results");
    if ($("reviewPanel").parentElement !== notesParent) notesParent.appendChild($("reviewPanel"));
    $("resultsEyebrow").textContent = fullVideo ? "YOUR FINISHED VIDEO" : "YOUR EDITING STUDIO · EXPORTS READY";
    $("resultsDescription").textContent = fullVideo ? "Your video is finished. Download the MP4 to your computer." : "Preview your clips and download your favorites.";
    if (changedJob) { $("cleanupOutcome").open = false; $("reviewPanel").open = false; }
    $("resultsTitle").textContent = fullVideo ? "Your video is ready" : "Meet your new shorts";
    $("newProjectBtn").textContent = job.source_type === "link" ? "＋ Another link" : "＋ Another video";
    $("galleryTitle").textContent = fullVideo ? "Full-length export" : "All clips";
    $("reframeTool").classList.toggle("hidden", fullVideo);
    $("savedSmartClean").classList.remove("hidden");
    $("reframeSourceRow").classList.toggle("hidden", job.source_available === true);
    $("savedCleanSourceRow").classList.toggle("hidden", job.source_available === true);
    if (changedJob) {
      $("reframeSource").value = "";
      $("savedCleanSource").value = "";
      $("savedCleanState").textContent = "";
    }
    $("downloadAll").textContent = fullVideo ? "↓ Download finished video" : "↓ Download all ZIP";
    $("downloadAll").disabled = availableExports(job) === 0 || !jobDownloadReady(job);
    $("regenerateResult").hidden = !fullVideo || Boolean(job.source_available);
    $("regenerateResult").textContent = job.source_url ? "Regenerate from original link" : "Regenerate from original file";
    $("resultRetryUploadLabel").hidden = !fullVideo || Boolean(job.source_available) || Boolean(job.source_url);
    $("resultsCount").textContent = (job.clips || []).length + (fullVideo ? " video" : " clips");
    $("stageQueueCount").textContent = (job.clips || []).length + (fullVideo ? " video" : " clips");
    $("resultsSource").textContent = job.filename;
    const dimensions = job.clips?.[0]?.technical || {};
    $("resultDimensions").textContent = dimensions.width && dimensions.height ? dimensions.width + " × " + dimensions.height : "Original picture size";
    $("galleryFormat").textContent = fullVideo ? "FULL VIDEO · MP4" : "VERTICAL CLIPS · MP4";
    $("resultsTotal").textContent = fullVideo ? "Full video · original audio" :
      (job.clips || []).length + " finished edits";
    $("warnings").innerHTML = (job.warnings || []).map(w => '<div class="warning">' + esc(w) + '</div>').join("");
    renderPublishingReview(job);
    $("clipsGrid").innerHTML = (job.clips || []).map((clip,i) => buildClipCard(job,clip,i)).join("");
    $("clipQueue").innerHTML = (job.clips || []).map((clip,i) => buildQueueItem(job,clip,i)).join("");
    hydrateThumbnails($("clipsGrid"));
    hydrateThumbnails($("clipQueue"));
    let nextIndex = previousFile ? (job.clips || []).findIndex(c => c.file === previousFile) : 0;
    if (job.reframe?.status === "ready" && job.reframe.file &&
        lastReframeSeen !== job.id + "/" + job.reframe.file) {
      nextIndex = (job.clips || []).findIndex(c => c.file === job.reframe.file);
      lastReframeSeen = job.id + "/" + job.reframe.file;
      toast("Your cleaner, reframed version is ready. The old clip is still available.");
    }
    if (!clipAvailable(job.clips?.[nextIndex])) nextIndex = (job.clips || []).findIndex(clipAvailable);
    selectClip(Math.max(0, nextIndex), false);
    updateReframeStatus(job);
    $("activePanel").classList.add("hidden");
  }

  function selectClip(index, playNow = false) {
    const job = jobs.find(j => j.id === selectedJobId);
    if (!job || !job.clips || !job.clips[index]) return;
    clearVideoPreview();
    selectedClipIndex = index;
    renderSelectedReview(job);
    const clip = job.clips[index];
    const available = clipAvailable(clip);
    $("stageDownload").disabled = !available || !jobDownloadReady(job);
    $("stageCoverDownload").disabled = !available;
    $("stagePlay").disabled = !available;
    $("stagePlayWrap").classList.toggle("hidden", !available);
    $("stageMedia").classList.toggle("saved-media", !available);
    $("stageMedia").setAttribute("data-saved-message", available ? "" : "Saved to your computer · server copy removed");
    lastDisplayedClipFile = clip.file;
    const total = job.clips.length;
    $("stageNumber").textContent = job.mode === "brand_only" ? "FINISHED VIDEO" : "CLIP " + pad(index + 1);
    $("stageDuration").textContent = clock(clip.length);
    $("stagePosition").textContent = pad(index + 1) + " / " + pad(total);
    $("stageClipTitle").textContent = clip.title;
    $("stageClipDetails").textContent = clock(clip.length) + " · from " + clock(clip.start) +
      " in your original video · " + (clip.captions ? "Captions included" : "No captions");
    $("featuredPoster").removeAttribute("src");
    $("stageBackdrop").removeAttribute("src");
    const currentJob = selectedJobId;
    if (available) thumbnailUrl(job.id, clip.file).then(url => {
      if (currentJob !== selectedJobId || selectedClipIndex !== index) return;
      $("featuredPoster").src = url;
      $("stageBackdrop").src = url;
    }).catch(() => {});
    document.querySelectorAll("[data-select]").forEach(button => {
      const selected = Number(button.dataset.select) === index;
      button.classList.toggle("selected", selected);
      button.setAttribute("aria-pressed", selected ? "true" : "false");
    });
    document.querySelectorAll("[data-card]").forEach(card => {
      card.classList.toggle("selected", Number(card.dataset.card) === index);
    });
    if (playNow && available) playSelectedClip();
  }

  async function playSelectedClip() {
    const job = jobs.find(j => j.id === selectedJobId);
    const clip = job?.clips?.[selectedClipIndex];
    if (!job || !clipAvailable(clip)) return;
    clearVideoPreview();
    const requestId = ++previewRequestNumber;
    $("stageLoading").classList.remove("hidden");
    $("stagePlayWrap").classList.add("hidden");
    try {
      await api("/api/media-session", {method: "POST"});
      if (requestId !== previewRequestNumber) return;
      const player = $("featuredVideo");
      player.onerror = () => {
        if (requestId !== previewRequestNumber) return;
        clearVideoPreview();
        toast("Unable to play this export. Try downloading it.");
      };
      player.src = outputUrl(job.id, clip.file) + "?inline=true";
      $("featuredPoster").classList.add("hidden");
      $("stageBackdrop").classList.add("hidden");
      player.classList.remove("hidden");
      $("stageLoading").classList.add("hidden");
      player.play().catch(() => { /* Browser may require tapping play. */ });
    } catch (error) {
      if (requestId === previewRequestNumber) {
        $("stageLoading").classList.add("hidden");
        $("stagePlayWrap").classList.remove("hidden");
        toast("Unable to preview this clip: " + error.message);
      }
    }
  }

  async function refreshJobs() {
    try {
      const response = await api("/api/jobs");
      jobs = (await response.json()).jobs || [];
      if (!channelProfiles.length) {
        try { await loadBrands(); } catch (error) { toast("Branding unavailable: " + error.message); }
      }
      $("systemState").textContent = "Engine ready";
      if (!presetsLoaded) await loadChannelPresets().catch(error => { $("channelPresetStatus").textContent = error.message; });
      if (Date.now() - capacityLastChecked > 30000) void refreshCapacity();
      renderHistory();
      void pumpAutoSave();
      const working = jobs.find(isJobActive);
      if (!jobs.some(j => j.id === activeJobId && isJobActive(j)) && working) activeJobId = working.id;
      if (!showingNewProject) {
        const selected = jobs.find(j => j.id === selectedJobId);
        renderProgress(selected || jobs.find(j => j.id === activeJobId));
        if (selected?.status === "completed") {
          renderResults(selected);
          updateReframeStatus(selected);
        }
        else if (!selectedJobId || !selected) {
          const latest = jobs.find(j => j.status === "completed");
          if (latest) renderResults(latest);
        }
        if (pendingCompletionId && jobs.some(j => j.id === pendingCompletionId && j.status === "completed")) {
          pendingCompletionId = null;
          toast("Your finished video is ready to download.");
          setTimeout(() => $("results").scrollIntoView({ behavior: "smooth", block: "start" }), 80);
        }
      }
    } catch (error) {
      $("systemState").textContent = "Connection issue";
      if (error.message.includes("Incorrect access password") || error.message.includes("401")) {
        $("authModal").classList.remove("hidden");
      }
      throw error;
    }
  }

  function outputUrl(jobId, filename) {
    return "/api/jobs/" + encodeURIComponent(jobId) + "/files/" + encodeURIComponent(filename);
  }

  function downloadName(job, file) {
    const stem = text => String(text || "").replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
    if (job?.mode === "brand_only" && /\.mp4$/i.test(file)) {
      return (stem(String(job.filename || "video").replace(/\.[^.]+$/, "")).slice(0, 85) || "video") + "_" +
        (stem(job.channel_name).slice(0, 35) || "Branded") + ".mp4";
    }
    return file;
  }

  function downloadIsBusy() {
    return currentDownload && ["choosing", "preparing", "writing", "confirming"].includes(currentDownload.phase);
  }

  function showDownload(task, heading, message, progress = null) {
    if (currentDownload !== task) return;
    $("savePanel").classList.remove("hidden");
    $("saveHeading").textContent = heading;
    $("saveFilename").textContent = task.name;
    $("saveMessage").textContent = message;
    $("savePanel").classList.toggle("save-error", task.phase === "error");
    $("saveProgress").hidden = progress === null;
    if (progress !== null) $("saveProgress").value = progress;
    $("saveClose").hidden = downloadIsBusy();
    $("saveCancel").hidden = !["preparing", "writing"].includes(task.phase);
    $("saveRetry").hidden = task.phase !== "error" || task.fileSaved;
    $("saveNativeAgain").hidden = !task.native || !task.receipt || task.fileSaved || task.phase !== "awaiting-confirmation";
    $("saveConfirm").hidden = !["awaiting-confirmation", "cleanup-needed"].includes(task.phase);
    $("saveConfirm").textContent = task.fileSaved ? "Retry cleanup" : "I saved this file";
    $("saveConfirm").disabled = false;
    if (task.native && task.receipt) {
      $("saveNativeAgain").href = task.receipt.download_url;
      $("saveNativeAgain").download = task.name;
    } else {
      $("saveNativeAgain").removeAttribute("href");
    }
  }

  async function finishSavedDownload(task) {
    // Called only after the disk writer closes or the user explicitly confirms
    // a native browser download. Starting a transfer never reaches this action.
    task.phase = "confirming";
    showDownload(task, "Saved to your computer", "Removing the saved server copy…", 100);
    const response = await api(task.receipt.confirm_url, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"
    });
    const result = await response.json();
    task.fileSaved = true;
    task.phase = "done";
    showDownload(task, "Saved to your computer", /\.zip$/i.test(task.file) ?
      "The videos included in this ZIP were removed from the server." :
      "This video's server copy was removed. Your saved file is on your computer.", 100);
    renderedResultsKey = "";
    renderedHistoryKey = "";
    if (result.job) {
      const index = jobs.findIndex(job => job.id === result.job.id);
      if (index >= 0) jobs[index] = result.job;
      renderHistory();
      if (selectedJobId === result.job.id) renderResults(result.job);
    }
    if (autoSaveState.jobs[task.jobId]) { delete autoSaveState.jobs[task.jobId]; await rememberAutoSave(); }
    await refreshJobs().catch(() => {});
    return result;
  }

  async function confirmNativeDownload() {
    const task = currentDownload;
    if (!task?.receipt || !["awaiting-confirmation", "cleanup-needed"].includes(task.phase)) return;
    // The button itself is the explicit confirmation for browsers that cannot
    // expose their download completion. A server receipt still verifies transfer.
    task.fileSaved = true;
    try {
      await finishSavedDownload(task);
    } catch (error) {
      task.phase = "cleanup-needed";
      showDownload(task, "Cleanup needs another try",
        "Server cleanup was not confirmed. " + error.message + " Retry cleanup after the complete file is saved on your computer.");
    }
  }

  async function startNativeDownload(task) {
    task.native = true;
    await api("/api/media-session", {method: "POST", signal: task.controller.signal});
    if (task.controller.signal.aborted) throw new DOMException("Save canceled.", "AbortError");
    task.phase = "awaiting-confirmation";
    showDownload(task, "Check your Downloads folder",
      "Open the saved file on your computer, then select “I saved this file” to remove its server copy. If the browser blocked it, choose Download again.");
    const anchor = document.createElement("a");
    anchor.href = task.receipt.download_url;
    anchor.download = task.name;
    anchor.hidden = true;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  }

  async function download(jobId, file) {
    if (downloadIsBusy()) {
      toast("Finish or cancel the current save before starting another.");
      $("savePanel").classList.remove("hidden");
      return;
    }
    if (currentDownload && ["awaiting-confirmation", "cleanup-needed"].includes(currentDownload.phase)) {
      toast("Confirm the previous save, or close its download status to keep that server copy.");
      $("savePanel").classList.remove("hidden");
      return;
    }
    const job = jobs.find(item => item.id === jobId);
    if (!jobDownloadReady(job)) {
      toast("Your finished video is not ready to download yet.");
      return;
    }
    const clip = job?.clips?.find(item => item.file === file);
    if (clip && !clipAvailable(clip)) {
      toast("This export was saved to your computer and its server copy was removed.");
      return;
    }
    const task = {jobId, file, name: downloadName(job, file), phase: "choosing", fileSaved: false,
      native: false, receipt: null, controller: new AbortController()};
    currentDownload = task;
    showDownload(task, "Choose where to save", "The server copy stays available until saving is confirmed.");
    try {
      let handle = null;
      // Request the picker directly from the click, before any asynchronous
      // network work, so Chrome and Edge retain their user gesture.
      if (typeof window.showSaveFilePicker === "function") {
        try {
          const isZip = /\.zip$/i.test(file);
          handle = await window.showSaveFilePicker({suggestedName: task.name,
            types: [{description: isZip ? "ZIP archive" : "MP4 video",
              accept: isZip ? {"application/zip": [".zip"]} : {"video/mp4": [".mp4"]}}]});
        } catch (error) {
          if (error.name === "AbortError") throw error;
          if (!["SecurityError", "NotAllowedError", "NotSupportedError"].includes(error.name)) throw error;
        }
      }
      task.phase = "preparing";
      showDownload(task, "Preparing your file", "Your server copy is being kept safe while the file is prepared.", 0);
      task.receipt = await (await api("/api/jobs/" + encodeURIComponent(jobId) + "/downloads", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({filename: file}), signal: task.controller.signal
      })).json();
      if (!handle) {
        await startNativeDownload(task);
        return;
      }
      task.phase = "writing";
      showDownload(task, "Saving your file", "Keep this tab open until the save finishes.", 0);
      let lastPercent = -1;
      const outcome = await window.StudioDownloads.saveToHandle({
        handle, receipt: task.receipt, request: api, signal: task.controller.signal,
        onProgress: (bytes, total) => {
          const percent = Math.floor(bytes * 100 / total);
          if (percent !== lastPercent) {
            lastPercent = percent;
            showDownload(task, "Saving your file · " + percent + "%", "Keep this tab open until the save finishes.", percent);
          }
        },
        onSaved: () => { task.fileSaved = true; },
        confirm: () => finishSavedDownload(task)
      });
      if (!outcome.confirmed) {
        task.phase = "cleanup-needed";
        showDownload(task, "Saved · cleanup needs another try",
          "Your file is saved on your computer. Server cleanup was not confirmed. " + outcome.cleanupError.message, 100);
      }
    } catch (error) {
      if (error.name === "AbortError") {
        task.phase = "canceled";
        showDownload(task, "Save canceled", "The server copy is still available. Choose Download when you are ready.");
      } else {
        task.phase = "error";
        showDownload(task, "The file was not saved", error.message + " The server copy has been kept so you can try again.");
      }
    }
  }

  async function preview(jobId, file) {
    const job = jobs.find(j => j.id === jobId);
    if (!job) return;
    const index = (job.clips || []).findIndex(c => c.file === file);
    if (index < 0) return;
    if (selectedJobId !== jobId) renderResults(job);
    showingNewProject = false;
    selectClip(index, true);
    showPage(job.source_type === "link" ? "convert" : "create", false);
    $("results").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function remove(jobId) {
    if (!confirm("Permanently delete this job and its exported videos?")) return;
    try {
      await api("/api/jobs/" + encodeURIComponent(jobId), { method: "DELETE" });
      if (selectedJobId === jobId) {
        clearVideoPreview();
        selectedJobId = null;
        renderedResultsKey = "";
        $("results").classList.add("hidden");
        document.body.classList.remove("has-results", "show-editor");
        $("editorHeadline").textContent = "Create your first batch";
      }
      if (activeJobId === jobId) { activeJobId = null; $("activePanel").classList.add("hidden"); }
      for (const [key, url] of thumbs) {
        if (key.startsWith(jobId + "/")) { URL.revokeObjectURL(url); thumbs.delete(key); }
      }
      renderedHistoryKey = "";
      await refreshJobs();
      toast("Job deleted.");
    } catch (error) { toast(error.message); }
  }


  function updateReframeStatus(job) {
    const status = $("reframeStatus");
    const button = $("reframeBtn");
    if (reframeSubmitting) return;
    const task = job?.reframe;
    const busy = task?.status === "queued" || task?.status === "rendering";
    button.disabled = busy;
    button.textContent = busy ? "Creating new clip…" : "Create cleaner version";
    status.textContent = busy ?
      "Generating " + task.focus + " focus from your original video. The new clip will appear here." :
      task?.status === "failed" ? (task.error || "Could not create the reframed clip.") :
      task?.status === "ready" ? "Latest version saved: " + task.file +
        ". Your old clip was not changed. Check the new composition before publishing." :
      "Choose left/right for a split-screen source. Embedded channel marks, captions or audio remain unless you have rights and edit them separately.";
  }

  async function createFocusedVersion() {
    if (reframeSubmitting) return;
    const job = jobs.find(j => j.id === selectedJobId);
    const clip = job?.clips?.[selectedClipIndex];
    if (!job || !clip) return toast("Select an existing clip first.");
    if (!$("reframePermission").checked) return toast("Please confirm you have permission to re-edit the source footage.");
    if (!["left", "right", "fill"].includes($("reframeFocus").value)) return;
    const source = $("reframeSource").files[0];
    if (!job.source_available && !source)
      return toast("Choose the original video from your device.");
    const old = clip.source_clip || clip.file;
    const data = new FormData();
    data.append("clip_file", old);
    data.append("focus", $("reframeFocus").value);
    data.append("rights_confirmed", "true");
    reframeSubmitting = true;
    $("reframeBtn").disabled = true;
    $("reframeStatus").textContent = "Submitting your focused edit…";
    try {
      const submit = () => api("/api/jobs/" + encodeURIComponent(job.id) + "/reframe",
                               {method:"POST", body:data});
      const response = source ? await withVideoUpload(data, source, submit, percent => {
        $("reframeStatus").textContent = "Uploading original video · " + percent + "%";
      }) : await submit();
      const queued = await response.json();
      $("reframeSource").value = "";
      $("reframeStatus").textContent = "Creating " + queued.file + ".";
      toast("Reframing started. Watch for your new Short in the playlist.");
      await refreshJobs();
    } catch (error) {
      $("reframeStatus").textContent = error.message;
      toast("Reframe error: " + error.message);
      $("reframeBtn").disabled = false;
    } finally {
      reframeSubmitting = false;
    }
  }



  async function updateFullVideoPreview(fetchLogo=false) {
    updateBrandSettingsSummary();
    const logo = $("watermarkPreviewImg");
    const profile = channelProfiles.find(p => p.id === $("brandOnlyProfile").value);
    const skipped = $("brandLogoAlreadyEmbedded").checked;
    const percent = Number($("brandLogoSize").value);
    const alpha = Number($("brandLogoOpacity").value);
    $("brandLogoSizeValue").textContent = percent + "%";
    $("brandLogoOpacityValue").textContent = alpha + "%";
    const keepExistingText = $("brandSubtitleMode").value === "existing" ||
      (brandSourceMode === "file" && !!$("brandExistingTextOptions").querySelector('input[value="0"]:checked'));
    $("showBannerDemo").hidden = !$("brandFollowBanner").checked;
    $("showCaptionDemo").hidden = keepExistingText || $("brandSubtitleMode").value === "none";
    $("showCaptionDemo").classList.toggle("clean", $("brandSubtitleStyle").value === "clean");
    $("watermarkPreviewMessage").textContent = skipped ?
      "No extra watermark will be burned in. Your existing on-video logo stays." :
      "New exports will display " + (profile?.name || "your logo") +
      " at " + percent + "% of the video width.";
    logo.style.width = percent + "%";
    logo.style.opacity = alpha / 100;
    logo.hidden = skipped || !profile?.logo_url;
    const sample = $("watermarkDemo");
    sample.dataset.position = $("brandOnlyPosition").value;
    if (!fetchLogo) return;
    const serial = ++fullVideoPreviewRequest;
    if (fullVideoPreviewUrl) {
      URL.revokeObjectURL(fullVideoPreviewUrl);
      fullVideoPreviewUrl = null;
    }
    logo.removeAttribute("src");
    if (!profile?.logo_url) return;
    try {
      const response = await api(profile.logo_url);
      const url = URL.createObjectURL(await response.blob());
      if (serial !== fullVideoPreviewRequest ||
          $("brandOnlyProfile").value !== profile.id) {
        URL.revokeObjectURL(url);
        return;
      }
      fullVideoPreviewUrl = url;
      logo.src = url;
      logo.hidden = $("brandLogoAlreadyEmbedded").checked;
    } catch (_) {
      $("watermarkPreviewMessage").textContent = "Preview unavailable. The selected logo can still be checked before export.";
    }
  }


  function cleanupInfo(message) {
    $("cleanupInfo").textContent = message ||
      (cleanupRegions.length + " area(s) selected. New footage is generated with these rectangles repaired before the Bajo Mundo logo and subtitles are added.");
  }
  function allowedCleanupBox(box) {
    return [box.x,box.y,box.w,box.h].every(Number.isFinite) &&
      box.x >= 0 && box.y >= 0 && box.w >= 2 && box.h >= 2 &&
      box.w <= 96 && box.h <= 40 &&
      box.x + box.w <= 100.001 && box.y + box.h <= 100.001;
  }
  function renderCleanupBoxes() {
    const layer = $("cleanupDrawLayer");
    layer.replaceChildren();
    const add = (box, index, suggested=false) => {
      const item = document.createElement("div");
      item.className = suggested ? "cleanup-box suggested" : "cleanup-box";
      item.style.left=box.x+"%"; item.style.top=box.y+"%";
      item.style.width=box.w+"%"; item.style.height=box.h+"%";
      const caption=document.createElement("span");
      caption.textContent = (suggested?
        (box.kind === "possible_logo" ? "Possible graphic " : box.kind === "text" ? "Text " : "Detected area ") : "Remove ") + (index+1);
      item.appendChild(caption);
      if (!suggested) {
        const remove=document.createElement("button");
        remove.type="button"; remove.className="cleanup-delete";
        remove.textContent="×"; remove.setAttribute("aria-label","Remove cleanup box "+(index+1));
        remove.addEventListener("pointerdown",event=>event.stopPropagation());
        remove.addEventListener("click",event=>{
          event.stopPropagation();
          cleanupRegions.splice(index,1);
          invalidateCleanupPreview("Cleanup selection changed. Render a new processed frame.");
          renderCleanupBoxes();
          cleanupInfo();
        });
        item.appendChild(remove);
      }
      layer.appendChild(item);
    };
    cleanupRegions.forEach((box,index)=>add(box,index));
    cleanupSuggestions.forEach((box,index)=>add(box,index,true));
    renderMaskTiming($("cleanupRegionTiming"), cleanupRegions, "cleanup");
  }

  function invalidateCleanupPreview(message) {
    cleanupRenderRevision++;
    $("cleanupProcessedResult").classList.add("hidden");
    for (const url of [cleanupBeforeImageUrl, cleanupAfterImageUrl]) {
      if (url) URL.revokeObjectURL(url);
    }
    cleanupBeforeImageUrl = null;
    cleanupAfterImageUrl = null;
    $("cleanupBeforeFrame").removeAttribute("src");
    $("cleanupAfterFrame").removeAttribute("src");
    if (message) $("cleanupPreviewNotice").textContent = message;
    $("cleanupPreviewBtn").disabled = cleanupPreviewBusy || !brandBatchFiles.length;
  }

  async function renderActualCleanupFrame() {
    const video = $("cleanupVideo");
    if (!brandBatchFiles.length || !video.videoWidth || video.readyState < 2)
      return toast("Select a video and play or scrub until the picture loads.");
    if (cleanupPreviewBusy) return;
    cleanupPreviewBusy = true;
    invalidateCleanupPreview("Processing your selected frame with the same cleanup filter used for exports…");
    const revision = cleanupRenderRevision;
    const button = $("cleanupPreviewBtn");
    button.disabled = true;
    button.textContent = "Rendering cleanup…";
    video.pause();
    try {
      const scale = Math.min(1, 1600 / Math.max(video.videoWidth, video.videoHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(96, Math.round(video.videoWidth * scale));
      canvas.height = Math.max(96, Math.round(video.videoHeight * scale));
      const context = canvas.getContext("2d", {alpha:false});
      if (!context) throw Error("Your browser cannot capture a comparison frame.");
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      const image = await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.89));
      if (!image) throw Error("Your browser could not capture the current video frame.");
      const form = new FormData();
      form.append("frame", image, "current-frame.jpg");
      form.append("timestamp", String(video.currentTime));
      form.append("cleanup_regions", JSON.stringify(cleanupRegions));
      form.append("cleanup_authorized", "true");
      form.append("cleanup_mode", selectedCleanupMode());
      form.append("brand_id", $("brandOnlyProfile").value);
      form.append("logo_position", $("brandOnlyPosition").value);
      form.append("logo_size", $("brandLogoSize").value);
      form.append("logo_opacity", $("brandLogoOpacity").value);
      form.append("logo_already_embedded", $("brandLogoAlreadyEmbedded").checked ? "true" : "false");
      form.append("crop_top", $("brandCropTop").value);
      form.append("crop_bottom", $("brandCropBottom").value);
      const response = await api("/api/cleanup/preview", {method:"POST",body:form});
      const output = await response.blob();
      if (revision !== cleanupRenderRevision) return;
      const source = URL.createObjectURL(image);
      const after = URL.createObjectURL(output);
      cleanupBeforeImageUrl = source;
      cleanupAfterImageUrl = after;
      $("cleanupBeforeFrame").src = source;
      $("cleanupAfterFrame").src = after;
      $("cleanupProcessedResult").classList.remove("hidden");
      const areas = Number(response.headers.get("X-Cleanup-Applied") || 0);
      $("cleanupPreviewNotice").textContent = areas ?
        "Processed comparison ready: " + areas + " selected area(s) repaired and branding settings applied. Check the AFTER image for blur or leftover graphics. Repeat at different timestamps." :
        "No manual areas were selected for this frame. Automatic cleanup scans the video during export when enabled.";
      $("cleanupProcessedResult").scrollIntoView({behavior:"smooth",block:"nearest"});
    } catch (error) {
      if (revision === cleanupRenderRevision)
        $("cleanupPreviewNotice").textContent =
          "Cleanup preview failed: " + error.message +
          ". Do not treat the original preview as an edited export.";
    } finally {
      cleanupPreviewBusy = false;
      button.disabled = !brandBatchFiles.length;
      button.textContent = "▶ Preview actual cleaned frame";
    }
  }

  function previewCleanupSource() {
    invalidateCleanupPreview("The video above is the original, not processed. Mark unwanted graphics and press Preview actual cleaned frame.");
    $("cleanupPreviewBtn").disabled = !brandBatchFiles.length;
    if (cleanupVideoUrl) {
      URL.revokeObjectURL(cleanupVideoUrl);
      cleanupVideoUrl=null;
    }
    const video=$("cleanupVideo");
    video.pause(); video.removeAttribute("src"); video.load();
    cleanupRegions = (cleanupRegionsByFile[cleanupFileIndex] || []).map(box => ({...box}));
    cleanupSuggestions=[]; renderCleanupBoxes();
    $("cleanupApplySuggestions").classList.add("hidden");
    if (!brandBatchFiles.length) {
      $("cleanupVideoShell").classList.add("hidden");
      $("cleanupSeekPanel").classList.add("hidden");
      cleanupInfo("Select your videos to preview existing on-screen text, logos and stickers.");
      $("cleanupSuggest").disabled=true;
      return;
    }
    cleanupVideoUrl=URL.createObjectURL(brandBatchFiles[cleanupFileIndex]);
    video.src=cleanupVideoUrl;
    $("cleanupVideoShell").classList.remove("hidden");
    $("cleanupSeekPanel").classList.remove("hidden");
    $("cleanupSuggest").disabled=false;
    cleanupInfo("Editing " + brandBatchFiles[cleanupFileIndex].name + ". Boxes belong only to this video. Scrub to check old graphics and avoid people.");
  }
  function setupCleanupEditor() {
    const video=$("cleanupVideo"),layer=$("cleanupDrawLayer"),seek=$("cleanupSeek");
    video.addEventListener("loadedmetadata",()=>{
      if (!video.videoWidth||!video.videoHeight) return;
      $("cleanupVideoShell").style.aspectRatio=video.videoWidth+"/"+video.videoHeight;
      const time=Math.min(0.35, Math.max(0, video.duration-.15));
      if (Number.isFinite(time)) video.currentTime=time;
    });
    video.addEventListener("timeupdate",()=>{
      if (Number.isFinite(video.duration)&&video.duration>0)
        seek.value=String(video.currentTime/video.duration*100);
    });
    seek.addEventListener("input",()=>{
      invalidateCleanupPreview("Video time changed. Preview the cleanup for this new frame.");
      if(Number.isFinite(video.duration)&&video.duration>0)
        video.currentTime=video.duration*Number(seek.value)/100;
    });
    $("cleanupPreviewBtn").addEventListener("click",renderActualCleanupFrame);
    $("cleanupPlay").addEventListener("click",()=>{
      if(video.paused) video.play().catch(()=>{});
      else video.pause();
    });
    function loc(event) {
      const rect=layer.getBoundingClientRect();
      return {x:Math.max(0,Math.min(100,(event.clientX-rect.left)/rect.width*100)),
              y:Math.max(0,Math.min(100,(event.clientY-rect.top)/rect.height*100))};
    }
    layer.addEventListener("pointerdown",event=>{
      if(event.target.closest("button") || !brandBatchFiles.length ||
         cleanupRegions.length>=48) return;
      event.preventDefault();video.pause();
      const start=loc(event);
      cleanupSuggestions=[];
      cleanupDrag={id:event.pointerId,start,now:start};
      layer.setPointerCapture(event.pointerId);
      renderCleanupBoxes();
    });
    layer.addEventListener("pointermove",event=>{
      if(!cleanupDrag || event.pointerId!==cleanupDrag.id) return;
      cleanupDrag.now=loc(event);
      const one=cleanupDrag.start,two=cleanupDrag.now;
      renderCleanupBoxes();
      const draft=document.createElement("div");
      draft.className="cleanup-box draft";
      draft.style.left=Math.min(one.x,two.x)+"%";
      draft.style.top=Math.min(one.y,two.y)+"%";
      draft.style.width=Math.abs(one.x-two.x)+"%";
      draft.style.height=Math.abs(one.y-two.y)+"%";
      layer.appendChild(draft);
    });
    function finish(event) {
      if(!cleanupDrag || event.pointerId!==cleanupDrag.id) return;
      const one=cleanupDrag.start,two=loc(event);
      cleanupDrag=null;
      const box={x:Math.round(Math.min(one.x,two.x)*100)/100,
                 y:Math.round(Math.min(one.y,two.y)*100)/100,
                 w:Math.round(Math.abs(one.x-two.x)*100)/100,
                 h:Math.round(Math.abs(one.y-two.y)*100)/100};
      if(allowedCleanupBox(box) && workflow().validManualRegions([...cleanupRegions,box])) {
        cleanupRegions.push(box);
        invalidateCleanupPreview("Cleanup region changed. Press Preview actual cleaned frame to see the new result.");
        cleanupInfo("Area marked for cleanup. Review its placement throughout the video before generating.");
      } else {
        cleanupInfo("Use up to 12 full-video areas, or 48 areas with time ranges. Each must be at least 2% wide/tall; together they can cover up to 30% of the picture at any moment.");
      }
      renderCleanupBoxes();
    }
    layer.addEventListener("pointerup",finish);
    layer.addEventListener("pointercancel",()=>{
      cleanupDrag=null;renderCleanupBoxes();
    });
    $("cleanupClear").addEventListener("click",()=>{
      invalidateCleanupPreview("Manual boxes cleared. Automatic cleanup is controlled separately for the full export.");
      cleanupRegions=[];cleanupSuggestions=[];
      $("cleanupApplySuggestions").classList.add("hidden");
      renderCleanupBoxes();cleanupInfo($("autoCleanup").checked && $("brandSubtitleMode").value !== "existing" ?
        "Manual areas cleared. Automatic cleanup will still scan the full video during export." :
        "Manual areas cleared. Automatic cleanup is off for this video.");
    });
    $("cleanupSuggest").addEventListener("click",async ()=>{
      const file=brandBatchFiles[cleanupFileIndex];
      if (!file) return toast("Select a video first.");
      const button=$("cleanupSuggest");
      button.disabled=true;
      const mode = selectedCleanupMode();
      cleanupInfo(mode === "deep" ? "Sampling across the full video for old text and persistent graphics…" :
        "Checking a few frames for persistent on-screen text…");
      try{
        const data = new FormData();
        data.append("cleanup_mode", mode);
        data.append("preserve_existing_subtitles", String($("brandSubtitleMode").value === "existing"));
        data.append("remove_old_logos", String($("removeOldLogos").checked));
        data.append("logo_already_embedded", String($("brandLogoAlreadyEmbedded").checked));
        data.append("brand_id", $("brandOnlyProfile").value);
        data.append("logo_position", $("brandOnlyPosition").value);
        data.append("logo_size", $("brandLogoSize").value);
        data.append("crop_top", $("brandCropTop").value);
        data.append("crop_bottom", $("brandCropBottom").value);
        const result = await (await withVideoUpload(data, file,
          () => api("/api/cleanup/suggest", {method: "POST", body: data}),
          percent => cleanupInfo(percent === 100 ? "Scanning for old graphics…" : "Uploading · " + percent + "%")
        )).json();
        const detectedMasks=(result.regions||[]).filter(allowedCleanupBox)
          .map(box=>({...box,kind:"detected"}));
        const imageMasks=(result.review_candidates||[]).filter(allowedCleanupBox)
          .map(box=>({...box,kind:"possible_logo"}));
        cleanupSuggestions=[...detectedMasks,...imageMasks]
          .filter((box,index,array)=>!array.slice(0,index).some(prev=>
            Math.abs(prev.x-box.x)<7 && Math.abs(prev.y-box.y)<7 &&
            Math.abs((prev.start || 0)-(box.start || 0))<1 && Math.abs((prev.end || 14400)-(box.end || 14400))<1))
          .slice(0,48);
        renderCleanupBoxes();
        $("cleanupApplySuggestions").classList.toggle("hidden",!cleanupSuggestions.length);
        const samples = Number(result.sampled_frames ?? result.sample_count) || 0;
        cleanupInfo(cleanupSuggestions.length?
          detectedMasks.length+" detected area(s) plus "+imageMasks.length+
          " uncertain graphic area(s)" + (samples ? " from " + samples + " sampled frames" : "") +
          ". Review the suggested boxes; automatic cleanup also runs during export when enabled.":
          "No confident old-branding areas found. That does NOT certify the source as clean; scrub the video and draw boxes if needed.");
      }catch(error) {
        cleanupInfo("Automatic detection wasn't reliable: "+error.message+". Draw boxes manually.");
      }finally{button.disabled=false}
    });
    $("cleanupApplySuggestions").addEventListener("click",()=>{
      const accepted=cleanupSuggestions.slice(0,48-cleanupRegions.length);
      for(const box of accepted) {
        if(workflow().validManualRegions([...cleanupRegions,box])) cleanupRegions.push(box);
      }
      cleanupSuggestions=[];
      invalidateCleanupPreview("Suggested areas changed. Press Preview actual cleaned frame.");
      $("cleanupApplySuggestions").classList.add("hidden");
      renderCleanupBoxes();
      cleanupInfo("Suggested areas added. Check the full video before publishing; cleanup is not perfect.");
    });
  }


  async function cleanAndRebrandSaved() {
    const job = jobs.find(item => item.id === selectedJobId);
    if (!job || job.status !== "completed")
      return toast("Open a saved completed video first.");
    if (!$("savedCleanPermission").checked)
      return toast("Confirm you have permission to rebrand this source footage.");
    const source = $("savedCleanSource").files[0];
    if (!job.source_available && !source)
      return toast("Choose the original video from your device.");
    const button = $("savedCleanBtn");
    button.disabled = true;
    $("savedCleanState").textContent = "Creating a separate project; scanning old graphics from the original upload…";
    const form = new FormData();
    form.append("source_rights_confirmed", "true");
    form.append("auto_cleanup", "true");
    form.append("cleanup_mode", selectedCleanupMode());
    try {
      const submit = () => api(
        "/api/jobs/" + encodeURIComponent(job.id) + "/clean-rebrand",
        {method:"POST",body:form}
      );
      const response = source ? await withVideoUpload(form, source, submit, percent => {
        $("savedCleanState").textContent = "Uploading original video · " + percent + "%";
      }) : await submit();
      const result = await response.json();
      $("savedCleanSource").value = "";
      $("savedCleanState").textContent = "New project " + result.id + " queued.";
      await refreshJobs();
      showPage("library", false);
      $("pageLibrary").scrollIntoView({behavior:"smooth",block:"start"});
      toast("New Bajo Mundo TV edit queued. Check My exports for cleanup review.");
    } catch(error) {
      $("savedCleanState").textContent = error.message;
      toast("Unable to rebrand saved source: " + error.message);
    } finally {
      button.disabled = false;
    }
  }

  async function uploadFullVideoLogo(file) {
    if (!file) return;
    const button = $("brandCustomLogoBtn");
    const status = $("brandCustomLogoStatus");
    if (brandBatchBusy) return toast("Finish the current batch upload before changing the logo.");
    if (!/\.(png|jpe?g|webp)$/i.test(file.name) || file.size <= 0 || file.size > 8 * 1048576) {
      status.textContent = "Choose a valid PNG, JPG or WEBP image no larger than 8 MB.";
      return toast(status.textContent);
    }
    button.disabled = true;
    button.textContent = "Uploading logo…";
    status.textContent = "Saving your logo so it can be reused on future videos…";
    try {
      const name = "Custom logo · " + file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim().slice(0, 40);
      const form = new FormData();
      form.append("name", name);
      form.append("logo", file, file.name);
      const response = await api("/api/brands", {method: "POST", body: form});
      const saved = await response.json();
      await loadBrands(saved.id);
      $("brandOnlyProfile").value = saved.id;
      $("brandLogoAlreadyEmbedded").checked = false;
      invalidateCleanupPreview("Custom logo changed. Render a new processed preview frame.");
      await updateFullVideoPreview(true);
      status.textContent = "✓ " + saved.name + " saved and selected for all new uploads in this batch.";
      toast("Custom logo ready. It will appear on new video exports.");
    } catch (error) {
      status.textContent = "Couldn't save logo: " + error.message;
      toast(status.textContent);
    } finally {
      $("brandCustomLogoFile").value = "";
      button.disabled = false;
      button.textContent = "＋ Upload logo image";
    }
  }

  const BULK_BRAND_DRAFT_KEY = "shorts-factory-bulk-brand-draft-v1";
  function parseBrandLinks(value, limit = 20) {
    const lines = [...new Set(String(value || "").split(/\r?\n/).map(line => line.trim()).filter(Boolean))];
    if (!lines.length) return {urls: [], error: "Paste a YouTube or Facebook video link."};
    if (lines.length > limit) return {urls: [], error: "Add up to " + limit + " video links at a time."};
    const hosts = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
      "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be",
      "facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com", "fb.watch", "www.fb.watch"]);
    const urls = [];
    for (let index = 0; index < lines.length; index++) {
      try {
        const url = new URL(/^https?:\/\//i.test(lines[index]) ? lines[index] : "https://" + lines[index]);
        if (!["https:", "http:"].includes(url.protocol) || !hosts.has(url.hostname.toLowerCase()) ||
            url.username || url.password || url.port || url.href.length > 2048) throw new Error("unsupported");
        urls.push(url.href);
      } catch (_) {
        return {urls: [], error: "Line " + (index + 1) + ": enter a YouTube or Facebook video link."};
      }
    }
    return {urls: [...new Set(urls)], error: ""};
  }

  async function openBulkBranding(urls) {
    // A top-level converter page can ask for the external drive through the
    // browser's directory picker. Do not put hundreds of source URLs in the URL.
    const status = $("brandBatchStatus");
    if (brandBatchBusy) return;
    try {
      const draft = JSON.stringify({links: urls, created: Date.now()});
      sessionStorage.setItem(BULK_BRAND_DRAFT_KEY, draft);
    } catch (_) {
      status.textContent = "Your browser could not keep the pasted links. Copy your list before opening bulk branding in a new tab.";
      return;
    }
    brandBatchBusy = true;
    updateBrandBatchButton();
    status.textContent = "Opening your branded batch with " + urls.length + " video links…";
    let failure = "";
    try {
      // Reuse the existing private studio session. This does not queue media
      // or assert rights, and the pasted links remain local to this tab.
      await api("/api/media-session", {method: "POST"});
      window.location.assign("/clipconvert/?bulk_brand=1#converter");
    } catch (error) {
      failure = "Could not open bulk branding: " + error.message + ". Your pasted links are still here.";
    } finally {
      brandBatchBusy = false;
      updateBrandBatchButton();
      if (failure) status.textContent = failure;
    }
  }

  function selectedCleanupMode() {
    return $("cleanupMode").value === "standard" ? "standard" : "deep";
  }

  function updateCleanupModeDescription() {
    const keepsText = $("brandSubtitleMode").value === "existing";
    const automatic = $("autoCleanup").checked;
    $("cleanupMode").disabled = !automatic;
    $("autoCleanup").disabled = false;
    $("cleanupModeDescription").textContent = !automatic ?
      "Automatic cleanup is off. Manually selected areas will still be repaired before branding." : keepsText ?
      "Existing subtitles stay. Old logos and graphic badges can still be cleaned; the follow banner is independent." : selectedCleanupMode() === "deep" ?
      "Samples across the full video for old text and persistent logos. The finished export is checked again for visible remnants and repair artifacts." :
      "Checks a few frames for text. Graphics that need a closer look are flagged for review.";
  }

  function updateBrandSettingsSummary() {
    const profile = channelProfiles.find(item => item.id === $("brandOnlyProfile").value);
    const keepText = $("brandSubtitleMode").value === "existing";
    const parts = [$("brandLogoAlreadyEmbedded").checked ? "Keep existing logo" : (profile?.name || "Bajo Mundo TV")];
    if ($("autoCleanup").checked) parts.push(selectedCleanupMode() === "deep" ? "Deep cleanup" : "Standard cleanup");
    if (keepText) parts.push("Keep existing text");
    else if ($("brandSubtitleMode").value === "auto") parts.push("Automatic captions");
    if ($("brandFollowBanner").checked) parts.push("Follow banner");
    $("brandSettingsSummary").textContent = parts.join(" · ");
    $("brandAutomaticSummary").textContent = parts.join(" · ");
    updateCleanupModeDescription();
  }

  function setBrandSourceMode(mode) {
    if (brandBatchBusy && mode !== brandSourceMode) return;
    const changed = mode !== brandSourceMode;
    brandSourceMode = mode === "link" ? "link" : "file";
    const fromLink = brandSourceMode === "link";
    $("brandWorkspace").dataset.source = brandSourceMode;
    $("brandSourceFile").classList.toggle("active", !fromLink);
    $("brandSourceFile").setAttribute("aria-pressed", String(!fromLink));
    $("brandSourceLink").classList.toggle("active", fromLink);
    $("brandSourceLink").setAttribute("aria-pressed", String(fromLink));
    $("brandLinkSource").classList.toggle("hidden", !fromLink);
    $("brandBatchDrop").classList.toggle("hidden", fromLink);
    $("brandQuickTitle").textContent = fromLink ? "Your link. Your finished video." : "Brand full videos. Automatically.";
    $("brandQuickDescription").textContent = fromLink ?
      "Paste up to 500 links. Up to 20 can use full cleanup, captions and a follow banner; larger batches use the fast Bajo Mundo TV logo and direct folder saving." :
      "Select one video or a batch. Keep the complete footage and original audio, clean old graphics, and add your channel logo, speech captions, and a short follow banner.";
    if (changed) {
      $("brandSettings").open = false;
      $("brandBatchStatus").textContent = fromLink ?
        "Your finished branded videos will appear in My exports." :
        "Choose your videos and channel style, then create full-length MP4s.";
    }
    if (fromLink) {
      $("cleanupVideo").pause();
      cleanupInfo("The selected cleanup mode runs before your logo, captions, and banner. Review the finished full-length MP4.");
    } else if (changed) {
      cleanupInfo(brandBatchFiles.length ?
        "Preview the first selected video, or use automatic cleanup before branding." :
        "Select your videos to preview existing on-screen text, logos and stickers.");
    }
    updateBrandBatchButton();
    if (changed) updateFullVideoPreview();
  }

  function brandSettingsSnapshot() {
    return {
      brandId: $("brandOnlyProfile").value,
      logoPosition: $("brandOnlyPosition").value,
      logoSize: $("brandLogoSize").value,
      logoOpacity: $("brandLogoOpacity").value,
      logoAlreadyEmbedded: $("brandLogoAlreadyEmbedded").checked,
      textMode: $("brandSubtitleMode").value,
      subtitleStyle: $("brandSubtitleStyle").value,
      followBanner: $("brandFollowBanner").checked,
      preserveExistingSubtitles: $("brandSubtitleMode").value === "existing",
      removeOldLogos: $("removeOldLogos").checked,
      workflowMode: "automatic",
      reviewBeforeRender: false,
      captionVocabulary: $("captionVocabulary").value,
      performancePermission: $("brandPerformancePermission").value,
      releaseReference: $("brandReleaseReference").value,
      cleanupRegions: brandSourceMode === "link" ? [] : cleanupRegions.map(region => ({...region})),
      cleanupAuthorized: true,
      autoCleanup: $("autoCleanup").checked,
      cleanupMode: selectedCleanupMode(),
      cropTop: Number($("brandCropTop").value),
      cropBottom: Number($("brandCropBottom").value),
      rights: $("brandOnlyRights").value,
      audioRights: $("brandOnlyAudio").value,
      originality: $("brandOnlyOriginality").value,
      rightsAcknowledged: false
    };
  }

  function validateBrandSettings(settings, needsAutomaticCleanup) {
    if (![settings.cropTop, settings.cropBottom].every(n => Number.isInteger(n) && n >= 0 && n <= 25) ||
        settings.cropTop + settings.cropBottom > 40) throw new Error("Crop 0–25% per edge, maximum 40% combined.");
  }

  function brandForm(settings, keepExistingText) {
    const form = new FormData();
    form.append("brand_id", settings.brandId);
    form.append("logo_position", settings.logoPosition);
    form.append("logo_size", settings.logoSize);
    form.append("logo_opacity", settings.logoOpacity);
    form.append("logo_already_embedded", String(settings.logoAlreadyEmbedded));
    form.append("subtitle_mode", keepExistingText ? "none" : settings.textMode);
    form.append("subtitle_style", settings.subtitleStyle);
    form.append("follow_banner", String(settings.followBanner));
    form.append("preserve_existing_subtitles", String(keepExistingText || settings.preserveExistingSubtitles));
    form.append("remove_old_logos", String(settings.removeOldLogos !== false));
    form.append("workflow_mode", settings.workflowMode || "automatic");
    form.append("review_before_render", "false");
    form.append("caption_vocabulary", settings.captionVocabulary || "");
    form.append("keep_existing_text", String(keepExistingText));
    form.append("performance_permission", settings.performancePermission);
    form.append("release_reference", settings.releaseReference);
    form.append("cleanup_regions", JSON.stringify(settings.cleanupRegions));
    form.append("cleanup_authorized", String(settings.cleanupAuthorized));
    form.append("auto_cleanup", String(settings.autoCleanup));
    form.append("cleanup_mode", settings.cleanupMode || "deep");
    form.append("crop_top", String(settings.cropTop));
    form.append("crop_bottom", String(settings.cropBottom));
    form.append("rights", settings.rights);
    form.append("audio_rights", settings.audioRights);
    form.append("originality", settings.originality);
    form.append("rights_acknowledged", String(settings.rightsAcknowledged));
    return form;
  }

  async function submitBrandLinks() {
    if (brandBatchBusy) return;
    const parsed = parseBrandLinks($("brandLinks").value, 500);
    if (parsed.error) {
      $("brandLinkStatus").textContent = parsed.error;
      $("brandLinks").focus();
      return;
    }
    if (parsed.urls.length > 20) return openBulkBranding(parsed.urls);
    const settings = brandSettingsSnapshot();
    const keepExistingText = settings.textMode === "existing";
    try { validateBrandSettings(settings, settings.autoCleanup); }
    catch (error) { $("brandBatchStatus").textContent = error.message; return toast(error.message); }
    brandBatchBusy = true;
    updateBrandBatchButton();
    $("brandBatchStatus").textContent = "Adding your video links…";
    try {
      const form = brandForm(settings, keepExistingText);
      form.append("urls", parsed.urls.join("\n"));
      const response = await api("/api/brand-links", {method: "POST", body: form});
      const accepted = (await response.json()).jobs;
      if (!Array.isArray(accepted) || !accepted.length || !accepted.every(job => job.id))
        throw new Error("The server did not return a video job. Check My exports before trying again.");
      await watchAutomaticJobs(accepted);
      linkBatchIds = accepted.map(job => job.id);
      jobs = [...accepted, ...jobs.filter(job => !linkBatchIds.includes(job.id))];
      const first = accepted[0];
      activeJobId = first.id;
      selectedJobId = first.id;
      pendingCompletionId = first.id;
      showingNewProject = false;
      renderedResultsKey = "";
      renderedHistoryKey = "";
      $("results").classList.add("hidden");
      document.body.classList.add("has-results");
      document.body.classList.remove("show-editor");
      renderHistory();
      renderProgress(first);
      $("brandBatchStatus").textContent = accepted.length + (accepted.length === 1 ? " video accepted." : " videos accepted.");
      $("activePanel").scrollIntoView({behavior: "smooth", block: "start"});
      toast(accepted.length === 1 ? "Your link is being converted and branded. The final MP4 will appear here." :
        accepted.length + " videos queued. Follow every video in My exports.");
      await refreshJobs().catch(() => {});
    } catch (error) {
      $("brandBatchStatus").textContent = error.message;
      toast("Unable to start the video: " + error.message);
    } finally {
      brandBatchBusy = false;
      updateBrandBatchButton();
    }
  }

  async function cancelLinkProcessing() {
    const job = jobs.find(item => item.id === selectedJobId) || jobs.find(item => item.id === activeJobId);
    if (!job || job.mode !== "brand_only" || (!isJobActive(job) && job.status !== "awaiting_review") || pipelineCancelBusy) return;
    pipelineCancelBusy = true;
    renderProgress(job);
    try {
      const response = await api("/api/jobs/" + encodeURIComponent(job.id) + "/cancel", {method: "POST"});
      const updated = await response.json();
      const index = jobs.findIndex(item => item.id === job.id);
      if (index >= 0) jobs[index] = updated;
      renderProgress(updated);
      if (updated.status === "cancelled" && reviewJobId === job.id) { reviewJobId=null; $("jobSourceVideo").pause(); $("jobReviewEditor").classList.add("hidden");document.body.classList.remove("reviewing-job"); }
      renderHistory();
      toast("Cancellation requested for this video. Other queued videos will continue.");
    } catch (error) { toast("Unable to cancel: " + error.message); }
    finally {
      pipelineCancelBusy = false;
      renderProgress(jobs.find(item => item.id === job.id));
    }
  }

  function pickBrandBatchFiles(files) {
    if (brandBatchBusy) return;
    const all = Array.from(files || []);
    const limit = config?.max_full_upload_mb ?? config?.max_upload_mb;
    const rejected = [];
    brandBatchFiles = all.filter(file => {
      if (!/\.(mp4|mov|webm|mkv|m4v)$/i.test(file.name) || file.size === 0) {
        rejected.push(file.name + " is empty or uses an unsupported format.");
        return false;
      }
      if (limit && file.size > limit * 1048576) {
        rejected.push(file.name + " exceeds the " + fullVideoLimitLabel() + " limit.");
        return false;
      }
      return true;
    });
    cleanupFileIndex = 0;
    cleanupRegionsByFile = brandBatchFiles.map(() => []);
    cleanupRegions = [];
    $("cleanupFileSelect").replaceChildren();
    brandBatchFiles.forEach((file, index) => {
      const option = document.createElement("option"); option.value = String(index); option.textContent = file.name;
      $("cleanupFileSelect").appendChild(option);
    });
    $("cleanupFileLabel").classList.toggle("hidden", brandBatchFiles.length < 2);
    const count = brandBatchFiles.length;
    $("brandBatchFilesTitle").textContent = count ?
      count + (count === 1 ? " full video selected" : " full videos selected") :
      "Choose videos to brand";
    $("brandBatchFilesDetail").textContent = count ?
      brandBatchFiles.slice(0,3).map(file => file.name).join(" · ") +
        (count > 3 ? " · and " + (count - 3) + " more" : "") :
      "One video or a whole batch · MP4, MOV, MKV, WEBM, M4V";
    const textOptions = $("brandExistingTextOptions");
    textOptions.replaceChildren();
    brandBatchFiles.forEach((file, index) => {
      const label = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = String(index);
      label.append(checkbox, file.name);
      textOptions.append(label);
    });
    $("brandBatchStatus").textContent = rejected.length ? rejected.slice(0, 2).join(" · ") : count ?
      "Ready to upload. You can follow rendering under My exports." :
      "Choose a video to start.";
    if (rejected.length) toast(rejected[0]);
    updateBrandBatchButton();
    updateFullVideoPreview();
    previewCleanupSource();
  }
  function updateBrandBatchButton() {
    const b = $("brandBatchSubmit");
    const fromLink = brandSourceMode === "link";
    const parsed = parseBrandLinks($("brandLinks").value, 500);
    const bulk = fromLink && !parsed.error && parsed.urls.length > 20;
    const textMode = $("brandSubtitleMode").value;
    const textOptions = [...$("brandExistingTextOptions").querySelectorAll("input")];
    const keepsText = textMode === "existing";
    $("brandExistingTextFiles").classList.toggle("hidden", fromLink || !textOptions.length || keepsText);
    $("brandExistingTextFiles").disabled = brandBatchBusy;
    $("brandSubtitleStyle").disabled = textMode !== "auto";
    $("brandFollowBanner").disabled = false;
    const hasSource = fromLink ? !parsed.error : brandBatchFiles.length > 0;
    b.disabled = brandBatchBusy || !hasSource;
    $("brandBatchStop").hidden = !brandBatchBusy || !batchUploadController;
    $("brandBatchStop").disabled = Boolean(batchUploadController?.signal.aborted);
    $("brandSourceFile").disabled = brandBatchBusy;
    $("brandSourceLink").disabled = brandBatchBusy;
    $("brandLinks").disabled = brandBatchBusy;
    $("brandLinkStatus").textContent = $("brandLinks").value.trim() ?
      (parsed.error || parsed.urls.length + (parsed.urls.length === 1 ? " video link ready." : " video links ready.")) : "Paste a link to get started.";
    $("brandLinks").setAttribute("aria-invalid", String(Boolean($("brandLinks").value.trim() && parsed.error)));
    $("brandBulkNotice").classList.toggle("hidden", !bulk);
    $("brandSettings").classList.toggle("hidden", bulk);
    if (bulk) $("brandSettings").open = false;
    $("converterBulkMode").disabled = brandBatchBusy;
    b.textContent = brandBatchBusy ? (fromLink ? "Starting your videos…" : "Uploading batch…") : fromLink ?
      (bulk ? "Continue with " + parsed.urls.length + " branded videos ↗" :
        parsed.urls.length > 1 ? "Create " + parsed.urls.length + " branded videos ↗" : "Create finished video ↗") :
      (brandBatchFiles.length ? "Brand " + brandBatchFiles.length +
        (brandBatchFiles.length === 1 ? " full video ↗" : " full videos ↗") : "Brand full videos ↗");
    updateBrandSettingsSummary();
    if (bulk) {
      $("brandAutomaticSummary").textContent = "Bajo Mundo TV · Original logo · Full MP4 · Automatic external-drive saving";
      $("brandBatchStatus").textContent = brandBatchBusy ?
        "Opening your branded batch…" : "Choose your drive on the next screen; all " + parsed.urls.length + " links will carry over.";
    }
  }
  async function submitBrandBatch() {
    if (brandSourceMode === "link") return submitBrandLinks();
    if (brandBatchBusy || !brandBatchFiles.length) return;
    const settings = brandSettingsSnapshot();
    const existingTextFiles = new Set(Array.from(
      $("brandExistingTextOptions").querySelectorAll("input:checked"), option => Number(option.value)
    ));
    cleanupRegionsByFile[cleanupFileIndex] = cleanupRegions.map(box => ({...box}));
    const queue = brandBatchFiles.map((file, index) => ({
      file, keepExistingText: settings.textMode === "existing" || existingTextFiles.has(index),
      regions: (cleanupRegionsByFile[index] || []).map(box => ({...box}))
    }));
    try { validateBrandSettings(settings, settings.autoCleanup); }
    catch (error) { return toast(error.message); }
    batchUploadController = new AbortController();
    const signal = batchUploadController.signal;
    brandBatchBusy = true; updateBrandBatchButton();
    const total = queue.length, failures = [];
    let sent = 0, processed = 0;
    async function worker() {
      while (queue.length && !signal.aborted) {
        const {file, keepExistingText, regions} = queue.shift();
        const form = brandForm({...settings, cleanupRegions:regions}, keepExistingText);
        try {
          await waitForProcessingCapacity(file, signal);
          const submit = async () => {
            const stagedUpload = {id:form.get("upload_id"),lastActivity:Date.now()};
            while (true) {
              try { return await api("/api/brand-only", {method:"POST", body:form, signal}); }
              catch (error) {
                if (error.status !== 429 || signal.aborted) throw error;
                $("brandBatchStatus").textContent = "Upload staged. Waiting for the current video to finish before starting “" + file.name + "”…";
                await waitCancelable(3000, signal);
                await waitForProcessingCapacity(file, signal, true, stagedUpload);
              }
            }
          };
          const response = await withVideoUpload(form, file, submit,
            percent => {
              $("brandBatchStatus").textContent = "Uploading " + file.name + " · " + percent + "%";
            }, signal, {stageSmall:true,waitForCapacity:true});
          await watchAutomaticJobs([await response.json()]);
          sent++;
        } catch (error) {
          if (signal.aborted || error.name === "AbortError") break;
          failures.push(file.name + ": " + error.message);
        }
        processed++;
        $("brandBatchStatus").textContent =
          "Uploaded " + processed + " / " + total + " · " + sent +
          " accepted · " + failures.length + " failed. Rendering continues in My exports.";
      }
    }
    await worker();
    brandBatchBusy = false; batchUploadController = null; updateBrandBatchButton();
    $("brandBatchStatus").textContent = signal.aborted ?
      "Upload queue stopped. " + sent + " accepted video(s) continue processing; " + (total - sent) + " were not accepted." : failures.length ?
      sent + " accepted; " + failures.length + " failed: " + failures.slice(0,2).join(" · ") :
      sent + " complete videos queued. Monitor and download each MP4 under My exports.";
    if (sent) {
      await refreshJobs().catch(() => {});
      showPage("library", false);
      $("pageLibrary").scrollIntoView({behavior:"smooth",block:"start"});
      toast(sent + " full videos accepted for branding. No clip cutting.");
    }
  }
  function setupBrandOnly() {
    setupCleanupEditor();
    $("brandSourceFile").addEventListener("click", () => setBrandSourceMode("file"));
    $("brandSourceLink").addEventListener("click", () => {
      setBrandSourceMode("link");
      $("brandLinks").focus();
    });
    $("brandLinks").addEventListener("input", updateBrandBatchButton);
    $("autoCleanup").addEventListener("change",updateBrandBatchButton);
    $("removeOldLogos").addEventListener("change",updateBrandBatchButton);
    $("cleanupFileSelect").addEventListener("change", () => {
      cleanupRegionsByFile[cleanupFileIndex] = cleanupRegions.map(box => ({...box}));
      cleanupFileIndex = Number($("cleanupFileSelect").value);
      previewCleanupSource();
    });
    $("cleanupMode").addEventListener("change", () => {
      invalidateCleanupPreview("Cleanup mode changed. Render a new comparison frame.");
      updateBrandBatchButton();
    });
    $("brandCustomLogoBtn").addEventListener("click", () => $("brandCustomLogoFile").click());
    $("brandCustomLogoFile").addEventListener("change", event => {
      uploadFullVideoLogo(event.target.files?.[0]);
    });
    $("brandOnlyProfile").addEventListener("change", () => {
      invalidateCleanupPreview("Channel logo changed. Render a new processed frame.");
      updateFullVideoPreview(true);
    });
    for (const id of ["brandOnlyPosition", "brandLogoSize", "brandLogoOpacity",
                      "brandLogoAlreadyEmbedded", "brandSubtitleMode",
                      "brandSubtitleStyle", "brandFollowBanner"]) {
      $(id).addEventListener("input", () => {
        if (["brandOnlyPosition","brandLogoSize","brandLogoOpacity","brandLogoAlreadyEmbedded"].includes(id))
          invalidateCleanupPreview("Logo settings changed. Reprocess the preview frame.");
        updateFullVideoPreview(false);
      });
      $(id).addEventListener("change", () => updateFullVideoPreview(false));
    }
    for (const id of ["brandCropTop", "brandCropBottom"]) {
      $(id).addEventListener("input",()=>invalidateCleanupPreview("Crop settings changed. Preview the revised frame."));
    }
    $("brandBatchBrowse").addEventListener("click", e => {
      e.stopPropagation(); $("brandBatchFiles").click();
    });
    $("brandBatchDrop").addEventListener("click", e => {
      if (!e.target.closest("button")) $("brandBatchFiles").click();
    });
    $("brandBatchDrop").addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault(); $("brandBatchFiles").click();
      }
    });
    $("brandBatchFiles").addEventListener("change", e => pickBrandBatchFiles(e.target.files));
    $("brandSubtitleMode").addEventListener("change", updateBrandBatchButton);
    $("brandExistingTextOptions").addEventListener("change", () => {
      updateBrandBatchButton();
      updateFullVideoPreview();
    });
    for (const ev of ["dragenter","dragover"]) {
      $("brandBatchDrop").addEventListener(ev, e => {
        e.preventDefault(); $("brandBatchDrop").classList.add("dragging");
      });
    }
    $("brandBatchDrop").addEventListener("dragleave", e => {
      e.preventDefault(); $("brandBatchDrop").classList.remove("dragging");
    });
    $("brandBatchDrop").addEventListener("drop", e => {
      e.preventDefault(); $("brandBatchDrop").classList.remove("dragging");
      pickBrandBatchFiles(e.dataTransfer.files);
    });
    $("brandBatchSubmit").addEventListener("click", submitBrandBatch);
    $("brandBatchStop").addEventListener("click", () => {
      batchUploadController?.abort();
      $("brandBatchStatus").textContent = "Stopping queued uploads. Already accepted videos continue processing.";
      updateBrandBatchButton();
    });
    updateBrandBatchButton();
  }

  function setupActions() {
    document.addEventListener("click", async (event) => {
      const selectedButton = event.target.closest("[data-select]");
      if (selectedButton) {
        selectClip(Number(selectedButton.dataset.select), true);
        $("results").scrollIntoView({behavior:"smooth",block:"start"});
        return;
      }
      const view = event.target.closest("[data-view]");
      const del = event.target.closest("[data-delete]");
      const down = event.target.closest("[data-download]");
      const play = event.target.closest("[data-preview]");
      if (view) {
        const job = jobs.find((j) => j.id === view.dataset.view);
        if (!job) return;
        if (reviewJobId && reviewJobId !== job.id) { reviewJobId = null; reviewLoadedId = null; $("jobSourceVideo").pause(); $("jobReviewEditor").classList.add("hidden");document.body.classList.remove("reviewing-job"); }
        activeJobId = job.id;
        if (job.status !== "completed") selectedJobId = job.id;
        showingNewProject = false;
        document.body.classList.add("has-results");
        document.body.classList.remove("show-editor");
        $("results").classList.toggle("hidden", job.status !== "completed");
        renderProgress(job);
        if (job.status === "completed") {
          renderResults(job);
          showPage(job.source_type === "link" ? "convert" : "create");
          $("results").scrollIntoView({ behavior: "smooth" });
        } else {
          showPage(job.source_type === "link" ? "convert" : "create");
          $("activePanel").scrollIntoView({ behavior: "smooth" });
        }
      } else if (del) remove(del.dataset.delete);
      else if (down && selectedJobId) download(selectedJobId, down.dataset.download);
      else if (play && selectedJobId) preview(selectedJobId, play.dataset.preview);
    });
    $("downloadAll").addEventListener("click", () => {
      const job = jobs.find(j => j.id === selectedJobId);
      if (job?.mode === "brand_only" && job.clips?.[0]?.file)
        download(job.id, job.clips[0].file);
      else if (job?.zip_file) download(job.id, job.zip_file);
    });
    $("stagePlay").addEventListener("click", playSelectedClip);
    $("savedCleanBtn").addEventListener("click",cleanAndRebrandSaved);
    $("reframeBtn").addEventListener("click", createFocusedVersion);
    $("stageDownload").addEventListener("click", () => {
      const job = jobs.find(j => j.id === selectedJobId);
      const clip = job?.clips?.[selectedClipIndex];
      if (clip) download(job.id, clip.file);
    });
    $("stageCoverDownload").addEventListener("click", async () => {
      const job = jobs.find(j => j.id === selectedJobId);
      const clip = job?.clips?.[selectedClipIndex];
      if (!job || !clip) return;
      try {
        const url = await thumbnailUrl(job.id, clip.file);
        const link = document.createElement("a");
        link.href = url;
        link.download = clip.file.replace(".mp4", "-cover.jpg");
        document.body.append(link);
        link.click();
        link.remove();
        toast("Video cover downloaded as JPG.");
      } catch (error) {
        toast("Cover unavailable: " + error.message);
      }
    });
    $("stageCopy").addEventListener("click", async () => {
      const job = jobs.find(j => j.id === selectedJobId);
      const clip = job?.clips?.[selectedClipIndex];
      if (!clip) return;
      const caption = clip.title + "\n\n#Shorts";
      try {
        await navigator.clipboard.writeText(caption);
        toast("Caption copied. Review and personalize it before posting.");
      } catch (_) {
        const promptText = window.prompt("Copy this caption:", caption);
        if (promptText !== null) toast("Caption available to copy.");
      }
    });
    const openEditor = (page = "create", sourceMode = "file") => {
      if (brandBatchBusy) {
        showingNewProject = true;
        document.body.classList.remove("has-results", "reviewing-job"); document.body.classList.add("show-editor");
        $("results").classList.add("hidden"); $("activePanel").classList.add("hidden"); $("jobReviewEditor").classList.add("hidden");
        showPage("create", false); $("brandBatchStatus").scrollIntoView({behavior:"smooth",block:"center"});
        return toast("Your upload queue is waiting or running. You can stop queued uploads here.");
      }
      // Explicitly enter NEW PROJECT instead of leaving the last exported video
      // in front of the form. The 3.5-second poll must not reopen it.
      showingNewProject = true;
      selectedJobId = null;
      reviewJobId = null; reviewLoadedId = null;
      $("jobSourceVideo").pause(); $("jobReviewEditor").classList.add("hidden");document.body.classList.remove("reviewing-job");
      pendingCompletionId = null;
      renderedResultsKey = "";
      $("results").classList.add("hidden");
      $("activePanel").classList.add("hidden");
      document.body.classList.remove("has-results");
      document.body.classList.add("show-editor");
      resetSource();
      setBrandSourceMode(sourceMode);
      $("brandSettings").open = false;
      showPage(page, false);
      $("brandQuick").scrollIntoView({behavior:"smooth",block:"start"});
    };
    $("newProjectBtn").addEventListener("click", () => openEditor(currentPage === "convert" ? "convert" : "create", currentPage === "convert" ? "link" : "file"));
    $("pipelineNewVideo").addEventListener("click", () => openEditor("convert", "link"));
    $("pipelineCancel").addEventListener("click", cancelLinkProcessing);
    $("refreshBtn").addEventListener("click", () => refreshJobs().catch((e) => toast(e.message)));
    $("navCreate").addEventListener("click", () => openEditor());
    $("navLibrary").addEventListener("click", () => showPage("library"));
    $("navConvert").addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      openEditor("convert", "link");
    });
    $("converterBack").addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      openEditor();
    });
    $("standaloneConverter").addEventListener("toggle", () => {
      if ($("standaloneConverter").open) void openConverter();
    });
    $("converterBrandMode").addEventListener("click",()=>setConverterMode("brand"));
    $("converterOnlyMode").addEventListener("click",()=>setConverterMode("only"));
    $("converterBulkMode").addEventListener("click", () => {
      const value = $("brandLinks").value.trim();
      const parsed = parseBrandLinks(value, 500);
      if (value && parsed.error) {
        setConverterMode("brand");
        setBrandSourceMode("link");
        $("brandLinkStatus").textContent = parsed.error;
        $("brandLinks").focus();
        return;
      }
      // Explicit bulk mode is available for even a small 2-link batch.
      void openBulkBranding(value ? parsed.urls : []);
    });
    $("saveCancel").addEventListener("click", () => currentDownload?.controller.abort());
    $("saveConfirm").addEventListener("click", confirmNativeDownload);
    $("saveRetry").addEventListener("click", () => {
      const task = currentDownload;
      if (task && task.phase === "error" && !task.fileSaved) {
        currentDownload = null;
        download(task.jobId, task.file);
      }
    });
    $("saveClose").addEventListener("click", () => {
      if (downloadIsBusy()) return;
      currentDownload = null;
      $("savePanel").classList.add("hidden");
    });
    window.addEventListener("popstate", () => {
      showPage(window.location.pathname.replace(/\/$/, "") === "/convert" ? "convert" : "create", false, false);
    });
    window.addEventListener("message", (event) => {
      const frame = $("converterFrame");
      if (event.origin !== window.location.origin || event.source !== frame.contentWindow ||
          event.data?.type !== "clipconvert:resize") return;
      const requested = Number(event.data.height);
      if (!Number.isFinite(requested)) return;
      const height = Math.max(400, Math.min(30000, Math.ceil(requested)));
      if (Number.parseInt(frame.style.height, 10) !== height) frame.style.height = height + "px";
    });
    window.addEventListener("beforeunload", (event) => {
      if (currentDownload?.phase === "writing") {
        event.preventDefault();
        event.returnValue = "";
      }
    });
    $("authForm").addEventListener("submit", async (event) => {
      event.preventDefault();
      accessKey = $("accessPassword").value;
      $("authError").textContent = "";
      try {
        await refreshJobs();
        await api("/api/media-session", {method: "POST"});
        studioUnlocked = true;
        $("authModal").classList.add("hidden");
        $("accessPassword").value = "";
        if (currentPage === "convert") await openConverter();
      } catch (error) {
        $("authError").textContent = error.message;
        accessKey = "";
      }
    });
  }

  async function openConverter() {
    if (!$("standaloneConverter").open) return;
    if (!studioUnlocked) {
      $("converterState").textContent = "Unlock your studio to open ClipConvert.";
      $("authModal").classList.remove("hidden");
      return;
    }
    if (converterOpening) return converterOpening;
    converterOpening = (async () => {
      const frame = $("converterFrame");
      try {
        await api("/api/media-session", {method: "POST"});
        if (frame.getAttribute("src")) return;
        $("converterState").textContent = "Opening ClipConvert…";
        $("converterState").classList.remove("hidden");
        frame.addEventListener("load", () => {
          $("converterState").classList.add("hidden");
          frame.classList.remove("hidden");
        }, {once: true});
        frame.src = "/clipconvert/?embedded=1";
      } catch (error) {
        $("converterState").textContent = "Unable to open ClipConvert. " + error.message + " Select ClipConvert again to retry.";
        $("converterState").classList.remove("hidden");
      }
    })();
    try { await converterOpening; }
    finally { converterOpening = null; }
  }

  function setConverterMode(mode) {
    converterMode=mode==="only"?"only":"brand";
    const only=converterMode==="only";
    $("converterBrandMode").classList.toggle("active",!only);$("converterBrandMode").setAttribute("aria-pressed",String(!only));
    $("converterOnlyMode").classList.toggle("active",only);$("converterOnlyMode").setAttribute("aria-pressed",String(only));
    $("converterPipelineMount").classList.toggle("hidden",only);
    $("standaloneConverter").classList.toggle("hidden",!only);$("standaloneConverter").open=only;
    $("converterTitle").innerHTML=only?"Your media.<br><span>MP3 or MP4, ready to save.</span>":"Paste a link.<br><span>Get your branded video.</span>";
    $("converterDescription").textContent=only?
      "Convert a YouTube or Facebook link, or upload a file, up to 3 hours long. Choose MP3 audio or MP4 video. File size and output quality depend on available processing space.":
      "Convert a YouTube or Facebook video, apply your channel style automatically, and save the final full-length MP4.";
    $("converterBack").classList.toggle("hidden",only);
    if(only)void openConverter();
  }

  function showPage(page, shouldScroll = true, updateAddress = true) {
    const previousPage = currentPage;
    currentPage = page;
    const createPage = page === "create";
    const convertPage = page === "convert";
    const workspace = $("brandWorkspace");
    const home = convertPage ? $("converterPipelineMount") : $("brandWorkspaceHome");
    if (workspace.parentElement !== home) home.appendChild(workspace);
    if (convertPage && (previousPage !== "convert" || !workspace.dataset.source)) setBrandSourceMode("link");
    if(convertPage && !showingNewProject)setConverterMode("brand");
    $("pageCreate").classList.toggle("hidden", !createPage);
    $("pageLibrary").classList.toggle("hidden", page !== "library");
    $("pageConvert").classList.toggle("hidden", !convertPage);
    $("navCreate").classList.toggle("active", createPage);
    $("navLibrary").classList.toggle("active", page === "library");
    $("navConvert").classList.toggle("active", convertPage);
    if (convertPage) $("navConvert").setAttribute("aria-current", "page");
    else $("navConvert").removeAttribute("aria-current");
    $("pageCrumb").textContent = convertPage ? "CLIPCONVERT" : createPage ?
      (showingNewProject ? "NEW PROJECT" : "PROJECT RESULTS") : "MY EXPORTS";
    if (updateAddress) {
      const path = convertPage ? "/convert" : "/";
      if (window.location.pathname !== path) window.history.pushState({page}, "", path);
    }
    if (page === "library") $("featuredVideo").pause();
    if (convertPage && studioUnlocked) void openConverter();
    if (shouldScroll) window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function workflow() { return window.StudioWorkflow; }

  function applyChannelSettings(settings) {
    const values = {brandId:"brandOnlyProfile",logoPosition:"brandOnlyPosition",logoSize:"brandLogoSize",
      logoOpacity:"brandLogoOpacity",textMode:"brandSubtitleMode",subtitleStyle:"brandSubtitleStyle",
      cleanupMode:"cleanupMode",cropTop:"brandCropTop",cropBottom:"brandCropBottom",captionVocabulary:"captionVocabulary"};
    const checks = {logoAlreadyEmbedded:"brandLogoAlreadyEmbedded",followBanner:"brandFollowBanner",
      autoCleanup:"autoCleanup",removeOldLogos:"removeOldLogos"};
    for (const [key,id] of Object.entries(values)) if (settings[key] !== undefined) $(id).value = String(settings[key]);
    for (const [key,id] of Object.entries(checks)) if (settings[key] !== undefined) $(id).checked = Boolean(settings[key]);
    if (settings.preserveExistingSubtitles) $("brandSubtitleMode").value = "existing";
    updateBrandBatchButton();
    void updateFullVideoPreview(true);
  }

  async function loadChannelPresets(preferredId = null) {
    const data = await (await api("/api/channel-presets")).json();
    channelPresets = Array.isArray(data.presets) ? data.presets : [];
    const select = $("channelPreset");
    select.replaceChildren();
    const blank = document.createElement("option"); blank.value=""; blank.textContent="Current settings"; select.appendChild(blank);
    for (const preset of channelPresets) {
      const option=document.createElement("option"); option.value=preset.id;
      option.textContent=preset.name+(preset.id===data.default_id?" · default":""); select.appendChild(option);
    }
    const id = preferredId || (!presetsLoaded && !brandBatchBusy && !selectedJobId ? data.default_id : null);
    presetsLoaded=true;
    const chosen=channelPresets.find(preset=>preset.id===id);
    if (chosen) { select.value=chosen.id; applyChannelSettings(chosen.settings); }
    $("removeChannelPreset").disabled=!select.value;
    $("channelPresetStatus").textContent=channelPresets.length ? "Saved styles keep logo, cleanup, caption, banner and vocabulary settings." : "Save your settings together as a reusable channel style.";
  }

  async function saveChannelPreset() {
    const name=$("channelPresetName").value.trim();
    if (!name) return toast("Name this channel style first.");
    const button=$("saveChannelPreset"); button.disabled=true;
    try {
      const result=await (await api("/api/channel-presets",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({name,settings:workflow().presetSettings(brandSettingsSnapshot()),set_default:$("channelPresetDefault").checked})})).json();
      await loadChannelPresets(result.id || result.preset?.id);
      $("channelPresetStatus").textContent="Saved “"+name+"”. Source permissions remain separate for each video.";
      $("channelPresetName").value="";
    } catch(error) { $("channelPresetStatus").textContent=error.message; }
    finally { button.disabled=false; }
  }

  async function removeChannelPreset() {
    const preset=channelPresets.find(item=>item.id===$("channelPreset").value);
    if(!preset || !confirm("Remove the saved style “"+preset.name+"”?"))return;
    $("removeChannelPreset").disabled=true;
    try{await api("/api/channel-presets/"+encodeURIComponent(preset.id),{method:"DELETE"});await loadChannelPresets();$("channelPresetName").value="";$("channelPresetStatus").textContent="Saved style removed. Your current video settings are still shown.";}
    catch(error){$("channelPresetStatus").textContent=error.message;$("removeChannelPreset").disabled=false;}
  }

  function waitCancelable(milliseconds, signal) {
    return new Promise((resolve, reject) => {
      const aborted = () => { clearTimeout(timer); signal?.removeEventListener("abort",aborted); reject(new DOMException("Upload queue stopped.","AbortError")); };
      const timer = setTimeout(() => { signal?.removeEventListener("abort",aborted); resolve(); }, milliseconds);
      if (signal?.aborted) aborted(); else signal?.addEventListener("abort",aborted,{once:true});
    });
  }

  async function waitForProcessingCapacity(file, signal, staged = false, stagedUpload = null) {
    const reserve=180*1048576, required=(staged?0:Number(file.size)||0)+reserve;
    const started=Date.now();
    while (true) {
      if(signal?.aborted)throw new DOMException("Upload queue stopped.","AbortError");
      if(staged && stagedUpload?.id && Date.now()-stagedUpload.lastActivity>=30000){
        // Keep completed bytes alive only while this cancelable wait is active.
        // An empty final-offset PUT refreshes the lease without uploading again.
        const heartbeat=await (await api("/api/video-uploads/"+encodeURIComponent(stagedUpload.id)+"?offset="+file.size,
          {method:"PUT",body:new Uint8Array(0),signal})).json();
        if(Number(heartbeat.offset)!==Number(file.size))throw new Error("The staged upload is no longer complete. Select the original file and try again.");
        stagedUpload.lastActivity=Date.now();
      }
      const status=await (await api("/api/studio-status",{signal})).json();
      const queue=status.queue || {}, storage=status.storage || {}, checks=status.checks || {};
      if(checks.ffmpeg===false || checks.ffprobe===false)throw new Error("The video engine is unavailable. Wait for it to recover before uploading.");
      if(Number(storage.total_bytes)>0 && required>Number(storage.total_bytes))throw new Error("This file needs "+bytesLabel(required)+" of temporary space, exceeding this server's capacity. Choose a smaller source.");
      const free=Number(storage.free_bytes), active=Number(queue.active || queue.capacity?.active_count || 0);
      const receiving=staged?0:Number(queue.receiving_count || queue.capacity?.receiving_count || 0);
      if(Number.isFinite(free) && free>=required && !active && !receiving)return;
      const waited=Math.floor((Date.now()-started)/1000);
      $("brandBatchStatus").textContent=Number.isFinite(free) && free<required ?
        "Waiting for space for “"+file.name+"”: needs "+bytesLabel(required)+", "+bytesLabel(free)+" free. Save finished videos in My exports to release space. Waited "+waited+"s; you can stop queued uploads." :
        "Waiting to upload “"+file.name+"” while "+(active+receiving || "another")+" video(s) use the processing space. Waited "+waited+"s; you can stop queued uploads.";
      await waitCancelable(3000,signal);
    }
  }

  function bytesLabel(value) {
    const number=Number(value);
    if (!Number.isFinite(number)) return "unknown";
    return number>=1073741824 ? (number/1073741824).toFixed(1)+" GB" : Math.round(number/1048576)+" MB";
  }

  async function refreshCapacity() {
    capacityLastChecked=Date.now();
    try {
      const data=await (await api("/api/studio-status")).json();
      const storage=data.storage || {}, queue=data.queue || {};
      $("capacityHeading").textContent=data.ready ? "Ready for your next video" : "Processing needs attention";
      const details=[Number(queue.active || 0)+" processing",Number(queue.queued || 0)+" queued"];
      if (storage.free_bytes!==undefined) details.push(bytesLabel(storage.free_bytes)+" processing space free");
      if (storage.reserved_bytes) details.push(bytesLabel(storage.reserved_bytes)+" reserved for uploads");
      for (const warning of (data.warnings || []).slice(0,2)) details.push(typeof warning==="string"?warning:warning.message || "Check processing capacity");
      $("capacityDetails").textContent=details.join(" · ");
    } catch(error) { $("capacityHeading").textContent="Capacity unavailable"; $("capacityDetails").textContent=error.message; }
  }

  async function rememberAutoSave() {
    if (!autoSaveStore) return false;
    try { await autoSaveStore.write(autoSaveState); return true; }
    catch (_) { $("autoSaveStatus").textContent="This folder works while the tab stays open. Your browser could not remember it for next time."; return false; }
  }

  function autoSaveLabel(message) {
    const supported=typeof window.showDirectoryPicker==="function";
    $("autoSaveFolder").disabled=!supported;
    $("autoSaveEnabled").disabled=!supported || !autoSaveState.directory;
    $("autoSaveEnabled").checked=Boolean(autoSaveState.enabled);
    $("autoSaveReconnect").hidden=!autoSaveState.directory || !autoSavePaused;
    if (message) $("autoSaveStatus").textContent=message;
    else $("autoSaveStatus").textContent=!supported ? "This browser uses Download and the saved-file confirmation. Chrome or Edge can save automatically to a chosen folder." :
      autoSaveState.directory ? (autoSaveState.enabled?"Automatic saving to “":"Folder selected: “")+autoSaveState.directory.name+"”. Finished videos save when processing completes." :
      "Optional: choose a folder once to save finished videos automatically. Otherwise, use Download when your video is ready.";
  }

  async function chooseAutoSaveFolder() {
    try {
      const directory=await window.showDirectoryPicker({mode:"readwrite",id:"shorts-factory-exports"});
      if (!await workflow().permission(directory,true)) throw new Error("Folder access was not granted. Server videos stay available.");
      autoSaveState.directory=directory; autoSaveState.enabled=true; autoSavePaused=false;
      await rememberAutoSave(); autoSaveLabel(); void pumpAutoSave();
    } catch(error) { if (error.name!=="AbortError") autoSaveLabel(error.message); }
  }

  async function reconnectAutoSaveFolder() {
    try {
      if (!await workflow().permission(autoSaveState.directory,true)) throw new Error("Allow access to your chosen folder, or choose another folder.");
      autoSavePaused=false; autoSaveState.enabled=true;
      for (const item of Object.values(autoSaveState.jobs)) if (item.phase==="paused") item.phase="waiting";
      await rememberAutoSave(); autoSaveLabel(); void pumpAutoSave();
    } catch(error) { autoSaveLabel(error.message); }
  }

  async function watchAutomaticJobs(accepted) {
    if (!autoSaveState.enabled || !autoSaveState.directory) return;
    for (const job of accepted) if (job?.id) autoSaveState.jobs[job.id]={phase:"waiting"};
    await rememberAutoSave(); autoSaveLabel();
  }

  async function pumpAutoSave() {
    if (autoSaveBusy || autoSavePaused || !autoSaveState.enabled || !autoSaveState.directory || downloadIsBusy() ||
        currentDownload && ["awaiting-confirmation","cleanup-needed"].includes(currentDownload.phase)) return;
    const pending=jobs.filter(job=>autoSaveState.jobs[job.id]);
    const saved=pending.find(job=>autoSaveState.jobs[job.id].phase==="saved");
    const job=saved || pending.find(item=>workflow().automaticCandidate(item) && autoSaveState.jobs[item.id].phase!=="paused");
    if (!job) {
      if (pending.some(item=>item.status==="completed" && workflow().needsQualityReview(item)))
        autoSaveLabel("A video is not ready for automatic saving yet. Your finished downloads remain in My exports.");
      return;
    }
    const clip=(job.clips || []).find(clipAvailable);
    if (!clip) { delete autoSaveState.jobs[job.id]; await rememberAutoSave(); return; }
    autoSaveBusy=true;
    const entry=autoSaveState.jobs[job.id];
    const task={jobId:job.id,file:clip.file,name:entry.name || downloadName(job,clip.file),phase:"preparing",fileSaved:entry.phase==="saved",
      receipt:entry.receipt || null,native:false,automatic:true,controller:new AbortController()};
    currentDownload=task;
    try {
      if (entry.phase==="saved" && entry.receipt) {
        await finishSavedDownload(task);
      } else {
        showDownload(task,"Saving automatically","Saving your finished video to your selected folder…",0);
        const result=await workflow().saveAutomatic({directory:autoSaveState.directory,job,clip,name:task.name,request:api,
          saveToHandle:window.StudioDownloads.saveToHandle,signal:task.controller.signal,
          onReceipt(receipt,name){task.receipt=receipt;task.name=name;task.phase="writing";},
          onProgress(bytes,total){showDownload(task,"Saving automatically · "+Math.floor(bytes*100/total)+"%","Keep this studio open while your video is saved.",Math.floor(bytes*100/total));},
          async onSaved(receipt,name){task.fileSaved=true;autoSaveState.jobs[job.id]={phase:"saved",receipt,name};await rememberAutoSave();},
          confirm:()=>finishSavedDownload(task)});
        if (!result.confirmed) {
          task.phase="cleanup-needed";
          showDownload(task,"Saved · cleanup needs another try","Your local file is saved. "+result.cleanupError.message+" Select Retry cleanup.",100);
          return;
        }
      }
      delete autoSaveState.jobs[job.id]; await rememberAutoSave(); autoSaveLabel("Saved “"+task.name+"” to “"+autoSaveState.directory.name+"”. The saved server video was removed.");
    } catch(error) {
      if (task.fileSaved) {
        task.phase="cleanup-needed";
        showDownload(task,"Saved · cleanup needs another try","Your local file was saved. "+error.message+" Retry cleanup when connected.",100);
      } else {
        entry.phase="paused"; autoSavePaused=true;
        task.phase=error.name==="AbortError"?"canceled":"error";
        showDownload(task,error.name==="AbortError"?"Automatic save canceled":"Automatic save paused",error.message+" Your server copy is still available.");
        autoSaveLabel("Automatic saving paused. "+error.message+" Reconnect the folder when ready, or download manually.");
        await rememberAutoSave();
      }
    } finally { autoSaveBusy=false; }
  }

  async function retryPipelineJob() {
    const job=jobs.find(item=>item.id===selectedJobId) || jobs.find(item=>item.id===activeJobId);
    if (!job) return;
    const file=$("pipelineRetryUpload").files[0] || $("resultRetryUpload").files[0];
    if ((!job.source_url || job.retryable===false) && !file && !job.source_available) {
      $("pipelineRetryUploadLabel").hidden=false; return toast("Choose the original video to retry with this project's settings.");
    }
    const button=$("pipelineRetry");button.disabled=true;
    try {
      const form=new FormData();
      const submit=()=>api("/api/jobs/"+encodeURIComponent(job.id)+"/retry",{method:"POST",body:form});
      const response=file?await withVideoUpload(form,file,submit,percent=>{$("progressNote").textContent="Uploading original · "+percent+"%";}):await submit();
      const updated=await response.json();
      activeJobId=updated.id;selectedJobId=updated.id;pendingCompletionId=updated.id;showingNewProject=false;
      await watchAutomaticJobs([updated]);await refreshJobs();
      $("pipelineRetryUpload").value="";$("resultRetryUpload").value="";toast("Your video is queued again with its saved settings.");
    } catch(error){toast(error.message);}
    finally{button.disabled=false;}
  }

  function renderMaskTiming(container, regions, prefix) {
    if (!container) return;
    container.replaceChildren();
    regions.forEach((region,index)=>{
      const row=document.createElement("div");row.className="mask-timing-row";row.dataset.maskIndex=String(index);row.dataset.maskGroup=prefix;
      const label=document.createElement("strong");label.textContent="Area "+(index+1);row.appendChild(label);
      const scope=document.createElement("label"),check=document.createElement("input");check.type="checkbox";check.dataset.maskTimed="true";check.checked=region.start!==undefined;
      scope.append(check,"Only during these seconds");row.appendChild(scope);
      for(const [key,title] of [["start","From"],["end","To"]]){
        const field=document.createElement("label"),input=document.createElement("input");input.type="number";input.min="0";input.max="14400";input.step="0.1";input.dataset.maskTime=key;
        input.value=String(region[key] ?? (key==="start"?0:Math.max(1,Number((prefix==="job"?$("jobSourceVideo"):$("cleanupVideo")).duration)||1)));
        input.disabled=!check.checked;input.setAttribute("aria-label","Area "+(index+1)+" "+title.toLowerCase()+" seconds");field.append(title,input);row.appendChild(field);
      }
      if(prefix==="job"){const remove=document.createElement("button");remove.type="button";remove.dataset.maskRemove=String(index);remove.textContent="Remove";row.appendChild(remove);}
      container.appendChild(row);
    });
  }

  function editMaskTiming(event,prefix) {
    const row=event.target.closest("[data-mask-index]");if(!row)return;
    const regions=prefix==="job"?reviewRegions:cleanupRegions;
    const index=Number(row.dataset.maskIndex),original=regions[index];if(!original)return;
    const region={...original};
    const timed=row.querySelector("[data-mask-timed]").checked;
    if(timed){
      const start=Number(row.querySelector('[data-mask-time="start"]').value),end=Number(row.querySelector('[data-mask-time="end"]').value);
      if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end-start<.01||end>14400){toast("Use an end time after the start, within this video.");if(prefix==="job")renderJobMasks();else renderCleanupBoxes();return;}
      region.start=start;region.end=end;
    }else{delete region.start;delete region.end;}
    const changed=regions.map((item,position)=>position===index?region:item);
    if(!workflow().validManualRegions(changed)){toast("Use up to 12 full-video or 48 timed areas, covering at most 30% of the picture at once.");if(prefix==="job")renderJobMasks();else renderCleanupBoxes();return;}
    if(prefix==="job"){reviewRegions=changed;renderJobMasks();}else{cleanupRegions=changed;renderCleanupBoxes();invalidateCleanupPreview("Time range changed. Preview the current frame again.");}
  }

  function renderJobMasks() {
    const layer=$("jobCleanupLayer");layer.replaceChildren();
    for(const [index,region] of reviewRegions.entries()){
      const box=document.createElement("div");box.className="cleanup-box";box.style.left=region.x+"%";box.style.top=region.y+"%";box.style.width=region.w+"%";box.style.height=region.h+"%";
      const label=document.createElement("span");label.textContent="Remove "+(index+1);box.appendChild(label);layer.appendChild(box);
    }
    const candidate=reviewCandidates[selectedReviewCandidate];
    if(candidate && [candidate.x,candidate.y,candidate.w,candidate.h].every(Number.isFinite)){
      const x=Math.max(0,Math.min(100,candidate.x)),y=Math.max(0,Math.min(100,candidate.y));
      const box=document.createElement("div");box.className="cleanup-box suggested";
      box.style.left=x+"%";box.style.top=y+"%";box.style.width=Math.max(0,Math.min(100-x,candidate.w))+"%";box.style.height=Math.max(0,Math.min(100-y,candidate.h))+"%";
      const label=document.createElement("span");label.textContent="Inspect candidate "+(selectedReviewCandidate+1);box.appendChild(label);layer.appendChild(box);
    }
    renderMaskTiming($("jobMaskList"),reviewRegions,"job");
    renderReviewCandidates();
    $("jobFrameComparison").classList.add("hidden");
  }

  function candidateSelection(candidate) {
    const region={x:candidate.x,y:candidate.y,w:candidate.w,h:candidate.h};
    if(candidate.start!==undefined || candidate.end!==undefined){region.start=candidate.start;region.end=candidate.end;}
    if(!workflow().validManualRegions([region]))return {region,error:"Choose a valid time range, or draw smaller areas. Top/bottom crop can remove graphics at an edge."};
    if(reviewRegions.some(existing=>["x","y","w","h","start","end"].every(key=>existing[key]===region[key])))return {region,error:"This area is already selected below."};
    if(!workflow().validManualRegions([...reviewRegions,region]))return {region,error:"Remove another area or narrow its time range first. At most 30% of the picture can be repaired at once."};
    return {region,error:""};
  }

  function renderReviewCandidates() {
    const section=$("jobReviewCandidates"),list=$("jobCandidateList");list.replaceChildren();
    section.classList.toggle("hidden",!reviewCandidates.length);
    reviewCandidates.forEach((candidate,index)=>{
      const row=document.createElement("div");row.className="review-candidate";row.dataset.candidateIndex=String(index);
      row.classList.toggle("selected",selectedReviewCandidate===index);
      const title=document.createElement("strong");title.textContent="Candidate "+(index+1);row.appendChild(title);
      const detail=document.createElement("p");detail.textContent=String(candidate.message || (candidate.reason==="large_automatic_area" ?
        "This large area was held for review because repairing it could damage the picture." : "Check whether this graphic should be removed or belongs in the scene."));row.appendChild(detail);
      if(candidate.start!==undefined || candidate.end!==undefined){
        const times=document.createElement("div");times.className="candidate-times";
        for(const [key,label] of [["start","From"],["end","To"]]){
          const field=document.createElement("label"),input=document.createElement("input");input.type="number";input.min="0";input.max="14400";input.step="0.1";
          input.value=Number.isFinite(candidate[key])?String(candidate[key]):"";input.dataset.candidateTime=key;
          input.setAttribute("aria-label","Candidate "+(index+1)+" "+label.toLowerCase()+" seconds");field.append(label,input);times.appendChild(field);
        }
        row.appendChild(times);
      }
      const selection=candidateSelection(candidate),actions=document.createElement("div");actions.className="workflow-actions";
      const inspect=document.createElement("button");inspect.type="button";inspect.dataset.candidateInspect=String(index);inspect.textContent="Inspect area";inspect.setAttribute("aria-pressed",String(selectedReviewCandidate===index));actions.appendChild(inspect);
      const add=document.createElement("button");add.type="button";add.dataset.candidateAdd=String(index);add.textContent="Use this area";add.disabled=Boolean(selection.error);actions.appendChild(add);row.appendChild(actions);
      if(selection.error){const help=document.createElement("p");help.className="candidate-help";help.textContent=selection.error;row.appendChild(help);}
      list.appendChild(row);
    });
  }

  function inspectReviewCandidate(index) {
    const candidate=reviewCandidates[index];if(!candidate)return;
    selectedReviewCandidate=index;
    const video=$("jobSourceVideo");video.pause();
    if(Number.isFinite(candidate.start) && video.readyState>0)video.currentTime=Math.max(0,Math.min(Number.isFinite(video.duration)?video.duration:candidate.start,candidate.start));
    renderJobMasks();$("jobSourceShell").scrollIntoView({behavior:"smooth",block:"center"});
    $("jobReviewStatus").textContent="Candidate "+(index+1)+" is highlighted in blue. Inspect it, then choose Use this area or draw a smaller selection.";
  }

  function addReviewCandidate(index) {
    const candidate=reviewCandidates[index];if(!candidate)return;
    const selection=candidateSelection(candidate);if(selection.error)return toast(selection.error);
    reviewRegions.push(selection.region);selectedReviewCandidate=null;renderJobMasks();
    $("jobReviewStatus").textContent="Candidate "+(index+1)+" added to this video's cleanup plan. Preview the frame and adjust its time range if needed.";
  }

  function reviewedSettings() {
    const settings={...brandSettingsSnapshot(),cleanupRegions:reviewRegions,cleanupMode:$("jobCleanupMode").value,
      cleanupAuthorized:true,preserveExistingSubtitles:$("jobPreserveSubtitles").checked,
      removeOldLogos:$("jobRemoveLogos").checked,followBanner:$("jobFollowBanner").checked,reviewBeforeRender:false,
      cropTop:Number($("jobCropTop").value),cropBottom:Number($("jobCropBottom").value)};
    if(settings.textMode==="existing")settings.textMode="none";
    if(![settings.cropTop,settings.cropBottom].every(value=>Number.isInteger(value)&&value>=0&&value<=25) || settings.cropTop+settings.cropBottom>40)
      throw new Error("Crop 0–25% per edge, maximum 40% combined.");
    if(!workflow().validManualRegions(reviewRegions))throw new Error("Use up to 12 full-video or 48 timed areas, covering at most 30% of the picture at once.");
    return settings;
  }

  function renderCaptionCues() {
    const pageSize=40,total=Math.max(1,Math.ceil(reviewCues.length/pageSize));
    reviewCuePage=Math.max(0,Math.min(reviewCuePage,total-1));
    const container=$("captionCueRows");container.replaceChildren();
    if(!reviewCues.length){const p=document.createElement("p");p.textContent="No generated captions for this video. Add a caption, or keep the original audio without added text.";container.appendChild(p);}
    reviewCues.slice(reviewCuePage*pageSize,(reviewCuePage+1)*pageSize).forEach((cue,offset)=>{
      const index=reviewCuePage*pageSize+offset,row=document.createElement("div");row.className="caption-cue";row.dataset.cueIndex=String(index);
      const times=document.createElement("div");times.className="caption-cue-times";
      for(const [key,label] of [["start","Start"],["end","End"]]){const field=document.createElement("label"),input=document.createElement("input");input.type="number";input.min="0";input.step="0.01";input.value=String(cue[key]);input.dataset.cueField=key;input.setAttribute("aria-label","Caption "+(index+1)+" "+label.toLowerCase()+" seconds");field.append(label,input);times.appendChild(field);}
      const jump=document.createElement("button");jump.type="button";jump.textContent="Play";jump.dataset.cuePlay=String(index);times.appendChild(jump);
      const remove=document.createElement("button");remove.type="button";remove.textContent="Remove";remove.dataset.cueRemove=String(index);times.appendChild(remove);row.appendChild(times);
      const text=document.createElement("textarea");text.value=cue.text || "";text.maxLength=500;text.rows=2;text.dataset.cueField="text";text.setAttribute("aria-label","Caption "+(index+1)+" text");row.appendChild(text);container.appendChild(row);
    });
    $("captionPageLabel").textContent=reviewCues.length+" captions · page "+(reviewCuePage+1)+" of "+total;
    $("captionPrev").disabled=reviewCuePage===0;$("captionNext").disabled=reviewCuePage>=total-1;
  }

  async function openJobEditor(job) {
    if(!job)return;
    if(!job.source_available && job.status!=="awaiting_review")return toast("The original was removed after saving. Upload it again or retry its source link to make a new version.");
    reviewJobId=job.id;reviewLoadedId=job.id;reviewCuePage=0;reviewCues=[];
    document.body.classList.add("reviewing-job");
    reviewRegions=(Array.isArray(job.cleanup_regions_applied)?job.cleanup_regions_applied:job.cleanup_regions || []).map(region=>({...region}));
    reviewCandidates=(job.source_scan?.review_candidates || []).filter(candidate=>candidate && typeof candidate==="object").map(candidate=>({...candidate}));selectedReviewCandidate=null;
    applyChannelSettings(workflow().jobSettings(job));
    for(const [id,key] of [["brandOnlyRights","rights"],["brandOnlyAudio","audio_rights"],["brandOnlyOriginality","originality"],["brandPerformancePermission","performance_permission"],["brandReleaseReference","release_reference"]])if(job[key]!==undefined)$(id).value=job[key];
    $("jobCleanupMode").value=job.cleanup_mode || "deep";$("jobPreserveSubtitles").checked=Boolean(job.preserve_existing_subtitles || job.keep_existing_text);
    $("jobRemoveLogos").checked=job.remove_old_logos!==false;$("jobFollowBanner").checked=Boolean(job.follow_banner);
    $("jobCropTop").value=String(job.crop_top || 0);$("jobCropBottom").value=String(job.crop_bottom || 0);
    $("jobReviewTitle").textContent="Edit “"+job.filename+"”";
    $("jobReviewNote").textContent=job.status==="awaiting_review" && job.note ? job.note : "The original stays private until your finished video is safely saved. Your current cleanup plan is selected below.";
    $("jobReviewEditor").classList.remove("hidden");$("jobReviewStatus").textContent="Loading the private original and captions…";
    $("jobFrameComparison").classList.add("hidden");renderJobMasks();renderCaptionCues();
    try{
      await api("/api/media-session",{method:"POST"});
      if(reviewJobId!==job.id)return;
      $("jobSourceVideo").src="/api/jobs/"+encodeURIComponent(job.id)+"/source";
      const captions=await (await api("/api/jobs/"+encodeURIComponent(job.id)+"/captions")).json();
      if(reviewJobId!==job.id)return;
      reviewCues=(captions.cues || []).map(cue=>({start:Number(cue.start),end:Number(cue.end),text:String(cue.text || "")}));
      renderCaptionCues();$("jobReviewStatus").textContent="Review the video, adjust only this video's areas or captions, then render.";
      $("jobReviewEditor").scrollIntoView({behavior:"smooth",block:"start"});
    }catch(error){$("jobReviewStatus").textContent=error.message;}
  }

  async function previewJobFrame() {
    const video=$("jobSourceVideo");if(!video.videoWidth || video.readyState<2)return toast("Wait for the original video picture to load.");
    const button=$("jobFramePreview");button.disabled=true;video.pause();
    try{
      const scale=Math.min(1,1600/Math.max(video.videoWidth,video.videoHeight)),canvas=document.createElement("canvas");
      canvas.width=Math.max(96,Math.round(video.videoWidth*scale));canvas.height=Math.max(96,Math.round(video.videoHeight*scale));
      canvas.getContext("2d",{alpha:false}).drawImage(video,0,0,canvas.width,canvas.height);
      const frame=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.9));if(!frame)throw new Error("Could not capture this frame.");
      const settings=reviewedSettings();
      const form=brandForm(settings,$("jobPreserveSubtitles").checked);form.append("frame",frame,"review-frame.jpg");form.append("timestamp",String(video.currentTime));
      const after=await (await api("/api/cleanup/preview",{method:"POST",body:form})).blob();
      for(const url of reviewFrameUrls)URL.revokeObjectURL(url);reviewFrameUrls=[URL.createObjectURL(frame),URL.createObjectURL(after)];
      $("jobFrameBefore").src=reviewFrameUrls[0];$("jobFrameAfter").src=reviewFrameUrls[1];$("jobFrameComparison").classList.remove("hidden");
      $("jobReviewStatus").textContent="Processed frame at "+clock(video.currentTime)+". This checks the selected areas; inspect other moments too.";
    }catch(error){$("jobReviewStatus").textContent=error.message;}
    finally{button.disabled=false;}
  }

  async function renderReviewedVideo() {
    const job=jobs.find(item=>item.id===reviewJobId);if(!job)return;
    const button=$("renderReviewedVideo");button.disabled=true;
    try{
      const duration=Number($("jobSourceVideo").duration) || job.source_duration || job.clip_length;
      const cues=workflow().validateCues(reviewCues,duration);
      const settings=reviewedSettings();
      if(cues.length && !settings.preserveExistingSubtitles)settings.textMode="auto";
      const form=brandForm(settings,settings.preserveExistingSubtitles);form.append("caption_cues",JSON.stringify(cues));
      const updated=await (await api("/api/jobs/"+encodeURIComponent(job.id)+"/render",{method:"POST",body:form})).json();
      reviewLoadedId=null;reviewJobId=null;$("jobSourceVideo").pause();$("jobSourceVideo").removeAttribute("src");$("jobReviewEditor").classList.add("hidden");document.body.classList.remove("reviewing-job");
      activeJobId=updated.id;selectedJobId=updated.id;pendingCompletionId=updated.id;showingNewProject=false;renderedResultsKey="";
      await watchAutomaticJobs([updated]);await refreshJobs();toast("Your revised full video is queued. Its finished quality checks will appear here.");
    }catch(error){$("jobReviewStatus").textContent=error.message;}
    finally{button.disabled=false;}
  }

  async function downloadCaptionFile(extension) {
    if(!reviewJobId)return;
    try{
      const text=workflow().subtitleText(reviewCues,extension,Number($("jobSourceVideo").duration));
      const url=URL.createObjectURL(new Blob([text],{type:extension==="vtt"?"text/vtt;charset=utf-8":"application/x-subrip;charset=utf-8"})),anchor=document.createElement("a");anchor.href=url;anchor.download="captions-"+reviewJobId.slice(-8)+"."+extension;
      document.body.appendChild(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
      toast("Downloaded your current edited captions as "+extension.toUpperCase()+".");
    }catch(error){toast(error.message);}
  }

  function renderQualityReview(job) {
    const review=job?.quality_review || {},findings=review.findings || review.checks || [];
    const fingerprint=job?.id+"/"+job?.updated_at+"/"+JSON.stringify(review);
    if(fingerprint===qualityFingerprint)return;qualityFingerprint=fingerprint;
    const container=$("qualityFindings");container.replaceChildren();
    for(const url of qualityFrameUrls)URL.revokeObjectURL(url);qualityFrameUrls=[];
    const needsReview=workflow().needsQualityReview(job || {});
    $("approveResult").hidden=job?.workflow_mode!=="review" || job?.status!=="completed" || !needsReview || !availableExports(job);
    $("editResult").disabled=!job?.source_available;
    $("qualityApprovalStatus").textContent=review.approved || review.approved_at || job?.review_approved ? "You approved this version for saving." :
      review.status==="passed" ? "Automated checks passed for the sampled moments. Your complete video remains available to review." :
      "Processing notes are optional. Your finished video is available to download.";
    for(const finding of findings.slice(0,24)){
      const article=document.createElement("div");article.className="quality-finding";
      const text=document.createElement("p");text.textContent=finding.message || finding.reason || "Inspect this moment.";article.appendChild(text);
      const time=Number(finding.start ?? finding.time);
      if(Number.isFinite(time)){const jump=document.createElement("button");jump.type="button";jump.textContent="Inspect "+clock(time);jump.addEventListener("click",async()=>{
        const current=jobs.find(item=>item.id===job.id);if(!current)return;
        if($("featuredVideo").classList.contains("hidden"))await playSelectedClip();
        $("featuredVideo").currentTime=time;$("featuredVideo").pause();$("stageMedia").scrollIntoView({behavior:"smooth",block:"center"});
      });article.appendChild(jump);}
      if(finding.before_preview || finding.after_preview){const frames=document.createElement("div");frames.className="quality-frames";
        for(const [key,label] of [["before_preview","Before"],["after_preview","After"]]){
          const path=finding[key];if(typeof path!=="string" || !path.startsWith("/api/jobs/"+encodeURIComponent(job.id)+"/"))continue;
          const figure=document.createElement("figure"),image=document.createElement("img"),caption=document.createElement("figcaption");image.alt=label+" at "+clock(time || 0);caption.textContent=label;figure.append(image,caption);frames.appendChild(figure);
          api(path).then(response=>response.blob()).then(blob=>{if(qualityFingerprint!==fingerprint)return;const url=URL.createObjectURL(blob);qualityFrameUrls.push(url);image.src=url;}).catch(()=>{image.alt=label+" preview unavailable";});
        }article.appendChild(frames);
      }
      container.appendChild(article);
    }
  }

  async function approveVideoReview() {
    const job=jobs.find(item=>item.id===selectedJobId);if(!job)return;
    const button=$("approveResult");button.disabled=true;
    try{
      await api("/api/jobs/"+encodeURIComponent(job.id)+"/review/approve",{method:"POST"});
      qualityFingerprint="";await refreshJobs();autoSavePaused=false;void pumpAutoSave();
    }catch(error){$("qualityApprovalStatus").textContent=error.message;}
    finally{button.disabled=false;}
  }

  function setupReliableWorkflow() {
    $("saveChannelPreset").addEventListener("click",saveChannelPreset);
    $("removeChannelPreset").addEventListener("click",removeChannelPreset);
    $("channelPreset").addEventListener("change",()=>{const preset=channelPresets.find(item=>item.id===$("channelPreset").value);$("removeChannelPreset").disabled=!preset;if(preset){applyChannelSettings(preset.settings);$("channelPresetName").value=preset.name;}});
    $("capacityRefresh").addEventListener("click",refreshCapacity);
    $("autoSaveFolder").addEventListener("click",chooseAutoSaveFolder);
    $("autoSaveReconnect").addEventListener("click",reconnectAutoSaveFolder);
    $("autoSaveEnabled").addEventListener("change",async()=>{autoSaveState.enabled=$("autoSaveEnabled").checked;autoSavePaused=false;await rememberAutoSave();autoSaveLabel();void pumpAutoSave();});
    $("pipelineRetry").addEventListener("click",retryPipelineJob);
    $("pipelineReview").addEventListener("click",()=>openJobEditor(jobs.find(item=>item.id===selectedJobId) || jobs.find(item=>item.id===activeJobId)));
    $("regenerateResult").addEventListener("click",retryPipelineJob);
    $("editResult").addEventListener("click",()=>openJobEditor(jobs.find(item=>item.id===selectedJobId)));
    $("approveResult").addEventListener("click",approveVideoReview);
    $("closeJobEditor").addEventListener("click",()=>{$("jobSourceVideo").pause();$("jobReviewEditor").classList.add("hidden");reviewJobId=null;document.body.classList.remove("reviewing-job");});
    $("cleanupRegionTiming").addEventListener("change",event=>editMaskTiming(event,"cleanup"));
    $("jobMaskList").addEventListener("change",event=>editMaskTiming(event,"job"));
    $("jobMaskList").addEventListener("click",event=>{const target=event.target.closest("[data-mask-remove]");if(target){reviewRegions.splice(Number(target.dataset.maskRemove),1);renderJobMasks();}});
    $("jobClearMasks").addEventListener("click",()=>{reviewRegions=[];renderJobMasks();});
    $("jobCandidateList").addEventListener("click",event=>{const inspect=event.target.closest("[data-candidate-inspect]"),add=event.target.closest("[data-candidate-add]");if(inspect)inspectReviewCandidate(Number(inspect.dataset.candidateInspect));if(add)addReviewCandidate(Number(add.dataset.candidateAdd));});
    $("jobCandidateList").addEventListener("change",event=>{const row=event.target.closest("[data-candidate-index]"),key=event.target.dataset.candidateTime;if(!row || !["start","end"].includes(key))return;reviewCandidates[Number(row.dataset.candidateIndex)][key]=event.target.value===""?NaN:Number(event.target.value);renderJobMasks();});
    for(const id of ["jobCleanupMode","jobPreserveSubtitles","jobRemoveLogos","jobFollowBanner","jobCropTop","jobCropBottom"])$(id).addEventListener("change",()=>$("jobFrameComparison").classList.add("hidden"));
    $("jobFramePreview").addEventListener("click",previewJobFrame);
    $("renderReviewedVideo").addEventListener("click",renderReviewedVideo);
    $("captionDownloadSrt").addEventListener("click",()=>downloadCaptionFile("srt"));
    $("captionDownloadVtt").addEventListener("click",()=>downloadCaptionFile("vtt"));
    $("captionPrev").addEventListener("click",()=>{reviewCuePage--;renderCaptionCues();});
    $("captionNext").addEventListener("click",()=>{reviewCuePage++;renderCaptionCues();});
    $("captionAdd").addEventListener("click",()=>{const duration=Number($("jobSourceVideo").duration)||14400;
      const start=Math.max(0,Math.min($("jobSourceVideo").currentTime || 0,duration-.1));
      reviewCues.push({start,end:Math.min(duration,start+3),text:"New caption"});reviewCues.sort((a,b)=>a.start-b.start);reviewCuePage=Math.floor(reviewCues.findIndex(cue=>cue.start===start)/40);renderCaptionCues();});
    $("captionCueRows").addEventListener("input",event=>{const row=event.target.closest("[data-cue-index]");if(!row || !event.target.dataset.cueField)return;
      const key=event.target.dataset.cueField;reviewCues[Number(row.dataset.cueIndex)][key]=key==="text"?event.target.value:Number(event.target.value);});
    $("captionCueRows").addEventListener("click",event=>{const remove=event.target.closest("[data-cue-remove]"),play=event.target.closest("[data-cue-play]");
      if(remove){reviewCues.splice(Number(remove.dataset.cueRemove),1);renderCaptionCues();}
      if(play){$("jobSourceVideo").currentTime=reviewCues[Number(play.dataset.cuePlay)].start;$("jobSourceVideo").play().catch(()=>{});}});
    const video=$("jobSourceVideo"),layer=$("jobCleanupLayer");
    video.addEventListener("loadedmetadata",()=>{$("jobSourceShell").style.aspectRatio=video.videoWidth+"/"+video.videoHeight;$("jobSourceShell").style.maxWidth=(520*video.videoWidth/video.videoHeight)+"px";renderJobMasks();});
    $("jobSourcePlay").addEventListener("click",()=>{if(video.paused)video.play().catch(()=>{});else video.pause();});
    $("jobSourceSeek").addEventListener("input",()=>{if(Number.isFinite(video.duration))video.currentTime=video.duration*Number($("jobSourceSeek").value)/100;});
    video.addEventListener("timeupdate",()=>{if(video.duration>0){$("jobSourceSeek").value=String(video.currentTime/video.duration*100);$("jobSourceTime").textContent=clock(video.currentTime);}});
    function point(event){const rect=layer.getBoundingClientRect();return{x:Math.max(0,Math.min(100,(event.clientX-rect.left)/rect.width*100)),y:Math.max(0,Math.min(100,(event.clientY-rect.top)/rect.height*100))};}
    layer.addEventListener("pointerdown",event=>{if(!video.videoWidth || reviewRegions.length>=48)return;event.preventDefault();video.pause();reviewDrag={id:event.pointerId,start:point(event)};layer.setPointerCapture(event.pointerId);});
    layer.addEventListener("pointermove",event=>{if(!reviewDrag || event.pointerId!==reviewDrag.id)return;const start=reviewDrag.start,end=point(event);renderJobMasks();const box=document.createElement("div");box.className="cleanup-box draft";box.style.left=Math.min(start.x,end.x)+"%";box.style.top=Math.min(start.y,end.y)+"%";box.style.width=Math.abs(start.x-end.x)+"%";box.style.height=Math.abs(start.y-end.y)+"%";layer.appendChild(box);});
    layer.addEventListener("pointerup",event=>{if(!reviewDrag || event.pointerId!==reviewDrag.id)return;const start=reviewDrag.start,end=point(event);reviewDrag=null;
      const box={x:Math.min(start.x,end.x),y:Math.min(start.y,end.y),w:Math.abs(start.x-end.x),h:Math.abs(start.y-end.y)};
      if(allowedCleanupBox(box) && workflow().validManualRegions([...reviewRegions,box]))reviewRegions.push(box);
      else toast("Select an area at least 2% wide/tall. Use time ranges for more than 12 areas; keep combined areas under 30% at any moment.");renderJobMasks();});
    layer.addEventListener("pointercancel",()=>{reviewDrag=null;renderJobMasks();});
    autoSaveLabel();
    try { autoSaveStore=workflow().createStore(window.indexedDB);autoSaveStore.read().then(async state=>{
      autoSaveState={...state,jobs:state.jobs || {}};autoSavePaused=Boolean(state.directory && !await workflow().permission(state.directory,false));
      autoSaveLabel(autoSavePaused?"Reconnect your selected output folder to continue automatic saving.":null);
    }).catch(()=>{}); } catch(_) {}
  }

  async function init() {
    setupUploads();
    setupBrandOnly();
    setupActions();
    setupReliableWorkflow();
    showPage(currentPage, false, false);
    try {
      const response = await fetch("/api/config", { cache: "no-store" });
      if (!response.ok) throw new Error("Cannot connect to the processing server.");
      config = await response.json();
      $("uploadLimit").textContent = "MP4, MOV, WEBM, MKV, M4V · Up to " + config.max_upload_mb + " MB";
      $("brandVideoLimit").textContent = "Up to " + fullVideoLimitLabel() + " per video, subject to available processing space. One-hour recordings supported.";
      if (config.needs_setup) {
        $("authModal").classList.remove("hidden");
        $("authError").textContent = "Server setup required: set APP_PASSWORD in the host's environment variables.";
        $("authForm").querySelector("button").disabled = true;
        $("systemState").textContent = "Setup required";
      } else if (config.protected) {
        $("authModal").classList.remove("hidden");
        $("systemState").textContent = "Private workspace";
      } else {
        await refreshJobs();
        await api("/api/media-session", {method: "POST"});
        studioUnlocked = true;
        if (currentPage === "convert") await openConverter();
      }
      setInterval(() => { if (!config?.needs_setup && (!config?.protected || accessKey)) refreshJobs().catch(() => {}); }, 3500);
    } catch (error) {
      $("systemState").textContent = "Server offline";
      toast(error.message);
    }
  }
  init();
})();
