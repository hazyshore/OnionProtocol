"""Small, non-asset tests plus optional read-only local Studio verification."""
import gzip
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from collections import Counter

import motion_reader as mr

def message(text):
    raw=text.encode()
    return bytes([len(raw)])+raw

class ReaderTests(unittest.TestCase):
    def test_dat_and_png(self):
        transform=struct.pack("<9f",0,0,0,0,18,0,1,1,1)
        header=message("【pose】")+struct.pack("<ii",101,1)+message("静态测试")
        body=struct.pack("<iiif",0,0,1,.5)+bytes(10)+bytes([1]*8)+struct.pack("<ii",1,1)+transform+bytes(4)
        for prefix in (b"",b"\x89PNG\r\n\x1a\n"+struct.pack(">I4sI",0,b"IEND",0xae426082)):
            parsed=mr.pose_file(prefix+header+body)
            self.assertEqual(parsed["fk"][1][4],18)
            self.assertEqual(parsed["base"],(0,0,1))
        legacy=struct.pack("<i",1)+message("cf_j_head")+transform
        for flag,data in [(0,legacy),(1,gzip.compress(legacy))]:
            self.assertEqual(mr.pose_file(b"f3p"+bytes([flag])+data)["fk"]["cf_j_head"][4],18)
        for bad in [b"f3p\x00"+struct.pack("<i",100000),header+body[:-6],b"f3p\x01broken"]:
            with self.assertRaises((ValueError,mr.zlib.error)):mr.pose_file(bad)

    def test_manifest(self):
        raw=b"""<manifest><AnimationLoader>
        <Animation><Path>studio/anime/00.unity3d</Path><Controller>walk_run</Controller>
        <AnimationName>Walk</AnimationName><ClipName>f_aruki_00_00_01</ClipName></Animation>
        <Animation><PathFemale>a</PathFemale><PathMale>b</PathMale></Animation>
        </AnimationLoader></manifest>"""
        stats=Counter()
        rows=list(mr.xml_entries(raw,stats))
        self.assertEqual(rows,[("studio/anime/00.unity3d","walk_run","f_aruki_00_00_01","Walk","Animation Loader")])
        self.assertEqual(stats["multi"],1)
        with self.assertRaises(ValueError):list(mr.xml_entries(b'<!DOCTYPE data><data/>',Counter()))
        if not os.environ.get("ONION_MOTION_ROOT"):return
        root=Path(os.environ["ONION_MOTION_ROOT"])
        rig=set(x[0] for x in json.loads(Path(os.environ["ONION_RIG_PACKET"]).read_text(encoding="utf8"))["characterPreview"]["motion"]["bindingTable"])
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/"fixture.xml").write_bytes(raw)
            result=mr.scan_loader(root,folder,rig,folder)
            self.assertEqual(result["items"][0]["origin"],"xml")
            source=mr.open_loader(folder,root,result["items"][0]["ref"])
            self.assertGreater(source["duration"],1)
            self.assertGreater(len(source["bindings"]),50)
            print("Animation Loader XML → local single-character clip OK")

    def test_no_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/"allowed").mkdir()
            (folder/"outside").write_bytes(b"test")
            with self.assertRaises(ValueError):mr.checked(folder/"allowed","../outside")

if __name__=="__main__":unittest.main()
