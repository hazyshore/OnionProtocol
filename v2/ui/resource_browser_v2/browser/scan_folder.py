# 卡片浏览器文件夹扫描：处理添加目录、预检结果和扫描进度回调。
from __future__ import annotations


from app.i18n import tr
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, Qt, Slot
from PySide6.QtWidgets import QMessageBox, QWidget

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.add_folder_preflight import AddFolderPreflightResult, AddFolderPreflightWorker
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.loading import _resource_browser_entry_from_item
from ui.resource_browser_v2.settings import resource_browser_scan_workers


# 这个类块封装资源浏览器添加文件夹预检UI桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserAddFolderPreflightUiBridge(QObject):
    """Deliver add-folder preflight worker signals on the browser GUI thread."""

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, page, thread: QThread, *, title: str, initial_label: str):
        super().__init__(page)
        self.page = page
        self.thread = thread
        self.title = str(title or tr("card_browser.start_add_folder_preflight.text_bb9468995e"))
        self.initial_label = str(initial_label or tr("card_browser.start_add_folder_preflight.text_c575be8c2e"))
        self.result = None
        self.error = ""

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str, str)
    def on_progress(self, _stage: str, text: str) -> None:
        page = self.page
        if page is None:
            return
        page._show_scan_progress(0, 1, str(text or self.initial_label))

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_finished(self, result: object) -> None:
        self.result = result
        try:
            self.thread.quit()
        except RuntimeError:
            pass

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def on_failed(self, error: str) -> None:
        self.error = str(error or "")
        try:
            self.thread.quit()
        except RuntimeError:
            pass

    # 这个函数块负责处理线程完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot()
    def on_thread_finished(self) -> None:
        page = self.page
        if page is not None:
            QTimer.singleShot(
                0,
                lambda current_page=page,
                current_result=self.result,
                current_error=self.error,
                current_title=self.title,
                current_label=self.initial_label: current_page._finish_add_folder_preflight_thread(
                    current_result,
                    current_error,
                    title=current_title,
                    initial_label=current_label,
                ),
            )
        self.deleteLater()


# 这个类块封装资源浏览器添加文件夹扫描UI桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserAddFolderScanUiBridge(QObject):
    """Deliver folder-scan worker signals on the browser GUI thread."""

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, page):
        super().__init__(page)
        self.page = page

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str) -> None:
        self.page._on_add_folder_progress(current, total, path)

    # 这个函数块负责处理条目已扫描事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object, int, int)
    def on_item_scanned(self, item, current: int, total: int) -> None:
        self.page._on_stream_scan_item(item, current, total)

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_finished(self, report) -> None:
        self.page._on_add_folder_report_finished(report)

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def on_failed(self, error: str) -> None:
        self.page._on_add_folder_failed(error)


