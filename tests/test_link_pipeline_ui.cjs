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
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    pause() {}, load() {}, focus() {}, scrollIntoView() {},
    addEventListener(type, callback) { this.listeners[type] = callback; }
  };
}

function harness({clock} = {}) {
  const nodes = new Map();
  const get = id => {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  };
  const body = element();
  const context = {
    document: {getElementById: get, createElement: element, querySelectorAll: () => [], body}, URL, FormData, Headers, console,
    setTimeout: () => 0, clearTimeout() {}, AbortController, DOMException,
    sessionStorage: {setItem(key,value){context.draft={key,value};}},
    Date: clock ? class extends Date { static now() { return clock.now; } } : Date,
    window: {
      StudioWorkflow: require("../static/workflow.js"),
      location: {pathname: "/convert", origin: "https://studio.example", assign(path){context.destination=path;}},
      history: {pushState() {}}, scrollTo() {},
    }
  };
  const source = fs.readFileSync("static/app.js", "utf8");
  const exposed = source.replace(/  init\(\);\s*\}\)\(\);\s*$/, `
    presetsLoaded = true; capacityLastChecked = Date.now();
    globalThis.pipeline = {
      parseBrandLinks, setBrandSourceMode, brandSettingsSnapshot, brandForm,
      validateBrandSettings, updateBrandBatchButton, submitBrandLinks, applyChannelSettings,
      cancelLinkProcessing, submitBrandBatch, waitForProcessingCapacity, isJobActive, historyMarkup, renderProgress, showPage, openConverter,
      cleanupOutcome, renderCleanupOutcome, selectedCleanupMode, updateCleanupModeDescription,
      allowedCleanupBox, clock, setupCleanupEditor, renderResults, selectClip, download, jobDownloadReady,
      openJobEditor, inspectReviewCandidate, addReviewCandidate, candidateSelection, reviewedSettings, withVideoUpload,
      setApi(value) { api = value; },
      setUploader(value) { withVideoUpload = value; },
      setCapacityDelay(value) { waitCancelable = value; },
      setState(value) {
        if (value.config) config = value.config;
        if (value.files) brandBatchFiles = value.files;
        if (value.regions) cleanupRegions = value.regions;
        if (value.perFileRegions) cleanupRegionsByFile = value.perFileRegions;
        if (value.fileIndex !== undefined) cleanupFileIndex = value.fileIndex;
        if (value.jobs) jobs = value.jobs;
        if (value.profiles) channelProfiles = value.profiles;
        if (value.selected !== undefined) selectedJobId = value.selected;
      },
      state() { return {brandSourceMode, brandBatchFiles, cleanupRegions, jobs,
        activeJobId, selectedJobId, showingNewProject, brandBatchBusy, reviewRegions, reviewCandidates}; }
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
  for (const id of ["brandFollowBanner", "autoCleanup", "removeOldLogos"])
    get(id).checked = true;
  context.pipeline.setState({profiles: [{id: "bajo-mundo", name: "Bajo Mundo TV"}]});
  return {api: context.pipeline, get, body, context};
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
    const {api,get,context}=harness(), calls=[];
    api.setBrandSourceMode("link");
    const links=Array.from({length:392},(_,i)=>"https://youtu.be/"+String(i).padStart(11,"0"));
    get("brandLinks").value=links.join("\n");
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled,false);
    assert.match(get("brandBatchSubmit").textContent,/392 branded videos/);
    assert.equal(get("brandSettings").classList.contains("hidden"),true);
    assert.equal(get("brandBulkNotice").classList.contains("hidden"),false);
    api.setApi(async(path)=>{calls.push(path);return response({ok:true});});
    await api.submitBrandLinks();
    assert.deepEqual(calls,["/api/media-session"],"No media job is submitted before selecting a drive and confirming rights");
    assert.equal(context.destination,"/clipconvert/?bulk_brand=1#converter");
    assert.equal(context.draft.key,"shorts-factory-bulk-brand-draft-v1");
    assert.deepEqual(JSON.parse(context.draft.value).links,links);
    get("brandLinks").value=Array.from({length:501},(_,i)=>"https://youtu.be/"+String(i).padStart(11,"0")).join("\n");
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled,true);
    assert.match(get("brandLinkStatus").textContent,/500/);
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
    assert.equal(form.rights_acknowledged, "false", "The automatic action does not invent verified source rights");
    assert.equal(form.cleanup_authorized, "true", "Starting the branded workflow instructs its cleanup step");
    assert.equal(form.workflow_mode, "automatic");
    assert.equal(form.review_before_render, "false");
    get("brandLogoSize").value = "15";
    assert.equal(asObject(api.brandForm(settings, false)).logo_size, "35", "Queued jobs keep their settings snapshot");
    const existingText = asObject(api.brandForm(settings, true));
    assert.equal(existingText.subtitle_mode, "none");
    assert.equal(existingText.follow_banner, "true", "Keeping subtitles must not disable the independent banner");
    assert.equal(existingText.auto_cleanup, "true", "Keeping subtitles must retain graphic cleanup");
    assert.equal(existingText.preserve_existing_subtitles, "true");
    assert.equal(existingText.remove_old_logos, "true");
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
    assert.equal(get("autoCleanup").disabled, false);
    assert.equal(get("cleanupMode").disabled, false);
    assert.match(get("cleanupModeDescription").textContent, /Existing subtitles stay/);
    assert.equal(get("autoCleanup").checked, true, "Keep-text mode preserves the previous automatic-cleanup preference");
    get("brandSubtitleMode").value = "auto";
    api.updateCleanupModeDescription();
    assert.equal(get("autoCleanup").disabled, false);
    assert.equal(get("cleanupMode").disabled, false);
    get("autoCleanup").checked = false;
    api.updateCleanupModeDescription();
    assert.equal(get("cleanupMode").disabled, true);
    assert.match(get("cleanupModeDescription").textContent, /Manually selected areas will still be repaired/);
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
    assert.equal(preserved.title, "Deep cleanup applied");
    assert.match(preserved.summary, /Existing subtitles were preserved/);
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
    api.updateBrandBatchButton();
    assert.equal(get("brandBatchSubmit").disabled, false, "A valid link alone enables the automatic workflow");
    assert.match(get("brandBatchSubmit").textContent, /Create finished video/);
    api.applyChannelSettings({reviewBeforeRender:true});
    const recovered=asObject(api.brandForm(api.brandSettingsSnapshot(),false));
    assert.equal(recovered.review_before_render,"false","An old saved style must not restore a blocking review step");
    assert.equal(recovered.workflow_mode,"automatic");
    api.setApi(async()=>{throw new Error("Automatic progress must not load captions or open an editor");});
    api.renderProgress({...job(),status:"awaiting_review",note:"Old approval prompt"});
    assert.equal(get("pipelineReview").hidden,true);
    assert.match(get("progressNote").textContent,/Continuing automatic/);
    assert.equal(api.state().reviewRegions.length,0);
    api.renderProgress({...job(),status:"awaiting_review",workflow_mode:"review",note:"Explicit manual pause"});
    assert.equal(get("pipelineReview").hidden,false,"An explicitly selected manual workflow can open its editor, but not automatically");
    assert.equal(get("progressNote").textContent,"Explicit manual pause");
  }
  {
    const {api,get}=harness(),requests=[];
    const current={...job(),status:"completed",download_ready:false,source_available:true,
      quality_review:{status:"needs_review"},clips:[{file:"final.mp4",available:true,title:"Finished video",start:0,length:60}]};
    api.setState({jobs:[current],selected:current.id});
    api.setApi(async(path)=>{requests.push(path);throw new Error("Fixture has no media");});
    api.renderResults(current);
    assert.equal(get("downloadAll").disabled,true,"The main download obeys the server's technical readiness flag");
    assert.equal(get("stageDownload").disabled,true,"The player download obeys the same readiness flag");
    await api.download(current.id,"final.mp4");
    assert.equal(requests.some(path=>path.endsWith("/downloads")),false,"A stale click cannot request a receipt for an unready export");
    current.download_ready=true;api.renderResults(current);
    assert.equal(get("downloadAll").disabled,false,"Readiness changes refresh the existing result, including a still-advisory quality report");
    assert.equal(get("stageDownload").disabled,false);
    delete current.download_ready;api.renderResults(current);
    assert.equal(get("downloadAll").disabled,false,"Older completed exports without a readiness flag keep working");
    assert.equal(get("stageDownload").disabled,false);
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
    const {api} = harness();
    const first={x:2,y:3,w:12,h:8,start:1,end:5},second={x:70,y:80,w:20,h:10};
    api.setState({files:[{name:"first.mp4"},{name:"second.mp4"}],regions:[first],perFileRegions:[[first],[second]],fileIndex:0});
    api.setUploader(async (_form,_file,submit)=>submit());
    const sent=[];
    api.setApi(async (path,options={})=>{
      if(path==="/api/brand-only"){sent.push(asObject(options.body));return response({...job("file"+sent.length),source_type:"upload"});}
      if(path==="/api/jobs")return response({jobs:[]});
      if(path==="/api/studio-status")return response({ready:true,queue:{active:0},storage:{free_bytes:2**30,total_bytes:5*2**30}});
      throw new Error("Unexpected per-file submission request: "+path);
    });
    await api.submitBrandBatch();
    assert.equal(sent.length,2);
    assert.deepEqual(JSON.parse(sent[0].cleanup_regions),[first]);
    assert.deepEqual(JSON.parse(sent[1].cleanup_regions),[second],"A second video's manual areas must not inherit the first video's coordinates or time range");
  }
  {
    const {api,get}=harness();let calls=0,delays=0;
    api.setCapacityDelay(async()=>{delays++;});
    api.setApi(async path=>{assert.equal(path,"/api/studio-status");calls++;return response({queue:{active:calls===1?1:0},storage:{free_bytes:calls===2?100:2**30,total_bytes:5*2**30}});});
    await api.waitForProcessingCapacity({name:"hour.mp4",size:1000},new AbortController().signal);
    assert.equal(calls,3);assert.equal(delays,2);assert.match(get("brandBatchStatus").textContent,/Save finished videos/);
    const controller=new AbortController();controller.abort();
    await assert.rejects(()=>api.waitForProcessingCapacity({name:"hour.mp4",size:1000},controller.signal),error=>error.name==="AbortError");
    assert.equal(calls,3,"Canceled upload waiting must not call the server again");
  }
  {
    const {api}=harness();let uploads=0,submissions=0;const bodies=[];
    api.setState({files:[{name:"hour.mp4",size:1000}],regions:[],perFileRegions:[[]]});
    api.setCapacityDelay(async()=>{});
    api.setUploader(async(form,_file,submit)=>{uploads++;form.append("upload_id","already-staged");return submit();});
    api.setApi(async(path,options={})=>{
      if(path==="/api/studio-status")return response({queue:{active:0},storage:{free_bytes:2**30,total_bytes:5*2**30}});
      if(path==="/api/brand-only"){submissions++;bodies.push(options.body);if(submissions===1)throw Object.assign(new Error("Producer busy"),{status:429});return response({...job("recovered-file"),source_type:"upload"});}
      if(path==="/api/jobs")return response({jobs:[]});
      throw new Error("Unexpected request "+path);
    });
    await api.submitBrandBatch();assert.equal(uploads,1);assert.equal(submissions,2);assert.equal(bodies[0],bodies[1],"A capacity race must retry the same staged upload, without uploading the video again");
    assert.equal(asObject(bodies[1]).upload_id,"already-staged");
  }
  {
    const clock={now:0}, {api}=harness({clock}),controller=new AbortController();
    let statusCalls=0;const heartbeats=[],staged={id:"keep-me",lastActivity:0};
    api.setCapacityDelay(async()=>{clock.now+=15000;});
    api.setApi(async(path,options={})=>{
      if(path==="/api/studio-status"){statusCalls++;return response({queue:{active:statusCalls<6?1:0},storage:{free_bytes:2**30,total_bytes:5*2**30}});}
      assert.equal(path,"/api/video-uploads/keep-me?offset=1000");assert.equal(options.method,"PUT");assert.equal(options.body.byteLength,0);assert.equal(options.signal,controller.signal);
      heartbeats.push(clock.now);return response({offset:1000});
    });
    await api.waitForProcessingCapacity({name:"hour.mp4",size:1000},controller.signal,true,staged);
    assert.deepEqual(heartbeats,[30000,60000],"A long active wait refreshes the staged bytes without reuploading them");
    assert.equal(statusCalls,6);
    controller.abort();clock.now+=60000;
    await assert.rejects(()=>api.waitForProcessingCapacity({name:"hour.mp4",size:1000},controller.signal,true,staged),error=>error.name==="AbortError");
    assert.equal(heartbeats.length,2,"Cancellation must stop the staged-upload heartbeat before another request");
  }
  {
    const {api,get}=harness(),delays=[],offsets=[],errors=[429,507,503];
    api.setState({config:{max_full_upload_mb:8192,video_upload_chunk_bytes:8}});api.setCapacityDelay(async milliseconds=>delays.push(milliseconds));
    api.setApi(async(path,options={})=>{
      if(path==="/api/video-uploads")return response({upload_id:"batch-stage"});
      assert.ok(path.startsWith("/api/video-uploads/batch-stage?offset="));assert.equal(options.method,"PUT");
      const offset=Number(path.split("=")[1]);offsets.push(offset);
      if(errors.length)throw Object.assign(new Error("Capacity or network wait"),{status:errors.shift()});
      return response({offset:offset+options.body.size});
    });
    const form=new FormData();await api.withVideoUpload(form,{name:"video.mp4",size:20,slice(start,end){return {size:end-start};}},async()=>response({id:"accepted"}),()=>{},new AbortController().signal,{stageSmall:true,waitForCapacity:true});
    assert.deepEqual(offsets,[0,0,0,0,8,16]);assert.deepEqual(delays,[3000,3000,500]);
    assert.equal(form.get("upload_id"),"batch-stage");assert.match(get("brandBatchStatus").textContent,/Save finished videos/);
  }
  {
    const {api,get}=harness();
    const applied=[{x:2,y:3,w:12,h:8,start:1,end:5}],manual=[{x:80,y:20,w:5,h:5}];
    const candidates=[{x:5,y:10,w:80,h:12,start:2,end:4,reason:"large_automatic_area"},
      {x:0,y:0,w:95,h:45,start:0,end:5,reason:"large_automatic_area"},{x:70,y:40,w:10,h:10,start:4,end:4}];
    api.setApi(async path=>{if(path==="/api/media-session")return response({ok:true});if(path.endsWith("/captions"))return response({cues:[]});throw new Error("Unexpected editor request "+path);});
    const current={...job(),status:"awaiting_review",source_available:true,cleanup_regions:manual,cleanup_regions_applied:applied,source_scan:{review_candidates:candidates},crop_top:5,cleanup_authorized:true};
    await api.openJobEditor(current);
    assert.deepEqual(JSON.parse(JSON.stringify(api.state().reviewRegions)),applied,"Review must preserve the actual automatic + manual cleanup plan");
    assert.equal(get("jobCropTop").value,"5");
    assert.equal(api.candidateSelection(candidates[0]).error,"","Large automatic boxes within the hard limit can be explicitly selected");
    api.addReviewCandidate(0);assert.equal(api.state().reviewRegions.length,2);
    assert.ok(api.candidateSelection(candidates[1]).error,"An oversized repair cannot bypass the hard geometry limit");
    api.inspectReviewCandidate(1);assert.equal(get("jobCleanupLayer").children.at(-1).className,"cleanup-box suggested");
    api.addReviewCandidate(1);assert.equal(api.state().reviewRegions.length,2);
    assert.ok(api.candidateSelection(candidates[2]).error,"A single-frame observation needs an explicit valid time range");
    get("jobCropBottom").value="10";assert.equal(api.reviewedSettings().cropBottom,10);
    get("brandSubtitleMode").value="existing";get("jobPreserveSubtitles").checked=false;
    assert.equal(api.reviewedSettings().textMode,"none","Turning off preservation cannot send the UI-only existing mode to the renderer");
    get("jobCropTop").value="25";get("jobCropBottom").value="25";assert.throws(()=>api.reviewedSettings(),/40%/);
    await api.openJobEditor({...current,cleanup_regions_applied:undefined});
    assert.deepEqual(JSON.parse(JSON.stringify(api.state().reviewRegions)),manual,"Older jobs fall back to their manual masks");
    await api.openJobEditor({...current,cleanup_regions_applied:[]});
    assert.equal(api.state().reviewRegions.length,0,"An intentionally empty applied plan must not resurrect removed manual masks");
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
