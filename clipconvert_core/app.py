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
from .batch_branding import bajo_mundo_logo, watermark_command
from .source_planning import (apply_plan, audio_extent, check_download_space, has_video,
                              plan_source, positive, verify_complete_media)
from .audio_planning import audio_output_bytes, plan_audio_source, apply_audio_plan
from processing_capacity import (processing_slot, capacity_status, input_allocation,
                                 CapacityBusy, InsufficientInputSpace)
import video_uploads

ROOT=Path(__file__).resolve().parent
MEDIA=Path(_env("MEDIA_DIR","/tmp/converter-media")); MEDIA.mkdir(parents=True,exist_ok=True)
MAX_ACTIVE=max(1,int(_env("MAX_ACTIVE_JOBS","2")))
FILE_LIMIT=max(10,int(_env("MAX_FILE_MB","4096")))*1024*1024
TTL=max(300,int(_env("FILE_TTL_SECONDS","3600")))
# TTL applies to disposable metadata/residue, never to an unsaved ready video.
DOWNLOAD_RECEIPT_TTL=max(3600,int(_env("DOWNLOAD_RECEIPT_TTL_SECONDS","86400")))
MAX_UPLOAD_BYTES=max(5,int(_env("MAX_UPLOAD_MB","100")))*1024*1024
MAX_CHUNK_UPLOAD_BYTES=max(MAX_UPLOAD_BYTES,int(_env("MAX_CHUNK_UPLOAD_MB","8192"))*1024*1024)
UPLOAD_EXTENSIONS={".mp4",".mov",".m4v",".webm",".mkv",".mp3",".m4a",".wav",".flac",".ogg",".aac"}
ID=re.compile(r"^[A-Za-z0-9_-]{11}$")
HOSTS={"youtube.com","www.youtube.com","m.youtube.com","music.youtube.com","youtube-nocookie.com","www.youtube-nocookie.com","youtu.be","www.youtu.be"}
FACEBOOK_HOSTS={"facebook.com","www.facebook.com","m.facebook.com","web.facebook.com","fb.watch","www.fb.watch"}
DURATION_LIMIT={"mp3":14400,"mp4":14400}
# The studio's existing source limit above is also read by link_pipeline.
# Convert-only has its own explicitly advertised three-hour boundary.
CONVERT_DURATION_LIMIT={"mp3":10800,"mp4":10800}
DURATION_PADDING_SECONDS=2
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
MAX_QUEUE_JOBS=max(512,int(_env("MAX_QUEUE_JOBS","512")))
MIN_FREE_MB=max(100,int(_env("MIN_FREE_MB","200")))
# Reserve room to merge high-resolution MP4 files before starting another one.
BATCH_MP4_WORKSPACE_MB=max(MIN_FREE_MB+300,int(_env("BATCH_MP4_WORKSPACE_MB","1200")))
MAX_BATCH_LINKS=min(500,max(2,int(_env("MAX_BATCH_LINKS","500"))))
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


def queue_positions():
    waiting=[key for key,job in jobs.items() if job.get("state") in ("queued","working")]
    waiting.sort(key=lambda key: jobs[key].get("created",0))
    return {key:index for index,key in enumerate(waiting,1)}


def public(job, positions=None):
    fields=("id","state","progress","message","title","thumbnail","duration","format","quality","actual_quality","audio_codec","audio_channels","error","error_code","cancel_requested","branding","brand_applied")
    data={key:job.get(key) for key in fields}
    data["retryable"]=job.get("retryable",True)
    if job.get("video_id") and not job.get("batch_id") and (
            job["state"]=="downloaded" or
            (job["state"]=="error" and job.get("retryable",True) and int(job.get("retry_count",0))<2)):
        data["retry_url"]="/api/jobs/"+job["id"]+"/retry"
    if job["state"] in ("queued","working"):
        if positions is None:
            positions=queue_positions()
        data["queue_position"]=positions.get(job["id"])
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
        stat=media.stat()
        targets[jid]={"generation":job["media_generation"],"bytes":stat.st_size,"mtime_ns":stat.st_mtime_ns}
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


def finish_download_receipt(token,complete,byte_count,*,span=None,total=None):
    with mutex:
        key=receipt_key(token)
        record=download_receipts.get(key)
        if not record or record.get("status")!="streaming":return
        if total is None:
            record.update(status="complete" if complete else "pending",
                          bytes=byte_count if complete else None)
        else:
            intervals=list(record.get("spans") or [])
            if complete and span and byte_count==span[1]-span[0]+1:
                intervals.append(list(span))
            merged=[]
            for start,end in sorted(intervals):
                if merged and start<=merged[-1][1]+1:
                    merged[-1][1]=max(merged[-1][1],end)
                else:merged.append([start,end])
            covered=merged==[[0,total-1]]
            record.update(spans=merged,status="complete" if covered else "pending",
                          bytes=total if covered else None)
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

def download_range(value,size):
    """Parse one HTTP byte range; malformed/multiple ranges never certify bytes."""
    if not value:return 0,size-1,False
    match=re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})",value.strip())
    if not match or not any(match.groups()):
        raise HTTPException(416,"Choose one valid file range.",headers={"Content-Range":f"bytes */{size}"})
    first,last=match.groups()
    if first:
        start=int(first); end=min(size-1,int(last)) if last else size-1
    else:
        suffix=int(last)
        start=max(0,size-suffix); end=size-1
    if start<0 or start>=size or end<start:
        raise HTTPException(416,"This file range is unavailable.",headers={"Content-Range":f"bytes */{size}"})
    return start,end,True


