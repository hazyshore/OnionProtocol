# 卡片浏览器快照：把当前条目集合转换为侧栏和筛选可用的数据。
from __future__ import annotations

from collections import deque
from pathlib import Path

from PySide6.QtGui import QPixmap

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_item_filter import item_should_show_in_card_browser
from ui.resource_browser_v2.shared import _type_label_for_item
from ui.resource_browser_v2.browser.auto_tags import build_resource_auto_tags
from ui.resource_browser_v2.browser.image_utils import _entry_title, _path_key
from ui.resource_browser_v2.browser.loading import (
    _REPORT_ENTRIES_CACHE,
    _REPORT_INDEX_CACHE,
    _REPORT_INDEX_CACHE_VERSION,
    _report_folder_cache_key,
    _resource_browser_item_is_ordinary_png,
)
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个类块封装资源浏览器SnapshotMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserSnapshotMixin:
    # 这个函数块负责加载persistent浏览器snapshot数据，优先复用缓存并隔离读取细节。
    def _load_persistent_browser_snapshot(self) -> bool:
        if self.report is None or self._resource_cache_conn is None:
            return False
        try:
            signature = rb_cache.report_snapshot_signature(self.report, self.folder)
            snapshot = rb_cache.get_browser_snapshot(self._resource_cache_conn, self.folder, signature)
        except Exception:
            return False
        if not isinstance(snapshot, dict):
            return False
        item_by_path = {
            _path_key(getattr(item, "path", "")): item
            for item in list(getattr(self.report, "items", []) or [])
            if getattr(item, "path", "")
        }
        entries: list[ResourceBrowserEntry] = []
        for raw in list(snapshot.get("entries") or []):
            if not isinstance(raw, dict):
                return False
            path = str(raw.get("path", "") or "")
            if not path or not Path(path).is_file():
                return False
            item = item_by_path.get(_path_key(path))
            if item is None:
                return False
            if _resource_browser_item_is_ordinary_png(item):
                return False
            if not item_should_show_in_card_browser(item):
                return False
            cached = None
            try:
                cached = rb_cache.get_file_record(self._resource_cache_conn, path)
            except Exception:
                cached = None
            game = str(raw.get("game", "") or "")
            file_type = str(raw.get("file_type", "") or "")
            entries.append(ResourceBrowserEntry(
                path=path,
                title=str(raw.get("title", "") or ""),
                subtitle=str(raw.get("subtitle", "") or ""),
                game=game,
                file_type=file_type,
                item=item,
                linked_role="",
                link_note="",
                coordinate_count=0,
                mod_count=int(raw.get("mod_count", 0) or 0),
                missing_count=int(raw.get("missing_count", 0) or 0),
                available_count=int(raw.get("available_count", 0) or 0),
                not_found_count=int(raw.get("not_found_count", 0) or 0),
                image_size=cached.image_size if cached else str(raw.get("image_size", "") or ""),
                image_width=cached.width if cached else int(raw.get("image_width", 0) or 0),
                image_height=cached.height if cached else int(raw.get("image_height", 0) or 0),
                palette_hex=list(cached.palette or []) if cached else [str(value) for value in list(raw.get("palette_hex") or [])],
                cached_resource_type=cached.resource_type if cached else str(raw.get("cached_resource_type", "") or ""),
                auto_tags=build_resource_auto_tags(item, game=game, file_type=file_type),
                tags=[str(value).strip() for value in list(raw.get("tags") or []) if str(value).strip()],
            ))
        if len(entries) != len(snapshot.get("entries") or []):
            return False
        self.entries = entries
        self._category_counts = {
            str(key): int(value or 0)
            for key, value in dict(snapshot.get("category_counts") or {}).items()
        }
        self._folder_paths_by_key = {
            str(key): Path(str(value))
            for key, value in dict(snapshot.get("folder_paths_by_key") or {}).items()
        }
        self._folder_counts_by_key = {
            str(key): int(value or 0)
            for key, value in dict(snapshot.get("folder_counts_by_key") or {}).items()
        }
        self._store_report_entries(self.report, self.entries)
        self._store_report_index(_report_folder_cache_key(self.folder))
        return True

    # 这个函数块负责保存persistent浏览器snapshot结果，便于索引或缩略图后续复用。
    def _store_persistent_browser_snapshot(self) -> None:
        if self.report is None or self._resource_cache_conn is None:
            return
        entries = []
        for entry in self.entries:
            entries.append({
                "path": entry.path,
                "title": entry.title,
                "subtitle": entry.subtitle,
                "game": entry.game,
                "file_type": entry.file_type,
                "linked_role": entry.linked_role,
                "link_note": entry.link_note,
                "coordinate_count": entry.coordinate_count,
                "mod_count": entry.mod_count,
                "missing_count": entry.missing_count,
                "available_count": entry.available_count,
                "not_found_count": entry.not_found_count,
                "image_size": entry.image_size,
                "image_width": entry.image_width,
                "image_height": entry.image_height,
                "palette_hex": list(entry.palette_hex or []),
                "cached_resource_type": entry.cached_resource_type,
                "auto_tags": list(entry.auto_tags or []),
                "tags": list(entry.tags or []),
            })
        try:
            signature = rb_cache.report_snapshot_signature(self.report, self.folder)
            rb_cache.put_browser_snapshot(
                self._resource_cache_conn,
                self.folder,
                signature,
                entries=entries,
                category_counts=self._category_counts,
                folder_paths_by_key=self._folder_paths_by_key,
                folder_counts_by_key=self._folder_counts_by_key,
            )
            rb_cache.write_scan_manifest(self.folder, signature, entry_count=len(entries))
        except Exception:
            pass

    # 这个函数块负责构建条目数据或控件，供后续渲染和操作复用。
    def _build_entries(self, report) -> list[ResourceBrowserEntry]:
        if report is None:
            return []
        cached_entries = self._cached_report_entries(report)
        if cached_entries is not None:
            return cached_entries
        items = list(getattr(report, "items", []) or [])

        entries: list[ResourceBrowserEntry] = []
        for item in items:
            path = str(getattr(item, "path", "") or "")
            if not path or not Path(path).is_file():
                continue
            if _resource_browser_item_is_ordinary_png(item):
                continue
            cached = None
            if self._resource_cache_conn is not None:
                try:
                    cached = rb_cache.get_file_record(self._resource_cache_conn, path)
                except Exception:
                    cached = None
            file_type = str(getattr(item, "file_type", "") or "")
            if not item_should_show_in_card_browser(item):
                continue
            game = str(getattr(item, "game", "") or "").strip().lower()
            label = _type_label_for_item(item)
            title = _entry_title(item)
            missing = int(getattr(item, "missing_count", 0) or 0)
            available = int(getattr(item, "available_count", 0) or 0)
            not_found = int(getattr(item, "not_found_count", 0) or 0)
            mod_count = len(getattr(item, "available_mod_paths", []) or [])
            tags = [label]
            entries.append(ResourceBrowserEntry(
                path=path,
                title=title,
                subtitle=" / ".join(tags),
                game=game,
                file_type=file_type,
                item=item,
                linked_role="",
                link_note="",
                coordinate_count=0,
                mod_count=mod_count,
                missing_count=missing,
                available_count=available,
                not_found_count=not_found,
                image_size=cached.image_size if cached else "",
                image_width=cached.width if cached else 0,
                image_height=cached.height if cached else 0,
                palette_hex=list(cached.palette or []) if cached else [],
                cached_resource_type=cached.resource_type if cached else "",
                auto_tags=build_resource_auto_tags(item, game=game, file_type=file_type),
                tags=[],
            ))
        self._store_report_entries(report, entries)
        return entries

    # 这个函数块负责处理缓存报告条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cached_report_entries(self, report) -> list[ResourceBrowserEntry] | None:
        try:
            entries = getattr(report, _REPORT_ENTRIES_CACHE, None)
        except Exception:
            return None
        if isinstance(entries, list):
            kept = [
                entry for entry in entries
                if self._entry_file_exists(entry)
                and not _resource_browser_item_is_ordinary_png(getattr(entry, "item", None))
                and item_should_show_in_card_browser(getattr(entry, "item", None))
            ]
            if len(kept) != len(entries):
                self._store_report_entries(report, kept)
                self._clear_report_index_cache()
            return kept
        return None

    # 这个函数块负责处理条目文件exists，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_file_exists(self, entry: ResourceBrowserEntry) -> bool:
        path = str(getattr(entry, "path", "") or "")
        if not path:
            return False
        try:
            return Path(path).is_file()
        except Exception:
            return False

    # 这个函数块负责清理报告索引缓存状态，避免旧数据影响下一次渲染。
    def _clear_report_index_cache(self) -> None:
        if self.report is None:
            return
        try:
            setattr(self.report, _REPORT_INDEX_CACHE, {})
        except Exception:
            pass

    # 这个函数块负责处理检查缺失条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _check_missing_entries(self) -> None:
        self._prune_missing_entries(refresh_view=True)

    # 这个函数块负责处理prune缺失条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _prune_missing_entries(self, *, refresh_view: bool) -> int:
        if self._pruning_missing_entries or not self.entries:
            return 0
        self._pruning_missing_entries = True
        try:
            kept: list[ResourceBrowserEntry] = []
            missing_keys: set[str] = set()
            for entry in self.entries:
                if self._entry_file_exists(entry):
                    kept.append(entry)
                else:
                    missing_keys.add(_path_key(getattr(entry, "path", "")))
            if not missing_keys:
                return 0
            self.entries = kept
            self.filtered_entries = [
                entry for entry in self.filtered_entries
                if _path_key(entry.path) not in missing_keys
            ]
            self._thumb_queue = deque(
                card for card in self._thumb_queue
                if _path_key(card.entry.path) not in missing_keys
            )
            self._thumb_queued_keys = {
                self._thumbnail_cache_key(card)
                for card in self._thumb_queue
                if getattr(card, "parent", lambda: None)() is not None
            }
            for key in missing_keys:
                for thumb_key in list(self._thumb_cache.keys()):
                    if thumb_key == key or (isinstance(thumb_key, str) and thumb_key.startswith(key + "|")):
                        self._thumb_cache.pop(thumb_key, None)
                self._palette_cache.pop(key, None)
            if self.selected_entry is not None and _path_key(self.selected_entry.path) in missing_keys:
                self.selected_entry = None
                self.selected_entry_keys.difference_update(missing_keys)
                self.selected_entry_order = [key for key in self.selected_entry_order if key not in missing_keys]
                self.detail_preview.setPixmap(QPixmap())
                self.detail_preview.setText("\u6587\u4ef6\u5df2\u5220\u9664")
            self._set_detail_name_text("\u6587\u4ef6\u5df2\u5220\u9664", editable=False)
            self.detail_text.setText("\u5f53\u524d\u56fe\u7247\u6587\u4ef6\u5df2\u7ecf\u4e0d\u5b58\u5728\uff0c\u5df2\u4ece\u8d44\u6e90\u6d4f\u89c8\u5668\u4e2d\u79fb\u9664\u3002")
            self.detail_palette.set_colors([])
            self._update_visible_card_selection()
            self._clear_report_index_cache()
            self._store_report_entries(self.report, self.entries)
            self._rebuild_fast_indexes()
            self._populate_categories()
            self._store_persistent_browser_snapshot()
            if refresh_view:
                self._apply_filters()
            return len(missing_keys)
        finally:
            self._pruning_missing_entries = False

    # 这个函数块负责保存报告条目结果，便于索引或缩略图后续复用。
    def _store_report_entries(self, report, entries: list[ResourceBrowserEntry]) -> None:
        try:
            setattr(report, _REPORT_ENTRIES_CACHE, entries)
        except Exception:
            pass

    # 这个函数块负责处理rebuildfastindexes，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rebuild_fast_indexes(self) -> None:
        cache_key = _report_folder_cache_key(self.folder)
        cached_index = self._cached_report_index(cache_key)
        if cached_index is not None:
            self._category_counts = dict(cached_index.get("category_counts", {}))
            self._folder_paths_by_key = dict(cached_index.get("folder_paths_by_key", {}))
            self._folder_counts_by_key = dict(cached_index.get("folder_counts_by_key", {}))
            return

        category_counts = {
            "all": len(self.entries),
            "kk": 0,
            "kks": 0,
            "character": 0,
            "coordinate": 0,
            "scene": 0,
            "missing": 0,
            "available": 0,
            "not_found": 0,
        }
        folder_paths: dict[str, Path] = {}
        folder_counts: dict[str, int] = {}
        root = Path(self.folder).resolve(strict=False) if self.folder else None
        if root is not None:
            folder_paths[""] = root
            folder_counts[""] = 0

        for entry in self.entries:
            if entry.game in {"kk", "kks"}:
                category_counts[entry.game] = category_counts.get(entry.game, 0) + 1
            if entry.file_type in {"character", "coordinate", "scene"}:
                category_counts[entry.file_type] = category_counts.get(entry.file_type, 0) + 1
            if entry.missing_count > 0:
                category_counts["missing"] += 1
            if entry.available_count > 0:
                category_counts["available"] += 1
            if entry.not_found_count > 0:
                category_counts["not_found"] += 1
            folder = Path(entry.path).parent
            direct_counted = False
            while True:
                try:
                    resolved = folder.resolve(strict=False)
                except Exception:
                    resolved = folder
                if root is not None:
                    try:
                        if resolved != root and root not in resolved.parents:
                            break
                    except Exception:
                        break
                key = "" if root is not None and resolved == root else self._folder_filter_key(folder)
                folder_paths[key] = folder
                if not direct_counted:
                    folder_counts[key] = folder_counts.get(key, 0) + 1
                    direct_counted = True
                else:
                    folder_counts.setdefault(key, 0)
                if root is not None and resolved == root:
                    break
                parent = folder.parent
                if parent == folder:
                    break
                folder = parent

        self._category_counts = category_counts
        self._folder_paths_by_key = folder_paths
        self._folder_counts_by_key = folder_counts
        self._store_report_index(cache_key)

    # 这个函数块负责处理缓存报告索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cached_report_index(self, cache_key: str) -> dict | None:
        try:
            cache = getattr(self.report, _REPORT_INDEX_CACHE, None)
        except Exception:
            return None
        if not isinstance(cache, dict):
            return None
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and int(cached.get("version", 0) or 0) != _REPORT_INDEX_CACHE_VERSION:
            return None
        return cached if isinstance(cached, dict) else None

    # 这个函数块负责保存报告索引结果，便于索引或缩略图后续复用。
    def _store_report_index(self, cache_key: str) -> None:
        if self.report is None:
            return
        try:
            cache = getattr(self.report, _REPORT_INDEX_CACHE, None)
        except Exception:
            return
        if not isinstance(cache, dict):
            cache = {}
            try:
                setattr(self.report, _REPORT_INDEX_CACHE, cache)
            except Exception:
                return
        cache[cache_key] = {
            "version": _REPORT_INDEX_CACHE_VERSION,
            "category_counts": dict(self._category_counts),
            "folder_paths_by_key": dict(self._folder_paths_by_key),
            "folder_counts_by_key": dict(self._folder_counts_by_key),
        }
