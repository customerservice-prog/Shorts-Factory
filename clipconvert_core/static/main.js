"use strict";
const $=id=>document.getElementById(id);
const clean=s=>String(s||"").trim();
const routes={
 "/faq":{
   eyebrow:"GOOD TO KNOW",title:"Frequently asked questions",subtitle:"Everything you need to know about using ClipConvert.",
   html:[
    ["What is ClipConvert?","A web tool that converts permitted public YouTube videos into downloadable MP3 audio or MP4 video using server-side FFmpeg and yt-dlp."],
    ["Is the converter free?","Yes. There is no account, subscription or payment required. Downloads are not subject to a daily conversion quota, but server capacity and permitted sources still apply."],
    ["What YouTube links work?","Normal watch URLs, youtu.be share links, Shorts, embed URLs, and finished livestream URLs. Private, age-gated or otherwise restricted content may fail."],
    ["Which formats are available?","Best available (Auto) is selected by default. For MP3, Auto encodes the best source audio at up to 320 kbps; this cannot improve a lower-quality source. For MP4, Auto chooses a complete video and audio selection that fits the available processing space. Long videos prefer up to 1080p and 30 fps when available. You can also choose manual quality limits."],
    ["How long can my video be?","Up to 240 minutes for MP3 conversion and up to 240 minutes for MP4 conversion."],
    ["Why does a conversion sometimes fail?","YouTube may restrict access, the original may be unavailable, the source may exceed size limits, or the server may be temporarily busy. Videos that require sign-in or bypassing restrictions are not supported."],
    ["Where is the file saved?","In your browser's normal downloads folder. On phones, check Files or Downloads."],
    ["How long is the download available?","Completed downloads remain temporarily accessible for approximately one hour, after which the server removes them."],
    ["Can I convert multiple videos at once?","Yes. Select Multiple links, paste 2–100 different YouTube video URLs (one per line), then choose MP3 or MP4. The app converts up to two concurrently at the best available quality and offers one ZIP with a separate folder for every successfully converted video. Playlists are not supported."],
    ["Do you support YouTube playlists?","No. Paste individual video or Shorts URLs in the Multiple links tab instead."],
    ["Do I need permission to download?","Yes. Use the service only for media you own or are authorized to download, and observe the platform's terms."]
   ].map(q=>'<article class="info-card"><h3>'+q[0]+'</h3><p>'+q[1]+'</p></article>').join("")
 },
 "/add-on":{
   eyebrow:"BROWSER TOOL",title:"Convert with one click.",subtitle:"A lightweight extension lets you send the video in your current browser tab to ClipConvert.",
   html:'<article class="info-card"><h3>Browser extension</h3><p>Extension source is included in this project under <code>extension/</code>. It works as an unpacked extension in Chrome, Edge and Opera. Firefox also supports a temporary installation for development and testing.</p><ol><li>Download or clone the repository.</li><li>In your Chromium browser, open the Extensions page and enable Developer Mode.</li><li>Choose Load unpacked and select the <code>extension</code> directory.</li><li>Open the extension popup and enter the HTTPS address of your deployed ClipConvert site.</li><li>Open a YouTube video and click MP3 or MP4 in the extension.</li></ol><p>For Firefox, use <code>about:debugging</code>, then load the manifest as a temporary extension. Store listings are not published automatically and require review by each browser store.</p></article><article class="info-card"><h3>No installation preferred?</h3><p>Use our <a href="/bookmarklet">bookmarklets</a> instead.</p></article>'
 },
 "/bookmarklet":{
   eyebrow:"ONE-CLICK SHORTCUTS",title:"Save a click. Or three.",subtitle:"Drag a shortcut into your bookmarks bar and use it from a YouTube video page.",
   html:'<article class="info-card"><h3>Bookmarklets</h3><p>Drag one of these links to your browser bookmarks bar. While viewing a YouTube video, select it to open ClipConvert with the link and format filled in.</p><p><a id="mp3Bookmarklet" class="bookmarklet-link" href="#">♫ YouTube to MP3</a> &nbsp; <a id="mp4Bookmarklet" class="bookmarklet-link" href="#">▣ YouTube to MP4</a></p><p class="muted">On mobile, manually create a bookmark and paste its URL from the field below.</p><div><label class="field-label" for="bookmarkletCode">Bookmark URL</label><div class="url-field"><input id="bookmarkletCode" readonly aria-label="Bookmarklet URL"><button class="paste-button" type="button" id="copyBookmarklet">Copy</button></div></div><p class="notice">A bookmarklet only pre-fills your URL. You must still confirm that you have rights to download that media.</p></article>'
 },
 "/thumbnail":{
   eyebrow:"EXTRA TOOL",title:"YouTube thumbnail downloader",subtitle:"Save the standard thumbnail for a video you have permission to use.",
   html:'<article class="info-card"><form class="simple-form" id="thumbForm"><label>Video URL<input id="thumbUrl" placeholder="https://www.youtube.com/watch?v=…" required></label><button type="submit">Get thumbnail ↗</button></form><p id="thumbError" class="form-error" role="alert" hidden></p><div id="thumbResult" class="thumb-result" hidden><img id="thumbImage" alt="YouTube video thumbnail"><a class="inline-button" id="thumbDownload" href="#">↓ Download JPG</a></div></article>'
 },
 "/contact":{
   eyebrow:"SAY HELLO",title:"Contact us",subtitle:"Questions, error reports or rights concerns? Send us a message.",
   html:'<article class="info-card"><form id="contactForm" class="simple-form"><label>Name<input id="contactName" maxlength="80" required></label><label>Email<input id="contactEmail" type="email" maxlength="254" required></label><label>Message<textarea id="contactMessage" minlength="8" maxlength="3000" placeholder="For a conversion error, include the video link and what went wrong." required></textarea></label><p class="muted">Your message is saved in the ClipConvert private support inbox and given a reference number. Notifications are forwarded to email only when a dedicated verified sender is configured. For content rights concerns, use the <a href="/copyright">copyright report form</a>.</p><button type="submit">Send message ↗</button><p id="contactResult" role="status"></p></form></article>'
 },
 "/privacy":{
   eyebrow:"YOUR INFORMATION",title:"Privacy & data handling",subtitle:"How ClipConvert handles conversion files, contact reports and browser data.",
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Effective:</strong> November 8, 2026 · <strong>Website:</strong> ClipConvert</p><h3>What this policy covers</h3><p>ClipConvert is a browser-accessible media conversion service. This notice describes the application's current handling of information, not the practices of third-party websites you visit or link to. The independent operator's legal name and mailing information must be published after those details are confirmed.</p><h3>Information we process</h3><p>To perform conversions, the service processes the URLs you submit, video titles and metadata, output format and quality settings, processing records, and temporary converted files. An HTTP-only signed browser-session cookie is used to manage rate limits and lasts up to 30 days. Direct API users without this cookie may be limited using the network address visible to the server. Your browser can store recent job identifiers in localStorage until you clear its history or site data.</p><h3>Contact and rights requests</h3><p>The contact and copyright reporting forms collect your supplied name, email, report and related links. These messages are kept in a private operator inbox for up to 90 days or deleted earlier by an operator. Outgoing email copies, if enabled, are sent only to a configured support recipient. Do not submit passwords, payment details, identity documents or other unnecessary sensitive information.</p><h3>How information is used</h3><p>Information is used to provide conversions, prevent abuse, troubleshoot failures, secure access to the operator dashboard, respond to support and rights reports, and measure aggregate daily conversion success or failure. The application's current source does not include third-party advertising trackers or behavioral analytics scripts.</p><h3>Storage and deletion</h3><p>Converted files and their job records normally expire about one hour after completion, including downloadable ZIPs. A persistent Railway volume helps those files survive a service restart during the available period; it is not a permanent user media library. Daily aggregate counts contain no submitted name or email, while infrastructure access/security logs may be held under the provider's own retention practices.</p><h3>Service providers and third parties</h3><p>Railway hosts the service and temporary media storage; GitHub supports source code and automated deployment/testing. Conversion requires requesting media and metadata from the originating service, including YouTube where applicable. Google Fonts assets may cause a browser request to Google. Such providers apply their own terms and privacy policies.</p><h3>Your choices and requests</h3><p>You may clear conversion history through the homepage and remove cookies using your browser settings. For questions, corrections, or deletion requests relating to a contact report, use <a href=\"/contact\">the ClipConvert support form</a> and supply the reference provided on submission. Applicable rights depend on your location and circumstances. Please do not submit another person's private data without authorization.</p><h3>Security and changes</h3><p>ClipConvert uses HTTPS, access controls for its private dashboard, temporary media retention, and limits on requests and storage. No system can guarantee absolute security. This page may be updated as providers, domains, or data practices change; substantive updates should be reflected here.</p></article>"
 },
 "/copyright":{
   eyebrow:"RIGHTS & OWNERSHIP",title:"Copyright & rights reporting",subtitle:"An organized way for rights holders to submit detailed reports.",
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Updated:</strong> November 8, 2026</p><h3>Authorized media only</h3><p>ClipConvert is an independent converter, not affiliated with or endorsed by YouTube. Using the service does not transfer copyright ownership or grant permission to download or distribute another party's work. Users must have the rights and follow applicable law and third-party platform terms. The service does not intentionally bypass DRM, private-account requirements or account sign-in restrictions.</p><h3>Reporting copyrighted material</h3><p>If you believe specific content accessible through ClipConvert infringes your rights, submit a detailed notice using the form below. Include the copyrighted work, the material and a URL that identifies it, your contact details, an explanation, a good-faith statement, an accuracy/authority statement, and an electronic signature. The application saves your submission privately for operator review and provides a reference number. The service does not promise removal of material hosted on other websites; where appropriate, the operator may disable its own temporary copies or access.</p><h3>Important distinction regarding DMCA agents</h3><p>This form is a voluntary reporting channel. It is <strong>not</strong> a representation that a designated copyright agent has been registered with the U.S. Copyright Office or that the service automatically qualifies for any DMCA safe harbor. A formal agent registration and public legal contact details must be completed separately if applicable. The operator should handle valid notices promptly and seek qualified legal guidance for disputed claims.</p></article><article class=\"info-card\"><h3>Submit a rights report</h3><form class=\"simple-form\" id=\"copyrightForm\"><label>Your full name or authorized representative<input id=\"rightsName\" maxlength=\"120\" autocomplete=\"name\" required></label><label>Email for a reply<input id=\"rightsEmail\" type=\"email\" maxlength=\"254\" autocomplete=\"email\" required></label><label>Describe the copyrighted work<textarea id=\"rightsWork\" minlength=\"8\" maxlength=\"1200\" required></textarea></label><label>URL identifying the material<input id=\"rightsUrl\" type=\"url\" maxlength=\"2048\" placeholder=\"https://...\" required></label><label>Explain the concern and where the material appears<textarea id=\"rightsDetails\" minlength=\"8\" maxlength=\"3000\" required></textarea></label><label>Electronic signature (typed full name)<input id=\"rightsSignature\" maxlength=\"120\" required></label><label class=\"rights-confirm\"><input type=\"checkbox\" id=\"rightsGoodFaith\" required> I believe in good faith that the reported use is not authorized by the rights owner, its agent or applicable law.</label><label class=\"rights-confirm\"><input type=\"checkbox\" id=\"rightsAccuracy\" required> The information is accurate and I affirm, under penalty of perjury, that I own or am authorized to act for the exclusive right described above.</label><button type=\"submit\" id=\"copyrightSubmit\">Submit copyright report</button><p id=\"copyrightResult\" role=\"status\"></p></form></article>"
 },
 "/terms":{
   eyebrow:"PLEASE READ",title:"Terms of use",subtitle:"Plain-language terms describing what ClipConvert does and its limits.",
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Effective:</strong> November 8, 2026</p><h3>Purpose and eligibility</h3><p>ClipConvert provides a free web interface for converting media that you own or are authorized to download and process. By using the service, you agree to comply with applicable laws, copyright requirements, and the terms of any source platform. Do not use this utility where downloading the material would be unauthorized.</p><h3>What is and is not provided</h3><p>The service offers MP3 and MP4 conversion, uploads of supported media formats, and optional multiple-link processing. Features, output quality, available formats and performance may vary with source media, server capacity and access restrictions. A displayed output bitrate cannot increase quality beyond its source. ClipConvert is not associated with YouTube.</p><h3>Current operational limits</h3><p>To protect stability, the service currently permits up to 100 distinct links in a batch with no daily conversion quota. Processing remains subject to temporary storage, available workers and source-platform restrictions. Typical upload size is limited to 100 MB, converted files to 512 MB, and source durations to 240 minutes for MP3 or MP4. Limits may change, and completed temporary downloads generally expire about one hour later. Restart-safe temporary storage is not a permanent backup service.</p><h3>Prohibited use</h3><p>You must not submit media that you lack rights to use, infringe intellectual-property rights, bypass technical access protections, abuse automated conversions, probe or attack the infrastructure, or use other people's private content without permission. Accounts or requests can be restricted and offending temporary media may be removed to protect the service or respond to valid complaints.</p><h3>Your responsibility</h3><p>You are responsible for validating your rights, reviewing conversion results before relying on them, and retaining your own copies. ClipConvert does not guarantee uninterrupted operation, continuous availability of a specific third-party source, or error-free media output.</p><h3>Service availability and liability</h3><p>The service is made available on an as-available basis. To the extent permitted by applicable law, the operator disclaims implied warranties relating to fitness, uninterrupted operation and availability. Nothing in these terms limits rights or remedies that cannot lawfully be excluded.</p><h3>Copyright and privacy</h3><p>Read the <a href=\"/copyright\">copyright reporting policy</a> and <a href=\"/privacy\">privacy information</a>. Questions and reports can be submitted through the <a href=\"/contact\">contact form</a>.</p><h3>Operator information</h3><p>ClipConvert is currently identified publicly by its product name. Its separate legal operating entity, mailing address, and any jurisdiction-specific mandatory disclosures must be supplied and verified before this page can be treated as final legal terms. No affiliation with other businesses is asserted.</p></article>"
 }

};
function showError(el,message){const node=$(el);node.textContent=message;node.hidden=!message;}
function getId(raw){
  const text=clean(raw);
  if(/^[\w-]{11}$/.test(text))return "youtube:"+text;
  try{
    const u=new URL(text);
    if(!["http:","https:"].includes(u.protocol)||u.username||u.password||u.port)return "";
    const host=u.hostname.toLowerCase().replace(/\.$/,"");
    const parts=u.pathname.split("/").filter(Boolean);
    if(["youtube.com","www.youtube.com","m.youtube.com","music.youtube.com","youtube-nocookie.com","www.youtube-nocookie.com","youtu.be","www.youtu.be"].includes(host)){
      let id="";
      if(host==="youtu.be"||host==="www.youtu.be")id=parts.length===1?parts[0]:"";
      else if(parts.length===2&&["shorts","embed","live","v"].includes(parts[0]))id=parts[1];
      else if(["/watch","/watch/"].includes(u.pathname))id=u.searchParams.get("v")||"";
      return /^[\w-]{11}$/.test(id)?"youtube:"+id:"";
    }
    if(!["facebook.com","www.facebook.com","m.facebook.com","web.facebook.com","fb.watch","www.fb.watch"].includes(host))return "";
    if(host==="fb.watch"||host==="www.fb.watch")
      return parts.length===1&&/^[A-Za-z0-9_-]{4,100}$/.test(parts[0])?"facebook:short:"+parts[0]:"";
    let id="";
    if(parts.length===2&&["reel","videos"].includes(parts[0]))id=parts[1];
    else if(parts.length===3&&parts[1]==="videos")id=parts[2];
    else if(["/watch","/watch/","/watch.php","/video.php"].includes(u.pathname))id=u.searchParams.get("v")||"";
    return /^\d{1,30}$/.test(id)?"facebook:"+id:"";
  }catch{return "";}
}
let format="mp3",pollTimer=null,batchTimer=null,sourceType="youtube";
let jobPollErrors=0,batchPollErrors=0;
const APP_BASE=document.documentElement.dataset.basePath||"";
function enteredBatchLinks(){
  return $("batchUrls").value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
}
function updateBatchCount(){
  const entries=enteredBatchLinks();
  const unique=new Set(entries.map(getId).filter(Boolean));
  $("batchCount").textContent=unique.size+" / 100 unique video links"+
    (entries.length!==unique.size?" ("+entries.length+" lines)":"");
}
function setSource(value){
  sourceType=value;
  $("urlSourceArea").hidden=value!=="youtube";
  $("batchSourceArea").hidden=value!=="batch";
  $("uploadSourceArea").hidden=value!=="file";
  $("youtubeHint").hidden=value!=="youtube";
  $("convertButton").querySelector("span").textContent=value==="batch"?"Convert all videos":"Convert now";
  for(const [which,id] of [["youtube","youtubeSourceButton"],["batch","batchSourceButton"],["file","fileSourceButton"]]){
    const active=value===which;
    $(id).classList.toggle("active",active);
    $(id).setAttribute("aria-pressed",String(active));
  }
  showError("formError","");
}
function setFormat(which){
  format=which;
  document.querySelectorAll(".format-option").forEach(b=>{
    const active=b.dataset.format===which;
    b.classList.toggle("selected",active);b.setAttribute("aria-pressed",String(active));
  });
  const choices=which==="mp3"
    ? [[0,"★ Best available (Auto)"],[320,"320 kbps"],[192,"192 kbps"],[128,"128 kbps"]]
    : [[0,"★ Best available (Auto)"],[2160,"2160p / 4K"],[1440,"1440p / 2K"],[1080,"1080p Full HD"],[720,"720p HD"],[360,"360p"]];
  $("quality").innerHTML=choices.map(q=>'<option value="'+q[0]+'">'+q[1]+"</option>").join("");
  $("quality").value="0";
}
async function jsonOrError(res){
  let json={};try{json=await res.json();}catch{}
  if(!res.ok){
    const reason=json.detail;
    const error=new Error(typeof reason==="string"?reason:"Request failed ("+res.status+").");
    error.status=res.status;
    throw error;
  }
  return json;
}

