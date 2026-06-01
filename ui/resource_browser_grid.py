from __future__ import annotations

import os
import uuid
from collections import deque
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QWidget

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import (
    _entry_image_size,
    _image_size_text,
    _load_preview_pixmap,
    _path_key,
)
from ui.resource_browser_loading import _resource_browser_dict_item, _resource_browser_entry_from_item
from ui.resource_browser_models import ResourceBrowserEntry
from ui.resource_browser_widgets import ResourceCard


class ResourceBrowserGridMixin:
    def _dispose_grid_widget(self, widget: QWidget | None) -> None:
        if widget is None:
            return
        try:
            widget.hide()
        except RuntimeError:
            return
        try:
            widget.setParent(None)
        except RuntimeError:
            pass
        try:
            widget.deleteLater()
        except RuntimeError:
            pass

    def _reset_grid_scroll_if_requested(self) -> None:
        if not bool(getattr(self, "_reset_grid_scroll_on_rebuild", False)):
            return
        self._reset_grid_scroll_on_rebuild = False
        try:
            bar = self.scroll.verticalScrollBar()
            blocker = QSignalBlocker(bar)
            try:
                bar.setValue(0)
            finally:
                del blocker
        except RuntimeError:
            pass

    def _set_grid_updates_enabled(self, enabled: bool) -> None:
        for widget in (getattr(self, "scroll", None), getattr(self, "grid_host", None)):
            if widget is None:
                continue
            try:
                widget.setUpdatesEnabled(enabled)
            except RuntimeError:
                pass
        try:
            viewport = self.scroll.viewport()
            viewport.setUpdatesEnabled(enabled)
        except RuntimeError:
            pass

    def _clear_grid(self) -> None:
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        if hasattr(self, "_full_thumb_timer"):
            self._full_thumb_timer.stop()
        if hasattr(self, "_grid_timer"):
            self._grid_timer.stop()
        if hasattr(self, "_visible_grid_timer"):
            self._visible_grid_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._thumb_generation_total = 0
        self._thumb_generation_done = 0
        self._full_thumb_queue = deque()
        self._full_thumb_queued_keys = set()
        self._full_thumb_done_keys = set()
        self._full_thumb_index_query = {}
        self._full_thumb_index_offset = 0
        self._full_thumb_index_total = 0
        self._set_thumbnail_prewarm_active(False)
        self._grid_entries = []
        self._grid_rows = []
        self._grid_row_widgets = []
        self._grid_row_by_key = {}
        self._grid_top_spacer = None
        self._grid_bottom_spacer = None
        self._grid_row_height = 0
        self._grid_visible_start = -1
        self._grid_visible_end = -1
        self._grid_entry_index = 0
        self._grid_row_layout = None
        self._grid_row_width = 0
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            self._dispose_grid_widget(widget)
        self.cards.clear()

    def _new_grid_row(self, *, spacing: int | None = None, row_height: int | None = None) -> tuple[QWidget, QHBoxLayout]:
        widget = QWidget(self.grid_host)
        widget.setObjectName("ResourceBrowserGridRow")
        if row_height is not None:
            widget.setFixedHeight(row_height)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self._grid_spacing if spacing is None else spacing)
        return widget, layout

    def _rebuild_grid(self) -> None:
        self._set_grid_updates_enabled(False)
        try:
            self._reset_grid_scroll_if_requested()
            self._clear_grid()
            self._grid_available_width = max(320, self.scroll.viewport().width() - 8)
            self._grid_entries = list(self.filtered_entries)
            self._grid_rows = self._build_justified_rows(self._grid_entries)
            for row_index, (row, _spacing) in enumerate(self._grid_rows):
                for entry, _thumb_size in row:
                    self._grid_row_by_key[_path_key(entry.path)] = row_index
            self._grid_row_height = ResourceCard.card_height_for_thumb(max(72, int(self.thumb_width))) + self._grid_row_gap
            self._grid_top_spacer = QWidget(self.grid_host)
            self._grid_top_spacer.setFixedHeight(0)
            self._grid_bottom_spacer = QWidget(self.grid_host)
            self._grid_bottom_spacer.setFixedHeight(len(self._grid_rows) * self._grid_row_height)
            self.grid.addWidget(self._grid_top_spacer)
            self.grid.addWidget(self._grid_bottom_spacer)
            self._render_visible_grid(force=True)
            self._restart_full_thumbnail_prewarm()
        finally:
            self._set_grid_updates_enabled(True)
            try:
                self.grid_host.update()
                self.scroll.viewport().update()
            except RuntimeError:
                pass

    def _entry_aspect(self, entry: ResourceBrowserEntry) -> float:
        size = _entry_image_size(entry)
        width = max(1, int(size.width()))
        height = max(1, int(size.height()))
        return max(0.18, min(4.8, width / height))

    def _thumb_width_from_aspect(self, aspect: float) -> int:
        target_height = max(72, int(self.thumb_width))
        max_item_width = max(120, int(self._grid_available_width * 0.52))
        return max(48, min(max_item_width, int(round(target_height * aspect))))

    def _make_justified_row(
        self,
        items: list[tuple[ResourceBrowserEntry, int]],
        *,
        justify: bool,
    ) -> tuple[list[tuple[ResourceBrowserEntry, QSize]], int]:
        target_height = max(72, int(self.thumb_width))
        widths = [width for _entry, width in items]
        spacing = self._grid_spacing
        if justify and len(widths) > 1:
            used_width = sum(widths) + ResourceCard.chrome_width() * len(widths)
            spacing = max(self._grid_spacing, (self._grid_available_width - used_width) // (len(widths) - 1))
        return (
            [
                (entry, QSize(width, target_height))
                for entry, width in items
            ],
            spacing,
        )

    def _build_justified_rows(self, entries: list[ResourceBrowserEntry]) -> list[tuple[list[tuple[ResourceBrowserEntry, QSize]], int]]:
        if not entries:
            return []
        bucket_size = 24
        buckets: dict[int, list[tuple[ResourceBrowserEntry, int]]] = {}
        min_card_width = 48 + ResourceCard.chrome_width()
        max_bucket = 0
        for entry in entries:
            width = self._thumb_width_from_aspect(self._entry_aspect(entry))
            card_width = width + ResourceCard.chrome_width()
            bucket = max(0, card_width // bucket_size)
            buckets.setdefault(bucket, []).append((entry, width))
            max_bucket = max(max_bucket, bucket)

        remaining = len(entries)

        def pop_best(max_card_width: int | None = None) -> tuple[ResourceBrowserEntry, int] | None:
            nonlocal remaining, max_bucket
            if max_card_width is None:
                start = max_bucket
            else:
                start = min(max_bucket, max(0, max_card_width // bucket_size))
            for bucket in range(start, -1, -1):
                stack = buckets.get(bucket)
                skipped: list[tuple[ResourceBrowserEntry, int]] = []
                while stack:
                    entry, width = stack.pop()
                    card_width = width + ResourceCard.chrome_width()
                    if max_card_width is None or card_width <= max_card_width:
                        if skipped:
                            stack.extend(skipped)
                        remaining -= 1
                        if bucket == max_bucket and not stack:
                            while max_bucket > 0 and not buckets.get(max_bucket):
                                max_bucket -= 1
                        return entry, width
                    skipped.append((entry, width))
                if skipped:
                    buckets[bucket] = skipped
            return None

        raw_rows: list[list[tuple[ResourceBrowserEntry, int]]] = []
        while remaining > 0:
            first = pop_best()
            if first is None:
                break
            row = [first]
            used_width = first[1] + ResourceCard.chrome_width()
            while True:
                max_card_width = self._grid_available_width - used_width - self._grid_spacing
                if max_card_width < min_card_width:
                    break
                candidate = pop_best(max_card_width)
                if candidate is None:
                    break
                row.append(candidate)
                used_width += self._grid_spacing + candidate[1] + ResourceCard.chrome_width()
            raw_rows.append(row)

        rows: list[tuple[list[tuple[ResourceBrowserEntry, QSize]], int]] = []
        for index, row in enumerate(raw_rows):
            rows.append(self._make_justified_row(row, justify=index < len(raw_rows) - 1))
        return rows

    def _schedule_visible_grid_update(self) -> None:
        if not self._grid_rows:
            return
        if getattr(self, "_rendering_visible_grid", False):
            return
        if getattr(self, "_index_mode", False):
            self._maybe_load_more_index_entries()
        self._visible_grid_timer.start()

    def _restore_grid_scroll_value(self, value: int) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            target = min(max(0, int(value)), int(bar.maximum()))
            if target > 0 and bar.value() != target:
                bar.setValue(target)
        except RuntimeError:
            pass

    def _clear_visible_grid(self) -> None:
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        for widget in self._grid_row_widgets:
            self.grid.removeWidget(widget)
            self._dispose_grid_widget(widget)
        self._grid_row_widgets = []
        self.cards.clear()

    def _render_visible_grid(self, *, force: bool = False) -> None:
        if getattr(self, "_rendering_visible_grid", False):
            return
        if not self._grid_rows or self._grid_row_height <= 0:
            self._clear_visible_grid()
            if self._grid_top_spacer is not None:
                self._grid_top_spacer.setFixedHeight(0)
            if self._grid_bottom_spacer is not None:
                self._grid_bottom_spacer.setFixedHeight(0)
            return

        bar = self.scroll.verticalScrollBar()
        scroll_y = int(bar.value())
        viewport_height = max(1, self.scroll.viewport().height())
        buffer_rows = 8
        thumb_buffer_rows = 3
        start = max(0, scroll_y // self._grid_row_height - buffer_rows)
        end = min(
            len(self._grid_rows),
            (scroll_y + viewport_height) // self._grid_row_height + buffer_rows + 2,
        )
        thumb_start = max(0, scroll_y // self._grid_row_height - thumb_buffer_rows)
        thumb_end = min(
            len(self._grid_rows),
            (scroll_y + viewport_height) // self._grid_row_height + thumb_buffer_rows + 2,
        )
        thumb_center = (thumb_start + thumb_end) / 2.0
        if not force and start == self._grid_visible_start and end == self._grid_visible_end:
            return

        self._rendering_visible_grid = True
        blocker = QSignalBlocker(bar)
        try:
            self._grid_visible_start = start
            self._grid_visible_end = end
            self._clear_visible_grid()
            if self._grid_top_spacer is not None:
                self._grid_top_spacer.setFixedHeight(start * self._grid_row_height)
            if self._grid_bottom_spacer is not None:
                self._grid_bottom_spacer.setFixedHeight(max(0, (len(self._grid_rows) - end) * self._grid_row_height))

            appended_cards: list[tuple[int, ResourceCard]] = []
            insert_at = max(1, self.grid.count() - 1)
            for index in range(start, end):
                row, spacing = self._grid_rows[index]
                row_widget, row_layout = self._new_grid_row(spacing=spacing, row_height=self._grid_row_height)
                for entry, thumb_size in row:
                    card = ResourceCard(entry, thumb_size, self.grid_host)
                    card.clicked.connect(self._handle_card_clicked)
                    card.contextRequested.connect(self._show_card_context_menu)
                    card.drag_paths_provider = self._card_drag_paths
                    card.set_selected(_path_key(entry.path) in self.selected_entry_keys)
                    self.cards.append(card)
                    if not self._apply_cached_thumbnail(card) and thumb_start <= index < thumb_end:
                        appended_cards.append((index, card))
                    row_layout.addWidget(card, 0, Qt.AlignmentFlag.AlignTop)
                row_layout.addStretch(1)
                self.grid.insertWidget(insert_at, row_widget)
                self._grid_row_widgets.append(row_widget)
                insert_at += 1

            appended_cards.sort(key=lambda item: abs(item[0] - thumb_center))
            self._queue_thumbnail_cards([card for _row, card in appended_cards])
            if appended_cards and not self._thumb_timer.isActive():
                self._thumb_timer.start()
        finally:
            del blocker
            self._rendering_visible_grid = False
        if scroll_y > 0:
            QTimer.singleShot(0, lambda value=scroll_y: self._restore_grid_scroll_value(value))

    def _append_grid_batch(self) -> None:
        self._render_visible_grid(force=True)

    def _thumbnail_cache_key(self, card: ResourceCard) -> str:
        size = card.preview.size()
        return self._thumbnail_cache_key_for_entry(card.entry, size)

    def _thumbnail_cache_key_for_entry(self, entry: ResourceBrowserEntry, size: QSize) -> str:
        signature = self._thumbnail_file_signature(entry.path)
        return f"{_path_key(entry.path)}|{signature}|{size.width()}x{size.height()}"

    def _thumbnail_file_signature(self, path: str | Path) -> str:
        try:
            file_size, mtime_ns = rb_cache.file_signature(path)
            return f"{int(file_size)}:{int(mtime_ns)}"
        except Exception:
            return "missing"

    def _remember_thumb_pixmap(self, key: str, pix: QPixmap) -> None:
        if not key or pix.isNull():
            return
        self._thumb_cache[key] = pix
        if len(self._thumb_cache) > 700:
            for old_key in list(self._thumb_cache.keys())[:100]:
                self._thumb_cache.pop(old_key, None)

    def _save_thumbnail_atomic(self, pix: QPixmap, thumb_path: str | Path) -> bool:
        target = Path(thumb_path)
        tmp = target.with_name(f"{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not pix.save(str(tmp), "PNG"):
                return False
            os.replace(str(tmp), str(target))
            return True
        except Exception:
            return False
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass

    def _load_persistent_thumbnail(self, card: ResourceCard) -> QPixmap:
        return self._load_persistent_thumbnail_for_entry(card.entry, card.preview.size())

    def _load_persistent_thumbnail_for_entry(self, entry: ResourceBrowserEntry, size: QSize) -> QPixmap:
        if self._resource_cache_conn is None:
            return QPixmap()
        try:
            persistent_thumb = rb_cache.get_thumbnail_path(
                self._resource_cache_conn,
                entry.path,
                size.width(),
                size.height(),
            )
        except Exception:
            persistent_thumb = ""
        if not persistent_thumb:
            return QPixmap()
        pix = QPixmap(persistent_thumb)
        if pix.isNull():
            try:
                rb_cache.delete_thumbnail_path(
                    self._resource_cache_conn,
                    entry.path,
                    size.width(),
                    size.height(),
                )
            except Exception:
                pass
        return pix

    def _store_generated_thumbnail(self, entry: ResourceBrowserEntry, size: QSize, pix: QPixmap) -> None:
        if pix.isNull() or self._resource_cache_conn is None:
            return
        try:
            thumb_path = rb_cache.new_thumbnail_path(
                entry.path,
                size.width(),
                size.height(),
                self._resource_thumbnail_dir,
            )
            if self._save_thumbnail_atomic(pix, thumb_path):
                rb_cache.put_thumbnail_path(
                    self._resource_cache_conn,
                    entry.path,
                    size.width(),
                    size.height(),
                    thumb_path,
                )
        except Exception:
            pass

    def _store_entry_image_record(self, entry: ResourceBrowserEntry) -> None:
        if self._resource_cache_conn is None or not (entry.image_width or entry.image_height):
            return
        try:
            rb_cache.put_file_record(
                self._resource_cache_conn,
                entry.path,
                width=entry.image_width,
                height=entry.image_height,
                image_size=entry.image_size,
                palette=entry.palette_hex,
                resource_type=entry.cached_resource_type,
            )
        except Exception:
            pass

    def _apply_cached_thumbnail(self, card: ResourceCard) -> bool:
        key = self._thumbnail_cache_key(card)
        pix = self._thumb_cache.get(key)
        if isinstance(pix, QPixmap) and pix.isNull():
            self._thumb_cache.pop(key, None)
            pix = None
        if not isinstance(pix, QPixmap):
            pix = self._load_persistent_thumbnail(card)
            if not pix.isNull():
                self._remember_thumb_pixmap(key, pix)
        if isinstance(pix, QPixmap) and not pix.isNull():
            if card.entry.image_size:
                card.size_label.setText(card.entry.image_size)
            card.set_thumbnail(pix)
            return True
        return False

    def _start_thumbnail_loading(self) -> None:
        self._thumb_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._thumb_generation_total = 0
        self._thumb_generation_done = 0
        self._queue_thumbnail_cards(self.cards)
        self._load_thumbnail_batch()

    def _queue_thumbnail_cards(self, cards: list[ResourceCard]) -> None:
        live_ids = {id(card) for card in self.cards}
        self._thumb_queue = deque(card for card in self._thumb_queue if id(card) in live_ids and card.parent() is not None)
        self._thumb_queued_keys = {
            self._thumbnail_cache_key(card)
            for card in self._thumb_queue
            if id(card) in live_ids and card.parent() is not None
        }
        for card in cards:
            if card.parent() is None:
                continue
            key = self._thumbnail_cache_key(card)
            if key in self._thumb_queued_keys:
                continue
            self._thumb_queue.append(card)
            self._thumb_queued_keys.add(key)
            self._thumb_generation_total = int(getattr(self, "_thumb_generation_total", 0) or 0) + 1
        if self._thumb_queue:
            return

    def _clear_visible_thumbnail_status_if_done(self) -> None:
        return

    def _set_thumbnail_prewarm_active(self, active: bool) -> None:
        self.thumbnail_prewarm_active = bool(active)
        if not active:
            clear_status = getattr(self, "_clear_browser_title_status", None)
            if callable(clear_status):
                clear_status(source="thumbnail")
                clear_status(source="thumbnail_visible")

    def _full_thumb_queue_key(self, entry: ResourceBrowserEntry, size: QSize) -> str:
        return f"{_path_key(entry.path)}|{int(size.width())}x{int(size.height())}"

    def _restart_full_thumbnail_prewarm(self) -> None:
        if self._resource_cache_conn is None:
            if hasattr(self, "_full_thumb_timer"):
                self._full_thumb_timer.stop()
            self._full_thumb_queue = deque()
            self._full_thumb_queued_keys = set()
            self._full_thumb_done_keys = set()
            self._full_thumb_index_query = {}
            self._full_thumb_index_offset = 0
            self._full_thumb_index_total = 0
            self._set_thumbnail_prewarm_active(False)
            return
        self._full_thumb_timer.stop()
        self._full_thumb_queue = deque()
        self._full_thumb_queued_keys = set()
        self._full_thumb_done_keys = set()
        for row, _spacing in getattr(self, "_grid_rows", []):
            for entry, size in row:
                key = self._full_thumb_queue_key(entry, size)
                if key in self._full_thumb_queued_keys or key in self._full_thumb_done_keys:
                    continue
                self._full_thumb_queue.append((entry, size, key))
                self._full_thumb_queued_keys.add(key)
        self._prepare_full_index_thumbnail_prewarm()
        if self._full_thumb_queue or self._full_thumb_index_query:
            self._set_thumbnail_prewarm_active(True)
            self._full_thumb_timer.start()
        else:
            self._set_thumbnail_prewarm_active(False)

    def _prepare_full_index_thumbnail_prewarm(self) -> None:
        self._full_thumb_index_query = {}
        self._full_thumb_index_offset = 0
        self._full_thumb_index_total = 0
        if not getattr(self, "_index_mode", False) or getattr(self, "_index_cache_conn", None) is None:
            return
        roots = self._index_query_roots() if hasattr(self, "_index_query_roots") else []
        if not roots:
            return
        query_getter = getattr(self, "_index_query_for_current_filter", None)
        query = query_getter() if callable(query_getter) else None
        if isinstance(query, dict):
            query = dict(query)
            query.pop("limit", None)
            query.pop("offset", None)
        else:
            query = {}
            if len(roots) > 1:
                query["roots"] = roots
            else:
                query["root"] = roots[0]
        try:
            total = rb_cache.count_resource_index(self._index_cache_conn, **query)
        except Exception:
            total = int(getattr(self, "_index_total_count", 0) or 0)
        if total <= 0:
            return
        self._full_thumb_index_query = query
        self._full_thumb_index_offset = 0
        self._full_thumb_index_total = total

    def _queue_more_full_index_thumbnails(self) -> bool:
        if not self._full_thumb_index_query or self._index_cache_conn is None:
            return False
        if self._full_thumb_index_offset >= self._full_thumb_index_total:
            self._full_thumb_index_query = {}
            return False
        query = dict(self._full_thumb_index_query)
        query["limit"] = 500
        query["offset"] = self._full_thumb_index_offset
        query["include_total"] = False
        try:
            page = rb_cache.query_resource_index_page(self._index_cache_conn, **query)
        except Exception:
            self._full_thumb_index_query = {}
            return False
        raw_items = list(page.get("items") or [])
        if "total" in page:
            self._full_thumb_index_total = int(page.get("total", self._full_thumb_index_total) or self._full_thumb_index_total)
        if not raw_items:
            self._full_thumb_index_query = {}
            return False
        self._full_thumb_index_offset += len(raw_items)
        queued = False
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            entry = _resource_browser_entry_from_item(_resource_browser_dict_item(raw), self._resource_cache_conn)
            if entry is None:
                continue
            size = QSize(self._thumb_width_from_aspect(self._entry_aspect(entry)), max(72, int(self.thumb_width)))
            key = self._full_thumb_queue_key(entry, size)
            if (
                key in self._full_thumb_done_keys
                or key in self._full_thumb_queued_keys
            ):
                continue
            self._full_thumb_queue.append((entry, size, key))
            self._full_thumb_queued_keys.add(key)
            queued = True
        if self._full_thumb_index_offset >= self._full_thumb_index_total:
            self._full_thumb_index_query = {}
        return queued

    def _load_full_thumbnail_batch(self) -> None:
        if self._resource_cache_conn is None:
            self._full_thumb_queue = deque()
            self._full_thumb_queued_keys = set()
            self._full_thumb_timer.stop()
            self._set_thumbnail_prewarm_active(False)
            return
        if not self._full_thumb_queue:
            self._queue_more_full_index_thumbnails()
        queued_before = len(self._full_thumb_queue)
        done_before = len(self._full_thumb_done_keys)
        total_estimate = max(
            done_before + queued_before,
            done_before + queued_before + int(getattr(self, "_full_thumb_index_total", 0) or 0) - int(getattr(self, "_full_thumb_index_offset", 0) or 0),
        )
        batch_size = 1
        loaded = 0
        while self._full_thumb_queue and loaded < batch_size:
            entry, size, queue_key = self._full_thumb_queue.popleft()
            self._full_thumb_queued_keys.discard(queue_key)
            if not Path(entry.path).is_file():
                self._full_thumb_done_keys.add(queue_key)
                continue
            key = self._thumbnail_cache_key_for_entry(entry, size)
            cached_pix = self._thumb_cache.get(key)
            if isinstance(cached_pix, QPixmap) and not cached_pix.isNull():
                self._full_thumb_done_keys.add(queue_key)
                continue
            pix = self._load_persistent_thumbnail_for_entry(entry, size)
            if pix.isNull():
                if total_estimate > 0:
                    self._set_thumbnail_prewarm_active(True)
                if not entry.image_size:
                    entry.image_size = _image_size_text(entry.path)
                pix = _load_preview_pixmap(entry.path, size)
                self._store_generated_thumbnail(entry, size, pix)
                self._store_entry_image_record(entry)
            if not pix.isNull():
                self._remember_thumb_pixmap(key, pix)
            self._full_thumb_done_keys.add(queue_key)
            loaded += 1
        if self._full_thumb_queue or self._full_thumb_index_query:
            self._full_thumb_timer.start()
        else:
            self._full_thumb_timer.stop()
            self._set_thumbnail_prewarm_active(False)

    def _load_thumbnail_batch(self) -> None:
        batch_size = 1
        loaded = 0
        while self._thumb_queue and loaded < batch_size:
            card = self._thumb_queue.popleft()
            key = self._thumbnail_cache_key(card)
            self._thumb_queued_keys.discard(key)
            if card.parent() is None or card not in self.cards:
                continue
            pix = self._thumb_cache.get(key)
            if isinstance(pix, QPixmap) and pix.isNull():
                self._thumb_cache.pop(key, None)
                pix = None
            if not isinstance(pix, QPixmap):
                self._thumb_generation_done = int(getattr(self, "_thumb_generation_done", 0) or 0) + 1
                if not card.entry.image_size:
                    card.entry.image_size = _image_size_text(card.entry.path)
                    card.size_label.setText(card.entry.image_size or " ")
                pix = self._load_persistent_thumbnail(card)
                if pix.isNull():
                    pix = _load_preview_pixmap(card.entry.path, card.preview.size())
                    self._store_generated_thumbnail(card.entry, card.preview.size(), pix)
                self._store_entry_image_record(card.entry)
                self._remember_thumb_pixmap(key, pix)
            elif card.entry.image_size:
                card.size_label.setText(card.entry.image_size)
            card.set_thumbnail(pix)
            loaded += 1
        if self._thumb_queue:
            self._thumb_timer.start()
        else:
            self._thumb_timer.stop()
            self._clear_visible_thumbnail_status_if_done()


