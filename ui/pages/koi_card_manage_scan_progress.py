from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ui.qt_lifecycle import qt_is_valid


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


def _set_manage_scan_progress(page, current: int, total: int, path: str) -> None:
    total = max(int(total), 1)
    current = min(max(int(current), 0), total)
    name = Path(path).name if path and path != "\u6b63\u5728\u5efa\u7acb Mod \u7d22\u5f15..." else str(path or "\u51c6\u5907\u4e2d...")
    text = f"\u6b63\u5728\u626b\u63cf\uff1a{current}/{total}  {name}"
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


def _hide_manage_scan_progress(page) -> None:
    browser = _current_manage_resource_browser(page)
    if browser is not None and hasattr(browser, "_hide_scan_progress"):
        try:
            browser._hide_scan_progress()
        except RuntimeError:
            pass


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