let manualSaveBusy=false,manualSavePending=null,manualSaveAbort=null,manualSaveLast=null;
function downloadName(title,extension){
  const name=String(title||"Video").replace(/[<>:"/\\|?*\u0000-\u001f]/g,"_").replace(/\s+/g," ").trim().replace(/[. ]+$/,"").slice(0,110)||"Video";
  return name+"."+extension;
}
function manualSaveMessage(message){
  $("manualSavePanel").hidden=false;
  $("manualSaveStatus").textContent=message;
}
function manualDownloadUrl(href){
  const url=new URL(href,location.origin);
  if(url.origin!==location.origin)throw new Error("This download is not from ClipConvert.");
  const path=APP_BASE && url.pathname.startsWith(APP_BASE+"/")
    ?url.pathname.slice(APP_BASE.length):url.pathname;
  if(!/^\/api\/(?:download\/[a-f0-9]{32}(?:\/folder)?|batches\/[a-f0-9]{32}\/download)$/.test(path))
    throw new Error("This download link is unavailable. Refresh the conversion and try again.");
  return {url:url.pathname+url.search,local:path+url.search};
}
async function confirmManualSave(){
  if(!manualSavePending)return;
  const receipt=manualSavePending;
  $("manualSaveConfirm").disabled=true;$("manualSaveCleanup").disabled=true;
  $("manualSaveDismiss").disabled=true;
  try{
    const payload={token:receipt.token};
    if(Number.isFinite(receipt.bytes))payload.bytes=receipt.bytes;
    await jsonOrError(await fetch("/api/downloads/confirm",{method:"POST",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}));
    manualSavePending=null;
    $("manualSaveConfirm").hidden=true;$("manualSaveCleanup").hidden=true;
    $("manualSaveDismiss").hidden=true;
    $("manualSaveNative").hidden=true;
    $("manualSaveTitle").textContent="Saved to your computer";
    manualSaveMessage("Your file is saved. The downloaded video was removed from the online workspace.");
    refreshHistory();
    if(receipt.batchId && receipt.batchId===activeBatchId)pollBatch(receipt.batchId);
    else if(receipt.jobId && receipt.jobId===activeJobId)poll(receipt.jobId);
  }catch(error){
    manualSaveMessage(receipt.saved
      ?"Your file is saved. The online copy could not be removed yet. Choose Finish removing the online copy to try again."
      :error.message||"The download has not finished. Wait until the file is saved, then confirm again.");
    $("manualSaveCleanup").hidden=!receipt.saved;
    $("manualSaveConfirm").hidden=Boolean(receipt.saved);
    $("manualSaveDismiss").hidden=Boolean(receipt.saved);
  }finally{
    $("manualSaveConfirm").disabled=false;$("manualSaveCleanup").disabled=false;
    $("manualSaveDismiss").disabled=false;
  }
}
function dismissPendingManualSave(){
  if(manualSaveBusy || !manualSavePending || manualSavePending.saved || $("manualSaveDismiss").disabled)return;
  // A native download can be blocked or cancelled. Forgetting its receipt
  // must never acknowledge a save or delete its server media.
  manualSavePending=null;manualSaveLast=null;
  $("manualSaveConfirm").hidden=true;$("manualSaveCleanup").hidden=true;
  $("manualSaveNative").hidden=true;$("manualSaveDismiss").hidden=true;
  $("manualSaveTitle").textContent="File kept available";
  manualSaveMessage("Your video remains available to download. You can try again or choose another file.");
}
async function saveManualDownload(link,native=false){
  if(manualSaveBusy){manualSaveMessage("A download is already in progress. Let it finish first.");return;}
  if(manualSavePending){manualSaveMessage("Please finish confirming the previous saved file before starting another download.");return;}
  let target;
  try{target=manualDownloadUrl(link.href);}catch(error){manualSaveMessage(error.message);return;}
  const name=link.dataset.downloadName||"ClipConvert.zip";
  manualSaveLast={href:link.href,dataset:{...link.dataset,downloadName:name}};
  manualSaveBusy=true;
  $("manualSaveTitle").textContent="Save "+name;
  $("manualSaveConfirm").hidden=true;$("manualSaveCleanup").hidden=true;
  $("manualSaveDismiss").hidden=true;
  $("manualSaveNative").hidden=true;
  let writer=null,reader=null,saved=false;
  const context={jobId:(target.local.match(/^\/api\/download\/([a-f0-9]{32})/)||[])[1]||null,
    batchId:link.dataset.batchId||(target.local.match(/^\/api\/batches\/([a-f0-9]{32})/)||[])[1]||null};
  try{
    if(native || typeof window.showSaveFilePicker!=="function"){
      manualSaveMessage("Preparing your browser download…");
      const prepared=await jsonOrError(await fetch("/api/downloads/prepare",{method:"POST",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({url:target.local})}));
      manualSavePending={token:prepared.token,saved:false,...context};
      const anchor=document.createElement("a");
      anchor.href=prepared.download_url;anchor.download=name;
      document.body.appendChild(anchor);anchor.click();anchor.remove();
      manualSaveMessage("Check your browser's Downloads list. Once the file is saved, confirm below to remove its online copy. A blocked or canceled download stays available.");
      $("manualSaveConfirm").hidden=false;
      $("manualSaveDismiss").hidden=false;
      $("manualSaveNative").textContent="Try the browser download again";
      $("manualSaveNative").hidden=false;
      return;
    }
    // Request the picker before awaiting a network call so the user's click
    // remains the gesture authorizing the save dialog.
    const handle=await window.showSaveFilePicker({suggestedName:name});
    manualSaveAbort=new AbortController();
    $("manualSaveCancel").hidden=false;
    manualSaveMessage("Saving to your computer…");
    const response=await fetch(target.url,{signal:manualSaveAbort.signal,cache:"no-store"});
    if(!response.ok)await jsonOrError(response);
    const token=response.headers.get("X-ClipConvert-Receipt");
    if(!token || !response.body)throw new Error("The server could not prepare a confirmed download. Refresh and try again.");
    writer=await handle.createWritable();
    reader=response.body.getReader();
    let bytes=0,lastUpdate=0;
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      await writer.write(value);bytes+=value.byteLength;
      if(Date.now()-lastUpdate>500){
        manualSaveMessage("Saving to your computer… "+(bytes/1048576).toFixed(1)+" MB");
        lastUpdate=Date.now();
      }
    }
    const expected=Number(response.headers.get("Content-Length")||0);
    if(expected && bytes!==expected)throw new Error("The download was interrupted before the complete file arrived.");
    await writer.close();writer=null;saved=true;
    manualSavePending={token,bytes,saved:true,...context};
    $("manualSaveCancel").hidden=true;
    manualSaveMessage("File saved. Removing the online copy…");
    await confirmManualSave();
  }catch(error){
    if(writer)try{await writer.abort();}catch{}
    if(reader)try{await reader.cancel();}catch{}
    manualSaveMessage(error.name==="AbortError"
      ?"Save canceled. Your video is still available to download."
      :(error.message||"The file could not be saved.")+" Your video is still available. Try again or use standard browser download.");
    $("manualSaveNative").hidden=saved;
  }finally{
    if(!saved && manualSaveAbort)manualSaveAbort.abort();
    manualSaveAbort=null;manualSaveBusy=false;$("manualSaveCancel").hidden=true;
  }
}

const HISTORY_KEY="clipconvert-recent-v1";
let activeJobId=null,activeBatchId=null;
function historyEntries(){
  try{
    const parsed=JSON.parse(localStorage.getItem(HISTORY_KEY)||"[]");
    return Array.isArray(parsed)?parsed.slice(0,35):[];
  }catch{return [];}
}
function rememberConversion(type,id){
  if(!id)return;
  const old=historyEntries().filter(x=>!(x.type===type&&x.id===id));
  old.unshift({type,id,time:Date.now()});
  try{localStorage.setItem(HISTORY_KEY,JSON.stringify(old.slice(0,35)));}catch{}
  refreshHistory();
}
async function openSavedConversion(type,id){
  if(pollTimer)clearTimeout(pollTimer);
  if(batchTimer)clearTimeout(batchTimer);
  $("convertForm").hidden=true;
  if(type==="batch"){
    $("jobPanel").hidden=true;$("batchPanel").hidden=false;
    activateBatchContext(id);pollBatch(id);
  }else{
    suspendAutoSaveForNavigation();
    $("batchPanel").hidden=true;$("jobPanel").hidden=false;
    activeJobId=id;poll(id);
  }
  $("converter").scrollIntoView({behavior:"smooth",block:"center"});
}
async function refreshHistory(){
  const entries=historyEntries();
  $("historySection").hidden=!entries.length;
  if(!entries.length)return;
  const results=await Promise.all(entries.map(async entry=>{
    const path=entry.type==="batch"?"/api/batches/":"/api/jobs/";
    try{
      const r=await fetch(path+encodeURIComponent(entry.id),{cache:"no-store"});
      if(r.status===404)return {...entry,expired:true};
      if(!r.ok)return {...entry,problem:true};
      return {...entry,data:await r.json()};
    }catch{return {...entry,problem:true};}
  }));
  const cards=results.map(entry=>{
    const card=document.createElement("article");card.className="history-card";
    const info=document.createElement("div");info.className="history-info";
    const title=document.createElement("strong");
    const sub=document.createElement("span");
    const d=entry.data;
    title.textContent=d?.title||(entry.type==="batch"?"Batch conversion":"Video conversion");
    sub.textContent=entry.expired?"Download expired":entry.problem?"Temporarily unavailable":
      ((entry.type==="batch"?(d.succeeded+" of "+d.total+" ready"):d.state)+
        " · "+(d.actual_quality||d.format?.toUpperCase()||"")) ;
    info.append(title,sub);card.append(info);
    if(d&&!entry.expired){
      const button=document.createElement("button");button.type="button";
      button.textContent=d.state==="ready"||d.state==="complete"||d.state==="partial"?
         "Open downloads":"View progress";
      button.addEventListener("click",()=>openSavedConversion(entry.type,entry.id));
      card.append(button);
    }
    return card;
  });
  $("historyList").replaceChildren(...cards);
}

let autoSaveDirectory=null;
let downloadMode="auto";
const batchDownloadModes=new Map();
let lastBatchData=null;
function updateDownloadModeControls(){
  const automatic=downloadMode==="auto";
  $("modeAuto").classList.toggle("selected",automatic);
  $("modeManual").classList.toggle("selected",!automatic);
  $("modeAuto").setAttribute("aria-pressed",String(automatic));
  $("modeManual").setAttribute("aria-pressed",String(!automatic));
  $("modeAuto").disabled=!autoSaveSupported();
  $("autoSavePanel").hidden=!automatic;
  $("manualDownloadPanel").hidden=automatic;
  $("downloadModeHint").textContent=automatic
    ?(autoSaveDirectory
      ? "Saving this batch to "+autoSaveDirectory.name+" only. Keep this tab open; the browser must finish each video before server cleanup."
      : "Recommended for large batches. Choose a folder once to start saving completed videos from this batch only.")
    :"Manual ZIP mode: download one group at a time. Automatic saving is paused for this batch.";
  updateAutoSaveControls();
}
function changeDownloadMode(nextMode){
  if(nextMode==="auto" && !autoSaveSupported())return;
  if(nextMode===downloadMode)return;
  if(nextMode==="manual"){
    autoSavePaused=true;
    if(autoSaveAbort)autoSaveAbort.abort();
    setAutoSaveStatus("Automatic downloads paused. Completed files remain available.");
  }else{
    autoSavePaused=true; // Changing mode never silently starts file access.
    setAutoSaveStatus(autoSaveDirectory
      ?"Automatic saving paused. Choose Resume auto-save to continue this batch."
      :"Choose a folder to begin saving completed videos automatically.");
  }
  downloadMode=nextMode;
  if(activeBatchId)batchDownloadModes.set(activeBatchId,nextMode);
  updateDownloadModeControls();
  if(lastBatchData)updateBatchPanel(lastBatchData);
}
function activateBatchContext(id){
  if(activeBatchId!==id){
    if(autoSaveAbort)autoSaveAbort.abort();
    autoSavePaused=true; // Do not save an old batch after the user navigates away.
    autoSaveSavedCount=0;
  }
  activeBatchId=id;
  downloadMode=batchDownloadModes.get(id)||(autoSaveSupported()?"auto":"manual");
  lastBatchData=null;
  updateDownloadModeControls();
  if(autoSaveDirectory) setAutoSaveStatus("Batch "+id.slice(0,8)+" selected. Click Resume auto-save to save this batch, or change folders.");
}
function suspendAutoSaveForNavigation(){
  autoSavePaused=true;
  if(autoSaveAbort)autoSaveAbort.abort();
  updateAutoSaveControls();
}

let autoSavePaused=false;
let autoSaveBusy=false;
let autoSaveSavedCount=0;
let autoSaveAbort=null;
const pendingAutoReceipts=new Map();
function autoSaveSupported(){
  return window.isSecureContext && typeof window.showDirectoryPicker==="function" &&
         Boolean(window.ReadableStream);
}
function setAutoSaveStatus(message){
  $("autoSaveStatus").textContent=message;
}
function updateAutoSaveControls(){
  $("autoSaveChoose").textContent=autoSaveDirectory?"Change download folder":"Choose folder and start automatic downloads";
  $("autoSavePause").hidden=!autoSaveDirectory;
  $("autoSavePause").textContent=autoSavePaused?"Resume automatic downloads":"Pause automatic downloads";
  $("autoSaveInfo").textContent=autoSaveDirectory
    ?"Saving to the selected folder while this tab stays open. Files are removed from ClipConvert only after the browser finishes saving them."
    :"Choose a folder once to save videos from this batch only. Railway copies are deleted after a completed and confirmed transfer.";
}
async function chooseAutoSaveDirectory(){
  if(!autoSaveSupported()){
    setAutoSaveStatus("Automatic folder saving requires desktop Chrome or Edge. Manual downloads are still available.");
    return;
  }
  try{
    // Browser permission must be requested directly from the user's click.
    const chosen=await window.showDirectoryPicker({mode:"readwrite"});
    autoSaveDirectory=chosen;
    if(activeBatchId)batchDownloadModes.set(activeBatchId,"auto");
    downloadMode="auto";
    autoSavePaused=false;
    autoSaveSavedCount=0;
    updateDownloadModeControls();
    setAutoSaveStatus("Folder selected: "+chosen.name+". Saving videos from batch "+activeBatchId?.slice(0,8)+" only…");
    void autoSavePump();
  }catch(error){
    if(error.name!=="AbortError")
      setAutoSaveStatus("Folder permission was not granted. Nothing was deleted from ClipConvert.");
  }
}
function autoSaveFolderUnavailable(error){
  return Boolean(error && ["NotFoundError","NotAllowedError","SecurityError"].includes(error.name));
}
function recoverMissingAutoSaveFolder(error){
  autoSavePaused=true;
  autoSaveDirectory=null;
  if(autoSaveAbort){try{autoSaveAbort.abort()}catch{}}
  updateAutoSaveControls();
  setAutoSaveStatus("The selected download folder was moved, removed, or browser permission expired. Select a folder again using the button above. Your completed videos remain on ClipConvert until a successful download. Standard ZIP downloads still work.");
}
function safeAutoSaveName(name){
  let cleaned=String(name||"Video")
    .replace(/[<>:"\\|?*\x00-\x1f]/g,"_").replaceAll("/","_").replace(/\s+/g," ").trim()
    .replace(/[. ]+$/g,"").slice(0,75);
  if(!cleaned || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(cleaned))
    cleaned="Video "+cleaned;
  return cleaned;
}
async function findNextAutoSaveVideo(){
  // Never silently consume ready files from other batches in browser history.
  const bid=activeBatchId;
  if(!bid || autoSavePaused || !autoSaveDirectory || downloadMode!=="auto")return null;
  try{
    const response=await fetch("/api/batches/"+encodeURIComponent(bid),{cache:"no-store"});
    if(!response.ok)return null;
    const batch=await response.json();
    if(activeBatchId!==bid || downloadMode!=="auto" || autoSavePaused)return null;
    const index=batch.items.findIndex(item=>item.state==="ready");
    return index>=0?{bid,index,item:batch.items[index]}:null;
  }catch{return null;}
}
async function confirmAutoSave(bid,jid,token){
  const url="/api/batches/"+encodeURIComponent(bid)+"/autosaved/"+encodeURIComponent(jid);
  for(let attempt=0;attempt<5;attempt++){
    try{
      const response=await fetch(url,{method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({token})});
      const data=await response.json();
      if(response.ok && data.status==="downloaded" && data.deleted)return true;
      // The server may not have finished closing its transfer stream yet.
      if(response.status!==409 && response.status<500)break;
    }catch{}
    await new Promise(resolve=>setTimeout(resolve,350+attempt*450));
  }
  return false;
}
async function saveAutoVideo(target){
  const {bid,index,item}=target;
  if(bid!==activeBatchId || downloadMode!=="auto")return;
  const selectedDirectory=autoSaveDirectory;
  if(!selectedDirectory || autoSavePaused)return;
  const videoName=safeAutoSaveName(item.title);
  const folder=await selectedDirectory.getDirectoryHandle("ClipConvert",{create:true});
  const batchFolder=await folder.getDirectoryHandle("Batch-"+bid.slice(0,8),{create:true});
  const videoFolder=await batchFolder.getDirectoryHandle(
    String(index+1).padStart(2,"0")+" - "+videoName+" - "+item.id.slice(0,6),
    {create:true});
  const fileName=videoName+"."+(item.format==="mp3"?"mp3":"mp4");
  const fileHandle=await videoFolder.getFileHandle(fileName,{create:true});
  const writer=await fileHandle.createWritable();
  const controller=new AbortController();
  autoSaveAbort=controller;
  let complete=false;
  try{
    const url="/api/batches/"+encodeURIComponent(bid)+"/autosave/"+encodeURIComponent(item.id);
    const response=await fetch(url,{signal:controller.signal,cache:"no-store"});
    if(!response.ok||!response.body)throw Error("The completed video could not be streamed.");
    const receipt=response.headers.get("X-ClipConvert-Receipt");
    if(!receipt)throw Error("The server did not issue a safe-download receipt.");
    const expected=Number(response.headers.get("Content-Length")||0);
    const reader=response.body.getReader();
    let bytes=0;
    while(true){
      if(autoSavePaused || activeBatchId!==bid || downloadMode!=="auto")throw Error("Automatic download was paused or batch changed.");
      const part=await reader.read();
      if(part.done)break;
      bytes+=part.value.byteLength;
      await writer.write(part.value);
      setAutoSaveStatus("Saving "+videoName+"… "+(expected?Math.min(99,Math.floor(bytes/expected*100))+"%":Math.round(bytes/1048576)+" MB"));
    }
    if(expected && bytes!==expected)
      throw Error("The video transfer was incomplete. The server copy was retained.");
    await writer.close();
    complete=true;
    pendingAutoReceipts.set(item.id,{bid,jid:item.id,token:receipt});
    const acknowledged=await confirmAutoSave(bid,item.id,receipt);
    if(!acknowledged)
      throw Error("Saved locally, but server cleanup has not been confirmed. ClipConvert is keeping its copy.");
    pendingAutoReceipts.delete(item.id);
    autoSaveSavedCount++;
    setAutoSaveStatus(autoSaveSavedCount+" saved from batch "+bid.slice(0,8)+" to "+selectedDirectory.name+
      ". Server copies released; processing may resume.");
  }finally{
    if(!complete){
      try{await writer.abort()}catch{}
    }
    if(autoSaveAbort===controller)autoSaveAbort=null;
  }
}
async function autoSavePump(){
  if(!autoSaveDirectory||autoSavePaused||autoSaveBusy||downloadMode!=="auto"||!activeBatchId)return;
  const intendedBatch=activeBatchId;
  autoSaveBusy=true;
  try{
    for(const [id,receipt] of pendingAutoReceipts){
      if(!await confirmAutoSave(receipt.bid,receipt.jid,receipt.token)){
        setAutoSaveStatus("A video was saved locally, but server cleanup needs retry. The server copy remains available.");
        return;
      }
      pendingAutoReceipts.delete(id);
      autoSaveSavedCount++;
    }
    for(let count=0;count<100 && autoSaveDirectory && !autoSavePaused &&
        downloadMode==="auto" && activeBatchId===intendedBatch;count++){
      const target=await findNextAutoSaveVideo();
      if(!target){
        setAutoSaveStatus(autoSaveSavedCount+" saved from batch "+intendedBatch.slice(0,8)+". Waiting for more completed videos. Keep this tab open.");
        break;
      }
      try{
        if(navigator.locks&&navigator.locks.request){
          const acquired=await navigator.locks.request("clipconvert-save-"+target.item.id,
            {ifAvailable:true},async lock=>{
              if(!lock)return false;
              await saveAutoVideo(target);
              return true;
            });
          if(!acquired)break;
        }else{
          await saveAutoVideo(target);
        }
      }catch(error){
        if(autoSavePaused){
          setAutoSaveStatus("Automatic saving paused. Partial transfers are not confirmed or deleted.");
        }else if(autoSaveFolderUnavailable(error)){
          recoverMissingAutoSaveFolder(error);
        }else{
          autoSavePaused=true;
          setAutoSaveStatus((error.message||"Download could not be completed")+
            " Choose Resume auto-save to retry or use the standard ZIP button above. Server files were kept unless a download was confirmed.");
          updateAutoSaveControls();
        }
        break;
      }
    }
    refreshHistory();
  }finally{
    autoSaveBusy=false;
    if(lastBatchData)updateBatchPanel(lastBatchData);
  }
}

let priorRecovery={current:null,checked:0,found:null,checking:false};
function showPriorRecovery(id){
  const link=$("batchOlderDownload"),open=$("batchOlderOpen");
  const prior=priorRecovery.current===id?priorRecovery.found:null;
  link.hidden=!prior || downloadMode!=="manual";
  open.hidden=!prior;
  if(!prior)return;
  link.href=prior.url+"?max_total_mb=1500";
  link.textContent="↓ Download completed videos from earlier batch ("+prior.available+" ready)";
  open.dataset.batchId=prior.id;
  open.textContent="View earlier batch";
}
function findPriorRecovery(id){
  if(priorRecovery.current!==id)
    priorRecovery={current:id,checked:0,found:null,checking:false};
  showPriorRecovery(id);
  if(priorRecovery.checking || Date.now()-priorRecovery.checked<20000)return;
  priorRecovery.checked=Date.now();
  priorRecovery.checking=true;
  const candidates=historyEntries().filter(entry=>entry.type==="batch"&&entry.id!==id).slice(0,20);
  (async()=>{
    let found=null;
    for(const entry of candidates){
      if(activeBatchId!==id)break;
      try{
        const response=await fetch("/api/batches/"+encodeURIComponent(entry.id),{cache:"no-store"});
        if(!response.ok)continue;
        const status=await response.json();
        const url=String(status.download_url||"");
        if(Number(status.available)>0 && /^\/api\/batches\/[a-f0-9]{32}\/download$/.test(url)){
          found={id:entry.id,url,available:Number(status.available)};
          break;
        }
      }catch{}
    }
    if(priorRecovery.current===id){
      priorRecovery.found=found;
      priorRecovery.checking=false;
      if(activeBatchId===id)showPriorRecovery(id);
    }
  })();
}
async function stopSingle(){
  if(!activeJobId)return;
  $("jobStop").disabled=true;
  try{
    const data=await jsonOrError(await fetch("/api/jobs/"+encodeURIComponent(activeJobId)+"/stop",{method:"POST"}));
    updateProgress(data);
    if(["queued","working"].includes(data.state))poll(activeJobId);
  }catch(err){
    showError("jobError",err.message);
    $("jobStop").disabled=false;
  }
}
async function stopBatch(){
  if(!activeBatchId)return;
  $("batchStop").disabled=true;
  try{
    const data=await jsonOrError(await fetch("/api/batches/"+encodeURIComponent(activeBatchId)+"/stop",{method:"POST"}));
    updateBatchPanel(data);
    if(data.state==="stopping")pollBatch(activeBatchId);
  }catch(err){
    showError("batchError",err.message);
    $("batchStop").disabled=false;
  }
}
async function retrySingle(){
  if(!activeJobId)return;
  $("retryVideoButton").disabled=true;
  try{
    const data=await jsonOrError(await fetch("/api/jobs/"+encodeURIComponent(activeJobId)+"/retry",
      {method:"POST"}));
    $("retryVideoButton").hidden=true;showError("jobError","");
    updateProgress(data);poll(activeJobId);
  }catch(err){showError("jobError",err.message)}
  finally{$("retryVideoButton").disabled=false;}
}
async function retryBatch(){
  if(!activeBatchId)return;
  $("batchRetry").disabled=true;
  try{
    const action=$("batchRetry").dataset.action==="resume"?"resume":"retry";
    const data=await jsonOrError(await fetch("/api/batches/"+encodeURIComponent(activeBatchId)+"/"+action,
      {method:"POST"}));
    $("batchRetry").hidden=true;showError("batchError","");
    updateBatchPanel(data);pollBatch(activeBatchId);
  }catch(err){showError("batchError",err.message);}
  finally{$("batchRetry").disabled=false;}
}

function updateProgress(data){
  // History and retry reuse this panel. Only a completed job may expose
  // download controls; otherwise a previous job's link can remain visible.
  const ready=data.state==="ready";
  $("downloadButton").hidden=!ready;
  $("folderDownload").hidden=!ready;
  $("folderHelp").hidden=!ready;
  $("uploadFallbackButton").hidden=data.state!=="error";
  if(!ready){
    $("downloadButton").removeAttribute("href");
    $("folderDownload").removeAttribute("href");
  }
  if(data.state!=="error")showError("jobError","");
  $("jobTitle").textContent=data.title||"Preparing your video…";
  $("jobStatus").textContent=data.state==="queued" && data.queue_position
    ? "Waiting in queue · position "+data.queue_position
    : (data.message||"Working on it…");
  $("retryVideoButton").hidden=!data.retry_url;
  $("retryVideoButton").textContent=data.state==="downloaded"
    ?"↻ Convert again":"↻ Retry this video";
  $("jobStop").hidden=!["queued","working"].includes(data.state);
  $("jobStop").disabled=Boolean(data.cancel_requested);
  $("jobStop").textContent=data.cancel_requested?"Stopping…":"■ Stop conversion";
  const displayedQuality=data.actual_quality ||
    (Number(data.quality)===0?"Best available (Auto)":
      String(data.quality)+(data.format==="mp3"?" kbps":"p"));
  $("jobDetail").textContent=(data.format||format).toUpperCase()+" · "+displayedQuality+
    (data.duration?" · "+Math.ceil(data.duration/60)+" min":"")+
    (data.state==="ready" && data.format==="mp4" && data.audio_codec==="aac"
      ?" · AAC audio verified":"");
  if(data.thumbnail){$("jobThumbnail").src=data.thumbnail;$("jobThumbnail").hidden=false;}
  else $("jobThumbnail").hidden=true;
  const pct=Number(data.progress||0);
  $("jobPercent").textContent=pct+"%";$("progressFill").style.width=pct+"%";$("progressTrack").setAttribute("aria-valuenow",String(pct));
  if(data.state==="ready"){
    $("jobPercent").textContent="100%";
    $("downloadButton").href=data.folder_url || data.download_url;
    $("downloadButton").dataset.downloadName=downloadName(data.title,"zip");
    $("downloadButton").textContent="↓ Download "+data.format.toUpperCase()+" folder (.zip)";
    $("downloadButton").hidden=false;
    $("folderDownload").href=data.download_url;
    $("folderDownload").dataset.downloadName=downloadName(data.title,data.format);
    $("folderDownload").hidden=!data.download_url;
    $("folderDownload").textContent="↓ Download "+data.format.toUpperCase()+" file only (fastest)";
    $("jobStatus").textContent="Your file is ready!";
    $("folderHelp").textContent="Choose where to save your file. Its online copy is removed after a successful save. Interrupted downloads can be retried.";
  }
  if(data.state==="cancelled"){
    $("jobStatus").textContent="Stopped — no more processing";
    $("downloadButton").hidden=true;
    $("folderDownload").hidden=true;
    $("uploadFallbackButton").hidden=true;
  }
  if(data.state==="error"){
    showError("jobError",data.error||"Conversion failed.");
    $("jobStatus").textContent="Unable to convert";
    const errorText=String(data.error||"").toLowerCase();
    $("jobTitle").textContent=errorText.includes("facebook")
      ?"Facebook could not provide this video"
      :errorText.includes("sign-in verification")
        ?"YouTube access is restricted"
        :"This conversion could not be completed";
    $("uploadFallbackButton").hidden=false;
  }
}
async function poll(id){
  try{
    const data=await jsonOrError(await fetch("/api/jobs/"+encodeURIComponent(id),{cache:"no-store"}));
    jobPollErrors=0;
    if(data.state!=="error")showError("jobError","");
    updateProgress(data);
    if(data.state==="queued"||data.state==="working")pollTimer=setTimeout(()=>poll(id),1400);
  }catch(e){
    if(e.status===404){
      showError("jobError","This conversion has expired. Please start another.");
      $("jobStatus").textContent="Download expired";
      return;
    }
    jobPollErrors++;
    if(jobPollErrors<=20){
      $("jobStatus").textContent="Reconnecting to the converter…";
      showError("jobError","A brief connection interruption occurred. Your saved conversion will resume when the server is reachable.");
      pollTimer=setTimeout(()=>poll(id),Math.min(12000,2000+jobPollErrors*750));
    }else{
      showError("jobError","The server is unavailable. Your conversion was saved; refresh this page to check again.");
    }
  }
}

function makeBatchRow(item,index){
  const row=document.createElement("article");
  row.className="batch-result";
  const thumb=document.createElement("img");
  thumb.className="batch-thumb";
  thumb.alt="";
  thumb.loading="lazy";
  if(item.thumbnail)thumb.src=item.thumbnail;
  row.appendChild(thumb);
  const info=document.createElement("div");
  info.className="batch-result-info";
  const title=document.createElement("strong");
  title.textContent=(index+1)+". "+(item.title||"Video");
  info.appendChild(title);
  const description=document.createElement("span");
  description.textContent=item.state==="cancelled"?"Stopped · not converted"
    :item.state==="downloaded"?"Downloaded · server copy deleted"
    :item.state==="ready"
    ?"Ready · "+(item.actual_quality||"Best available")+(item.audio_codec==="aac"?" · AAC audio verified":"")
    :item.state==="paused"?"Paused — waiting for server storage to be freed"
    :item.state==="error"?"Failed · "+(item.error||"Unknown error")
    :item.state==="working"?(item.message||"Converting")+" · "+(item.progress||0)+"%"
    :"Queued — waiting for an available conversion slot";
  description.className=item.state==="error"?"batch-result-error":"";
  info.appendChild(description);
  row.appendChild(info);
  if(downloadMode==="manual" && item.state==="ready" && item.download_url){
    const link=document.createElement("a");
    link.href=item.folder_url||item.download_url;
    link.download="";
    link.dataset.downloadName=downloadName(item.title,"zip");
    link.dataset.batchId=activeBatchId||"";
    link.addEventListener("click",event=>{event.preventDefault();void saveManualDownload(link);});
    link.textContent="↓ Folder";
    link.className="batch-item-download";
    link.setAttribute("aria-label","Download folder for "+(item.title||"video "+(index+1)));
    row.appendChild(link);
  }
  return row;
}
function updateBatchPanel(data){
  if(activeBatchId && data.id!==activeBatchId)return;
  lastBatchData=data;
  $("batchIdentity").textContent="Current batch: "+data.id.slice(0,8)+" · "+data.total+
    " videos · "+data.format.toUpperCase();
  updateDownloadModeControls();
  const terminal=["complete","partial","failed","stopped"].includes(data.state);
  const paused=data.state==="paused";
  const items=Array.isArray(data.items)?data.items:[];
  const progress=items.reduce((sum,item)=>sum+(
    ["ready","downloaded","error","cancelled"].includes(item.state)?100:Math.max(0,Number(item.progress)||0)),0);
  const pct=data.total?Math.min(100,Math.round(progress/data.total)):0;
  $("batchProgressFill").style.width=pct+"%";
  $("batchProgressTrack").setAttribute("aria-valuenow",String(pct));
  const hadStorageFailures=/storage (is )?full|storage full/i.test(data.message||"") ||
    items.some(item=>item.state==="error"&&/storage (is )?full|not enough storage/i.test(item.error||""));
  const storageBlocked=Number(data.storage_free_mb??99999)<Number(data.workspace_required_mb??1200);
  $("batchStatus").textContent=paused
    ? "Storage almost full — batch paused safely"
    : data.state==="stopped"
    ? "Batch stopped — completed videos are safe"
    : data.state==="stopping"
      ? "Stopping unfinished videos…"
    : storageBlocked
    ? "Storage full — "+(data.available??data.succeeded)+" videos available for download"
    : terminal
      ? (data.failed?"Batch finished — "+data.failed+" failed":"All videos are ready!")
      : "Converting "+data.total+" videos…";
  $("batchSummary").textContent=data.processed+" of "+data.total+" completed · "+
    (data.available??data.succeeded)+" ready · "+(data.succeeded-(data.available??data.succeeded))+" downloaded · "+data.failed+" failed · "+(data.paused||0)+" paused · "+(data.cancelled||0)+" stopped";
  $("batchRows").replaceChildren(...items.map(makeBatchRow));
  const readyCount=Number(data.available??data.succeeded)||0;
  if(paused && readyCount===0 && storageBlocked)findPriorRecovery(data.id);
  else{
    $("batchOlderDownload").hidden=true;
    $("batchOlderOpen").hidden=true;
  }
  // Keep the original one-click ZIP flow as the primary download method.
  // Group large batches into ~1.5 GB chunks so no huge archive is buffered.
  $("batchDownload").href=data.download_url
    ?data.download_url+"?max_total_mb=1500":"#";
  $("batchDownload").dataset.downloadName="ClipConvert-"+data.id.slice(0,8)+".zip";
  $("batchDownload").dataset.batchId=data.id;
  $("batchDownload").hidden=!data.download_url || downloadMode!=="manual";
  $("batchDownload").setAttribute("aria-disabled",String(autoSaveBusy));
  $("batchDownload").style.opacity=autoSaveBusy?".48":"1";
  $("batchDownload").textContent=storageBlocked
    ?"↓ Download next group now (ZIP, frees space)"
    :"↓ Download "+readyCount+" ready video"+(readyCount===1?"":"s")+" (ZIP, one click)";
  $("batchReset").hidden=!terminal;
  $("batchStop").hidden=!(data.state==="working"||data.state==="stopping"||paused);
  $("batchStop").disabled=data.state==="stopping";
  $("batchStop").textContent=data.state==="stopping"?"Stopping…":"■ Stop conversions (keep completed videos)";
  const resumeMode=paused || ((data.state==="partial"||data.state==="failed")&&hadStorageFailures);
  const retryableFailures=Number(data.retryable_failed ??
    items.filter(item=>item.state==="error" && item.retryable!==false).length);
  $("batchRetry").dataset.action=resumeMode?"resume":"retry";
  $("batchRetry").hidden=!resumeMode && !(terminal && retryableFailures>0);
  $("batchRetry").textContent=resumeMode?"↻ Resume remaining videos":"↻ Retry only failed videos";
  $("batchRetry").disabled=paused && storageBlocked;
  if(paused && storageBlocked)
    $("batchRetry").textContent="Resume after storage is freed";
  if(paused && readyCount===0)
    showError("batchError","This batch has no completed videos to save yet. Open the earlier batch from Conversion History if it holds finished videos, and select its download mode. The current batch can resume when storage is free.");
  else if(paused)
    showError("batchError",downloadMode==="auto"
      ?"Storage pause: choose a folder or resume automatic saving for this batch to free space. Keep this tab open."
      :"Storage pause: download a ZIP group above to free space, then resume the remaining conversions.");
  else if(data.state==="stopped")
    showError("batchError","Only unfinished videos were stopped. Download any completed videos above; they will be deleted from the server after transfer.");
  else if(storageBlocked)
    showError("batchError","Storage is low. Download available videos to free server space automatically. Completed transfers are deleted from ClipConvert.");
  else if(hadStorageFailures)
    showError("batchError","Some videos failed when storage was low. Finished downloads are removed from the server automatically; retry failed videos when sufficient space is free.");
  else if(terminal && data.state==="failed")
    showError("batchError","None of the videos could be converted. See individual errors above.");
  else showError("batchError","");
}
async function pollBatch(id){
  if(activeBatchId!==id)return;
  try{
    const data=await jsonOrError(await fetch("/api/batches/"+encodeURIComponent(id),{cache:"no-store"}));
    batchPollErrors=0;
    if(activeBatchId!==id)return;
    updateBatchPanel(data);
    if(data.state==="working"||data.state==="stopping"||data.state==="paused")batchTimer=setTimeout(()=>pollBatch(id),data.state==="paused"?3500:1500);
  }catch(error){
    if(error.status===404){
      showError("batchError","This batch has expired. Start another batch.");
      $("batchReset").hidden=false;
      return;
    }
    batchPollErrors++;
    if(batchPollErrors<=20){
      $("batchStatus").textContent="Checking connection to your saved batch…";
      showError("batchError",error.status>=500
        ?"ClipConvert returned a server error. Retrying the status check; any completed downloads shown above remain available."
        :"Connection interrupted. Retrying the status check without submitting the videos again.");
      batchTimer=setTimeout(()=>pollBatch(id),Math.min(12000,2000+batchPollErrors*750));
    }else{
      showError("batchError","The server is unavailable. Your batch is saved; refresh this page to check its progress.");
      $("batchReset").hidden=false;
    }
  }
}
function resetBatch(){
  suspendAutoSaveForNavigation();
  if(batchTimer)clearTimeout(batchTimer);
  batchPollErrors=0;
  $("batchPanel").hidden=true;
  $("convertForm").hidden=false;
  $("batchUrls").value="";
  $("rightsCheck").checked=false;
  updateBatchCount();
  showError("batchError","");
  setSource("batch");
  window.scrollTo({top:0,behavior:"smooth"});
  $("batchUrls").focus();
}

async function submitConversion(e){
  e.preventDefault();
  showError("formError","");
  if(!$("rightsCheck").checked){
    showError("formError","Please confirm you have permission to download or convert this media.");
    return;
  }
  if(sourceType==="youtube" && !getId(clean($("videoUrl").value))){
    showError("formError","Enter a valid YouTube or Facebook video URL (including Shorts and Reels).");
    return;
  }
  if(sourceType==="batch"){
    const links=enteredBatchLinks();
    const unique=new Set(links.map(getId));
    if(links.length<2||unique.size<2){
      showError("formError","Paste at least two different YouTube or Facebook video links, one per line.");return;
    }
    if(links.length>100 || unique.size>100){
      showError("formError","You can convert up to 100 different video links per batch.");return;
    }
    if(links.some(link=>!getId(link))){
      showError("formError","One or more links are invalid. Use public YouTube videos, Facebook videos, or Reels.");return;
    }
  }
  if(sourceType==="file"){
    const file=$("uploadInput").files[0];
    if(!file){showError("formError","Choose an audio or video file to upload.");return;}
    if(file.size>100*1024*1024){
      showError("formError","This basic converter accepts files up to 100 MB. For larger videos, use the Shorts Factory upload link.");
      return;
    }
  }
  $("convertButton").disabled=true;
  $("convertButton").querySelector("span").textContent=sourceType==="file"?"Uploading…":"Starting…";
  try{
    let response;
    if(sourceType==="batch"){
      response=await fetch("/api/batches",{method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({links:enteredBatchLinks(),format,
          quality:Number($("quality").value),rights_confirmed:true})});
      const data=await jsonOrError(response);
      activateBatchContext(data.id);
      rememberConversion("batch",data.id);
      $("convertForm").hidden=true;
      $("jobPanel").hidden=true;
      $("batchPanel").hidden=false;
      updateBatchPanel(data);
      pollBatch(data.id);
      return;
    }
    if(sourceType==="file"){
      const payload=new FormData();
      payload.append("file",$("uploadInput").files[0]);
      payload.append("format",format);
      payload.append("quality",$("quality").value);
      payload.append("rights_confirmed","true");
      response=await fetch("/api/upload",{method:"POST",body:payload});
    }else{
      response=await fetch("/api/jobs",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({url:clean($("videoUrl").value),format,
          quality:Number($("quality").value),rights_confirmed:true})});
    }
    const data=await jsonOrError(response);
    suspendAutoSaveForNavigation();
    activeJobId=data.id;
    rememberConversion("job",data.id);
    $("convertForm").hidden=true;
    $("jobPanel").hidden=false;
    $("downloadButton").hidden=true;
    $("folderDownload").hidden=true;
    $("uploadFallbackButton").hidden=true;
    showError("jobError","");
    updateProgress(data);
    poll(data.id);
  }catch(err){showError("formError",err.message);}
  finally{
    $("convertButton").disabled=false;
    $("convertButton").querySelector("span").textContent=sourceType==="batch"?"Convert all videos":"Convert now";
  }
}
function resetConverter(){
  suspendAutoSaveForNavigation();
  if(pollTimer)clearTimeout(pollTimer);
  jobPollErrors=0;
  $("convertForm").hidden=false;$("jobPanel").hidden=true;
  $("videoUrl").value="";$("uploadInput").value="";$("uploadFileName").textContent="Choose a file from your device";$("rightsCheck").checked=false;
  showError("formError","");window.scrollTo({top:0,behavior:"smooth"});$("videoUrl").focus();
}
function bookmarklet(fmt){
  const destination=window.location.origin+"/?format="+fmt+"&url=";
  return "javascript:(function(){location.href="+JSON.stringify(destination)+"+encodeURIComponent(location.href)})()";
}
function activatePage(path){
  const page=routes[path];if(!page)return;
  $("homepage").hidden=true;$("secondaryPage").hidden=false;
  $("secondaryEyebrow").textContent=page.eyebrow;$("secondaryTitle").textContent=page.title;
  $("secondarySubtitle").textContent=page.subtitle;$("secondaryContent").innerHTML=page.html;
  document.title=page.title+" — ClipConvert";
  if(path==="/bookmarklet"){
    $("mp3Bookmarklet").href=bookmarklet("mp3");
    $("mp4Bookmarklet").href=bookmarklet("mp4");
    $("bookmarkletCode").value=bookmarklet("mp3");
    $("mp3Bookmarklet").addEventListener("click",e=>{if(!e.isTrusted)e.preventDefault();});
    $("copyBookmarklet").addEventListener("click",async()=>{
      try{await navigator.clipboard.writeText($("bookmarkletCode").value);$("copyBookmarklet").textContent="Copied!";}
      catch{$("bookmarkletCode").select();}
    });
    $("mp4Bookmarklet").addEventListener("mouseenter",()=>$("bookmarkletCode").value=bookmarklet("mp4"));
    $("mp3Bookmarklet").addEventListener("mouseenter",()=>$("bookmarkletCode").value=bookmarklet("mp3"));
  }
  if(path==="/thumbnail")$("thumbForm").addEventListener("submit",e=>{
    e.preventDefault();
    const id=getId($("thumbUrl").value);
    if(!id){showError("thumbError","Enter a valid YouTube video URL.");$("thumbResult").hidden=true;return;}
    showError("thumbError","");
    $("thumbImage").src="https://i.ytimg.com/vi/"+id+"/hqdefault.jpg";
    $("thumbDownload").href="/api/thumbnail/"+id;
    $("thumbResult").hidden=false;
  });
  if(path==="/copyright")$("copyrightForm").addEventListener("submit",async event=>{
    event.preventDefault();
    const output=$("copyrightResult"),submit=$("copyrightSubmit");
    output.textContent="Saving your report…";
    submit.disabled=true;
    try{
      const payload={
        name:clean($("rightsName").value),email:clean($("rightsEmail").value),
        work:clean($("rightsWork").value),material_url:clean($("rightsUrl").value),
        details:clean($("rightsDetails").value),signature:clean($("rightsSignature").value),
        good_faith:$("rightsGoodFaith").checked,accuracy:$("rightsAccuracy").checked
      };
      const answer=await jsonOrError(await fetch("/api/copyright/report",{
        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}));
      output.textContent="Your report is saved for review. Reference "+answer.reference+". Save this number.";
      $("copyrightForm").reset();
    }catch(error){output.textContent=error.message;}
    finally{submit.disabled=false;}
  });
  if(path==="/contact")$("contactForm").addEventListener("submit",async e=>{
    e.preventDefault();const status=$("contactResult");status.textContent="Sending…";
    try{
      const answer=await jsonOrError(await fetch("/api/contact",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({name:clean($("contactName").value),email:clean($("contactEmail").value),message:clean($("contactMessage").value)})}));
      status.textContent="Message saved successfully. Reference "+(answer.reference||"")+".";
      $("contactForm").reset();
    }catch(err){status.textContent=err.message;}
  });
}
document.addEventListener("DOMContentLoaded",()=>{
  $("copyrightYear").textContent=new Date().getFullYear();
  document.querySelectorAll(".format-option").forEach(b=>b.addEventListener("click",()=>setFormat(b.dataset.format)));
  $("convertForm").addEventListener("submit",submitConversion);
  $("youtubeSourceButton").addEventListener("click",()=>setSource("youtube"));
  $("batchSourceButton").addEventListener("click",()=>setSource("batch"));
  $("batchUrls").addEventListener("input",updateBatchCount);
  for(const id of ["downloadButton","folderDownload"]){
    $(id).addEventListener("click",event=>{
      event.preventDefault();
      void saveManualDownload($(id));
    });
  }
  $("batchDownload").addEventListener("click",e=>{
    e.preventDefault();
    if(downloadMode!=="manual" || autoSaveBusy){
      e.preventDefault();
      setAutoSaveStatus("Finish or pause the current automatic transfer before starting a ZIP download.");
      return;
    }
    void saveManualDownload($("batchDownload"));
  });
  $("batchOlderDownload").addEventListener("click",event=>{
    event.preventDefault();void saveManualDownload($("batchOlderDownload"));
  });
  $("manualSaveConfirm").addEventListener("click",()=>void confirmManualSave());
  $("manualSaveCleanup").addEventListener("click",()=>void confirmManualSave());
  $("manualSaveDismiss").addEventListener("click",dismissPendingManualSave);
  $("manualSaveCancel").addEventListener("click",()=>manualSaveAbort?.abort());
  $("manualSaveNative").addEventListener("click",()=>{
    if(manualSavePending?.saved)return;
    manualSavePending=null;
    if(manualSaveLast)void saveManualDownload(manualSaveLast,true);
  });
  $("batchReset").addEventListener("click",resetBatch);
  $("batchRetry").addEventListener("click",retryBatch);
  $("batchOlderOpen").addEventListener("click",()=>{
    const id=$("batchOlderOpen").dataset.batchId;
    if(id)openSavedConversion("batch",id);
  });
  $("modeAuto").addEventListener("click",()=>changeDownloadMode("auto"));
  $("modeManual").addEventListener("click",()=>changeDownloadMode("manual"));
  $("autoSaveChoose").addEventListener("click",chooseAutoSaveDirectory);
  $("autoSavePause").addEventListener("click",()=>{
    autoSavePaused=!autoSavePaused;
    if(autoSavePaused&&autoSaveAbort)autoSaveAbort.abort();
    updateAutoSaveControls();
    setAutoSaveStatus(autoSavePaused
      ?"Auto-save paused. Incomplete transfers will remain on the server."
      :"Auto-save resumed. Looking for completed videos…");
    if(!autoSavePaused && downloadMode==="auto")void autoSavePump();
  });
  if(!autoSaveSupported()){
    $("autoSaveChoose").disabled=true;
    setAutoSaveStatus("Automatic folder saving requires Chrome or Edge on desktop; use the manual download links here.");
  }
  updateDownloadModeControls();
  window.setInterval(()=>{if(autoSaveDirectory&&!autoSavePaused&&downloadMode==="auto")void autoSavePump()},4000);
  $("batchStop").addEventListener("click",stopBatch);
  $("jobStop").addEventListener("click",stopSingle);
  $("retryVideoButton").addEventListener("click",retrySingle);
  $("historyClear").addEventListener("click",()=>{
    try{localStorage.removeItem(HISTORY_KEY)}catch{}
    $("historySection").hidden=true;$("historyList").replaceChildren();
  });
  refreshHistory();
  $("batchPasteButton").addEventListener("click",async()=>{
    try{
      const text=await navigator.clipboard.readText();
      $("batchUrls").value=[$("batchUrls").value.trim(),text.trim()].filter(Boolean).join("\n");
      updateBatchCount();
      $("batchUrls").focus();
    }catch{showError("formError","Clipboard access is unavailable. Paste multiple links manually.");}
  });
  $("fileSourceButton").addEventListener("click",()=>setSource("file"));
  $("uploadInput").addEventListener("change",()=>{
    const file=$("uploadInput").files[0];
    $("uploadFileName").textContent=file?file.name:"Choose a file from your device";
    showError("formError","");
  });
  $("uploadFallbackButton").addEventListener("click",()=>{
    resetConverter();
    setSource("file");
    $("uploadInput").focus();
  });
  $("resetButton").addEventListener("click",resetConverter);
  $("pasteButton").addEventListener("click",async()=>{
    try{$("videoUrl").value=await navigator.clipboard.readText();$("videoUrl").focus();showError("formError","");}
    catch{showError("formError","Clipboard access is unavailable. Paste the link using Ctrl+V or long-press.");}
  });
  $("mobileMenu").addEventListener("click",()=>{
    const isOpen=document.querySelector(".nav").classList.toggle("open");
    $("mobileMenu").setAttribute("aria-expanded",String(isOpen));
  });
  const path=(APP_BASE?window.location.pathname.slice(APP_BASE.length):window.location.pathname).replace(/\/$/,"")||"/";
  if(path!=="/"){activatePage(path);$("headerAction").href="/#converter";}
  document.querySelectorAll("[data-nav]").forEach(a=>a.classList.toggle("active",a.getAttribute("href")===path));
  const params=new URLSearchParams(location.search);
  if(APP_BASE && params.get("embedded")==="1"){
    document.documentElement.dataset.embedded="true";
    const reportHeight=()=>window.parent.postMessage({type:"clipconvert:resize",height:document.documentElement.scrollHeight},location.origin);
    if(typeof ResizeObserver==="function")new ResizeObserver(reportHeight).observe(document.body);
    reportHeight();
  }
  if(params.get("format")==="mp4")setFormat("mp4");
  if(params.has("url"))$("videoUrl").value=params.get("url");
  const linkedJob=params.get("job");
  if(path==="/" && /^[a-f0-9]{32}$/.test(linkedJob||"")){
    rememberConversion("job",linkedJob);
    void openSavedConversion("job",linkedJob);
  }
});
