import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from ui.dialogs import ThemedMessageBox
from ui.resource_browser_v2.operations.import_share import _infer_card_gender, _make_import_mod_check_dialog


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


if __name__ == "__main__":
    unittest.main()
