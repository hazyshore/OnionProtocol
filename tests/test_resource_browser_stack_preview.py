import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.resource_browser_v2.browser.cards import ResourceStackPreviewLabel

_app = QApplication.instance() or QApplication([])


class ResourceStackPreviewTests(unittest.TestCase):
    def test_scene_stack_target_uses_compact_landscape_ratio(self):
        preview = ResourceStackPreviewLabel()
        preview.resize(216, 302)

        size = preview._stack_target_size("scene")

        self.assertLessEqual(size.width(), int(216 * 0.56))
        self.assertAlmostEqual(size.width() / size.height(), 16 / 9, delta=0.04)

    def test_character_stack_target_uses_portrait_card_ratio(self):
        preview = ResourceStackPreviewLabel()
        preview.resize(216, 302)

        size = preview._stack_target_size("character")

        self.assertLess(size.width(), size.height())
        self.assertAlmostEqual(size.width() / size.height(), 1 / 1.42, delta=0.03)

    def test_coordinate_stack_target_matches_character_shape(self):
        preview = ResourceStackPreviewLabel()
        preview.resize(216, 302)

        coordinate = preview._stack_target_size("coordinate")
        character = preview._stack_target_size("character")

        self.assertEqual(coordinate, character)


if __name__ == "__main__":
    unittest.main()
