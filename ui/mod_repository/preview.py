"""Mod index preview querying, rendering, and selection."""

from __future__ import annotations

from pathlib import Path

import subprocess

import sys

import time

from PySide6.QtCore import QObject, QThread, Signal, Qt, Slot

from PySide6.QtWidgets import (
    QMessageBox,
    QTableWidgetItem,
)

from core.koi_tools import (
    load_global_zipmod_scan,
    load_global_zipmod_preview_rows,
)


from ui.mod_repository.common import _set_zipmod_preview_info

from ui.mod_repository.state import (
    _global_zipmod_sources,
    _global_zipmod_status_rows,
    _update_zipmod_author_organize_button_state,
    _zipmod_repository_busy,
)


ZIPMOD_PREVIEW_LIMIT = 500

ZIPMOD_PREVIEW_PATH_ROLE = int(Qt.ItemDataRole.UserRole.value) + 1

ZIPMOD_PREVIEW_GUID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 2

ZIPMOD_PREVIEW_HEADER_HEIGHT_SCALE = 0.4


class _ZipmodPreviewQueryWorker(QObject):
    finished = Signal(int, str, object, int)
    failed = Signal(int, str, str)

    def __init__(self, request_id: int, needle: str):
        super().__init__()
        self.request_id = int(request_id)
        self.needle = str(needle or "")

    @Slot()
    def run(self):
        try:
            rows, total = load_global_zipmod_preview_rows(
                self.needle, limit=ZIPMOD_PREVIEW_LIMIT
            )
            self.finished.emit(self.request_id, self.needle, rows, int(total or 0))
        except Exception as exc:
            self.failed.emit(self.request_id, self.needle, str(exc))


class _ZipmodPreviewQueryUiBridge(QObject):
    """Apply async preview-query results only when they are still current."""

    def __init__(self, page, thread: QThread):
        super().__init__(page)
        self.page = page
        self.thread = thread

    @Slot(int, str, object, int)
    def on_finished(self, request_id: int, needle: str, rows, total: int):
        try:
            _apply_zipmod_preview_query_result(
                self.page, request_id, needle, list(rows or []), int(total or 0)
            )
        finally:
            self.thread.quit()

    @Slot(int, str, str)
    def on_failed(self, request_id: int, needle: str, error: str):
        try:
            _handle_zipmod_preview_query_failed(self.page, request_id, needle, error)
        finally:
            self.thread.quit()


def _stop_zipmod_preview_timer(self):
    timer = getattr(self, "koi_zipmod_preview_search_timer", None)
    if timer is not None and timer.isActive():
        timer.stop()


def _zipmod_preview_query_needle(self, text: str | None = None) -> str:
    search = getattr(self, "koi_zipmod_guid_search", None)
    return (
        (
            text
            if text is not None
            else (search.text() if search is not None else "") or ""
        )
        .strip()
        .lower()
    )


def _cleanup_zipmod_preview_query_thread(self, thread: QThread):
    threads = list(getattr(self, "koi_zipmod_preview_query_threads", []) or [])
    self.koi_zipmod_preview_query_threads = [
        item for item in threads if item is not thread
    ]
    jobs = list(getattr(self, "koi_zipmod_preview_query_jobs", []) or [])
    self.koi_zipmod_preview_query_jobs = [job for job in jobs if job[0] is not thread]


def _start_zipmod_preview_query(self, needle: str):
    if _zipmod_repository_busy(self):
        return
    self.koi_zipmod_preview_query_seq = (
        int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0) + 1
    )
    request_id = int(self.koi_zipmod_preview_query_seq)
    thread = QThread(self)
    worker = _ZipmodPreviewQueryWorker(request_id, needle)
    worker.moveToThread(thread)
    bridge = _ZipmodPreviewQueryUiBridge(self, thread)
    thread.started.connect(worker.run)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.deleteLater)
    thread.finished.connect(
        lambda thread=thread: _cleanup_zipmod_preview_query_thread(self, thread)
    )
    thread.finished.connect(thread.deleteLater)
    self.koi_zipmod_preview_query_threads = [
        *list(getattr(self, "koi_zipmod_preview_query_threads", []) or []),
        thread,
    ]
    self.koi_zipmod_preview_query_jobs = [
        *list(getattr(self, "koi_zipmod_preview_query_jobs", []) or []),
        (thread, worker, bridge),
    ]
    thread.start()


