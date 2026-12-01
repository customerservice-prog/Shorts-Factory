from __future__ import annotations
import logging, os, re, shutil, smtplib, threading, time, uuid, subprocess, json, zipfile, hmac, html, hashlib, secrets, queue, sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode
from urllib.request import Request as HttpRequest, urlopen
from typing import Literal
import yt_dlp
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, Response, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .durable import StateStore, database_path
from .config import getenv as _env
from .source_planning import apply_plan, check_download_space, plan_source, positive, verify_complete_media

ROOT=Path(__file__).resolve().parent
MEDIA=Path(_env("MEDIA_DIR","/tmp/converter-media")); MEDIA.mkdir(parents=True,exist_ok=True)
MAX_ACTIVE=max(1,int(_env("MAX_ACTIVE_JOBS","2")))
FILE_LIMIT=max(10,int(_env("MAX_FILE_MB","4096")))*1024*1024
TTL=max(300,int(_env("FILE_TTL_SECONDS","3600")))
MAX_UPLOAD_BYTES=max(5,int(_env("MAX_UPLOAD_MB","100")))*1024*1024
UPLOAD_EXTENSIONS={".mp4",".mov",".m4v",".webm",".mkv",".mp3",".m4a",".wav",".flac",".ogg",".aac"}
ID=re.compile(r"^[A-Za-z0-9_-]{11}$")
HOSTS={"youtube.com","www.youtube.com","m.youtube.com","music.youtube.com","youtube-nocookie.com","www.youtube-nocookie.com","youtu.be","www.youtu.be"}
FACEBOOK_HOSTS={"facebook.com","www.facebook.com","m.facebook.com","web.facebook.com","fb.watch","www.fb.watch"}
DURATION_LIMIT={"mp3":14400,"mp4":14400}
QUALITIES={"mp3":(0,128,192,320),"mp4":(0,360,720,1080,1440,2160)}
STORE=StateStore(database_path(MEDIA))
jobs=STORE.load("job")
batches=STORE.load("batch")
download_receipts=STORE.load("download_receipt")
for _receipt in download_receipts.values():
    if _receipt.get("status")=="streaming":
        _receipt.update(status="pending",bytes=None)
contact_quota=defaultdict(list,STORE.load("contact_quota"))
mutex=threading.RLock()
_last_saved={}
MAX_QUEUE_JOBS=max(100,int(_env("MAX_QUEUE_JOBS","128")))
MIN_FREE_MB=max(100,int(_env("MIN_FREE_MB","200")))
# Reserve room to merge high-resolution MP4 files before starting another one.
BATCH_MP4_WORKSPACE_MB=max(MIN_FREE_MB+300,int(_env("BATCH_MP4_WORKSPACE_MB","1200")))
MAX_BATCH_LINKS=min(100,max(2,int(_env("MAX_BATCH_LINKS","100"))))
conversion_slots=threading.BoundedSemaphore(MAX_ACTIVE)
active_processes={}
transfer_refs=defaultdict(int)
completed_transfers=set()
log=logging.getLogger("converter")
app=FastAPI(title="Converter API",docs_url=None,redoc_url=None)
app.mount("/assets",StaticFiles(directory=ROOT/"static"),name="assets")

SESSION_SECRET=_env("SESSION_SECRET") or _env("ADMIN_TOKEN") or secrets.token_urlsafe(48)
SESSION_COOKIE="sf_cc_session"


def session_signature(sid:str)->str:
    return hmac.new(SESSION_SECRET.encode(),sid.encode(),hashlib.sha256).hexdigest()[:32]


def verified_session(request:Request)->str|None:
    cookie=request.cookies.get(SESSION_COOKIE,"")
    if len(cookie)>80 or "." not in cookie:return None
    sid,signature=cookie.split(".",1)
    if re.fullmatch(r"[0-9a-f]{32}",sid) and hmac.compare_digest(
        signature,session_signature(sid)):
        return sid
    return None


def client_key(request:Request)->str:
    """Stable, signed anonymous-browser bucket, with IP fallback for API callers."""
    sid=verified_session(request)
    if sid:return "session:"+sid
    return "ip:"+(request.client.host if request.client else "unknown")


def video_id(raw:str)->str:
    raw=(raw or "").strip()
    if len(raw)>2048: raise ValueError("The link is too long.")
    if ID.fullmatch(raw): return raw
    try:
        p=urlparse(raw)
        host=(p.hostname or "").lower().rstrip(".")
        if p.scheme not in ("http","https") or p.username or p.password or p.port:
            raise ValueError("Enter a valid YouTube URL.")
        if host not in HOSTS: raise ValueError("Only YouTube video links are supported.")
        parts=[x for x in p.path.split("/") if x]
        if host in ("youtu.be","www.youtu.be"): found=parts[0] if len(parts)==1 else ""
        elif len(parts)==2 and parts[0] in ("shorts","live","embed","v"): found=parts[1]
        elif p.path in ("/watch","/watch/"): found=parse_qs(p.query).get("v",[""])[0]
        else: found=""
        if not ID.fullmatch(found): raise ValueError("That YouTube video link isn't valid.")
        return found
    except ValueError: raise
    except Exception as exc: raise ValueError("Enter a valid YouTube URL.") from exc

def source_url(raw:str)->str:
    """Canonical whitelisted public video source; reject arbitrary URLs."""
    raw=(raw or "").strip()
    if len(raw)>2048: raise ValueError("The link is too long.")
    if ID.fullmatch(raw): return raw
    try:
        p=urlparse(raw)
        host=(p.hostname or "").lower().rstrip(".")
        if p.scheme not in ("http","https") or p.username or p.password or p.port:
            raise ValueError("Enter a valid YouTube or Facebook video URL.")
        if host in HOSTS:
            return video_id(raw)
        if host not in FACEBOOK_HOSTS:
            raise ValueError("Only YouTube and Facebook video links are supported.")
        parts=[part for part in p.path.split("/") if part]
        if host in ("fb.watch","www.fb.watch"):
            if len(parts)!=1 or not re.fullmatch(r"[A-Za-z0-9_-]{4,100}",parts[0]):
                raise ValueError("Invalid Facebook video share link.")
            return "https://fb.watch/"+parts[0]+"/"
        found=None
        if len(parts)==2 and parts[0] in ("reel","videos") and parts[1].isdigit():
            found=parts[1]
        elif len(parts)==3 and parts[1]=="videos" and parts[2].isdigit():
            found=parts[2]
        elif p.path.rstrip("/") in ("/watch","/watch.php","/video.php"):
            found=parse_qs(p.query).get("v",[""])[0]
            if not found.isdigit(): found=None
        if not found or len(found)>30:
            raise ValueError("Enter a Facebook Reel or video link, not a profile or feed.")
        return "https://www.facebook.com/watch/?v="+found
    except ValueError: raise
    except Exception as exc:
        raise ValueError("Enter a valid YouTube or Facebook video URL.") from exc


def is_facebook_source(value:str)->bool:
    return urlparse(value).hostname in ("www.facebook.com","fb.watch")


def job_source(job:dict)->str:
    if job.get("source_url"):
        value=job["source_url"]
        return value if str(value).startswith("https://") else "https://www.youtube.com/watch?v="+value
    if job.get("video_id"):
        value=job["video_id"]
        return value if str(value).startswith("https://") else "https://www.youtube.com/watch?v="+value
    return "Uploaded media"


def is_youtube_source(value:str)->bool:
    return not is_facebook_source(value)


def fetch_source_info(url:str,opts:dict,fmt:str,quality:int,notify=None):
    if is_youtube_source(url):
        return fetch_public_video_info(url,opts,fmt,quality,notify=notify)
    if notify:notify("Checking available Facebook video formats…")
    with yt_dlp.YoutubeDL({**opts,**youtube_output_options(fmt,quality)}) as extractor:
        info=extractor.extract_info(url,download=False)
    if not info: raise ValueError("No usable public video metadata was returned.")
    return info,{}


def source_thumbnail(vid:str)->str|None:
    return None if is_facebook_source(vid) else "https://i.ytimg.com/vi/"+video_id(vid)+"/hqdefault.jpg"


def source_default_title(vid:str)->str:
    return "Facebook video" if is_facebook_source(vid) else "YouTube video"


def public(job):
    fields=("id","state","progress","message","title","thumbnail","duration","format","quality","actual_quality","audio_codec","audio_channels","error","error_code","cancel_requested")
    data={key:job.get(key) for key in fields}
    data["retryable"]=job.get("retryable",True)
    if job.get("video_id") and not job.get("batch_id") and (
            job["state"]=="downloaded" or
            (job["state"]=="error" and job.get("retryable",True) and int(job.get("retry_count",0))<2)):
        data["retry_url"]="/api/jobs/"+job["id"]+"/retry"
    if job["state"] in ("queued","working"):
        waiting=[k for k,v in jobs.items() if v.get("state") in ("queued","working")]
        waiting.sort(key=lambda k: jobs[k].get("created",0))
        data["queue_position"]=waiting.index(job["id"])+1 if job["id"] in waiting else None
    if job["state"]=="ready":
        data["download_url"]="/api/download/"+job["id"]
        data["folder_url"]="/api/download/"+job["id"]+"/folder"
    return data

# A batch may stream in automatic OR manual mode, never both at once.
# This prevents a simultaneous ZIP and local-folder save from racing to
# delete the same finished media (including from two open browser tabs).
active_batch_transfers={}

def begin_batch_transfer(bid,mode):
    with mutex:
        current=active_batch_transfers.get(bid)
        if current:
            raise HTTPException(409,
                "Another download from this batch is still transferring. Finish or stop it before switching download modes.")
        active_batch_transfers[bid]=mode

def end_batch_transfer(bid):
    with mutex:
        active_batch_transfers.pop(bid,None)

def reserve_downloads(ids):
    with mutex:
        for jid in set(ids):transfer_refs[jid]+=1


def receipt_key(token):
    return hashlib.sha256(token.encode()).hexdigest()


def persist_download_receipt(key,record):
    try:STORE.put("download_receipt",key,record)
    except (OSError,sqlite3.OperationalError):
        # A full volume must not block saving already-converted media. Retain
        # the receipt in memory; a restart can only prevent deletion, not cause it.
        log.warning("Could not persist download receipt")


def receipt_targets(ids):
    targets={}
    for jid in dict.fromkeys(ids):
        job=jobs.get(jid)
        if not job or job.get("state")!="ready" or not job.get("file"):
            raise HTTPException(409,"This download is no longer ready.")
        media=Path(job["file"])
        if not media.is_file():
            raise HTTPException(404,"The converted media is no longer available.")
        if not job.get("media_generation"):
            job["media_generation"]=uuid.uuid4().hex
            try:save_job(jid,True)
            except (OSError,sqlite3.OperationalError):
                log.warning("Could not persist download generation")
        targets[jid]={"generation":job["media_generation"],"bytes":media.stat().st_size}
    return targets


def create_download_receipt(ids,route):
    with mutex:
        if len(download_receipts)>=4096:
            raise HTTPException(503,"Too many pending downloads. Please try again shortly.")
        token=secrets.token_urlsafe(32)
        key=receipt_key(token)
        record={"route":route,"jobs":receipt_targets(ids),"status":"pending",
                "bytes":None,"created":time.time()}
        download_receipts[key]=record
        persist_download_receipt(key,record)
        return token


def start_download_receipt(ids,route,token=None):
    with mutex:
        if token is None:
            token=create_download_receipt(ids,route)
        key=receipt_key(token)
        record=download_receipts.get(key)
        if (not record or record.get("route")!=route or
            record.get("jobs")!=receipt_targets(ids)):
            raise HTTPException(409,"This download receipt does not match the selected files.")
        if record.get("status") in ("streaming","confirmed"):
            raise HTTPException(409,"This download is already transferring or was already confirmed.")
        record.update(status="streaming",bytes=None)
        persist_download_receipt(key,record)
        return token


