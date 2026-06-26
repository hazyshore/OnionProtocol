import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ui.resource_browser_v2.browser.add_folder_preflight import AddFolderPreflightResult
from ui.resource_browser_v2.browser.card_file_ops import ResourceBrowserCardFileOpsMixin
from ui.resource_browser_v2.browser.scan_folder import ResourceBrowserScanFolderMixin
from ui.resource_browser_v2.indexing import scan as manage_scan


class _RecursiveCheck:
    def __init__(self, checked: bool = True):
        self.checked = bool(checked)

    def isChecked(self) -> bool:
        return bool(self.checked)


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


class _PreflightBrowserProbe(ResourceBrowserCardFileOpsMixin):
    def __init__(self):
        self.owner_window = SimpleNamespace(
            koi_manage_recursive_check=_RecursiveCheck(True),
            koi_manage_current_game="kk",
            koi_paths={},
        )
        self._folder_add_thread = None
        self.preflights = []

    def _start_add_folder_preflight(self, folder: str, **kwargs) -> None:
        self.preflights.append((folder, kwargs))

    def _try_activate_cached_folder_index(self, folder: str) -> bool:
        raise AssertionError("cache activation must not run synchronously before preflight")

    def _migrate_external_moved_folder_if_confirmed(self, folder: str, *, recursive: bool) -> bool:
        raise AssertionError("moved-folder detection must not run synchronously before preflight")

    def _start_add_folder_scan(self, folder: str) -> None:
        raise AssertionError("scan must wait for preflight")

    def _log_cached_index_debug(self, message: str) -> None:
        pass


class _ContinuePreflightBrowserProbe(ResourceBrowserScanFolderMixin):
    def __init__(self):
        self.activated = []
        self.scans_started = []
        self.hidden_progress = 0
        self._folder_add_pending_folder = "pending"
        self._folder_add_pending_select_folder = "pending"
        self._folder_add_refresh_mode = True
        self._folder_add_auto_refresh = True
        self.owner_window = SimpleNamespace(_sync_card_browser_title_toolbar=lambda: None)

    def _activate_cached_folder_index(self, folder: str, **kwargs) -> bool:
        self.activated.append((folder, kwargs))
        return True

    def _start_add_folder_scan(self, folder: str, **_kwargs) -> None:
        self.scans_started.append(folder)

    def _hide_scan_progress(self) -> None:
        self.hidden_progress += 1


class ResourceBrowserRecentFolderTests(unittest.TestCase):
    def test_sidebar_cached_folder_selection_is_remembered(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            folder = str(Path(raw_tmp))
            browser = _BrowserProbe()

            with patch("ui.resource_browser_v2.indexing.scan._remember_manage_recent_folder") as remember:
                browser._perform_scan_folder_from_sidebar(folder)

            remember.assert_called_once_with(browser.owner_window, folder)
            self.assertEqual(browser.cached_checked, [folder])
            self.assertEqual(browser.scans_started, [])

    def test_sidebar_folder_selection_starts_preflight_without_sync_cache_or_move_detection(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            folder = str(Path(raw_tmp))
            browser = _PreflightBrowserProbe()

            with patch("ui.resource_browser_v2.indexing.scan._remember_manage_recent_folder") as remember:
                browser._perform_scan_folder_from_sidebar(folder)

            remember.assert_called_once_with(browser.owner_window, folder)
            self.assertEqual(len(browser.preflights), 1)
            preflight_folder, kwargs = browser.preflights[0]
            self.assertEqual(preflight_folder, folder)
            self.assertTrue(kwargs["recursive"])
            self.assertEqual(kwargs["options"]["folder"], folder)
            self.assertTrue(kwargs["options"]["streaming_index"])

    def test_preflight_result_activates_parent_cache_root_without_full_scan(self):
        browser = _ContinuePreflightBrowserProbe()
        result = AddFolderPreflightResult(
            folder=r"D:\cards\child",
            recursive=True,
            usable_cache=True,
            stale_cache=False,
            stale_reason="parent-index",
            index_count=7,
            cache_root=r"D:\cards",
            moved_candidate=None,
            options={},
            reusable_items={},
            should_scan=False,
        )

        browser._continue_add_folder_after_preflight(
            result,
            title="添加文件夹",
            initial_label="准备添加文件夹...",
        )

        self.assertEqual(browser.scans_started, [])
        self.assertEqual(len(browser.activated), 1)
        folder, kwargs = browser.activated[0]
        self.assertEqual(folder, r"D:\cards\child")
        self.assertEqual(kwargs["cache_root"], r"D:\cards")
        self.assertEqual(kwargs["total"], 7)
        self.assertEqual(browser.hidden_progress, 1)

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

            with patch("ui.resource_browser_v2.indexing.scan._manage_recent_folders_path", return_value=recent_path):
                manage_scan._save_manage_recent_folders([str(old_child)])
                old_root.rename(tmp / "old-missing")
                changed = manage_scan._replace_manage_recent_folder(object(), str(old_root), str(new_root))

                self.assertTrue(changed)
                self.assertEqual(manage_scan._load_manage_recent_folders(include_missing=True), [str(new_child.resolve(strict=False))])


if __name__ == "__main__":
    unittest.main()
