import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ui.resource_browser_v2.browser.thumbnail_pipeline import (
    cached_thumb_pixmap,
    rebuild_thumbnail_queue,
    remember_thumb_pixmap,
)

_app = QApplication.instance() or QApplication([])


class _Card(QWidget):
    def __init__(self, key: str):
        super().__init__()
        self.key = key


class ThumbnailPipelineTests(unittest.TestCase):
    def test_cached_thumb_pixmap_removes_null_pixmap(self):
        cache = {"bad": QPixmap()}

        self.assertIsNone(cached_thumb_pixmap(cache, "bad"))
        self.assertNotIn("bad", cache)

    def test_remember_thumb_pixmap_prunes_old_entries(self):
        cache = {}
        for index in range(4):
            pix = QPixmap(2, 2)
            pix.fill()
            remember_thumb_pixmap(cache, f"k{index}", pix, limit=3, prune_count=1)

        self.assertLessEqual(len(cache), 3)
        self.assertNotIn("k0", cache)

    def test_rebuild_thumbnail_queue_keeps_live_and_dedupes_new_cards(self):
        existing = _Card("a")
        stale = _Card("stale")
        stale.setParent(None)
        new_a = _Card("a")
        new_b = _Card("b")

        queue, keys, added = rebuild_thumbnail_queue(
            [existing, stale],
            [new_a, new_b],
            live_cards=[existing, new_a, new_b],
            cache_key=lambda card: card.key,
            parent_alive=lambda card: card.parent() is not None or card is existing or card in {new_a, new_b},
        )

        self.assertEqual(list(queue), [existing, new_b])
        self.assertEqual(keys, {"a", "b"})
        self.assertEqual(added, 1)


if __name__ == "__main__":
    unittest.main()
