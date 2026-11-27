import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget

from ui.resource_browser_v2.browser.grid import ResourceBrowserGridMixin
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry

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
        self.cached_indexed_entries = []
        self.fetched_ranges = []

    def _current_card_source(self):
        raise AssertionError("coarse index layout must not materialize layout items")

    def _index_window_cached_indexed_entries(self, start, count):
        start = int(start)
        end = start + int(count)
        return [
            (index, entry)
            for index, entry in self.cached_indexed_entries
            if start <= int(index) < end
        ]

    def _index_window_indexed_entries(self, start, count):
        self.fetched_ranges.append((int(start), int(count)))
        start = int(start)
        count = int(count)
        return [
            (
                index,
                ResourceBrowserEntry(
                    path=f"D:/cards/card_{index:04d}.png",
                    title=f"card_{index:04d}.png",
                    subtitle="KK角色卡",
                    game="kk",
                    file_type="character",
                    item={"path_key": f"k{index}"},
                ),
            )
            for index in range(start, start + count)
        ]

    def _index_window_key_range(self, start, count):
        start = max(0, int(start))
        return [f"k{index}" for index in range(start, start + max(0, int(count)))]

    def _render_visible_grid(self, *, force=False, refresh=False):
        self.render_calls += 1

    def _schedule_index_grid_prefetch(self):
        self.prefetch_calls += 1


class CoarseIndexGridTests(unittest.TestCase):
    def test_stream_scan_disables_index_virtual_grid_even_with_old_window(self):
        harness = _CoarseGridHarness()
        harness._stream_scan_active = True

        self.assertFalse(harness._index_virtual_grid_enabled())

    def test_index_grid_key_lookup_tolerates_memory_row_shape(self):
        harness = _CoarseGridHarness()
        entry = ResourceBrowserEntry(
            path="D:/cards/card_0001.png",
            title="card_0001.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        harness._grid_rows = [([(entry, QSize(100, 140))], 0)]
        harness._index_grid_columns = 3

        self.assertEqual(harness._index_grid_keys_for_row(0), ["k0", "k1", "k2"])
        self.assertEqual(harness._index_grid_rows_range_indices(0, 1), (0, 0))
        self.assertIsNone(harness._index_grid_row_for_key("k1"))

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

    def test_scroll_active_uses_cached_entries_without_sync_fetch_by_default(self):
        harness = _CoarseGridHarness()
        harness._grid_rows = [
            ([(index, QSize(100, 140), f"k{index}", "character")], 0)
            for index in range(20)
        ]
        window = SimpleNamespace(start=0, end=20)

        entries = harness._index_grid_entries_for_render(
            rows=harness._grid_rows,
            window=window,
            row_height=100,
            scroll_y=520,
            viewport_height=240,
            scroll_active=True,
        )

        self.assertEqual(harness.fetched_ranges, [])
        self.assertEqual(entries, [])

    def test_scroll_active_sync_fetch_can_be_enabled_for_compatibility(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH")
        os.environ["ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH"] = "1"
        try:
            harness = _CoarseGridHarness()
            harness._grid_rows = [
                ([(index, QSize(100, 140), f"k{index}", "character")], 0)
                for index in range(20)
            ]
            window = SimpleNamespace(start=0, end=20)

            entries = harness._index_grid_entries_for_render(
                rows=harness._grid_rows,
                window=window,
                row_height=100,
                scroll_y=520,
                viewport_height=240,
                scroll_active=True,
            )

            self.assertEqual(harness.fetched_ranges, [(5, 4)])
            self.assertEqual([index for index, _entry in entries], [5, 6, 7, 8])
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH"] = old_value

    def test_scroll_active_keeps_cached_index_entries_when_viewport_is_ready(self):
        harness = _CoarseGridHarness()
        harness._grid_rows = [
            ([(index, QSize(100, 140), f"k{index}", "character")], 0)
            for index in range(20)
        ]
        harness.cached_indexed_entries = [
            (
                index,
                ResourceBrowserEntry(
                    path=f"D:/cards/card_{index:04d}.png",
                    title=f"card_{index:04d}.png",
                    subtitle="KK角色卡",
                    game="kk",
                    file_type="character",
                    item={},
                ),
            )
            for index in range(5, 9)
        ]
        window = SimpleNamespace(start=0, end=20)

        entries = harness._index_grid_entries_for_render(
            rows=harness._grid_rows,
            window=window,
            row_height=100,
            scroll_y=520,
            viewport_height=240,
            scroll_active=True,
        )

        self.assertEqual(harness.fetched_ranges, [])
        self.assertEqual([index for index, _entry in entries], [5, 6, 7, 8])

    def test_scroll_active_does_not_fetch_missing_buffer_when_viewport_is_cached(self):
        harness = _CoarseGridHarness()
        harness._grid_rows = [
            ([(index, QSize(100, 140), f"k{index}", "character")], 0)
            for index in range(20)
        ]
        harness.cached_indexed_entries = [
            (
                index,
                ResourceBrowserEntry(
                    path=f"D:/cards/card_{index:04d}.png",
                    title=f"card_{index:04d}.png",
                    subtitle="KK角色卡",
                    game="kk",
                    file_type="character",
                    item={},
                ),
            )
            for index in range(5, 9)
        ]
        window = SimpleNamespace(start=0, end=20)

        entries = harness._index_grid_entries_for_render(
            rows=harness._grid_rows,
            window=window,
            row_height=100,
            scroll_y=520,
            viewport_height=240,
            scroll_active=True,
        )

        self.assertEqual(harness.fetched_ranges, [])
        self.assertEqual([index for index, _entry in entries], [5, 6, 7, 8])

    def test_scroll_active_sync_fetch_can_still_be_disabled_explicitly(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH")
        os.environ["ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH"] = "0"
        try:
            harness = _CoarseGridHarness()
            harness._grid_rows = [
                ([(index, QSize(100, 140), f"k{index}", "character")], 0)
                for index in range(20)
            ]
            window = SimpleNamespace(start=0, end=20)

            entries = harness._index_grid_entries_for_render(
                rows=harness._grid_rows,
                window=window,
                row_height=100,
                scroll_y=520,
                viewport_height=240,
                scroll_active=True,
            )

            self.assertEqual(harness.fetched_ranges, [])
            self.assertEqual(entries, [])
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH"] = old_value


if __name__ == "__main__":
    unittest.main()
