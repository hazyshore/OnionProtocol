# 卡片浏览器索引窗口：提供分页、过滤和排序后的索引读取视图。
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


EntryFactory = Callable[[object], ResourceBrowserEntry | None]


# 这个类块封装资源索引窗口，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class ResourceIndexWindow:
    conn: object
    query: dict[str, object]
    entry_factory: EntryFactory
    total_count: int = 0
    cache_limit: int = 900
    entries_by_index: OrderedDict[int, ResourceBrowserEntry] = field(default_factory=OrderedDict)
    index_by_key: dict[str, int] = field(default_factory=dict)
    key_cache: list[str] | None = None
    pruned_stale_paths: list[str] = field(default_factory=list)

    # 这个函数块负责处理count，服务浏览器网格、侧栏或详情的当前运行路径。
    def count(self) -> int:
        query = dict(self.query)
        query.pop("sort_key", None)
        query.pop("sort_descending", None)
        self.total_count = rb_cache.count_resource_index(self.conn, **query)
        return self.total_count

    # 这个函数块负责清理缓存状态，避免旧数据影响下一次渲染。
    def clear_cache(self) -> None:
        self.entries_by_index.clear()
        self.index_by_key.clear()
        self.key_cache = None
        self.pruned_stale_paths = []

    # 这个函数块负责处理移除键，服务浏览器网格、侧栏或详情的当前运行路径。
    def remove_keys(
        self,
        keys: set[str] | frozenset[str] | list[str] | tuple[str, ...],
        *,
        removed_count_hint: int = 0,
    ) -> int:
        remove = {_path_key(key) for key in list(keys or []) if str(key or "").strip()}
        if not remove:
            removed = max(0, int(removed_count_hint or 0))
            if removed <= 0:
                return 0
            self.entries_by_index.clear()
            self.index_by_key.clear()
            self.total_count = max(0, int(self.total_count or 0) - removed)
            return removed
        removed = 0
        if self.key_cache is not None:
            before = len(self.key_cache)
            self.key_cache = [key for key in self.key_cache if _path_key(key) not in remove]
            removed = max(removed, before - len(self.key_cache))
        else:
            for entry in self.entries_by_index.values():
                if _path_key(entry.path) in remove:
                    removed += 1
        if removed <= 0:
            removed = len(remove)
        removed = max(removed, max(0, int(removed_count_hint or 0)))
        self.entries_by_index.clear()
        self.index_by_key.clear()
        self.total_count = max(0, int(self.total_count or 0) - removed)
        return removed

    # 这个函数块负责处理remap键，服务浏览器网格、侧栏或详情的当前运行路径。
    def remap_key(self, old_key: str, new_key: str, entry: ResourceBrowserEntry | None = None) -> None:
        old_clean = _path_key(old_key)
        new_clean = _path_key(new_key)
        if not old_clean or not new_clean or old_clean == new_clean:
            return
        index = self.index_by_key.pop(old_clean, None)
        if index is not None:
            self.index_by_key[new_clean] = index
            if entry is not None:
                self.entries_by_index[index] = entry
        if self.key_cache is not None:
            self.key_cache = [new_clean if _path_key(key) == old_clean else key for key in self.key_cache]

    # 这个函数块负责处理刷新，服务浏览器网格、侧栏或详情的当前运行路径。
    def refresh(self, total_hint: int | None = None) -> int:
        self.clear_cache()
        if total_hint is not None:
            self.total_count = max(0, int(total_hint or 0))
            return self.total_count
        return self.count()

    # 这个函数块负责取得range数据，隐藏兼容层和默认值处理。
    def get_range(self, start: int, count: int) -> list[ResourceBrowserEntry]:
        return [entry for _index, entry in self.get_indexed_range(start, count)]

    # 这个函数块负责处理缓存indexedrange，服务浏览器网格、侧栏或详情的当前运行路径。
    def cached_indexed_range(self, start: int, count: int) -> list[tuple[int, ResourceBrowserEntry]]:
        if count <= 0 or self.total_count <= 0:
            return []
        start = max(0, min(int(start), self.total_count))
        end = max(start, min(self.total_count, start + max(0, int(count))))
        return [
            (index, self.entries_by_index[index])
            for index in range(start, end)
            if index in self.entries_by_index
        ]

    # 这个函数块负责处理prefetchrange，服务浏览器网格、侧栏或详情的当前运行路径。
    def prefetch_range(self, start: int, count: int) -> None:
        self.get_indexed_range(start, count)

    # 这个函数块负责取得indexedrange数据，隐藏兼容层和默认值处理。
    def get_indexed_range(self, start: int, count: int) -> list[tuple[int, ResourceBrowserEntry]]:
        if count <= 0 or self.total_count <= 0:
            return []
        start = max(0, min(int(start), self.total_count))
        end = max(start, min(self.total_count, start + max(0, int(count))))
        missing = [index for index in range(start, end) if index not in self.entries_by_index]
        if missing:
            fetch_start = max(0, missing[0] - 24)
            fetch_end = min(self.total_count, missing[-1] + 25)
            self._fetch_range(fetch_start, fetch_end - fetch_start)
        return [
            (index, self.entries_by_index[index])
            for index in range(start, end)
            if index in self.entries_by_index
        ]

    # 这个函数块负责取得条目按键数据，隐藏兼容层和默认值处理。
    def get_entry_by_key(self, key: str) -> ResourceBrowserEntry | None:
        clean_key = str(key or "")
        if not clean_key:
            return None
        index = self.index_for_key(clean_key)
        if index is None:
            return None
        entries = self.get_range(index, 1)
        return entries[0] if entries else None

    # 这个函数块负责取得条目按键数据，隐藏兼容层和默认值处理。
    def get_entries_by_keys(self, keys: list[str] | tuple[str, ...] | set[str]) -> list[ResourceBrowserEntry]:
        out: list[ResourceBrowserEntry] = []
        seen: set[str] = set()
        for key in list(keys or []):
            clean_key = str(key or "")
            if not clean_key or clean_key in seen:
                continue
            entry = self.get_entry_by_key(clean_key)
            if entry is not None:
                out.append(entry)
                seen.add(clean_key)
        return out

    # 这个函数块负责处理键，服务浏览器网格、侧栏或详情的当前运行路径。
    def keys(self) -> list[str]:
        if self.key_cache is None:
            self.key_cache = [_path_key(key) for key in rb_cache.query_resource_index_keys(self.conn, **self.query)]
        return list(self.key_cache)

    # 这个函数块负责处理键range，服务浏览器网格、侧栏或详情的当前运行路径。
    def key_range(self, start: int, count: int) -> list[str]:
        if count <= 0 or self.total_count <= 0:
            return []
        rows = rb_cache.query_resource_index_keys(
            self.conn,
            **self.query,
            limit=max(0, int(count)),
            offset=max(0, int(start)),
        )
        return [_path_key(key) for key in rows]

    # 这个函数块负责处理路径元数据用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def path_metadata_for_keys(
        self,
        keys: list[str] | tuple[str, ...] | set[str] | frozenset[str],
        *,
        ordered_keys: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, str]]:
        selected = {_path_key(key) for key in list(keys or []) if str(key or "").strip()}
        if not selected:
            return []
        ordered: list[str] = []
        seen: set[str] = set()
        for key in list(ordered_keys or []):
            clean = _path_key(key)
            if clean in selected and clean not in seen:
                ordered.append(clean)
                seen.add(clean)
        use_query_order = self.total_count > 0 and len(selected) >= int(self.total_count)
        if use_query_order:
            query = dict(self.query)
            if self.key_cache is not None:
                query_rows = rb_cache.query_resource_index_path_metadata_for_query(
                    self.conn,
                    **query,
                    ordered=False,
                )
                metadata_by_key = {str(row.get("path_key") or ""): row for row in query_rows}
                ordered_from_cache = [
                    str(key or "")
                    for key in self.key_cache
                    if str(key or "") in selected
                ]
                final_order = [*ordered, *[key for key in ordered_from_cache if key not in seen]]
                return [
                    metadata_by_key[key]
                    for key in final_order
                    if key in metadata_by_key and str(metadata_by_key[key].get("path") or "").strip()
                ]
            query_rows = rb_cache.query_resource_index_path_metadata_for_query(self.conn, **query)
            if not ordered and len(selected) >= len(query_rows):
                return [row for row in query_rows if str(row.get("path") or "").strip()]
            out: list[dict[str, str]] = []
            selected_ordered = [
                row
                for row in query_rows
                if str(row.get("path_key") or "") in selected
            ]
            by_key = {str(row.get("path_key") or ""): row for row in selected_ordered}
            for key in ordered:
                row = by_key.pop(key, None)
                if row is not None and str(row.get("path") or "").strip():
                    out.append(row)
            out.extend(
                row
                for row in selected_ordered
                if str(row.get("path_key") or "") in by_key and str(row.get("path") or "").strip()
            )
            return out

        metadata = rb_cache.query_resource_index_path_metadata(self.conn, selected)
        if len(seen) < len(selected):
            for key in self.keys():
                clean = _path_key(key)
                if clean in selected and clean not in seen:
                    ordered.append(clean)
                    seen.add(clean)
        if len(seen) < len(selected):
            for key in selected:
                if key not in seen:
                    ordered.append(key)
                    seen.add(key)
        return [
            metadata[key]
            for key in ordered
            if key in metadata and str(metadata[key].get("path") or "").strip()
        ]

    # 这个函数块负责处理索引用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def index_for_key(self, key: str) -> int | None:
        clean_key = str(key or "")
        if not clean_key:
            return None
        if clean_key in self.index_by_key:
            return self.index_by_key[clean_key]
        try:
            index = self.keys().index(clean_key)
        except ValueError:
            return None
        self.index_by_key[clean_key] = index
        return index

    # 这个函数块负责处理fetchrange，服务浏览器网格、侧栏或详情的当前运行路径。
    def _fetch_range(self, start: int, count: int) -> None:
        raw_items = rb_cache.query_resource_index_items(
            self.conn,
            **self.query,
            limit=max(1, int(count)),
            offset=max(0, int(start)),
        )
        for offset, raw in enumerate(list(raw_items or [])):
            index = start + offset
            entry = self.entry_factory(raw)
            if entry is None:
                path = str(raw.get("path", "") or "") if isinstance(raw, dict) else ""
                if path:
                    self.pruned_stale_paths.append(path)
                continue
            self.entries_by_index[index] = entry
            self.entries_by_index.move_to_end(index)
            key = _path_key(entry.path)
            if key:
                self.index_by_key[key] = index
        self._trim_entry_cache()

    # 这个函数块负责处理trim条目缓存，服务浏览器网格、侧栏或详情的当前运行路径。
    def _trim_entry_cache(self) -> None:
        limit = max(50, int(self.cache_limit or 900))
        while len(self.entries_by_index) > limit:
            _index, entry = self.entries_by_index.popitem(last=False)
            key = _path_key(entry.path)
            if key:
                self.index_by_key.pop(key, None)
