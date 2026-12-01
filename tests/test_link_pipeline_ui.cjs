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
    textContent: "", innerHTML: "", dataset: {}, style: {}, attributes: {}, children: [],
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
    pause() {}, focus() {}, scrollIntoView() {}, addEventListener() {}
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
      setApi(value) { api = value; },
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
    brandSubtitleStyle: "show", brandCropTop: "0", brandCropBottom: "0",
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
    assert.equal(form.follow_banner, "true");
    assert.equal(form.rights_acknowledged, "true");
    get("brandLogoSize").value = "15";
    assert.equal(asObject(api.brandForm(settings, false)).logo_size, "35", "Queued jobs keep their settings snapshot");
    const existingText = asObject(api.brandForm(settings, true));
    assert.equal(existingText.subtitle_mode, "none");
    assert.equal(existingText.follow_banner, "false");
    assert.equal(existingText.auto_cleanup, "false");
    api.setBrandSourceMode("file");
    assert.equal(api.state().brandBatchFiles.length, 1, "Switching source must preserve uploads");
    assert.equal(api.brandSettingsSnapshot().cleanupRegions.length, 1, "Upload cleanup boxes remain available");
    assert.equal(get("brandOnlyProfile").value, "saved-custom-logo", "One shared logo selection survives navigation");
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
  console.log("Link pipeline UI passed: source validation, shared settings, final-only job handoff, errors, cancellation and navigation.");
})().catch(error => { console.error(error); process.exitCode = 1; });
