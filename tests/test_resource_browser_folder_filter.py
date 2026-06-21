import tempfile
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache


class ResourceBrowserFolderFilterTests(unittest.TestCase):
    def test_index_folder_filter_can_include_child_folders(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            db_path = tmp_path / "cache.sqlite3"
            root = tmp_path / "cards"
            child = root / "unknown_author"
            child.mkdir(parents=True)
            parent_card = root / "parent.png"
            child_card = child / "child.png"
            parent_card.write_bytes(b"parent")
            child_card.write_bytes(b"child")

            conn = rb_cache.connect(db_path, allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=[
                        {
                            "path": str(parent_card),
                            "file_name": parent_card.name,
                            "game": "kk",
                            "file_type": "scene",
                            "label": "scene",
                        },
                        {
                            "path": str(child_card),
                            "file_name": child_card.name,
                            "game": "kk",
                            "file_type": "scene",
                            "label": "scene",
                        },
                    ],
                )

                direct = rb_cache.query_resource_index_page(conn, root=root, folder=root)
                recursive = rb_cache.query_resource_index_page(
                    conn,
                    root=root,
                    folder=root,
                    folder_recursive=True,
                )

                self.assertEqual([item["file_name"] for item in direct["items"]], ["parent.png"])
                self.assertEqual(
                    [item["file_name"] for item in recursive["items"]],
                    ["child.png", "parent.png"],
                )
                self.assertEqual(direct["total"], 1)
                self.assertEqual(recursive["total"], 2)
            finally:
                conn.close()

    def test_query_resource_index_items_returns_all_matches_without_page_limit(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            db_path = tmp_path / "cache.sqlite3"
            root = tmp_path / "cards"
            root.mkdir(parents=True)
            items = []
            for index in range(5101):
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
                rb_cache.put_resource_index_items(
                    conn,
                    root=root,
                    recursive=True,
                    items=items,
                )

                full = rb_cache.query_resource_index_items(conn, root=root)
                page = rb_cache.query_resource_index_page(conn, root=root, limit=1200)

                self.assertEqual(len(full), 5101)
                self.assertEqual(len(page["items"]), 1200)
                self.assertEqual(page["total"], 5101)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
