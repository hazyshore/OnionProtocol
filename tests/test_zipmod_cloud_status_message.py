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
            "total_items": 1,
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
        self.assertIn("云端可补 0 / 1", message)
        self.assertIn("本地缺失表格项：7 项", message)
        self.assertIn("仓库可补：6 项", message)
        self.assertIn("仓库未找到：1 项", message)
        self.assertIn("本次云端检查 GUID / Shader：1 项", message)
        self.assertEqual(harness.koi_zipmod_mod_usage_rows[-1]["cloud_status"], "未收录")

    def test_cloud_status_check_uses_selected_dependency_rows_when_present(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "selected-missing",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            },
            {
                "guid": "selected-installed",
                "local_status": "已安装",
                "cloud_status": "",
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(captured["requirements"], [{"guid": "selected-missing", "category": "", "slot": "", "property_name": ""}])
        self.assertEqual(captured["shaders"], [])
        self.assertTrue(captured["started"])

    def test_cloud_status_check_no_longer_skips_excluded_rows(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "previously-excluded",
                "local_status": "仓库未找到",
                "cloud_status": "已排除",
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(captured["requirements"], [{"guid": "previously-excluded", "category": "", "slot": "", "property_name": ""}])
        self.assertEqual(captured["shaders"], [])
        self.assertTrue(captured["started"])


if __name__ == "__main__":
    unittest.main()
