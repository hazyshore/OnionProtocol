import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.resource_browser_v2.browser.scroll import ResourceFloatingScrollArea

_app = QApplication.instance() or QApplication([])


class ResourceFloatingScrollAreaTests(unittest.TestCase):
    def test_range_sync_does_not_write_stale_overlay_value_back_to_source(self):
        area = ResourceFloatingScrollArea()
        source = area.verticalScrollBar()
        overlay = area._floating_scrollbar
        source.setRange(0, 200)
        source.setValue(80)

        area._syncing_floating_scrollbar = True
        try:
            overlay.setRange(0, 200)
            overlay.setValue(150)
        finally:
            area._syncing_floating_scrollbar = False
        self.assertEqual(source.value(), 80)

        area._sync_floating_scrollbar_range(0, 100)

        self.assertEqual(source.value(), 80)
        self.assertEqual(overlay.value(), 80)


if __name__ == "__main__":
    unittest.main()
