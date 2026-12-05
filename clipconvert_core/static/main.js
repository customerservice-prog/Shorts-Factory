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
    ["How long can my video be?","Up to 3 hours (180 minutes) for MP3 or MP4, from a supported link or an uploaded file. Available processing space can limit file size and output quality."],
    ["Why does a conversion sometimes fail?","YouTube may restrict access, the original may be unavailable, the source may exceed size limits, or the server may be temporarily busy. Videos that require sign-in or bypassing restrictions are not supported."],
    ["Where is the file saved?","In your browser's normal downloads folder. On phones, check Files or Downloads."],
    ["How long is the download available?","Completed videos stay available until a successful save is confirmed or you explicitly delete them. Save your files to your computer; the server is temporary processing space, not an archive."],
    ["Can I convert multiple videos at once?","Yes. Select Multiple links, paste 2–500 distinct YouTube or Facebook video URLs (one per line), then choose MP3 or MP4. On desktop Chrome or Edge, choose your external-drive folder before the batch starts; completed files save there individually and their server copies are removed only after confirmed saves. Other browsers support manual ZIP downloads. Playlists are not supported."],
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
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Effective:</strong> November 8, 2026 · <strong>Website:</strong> ClipConvert</p><h3>What this policy covers</h3><p>ClipConvert is a browser-accessible media conversion service. This notice describes the application's current handling of information, not the practices of third-party websites you visit or link to. The independent operator's legal name and mailing information must be published after those details are confirmed.</p><h3>Information we process</h3><p>To perform conversions, the service processes the URLs you submit, video titles and metadata, output format and quality settings, processing records, and temporary converted files. An HTTP-only signed browser-session cookie is used to manage rate limits and lasts up to 30 days. Direct API users without this cookie may be limited using the network address visible to the server. Your browser can store recent job identifiers in localStorage until you clear its history or site data.</p><h3>Contact and rights requests</h3><p>The contact and copyright reporting forms collect your supplied name, email, report and related links. These messages are kept in a private operator inbox for up to 90 days or deleted earlier by an operator. Outgoing email copies, if enabled, are sent only to a configured support recipient. Do not submit passwords, payment details, identity documents or other unnecessary sensitive information.</p><h3>How information is used</h3><p>Information is used to provide conversions, prevent abuse, troubleshoot failures, secure access to the operator dashboard, respond to support and rights reports, and measure aggregate daily conversion success or failure. The application's current source does not include third-party advertising trackers or behavioral analytics scripts.</p><h3>Storage and deletion</h3><p>Completed converted videos, including files in ZIP downloads, are removed after a successful save is confirmed or an explicit deletion. Undownloaded completed videos do not expire after one hour. Temporary inputs and incomplete work are cleaned separately. Small job records may remain to show processing and save history. A persistent Railway volume helps unfinished downloads survive a service restart; it is not a permanent user media library. Daily aggregate counts contain no submitted name or email, while infrastructure access/security logs may be held under the provider's own retention practices.</p><h3>Service providers and third parties</h3><p>Railway hosts the service and temporary media storage; GitHub supports source code and automated deployment/testing. Conversion requires requesting media and metadata from the originating service, including YouTube where applicable. Google Fonts assets may cause a browser request to Google. Such providers apply their own terms and privacy policies.</p><h3>Your choices and requests</h3><p>You may clear conversion history through the homepage and remove cookies using your browser settings. For questions, corrections, or deletion requests relating to a contact report, use <a href=\"/contact\">the ClipConvert support form</a> and supply the reference provided on submission. Applicable rights depend on your location and circumstances. Please do not submit another person's private data without authorization.</p><h3>Security and changes</h3><p>ClipConvert uses HTTPS, access controls for its private dashboard, temporary media retention, and limits on requests and storage. No system can guarantee absolute security. This page may be updated as providers, domains, or data practices change; substantive updates should be reflected here.</p></article>"
 },
 "/copyright":{
   eyebrow:"RIGHTS & OWNERSHIP",title:"Copyright & rights reporting",subtitle:"An organized way for rights holders to submit detailed reports.",
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Updated:</strong> November 8, 2026</p><h3>Authorized media only</h3><p>ClipConvert is an independent converter, not affiliated with or endorsed by YouTube. Using the service does not transfer copyright ownership or grant permission to download or distribute another party's work. Users must have the rights and follow applicable law and third-party platform terms. The service does not intentionally bypass DRM, private-account requirements or account sign-in restrictions.</p><h3>Reporting copyrighted material</h3><p>If you believe specific content accessible through ClipConvert infringes your rights, submit a detailed notice using the form below. Include the copyrighted work, the material and a URL that identifies it, your contact details, an explanation, a good-faith statement, an accuracy/authority statement, and an electronic signature. The application saves your submission privately for operator review and provides a reference number. The service does not promise removal of material hosted on other websites; where appropriate, the operator may disable its own temporary copies or access.</p><h3>Important distinction regarding DMCA agents</h3><p>This form is a voluntary reporting channel. It is <strong>not</strong> a representation that a designated copyright agent has been registered with the U.S. Copyright Office or that the service automatically qualifies for any DMCA safe harbor. A formal agent registration and public legal contact details must be completed separately if applicable. The operator should handle valid notices promptly and seek qualified legal guidance for disputed claims.</p></article><article class=\"info-card\"><h3>Submit a rights report</h3><form class=\"simple-form\" id=\"copyrightForm\"><label>Your full name or authorized representative<input id=\"rightsName\" maxlength=\"120\" autocomplete=\"name\" required></label><label>Email for a reply<input id=\"rightsEmail\" type=\"email\" maxlength=\"254\" autocomplete=\"email\" required></label><label>Describe the copyrighted work<textarea id=\"rightsWork\" minlength=\"8\" maxlength=\"1200\" required></textarea></label><label>URL identifying the material<input id=\"rightsUrl\" type=\"url\" maxlength=\"2048\" placeholder=\"https://...\" required></label><label>Explain the concern and where the material appears<textarea id=\"rightsDetails\" minlength=\"8\" maxlength=\"3000\" required></textarea></label><label>Electronic signature (typed full name)<input id=\"rightsSignature\" maxlength=\"120\" required></label><label class=\"rights-confirm\"><input type=\"checkbox\" id=\"rightsGoodFaith\" required> I believe in good faith that the reported use is not authorized by the rights owner, its agent or applicable law.</label><label class=\"rights-confirm\"><input type=\"checkbox\" id=\"rightsAccuracy\" required> The information is accurate and I affirm, under penalty of perjury, that I own or am authorized to act for the exclusive right described above.</label><button type=\"submit\" id=\"copyrightSubmit\">Submit copyright report</button><p id=\"copyrightResult\" role=\"status\"></p></form></article>"
 },
 "/terms":{
   eyebrow:"PLEASE READ",title:"Terms of use",subtitle:"Plain-language terms describing what ClipConvert does and its limits.",
   html:"<article class=\"info-card legal-policy\"><p class=\"legal-meta\"><strong>Effective:</strong> November 8, 2026</p><h3>Purpose and eligibility</h3><p>ClipConvert provides a free web interface for converting media that you own or are authorized to download and process. By using the service, you agree to comply with applicable laws, copyright requirements, and the terms of any source platform. Do not use this utility where downloading the material would be unauthorized.</p><h3>What is and is not provided</h3><p>The service offers MP3 and MP4 conversion, uploads of supported media formats, and optional multiple-link processing. Features, output quality, available formats and performance may vary with source media, server capacity and access restrictions. A displayed output bitrate cannot increase quality beyond its source. ClipConvert is not associated with YouTube.</p><h3>Current operational limits</h3><p>To protect stability, the service currently permits up to 500 distinct links in a batch with no daily conversion quota. Processing remains subject to temporary storage, available workers and source-platform restrictions. Link and uploaded-file conversions support recordings up to 3 hours (180 minutes) in MP3 or MP4. The upload limit is shown in the converter and depends on server configuration. Large uploads use small resumable parts. File sizes and output quality remain subject to available processing space. Limits may change. Completed video copies are removed after a successful save is confirmed or an explicit deletion. Restart-safe temporary storage is not a permanent backup service.</p><h3>Prohibited use</h3><p>You must not submit media that you lack rights to use, infringe intellectual-property rights, bypass technical access protections, abuse automated conversions, probe or attack the infrastructure, or use other people's private content without permission. Accounts or requests can be restricted and offending temporary media may be removed to protect the service or respond to valid complaints.</p><h3>Your responsibility</h3><p>You are responsible for validating your rights, reviewing conversion results before relying on them, and retaining your own copies. ClipConvert does not guarantee uninterrupted operation, continuous availability of a specific third-party source, or error-free media output.</p><h3>Service availability and liability</h3><p>The service is made available on an as-available basis. To the extent permitted by applicable law, the operator disclaims implied warranties relating to fitness, uninterrupted operation and availability. Nothing in these terms limits rights or remedies that cannot lawfully be excluded.</p><h3>Copyright and privacy</h3><p>Read the <a href=\"/copyright\">copyright reporting policy</a> and <a href=\"/privacy\">privacy information</a>. Questions and reports can be submitted through the <a href=\"/contact\">contact form</a>.</p><h3>Operator information</h3><p>ClipConvert is currently identified publicly by its product name. Its separate legal operating entity, mailing address, and any jurisdiction-specific mandatory disclosures must be supplied and verified before this page can be treated as final legal terms. No affiliation with other businesses is asserted.</p></article>"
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
let converterConfig=null,converterConfigRequest=null,uploadController=null;
let jobPollErrors=0,batchPollErrors=0;
const APP_BASE=document.documentElement.dataset.basePath||"";
const BULK_BRAND_DRAFT_KEY="shorts-factory-bulk-brand-draft-v1";
function readBulkBrandDraft(){
  try{
    const draft=JSON.parse(sessionStorage.getItem(BULK_BRAND_DRAFT_KEY)||"null");
    if(!draft||!Array.isArray(draft.links)||draft.links.length>500||
       !draft.links.every(link=>typeof link==="string"&&link.length<=2048)||
       !Number.isFinite(draft.created)||Date.now()-draft.created>86400000)return null;
    return draft;
  }catch{return null;}
}
function clearBulkBrandDraft(){
  try{sessionStorage.removeItem(BULK_BRAND_DRAFT_KEY);}catch{}
}
function applyBulkBrandDraft(force=false){
  const draft=readBulkBrandDraft();
  if(!force&&!draft)return false;
  setSource("batch");
  setFormat("mp4");
  $("batchBranding").checked=true;
  if(draft)$("batchUrls").value=draft.links.join("\n");
  updateBatchCount();
  showArtistPath();
  updateBatchBranding();
  return true;
}
function enteredBatchLinks(){
  return $("batchUrls").value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
}
function updateBatchCount(){
  const entries=enteredBatchLinks();
  const unique=new Set(entries.map(getId).filter(Boolean));
  $("batchCount").textContent=unique.size+" / 500 unique video links"+
    (entries.length!==unique.size?" ("+entries.length+" lines)":"");
}
function updateBatchBranding(){
  const area=$("batchBrandingArea"), toggle=$("batchBranding");
  if(!area||!toggle)return;
  area.hidden=sourceType!=="batch";
  if(format!=="mp4")toggle.checked=false;
  const branded=sourceType==="batch"&&format==="mp4"&&toggle.checked;
  if($("converterCardTitle"))$("converterCardTitle").textContent=branded?"Bulk brand with Bajo Mundo TV":"Save MP3 audio or MP4 video";
  if($("converterCardKicker"))$("converterCardKicker").textContent=branded?"BRANDED BATCH · UP TO 500":"CONVERT YOUR MEDIA";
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
  updateBatchBranding();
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
  updateBatchBranding();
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

function conversionBytes(value){
  return value>=1073741824?(value/1073741824).toFixed(1).replace(/\.0$/,"")+" GB":Math.round(value/1048576)+" MB";
}
async function loadConverterConfig(){
  if(converterConfig)return converterConfig;
  if(converterConfigRequest)return converterConfigRequest;
  converterConfigRequest=(async()=>{
    const data=await jsonOrError(await fetch("/api/config",{cache:"no-store"}));
    if(!(data.max_upload_bytes>0 && data.chunk_bytes>0 && data.max_duration_seconds>0))throw new Error("Upload limits are unavailable. Try again shortly.");
    converterConfig=data;
    $("uploadSizeLimit").textContent="Up to "+conversionBytes(data.max_upload_bytes)+" per file, subject to available processing space";
    const minutes=Math.floor(data.max_duration_seconds/60),duration=minutes%60===0?minutes/60+" hours":minutes+" minutes";
    $("conversionDurationHint").textContent="Full recordings up to "+duration+". Plain conversion keeps the original media; multiple MP4 links can optionally receive the Bajo Mundo TV logo.";
    return data;
  })();
  try{return await converterConfigRequest;}finally{converterConfigRequest=null;}
}
function conversionWait(milliseconds,signal){
  return new Promise((resolve,reject)=>{
    const aborted=()=>{clearTimeout(timer);signal?.removeEventListener("abort",aborted);reject(new DOMException("Upload canceled.","AbortError"));};
    const timer=setTimeout(()=>{signal?.removeEventListener("abort",aborted);resolve();},milliseconds);
    if(signal?.aborted)aborted();else signal?.addEventListener("abort",aborted,{once:true});
  });
}
function conversionBusy(busy){
  for(const id of ["convertButton","youtubeSourceButton","batchSourceButton","fileSourceButton","videoUrl","batchUrls","uploadInput","quality","rightsCheck"])$(id).disabled=busy;
  document.querySelectorAll(".format-option").forEach(button=>button.disabled=busy);
  if($("batchBranding"))$("batchBranding").disabled=busy;
}
function uploadStatus(message){$("uploadProgress").hidden=false;$("uploadProgress").textContent=message;}
async function uploadForConversion(file,settings,signal){
  const limits=await loadConverterConfig();
  if(file.size<=0 || file.size>limits.max_upload_bytes)throw new Error("Choose a non-empty media file up to "+conversionBytes(limits.max_upload_bytes)+", subject to available processing space.");
  const metadata=new FormData();metadata.append("filename",file.name);metadata.append("size",String(file.size));
  let uploadId=null,accepted=false;
  const waiting=async(error,staged)=>{
    uploadStatus((staged?"Upload complete. ":"")+(error.status===507?
      "Waiting for space. Save finished downloads to release processing space; this will resume automatically. You can cancel the waiting upload.":
      "Waiting for another video to release processing space. This will resume automatically; you can cancel the waiting upload."));
    await conversionWait(3000,signal);
  };
  try{
    while(!uploadId){
      if(signal.aborted)throw new DOMException("Upload canceled.","AbortError");
      try{uploadStatus("Preparing upload of “"+file.name+"”…");uploadId=(await jsonOrError(await fetch("/api/video-uploads",{method:"POST",body:metadata,signal}))).upload_id;}
      catch(error){if(![429,507].includes(error.status)||signal.aborted)throw error;await waiting(error,false);}
    }
    const path="/api/video-uploads/"+encodeURIComponent(uploadId);
    let offset=0;
    while(offset<file.size){
      const end=Math.min(offset+limits.chunk_bytes,file.size),body=file.slice(offset,end);
      for(let attempt=0;;){
        if(signal.aborted)throw new DOMException("Upload canceled.","AbortError");
        try{
          const result=await jsonOrError(await fetch(path+"?offset="+offset,{method:"PUT",body,signal}));
          if(result.offset!==end)throw new Error("Upload progress was out of sync. Cancel and select the file again.");
          offset=end;uploadStatus("Uploading “"+file.name+"” · "+Math.floor(offset*100/file.size)+"% · "+conversionBytes(offset)+" / "+conversionBytes(file.size));break;
        }catch(error){
          if(signal.aborted || error.name==="AbortError")throw error;
          if([429,507].includes(error.status)){await waiting(error,false);continue;}
          if(attempt>=2 || error.status && error.status<500 && error.status!==408)throw error;
          uploadStatus("Connection interrupted. Retrying the current upload part…");await conversionWait(500*(++attempt),signal);
        }
      }
    }
    const payload=new FormData();payload.append("upload_id",uploadId);payload.append("format",settings.format);payload.append("quality",settings.quality);payload.append("rights_confirmed","true");
    while(true){
      if(signal.aborted)throw new DOMException("Upload canceled.","AbortError");
      $("cancelUpload").disabled=true;
      try{
        uploadStatus("Upload complete. Starting "+settings.format.toUpperCase()+" conversion…");
        const response=await fetch("/api/upload-complete",{method:"POST",body:payload,signal});
        if(!response.ok)await jsonOrError(response);
        accepted=true;return response;
      }catch(error){
        if(![429,507].includes(error.status)||signal.aborted)throw error;
        $("cancelUpload").disabled=false;await waiting(error,true);
      }
    }
  }finally{
    if(uploadId && !accepted)await fetch("/api/video-uploads/"+encodeURIComponent(uploadId),{method:"DELETE"}).catch(()=>{});
  }
}

let manualSaveBusy=false,manualSavePending=null,manualSaveAbort=null,manualSaveLast=null;
function rawDownloadCanceled(signal){if(signal?.aborted)throw new DOMException("Save canceled.","AbortError");}
async function writePreparedMedia(handle,prepared,signal,onProgress=()=>{}){
  const total=Number(prepared.bytes),maximumPart=16*1048576;
  if(!Number.isSafeInteger(total)||total<=0||!prepared.token)throw new Error("This media file is no longer available.");
  const advertised=Number(prepared.chunk_bytes),partSize=Number.isSafeInteger(advertised)&&advertised>0?Math.min(advertised,maximumPart):maximumPart;
  const ranged=prepared.range_supported===true && total>partSize;
  const writer=await handle.createWritable();let closed=false;
  try{
    for(let start=0;start<total;start+=ranged?partSize:total){
      const end=Math.min(start+(ranged?partSize:total),total),expected=end-start;
      for(let attempt=0;;attempt++){
        rawDownloadCanceled(signal);let reader=null,finished=false;
        try{
          let response;
          try{response=await fetch(prepared.download_url,{signal,cache:"no-store",headers:ranged?{Range:"bytes="+start+"-"+(end-1)}:{}});}
          catch(error){if(error.name!=="AbortError")error.retryableTransfer=true;throw error;}
          if(!response.ok){
            try{await jsonOrError(response);}catch(error){error.retryableTransfer=[408,429].includes(error.status)||error.status>=500;throw error;}
          }
          if(response.status!==(ranged?206:200) || Number(response.headers.get("Content-Length"))!==expected ||
              response.headers.get("X-ClipConvert-Receipt")!==prepared.token ||
              ranged && response.headers.get("Content-Range")!=="bytes "+start+"-"+(end-1)+"/"+total){
            if(response.body)await response.body.cancel().catch(()=>{});
            throw new Error("The download changed or returned an incomplete range. Try downloading again.");
          }
          if(!response.body)throw new Error("Your browser could not stream this media file.");
          reader=response.body.getReader();let received=0;
          while(true){
            rawDownloadCanceled(signal);let part;
            try{part=await reader.read();}catch(error){if(error.name!=="AbortError")error.retryableTransfer=true;throw error;}
            if(part.done){finished=true;break;}
            if(!part.value?.byteLength)continue;
            if(received+part.value.byteLength>expected)throw new Error("The download returned more data than expected. Try again.");
            await writer.write(part.value);received+=part.value.byteLength;onProgress(start+received,total);
          }
          if(received!==expected)throw Object.assign(new Error("The connection stopped before this download part finished."),{retryableTransfer:true});
          break;
        }catch(error){
          if(reader&&!finished)await reader.cancel().catch(()=>{});
          if(signal?.aborted||error.name==="AbortError"||!ranged||!error.retryableTransfer||attempt>=2)throw error;
          // Retry only this range; remove any partial bytes before rewriting it.
          await writer.seek(start);await writer.truncate(start);onProgress(start,total);
          await conversionWait(350*(attempt+1),signal);
        }finally{if(reader)reader.releaseLock();}
      }
    }
    rawDownloadCanceled(signal);await writer.close();closed=true;return total;
  }finally{if(!closed)await writer.abort().catch(()=>{});}
}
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
    if(/^\/api\/download\/[a-f0-9]{32}$/.test(target.local)){
      const prepared=await jsonOrError(await fetch("/api/downloads/prepare",{method:"POST",signal:manualSaveAbort.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({url:target.local})}));
      const bytes=await writePreparedMedia(handle,prepared,manualSaveAbort.signal,(written,total)=>{
        manualSaveMessage("Saving to your computer… "+Math.min(99,Math.floor(written/total*100))+"% · "+(written/1048576).toFixed(1)+" MB");
      });
      saved=true;manualSavePending={token:prepared.token,bytes,saved:true,...context};
      $("manualSaveCancel").hidden=true;manualSaveMessage("File saved. Removing the online copy…");await confirmManualSave();return;
    }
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
let activeJobId=null,activeBatchId=null,lastJobData=null;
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
function setBatchAddress(id){
  // Reopening a batch is independent of the browser's directory permission.
  // The URL stores only the opaque batch id, never source links or file paths.
  try{
    const url=new URL(window.location.href);
    if(id){
      if(!/^[a-f0-9]{32}$/.test(id))return;
      url.searchParams.set("batch",id);
      url.searchParams.delete("job");
      url.searchParams.delete("url");
    }else url.searchParams.delete("batch");
    window.history.replaceState(window.history.state,"",url.href);
  }catch{} // Browser history may be unavailable; conversion history is retained.
}
async function openSavedConversion(type,id){
  $("batchNext").hidden=$("jobNext").hidden=true;
  if(pollTimer)clearTimeout(pollTimer);
  if(batchTimer)clearTimeout(batchTimer);
  $("convertForm").hidden=true;
  if(type==="batch"){
    setBatchAddress(id);
    $("jobPanel").hidden=true;$("batchPanel").hidden=false;
    activateBatchContext(id);restoreId=id;pollBatch(id);
  }else{
    setBatchAddress(null);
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
    title.textContent=d?.artist_folder||d?.title||(entry.type==="batch"?"Batch conversion":"Video conversion");
    sub.textContent=entry.expired?"Download expired":entry.problem?"Temporarily unavailable":
      ((entry.type==="batch"?(d.succeeded+" of "+d.total+" converted"):d.state)+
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
  return results;
}
function restoreRecentBrandedBatch(results){
  // On the branded landing page, recover an unfinished batch from this
  // browser's history if its session marker was lost. Never queue new work.
  if(activeBatchId||activeJobId||$("convertForm").hidden||$("convertButton").disabled||
     readBulkBrandDraft()||enteredBatchLinks().length||$("batchArtist").value.trim()||
     $("videoUrl").value.trim()||$("uploadInput").files?.length||$("rightsCheck").checked)return;
  const candidate=(results||[]).find(entry=>entry.type==="batch"&&
    /^[a-f0-9]{32}$/.test(entry.id||"")&&entry.data?.branding==="bajo-mundo"&&
    (["working","paused","stopping"].includes(entry.data.state)||Number(entry.data.available)>0));
  if(candidate)void openSavedConversion("batch",candidate.id);
}

let autoSaveDirectory=null;
let downloadMode="auto";
const batchDownloadModes=new Map();
let lastBatchData=null;
const BATCH_PAGE_SIZE=25;
let batchPage=0;
let batchPageBatchId=null;
function showBatchPage(page){
  batchPage=Math.max(0,Math.floor(Number(page)||0));
  if(lastBatchData)updateBatchPanel(lastBatchData);
}

function batchDestination(root,batch){
  const label=/^[\\/]*$/.test(root.name||"")?"Selected drive":root.name;
  const artist=batch?.artist_folder||("Batch-"+(batch?.id||activeBatchId||"").slice(0,8));
  return [label,...artistPath(root,artist)].join(" / ");
}
function updateDownloadModeControls(){
  const automatic=downloadMode==="auto";
  $("modeAuto").classList.toggle("selected",automatic);
  $("modeManual").classList.toggle("selected",!automatic);
  $("modeAuto").setAttribute("aria-pressed",String(automatic));
  $("modeManual").setAttribute("aria-pressed",String(!automatic));
  $("modeAuto").disabled=!autoSaveSupported();
  $("autoSavePanel").hidden=!automatic;
  $("manualDownloadPanel").hidden=automatic;
  $("downloadModeHint").textContent=allBatchDownloadsConfirmed(lastBatchData)
    ? "All download receipts confirmed. No files remain on the server for this batch."
    : automatic
    ?(autoSaveDirectory
      ? "Saving this batch to "+batchDestination(autoSaveDirectory,lastBatchData)+". Keep this tab open; the browser must finish each video before server cleanup."
      : "Recommended for large batches. Choose a folder once to start saving completed videos from this batch only.")
    :"Manual ZIP mode: download one group at a time. Automatic saving is paused for this batch.";
  updateAutoSaveControls();
}
function changeDownloadMode(nextMode){
  if(nextMode==="auto" && !autoSaveSupported())return;
  if(nextMode===downloadMode)return;
  if(nextMode==="manual"){
    forgetFolder(activeBatchId);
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
// Keep only the artist subdirectory for an unfinished batch on this device.
// A handle is not a grant. Never request permission without a user click.
const resumeKey="clipconvert-active-auto-v1";
let folderEpoch=0,reconnectHandle=null,restoreId=null,finishedId=null;
function autoSession(value){
  try{
    if(value===null)sessionStorage.removeItem(resumeKey);
    else if(value)sessionStorage.setItem(resumeKey,value);
    return sessionStorage.getItem(resumeKey);
  }catch{return null;}
}
async function folderRecord(id,record){
  const db=await new Promise((resolve,reject)=>{
    const req=indexedDB.open("clipconvert-artists",1);
    req.onupgradeneeded=()=>req.result.createObjectStore("folders");
    req.onsuccess=()=>resolve(req.result);
    req.onerror=()=>reject(req.error);
  });
  try{
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction("folders","readwrite"),store=tx.objectStore("folders");
      let found=null;
      if(id===null)store.clear();
      else if(record===null)store.delete(id);
      else if(record)store.put(record,id);
      const cursor=store.openCursor();
      cursor.onsuccess=()=>{
        const c=cursor.result;
        if(!c)return;
        if(!(c.value.until>Date.now()))c.delete();
        else if(c.key===id)found=c.value;
        c.continue();
      };
      tx.oncomplete=()=>resolve(found);
      tx.onabort=()=>reject(tx.error);
    });
  }finally{db.close();}
}
function cancelFolderRestore(){
  ++folderEpoch;restoreId=null;reconnectHandle=null;
  $("autoReconnect").hidden=true;
  autoSession(null);
}
function forgetFolder(id){
  cancelFolderRestore();
  if(id)void folderRecord(id,null).catch(()=>{});
}
async function rememberArtistFolder(data,root){
  if(!root || !data?.artist_folder || data.id!==activeBatchId)return;
  const epoch=++folderEpoch;
  reconnectHandle=null;restoreId=null;$("autoReconnect").hidden=true;
  try{
    let dest=root;
    for(const part of artistPath(root,data.artist_folder))
      dest=await dest.getDirectoryHandle(part,{create:true});
    if(epoch!==folderEpoch || data.id!==activeBatchId || autoSavePaused)return;
    if(dest.name.toLowerCase()!==data.artist_folder.toLowerCase())return;
    await folderRecord(data.id,{artist:data.artist_folder,folder:dest,until:Date.now()+86400000});
    if(epoch===folderEpoch)autoSession(data.id);
  }catch{} // Normal saving still works if browser storage is disabled.
}
function canReconnect(id,epoch){
  return id===activeBatchId && epoch===folderEpoch && downloadMode==="auto" &&
    !autoSaveDirectory && !$("batchPanel").hidden && !allBatchDownloadsConfirmed(lastBatchData) &&
    !["stopped","stopping"].includes(lastBatchData?.state);
}
function reconnectArtist(id,epoch,handle){
  if(!canReconnect(id,epoch))return;
  autoSaveDirectory=handle;autoSavePaused=false;
  autoSaveSavedCount=lastBatchData.items.filter(x=>x.state==="downloaded").length;
  void rememberArtistFolder(lastBatchData,handle);
  updateDownloadModeControls();
  void autoSavePump();
}
async function restoreArtistFolder(data){
  const epoch=folderEpoch,id=data.id;
  if(!canReconnect(id,epoch)||!autoSaveSupported()||!data.artist_folder)return;
  try{
    const record=await folderRecord(id);
    if(!record||record.artist!==data.artist_folder||
       record.folder.name.toLowerCase()!==record.artist.toLowerCase())return;
    const permission=await record.folder.queryPermission({mode:"readwrite"});
    if(!canReconnect(id,epoch))return;
    if(permission==="granted")reconnectArtist(id,epoch,record.folder);
    else if(permission==="prompt"){
      reconnectHandle={id,epoch,handle:record.folder};
      $("autoReconnect").textContent="Reconnect "+record.artist+" and resume";
      $("autoReconnect").hidden=false;
      setAutoSaveStatus("Chrome needs permission to resume saving in the same artist folder.");
    }
  }catch{} // Missing drive, unsupported browser, or revoked handle.
}
async function approveReconnect(){
  if(!reconnectHandle)return;
  const {id,epoch,handle}=reconnectHandle;
  try{
    if(await handle.requestPermission({mode:"readwrite"})==="granted"){
      reconnectArtist(id,epoch,handle);return;
    }
  }catch{}
  if(canReconnect(id,epoch))setAutoSaveStatus("Reconnect the drive or choose the folder again.");
}

function activateBatchContext(id){
  if(activeBatchId!==id){
    cancelFolderRestore();autoSaveDirectory=null;finishedId=null;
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
  cancelFolderRestore();
  autoSavePaused=true;
  if(autoSaveAbort)autoSaveAbort.abort();
  updateAutoSaveControls();
}

let autoSavePaused=false;
let autoSaveBusy=false;
let lastAutoHistoryRefresh=0;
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
  const finished=allBatchDownloadsConfirmed(lastBatchData);
  $("autoSaveChoose").hidden=finished;
  $("autoSaveInfo").hidden=finished;
  $("autoSavePause").hidden=finished||!autoSaveDirectory;
  if(finished)setAutoSaveStatus("All "+lastBatchData.total+" downloads confirmed. You can close this tab.");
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
    const id=activeBatchId;
    const chosen=await window.showDirectoryPicker({mode:"readwrite"});
    if(id!==activeBatchId)return;
    forgetFolder(id);
    autoSaveDirectory=chosen;
    if(activeBatchId)batchDownloadModes.set(activeBatchId,"auto");
    downloadMode="auto";
    autoSavePaused=false;
    autoSaveSavedCount=0;
    updateDownloadModeControls();
    void rememberArtistFolder(lastBatchData,chosen);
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
  // The name is cosmetic only. Never let an untrusted title produce an
  // invalid Windows/My Book file name (devices, Unicode controls, trailing
  // spaces or dots, a period after slicing, or unsupported punctuation).
  const cleaned=String(name||"Video")
    .normalize("NFKD").replace(/[\u0300-\u036f]/g,"")
    .replace(/[^A-Za-z0-9 _-]/g,"_").replace(/_+/g,"_")
    .replace(/\s+/g," ").replace(/^[ ._-]+|[ ._-]+$/g,"")
    .slice(0,55).replace(/[ ._-]+$/g,"");
  if(!cleaned || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:[.]|$)/i.test(cleaned))
    return "Video";
  return cleaned;
}

async function optionalFile(folder,name){
  try{return await folder.getFileHandle(name);}
  catch(e){if(e.name==="NotFoundError")return null;throw e;}
}
async function scanOldBatch(batch){
  const files=[],seen=new Set();
  for await(const folder of batch.values()){
    const m=folder.name.match(/^(\d{1,3})\s*-\s*.+$/);
    if(folder.kind!=="directory"||!m)continue;
    const slot=Number(m[1]);
    if(slot<1||slot>500)continue;
    for await(const handle of folder.values()){
      if(handle.kind!=="file"||!/\.(mp3|mp4)$/i.test(handle.name))continue;
      if(seen.has(slot))throw Error("More than one media file at position "+slot+". Review that folder first.");
      seen.add(slot);
      const info=await handle.getFile();
      if(!info.size)throw Error("Empty media file at position "+slot+". Review it first.");
      const extension=handle.name.slice(-4).toLowerCase();
      let stem=handle.name.slice(0,-4).replace(/^\d{1,3}\s*-\s*/,"");
      if(/^(video|audio|download|output)$/i.test(stem))
        stem=folder.name.replace(/^\d+\s*-\s*/,"");
      const name=String(slot).padStart(3,"0")+" - "+safeAutoSaveName(stem)+" - "+batch.name.slice(6)+extension;
      files.push({slot,folder,handle,size:info.size,date:info.lastModified,name});
    }
  }
  return files.sort((a,b)=>a.slot-b.slot);
}
async function verifyCopies(left,right){
  if(!left.size||left.size!==right.size)throw Error("The sizes differ. Original kept.");
  // Compare every byte in bounded chunks before removing a source.
  for(let offset=0;offset<left.size;offset+=4194304){
    const buffers=await Promise.all([left,right].map(f=>f.slice(offset,offset+4194304).arrayBuffer()));
    const a=new Uint8Array(buffers[0]), b=new Uint8Array(buffers[1]);
    if(a.length!==Math.min(4194304,left.size-offset)||a.length!==b.length)throw Error("Short read. Original kept.");
    for(let i=0;i<a.length;i++)if(a[i]!==b[i])throw Error("File contents differ. Original kept.");
  }
}
async function moveVerified(row,dest){
  const source=await row.handle.getFile();
  if(source.size!==row.size||source.lastModified!==row.date)throw Error("Source changed since preview.");
  let target=await optionalFile(dest,row.name);
  if(!target){
    target=await dest.getFileHandle(row.name,{create:true});
    const stream=await target.createWritable({mode:"exclusive"});
    try{
      if((await target.getFile()).size)throw Error("Destination already in use.");
      await source.stream().pipeTo(stream);
    }catch(e){await stream.abort().catch(()=>{});throw e;}
  }
  if(await target.isSameEntry(row.handle))throw Error("Source and destination are the same.");
  const copy=await target.getFile();
  await verifyCopies(source,copy);
  const current=await row.handle.getFile(), saved=await target.getFile();
  if(current.size!==source.size||current.lastModified!==source.lastModified||
     saved.size!==copy.size||saved.lastModified!==copy.lastModified)
    throw Error("A file changed during verification. Original kept.");
  await row.folder.removeEntry(row.handle.name);
}
async function removeIfEmpty(parent,folder){
  for await(const entry of folder.values())return;
  // Non-recursive removal cannot erase unexpected files.
  await parent.removeEntry(folder.name);
}
function initOrganizer(){
  if(!autoSaveSupported()){$("organizer").hidden=true;return;}
  let root,plan,stop=false;
  const pick=$("organizerPick"),move=$("organizerMove"),review=$("organizerReview");
  const artist=$("organizerArtist"),list=$("organizerBatch"),cancel=$("organizerStop");
  const say=s=>$("organizerMessage").textContent=s;
  const lock=on=>{for(const el of [pick,move,review,artist,list])el.disabled=on;};
  const reset=()=>{plan=null;move.hidden=true;say("");};
  artist.addEventListener("input",reset);list.addEventListener("change",reset);
  pick.addEventListener("click",async()=>{
    lock(true);reset();$("organizerFields").hidden=true;
    try{
      root=await window.showDirectoryPicker({mode:"readwrite"});
      if(root.name.toLowerCase()!=="clipconvert")throw Error("Select ClipConvert, the folder containing Batch folders.");
      list.replaceChildren();
      for await(const d of root.values()){
        if(d.kind==="directory"&&/^Batch-[a-f0-9]{8}$/i.test(d.name))list.add(new Option(d.name,d.name));
      }
      if(!list.options.length)throw Error("No old batch folders found.");
      $("organizerFields").hidden=false;
      say("Select the old batch, enter its artist and preview the move.");
    }catch(e){say(e.message);}finally{lock(false);}
  });
  review.addEventListener("click",async()=>{
    lock(true);reset();
    try{
      const name=artistDirectory(artist.value);
      if(!name||/^Batch-[a-f0-9]{8}$/i.test(name))throw Error("Enter an artist name.");
      const batch=await root.getDirectoryHandle(list.value);
      say("Checking numbered folders…");
      const files=await scanOldBatch(batch);
      if(!files.length)throw Error("No MP3 or MP4 files found in the numbered folders.");
      plan={batch,files,name};
      say("Move "+files.length+" files from "+batch.name+" into ClipConvert / "+name+
          ". Each copy is compared byte for byte before removing its original. Only empty folders are removed. Keep this tab and drive connected.");
      move.hidden=false;
    }catch(e){say(e.message);}finally{lock(false);}
  });
  cancel.addEventListener("click",()=>{stop=true;});
  move.addEventListener("click",async()=>{
    if(!plan||move.disabled)return;
    const {batch,files,name}=plan;
    let done=0;
    stop=false;lock(true);cancel.hidden=false;
    const run=async()=>{
      const dest=await root.getDirectoryHandle(name,{create:true});
      if(await batch.isSameEntry(dest))throw Error("Choose a different destination.");
      for(const row of files){
        if(stop)break;
        say(done+" of "+files.length+" verified and moved. Working on #"+row.slot+"…");
        await moveVerified(row,dest);
        done++;
        await removeIfEmpty(batch,row.folder);
      }
      await removeIfEmpty(root,batch);
    };
    try{
      if(navigator.locks)await navigator.locks.request("clipconvert-organize-"+batch.name,{ifAvailable:true},key=>{
        if(!key)throw Error("Another tab is organizing this batch.");
        return run();
      });else await run();
      say(done+" of "+files.length+" verified and moved into ClipConvert / "+name+"."+
        (done<files.length?" Preview again to continue.":""));
    }catch(e){say(done+" moved. "+e.message+" Check the drive and preview the remaining files.");}
    finally{plan=null;move.hidden=true;cancel.hidden=true;lock(false);}
  });
}

function showArtistPath(){
  const name=artistDirectory($("batchArtist").value)||"Artist name";
  $("artistPreview").textContent="ClipConvert / "+name+" / all files";
}
function artistDirectory(value){
  const clean=String(value||"").normalize("NFKC").replace(/[^\p{L}\p{N}\p{M} ._&'()$+-]/gu," ").replace(/ +/g," ").trim();
  let name=Array.from(clean).slice(0,60).join("").replace(/^[ .]+|[ .]+$/g,"");
  if(/^(con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])([ .]|$)/i.test(name))name="Artist "+name;
  return name;
}
function artistPath(root,artist){
  const name=(root.name||"").toLowerCase();
  if(name===artist.toLowerCase())return [];
  return name==="clipconvert"?[artist]:["ClipConvert",artist];
}
function safeVideoFileParts(item,index){
  const number=String(index+1).padStart(3,"0");
  const id=String(item.id||"").replace(/[^a-f0-9]/gi,"").slice(0,12)||"video";
  return {file:number+" - "+safeAutoSaveName(item.display_title||item.title)+" - "+id+
    "."+(item.format==="mp3"?"mp3":"mp4")};
}

async function findNextAutoSaveVideo(){
  // Never silently consume ready files from other batches in browser history.
  const bid=activeBatchId;
  if(!bid || autoSavePaused || !autoSaveDirectory || downloadMode!=="auto")return null;
  {
    const response=await fetch("/api/batches/"+encodeURIComponent(bid),{cache:"no-store"});
    const batch=await jsonOrError(response);
    if(!Array.isArray(batch.items))throw Object.assign(Error("Incomplete batch response."),{retryableTransfer:true});
    if(activeBatchId!==bid || downloadMode!=="auto" || autoSavePaused)return null;
    lastBatchData=batch;
    const index=batch.items.findIndex(item=>item.state==="ready");
    return index>=0?{bid,index,artist:batch.artist_folder,item:batch.items[index]}:null;
  }
}
async function confirmAutoSave(receipt){
  const url=receipt.confirm_url||"/api/downloads/confirm";
  for(let attempt=0;attempt<5;attempt++){
    try{
      const response=await fetch(url,{method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({token:receipt.token,bytes:receipt.bytes})});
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
  const safeParts=safeVideoFileParts(item,index);
  const artist=artistDirectory(target.artist)||("Batch-"+bid.slice(0,8));
  let videoFolder=selectedDirectory;
  for(const component of artistPath(selectedDirectory,artist))
    videoFolder=await videoFolder.getDirectoryHandle(component,{create:true});
  let fileHandle;
  try{
    fileHandle=await videoFolder.getFileHandle(safeParts.file,{create:true});
  }catch(error){
    if(error.name!=="TypeError" && error.name!=="NotAllowedError" &&
       error.name!=="InvalidModificationError")throw error;
    // Even unusual browser/drive naming restrictions cannot strand the
    // batch because the second name is purely digits, hex and ".mp4".
    fileHandle=await videoFolder.getFileHandle(
      String(index+1).padStart(3,"0")+"-"+item.id.slice(0,12)+
        "."+(item.format==="mp3"?"mp3":"mp4"),{create:true});
  }
  const controller=new AbortController();
  autoSaveAbort=controller;
  try{
    // The prepare payload uses the converter's local route even when its
    // browser assets and request URLs are mounted inside Shorts Factory.
    const local=["","api","download",item.id].join("/");
    const prepared=await jsonOrError(await fetch("/api/downloads/prepare",{method:"POST",signal:controller.signal,
      headers:{"Content-Type":"application/json"},body:JSON.stringify({url:local})}));
    const bytes=await writePreparedMedia(fileHandle,prepared,controller.signal,(written,total)=>{
      if(autoSavePaused || activeBatchId!==bid || downloadMode!=="auto")throw Error("Automatic download was paused or batch changed.");
      setAutoSaveStatus("Saving "+videoName+"… "+Math.min(99,Math.floor(written/total*100))+"%");
    });
    const saved=await fileHandle.getFile();
    if(!bytes || saved.size!==bytes)
      throw new Error("The saved file size does not match. Check the drive before retrying.");
    const receipt={bid,jid:item.id,token:prepared.token,confirm_url:prepared.confirm_url,bytes};
    pendingAutoReceipts.set(item.id,receipt);
    const acknowledged=await confirmAutoSave(receipt);
    if(!acknowledged)
      throw Object.assign(Error("Saved locally. Waiting for server confirmation."),{retryableTransfer:true});
    pendingAutoReceipts.delete(item.id);
    autoSaveSavedCount++;
    setAutoSaveStatus(autoSaveSavedCount+" saved from batch "+bid.slice(0,8)+" to "+selectedDirectory.name+
      ". Server copies released; processing may resume.");
  }finally{
    if(autoSaveAbort===controller)autoSaveAbort=null;
  }
}
function allBatchDownloadsConfirmed(data){
  return data?.state==="complete" && data.total>0 && data.items?.length===data.total &&
    data.items.every(item=>item.state==="downloaded");
}
let transferRetry=null;
function deferTransfer(error,bid){
  const temporary=error.retryableTransfer || [408,429].includes(error.status) ||
    (error.status>=500 && error.status<600) ||
    (error.name==="TypeError" && /fetch|network|load failed/i.test(error.message||""));
  if(!temporary || autoSavePaused || activeBatchId!==bid)return false;
  const attempt=transferRetry?.bid===bid?transferRetry.attempt+1:1;
  if(attempt>10){transferRetry=null;return false;}
  const delay=Math.min(60,4*2**(attempt-1));
  transferRetry={bid,attempt,until:Date.now()+delay*1000};
  setAutoSaveStatus("Connection interrupted. Retrying automatically in "+delay+
    " seconds (attempt "+attempt+" of 10). Unconfirmed server copies are kept.");
  return true;
}
async function autoSavePump(){
  if(!autoSaveDirectory||autoSavePaused||autoSaveBusy||downloadMode!=="auto"||!activeBatchId)return;
  const intendedBatch=activeBatchId;
  if(transferRetry?.bid===intendedBatch && Date.now()<transferRetry.until)return;
  autoSaveBusy=true;
  try{
    for(const [id,receipt] of pendingAutoReceipts){
      if(receipt.bid!==intendedBatch)continue;
      if(!await confirmAutoSave(receipt))
        throw Object.assign(Error("Saved locally. Server cleanup still needs confirmation."),{retryableTransfer:true});
      transferRetry=null;
      pendingAutoReceipts.delete(id);
      autoSaveSavedCount++;
    }
    for(let count=0;count<500 && autoSaveDirectory && !autoSavePaused &&
        downloadMode==="auto" && activeBatchId===intendedBatch;count++){
      const target=await findNextAutoSaveVideo();
      if(!target){
        if(activeBatchId!==intendedBatch||autoSavePaused)break;
        transferRetry=null;
        if(allBatchDownloadsConfirmed(lastBatchData)){
          setAutoSaveStatus("All "+lastBatchData.total+" downloads confirmed. You can close this tab.");
          autoSavePaused=true;
          updateAutoSaveControls();
          break;
        }
        const saved=lastBatchData?.items?.filter(i=>i.state==="downloaded").length??autoSaveSavedCount;
        const ended=["partial","failed","stopped"].includes(lastBatchData?.state);
        setAutoSaveStatus(saved+" saved from batch "+intendedBatch.slice(0,8)+". "+
          (ended?"No transfers pending. Review the unfinished videos below.":
            "Waiting for more completed videos. Keep this tab open."));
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
        transferRetry=null;
      }catch(error){
        if(activeBatchId!==intendedBatch)break;
        if(deferTransfer(error,intendedBatch))break;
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
    // 500 saves must not issue a burst of history reads for each file.
    if(Date.now()-lastAutoHistoryRefresh>30000){
      lastAutoHistoryRefresh=Date.now();
      void refreshHistory();
    }
  }catch(error){
    if(activeBatchId===intendedBatch && !autoSavePaused && !deferTransfer(error,intendedBatch)){
      autoSavePaused=true;
      updateAutoSaveControls();
      setAutoSaveStatus((error.message||"Download status unavailable.")+" Resume automatic downloads to try again.");
    }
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
    const action=$("batchRetry").dataset.action;
    const data=await jsonOrError(await fetch("/api/batches/"+encodeURIComponent(activeBatchId)+"/"+action,
      {method:"POST"}));
    $("batchRetry").hidden=true;showError("batchError","");
    updateBatchPanel(data);pollBatch(activeBatchId);
  }catch(err){showError("batchError",err.message);}
  finally{$("batchRetry").disabled=false;}
}

function updateProgress(data){
  lastJobData=data;
  $("jobNext").hidden=!["ready","downloaded","error","cancelled"].includes(data.state);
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
    $("jobTitle").textContent=data.error_code==="youtube_age_restricted"
      ?"YouTube requires age confirmation"
      :errorText.includes("facebook")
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
    if(activeJobId!==id)return;
    jobPollErrors=0;
    if(data.state!=="error")showError("jobError","");
    updateProgress(data);
    if(data.state==="queued"||data.state==="working")pollTimer=setTimeout(()=>poll(id),1400);
  }catch(e){
    if(activeJobId!==id)return;
    if(e.status===404){
      $("jobNext").hidden=false;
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
    :item.state==="downloaded"?"Downloaded · server copy deleted"+(item.brand_applied?" · Bajo Mundo TV branded":"")
    :item.state==="ready"
    ?"Ready · "+(item.actual_quality||"Best available")+(item.audio_codec==="aac"?" · AAC audio verified":"")+(item.brand_applied?" · Bajo Mundo TV branded":"")
    :item.state==="paused"?"Paused — waiting for server storage to be freed"
    :item.auto_retry_pending?"Awaiting automatic retry · "+(item.error_code==="youtube_verification_required"?"YouTube requested sign-in verification.":(item.error||"Temporary source error"))
    :item.state==="error"?"Failed · "+(item.error||"Unknown error")
    :item.state==="working"?(item.message||"Converting")+" · "+(item.progress||0)+"%"
    :"Queued — waiting for an available conversion slot";
  description.className=item.state==="error"&&!item.auto_retry_pending?"batch-result-error":"";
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
  if(allBatchDownloadsConfirmed(data)&&finishedId!==data.id){
    finishedId=data.id;forgetFolder(data.id);
  }else if(restoreId===data.id){
    restoreId=null;void restoreArtistFolder(data);
  }
  $("batchIdentity").textContent="Current batch: "+data.id.slice(0,8)+" · "+data.total+
    " videos · "+data.format.toUpperCase()+(data.branding==="bajo-mundo"?" · Bajo Mundo TV branded":"")+(data.artist_folder?" · "+data.artist_folder:"");
  const pendingDraft=new URLSearchParams(location.search).get("bulk_brand")==="1"?readBulkBrandDraft():null;
  if(pendingDraft?.links.length)$("batchIdentity").textContent+=" · "+pendingDraft.links.length+" new links saved for Next batch";
  updateDownloadModeControls();
  const terminal=["complete","partial","failed","stopped"].includes(data.state);
  const paused=data.state==="paused";
  const sourceBlocked=paused && data.source_blocked===true;
  const items=Array.isArray(data.items)?data.items:[];
  const progress=items.reduce((sum,item)=>sum+(
    ["ready","downloaded"].includes(item.state)?100:item.state!=="working"?0:Math.max(0,Number(item.progress)||0)),0);
  const pct=data.total?Math.min(100,Math.floor(progress/data.total)):0;
  $("batchProgressFill").style.width=pct+"%";
  $("batchProgressTrack").setAttribute("aria-valuenow",String(pct));
  const hadStorageFailures=/storage (is )?full|storage full/i.test(data.message||"") ||
    items.some(item=>item.state==="error"&&/storage (is )?full|not enough storage/i.test(item.error||""));
  const storageBlocked=Number(data.storage_free_mb??99999)<Number(data.workspace_required_mb??1200);
  $("batchStatus").textContent=allBatchDownloadsConfirmed(data)
    ? "All "+data.total+" downloads confirmed"+(data.artist_folder?" · "+data.artist_folder:"")
    : sourceBlocked
    ? "Source verification required — batch paused safely"
    : paused
    ? "Storage almost full — batch paused safely"
    : data.state==="stopped"
    ? "Batch stopped — completed videos are safe"
    : data.state==="stopping"
      ? "Stopping unfinished videos…"
    : data.cooldown_seconds>0
    ? (data.waiting_for_queue?"Waiting for queue space":data.retry_round>3?"Requested final recheck":data.retry_round?
        "Automatic retry "+data.retry_round+" of 3":"Waiting before the next source request")+
        " · resumes in "+Math.floor(data.cooldown_seconds/60)+"m "+data.cooldown_seconds%60+"s"
    : storageBlocked
    ? "Storage full — "+(data.available??data.succeeded)+" videos available for download"
    : terminal
      ? (data.failed?"Batch finished — "+data.failed+" failed":"All videos are ready!")
      : "Converting "+data.total+" videos…";
  const retryPending=items.filter(item=>item.auto_retry_pending).length;
  $("batchSummary").textContent=data.succeeded+" of "+data.total+" converted · "+
    (data.available??data.succeeded)+" ready · "+(data.succeeded-(data.available??data.succeeded))+" downloaded · "+(retryPending?retryPending+" awaiting retry · ":"")+(data.failed-retryPending)+" failed · "+(data.paused||0)+" paused · "+(data.cancelled||0)+" stopped";
  // Never omit middle entries: every link is represented in the batch.
  // Only render one numbered page to avoid hundreds of DOM updates per poll.
  if(batchPageBatchId!==data.id){
    batchPageBatchId=data.id;
    batchPage=0;
  }
  const pageCount=Math.max(1,Math.ceil(items.length/BATCH_PAGE_SIZE));
  batchPage=Math.min(batchPage,pageCount-1);
  const start=batchPage*BATCH_PAGE_SIZE;
  const displayed=items.slice(start,start+BATCH_PAGE_SIZE);
  $("batchRows").replaceChildren(...displayed.map((item,offset)=>makeBatchRow(item,start+offset)));
  $("batchPageInfo").textContent=items.length
    ? "Showing "+(start+1)+"–"+(start+displayed.length)+" of "+items.length+
      " videos · page "+(batchPage+1)+" of "+pageCount
    : "No videos in this batch";
  $("batchPagePrevious").disabled=batchPage===0;
  $("batchPageNext").disabled=batchPage>=pageCount-1;
  const working=items.findIndex(item=>item.state==="working");
  const queued=items.filter(item=>item.state==="queued").length;
  $("batchProcessingDetail").textContent=(working>=0
    ? "Currently converting #"+(working+1)+" of "+items.length+
      ": "+(items[working].title||"Video")+" · "+(items[working].message||"Converting")+" · "+(items[working].progress||0)+"%"
    : "No video currently converting")+
      " · "+queued+" still queued. All "+items.length+" source links remain listed in this batch.";
  const readyCount=Number(data.available??data.succeeded)||0;
  if(paused && !sourceBlocked && readyCount===0 && storageBlocked)findPriorRecovery(data.id);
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
  $("batchNext").hidden=!terminal || readyCount>0;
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
  if(!resumeMode && terminal && data.state!=="stopped" && !retryableFailures && data.recheck_failed){
    $("batchRetry").dataset.action="recheck";
    $("batchRetry").hidden=false;
    $("batchRetry").textContent="↻ Final recheck of "+data.recheck_failed+" failed · 10-minute cooldown";
  }
  if(data.state==="stopped"){
    const stopped=Number(data.cancelled||0);
    $("batchRetry").dataset.action="recover";
    $("batchRetry").hidden=!(stopped+retryableFailures);
    $("batchRetry").textContent="↻ Resume "+stopped+" stopped · Retry "+retryableFailures+" failed";
  }
  $("batchRetry").disabled=paused && storageBlocked;
  if(paused && storageBlocked)
    $("batchRetry").textContent="Resume after storage is freed";
  if(sourceBlocked){
    $("batchRetry").textContent=storageBlocked?"Resume after storage is freed":"↻ Resume when source access is restored";
    showError("batchError",data.message||"YouTube requires sign-in verification. Source links and completed videos are preserved.");
  }else if(paused && readyCount===0)
    showError("batchError","This batch has no completed videos to save yet. Open the earlier batch from Conversion History if it holds finished videos, and select its download mode. The current batch can resume when storage is free.");
  else if(paused)
    showError("batchError",downloadMode==="auto"
      ?"Storage pause: choose a folder or resume automatic saving for this batch to free space. Keep this tab open."
      :"Storage pause: download a ZIP group above to free space, then resume the remaining conversions.");
  else if(data.state==="stopped")
    showError("batchError","Resuming skips ready and downloaded videos. Only eligible failures are retried.");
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
    if(activeBatchId!==id)return;
    if(error.status===404){
      forgetFolder(id);
      $("batchNext").hidden=false;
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
function startNextConversion(mode){
  const batch=!$("batchPanel").hidden;
  if(manualSaveBusy||manualSavePending){
    $("manualSavePanel").scrollIntoView({block:"center"});
    return;
  }
  if(autoSaveAbort||pendingAutoReceipts.size||
     (batch && !autoSavePaused && autoSaveDirectory && downloadMode==="auto" && lastBatchData?.available)){
    showError("batchError","Finish saving and confirming the current downloads before starting another conversion.");
    $("batchError").scrollIntoView({block:"center"});
    return;
  }
  const previous=batch?lastBatchData:lastJobData;
  setBatchAddress(null);
  suspendAutoSaveForNavigation();
  clearTimeout(batchTimer);clearTimeout(pollTimer);
  activeBatchId=activeJobId=null;
  lastBatchData=lastJobData=null;
  batchPollErrors=jobPollErrors=0;
  $("batchPanel").hidden=$("jobPanel").hidden=true;
  $("batchNext").hidden=$("jobNext").hidden=true;
  $("manualSavePanel").hidden=true;
  $("convertForm").hidden=false;
  $("batchUrls").value=$("batchArtist").value=$("videoUrl").value=$("uploadInput").value="";
  $("uploadFileName").textContent="Choose a file from your device";
  $("rightsCheck").checked=false;
  showArtistPath();updateBatchCount();
  showError("batchError","");showError("jobError","");
  if(previous && ["mp3","mp4"].includes(previous.format)){
    if(format!==previous.format)setFormat(previous.format);
    const quality=$("quality"),wanted=String(previous.quality);
    if(Array.from(quality.options).some(o=>o.value===wanted))quality.value=wanted;
  }
  setSource(mode);
  if($("batchBranding"))$("batchBranding").checked=mode==="batch"&&format==="mp4"&&previous?.branding==="bajo-mundo";
  if(mode==="batch"&&new URLSearchParams(location.search).get("bulk_brand")==="1")applyBulkBrandDraft();
  updateBatchBranding();
  const input=$(mode==="batch"?"batchArtist":mode==="file"?"uploadInput":"videoUrl");
  input.focus({preventScroll:true});
  input.scrollIntoView({block:"center",behavior:"instant"});
}
function resetBatch(){startNextConversion("batch");}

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
    if(links.length>500 || unique.size>500){
      showError("formError","You can convert up to 500 different video links per batch.");return;
    }
    if(links.some(link=>!getId(link))){
      showError("formError","One or more links are invalid. Use public YouTube videos, Facebook videos, or Reels.");return;
    }
  }
  if(sourceType==="file"){
    const file=$("uploadInput").files[0];
    if(!file){showError("formError","Choose an audio or video file to upload.");return;}
  }
  // Ask for the destination before creating a batch. The picker must run
  // inside the user's submit gesture, not later from a polling callback.
  // Canceling this picker never submits the links or starts conversion.
  const artist=sourceType==="batch"?artistDirectory($("batchArtist").value):"";
  if(sourceType==="batch"&&!artist){
    showError("formError","Enter one artist or collection name for all the files in this batch.");
    $("batchArtist").focus();return;
  }
  let bulkDirectory=null;
  if(sourceType==="batch" && autoSaveSupported()){
    try{
      bulkDirectory=await window.showDirectoryPicker({mode:"readwrite"});
    }catch(error){
      if(error.name==="AbortError"){
        showError("formError","Choose a destination folder to start bulk conversion. No videos were submitted.");
      }else{
        showError("formError","The destination folder could not be opened. Reconnect your external drive or allow folder access, then try again.");
      }
      return;
    }
  }
  conversionBusy(true);
  $("convertButton").querySelector("span").textContent=sourceType==="file"?"Uploading…":"Starting…";
  try{
    let response;
    if(sourceType==="batch"){
      response=await fetch("/api/batches",{method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({links:enteredBatchLinks(),artist_folder:artist,format,
          quality:Number($("quality").value),rights_confirmed:true,
          branding:format==="mp4"&&$("batchBranding")?.checked?"bajo-mundo":"none"})});
      const data=await jsonOrError(response);
      if(new URLSearchParams(location.search).get("bulk_brand")==="1")clearBulkBrandDraft();
      setBatchAddress(data.id);
      activateBatchContext(data.id);
      if(bulkDirectory){
        // The new batch is now active; bind the selected drive to this batch
        // and start downloading each file as soon as it becomes ready.
        autoSaveDirectory=bulkDirectory;
        autoSavePaused=false;
        autoSaveSavedCount=0;
        downloadMode="auto";
        batchDownloadModes.set(data.id,"auto");
        void rememberArtistFolder(data,bulkDirectory);
        updateDownloadModeControls();
        setAutoSaveStatus("Saving this batch to "+bulkDirectory.name+". Keep this tab and drive connected.");
        void autoSavePump();
      }else if(!autoSaveSupported()){
        // Safari and other browsers without the directory picker cannot
        // select an external drive; retain the existing manual ZIP workflow.
        changeDownloadMode("manual");
      }
      rememberConversion("batch",data.id);
      $("convertForm").hidden=true;
      $("jobPanel").hidden=true;
      $("batchPanel").hidden=false;
      updateBatchPanel(data);
      pollBatch(data.id);
      return;
    }
    if(sourceType==="file"){
      uploadController=new AbortController();$("cancelUpload").hidden=false;$("cancelUpload").disabled=false;
      response=await uploadForConversion($("uploadInput").files[0],{format,quality:$("quality").value},uploadController.signal);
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
  }catch(err){showError("formError",err.name==="AbortError"?"Upload canceled. Your original file remains selected so you can try again.":err.message);}
  finally{
    uploadController=null;$("cancelUpload").hidden=true;$("uploadProgress").hidden=true;conversionBusy(false);
    $("convertButton").querySelector("span").textContent=sourceType==="batch"?"Convert all videos":"Convert now";
  }
}
function resetConverter(){startNextConversion("youtube");}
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
  $("batchBranding")?.addEventListener("change",()=>{
    if($("batchBranding").checked&&format!=="mp4"){
      setFormat("mp4");
      $("batchBranding").checked=true;
    }
    updateBatchBranding();
  });
  initOrganizer();
  $("batchArtist").addEventListener("input",showArtistPath);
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
  $("batchPagePrevious").addEventListener("click",()=>showBatchPage(batchPage-1));
  $("batchPageNext").addEventListener("click",()=>showBatchPage(batchPage+1));
  for(const panel of ["batch","job"]){
    $(panel+"NextBatch").addEventListener("click",resetBatch);
    $(panel+"NextLink").addEventListener("click",resetConverter);
  }
  $("batchReset").addEventListener("click",resetBatch);
  $("batchRetry").addEventListener("click",retryBatch);
  $("batchOlderOpen").addEventListener("click",()=>{
    const id=$("batchOlderOpen").dataset.batchId;
    if(id)openSavedConversion("batch",id);
  });
  $("modeAuto").addEventListener("click",()=>changeDownloadMode("auto"));
  $("modeManual").addEventListener("click",()=>changeDownloadMode("manual"));
  $("autoReconnect").addEventListener("click",approveReconnect);
  $("autoSaveChoose").addEventListener("click",chooseAutoSaveDirectory);
  $("autoSavePause").addEventListener("click",()=>{
    autoSavePaused=!autoSavePaused;
    if(autoSavePaused)forgetFolder(activeBatchId);
    else void rememberArtistFolder(lastBatchData,autoSaveDirectory);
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
    cancelFolderRestore();void folderRecord(null).catch(()=>{});
    try{localStorage.removeItem(HISTORY_KEY)}catch{}
    $("historySection").hidden=true;$("historyList").replaceChildren();
  });
  const startupHistory=refreshHistory();
  $("batchPasteButton").addEventListener("click",async()=>{
    try{
      const text=await navigator.clipboard.readText();
      $("batchUrls").value=[$("batchUrls").value.trim(),text.trim()].filter(Boolean).join("\n");
      updateBatchCount();
      $("batchUrls").focus();
    }catch{showError("formError","Clipboard access is unavailable. Paste multiple links manually.");}
  });
  $("fileSourceButton").addEventListener("click",()=>setSource("file"));
  $("cancelUpload").addEventListener("click",()=>uploadController?.abort());
  void loadConverterConfig().catch(()=>{$("uploadSizeLimit").textContent="File size limits will be checked before uploading.";});
  $("uploadInput").addEventListener("change",()=>{
    const file=$("uploadInput").files[0];
    $("uploadFileName").textContent=file?file.name:"Choose a file from your device";
    showError("formError","");
  });
  $("uploadFallbackButton").addEventListener("click",()=>{
    startNextConversion("file");
  });
  $("resetButton").addEventListener("click",()=>startNextConversion(sourceType==="file"?"file":"youtube"));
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
  if(params.get("bulk_brand")==="1"&&path==="/"){
    applyBulkBrandDraft(true);
    // Existing automatic batches still resume below. The new draft remains
    // in this tab until a new batch is accepted, so no links are lost.
  }
  if(params.has("url"))$("videoUrl").value=params.get("url");
  const linkedJob=params.get("job"),linkedBatch=params.get("batch");
  if(path==="/" && /^[a-f0-9]{32}$/.test(linkedBatch||"")){
    if(!historyEntries().some(e=>e.type==="batch"&&e.id===linkedBatch))rememberConversion("batch",linkedBatch);
    void openSavedConversion("batch",linkedBatch);
  }else if(path==="/" && /^[a-f0-9]{32}$/.test(linkedJob||"")){
    rememberConversion("job",linkedJob);
    void openSavedConversion("job",linkedJob);
  }else if(path==="/" && !params.has("url") && autoSession() &&
           historyEntries().some(e=>e.type==="batch"&&e.id===autoSession())){
    void openSavedConversion("batch",autoSession());
  }else if(path==="/" && params.get("bulk_brand")==="1" && !readBulkBrandDraft()){
    void startupHistory.then(restoreRecentBrandedBatch).catch(()=>{});
  }
});
