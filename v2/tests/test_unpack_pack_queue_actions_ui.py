import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QLineEdit, QVBoxLayout, QWidget

from ui.pages.pack_page import setup_pack_page
from ui.pages.unpack_page import setup_unpack_page


def _app():
    return QApplication.instance() or QApplication([])


class _QueueActionHarness:
    def __init__(self):
        self.tab_unpack = QWidget()
        self.tab_pack = QWidget()
        self.icons_dir = ""
        self.out_line = QLineEdit()
        self.out_pack_line = QLineEdit()

    def create_card(self, title, object_name):
        group = QGroupBox(title)
        group.setObjectName(object_name)
        layout = QVBoxLayout(group)
        return group, layout

    def add_form_label(self, layout, text):
        layout.addWidget(QLabel(text))

    def choose_image_key_file(self, *_args):
        pass

    def clear_image_key_file(self, *_args):
        pass

    def open_dir_from_line(self, *_args):
        pass

    def clear_unpack_queue(self):
        pass

    def clear_pack_queue(self):
        pass

    def start_unpacking(self):
        pass

    def cancel_unpacking(self):
        pass

    def start_packing(self):
        pass

    def log(self, *_args):
        pass


class QueueActionUiTests(unittest.TestCase):
    def setUp(self):
        _app()
        self.window = _QueueActionHarness()

    def test_unpack_queue_has_output_button_without_count_badge(self):
        setup_unpack_page(self.window)

        self.assertFalse(hasattr(self.window, "unpack_queue_count_label"))
        self.assertEqual(self.window.btn_open_unpack_output_dir.text(), "打开输出目录")
        self.assertEqual(self.window.btn_unpack_help.text(), "?")
        self.assertTrue(bool(self.window.btn_unpack_help.property("koiOutlinedButton")))
        self.assertTrue(self.window.cb_unpack_preserve_relative_paths.isChecked())
        self.assertEqual(
            self.window.cb_unpack_preserve_relative_paths.text(),
            "保留拖入文件夹的相对目录层级",
        )

    def test_pack_queue_has_output_button(self):
        setup_pack_page(self.window)

        self.assertEqual(self.window.btn_open_pack_output_dir.text(), "打开输出目录")
        self.assertEqual(self.window.btn_pack_help.text(), "?")
        self.assertTrue(bool(self.window.btn_pack_help.property("koiOutlinedButton")))


if __name__ == "__main__":
    unittest.main()
