import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget

from ui.resource_browser_grid import ResourceBrowserGridMixin

_app = QApplication.instance() or QApplication([])


class _CoarseGridHarness(ResourceBrowserGridMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.scroll = QScrollArea(self)
        self.grid_host = QWidget()
        self.scroll.setWidget(self.grid_host)
        self.grid = QVBoxLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self._index_mode = True
        self._resource_index_window = object()
        self._index_current_query = {"file_type": "character"}
        self._index_total_count = 101
        self._index_precise_layout_limit = 100
        self._grid_available_width = 900
        self._grid_spacing = 12
        self._grid_row_gap = 18
        self._grid_row_by_key = {}
        self._grid_rows = []
        self.thumb_width = 144
        self.cards = []
        self.render_calls = 0
        self.prefetch_calls = 0

    def _current_card_source(self):
        raise AssertionError("coarse index layout must not materialize layout items")

    def _render_visible_grid(self, *, force=False, refresh=False):
        self.render_calls += 1

    def _schedule_index_grid_prefetch(self):
        self.prefetch_calls += 1


class CoarseIndexGridTests(unittest.TestCase):
    def test_large_index_grid_uses_offset_only_rows(self):
        harness = _CoarseGridHarness()

        harness._rebuild_index_virtual_grid()

        self.assertEqual(harness._index_grid_layout_mode, "coarse")
        self.assertGreater(harness._index_grid_columns, 1)
        self.assertEqual(len(harness._grid_rows), (101 + harness._index_grid_columns - 1) // harness._index_grid_columns)
        first_row = harness._grid_rows[0][0]
        self.assertEqual([cell[0] for cell in first_row], list(range(len(first_row))))
        self.assertEqual([cell[2] for cell in first_row], [""] * len(first_row))
        self.assertEqual(harness._index_grid_rows_range_indices(0, 2)[0], 0)
        self.assertGreater(harness._index_grid_rows_range_indices(0, 2)[1], len(first_row))
        self.assertEqual(harness.render_calls, 1)
        self.assertEqual(harness.prefetch_calls, 1)


if __name__ == "__main__":
    unittest.main()
