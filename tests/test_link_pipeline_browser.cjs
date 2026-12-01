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
let rejectNext = false;
let counter = 0;
const logo = '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="80"><rect width="240" height="80" rx="15" fill="#bff569"/><text x="120" y="53" text-anchor="middle" font-family="sans-serif" font-size="36" font-weight="bold" fill="#18241a">BAJO MUNDO</text></svg>';
const poster = '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="700"><rect width="400" height="700" fill="#243d37"/><circle cx="200" cy="250" r="70" fill="#6a977d"/><path d="M90 700V480Q90 350 200 350Q310 350 310 480V700" fill="#43745c"/><text x="200" y="610" text-anchor="middle" font-family="sans-serif" font-size="24" fill="#c5fa65">FINAL BRANDED VIDEO</text></svg>';
function body(req) { return new Promise(resolve => { const chunks=[];req.on('data',c=>chunks.push(c));req.on('end',()=>resolve(Buffer.concat(chunks).toString())); }); }
function fields(raw) { const data={};for(const m of raw.matchAll(/name="([^"]+)"\r\n\r\n([\s\S]*?)\r\n--/g)) data[m[1]]=m[2];return data; }
function freshJob() { counter++;return {id:'link'+counter,source_type:'link',source_provider:'facebook',mode:'brand_only',status:'downloading',stage:'converting',progress:12,filename:'Concert performance '+counter,created_at:Date.now()/1000,updated_at:Date.now()/1000,clips:[],clip_count:1,clip_length:18,zip_file:null,source_available:true,note:'Converting the full source video…'}; }
function doneJob(job) { Object.assign(job,{status:'completed',stage:'completed',progress:100,note:'Your branded MP4 is ready.',updated_at:Date.now()/1000,available_exports:1,
  auto_cleanup:true,cleanup_mode:'deep',source_scan:{mode:'deep',sampled_frames:36,planned_samples:48,scan_budget_exhausted:true,review_candidates:[{x:10,y:10,w:5,h:5}]},
  cleanup_regions_applied:[{x:2,y:3,w:30,h:10},{x:8,y:85,w:70,h:8}],
  clips:[{file:'final-branded.mp4',title:'Bajo Mundo full video',start:0,length:3600,captions:true,available:true,technical:{verified:true,width:1080,height:1920,audio:true,duration:3600}}]}); }

const server = http.createServer(async(req,res)=>{
  const u=new URL(req.url,'http://localhost');
  requests.push({method:req.method,url:req.url,access:req.headers['x-access-key']||null});
  const send=(status,data,type='application/json')=>{res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store'});res.end(type==='application/json'?JSON.stringify(data):data);};
  if(u.pathname==='/api/config') return send(200,{protected:true,needs_setup:false,max_upload_mb:500,max_full_upload_mb:8192,video_upload_chunk_bytes:16777216});
  if(u.pathname.startsWith('/api/')&&req.headers['x-access-key']!==password) return send(401,{detail:'Incorrect access password'});
  if(u.pathname==='/api/jobs') return send(200,{jobs:records});
  if(u.pathname==='/api/brands') return send(200,{brands:[{id:'bajo-mundo',name:'Bajo Mundo TV · Original logo',logo_url:'/api/brands/bajo-mundo/logo'},{id:'custom-logo',name:'My saved channel logo',logo_url:'/api/brands/custom-logo/logo'}]});
  if(/^\/api\/brands\/.+\/logo$/.test(u.pathname)) return send(200,logo,'image/svg+xml');
  if(u.pathname.includes('/thumbnails/')) return send(200,poster,'image/svg+xml');
  if(u.pathname==='/api/media-session') return send(200,{ok:true});
  if(u.pathname==='/api/brand-links') {
    const data=fields(await body(req));submissions.push(data);
    if(rejectNext){rejectNext=false;return send(400,{detail:'Facebook did not provide this video. Upload the original file to continue.'});}
    const accepted=data.urls.split('\n').map(()=>freshJob());records.unshift(...accepted);return send(202,{jobs:accepted});
  }
  const cancel=u.pathname.match(/^\/api\/jobs\/([^/]+)\/cancel$/);
  if(cancel){const job=records.find(j=>j.id===cancel[1]);Object.assign(job,{status:'cancelled',stage:'cancelled',cancel_requested:true,note:'Processing cancelled.',updated_at:Date.now()/1000});return send(200,job);}
  if(u.pathname==='/clipconvert/') return send(200,'<!doctype html><html><body style="background:#12221a;color:white">Basic converter loaded</body></html>','text/html');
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
    assert.equal(await page.locator('#cleanupMode').inputValue(),'deep');
    assert.match(await page.locator('#brandLinkHint').textContent(),/One-hour recordings supported/);
    assert.equal(await page.locator('#converterFrame').getAttribute('src'),null);
    assert.equal(await page.locator('#accessPassword').inputValue(),'');
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    await page.locator('#brandLinks').fill('https://youtu.be/abcdefghijk\nhttps://www.facebook.com/reel/123456789');
    await page.locator('#cleanupAuthorized').check();
    await page.locator('#brandRightsAcknowledged').check();
    await page.locator('#brandSettings>summary').click();
    await page.locator('#cleanupMode').selectOption('standard');
    assert.match(await page.locator('#brandSettingsSummary').textContent(),/Standard cleanup/);
    await page.locator('#cleanupMode').selectOption('deep');
    await page.locator('#brandSubtitleMode').selectOption('existing');
    assert.equal(await page.locator('#cleanupMode').isDisabled(),true);
    assert.equal(await page.locator('#autoCleanup').isDisabled(),true);
    assert.match(await page.locator('#cleanupModeDescription').textContent(),/Automatic cleanup, new captions, and the follow banner are skipped/);
    await page.locator('#brandSubtitleMode').selectOption('auto');
    assert.equal(await page.locator('#cleanupMode').isEnabled(),true);
    assert.equal(await page.locator('#autoCleanup').isChecked(),true);
    await page.locator('#brandOnlyProfile').selectOption('custom-logo');
    await page.locator('#brandLogoSize').evaluate(e=>{e.value='35';e.dispatchEvent(new Event('input',{bubbles:true}))});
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
    assert.equal(await page.locator('#pipelineCancel').isVisible(),true);
    await page.screenshot({path:path.join(out,'desktop-progress.png'),fullPage:true});
    doneJob(records[0]);
    await visible(page,'results');
    assert.equal(await page.locator('#activePanel').isVisible(),false);
    assert.match(await page.locator('#downloadAll').textContent(),/Download full MP4/);
    assert.equal(await page.locator('#downloadAll').isEnabled(),true);
    assert.equal(await page.locator('#stageDuration').textContent(),'1:00:00');
    await visible(page,'cleanupOutcome');
    assert.match(await page.locator('#cleanupOutcomeTitle').textContent(),/Deep cleanup · limited scan/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/36 of 48 planned frames sampled/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/2 areas repaired before branding/);
    assert.match(await page.locator('#cleanupOutcomeSummary').textContent(),/1 uncertain area flagged for review/);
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
    await page.locator('#standaloneConverter>summary').click();
    await visible(page,'converterFrame');
    assert.equal(await page.locator('#converterFrame').getAttribute('src'),'/clipconvert/?embedded=1');
    await uniqueIds(page);
    assert.equal(requests.some(r=>r.url.includes(password)),false);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({result:'PASS',submissions:submissions.length,browser:browser.version(),screenshots:fs.readdirSync(out).filter(x=>x.endsWith('.png')),errors},null,2));
    console.log('PASS: local desktop/mobile link flow, Deep cleanup and exemptions, actual scan results, hour duration, shared controls, cancellation, errors, and collapsed standalone converter.');
  } finally { await browser.close();server.close(); }
})().catch(error=>{console.error(error);server.close();process.exitCode=1});
