import unittest
from types import SimpleNamespace

from PySide6.QtCore import Qt

from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.selection import ResourceBrowserSelectionMixin


def _card_path(index: int) -> str:
    return f"D:/cards/card_{index:04d}.png"


class _SelectionHarness(ResourceBrowserSelectionMixin):
    def __init__(self, total: int = 40):
        self._index_mode = True
        self._multi_select_mode = False
        self.keys = [_path_key(_card_path(index)) for index in range(total)]
        self.index_by_key = {key: index for index, key in enumerate(self.keys)}
        self.selected_entry_keys = set()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        self.selected_entry = None
        self.cards = []
        self.detail_updates = 0

    def _index_window_index_for_key(self, key):
        return self.index_by_key.get(_path_key(key))

    def _index_window_key_range(self, start, count):
        return self.keys[max(0, int(start)):max(0, int(start)) + max(0, int(count))]

    def _index_grid_visible_keys(self):
        return self.keys[18:23]

    def _index_window_keys(self):
        return list(self.keys)

    def _update_visible_card_selection(self):
        pass

    def _show_current_selection_detail(self):
        self.detail_updates += 1


class _FakeTimer:
    def __init__(self):
        self.starts = 0

    def start(self):
        self.starts += 1


class _DebouncedSelectionHarness(_SelectionHarness):
    def __init__(self, total: int = 40):
        super().__init__(total)
        from ui.resource_browser_v2.browser.detail_view import ResourceBrowserDetailViewMixin

        self._detail_update_token = 0
        self._detail_update_pending_token = 0
        self._detail_update_timer = _FakeTimer()
        self._schedule_current_selection_detail = ResourceBrowserDetailViewMixin._schedule_current_selection_detail.__get__(self)
        self._flush_scheduled_selection_detail = ResourceBrowserDetailViewMixin._flush_scheduled_selection_detail.__get__(self)


class ResourceBrowserSelectionTests(unittest.TestCase):
    def test_stream_scan_selection_uses_memory_rows_when_index_mode_is_temporarily_true(self):
        harness = _SelectionHarness()
        harness._index_virtual_grid_enabled = lambda: False
        entries = [SimpleNamespace(path=_card_path(index)) for index in range(3)]
        harness.entries = entries
        harness.filtered_entries = entries
        harness._grid_rows = [([(entries[0], object()), (entries[1], object())], 0), ([(entries[2], object())], 0)]

        harness._set_selected_keys({_path_key(entries[0].path)}, current_entry=entries[0])

        self.assertEqual(harness._visual_order_keys(), [_path_key(entry.path) for entry in entries])
        self.assertEqual(harness.selected_entry_order, [_path_key(entries[0].path)])

    def test_shift_range_selection_uses_index_order_when_anchor_is_offscreen(self):
        harness = _SelectionHarness()
        anchor = harness.keys[5]
        current = harness.keys[20]
        harness.selection_anchor_key = anchor
        harness.selected_entry_keys = {anchor}
        harness.selected_entry_order = [anchor]
        entry = SimpleNamespace(path=_card_path(20))

        harness._handle_card_clicked(entry, Qt.KeyboardModifier.ShiftModifier)

        self.assertEqual(harness.selected_entry_keys, set(harness.keys[5:21]))
        self.assertEqual(harness.selected_entry_order, harness.keys[5:21])
        self.assertIs(harness.selected_entry, entry)
        self.assertEqual(harness.detail_updates, 1)

    def test_ctrl_shift_range_selection_keeps_existing_selection(self):
        harness = _SelectionHarness()
        existing = harness.keys[2]
        anchor = harness.keys[10]
        harness.selection_anchor_key = anchor
        harness.selected_entry_keys = {existing, anchor}
        harness.selected_entry_order = [existing, anchor]
        entry = SimpleNamespace(path=_card_path(14))

        modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        harness._handle_card_clicked(entry, modifiers)

        self.assertEqual(harness.selected_entry_keys, {existing, *harness.keys[10:15]})
        self.assertEqual(harness.selected_entry_order, [existing, *harness.keys[10:15]])

    def test_rapid_clicks_coalesce_detail_refresh_until_timer_flushes(self):
        harness = _DebouncedSelectionHarness()

        first = SimpleNamespace(path=_card_path(1))
        second = SimpleNamespace(path=_card_path(2))
        third = SimpleNamespace(path=_card_path(3))
        harness._handle_card_clicked(first, Qt.KeyboardModifier.NoModifier)
        harness._handle_card_clicked(second, Qt.KeyboardModifier.NoModifier)
        harness._handle_card_clicked(third, Qt.KeyboardModifier.NoModifier)

        self.assertEqual(harness.detail_updates, 0)
        self.assertEqual(harness._detail_update_timer.starts, 3)
        self.assertIs(harness.selected_entry, third)

        harness._flush_scheduled_selection_detail()

        self.assertEqual(harness.detail_updates, 1)
        self.assertEqual(harness.selected_entry_keys, {_path_key(third.path)})


if __name__ == "__main__":
    unittest.main()
