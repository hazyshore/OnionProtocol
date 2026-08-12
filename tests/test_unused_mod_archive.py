import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMessageBox, QWidget

from core.koi_loader.models import ModRequirement, ZipmodInfo
from core.koi_loader.unused_mod_archive import (
    CARD_DEPENDENCY_PARSER_VERSION,
    CardDependencyCacheRecord,
    UnusedModAnalysisSourceResult,
    UnusedModCandidate,
    analyze_unused_zipmods,
    _candidate_from_info,
    normalize_unused_mod_protected_paths,
    _load_dependency_cache,
    _scan_source_cards,
    _write_dependency_cache,
    archive_selected_zipmods,
    list_unused_archive_batches,
    restore_unused_archive_batch,
)
from core.koi_loader.zipmod_reader import read_zipmod_manifest
from core.koi_loader.zipmod_cache import build_global_zipmod_index, load_global_zipmod_scan
from core.koi_loader.sideloader_cache import SideloaderCacheCleanupResult
from ui.mod_repository.unused_archive import UnusedModArchiveDialog, UnusedModFilterProxy, UnusedModTableModel
from ui.mod_repository.unused_archive_rules import (
    PROTECTED_PATHS_CONFIG_KEY,
    PROTECT_SIDELOADER_CONFIG_KEY,
    UnusedModArchiveRulesDialog,
)
from ui.floating_scrollbars import OVERLAY_SCROLLBAR_INSTALLED_PROPERTY
from ui.styles import get_dark_stylesheet


def _write_zipmod(path: Path, guid: str = "com.example.clothes", *, entries=()):
    manifest = f"<manifest schema-ver='1'><guid>{guid}</guid><name>Example</name><author>Tester</author></manifest>"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.xml", manifest)
        for name in entries:
            archive.writestr(name, "105\n0\ntest.csv\nID,Name\n1,Test\n")


def _info(path: Path, *, flags=None, evidence=None, relative_path=None) -> ZipmodInfo:
    return ZipmodInfo(
        guid="com.example.clothes",
        name="Example",
        version="1",
        author="Tester",
        description="",
        game="kk",
        schema_ver="1",
        path=str(path),
        relative_path=relative_path or path.name,
        file_name=path.name,
        file_size=path.stat().st_size if path.exists() else 0,
        enabled=True,
        source_root=str(path.parent),
        content_flags=list(flags or []),
        content_evidence=list(evidence or []),
        content_profile_version=1,
    )


