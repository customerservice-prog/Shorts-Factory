import unittest
from unittest.mock import patch
from clipconvert_core import app as core


class QueueSnapshotTests(unittest.TestCase):
    def test_positions_once_for_500_including_other_batch(self):
        jobs = {str(i):dict(id=str(i),state="queued",created=500-i,batch_id="b")
                for i in range(500)}
        batch = dict(id="b",job_ids=list(jobs),format="mp4",quality=0,state="working")
        jobs["other"]=dict(id="other",state="working",created=0)
        jobs["0"]["state"]="downloaded"
        with patch.object(core,"jobs",jobs), patch.object(core,"free_storage_mb",return_value=5000), \
             patch.object(core,"queue_positions",wraps=core.queue_positions) as positions:
            result=core.public_batch(batch)
            positions.assert_called_once_with()
            self.assertNotIn("queue_position",result["items"][0])
            self.assertEqual(result["items"][1]["queue_position"],500)
            self.assertEqual(result["items"][-1]["queue_position"],2)
            self.assertEqual(core.public(jobs["other"])["queue_position"],1)
