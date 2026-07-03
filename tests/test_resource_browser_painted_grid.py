import os
import unittest
from collections import deque
from concurrent.futures import Future
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QSize, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from ui.resource_browser_v2.browser.grid import ResourceBrowserGridMixin
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.painted_grid import PaintedGridItem, ResourcePaintedGridHost, _widget_color
from ui.resource_browser_v2.browser.painted_thumbnail_loader import PaintedThumbnailDecodeResult, decode_painted_thumbnail_rgba
from ui.resource_browser_v2.browser.thumbnail_service import ResourceThumbnailService, ThumbnailDecodeRequest

_app = QApplication.instance() or QApplication([])


class _FakeBrowser:
    def __init__(self):
        self.selected_entry_keys = set()

    def _painted_thumbnail_for_entry(self, entry, size, *, key=""):
        pix = QPixmap(size)
        pix.fill()
        return pix

    def _handle_card_clicked(self, entry, modifiers):
        return None

    def _show_card_context_menu(self, entry, global_pos):
        return None


class _GridHarness(ResourceBrowserGridMixin, ResourcePaintedGridHost):
    def __init__(self):
        ResourcePaintedGridHost.__init__(self, self)
        self.grid_host = self
        self._thumb_cache = {}
        self._painted_thumb_entry_by_key = {}
        self._painted_thumb_queue = deque()
        self._painted_thumb_queued_keys = set()
        self._painted_thumb_session = 5
        self._grid_scroll_generation = 3
        self._stored = []
        self._store_entry_calls = 0
        self._start_calls = 0

    def _preview_background_color(self):
        return "#1f2029"

    def _store_generated_thumbnail(self, entry, size, pix, *, allow_nonstandard=False):
        self._stored.append((entry.path, QSize(size), bool(allow_nonstandard), pix.size()))

    def _store_entry_image_record(self, entry):
        self._store_entry_calls += 1

    def _start_painted_thumbnail_decode_jobs(self):
        self._start_calls += 1


