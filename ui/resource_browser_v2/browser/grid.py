# 卡片浏览器网格 mixin：负责虚拟网格布局、滚动、命中测试和选择呈现。
from __future__ import annotations


from app.i18n import tr
import os
import time
import uuid
from collections import deque
from pathlib import Path

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QWidget

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.indexing.scan_worker import _MANAGE_THUMB_BASE_HEIGHT
from ui.resource_browser_v2.browser.card_source import IndexCardSource, MemoryCardSource
from ui.resource_browser_v2.browser.grid_layout import (
    CardGridLayoutEngine,
    CardLayoutItem,
    aspect_from_dims,
    build_uniform_index_rows,
    row_plans_to_legacy_index,
    row_plans_to_legacy_memory,
    thumb_width_for_aspect,
    thumb_width_for_height,
)
from ui.resource_browser_v2.browser.grid_metrics import GridMetricRecorder
from ui.resource_browser_v2.browser.image_utils import (
    _entry_image_size,
    _image_size_text,
    _load_preview_pixmap,
    _path_key,
)
from ui.resource_browser_v2.browser.loading import _resource_browser_dict_item, _resource_browser_entry_from_item
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.painted_grid import PaintedGridItem, ResourcePaintedGridHost
from ui.resource_browser_v2.browser.scroll_coordinator import GridScrollCoordinator
from ui.resource_browser_v2.browser.thumbnail_service import ResourceThumbnailService, ThumbnailDecodeRequest
from ui.resource_browser_v2.browser.thumbnail_pipeline import (
    cached_thumb_pixmap,
    rebuild_thumbnail_queue,
    remember_thumb_pixmap,
)
from ui.resource_browser_v2.browser.virtual_grid import GridScrollAnchor, scroll_value_for_anchor, visible_grid_window
from ui.resource_browser_v2.browser.widgets import ResourceCard, ResourcePlaceholderCard


_INDEX_PRECISE_LAYOUT_LIMIT = 5000


