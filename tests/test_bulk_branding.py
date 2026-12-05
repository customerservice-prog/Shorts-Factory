"""Real FFmpeg watermark and durable 392-link queue regression tests."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from fastapi import HTTPException
from starlette.requests import Request
from clipconvert_core import app as core
from clipconvert_core.batch_branding import watermark_command


class BulkBrandingTests(unittest.TestCase):
    def test_392_jobs_persist_branding_and_mp3_rejects_it(self):
        links=[f"https://youtu.be/{n:011d}" for n in range(392)]
        request=Request({"type":"http","method":"POST","path":"/api/batches","headers":[]})
        payload=core.BatchRequest(links=links,format="mp4",branding="bajo-mundo",
                                  artist_folder="Bajo Mundo TV",rights_confirmed=True)
        with patch.object(core,"jobs",{}), patch.object(core,"batches",{}), \
             patch.object(core,"STORE",Mock()), patch.object(core,"cleanup"), \
             patch.object(core,"ensure_disk_space"), patch.object(core,"bajo_mundo_logo"), \
             patch.object(core.threading,"Thread"):
            result=core.create_batch(payload,request)
            self.assertEqual(result["total"],392)
            self.assertEqual(result["branding"],"bajo-mundo")
            self.assertEqual(result["artist_folder"],"Bajo Mundo TV")
            self.assertTrue(all(j["branding"]=="bajo-mundo" and not j["brand_applied"]
                                for j in core.jobs.values()))
            self.assertTrue(all(item["branding"]=="bajo-mundo" for item in result["items"]))
            self.assertEqual(core.batches[result["id"]]["branding"],"bajo-mundo")
            core.STORE.put.assert_called()
            with self.assertRaises(HTTPException) as e:
                core.create_batch(core.BatchRequest(links=links,format="mp3",branding="bajo-mundo",
                                                    rights_confirmed=True),request)
            self.assertEqual(e.exception.status_code,400)
            self.assertEqual(len(core.jobs),392)

    def test_logo_unavailable_never_queues_batch(self):
        request=Request({"type":"http","method":"POST","path":"/api/batches","headers":[]})
        payload=core.BatchRequest(links=["https://youtu.be/00000000001","https://youtu.be/00000000002"],
                                  format="mp4",branding="bajo-mundo",rights_confirmed=True)
        with patch.object(core,"jobs",{}), patch.object(core,"batches",{}), \
             patch.object(core,"bajo_mundo_logo",side_effect=ValueError("missing")):
            with self.assertRaises(HTTPException) as e:
                core.create_batch(payload,request)
            self.assertEqual(e.exception.status_code,503)
            self.assertFalse(core.jobs)

    def test_full_length_watermark_landscape_portrait_and_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            logo=root/"logo.png"
            Image.new("RGBA",(100,40),(255,0,0,220)).save(logo)
            for w,h,audio in ((320,180,True),(180,320,False)):
                with self.subTest(width=w,height=h,audio=audio):
                    src=root/f"source-{w}.mp4"
                    cmd=["ffmpeg","-v","error","-y","-f","lavfi","-i",
                         f"color=c=blue:s={w}x{h}:r=15:d=4"]
                    if audio:
                        cmd+=["-f","lavfi","-i","sine=frequency=440:duration=4",
                              "-c:a","aac"]
                    subprocess.run(cmd+["-c:v","libx264","-threads","2",str(src)],
                                   check=True,timeout=40)
                    out=root/f"out-{w}.mp4"
                    subprocess.run(watermark_command(src,logo,out),check=True,timeout=40,
                                   stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                    core.verify_complete_media(out,4,video=True,audio=audio)
                    for seconds in ("0","3"):
                        pixels=subprocess.check_output(["ffmpeg","-v","error","-ss",seconds,
                            "-i",str(out),"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-"],
                            timeout=30)
                        frame=Image.frombytes("RGB",(w,h),pixels)
                        r,g,b=frame.getpixel((w-12,h-12))
                        self.assertGreater(r,b)
                        self.assertGreater(frame.getpixel((20,20))[2],200)
                    if audio:
                        def audio_hash(path):
                            return subprocess.check_output(["ffmpeg","-v","error","-i",str(path),
                                "-map","0:a:0","-c","copy","-f","hash","-"],timeout=30)
                        self.assertEqual(audio_hash(src),audio_hash(out))

    def test_failed_render_cannot_replace_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"source.mp4"
            src.write_bytes(b"original")
            with patch.object(core,"require_running"), patch.object(core,"change"), \
                 patch.object(core,"bajo_mundo_logo",return_value=Path(tmp)/"logo.png"), \
                 patch.object(core,"run_conversion_ffmpeg",side_effect=ValueError("render failed")):
                with self.assertRaises(ValueError):
                    core.apply_batch_watermark(src,4,jid="test",audio=False)
            self.assertEqual(src.read_bytes(),b"original")
            self.assertFalse((Path(tmp)/"bajo-mundo-test.mp4").exists())
