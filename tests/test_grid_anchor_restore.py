import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget

from ui.resource_browser_grid import ResourceBrowserGridMixin
from ui.resource_browser_virtual_grid import GridScrollAnchor

_app = QApplication.instance() or QApplication([])


class _Harness(ResourceBrowserGridMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.scroll = QScrollArea(self)
        self.grid_host = QWidget()
        self.scroll.setWidget(self.grid_host)
        self.grid = QVBoxLayout(self.grid_host)
        self._grid_row_height = 200
        self._grid_row_by_key = {}
        self.restored = []

    def _index_virtual_grid_enabled(self):
        return False

    def _restore_grid_scroll_value(self, value):
        self.restored.append(int(value))


class AnchorRestorePriorityTests(unittest.TestCase):
    def setUp(self):
        self.h = _Harness()
        self.h.scroll.verticalScrollBar().setRange(0, 5000)

    def test_scroll_value_primary_when_within_maximum(self):
        # viewport height preserved exactly — independent of key row shifts
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="k", row_index=10, offset_px=25, scroll_value=2025))
        self.assertEqual(self.h.restored, [2025])

    def test_falls_back_to_key_when_content_shrank(self):
        self.h.scroll.verticalScrollBar().setRange(0, 1000)
        self.h._grid_row_by_key = {"k": 3}
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="k", row_index=3, offset_px=25, scroll_value=2025))
        # 3*200 + 25 = 625, within new maximum
        self.assertEqual(self.h.restored, [625])

    def test_clamps_to_maximum_when_key_gone(self):
        self.h.scroll.verticalScrollBar().setRange(0, 1000)
        self.h._grid_row_by_key = {}
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="gone", row_index=10, offset_px=25, scroll_value=2025))
        self.assertTrue(self.h.restored and self.h.restored[0] <= 1000)

    def test_none_anchor_is_noop(self):
        self.h._restore_grid_scroll_anchor(None)
        self.assertEqual(self.h.restored, [])


class NestingSafeUpdatesTests(unittest.TestCase):
    def test_inner_enable_does_not_paint_while_outer_holds(self):
        h = _Harness()
        h._set_grid_updates_enabled(False)   # outer disable
        h._set_grid_updates_enabled(False)   # inner disable (e.g. nested _rebuild_grid)
        self.assertFalse(h.grid_host.updatesEnabled())
        h._set_grid_updates_enabled(True)    # inner re-enable -> must stay disabled
        self.assertFalse(h.grid_host.updatesEnabled())
        h._set_grid_updates_enabled(True)    # outer re-enable -> now paints
        self.assertTrue(h.grid_host.updatesEnabled())


class ScrollStabilizeTests(unittest.TestCase):
    def setUp(self):
        self.h = _Harness()
        self.h.scroll.verticalScrollBar().setRange(0, 5000)

    def test_stale_stabilize_does_not_pull_back_after_new_scroll(self):
        self.h._grid_scroll_generation = 2
        self.h.scroll.verticalScrollBar().setValue(1080)

        self.h._stabilize_grid_scroll_value(1000, generation=1)

        self.assertEqual(self.h.restored, [])

    def test_current_generation_repairs_layout_clamp_only_upward(self):
        self.h._grid_scroll_generation = 3
        self.h.scroll.verticalScrollBar().setValue(960)

        self.h._stabilize_grid_scroll_value(1000, generation=3)

        self.assertEqual(self.h.restored, [1000])

    def test_current_generation_does_not_pull_later_value_back(self):
        self.h._grid_scroll_generation = 4
        self.h.scroll.verticalScrollBar().setValue(1080)

        self.h._stabilize_grid_scroll_value(1000, generation=4)

        self.assertEqual(self.h.restored, [])


if __name__ == "__main__":
    unittest.main()
