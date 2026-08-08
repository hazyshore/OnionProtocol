import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ui.pages import koi_scene_page, settings_page


class _ResultBox:
    def __init__(self):
        self.text = ""

    def setPlainText(self, text):
        self.text = str(text)


class SceneExtractDirectoryTests(unittest.TestCase):
    def test_settings_choose_and_clear_persist_the_scene_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = SimpleNamespace(koi_paths={}, save_config=lambda: None)
            with (
                patch.object(settings_page.QFileDialog, "getExistingDirectory", return_value=tmp),
                patch.object(settings_page, "refresh_koi_path_settings") as refresh,
            ):
                settings_page.choose_scene_extract_dir(owner)

            self.assertEqual(owner.koi_paths["koi_scene_extract_dir"], str(Path(tmp)))
            refresh.assert_called_once_with(owner)

            with patch.object(settings_page, "refresh_koi_path_settings") as refresh:
                settings_page.clear_scene_extract_dir(owner)

            self.assertNotIn("koi_scene_extract_dir", owner.koi_paths)
            refresh.assert_called_once_with(owner)

    def test_existing_configured_directory_skips_folder_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = SimpleNamespace(
                koi_scene_path=r"D:\cards\scene.png",
                koi_paths={"koi_scene_extract_dir": tmp},
                koi_scene_result=_ResultBox(),
                save_config=lambda: None,
                log=lambda _message: None,
            )
            with (
                patch.object(koi_scene_page, "extract_scene_characters", return_value=[str(Path(tmp) / "a.png")]) as extract,
                patch.object(koi_scene_page.QDesktopServices, "openUrl") as open_url,
                patch.object(koi_scene_page.QFileDialog, "getExistingDirectory") as choose,
            ):
                koi_scene_page.extract_scene_embedded_characters(owner)

            choose.assert_not_called()
            extract.assert_called_once_with(owner.koi_scene_path, tmp)
            open_url.assert_called_once()

    def test_missing_configured_directory_prompts_and_remembers_new_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            owner = SimpleNamespace(
                koi_scene_path=r"D:\cards\scene.png",
                koi_paths={"koi_scene_extract_dir": str(Path(tmp) / "deleted")},
                koi_scene_result=_ResultBox(),
                save_config=lambda: None,
                log=lambda _message: None,
            )
            with (
                patch.object(koi_scene_page.QFileDialog, "getExistingDirectory", return_value=tmp) as choose,
                patch.object(koi_scene_page, "extract_scene_characters", return_value=[]),
                patch.object(koi_scene_page.QMessageBox, "information"),
            ):
                koi_scene_page.extract_scene_embedded_characters(owner)

            choose.assert_called_once()
            self.assertEqual(owner.koi_paths["koi_scene_extract_dir"], str(Path(tmp)))


if __name__ == "__main__":
    unittest.main()