class ResourcePaintedGridHostTests(unittest.TestCase):
    def test_thumbnail_persistence_is_disabled_by_default_for_perf_probe(self):
        old_value = os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_PERSIST", None)
        try:
            harness = _GridHarness()
            self.assertFalse(harness._thumbnail_persistence_enabled())
        finally:
            if old_value is not None:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_PERSIST"] = old_value

    def test_thumbnail_persistence_can_be_reenabled_with_env_flag(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_THUMB_PERSIST")
        os.environ["ONION_RESOURCE_BROWSER_THUMB_PERSIST"] = "1"
        try:
            harness = _GridHarness()
            self.assertTrue(harness._thumbnail_persistence_enabled())
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_PERSIST", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_PERSIST"] = old_value

    def test_persistent_thumbnail_cache_read_is_disabled_by_default_for_perf_probe(self):
        old_value = os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_CACHE_READ", None)
        try:
            harness = _GridHarness()
            self.assertFalse(harness._thumbnail_persistent_cache_read_enabled())
        finally:
            if old_value is not None:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_CACHE_READ"] = old_value

    def test_persistent_thumbnail_cache_read_can_be_reenabled_with_env_flag(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_THUMB_CACHE_READ")
        os.environ["ONION_RESOURCE_BROWSER_THUMB_CACHE_READ"] = "1"
        try:
            harness = _GridHarness()
            self.assertTrue(harness._thumbnail_persistent_cache_read_enabled())
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_CACHE_READ", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_CACHE_READ"] = old_value

    def test_thumbnail_decode_cooldown_defaults_to_probe_value(self):
        old_value = os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS", None)
        try:
            harness = _GridHarness()
            self.assertEqual(harness._painted_thumbnail_decode_cooldown_ms(), 25)
        finally:
            if old_value is not None:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS"] = old_value

    def test_thumbnail_decode_cooldown_can_be_disabled_for_comparison(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS")
        os.environ["ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS"] = "0"
        try:
            harness = _GridHarness()
            harness._schedule_next_painted_thumbnail_decode_job()

            self.assertEqual(harness._painted_thumbnail_decode_cooldown_ms(), 0)
            self.assertEqual(harness._start_calls, 1)
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS"] = old_value

    def test_thumbnail_idle_delay_defaults_to_scroll_safe_probe_value(self):
        old_value = os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS", None)
        try:
            harness = _GridHarness()
            self.assertEqual(harness._painted_thumbnail_idle_delay_ms(), 180)
        finally:
            if old_value is not None:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS"] = old_value

    def test_thumbnail_idle_delay_can_be_tuned_for_comparison(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS")
        os.environ["ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS"] = "140"
        try:
            harness = _GridHarness()
            self.assertEqual(harness._painted_thumbnail_idle_delay_ms(), 140)
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS"] = old_value

    def test_item_hit_testing_and_render(self):
        browser = _FakeBrowser()
        host = ResourcePaintedGridHost(browser)
        host.resize(240, 220)
        entry = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        item = PaintedGridItem(
            entry=entry,
            key="d:/cards/a.png",
            thumb_key="thumb-key",
            thumb_spec="character_medium",
            rect=QRect(10, 10, 120, 180),
            thumb_rect=QRect(18, 18, 104, 130),
            title_rect=QRect(18, 154, 104, 20),
            subtitle_rect=QRect(18, 178, 104, 20),
            thumb_size_text="104x130",
        )

        host.set_items([item])

        self.assertIs(host.item_at(item.rect.center()), item)
        self.assertIsNone(host.item_at(QRect(160, 10, 20, 20).center()))
        pix = QPixmap(host.size())
        host.render(pix)
        self.assertFalse(pix.isNull())

    def test_duplicate_badge_render_does_not_leave_active_painter(self):
        browser = _FakeBrowser()
        host = ResourcePaintedGridHost(browser)
        host.resize(240, 220)
        entry = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
            duplicate_group_id="dup-1",
            duplicate_sha256="hash",
            duplicate_role="delete",
        )
        item = PaintedGridItem(
            entry=entry,
            key="d:/cards/a.png",
            thumb_key="thumb-key",
            thumb_spec="character_medium",
            rect=QRect(10, 10, 120, 180),
            thumb_rect=QRect(18, 18, 104, 130),
            title_rect=QRect(18, 154, 104, 20),
            subtitle_rect=QRect(18, 178, 104, 20),
            thumb_size_text="104x130",
        )

        host.set_items([item])
        pix = QPixmap(host.size())
        host.render(pix)

        self.assertFalse(pix.isNull())

    def test_rgba_preview_background_keeps_transparent_alpha(self):
        browser = _FakeBrowser()
        host = ResourcePaintedGridHost(browser)
        host.setProperty("rb_preview_bg", "rgba(244, 248, 255, 0.000)")

        color = _widget_color(host, "rb_preview_bg", "#f4f8ff")

        self.assertTrue(color.isValid())
        self.assertEqual(color.alpha(), 0)

    def test_pillow_preview_decode_returns_target_rgba(self):
        path = os.path.join(os.environ.get("TEMP", "."), "resource_browser_painted_loader_test.png")
        image = QImage(90, 120, QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        self.assertTrue(image.save(path))

        try:
            result = decode_painted_thumbnail_rgba(
                path=path,
                key="thumb-key",
                width=45,
                height=64,
                generation=3,
                session=5,
                background_color="#1f2029",
            )
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

        self.assertTrue(result.ok)
        self.assertEqual(result.key, "thumb-key")
        self.assertEqual((result.width, result.height), (45, 64))
        self.assertEqual((result.image_width, result.image_height), (90, 120))
        self.assertEqual(len(result.data), 45 * 64 * 4)

    def test_decode_result_updates_painted_cache(self):
        harness = _GridHarness()
        entry = ResourceBrowserEntry(
            path="D:/cards/a.png",
            title="a.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        item = PaintedGridItem(
            entry=entry,
            key="d:/cards/a.png",
            thumb_key="thumb-key",
            thumb_spec="character_small",
            rect=QRect(0, 0, 80, 120),
            thumb_rect=QRect(0, 0, 40, 50),
            title_rect=QRect(),
            subtitle_rect=QRect(),
            thumb_size_text="40x50",
        )
        harness.set_items([item])
        harness._painted_thumb_entry_by_key["thumb-key"] = entry
        result = PaintedThumbnailDecodeResult(
            path=entry.path,
            key="thumb-key",
            width=40,
            height=50,
            generation=3,
            session=5,
            data=bytes([255, 255, 255, 255]) * 40 * 50,
            image_width=80,
            image_height=100,
        )

        harness._on_painted_thumbnail_decode_result(result)

        self.assertIsInstance(harness._thumb_cache.get("thumb-key"), QPixmap)
        self.assertEqual((entry.image_width, entry.image_height), (80, 100))
        self.assertEqual(harness._store_entry_calls, 1)
        self.assertEqual(harness._stored[0][1], QSize(40, 50))
        self.assertTrue(harness._stored[0][2])

    def test_deleted_path_discards_pending_painted_thumbnail_work(self):
        harness = _GridHarness()
        entry = ResourceBrowserEntry(
            path="D:/cards/delete-me.png",
            title="delete-me.png",
            subtitle="KK角色卡",
            game="kk",
            file_type="character",
            item={},
        )
        harness._painted_thumb_queue.append((entry, QSize(40, 50), "d:/cards/delete-me.png|sig|40x50", 3, 5, 0))
        harness._painted_thumb_queued_keys.add("d:/cards/delete-me.png|sig|40x50")
        harness._painted_thumb_entry_by_key["d:/cards/delete-me.png|sig|40x50"] = entry
        harness._thumb_cache["d:/cards/delete-me.png|sig|40x50"] = QPixmap(1, 1)
        harness._painted_thumb_failed_keys = {"d:/cards/delete-me.png|sig|40x50"}

        harness._discard_thumbnail_work_for_deleted_paths(["D:/cards/delete-me.png"])

        self.assertEqual(len(harness._painted_thumb_queue), 0)
        self.assertEqual(harness._painted_thumb_queued_keys, set())
        self.assertEqual(harness._painted_thumb_entry_by_key, {})
        self.assertNotIn("d:/cards/delete-me.png|sig|40x50", harness._thumb_cache)
        self.assertEqual(harness._painted_thumb_failed_keys, set())

    def test_deleted_path_ignores_late_painted_decode_result(self):
        old_value = os.environ.get("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS")
        os.environ["ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS"] = "0"
        try:
            harness = _GridHarness()
            entry = ResourceBrowserEntry(
                path="D:/cards/delete-me.png",
                title="delete-me.png",
                subtitle="KK角色卡",
                game="kk",
                file_type="character",
                item={},
            )
            harness._painted_thumb_entry_by_key["thumb-key"] = entry
            harness._discard_thumbnail_work_for_deleted_paths(["D:/cards/delete-me.png"])
            result = PaintedThumbnailDecodeResult(
                path=entry.path,
                key="thumb-key",
                width=40,
                height=50,
                generation=3,
                session=harness._painted_thumb_session,
                data=bytes([255, 255, 255, 255]) * 40 * 50,
                image_width=80,
                image_height=100,
            )

            harness._painted_thumb_entry_by_key["thumb-key"] = entry
            harness._on_painted_thumbnail_decode_result(result)

            self.assertNotIn("thumb-key", harness._thumb_cache)
            self.assertEqual(harness._store_entry_calls, 0)
            self.assertEqual(harness._stored, [])
        finally:
            if old_value is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS"] = old_value

    def test_scroll_pause_clears_pending_thumbnail_work(self):
        harness = _GridHarness()
        service = ResourceThumbnailService()
        harness._thumbnail_service = service
        harness._painted_thumb_queue.append(("entry", QSize(1, 1), "thumb-key", 1, 1, 0))
        harness._painted_thumb_queued_keys.add("thumb-key")
        harness._painted_thumb_entry_by_key["thumb-key"] = object()
        service.request(ThumbnailDecodeRequest(
            path="missing.png",
            key="service-key",
            width=1,
            height=1,
            generation=1,
            session=1,
            background_color="#1f2029",
        ))
        session = harness._painted_thumb_session

        harness._pause_painted_thumbnail_loading_for_scroll()

        self.assertEqual(len(harness._painted_thumb_queue), 0)
        self.assertEqual(harness._painted_thumb_queued_keys, set())
        self.assertEqual(harness._painted_thumb_entry_by_key, {})
        self.assertEqual(service.queue_size(), 0)
        self.assertEqual(service.active_size(), 0)
        self.assertGreater(harness._painted_thumb_session, session)

    def test_thumbnail_service_decodes_outside_ui_thread(self):
        old_flag = os.environ.get("ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE")
        os.environ["ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE"] = "1"
        path = os.path.join(os.environ.get("TEMP", "."), "resource_browser_thumb_service_test.png")
        image = QImage(96, 144, QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        self.assertTrue(image.save(path))

        service = ResourceThumbnailService()
        results = []
        service.ready.connect(lambda result: (results.append(result), _app.quit()))
        try:
            accepted = service.request(ThumbnailDecodeRequest(
                path=path,
                key="service-thumb-key",
                width=48,
                height=72,
                generation=1,
                session=2,
                background_color="#1f2029",
            ))
            self.assertTrue(accepted)
            QTimer.singleShot(5000, _app.quit)
            _app.exec()
        finally:
            service.shutdown()
            if old_flag is None:
                os.environ.pop("ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE", None)
            else:
                os.environ["ONION_RESOURCE_BROWSER_RAW_THUMB_DECODE"] = old_flag
            try:
                os.remove(path)
            except OSError:
                pass

        self.assertTrue(results)
        self.assertTrue(results[0].ok)
        self.assertEqual((results[0].width, results[0].height), (48, 72))

    def test_thumbnail_service_ignores_stale_future_done(self):
        service = ResourceThumbnailService()
        emitted = []
        service.ready.connect(emitted.append)
        request = ThumbnailDecodeRequest(
            path="missing.png",
            key="stale-key",
            width=1,
            height=1,
            generation=1,
            session=1,
            background_color="#1f2029",
        )
        future = Future()
        future.set_result(SimpleNamespace(ok=True))

        service._handle_future_done(future, request)

        self.assertEqual(emitted, [])


if __name__ == "__main__":
    unittest.main()
