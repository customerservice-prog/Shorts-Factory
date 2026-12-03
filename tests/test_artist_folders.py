import unittest
from unittest.mock import patch
from clipconvert_core import app as core


class ArtistFolders(unittest.TestCase):
    def test_safe_name(self):
        self.assertEqual(core.artist_directory("../Jey One/"), "Jey One")
        self.assertEqual(core.artist_directory("CON.mp4"), "Artist CON.mp4")
        self.assertEqual(core.artist_directory("El Ñaño"), "El Ñaño")

    def test_flat_zip(self):
        items=[dict(id=str(i),file=__file__,title="Title",state="ready",format="mp4",
                    video_id="abcdefghijk") for i in range(3)]
        with patch.dict(core.batches,{"abc":{"artist_folder":"Jey One"}}), \
             patch.object(core,"batch_download_snapshot",return_value=(items,items,"route")), \
             patch.object(core,"stream_zip") as stream:
            core.download_batch("abc")
            entries=stream.call_args.args[0]
            paths=[p for p,_ in entries if p.endswith(".mp4")]
            self.assertEqual(len(set(paths)),3)
            self.assertTrue(all(p.startswith("Jey One/") and p.count("/")==1 for p in paths))
