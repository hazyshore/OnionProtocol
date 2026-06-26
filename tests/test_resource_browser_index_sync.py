import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.add_folder_preflight import prepare_add_folder_preflight
from ui.resource_browser_v2.browser.index_sync import (
    DiskFileState,
    IndexFileState,
    ResourceIndexSyncRequest,
    SkippedFileState,
    calculate_index_diff,
    coalesce_resource_index_sync_requests,
    default_card_item_for_index,
    resource_index_signature_from_disk_snapshot,
    scan_disk_png_snapshot,
    sync_resource_index_scope,
)
from ui.resource_browser_v2.browser.card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_v2.browser.folder_ops import ResourceBrowserFolderOpsMixin
from ui.resource_browser_v2.browser.index import ResourceBrowserIndexMixin
from ui.resource_browser_v2.browser.moved_folder import find_moved_folder_candidate


class _RootHarness(ResourceBrowserFolderOpsMixin):
    def __init__(self):
        self._index_roots = []
        self._index_root_order = []
        self._index_offline_roots = set()
        self._index_mode = True
        self.folder = ""


class _IndexSidebarHarness(ResourceBrowserIndexMixin, ResourceBrowserFolderOpsMixin):
    def __init__(self, conn):
        self._index_cache_conn = conn
        self._index_roots = []
        self._index_root_order = []
        self._index_offline_roots = set()
        self._index_mode = True
        self.folder = ""
        self._category_counts = {"all": 99}
        self._folder_paths_by_key = {"old": Path("D:/old")}
        self._folder_counts_by_key = {"old": 99}
        self.scheduled_diffs = []

    def _schedule_cached_folder_index_diff(self, folder: str, **kwargs) -> None:
        self.scheduled_diffs.append((folder, kwargs))


class _CachedOpenStateHarness(ResourceBrowserCardFileOpsMixin):
    pass


class _MovedFolderHarness(ResourceBrowserCardFileOpsMixin, ResourceBrowserFolderOpsMixin):
    def __init__(self, conn):
        self._index_cache_conn = conn
        self._index_roots = []
        self._index_root_order = []
        self.folder = ""
        self.messages = []

    def _confirm_moved_folder_candidate(self, candidate):
        self.messages.append(candidate)
        return True

    def _log_cached_index_debug(self, message: str) -> None:
        self.messages.append(str(message))


def _item(path: Path, *, label: str = "scene") -> dict:
    return {
        "path": str(path),
        "file_name": path.name,
        "game": "kk",
        "file_type": label,
        "label": label,
    }


def _minimal_png(extra: bytes = b"") -> bytes:
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
        "1f15c4890000000d49444154789c6360000002000100"
        "05000100620901d50000000049454e44ae426082"
    )
    return png + extra


