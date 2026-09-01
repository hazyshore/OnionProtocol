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

    def test_categorized_folder_collects_valid_zipmod_outside_mods_directory(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mod = root / "人物卡orMOD" / "作者" / "sample.zipmod"
            mod.parent.mkdir(parents=True)
            with zipfile.ZipFile(mod, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr(
                    "manifest.xml",
                    "<manifest><guid>com.example.sample</guid><name>Sample</name></manifest>",
                )
                archive.writestr("abdata/sample", b"mod")

            _cards, mods = _share_import_collect_files(root)

            self.assertEqual(mods, [mod])

    def test_categorized_folder_does_not_treat_unrelated_zip_as_mod(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            archive_path = root / "作者" / "普通下载.zip"
            archive_path.parent.mkdir(parents=True)
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("readme.txt", "not a mod")

            _cards, mods = _share_import_collect_files(root)

            self.assertEqual(mods, [])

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
