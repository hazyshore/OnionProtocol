from types import SimpleNamespace

from ui.resource_browser_v2.browser.folder_ops import ResourceBrowserFolderOpsMixin
from ui.resource_browser_v2.browser.path_utils import path_key


class _CountLabel:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = str(text)


class _IndexWindow:
    def __init__(self):
        self.removed = []

    def remove_keys(self, keys, *, removed_count_hint=0):
        self.removed.append((set(keys), int(removed_count_hint or 0)))
        return len(set(keys)) or int(removed_count_hint or 0)


class _Harness(ResourceBrowserFolderOpsMixin):
    def __init__(self):
        self._index_mode = True
        self._resource_index_window = _IndexWindow()
        self._index_total_count = 10
        self._index_loaded_count = 10
        self._index_category_counts_dirty = False
        self.selected_entry = None
        self.selected_entry_keys = set()
        self.selected_entry_order = []
        self.count_label = _CountLabel()
        self.rebuild_anchors = []
        self.rebuild_count = 0
        self.scheduled_anchors = []

    def _index_window_keys(self):
        return []

    def _sync_selection_to_filtered(self):
        pass

    def _entry_by_key(self, _key):
        return None

    def _show_empty_detail(self):
        pass

    def _show_current_selection_detail(self):
        pass

    def _rebuild_grid_preserving_anchor(self, anchor=None):
        self.rebuild_anchors.append(anchor)

    def _rebuild_grid(self):
        self.rebuild_count += 1

    def _schedule_grid_anchor_restore(self, anchor):
        self.scheduled_anchors.append(anchor)


def test_confirm_index_delete_rebuilds_grid_after_final_count_change():
    harness = _Harness()
    deleted = r"D:\cards\a.png"
    anchor = SimpleNamespace(key=path_key(r"D:\cards\b.png"))

    harness._confirm_delete_operation_view(
        SimpleNamespace(anchor=anchor),
        [deleted],
        [],
    )

    assert harness._resource_index_window.removed == [({path_key(deleted)}, 0)]
    assert harness._index_total_count == 9
    assert harness._index_loaded_count == 9
    assert harness._index_category_counts_dirty is True
    assert harness.rebuild_anchors == [anchor]
    assert harness.scheduled_anchors == []
