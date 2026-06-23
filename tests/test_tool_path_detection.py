import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.main_window import AutoUnpackerApp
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

    def test_empty_tool_path_config_updates_window_state(self):
        probe = type("Probe", (), {})()
        probe.tool_paths = {}

        config = _tool_path_config(probe)
        config["winrar"] = r"D:\Tools\WinRAR.exe"

        self.assertIs(config, probe.tool_paths)
        self.assertEqual(probe.tool_paths["winrar"], r"D:\Tools\WinRAR.exe")


if __name__ == "__main__":
    unittest.main()
