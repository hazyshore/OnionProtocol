# 卡片浏览器流式扫描：边扫描边把新条目推送到网格。
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个函数块负责处理扫描进度display文本，服务浏览器网格、侧栏或详情的当前运行路径。
def _scan_progress_display_text(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return "\u51c6\u5907\u4e2d..."
    try:
        path = Path(value)
        if path.name and ("\\" in value or "/" in value):
            return path.name
    except Exception:
        pass
    return value


# 这个函数块负责处理扫描进度barformat，服务浏览器网格、侧栏或详情的当前运行路径。
def _scan_progress_bar_format(text: str) -> str:
    return _scan_progress_display_text(text).replace("%", "%%")


# 这个类块封装资源浏览器扫描流式Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserScanStreamMixin:

    # 这个函数块负责处理logwatcherdebug，服务浏览器网格、侧栏或详情的当前运行路径。
    def _log_watcher_debug(self, message: str) -> None:
        logger = getattr(getattr(self, "owner_window", None), "log", None)
        if not callable(logger):
            logger = getattr(self, "log", None)
        if callable(logger):
            try:
                logger(f"[资源浏览器][Watcher] {message}")
            except Exception:
                pass

    # 这个函数块负责设置浏览器标题状态状态，确保相关控件和缓存同步变化。
    def _set_browser_title_status(
        self,
        text: str,
        state: str = "scan",
        *,
        source: str = "browser",
        priority: int = 50,
        role: str = "",
        min_visible_ms: int = 0,
    ) -> str:
        owner = getattr(self, "owner_window", None)
        if source != "empty":
            clear_status = getattr(owner, "clear_card_browser_title_status", None)
            if callable(clear_status):
                clear_status(source="empty")
        status = getattr(owner, "set_card_browser_title_status", None)
        if callable(status):
            return status(
                str(text or ""),
                str(state or "scan"),
                source=source,
                priority=priority,
                role=role,
                min_visible_ms=min_visible_ms,
            )
        return ""

    # 这个函数块负责清理浏览器标题状态状态，避免旧数据影响下一次渲染。
    def _clear_browser_title_status(self, source: str = "browser") -> None:
        owner = getattr(self, "owner_window", None)
        clear_status = getattr(owner, "clear_card_browser_title_status", None)
        if callable(clear_status):
            clear_status(source=source)
        sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
        if callable(sync):
            sync()

    # 这个函数块负责处理当前浏览器文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_browser_folder(self) -> Path | None:
        try:
            filter_kind, filter_value = self._current_filter_data()
        except Exception:
            filter_kind, filter_value = "category", "all"
        if filter_kind == "folder":
            folder = self._folder_path_from_key(str(filter_value or ""))
            return folder if folder and folder.is_dir() else None
        roots = self._index_query_roots()
        for root in roots:
            path = Path(root)
            if path.is_dir():
                return path
        folder = Path(self.folder) if self.folder else None
        if folder is not None and folder.is_dir():
            return folder
        if self.selected_entry is not None:
            path = Path(str(getattr(self.selected_entry, "path", "") or ""))
            if path.is_file():
                return path.parent
        return None

    # 这个函数块负责处理扫描根目录用于文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _scan_root_for_folder(self, folder: str | Path) -> Path | None:
        target = Path(folder).resolve(strict=False)
        candidates = [Path(root).resolve(strict=False) for root in self._index_query_roots()]
        if self.folder:
            candidates.append(Path(self.folder).resolve(strict=False))
        best: Path | None = None
        for root in candidates:
            if not root.is_dir():
                continue
            try:
                if target == root or root in target.parents:
                    if best is None or len(str(root)) > len(str(best)):
                        best = root
            except Exception:
                continue
        return best or (target if target.is_dir() else None)

    # 这个函数块负责构建disk文件夹树数据或控件，供后续渲染和操作复用。
    def _build_disk_folder_tree(self, root: str | Path) -> None:
        root_path = Path(root).resolve(strict=False)
        paths: dict[str, Path] = {"": root_path}
        counts: dict[str, int] = {"": 0}
        if not root_path.is_dir():
            self._folder_paths_by_key = paths
            self._folder_counts_by_key = counts
            return
        try:
            for folder in root_path.rglob("*"):
                if not folder.is_dir():
                    continue
                if any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in folder.parts):
                    continue
                key = _path_key(folder.resolve(strict=False))
                if key:
                    paths[key] = folder.resolve(strict=False)
                    counts.setdefault(key, 0)
        except Exception:
            pass
        self._folder_paths_by_key = paths
        self._folder_counts_by_key = counts

    # 这个函数块负责处理begin流式扫描视图，服务浏览器网格、侧栏或详情的当前运行路径。
    def _begin_stream_scan_view(self, scan_root: str | Path, *, select_folder: str | Path | None = None) -> None:
        root = Path(scan_root).resolve(strict=False)
        self._stream_scan_active = True
        self._stream_scan_root = str(root)
        self._stream_scan_seen_keys = set()
        self._stream_scan_select_folder = str(Path(select_folder).resolve(strict=False)) if select_folder else str(root)
        self._stream_scan_needs_first_selection = True
        self._stream_scan_view_dirty = False
        self.report = None
        self._index_mode = True
        self._resource_index_window = None
        self._index_current_query = {}
        self._index_total_count = 0
        self._index_loaded_count = 0
        self._add_index_root(root)
        self.entries = []
        self.filtered_entries = []
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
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
        self._build_disk_folder_tree(root)
        self._populate_categories()
        target_key = _path_key(self._stream_scan_select_folder)
        if target_key:
            self._set_current_filter(("folder", target_key))
        else:
            self._set_current_filter(("category", "all"))
        self._apply_filters()
        self._show_scan_progress(0, 1, "\u6b63\u5728\u626b\u63cf\u56fe\u7247...")

    # 这个函数块负责处理flush流式扫描ui，服务浏览器网格、侧栏或详情的当前运行路径。
    def _flush_stream_scan_ui(self) -> None:
        if not getattr(self, "_stream_scan_active", False):
            return
        self._stream_scan_view_dirty = False
        try:
            current_filter = self._current_filter_data()
        except Exception:
            current_filter = ("category", "all")
        self._populate_categories()
        self._set_current_filter(current_filter)
        self._apply_filters()
        if self._stream_scan_needs_first_selection and self.filtered_entries:
            self._stream_scan_needs_first_selection = False
            self._select_entry(self.filtered_entries[0])

    # 这个函数块负责刷新流式扫描侧栏passive视图或缓存，保持当前筛选和选择语义。
    def _refresh_stream_scan_sidebar_passive(self, current_filter: tuple[str, str] | None = None) -> None:
        self._stream_scan_view_dirty = False
        try:
            filter_data = current_filter or self._current_filter_data()
        except Exception:
            filter_data = ("category", "all")
        self._populate_categories()
        if isinstance(filter_data, tuple) and len(filter_data) == 2:
            self._set_current_filter((str(filter_data[0]), str(filter_data[1] or "")))

    # 这个函数块负责处理increment流式counts，服务浏览器网格、侧栏或详情的当前运行路径。
    def _increment_stream_counts(self, entry: ResourceBrowserEntry) -> None:
        self._category_counts["all"] = self._category_counts.get("all", 0) + 1
        if entry.game in {"kk", "kks"}:
            self._category_counts[entry.game] = self._category_counts.get(entry.game, 0) + 1
        if entry.file_type in {"character", "coordinate", "scene"}:
            self._category_counts[entry.file_type] = self._category_counts.get(entry.file_type, 0) + 1
        if entry.missing_count > 0:
            self._category_counts["missing"] = self._category_counts.get("missing", 0) + 1
        if entry.available_count > 0:
            self._category_counts["available"] = self._category_counts.get("available", 0) + 1
        if entry.not_found_count > 0:
            self._category_counts["not_found"] = self._category_counts.get("not_found", 0) + 1

        root = Path(self._stream_scan_root).resolve(strict=False) if self._stream_scan_root else None
        current = Path(entry.path).parent.resolve(strict=False)
        direct_counted = False
        while True:
            key = "" if root is not None and current == root else _path_key(current)
            if key or root is not None:
                self._folder_paths_by_key.setdefault(key, current)
                if not direct_counted:
                    self._folder_counts_by_key[key] = self._folder_counts_by_key.get(key, 0) + 1
                    direct_counted = True
                else:
                    self._folder_counts_by_key.setdefault(key, 0)
            if root is not None and current == root:
                break
            parent = current.parent
            if parent == current:
                break
            if root is not None:
                try:
                    if root not in current.parents and current != root:
                        break
                except Exception:
                    break
            current = parent

    # 这个函数块负责处理show扫描进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_scan_progress(self, current: int, total: int, text: str = "") -> None:
        if bool(getattr(self, "_managed_embed_removing", False)):
            return
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.scan_progress_bar.setMaximum(total)
            self.scan_progress_bar.setValue(current)
            display_text = _scan_progress_display_text(text)
            self.scan_progress_bar.setFormat(_scan_progress_bar_format(display_text))
            self.scan_progress_bar.setToolTip(display_text)
            self.scan_progress_label.setText(f"\u6b63\u5728\u52a0\u8f7d {current}/{total}")
            state = "cache" if "\u7f13\u5b58" in display_text else "scan"
            self._set_browser_title_status("\u52a0\u8f7d\u8d44\u6e90", state, source="browser", priority=60)
            self.scan_progress_frame.show()
        except RuntimeError:
            return

    # 这个函数块负责处理hide扫描进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _hide_scan_progress(self) -> None:
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            self.scan_progress_frame.hide()
            self._clear_browser_title_status(source="browser")
        except RuntimeError:
            return

    # 这个函数块负责处理show扫描进度error，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_scan_progress_error(self, text: str) -> None:
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            self.scan_progress_frame.show()
            self.scan_progress_bar.setRange(0, 1)
            self.scan_progress_bar.setValue(0)
            self.scan_progress_bar.setFormat("\u626b\u63cf\u5931\u8d25")
            self.scan_progress_label.setText(str(text or "").strip()[:220])
            self._set_browser_title_status("\u626b\u63cf\u5931\u8d25", "error", source="browser", priority=90)
        except RuntimeError:
            return

    # 这个函数块负责处理cancel流式扫描，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cancel_stream_scan(self) -> None:
        cancel_maintenance = getattr(self, "_cancel_maintenance_task", None)
        if callable(cancel_maintenance) and cancel_maintenance():
            return
        stale_worker = getattr(self, "_stale_index_repair_worker", None)
        if stale_worker is not None and hasattr(stale_worker, "request_cancel"):
            try:
                stale_worker.request_cancel()
                self._pending_cached_index_diff_requests = []
                self.scan_progress_bar.setFormat("\u6b63\u5728\u53d6\u6d88\u7d22\u5f15\u540c\u6b65...")
                self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88")
                return
            except RuntimeError:
                pass
        initial_worker = getattr(self, "_initial_load_worker", None)
        if initial_worker is not None and hasattr(initial_worker, "request_cancel"):
            try:
                initial_worker.request_cancel()
            except RuntimeError:
                pass
        worker = getattr(self, "_folder_add_worker", None)
        if worker is not None and hasattr(worker, "request_cancel"):
            try:
                worker.request_cancel()
            except RuntimeError:
                pass
        owner = getattr(self, "owner_window", None)
        owner_worker = getattr(owner, "koi_manage_worker", None)
        if owner_worker is not None and hasattr(owner_worker, "request_cancel"):
            try:
                owner_worker.request_cancel()
            except RuntimeError:
                pass
        try:
            self.scan_progress_bar.setFormat("\u6b63\u5728\u53d6\u6d88...")
            self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88")
        except RuntimeError:
            pass

    # 这个函数块负责刷新当前文件夹视图或缓存，保持当前筛选和选择语义。
    def _refresh_current_folder(self, _checked: bool = False, *, automatic: bool = False) -> None:
        current_folder = self._current_browser_folder()
        if current_folder is None or not current_folder.is_dir():
            if automatic:
                self._log_watcher_debug("自动刷新跳过：当前没有有效文件夹。")
            if not automatic:
                QMessageBox.information(self, "\u65e0\u6cd5\u5237\u65b0", "\u5f53\u524d\u6ca1\u6709\u53ef\u5237\u65b0\u7684\u6587\u4ef6\u5939\u3002")
            return
        if self._folder_add_thread is not None and self._folder_add_thread.isRunning():
            if automatic:
                self._log_watcher_debug(f"自动刷新延后：已有扫描线程运行，folder={current_folder}")
            self._folder_watch_timer.start(2200)
            if not automatic:
                QMessageBox.information(self, "\u6b63\u5728\u5237\u65b0", "\u5f53\u524d\u5df2\u6709\u6587\u4ef6\u5939\u6b63\u5728\u626b\u63cf\uff0c\u8bf7\u7a0d\u540e\u518d\u5237\u65b0\u3002")
            return
        if getattr(self, "_index_mode", False) and getattr(self, "_index_cache_conn", None) is not None:
            try:
                current_filter = self._current_filter_data()
            except Exception:
                current_filter = ("category", "all")
            root, _root_recursive = self._root_for_path(current_folder)
            schedule_diff = getattr(self, "_schedule_cached_folder_index_diff", None)
            if callable(schedule_diff):
                schedule_diff(
                    str(current_folder),
                    root=root,
                    recursive=False,
                    previous_filter=current_filter,
                    reason="manual-refresh" if not automatic else "auto-refresh",
                )
            if automatic:
                self._log_watcher_debug(
                    f"自动刷新已排队后台增量：folder={current_folder} root={root} filter={current_filter}"
                )
            if not automatic:
                self._set_browser_title_status("\u6b63\u5728\u540c\u6b65\u5f53\u524d\u6587\u4ef6\u5939", "cache", source="browser", priority=45, min_visible_ms=800)
            return
        scan_root = self._scan_root_for_folder(current_folder)
        if scan_root is None or not scan_root.is_dir():
            if automatic:
                self._log_watcher_debug(f"自动刷新无法扫描：scan_root 无效，current_folder={current_folder}")
            if not automatic:
                QMessageBox.warning(self, "\u5237\u65b0\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{current_folder}")
            return
        if automatic:
            self._log_watcher_debug(
                "自动刷新 fallback 到流式扫描："
                f"current_folder={current_folder} scan_root={scan_root} "
                f"index_mode={bool(getattr(self, '_index_mode', False))} "
                f"index_conn={getattr(self, '_index_cache_conn', None) is not None}"
            )
        self._folder_add_pending_select_folder = str(current_folder.resolve(strict=False))
        self._folder_add_refresh_mode = True
        self._folder_add_auto_refresh = bool(automatic)
        self._start_add_folder_scan(
            str(scan_root),
            title="\u5237\u65b0\u5f53\u524d\u6587\u4ef6\u5939",
            initial_label="\u51c6\u5907\u5237\u65b0\u5f53\u524d\u6587\u4ef6\u5939...",
        )

    # 这个函数块负责处理rebuild当前文件夹索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rebuild_current_folder_index(self, _checked: bool = False) -> None:
        current_folder = self._current_browser_folder()
        if current_folder is None or not current_folder.is_dir():
            QMessageBox.information(self, "\u65e0\u6cd5\u91cd\u5efa", "\u5f53\u524d\u6ca1\u6709\u53ef\u91cd\u5efa\u7d22\u5f15\u7684\u6587\u4ef6\u5939\u3002")
            return
        scan_root = self._scan_root_for_folder(current_folder)
        if scan_root is None or not scan_root.is_dir():
            QMessageBox.warning(self, "\u91cd\u5efa\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{current_folder}")
            return
        reply = QMessageBox.question(
            self,
            "\u91cd\u5efa\u7d22\u5f15",
            f"\u5c06\u91cd\u65b0\u626b\u63cf\u7d22\u5f15\uff1a\n{scan_root}\n\n\u5927\u578b\u5361\u5e93\u53ef\u80fd\u9700\u8981\u8f83\u957f\u65f6\u95f4\u3002\u7ee7\u7eed\u5417\uff1f",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._folder_add_pending_select_folder = str(current_folder.resolve(strict=False))
        self._folder_add_refresh_mode = True
        self._folder_add_auto_refresh = False
        self._start_add_folder_scan(
            str(scan_root),
            title="\u91cd\u5efa\u5f53\u524d\u7d22\u5f15",
            initial_label="\u51c6\u5907\u91cd\u5efa\u5f53\u524d\u7d22\u5f15...",
        )

    # 这个函数块负责处理watched文件夹candidates，服务浏览器网格、侧栏或详情的当前运行路径。
    def _watched_folder_candidates(self) -> list[str]:
        paths: list[Path] = []
        for root in self._index_query_roots():
            path = Path(root)
            if path.is_dir():
                paths.append(path)
        current = self._current_browser_folder()
        if current is not None and current.is_dir():
            paths.append(current)
        if getattr(self, "_index_mode", False):
            try:
                filter_kind, filter_value = self._current_filter_data()
            except Exception:
                filter_kind, filter_value = "", ""
            if filter_kind == "folder":
                current_key = str(filter_value or "")
                current_folder = self._folder_path_from_key(current_key)
                if current_folder.is_dir():
                    paths.append(current_folder)
                    for key, folder in list(self._folder_paths_by_key.items()):
                        in_current_tree = bool(key) and (
                            not current_key or key == current_key or key.startswith(current_key + "/")
                        )
                        if in_current_tree and Path(folder).is_dir():
                            paths.append(Path(folder))
                            if len(paths) >= 240:
                                break
        out: list[str] = []
        seen: set[str] = set()
        for path in paths:
            if any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts):
                continue
            try:
                text = str(path.resolve(strict=False))
            except Exception:
                text = str(path)
            key = _path_key(text)
            if key and key not in seen:
                seen.add(key)
                out.append(text)
        return out[:260]

    # 这个函数块负责更新文件夹watcher状态，避免调用方直接改多个控件。
    def _update_folder_watcher(self) -> None:
        watcher = getattr(self, "_folder_watcher", None)
        if watcher is None:
            return
        try:
            current = set(watcher.directories())
            wanted = set(self._watched_folder_candidates())
            remove = sorted(current - wanted)
            add = sorted(path for path in wanted - current if Path(path).is_dir())
            if remove:
                watcher.removePaths(remove)
            if add:
                watcher.addPaths(add)
        except RuntimeError:
            pass

    # 这个函数块负责处理watched文件夹changed事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def _on_watched_folder_changed(self, path: str) -> None:
        if time.monotonic() < float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0):
            self._log_watcher_debug(f"忽略事件：watcher 暂停中，path={path}")
            return
        text = str(path or "")
        self._folder_watch_dirty_paths.add(text)
        key = _path_key(text)
        if key and key not in getattr(self, "_folder_watch_pending_keys", set()):
            self._folder_watch_pending_paths.append(text)
            self._folder_watch_pending_keys.add(key)
        self._log_watcher_debug(
            f"收到目录变更：path={text} pending={len(getattr(self, '_folder_watch_pending_paths', []) or [])} "
            f"index_mode={bool(getattr(self, '_index_mode', False))} "
            f"index_conn={getattr(self, '_index_cache_conn', None) is not None}"
        )
        self._folder_watch_timer.start()

    # 这个函数块负责刷新当前文件夹来源watcher视图或缓存，保持当前筛选和选择语义。
    def _refresh_current_folder_from_watcher(self) -> None:
        if time.monotonic() < float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0):
            self._log_watcher_debug("刷新跳过：watcher 暂停仍未结束，清空 pending。")
            self._folder_watch_dirty_paths.clear()
            if hasattr(self, "_folder_watch_pending_paths"):
                self._folder_watch_pending_paths.clear()
            if hasattr(self, "_folder_watch_pending_keys"):
                self._folder_watch_pending_keys.clear()
            return
        pending = getattr(self, "_folder_watch_pending_paths", None)
        pending_keys = getattr(self, "_folder_watch_pending_keys", None)
        dirty_paths: list[Path] = []
        if pending is not None and pending_keys is not None:
            while pending and len(dirty_paths) < 24:
                raw = pending.popleft()
                pending_keys.discard(_path_key(raw))
                if str(raw or "").strip():
                    dirty_paths.append(Path(raw))
        else:
            dirty_paths = [
                Path(path)
                for path in list(getattr(self, "_folder_watch_dirty_paths", set()) or set())[:24]
                if str(path or "").strip()
            ]
        self._folder_watch_dirty_paths.clear()
        self._log_watcher_debug(
            f"开始处理变更：dirty={len(dirty_paths)} "
            f"paths={[str(path) for path in dirty_paths[:6]]} "
            f"pending_left={len(pending or []) if pending is not None else 0} "
            f"index_mode={bool(getattr(self, '_index_mode', False))} "
            f"index_conn={getattr(self, '_index_cache_conn', None) is not None}"
        )
        if getattr(self, "_index_mode", False) and dirty_paths:
            changed = 0
            existing_dirs = [folder for folder in dirty_paths if folder.is_dir()]
            missing_paths = [folder for folder in dirty_paths if not folder.is_dir()]
            for folder in missing_paths:
                if getattr(self, "_index_cache_conn", None) is not None:
                    try:
                        one_changed = int(rb_cache.delete_resource_index_folder(self._index_cache_conn, folder) or 0)
                        changed += one_changed
                        root, _recursive = self._root_for_path(folder)
                        if root:
                            self._mark_resource_index_roots_dirty({root}, reason="folder-delete-watch")
                        self._log_watcher_debug(f"增量删除目录索引：folder={folder} changed={one_changed}")
                    except Exception:
                        self._log_watcher_debug(f"增量删除目录索引异常：folder={folder}")
                        pass
            if existing_dirs:
                recursive_allowed = len(existing_dirs) <= 4
                target_folder = existing_dirs[0]
                if len(existing_dirs) > 1:
                    root_path = self._scan_root_for_folder(target_folder) or target_folder
                    target_folder = root_path
                    recursive_allowed = True
                root, _root_recursive = self._root_for_path(target_folder)
                schedule_diff = getattr(self, "_schedule_cached_folder_index_diff", None)
                if callable(schedule_diff):
                    schedule_diff(
                        str(target_folder),
                        root=root,
                        recursive=recursive_allowed,
                        previous_filter=None,
                        reason="watcher",
                    )
                self._log_watcher_debug(
                    f"增量 diff 已排队：folder={target_folder} root={root} recursive={recursive_allowed}"
                )
            if changed > 0 and not existing_dirs:
                refresh_view = getattr(self, "_refresh_index_view_after_diff", None)
                if callable(refresh_view):
                    refresh_view()
                self._log_watcher_debug(f"增量删除完成并刷新视图：changed={changed}")
            else:
                self._update_folder_watcher()
                self._log_watcher_debug("增量已交给后台 diff 或无变化，仅更新 watcher。")
            if pending:
                self._folder_watch_timer.start(250)
                self._log_watcher_debug(f"仍有 pending，继续排队：left={len(pending)}")
                return
            return
        if pending:
            self._folder_watch_timer.start(250)
            self._log_watcher_debug(
                f"未处理增量但仍有 pending，继续等待：left={len(pending)} "
                f"dirty={len(dirty_paths)} index_mode={bool(getattr(self, '_index_mode', False))}"
            )
            return
        self._log_watcher_debug(
            "没有可增量处理的 dirty_paths，转自动刷新："
            f"index_mode={bool(getattr(self, '_index_mode', False))} "
            f"index_conn={getattr(self, '_index_cache_conn', None) is not None}"
        )
        self._refresh_current_folder(automatic=True)

    # 这个函数块负责处理suspend文件夹watcher，服务浏览器网格、侧栏或详情的当前运行路径。
    def _suspend_folder_watcher(self, seconds: float = 2.5) -> None:
        self._folder_watch_suspended_until = max(
            float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0),
            time.monotonic() + float(seconds),
        )
        self._folder_watch_dirty_paths.clear()
        if hasattr(self, "_folder_watch_pending_paths"):
            self._folder_watch_pending_paths.clear()
        if hasattr(self, "_folder_watch_pending_keys"):
            self._folder_watch_pending_keys.clear()
        if hasattr(self, "_folder_watch_timer"):
            self._folder_watch_timer.stop()
