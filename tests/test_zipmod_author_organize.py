import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.koi_loader.zipmod_cache import (
    analyze_zipmods_by_author_organization,
    build_global_zipmod_index,
    load_global_zipmod_scan,
    organize_zipmods_by_author_from_global_index,
)


def _write_zipmod(
    path: Path,
    guid: str,
    author: str = "Test Author",
    *,
    entries: tuple[str, ...] = ("abdata/list/characustom/example.csv",),
    manifest_extra: str = "",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1">
  <guid>{guid}</guid>
  <name>{guid}</name>
  <version>1.0</version>
  <author>{author}</author>
  {manifest_extra}
</manifest>
""".encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.xml", manifest)
        for entry in entries:
            zf.writestr(entry, "example")


class ZipmodAuthorOrganizeTests(unittest.TestCase):
    def test_unused_archive_top_level_is_skipped(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            archived = root / "_UnusedArchive" / "KK" / "batch" / "example.zipmod"
            _write_zipmod(archived, "com.example.archived")
            build_global_zipmod_index(
                [{"source_key": "mod_repository", "source_label": "Mod 仓库", "game": "repository", "root": str(root)}],
                cache_path=cache_path,
            )

            result = organize_zipmods_by_author_from_global_index(
                source_keys=("mod_repository",), cache_path=cache_path
            )

            self.assertTrue(archived.exists())
            self.assertEqual(result.skipped_excluded, 1)
            self.assertEqual(result.moved, 0)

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
            self.assertTrue(
                (root / "OnionProtocol Modpack" / "Characters" / "Test Author" / "loose.zipmod").exists()
            )
            self.assertEqual(result.skipped_excluded, 1)
            self.assertEqual(result.moved, 1)

    def test_same_name_same_size_duplicate_is_recycled_instead_of_renamed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "Loose" / "dup.zipmod"
            existing = root / "OnionProtocol Modpack" / "Characters" / "Test Author" / "dup.zipmod"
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
            existing = root / "OnionProtocol Modpack" / "Characters" / "Test Author" / "original.zipmod"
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

    def test_zero_width_characters_are_removed_from_author_folder_and_file_name(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "Loose" / "[托洛茨基\u200b冰墙]\u200b anoa_hair.zipmod"
            _write_zipmod(source, "com.example.zero-width", author="托洛茨基\u200b冰墙")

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

            clean_path = root / "OnionProtocol Modpack" / "Characters" / "托洛茨基冰墙" / "[托洛茨基冰墙] anoa_hair.zipmod"
            self.assertEqual(result.moved, 1)
            self.assertFalse(source.exists())
            self.assertTrue(clean_path.exists())
            scan = load_global_zipmod_scan("mod_repository", root, cache_path=cache_path)
            self.assertIsNotNone(scan)
            self.assertTrue(all("\u200b" not in info.path for info in scan.index.values()))

    def test_global_index_reports_zero_width_path_as_abnormal_without_dropping_mod(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "Loose" / "[托洛茨基\u200b冰墙] anoa_hair.zipmod"
            _write_zipmod(source, "com.example.suspicious-path")

            result = build_global_zipmod_index(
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

            self.assertEqual(result.total_valid_entries, 1)
            self.assertEqual(result.bad_file_count, 1)
            source_result = result.sources[0]
            self.assertIsNotNone(source_result.scan)
            self.assertIn("com.example.suspicious-path", source_result.scan.index)
            self.assertTrue(any("路径含不可见字符" in item for item in source_result.scan.bad_files))
            self.assertTrue(any("<U+200B>" in item for item in source_result.scan.bad_files))

            scan = load_global_zipmod_scan("mod_repository", root, cache_path=cache_path)
            self.assertIsNotNone(scan)
            self.assertIn("com.example.suspicious-path", scan.index)
            self.assertTrue(any("路径含不可见字符" in item for item in scan.bad_files))

    def test_onionprotocol_layout_routes_supported_content_and_keeps_uncertain_mods(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            for folder in (
                "OnionProtocol Modpack/Characters",
                "OnionProtocol Modpack/Maps",
                "OnionProtocol Modpack/Studio",
                "OnionProtocol Modpack/Animations",
                "OnionProtocol Modpack/Shaders",
            ):
                (root / folder).mkdir(parents=True)

            character = root / "Loose" / "character.zipmod"
            map_mod = root / "Loose" / "map.zipmod"
            studio = root / "Loose" / "studio.zipmod"
            animation = root / "Loose" / "animation.zipmod"
            shader = root / "Loose" / "shader.zipmod"
            mixed = root / "Loose" / "mixed.zipmod"
            unknown = root / "Loose" / "unknown.zipmod"
            protected = root / "Loose" / "KK_UncensorSelector Base.zipmod"
            _write_zipmod(character, "com.example.character")
            _write_zipmod(map_mod, "com.example.map", entries=("abdata/map/scene/example.unity3d",))
            _write_zipmod(
                studio,
                "com.example.studio",
                entries=("abdata/studio/info/example/ItemList_00_01_01.csv",),
            )
            _write_zipmod(
                animation,
                "com.example.animation",
                entries=("abdata/h/anim/female/example.unity3d",),
            )
            _write_zipmod(
                shader,
                "com.example.shader",
                entries=("abdata/chara/shaders/example.unity3d",),
            )
            _write_zipmod(
                mixed,
                "com.example.mixed",
                entries=(
                    "abdata/list/characustom/example.csv",
                    "abdata/studio/info/example/ItemList_00_01_01.csv",
                ),
            )
            _write_zipmod(unknown, "com.example.unknown", entries=())
            _write_zipmod(protected, "KK_UncensorSelector.Base", entries=())

            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )
            result = organize_zipmods_by_author_from_global_index(
                source_keys=("kk_mods",),
                cache_path=cache_path,
            )

            output = root / "OnionProtocol Modpack"
            self.assertTrue((output / "Characters" / "Test Author" / character.name).exists())
            self.assertTrue((output / "Maps" / "Test Author" / map_mod.name).exists())
            self.assertTrue((output / "Studio" / "Test Author" / studio.name).exists())
            self.assertTrue((output / "Animations" / "Test Author" / animation.name).exists())
            self.assertTrue((output / "Shaders" / "Test Author" / shader.name).exists())
            self.assertTrue(mixed.exists())
            self.assertTrue(unknown.exists())
            self.assertTrue(protected.exists())
            self.assertEqual(result.moved, 5)
            self.assertEqual(result.skipped_mixed, 1)
            self.assertEqual(result.skipped_unknown, 1)
            self.assertEqual(result.skipped_protected, 1)

    def test_hf_protected_top_level_directories_are_not_reorganized(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            protected_folders = (
                "BetterPenetration",
                "Darkness",
                "Sideloader Modpack",
                "Sideloader Modpack - Animations",
                "Sideloader Modpack - Bleeding Edge",
                "Sideloader Modpack - Exclusive KK",
                "Sideloader Modpack - Exclusive KK KKS",
                "Sideloader Modpack - Exclusive KKS",
                "Sideloader Modpack - Fixes",
                "Sideloader Modpack - KK_MaterialEditor",
                "Sideloader Modpack - KK_UncensorSelector",
                "Sideloader Modpack - KKS_Maps",
                "Sideloader Modpack - KKS_UncensorSelector",
                "Sideloader Modpack - Maps",
                "Sideloader Modpack - Studio",
                "Sideloader Modpack - Future Category",
            )
            protected_files = []
            for index, folder in enumerate(protected_folders):
                path = root / folder / "Existing Author" / f"protected-{index}.zipmod"
                _write_zipmod(path, f"com.example.protected{index}")
                protected_files.append(path)

            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )
            result = organize_zipmods_by_author_from_global_index(
                source_keys=("kk_mods",),
                cache_path=cache_path,
            )

            self.assertTrue(all(path.exists() for path in protected_files))
            self.assertEqual(result.moved, 0)
            self.assertEqual(result.skipped_excluded, len(protected_files))

    def test_repository_game_partition_uses_onionprotocol_layout(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "repo"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            source = root / "KK" / "Loose" / "character.zipmod"
            _write_zipmod(source, "com.example.repository-character")

            build_global_zipmod_index(
                [{
                    "source_key": "mod_repository",
                    "source_label": "Mod 仓库",
                    "game": "repository",
                    "root": str(root),
                }],
                cache_path=cache_path,
            )
            result = organize_zipmods_by_author_from_global_index(
                source_keys=("mod_repository",),
                cache_path=cache_path,
            )

            self.assertEqual(result.moved, 1)
            self.assertTrue(
                (
                    root
                    / "KK"
                    / "OnionProtocol Modpack"
                    / "Characters"
                    / "Test Author"
                    / source.name
                ).exists()
            )

    def test_existing_onionprotocol_output_is_not_reorganized(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            existing = (
                root
                / "OnionProtocol Modpack"
                / "Characters"
                / "Existing Author"
                / "existing.zipmod"
            )
            _write_zipmod(existing, "com.example.existing-onion")

            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )
            result = organize_zipmods_by_author_from_global_index(
                source_keys=("kk_mods",),
                cache_path=cache_path,
            )

            self.assertTrue(existing.exists())
            self.assertEqual(result.moved, 0)
            self.assertEqual(result.skipped_excluded, 1)

    def test_author_preview_supports_user_paths_and_sideloader_toggle(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            protected = root / "Private" / "Author" / "protected.zipmod"
            adjacent = root / "Private2" / "Author" / "adjacent.zipmod"
            sideloader = root / "Sideloader Modpack - Future" / "Author" / "managed.zipmod"
            for path, guid in (
                (protected, "com.example.protected"),
                (adjacent, "com.example.adjacent"),
                (sideloader, "com.example.managed"),
            ):
                _write_zipmod(path, guid)
            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )

            preview = analyze_zipmods_by_author_organization(
                source_keys=("kk_mods",),
                protected_paths=[{"source": "kk_mods", "path": "Private"}],
                cache_path=cache_path,
            )
            actions = {Path(item.path).name: item.action for item in preview.items}
            self.assertEqual(actions[protected.name], "user_protected")
            self.assertEqual(actions[adjacent.name], "move")
            self.assertEqual(actions[sideloader.name], "sideloader_protected")
            self.assertEqual(preview.action_count("move"), 1)

            unprotected_preview = analyze_zipmods_by_author_organization(
                source_keys=("kk_mods",),
                protected_paths=[{"source": "kk_mods", "path": "Private"}],
                protect_sideloader_modpack=False,
                cache_path=cache_path,
            )
            unprotected_actions = {
                Path(item.path).name: item.action for item in unprotected_preview.items
            }
            self.assertEqual(unprotected_actions[sideloader.name], "move")

    def test_protected_preview_item_is_not_recycled_as_duplicate(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            protected = root / "Private" / "Author" / "protected.zipmod"
            loose = root / "Loose" / "copy.zipmod"
            _write_zipmod(protected, "com.example.same")
            loose.parent.mkdir(parents=True, exist_ok=True)
            loose.write_bytes(protected.read_bytes())
            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )
            preview = analyze_zipmods_by_author_organization(
                source_keys=("kk_mods",),
                protected_paths=[{"source": "kk_mods", "path": "Private"}],
                cache_path=cache_path,
            )
            protected_item = next(item for item in preview.items if item.path == str(protected))
            loose_item = next(item for item in preview.items if item.path == str(loose))
            self.assertEqual(protected_item.action, "user_protected")
            self.assertEqual(loose_item.action, "move")

    def test_author_preview_can_cancel_during_source_collection(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "mods"
            cache_path = Path(raw_tmp) / "cache.sqlite3"
            _write_zipmod(root / "Loose" / "example.zipmod", "com.example.collection-cancel")
            build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache_path,
            )
            progress = []

            def cancel_at_collection(current, total, detail):
                progress.append((current, total, detail))
                return False

            preview = analyze_zipmods_by_author_organization(
                source_keys=("kk_mods",),
                cache_path=cache_path,
                progress_callback=cancel_at_collection,
            )

            self.assertTrue(preview.cancelled)
            self.assertEqual(preview.items, [])
            self.assertTrue(progress)
            self.assertEqual(progress[0][1], 0)


if __name__ == "__main__":
    unittest.main()
