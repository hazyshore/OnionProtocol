"""Mod index preview querying, rendering, and selection."""

from __future__ import annotations


from app.i18n import tr
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
import threading

import subprocess

import sys

import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Qt, Slot

from PySide6.QtGui import QIcon, QPixmap

from PySide6.QtWidgets import (
    QMessageBox,
    QTableWidgetItem,
)

from core.koi_tools import (
    load_global_zipmod_scan,
    load_global_zipmod_preview_rows,
)
from core.koi_loader.zipmod_thumbnail import (
    ZipmodThumbnailResult,
    load_or_extract_zipmod_thumbnail,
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

ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE = int(Qt.ItemDataRole.UserRole.value) + 3

ZIPMOD_PREVIEW_THUMBNAIL_COLUMN = 0

ZIPMOD_PREVIEW_GUID_COLUMN = 2

ZIPMOD_PREVIEW_FULL_PATH_COLUMN = 9

ZIPMOD_PREVIEW_HEADER_HEIGHT_SCALE = 0.4


class _ZipmodThumbnailEvents(QObject):
    resultReady = Signal(str, object)

    def __init__(self, page) -> None:
        super().__init__(page)
        self.page = page
        self.resultReady.connect(
            self.apply_result,
            Qt.ConnectionType.QueuedConnection,
        )

    @Slot(str, object)
    def apply_result(
        self,
        path: str,
        result: ZipmodThumbnailResult,
    ) -> None:
        _apply_zipmod_thumbnail_result(self.page, path, result)


class _ZipmodThumbnailService:
    """Load cached thumbnails in the background and limit Unity bundle pressure."""

    def __init__(self, page) -> None:
        self.page = page
        self.events = _ZipmodThumbnailEvents(page)
        self.executor = ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="zipmod-thumbnail",
        )
        self.pending: set[str] = set()
        self.closed = False
        self.cancel_event = threading.Event()
        page.destroyed.connect(self.shutdown)

    def request(self, path: str) -> None:
        normalized = str(path or "").strip()
        key = normalized.casefold()
        if self.closed or not normalized or key in self.pending:
            return
        self.pending.add(key)
        future = self.executor.submit(
            load_or_extract_zipmod_thumbnail,
            normalized,
            cancelled=self.cancel_event.is_set,
        )
        future.add_done_callback(
            lambda job, request_key=key, request_path=normalized: self._finished(
                request_key, request_path, job
            )
        )

    def _finished(
        self,
        key: str,
        path: str,
        future: Future,
    ) -> None:
        self.pending.discard(key)
        if self.closed or future.cancelled():
            return
        try:
            result = future.result()
        except Exception as exc:
            result = ZipmodThumbnailResult(path, "error", detail=str(exc))
        self.events.resultReady.emit(path, result)

    @Slot()
    def shutdown(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.cancel_event.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.pending.clear()


def _initialize_zipmod_thumbnail_preview(self) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    self.koi_zipmod_thumbnail_service = _ZipmodThumbnailService(self)
    self.koi_zipmod_thumbnail_timer = QTimer(self)
    self.koi_zipmod_thumbnail_timer.setSingleShot(True)
    self.koi_zipmod_thumbnail_timer.setInterval(80)
    self.koi_zipmod_thumbnail_timer.timeout.connect(
        lambda: _queue_visible_zipmod_thumbnails(self)
    )
    table.verticalScrollBar().valueChanged.connect(
        lambda _value: _schedule_visible_zipmod_thumbnails(self)
    )
    table.horizontalHeader().sortIndicatorChanged.connect(
        lambda _section, _order: _schedule_visible_zipmod_thumbnails(self)
    )
    visible = bool(
        getattr(self, "koi_zipmod_thumbnail_toggle", None)
        and self.koi_zipmod_thumbnail_toggle.isChecked()
    )
    table.setColumnHidden(ZIPMOD_PREVIEW_THUMBNAIL_COLUMN, not visible)


def _reset_zipmod_thumbnail_service(self) -> None:
    service = getattr(self, "koi_zipmod_thumbnail_service", None)
    if service is not None:
        service.shutdown()
    self.koi_zipmod_thumbnail_service = _ZipmodThumbnailService(self)


def _on_zipmod_thumbnail_visibility_changed(self, checked: bool) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    visible = bool(checked)
    table.setColumnHidden(ZIPMOD_PREVIEW_THUMBNAIL_COLUMN, not visible)
    paths = getattr(self, "koi_paths", None)
    if isinstance(paths, dict):
        paths["mod_repository_show_thumbnails"] = visible
        save_config = getattr(self, "save_config", None)
        if callable(save_config):
            save_config()
    if visible:
        _schedule_visible_zipmod_thumbnails(self, immediate=True)


def _schedule_visible_zipmod_thumbnails(self, *, immediate: bool = False) -> None:
    toggle = getattr(self, "koi_zipmod_thumbnail_toggle", None)
    if toggle is None or not toggle.isChecked():
        return
    timer = getattr(self, "koi_zipmod_thumbnail_timer", None)
    if timer is None:
        return
    timer.start(0 if immediate else 80)


def _queue_visible_zipmod_thumbnails(self) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    service = getattr(self, "koi_zipmod_thumbnail_service", None)
    toggle = getattr(self, "koi_zipmod_thumbnail_toggle", None)
    if table is None or service is None or toggle is None or not toggle.isChecked():
        return
    row_count = table.rowCount()
    if row_count <= 0:
        return
    viewport = table.viewport()
    first = table.rowAt(0)
    last = table.rowAt(max(0, viewport.height() - 1))
    if first < 0:
        first = 0
    if last < 0:
        last = min(row_count - 1, first + 12)
    first = max(0, first - 3)
    last = min(row_count - 1, last + 5)
    for row in range(first, last + 1):
        item = table.item(row, ZIPMOD_PREVIEW_THUMBNAIL_COLUMN)
        if item is None:
            continue
        status = str(item.data(ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE) or "")
        path = str(item.data(ZIPMOD_PREVIEW_PATH_ROLE) or "").strip()
        if path and status not in {"loading", "ready", "no_preview", "error"}:
            item.setData(ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE, "loading")
            item.setToolTip(tr("modrepo.preview.thumbnail_loading"))
            service.request(path)


def _apply_zipmod_thumbnail_result(
    self,
    path: str,
    result: ZipmodThumbnailResult,
) -> None:
    table = getattr(self, "koi_zipmod_preview_table", None)
    if table is None:
        return
    wanted = str(path or "").casefold()
    pixmap = QPixmap(result.thumbnail_path) if result.available else QPixmap()
    icon = QIcon(pixmap) if not pixmap.isNull() else _zipmod_thumbnail_placeholder_icon()
    if result.status == "ready":
        tooltip_key = (
            "modrepo.preview.thumbnail_unity"
            if result.source_kind.startswith("unity")
            else "modrepo.preview.thumbnail_direct"
        )
        tooltip = tr(tooltip_key)
    elif result.status == "error":
        tooltip = tr("modrepo.preview.thumbnail_failed", error=result.detail or "-")
    else:
        tooltip = tr("modrepo.preview.thumbnail_missing")
    for row in range(table.rowCount()):
        item = table.item(row, ZIPMOD_PREVIEW_THUMBNAIL_COLUMN)
        if item is None:
            continue
        item_path = str(item.data(ZIPMOD_PREVIEW_PATH_ROLE) or "").casefold()
        if item_path != wanted:
            continue
        item.setIcon(icon)
        item.setData(ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE, result.status)
        item.setToolTip(tooltip)


def _zipmod_thumbnail_placeholder_icon() -> QIcon:
    return QIcon(":/icons/Modcangku.svg")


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

    path_item = table.item(row, ZIPMOD_PREVIEW_FULL_PATH_COLUMN)
    if path_item is not None:
        return str(path_item.text() or "").strip().strip('"')
    for column in (7, 8):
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
    guid_item = table.item(row, ZIPMOD_PREVIEW_GUID_COLUMN)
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
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.reveal_selected_zipmod_in_folder.text_e39ee703e1"))
        return

    cleaned = path_text.strip().strip('"')
    target = Path(cleaned).expanduser()
    if not target.exists():
        QMessageBox.warning(
            self, tr("modrepo.mod_check_queue_card_metadata.text_ffcf0a1eb0"), tr("modrepo.reveal_selected_zipmod_in_folder.text_ae903f3fea", value1=cleaned)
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
                self.log(tr("modrepo.reveal_selected_zipmod_in_folder.text_614d6c7947", value1=target))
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
            self.log(tr("modrepo.reveal_selected_zipmod_in_folder.text_bfabf4bfce", value1=native_target, value2=suffix))
    except Exception as exc:
        QMessageBox.warning(
            self,
            tr("modrepo.reveal_selected_zipmod_in_folder.text_e1ae8ece41"),
            tr("modrepo.reveal_selected_zipmod_in_folder.text_e87424f5cb", value1=cleaned, value2=exc),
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


def _display_zipmod_source_label(row: dict[str, object]) -> str:
    source_key = str(row.get("source_key") or "").strip()
    if source_key == "kk_mods":
        return tr("modrepo.source.game_active", game="KK")
    if source_key == "kks_mods":
        return tr("modrepo.source.game_active", game="KKS")
    if source_key == "mod_repository":
        return tr("modrepo.source.external")
    if source_key == "mod_repository_2":
        return tr("modrepo.source.external_secondary")
    return str(row.get("source_label") or source_key or "-")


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
            enabled = tr("modrepo.render_zipmod_scan_result.text_d4e9ca3dd4") if row.get("enabled") else tr("modrepo.render_zipmod_scan_result.text_be70be5a2e")
            guid = str(row.get("guid") or "")
            values = [
                "",
                _display_zipmod_source_label(row),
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
                if column == ZIPMOD_PREVIEW_THUMBNAIL_COLUMN:
                    item.setIcon(_zipmod_thumbnail_placeholder_icon())
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setData(ZIPMOD_PREVIEW_THUMBNAIL_STATUS_ROLE, "pending")
                    item.setToolTip(tr("modrepo.preview.thumbnail_pending"))
                if absolute_path:
                    item.setToolTip(
                        absolute_path if column in {7, 8, 9} else item.toolTip()
                    )
                if column == ZIPMOD_PREVIEW_GUID_COLUMN:
                    item.setData(
                        Qt.ItemDataRole.UserRole, row.get("search_blob") or guid.lower()
                    )
                    primary = str(row.get("primary_guid") or "")
                    if primary and primary != guid:
                        tip = f"Manifest GUID：{primary}"
                        if absolute_path:
                            tip += tr("modrepo.render_zipmod_preview_table.text_1585a331bc", value1=absolute_path)
                        item.setToolTip(tip)
                table.setItem(row_index, column, item)
            table.setRowHeight(row_index, 58)
    finally:
        table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)
        _update_zipmod_reveal_button_state(self)
        _schedule_visible_zipmod_thumbnails(self, immediate=True)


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
            tr("modrepo.preview.empty"),
            tr("modrepo.apply_zipmod_preview_filter.text_f268531140"),
        )
        return
    limit_hint = (
        tr("modrepo.apply_zipmod_preview_filter.text_697f6ca43f", value1=ZIPMOD_PREVIEW_LIMIT)
        if matched_total > ZIPMOD_PREVIEW_LIMIT
        else ""
    )
    if needle:
        _set_zipmod_preview_info(
            self,
            tr("modrepo.apply_zipmod_preview_filter.text_3944657e5c", value1=matched_total, value2=total, value3=limit_hint),
            tr("modrepo.apply_zipmod_preview_filter.text_8e9acd3e2b", value1=matched_total, value2=total),
        )
    elif getattr(self, "koi_zipmod_preview_summary", ""):
        extra = (
            tr("modrepo.apply_zipmod_preview_filter.text_fd3f3b56ad", value1=ZIPMOD_PREVIEW_LIMIT, value2=total)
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
            tr("modrepo.apply_zipmod_preview_filter.text_697f6ca43f", value1=ZIPMOD_PREVIEW_LIMIT)
            if total > ZIPMOD_PREVIEW_LIMIT
            else ""
        )
        _set_zipmod_preview_info(
            self,
            tr("modrepo.apply_zipmod_preview_filter.text_e266401746", value1=total, value2=extra),
            tr("modrepo.apply_zipmod_preview_filter.text_46038c31fb", value1=total),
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
            tr("modrepo.restore_zipmod_preview_default.text_8050dfd1d7", value1=shown, value2=total),
            tr("modrepo.restore_zipmod_preview_default.text_f7da140a16", value1=shown, value2=total),
        )
    else:
        _set_zipmod_preview_info(
            self,
            tr("modrepo.restore_zipmod_preview_default.text_051bb965ba"),
            tr("modrepo.restore_zipmod_preview_default.text_527a3372e2"),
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
            _set_zipmod_preview_info(self, tr("modrepo.auto_load_zipmod_index_on_startup.text_2ad0d31c75", value1=exc), tr("modrepo.auto_load_zipmod_index_on_startup.text_03829d5325"))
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
                tr("modrepo.auto_load_zipmod_index_on_startup.text_a1219b5b73"),
                tr("modrepo.auto_load_zipmod_index_on_startup.text_2b1a187ff2"),
            )
        _update_zipmod_author_organize_button_state(self)
        return

    if label is not None:
        _set_zipmod_preview_info(
            self,
            tr("modrepo.auto_load_zipmod_index_on_startup.text_cf62bba39f", value1=total_valid),
            tr("modrepo.show_global_zipmod_index_status.text_ae468e2bb6", value1=total_valid),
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
                    self, tr("modrepo.apply_zipmod_preview_query_result.text_08cda2b91a", value1=needle), tr("modrepo.apply_zipmod_preview_query_result.text_7f48801df8", value1=needle)
                )
            else:
                _set_zipmod_preview_info(
                    self, tr("modrepo.apply_zipmod_preview_query_result.text_cff0abb064"), tr("modrepo.apply_zipmod_preview_query_result.text_ec83d02d24")
                )
        elif needle:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                tr("modrepo.apply_zipmod_preview_query_result.text_f2c26ee7d2", value1=total, value2=shown),
                tr("modrepo.apply_zipmod_preview_query_result.text_42396314b4", value1=total),
            )
        else:
            shown = min(len(rows), ZIPMOD_PREVIEW_LIMIT)
            _set_zipmod_preview_info(
                self,
                tr("modrepo.apply_zipmod_preview_query_result.text_44cd806384", value1=shown, value2=total),
                tr("modrepo.restore_zipmod_preview_default.text_f7da140a16", value1=shown, value2=total),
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
        _set_zipmod_preview_info(self, tr("modrepo.handle_zipmod_preview_query_failed.text_0029d48180", value1=error), tr("modrepo.handle_zipmod_preview_query_failed.text_1584228be5"))
