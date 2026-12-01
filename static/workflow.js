(function (root) {
  "use strict";
  const presetKeys = ["brandId", "logoPosition", "logoSize", "logoOpacity", "logoAlreadyEmbedded",
    "textMode", "subtitleStyle", "followBanner", "autoCleanup", "cleanupMode", "cropTop", "cropBottom",
    "preserveExistingSubtitles", "removeOldLogos", "captionVocabulary"];

  function presetSettings(value) {
    const result = {};
    for (const key of presetKeys) if (value[key] !== undefined) result[key] = value[key];
    return result;
  }

  function jobSettings(job) {
    return {
      brandId: job.brand_id || "bajo-mundo", logoPosition: job.logo_position || "top_right",
      logoSize: job.logo_size ?? 30, logoOpacity: job.logo_opacity ?? 100,
      logoAlreadyEmbedded: Boolean(job.logo_already_embedded),
      textMode: job.preserve_existing_subtitles || job.keep_existing_text ? "existing" : job.subtitle_mode || "none",
      subtitleStyle: job.subtitle_style || "show", followBanner: Boolean(job.follow_banner),
      autoCleanup: job.auto_cleanup !== false, cleanupMode: job.cleanup_mode || "deep",
      cropTop: job.crop_top || 0, cropBottom: job.crop_bottom || 0,
      preserveExistingSubtitles: Boolean(job.preserve_existing_subtitles || job.keep_existing_text),
      removeOldLogos: job.remove_old_logos !== false, reviewBeforeRender: false, workflowMode: "automatic",
      captionVocabulary: job.caption_vocabulary || ""
    };
  }

  function needsQualityReview(job) {
    if (job.workflow_mode !== "review") return false;
    if (job.review_approved === true || job.quality_review?.approved === true || job.quality_review?.approved_at) return false;
    return job.quality_review?.status !== "passed";
  }

  function automaticCandidate(job) {
    return job?.status === "completed" && job.download_ready !== false && !needsQualityReview(job) &&
      (job.clips || []).some(clip => clip.available !== false && clip.downloaded !== true);
  }

  function validManualRegions(regions) {
    if (regions.length > 48 || regions.filter(region => region.start === undefined).length > 12) return false;
    const events = [];
    for (const region of regions) {
      const {x, y, w, h} = region;
      if (![x,y,w,h].every(Number.isFinite) || x < 0 || y < 0 || w < 2 || h < 2 ||
          w > 96 || h > 40 || x + w > 100.0001 || y + h > 100.0001) return false;
      if ((region.start === undefined) !== (region.end === undefined)) return false;
      const start = region.start ?? 0, end = region.end ?? 14400;
      if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end - start < .01 || end > 14400) return false;
      events.push([start, w*h], [end, -w*h]);
    }
    let area = 0;
    for (const event of events.sort((a,b) => a[0]-b[0] || a[1]-b[1])) { area += event[1]; if (area > 3000) return false; }
    return true;
  }

  function validateCues(cues, duration) {
    let last = -1;
    return cues.map((cue, index) => {
      const start = Number(cue.start), end = Number(cue.end), text = String(cue.text || "").trim();
      if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start ||
          start < last || (duration > 0 && end > duration + .05) || !text || text.length > 500)
        throw new Error("Caption " + (index + 1) + ": enter ordered start/end times within the video and non-empty text.");
      last = start;
      return {start, end, text};
    });
  }

  function subtitleText(cues, extension, duration) {
    const validated = validateCues(cues, duration);
    const stamp = seconds => {
      let value = Math.round(seconds * 1000);
      const hours = Math.floor(value / 3600000); value %= 3600000;
      const minutes = Math.floor(value / 60000); value %= 60000;
      const second = Math.floor(value / 1000), milliseconds = value % 1000;
      return [hours, minutes, second].map(number => String(number).padStart(2, "0")).join(":") +
        (extension === "vtt" ? "." : ",") + String(milliseconds).padStart(3, "0");
    };
    return (extension === "vtt" ? "WEBVTT\n\n" : "") + validated.map((cue, index) =>
      (extension === "vtt" ? "" : (index + 1) + "\n") + stamp(cue.start) + " --> " + stamp(cue.end) +
      "\n" + cue.text.replace(/\r/g, "").replace(/\n{2,}/g, "\n") + "\n").join("\n");
  }

  async function permission(directory, request) {
    if (!directory || typeof directory.queryPermission !== "function") return false;
    if (await directory.queryPermission({mode: "readwrite"}) === "granted") return true;
    return Boolean(request && await directory.requestPermission({mode: "readwrite"}) === "granted");
  }

  async function uniqueFile(directory, name, jobId) {
    const clean = String(name || "video.mp4").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").slice(0, 170);
    const dot = clean.lastIndexOf("."), stem = dot > 0 ? clean.slice(0, dot) : clean;
    const extension = dot > 0 ? clean.slice(dot) : ".mp4";
    const base = stem + "_" + String(jobId).replace(/[^a-zA-Z0-9]/g, "").slice(-8);
    for (let attempt = 0; attempt < 1000; attempt++) {
      const filename = base + (attempt ? "_" + (attempt + 1) : "") + extension;
      try { await directory.getFileHandle(filename); }
      catch (error) {
        if (error.name !== "NotFoundError") throw error;
        return {name: filename, handle: await directory.getFileHandle(filename, {create: true})};
      }
    }
    throw new Error("This folder has too many copies of the same export. Choose another folder.");
  }

  // Only the writer's successful close may lead to a confirmation receipt.
  // Background polling never prompts for folder access or silently replaces a file.
  async function saveAutomatic(options) {
    const {directory, job, clip, request, saveToHandle, signal} = options;
    if (!automaticCandidate(job)) throw new Error("This video is not ready for automatic saving.");
    if (!await permission(directory, false)) {
      const error = new Error("Reconnect your download folder to continue automatic saving.");
      error.code = "folder_permission";
      throw error;
    }
    if (signal?.aborted) throw Object.assign(new Error("Save canceled."), {name: "AbortError"});
    const receipt = await (await request("/api/jobs/" + encodeURIComponent(job.id) + "/downloads", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({filename: clip.file}), signal
    })).json();
    const file = await uniqueFile(directory, options.name || clip.file, job.id);
    options.onReceipt?.(receipt, file.name);
    return saveToHandle({handle: file.handle, receipt, request, signal, onProgress: options.onProgress,
      onSaved: () => options.onSaved?.(receipt, file.name),
      confirm: () => options.confirm(receipt)});
  }

  function createStore(indexedDB) {
    let database;
    const open = () => database || (database = new Promise((resolve, reject) => {
      if (!indexedDB) return reject(new Error("This browser cannot remember the download folder."));
      const request = indexedDB.open("shorts-factory-workflow", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("preferences");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    }));
    return {
      async read() {
        const db = await open();
        return new Promise((resolve, reject) => {
          const transaction = db.transaction("preferences", "readonly");
          const request = transaction.objectStore("preferences").get("autosave");
          request.onsuccess = () => resolve(request.result || {enabled: false, jobs: {}});
          request.onerror = () => reject(request.error);
        });
      },
      async write(value) {
        const db = await open();
        return new Promise((resolve, reject) => {
          const transaction = db.transaction("preferences", "readwrite");
          transaction.objectStore("preferences").put(value, "autosave");
          transaction.oncomplete = () => resolve();
          transaction.onabort = transaction.onerror = () => reject(transaction.error || new Error("Could not remember automatic saving."));
        });
      }
    };
  }

  const api = {presetSettings, jobSettings, needsQualityReview, automaticCandidate, validManualRegions, validateCues, subtitleText,
    permission, uniqueFile, saveAutomatic, createStore};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.StudioWorkflow = api;
})(typeof window !== "undefined" ? window : null);
