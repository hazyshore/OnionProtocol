from pathlib import Path

from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.operation_sync import ResourceBrowserOperationSync
from ui.resource_browser_v2.browser.path_utils import path_key


class _FakeBrowser:
    def __init__(self, entry):
        self.entry = entry
        self.entries = [entry]
        self.filtered_entries = [entry]
        self.selected_entry_keys = {path_key(entry.path)}
        self.selected_entry_order = [path_key(entry.path)]
        self.selection_anchor_key = path_key(entry.path)
        self._tag_metadata = {}
        self._thumb_cache = {}
        self._palette_cache = {}
        self.report = None
        self.stored = False

    def _paths_to_entries(self, paths):
        keys = {path_key(path) for path in paths}
        return [self.entry] if path_key(self.entry.path) in keys else []

    def _sync_moved_entry_to_index(self, *_args, **_kwargs):
        raise AssertionError("storage sync should be disabled")

    def _update_entry_after_path_change(self, entry, old_path, new_path):
        old_key = path_key(old_path)
        new_key = path_key(new_path)
        entry.path = str(new_path)
        entry.title = Path(new_path).name
        self.selected_entry_keys.discard(old_key)
        self.selected_entry_keys.add(new_key)
        self.selected_entry_order = [new_key if key == old_key else key for key in self.selected_entry_order]
        if self.selection_anchor_key == old_key:
            self.selection_anchor_key = new_key

    def _store_report_entries(self, *_args):
        self.stored = True

    def _store_persistent_browser_snapshot(self):
        self.stored = True


def test_operation_sync_can_apply_view_change_without_storage_sync():
    source = Path("D:/cards/old.png")
    target = Path("D:/cards/new.png")
    entry = ResourceBrowserEntry(str(source), "old.png", "", "kk", "character", None)
    browser = _FakeBrowser(entry)

    ResourceBrowserOperationSync(browser, sync_storage=False).sync_completed_file_operation(
        source,
        target,
        is_dir=False,
        mode="move",
    )

    assert entry.path == str(target)
    assert entry.title == "new.png"
    assert browser.selected_entry_keys == {path_key(target)}
    assert browser.selection_anchor_key == path_key(target)
    assert browser.stored
