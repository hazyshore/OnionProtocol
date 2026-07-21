# 卡片浏览器 v2 嵌入宿主：承接旧管理页中的 embedded browser 容器和刷新逻辑。
from __future__ import annotations


from app.i18n import tr
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QLabel, QFrame, QSizePolicy, QVBoxLayout

from ui.resource_browser_v2.shared import _manage_folder_text
from ui.resource_browser_v2.indexing.table_bridge import populate_card_table
from ui.qt_lifecycle import qt_is_valid
from ui.resource_browser import ResourceBrowserWindow


def _embedded_browser_is_valid(browser) -> bool:
    if browser is None:
        return False
    try:
        return bool(qt_is_valid(browser))
    except Exception:
        return False


def _mark_embedded_browser_removing(browser) -> bool:
    try:
        browser._managed_embed_removing = True
        return True
    except RuntimeError:
        return False


def _embedded_browser_thread_running(browser, name: str) -> bool:
    try:
        thread = getattr(browser, name, None)
        return bool(thread is not None and thread.isRunning())
    except RuntimeError:
        return False


def _request_embedded_browser_cancel(browser, name: str) -> None:
    try:
        worker = getattr(browser, name, None)
        if worker is not None and hasattr(worker, "request_cancel"):
            worker.request_cancel()
    except RuntimeError:
        pass


def _dispose_embedded_browser(browser) -> None:
    if not _embedded_browser_is_valid(browser):
        return
    for action in (
        browser.close,
        browser.hide,
        lambda: browser.setParent(None),
        browser.deleteLater,
    ):
        if not _embedded_browser_is_valid(browser):
            return
        try:
            action()
        except RuntimeError:
            return


def setup_manage_resource_browser_host(self, body) -> None:
    self.koi_manage_resource_browser_host = QFrame()
    self.koi_manage_resource_browser_host.setObjectName("KoiManageResourceBrowserHost")
    self.koi_manage_resource_browser_host.setAcceptDrops(True)
    self.koi_manage_resource_browser_host.installEventFilter(self.koi_manage_folder_drop_filter)
    self.koi_manage_resource_browser_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    self.koi_manage_resource_browser_layout = QVBoxLayout(self.koi_manage_resource_browser_host)
    self.koi_manage_resource_browser_layout.setContentsMargins(0, 0, 0, 0)
    self.koi_manage_resource_browser_layout.setSpacing(0)

    self.koi_manage_resource_browser_placeholder = QLabel(tr("card_browser.setup_manage_resource_browser_host.text_12655eef93"))
    self.koi_manage_resource_browser_placeholder.setObjectName("ToolHintLabel")
    self.koi_manage_resource_browser_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.koi_manage_resource_browser_placeholder.setMinimumHeight(360)
    self.koi_manage_resource_browser_placeholder.setAcceptDrops(True)
    self.koi_manage_resource_browser_placeholder.installEventFilter(self.koi_manage_folder_drop_filter)
    self.koi_manage_resource_browser_layout.addWidget(self.koi_manage_resource_browser_placeholder, 1)

    self.koi_manage_embedded_resource_browser = None
    body.addWidget(self.koi_manage_resource_browser_host, 1)


def _remove_manage_embedded_resource_browser(self) -> None:
    browser = getattr(self, "koi_manage_embedded_resource_browser", None)
    self.koi_manage_embedded_resource_browser = None
    if browser is None:
        return
    if not _mark_embedded_browser_removing(browser):
        return
    layout = getattr(self, "koi_manage_resource_browser_layout", None)
    try:
        if layout is not None and _embedded_browser_is_valid(browser):
            layout.removeWidget(browser)
    except RuntimeError:
        pass
    try:
        if _embedded_browser_is_valid(browser):
            browser.hide()
    except RuntimeError:
        pass

    def _finalize_removed_browser() -> None:
        try:
            if not _embedded_browser_is_valid(browser):
                return
            if (
                _embedded_browser_thread_running(browser, "_initial_load_thread")
                or _embedded_browser_thread_running(browser, "_folder_add_thread")
            ):
                return
            _dispose_embedded_browser(browser)
        except RuntimeError:
            pass

    _request_embedded_browser_cancel(browser, "_initial_load_worker")
    _request_embedded_browser_cancel(browser, "_folder_add_worker")
    waiting = False
    for thread_name in ("_initial_load_thread", "_folder_add_thread"):
        try:
            thread = getattr(browser, thread_name, None)
            if thread is not None and thread.isRunning():
                waiting = True
                thread.finished.connect(_finalize_removed_browser)
        except RuntimeError:
            pass
    if waiting:
        QTimer.singleShot(4000, _finalize_removed_browser)
    else:
        _finalize_removed_browser()