def stream_file_after_download(path,filename,media_type,jid,batch_id=None,receipt=None,range_header=None):
    """Stream media; delete only after its completed-save receipt is confirmed."""
    with mutex:
        try:size=path.stat().st_size
        except FileNotFoundError as exc:
            raise HTTPException(404,"This converted file is no longer available.") from exc
        start,end,partial=download_range(range_header,size)
        length=end-start+1
        if batch_id:begin_batch_transfer(batch_id,"manual")
        try:token=start_download_receipt([jid],"/api/download/"+jid,receipt)
        except Exception:
            if batch_id:end_batch_transfer(batch_id)
            raise
        # Another receipt must not confirm deletion between validation and
        # registering this reader, including a resumed range request.
        reserve_downloads([jid])
    complete=False
    byte_count=0
    def content():
        nonlocal complete,byte_count
        with path.open("rb") as src:
            src.seek(start)
            while byte_count<length:
                part=src.read(min(1024*1024,length-byte_count))
                if not part:break
                byte_count+=len(part)
                yield part
            complete=byte_count==length
    def finish(sent):
        with mutex:
            try:finish_downloads([jid],False)
            finally:
                if batch_id:end_batch_transfer(batch_id)
            finish_download_receipt(token,sent and complete and byte_count==length,byte_count,
                                    span=(start,end),total=size)
    headers={"Content-Disposition":'attachment; filename="'+filename+'"',
             "X-ClipConvert-Receipt":token,"X-ClipConvert-Confirm":"/api/downloads/confirm",
             "Content-Length":str(length),"Cache-Control":"no-store","Accept-Ranges":"bytes"}
    if partial:headers["Content-Range"]=f"bytes {start}-{end}/{size}"
    return DownloadStreamingResponse(content(),finish=finish,media_type=media_type,
        status_code=206 if partial else 200,headers=headers)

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
        # Resume an explicitly confirmed save before treating a partly removed
        # batch as missing media. Transport completion alone never sets this.
        for key,record in list(download_receipts.items()):
            if record.get("cleanup_authorized") and record.get("status")=="complete":
                try:cleanup_saved_receipt(key,record)
                except HTTPException:
                    pass  # A current transfer/new generation must be retained.
        # A finished file belongs to the user until its successful-save receipt
        # is confirmed. Only missing-file records can leave the ready state
        # during maintenance; otherwise a timed sweep could erase an only copy.
        for jid,job in jobs.items():
            if job.get("state")!="ready" or transfer_refs.get(jid):
                continue
            try:
                path=Path(job.get("file") or "")
                available=bool(job.get("file")) and path.is_file() and not path.is_symlink()
            except OSError:
                continue  # A temporarily unreadable volume is not a deletion.
            if not available:
                job.update(state="error",file=None,error="The converted file is no longer available. Please convert it again.",
                           message="Video file unavailable",retryable=bool(job.get("video_id")),ended=now)
                try:save_job(jid,True)
                except (OSError,sqlite3.OperationalError):
                    log.warning("Could not persist missing converted-file metadata")
        ready_batches={j["batch_id"] for j in jobs.values()
                       if j.get("state")=="ready" and j.get("batch_id")}
        cleanup_targets={jid for record in download_receipts.values() if record.get("cleanup_authorized")
                         for jid in record.get("jobs",{})}
        expired=[k for k,j in jobs.items() if j["state"] in ("downloaded","error","cancelled") and now-(j.get("ended") or now)>TTL
            and not transfer_refs.get(k)
            and k not in cleanup_targets
            and j.get("batch_id") not in ready_batches
            and not (j.get("batch_id") in batches and (
                batches[j["batch_id"]].get("state") in ("working","stopping","paused") or
                now-(batches[j["batch_id"]].get("ended") or now)<=TTL))]
        expired_batches=[bid for bid,b in batches.items()
            if b["state"] in ("complete","partial","failed","stopped") and now-(b.get("ended") or now)>TTL
            and bid not in ready_batches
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
            if (now-record.get("created",now)>DOWNLOAD_RECEIPT_TTL
                    and record.get("status")!="streaming" and not record.get("cleanup_authorized")):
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

def resume_requested_112_video_batch_once():
    """Owner-requested continuation; never restart any unrelated stopped batch.

    Works with the existing recover endpoint and persistent SQLite records.
    If the batch is already running or recovered, leave it untouched.
    """
    with mutex:
        ids=[bid for bid,b in batches.items()
             if bid.startswith("f2ed03d1") and len(b.get("job_ids",[]))==112
             and b.get("format")=="mp4" and b.get("state")=="stopped"
             and not b.get("recovery_activated")]
    if len(ids)!=1:
        return False
    bid=ids[0]
    try:
        # Persist the one-time marker before starting; after an unexpected
        # restart restore_jobs() already continues any active batch.
        with mutex:
            batch=batches.get(bid)
            if not batch or batch.get("state")!="stopped":
                return False
            batch["recovery_activated"]=True
            STORE.put("batch",bid,batch)
        recover_stopped_batch(bid)
        return True
    except HTTPException as exc:
        # Do not destroy or replay media when capacity prevents recovery.
        with mutex:
            batch=batches.get(bid)
            if batch and batch.get("state")=="stopped":
                batch.pop("recovery_activated",None)
                STORE.put("batch",bid,batch)
        log.warning("One-time batch recovery deferred: %s",exc.status_code)
        return False


@app.on_event("startup")
def resume_persistent_jobs():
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
    resume_requested_112_video_batch_once()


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
    artist_folder:str=Field(default="",max_length=80)
    links:list[str]=Field(min_length=2,max_length=MAX_BATCH_LINKS)
    format:Literal["mp3","mp4"]="mp3"
    quality:int=0
    rights_confirmed:bool=False
    branding:Literal["none","bajo-mundo"]="none"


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


def conversion_timeout(duration:float)->int:
    return max(300,min(21600,int(duration*5)))


def run_conversion_ffmpeg(command:list[str],output:Path,duration:float,*,jid:str|None=None,
                          byte_limit:int=FILE_LIMIT,progress_start:int=15,progress_span:int=80)->None:
    """Bound long conversion work and register every encoder for cancellation."""
    errors=[]
    timed_out=threading.Event()
    with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,bufsize=1) as process:
        if jid:
            with mutex:
                active_processes[jid]=process
        def deadline():
            timed_out.set()
            if process.poll() is None:process.kill()
        timer=threading.Timer(conversion_timeout(duration),deadline)
        timer.daemon=True
        timer.start()
        try:
            if jid:require_running(jid)
            for line in process.stdout:
                if jid:require_running(jid)
                line=line.strip()
                if line.startswith(("out_time_us=","out_time_ms=")):
                    try:
                        seconds=float(line.split("=",1)[1])/1_000_000
                        if jid:change(jid,progress=min(98,progress_start+int(progress_span*seconds/duration)))
                    except (ValueError,ZeroDivisionError):
                        pass
                elif line and len(errors)<20:
                    errors.append(line[:250])
                if output.exists() and output.stat().st_size>byte_limit:
                    raise ValueError("Converted file exceeds the available storage or maximum size. Save finished videos and retry.")
            code=process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:process.kill()
            if jid:
                with mutex:
                    if active_processes.get(jid) is process:active_processes.pop(jid,None)
    if jid:require_running(jid)
    if timed_out.is_set():
        raise ValueError("This conversion took too long. Try a lower resolution or a smaller source file.")
    if code or not output.is_file() or output.stat().st_size<1024:
        log.warning("Media conversion failed: %s"," | ".join(errors)[-1000:])
        raise ValueError("FFmpeg could not convert this file. Check the media or try another format.")
    if output.stat().st_size>byte_limit:
        raise ValueError("Converted file exceeds the available storage or maximum size. Save finished videos and retry.")


def inspect_audio_extent(path:Path)->dict|None:
    probe=subprocess.run(["ffprobe","-v","error","-show_entries",
        "format=duration,start_time:stream=codec_type,duration,start_time,duration_ts,time_base",
        "-of","json",str(path)],capture_output=True,text=True,timeout=30,check=False)
    if probe.returncode:
        raise ValueError("The original audio duration could not be inspected.")
    return audio_extent(json.loads(probe.stdout))


