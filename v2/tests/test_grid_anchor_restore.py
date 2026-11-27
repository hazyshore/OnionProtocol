import os
import unittest
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget

from ui.resource_browser_v2.browser.grid import ResourceBrowserGridMixin
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.virtual_grid import GridScrollAnchor
from ui.resource_browser_v2.browser.widgets import ResourceCard

_app = QApplication.instance() or QApplication([])


class _Harness(ResourceBrowserGridMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.scroll = QScrollArea(self)
        self.grid_host = QWidget()
        self.scroll.setWidget(self.grid_host)
        self.grid = QVBoxLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self._grid_row_height = 200
        self._grid_row_by_key = {}
        self._grid_available_width = 600
        self._grid_spacing = 12
        self.cards = []
        self.restored = []

    def _handle_card_clicked(self, *_args):
        return None

    def _show_card_context_menu(self, *_args):
        return None

    def _card_drag_paths(self, entry):
        return [entry.path]

    def _index_virtual_grid_enabled(self):
        return False

    def _restore_grid_scroll_value(self, value):
        self.restored.append(int(value))


class _FinishHarness(_Harness):
    def __init__(self):
        super().__init__()
        self.render_calls = []
        self.prefetch_calls = 0
        self.queued_visible_missing_calls = 0

    def _render_visible_grid(self, *, force=False, refresh=False):
        self.render_calls.append((bool(force), bool(refresh)))

    def _schedule_index_grid_prefetch(self):
        self.prefetch_calls += 1

    def _queue_visible_missing_thumbnail_cards(self):
        self.queued_visible_missing_calls += 1


class _FakeTimer:
    def __init__(self):
        self.started = []
        self.stopped = 0
        self._active = False

    def start(self, *args):
        self.started.append(tuple(args))
        self._active = True

    def stop(self):
        self.stopped += 1
        self._active = False

    def isActive(self):
        return self._active


class _ThumbQueueHarness(_Harness):
    def __init__(self):
        super().__init__()
        self.queued = []
        self._thumb_queue = []

    def _queue_thumbnail_cards(self, cards):
        self.queued.extend(cards)


class _ThumbnailCacheHarness(_Harness):
    def __init__(self):
        super().__init__()
        self._thumb_cache = {}
        self.persistent_calls = 0

    def _thumbnail_cache_key(self, card):
        return "thumb-key"

    def _load_persistent_thumbnail(self, card):
        self.persistent_calls += 1
        return QPixmap(2, 2)


class AnchorRestorePriorityTests(unittest.TestCase):
    def setUp(self):
        self.h = _Harness()
        self.h.scroll.verticalScrollBar().setRange(0, 5000)

    def test_scroll_value_primary_when_within_maximum(self):
        # viewport height preserved exactly — independent of key row shifts
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="k", row_index=10, offset_px=25, scroll_value=2025))
        self.assertEqual(self.h.restored, [2025])

    def test_falls_back_to_key_when_content_shrank(self):
        self.h.scroll.verticalScrollBar().setRange(0, 1000)
        self.h._grid_row_by_key = {"k": 3}
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="k", row_index=3, offset_px=25, scroll_value=2025))
        # 3*200 + 25 = 625, within new maximum
        self.assertEqual(self.h.restored, [625])

    def test_clamps_to_maximum_when_key_gone(self):
        self.h.scroll.verticalScrollBar().setRange(0, 1000)
        self.h._grid_row_by_key = {}
        self.h._restore_grid_scroll_anchor(GridScrollAnchor(key="gone", row_index=10, offset_px=25, scroll_value=2025))
        self.assertTrue(self.h.restored and self.h.restored[0] <= 1000)

    def test_none_anchor_is_noop(self):
        self.h._restore_grid_scroll_anchor(None)
        self.assertEqual(self.h.restored, [])


class NestingSafeUpdatesTests(unittest.TestCase):
    def test_inner_enable_does_not_paint_while_outer_holds(self):
        h = _Harness()
        h._set_grid_updates_enabled(False)   # outer disable
        h._set_grid_updates_enabled(False)   # inner disable (e.g. nested _rebuild_grid)
        self.assertFalse(h.grid_host.updatesEnabled())
        h._set_grid_updates_enabled(True)    # inner re-enable -> must stay disabled
        self.assertFalse(h.grid_host.updatesEnabled())
        h._set_grid_updates_enabled(True)    # outer re-enable -> now paints
        self.assertTrue(h.grid_host.updatesEnabled())


