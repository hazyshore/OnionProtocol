import unittest

from PySide6.QtCore import QSize

from ui.resource_browser_v2.browser.grid import ResourceBrowserGridMixin
from ui.resource_browser_v2.browser.widgets import ResourceCard


class _StubGrid:
    """Minimal host exposing only what the pure packing helpers read."""

    def __init__(self, *, thumb_width=144, available_width=1000, spacing=8):
        self.thumb_width = thumb_width
        self._grid_available_width = available_width
        self._grid_spacing = spacing

    # bind the pure mixin methods we exercise
    _aspect_from_dims = ResourceBrowserGridMixin._aspect_from_dims
    _thumb_width_from_aspect = ResourceBrowserGridMixin._thumb_width_from_aspect
    _pack_justified_rows = ResourceBrowserGridMixin._pack_justified_rows


class AspectFromDimsTests(unittest.TestCase):
    def test_real_dimensions_drive_aspect(self):
        self.assertAlmostEqual(_StubGrid._aspect_from_dims(320, 160, ""), 2.0)

    def test_aspect_is_clamped(self):
        # extreme ratios clamp into the layout-safe band
        self.assertEqual(_StubGrid._aspect_from_dims(10000, 1, ""), 4.8)
        self.assertEqual(_StubGrid._aspect_from_dims(1, 10000, ""), 0.18)

    def test_scene_default_is_landscape_when_dims_missing(self):
        self.assertAlmostEqual(_StubGrid._aspect_from_dims(0, 0, "scene"), 16 / 9)

    def test_non_scene_default_is_portrait_when_dims_missing(self):
        self.assertAlmostEqual(_StubGrid._aspect_from_dims(0, 0, "character"), 1 / 1.42)


class PackJustifiedRowsTests(unittest.TestCase):
    def _items(self, specs):
        # specs: list of (aspect, key)
        return [(aspect, key, key, "") for aspect, key in specs]

    def test_empty_returns_empty(self):
        grid = _StubGrid()
        self.assertEqual(grid._pack_justified_rows([]), [])

    def test_uniform_row_height(self):
        grid = _StubGrid(thumb_width=144, available_width=1000)
        rows = grid._pack_justified_rows(
            self._items([(1.0, "a"), (1.0, "b"), (1.0, "c")]),
        )
        for row, _spacing in rows:
            for _ref, size, _key, _ft in row:
                self.assertIsInstance(size, QSize)
                self.assertEqual(size.height(), 144)

    def test_wide_card_gets_more_width_than_narrow(self):
        grid = _StubGrid(thumb_width=144, available_width=4000)
        rows = grid._pack_justified_rows(self._items([(2.0, "wide"), (0.5, "narrow")]))
        widths = {key: size.width() for row, _s in rows for _ref, size, key, _ft in row}
        self.assertGreater(widths["wide"], widths["narrow"])

    def test_row_breaks_when_width_exceeded(self):
        # narrow available width forces multiple rows
        grid = _StubGrid(thumb_width=144, available_width=320, spacing=8)
        rows = grid._pack_justified_rows(
            self._items([(1.0, "a"), (1.0, "b"), (1.0, "c"), (1.0, "d")]),
        )
        self.assertGreater(len(rows), 1)

    def test_non_final_rows_are_justified(self):
        # spacing on a justified (non-final) multi-item row expands beyond base
        grid = _StubGrid(thumb_width=144, available_width=600, spacing=8)
        rows = grid._pack_justified_rows(
            self._items([(1.0, f"k{i}") for i in range(12)]),
        )
        self.assertGreaterEqual(len(rows), 2)
        first_row, first_spacing = rows[0]
        if len(first_row) > 1:
            self.assertGreaterEqual(first_spacing, grid._grid_spacing)

    def test_ref_is_carried_through(self):
        grid = _StubGrid()
        items = [(1.0, "key1", 7, "scene"), (1.0, "key2", 9, "character")]
        rows = grid._pack_justified_rows(items)
        refs = [(ref, key, ft) for row, _s in rows for ref, _size, key, ft in row]
        self.assertIn((7, "key1", "scene"), refs)
        self.assertIn((9, "key2", "character"), refs)


if __name__ == "__main__":
    unittest.main()