def ensure_mp4_audio(path:Path,*,duration:float|None=None,jid:str|None=None,
                     expected_audio_end:float|None=None)->dict:
    """Make MP4 sound widely compatible without recompressing the video.

    YouTube's highest-quality audio is frequently Opus. Opus in an MP4
    container plays silently on some devices. Preserve 4K video untouched,
    but convert non-AAC or multichannel audio to stereo AAC.
    """
    audio=mp4_audio_info(path)
    codec=audio.get("codec_name")
    channels=int(audio.get("channels") or 0)
    if codec!="aac" or channels>2:
        if duration is None:
            metadata=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                "-of","json",str(path)],capture_output=True,text=True,timeout=30,check=False)
            duration=positive(json.loads(metadata.stdout).get("format",{}).get("duration"))
        if not duration:raise ValueError("The complete audio duration could not be verified.")
        if expected_audio_end is None:
            extent=inspect_audio_extent(path)
            expected_audio_end=extent["end"] if extent else None
        budget=min(FILE_LIMIT,shutil.disk_usage(path.parent).free-MIN_FREE_MB*1048576)
        # Re-muxing keeps the original until the complete compatible copy has
        # been verified. Account for new AAC bytes as well as retained video.
        if path.stat().st_size+audio_output_bytes(duration,256)>budget:
            raise ValueError("Not enough temporary storage to preserve the full MP4 while repairing its audio. Save finished videos and retry.")
        temp=path.with_name(path.stem+"-aac"+path.suffix)
        try:
            command=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",
                     "-nostats","-progress","pipe:1",
                     "-i",str(path),"-map","0:v:0","-map","0:a:0",
                     "-c:v","copy","-c:a","aac","-b:a","256k","-ar","48000",
                     "-ac","2","-movflags","+faststart","-fs",str(budget),str(temp)]
            run_conversion_ffmpeg(command,temp,duration,jid=jid,byte_limit=budget,progress_start=96,progress_span=2)
            verify_complete_media(temp,duration,video=True,audio=True,expected_audio_end=expected_audio_end)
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



def youtube_age_check(reason:str)->bool:
    return any(term in reason.lower() for term in (
        "confirm your age", "verify your age", "age-restricted", "age restricted",
        "age verification required"))


def youtube_access_challenge(exc:Exception)->bool:
    """Only retry another public client/network family for access challenges."""
    reason=str(exc).lower()
    if youtube_age_check(reason):
        return False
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
    if is_youtube_source(url):
        if youtube_age_check(reason):
            return {"error":"YouTube requires age confirmation for this video. Shorts Factory cannot verify your age with YouTube. No file was created.",
                    "error_code":"youtube_age_restricted","retryable":False}
        if any(term in reason for term in ("private video", "members-only",
                "not available in your country", "removed by the uploader")):
            return {"error":"YouTube reports a restricted or removed video. Use an authorized source file.",
                    "error_code":"youtube_restricted","retryable":False}
        if "page needs to be reloaded" in reason:
            return {"error":"YouTube asked the converter to reload playback. Try again later or use an authorized source file.",
                    "error_code":"youtube_reload","retryable":True}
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


