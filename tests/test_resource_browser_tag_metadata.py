import json
import tempfile
import unittest
from pathlib import Path

from ui.resource_browser_tag_metadata import ResourceBrowserTagMetadataMixin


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


if __name__ == "__main__":
    unittest.main()
