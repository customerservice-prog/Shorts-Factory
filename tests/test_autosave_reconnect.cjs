// Run with node tests/test_autosave_reconnect.cjs
const fs=require("node:fs"), vm=require("node:vm"), assert=require("node:assert/strict");
const src=fs.readFileSync(require("node:path").join(__dirname,"../clipconvert_core/static/main.js"),"utf8");
const ctx={activeBatchId:"b",autoSavePaused:false,setAutoSaveStatus:()=>{}};
vm.runInNewContext(src.slice(src.indexOf("let transferRetry=null"),src.indexOf("async function autoSavePump")),ctx);
const retry=err=>ctx.deferTransfer(err,"b");
assert.equal(retry({name:"NotAllowedError"}),false);
assert.equal(retry({name:"QuotaExceededError"}),false);
assert.equal(retry({status:404}),false);
for(let i=0;i<10;i++)assert.equal(retry({status:502}),true);
assert.equal(retry({status:502}),false);
assert.equal(retry({name:"TypeError",message:"Failed to fetch"}),true);
ctx.autoSavePaused=true;
assert.equal(retry({status:503}),false);

async function exercisePump(){
  let now=1000, prepares=0, confirms=0, size=4, message="";
  const dir={getDirectoryHandle:async()=>dir,getFileHandle:async()=>({getFile:async()=>({size})})};
  const item={id:"test",title:"sample",state:"ready"};
  const batch={state:"complete",items:[item],total:1};
  const env={Date:{now:()=>now},navigator:{},AbortController,activeBatchId:"b",
    autoSaveDirectory:dir,autoSaveBusy:false,autoSavePaused:false,downloadMode:"auto",
    pendingAutoReceipts:new Map(),autoSaveSavedCount:0,lastAutoHistoryRefresh:now,lastBatchData:batch,
    artistDirectory:x=>x, artistPath:(r,n)=>["ClipConvert",n],safeAutoSaveName:x=>x,safeVideoFileParts:()=>({folder:"v",file:"f"}),
    autoSaveFolderUnavailable:()=>false,updateAutoSaveControls:()=>{},updateBatchPanel:()=>{},
    setAutoSaveStatus:s=>{message=s},findNextAutoSaveVideo:async()=>item.state==="ready"?{bid:"b",item,index:0}:null,
    fetch:async()=>{if(++prepares===1)throw Object.assign(Error("502"),{status:502});return {}},
    jsonOrError:async x=>x,writePreparedMedia:async()=>5,
    confirmAutoSave:async()=>{confirms++;item.state="downloaded";return true}};
  vm.runInNewContext(src.slice(src.indexOf("async function saveAutoVideo"),src.indexOf("let priorRecovery")),env);
  await env.autoSavePump();
  await env.autoSavePump();
  assert.equal(prepares,1);
  assert.equal(env.autoSavePaused,false);
  now+=5000;
  await env.autoSavePump();
  assert.equal(env.autoSavePaused,true);
  assert.equal(confirms,0);
  assert.match(message,/size does not match/);
  size=5;env.autoSavePaused=false;
  await env.autoSavePump();
  assert.equal(confirms,1);
  assert.match(message,/downloads confirmed/);
}
exercisePump().catch(err=>{console.error(err);process.exitCode=1});

async function testArtistFolders(){
  const ctx={};
  vm.runInNewContext(src.slice(src.indexOf("function safeAutoSaveName"),src.indexOf("async function findNextAutoSaveVideo")),ctx);
  assert.equal(ctx.artistDirectory("../Jey One/"),"Jey One");
  assert.equal(ctx.artistDirectory("CON.mp4"),"Artist CON.mp4");
  assert.equal(ctx.artistDirectory("El Ñaño"),"El Ñaño");
  for(const [root,expected] of [["My Book","ClipConvert/Jey One"],["ClipConvert","Jey One"],["Jey One",""]])
    assert.equal(ctx.artistPath({name:root},"Jey One").join("/"),expected);
  const names=new Set();
  for(let i=0;i<500;i++){
    const part=ctx.safeVideoFileParts({id:"123abcde",title:"same/title",format:"mp4"},i);
    assert(!part.folder&&!part.file.includes("/"));names.add(part.file);
  }
  assert.equal(names.size,500);
  const content=new Blob(["abc"]);
  let removed=0,copy=new Blob(["abd"]);
  const row={size:3,handle:{getFile:async()=>content,name:"original.mp4"},folder:{removeEntry:async()=>removed++}};
  const target={isSameEntry:async()=>false,getFile:async()=>copy};
  const dest={getFileHandle:async()=>target};
  await assert.rejects(ctx.moveVerified(row,dest),/contents differ/);
  assert.equal(removed,0);
  copy=content;
  await ctx.moveVerified(row,dest);
  assert.equal(removed,1);
}
testArtistFolders().catch(err=>{console.error(err);process.exitCode=1});

{
  const ctx={};
  vm.runInNewContext(src.slice(src.indexOf("function allBatchDownloadsConfirmed"),src.indexOf("let transferRetry=null")),ctx);
  const data={state:"complete",total:2,items:[{state:"downloaded"},{state:"ready"}]};
  assert(!ctx.allBatchDownloadsConfirmed(data));
  data.items[1].state="downloaded";
  assert(ctx.allBatchDownloadsConfirmed(data));
  data.total=3;
  assert(!ctx.allBatchDownloadsConfirmed(data));
}
