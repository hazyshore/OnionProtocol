# 卡片浏览器文件夹操作：处理添加文件夹、打开目录和目录级刷新。
from __future__ import annotations

import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread

from PySide6.QtCore import QByteArray, QMimeData, QObject, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox, QProgressDialog

from core.koi_loader import resource_browser_cache as rb_cache
from ui.dialogs import ThemedProgressDialog, configure_total_progress_dialog
from ui.resource_browser_v2.browser.detail_helpers import _open_path_parent_in_explorer, _safe_detail_folder_name
from ui.resource_browser_v2.browser.delete_worker import delete_path
from ui.resource_browser_v2.browser.file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    FileOperationWorker,
    top_level_conflict_pairs,
)
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import _TREE_FILTER_ROLE
from ui.resource_browser_v2.browser.operation_dialogs import ConflictPolicyDialog
from ui.resource_browser_v2.browser.operation_backend import sync_deleted_paths_storage
from ui.resource_browser_v2.browser.operation_sync import ResourceBrowserOperationSync
from ui.resource_browser_v2.browser.operation_models import ResourceOperationStorageResult, ResourceOperationSyncConfig
from ui.resource_browser_v2.browser.operation_view import (
    ResourceOperationViewTransaction,
    affected_keys_for_paths,
    key_is_affected,
)
from ui.resource_browser_v2.browser.pending_delete import (
    PendingDeleteScope,
    merge_pending_delete_scope,
    path_is_pending_delete,
    pending_delete_scope_for_paths,
    subtract_pending_delete_scope,
)
from ui.resource_browser_v2.browser.path_utils import (
    path_is_inside,
    resolved_path_key,
    unique_destination,
)
from ui.resource_browser_v2.browser.rename_worker import RenameOperationWorker
from ui.resource_browser_v2.browser.view_state import (
    OperationMutation,
    OperationViewPolicy,
    ResourceBrowserViewState,
    selection_after_mutation,
)


# 这个类块封装资源操作Ui桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceOperationUiBridge(QObject):
    cancelRequested = Signal()

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, browser, kind: str, thread: QThread, progress: QProgressDialog, worker: QObject | None = None) -> None:
        super().__init__(browser)
        self.browser = browser
        self.kind = str(kind or "")
        self.thread = thread
        self.progress = progress
        self.worker = worker

    # 这个函数块负责处理ready事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int)
    def on_ready(self, total: int) -> None:
        if self.kind == "file":
            self.browser._on_file_operation_ready(self.progress, total)
        elif self.kind == "delete":
            self.browser._on_delete_operation_ready(self.progress, total)
        elif self.kind == "rename":
            self.browser._on_rename_operation_ready(self.progress, total)

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def on_progress(self, done: int, total: int, text: str) -> None:
        if self.kind == "file":
            self.browser._on_file_operation_progress(self.progress, done, total, text)
        elif self.kind == "delete":
            self.browser._on_delete_operation_progress(self.progress, done, total, text)
        elif self.kind == "rename":
            self.browser._on_rename_operation_progress(self.progress, done, total, text)

    # 这个函数块负责处理cancelrequested事件或后台回调，把外部信号落到当前对象状态。
    @Slot()
    def on_cancel_requested(self) -> None:
        worker = self.worker
        if worker is None:
            return
        try:
            self.cancelRequested.emit()
        except (RuntimeError, ReferenceError):
            self.worker = None

    # 这个函数块负责处理detachworker，服务浏览器网格、侧栏或详情的当前运行路径。
    def detach_worker(self) -> None:
        self.worker = None

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_finished(self, result: object) -> None:
        if self.kind == "file":
            self.browser._finish_file_operation(result, self.thread, self.progress)
        elif self.kind == "delete":
            self.browser._finish_delete_operation(result, self.thread, self.progress)
        elif self.kind == "rename":
            self.browser._finish_rename_operation(result, self.thread, self.progress)


