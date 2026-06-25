import unittest

from ui.resource_browser_v2.browser.index import ResourceBrowserIndexMixin


class _HintHarness(ResourceBrowserIndexMixin):
    def __init__(self, filter_data=("category", "character")):
        self._filter_data = filter_data
        self._category_counts = {"all": 44, "character": 39}
        self._index_category_counts_dirty = False

    def _current_filter_data(self):
        return self._filter_data


class ResourceBrowserIndexCountHintTests(unittest.TestCase):
    def test_category_filter_can_reuse_sidebar_count(self):
        harness = _HintHarness(("category", "character"))

        hint = harness._index_count_hint_for_current_filter({"file_type": "character", "search": ""})

        self.assertEqual(hint, 39)

    def test_search_does_not_reuse_unfiltered_sidebar_count(self):
        harness = _HintHarness(("category", "character"))

        hint = harness._index_count_hint_for_current_filter({"file_type": "character", "search": "abc"})

        self.assertIsNone(hint)

    def test_non_category_filter_does_not_use_category_count(self):
        harness = _HintHarness(("tag", "收藏"))

        hint = harness._index_count_hint_for_current_filter({"tag": "收藏", "search": ""})

        self.assertIsNone(hint)

    def test_dirty_category_counts_do_not_feed_hint(self):
        harness = _HintHarness(("category", "character"))
        harness._index_category_counts_dirty = True

        hint = harness._index_count_hint_for_current_filter({"file_type": "character", "search": ""})

        self.assertIsNone(hint)


if __name__ == "__main__":
    unittest.main()
