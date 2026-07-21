# 卡片浏览器扫描桥接：把批量扫描 worker 的事件转回管理页状态。
from __future__ import annotations


from app.i18n import tr
from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from ui.resource_browser_v2.indexing.scan_filters import _manage_report_was_cancelled
from ui.resource_browser_v2.indexing.scan_progress import (
    _hide_manage_scan_progress,
    _set_manage_scan_progress,
    _show_manage_scan_message,
)


# 这个类块封装Batch扫描Ui桥接，承接旧卡片管理扫描与 v2 索引服务之间的状态。
class _BatchScanUiBridge(QObject):
    """Receive worker signals on the GUI thread."""

    thumbnailStatus = Signal(str, str, int, int)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        page,
        thread: QThread,
        cache_options: dict | None = None,
        complete_callback: Callable[[object, object, dict], None] | None = None,
    ):
        super().__init__(page)
        self.page = page
        self.thread = thread
        self.cache_options = dict(cache_options or {})
        self.complete_callback = complete_callback
        self._done = False
        self.thumbnailStatus.connect(self.on_thumbnail_status, Qt.ConnectionType.QueuedConnection)

    # 这个函数块负责收尾线程流程，释放临时状态并触发后续刷新。 这里兼容旧卡片管理扫描入口。
    def _finish_thread(self) -> None:
        if self._done:
            return
        self._done = True

        # 这个函数块负责清理pagerefs状态，避免旧数据影响下一次渲染。 这里兼容旧卡片管理扫描入口。
        def clear_page_refs() -> None:
            try:
                if getattr(self.page, "koi_manage_ui_bridge", None) is self:
                    self.page.koi_manage_ui_bridge = None
                if getattr(self.page, "koi_manage_thread", None) is self.thread:
                    self.page.koi_manage_thread = None
                self.page.koi_manage_worker = None
            except RuntimeError:
                pass

        try:
            if self.thread is not None and self.thread.isRunning():
                self.thread.finished.connect(clear_page_refs)
                self.thread.quit()
            else:
                clear_page_refs()
        except RuntimeError:
            clear_page_refs()

    # 这个函数块负责关闭进度相关 UI 或后台资源，避免残留引用。 这里兼容旧卡片管理扫描入口。
    def _close_progress(self) -> None:
        _hide_manage_scan_progress(self.page)

    # 这个函数块负责处理emit缩略图状态，保持旧扫描数据和 v2 索引服务一致。
    def emit_thumbnail_status(self, text: str, state: str, current: int, total: int) -> None:
        try:
            self.page._koi_manage_thumbnail_status_bridge = self
            self.thumbnailStatus.emit(str(text or ""), str(state or "thumbnail"), int(current), int(total))
        except RuntimeError:
            pass

    # 这个函数块负责处理release缩略图桥接ref，保持旧扫描数据和 v2 索引服务一致。
    def _release_thumbnail_bridge_ref(self) -> None:
        try:
            if getattr(self.page, "_koi_manage_thumbnail_status_bridge", None) is self:
                self.page._koi_manage_thumbnail_status_bridge = None
        except RuntimeError:
            pass

    # 这个函数块负责设置缩略图prewarmactive状态，确保相关控件和缓存同步变化。 这里兼容旧卡片管理扫描入口。
    def _set_thumbnail_prewarm_active(self, active: bool) -> None:
        if not active:
            clear_status = getattr(self.page, "clear_card_browser_title_status", None)
            task_status = getattr(self.page, "set_card_browser_background_task", None)
            if callable(task_status):
                task_status("scan_thumbnail_prewarm", False)
            if callable(clear_status):
                clear_status(source="thumbnail")
                clear_status(source="thumbnail_visible")

    # 这个函数块负责清理缩略图标题statuses状态，避免旧数据影响下一次渲染。 这里兼容旧卡片管理扫描入口。
    def _clear_thumbnail_title_statuses(self) -> None:
        self._set_thumbnail_prewarm_active(False)
        task_status = getattr(self.page, "set_card_browser_background_task", None)
        if callable(task_status):
            task_status("resource_thumbnail_generation", False)
        clear_status = getattr(self.page, "clear_card_browser_title_status", None)
        if callable(clear_status):
            clear_status(source="thumbnail")
            clear_status(source="thumbnail_visible")

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。 这里兼容旧卡片管理扫描入口。
    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        _set_manage_scan_progress(self.page, current, total, path)

    # 这个函数块负责处理缩略图状态事件或后台回调，把外部信号落到当前对象状态。 这里兼容旧卡片管理扫描入口。
    @Slot(str, str, int, int)
    def on_thumbnail_status(self, text: str, state: str, current: int, total: int):
        state = str(state or "thumbnail")
        if state == "normal":
            self._clear_thumbnail_title_statuses()
            self._release_thumbnail_bridge_ref()
            return
        if state == "thumbnail":
            self.page._koi_manage_thumbnail_status_bridge = self
            return
        self._clear_thumbnail_title_statuses()
        self._release_thumbnail_bridge_ref()

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。 这里兼容旧卡片管理扫描入口。
    @Slot(object)
    def on_finished(self, report):
        QTimer.singleShot(0, lambda value=report: self._finish_report(value))

    # 这个函数块负责收尾报告流程，释放临时状态并触发后续刷新。 这里兼容旧卡片管理扫描入口。
    def _finish_report(self, report) -> None:
        page = self.page
        try:
            self._close_progress()
            if _manage_report_was_cancelled(report):
                if hasattr(page, "log"):
                    page.log(tr("card_browser.finish_report.text_ef078adb81"))
                return
            if self.complete_callback is not None:
                self.complete_callback(page, report, self.cache_options)
        finally:
            self._finish_thread()

    # 这个函数块负责处理失败事件或后台回调，把外部信号落到当前对象状态。 这里兼容旧卡片管理扫描入口。
    @Slot(str)
    def on_failed(self, error: str):
        QTimer.singleShot(0, lambda value=str(error): self._fail_report(value))

    # 这个函数块负责处理fail报告，保持旧扫描数据和 v2 索引服务一致。
    def _fail_report(self, error: str) -> None:
        try:
            self._close_progress()
            _show_manage_scan_message(self.page, tr("card_browser.fail_report.text_34e497582c"), error, warning=True)
        finally:
            self._finish_thread()
