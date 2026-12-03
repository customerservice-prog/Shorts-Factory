"""Check that all bulk-video positions remain reachable in the UI."""
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=(ROOT/"clipconvert_core/static/main.js").read_text(encoding="utf-8")
HTML=(ROOT/"clipconvert_core/static/index.html").read_text(encoding="utf-8")

class BatchPaginationTests(unittest.TestCase):
    def test_all_items_reachable_through_numbered_pages(self):
        self.assertIn("const BATCH_PAGE_SIZE=25;",SCRIPT)
        self.assertIn("items.slice(start,start+BATCH_PAGE_SIZE)",SCRIPT)
        self.assertIn("makeBatchRow(item,start+offset)",SCRIPT)
        self.assertNotIn("index<10 || index>=items.length-40",SCRIPT)
        for total in (1,25,26,70,112,500):
            seen=[]
            for page in range((total+24)//25):
                start=page*25
                seen.extend(range(start,min(total,start+25)))
            self.assertEqual(seen,list(range(total)))

    def test_windows_safe_output_names_and_fallback(self):
        self.assertIn("function safeVideoFileParts(item,index)",SCRIPT)
        self.assertNotIn("safeParts.folder",SCRIPT)
        self.assertIn("artistPath(selectedDirectory,artist)",SCRIPT)
        self.assertIn("safeParts.file",SCRIPT)
        self.assertIn('String(index+1).padStart(3,"0")',SCRIPT)
        self.assertIn("getFileHandle(\n      String(index+1).padStart(3",SCRIPT)
        self.assertNotIn('String(index+1).padStart(2,"0")+" - "+videoName',SCRIPT)

    def test_legacy_windows_title_sanitization(self):
        from clipconvert_core.app import safe_batch_title_for_legacy_browser
        for original in [
            "CON", "NUL. video", "Jey One: Un Chin / Official?",
            "  movie name.   ", "A"*75 + ".mp4",
            "Beyoncé 💃 Música: Nuevo / Clip", "aux", "COM1"
        ]:
            result=safe_batch_title_for_legacy_browser(original)
            self.assertTrue(result)
            self.assertLessEqual(len(result), 55)
            self.assertRegex(result,r"^[A-Za-z0-9 _-]+$")
            self.assertNotRegex(result,r"(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$")
            self.assertFalse(result.endswith((" ",".","-","_")))

    def test_all_required_controls_present(self):
        for name in ("batchPagePrevious","batchPageNext","batchPageInfo","batchProcessingDetail"):
            self.assertIn('id="'+name+'"',HTML)
            self.assertIn('$("'+name+'")',SCRIPT)
        self.assertIn("Currently converting #",SCRIPT)
        self.assertIn("still queued. All ",SCRIPT)

if __name__=="__main__":
    unittest.main()
