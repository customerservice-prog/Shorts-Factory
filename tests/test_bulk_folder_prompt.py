"""Regression checks for selecting a bulk-download destination before conversion."""
from pathlib import Path
import unittest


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


if __name__ == "__main__":
    unittest.main()
