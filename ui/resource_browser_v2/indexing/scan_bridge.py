from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from ui.resource_browser_v2.indexing.scan_filters import _manage_report_was_cancelled
from ui.resource_browser_v2.indexing.scan_progress import (
    _hide_manage_scan_progress,
    _set_manage_scan_progress,
    _show_manage_scan_message,
)


class _BatchScanUiBridge(QObject):
    """Receive worker signals on the GUI thread."""

    thumbnailStatus = Signal(str, str, int, int)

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

    def _finish_thread(self) -> None:
        if self._done:
            return
        self._done = True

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

    def _close_progress(self) -> None:
        _hide_manage_scan_progress(self.page)

    def emit_thumbnail_status(self, text: str, state: str, current: int, total: int) -> None:
        try:
            self.page._koi_manage_thumbnail_status_bridge = self
            self.thumbnailStatus.emit(str(text or ""), str(state or "thumbnail"), int(current), int(total))
        except RuntimeError:
            pass

    def _release_thumbnail_bridge_ref(self) -> None:
        try:
            if getattr(self.page, "_koi_manage_thumbnail_status_bridge", None) is self:
                self.page._koi_manage_thumbnail_status_bridge = None
        except RuntimeError:
            pass

    def _set_thumbnail_prewarm_active(self, active: bool) -> None:
        if not active:
            clear_status = getattr(self.page, "clear_card_browser_title_status", None)
            task_status = getattr(self.page, "set_card_browser_background_task", None)
            if callable(task_status):
                task_status("scan_thumbnail_prewarm", False)
            if callable(clear_status):
                clear_status(source="thumbnail")
                clear_status(source="thumbnail_visible")

    def _clear_thumbnail_title_statuses(self) -> None:
        self._set_thumbnail_prewarm_active(False)
        task_status = getattr(self.page, "set_card_browser_background_task", None)
        if callable(task_status):
            task_status("resource_thumbnail_generation", False)
        clear_status = getattr(self.page, "clear_card_browser_title_status", None)
        if callable(clear_status):
            clear_status(source="thumbnail")
            clear_status(source="thumbnail_visible")

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        _set_manage_scan_progress(self.page, current, total, path)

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

    @Slot(object)
    def on_finished(self, report):
        QTimer.singleShot(0, lambda value=report: self._finish_report(value))

    def _finish_report(self, report) -> None:
        page = self.page
        try:
            self._close_progress()
            if _manage_report_was_cancelled(report):
                if hasattr(page, "log"):
                    page.log("[\u5361\u7247\u6d4f\u89c8\u5668] \u626b\u63cf\u5df2\u53d6\u6d88\u3002")
                return
            if self.complete_callback is not None:
                self.complete_callback(page, report, self.cache_options)
        finally:
            self._finish_thread()

    @Slot(str)
    def on_failed(self, error: str):
        QTimer.singleShot(0, lambda value=str(error): self._fail_report(value))

    def _fail_report(self, error: str) -> None:
        try:
            self._close_progress()
            _show_manage_scan_message(self.page, "\u6279\u91cf\u626b\u63cf\u5931\u8d25", error, warning=True)
        finally:
            self._finish_thread()
