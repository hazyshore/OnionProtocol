import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.main_window import AutoUnpackerApp
from core.tool_versions import ToolVersionInfo
from ui.pages.settings_page import _tool_path_config


class ToolPathDetectionTests(unittest.TestCase):
    def _probe(self, app_dir: Path):
        probe = AutoUnpackerApp.__new__(AutoUnpackerApp)
        probe.app_dir = app_dir
        return probe

    def test_configured_exe_path_takes_priority(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            configured = tmp / "CustomTools" / "7z.exe"
            configured.parent.mkdir()
            configured.write_text("", encoding="utf-8")
            probe = self._probe(tmp)

            with patch("shutil.which", return_value=str(tmp / "PATH" / "7z.exe")):
                found = probe.find_exe(["7z.exe"], [], configured_path=str(configured))

        self.assertEqual(found, str(configured))

    def test_configured_directory_can_contain_expected_exe(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            directory = tmp / "WinRARPortable"
            directory.mkdir()
            expected = directory / "WinRAR.exe"
            expected.write_text("", encoding="utf-8")
            probe = self._probe(tmp)

            found = probe._valid_configured_exe(str(directory), ["WinRAR.exe"])

        self.assertEqual(found, str(expected))

    def test_portable_tool_can_live_next_to_app(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            expected = tmp / "tools" / "7-Zip" / "7z.exe"
            expected.parent.mkdir(parents=True)
            expected.write_text("", encoding="utf-8")
            probe = self._probe(tmp)

            found = probe.find_portable_exe_near_app(["7z.exe"])

        self.assertEqual(found, str(expected))

    def test_bundled_portable_tool_is_preferred_over_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            bundled = tmp / "tools" / "7-Zip" / "7z.exe"
            path_tool = tmp / "PATH" / "7z.exe"
            bundled.parent.mkdir(parents=True)
            path_tool.parent.mkdir()
            bundled.write_text("", encoding="utf-8")
            path_tool.write_text("", encoding="utf-8")
            probe = self._probe(tmp)

            with patch("shutil.which", return_value=str(path_tool)):
                found = probe.find_exe(["7z.exe"], [], configured_path="")

        self.assertEqual(found, str(bundled))

    def test_bundled_winrar_is_preferred_over_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            bundled = tmp / "tools" / "WinRAR" / "WinRAR.exe"
            path_tool = tmp / "PATH" / "WinRAR.exe"
            bundled.parent.mkdir(parents=True)
            path_tool.parent.mkdir()
            bundled.write_text("", encoding="utf-8")
            path_tool.write_text("", encoding="utf-8")
            probe = self._probe(tmp)

            with patch("shutil.which", return_value=str(path_tool)):
                found = probe.find_exe(["WinRAR.exe"], [], configured_path="")

        self.assertEqual(found, str(bundled))

    def test_unhealthy_configured_tool_can_fall_back_to_auto_path(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            configured = tmp / "Broken7zip" / "7z.exe"
            auto = tmp / "PATH" / "7z.exe"
            configured.parent.mkdir()
            auto.parent.mkdir()
            configured.write_text("", encoding="utf-8")
            auto.write_text("", encoding="utf-8")
            probe = self._probe(tmp)
            probe.tool_path_switch_warnings = []

            def fake_detect(name, exe_path, *_args, **_kwargs):
                if Path(exe_path) == configured:
                    return ToolVersionInfo(name=name, path=str(exe_path), status="warn", detail="无法读取版本")
                return ToolVersionInfo(name=name, path=str(exe_path), version="26.01", status="ok", detail="ok")

            with patch("shutil.which", return_value=str(auto)), patch("app.main_window.detect_tool_version", side_effect=fake_detect):
                found, info = probe.choose_healthy_tool_path("7-Zip", ["7z.exe"], [], str(configured), "25.00", "26.01", command_probe=True)

        self.assertEqual(found, str(auto))
        self.assertEqual(info.status, "ok")
        self.assertTrue(probe.tool_path_switch_warnings)

    def test_empty_tool_path_config_updates_window_state(self):
        probe = type("Probe", (), {})()
        probe.tool_paths = {}

        config = _tool_path_config(probe)
        config["winrar"] = r"D:\Tools\WinRAR.exe"

        self.assertIs(config, probe.tool_paths)
        self.assertEqual(probe.tool_paths["winrar"], r"D:\Tools\WinRAR.exe")


if __name__ == "__main__":
    unittest.main()
