const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {chromium} = require('playwright');

// Optional local browser smoke: requires Playwright and an installed Chromium.
// LINK_PIPELINE_CHROMIUM selects the browser; no browser downloads are attempted.
const root = path.resolve(__dirname, '..');
const out = process.env.LINK_PIPELINE_SMOKE_OUT || path.join(require('node:os').tmpdir(), 'shorts-factory-link-smoke');
fs.mkdirSync(out, {recursive:true});
const password = 'local-visual-test';
const records = [];
const submissions = [];
const requests = [];
const errors = [];
const savedPresets = [];
const sourceFixture = path.join(out,'source.mp4');
require('node:child_process').execFileSync('ffmpeg',['-hide_banner','-loglevel','error','-y','-f','lavfi','-i','testsrc2=size=320x180:rate=6:duration=6','-c:v','libx264','-pix_fmt','yuv420p',sourceFixture]);
let rejectNext = false;
let passwordProtected = true;
let capacityActive = 1;
let capacityFree = 3*1073741824;
let uploadAllocations = 0;
let uploadWrites = 0;
let rejectBrandOnce = false;
const brandUploadBodies = [];
const stagedUploads = new Map();
const conversionOnlyJobs=new Map(),conversionOnlyRequests=[],conversionUploads=new Map();
const conversionDownloadRanges=[],conversionDownloadConfirmations=[];
const conversionDownloadBytes=18*1048576+5;
let conversionUploadAllocations=0,conversionUploadWrites=0,conversionCompletions=0,conversionBusy=false;
let counter = 0;
const logo = '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="80"><rect width="240" height="80" rx="15" fill="#bff569"/><text x="120" y="53" text-anchor="middle" font-family="sans-serif" font-size="36" font-weight="bold" fill="#18241a">BAJO MUNDO</text></svg>';
const poster = '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="700"><rect width="400" height="700" fill="#243d37"/><circle cx="200" cy="250" r="70" fill="#6a977d"/><path d="M90 700V480Q90 350 200 350Q310 350 310 480V700" fill="#43745c"/><text x="200" y="610" text-anchor="middle" font-family="sans-serif" font-size="24" fill="#c5fa65">FINAL BRANDED VIDEO</text></svg>';
function rawBody(req) { return new Promise(resolve => { const chunks=[];req.on('data',c=>chunks.push(c));req.on('end',()=>resolve(Buffer.concat(chunks))); }); }
function body(req) { return rawBody(req).then(value=>value.toString()); }
function fields(raw) { const data={};for(const m of raw.matchAll(/name="([^"]+)"\r\n\r\n([\s\S]*?)\r\n--/g)) data[m[1]]=m[2];return data; }
function freshJob() { counter++;return {id:'link'+counter,source_type:'link',source_provider:'facebook',mode:'brand_only',status:'downloading',stage:'converting',progress:12,filename:'Concert performance '+counter,created_at:Date.now()/1000,updated_at:Date.now()/1000,clips:[],clip_count:1,clip_length:18,zip_file:null,source_available:true,note:'Converting the full source video…'}; }
function doneJob(job) { Object.assign(job,{status:'completed',workflow_mode:'automatic',download_ready:true,stage:'completed',progress:100,note:'Your branded MP4 is ready.',updated_at:Date.now()/1000,available_exports:1,
  quality_review:{status:'needs_review',findings:[{code:'old_graphic',start:4,end:5,message:'Inspect a possible remaining graphic'}]},auto_cleanup:true,cleanup_mode:'deep',source_scan:{mode:'deep',sampled_frames:36,planned_samples:48,scan_budget_exhausted:true,review_candidates:[
    {x:10,y:10,w:5,h:5,start:2,end:4},
    {x:5,y:40,w:80,h:12,start:2,end:5,reason:'large_automatic_area',message:'Review this large area before repairing it.'},
    {x:0,y:0,w:95,h:45,start:0,end:5,reason:'large_automatic_area'},
    {x:75,y:30,w:10,h:10,start:4,end:4}]},
  cleanup_regions_applied:[{x:2,y:3,w:30,h:10},{x:8,y:85,w:70,h:8}],
  clips:[{file:'final-branded.mp4',title:'Bajo Mundo full video',start:0,length:3600,captions:true,available:true,technical:{verified:true,width:1080,height:1920,audio:true,duration:3600}}]}); }
function conversionJob(format){const id=(conversionOnlyJobs.size+1).toString(16).padStart(32,'c'),job={id,state:'ready',title:'Full original recording',format,quality:0,duration:10800,progress:100,download_url:'/clipconvert/api/download/'+id,folder_url:'/clipconvert/api/download/'+id+'?folder=1'};conversionOnlyJobs.set(id,job);return job;}
function coreAsset(name){let content=fs.readFileSync(path.join(root,'clipconvert_core/static',name),'utf8');if(name.endsWith('.html'))content=content.replace('<html ','<html data-base-path="/clipconvert" ').replace(/((?:href|src|action)=["'])\/(?!\/)/g,'$1/clipconvert/');if(name.endsWith('.js'))content=content.replace(/(["'`])\/(api|assets)\//g,'$1/clipconvert/$2/');return content;}

const server = http.createServer(async(req,res)=>{
  const u=new URL(req.url,'http://localhost');
  requests.push({method:req.method,url:req.url,access:req.headers['x-access-key']||null});
  const send=(status,data,type='application/json')=>{res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store'});res.end(type==='application/json'?JSON.stringify(data):data);};
  if(u.pathname.startsWith('/clipconvert/api/')){
    assert.ok((req.headers.cookie||'').includes('fixture_media=yes'),'Embedded conversion uses the private studio media session');
    if(u.pathname==='/clipconvert/api/config')return send(200,{max_duration_seconds:10800,max_upload_bytes:8192*1048576,chunk_bytes:8*1048576});
    if(u.pathname==='/clipconvert/api/jobs'&&req.method==='POST'){const data=JSON.parse(await body(req));conversionOnlyRequests.push(data);return send(202,conversionJob(data.format));}
    if(u.pathname==='/clipconvert/api/downloads/prepare'){
      const data=JSON.parse(await body(req)),match=data.url.match(/^\/api\/download\/([a-f0-9]{32})$/);assert.ok(match);assert.ok(conversionOnlyJobs.has(match[1]));
      return send(200,{token:'receipt-'+match[1],download_url:'/clipconvert'+data.url+'?receipt=receipt-'+match[1],confirm_url:'/clipconvert/api/downloads/confirm',bytes:conversionDownloadBytes,range_supported:true,chunk_bytes:16*1048576});
    }
    if(u.pathname==='/clipconvert/api/downloads/confirm'){
      const data=JSON.parse(await body(req));assert.equal(data.bytes,conversionDownloadBytes);conversionDownloadConfirmations.push(data);return send(200,{status:'downloaded',deleted:true});
    }
    const raw=u.pathname.match(/^\/clipconvert\/api\/download\/([a-f0-9]{32})$/);
    if(raw){
      const token=u.searchParams.get('receipt');assert.equal(token,'receipt-'+raw[1]);
      const match=String(req.headers.range||'').match(/^bytes=(\d+)-(\d+)$/);assert.ok(match);const start=Number(match[1]),end=Number(match[2]);assert.ok(end-start+1<=16*1048576);
      conversionDownloadRanges.push({token,range:req.headers.range});res.setHeader('Content-Range','bytes '+start+'-'+end+'/'+conversionDownloadBytes);res.setHeader('Content-Length',String(end-start+1));res.setHeader('X-ClipConvert-Receipt',token);
      return send(206,Buffer.alloc(end-start+1),'application/octet-stream');
    }
    const stored=conversionOnlyJobs.get(u.pathname.split('/').at(-1));if(stored&&u.pathname.startsWith('/clipconvert/api/jobs/'))return send(200,stored);
    if(u.pathname==='/clipconvert/api/video-uploads'&&req.method==='POST'){
      if(conversionBusy)return send(429,{detail:'Processing space is in use.'});
      const data=fields(await body(req)),id='plain-upload'+(++conversionUploadAllocations);conversionUploads.set(id,{size:Number(data.size),offset:0});return send(201,{upload_id:id});
    }
    const upload=u.pathname.match(/^\/clipconvert\/api\/video-uploads\/([^/]+)$/);
    if(upload&&req.method==='PUT'){const item=conversionUploads.get(upload[1]),bytes=await rawBody(req);assert.equal(item.offset,Number(u.searchParams.get('offset')));assert.ok(bytes.length<=8*1048576);item.offset+=bytes.length;conversionUploadWrites++;return send(200,{offset:item.offset});}
    if(upload&&req.method==='DELETE'){conversionUploads.delete(upload[1]);return send(200,{deleted:true});}
    if(u.pathname==='/clipconvert/api/upload-complete'){
      const data=fields(await body(req));conversionOnlyRequests.push(data);conversionCompletions++;
      if(conversionCompletions===1)return send(429,{detail:'Processing space is in use.'});
      if(conversionCompletions===2)return send(507,{detail:'Save finished files for space.'});
      const item=conversionUploads.get(data.upload_id);assert.equal(item.offset,item.size);conversionUploads.delete(data.upload_id);return send(202,conversionJob(data.format));
    }
    return send(404,{detail:'No conversion fixture'});
  }
  if(u.pathname==='/clipconvert/')return send(200,coreAsset('index.html'),'text/html');
  if(u.pathname.startsWith('/clipconvert/assets/')){const name=path.basename(u.pathname);if(['main.js','site.css','favicon.svg'].includes(name))return send(200,coreAsset(name),name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'image/svg+xml');}
  if(u.pathname==='/api/config') return send(200,{protected:passwordProtected,needs_setup:false,max_upload_mb:500,max_full_upload_mb:8192,video_upload_chunk_bytes:16777216});
  const sourceRequest=/^\/api\/jobs\/[^/]+\/source$/.test(u.pathname);
  if(passwordProtected&&u.pathname.startsWith('/api/')&&req.headers['x-access-key']!==password&&!(sourceRequest&&(req.headers.cookie||'').includes('fixture_media=yes'))) return send(401,{detail:'Incorrect access password'});
  if(sourceRequest)return send(200,fs.readFileSync(sourceFixture),'video/mp4');
  if(u.pathname==='/api/jobs') return send(200,{jobs:records});
  if(u.pathname==='/api/studio-status') return send(200,{ready:true,queue:{queued:0,active:capacityActive,capacity:{receiving_count:0}},storage:{free_bytes:capacityFree,total_bytes:5*1073741824,reserved_bytes:1073741824},warnings:[]});
  if(u.pathname==='/api/channel-presets') {
    if(req.method==='POST'){const preset={id:'preset'+(savedPresets.length+1),...JSON.parse(await body(req))};savedPresets.push(preset);return send(201,{preset});}
    return send(200,{presets:savedPresets,default_id:savedPresets.find(p=>p.set_default)?.id || null});
  }
  if(/^\/api\/jobs\/[^/]+\/captions$/.test(u.pathname)) return send(200,{cues:[{start:0,end:2,text:'Hola mundo'},{start:2,end:5,text:'Bajo Mundo TV'}],language:'es'});
  if(/^\/api\/jobs\/[^/]+\/review\/approve$/.test(u.pathname)) {const id=u.pathname.split('/')[3];const job=records.find(j=>j.id===id);job.quality_review={status:'needs_review',approved:true};job.updated_at=Date.now()/1000;return send(200,job);}
  if(/^\/api\/jobs\/[^/]+\/render$/.test(u.pathname)) {const id=u.pathname.split('/')[3];const job=records.find(j=>j.id===id);job.edited=fields(await body(req));job.status='rendering';job.updated_at=Date.now()/1000;return send(200,job);}
  if(/^\/api\/jobs\/[^/]+\/retry$/.test(u.pathname)) {const id=u.pathname.split('/')[3];const job=records.find(j=>j.id===id);job.status='queued';job.updated_at=Date.now()/1000;return send(200,job);}

  if(u.pathname==='/api/brands') return send(200,{brands:[{id:'bajo-mundo',name:'Bajo Mundo TV · Original logo',logo_url:'/api/brands/bajo-mundo/logo'},{id:'custom-logo',name:'My saved channel logo',logo_url:'/api/brands/custom-logo/logo'}]});
  if(/^\/api\/brands\/.+\/logo$/.test(u.pathname)) return send(200,logo,'image/svg+xml');
  if(u.pathname.includes('/thumbnails/')) return send(200,poster,'image/svg+xml');
  if(u.pathname==='/api/media-session') {res.setHeader('Set-Cookie','fixture_media=yes; Path=/; HttpOnly; SameSite=Lax');return send(200,{ok:true});}
  if(u.pathname==='/api/video-uploads' && req.method==='POST') {
    const data=fields(await body(req));const id='upload'+(++uploadAllocations);stagedUploads.set(id,{filename:data.filename,size:Number(data.size),offset:0});return send(201,{upload_id:id});
  }
  const staged=u.pathname.match(/^\/api\/video-uploads\/([^/]+)$/);
  if(staged && req.method==='PUT') {const item=stagedUploads.get(staged[1]);const bytes=await rawBody(req);assert.equal(item.offset,Number(u.searchParams.get('offset')));item.offset+=bytes.length;uploadWrites++;return send(200,{offset:item.offset});}
  if(staged && req.method==='DELETE') {stagedUploads.delete(staged[1]);return send(200,{removed:true});}
  if(u.pathname==='/api/brand-only') {
    const data=fields(await body(req));brandUploadBodies.push(data);
    if(rejectBrandOnce){rejectBrandOnce=false;return send(429,{detail:'Another video is using the processing space.'});}
    assert.ok(stagedUploads.has(data.upload_id));const uploaded=stagedUploads.get(data.upload_id);assert.equal(uploaded.offset,uploaded.size);
    const job=Object.assign(freshJob(),{source_type:'upload',status:'queued',filename:uploaded.filename});records.unshift(job);stagedUploads.delete(data.upload_id);return send(202,job);
  }
  if(u.pathname==='/api/brand-links') {
    const data=fields(await body(req));submissions.push(data);
    if(rejectNext){rejectNext=false;return send(400,{detail:'Facebook did not provide this video. Upload the original file to continue.'});}
    const accepted=data.urls.split('\n').map(()=>Object.assign(freshJob(),{brand_id:data.brand_id,logo_size:Number(data.logo_size),logo_position:data.logo_position,logo_opacity:Number(data.logo_opacity),subtitle_mode:data.subtitle_mode,subtitle_style:data.subtitle_style,follow_banner:data.follow_banner==='true',cleanup_authorized:true,rights_acknowledged:true,source_url:'https://www.facebook.com/reel/123456789'}));records.unshift(...accepted);return send(202,{jobs:accepted});
  }
  const cancel=u.pathname.match(/^\/api\/jobs\/([^/]+)\/cancel$/);
  if(cancel){const job=records.find(j=>j.id===cancel[1]);Object.assign(job,{status:'cancelled',stage:'cancelled',cancel_requested:true,note:'Processing cancelled.',updated_at:Date.now()/1000});return send(200,job);}
  const file=path.join(root,'static',u.pathname==='/'||u.pathname==='/convert'?'index.html':u.pathname.slice(1));
  if(!file.startsWith(path.join(root,'static')+path.sep)||!fs.existsSync(file)) return send(404,{detail:'Not found'});
  const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'};
  send(200,fs.readFileSync(file),types[path.extname(file)]||'application/octet-stream');
});

async function visible(page,id) { await page.locator('#'+id).waitFor({state:'visible'}); }
async function uniqueIds(page) { const repeated=await page.evaluate(()=>{const ids=[...document.querySelectorAll('[id]')].map(e=>e.id);return ids.filter((id,i)=>ids.indexOf(id)!==i)});assert.deepEqual(repeated,[]); }
async function overflow(page,label) {
  const layout=await page.evaluate(()=>({viewport:innerWidth,width:document.documentElement.scrollWidth,body:document.body.scrollWidth,
    offenders:[...document.querySelectorAll('body *')].filter(el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>0&&r.right>innerWidth+1&&getComputedStyle(el).position!=='fixed'}).slice(0,15).map(el=>({tag:el.tagName,id:el.id,class:el.className,right:el.getBoundingClientRect().right,width:el.getBoundingClientRect().width}))}));
  console.log(label,JSON.stringify(layout));
  if(layout.width>layout.viewport+1) fs.writeFileSync(path.join(out,label+'-overflow.json'),JSON.stringify(layout,null,2));
  assert.ok(layout.width<=layout.viewport+1,label+' has horizontal overflow: '+JSON.stringify(layout));
}

(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base='http://127.0.0.1:'+server.address().port;
  const browser=await chromium.launch({executablePath:process.env.LINK_PIPELINE_CHROMIUM || '/tmp/chromium',headless:true,args:['--no-sandbox']});
  try {
    const context=await browser.newContext({viewport:{width:1440,height:1080}});
    const page=await context.newPage();
    page.on('pageerror',err=>errors.push(err.message));
    await page.goto(base+'/convert');
    await visible(page,'authModal');
    await page.locator('#accessPassword').fill(password);
    await page.locator('#authForm button').click();
    await page.locator('#authModal').waitFor({state:'hidden'});
    await visible(page,'brandLinks');
    await uniqueIds(page);
    assert.equal(await page.locator('#brandWorkspace').evaluate(e=>e.parentElement.id),'converterPipelineMount');
    assert.equal(await page.locator('#brandSettings').evaluate(e=>e.open),false);
    assert.equal(await page.locator('#automaticDelivery').evaluate(e=>e.open),false);
    assert.equal(await page.locator('#cleanupMode').inputValue(),'deep');
    assert.match(await page.locator('#brandLinkHint').textContent(),/Videos up to 1 hour/);
    assert.equal(await page.locator('#converterFrame').getAttribute('src'),null);
    assert.equal(await page.locator('#accessPassword').inputValue(),'');
    await page.locator('#capacityDetails').filter({hasText:'3.0 GB'}).waitFor();
    assert.equal(await page.locator('#autoSaveEnabled').isChecked(),false);
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    await page.locator('#brandLinks').fill('https://youtu.be/abcdefghijk\nhttps://www.facebook.com/reel/123456789');
    assert.equal(await page.locator('#brandBatchSubmit').isEnabled(),true,'A valid link starts without confirmation checkboxes');
    await page.locator('#brandSettings>summary').click();
    await page.locator('#cleanupMode').selectOption('standard');
    assert.match(await page.locator('#brandSettingsSummary').textContent(),/Standard cleanup/);
    await page.locator('#cleanupMode').selectOption('deep');
    await page.locator('#brandSubtitleMode').selectOption('existing');
    assert.equal(await page.locator('#cleanupMode').isDisabled(),false);
    assert.equal(await page.locator('#autoCleanup').isDisabled(),false);
    assert.match(await page.locator('#cleanupModeDescription').textContent(),/Existing subtitles stay/);
    await page.locator('#brandSubtitleMode').selectOption('auto');
    assert.equal(await page.locator('#cleanupMode').isEnabled(),true);
    assert.equal(await page.locator('#autoCleanup').isChecked(),true);
    await page.locator('#brandOnlyProfile').selectOption('custom-logo');
    await page.locator('#brandLogoSize').evaluate(e=>{e.value='35';e.dispatchEvent(new Event('input',{bubbles:true}))});
    await page.locator('#captionVocabulary').fill('Rochy RD, Bajo Mundo TV');
    await page.locator('#channelPresetName').fill('Bajo Mundo interview');
    await page.locator('#saveChannelPreset').click();
    await page.locator('#channelPresetStatus').filter({hasText:'Saved “Bajo Mundo interview”'}).waitFor();
    assert.equal(savedPresets[0].settings.captionVocabulary,'Rochy RD, Bajo Mundo TV');
    assert.equal(savedPresets[0].settings.logoSize,'35');
    assert.equal('cleanupAuthorized' in savedPresets[0].settings,false);
    await page.locator('#brandSettings>summary').click();
    await overflow(page,'desktop-form');
    await page.evaluate(()=>scrollTo({top:0,behavior:'instant'}));
    await page.screenshot({path:path.join(out,'desktop-form.png'),fullPage:true});
    await page.locator('#brandBatchSubmit').click();
    await visible(page,'activePanel');
    assert.equal(await page.locator('#brandQuick').isVisible(),false);
    assert.equal(await page.locator('#results').isVisible(),false);
    assert.equal(submissions.length,1);
    assert.equal(submissions[0].urls.split('\n').length,2);
    assert.equal(submissions[0].brand_id,'custom-logo');
    assert.equal(submissions[0].logo_size,'35');
    for(const key of ['auto_cleanup','follow_banner'])assert.equal(submissions[0][key],'true');
    assert.equal(submissions[0].subtitle_mode,'auto');
    assert.equal(submissions[0].cleanup_mode,'deep');
    assert.equal(submissions[0].workflow_mode,'automatic');
    assert.equal(submissions[0].review_before_render,'false');
    assert.equal(submissions[0].rights_acknowledged,'false');
    assert.equal(await page.locator('#pipelineCancel').isVisible(),true);
    await page.screenshot({path:path.join(out,'desktop-progress.png'),fullPage:true});
    doneJob(records[0]);
    await visible(page,'results');
    assert.equal(await page.locator('#activePanel').isVisible(),false);
    assert.match(await page.locator('#downloadAll').textContent(),/Download finished video/);
    assert.equal(await page.locator('#downloadAll').isEnabled(),true);
    assert.equal(await page.locator('#stageDuration').textContent(),'1:00:00');
    assert.equal(await page.locator('#jobReviewEditor').isVisible(),false,'Completion does not open the editing workflow');
    await visible(page,'cleanupOutcome');
    assert.equal(await page.locator('#cleanupOutcome').evaluate(e=>e.open),false,'Technical details are optional and collapsed');
    await page.screenshot({path:path.join(out,'desktop-finished.png'),fullPage:true});
    await page.locator('#cleanupOutcome>summary').click();
    assert.match(await page.locator('#cleanupOutcomeTitle').textContent(),/Deep cleanup · limited scan/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/36 of 48 planned frames sampled/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/2 areas repaired before branding/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/4 uncertain areas flagged for review/);
    await page.locator('#qualityFindings').filter({hasText:'possible remaining graphic'}).waitFor();
    assert.equal(await page.locator('#approveResult').isVisible(),false,'Automatic video downloads require no approval');
    await page.locator('#editResult').click();
    await visible(page,'jobReviewEditor');
    await page.waitForFunction(()=>document.getElementById('jobSourceVideo').videoWidth===320);
    await page.locator('[aria-label="Caption 1 text"]').waitFor({state:'visible'});
    assert.equal(await page.locator('#jobMaskList .mask-timing-row').count(),2,'Applied automatic masks must be selected when editing');
    assert.equal(await page.locator('#jobCandidateList .review-candidate').count(),4);
    await page.locator('[data-candidate-inspect="2"]').click();
    assert.equal(await page.locator('#jobCleanupLayer .suggested').count(),1,'Even an oversized candidate remains inspectable');
    assert.equal(await page.locator('[data-candidate-add="2"]').isDisabled(),true,'Hard repair limits apply to candidates');
    assert.equal(await page.locator('[data-candidate-add="3"]').isDisabled(),true,'A single-frame observation is not a full-video mask');
    await page.locator('[aria-label="Candidate 4 to seconds"]').fill('5');await page.locator('[aria-label="Candidate 4 to seconds"]').press('Tab');
    assert.equal(await page.locator('[data-candidate-add="3"]').isEnabled(),true,'An explicit time range makes a single-frame observation selectable');
    await page.locator('[data-candidate-add="1"]').click();
    assert.equal(await page.locator('#jobMaskList .mask-timing-row').count(),3,'A large but allowed automatic candidate needs an explicit choice');
    await page.locator('#jobCleanupLayer').scrollIntoViewIfNeeded();
    const box=await page.locator('#jobCleanupLayer').boundingBox();
    await page.mouse.move(box.x+box.width*.05,box.y+box.height*.1);await page.mouse.down();await page.mouse.move(box.x+box.width*.25,box.y+box.height*.25);await page.mouse.up();
    await page.locator('#jobMaskList [data-mask-timed]').last().check();
    await page.locator('#jobMaskList [data-mask-time="start"]').last().fill('1');
    await page.locator('#jobMaskList [data-mask-time="start"]').last().press('Tab');
    await page.locator('#jobMaskList [data-mask-time="end"]').last().fill('5');
    await page.locator('#jobMaskList [data-mask-time="end"]').last().press('Tab');
    await page.locator('#jobCropBottom').fill('5');
    await overflow(page,'desktop-review');await page.screenshot({path:path.join(out,'desktop-review.png'),fullPage:true});
    await page.setViewportSize({width:320,height:844});await overflow(page,'mobile-320-review');
    assert.ok(await page.locator('#jobSourceVideo').evaluate(video=>Math.abs(video.clientWidth/video.clientHeight-video.videoWidth/video.videoHeight)<.02),'Mobile mask coordinates must follow the actual picture without letterboxing');
    await page.screenshot({path:path.join(out,'mobile-320-review.png'),fullPage:true});await page.setViewportSize({width:1440,height:1080});
    await page.locator('[aria-label="Caption 1 text"]').fill('Hola Bajo Mundo');
    await page.locator('#jobPreserveSubtitles').check();
    await page.locator('#jobFollowBanner').check();
    await page.locator('#renderReviewedVideo').click();
    await page.locator('#jobReviewEditor').waitFor({state:'hidden'});
    assert.equal(JSON.parse(records[0].edited.caption_cues)[0].text,'Hola Bajo Mundo');
    assert.equal(records[0].edited.preserve_existing_subtitles,'true');
    assert.equal(records[0].edited.follow_banner,'true');
    const selectedRegions=JSON.parse(records[0].edited.cleanup_regions);
    assert.deepEqual(selectedRegions.slice(0,2),records[0].cleanup_regions_applied,'An unchanged existing cleanup plan survives render submission');
    assert.equal(selectedRegions.length,4);assert.equal(selectedRegions[2].w,80);
    assert.equal(selectedRegions.at(-1).start,1);assert.equal(selectedRegions.at(-1).end,5);
    assert.equal(records[0].edited.crop_bottom,'5');
    doneJob(records[0]);
    await visible(page,'results');
    await overflow(page,'desktop-results');
    await page.screenshot({path:path.join(out,'desktop-results.png'),fullPage:true});
    await page.locator('#navLibrary').click();
    await visible(page,'pageLibrary');
    await page.locator('#libraryList [data-view="'+records[0].id+'"]').click();
    await visible(page,'results');
    assert.equal(await page.locator('#brandWorkspace').evaluate(e=>e.parentElement.id),'converterPipelineMount');
    await uniqueIds(page);
    await page.locator('#newProjectBtn').click();
    await visible(page,'brandLinks');
    await page.locator('#navCreate').click();
    await visible(page,'brandBatchDrop');
    assert.equal(await page.locator('#brandWorkspace').evaluate(e=>e.parentElement.id),'brandWorkspaceHome');
    assert.equal(await page.locator('#brandOnlyProfile').inputValue(),'custom-logo');
    assert.equal(await page.locator('#brandLogoSize').inputValue(),'35');
    assert.match(await page.locator('#brandVideoLimit').textContent(),/8 GB/);
    assert.match(await page.locator('#brandVideoLimit').textContent(),/available processing space\. One-hour recordings supported/);
    assert.equal(await page.locator('#brandBatchSubmit').textContent(),'Brand full videos ↗');
    await page.locator('#navConvert').click();
    await visible(page,'brandLinks');
    await page.locator('#brandLinks').fill('https://youtu.be/abcdefghijk');
    await page.locator('#brandBatchSubmit').click();
    await visible(page,'pipelineCancel');
    await page.locator('#pipelineCancel').click();
    await visible(page,'pipelineNewVideo');
    assert.match(await page.locator('#progressHeadline').textContent(),/cancelled/i);
    await page.locator('#pipelineNewVideo').click();
    rejectNext=true;
    await page.locator('#brandBatchSubmit').click();
    await page.waitForFunction(()=>document.getElementById('brandBatchStatus').textContent.includes('Facebook did not provide'));
    assert.equal(await page.locator('#brandLinks').inputValue(),'https://youtu.be/abcdefghijk');
    await page.locator('#toast').waitFor({state:'hidden'});
    for(const width of [390,320]) {
      await page.setViewportSize({width,height:844});
      await page.evaluate(()=>scrollTo(0,0));
      await overflow(page,'mobile-'+width+'-form');
      await page.screenshot({path:path.join(out,'mobile-'+width+'-form.png'),fullPage:true});
      await page.locator('#brandSettings>summary').click();
      await overflow(page,'mobile-'+width+'-settings');
      await page.screenshot({path:path.join(out,'mobile-'+width+'-settings.png'),fullPage:true});
      await page.locator('#brandSettings>summary').click();
      await page.locator('#navLibrary').click();
      await page.locator('#libraryList [data-view="link1"]').click();
      await visible(page,'results');
      await overflow(page,'mobile-'+width+'-results');
      await page.screenshot({path:path.join(out,'mobile-'+width+'-results.png'),fullPage:true});
      await page.locator('#navConvert').click();
      await visible(page,'brandLinks');
    }
    assert.equal(requests.some(r=>r.url.startsWith('/api/download')||r.url.startsWith('/clipconvert/')),false,'Automatic flow requested intermediate converter content');
    await page.locator('#converterOnlyMode').click();
    await visible(page,'converterFrame');
    assert.equal(await page.locator('#converterFrame').getAttribute('src'),'/clipconvert/?embedded=1');
    assert.equal(await page.locator('#converterPipelineMount').isVisible(),false,'Convert only must hide the branding workflow');
    const core=page.frameLocator('#converterFrame'),brandSubmissions=submissions.length;
    await core.locator('#conversionDurationHint').filter({hasText:'3 hours'}).waitFor();
    await core.locator('#uploadSizeLimit').filter({hasText:'8 GB'}).waitFor({state:'attached'});
    for(const width of [1440,320]){
      await page.setViewportSize({width,height:844});await overflow(page,'convert-only-'+width);
      assert.ok(await core.locator('body').evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'The embedded converter must fit the viewport');
      await page.screenshot({path:path.join(out,'convert-only-'+width+'.png'),fullPage:true});
    }
    await page.setViewportSize({width:1440,height:1080});
    for(const format of ['mp3','mp4']){
      await core.locator('[data-format="'+format+'"]').click();await core.locator('#videoUrl').fill('https://youtu.be/abcdefghijk');await core.locator('#rightsCheck').check();
      await core.locator('#convertButton').click();await core.locator('#jobPanel').waitFor({state:'visible'});
      await core.locator('#jobDetail').filter({hasText:format.toUpperCase()}).waitFor();
      assert.equal(conversionOnlyRequests.at(-1).format,format);
      assert.deepEqual(Object.keys(conversionOnlyRequests.at(-1)).sort(),['format','quality','rights_confirmed','url']);
      await core.locator('body').evaluate(()=>{
        const saved={bytes:0,closed:false,aborted:false};window.browserSaveFixture=saved;
        window.showSaveFilePicker=async()=>({async createWritable(){return {async write(value){saved.bytes+=value.byteLength;},async close(){saved.closed=true;},async abort(){saved.aborted=true;},async seek(offset){saved.bytes=offset;},async truncate(offset){saved.bytes=offset;}};}});
      });
      await core.locator('#folderDownload').click();
      await core.locator('#manualSaveTitle').filter({hasText:'Saved to your computer'}).waitFor();
      assert.deepEqual(await core.locator('body').evaluate(()=>window.browserSaveFixture),{bytes:conversionDownloadBytes,closed:true,aborted:false});
      assert.equal(conversionDownloadConfirmations.length,format==='mp3'?1:2);
      assert.deepEqual(conversionDownloadRanges.slice(-2).map(item=>item.range),['bytes=0-16777215','bytes=16777216-18874372']);
      await core.locator('#resetButton').click();
    }
    await core.locator('#fileSourceButton').click();await core.locator('#uploadInput').setInputFiles(sourceFixture);await core.locator('#rightsCheck').check();
    await core.locator('#convertButton').click();await core.locator('#uploadProgress').filter({hasText:'Waiting for space'}).waitFor();
    await core.locator('#jobPanel').waitFor({state:'visible'});
    assert.equal(conversionUploadAllocations,1);assert.equal(conversionUploadWrites,1);assert.equal(conversionCompletions,3);
    assert.equal(new Set(conversionOnlyRequests.filter(item=>item.upload_id).map(item=>item.upload_id)).size,1,'Busy/space retries reuse the same unbranded upload');
    assert.equal(conversionOnlyRequests.at(-1).format,'mp4');assert.equal(submissions.length,brandSubmissions);
    assert.equal(brandUploadBodies.length,0,'Conversion-only upload must not submit a branding job');
    await core.locator('#resetButton').click();await core.locator('#uploadInput').setInputFiles(sourceFixture);await core.locator('#rightsCheck').check();
    conversionBusy=true;await core.locator('#convertButton').click();await core.locator('#uploadProgress').filter({hasText:'Waiting for another video'}).waitFor();
    await core.locator('#cancelUpload').click();await core.locator('#formError').filter({hasText:'Upload canceled'}).waitFor();
    assert.equal(await core.locator('#uploadInput').evaluate(input=>input.files.length),1,'Cancel keeps the original local file selected');
    assert.equal(conversionUploadAllocations,1);conversionBusy=false;
    await page.locator('#converterBrandMode').click();await visible(page,'brandLinks');
    assert.equal(await page.locator('#standaloneConverter').isVisible(),false);
    await uniqueIds(page);
    assert.equal(requests.some(r=>r.url.includes(password)),false);
    await page.setViewportSize({width:1440,height:1080});
    await page.locator('#navCreate').click();
    await page.locator('#brandBatchFiles').setInputFiles(sourceFixture);
    capacityActive=1;
    await page.locator('#brandBatchSubmit').click();
    await page.locator('#brandBatchStatus').filter({hasText:'Waiting to upload'}).waitFor();
    assert.equal(uploadAllocations,0,'Busy processing must not start another upload');
    await page.locator('#navLibrary').click();await visible(page,'pageLibrary');
    await page.locator('#navCreate').click();await visible(page,'brandBatchStop');
    await page.locator('#brandBatchStop').click();
    await page.locator('#brandBatchStatus').filter({hasText:'Upload queue stopped'}).waitFor();
    assert.equal(uploadAllocations,0);assert.equal(await page.locator('#brandBatchSubmit').isEnabled(),true);
    capacityActive=0;capacityFree=100;
    await page.locator('#brandBatchSubmit').click();
    await page.locator('#brandBatchStatus').filter({hasText:'Save finished videos in My exports'}).waitFor();
    assert.equal(uploadAllocations,0,'Low space must not upload video bytes');
    await page.locator('#brandBatchStop').click();
    await page.locator('#brandBatchStatus').filter({hasText:'Upload queue stopped'}).waitFor();
    capacityFree=3*1073741824;rejectBrandOnce=true;
    await page.locator('#brandBatchSubmit').click();
    await page.locator('#brandBatchStatus').filter({hasText:'Upload staged'}).waitFor();
    await visible(page,'pageLibrary');
    assert.equal(uploadAllocations,1);assert.equal(uploadWrites,1);assert.equal(brandUploadBodies.length,2);
    assert.equal(brandUploadBodies[0].upload_id,brandUploadBodies[1].upload_id,'Capacity retry must reuse the same staged bytes');
    assert.deepEqual(errors,[]);
    // Stop the protected page's polling before checking that a fresh public
    // visitor makes no requests carrying an access key.
    await context.close();
    passwordProtected=false;
    savedPresets[0].settings.reviewBeforeRender=true;
    const publicContext=await browser.newContext({viewport:{width:1440,height:1080}});
    const publicPage=await publicContext.newPage();
    publicPage.on('pageerror',err=>errors.push(err.message));
    const publicRequestStart=requests.length;
    await publicPage.goto(base+'/convert');
    await publicPage.locator('#systemState').filter({hasText:'Engine ready'}).waitFor();
    await visible(publicPage,'brandLinks');
    assert.equal(await publicPage.locator('#authModal').isVisible(),false,'Public studio opens without a password');
    assert.equal(await publicPage.locator('#brandSettings').evaluate(e=>e.open),false,'Old styles cannot expand optional settings');
    assert.equal(await publicPage.locator('#jobReviewEditor').isVisible(),false);
    await publicPage.locator('#brandLinks').fill('https://youtu.be/abcdefghijk');
    assert.equal(await publicPage.locator('#brandBatchSubmit').isEnabled(),true);
    await publicPage.screenshot({path:path.join(out,'public-simple-form.png'),fullPage:true});
    await publicPage.locator('#brandBatchSubmit').click();
    await visible(publicPage,'activePanel');
    assert.equal(submissions.at(-1).workflow_mode,'automatic');
    assert.equal(submissions.at(-1).review_before_render,'false','Saved manual-review preference cannot interrupt a new automatic job');
    const publicJob=records[0];
    publicJob.status='awaiting_review';publicJob.workflow_mode='automatic';publicJob.note='Legacy review prompt';
    await publicPage.locator('#progressNote').filter({hasText:'Continuing automatic'}).waitFor();
    assert.equal(await publicPage.locator('#jobReviewEditor').isVisible(),false,'A legacy review state never opens the caption editor');
    assert.equal(await publicPage.locator('#pipelineReview').isVisible(),false);
    doneJob(publicJob);await visible(publicPage,'results');
    assert.equal(await publicPage.locator('#downloadAll').isEnabled(),true);
    assert.equal(await publicPage.locator('#cleanupOutcome').evaluate(e=>e.open),false);
    assert.equal(await publicPage.locator('#captionCueRows').isVisible(),false);
    assert.equal(await publicPage.locator('#approveResult').isVisible(),false);
    await publicPage.screenshot({path:path.join(out,'public-simple-finished.png'),fullPage:true});
    await publicPage.locator('#navConvert').click();
    await publicPage.locator('#converterOnlyMode').click();
    await visible(publicPage,'converterFrame');
    await publicPage.frameLocator('#converterFrame').locator('#videoUrl').waitFor({state:'visible'});
    assert.equal(await publicPage.locator('#authModal').isVisible(),false,'Convert-only also opens without a password');
    assert.ok(requests.slice(publicRequestStart).filter(item=>item.url.startsWith('/api/')).every(item=>item.access===null));
    assert.deepEqual(errors,[],'No browser errors in public or protected flows');
    // Reproduce the owner's exact 392-link paste on the original studio page.
    // No real provider download: use an intercepted queue and browser-only
    // sandbox directory, without a physical drive or production writes.
    await publicPage.goto(base+"/convert");
    await visible(publicPage,"brandLinks");
    const largeLinks=Array.from({length:392},(_,i)=>"https://youtu.be/"+String(i).padStart(11,"0"));
    await publicPage.locator("#brandLinks").fill(largeLinks.join("\n"));
    assert.match(await publicPage.locator("#brandBatchSubmit").textContent(),/392 branded videos/);
    assert.equal(await publicPage.locator("#brandBatchSubmit").isEnabled(),true);
    await visible(publicPage,"brandBulkNotice");
    const beforeLarge=submissions.length;
    await publicPage.locator("#brandBatchSubmit").click();
    await publicPage.waitForURL("**/clipconvert/?bulk_brand=1#converter");
    await visible(publicPage,"batchUrls");
    assert.equal(await publicPage.locator("#batchUrls").inputValue(),largeLinks.join("\n"));
    assert.equal(await publicPage.locator("#batchBranding").isChecked(),true);
    assert.equal(await publicPage.locator('[data-format="mp4"]').getAttribute("aria-pressed"),"true");
    assert.equal(await publicPage.locator("#rightsCheck").isChecked(),false);
    assert.equal(submissions.length,beforeLarge,"Large batch must not enter the 20-link studio endpoint");
    await publicPage.reload();
    await visible(publicPage,"batchUrls");
    assert.equal(await publicPage.locator("#batchUrls").inputValue(),largeLinks.join("\n"),"Reload preserves the draft");
    assert.equal(await publicPage.locator("#batchBranding").isChecked(),true);
    const bigId="d".repeat(32), bigBatch={id:bigId,state:"working",format:"mp4",branding:"bajo-mundo",
      quality:0,artist_folder:"Alteraotv",total:392,succeeded:0,processed:0,available:0,failed:0,
      storage_free_mb:2000,workspace_required_mb:1200,items:largeLinks.map((_,i)=>({id:String(i),state:"queued",format:"mp4",branding:"bajo-mundo",title:"Synthetic "+i}))};
    let bulkRequest=null;
    await publicPage.route("**/api/batches",async route=>{
      bulkRequest=route.request().postDataJSON();
      await route.fulfill({status:202,json:bigBatch});
    });
    await publicPage.route("**/api/batches/"+bigId,route=>route.fulfill({json:bigBatch}));
    await publicPage.evaluate(()=>{window.showDirectoryPicker=async()=>{throw new DOMException("Canceled","AbortError");};});
    await publicPage.locator("#batchArtist").fill("Alteraotv");
    await publicPage.locator("#rightsCheck").check();
    await publicPage.locator("#convertButton").click();
    await publicPage.locator("#formError").filter({hasText:"No videos were submitted"}).waitFor();
    assert.equal(bulkRequest,null);
    await publicPage.evaluate(()=>{window.showDirectoryPicker=()=>navigator.storage.getDirectory();});
    await publicPage.locator("#convertButton").click();
    await visible(publicPage,"batchPanel");
    assert.deepEqual(bulkRequest.links,largeLinks);
    assert.equal(bulkRequest.branding,"bajo-mundo");
    assert.equal(bulkRequest.format,"mp4");
    assert.equal(bulkRequest.artist_folder,"Alteraotv");
    assert.equal(await publicPage.evaluate(()=>sessionStorage.getItem("shorts-factory-bulk-brand-draft-v1")),null);
    assert.equal(submissions.length,beforeLarge);
    assert.equal(new URL(publicPage.url()).searchParams.get("batch"),bigId,"Accepted batches have a direct recovery URL");
    let duplicateSubmissions=0;
    await publicPage.route("**/api/batches",async route=>{
      duplicateSubmissions++;
      await route.fulfill({status:400,json:{detail:"A reload must not submit a new batch"}});
    });
    // Lose only the tab session marker, as can happen after a browser reload.
    // The original batch must still reopen using its URL.
    await publicPage.evaluate(()=>sessionStorage.clear());
    await publicPage.reload();
    await visible(publicPage,"batchPanel");
    await publicPage.locator("#batchIdentity").filter({hasText:"392 videos"}).waitFor();
    assert.equal(duplicateSubmissions,0);
    // An older bookmarked branded landing page has no batch parameter.
    // Recover the newest still-running branded batch in local history.
    await publicPage.evaluate(()=>sessionStorage.clear());
    await publicPage.goto(base+"/clipconvert/?bulk_brand=1");
    await visible(publicPage,"batchPanel");
    await publicPage.locator("#batchIdentity").filter({hasText:"392 videos"}).waitFor();
    assert.equal(new URL(publicPage.url()).searchParams.get("batch"),bigId);
    assert.equal(duplicateSubmissions,0);
    assert.deepEqual(errors,[],"No browser errors in large-batch handoff or recovery");
    await publicContext.close();
    fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({result:'PASS',submissions:submissions.length,browser:browser.version(),screenshots:fs.readdirSync(out).filter(x=>x.endsWith('.png')),errors},null,2));
    console.log('PASS: public/protected simple automatic branded and convert-only MP3/MP4 flows, presets, preserved cleanup, candidate/crop/timing/caption review, busy/space upload waits and cancellation, and staged-upload reuse without branding.');
    // Use isolated history and mocked completed transfers. No real conversion.
    for(const width of [390,1440]){
      const pane=await browser.newPage({viewport:{width,height:860}});
      const bid="a".repeat(32), jid="b".repeat(32);
      const batch={id:bid,state:"complete",format:"mp4",quality:1080,artist_folder:"BULOVA",
        total:118,succeeded:118,available:0,failed:0,
        items:Array.from({length:118},(_,i)=>({id:String(i),state:"downloaded",title:"Sample"}))};
      await pane.route("**/api/config",r=>r.fulfill({json:{max_duration_seconds:10800,max_upload_bytes:8589934592,chunk_bytes:8388608}}));
      await pane.route("**/api/batches/"+bid,r=>r.fulfill({json:batch}));
      await pane.route("**/api/jobs/"+jid,r=>r.fulfill({json:{id:jid,state:"downloaded",title:"Sample",format:"mp4",quality:1080}}));
      await pane.goto(base+"/clipconvert/",{waitUntil:"domcontentloaded"});
      await pane.evaluate(id=>rememberConversion("batch",id),bid);
      for(const panel of ["batch","job"]){
        for(const target of ["Batch","Link"]){
          await pane.evaluate(([type,id])=>openSavedConversion(type,id),[panel,panel==="batch"?bid:jid]);
          const group=pane.locator("#"+panel+"Next");
          await group.waitFor({state:"visible"});
          assert((await group.boundingBox()).width<=width);
          await pane.locator("#"+panel+"Next"+target).click();
          assert(await pane.locator("#convertForm").isVisible());
          assert.equal(await pane.evaluate(()=>document.activeElement.id),target==="Batch"?"batchArtist":"videoUrl");
          assert.equal(await pane.locator("#quality").inputValue(),"1080");
          assert.equal(await pane.evaluate(()=>historyEntries()[0].id),bid);
        }
      }
      // Chrome serializes a real handle. Use its sandboxed storage only.
      batch.state="working";batch.succeeded=117;batch.items[117].state="queued";
      await pane.evaluate(async batch=>{
        const root=await navigator.storage.getDirectory();
        activateBatchContext(batch.id);autoSavePaused=false;
        await rememberArtistFolder(batch,root);
        if(autoSession()!==batch.id)throw Error("No active recovery marker");
        const saved=await folderRecord(batch.id);
        if(saved.folder.name!=="BULOVA")throw Error("Saved a parent directory");
        if(await folderRecord("different-id"))throw Error("Folder leaked to another batch");
      },batch);
      await pane.reload({waitUntil:"domcontentloaded"});
      await pane.waitForFunction(()=>autoSaveDirectory?.name==="BULOVA"&&!autoSavePaused);
      await pane.locator("#autoSavePause").click();
      assert.equal(await pane.evaluate(()=>autoSession()),null);
      await pane.waitForFunction(async id=>!(await folderRecord(id)),bid);
      await pane.close();
    }
  } finally { await browser.close();server.close(); }
})().catch(error=>{console.error(error);server.close();process.exitCode=1});
