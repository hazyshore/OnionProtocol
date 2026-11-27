import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.tag_metadata import ResourceBrowserTagMetadataMixin


class _TagMetadataHarness(ResourceBrowserTagMetadataMixin):
    def __init__(self, local_path: Path, global_path: Path):
        self.local_path = local_path
        self._tag_metadata_global_path_override = global_path
        self._tag_metadata = {}

    def _tag_metadata_path(self) -> Path:
        return self.local_path


class ResourceBrowserTagMetadataTests(unittest.TestCase):
    def test_local_tag_groups_are_migrated_to_global_settings(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            local_path = tmp / "old" / "resource_tags.json"
            global_path = tmp / "global" / "resource_tag_settings.json"
            local_path.parent.mkdir()
            local_path.write_text(
                json.dumps(
                    {
                        "favorite_tags": ["常用A"],
                        "tag_groups": [
                            {"name": "自建分类", "description": "", "tags": ["A", "B"]},
                        ],
                        "tags_by_path": {},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            first = _TagMetadataHarness(local_path, global_path)
            first._load_tag_metadata()

            self.assertIn("常用A", first._favorite_tags)
            self.assertEqual(first._tag_groups, [{"name": "自建分类", "description": "", "tags": ["A", "B"]}])
            saved = json.loads(global_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["favorite_tags"], ["常用A"])
            self.assertEqual(saved["tag_groups"][0]["name"], "自建分类")

            moved_local_path = tmp / "moved" / "resource_tags.json"
            moved_local_path.parent.mkdir()
            second = _TagMetadataHarness(moved_local_path, global_path)
            second._load_tag_metadata()

            self.assertIn("常用A", second._favorite_tags)
            self.assertEqual(second._tag_groups, [{"name": "自建分类", "description": "", "tags": ["A", "B"]}])

    def test_migrated_local_tag_groups_are_not_reimported_after_global_delete(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            local_path = tmp / "old" / "resource_tags.json"
            global_path = tmp / "global" / "resource_tag_settings.json"
            local_path.parent.mkdir()
            local_path.write_text(
                json.dumps(
                    {
                        "favorite_tags": ["常用A"],
                        "tag_groups": [{"name": "自建分类", "description": "", "tags": ["A"]}],
                        "tags_by_path": {},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            first = _TagMetadataHarness(local_path, global_path)
            first._load_tag_metadata()
            saved = json.loads(global_path.read_text(encoding="utf-8"))
            migrated_sources = list(saved.get("migrated_local_sources") or [])
            self.assertTrue(migrated_sources)

            global_path.write_text(
                json.dumps(
                    {
                        "favorite_tags": [],
                        "tag_groups": [],
                        "migrated_local_sources": migrated_sources,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            second = _TagMetadataHarness(local_path, global_path)
            second._load_tag_metadata()

            self.assertEqual(second._favorite_tags, set())
            self.assertEqual(second._tag_groups, [])

    def test_folder_marks_and_recent_paths_move_with_external_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            old_root = tmp / "old"
            new_root = tmp / "new"
            old_child = old_root / "child"
            new_child = new_root / "child"
            local_path = tmp / "resource_tags.json"
            global_path = tmp / "resource_tag_settings.json"
            old_child.mkdir(parents=True)
            new_root.mkdir()
            harness = _TagMetadataHarness(local_path, global_path)
            old_key = _path_key(old_child.resolve(strict=False))
            harness._resource_folder_marks = {
                old_key: {
                    "path": str(old_child),
                    "favorite": True,
                    "text_color": "#112233",
                    "bg_color": "#445566",
                }
            }
            harness._resource_favorite_folders = [str(old_child)]
            harness._resource_recent_folders = [str(old_child)]

            result = harness._migrate_folder_metadata_after_move(old_root, new_root)

            new_key = _path_key(new_child.resolve(strict=False))
            self.assertEqual(result["marks"], 1)
            self.assertIn(new_key, harness._resource_folder_marks)
            self.assertEqual(harness._resource_folder_marks[new_key]["path"], str(new_child.resolve(strict=False)))
            self.assertEqual(harness._resource_favorite_folders, [str(new_child.resolve(strict=False))])
            self.assertEqual(harness._resource_recent_folders, [str(new_child.resolve(strict=False))])

    def test_manual_tags_do_not_include_auto_tags(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            harness = _TagMetadataHarness(tmp / "resource_tags.json", tmp / "resource_tag_settings.json")
            harness._index_mode = False
            harness._tag_metadata = {"card-a": ["动漫"]}
            harness.entries = [
                SimpleNamespace(auto_tags=["角色卡", "天真无邪"], tags=["动漫"]),
                SimpleNamespace(auto_tags=["服装卡"], tags=["收藏"]),
            ]

            self.assertEqual(harness._manual_tags(), ["动漫", "收藏"])
            counts = harness._manual_tag_counts()
            self.assertNotIn("角色卡", counts)
            self.assertNotIn("服装卡", counts)


if __name__ == "__main__":
    unittest.main()
