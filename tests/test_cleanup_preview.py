import io
import json
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from cleanup_preview import preview_frame
import cleanup_preview


class ProcessedFramePreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.logo=self.folder/"bajo.png"
        logo=Image.new("RGBA",(170,80),(0,0,0,0))
        ImageDraw.Draw(logo).rounded_rectangle((1,1,167,78),radius=12,fill=(70,245,30,255))
        logo.save(self.logo)
        image=Image.new("RGB",(500,700),(22,62,205))
        draw=ImageDraw.Draw(image)
        draw.rectangle((60,70,190,150),fill=(235,25,15))
        frame=io.BytesIO()
        image.save(frame,format="JPEG",quality=95)
        self.raw=frame.getvalue()
        self.mask=[{"x":10,"y":9,"w":34,"h":14}]

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required for true edited preview")
    def test_changes_old_graphic_and_adds_logo_without_overwriting_source(self):
        data=preview_frame(self.raw,self.mask,self.logo,logo_size=24)
        with Image.open(io.BytesIO(data)) as output:
            self.assertEqual(output.size,(500,700))
            erased=output.convert("RGB").getpixel((110,105))
            self.assertGreater(erased[2],erased[0],erased)
            newlogo=output.convert("RGB").getpixel((410,43))
            self.assertGreater(newlogo[1],newlogo[0]+45,newlogo)
        with Image.open(io.BytesIO(self.raw)) as original:
            red=original.getpixel((110,105))
            self.assertGreater(red[0],red[2]+90,red)
        self.assertGreater(len(data),2000)

    def test_no_cleanup_does_not_claim_old_graphic_removed(self):
        data=preview_frame(self.raw,[],None)
        with Image.open(io.BytesIO(data)) as output:
            red=output.getpixel((110,105))
            self.assertGreater(red[0],red[2]+80,red)

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required")
    def test_crop_reduces_height_and_logo_stays_visible(self):
        data=preview_frame(self.raw,self.mask,self.logo,
                           crop_top=10,crop_bottom=10,
                           position="bottom_left",logo_size=24)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.width,500)
            self.assertAlmostEqual(image.height,560,delta=2)

    def test_bad_image_masks_and_dimensions_are_rejected(self):
        for data in (b"",b"not-an-image",b"\xff\xd8\xff"):
            with self.assertRaises(ValueError):
                preview_frame(data,[],None)
        with self.assertRaises(ValueError):
            preview_frame(self.raw,[{"x":1,"y":1,"w":99,"h":40}],None)
        with self.assertRaises(ValueError):
            preview_frame(self.raw,[],self.logo,logo_size=80)

    @staticmethod
    def large_preview_fixture():
        frame=io.BytesIO()
        Image.new("RGB",(1920,1080),"navy").save(frame,format="PNG")
        masks=[{"x":x,"y":y,"w":20,"h":10}
               for y in (5,35,65) for x in (2,26,50,74)]
        return frame.getvalue(),masks

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required for real large-plan preview")
    def test_twelve_mask_preview_uses_private_script_and_preserves_api_headers(self):
        from fastapi.testclient import TestClient
        import app as studio
        raw,masks=self.large_preview_fixture()
        artifacts=[]
        original_run=subprocess.run

        def inspect_and_encode(command,*args,**kwargs):
            self.assertNotIn("-filter_complex",command)
            self.assertTrue(all(len(value.encode())<128*1024 for value in command))
            script=Path(command[command.index("-filter_complex_script")+1])
            graph=script.read_text(encoding="utf-8")
            self.assertGreater(len(graph.encode()),128*1024,
                               "Use the real graph that previously failed the Linux argv limit")
            self.assertEqual(stat.S_IMODE(script.stat().st_mode),0o600)
            mask_paths=[Path(value) for value in re.findall(r"removelogo=filename=([^,;]+)",graph)]
            self.assertEqual(len(mask_paths),12)
            self.assertTrue(all(path.is_file() and path.parent==script.parent for path in mask_paths))
            artifacts.extend([script,*mask_paths])
            result=original_run(command,*args,**kwargs)
            self.assertTrue(all(path.exists() for path in artifacts),"Files must survive the encoder lifetime")
            return result

        client=TestClient(studio.app)
        self.addCleanup(client.close)
        with patch.object(studio,"PASSWORD","preview-script-test"), \
                patch.object(studio,"HOSTED",True), \
                patch.object(cleanup_preview.subprocess,"run",side_effect=inspect_and_encode):
            response=client.post("/api/cleanup/preview",headers={"X-Access-Key":"preview-script-test"},
                data={"cleanup_regions":json.dumps(masks),"cleanup_authorized":"true",
                      "cleanup_mode":"deep","logo_already_embedded":"true"},
                files={"frame":("frame.png",raw,"image/png")})
        self.assertEqual(response.status_code,200,response.text[:200] if response.status_code!=200 else "")
        self.assertEqual(response.headers["content-type"],"image/jpeg")
        self.assertEqual(response.headers["x-cleanup-applied"],"12")
        self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertIn("not a full-video quality certification",response.headers["x-preview-notice"])
        self.assertTrue(response.content.startswith(b"\xff\xd8"))
        with Image.open(io.BytesIO(response.content)) as image:
            self.assertEqual(image.size,(1920,1080))
        self.assertGreater(len(response.content),2000)
        self.assertEqual(len(artifacts),13)
        self.assertTrue(all(not path.exists() for path in artifacts))
        self.assertFalse(artifacts[0].parent.exists())
        self.assertNotIn("shorts-preview-",str(response.headers))

    def test_failed_large_preview_removes_private_graph_and_masks_without_path_disclosure(self):
        raw,masks=self.large_preview_fixture()
        for error in ("encoder","timeout","os"):
            with self.subTest(error=error):
                artifacts=[]

                def interrupted(command,*args,**kwargs):
                    script=Path(command[command.index("-filter_complex_script")+1])
                    graph=script.read_text(encoding="utf-8")
                    mask_paths=[Path(value) for value in re.findall(r"removelogo=filename=([^,;]+)",graph)]
                    artifacts.extend([script,*mask_paths])
                    self.assertEqual(len(mask_paths),12)
                    self.assertTrue(all(path.is_file() for path in artifacts))
                    if error=="encoder":raise subprocess.CalledProcessError(1,command,stderr=str(script))
                    if error=="timeout":raise subprocess.TimeoutExpired(command,30)
                    raise OSError(5,"fixture write error",str(script))

                with patch.object(cleanup_preview.subprocess,"run",side_effect=interrupted), \
                        self.assertRaisesRegex(ValueError,"^FFmpeg could not render the selected cleanup areas$"):
                    preview_frame(raw,masks)
                self.assertTrue(all(not path.exists() for path in artifacts))
                self.assertFalse(artifacts[0].parent.exists())


if __name__=="__main__":
    unittest.main()
