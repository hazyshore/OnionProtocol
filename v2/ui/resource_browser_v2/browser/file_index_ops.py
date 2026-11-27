# 卡片浏览器索引文件操作：把文件变更同步到缓存索引。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QThread, QTimer

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.index_sync import default_card_item_for_index, sync_resource_index_scope
from ui.resource_browser_v2.browser.manifest_refresh_worker import ResourceIndexManifestRefreshWorker
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.qt_lifecycle import qt_is_valid


# 这个类块封装资源浏览器文件索引OpsMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserFileIndexOpsMixin:

    # 这个函数块负责处理路径到条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _paths_to_entries(self, paths: list[str | Path]) -> list[ResourceBrowserEntry]:
        by_key = {_path_key(entry.path): entry for entry in [*self.entries, *self.filtered_entries]}
        out: list[ResourceBrowserEntry] = []
        seen: set[str] = set()
        for raw in paths:
            key = _path_key(raw)
            entry = by_key.get(key)
            if entry is None and getattr(self, "_index_mode", False):
                entry = self._index_window_entry_by_key(key)
            if entry is not None and key not in seen:
                out.append(entry)
                seen.add(key)
        return out

    # 这个函数块负责处理根目录用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _root_for_path(self, path: str | Path) -> tuple[str, bool]:
        target = Path(path).resolve(strict=False)
        candidates = self._index_query_roots() or ([self.folder] if self.folder else [])
        best = ""
        for raw in candidates:
            root = Path(str(raw)).resolve(strict=False)
            try:
                if target == root or root in target.parents:
                    if not best or len(str(root)) > len(best):
                        best = str(root)
            except Exception:
                continue
        if best:
            return best, True
        return str(target.parent), True

    # 这个函数块负责处理条目条目dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_item_dict(self, entry: ResourceBrowserEntry, path: Path) -> dict:
        item = getattr(entry, "item", None)
        if hasattr(item, "to_dict"):
            data = dict(item.to_dict())
        elif isinstance(item, dict):
            data = dict(item)
        else:
            data = {}
        if not data and self._index_cache_conn is not None:
            try:
                data = dict(rb_cache.get_resource_index_item(self._index_cache_conn, entry.path) or {})
            except Exception:
                data = {}
        data["path"] = str(path.resolve(strict=False))
        data["file_name"] = path.name
        if entry.tags:
            data["tags"] = list(entry.tags)
        return data

    # 这个函数块负责处理文件索引条目dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def _file_index_item_dict(self, path: Path, fallback_entry: ResourceBrowserEntry | None = None) -> dict | None:
        if not path.is_file():
            return None
        data = default_card_item_for_index(path)
        if data is None:
            return None
        if fallback_entry is not None and fallback_entry.tags:
            data["tags"] = list(fallback_entry.tags)
        return data

    # 这个函数块负责处理upsert索引文件，服务浏览器网格、侧栏或详情的当前运行路径。
    def _upsert_index_file(self, path: Path, fallback_entry: ResourceBrowserEntry | None = None) -> bool:
        if self._index_cache_conn is None or not path.is_file():
            return False
        item = self._file_index_item_dict(path, fallback_entry)
        if not item:
            return False
        root, recursive = self._root_for_path(path)
        try:
            rb_cache.put_resource_index_items(
                self._index_cache_conn,
                root=root,
                recursive=recursive,
                items=[item],
                replace_root=False,
            )
            rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
            self._mark_resource_index_roots_dirty({root}, reason="file-upsert")
            return True
        except Exception:
            return False

    # 这个函数块负责处理repair文件夹索引来源disk，服务浏览器网格、侧栏或详情的当前运行路径。
    def _repair_folder_index_from_disk(self, folder: str | Path) -> int:
        if self._index_cache_conn is None:
            return 0
        root = Path(folder)
        if not root.is_dir():
            return 0
        repaired = 0
        for path in root.glob("*.png"):
            if not path.is_file():
                continue
            try:
                if rb_cache.get_resource_index_item(self._index_cache_conn, path) is not None:
                    continue
            except Exception:
                pass
            if self._upsert_index_file(path):
                repaired += 1
        return repaired

    # 这个函数块负责处理mark资源索引rootsdirty，服务浏览器网格、侧栏或详情的当前运行路径。
    def _mark_resource_index_roots_dirty(self, roots: set[str] | list[str] | tuple[str, ...], *, reason: str = "incremental") -> None:
        """Precise in-app ops already updated the index rows correctly.

        Continuous file operations must not immediately spin up another Qt
        worker. Mark manifests dirty and let the next explicit scan/open verify
        them on its normal path.
        """
        for root in roots:
            text = str(root or "").strip()
            if not text:
                continue
            try:
                rb_cache.mark_resource_index_manifest_dirty(text, reason=str(reason or "incremental"))
            except Exception:
                pass

    # 这个函数块负责安排资源索引manifest刷新延迟任务，合并短时间内的重复刷新。
    def _schedule_resource_index_manifest_refresh(self, roots: set[str] | list[str] | tuple[str, ...]) -> None:
        pending = getattr(self, "_pending_manifest_signature_roots", None)
        if pending is None:
            pending = set()
            self._pending_manifest_signature_roots = pending
        added = False
        for root in roots:
            text = str(root or "").strip()
            if text:
                pending.add(text)
                added = True
        if not added:
            return
        timer = getattr(self, "_manifest_refresh_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(1800)
            timer.timeout.connect(self._start_pending_manifest_refresh)
            self._manifest_refresh_timer = timer
        timer.start()

    # 这个函数块负责启动pendingmanifest刷新流程，准备线程、信号或临时状态。
    def _start_pending_manifest_refresh(self) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        thread = getattr(self, "_manifest_refresh_thread", None)
        if thread is not None and thread.isRunning():
            # a refresh is in flight; re-arm so newly-pending roots are picked up
            timer = getattr(self, "_manifest_refresh_timer", None)
            if timer is not None and getattr(self, "_pending_manifest_signature_roots", None):
                timer.start()
            return
        pending = set(getattr(self, "_pending_manifest_signature_roots", set()) or set())
        if not pending:
            return
        self._pending_manifest_signature_roots = set()

        worker = ResourceIndexManifestRefreshWorker(sorted(pending))
        thread = QThread(self)
        worker.moveToThread(thread)
        self._manifest_refresh_thread = thread
        self._manifest_refresh_worker = worker
        thread.started.connect(worker.run)
        worker.finished.connect(self._finish_manifest_refresh)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    # 这个函数块负责收尾manifest刷新流程，释放临时状态并触发后续刷新。
    def _finish_manifest_refresh(self, _result: object) -> None:
        self._manifest_refresh_thread = None
        self._manifest_refresh_worker = None
        # if more roots accumulated while we ran, schedule another pass
        if getattr(self, "_pending_manifest_signature_roots", None) and qt_is_valid(self):
            timer = getattr(self, "_manifest_refresh_timer", None)
            if timer is not None:
                timer.start()

    # 这个函数块负责刷新文件夹索引来源disk视图或缓存，保持当前筛选和选择语义。
    def _refresh_folder_index_from_disk(self, folder: str | Path, *, recursive: bool = False) -> int:
        if self._index_cache_conn is None:
            return 0
        target = Path(folder)
        if not target.is_dir():
            return 0
        root, _root_recursive = self._root_for_path(target)
        try:
            result = sync_resource_index_scope(
                self._index_cache_conn,
                root=root,
                folder=target,
                recursive=bool(recursive),
            )
            return int(result.changed or 0)
        except Exception:
            return 0

    # 这个函数块负责刷新索引视图afterdiff视图或缓存，保持当前筛选和选择语义。
    def _refresh_index_view_after_diff(self, previous_filter: tuple[str, object] | None = None) -> None:
        try:
            current_filter = previous_filter or self._current_filter_data()
        except Exception:
            current_filter = ("category", "all")
        anchor = None
        capture_anchor = getattr(self, "_capture_grid_scroll_anchor", None)
        if callable(capture_anchor):
            try:
                anchor = capture_anchor()
            except Exception:
                anchor = None
        self._load_index_sidebars()
        self._populate_categories()
        if isinstance(current_filter, tuple) and len(current_filter) == 2:
            self._set_current_filter((str(current_filter[0]), current_filter[1]))
        if getattr(self, "_index_mode", False) and getattr(self, "_index_cache_conn", None) is not None:
            if self._load_index_entries(reset_selection=False):
                self.count_label.setText(tr("card_browser.folder_ops.refresh_optimistic_delete_view.text_ef89d81cfd", value1=self._index_loaded_count, value2=self._index_total_count))
                rebuild = getattr(self, "_rebuild_grid_preserving_anchor", None)
                if callable(rebuild):
                    rebuild(anchor)
                else:
                    self._rebuild_grid()
        else:
            self._apply_filters()
        self._update_folder_watcher()

    # 这个函数块负责更新条目after路径change状态，避免调用方直接改多个控件。
    def _update_entry_after_path_change(self, entry: ResourceBrowserEntry, old_path: Path, new_path: Path) -> None:
        old_key = _path_key(old_path)
        new_key = _path_key(new_path)
        new_path_text = str(new_path.resolve(strict=False))
        entry.path = new_path_text
        entry.title = new_path.name
        item = getattr(entry, "item", None)
        if item is not None:
            for attr, value in (("path", new_path_text), ("file_name", new_path.name)):
                try:
                    setattr(item, attr, value)
                except Exception:
                    pass
        if old_key in self.selected_entry_keys:
            self.selected_entry_keys.remove(old_key)
            self.selected_entry_keys.add(new_key)
        self.selected_entry_order = [new_key if key == old_key else key for key in self.selected_entry_order]
        if self.selection_anchor_key == old_key:
            self.selection_anchor_key = new_key
        if old_key in self._tag_metadata:
            self._tag_metadata[new_key] = self._tag_metadata.pop(old_key)
            entry.tags = list(self._tag_metadata.get(new_key, []))
            self._save_tag_metadata()
        if self._index_cache_conn is not None:
            try:
                rb_cache.rename_resource_user_tag_path(self._index_cache_conn, old_path, new_path)
            except Exception:
                pass
        self._move_memory_cache_key(self._thumb_cache, old_key, new_key)
        self._move_memory_cache_key(self._palette_cache, old_key, new_key)

    # 这个函数块负责同步moved条目到索引状态，保持浏览器视图和索引缓存一致。
    def _sync_moved_entry_to_index(self, entry: ResourceBrowserEntry, old_path: Path, new_path: Path) -> None:
        if self._index_cache_conn is None:
            return
        old_root = ""
        try:
            record = rb_cache.get_resource_index_item_root(self._index_cache_conn, old_path)
            if record is not None:
                _item, old_root, _recursive = record
        except Exception:
            old_root = ""
        root, recursive = self._root_for_path(new_path)
        try:
            rb_cache.delete_resource_index_paths(self._index_cache_conn, [old_path])
            rb_cache.put_resource_index_items(
                self._index_cache_conn,
                root=root,
                recursive=recursive,
                items=[self._entry_item_dict(entry, new_path)],
                replace_root=False,
            )
            if old_root and _path_key(old_root) != _path_key(root):
                rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=old_root)
            if not old_root or _path_key(old_root) != _path_key(root):
                rb_cache.refresh_resource_index_root_count(self._index_cache_conn, root=root)
            self._mark_resource_index_roots_dirty({old_root, root}, reason="file-move")
        except Exception:
            pass
