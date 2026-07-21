# 卡片浏览器扫描进度：维护扫描进度条文本和取消状态。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ui.qt_lifecycle import qt_is_valid


# 这个函数块负责处理当前管理页资源浏览器，保持旧扫描数据和 v2 索引服务一致。
def _current_manage_resource_browser(page):
    browser = getattr(page, "koi_manage_embedded_resource_browser", None)
    try:
        if bool(getattr(browser, "_managed_embed_removing", False)):
            return None
        if browser is not None and not qt_is_valid(browser):
            return None
        if browser is not None:
            browser.isVisible()
    except RuntimeError:
        return None
    return browser


# 这个函数块负责设置管理页扫描进度状态，确保相关控件和缓存同步变化。 这里兼容旧卡片管理扫描入口。
def _set_manage_scan_progress(page, current: int, total: int, path: str) -> None:
    total = max(int(total), 1)
    current = min(max(int(current), 0), total)
    name = Path(path).name if path and path != tr("card_browser.set_manage_scan_progress.text_9b1dc2e396") else str(path or tr("card_browser.scan_progress_display_text.text_abb2d4c496"))
    text = tr("card_browser.set_manage_scan_progress.text_6aca7a9c98", value1=current, value2=total, value3=name)
    status = getattr(page, "set_card_browser_title_status", None)
    if callable(status):
        raw = str(path or "")
        if tr("card_browser.set_manage_scan_progress.text_79f9110607") in raw:
            status(tr("card_browser.on_cached_index_sync_progress.text_f798d6a028"), "scan", source="scan", priority=80)
        elif tr("card_browser.export_manage_batch_report.text_33246f6a5e") in raw:
            status(tr("card_browser.set_manage_scan_progress.text_53f09a279c"), "scan", source="scan", priority=80)
        else:
            status(tr("card_browser.show_scan_progress.text_b37d3cfc62"), "scan", source="scan", priority=80)
    browser = _current_manage_resource_browser(page)
    if browser is not None and hasattr(browser, "_show_scan_progress"):
        try:
            browser._show_scan_progress(current, total, name)
            return
        except RuntimeError:
            pass
    placeholder = getattr(page, "koi_manage_resource_browser_placeholder", None)
    if placeholder is not None:
        try:
            placeholder.setText(text)
        except RuntimeError:
            pass


# 这个函数块负责处理hide管理页扫描进度，保持旧扫描数据和 v2 索引服务一致。
def _hide_manage_scan_progress(page) -> None:
    clear_status = getattr(page, "clear_card_browser_title_status", None)
    if callable(clear_status):
        clear_status(source="scan")
    browser = _current_manage_resource_browser(page)
    if browser is not None and hasattr(browser, "_hide_scan_progress"):
        try:
            browser._hide_scan_progress()
        except RuntimeError:
            pass


# 这个函数块负责处理show管理页扫描消息，保持旧扫描数据和 v2 索引服务一致。
def _show_manage_scan_message(parent, title: str, message: str, *, warning: bool = False) -> None:
    text = str(message or "").strip()
    placeholder = getattr(parent, "koi_manage_resource_browser_placeholder", None)
    browser = _current_manage_resource_browser(parent)
    if placeholder is not None or browser is not None:
        if hasattr(parent, "log"):
            parent.log(tr("card_browser.show_manage_scan_message.text_2068617696", value1=title, value2=text))
        if placeholder is not None:
            try:
                placeholder.setText(text)
            except RuntimeError:
                pass
        return
    if warning:
        QMessageBox.warning(parent, title, text)
    else:
        QMessageBox.information(parent, title, text)
