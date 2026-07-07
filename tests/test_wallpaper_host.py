import unittest

from PySide6.QtWidgets import QApplication

from ui.wallpaper import AnimatedWallpaperHost


class WallpaperHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_clear_wallpaper_resets_state(self):
        host = AnimatedWallpaperHost()
        host.clear_wallpaper()
        self.assertFalse(host.has_wallpaper())
        self.assertFalse(host.isVisible())

    def test_motion_zoom_clamps_to_default_without_motion(self):
        host = AnimatedWallpaperHost()
        self.assertEqual(host._motion_zoom(None), 1.0)
        self.assertEqual(host._motion_zoom({"zoom_safe_area": 1.08}), 1.08)


if __name__ == "__main__":
    unittest.main()
