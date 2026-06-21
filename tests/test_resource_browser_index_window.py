import tempfile
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_index_window import ResourceIndexWindow
from ui.resource_browser_loading import _resource_browser_dict_item, _resource_browser_entry_from_item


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
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
