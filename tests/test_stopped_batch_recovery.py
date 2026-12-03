"""Exercise the queue transition without starting servers or media downloads."""
import ast
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock


class RecoveryTest(unittest.TestCase):
    def test_stopped_batch(self):
        src = Path(__file__).resolve().parents[1]/"clipconvert_core"/"app.py"
        fn = next(n for n in ast.parse(src.read_text(encoding="utf-8")).body
                  if getattr(n, "name", None) == "requeue_batch_items")
        jobs = {i: dict(id=i, state=s) for i,s in enumerate(
            ["downloaded","ready","error","cancelled","error","error"])}
        jobs[3].update(cancel_requested=True, retry_count=2)
        jobs[4]["retryable"] = False
        jobs[5]["retry_count"] = 2
        b = dict(job_ids=list(jobs), state="stopped", stop_requested=True)
        with tempfile.TemporaryDirectory() as tmp:
            ns = dict(mutex=threading.RLock(), batches={"abc":b}, jobs=jobs,
                      MEDIA=Path(tmp), threading=Mock(), STORE=Mock(),
                      HTTPException=ValueError, save_job=Mock(), public_batch=dict,
                      convert_batch=Mock(), MAX_QUEUE_JOBS=1)
            exec(compile(ast.Module(body=[fn], type_ignores=[]), str(src), "exec"),ns)
            run = ns["requeue_batch_items"]
            with self.assertRaises(ValueError):
                run("abc", recover_stopped=False)
            with self.assertRaises(ValueError):
                run("abc", recover_stopped=True)
            self.assertTrue(b["stop_requested"])
            ns["save_job"].assert_not_called()
            ns["MAX_QUEUE_JOBS"]=2
            run("abc", recover_stopped=True)
            self.assertFalse(b["stop_requested"])
            self.assertFalse(jobs[3]["cancel_requested"])
            self.assertEqual([j["state"] for j in jobs.values()],
                             ["downloaded","ready","queued","queued","error","error"])
            self.assertEqual([jobs[i]["retry_count"] for i in (2,3)], [1,2])
            with self.assertRaises(ValueError):
                run("abc", recover_stopped=True)
            ns["threading"].Thread.return_value.start.assert_called_once()