def finish_download_receipt(token,complete,byte_count):
    with mutex:
        key=receipt_key(token)
        record=download_receipts.get(key)
        if not record or record.get("status")!="streaming":return
        record.update(status="complete" if complete else "pending",
                      bytes=byte_count if complete else None)
        persist_download_receipt(key,record)


class DownloadStreamingResponse(StreamingResponse):
    """Release a transfer even if the client disconnects before its first byte.

    A generator's finally block never runs if iteration never starts. Keep the
    reservation tied to the ASGI response lifecycle instead, including failures
    while sending the headers. The cleanup callback runs at most once.
    """
    def __init__(self,content,*,finish,**kwargs):
        super().__init__(content,**kwargs)
        self._download_source=content
        self._download_finish=finish
        self._download_finalized=False

    async def __call__(self,scope,receive,send):
        sent=False
        try:
            await super().__call__(scope,receive,send)
            sent=True
        finally:
            try:
                self._download_source.close()
            except ValueError:
                # A cancelled threadpool read can still be unwinding. Its
                # generator will close normally; release the reservation now.
                pass
            finally:
                with mutex:
                    finalize=not self._download_finalized
                    self._download_finalized=True
                if finalize:
                    self._download_finish(sent)


def finish_downloads(ids,completed):
    affected_batches=set()
    with mutex:
        for jid in set(ids):
            if completed:completed_transfers.add(jid)
            transfer_refs[jid]=max(0,transfer_refs[jid]-1)
            if transfer_refs[jid]:continue
            transfer_refs.pop(jid,None)
            if jid not in completed_transfers:continue
            completed_transfers.discard(jid)
            job=jobs.get(jid)
            if not job or job.get("state")!="ready":continue
            if job.get("batch_id"):affected_batches.add(job["batch_id"])
            shutil.rmtree(MEDIA/jid,ignore_errors=True)
            if (MEDIA/jid).exists():
                log.warning("Could not delete confirmed download %s",jid)
                continue
            job.update(state="downloaded",file=None,
                       message="Downloaded · server copy deleted",ended=time.time())
            try:save_job(jid,True)
            except (OSError,sqlite3.OperationalError):
                log.warning("Could not persist downloaded job metadata")
    if completed:
        restarted=False
        for bid in affected_batches:
            if resume_batch_if_space(bid):
                restarted=True
                break
        if not restarted:
            resume_waiting_batch()

def stream_file_after_download(path,filename,media_type,jid,batch_id=None,receipt=None):
    """Stream media; delete only after its completed-save receipt is confirmed."""
    size=path.stat().st_size
    if batch_id:begin_batch_transfer(batch_id,"manual")
    try:token=start_download_receipt([jid],"/api/download/"+jid,receipt)
    except Exception:
        if batch_id:end_batch_transfer(batch_id)
        raise
    reserve_downloads([jid])
    complete=False
    byte_count=0
    def content():
        nonlocal complete,byte_count
        with path.open("rb") as src:
            while True:
                part=src.read(1024*1024)
                if not part:
                    complete=True
                    break
                byte_count+=len(part)
                yield part
    def finish(sent):
        with mutex:
            try:finish_downloads([jid],False)
            finally:
                if batch_id:end_batch_transfer(batch_id)
            finish_download_receipt(token,sent and complete and byte_count==size,byte_count)
    return DownloadStreamingResponse(content(),finish=finish,media_type=media_type,
        headers={"Content-Disposition":'attachment; filename="'+filename+'"',
                 "X-ClipConvert-Receipt":token,"X-ClipConvert-Confirm":"/api/downloads/confirm",
                 "Content-Length":str(size),"Cache-Control":"no-store"})

def save_job(jid,force=False):
    job=jobs.get(jid)
    if not job:return
    now=time.time()
    last=_last_saved.get(jid,0)
    if force or now-last>2:
        STORE.put("job",jid,job)
        _last_saved[jid]=now


class StoragePaused(Exception):
    """A batch needs a download to release temporary storage; not a failed job."""


def storage_error(message):
    content=str(message or "").lower()
    return any(term in content for term in ("storage full","storage is full",
        "not enough storage","disk full","no space left","temporary storage"))


def pause_if_low_capacity(jid,required_mb):
    if free_storage_mb() >= required_mb:
        return
    with mutex:
        item=jobs.get(jid)
        if item and item.get("batch_id"):
            raise StoragePaused("Download completed videos to free space; conversion will resume automatically.")
    raise ValueError("Not enough storage for this video. Download completed media and retry.")


class ConversionStopped(Exception):
    """A user-requested stop, not a failed conversion."""


def is_stopping(jid):
    with mutex:
        job=jobs.get(jid)
        return not job or bool(job.get("cancel_requested")) or job.get("state")=="cancelled"


def require_running(jid):
    if is_stopping(jid):
        raise ConversionStopped("Conversion stopped by user")


def change(jid,**kwargs):
    with mutex:
        if jid in jobs:
            if jobs[jid].get("cancel_requested") and kwargs.get("state") in ("ready","working"):
                raise ConversionStopped("Conversion stopped by user")
            if jobs[jid].get("state")=="cancelled" and kwargs.get("state")!="cancelled":
                return
            previous=jobs[jid].get("state")
            jobs[jid].update(kwargs)
            current=jobs[jid].get("state")
            if current=="ready" and previous!="ready":
                jobs[jid]["media_generation"]=uuid.uuid4().hex
            if current in ("ready","error") and current!=previous:
                category="converted" if current=="ready" else "failed"
                STORE.increment(category)
                STORE.increment(jobs[jid].get("format","unknown")+"_"+category)
            save_job(jid,force=("state" in kwargs and kwargs["state"]!=previous)
                     or kwargs.get("state") in ("ready","error"))

def reclaim_unused_archives():
    """Remove legacy ZIP copies but preserve all converted media files."""
    cutoff=time.time()-300
    for folder in MEDIA.iterdir():
        if not folder.is_dir():
            continue
        if folder.name.startswith("batch-"):
            candidates=[folder/"all-videos.zip",*folder.glob("build-*.tmp")]
        elif re.fullmatch(r"[a-f0-9]{32}",folder.name):
            candidates=[folder/"organized.zip",*folder.glob("organized-*.tmp")]
        else:
            continue
        for file in candidates:
            try:
                if file.is_file() and file.stat().st_mtime<cutoff:
                    file.unlink()
            except OSError:
                log.warning("Legacy ZIP cache cleanup failed")

def cleanup():
    reclaim_unused_archives()
    now=time.time()
    with mutex:
        expired=[k for k,j in jobs.items() if j["state"] in ("ready","downloaded","error","cancelled") and now-j.get("ended",now)>TTL
            and not transfer_refs.get(k)
            and not (j.get("batch_id") in batches and (
                batches[j["batch_id"]].get("state") in ("working","stopping") or
                now-batches[j["batch_id"]].get("ended",now)<=TTL))]
        expired_batches=[bid for bid,b in batches.items()
            if b["state"] in ("complete","partial","failed","stopped") and now-b.get("ended",now)>TTL
            and not any(transfer_refs.get(jid) for jid in b.get("job_ids",[]))]
        # Free expired files FIRST: SQLite writes cannot succeed on a full disk.
        for k in expired:
            shutil.rmtree(MEDIA/k,ignore_errors=True)
        for bid in expired_batches:
            shutil.rmtree(MEDIA/("batch-"+bid),ignore_errors=True)
        # If the shared volume remains exhausted, serve existing downloads
        # without attempting SQLite writes that would fail with HTTP 500.
        if shutil.disk_usage(MEDIA).free < MIN_FREE_MB*1024*1024:
            return
        for k in expired:
            jobs.pop(k,None)
            _last_saved.pop(k,None)
            STORE.drop("job",k)
        for bid in expired_batches:
            batches.pop(bid,None)
            STORE.drop("batch",bid)
        for key,record in list(download_receipts.items()):
            if now-record.get("created",now)>TTL and record.get("status")!="streaming":
                download_receipts.pop(key,None)
                STORE.drop("download_receipt",key)
        for bucket in (contact_quota,):
            for ip in list(bucket):
                old_values=bucket[ip]
                bucket[ip]=[t for t in old_values if now-t<86400]
                kind="contact_quota"
                if not bucket[ip]:
                    bucket.pop(ip,None)
                    STORE.drop(kind,ip)
                elif len(bucket[ip])!=len(old_values):
                    STORE.put(kind,ip,bucket[ip])
    # Support submissions are private and have a defined retention window.
    STORE.prune("contact",90*86400)


def ensure_disk_space():
    try:
        if shutil.disk_usage(MEDIA).free < MIN_FREE_MB*1024*1024:
            raise HTTPException(503,"Temporary storage is full. Please try again later.")
    except OSError as exc:
        raise HTTPException(503,"Media storage is unavailable.") from exc


def restore_jobs():
    """Resume incomplete jobs after a deploy/restart; preserve completed files."""
    with mutex:
        resume_batches=[]
        standalone=[]
        for jid,j in list(jobs.items()):
            if j.get("state")=="ready" and not Path(j.get("file","/nonexistent")).is_file():
                j.update(state="error",error="File was not retained after restart.",
                         message="Download expired",ended=time.time())
                save_job(jid,True)
            elif j.get("state") in ("working","queued","receiving"):
                if j.get("cancel_requested"):
                    j.update(state="cancelled",message="Stopped by user",ended=time.time())
                    save_job(jid,True)
                    continue
                if j.get("state")=="receiving":
                    j.update(state="error",error="Upload was interrupted. Please upload again.",
                             message="Upload interrupted",ended=time.time())
                    save_job(jid,True)
                elif not j.get("batch_id"):
                    standalone.append((jid,j))
        for bid,b in batches.items():
            if b.get("stop_requested") or b.get("state")=="stopping":
                b.update(state="stopped",message="Stopped by user",ended=time.time())
                STORE.put("batch",bid,b)
            elif b.get("state")=="working":
                resume_batches.append(bid)
    for jid,j in standalone:
        vid=j.get("video_id")
        if vid:
            threading.Thread(target=run_queued_conversion,
                args=(jid,vid,j["format"],j["quality"]),daemon=True).start()
        elif j.get("upload_extension") and (MEDIA/jid/("source"+j["upload_extension"])).exists():
            threading.Thread(target=run_queued_upload,
                args=(jid,j["upload_extension"],j.get("title") or "Upload",
                      j["format"],j["quality"]),daemon=True).start()
        else:
            change(jid,state="error",error="Source is no longer available. Please retry.",
                   message="Conversion interrupted",ended=time.time())
    for bid in resume_batches:
        threading.Thread(target=convert_batch,args=(bid,),daemon=True).start()


def purge_previously_saved_media_once():
    """One-time owner-authorized cleanup of pre-existing completed downloads.

    Never touch files belonging to an actively processing batch. Keep job
    metadata (marked downloaded), so historical progress isn't lost.
    """
    if _env("PURGE_PREVIOUS_READY_ONCE")!="1":
        return
    marker=MEDIA/".legacy-ready-purged-20261110"
    if marker.exists():
        return
    with mutex:
        for jid,job in list(jobs.items()):
            if job.get("state")!="ready" or transfer_refs.get(jid):
                continue
            batch=batches.get(job.get("batch_id"))
            if batch and batch.get("state")=="working":
                continue
            shutil.rmtree(MEDIA/jid,ignore_errors=True)
            job.update(state="downloaded",file=None,
                       message="Previously saved · server copy deleted",
                       ended=time.time())
            try:
                save_job(jid,True)
            except (OSError,sqlite3.OperationalError):
                log.warning("Could not persist purged legacy media")
    marker.touch()

def reclaim_interrupted_video_parts():
    """Only remove non-completed YouTube job fragments after a process restart.

    Ready media and any uploaded source are left intact. A restarted job can
    retrieve its source again; stale fragment/merge files consume scarce space.
    """
    with mutex:
        interrupted=[jid for jid,job in jobs.items()
                     if job.get("video_id") and job.get("state") in ("working","queued")]
    for jid in interrupted:
        shutil.rmtree(MEDIA/jid,ignore_errors=True)

