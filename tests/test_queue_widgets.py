import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea, QScrollBar, QWidget

from ui.dialogs import ThemedMessageBox, ThemedProgressDialog
from ui.floating_scrollbars import OVERLAY_SCROLLBAR_OBJECT_NAME, RoundedOverlayScrollBar
from ui.queue_widgets import DropListWidget
from ui.scrollbar_fade import install_scrollbar_fade_for_widgets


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

    def test_direct_file_drop_can_bypass_folder_scan_filter(self):
        _app()
        widget = DropListWidget(is_dir_only=False)
        widget.set_folder_drop_scan(
            True,
            recursive=True,
            file_filter=lambda path: str(path).lower().endswith(".png"),
            filter_direct_files=False,
        )

        with tempfile.TemporaryDirectory() as raw_tmp:
            archive = Path(raw_tmp) / "payload.tar.gz"
            archive.write_bytes(b"archive")

            self.assertTrue(widget.should_accept_dropped_file(str(archive)))

    def test_direct_file_drop_filter_stays_enabled_by_default(self):
        _app()
        widget = DropListWidget(is_dir_only=False)
        widget.set_folder_drop_scan(
            True,
            recursive=True,
            file_filter=lambda path: str(path).lower().endswith(".png"),
        )

        with tempfile.TemporaryDirectory() as raw_tmp:
            archive = Path(raw_tmp) / "payload.tar.gz"
            archive.write_bytes(b"archive")

            self.assertFalse(widget.should_accept_dropped_file(str(archive)))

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

        self.assertEqual(dialog.title_bar.close_button.minimumWidth(), 18)
        self.assertEqual(dialog.title_bar.close_button.maximumWidth(), 18)
        self.assertEqual(dialog.title_bar.close_button.minimumHeight(), 18)
        self.assertEqual(dialog.title_bar.close_button.maximumHeight(), 18)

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

    def test_scrollbar_fade_installs_themeable_overlay_scrollbars(self):
        _app()
        area = QScrollArea()
        area.setWidget(QWidget())

        install_scrollbar_fade_for_widgets(area)

        overlays = area.findChildren(QScrollBar, OVERLAY_SCROLLBAR_OBJECT_NAME)
        self.assertEqual(len(overlays), 2)
        self.assertTrue(bool(area.property("_onion_overlay_scrollbars_installed")))
        self.assertTrue(all(isinstance(bar, RoundedOverlayScrollBar) for bar in overlays))
        self.assertTrue(all(bar.styleSheet() == "" for bar in overlays))
        self.assertFalse(bool(area.verticalScrollBar().property("_onion_scrollbar_fade_installed")))

    def test_rounded_overlay_scrollbar_paints_transparent_corners(self):
        _app()
        bar = RoundedOverlayScrollBar(Qt.Orientation.Vertical)
        bar.resize(8, 120)
        bar.setRange(0, 100)
        bar.setPageStep(25)
        bar.setValue(30)
        bar.setHandleColor(QColor("#405060"))
        bar.setHandleRadius(4)
        bar.show()
        QApplication.processEvents()

        image = QImage(bar.size(), QImage.Format.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        bar.render(image)
        painted = [
            (x, y)
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 0
        ]
        self.assertTrue(painted)
        xs = [point[0] for point in painted]
        ys = [point[1] for point in painted]
        top = min(ys)
        bottom = max(ys)
        left = min(xs)
        right = max(xs)

        self.assertEqual(image.pixelColor(left, top).alpha(), 0)
        self.assertEqual(image.pixelColor(right, top).alpha(), 0)
        self.assertEqual(image.pixelColor(left, bottom).alpha(), 0)
        self.assertEqual(image.pixelColor(right, bottom).alpha(), 0)
        self.assertGreater(image.pixelColor(bar.width() // 2, top).alpha(), 0)
        self.assertGreater(image.pixelColor(bar.width() // 2, bottom).alpha(), 0)

    def test_rounded_overlay_scrollbar_applies_theme_tokens_directly(self):
        _app()
        bar = RoundedOverlayScrollBar(Qt.Orientation.Vertical)

        bar.apply_theme_tokens("#b9cfee", "#5796df", 8)

        self.assertEqual(bar.getHandleColor().name(), "#b9cfee")
        self.assertEqual(bar.getHandleHoverColor().name(), "#5796df")
        self.assertEqual(bar.getHandleRadius(), 8)


if __name__ == "__main__":
    unittest.main()