def apply_batch_watermark(path:Path,duration:float,*,jid:str,audio:bool,
                          expected_audio_end:float|None=None)->None:
    """Replace the private source only after a complete, verified branded export."""
    require_running(jid)
    budget=min(FILE_LIMIT,shutil.disk_usage(path.parent).free-MIN_FREE_MB*1048576)
    if budget<=1024:
        raise StoragePaused("Download completed videos to free space for branding.")
    temp=path.with_name("bajo-mundo-"+jid+".mp4")
    if temp==path:
        raise ValueError("Unexpected watermark output name.")
    try:
        change(jid,progress=96,message="Adding Bajo Mundo TV logo…")
        command=watermark_command(path,bajo_mundo_logo(),temp)
        run_conversion_ffmpeg(command,temp,duration,jid=jid,byte_limit=budget,
                              progress_start=96,progress_span=3)
        verify_complete_media(temp,duration,video=True,audio=audio,
                              expected_audio_end=expected_audio_end)
        require_running(jid)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def convert(jid,vid,fmt,quality):
    directory=MEDIA/jid; directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    url=vid if str(vid).startswith("https://") else "https://www.youtube.com/watch?v="+vid
    try:
        require_running(jid)
        ensure_disk_space()
        pause_if_low_capacity(jid,BATCH_MP4_WORKSPACE_MB if fmt=="mp4" else MIN_FREE_MB+200)
        with mutex:
            branded=fmt=="mp4" and jobs.get(jid,{}).get("branding")=="bajo-mundo"
        change(jid,state="working",progress=3,message="Checking video…",
               error=None,error_code=None,retryable=True,brand_applied=False)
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
        if duration>CONVERT_DURATION_LIMIT[fmt]+DURATION_PADDING_SECONDS:
            raise ValueError("The maximum "+fmt.upper()+" video length is 180 minutes (3 hours).")
        plan=plan_source(info,directory,FILE_LIMIT,quality=quality,
                         output_directory=directory if branded else None,
                         reserve_bytes=MIN_FREE_MB*1048576) if fmt=="mp4" else plan_audio_source(
                             info,directory,MAX_CHUNK_UPLOAD_BYTES,FILE_LIMIT,
                             bitrate_kbps=320 if quality==0 else quality,reserve_bytes=MIN_FREE_MB*1048576)
        opts["max_filesize"]=plan.source_limit
        change(jid,title=str(info.get("title") or source_default_title(url))[:180],
               thumbnail=(str(info.get("thumbnail") or "")[:2048] if is_facebook_source(url) else source_thumbnail(url)),
               duration=int(duration),progress=10,message="Preparing conversion…")
        def progress(x):
            require_running(jid)
            if x.get("status")=="downloading":
                pause_if_low_capacity(jid,MIN_FREE_MB+100)
                if plan:check_download_space(directory,plan,reserve_bytes=MIN_FREE_MB*1048576)
                downloaded=x.get("downloaded_bytes") or 0
                if downloaded>plan.source_limit: raise ValueError("Source file is too large for the available processing space.")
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
        if fmt=="mp3":
            # Own the encoder so a three-hour extraction has a duration-scaled
            # timeout, explicit disk bound, and immediate cancellation.
            options["postprocessors"]=[]
        # process_info downloads the selected formats without repeating extraction.
        with yt_dlp.YoutubeDL(options) as ydl:
            if fmt=="mp4":apply_plan(ydl,info,plan)
            else:apply_audio_plan(ydl,info,plan)
            ydl.process_info(info)
        require_running(jid)
        completed=Path(info["filepath"]) if info.get("filepath") else None
        if (completed is None or completed.is_symlink() or (fmt=="mp4" and completed.suffix!=".mp4")
                or completed.resolve().parent!=directory.resolve() or not completed.is_file()):
            raise ValueError("The source did not produce one complete media file.")
        original_extent=inspect_audio_extent(completed) if plan.audio_expected else None
        expected_audio_end=original_extent["end"] if fmt=="mp4" and original_extent else None
        if fmt=="mp3":
            output=directory/("converted-"+jid[:8]+".mp3")
            extent=original_extent
            # The downloaded original must have its complete timeline before
            # its audio extent can be trusted as the extraction baseline.
            source_has_video=has_video(plan.formats[0])
            source_duration=duration if source_has_video else (
                positive(plan.formats[0].get("duration")) or (extent["duration"] if extent else duration))
            verify_complete_media(completed,source_duration,video=source_has_video,audio=True,
                                  expected_audio_end=extent["end"] if extent else None)
            audio_duration=extent["duration"] if extent else duration
            budget=min(FILE_LIMIT,shutil.disk_usage(directory).free-MIN_FREE_MB*1048576)
            if audio_output_bytes(audio_duration,320 if quality==0 else quality)>budget:
                raise ValueError("Not enough temporary storage for the complete MP3. Save finished videos and retry.")
            command=["ffmpeg","-hide_banner","-nostdin","-loglevel","error",
                     "-nostats","-progress","pipe:1","-y","-i",str(completed),
                     "-map","0:a:0","-vn","-c:a","libmp3lame",
                     "-b:a",str(320 if quality==0 else quality)+"k","-fs",str(budget),str(output)]
            change(jid,progress=90,message="Converting the complete audio…")
            run_conversion_ffmpeg(command,output,audio_duration,jid=jid,byte_limit=budget,progress_start=90,progress_span=5)
            verify_complete_media(output,audio_duration,video=False,audio=True)
            completed.unlink()
            completed=output
        files=[completed]
        if files[0].stat().st_size>FILE_LIMIT: raise ValueError("Converted file is too large.")
        change(jid,progress=96,message="Checking audio compatibility…")
        if fmt=="mp4" and plan.audio_expected:
            audio_details=mp4_audio_info(files[0])
            # A valid AAC source needs no second copy. Re-encoding Opus audio
            # requires space for another full-size MP4 while preserving quality.
            if audio_details.get("codec_name")!="aac" or int(audio_details.get("channels") or 0)>2:
                required=MIN_FREE_MB+max(1,(files[0].stat().st_size+1048575)//1048576)
                pause_if_low_capacity(jid,required)
        audio_meta=ensure_mp4_audio(files[0],duration=duration,jid=jid,
                                   expected_audio_end=expected_audio_end) if fmt=="mp4" and plan.audio_expected else {}
        verify_complete_media(files[0],audio_duration if fmt=="mp3" else duration,
                              video=fmt=="mp4",audio=plan.audio_expected,expected_audio_end=expected_audio_end)
        if branded:
            apply_batch_watermark(files[0],duration,jid=jid,audio=plan.audio_expected,
                                  expected_audio_end=expected_audio_end)
        require_running(jid)
        change(jid,state="ready",progress=100,
               message="Branded video ready to download" if branded else "Ready to download",
               brand_applied=branded,file=str(files[0]),
               duration=round(audio_duration if fmt=="mp3" else duration),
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
            "processing_capacity":capacity_status(),
            "ready_retention":"until_confirmed_save",
            "yt_dlp":yt_dlp.version.__version__,
            "youtube_ip_fallback":_env("YOUTUBE_IP_FALLBACK","1")=="1",
            "features":["upload","youtube","thumbnail","best_quality_auto",
                        "organized_folders","parallel_fragments","batch_links",
                        "aac_mp4_audio","durable_jobs","contact_inbox","retry","browser_autosave","facebook_public_videos","facebook_error_details","standalone_download_retry","confirmed_download_cleanup"]}


@app.get("/api/config")
def conversion_config():
    return {"max_duration_seconds":10800,"max_upload_bytes":MAX_CHUNK_UPLOAD_BYTES,
            "multipart_upload_bytes":MAX_UPLOAD_BYTES,"chunk_bytes":video_uploads.CHUNK_SIZE,
            "formats":["mp3","mp4"],"upload_extensions":sorted(UPLOAD_EXTENSIONS),
            "ready_retention":"until_confirmed_save","batch_branding":["none","bajo-mundo"],
            "max_batch_links":MAX_BATCH_LINKS}


@app.post("/api/video-uploads",status_code=201)
async def begin_conversion_upload(filename:str=Form(...,max_length=512),size:int=Form(...)):
    return {"upload_id":video_uploads.begin(filename,size,MAX_CHUNK_UPLOAD_BYTES,extensions=UPLOAD_EXTENSIONS)}


@app.put("/api/video-uploads/{upload_id}")
async def write_conversion_upload(upload_id:str,offset:int,request:Request):
    return {"offset":await video_uploads.write(upload_id,offset,request)}


@app.delete("/api/video-uploads/{upload_id}",status_code=204)
async def discard_conversion_upload(upload_id:str):
    await video_uploads.discard(upload_id)
    return Response(status_code=204)


@app.post("/api/upload-complete",status_code=202)
async def complete_conversion_upload(upload_id:str=Form(...),format:Literal["mp3","mp4"]=Form(...),
                                     quality:int=Form(0),rights_confirmed:bool=Form(False)):
    if not rights_confirmed:
        raise HTTPException(400,"Confirm that you have permission to use this media.")
    if quality not in QUALITIES[format]:
        raise HTTPException(400,"Choose a supported format and quality.")
    with mutex:
        previous=next((job for job in jobs.values() if job.get("upload_id")==upload_id),None)
        if previous:
            if previous["format"]!=format or previous["quality"]!=quality:
                raise HTTPException(409,"This upload was already submitted with different conversion settings.")
            return public(previous)
    upload=video_uploads.touch(upload_id)
    if upload.offset!=upload.size:
        raise HTTPException(409,"Finish uploading the file before converting it.")
    extension=video_uploads.video_suffix(upload.name,UPLOAD_EXTENSIONS)
    copy_bytes=upload.size if upload.path.stat().st_dev!=MEDIA.stat().st_dev else 0
    jid=None
    folder=None
    source=None
    try:
        # Admission precedes take(): a busy/full volume leaves the staged ID
        # and bytes intact so the browser can wait, heartbeat, and retry.
        with input_allocation(MEDIA,copy_bytes,reserve_bytes=MIN_FREE_MB*1048576):
            with mutex:
                if sum(j["state"] in ("receiving","queued","working") for j in jobs.values())>=MAX_QUEUE_JOBS:
                    raise HTTPException(503,"All converters are busy. Please try again.")
                jid=uuid.uuid4().hex
                name=Path(upload.name).name
                jobs[jid]={"id":jid,"state":"receiving","progress":1,"upload_id":upload_id,
                    "message":"Preparing uploaded file…","title":Path(name).stem[:100] or "Uploaded media",
                    "thumbnail":None,"duration":None,"format":format,"quality":quality,"actual_quality":None,
                    "error":None,"created":time.time(),"upload_extension":extension}
                save_job(jid,True)
            folder=MEDIA/jid
            folder.mkdir(mode=0o700,parents=True,exist_ok=True)
            _,source=await video_uploads.take(upload_id)
            await video_uploads.finish_file_operation(shutil.move,str(source),str(folder/("source"+extension)))
        change(jid,state="queued",progress=5,message="Queued for conversion only…")
        threading.Thread(target=run_queued_upload,args=(jid,extension,Path(name).stem[:100] or "Uploaded media",format,quality),
                         daemon=True).start()
        return public(jobs[jid])
    except BaseException as exc:
        if source is not None and source.is_file():
            upload.last_activity=time.monotonic()
            video_uploads.pending[upload_id]=upload
        if jid:
            with mutex:
                jobs.pop(jid,None)
                _last_saved.pop(jid,None)
                STORE.drop("job",jid)
        if folder:
            shutil.rmtree(folder,ignore_errors=True)
        if isinstance(exc,CapacityBusy):
            raise HTTPException(429,str(exc),headers={"Retry-After":"3"}) from exc
        if isinstance(exc,InsufficientInputSpace):
            raise HTTPException(507,str(exc)) from exc
        raise


def run_queued_conversion(jid:str,vid:str,fmt:str,quality:int)->None:
    try:
        with processing_slot("clipconvert:"+jid,kind="converter",
                check_cancelled=lambda:require_running(jid),
                on_wait=lambda:change(jid,message="Queued while another video is processing…")):
            convert(jid,vid,fmt,quality)
    except ConversionStopped:
        shutil.rmtree(MEDIA/jid,ignore_errors=True)
        change(jid,state="cancelled",message="Stopped by user",progress=0,error=None,ended=time.time())


def run_queued_upload(jid:str,extension:str,name:str,fmt:str,quality:int)->None:
    try:
        with processing_slot("clipconvert:"+jid,kind="converter",
                check_cancelled=lambda:require_running(jid),
                on_wait=lambda:change(jid,message="Queued while another video is processing…")):
            convert_upload(jid,extension,name,fmt,quality)
    except ConversionStopped:
        shutil.rmtree(MEDIA/jid,ignore_errors=True)
        change(jid,state="cancelled",message="Stopped by user",progress=0,error=None,ended=time.time())


def free_storage_mb():
    try:
        return round(shutil.disk_usage(MEDIA).free/1024/1024)
    except OSError:
        return 0

def safe_batch_title_for_legacy_browser(title:str)->str:
    """Display-compatible file stem for an already open Windows browser tab.

    Old converter scripts use the API title directly for folder names. Keep
    the full original title separately, but normalize the public batch title
    to prevent a single unusual source title from halting automatic saving.
    """
    import unicodedata
    value=unicodedata.normalize("NFKD",str(title or "Video"))
    value=value.encode("ascii","ignore").decode("ascii")
    value=re.sub(r"[^A-Za-z0-9 _-]+","_",value)
    value=re.sub(r"\s+"," ",value).strip(" ._-")
    value=value[:48].rstrip(" ._-") or "Video"
    if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:$|[. ])",value,re.I):
        value="Video "+value
    return value