def _selected_zipmod_preview_row(self) -> int:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return -1
    selection = table.selectionModel()
    if selection is not None:
        selected_rows = selection.selectedRows()
        if selected_rows:
            return int(selected_rows[0].row())
    return int(table.currentRow()) if table.currentRow() >= 0 else -1


def _selected_zipmod_preview_path(self) -> str:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return ""
    row = _selected_zipmod_preview_row(self)
    if row < 0:
        return ""

    # Every visible cell stores the absolute zipmod path in UserRole+1.
    # This avoids relying on a hidden column or on cached row numbers, both of
    # which can drift after sorting/searching.
    for column in range(table.columnCount()):
        item = table.item(row, column)
        if item is None:
            continue
        value = item.data(ZIPMOD_PREVIEW_PATH_ROLE)
        if value:
            return str(value or "").strip().strip('"')

    path_item = table.item(row, 8)
    if path_item is not None:
        return str(path_item.text() or "").strip().strip('"')
    for column in (6, 7):
        item = table.item(row, column)
        if item is not None and item.toolTip():
            return str(item.toolTip() or "").strip().strip('"')
    return ""


def _selected_zipmod_preview_guid(self) -> str:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return ""
    row = _selected_zipmod_preview_row(self)
    if row < 0:
        return ""
    for column in range(table.columnCount()):
        item = table.item(row, column)
        if item is None:
            continue
        value = item.data(ZIPMOD_PREVIEW_GUID_ROLE)
        if value:
            return str(value or "").strip()
    guid_item = table.item(row, 1)
    return str(guid_item.text() or "").strip() if guid_item is not None else ""


def _update_zipmod_reveal_button_state(self):
    button = getattr(self, "koi_zipmod_reveal_button", None)
    if button is None:
        return
    button.setEnabled(
        (not _zipmod_repository_busy(self))
        and bool(_selected_zipmod_preview_path(self))
    )


def reveal_selected_zipmod_in_folder(self):
    path_text = _selected_zipmod_preview_path(self)
    guid_text = _selected_zipmod_preview_guid(self)
    if not path_text:
        QMessageBox.information(self, "提示", "请先在 Mod 预览表格中选中一个 Mod。")
        return

    cleaned = path_text.strip().strip('"')
    target = Path(cleaned).expanduser()
    if not target.exists():
        QMessageBox.warning(
            self, "文件不存在", f"索引中的文件路径已失效，请刷新全局索引。\n\n{cleaned}"
        )
        return

    try:
        if target.is_dir():
            # 防御旧索引或异常行只给出了目录的情况：打开目录，但不伪装成已选中文件。
            if sys.platform.startswith("win"):
                subprocess.Popen(f'explorer.exe "{str(target.resolve())}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target.resolve())])
            else:
                subprocess.Popen(["xdg-open", str(target.resolve())])
            if hasattr(self, "log"):
                self.log(f"[Mod 仓库] 当前索引项是目录，已打开目录：{target}")
            return

        native_target = str(target.resolve())
        if sys.platform.startswith("win"):
            # explorer 的 /select 参数对引号和逗号很挑剔，用完整命令行最稳定。
            # 绝不回退到系统默认位置，路径无效时上面已经提前拦截。
            safe_target = native_target.replace('"', "")
            subprocess.Popen(f'explorer.exe /select,"{safe_target}"')
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", native_target])
        else:
            subprocess.Popen(["xdg-open", str(target.parent.resolve())])
        if hasattr(self, "log"):
            suffix = f" | GUID：{guid_text}" if guid_text else ""
            self.log(f"[Mod 仓库] 已在文件夹中显示：{native_target}{suffix}")
    except Exception as exc:
        QMessageBox.warning(
            self,
            "打开失败",
            f"无法在文件夹中显示该 Mod。\n\n路径：{cleaned}\n错误：{exc}",
        )


def _stamp(ts: float) -> str:
    if not ts:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))


