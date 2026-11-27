import unittest

from PySide6.QtCore import QSize

from ui.resource_browser_v2.browser.grid_layout import (
    CardGridLayoutEngine,
    CardLayoutItem,
    aspect_from_dims,
    build_uniform_index_rows,
    row_plans_to_legacy_index,
)


class CardGridLayoutEngineTests(unittest.TestCase):
    def test_scene_without_dimensions_uses_landscape_aspect(self):
        self.assertAlmostEqual(aspect_from_dims(0, 0, "scene"), 16 / 9)

    def test_character_without_dimensions_uses_portrait_aspect(self):
        self.assertAlmostEqual(aspect_from_dims(0, 0, "character"), 1 / 1.42)

    def test_builds_stable_cell_sizes(self):
        engine = CardGridLayoutEngine(
            available_width=800,
            target_height=144,
            spacing=12,
            chrome_width=4,
        )

        rows = engine.build_justified_rows([
            CardLayoutItem(index=3, key="scene", file_type="scene", width=320, height=180, ref=3),
            CardLayoutItem(index=4, key="char", file_type="character", width=100, height=142, ref=4),
        ])

        self.assertEqual(len(rows), 1)
        sizes = {cell.key: cell.thumb_size for cell in rows[0].cells}
        self.assertIsInstance(sizes["scene"], QSize)
        self.assertGreater(sizes["scene"].width(), sizes["char"].width())
        self.assertEqual(sizes["scene"].height(), 144)
        self.assertEqual(sizes["char"].height(), 144)

    def test_legacy_index_conversion_keeps_offsets_and_keys(self):
        engine = CardGridLayoutEngine(
            available_width=800,
            target_height=144,
            spacing=12,
            chrome_width=4,
        )

        legacy = row_plans_to_legacy_index(engine.build_justified_rows([
            CardLayoutItem(index=9, key="k", file_type="scene", width=320, height=180, ref=9),
        ]))

        self.assertEqual(legacy[0][0][0][0], 9)
        self.assertEqual(legacy[0][0][0][2], "k")

    def test_uniform_index_rows_keep_offset_order_without_keys(self):
        rows = build_uniform_index_rows(
            total=8,
            columns=3,
            thumb_size=QSize(100, 144),
            spacing=12,
            available_width=360,
            chrome_width=4,
            file_type="character",
        )

        self.assertEqual(len(rows), 3)
        self.assertEqual([cell.index for cell in rows[0].cells], [0, 1, 2])
        self.assertEqual([cell.index for cell in rows[1].cells], [3, 4, 5])
        self.assertEqual([cell.index for cell in rows[2].cells], [6, 7])
        self.assertEqual([cell.key for cell in rows[0].cells], ["", "", ""])
        self.assertEqual(rows[0].cells[0].thumb_size, QSize(100, 144))


if __name__ == "__main__":
    unittest.main()
