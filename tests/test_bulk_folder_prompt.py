"""Regression checks for selecting a bulk-download destination before conversion."""
from pathlib import Path
import unittest
from collections import defaultdict
from unittest.mock import patch, Mock
from pydantic import ValidationError
from starlette.requests import Request
from clipconvert_core import app as core


SCRIPT = (Path(__file__).resolve().parents[1] / "clipconvert_core" / "static" / "main.js").read_text(encoding="utf-8")


class BulkFolderPromptTests(unittest.TestCase):
    def test_folder_picker_precedes_batch_creation(self):
        submit = SCRIPT.split("async function submitConversion(e){", 1)[1].split("\nfunction resetConverter()", 1)[0]
        self.assertLess(submit.index('window.showDirectoryPicker({mode:"readwrite"})'), submit.index('fetch("/api/batches"'))
        self.assertLess(submit.index('if(!$("rightsCheck").checked)'), submit.index('window.showDirectoryPicker'))
        self.assertIn('if(error.name==="AbortError")', submit)
        self.assertIn('return;\n    }\n  }\n  conversionBusy(true);', submit)

    def test_selected_folder_applies_only_to_new_batch(self):
        submit = SCRIPT.split("async function submitConversion(e){", 1)[1].split("\nfunction resetConverter()", 1)[0]
        self.assertLess(submit.index('activateBatchContext(data.id)'), submit.index('autoSaveDirectory=bulkDirectory'))
        self.assertIn('batchDownloadModes.set(data.id,"auto")', submit)
        self.assertIn('autoSavePaused=false', submit)
        self.assertIn('void autoSavePump()', submit)
        self.assertIn('changeDownloadMode("manual")', submit)

    def test_five_hundred_mp4_links_fit_the_persistent_batch_queue(self):
        urls = [f"https://www.youtube.com/watch?v={n:011d}" for n in range(500)]
        payload = core.BatchRequest(links=urls, format="mp4", quality=0, rights_confirmed=True)
        self.assertGreaterEqual(core.MAX_QUEUE_JOBS, 500)
        self.assertEqual(core.MAX_BATCH_LINKS, 500)
        with self.assertRaises(ValidationError):
            core.BatchRequest(links=urls + [urls[0]], format="mp4", rights_confirmed=True)
        with (
            patch.object(core, "jobs", {}),
            patch.object(core, "batches", {}),
            patch.object(core, "STORE", Mock()),
            patch.object(core, "cleanup"),
            patch.object(core, "ensure_disk_space"),
            patch.object(core, "client_key", return_value="synthetic-test"),
            patch.object(core.threading, "Thread") as start_worker,
        ):
            request = Request({"type": "http", "method": "POST", "path": "/api/batches", "headers": []})
            batch = core.create_batch(payload, request)
            self.assertEqual(batch["total"], 500)
            self.assertEqual(len(batch["items"]), 500)
            self.assertEqual(batch["state"], "working")
            self.assertEqual(len(core.jobs), 500)
            start_worker.assert_called_once()


if __name__ == "__main__":
    unittest.main()