class ScrollStabilizeTests(unittest.TestCase):
    def setUp(self):
        self.h = _Harness()
        self.h.scroll.verticalScrollBar().setRange(0, 5000)

    def test_scroll_event_tracks_direction(self):
        self.h._grid_rows = []

        self.h._on_grid_scroll_value_changed(1200)
        self.h._on_grid_scroll_value_changed(900)

        self.assertEqual(self.h._grid_scroll_direction, -1)

    def test_stale_stabilize_does_not_pull_back_after_new_scroll(self):
        self.h._grid_scroll_generation = 2
        self.h.scroll.verticalScrollBar().setValue(1080)

        self.h._stabilize_grid_scroll_value(1000, generation=1)

        self.assertEqual(self.h.restored, [])

    def test_current_generation_repairs_layout_clamp_only_upward(self):
        self.h._grid_scroll_generation = 3
        self.h.scroll.verticalScrollBar().setValue(960)

        self.h._stabilize_grid_scroll_value(1000, generation=3, direction=1)

        self.assertEqual(self.h.restored, [1000])

    def test_upward_scroll_does_not_apply_layout_clamp_repair(self):
        self.h._grid_scroll_generation = 3
        self.h.scroll.verticalScrollBar().setValue(960)

        self.h._stabilize_grid_scroll_value(1000, generation=3, direction=-1)

        self.assertEqual(self.h.restored, [])

    def test_current_generation_does_not_pull_later_value_back(self):
        self.h._grid_scroll_generation = 4
        self.h.scroll.verticalScrollBar().setValue(1080)

        self.h._stabilize_grid_scroll_value(1000, generation=4, direction=1)

        self.assertEqual(self.h.restored, [])

    def test_layout_preserve_restores_current_render_value(self):
        self.h.scroll.verticalScrollBar().setRange(0, 5000)
        self.h.scroll.verticalScrollBar().setValue(900)

        self.h._preserve_grid_scroll_value_after_layout(self.h.scroll.verticalScrollBar(), 1200)

        self.assertEqual(self.h.scroll.verticalScrollBar().value(), 1200)
        self.assertEqual(self.h._grid_last_scroll_value, 1200)


class ScrollFinishTests(unittest.TestCase):
    def test_scroll_resume_guard_defaults_to_fast_thumbnail_recovery(self):
        old_value = os.environ.pop("ONION_RESOURCE_BROWSER_SCROLL_RESUME_GUARD_MS", None)
        try:
            h = _FinishHarness()
            self.assertEqual(h._scroll_resume_guard_ms(), 300)
        finally:
            if old_value is not None:
                os.environ["ONION_RESOURCE_BROWSER_SCROLL_RESUME_GUARD_MS"] = old_value

    def test_scroll_finish_refreshes_without_forcing_full_rebuild(self):
        h = _FinishHarness()

        h._finish_grid_scroll_interaction()

        self.assertEqual(h.render_calls, [(False, True)])
        self.assertEqual(h.prefetch_calls, 1)
        self.assertEqual(h.queued_visible_missing_calls, 1)

    def test_scroll_finish_defers_background_work_during_resume_guard(self):
        h = _FinishHarness()
        timer = _FakeTimer()
        h._grid_background_resume_timer = timer
        h._grid_background_block_until = time.monotonic() + 1.0

        h._finish_grid_scroll_interaction()

        self.assertEqual(h.render_calls, [(False, True)])
        self.assertEqual(h.prefetch_calls, 0)
        self.assertEqual(h.queued_visible_missing_calls, 0)
        self.assertTrue(timer.started)

    def test_scroll_event_stops_background_timers(self):
        h = _FinishHarness()
        h._grid_rows = [((), 0)]
        thumb_timer = _FakeTimer()
        index_timer = _FakeTimer()
        resume_timer = _FakeTimer()
        h._thumb_timer = thumb_timer
        h._index_prefetch_timer = index_timer
        h._grid_background_resume_timer = resume_timer
        resume_timer.start(1000)

        h._on_grid_scroll_value_changed(240)

        self.assertEqual(thumb_timer.stopped, 1)
        self.assertEqual(index_timer.stopped, 1)
        self.assertEqual(resume_timer.stopped, 1)
        self.assertTrue(float(getattr(h, "_grid_background_block_until", 0.0) or 0.0) > time.monotonic())


class ThumbnailQueueTests(unittest.TestCase):
    def test_visible_reading_cards_are_requeued_after_scroll_idle(self):
        h = _ThumbQueueHarness()
        entry = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        card = ResourceCard(entry, 120, h.grid_host)
        h.cards = [card]

        h._queue_visible_missing_thumbnail_cards()

        self.assertEqual(h.queued, [card])


