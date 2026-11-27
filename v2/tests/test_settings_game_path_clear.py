import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QMessageBox

from ui.mod_completion import check_queue
from ui.pages import settings_page


class SettingsGamePathClearTests(unittest.TestCase):
    def test_clear_kk_root_removes_all_derived_paths_and_prefers_kks(self):
        owner = SimpleNamespace(
            koi_paths={
                "kk_root": r"D:\KK",
                "kk_mods": r"D:\KK\mods",
                "kk_bepinex": r"D:\KK\BepInEx",
                "kk_female": r"D:\KK\UserData\chara\female",
                "kk_male": r"D:\KK\UserData\chara\male",
                "kk_coordinate": r"D:\KK\UserData\coordinate",
                "kk_scene": r"D:\KK\UserData\Studio\scene",
                "kks_root": r"D:\KKS",
                "kks_mods": r"D:\KKS\mods",
            },
            koi_manage_current_game="kk",
            koi_zipmod_mod_check_queue_metadata={},
            save_config=Mock(),
            log=Mock(),
        )

        with (
            patch.object(
                settings_page.QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch.object(settings_page, "refresh_koi_path_settings") as refresh,
        ):
            settings_page.clear_game_root(owner, "kk")

        for suffix in (
            "root",
            "mods",
            "bepinex",
            "female",
            "male",
            "coordinate",
            "scene",
        ):
            self.assertEqual(owner.koi_paths[f"kk_{suffix}"], "")
        self.assertEqual(owner.koi_paths["kks_mods"], r"D:\KKS\mods")
        owner.save_config.assert_called_once_with()
        refresh.assert_called_once_with(owner)
        self.assertEqual(check_queue._preferred_mod_target_game(owner), "kks")
        self.assertEqual(
            check_queue._queue_card_game(owner, r"D:\cards\scene.png"),
            "kks",
        )

    def test_cancel_keeps_game_paths(self):
        owner = SimpleNamespace(
            koi_paths={"kk_root": r"D:\KK", "kk_mods": r"D:\KK\mods"},
            save_config=Mock(),
        )

        with (
            patch.object(
                settings_page.QMessageBox,
                "question",
                return_value=QMessageBox.StandardButton.No,
            ),
            patch.object(settings_page, "refresh_koi_path_settings") as refresh,
        ):
            settings_page.clear_game_root(owner, "kk")

        self.assertEqual(owner.koi_paths["kk_root"], r"D:\KK")
        self.assertEqual(owner.koi_paths["kk_mods"], r"D:\KK\mods")
        owner.save_config.assert_not_called()
        refresh.assert_not_called()


if __name__ == "__main__":
    unittest.main()
