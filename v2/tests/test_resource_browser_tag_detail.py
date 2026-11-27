import unittest
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor

from ui.resource_browser_v2.browser.tag_detail import ResourceBrowserTagDetailMixin
from ui.resource_browser_v2.browser.tag_manager import ResourceBrowserTagManagerMixin

_app = QApplication.instance() or QApplication([])


class _TagChipProbe(ResourceBrowserTagDetailMixin):
    def __init__(self, background: str):
        self.background = background

    def _preview_background_color(self):
        return self.background


class _TagManagerProbe(ResourceBrowserTagManagerMixin, ResourceBrowserTagDetailMixin):
    def __init__(self, background: str):
        self.background = background

    def _preview_background_color(self):
        return self.background


class ResourceBrowserTagDetailTests(unittest.TestCase):
    def test_tag_chip_text_uses_dark_tag_tint_on_light_background(self):
        probe = _TagChipProbe("#f3f7ff")

        red, green, blue, alpha = probe._tag_chip_text_color("服装卡")

        self.assertLess(QColor(red, green, blue).lightnessF(), 0.38)
        self.assertGreaterEqual(alpha, 220)

    def test_tag_chip_text_stays_light_on_dark_background(self):
        probe = _TagChipProbe("#111827")

        red, green, blue, alpha = probe._tag_chip_text_color("服装卡")

        self.assertGreater(QColor(red, green, blue).lightnessF(), 0.70)
        self.assertGreaterEqual(alpha, 210)

    def test_tag_chip_stylesheet_no_longer_uses_fixed_white_text(self):
        probe = _TagChipProbe("#f3f7ff")

        stylesheet = probe._tag_chip_stylesheet("服装卡")

        self.assertNotIn("rgba(242, 245, 247, 176)", stylesheet)

    def test_manual_and_automatic_tag_chips_keep_same_height(self):
        probe = _TagChipProbe("#f3f7ff")

        manual = probe._make_detail_tag_chip("动漫", automatic=False)
        automatic = probe._make_detail_tag_chip("角色卡", automatic=True)

        self.assertEqual(manual.minimumHeight(), 26)
        self.assertEqual(manual.maximumHeight(), 26)
        self.assertEqual(automatic.minimumHeight(), 26)
        self.assertEqual(automatic.maximumHeight(), 26)
        manual_layout_height = manual.sizeHint().expandedTo(manual.minimumSize()).height()
        automatic_layout_height = automatic.sizeHint().expandedTo(automatic.minimumSize()).height()
        self.assertEqual(manual_layout_height, 26)
        self.assertEqual(automatic_layout_height, 26)

    def test_recommended_detail_tags_prioritize_recent_manual_tags(self):
        probe = _TagChipProbe("#f3f7ff")
        probe._detail_recent_manual_tags = ["动漫"]

        recommended = probe._recommended_detail_tags(
            ["服装", "动漫", "收藏"],
            {"服装": 20, "动漫": 1, "收藏": 5},
            selected_set={"收藏"},
        )

        self.assertEqual(recommended, ["动漫", "服装"])

    def test_tag_manager_chip_uses_computed_detail_text_color(self):
        probe = _TagManagerProbe("#f3f7ff")
        red, green, blue, alpha = probe._tag_chip_text_color("动漫")

        stylesheet = probe._tag_manager_chip_stylesheet("动漫")

        self.assertIn(f"rgba({red}, {green}, {blue}, {alpha})", stylesheet)
        self.assertNotIn("rgba(242, 245, 247, 196)", stylesheet)
        self.assertNotIn("color: #f8f8f2", stylesheet)


if __name__ == "__main__":
    unittest.main()