def _show_manage_resource_browser_placeholder(self, text: str = "") -> None:
    placeholder = getattr(self, "koi_manage_resource_browser_placeholder", None)
    if placeholder is None:
        return
    placeholder.setText(text or tr("card_browser.setup_manage_resource_browser_host.text_12655eef93"))
    placeholder.show()


def _sync_manage_visible_filter_to_resource_browser(self) -> None:
    browser = getattr(self, "koi_manage_embedded_resource_browser", None)
    if browser is None:
        return
    try:
        search_text = self.koi_manage_search_line.text().strip() if hasattr(self, "koi_manage_search_line") else ""
        if hasattr(browser, "search_line") and browser.search_line.text() != search_text:
            browser.search_line.setText(search_text)

        filter_value = ""
        combo = getattr(self, "koi_manage_filter_combo", None)
        if combo is not None:
            filter_value = str(combo.currentData() or "all").strip().lower()
        if filter_value in {"all", "character", "coordinate", "scene", "missing", "available", "not_found"}:
            if hasattr(browser, "_set_current_filter"):
                browser._set_current_filter(("category", filter_value))
        if hasattr(browser, "_apply_filters"):
            browser._apply_filters()
    except RuntimeError:
        pass


def _on_manage_visible_filter_changed(self) -> None:
    populate_card_table(self, getattr(self, "koi_manage_last_report", None))
    _sync_manage_visible_filter_to_resource_browser(self)


def _refresh_manage_embedded_resource_browser(self, selected_path: str = "") -> None:
    layout = getattr(self, "koi_manage_resource_browser_layout", None)
    host = getattr(self, "koi_manage_resource_browser_host", None)
    if layout is None or host is None:
        return

    report = getattr(self, "koi_manage_last_report", None)
    folder = _manage_folder_text(self)
    previous_roots: list[str] = []
    previous_order: list[str] = []
    old_browser = getattr(self, "koi_manage_embedded_resource_browser", None)
    if old_browser is not None:
        roots_getter = getattr(old_browser, "_index_query_roots", None)
        if callable(roots_getter):
            try:
                previous_roots = [str(root) for root in list(roots_getter() or []) if str(root or "").strip()]
            except Exception:
                previous_roots = []
        previous_order = [str(key) for key in list(getattr(old_browser, "_index_root_order", []) or []) if str(key or "")]

    _remove_manage_embedded_resource_browser(self)
    placeholder = getattr(self, "koi_manage_resource_browser_placeholder", None)
    if placeholder is not None:
        placeholder.hide()

    browser = ResourceBrowserWindow(
        report=report,
        folder=folder,
        selected_path=selected_path,
        parent=host,
        owner_window=self,
        embedded=True,
    )
    browser.setObjectName("KoiManageEmbeddedResourceBrowser")
    if previous_roots:
        browser._index_roots = list(previous_roots)
        browser._index_root_order = list(previous_order)
        add_root = getattr(browser, "_add_index_root", None)
        if callable(add_root):
            add_root(folder)
    self.koi_manage_embedded_resource_browser = browser
    layout.addWidget(browser, 1)

    _sync_manage_visible_filter_to_resource_browser(self)
    QTimer.singleShot(150, lambda: _sync_manage_visible_filter_to_resource_browser(self))
    QTimer.singleShot(700, lambda: _sync_manage_visible_filter_to_resource_browser(self))
    browser.show()

    sync_title = getattr(self, "_sync_card_browser_title_toolbar", None)
    if callable(sync_title):
        sync_title()