def artist_directory(value):
    # A single portable path component, including accented artist names.
    import unicodedata
    name=unicodedata.normalize("NFKC",value or "")
    name="".join(c if unicodedata.category(c)[0] in "LNM" or c in " ._-&'()$+" else " " for c in name)
    name=" ".join(name.split())[:60].strip(" .")
    if re.match(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9]|LPT[0-9])(?:[ .]|$)",name,re.I):
        name="Artist "+name
    return name


def public_batch(batch:dict)->dict:
    with mutex:
        group=[jobs[jid] for jid in batch["job_ids"] if jid in jobs]
        positions=queue_positions() if any(j["state"] in ("queued","working") for j in group) else {}
        items=[public(j,positions) for j in group]
        if batch["state"]=="working" and not batch.get("stop_requested"):
            for item,job in zip(items,group):
                if auto_retry_eligible(job):
                    item["auto_retry_pending"]=True
        for item in items:
            original_title=item.get("title") or "Video"
            item["display_title"]=original_title
            item["title"]=safe_batch_title_for_legacy_browser(original_title)
        done=sum(i["state"] in ("ready","downloaded","error","cancelled") for i in items)
        paused=sum(i["state"]=="paused" for i in items)
        successes=sum(i["state"] in ("ready","downloaded") for i in items)
        available=sum(i["state"]=="ready" for i in items)
        result={"id":batch["id"],"state":batch["state"],"format":batch["format"],
                "artist_folder":batch.get("artist_folder",""),
                "branding":batch.get("branding","none"),
                "quality":batch["quality"],"total":len(batch["job_ids"]),
                "processed":done,"succeeded":successes,"failed":sum(i["state"]=="error" for i in items),
                "recheck_failed":sum(can_recheck(jobs[j]) for j in batch["job_ids"] if j in jobs),
                "retryable_failed":sum(jobs[jid]["state"]=="error" and jobs[jid].get("retryable",True)
                                       and int(jobs[jid].get("retry_count",0))<2
                                       for jid in batch["job_ids"] if jid in jobs),
                "cancelled":sum(i["state"]=="cancelled" for i in items),
                "paused":paused,
                "workspace_required_mb":BATCH_MP4_WORKSPACE_MB if batch["format"]=="mp4" else MIN_FREE_MB+200,
                "items":items,"message":batch.get("message",""),
                "available":available,
                "waiting_for_queue":bool(batch.get("waiting_for_queue")),
                "source_blocked":bool(batch.get("source_blocked")),
                "retry_round":max((int(j.get("retry_count",0)) for j in group
                                   if j["state"] in ("queued","working")),default=0),
                "cooldown_seconds":max(0,int(batch.get("cooldown_until",0)-time.time())),
                "storage_free_mb":free_storage_mb(),
                "download_url":None}
        if available:
            result["download_url"]="/api/batches/"+batch["id"]+"/download"
        return result


def transient_batch_failure(job):
    # Never retry permanent access restrictions, expired files or storage errors.
    return (job.get("state")=="error" and job.get("retryable",True)
            and not job.get("cancel_requested")
            and job.get("error_code") in ("conversion_failed","facebook_temporary_error",
                                          "youtube_verification_required","youtube_reload")
            and not storage_error(job.get("error")))


def wait_batch_cooldown(bid, seconds=0):
    # No processing slot or lock is held while waiting. Restore the deadline
    # after restart and honor Stop immediately.
    with mutex:
        batch=batches[bid]
        if seconds:
            batch["cooldown_until"]=time.time()+seconds
            STORE.put("batch",bid,batch)
    while True:
        with mutex:
            if batch.get("stop_requested"):
                return False
            remaining=batch.get("cooldown_until",0)-time.time()
            if remaining<=0:
                if batch.pop("cooldown_until",None):
                    STORE.put("batch",bid,batch)
                return True
        time.sleep(min(1,remaining))


