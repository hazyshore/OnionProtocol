from __future__ import annotations

import os
import uuid
from collections import deque
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QWidget

from core.koi_loader import resource_browser_cache as rb_cache
from ui.pages.koi_card_manage_scan_worker import _MANAGE_THUMB_BASE_HEIGHT
from ui.resource_browser_image_utils import (
    _entry_image_size,
    _image_size_text,
    _load_preview_pixmap,
    _path_key,
)
from ui.resource_browser_density import index_grid_landscape_thumb_size, index_grid_thumb_metrics
from ui.resource_browser_loading import _resource_browser_dict_item, _resource_browser_entry_from_item
from ui.resource_browser_models import ResourceBrowserEntry
from ui.resource_browser_virtual_grid import GridScrollAnchor, scroll_value_for_anchor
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
        if hasattr(self, "_grid_timer"):
            self._grid_timer.stop()
        if hasattr(self, "_visible_grid_timer"):
            self._visible_grid_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._thumb_generation_total = 0
        self._thumb_generation_done = 0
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
        self._index_grid_columns = 1
        self._index_grid_card_width = 0
        self._index_grid_thumb_size_cache = QSize()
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
            if self._index_virtual_grid_enabled():
                self._rebuild_index_virtual_grid()
                return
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

    def _thumb_width_for_height(self, aspect: float, height: int) -> int:
        return max(48, min(680, int(round(max(1, int(height)) * aspect))))

    def _index_virtual_grid_enabled(self) -> bool:
        return bool(getattr(self, "_index_mode", False)) and getattr(self, "_resource_index_window", None) is not None

    def _index_grid_thumb_size(self) -> QSize:
        size = getattr(self, "_index_grid_thumb_size_cache", QSize())
        if isinstance(size, QSize) and size.isValid() and size.width() > 0 and size.height() > 0:
            return QSize(size)
        base = max(72, int(self.thumb_width))
        return QSize(base, int(base * 1.42))

    def _entry_uses_landscape_thumb(self, entry: ResourceBrowserEntry) -> bool:
        file_type = str(getattr(entry, "file_type", "") or "").strip().lower()
        if file_type == "scene":
            return True
        return self._entry_aspect(entry) >= 1.35

    def _index_grid_thumb_size_for_entry(self, entry: ResourceBrowserEntry) -> QSize:
        size = self._index_grid_thumb_size()
        if not self._entry_uses_landscape_thumb(entry):
            return size
        width, height = index_grid_landscape_thumb_size(size.width(), self._entry_aspect(entry))
        return QSize(width, height)

    def _index_grid_metrics(self) -> tuple[int, int, int]:
        available = max(1, int(getattr(self, "_grid_available_width", 0) or 0))
        target_columns = max(1, int(getattr(self, "_index_grid_target_columns", 5) or 5))
        columns, thumb_width, thumb_height = index_grid_thumb_metrics(
            available_width=available,
            target_columns=target_columns,
            spacing=self._grid_spacing,
            chrome_width=ResourceCard.chrome_width(),
        )
        thumb = QSize(thumb_width, thumb_height)
        self._index_grid_thumb_size_cache = thumb
        card_width = int(thumb.width()) + ResourceCard.chrome_width()
        row_height = ResourceCard.card_height_for_thumb(thumb.height()) + self._grid_row_gap
        return int(columns), int(card_width), int(row_height)

    def _rebuild_index_virtual_grid(self) -> None:
        columns, card_width, row_height = self._index_grid_metrics()
        self._index_grid_columns = columns
        self._index_grid_card_width = card_width
        self._grid_row_height = row_height
        total = max(0, int(getattr(self, "_index_total_count", 0) or 0))
        row_count = (total + columns - 1) // columns if total > 0 else 0
        self._grid_rows = [([], self._grid_spacing)] * row_count
        self._grid_row_by_key = {}
        self._grid_top_spacer = QWidget(self.grid_host)
        self._grid_top_spacer.setFixedHeight(0)
        self._grid_bottom_spacer = QWidget(self.grid_host)
        self._grid_bottom_spacer.setFixedHeight(row_count * row_height)
        self.grid.addWidget(self._grid_top_spacer)
        self.grid.addWidget(self._grid_bottom_spacer)
        self._render_visible_grid(force=True)
        self._schedule_index_grid_prefetch()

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
        raw_rows: list[list[tuple[ResourceBrowserEntry, int]]] = []
        row: list[tuple[ResourceBrowserEntry, int]] = []
        used_width = 0
        for entry in entries:
            width = self._thumb_width_from_aspect(self._entry_aspect(entry))
            card_width = width + ResourceCard.chrome_width()
            next_width = card_width if not row else used_width + self._grid_spacing + card_width
            if row and next_width > self._grid_available_width:
                raw_rows.append(row)
                row = []
                used_width = 0
            row.append((entry, width))
            used_width = card_width if used_width <= 0 else used_width + self._grid_spacing + card_width
        if row:
            raw_rows.append(row)

        rows: list[tuple[list[tuple[ResourceBrowserEntry, QSize]], int]] = []
        for index, row in enumerate(raw_rows):
            rows.append(self._make_justified_row(row, justify=index < len(raw_rows) - 1))
        return rows

    def _on_grid_scroll_value_changed(self, *_args) -> None:
        self._grid_scroll_active = True
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        if hasattr(self, "_grid_scroll_idle_timer"):
            self._grid_scroll_idle_timer.start()
        self._schedule_visible_grid_update()

    def _schedule_visible_grid_update(self) -> None:
        if not self._grid_rows:
            return
        if getattr(self, "_rendering_visible_grid", False):
            return
        self._visible_grid_timer.start()

    def _finish_grid_scroll_interaction(self) -> None:
        self._grid_scroll_active = False
        self._render_visible_grid(force=True)
        self._schedule_index_grid_prefetch()

    def _schedule_index_grid_prefetch(self) -> None:
        if not self._index_virtual_grid_enabled():
            return
        if getattr(self, "_grid_scroll_active", False):
            return
        timer = getattr(self, "_index_prefetch_timer", None)
        if timer is not None:
            timer.start()

    def _prefetch_index_grid_window(self) -> None:
        if not self._index_virtual_grid_enabled() or getattr(self, "_grid_scroll_active", False):
            return
        total = max(0, int(getattr(self, "_index_total_count", 0) or 0))
        columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
        row_count = (total + columns - 1) // columns if total > 0 else 0
        if row_count <= 0:
            return
        visible_start = max(0, int(getattr(self, "_grid_visible_start", 0) or 0))
        visible_end = max(visible_start + 1, int(getattr(self, "_grid_visible_end", visible_start + 1) or visible_start + 1))
        visible_rows = max(1, visible_end - visible_start)
        prefetch_rows = max(12, visible_rows * 3)
        start_row = max(0, visible_start - prefetch_rows)
        end_row = min(row_count, visible_end + prefetch_rows)
        first_index = start_row * columns
        count = max(0, min(total, end_row * columns) - first_index)
        if count <= 0:
            return
        self._index_window_prefetch(first_index, count)
        self._render_visible_grid(force=True)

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
        if self._index_virtual_grid_enabled():
            self._render_visible_index_grid(force=force)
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
        allow_thumbnail_queue = not bool(getattr(self, "_grid_scroll_active", False))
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
                    if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
                        continue
                    card = ResourceCard(entry, thumb_size, self.grid_host)
                    card.clicked.connect(self._handle_card_clicked)
                    card.contextRequested.connect(self._show_card_context_menu)
                    card.drag_paths_provider = self._card_drag_paths
                    card.set_selected(_path_key(entry.path) in self.selected_entry_keys)
                    self.cards.append(card)
                    if not self._apply_cached_thumbnail(card) and allow_thumbnail_queue and thumb_start <= index < thumb_end:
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

    def _render_visible_index_grid(self, *, force: bool = False) -> None:
        if getattr(self, "_rendering_visible_grid", False):
            return
        total = max(0, int(getattr(self, "_index_total_count", 0) or 0))
        columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
        if total <= 0 or row_height <= 0:
            self._clear_visible_grid()
            if self._grid_top_spacer is not None:
                self._grid_top_spacer.setFixedHeight(0)
            if self._grid_bottom_spacer is not None:
                self._grid_bottom_spacer.setFixedHeight(0)
            return

        row_count = (total + columns - 1) // columns
        bar = self.scroll.verticalScrollBar()
        scroll_y = int(bar.value())
        viewport_height = max(1, self.scroll.viewport().height())
        buffer_rows = 8
        thumb_buffer_rows = 3
        start = max(0, scroll_y // row_height - buffer_rows)
        end = min(row_count, (scroll_y + viewport_height) // row_height + buffer_rows + 2)
        thumb_start = max(0, scroll_y // row_height - thumb_buffer_rows)
        thumb_end = min(row_count, (scroll_y + viewport_height) // row_height + thumb_buffer_rows + 2)
        thumb_center = (thumb_start + thumb_end) / 2.0
        allow_thumbnail_queue = not bool(getattr(self, "_grid_scroll_active", False))
        if not force and start == self._grid_visible_start and end == self._grid_visible_end:
            return

        first_index = start * columns
        last_index = min(total, end * columns)
        if getattr(self, "_grid_scroll_active", False):
            indexed_entries = self._index_window_cached_indexed_entries(first_index, max(0, last_index - first_index))
        else:
            indexed_entries = self._index_window_indexed_entries(first_index, max(0, last_index - first_index))
        entries_by_offset = {index: entry for index, entry in indexed_entries}
        default_thumb_size = self._index_grid_thumb_size()

        self._rendering_visible_grid = True
        blocker = QSignalBlocker(bar)
        try:
            self._grid_visible_start = start
            self._grid_visible_end = end
            self._clear_visible_grid()
            self._grid_row_by_key = {}
            if self._grid_top_spacer is not None:
                self._grid_top_spacer.setFixedHeight(start * row_height)
            if self._grid_bottom_spacer is not None:
                self._grid_bottom_spacer.setFixedHeight(max(0, (row_count - end) * row_height))

            appended_cards: list[tuple[int, ResourceCard]] = []
            insert_at = max(1, self.grid.count() - 1)
            for row_index in range(start, end):
                row_widget, row_layout = self._new_grid_row(spacing=self._grid_spacing, row_height=row_height)
                for column in range(columns):
                    entry_index = row_index * columns + column
                    if entry_index >= total:
                        break
                    entry = entries_by_offset.get(entry_index)
                    if entry is None:
                        continue
                    if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
                        continue
                    self._grid_row_by_key[_path_key(entry.path)] = row_index
                    thumb_size = self._index_grid_thumb_size_for_entry(entry) if entry is not None else default_thumb_size
                    card = ResourceCard(entry, thumb_size, self.grid_host)
                    card.clicked.connect(self._handle_card_clicked)
                    card.contextRequested.connect(self._show_card_context_menu)
                    card.drag_paths_provider = self._card_drag_paths
                    card.set_selected(_path_key(entry.path) in self.selected_entry_keys)
                    self.cards.append(card)
                    if not self._apply_cached_thumbnail(card) and allow_thumbnail_queue and thumb_start <= row_index < thumb_end:
                        appended_cards.append((row_index, card))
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
        return f"{_path_key(entry.path)}|{signature}|{size.width()}x{size.height()}|bg:{self._preview_background_color().lower()}"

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

    def _capture_grid_scroll_anchor(self) -> GridScrollAnchor:
        try:
            bar = self.scroll.verticalScrollBar()
            scroll_y = int(bar.value())
        except RuntimeError:
            return GridScrollAnchor()
        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
        if row_height <= 0:
            return GridScrollAnchor(scroll_value=scroll_y)
        rows = list(getattr(self, "_grid_rows", []) or [])
        if not rows:
            return GridScrollAnchor(scroll_value=scroll_y)
        row_index = min(max(0, scroll_y // row_height), max(0, len(rows) - 1))
        if self._index_virtual_grid_enabled():
            columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
            keys = self._index_window_key_range(row_index * columns, columns)
            key = keys[0] if keys else ""
            return GridScrollAnchor(
                key=key,
                row_index=row_index,
                offset_px=scroll_y - row_index * row_height,
                scroll_value=scroll_y,
            )
        key = ""
        for index in range(row_index, min(len(rows), row_index + 3)):
            row, _spacing = rows[index]
            if row:
                key = _path_key(row[0][0].path)
                row_index = index
                break
        if not key:
            for index in range(max(0, row_index - 3), row_index):
                row, _spacing = rows[index]
                if row:
                    key = _path_key(row[0][0].path)
                    row_index = index
                    break
        return GridScrollAnchor(
            key=key,
            row_index=row_index,
            offset_px=scroll_y - row_index * row_height,
            scroll_value=scroll_y,
        )

    def _restore_grid_scroll_anchor(self, anchor: GridScrollAnchor | None) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
        except RuntimeError:
            return
        value = scroll_value_for_anchor(
            anchor,
            getattr(self, "_grid_row_by_key", {}) or {},
            int(getattr(self, "_grid_row_height", 0) or 0),
            int(bar.maximum()),
        )
        if self._index_virtual_grid_enabled() and anchor is not None and str(getattr(anchor, "key", "") or ""):
            index = self._index_window_index_for_key(str(anchor.key))
            columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
            row_height = int(getattr(self, "_grid_row_height", 0) or 0)
            if index is not None and row_height > 0:
                value = min(max(0, int(index // columns) * row_height + int(anchor.offset_px)), int(bar.maximum()))
        if value <= 0 and (anchor is None or int(getattr(anchor, "scroll_value", 0) or 0) <= 0):
            return
        self._restore_grid_scroll_value(value)

    def _schedule_grid_anchor_restore(self, anchor: GridScrollAnchor | None) -> None:
        if anchor is None:
            return
        for delay in (0, 35, 120):
            QTimer.singleShot(delay, lambda value=anchor: self._restore_grid_scroll_anchor(value))

    def _rebuild_grid_preserving_anchor(self, anchor: GridScrollAnchor | None = None) -> None:
        if anchor is None:
            anchor = self._capture_grid_scroll_anchor()
        self._rebuild_grid()
        self._schedule_grid_anchor_restore(anchor)

    def _fit_thumbnail_to_canvas(self, pix: QPixmap, size: QSize) -> QPixmap:
        if pix.isNull() or not size.isValid():
            return pix
        if pix.size() == size:
            return pix
        out = QPixmap(size)
        out.fill(Qt.GlobalColor.transparent)
        scaled = pix.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter = QPainter(out)
        try:
            x = (size.width() - scaled.width()) // 2
            y = (size.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        finally:
            painter.end()
        return out

    def _load_persistent_thumbnail(self, card: ResourceCard) -> QPixmap:
        return self._load_persistent_thumbnail_for_entry(card.entry, card.preview.size())

    def _load_persistent_thumbnail_for_entry(self, entry: ResourceBrowserEntry, size: QSize) -> QPixmap:
        if self._resource_cache_conn is None:
            return QPixmap()
        if self._preview_background_color().lower() != "#1f2029":
            return QPixmap()
        lookup_size = QSize(size)
        try:
            persistent_thumb = rb_cache.get_thumbnail_path(
                self._resource_cache_conn,
                entry.path,
                lookup_size.width(),
                lookup_size.height(),
            )
        except Exception:
            persistent_thumb = ""
        if not persistent_thumb:
            standard_size = QSize(
                self._thumb_width_for_height(self._entry_aspect(entry), _MANAGE_THUMB_BASE_HEIGHT),
                _MANAGE_THUMB_BASE_HEIGHT,
            )
            if standard_size != lookup_size:
                try:
                    persistent_thumb = rb_cache.get_thumbnail_path(
                        self._resource_cache_conn,
                        entry.path,
                        standard_size.width(),
                        standard_size.height(),
                    )
                    lookup_size = standard_size if persistent_thumb else lookup_size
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
                    lookup_size.width(),
                    lookup_size.height(),
                )
            except Exception:
                pass
        elif pix.size() != size:
            pix = self._fit_thumbnail_to_canvas(pix, size)
        return pix

    def _store_generated_thumbnail(self, entry: ResourceBrowserEntry, size: QSize, pix: QPixmap) -> None:
        if pix.isNull() or self._resource_cache_conn is None:
            return
        if self._preview_background_color().lower() != "#1f2029":
            return
        standard_size = QSize(
            self._thumb_width_for_height(self._entry_aspect(entry), _MANAGE_THUMB_BASE_HEIGHT),
            _MANAGE_THUMB_BASE_HEIGHT,
        )
        if size != standard_size:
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
                    pix = _load_preview_pixmap(
                        card.entry.path,
                        card.preview.size(),
                        background_color=self._preview_background_color(),
                    )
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


