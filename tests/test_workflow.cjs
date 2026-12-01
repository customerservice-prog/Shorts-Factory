"use strict";
const assert = require("node:assert/strict");
const workflow = require("../static/workflow.js");
const {saveToHandle} = require("../static/safe-download.js");

function fixture({approved = true, permission = "granted", abortAtWrite = false, closeFails = false, confirmationFails = false} = {}) {
  const events = [], controller = new AbortController(), existing = new Set(["branded_12345678.mp4"]);
  const writer = {
    async write(bytes) { events.push("write:" + bytes.byteLength); if (abortAtWrite) controller.abort(); },
    async close() { events.push("close"); if (closeFails) throw new Error("Disk full"); },
    async abort() { events.push("abort"); }
  };
  const directory = {
    async queryPermission() { events.push("permission"); return permission; },
    async requestPermission() { events.push("PROMPT"); return "granted"; },
    async getFileHandle(name, options) {
      if (!options?.create) { if (!existing.has(name)) throw Object.assign(new Error("missing"), {name:"NotFoundError"}); return {}; }
      assert.ok(!existing.has(name), "Automatic saves must not overwrite existing files");
      existing.add(name);events.push("create:" + name);return {async createWritable() { return writer; }};
    }
  };
  const job = {id:"job12345678",status:"completed",quality_review:{status:approved?"passed":"needs_review"},clips:[{file:"clip_01.mp4",available:true}]};
  const request = async (url, options) => {
    if (url.endsWith("/downloads")) { events.push("receipt");return {json:async()=>({bytes:4,filename:"clip_01.mp4",download_url:"/video",confirm_url:"/confirm"})}; }
    assert.equal(url,"/video");events.push("request");let sent=false;
    return {status:200,body:{getReader(){return {async read(){if(sent)return {done:true};sent=true;return {done:false,value:new Uint8Array(4)};},async cancel(){},releaseLock(){}};}}};
  };
  return {events,job,directory,options:{directory,job,clip:job.clips[0],name:"branded.mp4",request,saveToHandle,signal:controller.signal,
    async onSaved(){events.push("persist-saved-receipt");},async confirm(){events.push("confirm");if(confirmationFails)throw new Error("Offline");return {ok:true};}}};
}

(async()=>{
  const f=fixture();const result=await workflow.saveAutomatic(f.options);
  assert.equal(result.confirmed,true);
  assert.deepEqual(f.events,["permission","receipt","create:branded_12345678_2.mp4","request","write:4","close","persist-saved-receipt","confirm"]);
  for(const options of [{abortAtWrite:true},{closeFails:true}]){
    const failed=fixture(options);await assert.rejects(()=>workflow.saveAutomatic(failed.options));
    assert.ok(failed.events.includes("abort"));assert.ok(!failed.events.includes("confirm"),"Failed automatic saving must keep server videos");
    assert.ok(!failed.events.includes("persist-saved-receipt"));
  }
  const automatic=fixture({approved:false});const automaticResult=await workflow.saveAutomatic(automatic.options);
  assert.equal(automaticResult.confirmed,true,"Advisory findings do not pause a completed automatic export");
  const review=fixture({approved:false});review.job.workflow_mode="review";
  await assert.rejects(()=>workflow.saveAutomatic(review.options),/not ready/);assert.deepEqual(review.events,[]);
  const unavailable=fixture();unavailable.job.download_ready=false;
  await assert.rejects(()=>workflow.saveAutomatic(unavailable.options),/not ready/);assert.deepEqual(unavailable.events,[]);
  const denied=fixture({permission:"prompt"});await assert.rejects(()=>workflow.saveAutomatic(denied.options),/Reconnect/);
  assert.deepEqual(denied.events,["permission"],"Background saving must not prompt for folder access or start a transfer");
  const offline=fixture({confirmationFails:true});const saved=await workflow.saveAutomatic(offline.options);
  assert.equal(saved.saved,true);assert.equal(saved.confirmed,false);assert.ok(offline.events.includes("persist-saved-receipt"));assert.ok(!offline.events.includes("abort"));
  assert.equal(workflow.automaticCandidate({...f.job,quality_review:{status:"needs_review",approved:true}}),true);
  assert.equal(workflow.automaticCandidate({...f.job,quality_review:undefined}),true,"Legacy completed exports are downloadable without mandatory review");
  for(const status of ["queued","downloading","analyzing","rendering","failed","cancelled","interrupted"])
    assert.equal(workflow.automaticCandidate({...f.job,status}),false,"Unfinished or failed videos are never automatically saved");
  assert.equal(workflow.automaticCandidate({...f.job,clips:[{file:"gone.mp4",available:false}]}),false);
  assert.equal(workflow.automaticCandidate({...f.job,clips:[{file:"gone.mp4",downloaded:true}]}),false);
  assert.equal(workflow.automaticCandidate({...f.job,status:"awaiting_review"}),false);
  const timedA={x:0,y:0,w:80,h:30,start:0,end:2},timedB={x:0,y:40,w:80,h:30,start:2,end:4};
  assert.equal(workflow.validManualRegions([timedA,timedB]),true,"Non-overlapping time windows may reuse the cleanup budget");
  assert.equal(workflow.validManualRegions([timedA,{...timedB,start:1}]),false,"Concurrent large areas must be rejected");
  assert.equal(workflow.validManualRegions(Array.from({length:13},()=>({x:0,y:0,w:2,h:2}))),false);
  assert.equal(workflow.validManualRegions([{x:0,y:0,w:2,h:2,end:4}]),false,"Timed areas need both endpoints");
  const settings=workflow.presetSettings({brandId:"brand",autoCleanup:true,removeOldLogos:true,preserveExistingSubtitles:true,captionVocabulary:"Rochy RD",reviewBeforeRender:true,rightsAcknowledged:true,cleanupAuthorized:true,password:"secret",cleanupRegions:[{x:2}],source_url:"private"});
  assert.deepEqual(settings,{brandId:"brand",autoCleanup:true,preserveExistingSubtitles:true,removeOldLogos:true,captionVocabulary:"Rochy RD"});
  const cues=[{start:0,end:2,text:" Hola "},{start:2,end:5,text:"Mundo"}];
  assert.deepEqual(workflow.validateCues(cues,5),[{start:0,end:2,text:"Hola"},{start:2,end:5,text:"Mundo"}]);
  for(const invalid of [[{start:1,end:0,text:"No"}],[{start:0,end:8,text:"No"}],[{start:0,end:1,text:" "}], [{start:2,end:3,text:"A"},{start:1,end:2,text:"B"}]])assert.throws(()=>workflow.validateCues(invalid,5));
  assert.match(workflow.subtitleText([{start:3599.125,end:3600,text:"Final caption"}],"srt",3600),/00:59:59,125 --> 01:00:00,000/);
  assert.match(workflow.subtitleText(cues,"vtt",5),/^WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHola/);
  const recovered=workflow.jobSettings({brand_id:"custom",keep_existing_text:true,follow_banner:true,remove_old_logos:true,caption_vocabulary:"Artist"});
  assert.equal(recovered.preserveExistingSubtitles,true);assert.equal(recovered.followBanner,true);assert.equal(recovered.removeOldLogos,true);
  console.log("Workflow checks passed: automatic finished-video delivery without advisory approval, technical/state gates, permission revalidation, no overwrite, aborted/disk-failed saves retain server media, saved receipt ordering, safe presets and edited caption validation.");
})().catch(error=>{console.error(error);process.exitCode=1;});
