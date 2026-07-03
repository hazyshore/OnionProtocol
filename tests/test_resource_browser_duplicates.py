import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.duplicates import (
    DuplicateGroup,
    DuplicateScanItem,
    ResourceBrowserDuplicateMixin,
    build_duplicate_groups,
    duplicate_summary,
    set_duplicate_group_keep,
)
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.selection import ResourceBrowserSelectionMixin

_app = QApplication.instance() or QApplication([])


def _write(path: Path, data: bytes, mtime_ns: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


class _DuplicateIndexHarness(ResourceBrowserDuplicateMixin):
    def __init__(self, conn, root: Path):
        self._index_mode = True
        self._index_cache_conn = conn
        self.root = root
        self._duplicate_view_active = False

    def _index_query_for_current_filter(self):
        return {"root": self.root, "file_type": "character", "sort_key": "name", "sort_descending": False}


class _DuplicateDeleteHarness(ResourceBrowserDuplicateMixin):
    def __init__(self, groups):
        self._duplicate_view_active = True
        self._duplicate_groups = groups
        self._duplicate_entries_all = []
        self.filtered_entries = []
        self.selected_entry = None
        self.selected_entry_keys = set()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        self.rebuilt = 0

    def _duplicate_entries_from_groups(self):
        return []

    def _sync_selection_to_filtered(self):
        pass

    def _rebuild_grid(self):
        self.rebuilt += 1

    def _show_empty_detail(self):
        pass


class _DuplicateSelectionHarness(ResourceBrowserSelectionMixin):
    def __init__(self):
        self._index_mode = True
        self._duplicate_view_active = True
        self.filtered_entries = [
            ResourceBrowserEntry("D:/cards/duplicate.png", "duplicate.png", "", "kk", "character", None),
        ]
        self.entries = []
        self.selected_entry_keys = {_path_key("D:/cards/duplicate.png")}
        self.selected_entry_order = [_path_key("D:/cards/duplicate.png")]
        self.selection_anchor_key = _path_key("D:/cards/duplicate.png")
        self.selected_entry = self.filtered_entries[0]

    def _index_window_entries_by_keys(self, _keys):
        raise AssertionError("duplicate view should not read index window selection")


class _DuplicateScanThreadHarness(ResourceBrowserDuplicateMixin, QWidget):
    def __init__(self, items):
        QWidget.__init__(self)
        self.scan_items = list(items)
        self._duplicate_scan_thread = None
        self._duplicate_scan_worker = None
        self._duplicate_scan_progress = None
        self._duplicate_source_items = []
        self._duplicate_source_entries_by_key = {}
        self.progress_in_gui_thread = []
        self.finished_in_gui_thread = None
        self.groups = None
        self.error = ""

    def _duplicate_current_scan_items(self):
        return self.scan_items, {}

    def _on_duplicate_scan_progress(self, current: int, total: int, path: str) -> None:
        self.progress_in_gui_thread.append(QThread.currentThread() is _app.thread())
        super()._on_duplicate_scan_progress(current, total, path)

    def _finish_duplicate_scan(self, groups: object) -> None:
        self.finished_in_gui_thread = QThread.currentThread() is _app.thread()
        self.groups = groups
        self._close_duplicate_scan_progress()
        QTimer.singleShot(0, _app.quit)

    def _fail_duplicate_scan(self, message: str) -> None:
        self.error = str(message or "未知错误")
        self._close_duplicate_scan_progress()
        QTimer.singleShot(0, _app.quit)

    def _cancel_duplicate_scan(self) -> None:
        self.error = "cancelled"
        self._close_duplicate_scan_progress()
        QTimer.singleShot(0, _app.quit)


class ResourceBrowserDuplicateTests(unittest.TestCase):
    def test_same_sha256_cards_create_one_duplicate_group_with_latest_kept(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            first = tmp / "a.png"
            second = tmp / "b.png"
            third = tmp / "c.png"
            unique = tmp / "unique.png"
            _write(first, b"same", 100)
            _write(second, b"same", 300)
            _write(third, b"same", 200)
            _write(unique, b"other", 400)

            groups = build_duplicate_groups([
                {"path": str(first)},
                {"path": str(second)},
                {"path": str(third)},
                {"path": str(unique)},
            ])

            self.assertEqual(len(groups), 1)
            self.assertEqual(duplicate_summary(groups), (1, 3, 2))
            self.assertEqual(groups[0].keep_key, _path_key(second))

    def test_koikatu_export_name_is_kept_before_newer_random_name(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            named = tmp / "Koikatu_F_20210424105007567_emilico.png"
            random = tmp / "8j9eG08ywWRuUOnjm7hfKVsw.png"
            _write(named, b"same", 100)
            _write(random, b"same", 300)

            groups = build_duplicate_groups([
                {"path": str(named)},
                {"path": str(random)},
            ])

            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0].keep_key, _path_key(named))

    def test_kk_prefixed_name_is_kept_before_newer_random_name(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            named = tmp / "KK_238672.png"
            random = tmp / "j8Sslqlb.png"
            _write(named, b"same", 100)
            _write(random, b"same", 300)

            groups = build_duplicate_groups([
                {"path": str(named)},
                {"path": str(random)},
            ])

            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0].keep_key, _path_key(named))

    def test_keep_selection_can_be_changed_within_group(self):
        items = [
            DuplicateScanItem("D:/cards/a.png", key="D:/cards/a.png"),
            DuplicateScanItem("D:/cards/b.png", key="D:/cards/b.png"),
        ]
        group = DuplicateGroup("dup-1", "hash", items, _path_key(items[0].path))

        changed = set_duplicate_group_keep([group], "dup-1", items[1].path)

        self.assertTrue(changed)
        self.assertEqual(group.keep_key, _path_key(items[1].path))

    def test_index_mode_collects_all_paths_from_current_query(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            root = tmp / "cards"
            root.mkdir()
            character = root / "character.png"
            coordinate = root / "coordinate.png"
            _write(character, b"card", 100)
            _write(coordinate, b"coord", 200)
            conn = rb_cache.connect(tmp / "cache.sqlite3", allow_fallback=False)
            try:
                rb_cache.put_resource_index_items(conn, root=root, recursive=True, items=[
                    {"path": str(character), "file_name": character.name, "game": "kk", "file_type": "character", "label": "角色卡"},
                    {"path": str(coordinate), "file_name": coordinate.name, "game": "kk", "file_type": "coordinate", "label": "服装卡"},
                ])
                harness = _DuplicateIndexHarness(conn, root)

                items, entry_by_key = harness._duplicate_current_scan_items()

                self.assertEqual(entry_by_key, {})
                self.assertEqual([Path(item["path"]).name for item in items], ["character.png"])
            finally:
                conn.close()

    def test_deleted_paths_remove_duplicate_group_when_less_than_two_remain(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            first = tmp / "a.png"
            second = tmp / "b.png"
            _write(first, b"same", 100)
            _write(second, b"same", 200)
            group = DuplicateGroup(
                "dup-1",
                "hash",
                [
                    DuplicateScanItem(str(first), key=_path_key(first)),
                    DuplicateScanItem(str(second), key=_path_key(second)),
                ],
                _path_key(second),
            )
            harness = _DuplicateDeleteHarness([group])
            first.unlink()

            harness._on_duplicate_deleted_paths([str(first)])

            self.assertEqual(harness._duplicate_groups, [])
            self.assertEqual(harness.rebuilt, 1)

    def test_duplicate_view_selection_uses_temporary_entries_even_in_index_mode(self):
        harness = _DuplicateSelectionHarness()

        selected = harness._selected_entries()

        self.assertEqual(selected, harness.filtered_entries)

    def test_duplicate_scan_ui_callbacks_run_on_gui_thread(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            first = tmp / "a.png"
            second = tmp / "b.png"
            _write(first, b"same", 100)
            _write(second, b"same", 200)
            harness = _DuplicateScanThreadHarness([
                {"path": str(first)},
                {"path": str(second)},
            ])

            harness._start_duplicate_card_scan()
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(_app.quit)
            timeout.start(5000)
            try:
                _app.exec()
            finally:
                timeout.stop()

            self.assertFalse(harness.error)
            self.assertTrue(harness.progress_in_gui_thread)
            self.assertTrue(all(harness.progress_in_gui_thread))
            self.assertTrue(harness.finished_in_gui_thread)
            self.assertEqual(duplicate_summary(harness.groups), (1, 2, 1))


if __name__ == "__main__":
    unittest.main()