def _preview_item(text: object) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text or ""))
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def _apply_zipmod_preview_header_height(self) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    try:
        header = table.horizontalHeader()
    except RuntimeError:
        return
    base_height = max(header.sizeHint().height(), header.height(), 1)
    target_height = max(
        16, int(round(base_height * ZIPMOD_PREVIEW_HEADER_HEIGHT_SCALE))
    )
    header.setMinimumHeight(target_height)
    header.setMaximumHeight(target_height)
    header.setFixedHeight(target_height)


def _zipmod_preview_row(
    source_label: str, source_key: str, guid: str, info
) -> dict[str, object]:
    primary_guid = str(getattr(info, "guid", "") or guid or "").strip().lower()
    migration_guids = list(getattr(info, "migration_guids", []) or [])
    search_blob = " ".join(
        [
            str(guid or ""),
            primary_guid,
            str(getattr(info, "name", "") or ""),
            *[str(item or "") for item in migration_guids],
        ]
    ).lower()
    return {
        "source_label": source_label or source_key or "-",
        "source_key": source_key or "",
        "guid": str(guid or ""),
        "primary_guid": primary_guid,
        "name": getattr(info, "name", "") or "",
        "version": getattr(info, "version", "") or "",
        "author": getattr(info, "author", "") or "",
        "game": getattr(info, "game", "") or "",
        "enabled": bool(getattr(info, "enabled", False)),
        "file_name": getattr(info, "file_name", "")
        or Path(str(getattr(info, "path", "") or "")).name,
        "relative_path": getattr(info, "relative_path", "") or "",
        "path": getattr(info, "path", "") or "",
        "search_blob": search_blob,
    }


def _preview_rows_from_scan(
    scan, source_label: str, source_key: str = ""
) -> list[dict[str, object]]:
    if not scan:
        return []
    rows = []
    for guid, info in sorted((scan.index or {}).items()):
        rows.append(_zipmod_preview_row(source_label, source_key, guid, info))
    return rows


def _preview_rows_from_global_build_result(result) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in getattr(result, "sources", []) or []:
        if not getattr(source, "scan", None):
            continue
        rows.extend(
            _preview_rows_from_scan(source.scan, source.source_label, source.source_key)
        )
    return rows


def _preview_rows_from_global_cache(self) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in _global_zipmod_sources(self):
        source_key = str(source.get("source_key") or "")
        source_label = str(source.get("source_label") or source_key or "-")
        # 状态查看应尽量展示已缓存的内容；不强制要求当前设置路径一致。
        scan = load_global_zipmod_scan(source_key)
        if scan:
            rows.extend(_preview_rows_from_scan(scan, source_label, source_key))
    return rows


def _zipmod_preview_render_signature(rows: list[dict[str, object]]):
    signature = []
    for row in rows or []:
        signature.append(
            (
                str(row.get("source_key") or ""),
                str(row.get("guid") or ""),
                str(row.get("primary_guid") or ""),
                str(row.get("name") or ""),
                str(row.get("version") or ""),
                str(row.get("author") or ""),
                bool(row.get("enabled")),
                str(row.get("file_name") or ""),
                str(row.get("relative_path") or ""),
                str(row.get("path") or ""),
            )
        )
    return tuple(signature)


def _render_zipmod_preview_table(self, rows: list[dict[str, object]]):
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    signature = _zipmod_preview_render_signature(rows)
    if getattr(self, "koi_zipmod_preview_render_signature", None) == signature:
        _update_zipmod_reveal_button_state(self)
        return
    self.koi_zipmod_preview_render_signature = signature
    table.setUpdatesEnabled(False)
    table.setSortingEnabled(False)
    try:
        table.setRowCount(len(rows or []))
        for row_index, row in enumerate(rows or []):
            enabled = "启用" if row.get("enabled") else "禁用"
            guid = str(row.get("guid") or "")
            values = [
                row.get("source_label") or "-",
                guid,
                row.get("name") or "-",
                row.get("version") or "-",
                row.get("author") or "-",
                enabled,
                row.get("file_name") or "-",
                row.get("relative_path") or row.get("path") or "-",
                row.get("path") or "",
            ]
            absolute_path = str(row.get("path") or "").strip()
            for column, value in enumerate(values):
                item = _preview_item(value)
                item.setData(ZIPMOD_PREVIEW_PATH_ROLE, absolute_path)
                item.setData(ZIPMOD_PREVIEW_GUID_ROLE, guid)
                if absolute_path:
                    item.setToolTip(
                        absolute_path if column in {6, 7, 8} else item.toolTip()
                    )
                if column == 1:
                    item.setData(
                        Qt.ItemDataRole.UserRole, row.get("search_blob") or guid.lower()
                    )
                    primary = str(row.get("primary_guid") or "")
                    if primary and primary != guid:
                        tip = f"Manifest GUID：{primary}"
                        if absolute_path:
                            tip += f"\n文件：{absolute_path}"
                        item.setToolTip(tip)
                table.setItem(row_index, column, item)
    finally:
        table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)
        _update_zipmod_reveal_button_state(self)


