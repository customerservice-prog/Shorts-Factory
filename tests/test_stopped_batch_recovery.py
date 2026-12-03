"""Recovery tests for a stopped batch with previously saved My Book files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from clipconvert_core import app as core


class StoppedBatchRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.patches=[]
        self.store=Mock()
        for name,value in (
            ("jobs",{}),("batches",{}),("STORE",self.store),
            ("_last_saved",{}),("MAX_QUEUE_JOBS",512)):
            p=patch.object(core,name,value);p.start();self.addCleanup(p.stop)
        self.bid="f2ed03d1"+"a"*24
        ids=[]
        for i in range(112):
            jid=f"{i:032x}"
            ids.append(jid)
            state="downloaded" if i<65 else "error" if i<71 else "cancelled"
            core.jobs[jid]={"id":jid,"state":state,"batch_id":self.bid,
                            "format":"mp4","quality":0,"video_id":f"https://www.youtube.com/watch?v={i:011d}",
                            "retryable":True,"retry_count":0,
                            "cancel_requested":True if state=="cancelled" else False,
                            "title":f"Video {i}"}
        core.batches[self.bid]={"id":self.bid,"job_ids":ids,"format":"mp4",
                                 "quality":0,"state":"stopped",
                                 "stop_requested":True}

    def test_resume_only_stopped_and_failed_never_downloaded(self):
        with patch.object(core,"free_storage_mb",return_value=3000):
            self.assertTrue(core.recover_stopped_batch(self.bid,start_worker=False))
        results=[core.jobs[jid] for jid in core.batches[self.bid]["job_ids"]]
        self.assertEqual([x["state"] for x in results].count("downloaded"),65)
        self.assertEqual([x["state"] for x in results].count("queued"),47)
        self.assertEqual([x["retry_count"] for x in results[65:71]],[1]*6)
        self.assertTrue(all(not x["cancel_requested"] for x in results[71:]))
        self.assertFalse(core.batches[self.bid]["stop_requested"])
        self.assertEqual(core.batches[self.bid]["state"],"working")
        self.assertFalse(core.recover_stopped_batch(self.bid,start_worker=False))
        self.assertTrue(core.batches[self.bid]["recovery_activated"])

    def test_storage_pressure_pauses_instead_of_restarting(self):
        with patch.object(core,"free_storage_mb",return_value=200):
            self.assertTrue(core.recover_stopped_batch(self.bid,start_worker=False))
        self.assertEqual(core.batches[self.bid]["state"],"paused")
        self.assertEqual(sum(x["state"]=="paused" for x in core.jobs.values()),47)
        self.assertEqual(sum(x["state"]=="downloaded" for x in core.jobs.values()),65)

    def test_specific_batch_match_only(self):
        core.batches[self.bid]["state"]="complete"
        with patch.object(core,"recover_stopped_batch") as recovery:
            core.recover_requested_jey_one_batch()
            recovery.assert_not_called()


if __name__=="__main__":
    unittest.main()