def auto_retry_eligible(j):
    # The same predicate drives the worker and the status shown to the user.
    # Use the existing retry budget, including the final delayed recheck.
    return (transient_batch_failure(j) and bool(j.get("video_id"))
            and int(j.get("retry_count",0)) < 3)


def queue_delayed_retries(bid):
    with mutex:
        batch=batches[bid]
        group=[jobs[j] for j in batch["job_ids"] if j in jobs]
        if batch.get("stop_requested") or any(
                j["state"] in ("working","queued","paused") or
                (j["state"]=="error" and storage_error(j.get("error"))) for j in group):
            return []
        candidates=[j for j in group if auto_retry_eligible(j)]
        if not candidates:
            return []
        waiting=sum(j["state"] in ("queued","working","receiving") for j in jobs.values())
        if waiting+len(candidates)>MAX_QUEUE_JOBS:
            # A different batch filled the queue. Keep this worker alive
            # without taking a slot or spending a retry. Recheck after restart.
            batch.update(cooldown_until=time.time()+60,waiting_for_queue=True)
            STORE.put("batch",bid,batch)
            return None
        batch.pop("waiting_for_queue",None)
        # If requests keep failing, give the source more time between passes.
        delay=max((300,600,1200)[int(j.get("retry_count",0))] for j in candidates)
        batch["cooldown_until"]=time.time()+delay
        STORE.put("batch",bid,batch)
        for j in candidates:
            attempt=int(j.get("retry_count",0))+1
            j.update(state="queued",retry_count=attempt,auto_retry_count=attempt,
                     progress=0,ended=None,error=None,
                     error_code=None,message="Waiting for automatic retry")
            save_job(j["id"],True)
        return [(j["id"],j["video_id"]) for j in candidates]


def recent_verification_streak(batch, group):
    """Detect a challenge already observed before a restart without new requests."""
    cutoff=batch.get("source_retry_started_at",batch.get("created",0))
    attempted=sorted((j for j in group
                      if j.get("state") in ("ready","downloaded","error")
                      and j.get("ended") is not None and j["ended"]>=cutoff),
                     key=lambda j:j["ended"],reverse=True)
    return len(attempted)>=3 and all(
        j.get("state")=="error" and j.get("error_code")=="youtube_verification_required"
        for j in attempted[:3])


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
        source_pause=(fmt=="mp4" and not batch.get("stop_requested") and
                      (batch.get("source_blocked") or recent_verification_streak(
                          batch,[jobs[jid] for jid in ids if jid in jobs])))
    try:
        if source_pause:
            return
        while wait_batch_cooldown(batch_id):
            if fmt=="mp4":
                # Limit workspace to one 4K file and its AAC conversion at a time.
                streak=verification_streak=0
                for jid,vid in pairs:
                    # Preserve cooldowns for transient network failures, but
                    # pause rather than repeatedly challenge sign-in verification.
                    if streak==3 or (streak>3 and streak%20==0):
                        if not wait_batch_cooldown(batch_id,300):
                            break
                    with mutex:
                        if batches.get(batch_id,{}).get("stop_requested"):
                            break
                    if free_storage_mb()<BATCH_MP4_WORKSPACE_MB:
                        change(jid,state="paused",progress=0,error=None,
                               message="Waiting for completed downloads to free storage.")
                        break
                    run_queued_conversion(jid,vid,fmt,quality)
                    with mutex:
                        job=jobs.get(jid,{})
                        streak=streak+1 if transient_batch_failure(job) else 0
                        verification_streak=verification_streak+1 if job.get("error_code")=="youtube_verification_required" else 0
                        if verification_streak>=3:
                            source_pause=True
                            break
                        if jobs.get(jid,{}).get("state")=="paused":
                            break
                if source_pause:
                    break
            else:
                with ThreadPoolExecutor(max_workers=min(2,MAX_ACTIVE),
                                        thread_name_prefix="clip-batch") as executor:
                    futures=[executor.submit(run_queued_conversion,jid,vid,fmt,quality)
                             for jid,vid in pairs]
                    for future in as_completed(futures):
                        future.result()
            pairs=queue_delayed_retries(batch_id)
            if pairs is None:
                pairs=[]
                continue
            if not pairs:
                break
    except Exception:
        log.exception("Batch conversion crashed")
    finally:
        with mutex:
            now=time.time()
            batch=batches.get(batch_id)
            if not batch:return
            source_pause=bool(source_pause and not batch.get("stop_requested"))
            if source_pause:
                batch["source_blocked"]=True
                batch.pop("cooldown_until",None)
                batch.pop("waiting_for_queue",None)
            space_pause=(not source_pause and not batch.get("stop_requested") and any(
                jobs.get(jid,{}).get("state")=="paused" or
                (jobs.get(jid,{}).get("state")=="error" and
                 storage_error(jobs[jid].get("error")))
                for jid in ids))
            for jid in ids:
                item=jobs.get(jid)
                if not item:
                    continue
                if source_pause and item["state"] in ("queued","working","paused"):
                    item.update(state="paused",error=None,progress=0,
                                message="Waiting for source access to be restored.")
                elif space_pause and (item["state"] in ("queued","working","paused") or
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
                            "paused" if source_pause or space_pause else
                            "complete" if success==len(ids) else "partial" if success else "failed")
            batch["ended"]=now
            batch["message"]=("Stopped by user; completed videos remain downloadable"
                              if batch.get("stop_requested") else
                              "YouTube requires sign-in verification. Batch paused; all source links and completed videos are preserved." if source_pause else
                              "Storage nearly full. Download completed videos to resume automatically."
                              if space_pause else f"{success} of {len(ids)} videos converted")
            STORE.put("batch",batch_id,batch)


@app.post("/api/batches",status_code=202)
def create_batch(payload:BatchRequest,request:Request):
    if not payload.rights_confirmed:
        raise HTTPException(400,"Confirm you have permission to download all videos in this batch.")
    if payload.quality not in QUALITIES[payload.format]:
        raise HTTPException(400,"Choose a supported quality.")
    if payload.branding!="none" and payload.format!="mp4":
        raise HTTPException(400,"Bajo Mundo TV video branding requires MP4.")
    # Reject invalid inputs atomically and deduplicate canonical source URLs.
    ids=[]
    for link in payload.links:
        try: vid=source_url(link)
        except ValueError as exc: raise HTTPException(400,str(exc)) from exc
        if vid not in ids: ids.append(vid)
    if len(ids)<2:
        raise HTTPException(400,"Add at least two different videos.")
    if payload.branding=="bajo-mundo":
        try:
            bajo_mundo_logo()
        except Exception:
            log.exception("Bajo Mundo TV branding asset is unavailable")
            raise HTTPException(503,"The Bajo Mundo TV logo is unavailable. No videos were queued.")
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
                       "actual_quality":None,"error":None,"created":now,"batch_id":bid,
                       "branding":payload.branding,"brand_applied":False}
        for jid in jids:save_job(jid,True)
        batches[bid]={"id":bid,"state":"working","created":now,
                      "message":"Preparing batch…","job_ids":jids,
                      "artist_folder":artist_directory(payload.artist_folder),
                      "format":payload.format,"quality":payload.quality,"branding":payload.branding}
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
        batch.pop("cooldown_until",None)
        batch.pop("waiting_for_queue",None)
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
    return requeue_batch_items(bid, recover_stopped=False)


