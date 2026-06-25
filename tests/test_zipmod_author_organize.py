import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.koi_loader.zipmod_cache import (
    build_global_zipmod_index,
    load_global_zipmod_scan,
    organize_zipmods_by_author_from_global_index,
)


def _write_zipmod(path: Path, guid: str, author: str = "Test Author") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1">
  <guid>{guid}</guid>
  <name>{guid}</name>
  <version>1.0</version>
  <author>{author}</author>
</manifest>
""".encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.xml", manifest)


class ZipmodAuthorOrganizeTests(unittest.TestCase):
    def test_sideloader_modpack_top_level_directories_are_skipped(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            skipped = root / "Sideloader Modpack - Animations" / "anim.zipmod"
            moved_source = root / "Loose" / "loose.zipmod"
            _write_zipmod(skipped, "com.example.anim")
            _write_zipmod(moved_source, "com.example.loose")

            build_global_zipmod_index(
                [
                    {
                        "source_key": "mod_repository",
                        "source_label": "Mod 仓库",
                        "game": "repository",
                        "root": str(root),
                    }
                ],
                cache_path=cache_path,
            )

            result = organize_zipmods_by_author_from_global_index(
                source_keys=("mod_repository",),
                cache_path=cache_path,
            )

            self.assertTrue(skipped.exists())
            self.assertFalse(moved_source.exists())
            self.assertTrue((root / "ForCharactersLoading" / "Test Author" / "loose.zipmod").exists())
            self.assertEqual(result.skipped_excluded, 1)
            self.assertEqual(result.moved, 1)

    def test_same_name_same_size_duplicate_is_recycled_instead_of_renamed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "Loose" / "dup.zipmod"
            existing = root / "ForCharactersLoading" / "Test Author" / "dup.zipmod"
            _write_zipmod(source, "com.example.dup")
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(source.read_bytes())

            build_global_zipmod_index(
                [
                    {
                        "source_key": "mod_repository",
                        "source_label": "Mod 仓库",
                        "game": "repository",
                        "root": str(root),
                    }
                ],
                cache_path=cache_path,
            )

            recycled = []

            def recycle(path):
                recycled.append(Path(path))
                Path(path).unlink()

            with patch("core.koi_loader.zipmod_cache._recycle_duplicate_file", side_effect=recycle):
                result = organize_zipmods_by_author_from_global_index(
                    source_keys=("mod_repository",),
                    cache_path=cache_path,
                )

            self.assertEqual(recycled, [source])
            self.assertFalse(source.exists())
            self.assertTrue(existing.exists())
            self.assertFalse((existing.parent / "dup (1).zipmod").exists())
            self.assertEqual(result.recycled_duplicates, 1)
            self.assertEqual(result.moved, 0)
            scan = load_global_zipmod_scan("mod_repository", root, cache_path=cache_path)
            self.assertIsNotNone(scan)
            self.assertTrue(all(Path(info.path) != source for info in scan.index.values()))

    def test_same_hash_different_name_duplicate_is_recycled(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "Loose" / "renamed.zipmod"
            existing = root / "ForCharactersLoading" / "Test Author" / "original.zipmod"
            _write_zipmod(source, "com.example.samehash")
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(source.read_bytes())

            build_global_zipmod_index(
                [
                    {
                        "source_key": "mod_repository",
                        "source_label": "Mod 仓库",
                        "game": "repository",
                        "root": str(root),
                    }
                ],
                cache_path=cache_path,
            )

            recycled = []

            def recycle(path):
                recycled.append(Path(path))
                Path(path).unlink()

            with patch("core.koi_loader.zipmod_cache._recycle_duplicate_file", side_effect=recycle):
                result = organize_zipmods_by_author_from_global_index(
                    source_keys=("mod_repository",),
                    cache_path=cache_path,
                )

            self.assertEqual(recycled, [source])
            self.assertFalse(source.exists())
            self.assertTrue(existing.exists())
            self.assertFalse((existing.parent / "renamed.zipmod").exists())
            self.assertEqual(result.recycled_duplicates, 1)
            self.assertEqual(result.moved, 0)


if __name__ == "__main__":
    unittest.main()
