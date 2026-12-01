"use strict";

// Exercise the actual UI handlers with a small DOM/API harness. No live media,
// production requests, or download acknowledgments are created by these tests.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function element() {
  const classes = new Set();
  return {
    value: "", checked: false, disabled: false, hidden: false, open: true,
    textContent: "", innerHTML: "", dataset: {}, style: {}, attributes: {}, children: [], listeners: {},
    classList: {
      add: (...names) => names.forEach(name => classes.add(name)),
      remove: (...names) => names.forEach(name => classes.delete(name)),
      contains: name => classes.has(name),
      toggle(name, force) {
        const present = force === undefined ? !classes.has(name) : force;
        if (present) classes.add(name); else classes.delete(name);
        return present;
      }
    },
    setAttribute(name, value) { this.attributes[name] = value; },
    getAttribute(name) { return this.attributes[name] || null; },
    removeAttribute(name) { delete this.attributes[name]; },
    querySelectorAll() { return []; }, querySelector() { return null; },
    appendChild(child) { child.parentElement = this; this.children.push(child); },
    replaceChildren(...children) { this.children = children; },
    pause() {}, focus() {}, scrollIntoView() {},
    addEventListener(type, callback) { this.listeners[type] = callback; }
  };
}

function harness() {
  const nodes = new Map();
  const get = id => {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  };
  const body = element();
  const context = {
    document: {getElementById: get, body}, URL, FormData, Headers, console,
    setTimeout: () => 0, clearTimeout() {},
    window: {
      location: {pathname: "/convert", origin: "https://studio.example"},
      history: {pushState() {}}, scrollTo() {},
    }
  };
  const source = fs.readFileSync("static/app.js", "utf8");
  const exposed = source.replace(/  init\(\);\s*\}\)\(\);\s*$/, `
    globalThis.pipeline = {
      parseBrandLinks, setBrandSourceMode, brandSettingsSnapshot, brandForm,
      validateBrandSettings, updateBrandBatchButton, submitBrandLinks,
      cancelLinkProcessing, isJobActive, historyMarkup, renderProgress, showPage, openConverter,
      cleanupOutcome, renderCleanupOutcome, selectedCleanupMode, updateCleanupModeDescription,
      allowedCleanupBox, clock, setupCleanupEditor,
      setApi(value) { api = value; },
      setUploader(value) { withVideoUpload = value; },
      setState(value) {
        if (value.files) brandBatchFiles = value.files;
        if (value.regions) cleanupRegions = value.regions;
        if (value.jobs) jobs = value.jobs;
        if (value.profiles) channelProfiles = value.profiles;
        if (value.selected !== undefined) selectedJobId = value.selected;
      },
      state() { return {brandSourceMode, brandBatchFiles, cleanupRegions, jobs,
        activeJobId, selectedJobId, showingNewProject, brandBatchBusy}; }
    };
  })();`);
  assert.notEqual(source, exposed, "UI bootstrap hook must match");
  vm.runInNewContext(exposed, context);
  const values = {
    brandOnlyProfile: "bajo-mundo", brandOnlyPosition: "top_right",
    brandLogoSize: "30", brandLogoOpacity: "100", brandSubtitleMode: "auto",
    brandSubtitleStyle: "show", brandCropTop: "0", brandCropBottom: "0", cleanupMode: "deep",
    brandOnlyRights: "owned", brandOnlyAudio: "owned", brandOnlyOriginality: "original",
    brandPerformancePermission: "written", brandReleaseReference: "Example permission",
    brandLinks: "https://www.youtube.com/watch?v=abcdefghijk"
  };
  for (const [key, value] of Object.entries(values)) get(key).value = value;
  for (const id of ["brandFollowBanner", "autoCleanup", "cleanupAuthorized", "brandRightsAcknowledged"])
    get(id).checked = true;
  context.pipeline.setState({profiles: [{id: "bajo-mundo", name: "Bajo Mundo TV"}]});
  return {api: context.pipeline, get, body};
}

function asObject(form) { return Object.fromEntries(form.entries()); }
function response(data) { return {json: async () => data}; }
function job(id = "link-job") {
  return {id, source_type: "link", source_provider: "facebook", mode: "brand_only",
    status: "downloading", stage: "converting", progress: 12,
    filename: "Facebook video", created_at: 1, clips: []};
}

