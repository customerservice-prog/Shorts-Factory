import ast
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock


class CooldownTest(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1]/"clipconvert_core"/"app.py"
        names = {"auto_retry_eligible","can_recheck","convert_batch","wait_batch_cooldown","queue_delayed_retries","transient_batch_failure","recent_verification_streak"}
        funcs = [n for n in ast.parse(path.read_text(encoding="utf-8")).body
                 if getattr(n,"name",None) in names]
        self.jobs = {i:dict(id=i,video_id=str(i),state="queued") for i in range(500)}
        self.batch = dict(job_ids=list(self.jobs),format="mp4",quality=1080)
        self.now = 1000
        def sleep(t):
            self.now += t
        self.ns = dict(jobs=self.jobs,batches={"b":self.batch},mutex=threading.RLock(),
                       time=Mock(time=lambda:self.now,sleep=sleep),STORE=Mock(),save_job=Mock(),
                       storage_error=lambda msg:False,free_storage_mb=lambda:9999,
                       MAX_QUEUE_JOBS=512,BATCH_MP4_WORKSPACE_MB=2000)
        exec(compile(ast.Module(body=funcs,type_ignores=[]),str(path),"exec"),self.ns)

    def test_500_mixed_items(self):
        self.jobs[0]["state"]="downloaded"
        self.jobs[1]["state"]="ready"
        calls=[]
        def run(i,*args):
            calls.append(i)
            j=self.jobs[i]
            if i in (2,3,4) and (i==4 or not j.get("retry_count")):
                j.update(state="error",error_code="conversion_failed")
            elif i==5:
                j.update(state="error",error_code="facebook_login_required",retryable=False)
            else:
                j.update(state="ready")
        self.ns["run_queued_conversion"]=run
        self.ns["convert_batch"]("b")
        self.assertEqual(calls,list(range(2,500))+[2,3,4,4,4])
        self.assertEqual(self.now,3400)
        self.assertEqual(self.batch["state"],"partial")
        self.assertEqual(self.jobs[0]["state"],"downloaded")
        self.assertEqual(self.jobs[4]["retry_count"],3)

    def test_stop_during_restored_cooldown(self):
        self.batch.update(cooldown_until=1300)
        self.ns["time"].sleep=lambda t:self.batch.update(stop_requested=True)
        self.assertFalse(self.ns["wait_batch_cooldown"]("b"))
        self.assertEqual(self.ns["queue_delayed_retries"]("b"),[])

    def test_recheck_limit(self):
        eligible=self.ns["can_recheck"]
        j=dict(state="error",retry_count=2,error_code="youtube_reload")
        self.assertTrue(eligible(j))
        self.assertTrue(eligible(dict(j,retry_count=3)))
        self.assertFalse(eligible(dict(j,retry_count=4)))
        self.assertTrue(eligible(dict(j,error_code="youtube_verification_required")))
        self.assertFalse(eligible(dict(j,error_code="youtube_restricted",retryable=False)))
        self.assertFalse(eligible(dict(j,state="downloaded")))

    def test_three_delayed_passes_and_queue_pressure(self):
        for j in self.jobs.values():
            j["state"]="downloaded"
        run=self.ns["queue_delayed_retries"]
        for attempt,delay in enumerate((300,600,1200),1):
            for i,code in enumerate(("youtube_reload","youtube_verification_required")):
                self.jobs[i].update(state="error",error_code=code)
            self.ns["MAX_QUEUE_JOBS"]=1
            self.assertIsNone(run("b"))
            self.assertEqual(self.jobs[0].get("retry_count",0),attempt-1)
            self.ns["MAX_QUEUE_JOBS"]=512
            self.assertEqual(run("b"),[(0,"0"),(1,"1")])
            self.assertEqual(self.batch["cooldown_until"],self.now+delay)
            self.assertEqual(self.jobs[0]["retry_count"],attempt)
        self.jobs[0].update(state="error",error_code="youtube_reload")
        self.jobs[1].update(state="downloaded")
        self.assertEqual(run("b"),[])

    def test_repeated_verification_pauses_without_losing_jobs(self):
        self.batch["job_ids"]=list(range(7))
        self.jobs[0]["state"]="downloaded"
        calls=[]
        def run(i,*args):
            calls.append(i)
            self.jobs[i].update(state="error",error_code="youtube_verification_required",ended=self.now)
        self.ns["run_queued_conversion"]=run
        self.ns["convert_batch"]("b")
        self.assertEqual(calls,[1,2,3])
        self.assertEqual(self.now,1000)
        self.assertEqual(self.batch["state"],"paused")
        self.assertTrue(self.batch["source_blocked"])
        self.assertEqual(self.jobs[0]["state"],"downloaded")
        self.assertEqual([self.jobs[i]["state"] for i in range(4,7)],["paused"]*3)
        self.assertEqual(self.batch["job_ids"],list(range(7)))
        self.assertNotIn("cooldown_until",self.batch)

    def test_restart_pauses_existing_challenge_before_another_request(self):
        self.batch.update(job_ids=list(range(7)),created=800,cooldown_until=1500)
        for i in range(3):
            self.jobs[i].update(state="error",error_code="youtube_verification_required",ended=900+i)
        self.ns["run_queued_conversion"]=Mock()
        self.ns["convert_batch"]("b")
        self.ns["run_queued_conversion"].assert_not_called()
        self.assertTrue(self.batch["source_blocked"])
        self.assertEqual(self.batch["state"],"paused")
        self.assertEqual(self.now,1000)
        self.assertNotIn("cooldown_until",self.batch)

    def test_old_verification_errors_do_not_block_explicit_new_attempt(self):
        self.batch.update(job_ids=list(range(7)),created=800,source_retry_started_at=1000)
        for i in range(3):
            self.jobs[i].update(state="error",error_code="youtube_verification_required",ended=900+i)
        self.assertFalse(self.ns["recent_verification_streak"](self.batch,list(self.jobs.values())))