class UnusedModArchiveTests(unittest.TestCase):
    def test_manifest_collects_character_and_protected_content_flags(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "mixed.zipmod"
            _write_zipmod(
                path,
                entries=(
                    "abdata/list/characustom/tops.csv",
                    "abdata/studio/info/example/ItemList_01.csv",
                    "abdata/animations/pose/example.unity3d",
                ),
            )
            manifest = read_zipmod_manifest(path)
            self.assertIsNotNone(manifest)
            flags = set(manifest.get("content_flags") or [])
            self.assertIn("character_custom", flags)
            self.assertIn("map_or_studio", flags)
            self.assertIn("pose_or_animation", flags)

    def test_protected_content_wins_over_character_candidate(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "mixed.zipmod"
            path.write_bytes(b"x")
            source = UnusedModAnalysisSourceResult(
                source_key="kk_mods", source_label="KK Mods", game="kk", mods_root=raw_tmp
            )
            item = _candidate_from_info(
                _info(path, flags=["character_custom", "shader"]), source, set()
            )
            self.assertEqual(item.status, "protected")
            self.assertFalse(item.selectable)

    def test_sideloader_main_folder_is_protected_by_default(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            path = root / "Sideloader Modpack" / "author" / "clothes.zipmod"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"x")
            source = UnusedModAnalysisSourceResult(
                source_key="kk_mods", source_label="KK Mods", game="kk", mods_root=str(root)
            )
            item = _candidate_from_info(
                _info(path, flags=["character_custom"], relative_path=str(path.relative_to(root))), source, set()
            )
            self.assertEqual(item.status, "protected")
            self.assertFalse(item.selectable)

            unprotected = _candidate_from_info(
                _info(path, flags=["character_custom"], relative_path=str(path.relative_to(root))),
                source,
                set(),
                protect_sideloader_modpack=False,
            )
            self.assertEqual(unprotected.status, "unreferenced")
            self.assertTrue(unprotected.selectable)

    def test_sideloader_future_category_is_protected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            path = root / "Sideloader Modpack - Future Category" / "author" / "item.zipmod"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"x")
            source = UnusedModAnalysisSourceResult(
                source_key="kk_mods", source_label="KK Mods", game="kk", mods_root=str(root)
            )
            item = _candidate_from_info(
                _info(path, flags=["character_custom"], relative_path=str(path.relative_to(root))),
                source,
                set(),
            )
            self.assertEqual(item.status, "protected")

    def test_user_protected_paths_respect_game_and_directory_boundary(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            protected_path = root / "Private" / "author" / "item.zipmod"
            adjacent_path = root / "Private2" / "author" / "item.zipmod"
            for path in (protected_path, adjacent_path):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"x")
            rules = normalize_unused_mod_protected_paths(
                [{"game": "kk", "path": "Private"}]
            )
            kk_source = UnusedModAnalysisSourceResult(
                source_key="kk_mods", source_label="KK Mods", game="kk", mods_root=str(root)
            )
            kks_source = UnusedModAnalysisSourceResult(
                source_key="kks_mods", source_label="KKS Mods", game="kks", mods_root=str(root)
            )
            protected = _candidate_from_info(
                _info(protected_path, flags=["character_custom"], relative_path="Private/author/item.zipmod"),
                kk_source,
                set(),
                protected_mod_paths=rules,
                protect_sideloader_modpack=False,
            )
            adjacent = _candidate_from_info(
                _info(adjacent_path, flags=["character_custom"], relative_path="Private2/author/item.zipmod"),
                kk_source,
                set(),
                protected_mod_paths=rules,
                protect_sideloader_modpack=False,
            )
            other_game = _candidate_from_info(
                _info(protected_path, flags=["character_custom"], relative_path="Private/author/item.zipmod"),
                kks_source,
                set(),
                protected_mod_paths=rules,
                protect_sideloader_modpack=False,
            )
            self.assertEqual(protected.status, "protected")
            self.assertEqual(adjacent.status, "unreferenced")
            self.assertEqual(other_game.status, "unreferenced")

    def test_protected_path_normalization_rejects_absolute_and_parent_paths(self):
        for invalid in ("", "../Private", "D:/Private", "/Private"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_unused_mod_protected_paths(
                    [{"game": "both", "path": invalid}]
                )

    def test_guid_or_migration_reference_protects_every_matching_file(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "version.zipmod"
            path.write_bytes(b"x")
            info = _info(path, flags=["character_custom"])
            info.migration_guids = ["com.example.old"]
            source = UnusedModAnalysisSourceResult(
                source_key="kk_mods", source_label="KK Mods", game="kk", mods_root=raw_tmp
            )
            item = _candidate_from_info(info, source, {"com.example.old"})
            self.assertEqual(item.status, "referenced")

    def test_dependency_cache_reuses_only_exact_signature(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            card = root / "card.png"
            card.write_bytes(b"card")
            cache_path = root / "cache.sqlite3"
            stat = card.stat()
            record = CardDependencyCacheRecord(
                path=str(card),
                path_key=str(card.resolve()).lower(),
                file_size=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                card_type="character",
                parser_version=CARD_DEPENDENCY_PARSER_VERSION,
                requirements=[ModRequirement("com.example.used", source="uar_modid")],
            )
            _write_dependency_cache([record], cache_path=cache_path)
            cached, pending = _load_dependency_cache([(card, "character", "Cards")], cache_path=cache_path)
            self.assertFalse(pending)
            self.assertEqual(cached[record.path_key].requirements[0].guid, "com.example.used")

            card.write_bytes(b"changed")
            _cached, pending = _load_dependency_cache([(card, "character", "Cards")], cache_path=cache_path)
            self.assertEqual(len(pending), 1)

    def test_archive_and_restore_round_trip_with_batch_manifest(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            path = mods / "ForCharactersLoading" / "Tester" / "example.zipmod"
            path.parent.mkdir(parents=True)
            _write_zipmod(path)
            stat = path.stat()
            candidate = UnusedModCandidate(
                source_key="kk_mods",
                source_label="KK Mods",
                game="kk",
                mods_root=str(mods),
                path=str(path),
                relative_path=str(path.relative_to(mods)),
                file_name=path.name,
                file_size=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                guid="com.example.clothes",
                migration_guids=[],
                name="Example",
                author="Tester",
                content_flags=["character_custom"],
                content_evidence=[],
                status="未发现引用",
                reason="test",
            )
            cache_path = root / "cache.sqlite3"
            batch = archive_selected_zipmods([candidate], repository, cache_path=cache_path)
            self.assertEqual(batch.archived_count, 1)
            self.assertFalse(path.exists())
            self.assertTrue(Path(batch.items[0].destination_path).is_file())
            self.assertTrue(Path(batch.manifest_path).is_file())
            repo_scan = load_global_zipmod_scan("mod_repository", repository, cache_path=cache_path)
            self.assertIsNotNone(repo_scan)
            self.assertIn("com.example.clothes", repo_scan.index)

            restored = restore_unused_archive_batch(
                batch.manifest_path,
                {"kk_mods": mods},
                cache_path=cache_path,
            )
            self.assertEqual(restored.restored_count, 1)
            self.assertTrue(path.is_file())
            source_scan = load_global_zipmod_scan("kk_mods", mods, cache_path=cache_path)
            self.assertIsNotNone(source_scan)
            self.assertIn("com.example.clothes", source_scan.index)

    def test_archive_clears_sideloader_cache_after_successful_move(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            path = mods / "example.zipmod"
            _write_zipmod(path)
            stat = path.stat()
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(mods), str(path), path.name, path.name,
                stat.st_size, stat.st_mtime_ns, "com.example.clothes", [], "Example", "Tester",
                ["character_custom"], [], "未发现引用", "test",
            )
            cleanup = SideloaderCacheCleanupResult(
                deleted_paths=[str(root / "BepInEx" / "cache")],
                missing_paths=[str(root / "Other" / "BepInEx" / "cache")],
            )
            with patch(
                "core.koi_loader.unused_mod_archive.clear_sideloader_zipmod_cache",
                return_value=cleanup,
            ) as clear_cache:
                batch = archive_selected_zipmods(
                    [candidate],
                    repository,
                    cache_config={"kk_bepinex": str(root / "BepInEx")},
                    cache_path=root / "cache.sqlite3",
                )
            clear_cache.assert_called_once_with({"kk_bepinex": str(root / "BepInEx")})
            self.assertTrue(batch.sideloader_cache_cleanup_attempted)
            self.assertEqual(batch.sideloader_cache_deleted, cleanup.deleted_paths)
            loaded = list_unused_archive_batches(repository)[0]
            self.assertEqual(loaded.sideloader_cache_deleted, cleanup.deleted_paths)

    def test_archive_does_not_clear_sideloader_cache_when_no_file_moves(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            missing = mods / "missing.zipmod"
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(mods), str(missing), missing.name, missing.name,
                1, 1, "com.example.clothes", [], "Example", "Tester",
                ["character_custom"], [], "未发现引用", "test",
            )
            with patch(
                "core.koi_loader.unused_mod_archive.clear_sideloader_zipmod_cache"
            ) as clear_cache:
                batch = archive_selected_zipmods(
                    [candidate],
                    repository,
                    cache_config={"kk_bepinex": str(root / "BepInEx")},
                    cache_path=root / "cache.sqlite3",
                )
            clear_cache.assert_not_called()
            self.assertFalse(batch.sideloader_cache_cleanup_attempted)

    def test_second_analysis_reuses_full_dependency_cache(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            cards = root / "cards"
            repository = root / "repository"
            mods.mkdir()
            cards.mkdir()
            repository.mkdir()
            mod_path = mods / "example.zipmod"
            _write_zipmod(mod_path, entries=("abdata/list/characustom/tops.csv",))
            card = cards / "card.png"
            card.write_bytes(b"not-needed-by-mocked-parser")
            sources = [{
                "source_key": "kk_mods",
                "source_label": "KK Mods",
                "game": "kk",
                "mods_root": str(mods),
                "card_roots": [{"path": str(cards), "kind": "character", "label": "Cards"}],
            }]
            cache_path = root / "cache.sqlite3"

            def parsed(target):
                path, kind, _label = target
                stat = path.stat()
                return CardDependencyCacheRecord(
                    str(path), str(path.resolve()).lower(), stat.st_size, stat.st_mtime_ns, kind,
                    requirements=[ModRequirement("com.example.clothes")],
                )

            with patch("core.koi_loader.unused_mod_archive._parse_card_target", side_effect=parsed) as parser:
                first = analyze_unused_zipmods(sources, repository, cache_path=cache_path)
            self.assertEqual(parser.call_count, 1)
            self.assertEqual(first.status_count("已发现引用"), 1)

            with patch("core.koi_loader.unused_mod_archive._parse_card_target") as parser:
                second = analyze_unused_zipmods(sources, repository, cache_path=cache_path)
            parser.assert_not_called()
            self.assertEqual(second.sources[0].cache_hits, 1)
            self.assertEqual(second.sources[0].parsed_cards, 0)

    def test_mixed_full_scan_schedules_regular_and_scene_limits_independently(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            cache_path = root / "cache.sqlite3"
            regular = []
            scenes = []
            for index in range(129):
                path = root / f"regular_{index}.png"
                path.write_bytes(b"card")
                regular.append((path, "character", "regular"))
            for index in range(5):
                path = root / f"scene_{index}.png"
                path.write_bytes(b"scene")
                scenes.append((path, "scene", "scenes"))

            created_workers = []
            regular_calls = []
            scene_calls = []

            class RecordingExecutor:
                def __init__(self, workers):
                    created_workers.append(workers)
                    self.inner = ThreadPoolExecutor(max_workers=workers)

                def submit(self, function, *args):
                    return self.inner.submit(function, *args)

                def shutdown(self, **kwargs):
                    kwargs.pop("cancel_futures", None)
                    self.inner.shutdown(**kwargs)

            def parse_regular(batch):
                regular_calls.append(list(batch))
                records = []
                for raw_path, card_type, _label in batch:
                    path = Path(raw_path)
                    stat = path.stat()
                    records.append(
                        CardDependencyCacheRecord(
                            str(path),
                            str(path.resolve()).lower(),
                            stat.st_size,
                            stat.st_mtime_ns,
                            card_type,
                        )
                    )
                return records

            def parse_scene(payload):
                scene_calls.append(payload)
                index, raw_path = payload
                return index, raw_path, [], 0.0, ""

            source = UnusedModAnalysisSourceResult(
                "kk_mods", "KK Mods", "kk", str(root)
            )
            with (
                patch(
                    "core.koi_loader.unused_mod_archive.calculate_regular_worker_runtime_limit",
                    return_value=SimpleNamespace(actual=8),
                ),
                patch(
                    "core.koi_loader.unused_mod_archive.calculate_scene_worker_runtime_limit",
                    return_value=SimpleNamespace(actual=4),
                ),
                patch(
                    "core.koi_loader.unused_mod_archive._create_unused_card_process_executor",
                    side_effect=RecordingExecutor,
                ),
                patch(
                    "core.koi_loader.unused_mod_archive._parse_regular_card_target_batch",
                    side_effect=parse_regular,
                ),
                patch(
                    "core.koi_loader.unused_mod_archive.parse_scene_zipmod_requirements_job",
                    side_effect=parse_scene,
                ),
            ):
                _scan_source_cards(
                    source,
                    [*regular, *scenes],
                    workers=8,
                    scene_workers=4,
                    cache_path=cache_path,
                    progress_callback=None,
                )

            self.assertEqual(created_workers, [8])
            self.assertEqual(len(regular_calls), 9)
            self.assertEqual(len(scene_calls), 5)
            self.assertEqual(source.parsed_cards, 134)
            self.assertTrue(source.complete)

    def test_process_start_failure_falls_back_and_persists_full_cache(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            cache_path = root / "cache.sqlite3"
            targets = []
            for index in range(8):
                path = root / f"regular_{index}.png"
                path.write_bytes(b"card")
                targets.append((path, "character", "regular"))

            def parsed(target):
                path, card_type, _label = target
                stat = path.stat()
                return CardDependencyCacheRecord(
                    str(path),
                    str(path.resolve()).lower(),
                    stat.st_size,
                    stat.st_mtime_ns,
                    card_type,
                )

            source = UnusedModAnalysisSourceResult(
                "kk_mods", "KK Mods", "kk", str(root)
            )
            with (
                patch(
                    "core.koi_loader.unused_mod_archive._create_unused_card_process_executor",
                    side_effect=OSError("process unavailable"),
                ),
                patch(
                    "core.koi_loader.unused_mod_archive._parse_card_target",
                    side_effect=parsed,
                ),
            ):
                _scan_source_cards(
                    source,
                    targets,
                    workers=8,
                    scene_workers=4,
                    cache_path=cache_path,
                    progress_callback=None,
                )

            cached, missing = _load_dependency_cache(targets, cache_path=cache_path)
            self.assertEqual(len(cached), 8)
            self.assertEqual(missing, [])
            self.assertEqual(source.parsed_cards, 8)
            self.assertTrue(source.complete)

    def test_parse_error_disables_candidates_for_entire_source(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            cards = root / "cards"
            repository = root / "repository"
            mods.mkdir()
            cards.mkdir()
            repository.mkdir()
            _write_zipmod(mods / "example.zipmod", entries=("abdata/list/characustom/tops.csv",))
            card = cards / "broken.png"
            card.write_bytes(b"broken")
            sources = [{
                "source_key": "kk_mods",
                "source_label": "KK Mods",
                "game": "kk",
                "mods_root": str(mods),
                "card_roots": [{"path": str(cards), "kind": "character", "label": "Cards"}],
            }]

            def failed(target):
                path, kind, _label = target
                stat = path.stat()
                return CardDependencyCacheRecord(
                    str(path), str(path.resolve()).lower(), stat.st_size, stat.st_mtime_ns, kind,
                    parse_status="error", diagnostic="parse failed",
                )

            with patch("core.koi_loader.unused_mod_archive._parse_card_target", side_effect=failed):
                result = analyze_unused_zipmods(sources, repository, cache_path=root / "cache.sqlite3")
            self.assertFalse(result.sources[0].complete)
            self.assertEqual(result.status_count("未发现引用"), 0)
            self.assertEqual(result.status_count("无法判断"), 1)

    def test_extra_card_roots_are_scoped_to_selected_game(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            repository = root / "repository"
            kk_mods = root / "kkmods"
            kks_mods = root / "kksmods"
            extra = root / "extra"
            for folder in (repository, kk_mods, kks_mods, extra):
                folder.mkdir()
            card = extra / "card.png"
            card.write_bytes(b"fake")
            sources = [
                {"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "mods_root": str(kk_mods), "card_roots": []},
                {"source_key": "kks_mods", "source_label": "KKS Mods", "game": "kks", "mods_root": str(kks_mods), "card_roots": []},
            ]

            def parsed(target):
                path, kind, _label = target
                stat = path.stat()
                return CardDependencyCacheRecord(
                    str(path), str(path.resolve()).lower(), stat.st_size, stat.st_mtime_ns, kind
                )

            with (
                patch("core.koi_loader.unused_mod_archive._detect_extra_card_type", return_value="character"),
                patch("core.koi_loader.unused_mod_archive._parse_card_target", side_effect=parsed),
            ):
                result = analyze_unused_zipmods(
                    sources,
                    repository,
                    extra_card_roots=[{"game": "kk", "path": str(extra)}],
                    cache_path=root / "cache.sqlite3",
                )
            self.assertEqual(result.sources[0].scanned_cards, 1)
            self.assertEqual(result.sources[1].scanned_cards, 0)

    def test_selected_card_types_skip_disabled_parsers(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            repository = root / "repository"
            mods = root / "mods"
            characters = root / "characters"
            scenes = root / "scenes"
            for folder in (repository, mods, characters, scenes):
                folder.mkdir()
            (characters / "character.png").write_bytes(b"character")
            (scenes / "scene.png").write_bytes(b"scene")
            source = {
                "source_key": "kk_mods",
                "source_label": "KK Mods",
                "game": "kk",
                "mods_root": str(mods),
                "card_roots": [
                    {"path": str(characters), "kind": "character", "label": "characters"},
                    {"path": str(scenes), "kind": "scene", "label": "scenes"},
                ],
            }

            def parsed(target):
                path, kind, _label = target
                stat = path.stat()
                return CardDependencyCacheRecord(
                    str(path), str(path.resolve()).lower(), stat.st_size, stat.st_mtime_ns, kind
                )

            with patch(
                "core.koi_loader.unused_mod_archive._parse_card_target",
                side_effect=parsed,
            ) as parser:
                result = analyze_unused_zipmods(
                    [source],
                    repository,
                    selected_card_types=["character"],
                    cache_path=root / "cache.sqlite3",
                )
            self.assertEqual(result.selected_card_types, ["character"])
            self.assertEqual([call.args[0][1] for call in parser.call_args_list], ["character"])
            self.assertEqual(result.sources[0].selected_card_types, ["character"])

    def test_selected_card_types_cannot_be_empty(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            repository = Path(raw_tmp) / "repository"
            repository.mkdir()
            with self.assertRaises(ValueError):
                analyze_unused_zipmods([], repository, selected_card_types=[])

    def test_restore_never_overwrites_conflicting_original(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            path = mods / "example.zipmod"
            _write_zipmod(path)
            stat = path.stat()
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(mods), str(path), path.name, path.name,
                stat.st_size, stat.st_mtime_ns, "com.example.clothes", [], "Example", "Tester",
                ["character_custom"], [], "未发现引用", "test",
            )
            batch = archive_selected_zipmods([candidate], repository, cache_path=root / "cache.sqlite3")
            path.write_bytes(b"different")
            restored = restore_unused_archive_batch(
                batch.manifest_path,
                {"kk_mods": mods},
                cache_path=root / "cache.sqlite3",
            )
            self.assertEqual(restored.items[0].status, "restore_conflict")
            self.assertEqual(path.read_bytes(), b"different")
            self.assertTrue(Path(restored.items[0].destination_path).exists())

    def test_index_sync_failure_does_not_hide_successful_file_move(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            path = mods / "example.zipmod"
            _write_zipmod(path)
            stat = path.stat()
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(mods), str(path), path.name, path.name,
                stat.st_size, stat.st_mtime_ns, "com.example.clothes", [], "Example", "Tester",
                ["character_custom"], [], "未发现引用", "test",
            )
            with patch("core.koi_loader.unused_mod_archive._add_index_path", side_effect=RuntimeError("db busy")):
                batch = archive_selected_zipmods([candidate], repository, cache_path=root / "cache.sqlite3")
            self.assertEqual(batch.items[0].status, "archived")
            self.assertIn("索引同步失败", batch.items[0].error)
            self.assertTrue(Path(batch.items[0].destination_path).is_file())
            self.assertFalse(path.exists())

    def test_archive_preserves_same_guid_repository_candidates(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            mods = root / "mods"
            repository = root / "repository"
            mods.mkdir()
            repository.mkdir()
            existing = repository / "existing.zipmod"
            source = mods / "different.zipmod"
            _write_zipmod(existing, "com.example.same")
            _write_zipmod(source, "com.example.same", entries=("abdata/list/characustom/tops.csv",))
            cache_path = root / "cache.sqlite3"
            build_global_zipmod_index(
                [{"source_key": "mod_repository", "source_label": "Mod 仓库", "game": "repository", "root": str(repository)}],
                cache_path=cache_path,
            )
            stat = source.stat()
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(mods), str(source), source.name, source.name,
                stat.st_size, stat.st_mtime_ns, "com.example.same", [], "Same", "Tester",
                ["character_custom"], [], "未发现引用", "test",
            )
            batch = archive_selected_zipmods([candidate], repository, cache_path=cache_path)
            scan = load_global_zipmod_scan("mod_repository", repository, cache_path=cache_path)
            self.assertIsNotNone(scan)
            all_paths = {Path(info.path) for info in [*scan.index.values(), *scan.duplicates]}
            self.assertIn(existing, all_paths)
            self.assertIn(Path(batch.items[0].destination_path), all_paths)

    def test_table_defaults_to_no_selection_and_locks_protected_rows(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            path = root / "a.zipmod"
            path.write_bytes(b"x")
            stat = path.stat()
            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(root), str(path), path.name, path.name,
                stat.st_size, stat.st_mtime_ns, "a", [], "A", "", ["character_custom"], [],
                "未发现引用", "test",
            )
            protected = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", str(root), str(path), path.name, path.name,
                stat.st_size, stat.st_mtime_ns, "b", [], "B", "", ["shader"], [], "受保护", "test",
            )
            model = UnusedModTableModel()
            model.set_rows([candidate, protected])
            self.assertTrue(model.flags(model.index(0, 0)) & Qt.ItemFlag.ItemIsSelectable)
            self.assertFalse(model.flags(model.index(1, 0)) & Qt.ItemFlag.ItemIsSelectable)
            self.assertIsNone(model.data(model.index(0, 0), Qt.ItemDataRole.CheckStateRole))

            proxy = UnusedModFilterProxy()
            proxy.setSourceModel(model)
            proxy.set_status("未发现引用")
            self.assertEqual(proxy.visible_selectable_rows(), [0])
            proxy.set_status("受保护")
            self.assertEqual(proxy.visible_selectable_rows(), [])

    def test_archive_dialog_styles_include_outlined_buttons_and_clipped_table(self):
        stylesheet = get_dark_stylesheet()
        self.assertIn('QDialog QPushButton[koiOutlinedButton="true"]', stylesheet)
        self.assertIn("QDialog QComboBox#UnusedModArchiveComboBox", stylesheet)
        self.assertIn("QDialog QComboBox#UnusedModArchiveComboBox::drop-down", stylesheet)
        self.assertIn("QFrame#UnusedModArchiveTableFrame", stylesheet)
        self.assertIn("QTableView#UnusedModArchiveTable::viewport", stylesheet)

    def test_archive_dialog_reuses_main_combo_and_table_scrollbar_patterns(self):
        app = QApplication.instance() or QApplication([])
        dialog = UnusedModArchiveDialog(
            None,
            sources=[{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "mods_root": "D:/mods", "card_roots": []}],
            repository_path="D:/repository",
            workers=3,
        )
        dialog.resize(1000, 700)
        dialog.show()
        app.processEvents()
        try:
            self.assertTrue(dialog.extra_game.mask().isEmpty())
            self.assertTrue(dialog.status_filter.mask().isEmpty())
            self.assertEqual(dialog.extra_game.objectName(), "UnusedModArchiveComboBox")
            self.assertEqual(dialog.status_filter.objectName(), "UnusedModArchiveComboBox")
            self.assertEqual(dialog.workers_combo.objectName(), "UnusedModArchiveComboBox")
            self.assertEqual(
                dialog.scene_workers_combo.objectName(), "UnusedModArchiveComboBox"
            )
            self.assertGreaterEqual(dialog.scene_workers_combo.count(), 1)
            self.assertEqual(dialog.extra_roots.objectName(), "FastPlainQueue")
            self.assertEqual(dialog.select_all_button.text(), "全选当前结果")
            self.assertEqual(dialog.clear_button.text(), "取消全部选择")
            self.assertEqual(dialog.table.selectionBehavior(), QAbstractItemView.SelectionBehavior.SelectRows)
            self.assertEqual(dialog.table.selectionMode(), QAbstractItemView.SelectionMode.ExtendedSelection)
            self.assertEqual(dialog.extra_game.height(), 28)
            self.assertFalse(dialog.extra_roots.mask().isEmpty())
            self.assertFalse(dialog.table.mask().isEmpty())
            self.assertTrue(dialog.table.property(OVERLAY_SCROLLBAR_INSTALLED_PROPERTY))
            self.assertTrue(dialog.table.isColumnHidden(9))
            self.assertTrue(dialog.table.horizontalHeader().stretchLastSection())

            candidate = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", "D:/mods", "D:/mods/a.zipmod", "a.zipmod", "a.zipmod",
                1, 1, "a", [], "A", "", ["character_custom"], [], "未发现引用", "test",
            )
            protected = UnusedModCandidate(
                "kk_mods", "KK Mods", "kk", "D:/mods", "D:/mods/b.zipmod", "b.zipmod", "b.zipmod",
                1, 1, "b", [], "B", "", ["shader"], [], "受保护", "test",
            )
            dialog.model.set_rows([candidate, protected])
            dialog._set_all(True)
            self.assertEqual(dialog._selected_items(), [candidate])
            dialog._set_all(False)
            self.assertEqual(dialog._selected_items(), [])
        finally:
            dialog.close()

    def test_rules_dialog_defaults_and_cancelled_sideloader_warning(self):
        app = QApplication.instance() or QApplication([])
        dialog = UnusedModArchiveRulesDialog(
            None,
            sources=[],
            protected_paths=[],
            protect_sideloader_modpack=True,
            selected_card_types=["character", "coordinate", "scene"],
        )
        try:
            self.assertTrue(dialog.protect_sideloader_check.isChecked())
            self.assertTrue(all(check.isChecked() for check in dialog.card_checks.values()))
            self.assertEqual(dialog.path_list.objectName(), "FastPlainQueue")
            dialog.protect_sideloader_check.setChecked(False)
            with patch.object(
                QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.No,
            ):
                dialog._accept_rules()
            self.assertTrue(dialog.protect_sideloader_check.isChecked())
            self.assertEqual(dialog.result(), 0)
        finally:
            dialog.close()
            app.processEvents()

    def test_archive_dialog_persists_rules_and_passes_scan_scope(self):
        app = QApplication.instance() or QApplication([])

        class Owner(QWidget):
            def __init__(self):
                super().__init__()
                self.koi_paths = {}
                self.saved = 0

            def save_config(self):
                self.saved += 1

        owner = Owner()
        dialog = UnusedModArchiveDialog(
            owner,
            sources=[{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "mods_root": "D:/mods", "card_roots": []}],
            repository_path="D:/repository",
            workers=3,
        )

        class AcceptedRules:
            protected_paths = [{"game": "both", "path": "Private"}]
            protect_sideloader_modpack = False
            selected_card_types = ["character", "coordinate"]

            def __init__(self, *_args, **_kwargs):
                pass

            def exec(self):
                return 1

        try:
            with patch(
                "ui.mod_repository.unused_archive.UnusedModArchiveRulesDialog",
                AcceptedRules,
            ):
                dialog._open_rules()
            self.assertEqual(
                owner.koi_paths[PROTECTED_PATHS_CONFIG_KEY],
                AcceptedRules.protected_paths,
            )
            self.assertFalse(owner.koi_paths[PROTECT_SIDELOADER_CONFIG_KEY])
            self.assertEqual(owner.saved, 1)
            with patch.object(dialog, "_run_task") as run_task:
                dialog._start_scan()
            payload = run_task.call_args.args[1]
            self.assertEqual(payload["protected_mod_paths"], AcceptedRules.protected_paths)
            self.assertFalse(payload["protect_sideloader_modpack"])
            self.assertEqual(payload["selected_card_types"], ["character", "coordinate"])
        finally:
            dialog.close()
            owner.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
