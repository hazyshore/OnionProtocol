import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea

from app.i18n import configure_i18n
from ui.mod_repository.help_dialog import ModRepositoryHelpDialog
from ui.mod_repository.preview import _display_zipmod_source_label


_app = QApplication.instance() or QApplication([])


class ModRepositoryHelpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_i18n("zh-CN")

    def test_help_dialog_explains_external_repository_boundary(self):
        dialog = ModRepositoryHelpDialog()
        try:
            labels = "\n".join(label.text() for label in dialog.findChildren(QLabel))
            body_scroll = dialog.findChild(
                QScrollArea, "KoiModRepositoryHelpScrollArea"
            )
            body = body_scroll.findChild(QLabel, "ToolDetailLabel")
            buttons = dialog.findChildren(QPushButton)

            self.assertEqual(dialog.windowTitle(), "Mod 仓库说明")
            self.assertIn("不是第二个 Mods 目录", labels)
            self.assertIn("Sideloader", labels)
            self.assertIsNotNone(body_scroll)
            self.assertIsNotNone(body)
            self.assertIn("只有游戏 Mods 目录中的 Mod", body.text())
            self.assertIn("D:\\Mod仓库", body.text())
            self.assertTrue(
                any(
                    button.text() == "知道了"
                    and bool(button.property("koiOutlinedButton"))
                    for button in buttons
                )
            )
        finally:
            dialog.close()

    def test_source_labels_distinguish_game_and_external_locations(self):
        expected = {
            "kk_mods": "KK Mods（游戏中）",
            "kks_mods": "KKS Mods（游戏中）",
            "mod_repository": "外部仓库",
            "mod_repository_2": "外部仓库 2",
        }
        for source_key, label in expected.items():
            with self.subTest(source_key=source_key):
                self.assertEqual(
                    _display_zipmod_source_label({"source_key": source_key}), label
                )

    def test_unknown_source_keeps_existing_display_label(self):
        self.assertEqual(
            _display_zipmod_source_label(
                {"source_key": "custom", "source_label": "Custom source"}
            ),
            "Custom source",
        )


if __name__ == "__main__":
    unittest.main()
