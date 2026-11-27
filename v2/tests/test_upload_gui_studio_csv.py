import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools.cloudflare_r2_mod_mirror_worker.upload_gui import (
    ModUploadItem,
    format_studio_csv_issues,
    is_item_uploadable,
    scan_zipmod,
    upload_one_item_via_worker,
)


MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1"><guid>com.example.studio</guid><name>Studio Test</name></manifest>
"""


def write_zipmod(path: Path, csv_files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.xml", MANIFEST)
        for name, content in csv_files.items():
            archive.writestr(name, content)


class UploadGuiStudioCsvTests(unittest.TestCase):
    def test_sixteen_columns_with_decorative_header_and_blank_row_is_allowed(self):
        row = ",".join(str(index) for index in range(16))
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "valid.zipmod"
            write_zipmod(
                path,
                {"abdata/studio/info/test/ItemList_valid.csv": f"作者装饰行\n{row}\n\n"},
            )

            item = scan_zipmod(path, "mods")

        self.assertEqual(item.studio_csv_issues, [])
        self.assertEqual(item.status, "待上传")
        self.assertTrue(is_item_uploadable(item))

    def test_short_rows_are_blocked_before_upload(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "broken.zipmod"
            write_zipmod(
                path,
                {"abdata/studio/info/test/ItemList_broken.csv": "表头\n1,2,3,4,5,6,7\n"},
            )

            item = scan_zipmod(path, "mods")

        self.assertEqual(item.status, "无效")
        self.assertFalse(is_item_uploadable(item))
        self.assertEqual(item.studio_csv_issues[0]["kind"], "short_row")
        self.assertEqual(item.studio_csv_issues[0]["line"], 2)
        self.assertEqual(item.studio_csv_issues[0]["actual_columns"], 7)
        self.assertIn("实际列数 7", item.error)
        self.assertIn("已阻止上传", item.error)

    def test_multiple_csv_issues_are_combined(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "multiple-broken.zipmod"
            write_zipmod(
                path,
                {
                    "abdata/studio/info/a/ItemList_a.csv": "h\n1,2,3\n",
                    "abdata/studio/info/b/ItemList_b.csv": "h\n4,5,6,7\n",
                },
            )

            item = scan_zipmod(path, "mods")

        self.assertEqual(len(item.studio_csv_issues), 2)
        self.assertIn("ItemList_a.csv", item.error)
        self.assertIn("ItemList_b.csv", item.error)
        self.assertIn("异常行数 1", item.error)

    def test_format_error_is_reported(self):
        issue = {
            "kind": "parse_error",
            "path": "abdata/studio/info/test/ItemList_bad.csv",
            "line": 0,
            "actual_columns": 0,
            "expected_columns": 16,
            "bad_row_count": 0,
            "details": "csv.Error: unexpected end of data",
        }

        text = format_studio_csv_issues([issue], mod_path=Path("C:/mods/bad.zipmod"))

        self.assertIn("C:\\mods\\bad.zipmod", text)
        self.assertIn("CSV 解析失败", text)
        self.assertIn("ItemList_bad.csv", text)

    def test_issue_list_always_blocks_even_if_status_is_reset(self):
        item = ModUploadItem(path=Path("broken.zipmod"), size=12)
        item.status = "待上传"
        item.studio_csv_issues = [{"kind": "short_row", "path": "ItemList.csv"}]

        self.assertFalse(is_item_uploadable(item))

    def test_upload_entry_rejects_issue_before_network_preflight(self):
        item = ModUploadItem(path=Path("broken.zipmod"), size=12)
        item.studio_csv_issues = [{
            "kind": "short_row",
            "path": "abdata/studio/info/test/ItemList.csv",
            "line": 2,
            "actual_columns": 7,
            "expected_columns": 16,
            "bad_row_count": 1,
        }]

        with patch("tools.cloudflare_r2_mod_mirror_worker.upload_gui.upload_preflight") as preflight:
            with self.assertRaises(RuntimeError):
                upload_one_item_via_worker(item, "https://example.invalid", "token", "device", "mods")

        preflight.assert_not_called()
        self.assertEqual(item.status, "无效")


if __name__ == "__main__":
    unittest.main()
