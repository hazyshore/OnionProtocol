import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from ui.resource_browser_v2.browser.detail_loader import DetailLoadRequest, _load_detail_result


class ResourceBrowserDetailLoaderTests(unittest.TestCase):
    def test_load_detail_result_reads_preview_metadata_and_palette(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "card.png"
            image = QImage(QSize(48, 64), QImage.Format.Format_ARGB32)
            image.fill(QColor("#336699"))
            self.assertTrue(image.save(str(path)))

            result = _load_detail_result(DetailLoadRequest(
                token=7,
                path=str(path),
                width=24,
                height=32,
                background_color="#1f2029",
            ))

            self.assertEqual(result.token, 7)
            self.assertEqual(result.path, str(path))
            self.assertFalse(result.image.isNull())
            self.assertEqual(result.image.size(), QSize(24, 32))
            self.assertEqual(result.image_size, "48 x 64")
            self.assertGreater(result.file_size, 0)
            self.assertTrue(result.modified_text)
            self.assertTrue(result.palette_hex)


if __name__ == "__main__":
    unittest.main()
