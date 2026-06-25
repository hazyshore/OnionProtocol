import unittest

from PySide6.QtGui import QColor

from ui.resource_browser_v2.browser.tag_detail import ResourceBrowserTagDetailMixin


class _TagChipProbe(ResourceBrowserTagDetailMixin):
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


if __name__ == "__main__":
    unittest.main()