def _set_zipmod_preview_rows(self, rows: list[dict[str, object]], summary: str = ""):
    rows = sorted(
        rows or [],
        key=lambda item: (
            str(item.get("source_label") or ""),
            str(item.get("guid") or ""),
        ),
    )
    self.koi_zipmod_preview_mode = "memory"
    self.koi_zipmod_preview_all_rows = rows
    self.koi_zipmod_preview_summary = summary or ""
    _apply_zipmod_preview_filter(self)


def _apply_zipmod_preview_filter(self, text: str | None = None):
    search = getattr(self, "koi_zipmod_guid_search", None)
    needle = (
        (
            text
            if text is not None
            else (search.text() if search is not None else "") or ""
        )
        .strip()
        .lower()
    )
    all_rows = list(getattr(self, "koi_zipmod_preview_all_rows", []) or [])
    if needle:
        matched = [
            row
            for row in all_rows
            if needle in str(row.get("search_blob") or "").lower()
        ]
    else:
        matched = all_rows
    visible = matched[:ZIPMOD_PREVIEW_LIMIT]
    self.koi_zipmod_preview_rows = visible
    _render_zipmod_preview_table(self, visible)

    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    total = len(all_rows)
    matched_total = len(matched)
    if not total:
        _set_zipmod_preview_info(
            self,
            "暂无 Mod 预览数据。扫描或建立全局索引后会显示在这里。",
            "暂无索引预览",
        )
        return
    limit_hint = (
        f"，表格仅显示前 {ZIPMOD_PREVIEW_LIMIT} 条"
        if matched_total > ZIPMOD_PREVIEW_LIMIT
        else ""
    )
    if needle:
        _set_zipmod_preview_info(
            self,
            f"GUID/名称搜索：匹配 {matched_total}/{total} 条{limit_hint}。",
            f"搜索：{matched_total}/{total} 条",
        )
    elif getattr(self, "koi_zipmod_preview_summary", ""):
        extra = (
            f"（表格仅显示前 {ZIPMOD_PREVIEW_LIMIT}/{total} 条）"
            if total > ZIPMOD_PREVIEW_LIMIT
            else ""
        )
        _set_zipmod_preview_info(
            self,
            f"{self.koi_zipmod_preview_summary}{extra}",
            self.koi_zipmod_preview_summary,
        )
    else:
        extra = (
            f"，表格仅显示前 {ZIPMOD_PREVIEW_LIMIT} 条"
            if total > ZIPMOD_PREVIEW_LIMIT
            else ""
        )
        _set_zipmod_preview_info(
            self,
            f"当前预览 {total} 条 Mod 索引记录{extra}。可在右侧输入 GUID 或名称过滤。",
            f"预览：{total} 条",
        )