class ThumbnailCacheTests(unittest.TestCase):
    def _card(self, h):
        entry = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        return ResourceCard(entry, 120, h.grid_host)

    def test_memory_only_thumbnail_cache_does_not_read_persistent_cache(self):
        h = _ThumbnailCacheHarness()

        applied = h._apply_cached_thumbnail(self._card(h), memory_only=True)

        self.assertFalse(applied)
        self.assertEqual(h.persistent_calls, 0)

    def test_normal_thumbnail_cache_can_read_persistent_cache(self):
        h = _ThumbnailCacheHarness()

        applied = h._apply_cached_thumbnail(self._card(h), memory_only=False)

        self.assertTrue(applied)
        self.assertEqual(h.persistent_calls, 1)


class ResourceCardReuseTests(unittest.TestCase):
    def test_rebind_updates_entry_text_and_thumb_geometry(self):
        h = _Harness()
        first = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        second = ResourceBrowserEntry(
            path="D:/cards/b.png",
            title="b.png",
            subtitle="场景卡",
            game="kks",
            file_type="scene",
            item={},
        )
        card = ResourceCard(first, QSize(80, 100), h.grid_host)

        card.rebind(second, QSize(160, 90))

        self.assertIs(card.entry, second)
        self.assertEqual(card.title_label.text(), "b.png")
        self.assertEqual(card.subtitle_label.text(), "场景卡")
        self.assertEqual(card.preview.size(), QSize(160, 90))
        self.assertEqual(card.width(), 160 + ResourceCard.chrome_width())


class AbsoluteRowVirtualizationTests(unittest.TestCase):
    def _entry(self, name):
        return ResourceBrowserEntry(
            path=f"D:/cards/{name}.png",
            title=f"{name}.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )

    def test_visible_grid_update_interval_throttles_active_scroll(self):
        h = _Harness()
        h._grid_row_height = 200

        h._grid_scroll_active = False
        h._grid_scroll_last_delta = 500
        self.assertEqual(h._visible_grid_update_interval_ms(), 16)

        h._grid_scroll_active = True
        h._grid_scroll_last_delta = 50
        self.assertEqual(h._visible_grid_update_interval_ms(), 24)

        h._grid_scroll_last_delta = 120
        self.assertEqual(h._visible_grid_update_interval_ms(), 40)

    def test_recycled_rows_are_positioned_without_layout_insertion(self):
        h = _Harness()

        def row_signature(row_index):
            return row_index

        def build_row(row_index):
            row, _layout = h._new_grid_row(row_height=100)
            return row, []

        h._recycle_visible_rows(
            3,
            5,
            force=False,
            row_height=100,
            row_signature=row_signature,
            build_row=build_row,
        )

        self.assertEqual(h.grid.count(), 0)
        self.assertEqual(sorted(h._grid_row_cache.keys()), [3, 4])
        self.assertEqual(h._grid_row_cache[3].geometry().y(), 300)
        self.assertEqual(h._grid_row_cache[4].geometry().y(), 400)

    def test_rows_and_cards_leaving_window_are_reused(self):
        h = _Harness()

        def row_signature(row_index):
            return row_index

        def build_row(row_index):
            row, layout = h._new_grid_row(row_height=100)
            card = h._acquire_resource_card(self._entry(f"card-{row_index}"), QSize(80, 100))
            layout.addWidget(card)
            return row, []

        h._recycle_visible_rows(
            0,
            1,
            force=False,
            row_height=100,
            row_signature=row_signature,
            build_row=build_row,
        )
        first_row = h._grid_row_cache[0]
        first_card = h._row_cards(first_row)[0]

        h._recycle_visible_rows(
            1,
            2,
            force=False,
            row_height=100,
            row_signature=row_signature,
            build_row=build_row,
        )

        self.assertIs(h._grid_row_cache[1], first_row)
        self.assertIs(h._row_cards(h._grid_row_cache[1])[0], first_card)
        self.assertEqual(first_card.entry.title, "card-1.png")

    def test_clear_visible_grid_disposes_cached_absolute_rows(self):
        h = _Harness()

        def row_signature(row_index):
            return row_index

        def build_row(row_index):
            row, _layout = h._new_grid_row(row_height=100)
            return row, []

        h._recycle_visible_rows(
            0,
            1,
            force=False,
            row_height=100,
            row_signature=row_signature,
            build_row=build_row,
        )
        row = h._grid_row_cache[0]

        h._clear_visible_grid()

        self.assertIsNone(row.parent())
        self.assertEqual(h._grid_row_cache, {})


if __name__ == "__main__":
    unittest.main()
