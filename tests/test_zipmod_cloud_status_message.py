import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ui.pages import koi_zipmod_page


class _Harness:
    def __init__(self):
        self.koi_zipmod_mod_usage_rows = [
            {
                "guid": f"repo-available-{index}",
                "local_status": "仓库可补",
                "cloud_status": "",
            }
            for index in range(6)
        ] + [
            {
                "guid": "repo-missing",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            }
        ]
        self.logs = []

    def log(self, text):
        self.logs.append(str(text))


class ZipmodCloudStatusMessageTests(unittest.TestCase):
    def test_finish_message_explains_cloud_check_scope(self):
        harness = _Harness()
        result = {
            "entries": [SimpleNamespace(guid="repo-missing", available=False, name="")],
            "total_guids": 1,
            "errors": [],
        }

        with (
            patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page.QMessageBox, "information") as information,
        ):
            koi_zipmod_page._finish_cloud_status_check(harness, result)

        message = str(information.call_args.args[2])
        self.assertIn("仓库未找到 GUID 中云端可补 0 / 1", message)
        self.assertIn("本地缺失表格项：7 项", message)
        self.assertIn("仓库可补：6 项", message)
        self.assertIn("仓库未找到：1 项", message)
        self.assertIn("本次云端只检查“仓库未找到”的唯一 GUID：1 个", message)
        self.assertEqual(harness.koi_zipmod_mod_usage_rows[-1]["cloud_status"], "未收录")


if __name__ == "__main__":
    unittest.main()
