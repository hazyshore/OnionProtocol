import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox

from ui.dialogs import ThemedMessageBox, ThemedProgressDialog
from ui.queue_widgets import DropListWidget


def _app():
    return QApplication.instance() or QApplication([])


class DropListWidgetTests(unittest.TestCase):
    def test_bulk_add_emits_queue_changed_once(self):
        _app()
        widget = DropListWidget()
        widget.set_fast_plain_queue_items()
        emissions = []
        widget.queueChanged.connect(lambda: emissions.append(True))

        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            paths = []
            for index in range(5):
                path = tmp / f"card_{index}.png"
                path.write_bytes(b"png")
                paths.append(str(path))

            added = widget.add_queue_paths(paths)

        self.assertEqual(added, 5)
        self.assertEqual(widget.real_count(), 5)
        self.assertEqual(len(emissions), 1)
        self.assertIsNone(widget.itemWidget(widget.item(0)))

    def test_themed_progress_dialog_hides_titlebar_icon(self):
        _app()
        dialog = ThemedProgressDialog("working", "取消", 0, 10)
        dialog.setWindowTitle("卡片Mod检查队列")

        self.assertEqual(dialog.windowTitle(), "卡片Mod检查队列")
        self.assertFalse(dialog.title_bar.icon_label.isVisible())
        self.assertEqual(dialog.title_bar.title_label.text(), "卡片Mod检查队列")

    def test_themed_message_box_hides_titlebar_icon_even_after_window_icon_set(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Information, title="提示", text="hello")
        pixmap = QPixmap(16, 16)
        pixmap.fill()

        dialog.setWindowIcon(QIcon(pixmap))

        self.assertFalse(dialog.title_bar.icon_label.isVisible())
        self.assertTrue(dialog.title_bar.icon_label.pixmap().isNull())
        self.assertEqual(dialog.title_bar.title_label.text(), "提示")

    def test_themed_dialog_top_level_is_transparent_for_rounded_shell(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Information, title="提示", text="hello")

        self.assertTrue(bool(dialog.property("themedDialog")))
        self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertTrue(dialog.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground))

    def test_themed_dialog_close_button_stays_square(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Information, title="提示", text="hello")

        self.assertEqual(dialog.title_bar.close_button.minimumWidth(), 34)
        self.assertEqual(dialog.title_bar.close_button.maximumWidth(), 34)
        self.assertEqual(dialog.title_bar.close_button.minimumHeight(), 34)
        self.assertEqual(dialog.title_bar.close_button.maximumHeight(), 34)

    def test_themed_message_icon_uses_larger_aligned_box(self):
        _app()
        dialog = ThemedMessageBox(icon=QMessageBox.Icon.Warning, title="提示", text="hello")
        icon = dialog.findChild(type(dialog.title_bar.title_label), "ThemedMessageIcon")

        self.assertIsNotNone(icon)
        self.assertEqual(icon.minimumWidth(), 34)
        self.assertEqual(icon.maximumWidth(), 34)
        self.assertEqual(icon.minimumHeight(), 30)
        self.assertEqual(icon.maximumHeight(), 30)

    def test_themed_progress_dialog_label_is_single_line_with_full_tooltip(self):
        _app()
        dialog = ThemedProgressDialog("", "取消", 0, 10)
        text = "正在检查：1/5000\nD:/very/long/path/card_name_that_should_be_elided.png"

        dialog.setLabelText(text)

        self.assertFalse(dialog.label.wordWrap())
        self.assertNotIn("\n", dialog.label.text())
        self.assertEqual(dialog.labelText(), text)
        self.assertEqual(dialog.label.toolTip(), text)


if __name__ == "__main__":
    unittest.main()