# 这个类块封装纯 Python 删除任务，后台线程不持有 Qt 对象，避免 QObject/QTimer 跨线程生命周期问题。
class _PlainDeleteOperationHandle:
    def __init__(
        self,
        *,
        paths: list[str | Path],
        recycle: bool,
        sync_config: ResourceOperationSyncConfig | None,
    ) -> None:
        self._paths = [Path(path) for path in paths]
        self._recycle = bool(recycle)
        self._sync_config = sync_config
        self._cancel_event = Event()
        self._events: Queue[tuple] = Queue()
        self._thread = Thread(target=self._run, name="ResourceBrowserDeleteOperation", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def isRunning(self) -> bool:
        return self._thread.is_alive()

    def cancel(self) -> None:
        self._cancel_event.set()

    def drain_events(self) -> list[tuple]:
        events: list[tuple] = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except Empty:
                break
        return events

    def _post(self, kind: str, *payload) -> None:
        self._events.put((str(kind or ""), *payload))

    def _run(self) -> None:
        result = {
            "completed": [],
            "skipped": [],
            "errors": [],
            "failed": [],
            "canceled": False,
            "mutation": OperationMutation(),
            "storage": ResourceOperationStorageResult(),
        }
        seen: set[str] = set()
        paths: list[Path] = []
        for path in self._paths:
            key = resolved_path_key(path)
            if not key or key in seen:
                continue
            seen.add(key)
            paths.append(path)

        total = max(1, len(paths))
        self._post("ready", total)
        done = 0
        for path in paths:
            if self._cancel_event.is_set():
                result["canceled"] = True
                break
            if not path.exists():
                result["skipped"].append(f"{path}: does not exist")
                done += 1
                self._post("progress", done, total, path.name)
                continue
            is_dir = path.is_dir()
            try:
                delete_path(path, recycle=self._recycle)
                result["completed"].append({"source": str(path), "is_dir": is_dir})
            except Exception as exc:
                result["errors"].append(f"{path.name}: {exc}")
                result["failed"].append({"source": str(path), "is_dir": is_dir})
            done += 1
            self._post("progress", done, total, path.name)
        if self._cancel_event.is_set():
            result["canceled"] = True
        completed = [item for item in result["completed"] if isinstance(item, dict)]
        deleted_paths = [str(item.get("source") or "") for item in completed if str(item.get("source") or "").strip()]
        deleted_folders = [
            str(item.get("source") or "")
            for item in completed
            if bool(item.get("is_dir")) and str(item.get("source") or "").strip()
        ]
        result["mutation"] = OperationMutation.from_deleted(deleted_paths, deleted_folders)
        if self._sync_config is not None and deleted_paths:
            self._post("progress", done, total, "同步索引")
            result["storage"] = sync_deleted_paths_storage(self._sync_config, deleted_paths, folders=deleted_folders)
            result["errors"].extend(result["storage"].errors)
        self._post("finished", result)


# 这个类块封装资源浏览器文件夹OpsMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserFolderOpsMixin:

    # 这个函数块负责处理根目录键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _root_key(self, folder: str | Path) -> str:
        return _path_key(Path(folder).resolve(strict=False)) if str(folder or "").strip() else ""

    # 这个函数块负责标准化索引根目录文本输入，统一路径、文本或缓存键的比较口径。
    def _normalize_index_root_text(self, folder: str | Path) -> str:
        text = str(folder or "").strip()
        if not text:
            return ""
        try:
            return str(Path(text).resolve(strict=False))
        except Exception:
            return text

    # 这个函数块负责同步索引根目录order状态，保持浏览器视图和索引缓存一致。
    def _sync_index_root_order(self) -> None:
        roots = [
            str(root or "").strip()
            for root in list(getattr(self, "_index_roots", []) or [])
            if str(root or "").strip()
        ]
        by_key = {self._root_key(root): root for root in roots if self._root_key(root)}
        ordered: list[str] = []
        seen: set[str] = set()
        for key in list(getattr(self, "_index_root_order", []) or []):
            key = str(key or "")
            root = by_key.get(key)
            if root and key not in seen:
                ordered.append(root)
                seen.add(key)
        for root in roots:
            key = self._root_key(root)
            if key and key not in seen:
                ordered.append(root)
                seen.add(key)
        self._index_roots = ordered
        self._index_root_order = [self._root_key(root) for root in ordered if self._root_key(root)]

    # 这个函数块负责处理索引queryroots，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_query_roots(self) -> list[str]:
        self._sync_index_root_order()
        roots: list[str] = []
        seen: set[str] = set()
        offline: set[str] = set()
        for raw in [*getattr(self, "_index_roots", []), self.folder]:
            text = str(raw or "").strip()
            if not text:
                continue
            key = self._root_key(text)
            if key and getattr(self, "_index_mode", False) and not Path(text).is_dir():
                offline.add(key)
                continue
            if key and key not in seen:
                seen.add(key)
                roots.append(text)
        self._index_offline_roots = offline
        return roots

    # 这个函数块负责处理添加索引根目录，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_index_root(self, folder: str | Path) -> None:
        text = self._normalize_index_root_text(folder)
        if not text:
            return
        key = self._root_key(text)
        roots = [
            str(root or "").strip()
            for root in getattr(self, "_index_roots", [])
            if str(root or "").strip()
        ]
        if key and all(self._root_key(root) != key for root in roots):
            roots.append(text)
        self._index_roots = roots
        self._sync_index_root_order()

    # 这个函数块负责处理replace索引根目录，服务浏览器网格、侧栏或详情的当前运行路径。
    def _replace_index_root(self, old_folder: str | Path, new_folder: str | Path) -> None:
        old_key = self._root_key(old_folder)
        new_text = self._normalize_index_root_text(new_folder)
        new_key = self._root_key(new_text)
        roots: list[str] = []
        replaced = False
        for root in list(getattr(self, "_index_roots", []) or []):
            if old_key and self._root_key(root) == old_key:
                roots.append(new_text)
                replaced = True
            else:
                roots.append(str(root))
        if self.folder and old_key and self._root_key(self.folder) == old_key:
            self.folder = new_text
            replaced = True
        if not replaced:
            roots.append(new_text)
        self._index_roots = []
        self._index_root_order = [new_key if key == old_key else key for key in list(getattr(self, "_index_root_order", []) or [])]
        for root in roots:
            self._add_index_root(root)

    # 这个函数块负责处理移除索引根目录来源视图，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_index_root_from_view(self, folder: str | Path) -> None:
        remove_key = self._root_key(folder)
        self._index_roots = [
            str(root)
            for root in list(getattr(self, "_index_roots", []) or [])
            if self._root_key(root) != remove_key
        ]
        self._index_root_order = [
            key for key in list(getattr(self, "_index_root_order", []) or [])
            if str(key or "") != remove_key
        ]
        if self.folder and self._root_key(self.folder) == remove_key:
            self.folder = self._index_roots[0] if self._index_roots else ""
        self._sync_index_root_order()

    # 这个函数块负责处理reorder索引根目录来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _reorder_index_root_from_tree(self, source_key: str, target_key: str, before: bool) -> None:
        source_key = str(source_key or "")
        target_key = str(target_key or "")
        if not source_key or not target_key or source_key == target_key:
            return
        self._sync_index_root_order()
        order = [key for key in list(getattr(self, "_index_root_order", []) or []) if str(key or "")]
        if source_key not in order or target_key not in order:
            return
        order = [key for key in order if key != source_key]
        try:
            target_index = order.index(target_key)
        except ValueError:
            return
        insert_at = target_index if before else target_index + 1
        order.insert(insert_at, source_key)
        self._index_root_order = order
        self._sync_index_root_order()
        current_filter = self._current_tree_filter_data()
        self._populate_categories()
        if isinstance(current_filter, tuple) and len(current_filter) == 2:
            self._set_current_filter((str(current_filter[0]), current_filter[1]))
        self._store_persistent_browser_snapshot()

    # 这个函数块负责判断文件夹树根目录键条件，给调用方提供布尔决策。
    def _is_folder_tree_root_key(self, folder_key: str) -> bool:
        key = str(folder_key or "")
        roots = self._folder_tree_roots() if hasattr(self, "_folder_tree_roots") else []
        return any(str(root_key or "") == key for root_key, _root_path in roots)

    # 这个函数块负责判断文件夹树根目录路径条件，给调用方提供布尔决策。
    def _is_folder_tree_root_path(self, folder: str | Path) -> bool:
        try:
            target_key = resolved_path_key(folder)
            if not target_key:
                return False
            for _root_key, root_path in self._folder_tree_roots():
                if resolved_path_key(root_path) == target_key:
                    return True
        except Exception:
            return False
        return False

    # 这个函数块负责处理文件夹数据源isprotected根目录，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_source_is_protected_root(self, folder: str | Path, folder_key: str = "") -> bool:
        key = str(folder_key or "")
        if key and self._is_folder_tree_root_key(key):
            return True
        return self._is_folder_tree_root_path(folder)

    # 这个函数块负责处理文件夹选择键用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_selection_key_for_path(self, folder: str | Path) -> str:
        try:
            target = Path(folder).resolve(strict=False)
            for root_key, root_path in self._folder_tree_roots():
                if target == root_path.resolve(strict=False):
                    return str(root_key or "")
            return _path_key(target)
        except Exception:
            return _path_key(folder)

    # 这个函数块负责处理文件夹树根目录键用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_tree_root_key_for_path(self, folder: str | Path) -> str:
        try:
            target = Path(folder).resolve(strict=False)
            best_key = ""
            best_len = -1
            for root_key, root_path in self._folder_tree_roots():
                root = root_path.resolve(strict=False)
                try:
                    if target == root or root in target.parents:
                        root_len = len(str(root))
                        if root_len > best_len:
                            best_key = str(root_key or "")
                            best_len = root_len
                except Exception:
                    continue
            return best_key
        except Exception:
            return ""

    # 这个函数块负责刷新after文件夹树操作视图或缓存，保持当前筛选和选择语义。
    def _refresh_after_folder_tree_operation(
        self,
        *,
        select_folder: str | Path | None = None,
        repair_missing: bool = True,
    ) -> None:
        self._suspend_folder_watcher()
        if self._index_mode:
            roots = self._index_query_roots()
            if not roots:
                self._index_mode = False
                self.entries = []
                self.filtered_entries = []
                self.cards = []
                self._index_total_count = 0
                self._index_loaded_count = 0
                self._category_counts = {}
                self._folder_paths_by_key = {}
                self._folder_counts_by_key = {}
                self._populate_categories()
                self._show_empty_detail()
                self._rebuild_grid()
                self._update_folder_watcher()
                return
            if select_folder is not None and repair_missing:
                self._repair_folder_index_from_disk(select_folder)
            if select_folder is not None:
                self._manual_folder_paths.add(str(Path(select_folder).resolve(strict=False)))
            self._load_index_sidebars()
            self._populate_categories()
            if select_folder is not None:
                target_key = self._folder_selection_key_for_path(select_folder)
                if self._set_current_filter(("folder", target_key)):
                    self._apply_filters()
                    self._update_folder_watcher()
                    return
            self._set_current_filter(("category", "all"))
            self._apply_filters()
            self._update_folder_watcher()
            return
        self._clear_report_index_cache()
        self._rebuild_fast_indexes()
        self._merge_manual_folder_paths()
        self._populate_categories()
        if select_folder is not None:
            target_key = self._folder_selection_key_for_path(select_folder)
            if self._set_current_filter(("folder", target_key)):
                self._apply_filters()
                self._update_folder_watcher()
                return
        self._apply_filters()
        self._update_folder_watcher()

    # 这个函数块负责处理当前树筛选数据，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_tree_filter_data(self) -> tuple[str, object]:
        try:
            current = self.category_tree.currentIndex()
            filter_data = current.data(_TREE_FILTER_ROLE) if current.isValid() else ("category", "all")
        except RuntimeError:
            filter_data = ("category", "all")
        if not isinstance(filter_data, tuple) or len(filter_data) != 2:
            filter_data = ("category", "all")
        return str(filter_data[0]), filter_data[1]

    # 这个函数块负责处理捕获操作视图状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _capture_operation_view_state(self) -> ResourceBrowserViewState:
        filter_data = self._current_tree_filter_data()
        try:
            scroll_value = int(self.scroll.verticalScrollBar().value())
        except RuntimeError:
            scroll_value = 0
        search_text = ""
        try:
            search_text = str(self.search_line.text() or "") if hasattr(self, "search_line") else ""
        except RuntimeError:
            search_text = ""
        return ResourceBrowserViewState(
            filter_data=filter_data,
            search_text=search_text,
            sort_key=str(getattr(self, "_sort_key", "name") or "name"),
            sort_descending=bool(getattr(self, "_sort_descending", False)),
            scroll_value=scroll_value,
            index_loaded_count=int(getattr(self, "_index_loaded_count", 0) or 0),
            selected_keys=tuple(str(key) for key in getattr(self, "selected_entry_keys", set()) if str(key or "")),
            current_key=_path_key(getattr(getattr(self, "selected_entry", None), "path", "")),
            selected_folder_key=str(getattr(self, "selected_folder_key", "") or ""),
        )

    # 这个函数块负责处理操作同步配置，服务浏览器网格、侧栏或详情的当前运行路径。
    def _operation_sync_config(self) -> ResourceOperationSyncConfig:
        roots: list[str] = []
        try:
            roots = [str(root) for root in self._index_query_roots() if str(root or "").strip()]
        except Exception:
            roots = []
        if not roots and str(getattr(self, "folder", "") or "").strip():
            roots = [str(getattr(self, "folder", "") or "")]
        return ResourceOperationSyncConfig(
            folder=str(getattr(self, "folder", "") or ""),
            cache_base=str(getattr(self, "_resource_cache_base", "") or ""),
            index_roots=tuple(roots),
        )

    # 这个函数块负责处理stable操作锚点用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _stable_operation_anchor_for_paths(self, paths: list[str | Path]) -> object:
        affected_keys, affected_folder_keys = affected_keys_for_paths(paths)
        fallback = self._capture_grid_scroll_anchor()
        if not affected_keys and not affected_folder_keys:
            return fallback
        row_height = int(getattr(self, "_grid_row_height", 0) or 0)
        if row_height <= 0:
            return fallback
        try:
            scroll_y = int(self.scroll.verticalScrollBar().value())
        except RuntimeError:
            scroll_y = int(getattr(fallback, "scroll_value", 0) or 0)
        start_row = max(0, scroll_y // row_height)
        offset = max(0, scroll_y - start_row * row_height)
        if getattr(self, "_index_mode", False) and not bool(getattr(self, "_duplicate_view_active", False)):
            columns = max(1, int(getattr(self, "_index_grid_columns", 1) or 1))
            total_rows = max(0, int(getattr(self, "_grid_rows", []) and len(self._grid_rows) or 0))
            for row_index in range(start_row, min(total_rows, start_row + 80)):
                keys = self._index_window_key_range(row_index * columns, columns)
                for key in keys:
                    if not key_is_affected(key, affected_keys, affected_folder_keys):
                        return type(fallback)(
                            key=key,
                            row_index=row_index,
                            offset_px=offset if row_index == start_row else 0,
                            scroll_value=scroll_y,
                        )
            return fallback

        rows = list(getattr(self, "_grid_rows", []) or [])
        for row_index in range(start_row, min(len(rows), start_row + 80)):
            row, _spacing = rows[row_index]
            for entry, _thumb_size in row:
                key = _path_key(entry.path)
                if key and not key_is_affected(key, affected_keys, affected_folder_keys):
                    return type(fallback)(
                        key=key,
                        row_index=row_index,
                        offset_px=offset if row_index == start_row else 0,
                        scroll_value=scroll_y,
                    )
        return fallback

    # 这个函数块负责处理捕获操作视图transaction，服务浏览器网格、侧栏或详情的当前运行路径。
    def _capture_operation_view_transaction(
        self,
        operation_type: str,
        paths: list[str | Path],
        *,
        view_policy: OperationViewPolicy | None = None,
        view_state: ResourceBrowserViewState | None = None,
    ) -> ResourceOperationViewTransaction:
        state = view_state if isinstance(view_state, ResourceBrowserViewState) else self._capture_operation_view_state()
        policy = view_policy if isinstance(view_policy, OperationViewPolicy) else OperationViewPolicy.preserve()
        affected_keys, affected_folder_keys = affected_keys_for_paths(paths)
        return ResourceOperationViewTransaction(
            operation_type=str(operation_type or ""),
            view_state=state,
            view_policy=policy,
            anchor=self._stable_operation_anchor_for_paths(paths),
            affected_keys=affected_keys,
            affected_folder_keys=affected_folder_keys,
        )

    # 这个函数块负责处理操作transaction来源context，服务浏览器网格、侧栏或详情的当前运行路径。
    def _operation_transaction_from_context(self, context: dict) -> ResourceOperationViewTransaction | None:
        transaction = context.get("view_transaction")
        return transaction if isinstance(transaction, ResourceOperationViewTransaction) else None

    # 这个函数块负责应用筛选preserving锚点结果，把后台数据转换为当前 UI 状态。
    def _apply_filters_preserving_anchor(self, anchor) -> None:
        if anchor is None:
            self._apply_filters()
            return
        self._filter_restore_anchor = anchor
        try:
            self._apply_filters()
        finally:
            if getattr(self, "_filter_restore_anchor", None) is anchor:
                self._filter_restore_anchor = None

    # 这个函数块负责处理pending删除scopevalue，服务浏览器网格、侧栏或详情的当前运行路径。
    def _pending_delete_scope_value(self) -> PendingDeleteScope:
        scope = getattr(self, "_pending_delete_scope", None)
        return scope if isinstance(scope, PendingDeleteScope) else PendingDeleteScope()

    # 这个函数块负责处理路径ispending删除，服务浏览器网格、侧栏或详情的当前运行路径。
    def _path_is_pending_delete(self, path: str | Path) -> bool:
        return path_is_pending_delete(path, self._pending_delete_scope_value())

    # 这个函数块负责设置pending删除scope状态，确保相关控件和缓存同步变化。
    def _set_pending_delete_scope(self, scope: PendingDeleteScope) -> None:
        self._pending_delete_scope = scope

    # 这个函数块负责处理beginoptimistic删除，服务浏览器网格、侧栏或详情的当前运行路径。
    def _begin_optimistic_delete(self, paths: list[str | Path], *, anchor=None) -> PendingDeleteScope:
        scope = pending_delete_scope_for_paths(paths)
        if scope.empty:
            return scope
        self._set_pending_delete_scope(merge_pending_delete_scope(self._pending_delete_scope_value(), scope))
        self._refresh_optimistic_delete_view(anchor=anchor)
        return scope

    # 这个函数块负责处理endoptimistic删除，服务浏览器网格、侧栏或详情的当前运行路径。
    def _end_optimistic_delete(self, paths: list[str | Path]) -> None:
        scope = pending_delete_scope_for_paths(paths)
        if scope.empty:
            return
        self._set_pending_delete_scope(subtract_pending_delete_scope(self._pending_delete_scope_value(), scope))

    # 这个函数块负责刷新optimistic删除视图视图或缓存，保持当前筛选和选择语义。
    def _refresh_optimistic_delete_view(self, *, anchor=None) -> None:
        pending = self._pending_delete_scope_value()
        if pending.empty:
            return
        self.selected_entry_keys = {
            key for key in getattr(self, "selected_entry_keys", set())
            if not path_is_pending_delete(key, pending)
        }
        self.selected_entry_order = [
            key for key in getattr(self, "selected_entry_order", [])
            if not path_is_pending_delete(key, pending)
        ]
        if self.selection_anchor_key and path_is_pending_delete(self.selection_anchor_key, pending):
            self.selection_anchor_key = next(iter(self.selected_entry_keys), "")
        if self.selected_entry is not None and self._path_is_pending_delete(getattr(self.selected_entry, "path", "")):
            self.selected_entry = None
        if self.selected_folder_path is not None and self._path_is_pending_delete(self.selected_folder_path):
            self.selected_folder_path = None
            self.selected_folder_key = None

        anchor = anchor or self._capture_grid_scroll_anchor()
        if getattr(self, "_index_mode", False):
            self._rebuild_grid_preserving_anchor(anchor)
            if not self.selected_entry_keys:
                self._show_empty_detail()
            return

        self.filtered_entries = [
            entry for entry in list(getattr(self, "filtered_entries", []) or [])
            if not self._path_is_pending_delete(getattr(entry, "path", ""))
        ]
        self._sync_selection_to_filtered()
        total = sum(
            1 for entry in list(getattr(self, "entries", []) or [])
            if not self._path_is_pending_delete(getattr(entry, "path", ""))
        )
        try:
            self.count_label.setText(f"显示 {len(self.filtered_entries)} / {total} 项")
        except RuntimeError:
            pass
        self._rebuild_grid_preserving_anchor(anchor)
        if self.selected_entry is None:
            self._show_empty_detail()

    # 这个函数块负责处理视图状态来源context，服务浏览器网格、侧栏或详情的当前运行路径。
    def _view_state_from_context(self, context: dict) -> ResourceBrowserViewState:
        state = context.get("view_state")
        if isinstance(state, ResourceBrowserViewState):
            return state
        filter_data = context.get("filter_data")
        if not isinstance(filter_data, tuple) or len(filter_data) != 2:
            filter_data = ("category", "all")
        return ResourceBrowserViewState(
            filter_data=(str(filter_data[0]), filter_data[1]),
            scroll_value=max(0, int(context.get("scroll_value") or 0)),
            index_loaded_count=max(0, int(context.get("index_loaded_count") or 0)),
            selected_keys=tuple(str(key) for key in list(context.get("selected_keys") or []) if str(key or "")),
            current_key=str(context.get("current_key") or ""),
        )

    # 这个函数块负责处理恢复视图after操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_view_after_operation(
        self,
        state: ResourceBrowserViewState,
        mutation: OperationMutation,
        policy: OperationViewPolicy,
        *,
        anchor=None,
    ) -> None:
        filter_data = state.filter_data
        restore_scroll_value = int(state.scroll_value) if policy.mode == "preserve" else 0
        restore_anchor = anchor if policy.mode == "preserve" else None
        if restore_anchor is None and policy.mode == "preserve":
            restore_anchor = self._capture_grid_scroll_anchor()
        if policy.mode == "category_all":
            filter_data = ("category", "all")
        elif policy.mode == "select_folder" and policy.folder:
            folder = Path(policy.folder)
            if folder.is_dir():
                if policy.repair_missing:
                    self._repair_folder_index_from_disk(folder)
                self._manual_folder_paths.add(str(folder.resolve(strict=False)))
            filter_data = ("folder", self._folder_selection_key_for_path(folder))

        self._suspend_folder_watcher()
        if getattr(self, "_index_mode", False):
            roots = self._index_query_roots()
            if not roots:
                self._index_mode = False
                self.entries = []
                self.filtered_entries = []
                self.cards = []
                self._index_total_count = 0
                self._index_loaded_count = 0
                self._category_counts = {}
                self._folder_paths_by_key = {}
                self._folder_counts_by_key = {}
                self._populate_categories()
                self._show_empty_detail()
                self._rebuild_grid()
                self._update_folder_watcher()
                return
            self._load_index_sidebars()
            self._populate_categories()
            if not self._set_current_filter((str(filter_data[0]), filter_data[1])):
                self._set_current_filter(("category", "all"))
            if self._load_index_entries(reset_selection=False):
                self.count_label.setText(f"\u663e\u793a {self._index_loaded_count} / {self._index_total_count} \u9879")
                if restore_anchor is not None:
                    self._rebuild_grid_preserving_anchor(restore_anchor)
                else:
                    self._rebuild_grid()
            else:
                self._apply_filters()
        else:
            self._clear_report_index_cache()
            self._rebuild_fast_indexes()
            self._merge_manual_folder_paths()
            self._populate_categories()
            if not self._set_current_filter((str(filter_data[0]), filter_data[1])):
                self._set_current_filter(("category", "all"))
            self._apply_filters_preserving_anchor(restore_anchor)

        selected_keys, current_key = selection_after_mutation(
            state,
            mutation,
            select_new_items=policy.select_new_items,
        )
        if getattr(self, "_index_mode", False):
            visible_keys = set(self._index_window_keys())
            selected_keys.intersection_update(visible_keys)
            current_entry = self._index_window_entry_by_key(current_key)
        else:
            visible_by_key = {_path_key(entry.path): entry for entry in self.filtered_entries}
            selected_keys.intersection_update(visible_by_key.keys())
            current_entry = visible_by_key.get(current_key)
        if current_entry is None and selected_keys:
            current_entry = self._entry_by_key(next(iter(selected_keys)))
        if selected_keys:
            self._set_selected_keys(selected_keys, current_entry=current_entry)
            self._show_current_selection_detail()
        elif str(filter_data[0]) == "folder" and not selected_keys:
            if getattr(self, "_index_mode", False):
                self._show_folder_detail(str(filter_data[1] or ""), [])
            else:
                self._show_folder_detail(str(filter_data[1] or ""), self.filtered_entries)
        else:
            self._set_selected_keys(set())
            self._show_empty_detail()

        self._update_folder_watcher()
        # When an anchor exists, _rebuild_grid_preserving_anchor (called above)
        # already restored synchronously + scheduled one deferred correction, so
        # we must NOT schedule another competing restore here. Only the
        # no-anchor fallback needs an explicit scroll restore.
        if restore_anchor is None:
            QTimer.singleShot(0, lambda value=restore_scroll_value: self._restore_grid_scroll_value(value))

    # 这个函数块负责刷新操作countsafterlight应用视图或缓存，保持当前筛选和选择语义。
    def _refresh_operation_counts_after_light_apply(self) -> None:
        try:
            if getattr(self, "_index_mode", False):
                total = max(0, int(getattr(self, "_index_total_count", 0) or 0))
                self.count_label.setText(f"显示 {total} / {total} 项")
                return
            visible = len(getattr(self, "filtered_entries", []) or [])
            total = len(getattr(self, "entries", []) or [])
            self.count_label.setText(f"显示 {visible} / {total} 项")
        except RuntimeError:
            pass

    # 这个函数块负责处理确认删除操作视图，服务浏览器网格、侧栏或详情的当前运行路径。
    def _confirm_delete_operation_view(
        self,
        transaction: ResourceOperationViewTransaction | None,
        deleted_paths: list[str],
        deleted_folders: list[str],
        *,
        has_failed: bool = False,
        removed_count_hint: int = 0,
    ) -> None:
        deleted_keys, deleted_folder_keys = affected_keys_for_paths(
            deleted_paths,
            folder_paths=deleted_folders,
        )
        window = getattr(self, "_resource_index_window", None)
        index_grid_needs_rebuild = False
        if getattr(self, "_index_mode", False) and window is not None:
            remove_keys = set(deleted_keys)
            if deleted_folder_keys:
                keys = self._index_window_keys()
                remove_keys.update(
                    key for key in keys
                    if key_is_affected(key, set(), deleted_folder_keys)
                )
            removed = 0
            remover = getattr(window, "remove_keys", None)
            if callable(remover):
                removed = int(remover(remove_keys, removed_count_hint=removed_count_hint) or 0)
            if removed <= 0:
                removed = max(len(remove_keys), max(0, int(removed_count_hint or 0)))
            self._index_total_count = max(0, int(getattr(self, "_index_total_count", 0) or 0) - removed)
            self._index_loaded_count = max(0, int(getattr(self, "_index_loaded_count", 0) or 0) - removed)
            if removed > 0:
                self._index_category_counts_dirty = True
                index_grid_needs_rebuild = True

        self._sync_selection_to_filtered()
        if self.selected_entry is None:
            if self.selected_entry_keys:
                self.selected_entry = self._entry_by_key(next(iter(self.selected_entry_keys), ""))
            if self.selected_entry is None:
                self._show_empty_detail()
            else:
                self._show_current_selection_detail()
        self._refresh_operation_counts_after_light_apply()
        anchor = getattr(transaction, "anchor", None) if transaction is not None else None
        if has_failed:
            if getattr(self, "_index_mode", False):
                if anchor is not None:
                    self._rebuild_grid_preserving_anchor(anchor)
                else:
                    self._rebuild_grid()
            else:
                self._apply_filters_preserving_anchor(anchor)
        elif getattr(self, "_index_mode", False) and index_grid_needs_rebuild:
            if anchor is not None:
                self._rebuild_grid_preserving_anchor(anchor)
            else:
                self._rebuild_grid()
        elif anchor is not None:
            self._schedule_grid_anchor_restore(anchor)

    # 这个函数块负责处理mergemanual文件夹路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _merge_manual_folder_paths(self) -> None:
        for raw in list(getattr(self, "_manual_folder_paths", set()) or set()):
            path = Path(raw)
            if not path.is_dir():
                self._manual_folder_paths.discard(raw)
                continue
            key = _path_key(path.resolve(strict=False))
            self._folder_paths_by_key.setdefault(key, path.resolve(strict=False))
            self._folder_counts_by_key.setdefault(key, 0)

    # 这个函数块负责处理show文件夹树context菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_folder_tree_context_menu(self, pos) -> None:
        index = self.category_tree.indexAt(pos)
        if not index.isValid():
            return
        filter_data = index.data(_TREE_FILTER_ROLE)
        if not isinstance(filter_data, tuple) or len(filter_data) != 2 or filter_data[0] != "folder":
            return
        folder_key = str(filter_data[1] or "")
        folder = self._folder_path_from_key(folder_key)
        if not folder:
            return
        is_root = self._is_folder_tree_root_key(folder_key)
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        open_action = menu.addAction("\u6253\u5f00\u6587\u4ef6\u5939")
        copy_path_action = menu.addAction("\u590d\u5236\u8def\u5f84")
        refresh_action = menu.addAction("\u5237\u65b0\u6b64\u6587\u4ef6\u5939")
        history_action = menu.addAction("\u6700\u8fd1\u64cd\u4f5c")
        favorite_key = resolved_path_key(folder)
        favorites = self._favorite_folder_paths()
        favorite_keys = {resolved_path_key(raw) for raw in favorites}
        is_favorite = favorite_key in favorite_keys or bool(self._folder_mark_for_path(folder).get("favorite"))
        favorite_action = menu.addAction("\u66f4\u6539\u6536\u85cf\u6587\u5b57\u989c\u8272..." if is_favorite else "\u6536\u85cf\u5e76\u9009\u62e9\u6587\u5b57\u989c\u8272...")
        unfavorite_action = menu.addAction("\u53d6\u6d88\u6536\u85cf") if is_favorite else None
        background_color_action = menu.addAction("\u8bbe\u7f6e\u80cc\u666f\u989c\u8272...")
        clear_folder_mark_action = menu.addAction("\u6e05\u9664\u6587\u4ef6\u5939\u989c\u8272")
        favorite_menu_actions: dict[object, Path] = {}
        favorite_menu = menu.addMenu("\u6536\u85cf\u5939")
        favorite_menu.setObjectName("ResourceBrowserTagContextMenu")
        for raw in favorites[:12]:
            path = Path(raw)
            action_item = favorite_menu.addAction(path.name or str(path))
            action_item.setToolTip(str(path))
            favorite_menu_actions[action_item] = path
        favorite_menu.setEnabled(bool(favorite_menu_actions))
        recent_menu_actions: dict[object, Path] = {}
        recent_menu = menu.addMenu("\u6700\u8fd1\u4f4d\u7f6e")
        recent_menu.setObjectName("ResourceBrowserTagContextMenu")
        for raw in list(getattr(self, "_resource_recent_folders", []) or [])[:12]:
            path = Path(raw)
            action_item = recent_menu.addAction(path.name or str(path))
            action_item.setToolTip(str(path))
            recent_menu_actions[action_item] = path
        recent_menu.setEnabled(bool(recent_menu_actions))
        menu.addSeparator()
        rename_action = menu.addAction("\u91cd\u547d\u540d")
        create_action = menu.addAction("\u521b\u5efa\u6587\u4ef6\u5939")
        create_sibling_action = menu.addAction("\u521b\u5efa\u540c\u7ea7\u6587\u4ef6\u5939")
        paste_action = menu.addAction("\u7c98\u8d34\u5230\u8fd9\u91cc")
        paste_action.setEnabled(bool(self._clipboard_paths_for_paste()[0]))
        rename_action.setEnabled(not is_root)
        create_sibling_action.setEnabled(bool(folder.parent) and not is_root)
        menu.addSeparator()
        copy_action = menu.addAction("\u590d\u5236")
        cut_action = menu.addAction("\u526a\u5207")
        delete_action = menu.addAction("\u5220\u9664")
        copy_action.setEnabled(not is_root)
        cut_action.setEnabled(not is_root)
        delete_action.setEnabled(not is_root)
        remove_action = None
        if is_root:
            menu.addSeparator()
            remove_action = menu.addAction("\u79fb\u51fa\u6d4f\u89c8\u5668")
        action = menu.exec(self.category_tree.viewport().mapToGlobal(pos))
        if action is None:
            return
        if action == open_action:
            self._open_folder_from_tree(folder)
        elif action == copy_path_action:
            self._copy_folder_path_to_clipboard(folder)
        elif action == refresh_action:
            self._refresh_after_folder_tree_operation(select_folder=folder, repair_missing=True)
        elif action == history_action:
            self._show_operation_history_dialog()
        elif action == favorite_action:
            self._choose_favorite_folder_text_color(folder)
        elif unfavorite_action is not None and action == unfavorite_action:
            self._set_folder_favorite(folder, False)
        elif action == background_color_action:
            self._choose_folder_background_color(folder)
        elif action == clear_folder_mark_action:
            self._clear_folder_mark_colors(folder)
        elif action in favorite_menu_actions:
            self._jump_to_folder_path(favorite_menu_actions[action])
        elif action in recent_menu_actions:
            self._jump_to_folder_path(recent_menu_actions[action])
        elif action == rename_action:
            self._rename_folder_from_tree(folder, folder_key)
        elif action == create_action:
            self._create_child_folder_from_tree(folder)
        elif action == create_sibling_action:
            self._create_child_folder_from_tree(folder.parent)
        elif action == paste_action:
            self._paste_clipboard_to_folder(folder)
        elif action == copy_action:
            self._copy_folder_to_clipboard(folder, cut=False)
        elif action == cut_action:
            self._copy_folder_to_clipboard(folder, cut=True)
        elif action == delete_action:
            self._delete_folder_from_tree(folder, folder_key)
        elif remove_action is not None and action == remove_action:
            self._remove_root_folder_from_browser(folder)

    # 这个函数块负责处理打开文件夹来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _open_folder_from_tree(self, folder: Path) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        self._remember_recent_folder(folder)
        if not _open_path_parent_in_explorer(folder):
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u65e0\u6cd5\u6253\u5f00\u6587\u4ef6\u5939\uff1a\n{folder}")

    # 这个函数块负责处理复制文件夹路径到clipboard，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_folder_path_to_clipboard(self, folder: Path) -> None:
        try:
            text = str(folder.resolve(strict=False))
        except Exception:
            text = str(folder)
        QApplication.clipboard().setText(text)
        self._show_folder_operation_status("\u5df2\u590d\u5236\u8def\u5f84")

    # 这个函数块负责处理show文件夹操作状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_folder_operation_status(self, text: str, visible_ms: int = 3000) -> None:
        status = getattr(self, "_set_browser_title_status", None)
        if callable(status):
            try:
                source = "browser_operation"
                owner = getattr(self, "owner_window", None)
                clear_status = getattr(owner, "clear_card_browser_title_status", None)
                if callable(clear_status):
                    clear_status(source=source)
                token = status(
                    str(text or ""),
                    "ready",
                    source=source,
                    priority=55,
                    role="foreground",
                    min_visible_ms=max(0, int(visible_ms)),
                )
                self._folder_operation_status_token = token
                if token and visible_ms > 0:
                    QTimer.singleShot(
                        max(0, int(visible_ms)),
                        lambda task_token=token: self._clear_folder_operation_status(task_token),
                    )
            except Exception:
                pass

    # 这个函数块负责清理文件夹操作状态状态，避免旧数据影响下一次渲染。
    def _clear_folder_operation_status(self, token: str) -> None:
        if str(getattr(self, "_folder_operation_status_token", "") or "") != str(token or ""):
            return
        owner = getattr(self, "owner_window", None)
        finish_status = getattr(owner, "finish_card_browser_title_task", None)
        if callable(finish_status):
            try:
                finish_status(token)
                self._folder_operation_status_token = ""
                return
            except Exception:
                pass
        clear_status = getattr(owner, "clear_card_browser_title_status", None)
        if callable(clear_status):
            try:
                clear_status(source="browser_operation")
            except Exception:
                pass
        self._folder_operation_status_token = ""

    # 这个函数块负责记住最近路径文件夹状态，供后续恢复和最近路径使用。
    def _remember_recent_folder(self, folder: str | Path) -> None:
        path = Path(folder)
        key = resolved_path_key(path)
        if not key:
            return
        recent = [
            raw for raw in list(getattr(self, "_resource_recent_folders", []) or [])
            if resolved_path_key(raw) != key
        ]
        recent.insert(0, str(path.resolve(strict=False)))
        self._resource_recent_folders = recent[:30]

    # 这个函数块负责处理文件夹mark键用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_mark_key_for_path(self, folder: str | Path) -> str:
        return resolved_path_key(folder)

    # 这个函数块负责处理文件夹mark用于路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_mark_for_path(self, folder: str | Path) -> dict[str, object]:
        key = self._folder_mark_key_for_path(folder)
        if not key:
            return {}
        marks = dict(getattr(self, "_resource_folder_marks", {}) or {})
        mark = marks.get(key)
        return dict(mark) if isinstance(mark, dict) else {}

    # 这个函数块负责处理favorite文件夹路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _favorite_folder_paths(self) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for key, mark in dict(getattr(self, "_resource_folder_marks", {}) or {}).items():
            if not isinstance(mark, dict) or not mark.get("favorite"):
                continue
            path = str(mark.get("path") or key or "").strip()
            favorite_key = resolved_path_key(path)
            if path and favorite_key not in seen:
                seen.add(favorite_key)
                out.append(path)
        for raw in list(getattr(self, "_resource_favorite_folders", []) or []):
            favorite_key = resolved_path_key(raw)
            if str(raw or "").strip() and favorite_key not in seen:
                seen.add(favorite_key)
                out.append(str(raw))
        return out[:50]

    # 这个函数块负责更新文件夹mark状态，避免调用方直接改多个控件。
    def _update_folder_mark(
        self,
        folder: str | Path,
        *,
        favorite: bool | None = None,
        text_color: str | None = None,
        bg_color: str | None = None,
        clear_text: bool = False,
        clear_bg: bool = False,
    ) -> None:
        path = Path(folder)
        key = self._folder_mark_key_for_path(path)
        if not key:
            return
        marks = dict(getattr(self, "_resource_folder_marks", {}) or {})
        mark = dict(marks.get(key) or {})
        try:
            mark["path"] = str(path.resolve(strict=False))
        except Exception:
            mark["path"] = str(path)
        if favorite is not None:
            mark["favorite"] = bool(favorite)
            if not favorite:
                mark.pop("text_color", None)
        if text_color is not None:
            color = QColor(str(text_color or ""))
            if color.isValid():
                mark["text_color"] = color.name()
                mark["favorite"] = True
        if bg_color is not None:
            color = QColor(str(bg_color or ""))
            if color.isValid():
                mark["bg_color"] = color.name()
        if clear_text:
            mark.pop("text_color", None)
        if clear_bg:
            mark.pop("bg_color", None)
        if not mark.get("favorite") and not mark.get("text_color") and not mark.get("bg_color"):
            marks.pop(key, None)
        else:
            marks[key] = mark
        self._resource_folder_marks = marks
        normalizer = getattr(self, "_normalized_folder_marks", None)
        if callable(normalizer):
            normalizer()
        saver = getattr(self, "_save_tag_metadata", None)
        if callable(saver):
            saver()
        self._populate_categories()

    # 这个函数块负责设置文件夹favorite状态，确保相关控件和缓存同步变化。
    def _set_folder_favorite(self, folder: str | Path, favorite: bool) -> None:
        self._update_folder_mark(folder, favorite=bool(favorite))
        self._show_folder_operation_status("\u5df2\u6536\u85cf\u6587\u4ef6\u5939" if favorite else "\u5df2\u53d6\u6d88\u6536\u85cf")

    # 这个函数块负责处理choosefavorite文件夹文本颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _choose_favorite_folder_text_color(self, folder: str | Path) -> None:
        mark = self._folder_mark_for_path(folder)
        current = QColor(str(mark.get("text_color") or "#f6c85f"))
        color = QColorDialog.getColor(current, self, "\u9009\u62e9\u6536\u85cf\u6587\u4ef6\u5939\u6587\u5b57\u989c\u8272")
        if not color.isValid():
            return
        self._update_folder_mark(folder, favorite=True, text_color=color.name())
        self._show_folder_operation_status("\u5df2\u6536\u85cf\u5e76\u8bbe\u7f6e\u6587\u5b57\u989c\u8272")

    # 这个函数块负责处理choose文件夹background颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _choose_folder_background_color(self, folder: str | Path) -> None:
        mark = self._folder_mark_for_path(folder)
        current = QColor(str(mark.get("bg_color") or "#314259"))
        color = QColorDialog.getColor(current, self, "\u9009\u62e9\u6587\u4ef6\u5939\u80cc\u666f\u989c\u8272")
        if not color.isValid():
            return
        self._update_folder_mark(folder, bg_color=color.name())
        self._show_folder_operation_status("\u5df2\u8bbe\u7f6e\u6587\u4ef6\u5939\u80cc\u666f\u989c\u8272")

    # 这个函数块负责处理choose文件夹background颜色来源键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _choose_folder_background_color_from_key(self, folder_key: str) -> None:
        folder = self._folder_path_from_key(str(folder_key or ""))
        if folder:
            self._choose_folder_background_color(folder)

    # 这个函数块负责清理文件夹markcolors状态，避免旧数据影响下一次渲染。
    def _clear_folder_mark_colors(self, folder: str | Path) -> None:
        self._update_folder_mark(folder, clear_text=True, clear_bg=True)
        self._show_folder_operation_status("\u5df2\u6e05\u9664\u6587\u4ef6\u5939\u989c\u8272")

    # 这个函数块负责处理togglefavorite文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_favorite_folder(self, folder: str | Path) -> None:
        favorite = bool(self._folder_mark_for_path(folder).get("favorite"))
        self._set_folder_favorite(folder, not favorite)

    # 这个函数块负责处理jump到文件夹路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _jump_to_folder_path(self, folder: str | Path) -> None:
        path = Path(folder)
        if not path.is_dir():
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{path}")
            return
        self._manual_folder_paths.add(str(path.resolve(strict=False)))
        self._remember_recent_folder(path)
        self._refresh_after_folder_tree_operation(select_folder=path, repair_missing=False)

    # 这个函数块负责处理操作isrunning，服务浏览器网格、侧栏或详情的当前运行路径。
    def _operation_is_running(self) -> bool:
        threads = [
            getattr(self, "_file_operation_thread", None),
            getattr(self, "_delete_operation_thread", None),
            getattr(self, "_rename_operation_thread", None),
        ]
        return any(thread is not None and thread.isRunning() for thread in threads)

    # 这个函数块负责处理disconnect操作进度cancel，服务浏览器网格、侧栏或详情的当前运行路径。
    def _disconnect_operation_progress_cancel(self, progress: QProgressDialog, bridge: QObject | None) -> None:
        if progress is None or bridge is None:
            return
        try:
            detach = getattr(bridge, "detach_worker", None)
        except (RuntimeError, ReferenceError):
            return
        if callable(detach):
            try:
                detach()
            except (RuntimeError, ReferenceError):
                return
        try:
            cancel = getattr(bridge, "on_cancel_requested", None)
        except (RuntimeError, ReferenceError):
            return
        if not callable(cancel):
            return
        try:
            progress.canceled.disconnect(cancel)
        except Exception:
            pass

    # 这个函数块负责关闭操作进度相关 UI 或后台资源，避免残留引用。
    def _close_operation_progress(self, progress: QProgressDialog) -> None:
        if progress is None:
            return
        try:
            progress.hide()
        except RuntimeError:
            return
        try:
            progress.close()
        except RuntimeError:
            pass
        try:
            progress.deleteLater()
        except RuntimeError:
            pass

    # 这个函数块负责安排nextqueued操作after线程延迟任务，合并短时间内的重复刷新。
    def _schedule_next_queued_operation_after_thread(self, thread: QThread | None) -> None:
        # 这个函数块负责启动next流程，准备线程、信号或临时状态。
        def start_next() -> None:
            QTimer.singleShot(0, self._start_next_queued_operation)

        try:
            if thread is not None and hasattr(thread, "finished") and thread.isRunning():
                thread.finished.connect(start_next, Qt.ConnectionType.QueuedConnection)
                return
        except Exception:
            pass
        start_next()

    # 这个函数块负责加入操作队列，延后处理以避免阻塞滚动和渲染。
    def _queue_operation(self, kind: str, payload: dict) -> None:
        queue = list(getattr(self, "_resource_operation_queue", []) or [])
        queue.append({"kind": str(kind or ""), "payload": dict(payload or {})})
        self._resource_operation_queue = queue
        self._show_folder_operation_status(f"\u5df2\u52a0\u5165\u64cd\u4f5c\u961f\u5217\uff08{len(queue)}\uff09")

    # 这个函数块负责启动nextqueued操作流程，准备线程、信号或临时状态。
    def _start_next_queued_operation(self) -> None:
        if self._operation_is_running():
            return
        queue = list(getattr(self, "_resource_operation_queue", []) or [])
        if not queue:
            return
        operation = queue.pop(0)
        self._resource_operation_queue = queue
        kind = str(operation.get("kind") or "")
        payload = dict(operation.get("payload") or {})
        if kind == "file":
            self._start_file_operation_to_folder(**payload, queue_if_busy=False)
        elif kind == "delete":
            self._start_delete_operation(**payload, queue_if_busy=False)
        elif kind == "rename":
            self._start_rename_operation(**payload, queue_if_busy=False)
        else:
            QTimer.singleShot(0, self._start_next_queued_operation)

    # 这个函数块负责处理continue队列afterskipped操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _continue_queue_after_skipped_operation(self, queue_if_busy: bool) -> None:
        if not queue_if_busy:
            QTimer.singleShot(0, self._start_next_queued_operation)

    # 这个函数块负责处理record操作history，服务浏览器网格、侧栏或详情的当前运行路径。
    def _record_operation_history(
        self,
        title: str,
        *,
        completed: list,
        skipped: list,
        errors: list,
        canceled: bool = False,
        undo_label: str = "",
        undo_operation: dict | None = None,
        retry_operation: dict | None = None,
    ) -> None:
        completed_count = len(completed or [])
        skipped_count = len(skipped or [])
        error_count = len(errors or [])
        parts = [f"\u5b8c\u6210 {completed_count}"]
        if skipped_count:
            parts.append(f"\u8df3\u8fc7 {skipped_count}")
        if error_count:
            parts.append(f"\u5931\u8d25 {error_count}")
        if canceled:
            parts.append("\u5df2\u53d6\u6d88")
        summary = f"{title}\uff1a" + "\uff0c".join(parts)
        details = [summary]
        for error in list(errors or [])[:8]:
            details.append(f"  - {error}")
        if error_count > 8:
            details.append(f"  - ... \u5171 {error_count} \u9879\u5931\u8d25")

        history = list(getattr(self, "_resource_operation_history", []) or [])
        history.append({
            "title": str(title or ""),
            "summary": summary,
            "details": "\n".join(details),
            "errors": [str(error) for error in list(errors or [])],
            "undo_label": str(undo_label or ""),
            "undo_operation": dict(undo_operation or {}),
            "retry_operation": dict(retry_operation or {}),
        })
        self._resource_operation_history = history[-30:]

        logger = getattr(getattr(self, "owner_window", None), "log", None)
        if not callable(logger):
            logger = getattr(self, "log", None)
        if callable(logger):
            try:
                logger("[\u8d44\u6e90\u6d4f\u89c8\u5668] " + "\n".join(details))
            except Exception:
                pass

    # 这个函数块负责处理show操作history对话框，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_operation_history_dialog(self) -> None:
        history = list(getattr(self, "_resource_operation_history", []) or [])
        if not history:
            QMessageBox.information(self, "\u6700\u8fd1\u64cd\u4f5c", "\u6682\u65e0\u6587\u4ef6\u64cd\u4f5c\u8bb0\u5f55\u3002")
            return
        text = "\n\n".join(str(item.get("details") or item.get("summary") or "") for item in history[-12:])
        QMessageBox.information(self, "\u6700\u8fd1\u64cd\u4f5c", text)

    # 这个函数块负责处理操作payload标签文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _operation_payload_label(self, kind: str, payload: dict) -> str:
        title = str(payload.get("title") or "").strip()
        if not title:
            title = {"file": "\u6587\u4ef6\u64cd\u4f5c", "delete": "\u5220\u9664", "rename": "\u91cd\u547d\u540d"}.get(kind, "\u6587\u4ef6\u64cd\u4f5c")
        if kind == "file":
            sources = list(payload.get("sources") or [])
            target = payload.get("target_folder")
            mode = "\u79fb\u52a8" if str(payload.get("mode") or "").lower() == "move" else "\u590d\u5236"
            return f"{title}（{mode} {len(sources)} 项）\n目标：{Path(target) if target else ''}"
        if kind == "delete":
            paths = list(payload.get("paths") or [])
            return f"{title}（{len(paths)} 项）"
        if kind == "rename":
            operations = list(payload.get("operations") or [])
            count = len(operations) if operations else (1 if payload.get("source") and payload.get("target") else 0)
            return f"{title}（{count} 项）"
        return title

    # 这个函数块负责处理当前操作labels，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_operation_labels(self) -> list[str]:
        labels: list[str] = []
        file_thread = getattr(self, "_file_operation_thread", None)
        if file_thread is not None and file_thread.isRunning():
            context = getattr(self, "_file_operation_context", {}) or {}
            labels.append(
                f"{context.get('title') or ('移动' if context.get('mode') == 'move' else '复制')}（{int(context.get('count') or 0)} 项）\n"
                f"目标：{context.get('target_folder') or ''}"
            )
        delete_thread = getattr(self, "_delete_operation_thread", None)
        if delete_thread is not None and delete_thread.isRunning():
            context = getattr(self, "_delete_operation_context", {}) or {}
            labels.append(f"{context.get('title') or '删除'}（{int(context.get('count') or 0)} 项）")
        rename_thread = getattr(self, "_rename_operation_thread", None)
        if rename_thread is not None and rename_thread.isRunning():
            context = getattr(self, "_rename_operation_context", {}) or {}
            labels.append(f"{context.get('title') or '重命名'}（{int(context.get('count') or 0)} 项）")
        return labels

    # 这个函数块负责处理queued操作labels，服务浏览器网格、侧栏或详情的当前运行路径。
    def _queued_operation_labels(self) -> list[str]:
        labels: list[str] = []
        for index, operation in enumerate(list(getattr(self, "_resource_operation_queue", []) or []), 1):
            if not isinstance(operation, dict):
                continue
            kind = str(operation.get("kind") or "")
            payload = dict(operation.get("payload") or {})
            labels.append(f"{index}. {self._operation_payload_label(kind, payload)}")
        return labels

    # 这个函数块负责处理history条目用于对话框，服务浏览器网格、侧栏或详情的当前运行路径。
    def _history_items_for_dialog(self) -> list[dict]:
        history = list(getattr(self, "_resource_operation_history", []) or [])
        return [
            dict(item)
            for item in history[-20:]
            if isinstance(item, dict)
        ]

    # 这个函数块负责处理history条目按对话框索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _history_item_by_dialog_index(self, index: int) -> dict:
        items = self._history_items_for_dialog()
        if index < 0 or index >= len(items):
            return {}
        return dict(items[index] or {})

    # 这个函数块负责处理cancel当前操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cancel_current_operation(self) -> None:
        for attr in ("_file_operation_worker", "_delete_operation_worker", "_rename_operation_worker"):
            worker = getattr(self, attr, None)
            cancel = getattr(worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                    self._show_folder_operation_status("\u6b63\u5728\u53d6\u6d88\u5f53\u524d\u64cd\u4f5c")
                    return
                except Exception:
                    pass

    # 这个函数块负责处理移除queued操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_queued_operation(self, index: int) -> None:
        queue = list(getattr(self, "_resource_operation_queue", []) or [])
        if index < 0 or index >= len(queue):
            return
        queue.pop(index)
        self._resource_operation_queue = queue
        self._show_folder_operation_status(f"\u5df2\u79fb\u9664\u7b49\u5f85\u9879\uff08\u5269\u4f59 {len(queue)}\uff09")

    # 这个函数块负责执行操作payload动作，集中处理选择来源和刷新收尾。
    def _run_operation_payload(self, payload: dict) -> None:
        kind = str(payload.get("kind") or "")
        data = dict(payload.get("payload") or {})
        if kind == "file":
            self._start_file_operation_to_folder(**data)
        elif kind == "delete":
            self._start_delete_operation(**data)
        elif kind == "rename":
            self._start_rename_operation(**data)
        elif kind == "open_recycle_bin":
            self._open_recycle_bin()

    # 这个函数块负责处理undohistory操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _undo_history_operation(self, index: int) -> None:
        item = self._history_item_by_dialog_index(index)
        undo = dict(item.get("undo_operation") or {})
        if not undo:
            QMessageBox.information(self, "\u65e0\u6cd5\u64a4\u9500", "\u8fd9\u6761\u8bb0\u5f55\u6ca1\u6709\u53ef\u64a4\u9500\u7684\u64cd\u4f5c\u3002")
            return
        self._run_operation_payload(undo)

    # 这个函数块负责处理retryhistory操作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _retry_history_operation(self, index: int) -> None:
        item = self._history_item_by_dialog_index(index)
        retry = dict(item.get("retry_operation") or {})
        if not retry:
            QMessageBox.information(self, "\u65e0\u6cd5\u91cd\u8bd5", "\u8fd9\u6761\u8bb0\u5f55\u6ca1\u6709\u53ef\u91cd\u8bd5\u7684\u5931\u8d25\u9879\u3002")
            return
        self._run_operation_payload(retry)

    # 这个函数块负责处理复制historyerrors，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_history_errors(self, index: int) -> None:
        item = self._history_item_by_dialog_index(index)
        errors = [str(error) for error in list(item.get("errors") or []) if str(error).strip()]
        if not errors:
            QMessageBox.information(self, "\u5931\u8d25\u8be6\u60c5", "\u8fd9\u6761\u8bb0\u5f55\u6ca1\u6709\u5931\u8d25\u8be6\u60c5\u3002")
            return
        QApplication.clipboard().setText("\n".join(errors))
        self._show_folder_operation_status("\u5df2\u590d\u5236\u5931\u8d25\u8be6\u60c5")

    # 这个函数块负责处理导出historyerrors，服务浏览器网格、侧栏或详情的当前运行路径。
    def _export_history_errors(self, index: int) -> None:
        item = self._history_item_by_dialog_index(index)
        errors = [str(error) for error in list(item.get("errors") or []) if str(error).strip()]
        if not errors:
            QMessageBox.information(self, "\u5931\u8d25\u8be6\u60c5", "\u8fd9\u6761\u8bb0\u5f55\u6ca1\u6709\u5931\u8d25\u8be6\u60c5\u3002")
            return
        path, _selected = QFileDialog.getSaveFileName(self, "\u5bfc\u51fa\u5931\u8d25\u8be6\u60c5", "resource_operation_errors.txt", "Text Files (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text("\n".join(errors), encoding="utf-8")
            self._show_folder_operation_status("\u5df2\u5bfc\u51fa\u5931\u8d25\u8be6\u60c5")
        except Exception as exc:
            QMessageBox.warning(self, "\u5bfc\u51fa\u5931\u8d25", f"\u65e0\u6cd5\u5199\u5165\u6587\u4ef6\uff1a\n{exc}")

    # 这个函数块负责处理打开recyclebin，服务浏览器网格、侧栏或详情的当前运行路径。
    def _open_recycle_bin(self) -> None:
        try:
            subprocess.Popen(["explorer.exe", "shell:RecycleBinFolder"])
        except Exception as exc:
            QMessageBox.warning(self, "\u6253\u5f00\u5931\u8d25", f"\u65e0\u6cd5\u6253\u5f00\u56de\u6536\u7ad9\uff1a\n{exc}")

    # 这个函数块负责创建child文件夹来源树对象，并把初始化细节留在当前模块内。
    def _create_child_folder_from_tree(self, folder: Path) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        name, ok = QInputDialog.getText(self, "\u521b\u5efa\u6587\u4ef6\u5939", "\u65b0\u6587\u4ef6\u5939\u540d\uff1a")
        if not ok:
            return
        name, error = _safe_detail_folder_name(name)
        if error:
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", error)
            return
        target = folder / name
        if target.exists():
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        try:
            target.mkdir(parents=False, exist_ok=False)
            self._manual_folder_paths.add(str(target.resolve(strict=False)))
            self._refresh_after_folder_tree_operation(select_folder=target, repair_missing=False)
        except Exception as exc:
            QMessageBox.warning(self, "\u521b\u5efa\u5931\u8d25", f"\u65e0\u6cd5\u521b\u5efa\u6587\u4ef6\u5939\uff1a\n{exc}")

    # 这个函数块负责处理复制文件夹到clipboard，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_folder_to_clipboard(self, folder: Path, *, cut: bool) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        if self._folder_source_is_protected_root(folder):
            QMessageBox.information(self, "\u65e0\u6cd5\u64cd\u4f5c", "\u6839\u6587\u4ef6\u5939\u53ea\u80fd\u4f5c\u4e3a\u76ee\u6807\uff0c\u4e0d\u80fd\u88ab\u590d\u5236\u6216\u79fb\u52a8\u3002")
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(folder))])
        mime.setText(str(folder))
        effect = 2 if cut else 1
        mime.setData(
            'application/x-qt-windows-mime;value="Preferred DropEffect"',
            QByteArray(int(effect).to_bytes(4, "little")),
        )
        QApplication.clipboard().setMimeData(mime)
        self._show_folder_operation_status("\u5df2\u526a\u5207\u6587\u4ef6\u5939" if cut else "\u5df2\u590d\u5236\u6587\u4ef6\u5939")

    # 这个函数块负责处理clipboard路径用于paste，服务浏览器网格、侧栏或详情的当前运行路径。
    def _clipboard_paths_for_paste(self) -> tuple[list[str], bool]:
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return [], False
        paths: list[str] = []
        seen: set[str] = set()
        if mime.hasUrls():
            for url in mime.urls():
                path = url.toLocalFile()
                if not path:
                    continue
                key = _path_key(path)
                if key and key not in seen:
                    seen.add(key)
                    paths.append(path)
        if not paths:
            for line in str(mime.text() or "").splitlines():
                path = line.strip().strip('"')
                if not path:
                    continue
                key = _path_key(path)
                if key and key not in seen:
                    seen.add(key)
                    paths.append(path)

        cut = False
        effect_format = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
        if mime.hasFormat(effect_format):
            try:
                effect = int.from_bytes(bytes(mime.data(effect_format))[:4], "little")
                cut = effect == 2
            except Exception:
                cut = False
        return paths, cut

    # 这个函数块负责处理移除文件夹watch路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_folder_watch_paths(self, folder: Path) -> None:
        watcher = getattr(self, "_folder_watcher", None)
        if watcher is None:
            return
        folder_key = resolved_path_key(folder)
        if not folder_key:
            return
        try:
            watched = [
                path
                for path in list(watcher.directories())
                if resolved_path_key(path) == folder_key
                or resolved_path_key(path).startswith(folder_key + "/")
            ]
            if watched:
                watcher.removePaths(watched)
                QApplication.processEvents()
        except Exception:
            pass

    # 这个函数块负责处理移动文件夹到文件夹来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _move_folder_to_folder_from_tree(self, source_key: str, target_key: str) -> None:
        if not str(source_key or ""):
            return
        source = self._folder_path_from_key(str(source_key or ""))
        target_folder = self._folder_path_from_key(str(target_key or ""))
        if not source.is_dir() or not target_folder.is_dir():
            QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", "\u6e90\u6587\u4ef6\u5939\u6216\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\u3002")
            return
        if self._folder_source_is_protected_root(source, source_key):
            QMessageBox.information(self, "\u65e0\u6cd5\u79fb\u52a8", "\u6839\u6587\u4ef6\u5939\u4e0d\u80fd\u88ab\u79fb\u52a8\u3002")
            return
        try:
            source_resolved = source.resolve(strict=False)
            target_folder_resolved = target_folder.resolve(strict=False)
            if source_resolved == target_folder_resolved or source_resolved.parent == target_folder_resolved:
                self._show_folder_operation_status("\u5df2\u5728\u76ee\u6807\u4f4d\u7f6e")
                return
            if path_is_inside(target_folder_resolved, source_resolved):
                QMessageBox.warning(self, "\u79fb\u52a8\u5931\u8d25", "\u4e0d\u80fd\u628a\u6587\u4ef6\u5939\u79fb\u5230\u81ea\u5df1\u6216\u5b50\u6587\u4ef6\u5939\u91cc\u3002")
                return
        except Exception:
            pass
        self._start_file_operation_to_folder(
            [source],
            target_folder,
            mode="move",
            title="\u79fb\u52a8\u6587\u4ef6\u5939",
        )

    # 这个函数块负责处理复制文件夹到文件夹来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_folder_to_folder_from_tree(self, source_key: str, target_key: str) -> None:
        if not str(source_key or ""):
            return
        source = self._folder_path_from_key(str(source_key or ""))
        target_folder = self._folder_path_from_key(str(target_key or ""))
        if not source.is_dir() or not target_folder.is_dir():
            QMessageBox.warning(self, "\u590d\u5236\u5931\u8d25", "\u6e90\u6587\u4ef6\u5939\u6216\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\u3002")
            return
        if self._folder_source_is_protected_root(source, source_key):
            QMessageBox.information(self, "\u65e0\u6cd5\u590d\u5236", "\u6839\u6587\u4ef6\u5939\u4e0d\u80fd\u88ab\u590d\u5236\u3002")
            return
        try:
            source_resolved = source.resolve(strict=False)
            target_folder_resolved = target_folder.resolve(strict=False)
            if source_resolved == target_folder_resolved or path_is_inside(target_folder_resolved, source_resolved):
                QMessageBox.warning(self, "\u590d\u5236\u5931\u8d25", "\u4e0d\u80fd\u628a\u6587\u4ef6\u5939\u590d\u5236\u5230\u81ea\u5df1\u6216\u5b50\u6587\u4ef6\u5939\u91cc\u3002")
                return
        except Exception:
            pass
        self._start_file_operation_to_folder(
            [source],
            target_folder,
            mode="copy",
            title="\u590d\u5236\u6587\u4ef6\u5939",
        )

    # 这个函数块负责处理pasteclipboard到文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _paste_clipboard_to_folder(self, target_folder: Path) -> None:
        if not target_folder.is_dir():
            QMessageBox.warning(self, "\u7c98\u8d34\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target_folder}")
            return
        paths, cut = self._clipboard_paths_for_paste()
        sources = [Path(path) for path in paths]
        sources = [path for path in sources if path.exists()]
        if not sources:
            QMessageBox.information(self, "\u7c98\u8d34", "\u526a\u8d34\u677f\u91cc\u6ca1\u6709\u53ef\u7c98\u8d34\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            return

        self._paste_sources_to_folder(sources, target_folder, cut=cut, clear_clipboard=cut)

    # 这个函数块负责处理pasteexternal路径到文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _paste_external_paths_to_folder(self, paths: list[str], folder_key: str, cut: bool = False) -> None:
        target_folder = self._folder_path_from_key(str(folder_key or ""))
        if not target_folder.is_dir():
            QMessageBox.warning(self, "\u62d6\u653e\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target_folder}")
            return
        sources = [Path(path) for path in list(paths or [])]
        sources = [path for path in sources if path.exists()]
        if not sources:
            QMessageBox.information(self, "\u62d6\u653e", "\u6ca1\u6709\u53ef\u5904\u7406\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            return
        self._paste_sources_to_folder(sources, target_folder, cut=bool(cut), clear_clipboard=False)

    # 这个函数块负责处理pastesources到文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _paste_sources_to_folder(
        self,
        sources: list[Path],
        target_folder: Path,
        *,
        cut: bool,
        clear_clipboard: bool = False,
    ) -> None:
        self._start_file_operation_to_folder(
            sources,
            target_folder,
            mode="move" if cut else "copy",
            title="\u79fb\u52a8\u9879\u76ee" if cut else "\u590d\u5236\u9879\u76ee",
            clear_clipboard_on_finish=clear_clipboard,
        )

    # 这个函数块负责处理文件操作conflictpolicy，服务浏览器网格、侧栏或详情的当前运行路径。
    def _file_operation_conflict_policy(self, sources: list[Path], target_folder: Path) -> tuple[str, dict[str, str]]:
        conflict_pairs = top_level_conflict_pairs(sources, target_folder)
        if not conflict_pairs:
            return CONFLICT_AUTO_RENAME, {}

        reserved: set[str] = set()
        preview_pairs: list[tuple[Path, Path, Path]] = []
        for source, target in conflict_pairs:
            preview_pairs.append((source, target, unique_destination(target_folder, source, reserved)))

        dialog = ConflictPolicyDialog(preview_pairs, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return "", {}
        policies = dialog.selected_policies()
        if any(policy == CONFLICT_OVERWRITE for policy in policies.values()):
            confirm = QMessageBox.question(
                self,
                "\u786e\u8ba4\u8986\u76d6",
                "\u8986\u76d6\u4f1a\u5148\u5220\u9664\u76ee\u6807\u4f4d\u7f6e\u7684\u540c\u540d\u9879\uff0c\u518d\u6267\u884c\u590d\u5236\u6216\u79fb\u52a8\u3002\u786e\u5b9a\u8981\u8986\u76d6\u5417\uff1f",
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return "", {}
        return CONFLICT_AUTO_RENAME, policies

    # 这个函数块负责启动文件操作到文件夹流程，准备线程、信号或临时状态。
    def _start_file_operation_to_folder(
        self,
        sources: list[str | Path],
        target_folder: str | Path,
        *,
        mode: str,
        title: str,
        clear_clipboard_on_finish: bool = False,
        queue_if_busy: bool = True,
        view_policy: OperationViewPolicy | None = None,
        view_state: ResourceBrowserViewState | None = None,
    ) -> None:
        if self._operation_is_running():
            if queue_if_busy:
                self._queue_operation("file", {
                    "sources": list(sources or []),
                    "target_folder": target_folder,
                    "mode": mode,
                    "title": title,
                    "clear_clipboard_on_finish": clear_clipboard_on_finish,
                    "view_policy": view_policy,
                    "view_state": view_state,
                })
            else:
                QTimer.singleShot(250, self._start_next_queued_operation)
            return
        target = Path(target_folder)
        if not target.is_dir():
            QMessageBox.warning(self, "\u64cd\u4f5c\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{target}")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return
        source_paths = [Path(path) for path in list(sources or []) if Path(path).exists()]
        protected_roots = [path for path in source_paths if path.is_dir() and self._folder_source_is_protected_root(path)]
        if protected_roots:
            protected_keys = {resolved_path_key(path) for path in protected_roots}
            source_paths = [path for path in source_paths if resolved_path_key(path) not in protected_keys]
            if not source_paths:
                QMessageBox.information(self, "\u65e0\u6cd5\u64cd\u4f5c", "\u6839\u6587\u4ef6\u5939\u53ea\u80fd\u4f5c\u4e3a\u76ee\u6807\uff0c\u4e0d\u80fd\u88ab\u79fb\u52a8\u6216\u590d\u5236\u3002")
                self._continue_queue_after_skipped_operation(queue_if_busy)
                return
            self._show_folder_operation_status("\u5df2\u8df3\u8fc7\u6839\u6587\u4ef6\u5939")
        if not source_paths:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u53ef\u5904\u7406\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return
        conflict_policy, conflict_policy_by_source = self._file_operation_conflict_policy(source_paths, target)
        if not conflict_policy:
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return

        self._suspend_folder_watcher(30.0)
        for source in source_paths:
            if source.is_dir():
                self._remove_folder_watch_paths(source)

        progress = QProgressDialog(f"{title}...", "\u53d6\u6d88", 0, 0, self)
        progress.setWindowTitle(title)
        # 原生 QProgressDialog 的延迟显示会启 QBasicTimer；连续短操作收尾时容易触发跨线程 stop 警告。
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress.setValue(0)
        configure_total_progress_dialog(progress)

        thread = QThread(self)
        worker = FileOperationWorker(
            sources=source_paths,
            target_folder=target,
            mode=mode,
            conflict_policy=conflict_policy,
            conflict_policy_by_source=conflict_policy_by_source,
            sync_config=self._operation_sync_config(),
        )
        worker.moveToThread(thread)
        self._file_operation_thread = thread
        self._file_operation_worker = worker
        self._file_operation_progress = progress
        bridge = _ResourceOperationUiBridge(self, "file", thread, progress, worker)
        self._file_operation_bridge = bridge
        self._file_operation_context = {
            "target_folder": target,
            "mode": "move" if str(mode).lower() == "move" else "copy",
            "clear_clipboard": bool(clear_clipboard_on_finish),
            "title": title,
            "count": len(source_paths),
            "sources": [str(path) for path in source_paths],
            "conflict_policy_by_source": dict(conflict_policy_by_source),
            "view_state": view_state if isinstance(view_state, ResourceBrowserViewState) else self._capture_operation_view_state(),
            "view_policy": view_policy if isinstance(view_policy, OperationViewPolicy) else OperationViewPolicy.preserve(),
        }
        transaction = self._capture_operation_view_transaction(
            "move" if str(mode).lower() == "move" else "copy",
            source_paths,
            view_policy=self._file_operation_context["view_policy"],
            view_state=self._file_operation_context["view_state"],
        )
        self._file_operation_context["view_transaction"] = transaction

        thread.started.connect(worker.run)
        bridge.cancelRequested.connect(worker.cancel, Qt.ConnectionType.QueuedConnection)
        progress.canceled.connect(bridge.on_cancel_requested, Qt.ConnectionType.QueuedConnection)
        worker.ready.connect(bridge.on_ready, Qt.ConnectionType.QueuedConnection)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.deleteLater, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater, Qt.ConnectionType.QueuedConnection)
        thread.start()
        progress.show()

    # 这个函数块负责处理文件操作ready事件或后台回调，把外部信号落到当前对象状态。
    def _on_file_operation_ready(self, progress: QProgressDialog, total: int) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(0)
        except RuntimeError:
            pass

    # 这个函数块负责处理文件操作进度事件或后台回调，把外部信号落到当前对象状态。
    def _on_file_operation_progress(self, progress: QProgressDialog, done: int, total: int, text: str) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(max(0, min(int(done or 0), progress.maximum())))
            progress.setLabelText(f"\u6b63\u5728\u5904\u7406\uff1a{text}")
        except RuntimeError:
            pass

    # 这个函数块负责收尾文件操作流程，释放临时状态并触发后续刷新。
    def _finish_file_operation(self, result: object, thread: QThread, progress: QProgressDialog) -> None:
        context = getattr(self, "_file_operation_context", {}) or {}
        target_folder = Path(context.get("target_folder") or "")
        mode = str(context.get("mode") or "copy")
        clear_clipboard = bool(context.get("clear_clipboard"))
        data = dict(result or {}) if isinstance(result, dict) else {}
        completed = list(data.get("completed") or [])
        skipped = list(data.get("skipped") or [])
        errors = list(data.get("errors") or [])
        failed = [item for item in list(data.get("failed") or []) if isinstance(item, dict)]
        canceled = bool(data.get("canceled"))
        title = "\u79fb\u52a8" if mode == "move" else "\u590d\u5236"
        self._enqueue_manifest_refresh_from_storage(data.get("storage"))

        operation_sync = ResourceBrowserOperationSync(self, sync_storage=False)
        for item in completed:
            if not isinstance(item, dict):
                continue
            source = Path(str(item.get("source") or ""))
            target = Path(str(item.get("target") or ""))
            is_dir = bool(item.get("is_dir"))
            if not str(source) or not str(target):
                continue
            operation_sync.sync_completed_file_operation(source, target, is_dir=is_dir, mode=mode)

        if completed:
            completed_items = [item for item in completed if isinstance(item, dict)]
            mutation = data.get("mutation")
            if not isinstance(mutation, OperationMutation):
                mutation = OperationMutation.from_completed_file_items(completed_items, mode=mode)
            state = self._view_state_from_context(context)
            policy = context.get("view_policy")
            if not isinstance(policy, OperationViewPolicy):
                policy = OperationViewPolicy.preserve()
            transaction = self._operation_transaction_from_context(context)
            self._restore_view_after_operation(
                state,
                mutation,
                policy,
                anchor=getattr(transaction, "anchor", None) if transaction is not None else None,
            )
            if clear_clipboard and mode == "move":
                QApplication.clipboard().clear()
        self._disconnect_operation_progress_cancel(progress, getattr(self, "_file_operation_bridge", None))
        self._close_operation_progress(progress)
        if canceled:
            self._show_folder_operation_status("\u5df2\u53d6\u6d88")
        elif completed:
            self._show_folder_operation_status("\u5df2\u79fb\u52a8" if mode == "move" else "\u5df2\u590d\u5236")
        elif not errors:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u9700\u8981\u79fb\u52a8\u6216\u590d\u5236\u7684\u9879\u76ee\u3002")
        completed_items = [item for item in completed if isinstance(item, dict)]
        undo_operation: dict = {}
        undo_label = ""
        if completed_items and mode == "copy":
            undo_operation = {
                "kind": "delete",
                "payload": {
                    "paths": [str(item.get("target") or "") for item in completed_items if str(item.get("target") or "").strip()],
                    "title": "\u64a4\u9500\u590d\u5236",
                    "select_folder": target_folder,
                },
            }
            undo_label = "\u5220\u9664\u526f\u672c"
        elif completed_items and mode == "move":
            undo_operation = {
                "kind": "rename",
                "payload": {
                    "title": "\u64a4\u9500\u79fb\u52a8",
                    "select_folder": Path(str(completed_items[0].get("source") or "")).parent,
                    "operations": [
                        {
                            "source": str(item.get("target") or ""),
                            "target": str(item.get("source") or ""),
                            "is_dir": bool(item.get("is_dir")),
                        }
                        for item in completed_items
                        if str(item.get("source") or "").strip() and str(item.get("target") or "").strip()
                    ],
                },
            }
            undo_label = "\u79fb\u56de\u539f\u4f4d"
        retry_operation = {}
        if failed:
            retry_operation = {
                "kind": "file",
                "payload": {
                    "sources": [str(item.get("source") or "") for item in failed if str(item.get("source") or "").strip()],
                    "target_folder": target_folder,
                    "mode": mode,
                    "title": f"\u91cd\u8bd5{title}",
                    "clear_clipboard_on_finish": False,
                },
            }
        self._record_operation_history(
            title,
            completed=completed,
            skipped=skipped,
            errors=errors,
            canceled=canceled,
            undo_label=undo_label,
            undo_operation=undo_operation,
            retry_operation=retry_operation,
        )
        if errors:
            QMessageBox.warning(self, "\u64cd\u4f5c\u90e8\u5206\u5931\u8d25", "\n".join(str(error) for error in errors[:10]))
        elif skipped and not completed:
            QMessageBox.information(self, "\u5df2\u8df3\u8fc7", "\n".join(str(item) for item in skipped[:10]))

        if getattr(self, "_file_operation_thread", None) is thread:
            self._file_operation_thread = None
            self._file_operation_worker = None
            self._file_operation_progress = None
            self._file_operation_bridge = None
            self._file_operation_context = {}
        self._schedule_next_queued_operation_after_thread(thread)

    # 这个函数块负责启动删除操作流程，准备线程、信号或临时状态。
    def _start_delete_operation(
        self,
        paths: list[str | Path],
        *,
        title: str,
        select_folder: str | Path | None = None,
        queue_if_busy: bool = True,
        view_policy: OperationViewPolicy | None = None,
        view_state: ResourceBrowserViewState | None = None,
    ) -> None:
        if view_state is None:
            view_state = self._capture_operation_view_state()
        source_paths = [
            Path(path)
            for path in list(paths or [])
            if Path(path).exists() and not self._path_is_pending_delete(path)
        ]
        if not source_paths:
            if not self._operation_is_running():
                QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u53ef\u5220\u9664\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
                self._continue_queue_after_skipped_operation(queue_if_busy)
            return
        if self._operation_is_running():
            if queue_if_busy:
                self._queue_operation("delete", {
                    "paths": list(source_paths or []),
                    "title": title,
                    "select_folder": select_folder,
                    "view_policy": view_policy,
                    "view_state": view_state,
                })
            else:
                QTimer.singleShot(250, self._start_next_queued_operation)
            return

        if view_policy is None:
            has_folder_source = any(path.is_dir() for path in source_paths)
            view_policy = OperationViewPolicy.select_folder(select_folder) if has_folder_source and select_folder else OperationViewPolicy.preserve()
        protected_roots = [path for path in source_paths if path.is_dir() and self._folder_source_is_protected_root(path)]
        if protected_roots:
            protected_keys = {resolved_path_key(path) for path in protected_roots}
            source_paths = [path for path in source_paths if resolved_path_key(path) not in protected_keys]
            if not source_paths:
                QMessageBox.information(self, "\u65e0\u6cd5\u5220\u9664", "\u6839\u6587\u4ef6\u5939\u4e0d\u80fd\u5728\u5361\u7247\u6d4f\u89c8\u5668\u91cc\u5220\u9664\u3002")
                self._continue_queue_after_skipped_operation(queue_if_busy)
                return
            self._show_folder_operation_status("\u5df2\u8df3\u8fc7\u6839\u6587\u4ef6\u5939")
        if not source_paths:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u53ef\u5220\u9664\u7684\u6587\u4ef6\u6216\u6587\u4ef6\u5939\u3002")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return

        self._suspend_folder_watcher(30.0)
        for source in source_paths:
            self._remove_folder_watch_paths(source)
        transaction = self._capture_operation_view_transaction(
            "delete",
            source_paths,
            view_policy=view_policy,
            view_state=view_state,
        )
        pending_scope = self._begin_optimistic_delete(source_paths, anchor=transaction.anchor)
        discard_thumbs = getattr(self, "_discard_thumbnail_work_for_deleted_paths", None)
        if callable(discard_thumbs):
            folder_paths = [path for path in source_paths if path.is_dir()]
            discard_thumbs([str(path) for path in source_paths], folder_paths=folder_paths)

        # 删除路径使用应用自绘进度框，避开原生 QProgressDialog 内部 QBasicTimer。
        progress = ThemedProgressDialog(f"{title}...", "\u53d6\u6d88", 0, 0, self)
        progress.setWindowTitle(title)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        configure_total_progress_dialog(progress)

        handle = _PlainDeleteOperationHandle(
            paths=source_paths,
            recycle=True,
            sync_config=self._operation_sync_config(),
        )
        self._delete_operation_thread = handle
        self._delete_operation_worker = handle
        self._delete_operation_progress = progress
        self._delete_operation_bridge = None
        self._delete_operation_context = {
            "select_folder": Path(select_folder) if select_folder else None,
            "title": title,
            "count": len(source_paths),
            "view_state": view_state,
            "view_policy": view_policy,
            "pending_delete_paths": [str(path) for path in source_paths],
            "pending_delete_scope": pending_scope,
            "view_transaction": transaction,
        }

        progress.canceled.connect(handle.cancel)
        timer = QTimer(self)
        timer.setInterval(30)
        timer.timeout.connect(self._poll_plain_delete_operation)
        self._delete_operation_poll_timer = timer
        handle.start()
        timer.start()
        progress.show()

    # 这个函数块负责轮询纯 Python 删除线程事件，所有 Qt UI 更新都留在主线程执行。
    def _poll_plain_delete_operation(self) -> None:
        handle = getattr(self, "_delete_operation_thread", None)
        progress = getattr(self, "_delete_operation_progress", None)
        timer = getattr(self, "_delete_operation_poll_timer", None)
        if handle is None or progress is None:
            if timer is not None:
                try:
                    timer.stop()
                    timer.deleteLater()
                except RuntimeError:
                    pass
                self._delete_operation_poll_timer = None
            return
        finished_result = None
        drain = getattr(handle, "drain_events", None)
        events = drain() if callable(drain) else []
        for event in events:
            kind = str(event[0] or "") if event else ""
            if kind == "ready" and len(event) >= 2:
                self._on_delete_operation_ready(progress, int(event[1] or 0))
            elif kind == "progress" and len(event) >= 4:
                self._on_delete_operation_progress(progress, int(event[1] or 0), int(event[2] or 0), str(event[3] or ""))
            elif kind == "finished" and len(event) >= 2:
                finished_result = event[1]
        if finished_result is None:
            running = False
            try:
                running = bool(handle.isRunning())
            except Exception:
                running = False
            if running:
                return
            return
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass
            self._delete_operation_poll_timer = None
        self._finish_delete_operation(finished_result, handle, progress)

    # 这个函数块负责处理删除操作ready事件或后台回调，把外部信号落到当前对象状态。
    def _on_delete_operation_ready(self, progress: QProgressDialog, total: int) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(0)
        except RuntimeError:
            pass

    # 这个函数块负责处理删除操作进度事件或后台回调，把外部信号落到当前对象状态。
    def _on_delete_operation_progress(self, progress: QProgressDialog, done: int, total: int, text: str) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(max(0, min(int(done or 0), progress.maximum())))
            progress.setLabelText(f"\u6b63\u5728\u5220\u9664\uff1a{text}")
        except RuntimeError:
            pass

    # 这个函数块负责处理enqueuemanifest刷新来源storage，服务浏览器网格、侧栏或详情的当前运行路径。
    def _enqueue_manifest_refresh_from_storage(self, storage: object) -> None:
        """Mark affected manifests dirty without starting another Qt worker.

        The operation worker already did the precise index mutations and returned
        the affected roots; continuous delete must not immediately launch a
        manifest refresh QThread after the file operation finishes.
        """
        roots = [str(root) for root in list(getattr(storage, "dirty_roots", ()) or ()) if str(root or "").strip()]
        if not roots:
            return
        marker = getattr(self, "_mark_resource_index_roots_dirty", None)
        if callable(marker):
            marker(roots, reason="operation")

    # 这个函数块负责收尾删除操作流程，释放临时状态并触发后续刷新。
    def _finish_delete_operation(self, result: object, thread: QThread, progress: QProgressDialog) -> None:
        self._disconnect_operation_progress_cancel(progress, getattr(self, "_delete_operation_bridge", None))
        self._close_operation_progress(progress)

        context = getattr(self, "_delete_operation_context", {}) or {}
        select_folder = context.get("select_folder")
        pending_delete_paths = [
            str(path) for path in list(context.get("pending_delete_paths") or [])
            if str(path or "").strip()
        ]
        if pending_delete_paths:
            self._end_optimistic_delete(pending_delete_paths)
        data = dict(result or {}) if isinstance(result, dict) else {}
        completed = [item for item in list(data.get("completed") or []) if isinstance(item, dict)]
        skipped = list(data.get("skipped") or [])
        errors = list(data.get("errors") or [])
        failed = [item for item in list(data.get("failed") or []) if isinstance(item, dict)]
        canceled = bool(data.get("canceled"))
        deleted_paths = [str(item.get("source") or "") for item in completed if str(item.get("source") or "").strip()]
        deleted_folders = [
            str(item.get("source") or "")
            for item in completed
            if bool(item.get("is_dir")) and str(item.get("source") or "").strip()
        ]
        storage = data.get("storage")
        removed_count_hint = max(0, int(getattr(storage, "changed_index", 0) or 0))
        self._enqueue_manifest_refresh_from_storage(storage)

        if deleted_paths:
            discard_thumbs = getattr(self, "_discard_thumbnail_work_for_deleted_paths", None)
            if callable(discard_thumbs):
                discard_thumbs(deleted_paths, folder_paths=deleted_folders)
            ResourceBrowserOperationSync(self, sync_storage=False).sync_deleted_paths(deleted_paths, folders=deleted_folders)
            duplicate_deleted = getattr(self, "_on_duplicate_deleted_paths", None)
            if callable(duplicate_deleted):
                duplicate_deleted(deleted_paths)
            transaction = self._operation_transaction_from_context(context)
            self._confirm_delete_operation_view(
                transaction,
                deleted_paths,
                deleted_folders,
                has_failed=bool(failed),
                removed_count_hint=removed_count_hint,
            )
        elif pending_delete_paths:
            transaction = self._operation_transaction_from_context(context)
            anchor = getattr(transaction, "anchor", None) if transaction is not None else self._capture_grid_scroll_anchor()
            if getattr(self, "_index_mode", False):
                if anchor is not None:
                    self._rebuild_grid_preserving_anchor(anchor)
                else:
                    self._rebuild_grid()
            else:
                self._apply_filters_preserving_anchor(anchor)
        if canceled:
            self._show_folder_operation_status("\u5220\u9664\u5df2\u53d6\u6d88")
        elif deleted_paths:
            self._show_folder_operation_status("\u5df2\u5220\u9664")
        elif not errors:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u9700\u8981\u5220\u9664\u7684\u9879\u76ee\u3002")
        retry_operation = {}
        if failed:
            retry_operation = {
                "kind": "delete",
                "payload": {
                    "paths": [str(item.get("source") or "") for item in failed if str(item.get("source") or "").strip()],
                    "title": "\u91cd\u8bd5\u5220\u9664",
                    "select_folder": select_folder,
                },
            }
        self._record_operation_history(
            "\u5220\u9664",
            completed=completed,
            skipped=skipped,
            errors=errors,
            canceled=canceled,
            undo_label="\u6253\u5f00\u56de\u6536\u7ad9" if completed else "",
            undo_operation={"kind": "open_recycle_bin"} if completed else {},
            retry_operation=retry_operation,
        )
        if errors:
            QMessageBox.warning(self, "\u5220\u9664\u90e8\u5206\u5931\u8d25", "\n".join(str(error) for error in errors[:10]))
        elif skipped and not deleted_paths:
            QMessageBox.information(self, "\u5df2\u8df3\u8fc7", "\n".join(str(item) for item in skipped[:10]))

        if getattr(self, "_delete_operation_thread", None) is thread:
            self._delete_operation_thread = None
            self._delete_operation_worker = None
            self._delete_operation_progress = None
            self._delete_operation_bridge = None
            self._delete_operation_context = {}
        self._schedule_next_queued_operation_after_thread(thread)

    # 这个函数块负责启动重命名操作流程，准备线程、信号或临时状态。
    def _start_rename_operation(
        self,
        source: str | Path | None = None,
        target: str | Path | None = None,
        *,
        title: str,
        is_dir: bool = False,
        select_folder: str | Path | None = None,
        operations: list[dict] | None = None,
        queue_if_busy: bool = True,
        view_policy: OperationViewPolicy | None = None,
        view_state: ResourceBrowserViewState | None = None,
    ) -> None:
        if view_state is None:
            view_state = self._capture_operation_view_state()
        if self._operation_is_running():
            if queue_if_busy:
                self._queue_operation("rename", {
                    "source": source,
                    "target": target,
                    "title": title,
                    "is_dir": is_dir,
                    "select_folder": select_folder,
                    "operations": list(operations or []),
                    "view_policy": view_policy,
                    "view_state": view_state,
                })
            else:
                QTimer.singleShot(250, self._start_next_queued_operation)
            return

        rename_operations = list(operations or [])
        if not rename_operations and source is not None and target is not None:
            rename_operations = [{"source": source, "target": target, "is_dir": is_dir}]
        if not rename_operations:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u9700\u8981\u91cd\u547d\u540d\u7684\u9879\u76ee\u3002")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return

        source_paths = [Path(item.get("source")) for item in rename_operations if isinstance(item, dict) and item.get("source") is not None]
        if any(path.is_dir() and self._folder_source_is_protected_root(path) for path in source_paths):
            QMessageBox.information(self, "\u65e0\u6cd5\u91cd\u547d\u540d", "\u6839\u6587\u4ef6\u5939\u4e0d\u80fd\u5728\u5361\u7247\u6d4f\u89c8\u5668\u91cc\u91cd\u547d\u540d\u3002")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return
        missing_sources = [path for path in source_paths if not path.exists()]
        if len(rename_operations) == 1 and missing_sources:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u6e90\u8def\u5f84\u4e0d\u5b58\u5728\uff1a\n{missing_sources[0]}")
            self._continue_queue_after_skipped_operation(queue_if_busy)
            return

        self._suspend_folder_watcher(8.0)
        for item in rename_operations:
            if isinstance(item, dict) and bool(item.get("is_dir")) and item.get("source") is not None:
                self._remove_folder_watch_paths(Path(item.get("source")))

        progress = QProgressDialog(f"{title}...", "\u53d6\u6d88", 0, 0, self)
        progress.setWindowTitle(title)
        # 原生 QProgressDialog 的延迟显示会启 QBasicTimer；连续短操作收尾时容易触发跨线程 stop 警告。
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        configure_total_progress_dialog(progress)

        thread = QThread(self)
        worker = RenameOperationWorker(operations=rename_operations, sync_config=self._operation_sync_config())
        worker.moveToThread(thread)
        self._rename_operation_thread = thread
        self._rename_operation_worker = worker
        self._rename_operation_progress = progress
        bridge = _ResourceOperationUiBridge(self, "rename", thread, progress, worker)
        self._rename_operation_bridge = bridge
        fallback_target = Path(rename_operations[0].get("target")) if isinstance(rename_operations[0], dict) and rename_operations[0].get("target") is not None else None
        default_rename_policy = OperationViewPolicy.preserve()
        if view_policy is None and any(path.is_dir() for path in source_paths) and (select_folder or fallback_target is not None):
            default_rename_policy = OperationViewPolicy.select_folder(
                Path(select_folder) if select_folder else fallback_target
            )
        self._rename_operation_context = {
            "select_folder": Path(select_folder) if select_folder else (fallback_target.parent if fallback_target else None),
            "title": title,
            "count": len(rename_operations),
            "view_state": view_state,
            "view_policy": view_policy if isinstance(view_policy, OperationViewPolicy) else default_rename_policy,
        }
        self._rename_operation_context["view_transaction"] = self._capture_operation_view_transaction(
            "rename",
            source_paths,
            view_policy=self._rename_operation_context["view_policy"],
            view_state=view_state,
        )

        thread.started.connect(worker.run)
        bridge.cancelRequested.connect(worker.cancel, Qt.ConnectionType.QueuedConnection)
        progress.canceled.connect(bridge.on_cancel_requested, Qt.ConnectionType.QueuedConnection)
        worker.ready.connect(bridge.on_ready, Qt.ConnectionType.QueuedConnection)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.deleteLater, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater, Qt.ConnectionType.QueuedConnection)
        thread.start()
        progress.show()

    # 这个函数块负责处理重命名操作ready事件或后台回调，把外部信号落到当前对象状态。
    def _on_rename_operation_ready(self, progress: QProgressDialog, total: int) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(0)
        except RuntimeError:
            pass

    # 这个函数块负责处理重命名操作进度事件或后台回调，把外部信号落到当前对象状态。
    def _on_rename_operation_progress(self, progress: QProgressDialog, done: int, total: int, text: str) -> None:
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(max(0, min(int(done or 0), progress.maximum())))
            progress.setLabelText(f"\u6b63\u5728\u91cd\u547d\u540d\uff1a{text}")
        except RuntimeError:
            pass

    # 这个函数块负责收尾重命名操作流程，释放临时状态并触发后续刷新。
    def _finish_rename_operation(self, result: object, thread: QThread, progress: QProgressDialog) -> None:
        context = getattr(self, "_rename_operation_context", {}) or {}
        select_folder = context.get("select_folder")
        title = str(context.get("title") or "\u91cd\u547d\u540d")
        data = dict(result or {}) if isinstance(result, dict) else {}
        completed = [item for item in list(data.get("completed") or []) if isinstance(item, dict)]
        skipped = list(data.get("skipped") or [])
        errors = list(data.get("errors") or [])
        failed = [item for item in list(data.get("failed") or []) if isinstance(item, dict)]
        canceled = bool(data.get("canceled"))
        self._enqueue_manifest_refresh_from_storage(data.get("storage"))

        operation_sync = ResourceBrowserOperationSync(self, sync_storage=False)
        for item in completed:
            source = Path(str(item.get("source") or ""))
            target = Path(str(item.get("target") or ""))
            if str(source) and str(target):
                operation_sync.sync_completed_file_operation(source, target, is_dir=bool(item.get("is_dir")), mode="move")

        if completed:
            mutation = data.get("mutation")
            if not isinstance(mutation, OperationMutation):
                mutation = OperationMutation.from_completed_rename_items(completed)
            state = self._view_state_from_context(context)
            policy = context.get("view_policy")
            if not isinstance(policy, OperationViewPolicy):
                policy = OperationViewPolicy.preserve()
            transaction = self._operation_transaction_from_context(context)
            self._restore_view_after_operation(
                state,
                mutation,
                policy,
                anchor=getattr(transaction, "anchor", None) if transaction is not None else None,
            )
            self._show_folder_operation_status("\u5df2\u91cd\u547d\u540d")
        elif canceled:
            self._show_folder_operation_status("\u91cd\u547d\u540d\u5df2\u53d6\u6d88")
        elif not errors:
            QMessageBox.information(self, "\u65e0\u53ef\u5904\u7406\u9879", "\u6ca1\u6709\u9700\u8981\u91cd\u547d\u540d\u7684\u9879\u76ee\u3002")
        self._disconnect_operation_progress_cancel(progress, getattr(self, "_rename_operation_bridge", None))
        self._close_operation_progress(progress)
        undo_operation = {}
        if completed:
            undo_operation = {
                "kind": "rename",
                "payload": {
                    "title": f"\u64a4\u9500{title}",
                    "select_folder": Path(str(completed[0].get("source") or "")).parent,
                    "operations": [
                        {
                            "source": str(item.get("target") or ""),
                            "target": str(item.get("source") or ""),
                            "is_dir": bool(item.get("is_dir")),
                        }
                        for item in completed
                        if str(item.get("source") or "").strip() and str(item.get("target") or "").strip()
                    ],
                },
            }
        retry_operation = {}
        if failed:
            retry_operation = {
                "kind": "rename",
                "payload": {
                    "title": f"\u91cd\u8bd5{title}",
                    "select_folder": select_folder,
                    "operations": [
                        {
                            "source": str(item.get("source") or ""),
                            "target": str(item.get("target") or ""),
                            "is_dir": bool(item.get("is_dir")),
                        }
                        for item in failed
                        if str(item.get("source") or "").strip() and str(item.get("target") or "").strip()
                    ],
                },
            }
        self._record_operation_history(
            title,
            completed=completed,
            skipped=skipped,
            errors=errors,
            canceled=canceled,
            undo_label="\u53cd\u5411\u91cd\u547d\u540d" if completed else "",
            undo_operation=undo_operation,
            retry_operation=retry_operation,
        )
        if errors:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", "\n".join(str(error) for error in errors[:10]))

        if getattr(self, "_rename_operation_thread", None) is thread:
            self._rename_operation_thread = None
            self._rename_operation_worker = None
            self._rename_operation_progress = None
            self._rename_operation_bridge = None
            self._rename_operation_context = {}
        self._schedule_next_queued_operation_after_thread(thread)

    # 这个函数块负责处理重命名文件夹来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_folder_from_tree(self, folder: Path, folder_key: str) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        if self._folder_source_is_protected_root(folder, folder_key):
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", "\u8fd9\u4e2a\u6839\u76ee\u5f55\u4e0d\u80fd\u5728\u6d4f\u89c8\u5668\u91cc\u91cd\u547d\u540d\u3002")
            return
        new_name, ok = QInputDialog.getText(self, "\u91cd\u547d\u540d\u6587\u4ef6\u5939", "\u65b0\u6587\u4ef6\u5939\u540d\uff1a", text=folder.name)
        if not ok:
            return
        new_name, error = _safe_detail_folder_name(new_name)
        if error:
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", error)
            return
        target = folder.with_name(new_name)
        if _path_key(target) != _path_key(folder) and target.exists():
            QMessageBox.warning(self, "\u91cd\u547d\u540d\u5931\u8d25", f"\u76ee\u6807\u6587\u4ef6\u5939\u5df2\u5b58\u5728\uff1a\n{target}")
            return
        self._start_rename_operation(
            folder,
            target,
            title="\u91cd\u547d\u540d\u6587\u4ef6\u5939",
            is_dir=True,
            select_folder=target,
        )

    # 这个函数块负责处理删除文件夹来源树，服务浏览器网格、侧栏或详情的当前运行路径。
    def _delete_folder_from_tree(self, folder: Path, folder_key: str) -> None:
        if not folder.exists():
            QMessageBox.warning(self, "\u5220\u9664\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{folder}")
            return
        if self._folder_source_is_protected_root(folder, folder_key):
            QMessageBox.information(self, "\u65e0\u6cd5\u5220\u9664", "\u6839\u6587\u4ef6\u5939\u4e0d\u80fd\u5728\u5361\u7247\u6d4f\u89c8\u5668\u91cc\u5220\u9664\u3002")
            return
        ret = QMessageBox.question(
            self,
            "\u5220\u9664\u6587\u4ef6\u5939",
            f"\u786e\u5b9a\u8981\u5220\u9664\u8fd9\u4e2a\u6587\u4ef6\u5939\u5417\uff1f\n\n{folder}\n\n\u4f1a\u4f18\u5148\u79fb\u5165\u56de\u6536\u7ad9\uff0c\u5e76\u4ece\u6d4f\u89c8\u5668\u7d22\u5f15\u4e2d\u79fb\u9664\u3002",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        self._start_delete_operation([folder], title="\u5220\u9664\u6587\u4ef6\u5939", select_folder=folder.parent)

    # 这个函数块负责处理移除根目录文件夹来源浏览器，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_root_folder_from_browser(self, folder: Path) -> None:
        ret = QMessageBox.question(
            self,
            "\u79fb\u51fa\u6d4f\u89c8\u5668",
            f"\u5c06\u8fd9\u4e2a\u6839\u6587\u4ef6\u5939\u79fb\u51fa\u5361\u7247\u6d4f\u89c8\u5668\uff1a\n\n{folder}\n\n\u6587\u4ef6\u4e0d\u4f1a\u88ab\u5220\u9664\u3002",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._index_cache_conn is not None:
                rb_cache.reset_resource_index(self._index_cache_conn, root=folder)
            self._remove_index_root_from_view(folder)
            self._refresh_after_folder_tree_operation()
        except Exception as exc:
            QMessageBox.warning(self, "\u79fb\u51fa\u5931\u8d25", f"\u65e0\u6cd5\u79fb\u51fa\u6587\u4ef6\u5939\uff1a\n{exc}")
