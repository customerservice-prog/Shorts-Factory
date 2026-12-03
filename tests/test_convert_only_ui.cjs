"use strict";

const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const MiB=1048576;
function response(data,status=200){return {ok:status>=200&&status<300,status,json:async()=>data};}
function harness({basePath=""}={}){
  const nodes=new Map();
  const get=id=>{if(!nodes.has(id))nodes.set(id,{textContent:"",hidden:true,disabled:false});return nodes.get(id);};
  const anchors=[];
  const context={document:{documentElement:{dataset:{basePath}},getElementById:get,addEventListener(){},
    body:{appendChild(){}},createElement(){const anchor={click(){anchors.push(this.href);},remove(){}};return anchor;}},window:{},location:{origin:"https://example.test"},
    fetch:async()=>{throw new Error("Unexpected request");},FormData,URL,URLSearchParams,AbortController,DOMException,
    setTimeout,clearTimeout,console};
  let source=fs.readFileSync("clipconvert_core/static/main.js","utf8");
  if(basePath)source=source.replace(/(["'\x60])\/(api|assets)\//g,'$1'+basePath+'/$2/');
  vm.runInNewContext(source+`
    globalThis.convertOnly={uploadForConversion,loadConverterConfig,writePreparedMedia,saveManualDownload,saveAutoVideo,
      next(mode,previous,busy=false){
        activeBatchId="b";lastBatchData=previous;manualSaveBusy=busy;
        startNextConversion(mode);
        return {activeBatchId,sourceType,format};
      },
      setFetch(value){fetch=value;},setWait(value){conversionWait=value;},
      cancelManual(){manualSaveAbort?.abort();},
      setAutomatic(directory,bid){autoSaveDirectory=directory;activeBatchId=bid;downloadMode="auto";autoSavePaused=false;},
      state(){return {manualSavePending,manualSaveBusy,pendingAutoReceipts:[...pendingAutoReceipts.values()]};}};`,context);
  return {api:context.convertOnly,get,window:context.window,anchors};
}
const config={max_duration_seconds:10800,max_upload_bytes:8192*MiB,chunk_bytes:8*MiB};
function file(size=256*MiB){return {name:"full-recording.mp4",size,slice(start,end){return {start,size:end-start};}};}

function downloadFixture({format="mp4",failure=null,basePath="/clipconvert",zip=false}={}){
  const {api,get,window,anchors}=harness({basePath}),events=[],ranges=[],waits=[];
  const id="a".repeat(32),bid="b".repeat(32),total=zip?20:33*MiB+17,token="prepared-safe-receipt";
  const raw=basePath+"/api/download/"+id,prepared={token,bytes:total,range_supported:true,chunk_bytes:16*MiB,
    download_url:raw+"?receipt="+token,confirm_url:basePath+"/api/downloads/confirm"};
  let position=0,size=0,failedOnce=false;
  const writer={async write(part){events.push("write:"+part.byteLength);position+=part.byteLength;size=Math.max(size,position);if(failure==="cancel")api.cancelManual();},
    async seek(offset){events.push("seek:"+offset);position=offset;},async truncate(bytes){events.push("truncate:"+bytes);size=bytes;},
    async close(){events.push("close");if(failure==="disk")throw new Error("Disk full");assert.equal(size,total);assert.equal(position,total);},
    async abort(){events.push("abort");}};
  const handle={async getFile(){return {size};},async createWritable(){events.push("writer");return writer;}};
  window.showSaveFilePicker=async()=>handle;
  api.setWait(async ms=>waits.push(ms));
  api.setFetch(async(path,options={})=>{
    if(path===basePath+"/api/downloads/prepare"){
      events.push("prepare");assert.equal(JSON.parse(options.body).url,"/api/download/"+id);return response(prepared);
    }
    if(path===basePath+"/api/downloads/confirm"){
      events.push("confirm");assert.equal(events.includes("close"),true,"No confirmation before disk close");
      const payload=JSON.parse(options.body);assert.equal(payload.token,token);assert.equal(payload.bytes,total);
      if(failure==="confirm")return response({detail:"Offline"},503);
      return response({status:"downloaded",deleted:true});
    }
    assert.ok(path===prepared.download_url || zip&&path===raw+"/folder");
    const range=options.headers?.Range;ranges.push(range || null);
    if(failure==="generation")return response({detail:"Generation changed"},409);
    const [start,end]=range?range.slice(6).split("-").map(Number):[0,total-1],expected=end-start+1;
    if(!zip)assert.ok(expected<=16*MiB,"Each raw media request must fit the16MiB transfer bound");
    const headers=new Headers({"Content-Length":String(expected),"X-ClipConvert-Receipt":token});
    if(range)headers.set("Content-Range",failure==="headers"?"bytes 0-1/2":"bytes "+start+"-"+end+"/"+total);
    let reads=0;const interrupt=failure==="retry"&&!failedOnce;if(interrupt)failedOnce=true;
    const reader={async read(){reads++;if(interrupt){if(reads===1)return {done:false,value:{byteLength:1024}};throw new Error("Network interrupted");}return reads===1?{done:false,value:{byteLength:expected}}:{done:true};},async cancel(){events.push("reader-cancel");},releaseLock(){}};
    return {ok:true,status:range?206:200,headers,body:{getReader(){return reader;},async cancel(){events.push("body-cancel");}}};
  });
  const link={href:"https://example.test"+raw+(zip?"/folder":""),dataset:{downloadName:"recording."+(zip?"zip":format)}};
  const directory={name:"saved-files",async getDirectoryHandle(){return directory;},async getFileHandle(){return handle;}};
  return {api,get,events,ranges,waits,link,anchors,window,directory,bid,id,total};
}

(async()=>{
  for(const format of ["mp3","mp4"]){
    const {api,get}=harness(),calls=[],delays=[],source=file(),chunkErrors=[429,507,503];let offset=0,completion=0;
    api.setWait(async milliseconds=>delays.push(milliseconds));
    api.setFetch(async(path,options={})=>{
      calls.push({path,...options});
      if(path==="/api/config")return response(config);
      if(path==="/api/video-uploads"){assert.equal(options.body.get("size"),String(source.size));return response({upload_id:"staged-media"},201);}
      if(path.startsWith("/api/video-uploads/staged-media?")){
        assert.equal(options.method,"PUT");assert.ok(options.body.size<=config.chunk_bytes,"Large uploads must remain bounded");
        assert.equal(Number(new URL(path,"https://example.test").searchParams.get("offset")),offset);
        if(chunkErrors.length)return response({detail:"Temporarily unavailable"},chunkErrors.shift());
        offset+=options.body.size;return response({offset});
      }
      if(path==="/api/upload-complete"){
        completion++;assert.equal(offset,source.size);assert.equal(options.body.get("upload_id"),"staged-media");
        assert.deepEqual([...options.body.keys()].sort(),["format","quality","rights_confirmed","upload_id"]);
        assert.equal(options.body.get("format"),format);
        if(completion===1)return response({detail:"Producer busy"},429);
        if(completion===2)return response({detail:"Save finished files for space"},507);
        return response({id:"a".repeat(32),state:"queued",format},202);
      }
      throw new Error("Unexpected conversion-only request "+path);
    });
    const result=await api.uploadForConversion(source,{format,quality:"0"},new AbortController().signal);
    assert.equal((await result.json()).format,format);
    assert.equal(calls.filter(call=>call.path==="/api/video-uploads").length,1,"Admission retries must reuse already-uploaded bytes");
    assert.equal(calls.some(call=>call.method==="DELETE"),false,"Transient busy/space responses must not discard completed uploads");
    assert.deepEqual(delays,[3000,3000,500,3000,3000]);
    assert.match(get("uploadSizeLimit").textContent,/8 GB.*processing space/);
    assert.match(get("conversionDurationHint").textContent,/3 hours/);
    assert.ok(calls.every(call=>!call.path.includes("brand")&&!call.path.includes("cleanup")),"Conversion-only must never enter the branding pipeline");
  }
  {
    const {api}=harness(),controller=new AbortController(),calls=[];let offset=0;
    api.setWait(async()=>controller.abort());
    api.setFetch(async(path,options={})=>{
      calls.push({path,method:options.method});
      if(path==="/api/config")return response(config);
      if(path==="/api/video-uploads")return response({upload_id:"cancel-me"},201);
      if(path.includes("?offset=")){offset+=options.body.size;return response({offset});}
      if(path==="/api/upload-complete")return response({detail:"Busy"},429);
      if(path==="/api/video-uploads/cancel-me"&&options.method==="DELETE")return response({deleted:true});
      throw new Error("Unexpected request "+path);
    });
    await assert.rejects(()=>api.uploadForConversion(file(10),{format:"mp4",quality:"0"},controller.signal),error=>error.name==="AbortError");
    assert.equal(calls.filter(call=>call.path==="/api/upload-complete").length,1,"Cancel must stop waiting before another admission attempt");
    assert.equal(calls.at(-1).method,"DELETE","Cancel explicitly releases abandoned staged bytes");
  }
  {
    const {api}=harness();let calls=0;
    api.setFetch(async path=>{calls++;assert.equal(path,"/api/config");return response(config);});
    await assert.rejects(()=>api.uploadForConversion(file(9*1024*MiB),{format:"mp3",quality:"0"},new AbortController().signal),/up to 8 GB/);
    assert.equal(calls,1,"Over-limit files must fail before allocating or uploading bytes");
  }
  for(const format of ["mp3","mp4"]){
    const f=downloadFixture({format,failure:format==="mp4"?"retry":null});await f.api.saveManualDownload(f.link);
    assert.equal(f.events.at(-1),"confirm");assert.equal(f.events.includes("abort"),false);assert.equal(f.api.state().manualSavePending,null);
    assert.deepEqual(f.ranges,format==="mp4"?["bytes=0-16777215","bytes=0-16777215","bytes=16777216-33554431","bytes=33554432-34603024"]:
      ["bytes=0-16777215","bytes=16777216-33554431","bytes=33554432-34603024"]);
    if(format==="mp4"){assert.ok(f.events.includes("seek:0"));assert.ok(f.events.includes("truncate:0"));assert.deepEqual(f.waits,[350]);}
  }
  for(const failure of ["cancel","disk","headers","generation"]){
    const f=downloadFixture({failure});await f.api.saveManualDownload(f.link);
    assert.equal(f.events.includes("confirm"),false,"Canceled, corrupt, changed or unsaved files must never be acknowledged");
    assert.equal(f.events.includes("abort"),true);assert.equal(f.api.state().manualSavePending,null);
    if(["headers","generation"].includes(failure))assert.equal(f.ranges.length,1,"Integrity/generation errors must not retry or advance");
  }
  {
    const f=downloadFixture({failure:"confirm"});await f.api.saveManualDownload(f.link);
    assert.equal(f.api.state().manualSavePending.saved,true);assert.equal(f.api.state().manualSavePending.bytes,f.total);
    assert.equal(f.events.includes("abort"),false,"A locally saved file must survive a cleanup confirmation failure");
  }
  {
    const f=downloadFixture({zip:true});await f.api.saveManualDownload(f.link);
    assert.deepEqual(f.ranges,[null],"ZIP keeps its existing full-stream download path");assert.equal(f.events.includes("prepare"),false);assert.equal(f.events.at(-1),"confirm");
  }
  {
    const f=downloadFixture();await f.api.saveManualDownload(f.link,true);
    assert.equal(f.anchors.length,1);assert.equal(f.events.includes("writer"),false);assert.equal(f.events.includes("confirm"),false);
    assert.equal(f.api.state().manualSavePending.saved,false,"Native browser download still requires explicit saved confirmation");
  }
  {
    const f=downloadFixture({format:"mp3"});f.api.setAutomatic(f.directory,f.bid);
    await f.api.saveAutoVideo({bid:f.bid,index:0,item:{id:f.id,title:"Three-hour audio",format:"mp3"}});
    assert.equal(f.events.at(-1),"confirm");assert.equal(f.ranges.length,3);assert.equal(f.api.state().pendingAutoReceipts.length,0);
  }
  {
    const f=downloadFixture({format:"mp4",failure:"confirm"});f.api.setAutomatic(f.directory,f.bid);
    await assert.rejects(()=>f.api.saveAutoVideo({bid:f.bid,index:0,item:{id:f.id,title:"Full video",format:"mp4"}}),/Saved locally/);
    const receipt=f.api.state().pendingAutoReceipts[0];assert.equal(receipt.bytes,f.total);assert.equal(receipt.confirm_url,"/clipconvert/api/downloads/confirm");assert.equal(f.events.includes("abort"),false);
  }
  console.log("Convert-only UI passed: configured3-hour limits, bounded MP3/MP4 uploads and downloads, capacity/range retry, canceled/failed saves retain media, generic batch receipts, ZIP/native compatibility and branding isolation.");
})().catch(error=>{console.error(error);process.exitCode=1;});

require("./test_autosave_reconnect.cjs");

for(const mode of ["batch","youtube"]){
  const {api,get}=harness();
  for(const id of ["batchArtist","videoUrl","manualSavePanel"]){
    get(id).focus=()=>{get(id).focused=true;};
    get(id).scrollIntoView=()=>{};
  }
  get("batchPanel").hidden=false;
  get("batchUrls").value="old";
  get("rightsCheck").checked=true;
  get("convertButton").querySelector=()=>({});
  get("quality").options=[{value:"192"}];
  for(const id of ["youtubeSourceButton","batchSourceButton","fileSourceButton","batchCount"]){
    get(id).classList={toggle(){}};
    get(id).setAttribute=()=>{};
  }
  const previous={format:"mp3",quality:192};
  assert.equal(api.next(mode,previous,true).activeBatchId,"b");
  assert.equal(get("batchUrls").value,"old");
  const result=api.next(mode,previous);
  assert.equal(result.sourceType,mode);
  assert.equal(result.activeBatchId,null);
  assert.equal(get("batchUrls").value,"");
  assert.equal(get("rightsCheck").checked,false);
  assert.equal(get("quality").value,"192");
  assert(get(mode==="batch"?"batchArtist":"videoUrl").focused);
}
