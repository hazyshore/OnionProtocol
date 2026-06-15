import tempfile
import unittest
import zipfile
from pathlib import Path

from ui.pages.koi_share_import import _share_import_collect_files, _share_import_extract_package


class ShareImportPreviewTests(unittest.TestCase):
    def test_plain_zip_pngs_are_collected_as_card_candidates(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            package = tmp_path / "plain_cards.zip"
            with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("root_card.png", b"\x89PNG\r\n\x1a\nroot")
                archive.writestr("nested/another_card.png", b"\x89PNG\r\n\x1a\nnested")
                archive.writestr("mods/example.zipmod", b"zipmod")
                archive.writestr("readme.txt", "hello")

            root, temp_holder = _share_import_extract_package(package)
            try:
                cards, mods = _share_import_collect_files(root)
                card_names = {path.name for path in cards}
                mod_names = {path.name for path in mods}

                self.assertEqual(card_names, {"root_card.png", "another_card.png"})
                self.assertEqual(mod_names, {"example.zipmod"})
            finally:
                if temp_holder is not None:
                    temp_holder.cleanup()

    def test_zip_package_rejects_path_traversal_member(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            package = tmp_path / "unsafe_share.zip"
            outside = tmp_path / "evil.txt"
            with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("cards/valid.png", b"\x89PNG\r\n\x1a\n")
                archive.writestr("../evil.txt", b"escaped")

            with self.assertRaises(RuntimeError):
                _share_import_extract_package(package)

            self.assertFalse(outside.exists())


if __name__ == "__main__":
    unittest.main()
