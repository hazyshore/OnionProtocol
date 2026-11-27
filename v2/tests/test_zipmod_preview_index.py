import tempfile
import unittest
import zipfile
from pathlib import Path

from core.koi_loader.zipmod_preview_index import read_zipmod_chalist_entries


class ZipmodPreviewIndexTests(unittest.TestCase):
    def test_reads_character_chalist_csv(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "character.zipmod"
            rows = [
                ["105"],
                ["0"],
                ["abdata/list/characustom/test.csv"],
                ["ID", "Name", "MainAB", "MainData", "ThumbAB", "ThumbTex"],
                ["61021", "Example", "abdata/example.unity3d", "data", "", ""],
            ]
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("abdata/list/characustom/test.csv", "\n".join(",".join(row) for row in rows))

            entries = read_zipmod_chalist_entries(path)

            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].category_no, 105)
            self.assertEqual(entries[0].id, 61021)
            self.assertEqual(entries[0].list_name, "test")

    def test_reads_studio_itemlist_csv(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "studio.zipmod"
            csv_text = "\n".join(
                [
                    "管理番号,大きい項目,中間項目,名称,マニフェスト,バンドルパス,ファイルパス",
                    "06267,860,0629,axe,abdata,studio/axe.unity3d,axe",
                ]
            )
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("abdata/studio/info/axe/ItemList_01_860_0629.csv", csv_text)

            entries = read_zipmod_chalist_entries(path)

            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].category_no, 629)
            self.assertEqual(entries[0].id, 6267)
            self.assertEqual(entries[0].list_name, "studio_item")
            self.assertEqual(entries[0].name, "axe")
            self.assertEqual(entries[0].main_ab, "abdata/studio/axe.unity3d")


if __name__ == "__main__":
    unittest.main()
