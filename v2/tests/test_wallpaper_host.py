import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtGui import QColor, QPixmap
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

    def test_first_wallpaper_load_shows_current_layer(self):
        host = AnimatedWallpaperHost()
        host.resize(80, 48)
        with TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "wallpaper.png"
            pixmap = QPixmap(4, 4)
            pixmap.fill(QColor("#6e5a8b"))
            self.assertTrue(pixmap.save(str(image_path)))

            self.assertTrue(host.set_wallpaper(str(image_path), overlay_opacity=0.3))

        self.assertTrue(host.has_wallpaper())
        self.assertTrue(host.isVisible())
        self.assertTrue(host._current.isVisible())
        self.assertFalse(host._next.isVisible())


if __name__ == "__main__":
    unittest.main()
