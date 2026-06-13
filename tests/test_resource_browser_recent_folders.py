import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ui.resource_browser_card_file_ops import ResourceBrowserCardFileOpsMixin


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


if __name__ == "__main__":
    unittest.main()
