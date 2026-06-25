import unittest
from pathlib import Path

from ui.resource_browser_v2.browser.actions import ResourceBrowserActionsMixin
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.index_window import ResourceIndexWindow


class _LightSelectionHarness(ResourceBrowserActionsMixin):
    def __init__(self):
        self._index_mode = True
        self.selected_entry_keys = {
            _path_key("D:/cards/a.png"),
            _path_key("D:/cards/b.png"),
        }
        self.selected_entry_order = [_path_key("D:/cards/b.png")]
        self.selected_entry = None
        self._resource_index_window = ResourceIndexWindow(None, {}, lambda _raw: None)

    def _selected_entries(self):
        raise AssertionError("large index actions should not materialize entries")


class ResourceBrowserActionLightSelectionTests(unittest.TestCase):
    def test_index_action_paths_use_light_metadata_query(self):
        harness = _LightSelectionHarness()

        def fake_metadata(keys, *, ordered_keys=None):
            self.assertEqual(set(keys), {_path_key("D:/cards/a.png"), _path_key("D:/cards/b.png")})
            self.assertEqual(list(ordered_keys), [_path_key("D:/cards/b.png")])
            return [
                {"path": "D:/cards/b.png", "game": "kk", "file_type": "character"},
                {"path": "D:/cards/a.png", "game": "kks", "file_type": "character"},
            ]

        harness._resource_index_window.path_metadata_for_keys = fake_metadata

        paths, metadata, trusted = harness._selected_action_path_metadata()

        self.assertEqual(paths, ["D:/cards/b.png", "D:/cards/a.png"])
        self.assertTrue(trusted)
        self.assertEqual(metadata[str(Path("D:/cards/b.png"))]["game"], "kk")
        self.assertEqual(metadata[str(Path("D:/cards/a.png"))]["game"], "kks")
        self.assertEqual(metadata["b.png"]["file_type"], "character")


if __name__ == "__main__":
    unittest.main()