class ResourceBrowserIndexSyncTests(unittest.TestCase):
    def test_find_moved_folder_candidate_matches_offline_root_by_file_signature(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            old_root = tmp / "old-cards"
            new_root = tmp / "new-cards"
            old_root.mkdir()
            card = old_root / "card.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=old_root, recursive=True, items=[_item(card)])
                old_root.rename(new_root)

                candidate = find_moved_folder_candidate(conn, new_root=new_root, recursive=True)

                self.assertIsNotNone(candidate)
                self.assertEqual(rb_cache._folder_key(candidate.old_root), rb_cache._folder_key(old_root))
                self.assertEqual(rb_cache._folder_key(candidate.new_root), rb_cache._folder_key(new_root))
                self.assertEqual(candidate.matched_count, 1)
                self.assertTrue(candidate.requires_confirmation)
            finally:
                conn.close()

    def test_moved_folder_candidate_auto_confidence_needs_enough_exact_matches(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            old_root = tmp / "old-cards"
            new_root = tmp / "new-cards"
            old_root.mkdir()
            cards = []
            for index in range(3):
                card = old_root / f"card-{index}.png"
                card.write_bytes(_minimal_png(bytes([index])))
                cards.append(card)

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=old_root, recursive=True, items=[_item(card) for card in cards])
                old_root.rename(new_root)

                candidate = find_moved_folder_candidate(conn, new_root=new_root, recursive=True)

                self.assertIsNotNone(candidate)
                self.assertEqual(candidate.matched_count, 3)
                self.assertFalse(candidate.requires_confirmation)
            finally:
                conn.close()

    def test_moved_folder_candidate_uses_loose_match_when_mtime_changes(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            old_root = tmp / "old-cards"
            new_root = tmp / "new-cards"
            old_root.mkdir()
            card = old_root / "card.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=old_root, recursive=True, items=[_item(card)])
                old_root.rename(new_root)
                moved_card = new_root / "card.png"
                os.utime(moved_card, (1_700_000_000, 1_700_000_000))

                candidate = find_moved_folder_candidate(conn, new_root=new_root, recursive=True)

                self.assertIsNotNone(candidate)
                self.assertEqual(candidate.matched_count, 0)
                self.assertEqual(candidate.loose_matched_count, 1)
                self.assertTrue(candidate.requires_confirmation)
            finally:
                conn.close()

    def test_confirmed_external_folder_move_migrates_user_tags(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            old_root = tmp / "old-cards"
            new_root = tmp / "new-cards"
            old_root.mkdir()
            card = old_root / "card.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=old_root, recursive=True, items=[_item(card)])
                rb_cache.set_resource_user_tags(conn, card, ["收藏"])
                old_root.rename(new_root)
                moved_card = new_root / "card.png"

                changed = _MovedFolderHarness(conn)._migrate_external_moved_folder_if_confirmed(
                    str(new_root),
                    recursive=True,
                )

                self.assertTrue(changed)
                self.assertEqual(rb_cache.get_resource_user_tags(conn, moved_card), ["收藏"])
                self.assertEqual(rb_cache.count_resource_index(conn, root=new_root), 1)
                self.assertEqual(rb_cache.count_resource_index(conn, root=old_root), 0)
            finally:
                conn.close()

    def test_index_query_roots_hides_offline_roots_without_removing_them(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            online = tmp / "online"
            offline = tmp / "offline"
            online.mkdir()
            offline.mkdir()
            h = _RootHarness()
            h._index_roots = [str(online), str(offline)]
            offline.rmdir()

            roots = h._index_query_roots()

            self.assertEqual([h._root_key(root) for root in roots], [h._root_key(online)])
            self.assertEqual(h._index_roots, [str(online), str(offline)])
            self.assertIn(h._root_key(offline), h._index_offline_roots)

    def test_load_index_sidebars_clears_old_data_when_all_roots_are_offline(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "offline"
            root.mkdir()
            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                h = _IndexSidebarHarness(conn)
                h._index_roots = [str(root)]
                root.rmdir()

                h._load_index_sidebars()

                self.assertEqual(h._category_counts["all"], 0)
                self.assertEqual(h._folder_paths_by_key, {})
                self.assertEqual(h._folder_counts_by_key, {})
            finally:
                conn.close()

    def test_prune_missing_resource_index_folders_deletes_removed_child_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            child = root / "deleted-folder"
            child.mkdir(parents=True)
            child_card = child / "card.png"

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=[_item(child_card)],
                )
                child.rmdir()

                result = rb_cache.prune_missing_resource_index_folders(conn, root=root)

                self.assertTrue(result["root_exists"])
                self.assertEqual(result["deleted"], 1)
                self.assertIsNone(rb_cache.get_resource_index_item(conn, child_card))
                folder_paths, folder_counts = rb_cache.resource_index_folder_counts(conn, root=root)
                self.assertNotIn(rb_cache._folder_key(child), folder_paths)
                self.assertEqual(folder_counts.get(rb_cache._folder_key(child), 0), 0)
            finally:
                conn.close()

    def test_prune_missing_resource_index_folders_keeps_offline_root_index(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "offline-root"
            root.mkdir()
            card = root / "card.png"

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=[_item(card)],
                )
                root.rmdir()

                result = rb_cache.prune_missing_resource_index_folders(conn, root=root)

                self.assertFalse(result["root_exists"])
                self.assertEqual(result["deleted"], 0)
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, card))
            finally:
                conn.close()

    def test_calculate_index_diff_splits_added_modified_deleted(self):
        indexed = {
            "a": IndexFileState("a", "a.png", 10, 1),
            "b": IndexFileState("b", "b.png", 20, 2),
            "deleted": IndexFileState("deleted", "deleted.png", 30, 3),
        }
        disk = {
            "a": DiskFileState("a", Path("a.png"), 10, 1),
            "b": DiskFileState("b", Path("b.png"), 21, 2),
            "new": DiskFileState("new", Path("new.png"), 40, 4),
        }

        diff = calculate_index_diff(indexed, disk)

        self.assertEqual([state.path_key for state in diff.added], ["new"])
        self.assertEqual([state.path_key for state in diff.modified], ["b"])
        self.assertEqual([state.path_key for state in diff.deleted], ["deleted"])

    def test_calculate_index_diff_ignores_unchanged_skipped_png(self):
        disk = {
            "plain": DiskFileState("plain", Path("plain.png"), 40, 4),
            "changed": DiskFileState("changed", Path("changed.png"), 41, 5),
        }
        skipped = {
            "plain": SkippedFileState("plain", 40, 4),
            "changed": SkippedFileState("changed", 40, 4),
        }

        diff = calculate_index_diff({}, disk, skipped)

        self.assertEqual([state.path_key for state in diff.added], ["changed"])

    def test_sync_resource_index_scope_updates_only_changed_files(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            old_card = root / "old.png"
            deleted_card = root / "deleted.png"
            new_card = root / "new.png"
            ordinary_png = root / "ordinary.png"
            old_card.write_bytes(b"old")
            deleted_card.write_bytes(b"delete-me")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=[_item(old_card), _item(deleted_card)],
                )
                old_card.write_bytes(b"old changed")
                deleted_card.unlink()
                new_card.write_bytes(b"new")
                ordinary_png.write_bytes(b"plain png")

                seen: list[str] = []

                def detector(path: Path) -> dict | None:
                    seen.append(path.name)
                    if path.name == "ordinary.png":
                        return None
                    return _item(path)

                result = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=root,
                    recursive=True,
                    detector=detector,
                )

                self.assertEqual(result.added, 2)
                self.assertEqual(result.modified, 1)
                self.assertEqual(result.deleted, 1)
                self.assertEqual(result.upserted, 2)
                self.assertEqual(result.skipped, 1)
                self.assertEqual(result.total, 2)
                self.assertGreaterEqual(result.metrics.total_ms, 0.0)
                self.assertEqual(sorted(seen), ["new.png", "old.png", "ordinary.png"])
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, old_card))
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, new_card))
                self.assertIsNone(rb_cache.get_resource_index_item(conn, deleted_card))
                self.assertIsNone(rb_cache.get_resource_index_item(conn, ordinary_png))
                skipped = rb_cache.resource_index_skipped_png_snapshot(conn, root=root, folder=root, recursive=True)
                self.assertIn(rb_cache._folder_key(ordinary_png), skipped)
                self.assertTrue(rb_cache.resource_index_manifest_is_fresh(root, recursive=True))
            finally:
                conn.close()

    def test_sync_resource_index_scope_remembers_skipped_png(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            ordinary_png = root / "ordinary.png"
            ordinary_png.write_bytes(b"plain png")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                seen: list[str] = []

                def detector(path: Path) -> dict | None:
                    seen.append(path.name)
                    return None

                first = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=root,
                    recursive=True,
                    detector=detector,
                )
                second = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=root,
                    recursive=True,
                    detector=detector,
                )

                self.assertEqual(first.added, 1)
                self.assertEqual(first.skipped, 1)
                self.assertEqual(second.added, 0)
                self.assertEqual(second.skipped, 0)
                self.assertEqual(seen, ["ordinary.png"])
            finally:
                conn.close()

    def test_cached_folder_open_state_uses_manifest_signature(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            card.write_bytes(b"card")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                signature = rb_cache.resource_index_signature(root, recursive=True)
                rb_cache.write_resource_index_manifest(root, recursive=True, signature=signature, index_count=1)

                self.assertEqual(
                    _CachedOpenStateHarness()._cached_folder_index_open_state(str(root), recursive=True),
                    (True, False, "manifest is clean"),
                )

                card.write_bytes(b"changed")
                usable, stale, reason = _CachedOpenStateHarness()._cached_folder_index_open_state(str(root), recursive=True)

                self.assertTrue(usable)
                self.assertTrue(stale)
                self.assertIn("signature", reason)
            finally:
                conn.close()

    def test_disk_snapshot_signature_matches_resource_index_signature(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            root = tmp / "cards"
            child = root / "child"
            child.mkdir(parents=True)
            (root / "a.png").write_bytes(_minimal_png(b"a"))
            (child / "b.png").write_bytes(_minimal_png(b"b"))

            disk = scan_disk_png_snapshot(root, recursive=True)
            snapshot_signature = resource_index_signature_from_disk_snapshot(root, recursive=True, disk=disk)

            self.assertEqual(snapshot_signature, rb_cache.resource_index_signature(root, recursive=True))

    def test_add_folder_preflight_reuses_clean_cached_index_without_scan_prep(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            card.write_bytes(b"card")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                signature = rb_cache.resource_index_signature(root, recursive=True)
                rb_cache.write_resource_index_manifest(root, recursive=True, signature=signature, index_count=1)

                options = {
                    "folder": str(root),
                    "recursive": True,
                    "game": "kk",
                    "mods": "",
                    "repo": "",
                    "check_dependencies": False,
                    "mods_by_game": {},
                    "filter_ordinary_png": True,
                    "card_type_filter": "all",
                }
                with patch(
                    "ui.resource_browser_v2.browser.add_folder_preflight.rb_cache.connect_resource_index",
                    return_value=SimpleNamespace(conn=conn),
                ), patch(
                    "ui.resource_browser_v2.browser.add_folder_preflight.rb_cache.resource_index_signature",
                    side_effect=AssertionError("preflight must not block on full signature"),
                ):
                    result = prepare_add_folder_preflight(
                        folder=str(root),
                        recursive=True,
                        options=options,
                        load_reusable_items=False,
                    )

                self.assertTrue(result.usable_cache)
                self.assertFalse(result.stale_cache)
                self.assertFalse(result.should_scan)
                self.assertFalse(result.verify_cache)
                self.assertEqual(result.index_count, 1)
                self.assertEqual(result.reusable_items, {})
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def test_add_folder_preflight_reuses_covering_parent_index_for_child_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            child = root / "child"
            child.mkdir(parents=True)
            card = child / "card.png"
            card.write_bytes(b"card")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                signature = rb_cache.resource_index_signature(root, recursive=True)
                rb_cache.write_resource_index_manifest(root, recursive=True, signature=signature, index_count=1)

                options = {
                    "folder": str(child),
                    "recursive": True,
                    "game": "kk",
                    "mods": "",
                    "repo": "",
                    "check_dependencies": False,
                    "mods_by_game": {},
                    "filter_ordinary_png": True,
                    "card_type_filter": "all",
                }
                with patch(
                    "ui.resource_browser_v2.browser.add_folder_preflight.rb_cache.connect_resource_index",
                    return_value=SimpleNamespace(conn=conn),
                ):
                    result = prepare_add_folder_preflight(
                        folder=str(child),
                        recursive=True,
                        options=options,
                        load_reusable_items=False,
                    )

                self.assertTrue(result.usable_cache)
                self.assertFalse(result.should_scan)
                self.assertEqual(result.index_count, 1)
                self.assertEqual(rb_cache._folder_key(result.cache_root), rb_cache._folder_key(root))
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def test_load_index_sidebars_schedules_startup_verify_for_clean_manifest(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                signature = rb_cache.resource_index_signature(root, recursive=True)
                rb_cache.write_resource_index_manifest(root, recursive=True, signature=signature, index_count=1)
                h = _IndexSidebarHarness(conn)
                h._index_roots = [str(root)]

                h._load_index_sidebars()

                self.assertEqual(len(h.scheduled_diffs), 1)
                scheduled_folder, kwargs = h.scheduled_diffs[0]
                self.assertEqual(rb_cache._folder_key(scheduled_folder), rb_cache._folder_key(root))
                self.assertEqual(kwargs["reason"], "startup-verify")
            finally:
                conn.close()

    def test_load_index_sidebars_schedules_startup_verify_after_external_add(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            added = root / "added.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                signature = rb_cache.resource_index_signature(root, recursive=True)
                rb_cache.write_resource_index_manifest(root, recursive=True, signature=signature, index_count=1)
                added.write_bytes(_minimal_png(b"new"))
                h = _IndexSidebarHarness(conn)
                h._index_roots = [str(root)]

                h._load_index_sidebars()

                self.assertEqual(len(h.scheduled_diffs), 1)
                scheduled_folder, kwargs = h.scheduled_diffs[0]
                self.assertEqual(rb_cache._folder_key(scheduled_folder), rb_cache._folder_key(root))
                self.assertEqual(kwargs["reason"], "startup-verify")
            finally:
                conn.close()

    def test_full_root_sync_writes_manifest_without_second_disk_signature_walk(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            card.write_bytes(_minimal_png())

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                with patch(
                    "ui.resource_browser_v2.browser.index_sync.rb_cache.resource_index_signature",
                    side_effect=AssertionError("must use existing disk snapshot"),
                ):
                    result = sync_resource_index_scope(
                        conn,
                        root=root,
                        folder=root,
                        recursive=True,
                    )

                self.assertEqual(result.added, 1)
                self.assertTrue(result.manifest_written)
                manifest = rb_cache.get_resource_index_manifest(root)
                self.assertTrue(manifest)
                self.assertFalse(bool(manifest.get("dirty")))
            finally:
                conn.close()

    def test_default_detector_skips_png_with_unknown_trailing_data(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "1opacity.png"
            path.write_bytes(_minimal_png(b"\x00\x0c\x08\x00not-a-koikatsu-card"))

            self.assertIsNone(default_card_item_for_index(path))

    def test_sync_default_detector_does_not_index_unknown_trailing_png(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            texture = root / "1opacity.png"
            texture.write_bytes(_minimal_png(b"\x00\x0c\x08\x00not-a-koikatsu-card"))

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                result = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=root,
                    recursive=True,
                )

                self.assertEqual(result.added, 1)
                self.assertEqual(result.upserted, 0)
                self.assertEqual(result.skipped, 1)
                self.assertEqual(result.total, 0)
                self.assertIsNone(rb_cache.get_resource_index_item(conn, texture))
            finally:
                conn.close()

    def test_partial_sync_keeps_root_recursive_metadata(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            child = root / "child"
            child.mkdir(parents=True)
            root_card = root / "root.png"
            child_card = child / "child.png"
            root_card.write_bytes(b"root")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=[_item(root_card)],
                )
                child_card.write_bytes(b"child")

                result = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=child,
                    recursive=False,
                    detector=lambda path: _item(path),
                )

                row = conn.execute(
                    "SELECT recursive FROM resource_index_roots WHERE root_key=?",
                    (rb_cache._folder_key(root),),
                ).fetchone()
                self.assertEqual(result.added, 1)
                self.assertEqual(int(row[0]), 1)
            finally:
                conn.close()

    def test_coalesces_multiple_scopes_to_root_request(self):
        root = Path("C:/cards")
        requests = [
            ResourceIndexSyncRequest.create(root=root, folder=root / "a", recursive=False, reason="watcher"),
            ResourceIndexSyncRequest.create(root=root, folder=root / "b", recursive=False, reason="watcher"),
        ]

        merged = coalesce_resource_index_sync_requests(requests)

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].folder_key, merged[0].root_key)
        self.assertTrue(merged[0].recursive)

    def test_cancel_during_parse_does_not_delete_existing_index(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            db_path = tmp / "cache.sqlite3"
            root = tmp / "cards"
            root.mkdir()
            card = root / "card.png"
            card.write_bytes(b"old")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[_item(card)])
                card.write_bytes(b"changed")

                cancelled = {"value": False}

                def progress(payload):
                    if payload.get("stage") == "parse":
                        cancelled["value"] = True

                result = sync_resource_index_scope(
                    conn,
                    root=root,
                    folder=root,
                    recursive=True,
                    detector=lambda path: _item(path),
                    progress_callback=progress,
                    should_cancel=lambda: cancelled["value"],
                )

                self.assertTrue(result.cancelled)
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, card))
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
