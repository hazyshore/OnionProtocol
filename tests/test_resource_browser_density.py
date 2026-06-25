import unittest

from ui.resource_browser_v2.browser.density import (
    DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE,
    index_grid_landscape_thumb_size,
    index_grid_thumb_metrics,
    resource_browser_thumb_density_for_value,
    resource_browser_thumb_slider_range,
)


class ResourceBrowserDensityTests(unittest.TestCase):
    def test_default_density_targets_five_columns(self):
        density = resource_browser_thumb_density_for_value(DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE)

        self.assertEqual(density.target_columns, 5)

    def test_slider_moves_from_dense_to_large(self):
        slider_min, slider_max = resource_browser_thumb_slider_range()
        dense = resource_browser_thumb_density_for_value(slider_min)
        large = resource_browser_thumb_density_for_value(slider_max)

        self.assertGreater(dense.target_columns, large.target_columns)
        self.assertLess(dense.fallback_thumb_width, large.fallback_thumb_width)

    def test_index_grid_uses_target_columns_when_width_allows(self):
        columns, thumb_width, thumb_height = index_grid_thumb_metrics(
            available_width=900,
            target_columns=5,
            spacing=12,
            chrome_width=4,
        )

        self.assertEqual(columns, 5)
        self.assertGreaterEqual(thumb_width, 96)
        self.assertGreater(thumb_height, thumb_width)

    def test_index_grid_reduces_columns_on_narrow_width(self):
        columns, thumb_width, _thumb_height = index_grid_thumb_metrics(
            available_width=500,
            target_columns=5,
            spacing=12,
            chrome_width=4,
        )

        self.assertEqual(columns, 4)
        self.assertGreaterEqual(thumb_width, 96)

    def test_landscape_thumb_uses_wide_ratio(self):
        width, height = index_grid_landscape_thumb_size(192, 16 / 9)

        self.assertEqual(width, 192)
        self.assertEqual(height, 108)


if __name__ == "__main__":
    unittest.main()
