import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ui.resource_browser_v2.browser.actions import ResourceBrowserActionsMixin
from ui.resource_browser_v2.browser.action_host import ResourceBrowserActionHost, _dedupe_action_paths


class _Combo:
    def __init__(self, values):
        self.values = list(values)

    def count(self):
        return len(self.values)

    def itemText(self, index):
        return self.values[index]


class _Owner:
    pass


class _ActionHost:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def run_action(self, callback_name, paths):
        self.calls.append((callback_name, list(paths)))
        return self.result


class _ActionPage(ResourceBrowserActionsMixin):
    def __init__(self, result):
        self._action_host = _ActionHost(result)
        self.refresh_calls = []

    def _selected_action_paths(self):
        return ["D:/Cards/A.png"]

    def _refresh_after_owner_action(self, paths):
        self.refresh_calls.append(list(paths))


class ResourceBrowserActionHostTests(unittest.TestCase):
    def test_dedupe_action_paths_keeps_first_path(self):
        paths = _dedupe_action_paths([
            "D:/Cards/A.png",
            "d:/cards/a.png",
            "",
            "D:/Cards/B.png",
        ])

        self.assertEqual(paths, ["D:/Cards/A.png", "D:/Cards/B.png"])

    def test_recent_folders_are_deduped_and_limited(self):
        owner = _Owner()
        owner.koi_manage_folder_line = _Combo([
            "D:/Cards",
            "d:/cards/",
            "D:/Other",
            "",
        ])

        host = ResourceBrowserActionHost(owner)

        self.assertEqual(host.recent_folders(limit=10), ["D:/Cards", "D:/Other"])

    def test_configured_userdata_folder_uses_game_root(self):
        owner = _Owner()
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            userdata = root / "UserData"
            userdata.mkdir()
            owner.koi_paths = {"kk_root": str(root)}

            host = ResourceBrowserActionHost(owner)

            self.assertEqual(Path(host.configured_userdata_folder("kk")), userdata)

    def test_run_action_dispatches_path_based_import(self):
        owner = _Owner()
        host = ResourceBrowserActionHost(owner)

        with patch("ui.resource_browser_v2.operations.import_share.import_card_paths_to_game") as callback:
            host.run_action("import_selected_cards_to_game", ["D:/Cards/A.png", "d:/cards/a.png"])

        callback.assert_called_once_with(owner, ["D:/Cards/A.png"])

    def test_run_action_returns_false_from_cancelled_callback(self):
        owner = _Owner()
        host = ResourceBrowserActionHost(owner)

        with patch("ui.resource_browser_v2.operations.import_share.import_card_paths_to_game", return_value=False):
            result = host.run_action("import_selected_cards_to_game", ["D:/Cards/A.png"])

        self.assertFalse(result)

    def test_owner_card_action_skips_refresh_when_callback_returns_false(self):
        page = _ActionPage(False)

        page._run_owner_card_action("import_selected_cards_to_game")

        self.assertEqual(page._action_host.calls, [("import_selected_cards_to_game", ["D:/Cards/A.png"])])
        self.assertEqual(page.refresh_calls, [])


if __name__ == "__main__":
    unittest.main()
