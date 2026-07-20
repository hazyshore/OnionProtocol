import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMessageBox

from ui.dialogs import ThemedMessageBox
from ui.mod_repository import create_mod_check_queue_worker
from ui.resource_browser_v2.operations.import_share import (
    _game_import_mod_check_jobs,
    _infer_card_gender,
    _make_import_mod_check_dialog,
)


def _app():
    return QApplication.instance() or QApplication([])


class _ImportProbe:
    koi_paths = {}


class KoiCardManageImportTests(unittest.TestCase):
    def test_import_mod_check_dialog_uses_themed_chrome(self):
        _app()

        dialog = _make_import_mod_check_dialog(None, 3)

        self.assertIsInstance(dialog, ThemedMessageBox)
        self.assertTrue(bool(dialog.property("themedDialog")))
        self.assertEqual(dialog.title_bar.title_label.text(), "导入到游戏")
        self.assertEqual(dialog._default_button, QMessageBox.StandardButton.No)
        for button in dialog._buttons:
            self.assertNotEqual(button.objectName(), "PrimaryActionButton")

    def test_import_mod_check_dialog_close_counts_as_cancel(self):
        _app()

        dialog = _make_import_mod_check_dialog(None, 3)

        dialog.title_bar.close_button.click()

        self.assertEqual(dialog.clicked_standard_button(), QMessageBox.StandardButton.Cancel)

    def test_import_mod_check_dialog_cancel_button_counts_as_cancel(self):
        _app()

        dialog = _make_import_mod_check_dialog(None, 3)
        cancel_button = next(
            button
            for button, standard_button in dialog._buttons.items()
            if standard_button == QMessageBox.StandardButton.Cancel
        )

        cancel_button.click()

        self.assertEqual(dialog.clicked_standard_button(), QMessageBox.StandardButton.Cancel)

    def test_unknown_character_gender_defaults_to_female(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "neutral_character.png"
            card.write_bytes(b"not a real png")

            self.assertEqual(_infer_card_gender(_ImportProbe(), card, "kk"), "female")

    def test_import_mod_check_jobs_keep_card_type_and_both_repositories(self):
        owner = SimpleNamespace(
            koi_manage_current_game="kk",
            koi_paths={
                "kk_mods": r"D:\KK\mods",
                "kks_mods": r"D:\KKS\mods",
                "mod_repository": r"D:\RepoA",
                "mod_repository_2": r"D:\RepoB",
            },
        )
        plan = [
            (Path(r"D:\cards\character.png"), Path(r"D:\KK\female"), "character", "kk"),
            (Path(r"D:\cards\scene.png"), Path(r"D:\KKS\scene"), "scene", "kks"),
        ]

        jobs = _game_import_mod_check_jobs(owner, plan)

        self.assertEqual([job["file_type"] for job in jobs], ["character", "scene"])
        self.assertEqual(jobs[0]["mods"], r"D:\KK\mods")
        self.assertEqual(jobs[1]["mods"], r"D:\KKS\mods")
        self.assertEqual(
            [source["root"] for source in jobs[0]["repo_sources"]],
            [r"D:\RepoA", r"D:\RepoB"],
        )

    def test_import_mod_check_worker_uses_saved_concurrency_settings(self):
        owner = SimpleNamespace(
            koi_paths={
                "mod_check_queue_parse_workers": 12,
                "mod_check_queue_scene_parse_workers": 9,
            }
        )

        worker = create_mod_check_queue_worker(owner, [])

        self.assertEqual(worker.parse_workers, 12)
        self.assertEqual(worker.scene_parse_workers, 9)


if __name__ == "__main__":
    unittest.main()