@app.post("/api/batches/{bid}/recover",status_code=202)
def recover_stopped_batch(bid:str):
    return requeue_batch_items(bid, recover_stopped=True)


def can_recheck(job):
    return transient_batch_failure(job) and int(job.get("retry_count",0)) in (2,3)


@app.post("/api/batches/{bid}/recheck",status_code=202)
def recheck_batch(bid:str):
    return requeue_batch_items(bid, recover_stopped=False, recheck=True)


def requeue_batch_items(bid, *, recover_stopped, recheck=False):
    with mutex:
        b=batches.get(bid)
        if not b: raise HTTPException(404,"This batch has expired.")
        if recover_stopped:
            if b["state"]!="stopped":
                raise HTTPException(409,"Only stopped batches can be resumed here.")
        elif b["state"] not in ("failed","partial"):
            raise HTTPException(409,"Only completed batches with failures can be retried.")
        items=[]
        for jid in b["job_ids"]:
            item=jobs.get(jid)
            if not item:
                continue
            stopped=recover_stopped and (item["state"]=="cancelled" or (
                b.get("source_blocked") and item["state"]=="error" and
                item.get("error_code")=="youtube_verification_required"))
            retry=(item["state"]=="error" and item.get("retryable",True)
                   and int(item.get("retry_count",0))<2)
            if recheck:
                retry=can_recheck(item)
            if stopped or retry:
                items.append(item)
        if not items:
            raise HTTPException(409,"No eligible videos remain.")
        waiting=sum(j["state"] in ("queued","working","receiving") for j in jobs.values())
        if waiting+len(items)>MAX_QUEUE_JOBS:
            raise HTTPException(503,"The queue is full.")
        if recheck:
            b["cooldown_until"]=max((item.get("ended") or time.time())+600 for item in items)
        for item in items:
            # Stopping a conversion does not spend a failed-video retry.
            attempts=int(item.get("retry_count",0))+int(item["state"]=="error")
            item.update(state="queued",progress=0,error=None,error_code=None,retryable=True,ended=None,
                        cancel_requested=False,retry_count=attempts,message="Conversion queued…")
            save_job(item["id"],True)
        if b.pop("source_blocked",False):
            b["source_retry_started_at"]=time.time()
        b.update(state="working",stop_requested=False,ended=None,
                 message="Resuming unfinished videos…" if recover_stopped else "Retrying failed videos…")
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
        if (not batch or batch.get("stop_requested") or batch.get("source_blocked")
                or batch["state"] not in ("paused","partial","failed")):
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
                           if batch.get("state")=="paused" and not batch.get("stop_requested")
                           and not batch.get("source_blocked")),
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
        if batch.get("source_blocked") and batch["state"]=="paused":
            if free_storage_mb()<BATCH_MP4_WORKSPACE_MB:
                raise HTTPException(409,"Download ready videos to free storage before resuming.")
            candidates=[jobs[jid] for jid in batch["job_ids"] if jid in jobs and (
                jobs[jid]["state"]=="paused" or
                (jobs[jid]["state"]=="error" and
                 jobs[jid].get("error_code")=="youtube_verification_required"))]
            waiting=sum(j["state"] in ("queued","working","receiving") for j in jobs.values())
            if waiting+len(candidates)>MAX_QUEUE_JOBS:
                raise HTTPException(503,"The conversion queue is full.")
            if not candidates:
                raise HTTPException(409,"No unfinished source-blocked videos remain.")
            for job in candidates:
                job.update(state="queued",progress=0,error=None,error_code=None,
                           retryable=True,cancel_requested=False,ended=None,
                           message="Waiting in batch…")
                save_job(job["id"],True)
            batch.pop("source_blocked",None)
            batch.pop("cooldown_until",None)
            batch.update(state="working",source_retry_started_at=time.time(),ended=None,
                         message="Checking source access…")
            STORE.put("batch",bid,batch)
            threading.Thread(target=convert_batch,args=(bid,),daemon=True).start()
            return public_batch(batch)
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
        return cleanup_saved_receipt(key,record,authorize=True)


