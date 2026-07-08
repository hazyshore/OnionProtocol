import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QVBoxLayout, QWidget

from ui.pages.pack_page import combo_actual_text, setup_pack_page


def _app():
    return QApplication.instance() or QApplication([])


class _PackPageHarness:
    def __init__(self):
        self.tab_pack = QWidget()
        self.icons_dir = ""

    def create_card(self, title, object_name):
        group = QGroupBox(title)
        group.setObjectName(object_name)
        layout = QVBoxLayout(group)
        return group, layout

    def add_form_label(self, layout, text):
        layout.addWidget(QLabel(text))

    def choose_dir(self, *_args):
        pass

    def open_dir_from_line(self, *_args):
        pass

    def clear_pack_queue(self):
        pass

    def start_packing(self):
        pass


class PackLevelPresetUiTests(unittest.TestCase):
    def setUp(self):
        _app()
        self.window = _PackPageHarness()
        setup_pack_page(self.window)

    def test_changing_level_applies_preset_options(self):
        self.window.pack_level.setCurrentText("9 - 极限压缩")

        self.assertEqual(self.window.pack_dict_size.currentText(), "256 MB")
        self.assertEqual(self.window.pack_word_size.currentText(), "64")
        self.assertEqual(self.window.pack_solid_block.currentText(), "16 GB")
        self.assertEqual(self.window.pack_thread_count.currentText(), "16")

    def test_reselecting_current_level_reapplies_preset_options(self):
        self.window.pack_dict_size.setCurrentText("3840 MB")
        self.window.pack_word_size.setCurrentText("273")
        self.window.pack_solid_block.setCurrentText("固实")
        self.window.pack_thread_count.setCurrentText("40")

        self.window.pack_level.activated.emit(self.window.pack_level.currentIndex())

        self.assertEqual(self.window.pack_dict_size.currentText(), "32 MB")
        self.assertEqual(self.window.pack_word_size.currentText(), "32")
        self.assertEqual(self.window.pack_solid_block.currentText(), "8 GB")
        self.assertEqual(self.window.pack_thread_count.currentText(), "20")

    def test_thread_options_follow_selected_method(self):
        self.window.pack_method.setCurrentText("PPMd")

        self.assertEqual(self.window.pack_thread_count.count(), 1)
        self.assertEqual(self.window.pack_thread_count.itemText(0), "1")
        self.assertEqual(self.window.pack_thread_count.currentText(), "1")

        self.window.pack_method.setCurrentText("LZMA")

        self.assertEqual(
            [self.window.pack_thread_count.itemText(index) for index in range(self.window.pack_thread_count.count())],
            ["1", "2"],
        )

        self.window.pack_method.setCurrentText("BZip2")

        expected_max = str(min(max(1, (os.cpu_count() or 1) * 2), 64))
        self.assertEqual(self.window.pack_thread_count.itemText(self.window.pack_thread_count.count() - 1), expected_max)

    def test_non_lzma_methods_hide_lzma_only_options(self):
        self.window.pack_method.setCurrentText("BZip2")

        self.assertEqual(self.window.pack_dict_size.currentText(), "-")
        self.assertEqual(self.window.pack_word_size.currentText(), "-")
        self.assertFalse(self.window.pack_dict_size.isEnabled())
        self.assertFalse(self.window.pack_word_size.isEnabled())
        self.assertTrue(self.window.pack_method.isEnabled())
        self.assertTrue(self.window.pack_solid_block.isEnabled())
        self.assertEqual(combo_actual_text(self.window.pack_dict_size), "32 MB")
        self.assertEqual(combo_actual_text(self.window.pack_word_size), "32")

        self.window.pack_method.setCurrentText("LZMA2")

        self.assertEqual(self.window.pack_dict_size.currentText(), "32 MB")
        self.assertEqual(self.window.pack_word_size.currentText(), "32")
        self.assertTrue(self.window.pack_dict_size.isEnabled())
        self.assertTrue(self.window.pack_word_size.isEnabled())

    def test_store_level_disables_all_compression_detail_options(self):
        self.window.pack_level.setCurrentText("0 - 仅存储")

        for combo in (
            self.window.pack_method,
            self.window.pack_dict_size,
            self.window.pack_word_size,
            self.window.pack_solid_block,
        ):
            self.assertEqual(combo.currentText(), "-")
            self.assertFalse(combo.isEnabled())

    def test_plain_copy_option_is_checkable_before_encryption_mode_is_selected(self):
        self.assertFalse(self.window.cb_onion_encrypt.isChecked())
        self.assertTrue(self.window.cb_pack_export_plain_copy.isEnabled())

        self.window.cb_onion_encrypt.setChecked(True)
        self.assertTrue(self.window.cb_pack_export_plain_copy.isEnabled())

        self.window.cb_onion_encrypt.setChecked(False)
        self.assertTrue(self.window.cb_pack_export_plain_copy.isEnabled())

    def test_remove_used_media_option_is_available(self):
        self.assertFalse(self.window.cb_pack_remove_used_media.isChecked())

        self.window.cb_pack_remove_used_media.setChecked(True)

        self.assertTrue(self.window.cb_pack_remove_used_media.isChecked())


if __name__ == "__main__":
    unittest.main()
