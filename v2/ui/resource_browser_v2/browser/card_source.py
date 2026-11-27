# 卡片浏览器卡片数据源：从内存或索引窗口向虚拟网格提供条目。
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.grid_layout import CardLayoutItem, DEFAULT_PORTRAIT_ASPECT, DEFAULT_SCENE_ASPECT
from ui.resource_browser_v2.browser.image_utils import _entry_image_size, _path_key
from ui.resource_browser_v2.browser.index_window import ResourceIndexWindow
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


PendingFilter = Callable[[str], bool]


# 这个类块封装Memory卡片数据源，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class MemoryCardSource:
    entries: list[ResourceBrowserEntry]
    pending_filter: PendingFilter | None = None
    read_missing_image_size: bool = True

    # 这个函数块负责提供无 IO 的默认尺寸，避免临时视图布局阶段打开大量图片文件。
    def _layout_size_for_entry(self, entry: ResourceBrowserEntry) -> tuple[int, int]:
        width = int(getattr(entry, "image_width", 0) or 0)
        height = int(getattr(entry, "image_height", 0) or 0)
        if width > 0 and height > 0:
            return width, height
        if self.read_missing_image_size:
            size = _entry_image_size(entry)
            return int(size.width()), int(size.height())
        aspect = DEFAULT_SCENE_ASPECT if str(getattr(entry, "file_type", "") or "").strip().lower() == "scene" else DEFAULT_PORTRAIT_ASPECT
        fallback_height = 1420
        return max(1, int(round(fallback_height * aspect))), fallback_height

    # 这个函数块负责处理count，服务浏览器网格、侧栏或详情的当前运行路径。
    def count(self) -> int:
        return len(self.entries)

    # 这个函数块负责处理布局条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def layout_items(self) -> list[CardLayoutItem]:
        items: list[CardLayoutItem] = []
        pending = self.pending_filter
        for index, entry in enumerate(list(self.entries or [])):
            if pending is not None and pending(entry.path):
                continue
            width, height = self._layout_size_for_entry(entry)
            key = _path_key(entry.path)
            items.append(
                CardLayoutItem(
                    index=index,
                    key=key,
                    file_type=str(getattr(entry, "file_type", "") or "").strip().lower(),
                    width=int(width),
                    height=int(height),
                    ref=entry,
                )
            )
        return items

    # 这个函数块负责处理indexed条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def indexed_entries(self, start: int, count: int, *, cached: bool = False) -> list[tuple[int, ResourceBrowserEntry]]:
        del cached
        start = max(0, int(start))
        end = min(len(self.entries), start + max(0, int(count)))
        pending = self.pending_filter
        out: list[tuple[int, ResourceBrowserEntry]] = []
        for index in range(start, end):
            entry = self.entries[index]
            if pending is None or not pending(entry.path):
                out.append((index, entry))
        return out

    # 这个函数块负责处理条目按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def entry_by_key(self, key: str) -> ResourceBrowserEntry | None:
        target = _path_key(key)
        if not target:
            return None
        pending = self.pending_filter
        for entry in self.entries:
            if _path_key(entry.path) == target and (pending is None or not pending(entry.path)):
                return entry
        return None


# 这个类块封装索引卡片数据源，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class IndexCardSource:
    conn: Any
    query: dict[str, object]
    window: ResourceIndexWindow
    pending_filter: PendingFilter | None = None

    # 这个函数块负责处理count，服务浏览器网格、侧栏或详情的当前运行路径。
    def count(self) -> int:
        return max(0, int(getattr(self.window, "total_count", 0) or 0))

    # 这个函数块负责处理布局条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def layout_items(self) -> list[CardLayoutItem]:
        if not self.query or self.conn is None:
            return []
        try:
            raw_items = rb_cache.query_resource_index_layout_items(self.conn, **self.query)
        except Exception:
            raw_items = []
        pending = self.pending_filter
        out: list[CardLayoutItem] = []
        for index, raw in enumerate(list(raw_items or [])):
            path = str(raw.get("path") or raw.get("path_key") or "") if isinstance(raw, dict) else ""
            key = _path_key(path)
            if pending is not None and pending(path or key):
                continue
            out.append(
                CardLayoutItem(
                    index=index,
                    key=key,
                    file_type=str(raw.get("file_type", "") or "").strip().lower() if isinstance(raw, dict) else "",
                    width=int(raw.get("width", 0) or 0) if isinstance(raw, dict) else 0,
                    height=int(raw.get("height", 0) or 0) if isinstance(raw, dict) else 0,
                    ref=index,
                )
            )
        return out

    # 这个函数块负责处理indexed条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def indexed_entries(self, start: int, count: int, *, cached: bool = False) -> list[tuple[int, ResourceBrowserEntry]]:
        entries = (
            self.window.cached_indexed_range(start, count)
            if cached
            else self.window.get_indexed_range(start, count)
        )
        pending = self.pending_filter
        if pending is not None:
            entries = [(index, entry) for index, entry in entries if not pending(entry.path)]
        return entries

    # 这个函数块负责处理prefetch，服务浏览器网格、侧栏或详情的当前运行路径。
    def prefetch(self, start: int, count: int) -> None:
        self.window.prefetch_range(start, count)

    # 这个函数块负责处理键range，服务浏览器网格、侧栏或详情的当前运行路径。
    def key_range(self, start: int, count: int) -> list[str]:
        keys = self.window.key_range(start, count)
        pending = self.pending_filter
        if pending is not None:
            keys = [key for key in keys if not pending(key)]
        return keys

    # 这个函数块负责处理键，服务浏览器网格、侧栏或详情的当前运行路径。
    def keys(self) -> list[str]:
        keys = self.window.keys()
        pending = self.pending_filter
        if pending is not None:
            keys = [key for key in keys if not pending(key)]
        return keys

    # 这个函数块负责处理条目按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def entry_by_key(self, key: str) -> ResourceBrowserEntry | None:
        if self.pending_filter is not None and self.pending_filter(key):
            return None
        return self.window.get_entry_by_key(key)