# 这个类块封装资源浏览器扫描文件夹Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserScanFolderMixin:

    # 这个函数块负责启动添加文件夹预检流程，准备线程、信号或临时状态。
    def _start_add_folder_preflight(
        self,
        folder: str,
        *,
        recursive: bool,
        options: dict,
        title: str = tr("card_browser.start_add_folder_preflight.text_bb9468995e"),
        initial_label: str = tr("card_browser.start_add_folder_preflight.text_c575be8c2e"),
        detect_moved_folder: bool = True,
    ) -> None:
        thread = QThread(self)
        worker = AddFolderPreflightWorker(
            folder=folder,
            recursive=bool(recursive),
            options=dict(options or {}),
            detect_moved_folder=bool(detect_moved_folder),
            load_reusable_items=True,
        )
        worker.moveToThread(thread)
        bridge = _ResourceBrowserAddFolderPreflightUiBridge(
            self,
            thread,
            title=title,
            initial_label=initial_label,
        )
        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(bridge.on_thread_finished, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)

        self._folder_add_thread = thread
        self._folder_add_worker = worker
        self._folder_add_bridge = bridge
        self._folder_add_pending_folder = str(folder or "")
        self._folder_add_progress = None
        self._folder_add_last_progress_ui_at = 0.0
        self._show_scan_progress(0, 1, initial_label)
        thread.start()

    # 这个函数块负责收尾添加文件夹预检线程流程，释放临时状态并触发后续刷新。
    def _finish_add_folder_preflight_thread(
        self,
        result: object,
        error: str,
        *,
        title: str,
        initial_label: str,
    ) -> None:
        self._folder_add_thread = None
        self._folder_add_worker = None
        self._folder_add_bridge = None
        if str(error or ""):
            self._folder_add_pending_folder = ""
            self._folder_add_pending_select_folder = ""
            self._folder_add_refresh_mode = False
            self._folder_add_auto_refresh = False
            if str(error or "") == "cancelled":
                self._hide_scan_progress()
                return
            self._show_scan_progress_error(tr("card_browser.finish_add_folder_preflight_thread.text_4b03f96c1f", value1=title, value2=str(error or '').strip()[:180]))
            return
        if not isinstance(result, AddFolderPreflightResult):
            self._folder_add_pending_folder = ""
            self._folder_add_pending_select_folder = ""
            self._folder_add_refresh_mode = False
            self._folder_add_auto_refresh = False
            self._show_scan_progress_error(tr("card_browser.finish_add_folder_preflight_thread.text_8b343b8394", value1=title))
            return
        self._continue_add_folder_after_preflight(result, title=title, initial_label=initial_label)

    # 这个函数块负责处理continue添加文件夹after预检，服务浏览器网格、侧栏或详情的当前运行路径。
    def _continue_add_folder_after_preflight(
        self,
        result: AddFolderPreflightResult,
        *,
        title: str,
        initial_label: str,
    ) -> None:
        folder = str(result.folder or "")
        recursive = bool(result.recursive)
        candidate = result.moved_candidate
        migrated = False
        if candidate is not None:
            apply_candidate = getattr(self, "_apply_moved_folder_candidate", None)
            if callable(apply_candidate):
                try:
                    migrated = bool(apply_candidate(candidate, recursive=recursive, refresh_manifest=False))
                except Exception as exc:
                    log_cached = getattr(self, "_log_cached_index_debug", None)
                    if callable(log_cached):
                        log_cached(f"moved folder preflight migration failed: {exc}")
        if migrated:
            if self._activate_cached_folder_index(
                folder,
                recursive=recursive,
                stale_cache=True,
                stale_reason="moved-folder",
            ):
                self._hide_scan_progress()
                self._folder_add_pending_folder = ""
                self._folder_add_pending_select_folder = ""
                self._folder_add_refresh_mode = False
                self._folder_add_auto_refresh = False
                sync = getattr(getattr(self, "owner_window", None), "_sync_card_browser_title_toolbar", None)
                if callable(sync):
                    sync()
                return
        elif result.usable_cache and int(result.index_count or 0) > 0:
            if self._activate_cached_folder_index(
                folder,
                recursive=recursive,
                stale_cache=bool(result.stale_cache),
                stale_reason=str(result.stale_reason or "background-verify"),
                total=int(result.index_count or 0),
                cache_root=str(result.cache_root or folder),
            ):
                self._hide_scan_progress()
                self._folder_add_pending_folder = ""
                self._folder_add_pending_select_folder = ""
                self._folder_add_refresh_mode = False
                self._folder_add_auto_refresh = False
                sync = getattr(getattr(self, "owner_window", None), "_sync_card_browser_title_toolbar", None)
                if callable(sync):
                    sync()
                return

        self._start_add_folder_scan(
            folder,
            title=title,
            initial_label=initial_label,
            prepared_options=dict(result.options or {}),
            reusable_items=dict(result.reusable_items or {}),
        )

    # 这个函数块负责启动添加文件夹扫描流程，准备线程、信号或临时状态。
    def _start_add_folder_scan(
        self,
        folder: str,
        *,
        title: str = tr("card_browser.start_add_folder_preflight.text_bb9468995e"),
        initial_label: str = tr("card_browser.start_add_folder_preflight.text_c575be8c2e"),
        prepared_options: dict | None = None,
        reusable_items: dict | None = None,
    ) -> None:
        owner = getattr(self, "owner_window", None)
        if owner is None:
            self._folder_add_pending_select_folder = ""
            self._folder_add_refresh_mode = False
            self._folder_add_auto_refresh = False
            QMessageBox.warning(self, tr("card_browser.start_add_folder_scan.text_1503255801", value1=title), tr("card_browser.start_add_folder_scan.text_7e3985c287"))
            return
        try:
            from ui.resource_browser_v2.indexing.scan import (
                _BatchScanWorker,
                _load_manage_incremental_reusable_items,
                _manage_scan_cache_options,
                _remember_manage_recent_folder,
                _scan_dependency_signature,
                _streaming_scan_cache_keys,
            )
        except Exception as exc:
            self._folder_add_pending_select_folder = ""
            self._folder_add_refresh_mode = False
            self._folder_add_auto_refresh = False
            QMessageBox.warning(self, tr("card_browser.start_add_folder_scan.text_1503255801", value1=title), tr("card_browser.start_add_folder_scan.text_7c5383384f", value1=exc))
            return

        if prepared_options is None:
            try:
                _remember_manage_recent_folder(owner, folder)
                options = _manage_scan_cache_options(owner, folder, False)
                options["streaming_index"] = True
                options_key, signature = _streaming_scan_cache_keys(options)
                options["options_key"] = options_key
                options["signature"] = signature
                options["dependency_signature"] = _scan_dependency_signature(options)
                reusable_items = _load_manage_incremental_reusable_items(options)
            except Exception as exc:
                self._folder_add_pending_select_folder = ""
                self._folder_add_refresh_mode = False
                self._folder_add_auto_refresh = False
                QMessageBox.warning(self, tr("card_browser.start_add_folder_scan.text_1503255801", value1=title), tr("card_browser.perform_scan_folder_from_sidebar.text_6a761040e2", value1=exc))
                return
        else:
            options = dict(prepared_options or {})
            reusable_items = dict(reusable_items or {})

        thread = QThread(self)
        recursive_check = getattr(owner, "koi_manage_recursive_check", None)
        if "recursive" in options:
            recursive = bool(options.get("recursive"))
        else:
            recursive = bool(recursive_check.isChecked()) if recursive_check is not None else True
        select_folder = str(getattr(self, "_folder_add_pending_select_folder", "") or folder)
        watcher_log = getattr(self, "_log_watcher_debug", None)
        if callable(watcher_log):
            watcher_log(
                tr("card_browser.start_add_folder_scan.text_3c97079387", value1=title, value2=folder, value3=select_folder, value4=bool(getattr(self, '_folder_add_refresh_mode', False)), value5=bool(getattr(self, '_folder_add_auto_refresh', False)), value6=recursive, value7=bool(getattr(self, '_index_mode', False)), value8=getattr(self, '_index_cache_conn', None) is not None)
            )
        self._begin_stream_scan_view(folder, select_folder=select_folder)
        self._show_scan_progress(0, 1, initial_label)
        worker = _BatchScanWorker(
            folder=folder,
            recursive=recursive,
            game=str(options.get("game", "kk") or "kk"),
            mods=str(options.get("mods", "") or ""),
            repo=str(options.get("repo", "") or ""),
            check_dependencies=False,
            mods_by_game=dict(options.get("mods_by_game", {}) or {}),
            reusable_items=reusable_items,
            filter_ordinary_png=bool(options.get("filter_ordinary_png", True)),
            card_type_filter=str(options.get("card_type_filter", "all") or "all"),
            scan_workers=resource_browser_scan_workers(owner),
        )
        worker.moveToThread(thread)
        bridge = _ResourceBrowserAddFolderScanUiBridge(self)

        # 这个函数块负责请求cancel扫描动作，把 UI 入口转换为宿主或后台调用。
        def request_cancel_scan() -> None:
            try:
                worker.request_cancel()
            except RuntimeError:
                pass
            self.scan_progress_bar.setFormat(tr("card_browser.request_cancel_scan.text_42a35ee83f"))
            self.scan_progress_label.setText(tr("card_browser.cancel_stream_scan.text_767b8412e9"))

        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.itemScanned.connect(bridge.on_item_scanned, Qt.ConnectionType.QueuedConnection)
        self._folder_add_pending_folder = folder
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.deleteLater)
        thread.finished.connect(thread.deleteLater)

        self._folder_add_thread = thread
        self._folder_add_worker = worker
        self._folder_add_bridge = bridge
        self._folder_add_progress = None
        self._folder_add_last_progress_ui_at = 0.0
        thread.start()

    # 这个函数块负责处理添加文件夹进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def _on_add_folder_progress(self, current: int, total: int, path: str) -> None:
        total = max(int(total), 1)
        current = min(max(int(current), 0), total)
        now = time.monotonic()
        last = float(getattr(self, "_folder_add_last_progress_ui_at", 0.0) or 0.0)
        if current not in {0, total} and now - last < 0.08:
            return
        self._folder_add_last_progress_ui_at = now
        name = Path(path).name if path and Path(str(path)).suffix else str(path or tr("card_browser.on_stream_scan_item.text_f94247818e"))
        self._show_scan_progress(current, total, name)
        progress = self._folder_add_progress
        if progress is not None:
            action = tr("card_browser.on_add_folder_progress.text_2c0e166952") if getattr(self, "_folder_add_refresh_mode", False) else tr("card_browser.on_add_folder_progress.text_bde26258cd")
            progress.setMaximum(total)
            progress.setValue(current)
            progress.setLabelText(f"{action}\uff1a{current}/{total}\n{name}")

    # 这个函数块负责处理流式扫描条目事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object, int, int)
    def _on_stream_scan_item(self, item, current: int, total: int) -> None:
        if not getattr(self, "_stream_scan_active", False):
            return
        entry = _resource_browser_entry_from_item(item, self._resource_cache_conn)
        if entry is None:
            return
        key = _path_key(entry.path)
        if not key or key in self._stream_scan_seen_keys:
            return
        self._stream_scan_seen_keys.add(key)
        self.entries.append(entry)
        self._increment_stream_counts(entry)
        self._stream_scan_view_dirty = True
        if hasattr(self, "_stream_ui_update_timer") and not self._stream_ui_update_timer.isActive():
            self._stream_ui_update_timer.start()
        self._on_add_folder_progress(current, total, Path(str(getattr(item, "path", "") or "")).name or tr("card_browser.on_stream_scan_item.text_f94247818e"))

    # 这个函数块负责收尾添加文件夹线程流程，释放临时状态并触发后续刷新。
    def _finish_add_folder_thread(self) -> None:
        thread = self._folder_add_thread
        self._folder_add_pending_folder = ""
        self._folder_add_pending_select_folder = ""
        self._folder_add_refresh_mode = False
        self._folder_add_auto_refresh = False
        self._stream_scan_root = ""
        self._stream_scan_select_folder = ""

        # 这个函数块负责清理refs状态，避免旧数据影响下一次渲染。
        def clear_refs() -> None:
            try:
                if getattr(self, "_folder_add_thread", None) is thread:
                    self._folder_add_thread = None
                self._folder_add_worker = None
                self._folder_add_bridge = None
            except RuntimeError:
                pass

        if thread is not None:
            try:
                if thread.isRunning():
                    thread.finished.connect(clear_refs)
                    thread.quit()
                else:
                    clear_refs()
            except RuntimeError:
                clear_refs()
        else:
            clear_refs()

    # 这个函数块负责关闭添加文件夹进度相关 UI 或后台资源，避免残留引用。
    def _close_add_folder_progress(self) -> None:
        progress = self._folder_add_progress
        self._folder_add_progress = None
        if progress is not None:
            try:
                progress.close()
            except RuntimeError:
                pass

    # 这个函数块负责处理添加文件夹报告完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def _on_add_folder_report_finished(self, report) -> None:
        folder = str(getattr(self, "_folder_add_pending_folder", "") or "")
        QTimer.singleShot(0, lambda value=report, scan_folder=folder: self._finish_add_folder_scan(scan_folder, value))

    # 这个函数块负责设置添加文件夹进度标签文本状态，确保相关控件和缓存同步变化。
    def _set_add_folder_progress_label(self, text: str) -> None:
        progress = self._folder_add_progress
        if progress is None:
            return
        try:
            progress.setLabelText(text)
        except RuntimeError:
            pass

    # 这个函数块负责处理添加文件夹报告wascancelled，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_folder_report_was_cancelled(self, report) -> bool:
        warnings = [str(item) for item in list(getattr(report, "warnings", []) or [])]
        legacy_cancel_marker = tr("card_browser.add_folder_report_was_cancelled.text_43d9f9bbf4")
        return any(tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7") in item or legacy_cancel_marker in item or "cancel" in item.lower() for item in warnings)

    # 这个函数块负责停止流式扫描视图流程，确保后续刷新不会继续使用旧状态。
    def _stop_stream_scan_view(self) -> None:
        if hasattr(self, "_stream_ui_update_timer"):
            self._stream_ui_update_timer.stop()
        self._stream_scan_active = False

    # 这个函数块负责处理激活索引mode用于文件夹扫描，服务浏览器网格、侧栏或详情的当前运行路径。
    def _activate_index_mode_for_folder_scan(self, folder: str) -> list[str]:
        if self.folder:
            self._add_index_root(self.folder)
        self._add_index_root(folder)
        roots = self._index_query_roots()
        if not roots:
            return []
        self.report = None
        self._index_mode = True
        if self._index_cache_conn is not None:
            self._index_total_count = rb_cache.count_resource_index(self._index_cache_conn, roots=roots)
        return roots

    # 这个函数块负责刷新视图after文件夹扫描视图或缓存，保持当前筛选和选择语义。
    def _refresh_view_after_folder_scan(self, select_folder: str) -> None:
        self._load_index_sidebars()
        if select_folder:
            target_filter = ("folder", _path_key(Path(select_folder).resolve(strict=False)))
        else:
            try:
                target_filter = self._current_filter_data()
            except Exception:
                target_filter = ("category", "all")
        refresh_stream_sidebar = getattr(self, "_refresh_stream_scan_sidebar_passive", None)
        if callable(refresh_stream_sidebar):
            refresh_stream_sidebar(target_filter)
            return
        self._populate_categories()

    # 这个函数块负责收尾添加文件夹扫描流程，释放临时状态并触发后续刷新。
    def _finish_add_folder_scan(self, folder: str, report) -> None:
        try:
            self._set_add_folder_progress_label(tr("card_browser.finish_add_folder_scan.text_1b83e22ec2"))
            select_folder = str(getattr(self, "_folder_add_pending_select_folder", "") or "")
            if self._add_folder_report_was_cancelled(report):
                self._stream_scan_active = False
                self._hide_scan_progress()
                return
            self._stop_stream_scan_view()
            roots = self._activate_index_mode_for_folder_scan(folder)
            if not roots:
                return
            self._refresh_view_after_folder_scan(select_folder)
            self._update_folder_watcher()
            self._hide_scan_progress()
            sync = getattr(getattr(self, "owner_window", None), "_sync_card_browser_title_toolbar", None)
            if callable(sync):
                sync()
        finally:
            self._close_add_folder_progress()
            self._finish_add_folder_thread()

    # 这个函数块负责处理添加文件夹失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def _on_add_folder_failed(self, error: str) -> None:
        automatic = bool(getattr(self, "_folder_add_auto_refresh", False))
        try:
            self._stream_scan_active = False
            self._close_add_folder_progress()
            text = tr("card_browser.refresh_current_folder.text_be6ff1fbf8") if getattr(self, "_folder_add_refresh_mode", False) else tr("card_browser.show_scan_progress_error.text_978790d9a1")
            if automatic:
                text = tr("card_browser.on_add_folder_failed.text_f4a860ab7b")
            self._show_scan_progress_error(f"{text}\uff1a{str(error or '').strip()[:180]}")
        finally:
            QTimer.singleShot(0, self._finish_add_folder_thread)

    # 这个函数块负责处理文件夹来源drop事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_from_drop_event(self, event) -> str:
        if not self._embedded:
            return ""
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return ""
        for url in mime.urls():
            path = url.toLocalFile()
            if path and Path(path).is_dir():
                return path
        return ""

    # 这个函数块负责处理installembeddeddroptargets，服务浏览器网格、侧栏或详情的当前运行路径。
    def _install_embedded_drop_targets(self) -> None:
        for widget in [self, *self.findChildren(QWidget)]:
            try:
                widget.setAcceptDrops(True)
                if widget is not self:
                    widget.installEventFilter(self)
            except RuntimeError:
                pass

    # 这个函数块负责处理事件筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def eventFilter(self, source, event) -> bool:
        if self._embedded:
            event_type = event.type()
            if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
                if self._folder_from_drop_event(event):
                    event.acceptProposedAction()
                    return True
            if event_type == QEvent.Type.Drop:
                folder = self._folder_from_drop_event(event)
                if folder:
                    self._scan_folder_from_sidebar(folder)
                    event.acceptProposedAction()
                    return True
        return super().eventFilter(source, event)

    # 这个函数块负责处理dragEnter事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dragEnterEvent(self, event) -> None:
        if self._folder_from_drop_event(event):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    # 这个函数块负责处理drag移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dragMoveEvent(self, event) -> None:
        if self._folder_from_drop_event(event):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    # 这个函数块负责处理drop事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dropEvent(self, event) -> None:
        folder = self._folder_from_drop_event(event)
        if folder:
            self._scan_folder_from_sidebar(folder)
            event.acceptProposedAction()
            return
        super().dropEvent(event)
