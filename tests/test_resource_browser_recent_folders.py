import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ui.resource_browser_card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.pages import koi_card_manage_scan as manage_scan


class _BrowserProbe(ResourceBrowserCardFileOpsMixin):
    def __init__(self):
        self.owner_window = object()
        self._folder_add_thread = None
        self.cached_checked = []
        self.scans_started = []

    def _try_activate_cached_folder_index(self, folder: str) -> bool:
        self.cached_checked.append(folder)
        return True

    def _start_add_folder_scan(self, folder: str) -> None:
        self.scans_started.append(folder)

    def _log_cached_index_debug(self, message: str) -> None:
        pass


class ResourceBrowserRecentFolderTests(unittest.TestCase):
    def test_sidebar_cached_folder_selection_is_remembered(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            folder = str(Path(raw_tmp))
            browser = _BrowserProbe()

            with patch("ui.pages.koi_card_manage_scan._remember_manage_recent_folder") as remember:
                browser._perform_scan_folder_from_sidebar(folder)

            remember.assert_called_once_with(browser.owner_window, folder)
            self.assertEqual(browser.cached_checked, [folder])
            self.assertEqual(browser.scans_started, [])

    def test_manage_recent_folder_can_be_replaced_after_external_move(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            recent_path = tmp / "recent.json"
            old_root = tmp / "old"
            new_root = tmp / "new"
            old_child = old_root / "child"
            new_child = new_root / "child"
            old_child.mkdir(parents=True)
            new_root.mkdir()

            with patch("ui.pages.koi_card_manage_scan._manage_recent_folders_path", return_value=recent_path):
                manage_scan._save_manage_recent_folders([str(old_child)])
                old_root.rename(tmp / "old-missing")
                changed = manage_scan._replace_manage_recent_folder(object(), str(old_root), str(new_root))

                self.assertTrue(changed)
                self.assertEqual(manage_scan._load_manage_recent_folders(include_missing=True), [str(new_child.resolve(strict=False))])


if __name__ == "__main__":
    unittest.main()