# 这个类块封装资源浏览器网格Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserGridMixin:
    # 这个函数块负责处理滚动coordinator，服务浏览器网格、侧栏或详情的当前运行路径。
    def _scroll_coordinator(self) -> GridScrollCoordinator:
        coordinator = getattr(self, "_grid_scroll_coordinator", None)
        if not isinstance(coordinator, GridScrollCoordinator):
            coordinator = GridScrollCoordinator(
                last_value=int(getattr(self, "_grid_last_scroll_value", 0) or 0),
                generation=int(getattr(self, "_grid_scroll_generation", 0) or 0),
            )
            self._grid_scroll_coordinator = coordinator
        return coordinator

    # 这个函数块负责处理指标，服务浏览器网格、侧栏或详情的当前运行路径。
    def _metrics(self) -> GridMetricRecorder:
        metrics = getattr(self, "_grid_metrics", None)
        if not isinstance(metrics, GridMetricRecorder):
            metrics = GridMetricRecorder()
            self._grid_metrics = metrics
        return metrics

    # 这个函数块负责同步滚动coordinatorattrs状态，保持浏览器视图和索引缓存一致。
    def _sync_scroll_coordinator_attrs(self) -> None:
        coordinator = self._scroll_coordinator()
        self._grid_last_scroll_value = int(coordinator.last_value)
        self._grid_scroll_generation = int(coordinator.generation)
        self._grid_scroll_direction = int(coordinator.direction)
        self._grid_scroll_active = bool(coordinator.active)

    # 这个函数块负责释放网格widget对象，把 Qt 控件或缓存安全移出当前视图。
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

    # 这个函数块负责释放网格pools对象，把 Qt 控件或缓存安全移出当前视图。
    def _dispose_grid_pools(self) -> None:
        for attr in ("_grid_row_pool", "_grid_card_pool", "_grid_placeholder_pool"):
            pool = list(getattr(self, attr, []) or [])
            setattr(self, attr, [])
            for widget in pool:
                self._dispose_grid_widget(widget)

    # 这个函数块负责释放缓存网格行对象，把 Qt 控件或缓存安全移出当前视图。
    def _dispose_cached_grid_rows(self) -> None:
        seen: set[int] = set()
        widgets = [
            *list((getattr(self, "_grid_row_cache", {}) or {}).values()),
            *list(getattr(self, "_grid_row_widgets", []) or []),
        ]
        for widget in widgets:
            if widget is None or id(widget) in seen:
                continue
            seen.add(id(widget))
            self._dispose_grid_widget(widget)

    # 这个函数块负责处理reset网格滚动ifrequested，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责设置网格updatesenabled状态，确保相关控件和缓存同步变化。
    def _set_grid_updates_enabled(self, enabled: bool) -> None:
        # Nesting-safe: disabling increments a depth counter; updates are only
        # re-enabled when the outermost scope ends. This lets an outer caller
        # (e.g. rebuild + scroll restore) keep painting suppressed across an
        # inner _rebuild_grid that re-enables on its own.
        depth = int(getattr(self, "_grid_updates_disabled_depth", 0) or 0)
        if not enabled:
            self._grid_updates_disabled_depth = depth + 1
            if depth > 0:
                return
            apply_enabled = False
        else:
            depth = max(0, depth - 1)
            self._grid_updates_disabled_depth = depth
            if depth > 0:
                return
            apply_enabled = True
        for widget in (getattr(self, "scroll", None), getattr(self, "grid_host", None)):
            if widget is None:
                continue
            try:
                widget.setUpdatesEnabled(apply_enabled)
            except RuntimeError:
                pass
        try:
            viewport = self.scroll.viewport()
            viewport.setUpdatesEnabled(apply_enabled)
        except RuntimeError:
            pass

    # 这个函数块负责清理网格状态，避免旧数据影响下一次渲染。
    def _clear_grid(self) -> None:
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        if hasattr(self, "_grid_timer"):
            self._grid_timer.stop()
        if hasattr(self, "_visible_grid_timer"):
            self._visible_grid_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._painted_thumb_queue = deque()
        self._painted_thumb_queued_keys = set()
        self._painted_thumb_entry_by_key = {}
        self._painted_thumb_session = int(getattr(self, "_painted_thumb_session", 0) or 0) + 1
        self._thumb_generation_total = 0
        self._thumb_generation_done = 0
        self._dispose_cached_grid_rows()
        self._grid_entries = []
        self._grid_rows = []
        self._grid_row_widgets = []
        self._grid_row_cache = {}
        self._grid_row_signatures = {}
        self._dispose_grid_pools()
        self._grid_row_by_key = {}
        self._grid_row_height = 0
        self._grid_visible_start = -1
        self._grid_visible_end = -1
        self._grid_entry_index = 0
        self._grid_row_layout = None
        self._grid_row_width = 0
        self._index_grid_columns = 1
        self._index_grid_card_width = 0
        self._index_grid_thumb_size_cache = QSize()
        self._index_grid_layout_mode = ""
        try:
            self.grid_host.setMinimumHeight(0)
        except RuntimeError:
            pass
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            self._dispose_grid_widget(widget)
        if self._painted_grid_active():
            self.grid_host.clear_items()
        self.cards.clear()

    # 这个函数块负责处理网格contentmargins，服务浏览器网格、侧栏或详情的当前运行路径。
    def _grid_content_margins(self) -> tuple[int, int, int, int]:
        try:
            margins = self.grid.contentsMargins()
            return int(margins.left()), int(margins.top()), int(margins.right()), int(margins.bottom())
        except RuntimeError:
            return 0, 0, 0, 0

    # 这个函数块负责处理position网格行widget，服务浏览器网格、侧栏或详情的当前运行路径。
    def _position_grid_row_widget(self, row_index: int, widget: QWidget, row_height: int) -> None:
        left, top, right, _bottom = self._grid_content_margins()
        width = max(1, int(getattr(self, "_grid_available_width", 0) or 0) - left - right)
        y = top + max(0, int(row_index)) * max(1, int(row_height))
        try:
            widget.setParent(self.grid_host)
            widget.setGeometry(left, y, width, max(1, int(row_height)))
            widget.show()
        except RuntimeError:
            pass

    # 这个函数块负责创建网格行新对象，保持调用方只关心结果。
    def _new_grid_row(self, *, spacing: int | None = None, row_height: int | None = None) -> tuple[QWidget, QHBoxLayout]:
        pool = getattr(self, "_grid_row_pool", None)
        widget = pool.pop() if isinstance(pool, list) and pool else QWidget(self.grid_host)
        widget.setParent(self.grid_host)
        widget.setObjectName("ResourceBrowserGridRow")
        if row_height is not None:
            widget.setFixedHeight(row_height)
        layout = widget.layout()
        if not isinstance(layout, QHBoxLayout):
            layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self._grid_spacing if spacing is None else spacing)
        return widget, layout

    # 这个函数块负责处理release行布局widgets到pool，服务浏览器网格、侧栏或详情的当前运行路径。
    def _release_row_layout_widgets_to_pool(self, row_widget: QWidget) -> None:
        layout = row_widget.layout()
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is None:
                continue
            try:
                widget.hide()
                widget.setParent(None)
            except RuntimeError:
                continue
            if isinstance(widget, ResourceCard):
                pool = getattr(self, "_grid_card_pool", None)
                if not isinstance(pool, list):
                    pool = []
                    self._grid_card_pool = pool
                pool.append(widget)
            elif isinstance(widget, ResourcePlaceholderCard):
                pool = getattr(self, "_grid_placeholder_pool", None)
                if not isinstance(pool, list):
                    pool = []
                    self._grid_placeholder_pool = pool
                pool.append(widget)
            else:
                self._dispose_grid_widget(widget)

    # 这个函数块负责处理release网格行widget，服务浏览器网格、侧栏或详情的当前运行路径。
    def _release_grid_row_widget(self, widget: QWidget | None) -> None:
        if widget is None:
            return
        try:
            self._release_row_layout_widgets_to_pool(widget)
            widget.hide()
            widget.setParent(None)
        except RuntimeError:
            return
        pool = getattr(self, "_grid_row_pool", None)
        if not isinstance(pool, list):
            pool = []
            self._grid_row_pool = pool
        pool.append(widget)

    # 这个函数块负责处理acquire资源卡片，服务浏览器网格、侧栏或详情的当前运行路径。
    def _acquire_resource_card(self, entry: ResourceBrowserEntry, thumb_size: QSize) -> ResourceCard:
        pool = getattr(self, "_grid_card_pool", None)
        if isinstance(pool, list) and pool:
            card = pool.pop()
            card.rebind(entry, thumb_size)
        else:
            card = ResourceCard(entry, thumb_size, self.grid_host)
            card.clicked.connect(self._handle_card_clicked)
            card.contextRequested.connect(self._show_card_context_menu)
        card.setParent(self.grid_host)
        card.drag_paths_provider = self._card_drag_paths
        card.show()
        return card

    # 这个函数块负责处理acquireplaceholder卡片，服务浏览器网格、侧栏或详情的当前运行路径。
    def _acquire_placeholder_card(self, thumb_size: QSize) -> ResourcePlaceholderCard:
        pool = getattr(self, "_grid_placeholder_pool", None)
        if isinstance(pool, list) and pool:
            placeholder = pool.pop()
            placeholder.rebind(thumb_size)
        else:
            placeholder = ResourcePlaceholderCard(thumb_size, self.grid_host)
        placeholder.setParent(self.grid_host)
        placeholder.show()
        return placeholder

    # 这个函数块负责处理rebuild网格，服务浏览器网格、侧栏或详情的当前运行路径。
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
            self._set_grid_virtual_height(len(self._grid_rows), self._grid_row_height)
            self._render_visible_grid(force=True)
        finally:
            self._set_grid_updates_enabled(True)
            try:
                self.grid_host.update()
                self.scroll.viewport().update()
            except RuntimeError:
                pass

    # 这个函数块负责处理条目aspect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_aspect(self, entry: ResourceBrowserEntry) -> float:
        size = _entry_image_size(entry)
        width = max(1, int(size.width()))
        height = max(1, int(size.height()))
        return max(0.18, min(4.8, width / height))

    # 这个函数块负责处理aspect来源dims，服务浏览器网格、侧栏或详情的当前运行路径。
    @staticmethod
    def _aspect_from_dims(width: int, height: int, file_type: str = "") -> float:
        return aspect_from_dims(width, height, file_type)

    # 这个函数块负责处理缩略图宽度来源aspect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumb_width_from_aspect(self, aspect: float, target_height: int | None = None) -> int:
        target_height = max(72, int(self.thumb_width if target_height is None else target_height))
        return thumb_width_for_aspect(
            aspect,
            target_height,
            available_width=int(getattr(self, "_grid_available_width", 0) or 0),
        )

    # 这个函数块负责处理缩略图宽度用于高度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumb_width_for_height(self, aspect: float, height: int) -> int:
        return thumb_width_for_height(aspect, height)

    # 这个函数块负责处理索引虚拟网格enabled，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_virtual_grid_enabled(self) -> bool:
        if bool(getattr(self, "_duplicate_view_active", False)):
            return False
        if bool(getattr(self, "_stream_scan_active", False)):
            return False
        return bool(getattr(self, "_index_mode", False)) and getattr(self, "_resource_index_window", None) is not None

    # 这个函数块负责处理网格pending筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _grid_pending_filter(self):
        if hasattr(self, "_path_is_pending_delete"):
            return self._path_is_pending_delete
        return None

    # 这个函数块负责处理当前卡片数据源，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_card_source(self):
        if self._index_virtual_grid_enabled():
            return IndexCardSource(
                getattr(self, "_index_cache_conn", None),
                dict(getattr(self, "_index_current_query", {}) or {}),
                getattr(self, "_resource_index_window", None),
                pending_filter=self._grid_pending_filter(),
            )
        return MemoryCardSource(
            list(getattr(self, "filtered_entries", []) or []),
            pending_filter=self._grid_pending_filter(),
            read_missing_image_size=not bool(getattr(self, "_duplicate_view_active", False)),
        )

    # 这个函数块负责处理网格布局engine，服务浏览器网格、侧栏或详情的当前运行路径。
    def _grid_layout_engine(self, *, target_height: int | None = None) -> CardGridLayoutEngine:
        return CardGridLayoutEngine(
            available_width=max(1, int(getattr(self, "_grid_available_width", 0) or 0)),
            target_height=max(72, int(self.thumb_width if target_height is None else target_height)),
            spacing=max(0, int(getattr(self, "_grid_spacing", 0) or 0)),
            chrome_width=ResourceCard.chrome_width(),
        )

    # 这个函数块负责处理索引布局条目filtered，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_layout_items_filtered(self, total: int) -> list[dict[str, object]]:
        """Layout tuples for the index, with pending-delete items dropped.

        Each surviving item keeps its ORIGINAL offset index (the position in the
        unfiltered ORDER BY result), because ``ResourceIndexWindow._fetch_range``
        loads entries by that offset.  We OMIT pending-delete items, never
        renumber them.
        """
        del total
        if not self._index_virtual_grid_enabled():
            return []
        source = self._current_card_source()
        return [
            {
                "index": item.index,
                "key": item.key,
                "file_type": item.file_type,
                "width": item.width,
                "height": item.height,
            }
            for item in source.layout_items()
        ]

    # 这个函数块负责构建索引justified行数据或控件，供后续渲染和操作复用。
    def _build_index_justified_rows(self, total: int) -> list[tuple[list[tuple[int, QSize, str, str]], int]]:
        del total
        if not self._index_virtual_grid_enabled():
            return []
        rows = self._grid_layout_engine(
            target_height=self._index_target_row_height()
        ).build_justified_rows(self._current_card_source().layout_items())
        return row_plans_to_legacy_index(rows)

    # 这个函数块负责处理索引目标行高度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_target_row_height(self) -> int:
        return max(72, int(self.thumb_width))

    # 这个函数块负责处理索引精确布局限制value，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_precise_layout_limit_value(self) -> int:
        return max(0, int(getattr(self, "_index_precise_layout_limit", _INDEX_PRECISE_LAYOUT_LIMIT) or 0))

    # 这个函数块负责处理索引shoulduse粗略布局，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_should_use_coarse_layout(self, total: int) -> bool:
        return int(total or 0) > self._index_precise_layout_limit_value()

    # 这个函数块负责处理索引粗略文件type，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_coarse_file_type(self) -> str:
        query = dict(getattr(self, "_index_current_query", {}) or {})
        file_type = str(query.get("file_type") or "").strip().lower()
        return file_type if file_type in {"character", "coordinate", "scene"} else ""

    # 这个函数块负责处理索引粗略缩略图尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_coarse_thumb_size(self, target_height: int) -> QSize:
        file_type = self._index_coarse_file_type()
        width = thumb_width_for_aspect(
            aspect_from_dims(0, 0, file_type),
            target_height,
            available_width=max(1, int(getattr(self, "_grid_available_width", 0) or 0)),
        )
        return QSize(max(1, int(width)), max(72, int(target_height)))

    # 这个函数块负责处理索引列用于缩略图，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_columns_for_thumb(self, thumb_size: QSize) -> int:
        card_width = max(1, int(thumb_size.width()) + ResourceCard.chrome_width())
        available = max(1, int(getattr(self, "_grid_available_width", 0) or 0))
        spacing = max(0, int(getattr(self, "_grid_spacing", 0) or 0))
        return max(1, (available + spacing) // (card_width + spacing))

    # 这个函数块负责构建索引粗略行数据或控件，供后续渲染和操作复用。
    def _build_index_coarse_rows(
        self,
        total: int,
        target_height: int,
    ) -> tuple[list[tuple[list[tuple[int, QSize, str, str]], int]], int, int]:
        thumb_size = self._index_coarse_thumb_size(target_height)
        columns = self._index_columns_for_thumb(thumb_size)
        card_width = max(1, int(thumb_size.width()) + ResourceCard.chrome_width())
        rows = build_uniform_index_rows(
            total=max(0, int(total or 0)),
            columns=columns,
            thumb_size=thumb_size,
            spacing=max(0, int(getattr(self, "_grid_spacing", 0) or 0)),
            available_width=max(1, int(getattr(self, "_grid_available_width", 0) or 0)),
            chrome_width=ResourceCard.chrome_width(),
            file_type=self._index_coarse_file_type(),
        )
        return row_plans_to_legacy_index(rows), columns, card_width

    # 这个函数块负责处理索引网格行rangeindices，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_rows_range_indices(self, start: int, end: int) -> tuple[int, int]:
        rows = list(getattr(self, "_grid_rows", []) or [])
        indexes: list[int] = []
        for row, _spacing in rows[max(0, start):max(0, end)]:
            for cell in row:
                if not isinstance(cell, tuple) or len(cell) < 4:
                    continue
                ref, _size, _key, _ft = cell[:4]
                indexes.append(int(ref))
        if not indexes:
            return 0, 0
        first = min(indexes)
        last = max(indexes) + 1
        return first, max(0, last - first)

    # 这个函数块负责处理索引网格键用于行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_keys_for_row(self, row_index: int) -> list[str]:
        rows = list(getattr(self, "_grid_rows", []) or [])
        if 0 <= int(row_index) < len(rows):
            row, _spacing = rows[int(row_index)]
            keys: list[str] = []
            for cell in row:
                if not isinstance(cell, tuple) or len(cell) < 4:
                    continue
                _ref, _size, key, _ft = cell[:4]
                if str(key or ""):
                    keys.append(str(key or ""))
            if keys:
                return keys
        columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
        return self._index_window_key_range(max(0, int(row_index)) * columns, columns)

    # 这个函数块负责处理索引网格可见键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_visible_keys(self) -> list[str]:
        rows = list(getattr(self, "_grid_rows", []) or [])
        if not rows:
            return []
        keys: list[str] = []
        start = max(0, int(getattr(self, "_grid_visible_start", 0) or 0))
        end = max(start, int(getattr(self, "_grid_visible_end", start) or start))
        for row_index in range(start, min(len(rows), end)):
            keys.extend(self._index_grid_keys_for_row(row_index))
        return keys

    # 这个函数块负责处理索引网格行用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_row_for_key(self, key: str) -> int | None:
        target = _path_key(key)
        if not target:
            return None
        row_index = dict(getattr(self, "_grid_row_by_key", {}) or {}).get(target)
        if row_index is not None:
            return int(row_index)
        rows = list(getattr(self, "_grid_rows", []) or [])
        for row_index, (row, _spacing) in enumerate(rows):
            for cell in row:
                if not isinstance(cell, tuple) or len(cell) < 4:
                    continue
                _ref, _size, row_key, _ft = cell[:4]
                if _path_key(row_key) == target:
                    return row_index
        return None

    # 这个函数块负责处理索引网格滚动value用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_scroll_value_for_key(self, key: str) -> int | None:
        row = self._index_grid_row_for_key(key)
        if row is None:
            return None
        return max(0, int(row) * max(1, int(getattr(self, "_grid_row_height", 0) or 0)))

    # 这个函数块负责控制滚动中索引缺口是否同步补数据，默认关闭以避免单方向长滚时被 DB/文件探测卡住。
    def _scroll_active_index_fetch_enabled(self) -> bool:
        flag = str(os.environ.get("ONION_RESOURCE_BROWSER_SCROLL_SYNC_FETCH", "0") or "").strip().lower()
        return flag not in {"0", "false", "no", "off"}

    # 这个函数块负责处理索引网格条目用于渲染，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_grid_entries_for_render(
        self,
        *,
        rows: list,
        window,
        row_height: int,
        scroll_y: int,
        viewport_height: int,
        scroll_active: bool,
    ) -> list[tuple[int, ResourceBrowserEntry]]:
        first_index, count = self._index_grid_rows_range_indices(window.start, window.end)
        if count <= 0:
            return []
        if not scroll_active:
            return self._index_window_indexed_entries(first_index, count)
        cached = self._index_window_cached_indexed_entries(first_index, count)
        if not self._scroll_active_index_fetch_enabled():
            return cached
        required_start = max(0, int(scroll_y) // max(1, int(row_height)))
        required_end = min(
            len(rows),
            (max(0, int(scroll_y)) + max(1, int(viewport_height))) // max(1, int(row_height)) + 2,
        )
        required_first, required_count = self._index_grid_rows_range_indices(required_start, required_end)
        if required_count <= 0:
            return cached
        cached_indexes = {int(index) for index, _entry in cached}
        required_indexes: set[int] = set()
        for row, _spacing in rows[required_start:required_end]:
            required_indexes.update(int(ref) for ref, _size, _key, _ft in row)
        if required_indexes.issubset(cached_indexes):
            return cached
        # 兼容开关打开时才允许滚动中同步补当前视口；默认运行路径不在滚动绘制里查库。
        fetched = self._index_window_indexed_entries(required_first, required_count)
        merged: dict[int, ResourceBrowserEntry] = {int(index): entry for index, entry in cached}
        merged.update({int(index): entry for index, entry in fetched})
        return sorted(merged.items(), key=lambda item: item[0])

    # 这个函数块负责处理rebuild索引虚拟网格，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rebuild_index_virtual_grid(self) -> None:
        target_height = self._index_target_row_height()
        self._grid_row_height = ResourceCard.card_height_for_thumb(target_height) + self._grid_row_gap
        total = max(0, int(getattr(self, "_index_total_count", 0) or 0))
        with self._metrics().measure("build-index-grid", total=total) as metric:
            if self._index_should_use_coarse_layout(total):
                self._index_grid_layout_mode = "coarse"
                self._grid_rows, columns, card_width = self._build_index_coarse_rows(total, target_height)
            else:
                self._index_grid_layout_mode = "precise"
                self._grid_rows = self._build_index_justified_rows(total)
                # coarse column estimate kept only for legacy key-range fallbacks
                card_width = max(1, target_height + ResourceCard.chrome_width())
                columns = max(1, (max(1, int(getattr(self, "_grid_available_width", 0) or 0)) + self._grid_spacing) // (card_width + self._grid_spacing))
            self._index_grid_card_width = card_width
            self._index_grid_columns = columns
            metric["mode"] = self._index_grid_layout_mode
            metric["rows"] = len(self._grid_rows)
            metric["columns"] = int(self._index_grid_columns)
        self._grid_row_by_key = {}
        for row_index, (row, _spacing) in enumerate(self._grid_rows):
            for _ref, _size, key, _ft in row:
                if key:
                    self._grid_row_by_key[key] = row_index
        self._set_grid_virtual_height(len(self._grid_rows), self._grid_row_height)
        self._render_visible_grid(force=True)
        self._schedule_index_grid_prefetch()

    # 这个函数块负责处理packjustified行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _pack_justified_rows(
        self,
        items: list[tuple[float, str, object, str]],
        *,
        target_height: int | None = None,
        available_width: int | None = None,
    ) -> list[tuple[list[tuple[object, QSize, str, str]], int]]:
        """Pure justified-row packing shared by the in-memory and index paths.

        Each item is ``(aspect, key, ref, file_type)`` where ``ref`` is the entry
        (in-memory path) or the window index (index path).  Output rows are
        ``([(ref, QSize, key, file_type), ...], spacing)`` with the last item of
        every non-final row justified to both edges via expanded spacing.
        """
        target = max(72, int(self.thumb_width if target_height is None else target_height))
        available = max(1, int(self._grid_available_width if available_width is None else available_width))
        layout_items = [
            CardLayoutItem(
                index=index,
                key=str(key or ""),
                file_type=str(file_type or ""),
                width=thumb_width_for_height(float(aspect or 1.0), target),
                height=target,
                ref=ref,
            )
            for index, (aspect, key, ref, file_type) in enumerate(list(items or []))
        ]
        rows = CardGridLayoutEngine(
            available_width=available,
            target_height=target,
            spacing=max(0, int(getattr(self, "_grid_spacing", 0) or 0)),
            chrome_width=ResourceCard.chrome_width(),
        ).build_justified_rows(layout_items)
        return [
            (
                [(cell.ref, cell.thumb_size, cell.key, cell.file_type) for cell in row.cells],
                row.spacing,
            )
            for row in rows
        ]

    # 这个函数块负责构建justified行数据或控件，供后续渲染和操作复用。
    def _build_justified_rows(self, entries: list[ResourceBrowserEntry]) -> list[tuple[list[tuple[ResourceBrowserEntry, QSize]], int]]:
        source = MemoryCardSource(
            list(entries or []),
            pending_filter=self._grid_pending_filter(),
            read_missing_image_size=not bool(getattr(self, "_duplicate_view_active", False)),
        )
        rows = self._grid_layout_engine().build_justified_rows(source.layout_items())
        return row_plans_to_legacy_memory(rows)

    # 这个函数块负责读取滚动恢复保护时长，让后台补图/预取在用户重新滚动时主动让路。
    def _scroll_resume_guard_ms(self) -> int:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_SCROLL_RESUME_GUARD_MS", "300") or "").strip()
        try:
            value = int(raw)
        except ValueError:
            value = 300
        return max(0, min(3000, value))

    # 这个函数块负责标记滚动恢复保护窗口，后续后台任务会检查这个时间点。
    def _mark_scroll_resume_guard(self) -> None:
        guard_ms = self._scroll_resume_guard_ms()
        self._grid_background_block_until = time.monotonic() + (guard_ms / 1000.0 if guard_ms > 0 else 0.0)
        timer = getattr(self, "_grid_background_resume_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()

    # 这个函数块负责判断后台补图/索引预取是否仍应为滚动让路。
    def _grid_background_deferred_for_scroll(self) -> bool:
        if bool(getattr(self, "_grid_scroll_active", False)):
            return True
        until = float(getattr(self, "_grid_background_block_until", 0.0) or 0.0)
        return until > time.monotonic()

    # 这个函数块负责计算后台恢复剩余等待时间，避免停滚后立刻补任务撞上下次滚动。
    def _grid_background_resume_delay_ms(self) -> int:
        until = float(getattr(self, "_grid_background_block_until", 0.0) or 0.0)
        delay = max(0, int((until - time.monotonic()) * 1000))
        if bool(getattr(self, "_grid_scroll_active", False)):
            return max(50, delay)
        return delay

    # 这个函数块负责安排滚动后的后台补图和索引预取，集中处理可取消的恢复时机。
    def _schedule_post_scroll_background_work(self) -> None:
        timer = getattr(self, "_grid_background_resume_timer", None)
        if timer is None:
            if self._grid_background_deferred_for_scroll():
                return
            self._run_post_scroll_background_work()
            return
        timer.start(max(1, self._grid_background_resume_delay_ms()))

    # 这个函数块负责执行滚动后的后台补任务；若用户又滚动，则继续延期而不抢主线程。
    def _run_post_scroll_background_work(self) -> None:
        if self._grid_background_deferred_for_scroll():
            self._schedule_post_scroll_background_work()
            return
        self._queue_visible_missing_thumbnail_cards()
        self._schedule_index_grid_prefetch()

    # 这个函数块负责处理网格滚动valuechanged事件或后台回调，把外部信号落到当前对象状态。
    def _on_grid_scroll_value_changed(self, *args) -> None:
        try:
            current_value = int(args[0]) if args else int(self.scroll.verticalScrollBar().value())
        except (RuntimeError, TypeError, ValueError):
            current_value = int(getattr(self, "_grid_last_scroll_value", 0) or 0)
        event = self._scroll_coordinator().observe(current_value)
        self._grid_scroll_last_delta = abs(int(event.value) - int(event.previous_value))
        if self._painted_grid_active():
            self._painted_thumb_schedule_token = int(getattr(self, "_painted_thumb_schedule_token", 0) or 0) + 1
            self._pause_painted_thumbnail_loading_for_scroll()
        self._sync_scroll_coordinator_attrs()
        self._mark_scroll_resume_guard()
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        if hasattr(self, "_index_prefetch_timer"):
            self._index_prefetch_timer.stop()
        if hasattr(self, "_grid_scroll_idle_timer"):
            self._grid_scroll_idle_timer.start()
        self._schedule_visible_grid_update()

    # 这个函数块负责处理可见网格更新intervalms，服务浏览器网格、侧栏或详情的当前运行路径。
    def _visible_grid_update_interval_ms(self) -> int:
        if not bool(getattr(self, "_grid_scroll_active", False)):
            return 16
        row_height = max(1, int(getattr(self, "_grid_row_height", 0) or 0))
        delta = max(0, int(getattr(self, "_grid_scroll_last_delta", 0) or 0))
        high_speed_threshold = max(96, row_height // 2)
        return 40 if delta >= high_speed_threshold else 24

    # 这个函数块负责安排可见网格更新延迟任务，合并短时间内的重复刷新。
    def _schedule_visible_grid_update(self) -> None:
        if not self._grid_rows:
            return
        if getattr(self, "_rendering_visible_grid", False):
            return
        timer = getattr(self, "_visible_grid_timer", None)
        if timer is None:
            self._render_visible_grid()
            return
        interval = self._visible_grid_update_interval_ms()
        if int(timer.interval()) != int(interval):
            timer.setInterval(int(interval))
        timer.start()

    # 这个函数块负责收尾网格滚动interaction流程，释放临时状态并触发后续刷新。
    def _finish_grid_scroll_interaction(self) -> None:
        timer = getattr(self, "_visible_grid_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if timer is not None and int(timer.interval()) != 16:
            timer.setInterval(16)
        self._scroll_coordinator().finish()
        self._grid_scroll_last_delta = 0
        self._sync_scroll_coordinator_attrs()
        self._render_visible_grid(refresh=True)
        self._schedule_post_scroll_background_work()

    # 这个函数块负责安排索引网格prefetch延迟任务，合并短时间内的重复刷新。
    def _schedule_index_grid_prefetch(self) -> None:
        if not self._index_virtual_grid_enabled():
            return
        if getattr(self, "_grid_scroll_active", False):
            return
        if self._grid_background_deferred_for_scroll():
            self._schedule_post_scroll_background_work()
            return
        timer = getattr(self, "_index_prefetch_timer", None)
        if timer is not None:
            timer.start()

    # 这个函数块负责处理prefetch索引网格窗口，服务浏览器网格、侧栏或详情的当前运行路径。
    def _prefetch_index_grid_window(self) -> None:
        if not self._index_virtual_grid_enabled() or getattr(self, "_grid_scroll_active", False):
            return
        if self._grid_background_deferred_for_scroll():
            self._schedule_post_scroll_background_work()
            return
        row_count = len(list(getattr(self, "_grid_rows", []) or []))
        if row_count <= 0:
            return
        visible_start = max(0, int(getattr(self, "_grid_visible_start", 0) or 0))
        visible_end = max(visible_start + 1, int(getattr(self, "_grid_visible_end", visible_start + 1) or visible_start + 1))
        visible_rows = max(1, visible_end - visible_start)
        prefetch_rows = max(24, visible_rows * 5)
        start_row = max(0, visible_start - prefetch_rows)
        end_row = min(row_count, visible_end + prefetch_rows)
        first_index, count = self._index_grid_rows_range_indices(start_row, end_row)
        if count <= 0:
            return
        self._index_window_prefetch(first_index, count)
        self._render_visible_grid(refresh=True)
        self._queue_visible_missing_thumbnail_cards()

    # 这个函数块负责处理恢复网格滚动value，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_grid_scroll_value(self, value: int) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            target = min(max(0, int(value)), int(bar.maximum()))
            if target > 0 and bar.value() != target:
                bar.setValue(target)
        except RuntimeError:
            pass

    # 这个函数块负责设置网格虚拟高度状态，确保相关控件和缓存同步变化。
    def _set_grid_virtual_height(self, row_count: int, row_height: int) -> None:
        height = max(0, int(row_count or 0) * max(0, int(row_height or 0)))
        try:
            margins = self.grid.contentsMargins()
            height += int(margins.top()) + int(margins.bottom())
        except RuntimeError:
            pass
        try:
            self.grid_host.setMinimumHeight(height)
        except RuntimeError:
            pass

    # 这个函数块负责同步网格滚动条浮层状态，保持浏览器视图和索引缓存一致。
    def _sync_grid_scrollbar_overlay(self) -> None:
        sync_range = getattr(getattr(self, "scroll", None), "_sync_floating_scrollbar_range", None)
        if not callable(sync_range):
            return
        try:
            bar = self.scroll.verticalScrollBar()
            sync_range(bar.minimum(), bar.maximum())
        except RuntimeError:
            pass

    # 这个函数块负责处理preserve网格滚动valueafter布局，服务浏览器网格、侧栏或详情的当前运行路径。
    def _preserve_grid_scroll_value_after_layout(self, bar, value: int) -> None:
        try:
            target = self._scroll_coordinator().preserve_after_layout(int(bar.maximum()), int(value))
            if int(bar.value()) != target:
                bar.setValue(target)
            self._sync_scroll_coordinator_attrs()
        except RuntimeError:
            pass

    # 这个函数块负责处理stabilize网格滚动value，服务浏览器网格、侧栏或详情的当前运行路径。
    def _stabilize_grid_scroll_value(self, value: int, generation: int, direction: int = 0) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            current = int(bar.value())
        except RuntimeError:
            return
        coordinator = self._scroll_coordinator()
        target = coordinator.stabilize_target(
            requested_value=int(value),
            generation=int(generation),
            direction=int(direction or 0),
            current_value=current,
            maximum=int(bar.maximum()),
        )
        if target is not None:
            self._restore_grid_scroll_value(target)

    # 这个函数块负责安排网格滚动stabilize延迟任务，合并短时间内的重复刷新。
    def _schedule_grid_scroll_stabilize(self, value: int, generation: int, direction: int = 0) -> None:
        if int(value or 0) <= 0:
            return
        QTimer.singleShot(
            0,
            lambda scroll_value=int(value), scroll_generation=int(generation), scroll_direction=int(direction or 0): (
                self._stabilize_grid_scroll_value(scroll_value, scroll_generation, scroll_direction)
            ),
        )

    # 这个函数块负责清理可见网格状态，避免旧数据影响下一次渲染。
    def _clear_visible_grid(self) -> None:
        if hasattr(self, "_thumb_timer"):
            self._thumb_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._painted_thumb_queue = deque()
        self._painted_thumb_queued_keys = set()
        self._painted_thumb_entry_by_key = {}
        self._painted_thumb_session = int(getattr(self, "_painted_thumb_session", 0) or 0) + 1
        self._dispose_cached_grid_rows()
        self._grid_row_widgets = []
        self._grid_row_cache = {}
        self._grid_row_signatures = {}
        self._dispose_grid_pools()
        if self._painted_grid_active():
            self.grid_host.clear_items()
        self.cards.clear()

    # 这个函数块负责丢弃删除路径相关缩略图任务，避免连续删除后异步回调写回旧视图。
    def _discard_thumbnail_work_for_deleted_paths(
        self,
        paths: list[str | Path],
        *,
        folder_paths: list[str | Path] | tuple[str | Path, ...] | None = None,
    ) -> None:
        file_keys = {_path_key(path) for path in list(paths or []) if str(path or "").strip()}
        folder_keys = {_path_key(path) for path in list(folder_paths or []) if str(path or "").strip()}
        file_keys.discard("")
        folder_keys.discard("")
        if not file_keys and not folder_keys:
            return
        deleted_keys = getattr(self, "_recently_deleted_thumbnail_keys", None)
        if not isinstance(deleted_keys, set):
            deleted_keys = set()
            self._recently_deleted_thumbnail_keys = deleted_keys
        deleted_keys.update(file_keys)
        deleted_keys.update(folder_keys)
        if len(deleted_keys) > 5000:
            for old_key in list(deleted_keys)[:1000]:
                deleted_keys.discard(old_key)

        # 取消正在排队/运行的缩略图 worker，防止删除后的迟到结果碰到已重建的网格。
        timer = getattr(self, "_thumb_timer", None)
        if timer is not None:
            timer.stop()
        service = getattr(self, "_thumbnail_service", None)
        if isinstance(service, ResourceThumbnailService):
            service.pause()
        self._painted_thumb_session = int(getattr(self, "_painted_thumb_session", 0) or 0) + 1

        def affected_key(key: str) -> bool:
            value = _path_key(key)
            if not value:
                return False
            if value in file_keys or value in folder_keys:
                return True
            return any(value.startswith(folder_key + "/") for folder_key in folder_keys if folder_key)

        def affected_thumb_key(key: str) -> bool:
            value = str(key or "")
            if not value:
                return False
            for path_key in (*file_keys, *folder_keys):
                if value == path_key or value.startswith(path_key + "|") or value.startswith(path_key + "/"):
                    return True
            return False

        queue = getattr(self, "_thumb_queue", None)
        if isinstance(queue, deque):
            self._thumb_queue = deque(
                card for card in queue
                if not affected_key(getattr(getattr(card, "entry", None), "path", ""))
            )
            self._thumb_queued_keys = {
                self._thumbnail_cache_key(card)
                for card in self._thumb_queue
                if getattr(card, "parent", lambda: None)() is not None
            }

        painted_queue = getattr(self, "_painted_thumb_queue", None)
        if isinstance(painted_queue, deque):
            self._painted_thumb_queue = deque(
                item for item in painted_queue
                if not affected_key(getattr(item[0], "path", "") if item else "")
                and not affected_thumb_key(str(item[2] if len(item) > 2 else ""))
            )
            self._painted_thumb_queued_keys = {
                str(item[2])
                for item in self._painted_thumb_queue
                if len(item) > 2 and str(item[2] or "")
            }

        entry_by_key = getattr(self, "_painted_thumb_entry_by_key", None)
        if isinstance(entry_by_key, dict):
            for key, entry in list(entry_by_key.items()):
                if affected_key(getattr(entry, "path", "")) or affected_thumb_key(str(key)):
                    entry_by_key.pop(key, None)

        for attr in ("_thumb_cache", "_persistent_thumb_miss_cache", "_painted_thumb_failed_keys"):
            cache = getattr(self, attr, None)
            if isinstance(cache, dict):
                for key in list(cache.keys()):
                    if affected_thumb_key(str(key)):
                        cache.pop(key, None)
            elif isinstance(cache, set):
                for key in list(cache):
                    if affected_thumb_key(str(key)):
                        cache.discard(key)
        palette_cache = getattr(self, "_palette_cache", None)
        if isinstance(palette_cache, dict):
            for key in list(palette_cache.keys()):
                if affected_key(str(key)):
                    palette_cache.pop(key, None)

    # 这个函数块负责处理行卡片，服务浏览器网格、侧栏或详情的当前运行路径。
    def _row_cards(self, row_widget: QWidget) -> list[ResourceCard]:
        layout = row_widget.layout()
        if layout is None:
            return []
        cards: list[ResourceCard] = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if isinstance(widget, ResourceCard):
                cards.append(widget)
        return cards

    # 这个函数块负责处理卡片needs缩略图队列，服务浏览器网格、侧栏或详情的当前运行路径。
    def _card_needs_thumbnail_queue(self, card: ResourceCard) -> bool:
        try:
            text = str(card.preview.text() or "").strip()
            if text and text != tr("card_browser.apply_loaded_entry_detail.text_6fd0592e68"):
                return True
            pix = card.preview.pixmap()
            return pix is None or pix.isNull()
        except RuntimeError:
            return False

    # 这个函数块负责加入可见缺失缩略图卡片队列，延后处理以避免阻塞滚动和渲染。
    def _queue_visible_missing_thumbnail_cards(self) -> None:
        if self._painted_grid_active():
            self._schedule_painted_visible_thumbnail_loading()
            return
        cards = [
            card
            for card in list(getattr(self, "cards", []) or [])
            if isinstance(card, ResourceCard)
            and card.parent() is not None
            and self._card_needs_thumbnail_queue(card)
        ]
        if not cards:
            return
        self._queue_thumbnail_cards(cards)
        timer = getattr(self, "_thumb_timer", None)
        if timer is not None and getattr(self, "_thumb_queue", None) and not timer.isActive():
            timer.start()

    # 这个函数块负责清理空结果网格窗口状态，避免旧数据影响下一次渲染。
    def _clear_empty_grid_window(self) -> None:
        self._clear_visible_grid()
        self._grid_visible_start = -1
        self._grid_visible_end = -1

    # 这个函数块负责处理绘制模式网格active，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_grid_active(self) -> bool:
        flag = str(os.environ.get("ONION_RESOURCE_BROWSER_PAINTED_GRID", "") or "").strip().lower()
        if flag in {"0", "false", "no", "off"}:
            return False
        return bool(getattr(self, "_painted_grid_enabled", True)) and isinstance(getattr(self, "grid_host", None), ResourcePaintedGridHost)

    # 这个函数块负责处理绘制模式缩略图加载enabled，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_thumbnail_loading_enabled(self) -> bool:
        flag = str(os.environ.get("ONION_RESOURCE_BROWSER_PAINTED_THUMB_LOAD", "") or "").strip().lower()
        if flag in {"0", "false", "no", "off"}:
            return False
        return self._painted_grid_active()

    # 这个函数块负责控制测试版缩略图解码节流，用于隔离连续解码对滚动跟手感的影响。
    def _painted_thumbnail_decode_cooldown_ms(self) -> int:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_DECODE_COOLDOWN_MS", "25") or "").strip()
        try:
            value = int(raw)
        except ValueError:
            value = 25
        return max(0, min(500, value))

    # 这个函数块负责控制后台恢复后多久开始缩略图加载，缩短可见图出现前的等待。
    def _painted_thumbnail_idle_delay_ms(self) -> int:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_IDLE_DELAY_MS", "180") or "").strip()
        try:
            value = int(raw)
        except ValueError:
            value = 180
        return max(0, min(5000, value))

    # 这个函数块负责处理pause绘制模式缩略图加载用于滚动，服务浏览器网格、侧栏或详情的当前运行路径。
    def _pause_painted_thumbnail_loading_for_scroll(self) -> None:
        timer = getattr(self, "_thumb_timer", None)
        if timer is not None:
            timer.stop()
        queue = getattr(self, "_painted_thumb_queue", None)
        if isinstance(queue, deque):
            queue.clear()
        queued = getattr(self, "_painted_thumb_queued_keys", None)
        if isinstance(queued, set):
            queued.clear()
        entry_by_key = getattr(self, "_painted_thumb_entry_by_key", None)
        if isinstance(entry_by_key, dict):
            entry_by_key.clear()
        service = getattr(self, "_thumbnail_service", None)
        if isinstance(service, ResourceThumbnailService):
            service.pause()
        self._painted_thumb_session = int(getattr(self, "_painted_thumb_session", 0) or 0) + 1

    # 这个函数块负责处理缩略图serviceinstance，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumbnail_service_instance(self) -> ResourceThumbnailService:
        service = getattr(self, "_thumbnail_service", None)
        if not isinstance(service, ResourceThumbnailService):
            service = ResourceThumbnailService(self)
            service.ready.connect(
                self._on_painted_thumbnail_decode_result,
                Qt.ConnectionType.QueuedConnection,
            )
            self._thumbnail_service = service
        return service

    # 这个函数块负责关闭缩略图service服务，释放线程或缓存资源。
    def _shutdown_thumbnail_service(self) -> None:
        service = getattr(self, "_thumbnail_service", None)
        if isinstance(service, ResourceThumbnailService):
            service.shutdown()
        self._thumbnail_service = None

    # 这个函数块负责处理绘制模式条目rects，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_item_rects(self, row_index: int, x: int, y: int, thumb_size: QSize) -> tuple[QRect, QRect, QRect, QRect]:
        card_width = int(thumb_size.width()) + ResourceCard.chrome_width()
        card_height = ResourceCard.card_height_for_thumb(int(thumb_size.height()))
        margin_left = int(getattr(ResourceCard, "_MARGIN_LEFT", 8))
        margin_top = int(getattr(ResourceCard, "_MARGIN_TOP", 8))
        spacing = int(getattr(ResourceCard, "_SPACING", 4))
        title_height = int(getattr(ResourceCard, "_TITLE_HEIGHT", 22))
        subtitle_height = int(getattr(ResourceCard, "_SUBTITLE_HEIGHT", 20))
        rect = QRect(int(x), int(y), card_width, card_height)
        thumb_rect = QRect(rect.x() + margin_left, rect.y() + margin_top, int(thumb_size.width()), int(thumb_size.height()))
        title_rect = QRect(thumb_rect.x(), thumb_rect.bottom() + 1 + spacing, thumb_rect.width(), title_height)
        subtitle_rect = QRect(title_rect.x(), title_rect.bottom() + 1 + spacing, title_rect.width(), subtitle_height)
        return rect, thumb_rect, title_rect, subtitle_rect

    # 这个函数块负责处理缩略图spec用于条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumbnail_spec_for_entry(self, entry: ResourceBrowserEntry, size: QSize) -> str:
        file_type = str(getattr(entry, "file_type", "") or "").strip().lower()
        height = max(1, int(size.height()))
        if height <= 128:
            bucket = "small"
        elif height <= 168:
            bucket = "medium"
        else:
            bucket = "large"
        if file_type == "scene":
            family = "scene_wide"
        elif file_type == "coordinate":
            family = "coordinate"
        else:
            family = "character"
        return f"{family}_{bucket}"

    # 这个函数块负责处理绘制模式条目来源memory行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_items_from_memory_rows(self, rows: list, window) -> list[PaintedGridItem]:
        left, top, _right, _bottom = self._grid_content_margins()
        row_height = max(1, int(getattr(self, "_grid_row_height", 0) or 0))
        selected_filter = getattr(self, "_path_is_pending_delete", None)
        items: list[PaintedGridItem] = []
        for row_index in range(max(0, int(window.start)), min(len(rows), int(window.end))):
            row, spacing = rows[row_index]
            x = int(left)
            y = int(top) + row_index * row_height
            for entry, thumb_size in row:
                if callable(selected_filter) and selected_filter(entry.path):
                    continue
                rect, thumb_rect, title_rect, subtitle_rect = self._painted_item_rects(row_index, x, y, thumb_size)
                key = _path_key(entry.path)
                thumb_key = self._thumbnail_cache_key_for_entry(entry, thumb_size)
                thumb_spec = self._thumbnail_spec_for_entry(entry, thumb_size)
                items.append(PaintedGridItem(
                    entry=entry,
                    key=key,
                    thumb_key=thumb_key,
                    thumb_spec=thumb_spec,
                    rect=rect,
                    thumb_rect=thumb_rect,
                    title_rect=title_rect,
                    subtitle_rect=subtitle_rect,
                    thumb_size_text=f"{thumb_size.width()}x{thumb_size.height()}",
                ))
                x += rect.width() + int(spacing)
        return items

    # 这个函数块负责处理绘制模式条目来源索引行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_items_from_index_rows(self, rows: list, window, entries_by_offset: dict[int, ResourceBrowserEntry]) -> list[PaintedGridItem]:
        left, top, _right, _bottom = self._grid_content_margins()
        row_height = max(1, int(getattr(self, "_grid_row_height", 0) or 0))
        selected_filter = getattr(self, "_path_is_pending_delete", None)
        items: list[PaintedGridItem] = []
        for row_index in range(max(0, int(window.start)), min(len(rows), int(window.end))):
            row, spacing = rows[row_index]
            x = int(left)
            y = int(top) + row_index * row_height
            for entry_index, thumb_size, _planned_key, _ft in row:
                entry = entries_by_offset.get(int(entry_index))
                card_width = int(thumb_size.width()) + ResourceCard.chrome_width()
                if entry is None:
                    x += card_width + int(spacing)
                    continue
                if callable(selected_filter) and selected_filter(entry.path):
                    continue
                self._grid_row_by_key[_path_key(entry.path)] = row_index
                rect, thumb_rect, title_rect, subtitle_rect = self._painted_item_rects(row_index, x, y, thumb_size)
                key = _path_key(entry.path)
                thumb_key = self._thumbnail_cache_key_for_entry(entry, thumb_size)
                thumb_spec = self._thumbnail_spec_for_entry(entry, thumb_size)
                items.append(PaintedGridItem(
                    entry=entry,
                    key=key,
                    thumb_key=thumb_key,
                    thumb_spec=thumb_spec,
                    rect=rect,
                    thumb_rect=thumb_rect,
                    title_rect=title_rect,
                    subtitle_rect=subtitle_rect,
                    thumb_size_text=f"{thumb_size.width()}x{thumb_size.height()}",
                ))
                x += rect.width() + int(spacing)
        return items

    # 这个函数块负责渲染可见绘制模式网格内容，只处理可见窗口和必要缓存。
    def _render_visible_painted_grid(self, *, force: bool = False, refresh: bool = False) -> None:
        if not self._grid_rows or self._grid_row_height <= 0:
            self._clear_empty_grid_window()
            return
        window_context = self._visible_row_window(self._grid_rows, self._grid_row_height)
        if window_context is None:
            self._clear_empty_grid_window()
            return
        _bar, _scroll_y, window = window_context
        if not force and not refresh and window.start == self._grid_visible_start and window.end == self._grid_visible_end:
            return
        self._grid_visible_start = window.start
        self._grid_visible_end = window.end
        self.cards.clear()
        self.grid_host.set_items(self._painted_items_from_memory_rows(self._grid_rows, window))
        self._schedule_painted_visible_thumbnail_loading()
        self._sync_grid_scrollbar_overlay()

    # 这个函数块负责渲染可见绘制模式索引网格内容，只处理可见窗口和必要缓存。
    def _render_visible_painted_index_grid(self, *, force: bool = False, refresh: bool = False) -> None:
        rows = list(getattr(self, "_grid_rows", []) or [])
        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
        if not rows or row_height <= 0:
            self._clear_empty_grid_window()
            return
        window_context = self._visible_row_window(rows, row_height)
        if window_context is None:
            self._clear_empty_grid_window()
            return
        _bar, scroll_y, window = window_context
        if not force and not refresh and window.start == self._grid_visible_start and window.end == self._grid_visible_end:
            return
        scroll_active = bool(getattr(self, "_grid_scroll_active", False))
        indexed_entries = self._index_grid_entries_for_render(
            rows=rows,
            window=window,
            row_height=row_height,
            scroll_y=scroll_y,
            viewport_height=max(1, self.scroll.viewport().height()),
            scroll_active=scroll_active,
        )
        entries_by_offset = {index: entry for index, entry in indexed_entries}
        self._grid_visible_start = window.start
        self._grid_visible_end = window.end
        self.cards.clear()
        self.grid_host.set_items(self._painted_items_from_index_rows(rows, window, entries_by_offset))
        self._schedule_painted_visible_thumbnail_loading()
        self._sync_grid_scrollbar_overlay()

    # 这个函数块负责处理可见行窗口，服务浏览器网格、侧栏或详情的当前运行路径。
    def _visible_row_window(self, rows: list, row_height: int):
        if not rows or row_height <= 0:
            return None
        bar = self.scroll.verticalScrollBar()
        scroll_y = int(bar.value())
        viewport_height = max(1, self.scroll.viewport().height())
        window = visible_grid_window(
            scroll_y=scroll_y,
            viewport_height=viewport_height,
            row_height=row_height,
            row_count=len(rows),
            buffer_rows=3 if bool(getattr(self, "_grid_scroll_active", False)) else 8,
            thumb_buffer_rows=1 if bool(getattr(self, "_grid_scroll_active", False)) else 3,
        )
        return bar, scroll_y, window

    # 这个函数块负责渲染行窗口内容，只处理可见窗口和必要缓存。
    def _render_row_window(
        self,
        *,
        bar,
        scroll_y: int,
        window,
        row_height: int,
        force: bool,
        refresh: bool,
        row_signature,
        build_row,
    ) -> None:
        start = window.start
        end = window.end
        if not force and not refresh and start == self._grid_visible_start and end == self._grid_visible_end:
            return

        with self._metrics().measure("render-window", start=start, end=end, force=force, refresh=refresh) as metric:
            self._rendering_visible_grid = True
            blocker = QSignalBlocker(bar)
            try:
                self._grid_visible_start = start
                self._grid_visible_end = end

                appended_cards = self._recycle_visible_rows(
                    start,
                    end,
                    force=force,
                    row_height=row_height,
                    row_signature=row_signature,
                    build_row=build_row,
                )
                appended_cards.sort(key=lambda item: abs(item[0] - window.thumb_center))
                self._queue_thumbnail_cards([card for _row, card in appended_cards])
                if appended_cards and not self._thumb_timer.isActive():
                    self._thumb_timer.start()
                self._preserve_grid_scroll_value_after_layout(bar, scroll_y)
                metric.update(getattr(self, "_grid_last_recycle_stats", {}) or {})
                metric["queued_thumbs"] = len(appended_cards)
            finally:
                del blocker
                self._rendering_visible_grid = False
        self._sync_grid_scrollbar_overlay()

    # 这个函数块负责处理recycle可见行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _recycle_visible_rows(
        self,
        start: int,
        end: int,
        *,
        force: bool,
        row_height: int,
        row_signature,
        build_row,
    ) -> list[tuple[int, ResourceCard]]:
        """Reuse row widgets that stay visible; only build/dispose at the edges.

        ``row_signature(row_index)`` returns a hashable identity for a row's
        content (keys + selection); a cached row whose signature is unchanged is
        kept as-is.  ``build_row(row_index)`` returns ``(row_widget, appended)``
        where ``appended`` is the list of cards that still need a thumbnail.
        Returns the combined appended-card list across freshly built rows.
        """
        cache: dict[int, QWidget] = getattr(self, "_grid_row_cache", {}) or {}
        signatures: dict[int, object] = getattr(self, "_grid_row_signatures", {}) or {}
        new_range = range(start, end)
        released_rows = 0
        built_rows = 0

        # dispose rows leaving the buffer, or whose content changed
        for row_index in list(cache.keys()):
            keep = row_index in new_range and not force
            if keep:
                try:
                    keep = signatures.get(row_index) == row_signature(row_index)
                except Exception:
                    keep = False
            if not keep:
                widget = cache.pop(row_index, None)
                signatures.pop(row_index, None)
                if widget is not None:
                    self._release_grid_row_widget(widget)
                    released_rows += 1

        appended_cards: list[tuple[int, ResourceCard]] = []
        for row_index in new_range:
            if row_index in cache:
                continue
            row_widget, appended = build_row(row_index)
            if row_widget is None:
                continue
            cache[row_index] = row_widget
            built_rows += 1
            try:
                signatures[row_index] = row_signature(row_index)
            except Exception:
                signatures[row_index] = None
            self._position_grid_row_widget(row_index, row_widget, row_height)
            appended_cards.extend((row_index, card) for card in appended)

        # rebuild flat card list and ordered widget list from the cache
        self.cards.clear()
        self._grid_row_widgets = []
        for row_index in sorted(cache.keys()):
            widget = cache[row_index]
            self._position_grid_row_widget(row_index, widget, row_height)
            self._grid_row_widgets.append(widget)
            self.cards.extend(self._row_cards(widget))
        self._grid_row_cache = cache
        self._grid_row_signatures = signatures
        self._grid_last_recycle_stats = {
            "released_rows": released_rows,
            "built_rows": built_rows,
            "visible_rows": len(cache),
            "row_pool": len(getattr(self, "_grid_row_pool", []) or []),
            "card_pool": len(getattr(self, "_grid_card_pool", []) or []),
        }
        return appended_cards

    # 这个函数块负责渲染可见网格内容，只处理可见窗口和必要缓存。
    def _render_visible_grid(self, *, force: bool = False, refresh: bool = False) -> None:
        if getattr(self, "_rendering_visible_grid", False):
            return
        if self._painted_grid_active():
            if self._index_virtual_grid_enabled():
                self._render_visible_painted_index_grid(force=force, refresh=refresh)
            else:
                self._render_visible_painted_grid(force=force, refresh=refresh)
            return
        if self._index_virtual_grid_enabled():
            self._render_visible_index_grid(force=force, refresh=refresh)
            return
        if not self._grid_rows or self._grid_row_height <= 0:
            self._clear_empty_grid_window()
            return

        window_context = self._visible_row_window(self._grid_rows, self._grid_row_height)
        if window_context is None:
            self._clear_empty_grid_window()
            return
        bar, scroll_y, window = window_context
        scroll_active = bool(getattr(self, "_grid_scroll_active", False))
        allow_thumbnail_queue = not scroll_active

        # 这个函数块负责处理行签名，服务浏览器网格、侧栏或详情的当前运行路径。
        def row_signature(row_index: int) -> object:
            row, spacing = self._grid_rows[row_index]
            if scroll_active:
                return (
                    spacing,
                    tuple(_path_key(entry.path) for entry, _thumb_size in row),
                )
            return (
                spacing,
                tuple(
                    (_path_key(entry.path), _path_key(entry.path) in self.selected_entry_keys)
                    for entry, _thumb_size in row
                ),
            )

        # 这个函数块负责构建行数据或控件，供后续渲染和操作复用。
        def build_row(row_index: int):
            row, spacing = self._grid_rows[row_index]
            row_widget, row_layout = self._new_grid_row(spacing=spacing, row_height=self._grid_row_height)
            appended: list[ResourceCard] = []
            for entry, thumb_size in row:
                if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
                    continue
                card = self._acquire_resource_card(entry, thumb_size)
                card.set_selected(_path_key(entry.path) in self.selected_entry_keys)
                if (
                    not self._apply_cached_thumbnail(card, memory_only=scroll_active)
                    and allow_thumbnail_queue
                    and window.thumb_start <= row_index < window.thumb_end
                ):
                    appended.append(card)
                row_layout.addWidget(card, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addStretch(1)
            return row_widget, appended

        self._render_row_window(
            bar=bar,
            scroll_y=scroll_y,
            window=window,
            row_height=self._grid_row_height,
            force=force,
            refresh=refresh,
            row_signature=row_signature,
            build_row=build_row,
        )

    # 这个函数块负责渲染可见索引网格内容，只处理可见窗口和必要缓存。
    def _render_visible_index_grid(self, *, force: bool = False, refresh: bool = False) -> None:
        if getattr(self, "_rendering_visible_grid", False):
            return
        rows = list(getattr(self, "_grid_rows", []) or [])
        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
        if not rows or row_height <= 0:
            self._clear_empty_grid_window()
            return

        window_context = self._visible_row_window(rows, row_height)
        if window_context is None:
            self._clear_empty_grid_window()
            return
        bar, scroll_y, window = window_context
        scroll_active = bool(getattr(self, "_grid_scroll_active", False))
        allow_thumbnail_queue = not scroll_active

        indexed_entries = self._index_grid_entries_for_render(
            rows=rows,
            window=window,
            row_height=row_height,
            scroll_y=scroll_y,
            viewport_height=max(1, self.scroll.viewport().height()),
            scroll_active=scroll_active,
        )
        entries_by_offset = {index: entry for index, entry in indexed_entries}

        # 这个函数块负责处理行签名，服务浏览器网格、侧栏或详情的当前运行路径。
        def row_signature(row_index: int) -> object:
            row, spacing = rows[row_index]
            parts = []
            for entry_index, _thumb_size, planned_key, _ft in row:
                entry = entries_by_offset.get(int(entry_index))
                if entry is None:
                    key = _path_key(planned_key)
                    parts.append((key, False) if scroll_active else (key, key in self.selected_entry_keys, False))
                else:
                    ekey = _path_key(entry.path)
                    parts.append((ekey, True) if scroll_active else (ekey, ekey in self.selected_entry_keys, True))
            return (spacing, tuple(parts))

        # 这个函数块负责构建行数据或控件，供后续渲染和操作复用。
        def build_row(row_index: int):
            row, spacing = rows[row_index]
            row_widget, row_layout = self._new_grid_row(spacing=spacing, row_height=row_height)
            appended: list[ResourceCard] = []
            for entry_index, thumb_size, planned_key, _ft in row:
                entry = entries_by_offset.get(int(entry_index))
                if entry is None:
                    placeholder = self._acquire_placeholder_card(thumb_size)
                    placeholder.setToolTip(str(planned_key or ""))
                    row_layout.addWidget(placeholder, 0, Qt.AlignmentFlag.AlignTop)
                    continue
                if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
                    continue
                self._grid_row_by_key[_path_key(entry.path)] = row_index
                card = self._acquire_resource_card(entry, thumb_size)
                card.set_selected(_path_key(entry.path) in self.selected_entry_keys)
                thumb_row = window.thumb_start <= row_index < window.thumb_end
                if (
                    not self._apply_cached_thumbnail(card, memory_only=scroll_active)
                    and allow_thumbnail_queue
                    and thumb_row
                ):
                    appended.append(card)
                row_layout.addWidget(card, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addStretch(1)
            return row_widget, appended

        self._render_row_window(
            bar=bar,
            scroll_y=scroll_y,
            window=window,
            row_height=row_height,
            force=force,
            refresh=refresh,
            row_signature=row_signature,
            build_row=build_row,
        )

    # 这个函数块负责处理append网格batch，服务浏览器网格、侧栏或详情的当前运行路径。
    def _append_grid_batch(self) -> None:
        self._render_visible_grid(force=True)

    # 这个函数块负责处理缩略图缓存键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumbnail_cache_key(self, card: ResourceCard) -> str:
        size = card.preview.size()
        return self._thumbnail_cache_key_for_entry(card.entry, size)

    # 这个函数块负责处理缩略图缓存键用于条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumbnail_cache_key_for_entry(self, entry: ResourceBrowserEntry, size: QSize) -> str:
        signature = self._entry_content_signature(entry)
        return f"{_path_key(entry.path)}|{signature}|{size.width()}x{size.height()}|bg:{self._preview_background_color().lower()}"

    # 这个函数块负责处理条目contentdims，服务浏览器网格、侧栏或详情的当前运行路径。
    @staticmethod
    def _entry_content_dims(entry: ResourceBrowserEntry) -> tuple[int | None, int | None]:
        """Read (png_size, extra_size) off the entry's parsed item, no disk I/O."""
        item = getattr(entry, "item", None)
        if item is None:
            return None, None
        if isinstance(item, dict):
            png = item.get("png_size")
            extra = item.get("extra_size")
        else:
            png = getattr(item, "png_size", None)
            extra = getattr(item, "extra_size", None)
        png_val = int(png) if isinstance(png, (int, float)) and int(png) > 0 else None
        extra_val = int(extra) if isinstance(extra, (int, float)) and int(extra) >= 0 else None
        return png_val, extra_val

    # 这个函数块负责处理条目content签名，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_content_signature(self, entry: ResourceBrowserEntry) -> str:
        """Mtime-independent signature, preferring already-parsed entry fields.

        Avoids a per-card stat during scroll: when png_size/extra_size are on the
        entry we use them directly; otherwise we fall back to a single file_size
        stat (still mtime-independent — far fewer invalidations than the old
        file_size:mtime_ns key).
        """
        png_size, extra_size = self._entry_content_dims(entry)
        if png_size is not None or extra_size is not None:
            return f"c:{int(png_size or 0)}:{int(extra_size or 0)}"
        try:
            file_size, _mtime_ns = rb_cache.file_signature(entry.path)
            return f"s:{int(file_size)}"
        except Exception:
            return "missing"

    # 这个函数块负责处理缩略图文件签名，服务浏览器网格、侧栏或详情的当前运行路径。
    def _thumbnail_file_signature(self, path: str | Path) -> str:
        try:
            file_size, _mtime_ns = rb_cache.file_signature(path)
            return f"s:{int(file_size)}"
        except Exception:
            return "missing"

    # 这个函数块负责控制测试版缩略图持久化开关，用于隔离落盘/SQLite 对滚动的影响。
    def _thumbnail_persistence_enabled(self) -> bool:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_PERSIST", "0") or "").strip().lower()
        return raw in {"1", "true", "yes", "on"}

    # 这个函数块负责控制测试版持久缩略图读取，用于隔离 UI 线程读缓存 PNG 的卡顿。
    def _thumbnail_persistent_cache_read_enabled(self) -> bool:
        raw = str(os.environ.get("ONION_RESOURCE_BROWSER_THUMB_CACHE_READ", "0") or "").strip().lower()
        return raw in {"1", "true", "yes", "on"}

    # 这个函数块负责记住缩略图Pixmap状态，供后续恢复和最近路径使用。
    def _remember_thumb_pixmap(self, key: str, pix: QPixmap) -> None:
        remember_thumb_pixmap(self._thumb_cache, key, pix)
        miss_cache = getattr(self, "_persistent_thumb_miss_cache", None)
        if isinstance(miss_cache, set):
            miss_cache.discard(str(key or ""))
        failed_keys = getattr(self, "_painted_thumb_failed_keys", None)
        if isinstance(failed_keys, set):
            failed_keys.discard(str(key or ""))

    # 这个函数块负责保存缩略图atomic数据，统一落盘格式和异常边界。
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

    # 这个函数块负责处理捕获网格滚动锚点，服务浏览器网格、侧栏或详情的当前运行路径。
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
            keys = self._index_grid_keys_for_row(row_index)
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

    # 这个函数块负责处理恢复网格滚动锚点，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_grid_scroll_anchor(self, anchor: GridScrollAnchor | None) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
        except RuntimeError:
            return
        if anchor is None:
            return
        maximum = max(0, int(bar.maximum()))
        raw_scroll = max(0, int(getattr(anchor, "scroll_value", 0) or 0))

        # Primary: keep the pre-operation viewport height. This is the stable
        # quantity — independent of how the anchor key's row index shifted when
        # the index window was rebuilt. Only fall back to the key's new row when
        # the old height no longer exists (content shrank past it).
        if raw_scroll <= maximum:
            value = raw_scroll
        else:
            value = maximum
            key = str(getattr(anchor, "key", "") or "")
            if key:
                # index path: key->row-top WITHOUT offset, so add offset + clamp
                row_top = None
                if self._index_virtual_grid_enabled():
                    row_top = self._index_grid_scroll_value_for_key(key)
                    if row_top is None:
                        index = self._index_window_index_for_key(key)
                        columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
                        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
                        row_top = int(index // columns) * row_height if index is not None and row_height > 0 else None
                if row_top is not None:
                    value = min(max(0, int(row_top) + int(anchor.offset_px)), maximum)
                else:
                    # non-index fallback: this helper already folds in offset + clamp
                    value = scroll_value_for_anchor(
                        anchor,
                        getattr(self, "_grid_row_by_key", {}) or {},
                        int(getattr(self, "_grid_row_height", 0) or 0),
                        maximum,
                    )
        if value <= 0 and raw_scroll <= 0:
            return
        self._restore_grid_scroll_value(value)

    # 这个函数块负责安排网格锚点恢复延迟任务，合并短时间内的重复刷新。
    def _schedule_grid_anchor_restore(self, anchor: GridScrollAnchor | None) -> None:
        if anchor is None:
            return
        # Single deferred correction pass. The synchronous restore inside
        # _rebuild_grid_preserving_anchor already places the scrollbar before the
        # first paint; this catches any late maximum settle. Multiple retries
        # previously fought each other and landed on a stale maximum.
        QTimer.singleShot(0, lambda value=anchor: self._restore_grid_scroll_anchor(value))

    # 这个函数块负责处理rebuild网格preserving锚点，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rebuild_grid_preserving_anchor(self, anchor: GridScrollAnchor | None = None) -> None:
        if anchor is None:
            anchor = self._capture_grid_scroll_anchor()
        # Wrap rebuild + first scroll restore in one updates-disabled window so
        # the intermediate (scrolled-to-top / empty) frame never paints — this
        # removes the visible "flash to top then jump back".
        self._set_grid_updates_enabled(False)
        try:
            self._rebuild_grid()
            self._restore_grid_scroll_anchor(anchor)
        finally:
            self._set_grid_updates_enabled(True)
            try:
                self.grid_host.update()
                self.scroll.viewport().update()
            except RuntimeError:
                pass
        # one deferred correction in case the scrollbar maximum settles late
        self._schedule_grid_anchor_restore(anchor)

    # 这个函数块负责处理fit缩略图到canvas，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责加载persistent缩略图数据，优先复用缓存并隔离读取细节。
    def _load_persistent_thumbnail(self, card: ResourceCard) -> QPixmap:
        key = self._thumbnail_cache_key(card)
        return self._load_persistent_thumbnail_for_entry(card.entry, card.preview.size(), key=key)

    # 这个函数块负责加载persistent缩略图用于条目数据，优先复用缓存并隔离读取细节。
    def _load_persistent_thumbnail_for_entry(self, entry: ResourceBrowserEntry, size: QSize, *, key: str = "") -> QPixmap:
        if not self._thumbnail_persistent_cache_read_enabled():
            return QPixmap()
        if self._resource_cache_conn is None:
            return QPixmap()
        if self._preview_background_color().lower() != "#1f2029":
            return QPixmap()
        key = str(key or self._thumbnail_cache_key_for_entry(entry, size))
        miss_cache = getattr(self, "_persistent_thumb_miss_cache", None)
        if not isinstance(miss_cache, set):
            miss_cache = set()
            self._persistent_thumb_miss_cache = miss_cache
        if key in miss_cache:
            return QPixmap()
        png_size, extra_size = self._entry_content_dims(entry)
        lookup_size = QSize(size)
        try:
            persistent_thumb = rb_cache.get_thumbnail_path(
                self._resource_cache_conn,
                entry.path,
                lookup_size.width(),
                lookup_size.height(),
                png_size=png_size,
                extra_size=extra_size,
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
                        png_size=png_size,
                        extra_size=extra_size,
                    )
                    lookup_size = standard_size if persistent_thumb else lookup_size
                except Exception:
                    persistent_thumb = ""
        if not persistent_thumb:
            miss_cache.add(key)
            if len(miss_cache) > 3000:
                for old_key in list(miss_cache)[:500]:
                    miss_cache.discard(old_key)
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
            miss_cache.add(key)
        elif pix.size() != size:
            pix = self._fit_thumbnail_to_canvas(pix, size)
        return pix

    # 这个函数块负责保存generated缩略图结果，便于索引或缩略图后续复用。
    def _store_generated_thumbnail(
        self,
        entry: ResourceBrowserEntry,
        size: QSize,
        pix: QPixmap,
        *,
        allow_nonstandard: bool = False,
    ) -> None:
        if not self._thumbnail_persistence_enabled():
            return
        if pix.isNull() or self._resource_cache_conn is None:
            return
        if self._preview_background_color().lower() != "#1f2029":
            return
        standard_size = QSize(
            self._thumb_width_for_height(self._entry_aspect(entry), _MANAGE_THUMB_BASE_HEIGHT),
            _MANAGE_THUMB_BASE_HEIGHT,
        )
        if not allow_nonstandard and size != standard_size:
            return
        png_size, extra_size = self._entry_content_dims(entry)
        try:
            thumb_path = rb_cache.new_thumbnail_path(
                entry.path,
                size.width(),
                size.height(),
                self._resource_thumbnail_dir,
                png_size=png_size,
                extra_size=extra_size,
            )
            if self._save_thumbnail_atomic(pix, thumb_path):
                rb_cache.put_thumbnail_path(
                    self._resource_cache_conn,
                    entry.path,
                    size.width(),
                    size.height(),
                    thumb_path,
                    png_size=png_size,
                    extra_size=extra_size,
                )
        except Exception:
            pass

    # 这个函数块负责保存条目图片record结果，便于索引或缩略图后续复用。
    def _store_entry_image_record(self, entry: ResourceBrowserEntry) -> None:
        if not self._thumbnail_persistence_enabled():
            return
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

    # 这个函数块负责应用缓存缩略图结果，把后台数据转换为当前 UI 状态。
    def _apply_cached_thumbnail(self, card: ResourceCard, *, memory_only: bool = False) -> bool:
        key = self._thumbnail_cache_key(card)
        pix = cached_thumb_pixmap(self._thumb_cache, key)
        if memory_only and not isinstance(pix, QPixmap):
            return False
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

    # 这个函数块负责处理绘制模式缩略图用于条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _painted_thumbnail_for_entry(self, entry: ResourceBrowserEntry, size: QSize, *, key: str = "") -> QPixmap:
        key = str(key or self._thumbnail_cache_key_for_entry(entry, size))
        pix = cached_thumb_pixmap(self._thumb_cache, key)
        if isinstance(pix, QPixmap) and not pix.isNull():
            return pix
        return QPixmap()

    # 这个函数块负责安排绘制模式可见缩略图加载延迟任务，合并短时间内的重复刷新。
    def _schedule_painted_visible_thumbnail_loading(self, delay_ms: int | None = None) -> None:
        if not self._painted_thumbnail_loading_enabled():
            return
        token = int(getattr(self, "_painted_thumb_schedule_token", 0) or 0) + 1
        self._painted_thumb_schedule_token = token
        generation = int(getattr(self, "_grid_scroll_generation", 0) or 0)
        delay = self._painted_thumbnail_idle_delay_ms() if delay_ms is None else int(delay_ms)
        QTimer.singleShot(
            max(0, int(delay)),
            lambda scheduled_token=token, scheduled_generation=generation: self._start_scheduled_painted_thumbnail_loading(
                scheduled_token,
                scheduled_generation,
            ),
        )

    # 这个函数块负责启动scheduled绘制模式缩略图加载流程，准备线程、信号或临时状态。
    def _start_scheduled_painted_thumbnail_loading(self, token: int, generation: int) -> None:
        if int(token or 0) != int(getattr(self, "_painted_thumb_schedule_token", 0) or 0):
            return
        if bool(getattr(self, "_grid_scroll_active", False)):
            return
        if self._grid_background_deferred_for_scroll():
            self._schedule_painted_visible_thumbnail_loading(delay_ms=self._grid_background_resume_delay_ms())
            return
        if int(generation or 0) != int(getattr(self, "_grid_scroll_generation", 0) or 0):
            return
        self._queue_painted_visible_missing_thumbnails()

    # 这个函数块负责加入绘制模式缩略图条目队列，延后处理以避免阻塞滚动和渲染。
    def _queue_painted_thumbnail_entry(
        self,
        entry: ResourceBrowserEntry,
        size: QSize,
        key: str | None = None,
        *,
        priority: int = 0,
    ) -> None:
        if not self._painted_thumbnail_loading_enabled():
            return
        if self._grid_background_deferred_for_scroll():
            return
        queue = getattr(self, "_painted_thumb_queue", None)
        queued = getattr(self, "_painted_thumb_queued_keys", None)
        if not isinstance(queue, deque):
            queue = deque()
            self._painted_thumb_queue = queue
        if not isinstance(queued, set):
            queued = set()
            self._painted_thumb_queued_keys = queued
        key = str(key or self._thumbnail_cache_key_for_entry(entry, size))
        service = self._thumbnail_service_instance()
        if not key or key in queued or service.has_key(key):
            return
        entry_by_key = getattr(self, "_painted_thumb_entry_by_key", None)
        if not isinstance(entry_by_key, dict):
            entry_by_key = {}
            self._painted_thumb_entry_by_key = entry_by_key
        generation = int(getattr(self, "_grid_scroll_generation", 0) or 0)
        session = int(getattr(self, "_painted_thumb_session", 0) or 0)
        queue.append((entry, QSize(size), key, generation, session, int(priority or 0)))
        entry_by_key[key] = entry
        queued.add(key)
        self._thumb_generation_total = int(getattr(self, "_thumb_generation_total", 0) or 0) + 1
        timer = getattr(self, "_thumb_timer", None)
        if timer is not None and not timer.isActive():
            timer.start()

    # 这个函数块负责加入绘制模式可见缺失缩略图队列，延后处理以避免阻塞滚动和渲染。
    def _queue_painted_visible_missing_thumbnails(self) -> None:
        if not self._painted_thumbnail_loading_enabled() or self._grid_background_deferred_for_scroll():
            return
        items = list(getattr(self.grid_host, "_items", []) or [])
        try:
            scroll_y = int(self.scroll.verticalScrollBar().value())
            viewport_height = max(1, int(self.scroll.viewport().height()))
            visible_rect = QRect(0, scroll_y, max(1, int(self.grid_host.width())), viewport_height)
        except RuntimeError:
            visible_rect = QRect()
        direction = int(getattr(self, "_grid_scroll_direction", 0) or 0)

        # 这个函数块负责处理条目priority，服务浏览器网格、侧栏或详情的当前运行路径。
        def item_priority(item) -> tuple[int, int]:
            rect = getattr(item, "rect", QRect())
            if visible_rect.isValid() and rect.intersects(visible_rect):
                return 10, abs(rect.center().y() - visible_rect.center().y())
            if direction >= 0 and visible_rect.isValid() and rect.top() >= visible_rect.bottom():
                return 5, abs(rect.top() - visible_rect.bottom())
            if direction < 0 and visible_rect.isValid() and rect.bottom() <= visible_rect.top():
                return 5, abs(visible_rect.top() - rect.bottom())
            return 0, abs(rect.center().y() - visible_rect.center().y()) if visible_rect.isValid() else 0

        for item in sorted(items, key=lambda value: (-item_priority(value)[0], item_priority(value)[1])):
            key = str(getattr(item, "thumb_key", "") or self._thumbnail_cache_key_for_entry(item.entry, item.thumb_rect.size()))
            failed_keys = getattr(self, "_painted_thumb_failed_keys", None)
            if isinstance(failed_keys, set) and key in failed_keys:
                continue
            pix = cached_thumb_pixmap(self._thumb_cache, key)
            if not isinstance(pix, QPixmap) or pix.isNull():
                priority, _distance = item_priority(item)
                self._queue_painted_thumbnail_entry(item.entry, item.thumb_rect.size(), key, priority=priority)

    # 这个函数块负责启动绘制模式缩略图decodejobs流程，准备线程、信号或临时状态。
    def _start_painted_thumbnail_decode_jobs(self) -> None:
        if not self._painted_thumbnail_loading_enabled():
            return
        if bool(getattr(self, "_resource_browser_closing", False)):
            return
        if self._grid_background_deferred_for_scroll():
            return
        queue = getattr(self, "_painted_thumb_queue", None)
        queued = getattr(self, "_painted_thumb_queued_keys", None)
        entry_by_key = getattr(self, "_painted_thumb_entry_by_key", None)
        if not isinstance(queue, deque) or not queue:
            return
        if not isinstance(queued, set):
            queued = set()
            self._painted_thumb_queued_keys = queued
        if not isinstance(entry_by_key, dict):
            entry_by_key = {}
            self._painted_thumb_entry_by_key = entry_by_key

        service = self._thumbnail_service_instance()
        processed = 0
        max_sync_checks = 4
        while queue and service.active_size() < service.worker_limit() and processed < max_sync_checks:
            entry, size, key, generation, session, priority = queue.popleft()
            processed += 1
            queued.discard(key)
            if int(session or 0) != int(getattr(self, "_painted_thumb_session", 0) or 0):
                entry_by_key.pop(key, None)
                continue
            if int(generation or 0) != int(getattr(self, "_grid_scroll_generation", 0) or 0):
                entry_by_key.pop(key, None)
                continue
            visible_rect = self.grid_host.rect_for_key(_path_key(entry.path)) if self._painted_grid_active() else None
            if visible_rect is None:
                entry_by_key.pop(key, None)
                continue
            pix = cached_thumb_pixmap(self._thumb_cache, key)
            if not isinstance(pix, QPixmap) or pix.isNull():
                pix = self._load_persistent_thumbnail_for_entry(entry, size, key=key)
                if isinstance(pix, QPixmap) and not pix.isNull():
                    self._remember_thumb_pixmap(key, pix)
            if isinstance(pix, QPixmap) and not pix.isNull():
                self.grid_host.update(visible_rect.adjusted(-2, -2, 2, 2))
                entry_by_key.pop(key, None)
                continue

            requested = service.request(
                ThumbnailDecodeRequest(
                    path=str(entry.path),
                    key=str(key),
                    width=int(size.width()),
                    height=int(size.height()),
                    generation=int(generation),
                    session=int(session),
                    background_color=self._preview_background_color(),
                    priority=int(priority or 0),
                )
            )
            if not requested:
                failed_keys = getattr(self, "_painted_thumb_failed_keys", None)
                if not isinstance(failed_keys, set):
                    failed_keys = set()
                    self._painted_thumb_failed_keys = failed_keys
                failed_keys.add(key)
                entry_by_key.pop(key, None)
                continue

    # 这个函数块负责延迟启动下一张缩略图解码，避免连续解码结果把 UI 和磁盘压成一串长顿挫。
    def _schedule_next_painted_thumbnail_decode_job(self) -> None:
        cooldown_ms = self._painted_thumbnail_decode_cooldown_ms()
        if cooldown_ms <= 0:
            if self._grid_background_deferred_for_scroll():
                self._schedule_painted_visible_thumbnail_loading(delay_ms=self._grid_background_resume_delay_ms())
                return
            self._start_painted_thumbnail_decode_jobs()
            return
        if bool(getattr(self, "_painted_thumb_decode_start_scheduled", False)):
            return
        self._painted_thumb_decode_start_scheduled = True
        QTimer.singleShot(cooldown_ms, self._run_scheduled_painted_thumbnail_decode_job)

    # 这个函数块负责执行被节流的缩略图解码续任务，并在窗口关闭时丢弃请求。
    def _run_scheduled_painted_thumbnail_decode_job(self) -> None:
        self._painted_thumb_decode_start_scheduled = False
        if bool(getattr(self, "_resource_browser_closing", False)):
            return
        if self._grid_background_deferred_for_scroll():
            self._schedule_painted_visible_thumbnail_loading(delay_ms=self._grid_background_resume_delay_ms())
            return
        self._start_painted_thumbnail_decode_jobs()

    # 这个函数块负责处理Pixmap来源绘制模式缩略图结果，服务浏览器网格、侧栏或详情的当前运行路径。
    def _pixmap_from_painted_thumbnail_result(self, result: object) -> QPixmap:
        if not bool(getattr(result, "ok", False)):
            return QPixmap()
        width = int(getattr(result, "width", 0) or 0)
        height = int(getattr(result, "height", 0) or 0)
        data = getattr(result, "data", b"")
        if width <= 0 or height <= 0 or not data:
            return QPixmap()
        image = QImage(
            data,
            width,
            height,
            int(getattr(result, "bytes_per_line", 0) or (width * 4)),
            QImage.Format.Format_RGBA8888,
        ).copy()
        if image.isNull():
            return QPixmap()
        return QPixmap.fromImage(image)

    # 这个函数块负责处理绘制模式缩略图decode结果事件或后台回调，把外部信号落到当前对象状态。
    def _on_painted_thumbnail_decode_result(self, result: object) -> None:
        if not all(hasattr(result, name) for name in ("key", "generation", "session", "width", "height", "data")):
            return
        key = str(getattr(result, "key", "") or "")
        if not key:
            return
        entry_by_key = getattr(self, "_painted_thumb_entry_by_key", None)
        entry = entry_by_key.get(key) if isinstance(entry_by_key, dict) else None
        if isinstance(entry_by_key, dict):
            entry_by_key.pop(key, None)
        self._thumb_generation_done = int(getattr(self, "_thumb_generation_done", 0) or 0) + 1
        if int(getattr(result, "session", 0) or 0) != int(getattr(self, "_painted_thumb_session", 0) or 0):
            self._schedule_next_painted_thumbnail_decode_job()
            return
        if int(getattr(result, "generation", 0) or 0) != int(getattr(self, "_grid_scroll_generation", 0) or 0):
            self._schedule_next_painted_thumbnail_decode_job()
            return
        if entry is None:
            self._schedule_next_painted_thumbnail_decode_job()
            return
        if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(entry.path):
            self._schedule_next_painted_thumbnail_decode_job()
            return
        deleted_keys = getattr(self, "_recently_deleted_thumbnail_keys", None)
        entry_key = _path_key(entry.path)
        if isinstance(deleted_keys, set) and (
            entry_key in deleted_keys
            or any(entry_key.startswith(folder_key + "/") for folder_key in deleted_keys if folder_key)
        ):
            self._schedule_next_painted_thumbnail_decode_job()
            return
        pix = self._pixmap_from_painted_thumbnail_result(result)
        if isinstance(pix, QPixmap) and not pix.isNull():
            image_width = int(getattr(result, "image_width", 0) or 0)
            image_height = int(getattr(result, "image_height", 0) or 0)
            if image_width > 0 and image_height > 0:
                entry.image_width = image_width
                entry.image_height = image_height
                entry.image_size = f"{entry.image_width} x {entry.image_height}"
            self._remember_thumb_pixmap(key, pix)
            self._store_generated_thumbnail(
                entry,
                QSize(int(getattr(result, "width", 0) or 0), int(getattr(result, "height", 0) or 0)),
                pix,
                allow_nonstandard=True,
            )
            self._store_entry_image_record(entry)
            rect = self.grid_host.rect_for_key(_path_key(entry.path)) if self._painted_grid_active() else None
            if rect is not None:
                self.grid_host.update(rect.adjusted(-2, -2, 2, 2))
        else:
            failed_keys = getattr(self, "_painted_thumb_failed_keys", None)
            if not isinstance(failed_keys, set):
                failed_keys = set()
                self._painted_thumb_failed_keys = failed_keys
            failed_keys.add(key)
            if len(failed_keys) > 3000:
                for old_key in list(failed_keys)[:500]:
                    failed_keys.discard(old_key)
        self._schedule_next_painted_thumbnail_decode_job()
        queue = getattr(self, "_painted_thumb_queue", None)
        service = self._thumbnail_service_instance()
        if not queue and service.active_size() <= 0 and service.queue_size() <= 0:
            self._clear_visible_thumbnail_status_if_done()

    # 这个函数块负责加载绘制模式缩略图batch数据，优先复用缓存并隔离读取细节。
    def _load_painted_thumbnail_batch(self) -> None:
        if self._grid_background_deferred_for_scroll():
            self._thumb_timer.stop()
            return
        queue = getattr(self, "_painted_thumb_queue", None)
        if not isinstance(queue, deque):
            self._thumb_timer.stop()
            return
        with self._metrics().measure("painted-thumbnail-batch", queued=len(queue)) as metric:
            self._start_painted_thumbnail_decode_jobs()
            service = self._thumbnail_service_instance()
            metric["active"] = service.active_size()
            metric["service_queue"] = service.queue_size()
            metric["remaining"] = len(queue)
        service = self._thumbnail_service_instance()
        if queue and service.active_size() <= 0:
            self._thumb_timer.start()
        else:
            self._thumb_timer.stop()
            if not queue and service.active_size() <= 0 and service.queue_size() <= 0:
                self._clear_visible_thumbnail_status_if_done()

    # 这个函数块负责启动缩略图加载流程，准备线程、信号或临时状态。
    def _start_thumbnail_loading(self) -> None:
        self._thumb_timer.stop()
        self._thumb_queue = deque()
        self._thumb_queued_keys = set()
        self._thumb_generation_total = 0
        self._thumb_generation_done = 0
        self._queue_thumbnail_cards(self.cards)
        self._load_thumbnail_batch()

    # 这个函数块负责加入缩略图卡片队列，延后处理以避免阻塞滚动和渲染。
    def _queue_thumbnail_cards(self, cards: list[ResourceCard]) -> None:
        self._thumb_queue, self._thumb_queued_keys, added = rebuild_thumbnail_queue(
            self._thumb_queue,
            cards,
            live_cards=self.cards,
            cache_key=self._thumbnail_cache_key,
            parent_alive=lambda card: card.parent() is not None,
        )
        self._thumb_generation_total = int(getattr(self, "_thumb_generation_total", 0) or 0) + int(added)

    # 这个函数块负责清理可见缩略图状态ifdone状态，避免旧数据影响下一次渲染。
    def _clear_visible_thumbnail_status_if_done(self) -> None:
        return

    # 这个函数块负责加载缩略图batch数据，优先复用缓存并隔离读取细节。
    def _load_thumbnail_batch(self) -> None:
        if self._painted_grid_active():
            self._load_painted_thumbnail_batch()
            return
        if self._grid_background_deferred_for_scroll():
            self._thumb_timer.stop()
            return
        batch_size = 1
        loaded = 0
        with self._metrics().measure("thumbnail-batch", queued=len(self._thumb_queue)) as metric:
            while self._thumb_queue and loaded < batch_size:
                card = self._thumb_queue.popleft()
                key = self._thumbnail_cache_key(card)
                self._thumb_queued_keys.discard(key)
                if card.parent() is None or card not in self.cards:
                    continue
                pix = cached_thumb_pixmap(self._thumb_cache, key)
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
            metric["loaded"] = loaded
            metric["remaining"] = len(self._thumb_queue)
        if self._thumb_queue:
            self._thumb_timer.start()
        else:
            self._thumb_timer.stop()
            self._clear_visible_thumbnail_status_if_done()