@app.on_event("startup")
def resume_persistent_jobs():
    purge_previously_saved_media_once()
    reclaim_interrupted_video_parts()
    try:
        cleanup()
    except (OSError, sqlite3.OperationalError):
        log.exception("Startup maintenance deferred by storage pressure")
    if shutil.disk_usage(MEDIA).free < MIN_FREE_MB*1024*1024:
        # On restart, never turn a lack of disk space into failed video jobs.
        # Persist a recoverable paused state, retaining all completed media.
        with mutex:
            for batch in batches.values():
                if batch.get("state")!="working":
                    continue
                for jid in batch["job_ids"]:
                    job=jobs.get(jid)
                    if job and job.get("state") in ("working","queued"):
                        job.update(state="paused",progress=0,error=None,
                                   message="Waiting for downloads to release storage.",
                                   ended=time.time())
                        try:save_job(jid,True)
                        except (OSError,sqlite3.OperationalError):
                            log.warning("Unable to persist paused media job during storage pressure")
                batch.update(state="paused",
                             message="Storage nearly full; download available videos to resume.",
                             ended=time.time())
                try:STORE.put("batch",batch["id"],batch)
                except (OSError,sqlite3.OperationalError):
                    log.warning("Unable to persist paused batch during storage pressure")
        return
    restore_jobs()


maintenance_stop=threading.Event()
maintenance_thread=None

def janitor():
    while not maintenance_stop.wait(60):
        try:
            cleanup()
            if free_storage_mb()>=BATCH_MP4_WORKSPACE_MB:
                resume_waiting_batch()
            flush_contact_notifications()
        except (OSError, sqlite3.OperationalError):
            log.exception("Storage maintenance deferred until space is available")

@app.on_event("startup")
def start_maintenance():
    global maintenance_thread
    maintenance_stop.clear()
    maintenance_thread=threading.Thread(target=janitor,daemon=True,name="clipconvert-media-cleanup")
    maintenance_thread.start()

@app.on_event("shutdown")
def stop_maintenance():
    maintenance_stop.set()
    if maintenance_thread:
        maintenance_thread.join(timeout=2)


class ConvertRequest(BaseModel):
    url:str=Field(min_length=1,max_length=2048)
    format:Literal["mp3","mp4"]="mp3"
    quality:int=0
    rights_confirmed:bool=False

class BatchRequest(BaseModel):
    links:list[str]=Field(min_length=2,max_length=MAX_BATCH_LINKS)
    format:Literal["mp3","mp4"]="mp3"
    quality:int=0
    rights_confirmed:bool=False


class ContactRequest(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    email:str=Field(min_length=3,max_length=254)
    message:str=Field(min_length=8,max_length=3000)


class CopyrightRequest(BaseModel):
    name:str=Field(min_length=2,max_length=120)
    email:str=Field(min_length=3,max_length=254)
    work:str=Field(min_length=8,max_length=1200)
    material_url:str=Field(min_length=8,max_length=2048)
    details:str=Field(min_length=8,max_length=3000)
    signature:str=Field(min_length=2,max_length=120)
    good_faith:bool=False
    accuracy:bool=False


class ContactStatusRequest(BaseModel):
    status:Literal["new","reviewed","closed"]

def quality_label(path:Path,fmt:str)->str|None:
    """Report the actual produced file's video height or MP3 bitrate."""
    try:
        probe=subprocess.run(
            ["ffprobe","-v","error","-show_entries","stream=codec_type,height,bit_rate",
             "-of","json",str(path)],capture_output=True,text=True,timeout=20)
        if probe.returncode: return None
        streams=json.loads(probe.stdout).get("streams",[])
        if fmt=="mp4":
            stream=next((s for s in streams if s.get("codec_type")=="video"),None)
            return str(stream["height"])+"p" if stream and stream.get("height") else None
        stream=next((s for s in streams if s.get("codec_type")=="audio"),None)
        bitrate=int((stream or {}).get("bit_rate") or 0)//1000
        return str(bitrate)+" kbps" if bitrate else None
    except (OSError,ValueError,TypeError,subprocess.TimeoutExpired):
        return None



def mp4_audio_info(path:Path)->dict:
    """Inspect real streams, not just the MP4 extension."""
    probe=subprocess.run(
        ["ffprobe","-v","error","-show_entries",
         "stream=codec_type,codec_name,channels,sample_rate",
         "-of","json",str(path)],
        capture_output=True,text=True,timeout=30,check=False)
    if probe.returncode!=0:
        raise ValueError("The video file could not be inspected for sound.")
    streams=json.loads(probe.stdout).get("streams",[])
    if not any(stream.get("codec_type")=="video" for stream in streams):
        raise ValueError("The completed MP4 is missing its video track.")
    audio=next((stream for stream in streams
                if stream.get("codec_type")=="audio" and int(stream.get("channels") or 0)>0),None)
    if not audio:
        raise ValueError("The MP4 has no audio track. Please check whether the source video contains sound.")
    return audio


def ensure_mp4_audio(path:Path)->dict:
    """Make MP4 sound widely compatible without recompressing the video.

    YouTube's highest-quality audio is frequently Opus. Opus in an MP4
    container plays silently on some devices. Preserve 4K video untouched,
    but convert non-AAC or multichannel audio to stereo AAC.
    """
    audio=mp4_audio_info(path)
    codec=audio.get("codec_name")
    channels=int(audio.get("channels") or 0)
    if codec!="aac" or channels>2:
        temp=path.with_name(path.stem+"-aac"+path.suffix)
        try:
            command=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",
                     "-i",str(path),"-map","0:v:0","-map","0:a:0",
                     "-c:v","copy","-c:a","aac","-b:a","256k","-ar","48000",
                     "-ac","2","-movflags","+faststart",str(temp)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=900,check=False)
            if result.returncode!=0 or not temp.is_file() or temp.stat().st_size<1024:
                log.warning("MP4 AAC repair failed: %s",result.stderr[-700:])
                raise ValueError("The video's audio could not be made compatible with MP4.")
            if temp.stat().st_size>FILE_LIMIT:
                raise ValueError("The MP4 exceeds the maximum download size.")
            verified=mp4_audio_info(temp)
            if verified.get("codec_name")!="aac":
                raise ValueError("The audio could not be encoded as AAC.")
            temp.replace(path)
            audio=verified
        finally:
            temp.unlink(missing_ok=True)
    # Decode audio samples to catch corrupt or unreadable audio tracks,
    # without decoding/re-encoding the video stream.
    playback=subprocess.run(
        ["ffmpeg","-nostdin","-hide_banner","-v","error","-xerror",
         "-i",str(path),"-map","0:a:0","-t","3","-f","null","-"],
        stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,
        timeout=45,check=False)
    if playback.returncode!=0:
        raise ValueError("The MP4 audio track could not be decoded correctly.")
    return {"audio_codec":"aac","audio_channels":int(audio.get("channels") or 2)}


def youtube_output_options(fmt:str,quality:int)->dict:
    """Pick best available streams for Auto (0), or enforce a user-selected cap."""
    if fmt=="mp3":
        bitrate=320 if quality==0 else quality
        return {"format":"bestaudio/best",
                "postprocessors":[{"key":"FFmpegExtractAudio",
                                   "preferredcodec":"mp3",
                                   "preferredquality":str(bitrate)}]}
    if quality==0:
        # Match yt-dlp's default best-video-plus-best-audio selection.
        # No height cap: may select 1440p, 2160p, or higher source video.
        return {"format":"bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
                "format_sort":["res","fps","hdr:12","vcodec","acodec"],
                "merge_output_format":"mp4"}
    cap=str(quality)
    return {"format":("bestvideo[ext=mp4][height<="+cap+"]+bestaudio[ext=m4a]/"
                      "bestvideo[height<="+cap+"]+bestaudio/"
                      "best[height<="+cap+"]"),
            "merge_output_format":"mp4"}



def youtube_access_challenge(exc:Exception)->bool:
    """Only retry another public client/network family for access challenges."""
    reason=str(exc).lower()
    return any(term in reason for term in (
        "sign in to confirm", "not a bot", "bot verification",
        "this app is not supported", "not available on this app",
        "http error 429", "too many requests"))


def conversion_error(url:str,exc:Exception)->dict:
    """Explain source failures without leaking yt-dlp internals or guessing privacy.

    Facebook's current extractor distinguishes missing public media from age
    and login requirements. Retrying those unchanged links cannot fix access;
    temporary network and unclassified extraction failures remain retryable.
    """
    reason=str(exc).lower()
    if is_facebook_source(url) and isinstance(exc,yt_dlp.utils.DownloadError):
        if "age-restricted" in reason or "age restricted" in reason:
            return {"error":"Facebook requires age verification for this video. Upload the original media file to convert it here.",
                    "error_code":"facebook_age_restricted","retryable":False}
        if any(term in reason for term in (
                "login required", "log in to continue", "you must log in",
                "only available for registered users",
                "requires authentication", "content requires authentication",
                "video is private", "private video")):
            return {"error":"Facebook requires sign-in to access this video. ClipConvert can read publicly accessible videos; upload the original media file to convert this one.",
                    "error_code":"facebook_login_required","retryable":False}
        if any(term in reason for term in (
                "no video found", "video is not available", "video unavailable",
                "video has been removed", "video does not exist")):
            return {"error":"Facebook did not make this video's media available to the converter. It may still play in your Facebook browser. Upload the original media file to convert it here.",
                    "error_code":"facebook_video_unavailable","retryable":False}
        if "cannot parse data" in reason:
            return {"error":"Facebook did not provide readable video information for this link. Check that the video is available to everyone, or upload the original media file.",
                    "error_code":"facebook_metadata_unavailable","retryable":True}
        if any(term in reason for term in (
                "timed out", "timeout", "connection reset", "connection refused",
                "network is unreachable", "temporary failure", "too many requests",
                "http error 429", "http error 500", "http error 502",
                "http error 503", "http error 504")):
            return {"error":"Facebook is temporarily unavailable to the converter. Wait a moment and retry this video.",
                    "error_code":"facebook_temporary_error","retryable":True}
    if is_youtube_source(url) and youtube_access_challenge(exc):
        return {"error":("YouTube is requiring sign-in verification from this server. "
                         "This link cannot be converted here right now. If you have the media file, "
                         "choose Upload File to convert it instead."),
                "error_code":"youtube_verification_required","retryable":True}
    return {"error":str(exc) if isinstance(exc,ValueError) else "Conversion failed. This video may be restricted or temporarily unavailable.",
            "error_code":"conversion_failed","retryable":True}


def fetch_public_video_info(url:str,opts:dict,fmt:str,quality:int,notify=None)->tuple[dict,dict]:
    """Resolve a public YouTube video with bounded, ordinary client fallbacks.

    The first attempt preserves Railway's previously successful IPv6 address.
    If both public playback clients reject that address, try IPv4, where it is
    available. Never use cookies, account credentials, paid proxies or tokens.
    """
    preferred=opts.get("source_address","0.0.0.0")
    other="0.0.0.0" if preferred=="::" else "::"
    addresses=[preferred]
    if _env("YOUTUBE_IP_FALLBACK","1")=="1":
        addresses.append(other)
    # Avoid rapid requests that may trigger extra rate limiting.
    profiles=(None,("tv","web_safari"))
    last_error=None
    for address in addresses:
        for clients in profiles:
            if notify:
                notify("Checking available video formats…")
            check_opts={**opts,**youtube_output_options(fmt,quality),
                        "source_address":address}
            check_opts.pop("extractor_args",None)
            if clients:
                check_opts["extractor_args"]={
                    "youtube":{"player_client":list(clients)}}
            try:
                if notify:
                    notify("Checking available video formats…")
                with yt_dlp.YoutubeDL(check_opts) as extractor:
                    info=extractor.extract_info(url,download=False)
                if not info:
                    raise ValueError("No usable video metadata was returned.")
                final_opts={"source_address":address}
                if clients:
                    final_opts["extractor_args"]={
                        "youtube":{"player_client":list(clients)}}
                return info,final_opts
            except yt_dlp.utils.DownloadError as exc:
                if not youtube_access_challenge(exc):
                    raise
                last_error=exc
                # No specific URL or account data is added to public logs.
                log.info("YouTube public playback challenged; address_family=%s profile=%s",
                         "ipv6" if address=="::" else "ipv4",
                         "alternate" if clients else "default")
                if clients:
                    time.sleep(1)
    if last_error:
        raise last_error
    raise ValueError("Could not retrieve public video information.")