def _restore_zipmod_preview_default(self):
    """Restore cached lightweight preview rows without touching SQLite.

    Clearing the GUID search box used to trigger a broad database query for the
    first preview page. On large caches that can make the GUI feel stuck for a
    moment. The clear action should be cheap: reuse the preview page we already
    loaded, or show an empty guidance state when no preview page is cached yet.
    """
    rows = list(getattr(self, "koi_zipmod_preview_default_rows", []) or [])
    total = int(getattr(self, "koi_zipmod_preview_default_total", 0) or 0)
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_rows = rows
    _render_zipmod_preview_table(self, rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    if total:
        shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
        _set_zipmod_preview_info(
            self,
            f"已清空 GUID/名称搜索，恢复缓存预览前 {shown}/{total} 条。",
            f"预览：{shown}/{total} 条",
        )
    else:
        _set_zipmod_preview_info(
            self,
            "已清空 GUID/名称搜索。输入 GUID 或名称可直接从全局缓存查找 Mod。",
            "已清空搜索",
        )


def _on_zipmod_preview_search_changed(self, text: str):
    if getattr(self, "koi_zipmod_preview_mode", "memory") == "global_cache":
        timer = getattr(self, "koi_zipmod_preview_search_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if str(text or "").strip():
            if timer is not None:
                timer.start()
            else:
                _refresh_zipmod_preview_from_global_cache(self, text)
        else:
            _restore_zipmod_preview_default(self)
        return
    _apply_zipmod_preview_filter(self, text)


def _refresh_zipmod_preview_from_global_cache(self, text: str | None = None):
    needle = _zipmod_preview_query_needle(self, text)
    _start_zipmod_preview_query(self, needle)


def auto_load_zipmod_index_on_startup(self, *, force: bool = False):
    if not hasattr(self, "koi_zipmod_preview_table"):
        return
    try:
        rows = _global_zipmod_status_rows(self, force=force)
    except Exception as exc:
        label = getattr(self, "koi_zipmod_preview_info", None)
        if label is not None:
            _set_zipmod_preview_info(self, f"自动加载索引失败：{exc}", "索引加载失败")
        _update_zipmod_author_organize_button_state(self)
        return

    total_valid = sum(int(row.get("total_valid", 0) or 0) for row in rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_default_rows = []
    self.koi_zipmod_preview_default_total = 0
    if not rows or not total_valid:
        self.koi_zipmod_preview_rows = []
        _render_zipmod_preview_table(self, [])
        if label is not None:
            _set_zipmod_preview_info(
                self,
                "未检测到可用全局索引。建立全局索引后会在启动时自动加载。",
                "无可用索引",
            )
        _update_zipmod_author_organize_button_state(self)
        return

    if label is not None:
        _set_zipmod_preview_info(
            self,
            f"已自动加载索引状态：共 {total_valid} 条记录。输入 GUID 或名称可直接从缓存查找 Mod。",
            f"索引：{total_valid} 条",
        )
    _update_zipmod_author_organize_button_state(self)


def _apply_zipmod_preview_query_result(
    self, request_id: int, needle: str, rows: list[dict[str, object]], total: int
):
    if _zipmod_repository_busy(self):
        return
    if int(request_id) != int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0):
        return
    if needle != _zipmod_preview_query_needle(self):
        return
    self.koi_zipmod_preview_mode = "global_cache"
    self.koi_zipmod_preview_all_rows = []
    self.koi_zipmod_preview_rows = rows
    if not needle:
        # Cache the default preview page so clearing the search box does not
        # perform another broad database read/count on the GUI thread.
        self.koi_zipmod_preview_default_rows = list(rows or [])
        self.koi_zipmod_preview_default_total = int(total or 0)
    _render_zipmod_preview_table(self, rows)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        if not total:
            if needle:
                _set_zipmod_preview_info(
                    self, f"GUID/名称搜索：没有找到 {needle}。", f"未找到：{needle}"
                )
            else:
                _set_zipmod_preview_info(
                    self, "全局索引里暂无可预览记录。请先建立全局索引。", "无可预览记录"
                )
        elif needle:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                f"GUID/名称搜索：匹配 {total} 条，显示前 {shown} 条。",
                f"搜索：{total} 条",
            )
        else:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                f"已从全局缓存读取索引状态，表格轻量预览前 {shown}/{total} 条。输入 GUID 或名称可直接从缓存查找。",
                f"预览：{shown}/{total} 条",
            )


def _handle_zipmod_preview_query_failed(self, request_id: int, needle: str, error: str):
    if _zipmod_repository_busy(self):
        return
    if int(request_id) != int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0):
        return
    if needle != _zipmod_preview_query_needle(self):
        return
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        _set_zipmod_preview_info(self, f"读取全局索引失败：{error}", "读取索引失败")
