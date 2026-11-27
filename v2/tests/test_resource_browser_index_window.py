import tempfile
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.index_window import ResourceIndexWindow
from ui.resource_browser_v2.browser.loading import _resource_browser_dict_item, _resource_browser_entry_from_item


class ResourceBrowserIndexWindowTests(unittest.TestCase):
    def test_window_fetches_ranges_without_materializing_all_entries(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            db_path = tmp_path / "cache.sqlite3"
            root = tmp_path / "cards"
            root.mkdir(parents=True)
            items = []
            for index in range(80):
                card = root / f"card_{index:04d}.png"
                card.write_bytes(b"card")
                items.append({
                    "path": str(card),
                    "file_name": card.name,
                    "game": "kk",
                    "file_type": "character",
                    "label": "character",
                })

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=items)

                def make_entry(raw):
                    return _resource_browser_entry_from_item(_resource_browser_dict_item(raw), None)

                window = ResourceIndexWindow(
                    conn,
                    {"root": root, "sort_key": "name", "sort_descending": False},
                    make_entry,
                    cache_limit=30,
                )

                self.assertEqual(window.refresh(), 80)
                first = window.get_range(10, 5)

                self.assertEqual([entry.title for entry in first], [f"card_{index:04d}.png" for index in range(10, 15)])
                cached = window.cached_indexed_range(10, 5)
                uncached = window.cached_indexed_range(60, 5)
                self.assertEqual([entry.title for _index, entry in cached], [f"card_{index:04d}.png" for index in range(10, 15)])
                self.assertEqual(uncached, [])
                window.prefetch_range(60, 5)
                prefetched = window.cached_indexed_range(60, 5)
                self.assertEqual([entry.title for _index, entry in prefetched], [f"card_{index:04d}.png" for index in range(60, 65)])
                later = window.get_range(60, 5)
                self.assertEqual([entry.title for entry in later], [f"card_{index:04d}.png" for index in range(60, 65)])
                self.assertLessEqual(len(window.entries_by_index), 50)
                self.assertEqual(len(window.keys()), 80)
                self.assertEqual(window.index_for_key(_path_key((root / "card_0060.png").resolve(strict=False))), 60)

                removed_key = _path_key((root / "card_0012.png").resolve(strict=False))
                self.assertEqual(window.remove_keys({removed_key}), 1)
                self.assertEqual(window.total_count, 79)
                self.assertNotIn(removed_key, window.keys())
                self.assertEqual(window.entries_by_index, {})
                self.assertEqual(window.index_by_key, {})
            finally:
                conn.close()

    def test_window_remaps_cached_keys_without_refetching(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            db_path = tmp_path / "cache.sqlite3"
            root = tmp_path / "cards"
            root.mkdir(parents=True)
            source = root / "old.png"
            target = root / "new.png"
            source.write_bytes(b"card")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[{
                    "path": str(source),
                    "file_name": source.name,
                    "game": "kk",
                    "file_type": "character",
                    "label": "character",
                }])

                def make_entry(raw):
                    return _resource_browser_entry_from_item(_resource_browser_dict_item(raw), None)

                window = ResourceIndexWindow(
                    conn,
                    {"root": root, "sort_key": "name", "sort_descending": False},
                    make_entry,
                    cache_limit=30,
                )

                self.assertEqual(window.refresh(), 1)
                entry = window.get_range(0, 1)[0]
                source_key = _path_key(source.resolve(strict=False))
                target_key = _path_key(target.resolve(strict=False))
                window.keys()

                entry.path = str(target)
                window.remap_key(source_key, target_key, entry=entry)

                self.assertEqual(window.index_for_key(target_key), 0)
                self.assertIsNone(window.index_for_key(source_key))
                self.assertEqual(window.key_cache, [target_key])
                self.assertEqual(window.entries_by_index[0].path, str(target))
            finally:
                conn.close()

    def test_window_remove_keys_uses_storage_count_hint(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            conn = rb_cache.connect(Path(raw_tmp) / "cache.sqlite3", allow_fallback=False)
            try:
                window = ResourceIndexWindow(conn, {}, lambda _raw: None, total_count=10)

                removed = window.remove_keys(set(), removed_count_hint=4)

                self.assertEqual(removed, 4)
                self.assertEqual(window.total_count, 6)
                self.assertEqual(window.entries_by_index, {})
                self.assertEqual(window.index_by_key, {})
            finally:
                conn.close()

    def test_window_refresh_can_use_total_hint_without_count_query(self):
        window = ResourceIndexWindow(None, {}, lambda _raw: None, total_count=10)
        window.entries_by_index[3] = object()
        window.index_by_key["k"] = 3
        window.key_cache = ["k"]

        total = window.refresh(total_hint=42)

        self.assertEqual(total, 42)
        self.assertEqual(window.total_count, 42)
        self.assertEqual(window.entries_by_index, {})
        self.assertEqual(window.index_by_key, {})
        self.assertIsNone(window.key_cache)

    def test_window_returns_path_metadata_in_selection_then_index_order(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            db_path = tmp_path / "cache.sqlite3"
            root = tmp_path / "cards"
            root.mkdir(parents=True)
            items = []
            for name in ("a.png", "b.png", "c.png"):
                card = root / name
                card.write_bytes(b"card")
                items.append({
                    "path": str(card),
                    "file_name": card.name,
                    "game": "kk",
                    "file_type": "character",
                    "label": "character",
                })

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=items)
                window = ResourceIndexWindow(
                    conn,
                    {"root": root, "sort_key": "name", "sort_descending": False},
                    lambda _raw: None,
                )
                self.assertEqual(window.refresh(), 3)
                a_key = _path_key((root / "a.png").resolve(strict=False))
                b_key = _path_key((root / "b.png").resolve(strict=False))
                c_key = _path_key((root / "c.png").resolve(strict=False))

                rows = window.path_metadata_for_keys({a_key, b_key, c_key}, ordered_keys=[c_key])

                self.assertEqual([Path(row["path"]).name for row in rows], ["c.png", "a.png", "b.png"])
                self.assertTrue(all(row["file_type"] == "character" for row in rows))
                self.assertTrue(all(row["game"] == "kk" for row in rows))
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
