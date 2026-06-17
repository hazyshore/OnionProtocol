import tempfile
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_index_sync import (
    DiskFileState,
    IndexFileState,
    calculate_index_diff,
    sync_resource_index_scope,
)


def _item(path: Path, *, label: str = "scene") -> dict:
    return {
        "path": str(path),
        "file_name": path.name,
        "game": "kk",
        "file_type": label,
        "label": label,
    }


class ResourceBrowserIndexSyncTests(unittest.TestCase):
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
                self.assertEqual(sorted(seen), ["new.png", "old.png", "ordinary.png"])
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, old_card))
                self.assertIsNotNone(rb_cache.get_resource_index_item(conn, new_card))
                self.assertIsNone(rb_cache.get_resource_index_item(conn, deleted_card))
                self.assertIsNone(rb_cache.get_resource_index_item(conn, ordinary_png))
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


if __name__ == "__main__":
    unittest.main()
