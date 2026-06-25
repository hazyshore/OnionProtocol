# 卡片浏览器扫描进度：维护扫描进度条文本和取消状态。
from __future__ import annotations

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
    name = Path(path).name if path and path != "\u6b63\u5728\u5efa\u7acb Mod \u7d22\u5f15..." else str(path or "\u51c6\u5907\u4e2d...")
    text = f"\u6b63\u5728\u626b\u63cf\uff1a{current}/{total}  {name}"
    status = getattr(page, "set_card_browser_title_status", None)
    if callable(status):
        raw = str(path or "")
        if "\u7d22\u5f15" in raw:
            status("\u5199\u5165\u7d22\u5f15", "scan", source="scan", priority=80)
        elif "\u5b8c\u6210" in raw:
            status("\u5b8c\u6210\u626b\u63cf", "scan", source="scan", priority=80)
        else:
            status("\u52a0\u8f7d\u8d44\u6e90", "scan", source="scan", priority=80)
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
            parent.log(f"[\u5361\u7247\u6d4f\u89c8\u5668] {title}\uff1a{text}")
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
