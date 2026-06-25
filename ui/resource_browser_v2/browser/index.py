# 卡片浏览器索引 mixin：管理索引窗口、筛选、排序和当前数据集。
from __future__ import annotations

from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.loading import _resource_browser_dict_item, _resource_browser_entry_from_item
from ui.resource_browser_v2.browser.index_window import ResourceIndexWindow
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry, _TREE_FILTER_ROLE


# 这个类块封装资源浏览器索引Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserIndexMixin:
    # 这个函数块负责处理索引根目录recursivemap，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_root_recursive_map(self) -> dict[str, bool]:
        if self._index_cache_conn is None:
            return {}
        try:
            rows = rb_cache.list_resource_index_roots(self._index_cache_conn)
        except Exception:
            return {}
        return {
            str(item.get("root_key") or ""): bool(item.get("recursive", True))
            for item in list(rows or [])
            if str(item.get("root_key") or "")
        }

    # 这个函数块负责处理prune缺失索引文件夹用于roots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _prune_missing_index_folders_for_roots(self, roots: list[str]) -> int:
        if self._index_cache_conn is None:
            return 0
        deleted = 0
        for root in list(roots or []):
            root_text = str(root or "").strip()
            if not root_text:
                continue
            try:
                result = rb_cache.prune_missing_resource_index_folders(self._index_cache_conn, root=root_text)
            except Exception:
                continue
            deleted += int(dict(result or {}).get("deleted") or 0)
        if deleted > 0:
            self._index_pruned_stale_paths = True
        return deleted

    # 这个函数块负责安排startup索引diffs用于roots延迟任务，合并短时间内的重复刷新。
    def _schedule_startup_index_diffs_for_roots(self, roots: list[str]) -> None:
        scheduler = getattr(self, "_schedule_cached_folder_index_diff", None)
        if not callable(scheduler):
            return
        scheduled = getattr(self, "_startup_index_diff_scheduled_roots", None)
        if not isinstance(scheduled, set):
            scheduled = set()
            self._startup_index_diff_scheduled_roots = scheduled
        recursive_by_key = self._index_root_recursive_map()
        try:
            previous_filter = self._current_filter_data()
        except Exception:
            previous_filter = None
        for root in list(roots or []):
            root_text = str(root or "").strip()
            if not root_text:
                continue
            root_path = Path(root_text).resolve(strict=False)
            if not root_path.is_dir():
                continue
            root_key = rb_cache._folder_key(root_path)
            if root_key in scheduled:
                continue
            if self._resource_index_root_manifest_is_clean(root_path, recursive=bool(recursive_by_key.get(root_key, True))):
                scheduled.add(root_key)
                continue
            scheduled.add(root_key)
            scheduler(
                str(root_path),
                recursive=bool(recursive_by_key.get(root_key, True)),
                previous_filter=previous_filter,
                reason="startup-verify",
            )

    # 这个函数块负责处理资源索引根目录manifestisclean，服务浏览器网格、侧栏或详情的当前运行路径。
    def _resource_index_root_manifest_is_clean(self, root: str | Path, *, recursive: bool) -> bool:
        try:
            manifest = rb_cache.get_resource_index_manifest(root)
        except Exception:
            return False
        if not manifest:
            return False
        if bool(manifest.get("dirty", False)):
            return False
        try:
            if int(manifest.get("version", 0) or 0) != rb_cache.RESOURCE_INDEX_VERSION:
                return False
            if bool(manifest.get("recursive", True)) != bool(recursive):
                return False
            if int(manifest.get("index_count", 0) or 0) <= 0:
                return False
            return bool(str(manifest.get("signature", "") or ""))
        except Exception:
            return False

    # 这个函数块负责加载索引sidebars数据，优先复用缓存并隔离读取细节。
    def _load_index_sidebars(self) -> None:
        if self._index_cache_conn is None:
            return
        roots = self._index_query_roots()
        if not roots:
            self._category_counts = {
                "all": 0,
                "kk": 0,
                "kks": 0,
                "character": 0,
                "coordinate": 0,
                "scene": 0,
                "missing": 0,
                "available": 0,
                "not_found": 0,
            }
            self._folder_paths_by_key = {}
            self._folder_counts_by_key = {}
            self._index_category_counts_dirty = False
            return
        self._prune_missing_index_folders_for_roots(roots)
        self._schedule_startup_index_diffs_for_roots(roots)
        try:
            self._category_counts = {
                "all": rb_cache.count_resource_index(self._index_cache_conn, roots=roots),
                "kk": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, game="kk"),
                "kks": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, game="kks"),
                "character": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="character"),
                "coordinate": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="coordinate"),
                "scene": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, file_type="scene"),
                "missing": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, missing_only=True),
                "available": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, available_only=True),
                "not_found": rb_cache.count_resource_index(self._index_cache_conn, roots=roots, not_found_only=True),
            }
        except Exception:
            self._category_counts = {"all": self._index_total_count}
        self._index_category_counts_dirty = False
        try:
            if len(roots) <= 1:
                folder_paths, folder_counts = rb_cache.resource_index_folder_counts(self._index_cache_conn, root=roots[0])
                self._folder_paths_by_key = {str(key): Path(str(value)) for key, value in dict(folder_paths).items()}
                self._folder_counts_by_key = {str(key): int(value or 0) for key, value in dict(folder_counts).items()}
            else:
                paths_by_key: dict[str, Path] = {}
                counts_by_key: dict[str, int] = {}
                for root in roots:
                    root_path = Path(root).resolve(strict=False)
                    root_key = self._root_key(root_path)
                    folder_paths, folder_counts = rb_cache.resource_index_folder_counts(self._index_cache_conn, root=root_path)
                    for key, value in dict(folder_paths).items():
                        out_key = root_key if str(key) == "" else str(key)
                        paths_by_key[out_key] = Path(str(value))
                    for key, value in dict(folder_counts).items():
                        out_key = root_key if str(key) == "" else str(key)
                        counts_by_key[out_key] = int(value or 0)
                self._folder_paths_by_key = paths_by_key
                self._folder_counts_by_key = counts_by_key
        except Exception:
            first_root = roots[0] if roots else self.folder
            self._folder_paths_by_key = {"": Path(first_root)}
            self._folder_counts_by_key = {"": self._index_total_count}
        self._merge_manual_folder_paths()

    # 这个函数块负责处理当前筛选数据，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_filter_data(self) -> tuple[str, object]:
        manual_filter = getattr(self, "_tag_entry_filter", None)
        if isinstance(manual_filter, tuple) and len(manual_filter) == 2:
            return str(manual_filter[0]), manual_filter[1]
        current = self.category_tree.currentIndex()
        filter_data = current.data(_TREE_FILTER_ROLE) if current.isValid() else ("category", "all")
        if not isinstance(filter_data, tuple) or len(filter_data) != 2:
            filter_data = ("category", "all")
        return str(filter_data[0]), filter_data[1]

    # 这个函数块负责处理索引query用于当前筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_query_for_current_filter(self) -> dict[str, object] | None:
        if not self._index_mode:
            return None
        filter_kind, filter_value = self._current_filter_data()
        if filter_kind == "tags":
            return None
        roots = self._index_query_roots()
        if not roots:
            return None
        query: dict[str, object] = {
            "search": self.search_line.text().strip() if hasattr(self, "search_line") else "",
            "sort_key": str(getattr(self, "_sort_key", "name") or "name"),
            "sort_descending": bool(getattr(self, "_sort_descending", False)),
        }
        if len(roots) > 1:
            query["roots"] = roots
        elif roots:
            query["root"] = roots[0]
        if filter_kind == "category":
            key = str(filter_value or "all")
            if key in {"kk", "kks"}:
                query["game"] = key
            elif key in {"character", "coordinate", "scene"}:
                query["file_type"] = key
            elif key == "missing":
                query["missing_only"] = True
            elif key == "available":
                query["available_only"] = True
            elif key == "not_found":
                query["not_found_only"] = True
        elif filter_kind == "folder":
            query["folder"] = self._folder_path_from_key(str(filter_value or ""))
            query["folder_recursive"] = bool(getattr(self, "_folder_filter_recursive", False))
        elif filter_kind == "tag":
            query["tag"] = str(filter_value or "")
        elif filter_kind == "tag_group":
            query["tags_any"] = [
                str(tag or "").strip()
                for tag in list(filter_value or [])
                if str(tag or "").strip()
            ]
        elif filter_kind == "untagged":
            query["manual_untagged"] = True
        return query

    # 这个函数块负责处理索引条目来源raw条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_entries_from_raw_items(self, raw_items: list[object]) -> tuple[list[ResourceBrowserEntry], list[str]]:
        entries: list[ResourceBrowserEntry] = []
        stale_paths: list[str] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            entry = _resource_browser_entry_from_item(_resource_browser_dict_item(raw), self._resource_cache_conn)
            if entry is not None:
                entries.append(entry)
            else:
                path = str(raw.get("path", "") or "")
                if path:
                    stale_paths.append(path)
        return entries, stale_paths

    # 这个函数块负责处理条目来源索引raw条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_from_index_raw_item(self, raw: object) -> ResourceBrowserEntry | None:
        if not isinstance(raw, dict):
            return None
        return _resource_browser_entry_from_item(_resource_browser_dict_item(raw), self._resource_cache_conn)

    # 这个函数块负责处理prune索引过期路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _prune_index_stale_paths(self, stale_paths: list[str]) -> None:
        stale = [str(path) for path in list(stale_paths or []) if str(path or "").strip()]
        if not stale or self._index_cache_conn is None:
            return
        try:
            rb_cache.delete_resource_index_paths(self._index_cache_conn, stale)
            self._index_pruned_stale_paths = True
            for root in self._index_query_roots():
                try:
                    rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
                except Exception:
                    pass
        except Exception:
            pass

    # 这个函数块负责创建索引窗口对象，集中处理默认值和兼容参数。
    def _make_index_window(self, query: dict[str, object]) -> ResourceIndexWindow:
        return ResourceIndexWindow(
            self._index_cache_conn,
            dict(query),
            self._entry_from_index_raw_item,
            cache_limit=max(240, int(getattr(self, "_index_window_cache_limit", 900) or 900)),
        )

    # 这个函数块负责处理索引counthint用于当前筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_count_hint_for_current_filter(self, query: dict[str, object]) -> int | None:
        if bool(getattr(self, "_index_category_counts_dirty", False)):
            return None
        if str(query.get("search") or "").strip():
            return None
        try:
            filter_kind, filter_value = self._current_filter_data()
        except Exception:
            return None
        if filter_kind != "category":
            return None
        key = str(filter_value or "all").strip()
        if key not in {"all", "kk", "kks", "character", "coordinate", "scene", "missing", "available", "not_found"}:
            return None
        counts = getattr(self, "_category_counts", {}) or {}
        if key not in counts:
            return None
        try:
            return max(0, int(counts.get(key) or 0))
        except Exception:
            return None

    # 这个函数块负责加载索引条目数据，优先复用缓存并隔离读取细节。
    def _load_index_entries(self, *, reset_selection: bool = True) -> bool:
        if not self._index_mode or self._index_cache_conn is None:
            return False
        query = self._index_query_for_current_filter()
        if query is None:
            return False
        self._index_current_query = dict(query)
        window = self._make_index_window(query)
        try:
            total = window.refresh(total_hint=self._index_count_hint_for_current_filter(query))
        except Exception:
            return False
        self._resource_index_window = window
        self.entries = []
        self.filtered_entries = []
        self._index_total_count = int(total or 0)
        self._index_loaded_count = int(total or 0)
        if reset_selection:
            self.selected_entry_keys.clear()
            self.selected_entry_order = []
            self.selection_anchor_key = ""
            self.selected_entry = None
        return True

    # 这个函数块负责加载all索引条目用于选择数据，优先复用缓存并隔离读取细节。
    def _load_all_index_entries_for_selection(self) -> bool:
        return False

    # 这个函数块负责处理索引窗口条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_entries(self, start: int, count: int) -> list[ResourceBrowserEntry]:
        return [entry for _index, entry in self._index_window_indexed_entries(start, count)]

    # 这个函数块负责处理索引窗口indexed条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_indexed_entries(self, start: int, count: int) -> list[tuple[int, ResourceBrowserEntry]]:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return []
        entries = window.get_indexed_range(start, count)
        if window.pruned_stale_paths:
            stale = list(window.pruned_stale_paths)
            window.pruned_stale_paths = []
            self._prune_index_stale_paths(stale)
        if hasattr(self, "_path_is_pending_delete"):
            entries = [
                (index, entry)
                for index, entry in entries
                if not self._path_is_pending_delete(entry.path)
            ]
        return entries

    # 这个函数块负责处理索引窗口缓存indexed条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_cached_indexed_entries(self, start: int, count: int) -> list[tuple[int, ResourceBrowserEntry]]:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return []
        entries = window.cached_indexed_range(start, count)
        if hasattr(self, "_path_is_pending_delete"):
            entries = [
                (index, entry)
                for index, entry in entries
                if not self._path_is_pending_delete(entry.path)
            ]
        return entries

    # 这个函数块负责处理索引窗口prefetch，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_prefetch(self, start: int, count: int) -> None:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return
        window.prefetch_range(start, count)
        if window.pruned_stale_paths:
            stale = list(window.pruned_stale_paths)
            window.pruned_stale_paths = []
            self._prune_index_stale_paths(stale)

    # 这个函数块负责处理索引窗口键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_keys(self) -> list[str]:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return []
        keys = window.keys()
        if hasattr(self, "_path_is_pending_delete"):
            keys = [key for key in keys if not self._path_is_pending_delete(key)]
        return keys

    # 这个函数块负责处理索引窗口键range，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_key_range(self, start: int, count: int) -> list[str]:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return []
        keys = window.key_range(start, count)
        if hasattr(self, "_path_is_pending_delete"):
            keys = [key for key in keys if not self._path_is_pending_delete(key)]
        return keys

    # 这个函数块负责处理索引窗口条目按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_entry_by_key(self, key: str) -> ResourceBrowserEntry | None:
        if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(key):
            return None
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return None
        return window.get_entry_by_key(key)

    # 这个函数块负责处理索引窗口条目按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_entries_by_keys(self, keys: list[str] | tuple[str, ...] | set[str]) -> list[ResourceBrowserEntry]:
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return []
        return window.get_entries_by_keys(keys)

    # 这个函数块负责处理索引窗口索引用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_window_index_for_key(self, key: str) -> int | None:
        if hasattr(self, "_path_is_pending_delete") and self._path_is_pending_delete(key):
            return None
        window = getattr(self, "_resource_index_window", None)
        if not isinstance(window, ResourceIndexWindow):
            return None
        return window.index_for_key(key)