(async () => {
  {
    const {api} = harness();
    const parsed = api.parseBrandLinks(" youtu.be/abcdefghijk\n\nhttps://www.facebook.com/reel/12345678\nyoutu.be/abcdefghijk ");
    assert.equal(parsed.error, "");
    assert.equal(parsed.urls.length, 2, "Duplicate links should not create duplicate renders");
    assert.equal(parsed.urls[0], "https://youtu.be/abcdefghijk");
    for (const input of ["", "https://example.com/video", "https://youtube.com.evil.test/a",
      "https://user:password@youtube.com/watch?v=x", "javascript:alert(1)",
      Array.from({length: 21}, (_, i) => "https://youtu.be/abcdefghij" + i).join("\n")]) {
      assert.ok(api.parseBrandLinks(input).error, "Reject unsupported or oversized link input");
    }
  }
  {
    const {api, get} = harness();
    get("brandOnlyProfile").value = "saved-custom-logo";
    get("brandLogoSize").value = "35";
    api.setState({files: [{name: "existing-upload.mp4"}], regions: [{x: 5, y: 5, w: 10, h: 10}]});
    api.setBrandSourceMode("link");
    const settings = api.brandSettingsSnapshot();
    assert.equal(settings.cleanupRegions.length, 0, "Upload preview boxes must not leak into unrelated link footage");
    const form = asObject(api.brandForm(settings, false));
    assert.equal(form.brand_id, "saved-custom-logo");
    assert.equal(form.logo_size, "35");
    assert.equal(form.subtitle_mode, "auto");
    assert.equal(form.auto_cleanup, "true");
    assert.equal(form.cleanup_mode, "deep", "New videos use expanded cleanup by default");
    assert.equal(form.follow_banner, "true");
    assert.equal(form.rights_acknowledged, "true");
    get("brandLogoSize").value = "15";
    assert.equal(asObject(api.brandForm(settings, false)).logo_size, "35", "Queued jobs keep their settings snapshot");
    const existingText = asObject(api.brandForm(settings, true));
    assert.equal(existingText.subtitle_mode, "none");
    assert.equal(existingText.follow_banner, "false");
    assert.equal(existingText.auto_cleanup, "false");
    get("cleanupMode").value = "standard";
    const standard = api.brandSettingsSnapshot();
    assert.equal(standard.cleanupMode, "standard");
    get("cleanupMode").value = "deep";
    assert.equal(asObject(api.brandForm(standard, false)).cleanup_mode, "standard",
      "A queued video's cleanup mode must not change with subsequent selections");
    api.setBrandSourceMode("file");
    assert.equal(api.state().brandBatchFiles.length, 1, "Switching source must preserve uploads");
    assert.equal(api.brandSettingsSnapshot().cleanupRegions.length, 1, "Upload cleanup boxes remain available");
    assert.equal(get("brandOnlyProfile").value, "saved-custom-logo", "One shared logo selection survives navigation");
  }
  {
    const {api, get} = harness();
    get("brandSubtitleMode").value = "existing";
    api.updateCleanupModeDescription();
    assert.equal(get("autoCleanup").disabled, true);
    assert.equal(get("cleanupMode").disabled, true);
    assert.match(get("cleanupModeDescription").textContent, /Automatic cleanup, new captions, and the follow banner are skipped/);
    assert.equal(get("autoCleanup").checked, true, "Keep-text mode preserves the previous automatic-cleanup preference");
    get("brandSubtitleMode").value = "auto";
    api.updateCleanupModeDescription();
    assert.equal(get("autoCleanup").disabled, false);
    assert.equal(get("cleanupMode").disabled, false);
    get("autoCleanup").checked = false;
    api.updateCleanupModeDescription();
    assert.equal(get("cleanupMode").disabled, true);
    assert.match(get("cleanupModeDescription").textContent, /manually selected areas will still be repaired/);
    api.setBrandSourceMode("file");
    assert.equal(get("brandBatchSubmit").textContent, "Brand full videos ↗", "The empty upload label must not repeat 'full'");
    assert.equal(api.clock(3600), "1:00:00");
  }
  {
    const {api, get} = harness();
    assert.equal(api.allowedCleanupBox({x: 2, y: 50, w: 96, h: 20}), true,
      "Wide old banners must be accepted within the renderer's limits");
    assert.equal(api.allowedCleanupBox({x: 1, y: 50, w: 97, h: 20}), false);
    assert.equal(api.allowedCleanupBox({x: 0, y: 0, w: 10, h: 41}), false);
    assert.equal(api.allowedCleanupBox({x: 0, y: 0, w: 1, h: 10}), false);
    const completed = {...job(), status: "completed", cleanup_mode: "deep", auto_cleanup: true,
      cleanup_regions_applied: [{x: 2}, {x: 5}],
      source_scan: {mode: "deep", sampled_frames: 24, review_candidates: [{x: 10}]}};
    api.renderCleanupOutcome(completed);
    assert.equal(get("cleanupOutcome").classList.contains("hidden"), false);
    assert.equal(get("cleanupOutcomeTitle").textContent, "Deep cleanup applied");
    assert.match(get("cleanupOutcomeSummary").textContent, /24 frames sampled across the video/);
    assert.match(get("cleanupOutcomeSummary").textContent, /2 areas repaired before branding/);
    assert.match(get("cleanupOutcomeSummary").textContent, /1 uncertain area flagged for review/);
    assert.match(get("cleanupOutcomeNote").textContent, /blur or graphics that remain/);
    const partial = api.cleanupOutcome({...completed, source_scan: {
      mode: "deep", sampled_frames: 10, planned_samples: 48, scan_budget_exhausted: true}});
    assert.match(partial.title, /limited scan/);
    assert.match(partial.summary, /10 of 48 planned frames sampled/);
    assert.match(partial.note, /reached its time limit/);
    const older = api.cleanupOutcome({...completed, source_scan: {cleanup_mode: "standard", sample_count: 3}});
    assert.equal(older.title, "Standard cleanup applied");
    assert.match(older.summary, /3 frames sampled/);
    const preserved = api.cleanupOutcome({...completed, keep_existing_text: true});
    assert.equal(preserved.title, "Existing text preserved");
    assert.match(preserved.summary, /Automatic cleanup, new captions, and the follow banner were skipped/);
    const unavailable = api.cleanupOutcome({...job(), source_scan: {error: "scan_unavailable"}});
    assert.equal(unavailable.title, "Cleanup scan needs review");
    assert.match(unavailable.note, /Old graphics may remain/);
    assert.equal(api.cleanupOutcome({...job(), auto_cleanup: false}).title, "Automatic cleanup was off");
    assert.equal(api.cleanupOutcome(job()), null, "Legacy jobs without cleanup metadata must not invent scan results");
    assert.equal(api.cleanupOutcome({...completed, mode: "shorts"}), null);
    api.renderCleanupOutcome({...completed, mode: "shorts"});
    assert.equal(get("cleanupOutcome").classList.contains("hidden"), true);
  }
  {
    const {api, get} = harness();
    api.setState({files: [{name: "source.mp4"}]});
    get("brandLogoAlreadyEmbedded").checked = true;
    get("brandOnlyPosition").value = "bottom_left";
    get("brandLogoSize").value = "25";
    get("brandCropTop").value = "10";
    get("brandCropBottom").value = "15";
    api.setUploader(async (_form, _file, submit) => submit());
    let sent;
    api.setApi(async (path, options) => {
      assert.equal(path, "/api/cleanup/suggest");
      sent = asObject(options.body);
      return response({regions: [], review_candidates: [], sampled_frames: 8});
    });
    api.setupCleanupEditor();
    await get("cleanupSuggest").listeners.click();
    assert.equal(sent.cleanup_mode, "deep");
    assert.equal(sent.logo_already_embedded, "true", "Suggested boxes must respect the existing-logo exemption before becoming manual selections");
    assert.equal(sent.brand_id, "bajo-mundo");
    assert.equal(sent.logo_position, "bottom_left");
    assert.equal(sent.logo_size, "25");
    assert.equal(sent.crop_top, "10");
    assert.equal(sent.crop_bottom, "15");
  }
  {
    const {api, get} = harness();
    api.setState({files: [{name: "old-selection.mp4"}]});
    api.setBrandSourceMode("link");
    get("brandLinks").value = "";
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled, true, "A hidden old upload cannot submit a link job");
    get("brandLinks").value = "https://youtu.be/abcdefghijk";
    get("cleanupAuthorized").checked = false;
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled, true);
    get("cleanupAuthorized").checked = true;
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled, false);
    assert.match(get("brandBatchSubmit").textContent, /Create my branded video/);
  }
  {
    const {api, get} = harness();
    const accepted = [job("first"), job("second")];
    const calls = [];
    api.setBrandSourceMode("link");
    get("brandLinks").value = "https://youtu.be/abcdefghijk\nhttps://www.facebook.com/reel/12345678";
    api.setApi(async (path, options = {}) => {
      calls.push({path, options});
      if (path === "/api/brand-links") return response({jobs: accepted});
      if (path === "/api/jobs") return response({jobs: accepted});
      throw new Error("Unexpected request: " + path);
    });
    await api.submitBrandLinks();
    assert.equal(calls[0].path, "/api/brand-links");
    const form = asObject(calls[0].options.body);
    assert.equal(form.urls.split("\n").length, 2);
    assert.equal(form.brand_id, "bajo-mundo");
    assert.equal(form.subtitle_mode, "auto");
    assert.equal(form.follow_banner, "true");
    assert.equal(form.auto_cleanup, "true");
    assert.equal(form.cleanup_mode, "deep");
    assert.deepEqual(calls.map(call => call.path), ["/api/brand-links", "/api/jobs"],
      "Automatic flow must never request an intermediate converter download");
    assert.equal(api.state().selectedJobId, "first");
    assert.equal(api.state().showingNewProject, false);
    assert.equal(get("pipelineCancel").hidden, false);
    assert.equal(get("step1").classList.contains("reached"), true);
    assert.equal(get("step2").classList.contains("reached"), false, "Converting at 12% must not imply cleanup has begun");
    assert.match(get("pipelineProgressHint").textContent, /2 videos queued/);
    assert.equal(get("converterFrame").getAttribute("src"), null, "Basic converter stays unloaded");
  }
  {
    const {api, get} = harness();
    api.setBrandSourceMode("link");
    api.setApi(async () => { throw new Error("Facebook did not provide the video."); });
    const originalInput = get("brandLinks").value;
    await api.submitBrandLinks();
    assert.match(get("brandBatchStatus").textContent, /Facebook did not provide/);
    assert.equal(get("brandLinks").value, originalInput, "A failed request keeps the pasted input");
    assert.equal(api.state().brandBatchBusy, false);
    assert.equal(api.state().selectedJobId, null);
  }
  {
    const {api} = harness();
    const active = job();
    assert.equal(api.isJobActive(active), true);
    assert.ok(!api.historyMarkup(active).includes("data-delete"), "Downloading jobs cannot be deleted as if finished");
    assert.equal(api.isJobActive({...active, status: "cancelled"}), false);
    const calls = [];
    api.setState({jobs: [active], selected: active.id});
    api.setApi(async (path, options) => {
      calls.push({path, method: options.method});
      return response({...active, status: "cancelled", cancel_requested: true});
    });
    await api.cancelLinkProcessing();
    assert.deepEqual(calls, [{path: "/api/jobs/link-job/cancel", method: "POST"}]);
    assert.equal(api.state().jobs[0].status, "cancelled");
  }
  {
    const {api, get} = harness();
    api.showPage("convert", false, false);
    assert.equal(get("brandWorkspace").parentElement, get("converterPipelineMount"));
    assert.equal(api.state().brandSourceMode, "link");
    api.showPage("create", false, false);
    assert.equal(get("brandWorkspace").parentElement, get("brandWorkspaceHome"));
    get("standaloneConverter").open = false;
    api.setApi(async () => { throw new Error("Collapsed basic converter must not load"); });
    await api.openConverter();
    assert.equal(get("converterFrame").getAttribute("src"), null);
  }
  console.log("Link pipeline UI passed: source validation, shared cleanup settings, honest scan results, hour duration, final-only job handoff, errors, cancellation and navigation.");
})().catch(error => { console.error(error); process.exitCode = 1; });
