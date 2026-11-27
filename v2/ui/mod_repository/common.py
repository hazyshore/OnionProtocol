"""Shared presentation helpers for the Mod repository UI."""

from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QEvent, QObject

from PySide6.QtWidgets import (
    QLabel,
    QProgressDialog,
)


def _fit_zipmod_badge_label(label: QLabel | None) -> None:
    if label is None:
        return
    try:
        label.ensurePolished()
        label.setMinimumWidth(max(1, label.sizeHint().width()))
        label.setMaximumWidth(16777215)
        label.updateGeometry()
    except RuntimeError:
        pass


def _mod_check_queue_req_guid(req) -> str:
    return str(getattr(req, "guid", "") or "").strip()


def _mod_check_queue_req_detail(req) -> str:
    detail: list[str] = []
    source = str(getattr(req, "source", "") or "").strip()
    if source:
        detail.append(f"source={source}")
    slot = str(getattr(req, "slot", "") or "").strip()
    if slot:
        detail.append(f"slot={slot}")
    local_slot = str(getattr(req, "local_slot", "") or "").strip()
    if local_slot:
        detail.append(f"local_slot={local_slot}")
    category = str(getattr(req, "category", "") or "").strip()
    if category:
        detail.append(f"category={category}")
    property_name = str(getattr(req, "property_name", "") or "").strip()
    if property_name:
        detail.append(f"property={property_name}")
    ext_id = str(getattr(req, "ext_id", "") or "").strip()
    if ext_id:
        detail.append(f"ext_id={ext_id}")
    return " | ".join(detail)


def _append_mod_check_queue_guid_section(
    lines: list[str], title: str, requirements: list, report=None
) -> None:
    if not requirements:
        return
    lines.append(f"  {title}：")
    for req in requirements:
        guid = _mod_check_queue_req_guid(req) or "(empty guid)"
        parts = [f"    - {guid}"]
        detail = _mod_check_queue_req_detail(req)
        if detail:
            parts.append(detail)
        resolution = (
            report.resolution_for(guid)
            if report is not None and hasattr(report, "resolution_for")
            else None
        )
        if resolution is not None:
            status = str(getattr(resolution, "status", "") or "").strip()
            if status and status not in {"available", "not_found"}:
                parts.append(f"status={status}")
            mod_name = str(getattr(resolution, "mod_name", "") or "").strip()
            relative_path = str(getattr(resolution, "relative_path", "") or "").strip()
            if mod_name:
                parts.append(f"mod={mod_name}")
            if relative_path:
                parts.append(f"path={relative_path}")
            candidate_count = int(getattr(resolution, "candidate_count", 0) or 0)
            if candidate_count:
                parts.append(f"candidates={candidate_count}")
            diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
            if diagnostic:
                parts.append(diagnostic)
        lines.append(" | ".join(parts))


def _zipmod_progress_file_name(path: str) -> str:
    text = str(path or "").strip()
    if not text:
        return tr("modrepo.zipmod_progress_file_name.text_90ae404e4f")
    try:
        return Path(text).name or text
    except Exception:
        return text


def _zipmod_progress_text(
    action: str, current: int, total: int, message: str, source_label: str = ""
) -> str:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    source = source_label
    path = ""
    if len(lines) >= 2:
        source = lines[0]
        path = lines[-1]
    elif lines:
        path = lines[0]
    count = (
        f"{max(int(current), 0)}/{max(int(total), 1)}"
        if int(total or 0) > 0
        else tr("modrepo.zipmod_progress_text.text_9f2c9afa40", value1=max(int(current), 0))
    )
    name = _zipmod_progress_file_name(path)
    if source:
        return f"{action}：{source}\n{count}\n{name}"
    return f"{action}：{count}\n{name}"


def _zipmod_author_progress_text(current: int, total: int, message: str) -> str:
    lines = [line.strip() for line in str(message or "").splitlines() if line.strip()]
    source = lines[0] if lines else tr("modrepo.zipmod_author_progress_text.text_05f72d3b4f")
    path = lines[-1] if len(lines) >= 2 else ""
    count = (
        f"{max(int(current), 0)}/{max(int(total), 1)}"
        if int(total or 0) > 0
        else tr("modrepo.zipmod_author_progress_text.text_d57da628f3", value1=max(int(current), 0))
    )
    try:
        name = Path(path).name if path else ""
    except Exception:
        name = path
    return f"{source}\n{count}\n{name or tr("modrepo.zipmod_author_progress_text.text_abb2d4c496")}"


def _set_zipmod_preview_info(self, text: str, compact: str | None = None) -> None:
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is None:
        return
    full_text = str(text or "")
    display_text = str(compact if compact is not None else full_text)
    label.setText(display_text)
    label.setToolTip(full_text if full_text and full_text != display_text else "")


def _log_zipmod_report(self, lines, prefix: str = tr("modrepo.log_zipmod_report.text_3e5f71689a")) -> None:
    logger = getattr(self, "log", None)
    if not callable(logger):
        return
    if isinstance(lines, str):
        text = lines
    else:
        text = "\n".join(str(line) for line in (lines or []))
    if not text.strip():
        return
    logger(f"{prefix}\n{text}")


def _show_zipmod_mod_usage_table(self) -> None:
    stack = getattr(self, "koi_zipmod_result_stack", None)
    if stack is not None and stack.count() > 0:
        stack.setCurrentIndex(0)


class _ProgressCloseFilter(QObject):
    def __init__(self, on_close=None, parent=None):
        super().__init__(parent)
        self.on_close = on_close

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close:
            watched.setProperty("_dismissed_by_user", True)
            if callable(self.on_close):
                self.on_close()
            watched.hide()
            event.accept()
            return True
        return super().eventFilter(watched, event)


def _allow_progress_close_without_reopen(
    progress: QProgressDialog, on_close=None
) -> None:
    close_filter = _ProgressCloseFilter(on_close, progress)
    progress.installEventFilter(close_filter)
    progress._onion_close_filter = close_filter
