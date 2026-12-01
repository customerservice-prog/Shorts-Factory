"""One fair, interruptible media-work slot shared by both studio workflows.

This application runs one Uvicorn process. Serializing its disk-intensive
producers makes the existing source/output space plans meaningful: a second
converter cannot consume the space a running render has just budgeted. Uploads
and completed downloads remain responsive while a job owns the slot.
"""
from collections import deque
from contextlib import contextmanager
import shutil
import threading
import time


class CapacityBusy(RuntimeError):
    """A different media producer already owns the available storage budget."""


class InsufficientInputSpace(ValueError):
    """An incoming source does not fit alongside retained unsaved media."""


class ProcessingCapacity:
    def __init__(self):
        self._condition = threading.Condition(threading.RLock())
        self._waiting = deque()
        self._active = None
        self._allocation = None

    @contextmanager
    def slot(self, job_key, *, kind="studio", check_cancelled=None, on_wait=None):
        """Hold exclusive processing capacity; cancellation raises its own error.

        Nested stages may reacquire the same job key on the owning thread. A
        different key on that thread is a programming error, not a silent
        deadlock. Waiting callbacks run outside the scheduler lock.
        """
        job_key = str(job_key)
        owner = threading.get_ident()
        check = check_cancelled or (lambda: None)
        check()
        ticket = {"job_key": job_key, "kind": str(kind), "queued_at": time.time()}
        nested = False
        acquired = False
        with self._condition:
            if self._active and self._active["thread"] == owner:
                if self._active["job_key"] != job_key:
                    raise RuntimeError("A media worker cannot start a different job inside its processing slot.")
                self._active["depth"] += 1
                nested = acquired = True
            else:
                self._waiting.append(ticket)
        last_notice = None
        try:
            while not acquired:
                check()
                with self._condition:
                    if self._active is None and self._allocation is None and self._waiting[0] is ticket:
                        self._waiting.popleft()
                        self._active = {**ticket, "thread": owner, "depth": 1,
                                        "started_at": time.time()}
                        acquired = True
                        break
                now = time.monotonic()
                if on_wait is not None and (last_notice is None or now - last_notice >= 2):
                    on_wait()
                    last_notice = now
                with self._condition:
                    self._condition.wait(timeout=.25)
            check()
            yield
        finally:
            with self._condition:
                if acquired:
                    self._active["depth"] -= 1
                    if self._active["depth"] == 0:
                        self._active = None
                elif not nested:
                    self._waiting = deque(item for item in self._waiting if item is not ticket)
                self._condition.notify_all()

    def _check_input(self, path, byte_count, job_key, reserve_bytes):
        if byte_count < 0 or reserve_bytes < 0:
            raise ValueError("Input space requirements cannot be negative.")
        if byte_count == 0:
            return  # Same-volume rename/hardlink does not allocate media bytes.
        if self._active and self._active["job_key"] != job_key:
            raise CapacityBusy("Another video is processing. Wait for it to finish before receiving another source.")
        if self._allocation:
            raise CapacityBusy("Another video upload is being received. Wait for it to finish first.")
        if shutil.disk_usage(path).free < byte_count + reserve_bytes:
            raise InsufficientInputSpace("This video does not fit in the available processing space. Save finished videos to free space.")

    def ensure_input_capacity(self, path, byte_count, *, job_key=None, reserve_bytes=128*1024*1024):
        with self._condition:
            self._check_input(path, int(byte_count), job_key, int(reserve_bytes))

    @contextmanager
    def input_allocation(self, path, byte_count, *, job_key=None, reserve_bytes=128*1024*1024):
        """Guard a new media copy/write until complete, without blocking HTTP.

        Use zero bytes only for a rename or hardlink on the same filesystem.
        Such operations do not consume the running producer's free-space plan.
        All actual copies must hold this context through the final write.
        """
        byte_count = int(byte_count)
        ticket = None
        with self._condition:
            self._check_input(path, byte_count, job_key, int(reserve_bytes))
            if byte_count:
                ticket = {"job_key": job_key, "bytes": byte_count, "started_at": time.time()}
                self._allocation = ticket
        try:
            yield
        finally:
            if ticket is not None:
                with self._condition:
                    if self._allocation is ticket:
                        self._allocation = None
                    self._condition.notify_all()

    def status(self):
        with self._condition:
            now = time.time()
            active = None
            if self._active:
                active = {key: self._active[key] for key in
                          ("job_key", "kind", "queued_at", "started_at")}
                active["running_seconds"] = max(0, round(now - active["started_at"], 1))
            waiting = [{**item, "waiting_seconds": max(0, round(now - item["queued_at"], 1))}
                       for item in list(self._waiting)[:100]]
            return {"max_active": 1, "active_count": int(active is not None),
                    "waiting_count": len(self._waiting), "active": active, "waiting": waiting,
                    "receiving_count": int(self._allocation is not None),
                    "input_allocation": dict(self._allocation) if self._allocation else None}


_CAPACITY = ProcessingCapacity()


def processing_slot(job_key, *, kind="studio", check_cancelled=None, on_wait=None):
    return _CAPACITY.slot(job_key, kind=kind, check_cancelled=check_cancelled, on_wait=on_wait)


def capacity_status():
    return _CAPACITY.status()


def input_allocation(path, byte_count, *, job_key=None, reserve_bytes=128*1024*1024):
    return _CAPACITY.input_allocation(path, byte_count, job_key=job_key, reserve_bytes=reserve_bytes)


def ensure_input_capacity(path, byte_count, *, job_key=None, reserve_bytes=128*1024*1024):
    return _CAPACITY.ensure_input_capacity(path, byte_count, job_key=job_key, reserve_bytes=reserve_bytes)