def convert(jid,vid,fmt,quality):
    directory=MEDIA/jid; directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    url=vid if str(vid).startswith("https://") else "https://www.youtube.com/watch?v="+vid
    try:
        require_running(jid)
        ensure_disk_space()
        pause_if_low_capacity(jid,BATCH_MP4_WORKSPACE_MB if fmt=="mp4" else MIN_FREE_MB+200)
        change(jid,state="working",progress=3,message="Checking video…",
               error=None,error_code=None,retryable=True)
        opts={"source_address":"::" if _env("PREFER_IPV6")=="1" else "0.0.0.0","js_runtimes":{"node":{}},"quiet":True,"no_warnings":True,"noplaylist":True,"ignoreerrors":False,
              "cachedir":False,"socket_timeout":20,"retries":2,"fragment_retries":2,
              "skip_unavailable_fragments":False,"keep_fragments":False,"hls_prefer_native":True,
              "max_filesize":FILE_LIMIT,
              "concurrent_fragment_downloads":min(8,max(1,int(_env("DOWNLOAD_FRAGMENTS","6")))),
              "outtmpl":str(directory/"%(id)s.%(ext)s"),"restrictfilenames":True}
        # Resolve once, fall back to the other IP family only when the
        # preferred public access path is challenged by YouTube.
        info,access_opts=fetch_source_info(
            url,opts,fmt,quality,
            notify=lambda message:(require_running(jid),change(jid,message=message)))
        require_running(jid)
        opts.update(access_opts)
        if not info or info.get("is_live") or info.get("live_status") in ("is_live","is_upcoming"):
            raise ValueError("Live videos can only be converted after they end.")
        duration=positive(info.get("duration"))
        if not duration:
            raise ValueError("Video duration could not be verified.")
        if duration>DURATION_LIMIT[fmt]:
            raise ValueError("The maximum "+fmt.upper()+" video length is "+str(DURATION_LIMIT[fmt]//60)+" minutes.")
        plan=plan_source(info,directory,FILE_LIMIT,quality=quality,
                         reserve_bytes=MIN_FREE_MB*1048576) if fmt=="mp4" else None
        if plan:opts["max_filesize"]=plan.source_limit
        change(jid,title=str(info.get("title") or source_default_title(url))[:180],
               thumbnail=(str(info.get("thumbnail") or "")[:2048] if is_facebook_source(url) else source_thumbnail(url)),
               duration=int(duration),progress=10,message="Preparing conversion…")
        def progress(x):
            require_running(jid)
            if x.get("status")=="downloading":
                pause_if_low_capacity(jid,MIN_FREE_MB+100)
                if plan:check_download_space(directory,plan,reserve_bytes=MIN_FREE_MB*1048576)
                downloaded=x.get("downloaded_bytes") or 0
                if downloaded>FILE_LIMIT: raise ValueError("Source file is too large.")
                total=x.get("total_bytes") or x.get("total_bytes_estimate") or 0
                percent=min(88,10+int(75*downloaded/total)) if total else 35
                change(jid,progress=percent,message="Downloading media…")
            elif x.get("status")=="finished":
                change(jid,progress=89,message="Download complete. Preparing media…")
        def postprocess_progress(x):
            require_running(jid)
            if x.get("status")=="started":
                if plan:
                    check_download_space(directory,plan,reserve_bytes=MIN_FREE_MB*1048576)
                    details=x.get("info_dict") or {}
                    inputs=details.get("__files_to_merge") or [details.get("filepath")]
                    copy_bytes=sum(Path(path).stat().st_size for path in inputs if path and Path(path).is_file())
                    pause_if_low_capacity(jid,MIN_FREE_MB+(copy_bytes+1048575)//1048576)
                change(jid,progress=90,message="Merging video and audio…")
            elif x.get("status")=="finished":
                change(jid,progress=94,message="Verifying finished media…")
        options={**opts,"progress_hooks":[progress],
                 "postprocessor_hooks":[postprocess_progress],
                 **youtube_output_options(fmt,quality)}
        # process_info downloads the selected formats without repeating extraction.
        with yt_dlp.YoutubeDL(options) as ydl:
            if plan:apply_plan(ydl,info,plan)
            ydl.process_info(info)
        require_running(jid)
        completed=Path(info["filepath"]) if info.get("filepath") else None
        if (completed is None or completed.is_symlink() or completed.suffix!="."+fmt
                or completed.resolve().parent!=directory.resolve() or not completed.is_file()):
            raise ValueError("The source did not produce one complete media file.")
        files=[completed]
        if files[0].stat().st_size>FILE_LIMIT: raise ValueError("Converted file is too large.")
        change(jid,progress=96,message="Checking audio compatibility…")
        if fmt=="mp4":
            audio_details=mp4_audio_info(files[0])
            # A valid AAC source needs no second copy. Re-encoding Opus audio
            # requires space for another full-size MP4 while preserving quality.
            if audio_details.get("codec_name")!="aac" or int(audio_details.get("channels") or 0)>2:
                required=MIN_FREE_MB+max(1,(files[0].stat().st_size+1048575)//1048576)
                pause_if_low_capacity(jid,required)
        audio_meta=ensure_mp4_audio(files[0]) if fmt=="mp4" else {}
        verify_complete_media(files[0],duration,video=fmt=="mp4",audio=True)
        require_running(jid)
        change(jid,state="ready",progress=100,message="Ready to download",file=str(files[0]),
               actual_quality=quality_label(files[0],fmt),**audio_meta,ended=time.time())
    except StoragePaused as exc:
        shutil.rmtree(directory,ignore_errors=True)
        change(jid,state="paused",progress=0,message=str(exc),error=None,ended=time.time())
        return
    except Exception as exc:
        # Remove incomplete video files before writing the failure to SQLite.
        # Otherwise a filled media volume also makes job status persistence fail.
        shutil.rmtree(directory,ignore_errors=True)
        if is_stopping(jid) or isinstance(exc,ConversionStopped):
            change(jid,state="cancelled",message="Stopped by user",progress=0,
                   error=None,ended=time.time())
            return
        log.warning("Job %s failed: %s",jid,type(exc).__name__)
        change(jid,state="error",progress=0,message="Conversion failed",
               **conversion_error(url,exc),ended=time.time())

@app.middleware("http")
async def headers(request:Request,call_next):
    # Reject oversized browser uploads before Starlette parses/spools the
    # multipart payload. Enforce actual bytes again inside the upload handler.
    if request.url.path=="/api/upload" and request.method=="POST":
        raw=request.headers.get("content-length","")
        if raw.isdecimal() and int(raw)>MAX_UPLOAD_BYTES+1048576:
            return Response('{"detail":"Upload exceeds the 100 MB limit."}',
                            status_code=413,media_type="application/json",
                            headers={"Cache-Control":"no-store"})
    result=await call_next(request)
    result.headers["X-Content-Type-Options"]="nosniff"
    result.headers["X-Frame-Options"]="DENY"
    result.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    result.headers["Permissions-Policy"]="camera=(),microphone=(),geolocation=()"
    result.headers["Content-Security-Policy"]="frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'"
    if request.url.scheme=="https" or _env("SITE_URL","").startswith("https://"):
        result.headers["Strict-Transport-Security"]="max-age=31536000"
    if request.url.path.startswith(("/api/","/admin")):
        result.headers["X-Robots-Tag"]="noindex, nofollow"
    if request.method=="GET" and not request.url.path.startswith(("/api/","/assets/","/admin")):
        if not verified_session(request):
            sid=uuid.uuid4().hex
            cookie=sid+"."+session_signature(sid)
            result.set_cookie(SESSION_COOKIE,cookie,max_age=86400*30,httponly=True,
                              secure=_env("SITE_URL","").startswith("https://"),
                              samesite="lax")
    if request.url.path.startswith("/api/") or request.url.path=="/assets/main.js": result.headers["Cache-Control"]="no-store"
    return result

@app.get("/api/health")
def health():
    free_mb=round(shutil.disk_usage(MEDIA).free/1024/1024)
    storage_ready=STORE.path.is_file()
    ffmpeg_ready=bool(shutil.which("ffmpeg"))
    return {"status":"ok" if (storage_ready and ffmpeg_ready and free_mb>=MIN_FREE_MB) else "degraded",
            "ffmpeg":ffmpeg_ready,
            "storage_ready":storage_ready,
            "storage_free_mb":free_mb,
            "yt_dlp":yt_dlp.version.__version__,
            "youtube_ip_fallback":_env("YOUTUBE_IP_FALLBACK","1")=="1",
            "features":["upload","youtube","thumbnail","best_quality_auto",
                        "organized_folders","parallel_fragments","batch_links",
                        "aac_mp4_audio","durable_jobs","contact_inbox","retry","browser_autosave","facebook_public_videos","facebook_error_details","standalone_download_retry","confirmed_download_cleanup"]}


def run_queued_conversion(jid:str,vid:str,fmt:str,quality:int)->None:
    # Shared slots keep individual and batch jobs within the same CPU limit.
    with conversion_slots:
        if is_stopping(jid):
            return
        convert(jid,vid,fmt,quality)


def run_queued_upload(jid:str,extension:str,name:str,fmt:str,quality:int)->None:
    with conversion_slots:
        if is_stopping(jid):
            return
        convert_upload(jid,extension,name,fmt,quality)


def free_storage_mb():
    try:
        return round(shutil.disk_usage(MEDIA).free/1024/1024)
    except OSError:
        return 0

def public_batch(batch:dict)->dict:
    with mutex:
        items=[public(jobs[jid]) for jid in batch["job_ids"] if jid in jobs]
        done=sum(i["state"] in ("ready","downloaded","error","cancelled") for i in items)
        paused=sum(i["state"]=="paused" for i in items)
        successes=sum(i["state"] in ("ready","downloaded") for i in items)
        available=sum(i["state"]=="ready" for i in items)
        result={"id":batch["id"],"state":batch["state"],"format":batch["format"],
                "quality":batch["quality"],"total":len(batch["job_ids"]),
                "processed":done,"succeeded":successes,"failed":sum(i["state"]=="error" for i in items),
                "retryable_failed":sum(jobs[jid]["state"]=="error" and jobs[jid].get("retryable",True)
                                       and int(jobs[jid].get("retry_count",0))<2
                                       for jid in batch["job_ids"] if jid in jobs),
                "cancelled":sum(i["state"]=="cancelled" for i in items),
                "paused":paused,
                "workspace_required_mb":BATCH_MP4_WORKSPACE_MB if batch["format"]=="mp4" else MIN_FREE_MB+200,
                "items":items,"message":batch.get("message",""),
                "available":available,
                "storage_free_mb":free_storage_mb(),
                "download_url":None}
        if available:
            result["download_url"]="/api/batches/"+batch["id"]+"/download"
        return result


def convert_batch(batch_id:str)->None:
    """Process a bounded batch, preserving individual job and failure status."""
    with mutex:
        batch=batches.get(batch_id)
        if not batch:return
        if not batch.get("stop_requested"):
            batch["state"]="working"
        STORE.put("batch",batch_id,batch)
        ids=list(batch["job_ids"])
        fmt=batch["format"]
        quality=batch["quality"]
        pairs=[(jid,jobs[jid]["video_id"]) for jid in ids
               if jid in jobs and jobs[jid]["state"] not in ("ready","downloaded","error","cancelled")
               and not jobs[jid].get("cancel_requested")]
    try:
        if fmt=="mp4":
            # Limit workspace to one 4K file and its AAC conversion at a time.
            for jid,vid in pairs:
                with mutex:
                    if batches.get(batch_id,{}).get("stop_requested"):
                        break
                if free_storage_mb()<BATCH_MP4_WORKSPACE_MB:
                    change(jid,state="paused",progress=0,error=None,
                           message="Waiting for completed downloads to free storage.")
                    break
                run_queued_conversion(jid,vid,fmt,quality)
                with mutex:
                    if jobs.get(jid,{}).get("state")=="paused":
                        break
        else:
            with ThreadPoolExecutor(max_workers=min(2,MAX_ACTIVE),
                                    thread_name_prefix="clip-batch") as executor:
                futures=[executor.submit(run_queued_conversion,jid,vid,fmt,quality)
                         for jid,vid in pairs]
                for future in as_completed(futures):
                    future.result()
    except Exception:
        log.exception("Batch conversion crashed")
    finally:
        with mutex:
            now=time.time()
            batch=batches.get(batch_id)
            if not batch:return
            space_pause=(not batch.get("stop_requested") and any(
                jobs.get(jid,{}).get("state")=="paused" or
                (jobs.get(jid,{}).get("state")=="error" and
                 storage_error(jobs[jid].get("error")))
                for jid in ids))
            for jid in ids:
                item=jobs.get(jid)
                if not item:
                    continue
                if space_pause and (item["state"] in ("queued","working","paused") or
                                    (item["state"]=="error" and storage_error(item.get("error")))):
                    item.update(state="paused",error=None,progress=0,
                                message="Waiting for downloaded files to free storage.")
                elif item["state"] not in ("ready","downloaded","error","cancelled","paused"):
                    item.update(state="error",error="This conversion stopped unexpectedly.",
                                progress=0,message="Conversion failed")
                if item["state"] not in ("ready","downloaded"):
                    item["ended"]=now
                save_job(jid,True)
            success=sum(jobs[jid]["state"] in ("ready","downloaded") for jid in ids if jid in jobs)
            batch["state"]=("stopped" if batch.get("stop_requested") else
                            "paused" if space_pause else
                            "complete" if success==len(ids) else "partial" if success else "failed")
            batch["ended"]=now
            batch["message"]=("Stopped by user; completed videos remain downloadable"
                              if batch.get("stop_requested") else
                              "Storage nearly full. Download completed videos to resume automatically."
                              if space_pause else f"{success} of {len(ids)} videos converted")
            STORE.put("batch",batch_id,batch)


@app.post("/api/batches",status_code=202)
def create_batch(payload:BatchRequest,request:Request):
    if not payload.rights_confirmed:
        raise HTTPException(400,"Confirm you have permission to download all videos in this batch.")
    if payload.quality not in QUALITIES[payload.format]:
        raise HTTPException(400,"Choose a supported quality.")
    # Reject invalid inputs atomically and deduplicate canonical source URLs.
    ids=[]
    for link in payload.links:
        try: vid=source_url(link)
        except ValueError as exc: raise HTTPException(400,str(exc)) from exc
        if vid not in ids: ids.append(vid)
    if len(ids)<2:
        raise HTTPException(400,"Add at least two different videos.")
    cleanup()
    ensure_disk_space()
    ip=client_key(request)
    now=time.time()
    with mutex:
        waiting=sum(j["state"] in ("queued","working","receiving") for j in jobs.values())
        if waiting+len(ids)>MAX_QUEUE_JOBS:
            raise HTTPException(503,"The queue is full. Please try again shortly.")
        bid=uuid.uuid4().hex
        jids=[]
        for vid in ids:
            jid=uuid.uuid4().hex
            jids.append(jid)
            jobs[jid]={"id":jid,"state":"queued","progress":0,"message":"Waiting in batch…",
                       "title":source_default_title(vid),"video_id":vid,"source_url":vid,
                       "thumbnail":source_thumbnail(vid),
                       "duration":None,"format":payload.format,"quality":payload.quality,
                       "actual_quality":None,"error":None,"created":now,"batch_id":bid}
        for jid in jids:save_job(jid,True)
        batches[bid]={"id":bid,"state":"working","created":now,
                      "message":"Preparing batch…","job_ids":jids,
                      "format":payload.format,"quality":payload.quality}
        STORE.put("batch",bid,batches[bid])
    threading.Thread(target=convert_batch,args=(bid,),daemon=True,
                     name="batch-"+bid[:8]).start()
    return public_batch(batches[bid])


@app.get("/api/batches/{bid}")
def get_batch(bid:str):
    # No database writes on every status poll.
    with mutex:
        batch=batches.get(bid)
        if not batch: raise HTTPException(404,"This batch has expired or does not exist.")
        return public_batch(batch)


@app.post("/api/jobs/{jid}/stop")
def stop_job(jid:str):
    """Cancel queued work immediately and cooperatively interrupt active media."""
    with mutex:
        job=jobs.get(jid)
        if not job:
            raise HTTPException(404,"This conversion has expired.")
        if job.get("batch_id"):
            raise HTTPException(400,"Use Stop batch to cancel a batch.")
        if job["state"] in ("ready","downloaded","error","cancelled"):
            return public(job)
        job["cancel_requested"]=True
        if job["state"]=="queued":
            job.update(state="cancelled",progress=0,message="Stopped by user",
                       error=None,ended=time.time())
        else:
            job["message"]="Stopping conversion…"
        save_job(jid,True)
        process=active_processes.get(jid)
        if process and process.poll() is None:
            process.terminate()
        return public(job)


@app.post("/api/batches/{bid}/stop")
def stop_batch(bid:str):
    """Stop unfinished batch items, leaving ready/downloaded files untouched."""
    with mutex:
        batch=batches.get(bid)
        if not batch:
            raise HTTPException(404,"This batch has expired.")
        if batch["state"] in ("complete","partial","failed","stopped"):
            return public_batch(batch)
        batch["stop_requested"]=True
        batch["state"]="stopped" if batch.get("ended") else "stopping"
        batch["ended"]=batch.get("ended") or (time.time() if batch["state"]=="stopped" else None)
        batch["message"]="Stopping unfinished videos…"
        for jid in batch["job_ids"]:
            job=jobs.get(jid)
            if not job or job["state"] in ("ready","downloaded","error","cancelled"):
                continue
            job["cancel_requested"]=True
            if job["state"] in ("queued","paused"):
                job.update(state="cancelled",progress=0,message="Stopped by user",
                           error=None,ended=time.time())
            else:
                job["message"]="Stopping conversion…"
            save_job(jid,True)
        STORE.put("batch",bid,batch)
        return public_batch(batch)


@app.post("/api/jobs/{jid}/retry",status_code=202)
def retry_job(jid:str):
    with mutex:
        j=jobs.get(jid)
        if not j: raise HTTPException(404,"This conversion has expired.")
        if j.get("batch_id"):
            raise HTTPException(400,"Use Retry failed videos on the batch instead.")
        if j["state"] not in ("error","downloaded"):
            raise HTTPException(409,"Only failed conversions or completed downloads can be converted again.")
        if not j.get("video_id"):
            raise HTTPException(400,"Upload an original media file again to retry.")
        regenerating=j["state"]=="downloaded"
        if not regenerating and not j.get("retryable",True):
            raise HTTPException(409,j.get("error") or "This source is unavailable. Upload the original media file instead.")
        if not regenerating and int(j.get("retry_count",0))>=2:
            raise HTTPException(429,"This video reached its retry limit.")
        if sum(x["state"] in ("queued","working","receiving") for x in jobs.values())>=MAX_QUEUE_JOBS:
            raise HTTPException(503,"The conversion queue is full.")
        j.update(state="queued",progress=0,error=None,error_code=None,retryable=True,
                 retry_count=0 if regenerating else int(j.get("retry_count",0))+1,
                 actual_quality=None,audio_codec=None,audio_channels=None,
                 message="Converting again…" if regenerating else "Retry queued…",ended=None)
        save_job(jid,True)
    threading.Thread(target=run_queued_conversion,
        args=(jid,j["video_id"],j["format"],j["quality"]),daemon=True).start()
    return public(j)


@app.post("/api/batches/{bid}/retry",status_code=202)
def retry_batch(bid:str):
    with mutex:
        b=batches.get(bid)
        if not b: raise HTTPException(404,"This batch has expired.")
        if b["state"] not in ("failed","partial"):
            raise HTTPException(409,"Only completed batches with failures can be retried.")
        items=[jobs[jid] for jid in b["job_ids"] if jid in jobs and jobs[jid]["state"]=="error"
               and jobs[jid].get("retryable",True) and int(jobs[jid].get("retry_count",0))<2]
        if not items:
            raise HTTPException(409,"No retryable failed videos remain.")
        waiting=sum(j["state"] in ("queued","working","receiving") for j in jobs.values())
        if waiting+len(items)>MAX_QUEUE_JOBS:
            raise HTTPException(503,"The queue is full.")
        for item in items:
            item.update(state="queued",progress=0,error=None,error_code=None,retryable=True,ended=None,
                        retry_count=int(item.get("retry_count",0))+1,
                        message="Retry queued…")
            save_job(item["id"],True)
        b.update(state="working",message="Retrying failed videos…",ended=None)
        STORE.put("batch",bid,b)
        # A previous partial ZIP must not be reused once new items complete.
        (MEDIA/("batch-"+bid)/"all-videos.zip").unlink(missing_ok=True)
    threading.Thread(target=convert_batch,args=(bid,),daemon=True).start()
    return public_batch(b)


def resume_batch_if_space(bid):
    """Automatically continue stopped-for-storage work after successful downloads.

    Storage pauses never consume the ordinary retry counter. Completed work
    remains untouched; external/source failures are not retried automatically.
    """
    with mutex:
        batch=batches.get(bid)
        if not batch or batch.get("stop_requested") or batch["state"] not in ("paused","partial","failed"):
            return False
        candidates=[jobs[jid] for jid in batch["job_ids"] if jid in jobs and (
            jobs[jid]["state"]=="paused" or
            (jobs[jid]["state"]=="error" and storage_error(jobs[jid].get("error"))))]
        if not candidates:
            return False
        required=BATCH_MP4_WORKSPACE_MB if batch["format"]=="mp4" else MIN_FREE_MB+200
        if free_storage_mb()<required:
            return False
        for job in candidates:
            job.update(state="queued",progress=0,error=None,ended=None,
                       message="Storage freed — resuming conversion…")
            save_job(job["id"],True)
        batch.update(state="working",message="Resuming after completed downloads…",ended=None)
        STORE.put("batch",bid,batch)
    threading.Thread(target=convert_batch,args=(bid,),daemon=True,
                     name="batch-resume-"+bid[:8]).start()
    return True


def resume_waiting_batch():
    """Restart one paused batch when storage is free, avoiding a burst of 4K jobs."""
    with mutex:
        candidates=sorted((batch for batch in batches.values()
                           if batch.get("state")=="paused" and not batch.get("stop_requested")),
                          key=lambda batch:batch.get("created",0))
        ids=[batch["id"] for batch in candidates]
    for bid in ids:
        if resume_batch_if_space(bid):
            return True
    return False


@app.post("/api/batches/{bid}/resume")
def resume_paused_batch(bid:str):
    with mutex:
        batch=batches.get(bid)
        if not batch:
            raise HTTPException(404,"This batch has expired.")
        if batch.get("stop_requested"):
            raise HTTPException(409,"This batch was stopped by the user.")
    resumed=resume_batch_if_space(bid)
    with mutex:
        batch=batches[bid]
        if not resumed and batch["state"] in ("paused","partial","failed"):
            required=BATCH_MP4_WORKSPACE_MB if batch["format"]=="mp4" else MIN_FREE_MB+200
            if free_storage_mb()<required:
                raise HTTPException(409,"Download ready videos to free storage before resuming.")
        return public_batch(batch)


def stream_zip(entries:list[tuple[str,Path|str]],filename:str,job_ids=None,batch_id=None,
               receipt=None,receipt_route=None):
    """Create an ordinary ZIP directly over HTTP; never duplicate media on disk.

    ZipFile supports unseekable sinks. The bounded queue gives backpressure so
    large batches use constant RAM, and disconnects stop the producer.
    """
    job_ids=list(job_ids or [])
    if batch_id:begin_batch_transfer(batch_id,"manual")
    try:
        token=start_download_receipt(job_ids,receipt_route or "zip:"+",".join(job_ids),receipt) if job_ids else None
    except Exception:
        if batch_id:end_batch_transfer(batch_id)
        raise
    if job_ids:reserve_downloads(job_ids)
    success=False
    byte_count=0
    closed=threading.Event()
    def chunks():
        nonlocal success,byte_count
        pending=queue.Queue(maxsize=16)
        finished=object()

        class Sink:
            def write(self,data):
                if not data:return 0
                while not closed.is_set():
                    try:
                        pending.put(bytes(data),timeout=0.25)
                        return len(data)
                    except queue.Full:
                        continue
                raise BrokenPipeError("ZIP client disconnected")

            def flush(self):
                pass

        def producer():
            failure=None
            try:
                with zipfile.ZipFile(Sink(),"w",compression=zipfile.ZIP_STORED,
                                     allowZip64=True) as archive:
                    for name,source in entries:
                        if isinstance(source,Path):
                            archive.write(source,arcname=name)
                        else:
                            archive.writestr(name,source)
            except BrokenPipeError:
                return
            except Exception as exc:
                failure=exc
                log.exception("Streaming ZIP download failed")
            finally:
                result=failure if failure is not None else finished
                while not closed.is_set():
                    try:
                        pending.put(result,timeout=0.25)
                        break
                    except queue.Full:
                        continue

        threading.Thread(target=producer,daemon=True,
                         name="zip-download").start()
        try:
            while True:
                part=pending.get()
                if part is finished:
                    success=True
                    return
                if isinstance(part,Exception):
                    raise part
                byte_count+=len(part)
                yield part
        finally:
            closed.set()

    def finish(sent):
        closed.set()
        with mutex:
            try:
                if job_ids:finish_downloads(job_ids,False)
            finally:
                if batch_id:end_batch_transfer(batch_id)
            if token:finish_download_receipt(token,sent and success,byte_count)

    return DownloadStreamingResponse(
        chunks(),finish=finish,media_type="application/zip",
        headers={"Content-Disposition":("attachment; filename=clipconvert.zip; filename*=UTF-8''"+
                 __import__("urllib.parse",fromlist=["quote"]).quote(filename)),
                 **({"X-ClipConvert-Receipt":token,"X-ClipConvert-Confirm":"/api/downloads/confirm"} if token else {}),
                 "Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


@app.get("/api/batches/{bid}/autosave/{jid}")
def stream_batch_autosave(bid:str,jid:str):
    """Stream to a user-selected browser folder without deleting files yet.

    Browser calls autosaved after its writable file handle is successfully
    closed. Stream EOF alone is insufficient evidence that the browser saved it.
    """
    with mutex:
        batch=batches.get(bid)
        job=jobs.get(jid)
        if not batch or not job or jid not in batch["job_ids"] or job["state"]!="ready":
            raise HTTPException(404,"This video is no longer available for automatic saving.")
        media=Path(job["file"])
        token=secrets.token_urlsafe(32)
        begin_batch_transfer(bid,"auto")
        reserve_downloads([jid])
    if not media.is_file():
        try:finish_downloads([jid],False)
        finally:end_batch_transfer(bid)
        raise HTTPException(404,"The completed video is no longer on the server.")
    completed=False
    def chunks():
        nonlocal completed
        with media.open("rb") as source:
            while True:
                data=source.read(1024*1024)
                if not data:
                    completed=True
                    break
                yield data
    def finish(sent):
        try:
            if sent and completed:
                with mutex:
                    current=jobs.get(jid)
                    if current and current["state"]=="ready":
                        current["auto_stream_token"]=token
                        current["auto_streamed_at"]=time.time()
                        try:save_job(jid,True)
                        except (OSError,sqlite3.OperationalError):
                            log.warning("Could not persist completed auto-save transfer")
        finally:
            try:finish_downloads([jid],False)
            finally:end_batch_transfer(bid)
    return DownloadStreamingResponse(chunks(),finish=finish,
        media_type="audio/mpeg" if job["format"]=="mp3" else "video/mp4",
        headers={"Content-Length":str(media.stat().st_size),
                 "X-ClipConvert-Receipt":token,"Cache-Control":"no-store",
                 "X-Content-Type-Options":"nosniff"})


class SaveReceipt(BaseModel):
    token:str=Field(min_length=30,max_length=128)


class DownloadConfirmation(SaveReceipt):
    bytes:int|None=Field(default=None,ge=1)


class DownloadPreparation(BaseModel):
    url:str=Field(min_length=1,max_length=2048)


@app.post("/api/downloads/confirm")
def confirm_download_saved(receipt:DownloadConfirmation):
    """Delete only the exact file generations whose completed save is confirmed."""
    with mutex:
        key=receipt_key(receipt.token)
        record=download_receipts.get(key)
        if not record or record.get("status") not in ("complete","confirmed"):
            raise HTTPException(409,"The download has not completed. Server copies were retained.")
        if receipt.bytes is not None and receipt.bytes!=record.get("bytes"):
            raise HTTPException(409,"The saved file size does not match the completed download. Server copies were retained.")
        ids=list(record["jobs"])
        if record["status"]=="confirmed":
            return {"status":"downloaded","deleted":True,"job_ids":ids}
        for jid,target in record["jobs"].items():
            job=jobs.get(jid)
            if (not job or job.get("media_generation")!=target["generation"] or
                job.get("state") not in ("ready","downloaded")):
                raise HTTPException(409,"This receipt belongs to a different or expired conversion. Server copies were retained.")
            if transfer_refs.get(jid):
                raise HTTPException(409,"A transfer is still active. Confirm the save again when it finishes.")
        finish_downloads(ids,True)
        if not all(jobs.get(jid,{}).get("state")=="downloaded" for jid in ids):
            raise HTTPException(503,"The file was saved, but server cleanup could not finish. Please confirm the save again.")
        record.update(status="confirmed",confirmed_at=time.time())
        persist_download_receipt(key,record)
        return {"status":"downloaded","deleted":True,"job_ids":ids}


def batch_download_snapshot(bid,max_total_mb=0,receipt=None):
    with mutex:
        batch=batches.get(bid)
        if not batch or batch["state"] not in ("working","stopping","paused","complete","partial","stopped"):
            raise HTTPException(404,"The batch archive is not ready or has expired.")
        items=[dict(jobs[jid]) for jid in batch["job_ids"] if jid in jobs]
    ready=[job for job in items if job["state"]=="ready"
           and job.get("file") and Path(job["file"]).is_file()]
    if not ready:raise HTTPException(404,"No completed files are available.")
    if max_total_mb and not 100<=max_total_mb<=4096:
        raise HTTPException(400,"Choose a download part size between 100 and 4096 MB.")
    route="/api/batches/"+bid+"/download"+("?max_total_mb="+str(max_total_mb) if max_total_mb else "")
    if receipt:
        with mutex:
            record=download_receipts.get(receipt_key(receipt))
            if not record or record.get("route")!=route:
                raise HTTPException(409,"This download receipt does not match the selected batch.")
            selected=list(record["jobs"])
        available={job["id"]:job for job in ready}
        if any(jid not in available for jid in selected):
            raise HTTPException(409,"One of the prepared files is no longer available.")
        ready=[available[jid] for jid in selected]
    elif max_total_mb:
        selected=[]
        size=0
        max_bytes=max_total_mb*1024*1024
        for item in ready:
            bytes_needed=Path(item["file"]).stat().st_size
            if selected and size+bytes_needed>max_bytes:break
            selected.append(item)
            size+=bytes_needed
        ready=selected
    return items,ready,route


@app.post("/api/downloads/prepare")
def prepare_download(payload:DownloadPreparation):
    """Provide native download links with a receipt known before navigation."""
    parsed=urlparse(payload.url)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        raise HTTPException(400,"Choose a download link from this converter.")
    query=parse_qs(parsed.query,keep_blank_values=True)
    single=re.fullmatch(r"/api/download/([a-f0-9]{32})(/folder)?",parsed.path)
    batch=re.fullmatch(r"/api/batches/([a-f0-9]{32})/download",parsed.path)
    if single and not query:
        jid=single.group(1)
        with mutex:
            job=jobs.get(jid)
            if not job or job.get("state")!="ready":
                raise HTTPException(404,"This download is no longer available.")
            ids=[jid]
            if single.group(2):
                filename=safe_media_name(job.get("title") or "Video")+" - "+jid[:8]+".zip"
            else:
                filename=(re.sub(r"[^a-zA-Z0-9._ -]","",job.get("title") or "download").strip()[:90] or "download")+"."+job["format"]
        route=parsed.path
    elif batch and set(query)<= {"max_total_mb"} and all(len(values)==1 for values in query.values()):
        try:max_total_mb=int(query.get("max_total_mb",["0"])[0])
        except ValueError:raise HTTPException(400,"Invalid download part size.")
        _,selected,route=batch_download_snapshot(batch.group(1),max_total_mb)
        ids=[job["id"] for job in selected]
        filename="ClipConvert-"+batch.group(1)[:8]+("-part" if max_total_mb else "-all-videos")+".zip"
    else:
        raise HTTPException(400,"Choose a valid file or ZIP download link.")
    token=create_download_receipt(ids,route)
    return {"token":token,"filename":filename,"job_ids":ids,
            "download_url":route+("&" if "?" in route else "?")+urlencode({"receipt":token}),
            "confirm_url":"/api/downloads/confirm"}


@app.post("/api/batches/{bid}/autosaved/{jid}")
def confirm_browser_saved(bid:str,jid:str,receipt:SaveReceipt):
    """Only delete after the browser explicitly confirms its file is closed."""
    with mutex:
        batch=batches.get(bid)
        job=jobs.get(jid)
        if not batch or not job or jid not in batch["job_ids"]:
            raise HTTPException(404,"This batch video is not available.")
        if job["state"]=="downloaded":
            return {"status":"downloaded","deleted":True}
        if (job["state"]!="ready" or
            not hmac.compare_digest(str(job.get("auto_stream_token") or ""),receipt.token)):
            raise HTTPException(409,"The transfer has not been confirmed. Server copy was retained.")
        if transfer_refs.get(jid,0):
            raise HTTPException(409,"A transfer is still active. Server copy is retained until it finishes.")
        job.pop("auto_stream_token",None)
        job.pop("auto_streamed_at",None)
    finish_downloads([jid],True)
    with mutex:
        current=jobs.get(jid)
        return {"status":current["state"] if current else "expired",
                "deleted":bool(current and current["state"]=="downloaded")}


@app.get("/api/batches/{bid}/download")
def download_batch(bid:str,max_total_mb:int=0,receipt:str|None=None):
    items,ready,route=batch_download_snapshot(bid,max_total_mb,receipt)
    chosen={item["id"] for item in ready}
    entries=[]
    lines=[f"Batch results: {len(ready)} of {len(items)} videos ready",""]
    for index,job in enumerate(items,1):
        title=safe_media_name(job.get("title") or "Video")
        if job["id"] in chosen and job["state"]=="ready" and job.get("file") and Path(job["file"]).is_file():
            dirname=f"{index:02d} - {title}"
            media=Path(job["file"])
            entries.append((f"{dirname}/{title}.{job['format']}",media))
            details=(f"Title: {job.get('title') or 'YouTube video'}\n"
                     f"Format: {job['format'].upper()}\n"
                     f"Quality: {job.get('actual_quality') or 'Unknown'}\n"
                     f"Source: {job_source(job)}\n")
            entries.append((f"{dirname}/Video Info.txt",details))
            lines.append(f"{index:02d}. OK — {job.get('title') or title}")
        elif job["state"]=="ready":
            lines.append(f"{index:02d}. PENDING — {job.get('title') or title} (available in a later download part)")
        elif job["state"]=="downloaded":
            lines.append(f"{index:02d}. DOWNLOADED — {job.get('title') or title}")
        elif job["state"]=="paused":
            lines.append(f"{index:02d}. PAUSED — {job.get('title') or title}")
        else:
            lines.append(f"{index:02d}. FAILED — {job.get('title') or title}: {job.get('error') or 'File unavailable'}")
    entries.append(("Batch Results.txt","\n".join(lines)+"\n"))
    suffix="-part" if max_total_mb else "-all-videos"
    return stream_zip(entries,"ClipConvert-"+bid[:8]+suffix+".zip",
                      [j["id"] for j in ready],batch_id=bid,receipt=receipt,receipt_route=route)


@app.post("/api/jobs",status_code=202)
def create(payload:ConvertRequest,request:Request):
    if not payload.rights_confirmed: raise HTTPException(400,"Confirm that you have permission to download this media.")
    try: vid=source_url(payload.url)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    if payload.quality not in QUALITIES[payload.format]: raise HTTPException(400,"Unsupported format quality.")
    cleanup()
    ensure_disk_space()
    now=time.time(); ip=client_key(request)
    with mutex:
        if sum(j["state"] in ("receiving","queued","working") for j in jobs.values())>=MAX_QUEUE_JOBS:
            raise HTTPException(503,"The converter is busy. Please try again.")
        jid=uuid.uuid4().hex
        job={"id":jid,"state":"queued","progress":0,"message":"Starting…","title":source_default_title(vid),
             "thumbnail":source_thumbnail(vid),"video_id":vid,"source_url":vid,"duration":None,"format":payload.format,"quality":payload.quality,"actual_quality":None,
             "error":None,"created":now}
        jobs[jid]=job
        save_job(jid,True)
    threading.Thread(target=run_queued_conversion,args=(jid,vid,payload.format,payload.quality),daemon=True).start()
    return public(job)

def convert_upload(jid: str, extension: str, name: str, fmt: str, quality: int) -> None:
    folder=MEDIA/jid
    source=folder/("source"+extension)
    output=folder/("converted."+fmt)
    try:
        require_running(jid)
        change(jid,state="working",progress=8,message="Checking uploaded media…")
        probe=subprocess.run(
            ["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,codec_name,height",
             "-of","json",str(source)],capture_output=True,text=True,timeout=30,check=False)
        require_running(jid)
        if probe.returncode != 0:
            raise ValueError("The uploaded file is not valid media or cannot be read.")
        try:
            metadata=json.loads(probe.stdout)
            duration=float(metadata.get("format",{}).get("duration","0"))
            streams=metadata.get("streams",[])
        except (ValueError,TypeError,KeyError) as exc:
            raise ValueError("Unable to read this file's media properties.") from exc
        if not 0 < duration <= DURATION_LIMIT[fmt]:
            raise ValueError("The maximum "+fmt.upper()+" duration is "+str(DURATION_LIMIT[fmt]//60)+" minutes.")
        has_audio=any(x.get("codec_type")=="audio" for x in streams)
        has_video=any(x.get("codec_type")=="video" for x in streams)
        if fmt=="mp3" and not has_audio:
            raise ValueError("This file has no audio track to convert.")
        if fmt=="mp4" and not has_video:
            raise ValueError("An MP4 video requires a source file with a video track.")
        change(jid,title=name,duration=int(duration),progress=15,message="Converting uploaded file…")
        cmd=["ffmpeg","-hide_banner","-nostdin","-loglevel","error",
             "-nostats","-progress","pipe:1","-y","-i",str(source)]
        if fmt=="mp3":
            cmd+=["-map","0:a:0","-vn","-c:a","libmp3lame","-b:a",str(320 if quality==0 else quality)+"k"]
        else:
            # Auto preserves compatible H.264/AAC or HEVC/AAC sources without
            # losing quality. Other codecs are converted at high quality,
            # retaining the full source resolution (no automatic downscale).
            video=next((s for s in streams if s.get("codec_type")=="video"),{})
            audio=next((s for s in streams if s.get("codec_type")=="audio"),{})
            can_copy=(quality==0 and video.get("codec_name") in ("h264","hevc")
                      and (not has_audio or audio.get("codec_name")=="aac"))
            cmd+=["-map","0:v:0","-map","0:a:0?"]
            if can_copy:
                cmd+=["-c:v","copy","-c:a","copy"]
            else:
                if quality!=0:
                    cmd+=["-vf","scale=-2:min(ih\\,"+str(quality)+")"]
                cmd+=["-c:v","libx264","-preset","veryfast",
                      "-crf","18" if quality==0 else "23","-pix_fmt","yuv420p",
                      "-c:a","aac","-b:a","256k" if quality==0 else "128k"]
            cmd+=["-movflags","+faststart"]
        cmd += [str(output)]
        timeout=max(120,min(21600,int(duration*5)))
        error_lines=[]
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,bufsize=1) as process:
            with mutex:
                active_processes[jid]=process
            if is_stopping(jid):
                process.terminate()
            timer=threading.Timer(timeout,process.kill)
            timer.daemon=True
            timer.start()
            try:
                for line in process.stdout:
                    if is_stopping(jid):
                        process.terminate()
                        raise ConversionStopped("Stopped by user")
                    line=line.strip()
                    if line.startswith(("out_time_us=","out_time_ms=")):
                        try:
                            seconds=float(line.split("=",1)[1])/1_000_000
                            change(jid,progress=min(95,15+int(80*seconds/duration)))
                        except (ValueError,ZeroDivisionError):
                            pass
                    elif line and len(error_lines)<20:
                        error_lines.append(line[:250])
                    if output.exists() and output.stat().st_size>FILE_LIMIT:
                        process.kill()
                        raise ValueError("Converted file exceeds the maximum permitted size.")
                code=process.wait()
            finally:
                timer.cancel()
                with mutex:
                    active_processes.pop(jid,None)
        require_running(jid)
        if code!=0 or not output.is_file() or output.stat().st_size<1024:
            log.warning("Local media conversion failed for job %s: %s",jid," | ".join(error_lines)[-1000:])
            raise ValueError("FFmpeg could not convert this file. Check the media or try another format.")
        if output.stat().st_size>FILE_LIMIT:
            raise ValueError("Converted file exceeds the maximum permitted size.")
        audio_meta=ensure_mp4_audio(output) if fmt=="mp4" else {}
        source.unlink(missing_ok=True)
        require_running(jid)
        change(jid,state="ready",progress=100,message="Ready to download",
               file=str(output),actual_quality=quality_label(output,fmt),
               **audio_meta,ended=time.time())
    except Exception as exc:
        shutil.rmtree(folder,ignore_errors=True)
        if is_stopping(jid) or isinstance(exc,ConversionStopped):
            change(jid,state="cancelled",progress=0,message="Stopped by user",
                   error=None,ended=time.time())
            return
        log.warning("Uploaded media conversion %s failed (%s)",jid,type(exc).__name__)
        change(jid,state="error",progress=0,message="Conversion failed",
               error=str(exc) if isinstance(exc,ValueError) else "Could not convert this file.",
               ended=time.time())


@app.post("/api/upload",status_code=202)
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    format: Literal["mp3","mp4"] = Form(...),
    quality: int = Form(0),
    rights_confirmed: bool = Form(False),
):
    if not rights_confirmed:
        raise HTTPException(400,"Confirm that you have permission to use this media.")
    if quality not in QUALITIES[format]:
        raise HTTPException(400,"Choose a supported format and quality.")
    name=Path(file.filename or "").name
    extension=Path(name).suffix.lower()
    if extension not in UPLOAD_EXTENSIONS:
        raise HTTPException(400,"Upload an MP4, MOV, WEBM, MKV, MP3, M4A, WAV, FLAC, OGG or AAC file.")
    length=request.headers.get("content-length","")
    if length.isdecimal() and int(length)>MAX_UPLOAD_BYTES+1048576:
        raise HTTPException(413,"The file is too large. Upload up to "+str(MAX_UPLOAD_BYTES//1048576)+" MB.")
    cleanup()
    ensure_disk_space()
    ip=client_key(request)
    now=time.time()
    with mutex:
        if sum(j["state"] in ("receiving","queued","working") for j in jobs.values())>=MAX_QUEUE_JOBS:
            raise HTTPException(503,"All converters are busy. Please try again.")
        jid=uuid.uuid4().hex
        jobs[jid]={"id":jid,"state":"receiving","progress":1,
                   "message":"Receiving file…","title":Path(name).stem[:100] or "Uploaded media",
                   "thumbnail":None,"duration":None,"format":format,"quality":quality,"actual_quality":None,
                   "error":None,"created":now,"upload_extension":extension}
        save_job(jid,True)
    folder=MEDIA/jid
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    source=folder/("source"+extension)
    size=0
    try:
        with source.open("wb") as dst:
            while True:
                chunk=await file.read(1024*1024)
                if not chunk: break
                size+=len(chunk)
                if size>MAX_UPLOAD_BYTES:
                    raise HTTPException(413,"The file exceeds the "+str(MAX_UPLOAD_BYTES//1048576)+" MB limit.")
                dst.write(chunk)
        if size<1024: raise HTTPException(400,"This media file is empty.")
    except Exception:
        with mutex:
            jobs.pop(jid,None)
            STORE.drop("job",jid)
        shutil.rmtree(folder,ignore_errors=True)
        raise
    finally:
        await file.close()
    change(jid,state="queued",progress=5,message="Processing upload…")
    thread=threading.Thread(target=run_queued_upload,
        args=(jid,extension,Path(name).stem[:100] or "Uploaded media",format,quality),daemon=True)
    thread.start()
    return public(jobs[jid])


@app.get("/api/jobs/{jid}")
def get_job(jid:str):
    cleanup()
    with mutex:
        if jid not in jobs: raise HTTPException(404,"This conversion has expired.")
        return public(jobs[jid])

@app.get("/api/download/{jid}")
def download(jid:str,receipt:str|None=None):
    cleanup()
    with mutex:
        job=jobs.get(jid)
        if not job or job["state"]!="ready": raise HTTPException(404,"The download is no longer available.")
        file=Path(job["file"]); title=job.get("title") or "download"
        name=(re.sub(r"[^a-zA-Z0-9._ -]","",title).strip()[:90] or "download")+"."+job["format"]
    if not file.is_file(): raise HTTPException(404,"The file is no longer available.")
    return stream_file_after_download(file,name,
        "audio/mpeg" if job["format"]=="mp3" else "video/mp4",jid,
        batch_id=job.get("batch_id"),receipt=receipt)


def safe_media_name(value:str)->str:
    """Cross-platform filename that cannot create ZIP path traversal entries."""
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",str(value or ""))
    name=re.sub(r"\s+"," ",name).strip(" .")[:90]
    return name or "Video"


@app.get("/api/download/{jid}/folder")
def download_folder(jid:str,receipt:str|None=None):
    """Stream each video's organized ZIP without a second disk copy."""
    with mutex:
        job=jobs.get(jid)
        if not job or job["state"]!="ready":
            raise HTTPException(404,"The folder download has expired.")
        job=dict(job)
    media=Path(job["file"])
    if not media.is_file():
        raise HTTPException(404,"The converted media is no longer available.")
    title=safe_media_name(job.get("title") or "Video")
    ext=job["format"]
    quality=job.get("actual_quality") or "Unknown"
    vid=job.get("video_id")
    folder=title+" - "+jid[:8]
    details=(
        f"Title: {job.get('title') or 'Video'}\n"
        f"Format: {ext.upper()}\n"
        f"Actual quality: {quality}\n"
        f"Source: {job_source(job)}\n"
        "Created by ClipConvert\n"
    )
    return stream_zip([(f"{folder}/{title}.{ext}",media),
                       (f"{folder}/Video Info.txt",details)],folder+".zip",[jid],
                      batch_id=job.get("batch_id"),receipt=receipt,receipt_route="/api/download/"+jid+"/folder")


@app.get("/api/thumbnail/{vid}")
def thumbnail(vid:str):
    if not ID.fullmatch(vid): raise HTTPException(400,"Invalid video ID.")
    try:
        req=HttpRequest("https://i.ytimg.com/vi/"+vid+"/hqdefault.jpg",headers={"User-Agent":"Converter/1.0"})
        with urlopen(req,timeout=10) as res:
            if res.headers.get("Content-Type","").split(";")[0]!="image/jpeg":
                raise ValueError("Not an image")
            data=res.read(3_000_001)
        if len(data)>3_000_000: raise ValueError("Image too large")
        return Response(data,media_type="image/jpeg",headers={"Content-Disposition":'attachment; filename="'+vid+'.jpg"'})
    except Exception as exc: raise HTTPException(502,"Could not retrieve the thumbnail.") from exc

def require_admin(request:Request):
    expected=_env("ADMIN_TOKEN","")
    received=request.headers.get("X-Admin-Token","")
    if not expected:
        raise HTTPException(503,"Admin access is not configured.")
    if not received or not hmac.compare_digest(received,expected):
        raise HTTPException(401,"Invalid admin token.")


@app.get("/api/admin/contacts")
def admin_contacts(request:Request):
    require_admin(request)
    return {"messages":STORE.messages(100)}


@app.patch("/api/admin/contacts/{message_id}")
def admin_update_contact(message_id:str,payload:ContactStatusRequest,request:Request):
    require_admin(request)
    if not re.fullmatch(r"[a-f0-9]{32}",message_id):
        raise HTTPException(400,"Invalid message ID.")
    existing=STORE.load("contact").get(message_id)
    if not existing:
        raise HTTPException(404,"Contact request not found.")
    existing["status"]=payload.status
    existing["updated"]=time.time()
    STORE.put("contact",message_id,existing)
    return {"updated":True,"status":payload.status}


@app.delete("/api/admin/contacts/{message_id}")
def admin_delete_contact(message_id:str,request:Request):
    require_admin(request)
    if not re.fullmatch(r"[a-f0-9]{32}",message_id):
        raise HTTPException(400,"Invalid message ID.")
    STORE.drop("contact",message_id)
    return {"deleted":True}


@app.get("/api/admin/overview")
def admin_overview(request:Request):
    require_admin(request)
    with mutex:
        states={state:sum(j.get("state")==state for j in jobs.values())
                for state in ("queued","working","ready","error","receiving")}
        disk=shutil.disk_usage(MEDIA)
        return {"jobs":states,"batches":len(batches),
                "disk_free_mb":round(disk.free/1024/1024),
                "disk_used_mb":round(disk.used/1024/1024),
                "contact_messages":len(STORE.messages(200)),
                "unread_contacts":sum(m.get("status","new")=="new" for m in STORE.messages(200)),
                "email_notifications_configured":mail_configured(),
                "durable":True,"max_active":MAX_ACTIVE,"max_queued":MAX_QUEUE_JOBS}


@app.get("/api/admin/analytics")
def admin_analytics(request:Request):
    require_admin(request)
    return {"timezone":"UTC","daily":STORE.daily_summary(14)}


CONTACT_DELIVERY_LOCK=threading.Lock()


def mail_configured()->bool:
    if not all(_env(k) for k in ("CONTACT_EMAIL","SMTP_HOST","SMTP_FROM")):
        return False
    return not _env("SMTP_USER") or bool(_env("SMTP_PASSWORD"))


def deliver_message(msg_id:str,record:dict)->bool:
    """Send a stored support notification, only through a configured dedicated sender."""
    if not mail_configured(): return False
    from_addr=os.environ["SMTP_FROM"]
    to_addr=os.environ["CONTACT_EMAIL"]
    email=EmailMessage()
    category=record.get("category","support")
    email["Subject"]="ClipConvert "+("copyright report" if category=="copyright" else "support")+" "+msg_id[:8]
    email["From"]=from_addr
    email["To"]=to_addr
    email["Reply-To"]=record.get("email","")
    email.set_content(
        "Reference: "+msg_id[:8]+"\nCategory: "+category+"\n"
        "Name: "+record.get("name","")+"\n"
        "Email: "+record.get("email","")+"\n\n"
        +record.get("message",""))
    port=int(_env("SMTP_PORT","587"))
    if port==465:
        with smtplib.SMTP_SSL(os.environ["SMTP_HOST"],port,timeout=12) as client:
            if _env("SMTP_USER"):
                client.login(os.environ["SMTP_USER"],_env("SMTP_PASSWORD",""))
            client.send_message(email)
    else:
        with smtplib.SMTP(os.environ["SMTP_HOST"],port,timeout=12) as client:
            client.starttls()
            if _env("SMTP_USER"):
                client.login(os.environ["SMTP_USER"],_env("SMTP_PASSWORD",""))
            client.send_message(email)
    return True


def flush_contact_notifications():
    """Recover failed notifications after SMTP outages and future configuration."""
    if not mail_configured() or not CONTACT_DELIVERY_LOCK.acquire(blocking=False):
        return
    try:
        now=time.time()
        messages=STORE.load("contact")
        pending=sorted(((key,value) for key,value in messages.items()
                        if not value.get("emailed")),key=lambda kv:kv[1].get("created",0))
        for key,record in pending[:10]:
            # Exponential backoff; no repeat notifications for successfully sent mail.
            attempts=int(record.get("notification_attempts",0))
            last=float(record.get("last_notification_attempt",0))
            if last and now-last<min(86400,60*2**min(attempts,10)):
                continue
            record["notification_attempts"]=attempts+1
            record["last_notification_attempt"]=now
            STORE.put("contact",key,record)
            try:
                if deliver_message(key,record):
                    record["emailed"]=True
                    record["emailed_at"]=time.time()
                    STORE.put("contact",key,record)
            except Exception:
                log.warning("Support notification delivery was unavailable; retained for retry")
    finally:
        CONTACT_DELIVERY_LOCK.release()


def accept_contact_message(category:str,name:str,email:str,message:str,request:Request):
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email):
        raise HTTPException(400,"Enter a valid email address.")
    now=time.time()
    ip=client_key(request)
    with mutex:
        contact_quota[ip]=[x for x in contact_quota[ip] if now-x<86400]
        if len(contact_quota[ip])>=3:
            raise HTTPException(429,"Too many messages. Please try again tomorrow.")
        contact_quota[ip].append(now)
        STORE.put("contact_quota",ip,contact_quota[ip])
    msg_id=uuid.uuid4().hex
    STORE.put("contact",msg_id,{
        "name":name,"email":email,"message":message,
        "category":category,"status":"new","created":now,"emailed":False})
    if mail_configured():
        threading.Thread(target=flush_contact_notifications,
                         daemon=True,name="support-notify").start()
    return {"received":True,"reference":msg_id[:8],
            "message":"Your report has been saved for review."}


@app.post("/api/contact")
def contact(payload:ContactRequest,request:Request):
    return accept_contact_message("support",payload.name,payload.email,payload.message,request)


@app.post("/api/copyright/report")
def copyright_report(payload:CopyrightRequest,request:Request):
    if not payload.good_faith or not payload.accuracy:
        raise HTTPException(400,"Confirm the good-faith and accuracy statements.")
    parsed=urlparse(payload.material_url.strip())
    if parsed.scheme not in ("https","http") or not parsed.hostname:
        raise HTTPException(400,"Enter the material URL using http:// or https://.")
    message=("Copyright work: "+payload.work+
             "\nMaterial URL: "+payload.material_url+
             "\nDetails: "+payload.details+
             "\nElectronic signature: "+payload.signature+
             "\nGood-faith statement: affirmed"+
             "\nAccuracy and authority statement: affirmed")
    return accept_contact_message("copyright",payload.name,payload.email,message,request)


@app.get("/admin",include_in_schema=False)
def admin_page():
    return FileResponse(ROOT/"static"/"admin.html")



SITE_URL=_env("SITE_URL","https://clipconvert-web-production.up.railway.app").rstrip("/")
PUBLIC_PATHS=("", "faq", "add-on", "bookmarklet", "thumbnail", "contact",
              "privacy", "copyright", "terms")
SEO_PAGES={
    "":("ClipConvert — YouTube to MP3 & MP4",
        "Convert authorized YouTube videos into MP3 audio or MP4 video. Best available quality, multi-link batches and organized downloads."),
    "faq":("Frequently asked questions — ClipConvert",
           "Answers about ClipConvert audio and video conversion, formats, limits and downloads."),
    "add-on":("Browser extension — ClipConvert",
              "Use the ClipConvert browser extension for authorized YouTube conversions."),
    "bookmarklet":("Bookmarklets — ClipConvert",
                   "Convert a permitted YouTube video using convenient browser bookmarklets."),
    "thumbnail":("Thumbnail downloader — ClipConvert",
                 "Retrieve a thumbnail image from a public YouTube video."),
    "contact":("Contact support — ClipConvert",
               "Contact ClipConvert about conversions, rights concerns and error reports."),
    "privacy":("Privacy policy — ClipConvert",
               "Read how ClipConvert handles temporary files, job data and support submissions."),
    "copyright":("Copyright policy — ClipConvert",
                 "Learn about ClipConvert copyright compliance and reporting concerns."),
    "terms":("Terms of service — ClipConvert",
             "Review ClipConvert's acceptable-use terms and service limitations."),
}


@app.get("/robots.txt",include_in_schema=False)
def robots_txt():
    return Response(
        "User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /admin\n"
        "Sitemap: "+SITE_URL+"/sitemap.xml\n",
        media_type="text/plain",headers={"Cache-Control":"public, max-age=3600"})


@app.get("/sitemap.xml",include_in_schema=False)
def sitemap_xml():
    links=[SITE_URL+("/"+p if p else "/") for p in SEO_PAGES]
    xml='<?xml version="1.0" encoding="UTF-8"?>\n'
    xml+='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for link in links:
        xml+="<url><loc>"+html.escape(link,quote=True)+"</loc></url>\n"
    xml+="</urlset>\n"
    return Response(xml,media_type="application/xml",
                    headers={"Cache-Control":"public, max-age=3600"})


@app.get("/{path:path}",include_in_schema=False)
def page(path:str):
    if path not in PUBLIC_PATHS:
        raise HTTPException(404,"Page not found.")
    title,description=SEO_PAGES[path]
    canonical=SITE_URL+("/"+path if path else "/")
    doc=(ROOT/"static"/"index.html").read_text(encoding="utf-8")
    # Hide the homepage in the first HTML response for secondary routes.
    # Do this before sending HTML, not after DOMContentLoaded, to avoid flashes.
    if path:
        doc=doc.replace('data-route="home"','data-route="secondary"',1)
        doc=doc.replace('<div id="homepage">','<div id="homepage" hidden>',1)
    # Server-rendered metadata for search engines that do not execute JS.
    doc=doc.replace('ClipConvert — YouTube to MP3 & MP4</title>',
                    html.escape(title)+"</title>",1)
    doc=doc.replace('content="Convert permitted YouTube videos to MP3 or MP4. Fast, simple, no account needed."',
                    'content="'+html.escape(description,quote=True)+'"',1)
    doc=doc.replace('content="ClipConvert — Simple MP3 & MP4 conversion"',
                    'content="'+html.escape(title,quote=True)+'"',1)
    doc=doc.replace('content="Paste a YouTube link, choose a format, and download."',
                    'content="'+html.escape(description,quote=True)+'"',1)
    doc=doc.replace('href="https://clipconvert-web-production.up.railway.app/"',
                    'href="'+html.escape(canonical,quote=True)+'"',1)
    doc=doc.replace('property="og:url" content="https://clipconvert-web-production.up.railway.app/"',
                    'property="og:url" content="'+html.escape(canonical,quote=True)+'"',1)
    return HTMLResponse(doc,headers={"Cache-Control":"no-cache, must-revalidate"})
