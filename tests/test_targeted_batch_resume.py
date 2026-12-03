"""One-time startup resume of the user's exact stopped 112-video batch."""
import unittest
from unittest.mock import Mock,patch
from clipconvert_core import app as core

class TargetedResumeTests(unittest.TestCase):
    def setUp(self):
        self.bid="f2ed03d1"+"f"*24
        self.store=Mock()
        self.patches=[
            patch.object(core,"batches",{self.bid:{
                "id":self.bid,"job_ids":[f"{i:032x}" for i in range(112)],
                "format":"mp4","state":"stopped","stop_requested":True}}),
            patch.object(core,"STORE",self.store)
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_calls_existing_recover_once_for_matching_batch(self):
        def move_to_working(bid):
            self.assertEqual(bid,self.bid)
            core.batches[bid]["state"]="working"
        with patch.object(core,"recover_stopped_batch",side_effect=move_to_working) as fn:
            self.assertTrue(core.resume_requested_112_video_batch_once())
            self.assertTrue(core.batches[self.bid]["recovery_activated"])
            self.assertFalse(core.resume_requested_112_video_batch_once())
            fn.assert_called_once_with(self.bid)

    def test_never_touches_other_batch(self):
        core.batches[self.bid]["job_ids"]=["other"]
        with patch.object(core,"recover_stopped_batch") as fn:
            self.assertFalse(core.resume_requested_112_video_batch_once())
            fn.assert_not_called()

    def test_recovery_failure_leaves_retryable_stopped_record(self):
        with patch.object(core,"recover_stopped_batch",side_effect=core.HTTPException(409,"Busy")):
            self.assertFalse(core.resume_requested_112_video_batch_once())
        self.assertFalse(core.batches[self.bid].get("recovery_activated",False))
        self.assertEqual(core.batches[self.bid]["state"],"stopped")

if __name__=="__main__":
    unittest.main()
