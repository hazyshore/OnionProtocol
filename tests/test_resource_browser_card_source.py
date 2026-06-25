import unittest

from ui.resource_browser_v2.browser.card_source import MemoryCardSource
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


def _entry(path: str, *, file_type: str = "character", width: int = 100, height: int = 142):
    return ResourceBrowserEntry(
        path=path,
        title=path.rsplit("/", 1)[-1],
        subtitle=file_type,
        game="kk",
        file_type=file_type,
        item={},
        image_width=width,
        image_height=height,
    )


class MemoryCardSourceTests(unittest.TestCase):
    def test_layout_items_keep_entry_refs_and_dimensions(self):
        entry = _entry("D:/cards/a.png", file_type="scene", width=320, height=180)

        items = MemoryCardSource([entry]).layout_items()

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].key, "d:/cards/a.png")
        self.assertEqual(items[0].file_type, "scene")
        self.assertEqual(items[0].width, 320)
        self.assertEqual(items[0].height, 180)
        self.assertIs(items[0].ref, entry)

    def test_pending_filter_removes_items(self):
        entries = [_entry("D:/cards/a.png"), _entry("D:/cards/b.png")]

        items = MemoryCardSource(entries, pending_filter=lambda path: path.endswith("b.png")).layout_items()

        self.assertEqual([item.key for item in items], ["d:/cards/a.png"])


if __name__ == "__main__":
    unittest.main()
