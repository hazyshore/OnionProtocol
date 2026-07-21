# 卡片浏览器初始扫描：启动时从缓存或报告恢复浏览器内容。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Slot
from PySide6.QtWidgets import QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.loading import _ResourceBrowserInitialLoadWorker, _report_folder_cache_key


# 这个类块封装资源浏览器初始加载Ui桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserInitialLoadUiBridge(QObject):
    """Deliver initial-load worker signals on the browser GUI thread."""

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, page):
        super().__init__(page)
        self.page = page

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str) -> None:
        self.page._on_initial_load_progress(current, total, path)

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_finished(self, payload) -> None:
        self.page._on_initial_load_finished(payload)

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def on_failed(self, error: str) -> None:
        self.page._on_initial_load_failed(error)

    # 这个函数块负责处理cancelled事件或后台回调，把外部信号落到当前对象状态。
    @Slot()
    def on_cancelled(self) -> None:
        self.page._on_initial_load_cancelled()


# 这个类块封装资源浏览器初始加载Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserInitialLoadMixin:

    # 这个函数块负责启动初始加载流程，准备线程、信号或临时状态。
    def _start_initial_load(self) -> None:
        if self._initial_load_thread is not None and self._initial_load_thread.isRunning():
            return
        if self._try_start_index_mode():
            return
        if self.report is None:
            self.count_label.setText(tr("card_browser.start_initial_load.text_4b23172708"))
            self._set_detail_name_text(tr("card_browser.start_initial_load.text_6775f03ecb"), editable=False)
            self.detail_text.setText(tr("card_browser.start_initial_load.text_0af483331f"))
            self._populate_categories()
            self._apply_filters()
            return
        self._show_scan_progress(0, 1, tr("card_browser.start_initial_load.text_5a10b7b442"))

        thread = QThread(self)
        worker = _ResourceBrowserInitialLoadWorker(report=self.report, folder=self.folder)
        worker.moveToThread(thread)
        bridge = _ResourceBrowserInitialLoadUiBridge(self)

        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
        worker.cancelled.connect(bridge.on_cancelled, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._initial_load_thread = thread
        self._initial_load_worker = worker
        self._initial_load_bridge = bridge
        self._initial_load_progress = None
        thread.start()

    # 这个函数块负责收尾初始加载流程，释放临时状态并触发后续刷新。
    def _finish_initial_load(self) -> None:
        loaded_snapshot = self._load_persistent_browser_snapshot()
        if not loaded_snapshot:
            self.entries = self._build_entries(self.report)
            self._apply_tag_metadata_to_entries()
            self._rebuild_fast_indexes()
            self._store_persistent_browser_snapshot()
        else:
            self._apply_tag_metadata_to_entries()
        self._prune_missing_entries(refresh_view=False)
        self._populate_categories()
        self._apply_filters()
        if self._pending_selected_path:
            self._select_by_path(self._pending_selected_path)
        elif self.filtered_entries:
            self._select_entry(self.filtered_entries[0])

    # 这个函数块负责收尾初始加载线程流程，释放临时状态并触发后续刷新。
    def _finish_initial_load_thread(self) -> None:
        thread = self._initial_load_thread

        # 这个函数块负责清理refs状态，避免旧数据影响下一次渲染。
        def clear_refs() -> None:
            try:
                if getattr(self, "_initial_load_thread", None) is thread:
                    self._initial_load_thread = None
                self._initial_load_worker = None
                self._initial_load_bridge = None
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

    # 这个函数块负责关闭初始加载进度相关 UI 或后台资源，避免残留引用。
    def _close_initial_load_progress(self) -> None:
        progress = self._initial_load_progress
        self._initial_load_progress = None
        if progress is not None:
            try:
                progress.close()
            except RuntimeError:
                pass
        self._hide_scan_progress()

    # 这个函数块负责处理初始加载进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(int, int, str)
    def _on_initial_load_progress(self, current: int, total: int, path: str) -> None:
        total = max(int(total), 1)
        current = min(max(int(current), 0), total)
        name = Path(path).name if path and Path(str(path)).suffix else str(path or tr("card_browser.scan_progress_display_text.text_abb2d4c496"))
        self._show_scan_progress(current, total, name)
        progress = self._initial_load_progress
        if progress is not None:
            progress.setMaximum(total)
            progress.setValue(current)
            progress.setLabelText(tr("card_browser.on_initial_load_progress.text_681517d674", value1=current, value2=total, value3=name))

    # 这个函数块负责处理初始加载完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def _on_initial_load_finished(self, payload) -> None:
        try:
            if not isinstance(payload, dict):
                raise RuntimeError(tr("card_browser.on_initial_load_finished.text_9349d6b973"))
            self.entries = list(payload.get("entries") or [])
            self._category_counts = dict(payload.get("category_counts") or {})
            self._folder_paths_by_key = {
                str(key): Path(str(value))
                for key, value in dict(payload.get("folder_paths_by_key") or {}).items()
            }
            self._folder_counts_by_key = {
                str(key): int(value or 0)
                for key, value in dict(payload.get("folder_counts_by_key") or {}).items()
            }
            self._apply_tag_metadata_to_entries()
            self._store_report_entries(self.report, self.entries)
            self._store_report_index(_report_folder_cache_key(self.folder))
            self._prune_missing_entries(refresh_view=False)
            self._populate_categories()
            self._apply_filters()
            if self._pending_selected_path:
                self._select_by_path(self._pending_selected_path)
            elif self.filtered_entries:
                self._select_entry(self.filtered_entries[0])
        finally:
            self._close_initial_load_progress()
            self._finish_initial_load_thread()

    # 这个函数块负责处理初始加载失败事件或后台回调，把外部信号落到当前对象状态。
    @Slot(str)
    def _on_initial_load_failed(self, error: str) -> None:
        self._close_initial_load_progress()
        self._finish_initial_load_thread()
        if self._embedded and hasattr(self, "scan_progress_frame"):
            self.scan_progress_frame.show()
            self.scan_progress_bar.setRange(0, 1)
            self.scan_progress_bar.setValue(0)
            self.scan_progress_label.setText(tr("card_browser.on_initial_load_failed.text_3cd2a0e19f", value1=str(error or '').strip()[:180]))
            return
        QMessageBox.warning(self, tr("card_browser.on_initial_load_failed.text_4781363aae"), error)
        self.close()

    # 这个函数块负责处理初始加载cancelled事件或后台回调，把外部信号落到当前对象状态。
    @Slot()
    def _on_initial_load_cancelled(self) -> None:
        self._close_initial_load_progress()
        self._finish_initial_load_thread()
        if self._embedded:
            return
        self.close()

    # 这个函数块负责尝试启动索引mode流程，失败时允许上层回退到完整路径。
    def _try_start_index_mode(self) -> bool:
        if not self.folder or self._index_cache_conn is None:
            return False
        owner = getattr(self, "owner_window", None)
        recursive_check = getattr(owner, "koi_manage_recursive_check", None)
        recursive = bool(recursive_check.isChecked()) if recursive_check is not None else True
        stale_cache = False
        stale_reason = ""
        open_state = getattr(self, "_cached_folder_index_open_state", None)
        if callable(open_state):
            usable_cache, stale_cache, stale_reason = open_state(self.folder, recursive=recursive)
            if not usable_cache:
                log_cached = getattr(self, "_log_cached_index_debug", None)
                if callable(log_cached):
                    log_cached(f"initial cached index unusable: {stale_reason} folder={self.folder}")
                return False
        try:
            total = rb_cache.count_resource_index(self._index_cache_conn, root=self.folder)
        except Exception:
            return False
        if total <= 0:
            return False
        start_task = getattr(owner, "start_card_browser_title_task", None)
        finish_task = getattr(owner, "finish_card_browser_title_task", None)
        if callable(start_task) and callable(finish_task):
            token = start_task(
                "resource_browser_cache_load",
                text=tr("card_browser.try_start_index_mode.text_1c690a54fc"),
                state="cache",
                priority=60,
                role="foreground",
            )
            if token:
                QTimer.singleShot(1200, lambda task_token=token: finish_task(task_token))
        else:
            status = getattr(self, "_set_browser_title_status", None)
            clear_status = getattr(self, "_clear_browser_title_status", None)
            if callable(status):
                status(tr("card_browser.try_start_index_mode.text_1c690a54fc"), "cache", source="browser", priority=60)
                if callable(clear_status):
                    QTimer.singleShot(1200, lambda: clear_status(source="browser"))
        self._index_mode = True
        self._add_index_root(Path(self.folder).resolve(strict=False))
        self.report = None
        self._index_total_count = int(total)
        self._load_index_sidebars()
        self._populate_categories()
        self._apply_filters()
        self._schedule_personality_backfill()
        if self._pending_selected_path:
            self._select_by_path(self._pending_selected_path)
        elif self.filtered_entries:
            self._select_entry(self.filtered_entries[0])
        try:
            previous_filter = self._current_filter_data()
        except Exception:
            previous_filter = ("category", "all")
        schedule_diff = getattr(self, "_schedule_cached_folder_index_diff", None)
        if stale_cache and callable(schedule_diff):
            schedule_diff(
                self.folder,
                recursive=recursive,
                previous_filter=previous_filter,
                reason=stale_reason if stale_cache else "initial-cache-hit",
            )
        return True