def cleanup_saved_receipt(key,record,authorize=False):
    """Complete a journaled, generation-scoped save without browser state."""
    if record.get("status") not in ("complete","confirmed"):
        raise HTTPException(409,"The complete download has not finished. Server copies were retained.")
    ids=list(record["jobs"])
    if record.get("status")=="confirmed":
        return {"status":"downloaded","deleted":True,"job_ids":ids}
    if not authorize and not record.get("cleanup_authorized"):
        raise HTTPException(409,"A successful browser save has not been confirmed.")
    for jid,target in record["jobs"].items():
        job=jobs.get(jid)
        path=Path(job["file"]) if job and job.get("file") else None
        altered=bool(path and path.is_symlink())
        if path and path.is_file():
            stat=path.stat()
            altered=altered or stat.st_size!=target.get("bytes") or (
                target.get("mtime_ns") is not None and stat.st_mtime_ns!=target["mtime_ns"])
        if (not job or job.get("media_generation")!=target["generation"] or
            job.get("state") not in ("ready","downloaded") or altered):
            if record.pop("cleanup_authorized",False):
                record.update(status="superseded",cleanup_conflict=True)
                persist_download_receipt(key,record)
            raise HTTPException(409,"This receipt belongs to a different or expired conversion. Server copies were retained.")
        if transfer_refs.get(jid):
            raise HTTPException(409,"A transfer is still active. Confirm the save again when it finishes.")
    if authorize and not record.get("cleanup_authorized"):
        journal={**record,"cleanup_authorized":True}
        try:STORE.put("download_receipt",key,journal)
        except (OSError,sqlite3.OperationalError) as exc:
            raise HTTPException(503,"The file was saved, but server cleanup could not be recorded. Please confirm the save again.") from exc
        record.update(journal)
    finish_downloads(ids,True)
    if not all(jobs.get(jid,{}).get("state")=="downloaded" for jid in ids):
        raise HTTPException(503,"The file was saved, but server cleanup could not finish. Please confirm the save again.")
    record.update(status="confirmed",confirmed_at=time.time())
    record.pop("cleanup_authorized",None)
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
    raw_file=bool(single and not single.group(2))
    size=download_receipts[receipt_key(token)]["jobs"][ids[0]]["bytes"] if raw_file else None
    return {"token":token,"filename":filename,"job_ids":ids,
            "download_url":route+("&" if "?" in route else "?")+urlencode({"receipt":token}),
            "confirm_url":"/api/downloads/confirm","bytes":size,
            "range_supported":raw_file,"chunk_bytes":16*1024*1024 if raw_file else None}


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
    artist=artist_directory(batches.get(bid,{}).get("artist_folder",""))
    entries=[]
    lines=[f"Batch results: {len(ready)} of {len(items)} videos ready",""]
    for index,job in enumerate(items,1):
        title=safe_media_name(job.get("title") or "Video")
        if job["id"] in chosen and job["state"]=="ready" and job.get("file") and Path(job["file"]).is_file():
            dirname=f"{index:02d} - {title}"
            media=Path(job["file"])
            if artist:
                stem=safe_batch_title_for_legacy_browser(title)
                entries.append((f"{artist}/{index:03d} - {stem} - {job['id'][:12]}.{job['format']}",media))
            else:
                entries.append((f"{dirname}/{title}.{job['format']}",media))
            details=(f"Title: {job.get('title') or 'YouTube video'}\n"
                     f"Format: {job['format'].upper()}\n"
                     f"Quality: {job.get('actual_quality') or 'Unknown'}\n"
                     f"Source: {job_source(job)}\n")
            if not artist:
                entries.append((f"{dirname}/Video Info.txt",details))
            else:
                lines.append(details)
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
            ["ffprobe","-v","error","-show_entries",
             "format=duration,start_time:stream=codec_type,codec_name,height,duration,start_time,duration_ts,time_base",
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
        if not 0 < duration <= CONVERT_DURATION_LIMIT[fmt]+DURATION_PADDING_SECONDS:
            raise ValueError("The maximum "+fmt.upper()+" duration is 180 minutes (3 hours).")
        has_audio=any(x.get("codec_type")=="audio" for x in streams)
        has_video=any(x.get("codec_type")=="video" for x in streams)
        if fmt=="mp3" and not has_audio:
            raise ValueError("This file has no audio track to convert.")
        if fmt=="mp4" and not has_video:
            raise ValueError("An MP4 video requires a source file with a video track.")
        extent=audio_extent(metadata) if has_audio else None
        output_duration=extent["duration"] if fmt=="mp3" and extent else duration
        expected_audio_end=extent["end"] if fmt=="mp4" and extent else None
        # The shared processing slot prevents another media producer from
        # spending this space. Bound this encode too: a tiny compressed upload
        # can otherwise expand until it fills the entire volume.
        output_budget=min(FILE_LIMIT,shutil.disk_usage(MEDIA).free-MIN_FREE_MB*1048576)
        if output_budget<1048576:
            raise ValueError("Not enough temporary storage for this video. Save completed videos and retry.")
        change(jid,title=name,duration=int(duration),progress=15,message="Converting uploaded file…")
        cmd=["ffmpeg","-hide_banner","-nostdin","-loglevel","error",
             "-nostats","-progress","pipe:1","-y","-i",str(source)]
        if fmt=="mp3":
            if audio_output_bytes(output_duration,320 if quality==0 else quality)>output_budget:
                raise ValueError("The full MP3 needs more temporary storage. Save finished videos or select a lower audio quality.")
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
                      "-c:a","aac","-b:a","256k" if quality==0 else "128k","-ac","2"]
                # Bound a complete long encode by duration before it starts.
                # CRF retains quality when possible; VBV caps peaks so a tiny
                # compressed source cannot expand past its space allocation.
                audio_rate=(256 if quality==0 else 128) if has_audio else 0
                video_rate=min(50000,int(output_budget*8/duration/1000*.92)-audio_rate)
                if video_rate<250:
                    raise ValueError("The full video needs more temporary storage at this resolution. Save finished videos and retry.")
                cmd+=["-maxrate",str(video_rate)+"k","-bufsize",str(video_rate*2)+"k"]
            cmd+=["-movflags","+faststart"]
        cmd += ["-fs",str(output_budget),str(output)]
        run_conversion_ffmpeg(cmd,output,output_duration,jid=jid,byte_limit=output_budget)
        require_running(jid)
        if output.stat().st_size>FILE_LIMIT:
            raise ValueError("Converted file exceeds the maximum permitted size.")
        # FFmpeg may exit successfully after reaching -fs. Never publish that
        # shortened output as a complete conversion.
        try:
            verify_complete_media(output,output_duration,video=fmt=="mp4",audio=has_audio,
                                  expected_audio_end=expected_audio_end)
        except ValueError as exc:
            if output.stat().st_size>=output_budget*.98:
                raise ValueError("The full video needs more temporary storage. Save completed videos and retry.") from exc
            raise
        if fmt=="mp4" and has_audio:
            audio_details=mp4_audio_info(output)
            if audio_details.get("codec_name")!="aac" or int(audio_details.get("channels") or 0)>2:
                pause_if_low_capacity(jid,MIN_FREE_MB+(output.stat().st_size+1048575)//1048576)
        audio_meta=ensure_mp4_audio(output,duration=duration,jid=jid,expected_audio_end=expected_audio_end) if fmt=="mp4" and has_audio else {}
        verify_complete_media(output,output_duration,video=fmt=="mp4",audio=has_audio,
                              expected_audio_end=expected_audio_end)
        source.unlink(missing_ok=True)
        require_running(jid)
        change(jid,state="ready",progress=100,message="Ready to download",duration=round(output_duration),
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
        expected=min(MAX_UPLOAD_BYTES,int(file.size)) if file.size is not None else MAX_UPLOAD_BYTES
        with input_allocation(MEDIA,expected,job_key="clipconvert:"+jid,reserve_bytes=MIN_FREE_MB*1048576):
            with source.open("wb") as dst:
                while True:
                    chunk=await file.read(1024*1024)
                    if not chunk: break
                    size+=len(chunk)
                    if size>MAX_UPLOAD_BYTES:
                        raise HTTPException(413,"The file exceeds the "+str(MAX_UPLOAD_BYTES//1048576)+" MB limit.")
                    dst.write(chunk)
            if size<1024: raise HTTPException(400,"This media file is empty.")
    except BaseException as exc:
        with mutex:
            jobs.pop(jid,None)
            _last_saved.pop(jid,None)
            STORE.drop("job",jid)
        shutil.rmtree(folder,ignore_errors=True)
        if isinstance(exc,CapacityBusy):
            raise HTTPException(429,str(exc),headers={"Retry-After":"3"}) from exc
        if isinstance(exc,InsufficientInputSpace):
            raise HTTPException(507,str(exc)) from exc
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
def download(jid:str,request:Request,receipt:str|None=None):
    cleanup()
    with mutex:
        job=jobs.get(jid)
        if not job or job["state"]!="ready": raise HTTPException(404,"The download is no longer available.")
        file=Path(job["file"]); title=job.get("title") or "download"
        name=(re.sub(r"[^a-zA-Z0-9._ -]","",title).strip()[:90] or "download")+"."+job["format"]
    if not file.is_file(): raise HTTPException(404,"The file is no longer available.")
    return stream_file_after_download(file,name,
        "audio/mpeg" if job["format"]=="mp3" else "video/mp4",jid,
        batch_id=job.get("batch_id"),receipt=receipt,range_header=request.headers.get("range"))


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
