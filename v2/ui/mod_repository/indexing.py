"""Mod index scanning, author organization, and index maintenance."""

from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Qt, Slot

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QProgressDialog,
)

from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width

from core.koi_tools import (
    build_global_zipmod_index,
    clear_zipmod_cache_detail,
    load_global_zipmod_compatibility_status,
    load_global_zipmod_scan,
    organize_zipmods_by_author_from_global_index,
    save_zipmod_index,
    scan_zipmods_result_cached,
)
from core.koi_loader.sideloader_cache import (
    check_running_game_processes,
    clear_sideloader_zipmod_cache,
)


from ui.mod_repository.common import (
    _allow_progress_close_without_reopen,
    _log_zipmod_report,
    _set_zipmod_preview_info,
    _show_zipmod_mod_usage_table,
    _zipmod_author_progress_text,
    _zipmod_progress_text,
)

from ui.mod_repository.preview import (
    _preview_rows_from_scan,
    _refresh_zipmod_preview_from_global_cache,
    _set_zipmod_preview_rows,
    _reset_zipmod_thumbnail_service,
    _stamp,
    _stop_zipmod_preview_timer,
)

from ui.mod_repository.state import (
    _global_zipmod_index_available,
    _global_zipmod_sources,
    _global_zipmod_status_rows,
    _set_zipmod_repository_busy,
    _set_zipmod_status_cache,
    _source_path,
    _status_rows_from_global_index_result,
    _update_zipmod_author_organize_button_state,
    _zipmod_repository_busy,
)
from ui.mod_repository.compatibility_review import show_compatibility_review
from ui.mod_repository.author_organize import (
    AUTHOR_COMPATIBILITY_CONFIG_KEY,
    AUTHOR_RULES_CONFIG_KEY,
    AUTHOR_SIDELOADER_CONFIG_KEY,
    AuthorOrganizeDialog,
    load_author_organize_rules,
)
from ui.mod_repository.unused_archive_rules import (
    PROTECTED_PATHS_CONFIG_KEY,
)


def _compatibility_status_text(status: str) -> str:
    return tr(
        {
            "ok": "modrepo.compatibility.status_ok",
            "warning": "modrepo.compatibility.status_warning",
            "critical": "modrepo.compatibility.status_critical",
            "unavailable": "modrepo.compatibility.status_unavailable",
        }.get(str(status or ""), "modrepo.compatibility.status_unavailable")
    )


def _compatibility_issue_text(issue: object) -> str:
    code = str(issue.get("code") if isinstance(issue, dict) else getattr(issue, "code", "") or "")
    path = str(issue.get("path") if isinstance(issue, dict) else getattr(issue, "path", "") or "")
    guid = str(issue.get("guid") if isinstance(issue, dict) else getattr(issue, "guid", "") or "")
    details = str(issue.get("details") if isinstance(issue, dict) else getattr(issue, "details", "") or "")
    key = {
        "scan_unavailable": "modrepo.compatibility.issue_unavailable",
        "invalid_zipmod": "modrepo.compatibility.issue_invalid",
        "suspicious_path": "modrepo.compatibility.issue_suspicious_path",
        "game_mismatch": "modrepo.compatibility.issue_game_mismatch",
        "duplicate_guid": "modrepo.compatibility.issue_duplicate",
        "special_resource": "modrepo.compatibility.issue_special",
        "mixed_content": "modrepo.compatibility.issue_mixed",
        "studio_csv_invalid": "modrepo.compatibility.issue_studio_csv",
    }.get(code, "modrepo.compatibility.issue_unknown")
    return tr(key, value1=guid or path or "-", value2=details or path or "-")


def _compatibility_report_lines(report: object) -> list[str]:
    """Render both live and persisted compatibility report shapes."""
    if report is None:
        return []
    sources = list(getattr(report, "sources", []) or []) if not isinstance(report, list) else list(report)
    if not sources:
        return [tr("modrepo.compatibility.not_available")]

    severe = warning = mismatch = duplicate = special = unavailable = 0
    for source in sources:
        get = source.get if isinstance(source, dict) else lambda key, default=None: getattr(source, key, default)
        severe += int(get("severe_count", 0) or 0)
        warning += int(get("warning_count", 0) or 0)
        mismatch += int(get("game_mismatch_count", 0) or 0)
        duplicate += int(get("duplicate_guid_count", 0) or 0)
        special += int(get("special_resource_count", 0) or 0)
        unavailable += 1 if str(get("status", "") or "") == "unavailable" else 0
    lines = [
        tr("modrepo.compatibility.title"),
        tr(
            "modrepo.compatibility.summary",
            value1=severe,
            value2=warning,
            value3=mismatch,
            value4=duplicate,
            value5=special,
        ),
        tr("modrepo.compatibility.disclaimer"),
    ]
    if unavailable:
        lines.append(tr("modrepo.compatibility.unavailable_count", value1=unavailable))
    for source in sources:
        get = source.get if isinstance(source, dict) else lambda key, default=None: getattr(source, key, default)
        label = str(get("source_label", "") or get("source_key", "") or "-")
        lines.append(
            tr(
                "modrepo.compatibility.source",
                value1=label,
                value2=_compatibility_status_text(str(get("status", "") or "")),
                value3=int(get("valid_mods", 0) or 0),
                value4=int(get("severe_count", 0) or 0),
                value5=int(get("warning_count", 0) or 0),
            )
        )
        issues = list(get("issues", []) or [])
        for issue in issues[:20]:
            lines.append(f"- {_compatibility_issue_text(issue)}")
        if len(issues) > 20:
            lines.append(tr("modrepo.compatibility.more", value1=len(issues) - 20))
    return lines


def _zipmod_bad_reason(item: object) -> str:
    text = str(item or "")
    lower = text.lower()
    if tr("modrepo.zipmod_bad_reason.text_7f86a31d72") in text or tr("modrepo.zipmod_bad_reason.text_2cd0a142eb") in text:
        return tr("modrepo.zipmod_bad_reason.text_7f86a31d72")
    if "stat" in lower:
        return tr("modrepo.zipmod_bad_reason.text_e30499b6e3")
    if tr("modrepo.zipmod_bad_reason.text_90adcd5028") in text:
        return tr("modrepo.zipmod_bad_reason.text_90adcd5028")
    if "guid" in lower and (tr("modrepo.zipmod_bad_reason.text_82ca4a6ba6") in text or "empty" in lower):
        return tr("modrepo.zipmod_bad_reason.text_21d52e2307")
    if "manifest" in lower:
        return tr("modrepo.zipmod_bad_reason.text_a3956cb8b0")
    return tr("modrepo.zipmod_bad_reason.text_3bf2b4ed8d")


def _zipmod_bad_path_text(item: object) -> str:
    text = str(item or "").strip()
    if "：" in text:
        head, tail = text.split("：", 1)
        if any(
            key in head
            for key in ("GUID", "manifest", tr("modrepo.zipmod_bad_path_text.text_41e5243e2d"), tr("modrepo.zipmod_bad_reason.text_7f86a31d72"), tr("modrepo.zipmod_bad_reason.text_2cd0a142eb"))
        ):
            text = tail.strip()
    if "|" in text:
        text = text.split("|", 1)[0].strip()
    return text


def _zipmod_bad_file_name(item: object) -> str:
    text = _zipmod_bad_path_text(item)
    return Path(text).name if text else ""


def _zipmod_bad_display_path(item: object, root: str | Path | None = None) -> str:
    text = _zipmod_bad_path_text(item)
    if not text:
        return ""
    candidate = Path(text)
    if candidate.is_absolute() or not root:
        return text
    try:
        return str((Path(root) / candidate).resolve(strict=False))
    except Exception:
        return str(Path(root) / text)


class _ZipmodScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(
                scan_zipmods_result_cached(self.path, progress_callback=callback)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodGlobalIndexWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, sources: list[dict[str, object]]):
        super().__init__()
        self.sources = sources

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(
                build_global_zipmod_index(self.sources, progress_callback=callback)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodAuthorOrganizeWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, game_paths: dict[str, object] | None = None, options: dict[str, object] | None = None):
        super().__init__()
        self.cancelled = False
        self.game_paths = dict(game_paths or {})
        self.options = dict(options or {})

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self):
        def callback(current: int, total: int, message: str) -> bool:
            self.progress.emit(int(current), int(total), str(message))
            return not bool(self.cancelled)

        try:
            result = organize_zipmods_by_author_from_global_index(
                progress_callback=callback,
                **self.options,
            )
            cleanup = clear_sideloader_zipmod_cache(self.game_paths)
            result.sideloader_cache_deleted = list(cleanup.deleted_paths)
            result.sideloader_cache_missing = list(cleanup.missing_paths)
            result.sideloader_cache_errors = list(cleanup.errors)
            result.sideloader_cache_skipped_reason = str(cleanup.skipped_reason or "")
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodScanUiBridge(QObject):
    """Ensure scan completion handlers run on the GUI thread."""

    def __init__(
        self, page, progress: QProgressDialog, thread: QThread, path: str, label: str
    ):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.path = path
        self.label = label

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_scan_result(self.page, result, self.path, self.label)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_progress_text(tr("modrepo.on_progress.text_422ab5f85e"), current, total, path, self.label)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, tr("modrepo.on_failed.text_978790d9a1"), error)
        finally:
            self.thread.quit()


class _ZipmodGlobalIndexUiBridge(QObject):
    """Ensure global index completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_global_zipmod_index_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_progress_text(tr("modrepo.on_progress.text_3aaa0d7155"), current, total, path)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            from ui.mod_repository.state import ensure_mod_repository_events

            ensure_mod_repository_events(self.page).indexBuildFailed.emit(str(error))
            QMessageBox.warning(self.page, tr("modrepo.on_failed.text_86436524ab"), error)
        finally:
            self.thread.quit()


class _ZipmodAuthorOrganizeUiBridge(QObject):
    """Ensure author-organize completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_author_organize_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        if bool(self.progress.property("_dismissed_by_user")):
            return
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_author_progress_text(current, total, message)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, tr("modrepo.on_failed.text_e4aae2e043"), error)
        finally:
            self.thread.quit()


def scan_zipmod_source(self, source: str):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    path, label = _source_path(self, source)
    if not path:
        QMessageBox.information(
            self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.scan_zipmod_source.text_19f76cb335", value1=label)
        )
        return
    progress = QProgressDialog(tr("modrepo.scan_zipmod_source.text_840689a679", value1=label), tr("modrepo.check_mod_check_queue.text_4d0b4688c7"), 0, 0, self)
    progress.setWindowTitle(tr("modrepo.scan.title"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, tr("modrepo.scan_zipmod_source.text_ec30f5f9cb", value1=label))
    thread = QThread(self)
    worker = _ZipmodScanWorker(path)
    worker.moveToThread(thread)
    bridge = _ZipmodScanUiBridge(self, progress, thread, path, label)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_scan_thread = thread
    self.koi_zipmod_scan_worker = worker
    self.koi_zipmod_scan_bridge = bridge


def build_global_zipmod_index_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    sources = _global_zipmod_sources(self)
    configured = [item for item in sources if str(item.get("root") or "").strip()]
    if not configured:
        QMessageBox.information(
            self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.build_global_zipmod_index_ui.text_663e4521d9")
        )
        return
    progress = QProgressDialog(tr("modrepo.build_global_zipmod_index_ui.text_1bcb5dba7e"), tr("modrepo.check_mod_check_queue.text_4d0b4688c7"), 0, 0, self)
    progress.setWindowTitle(tr("modrepo.build_global_zipmod_index_ui.text_4997c67b2b"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(
        self, True, tr("modrepo.build_global_zipmod_index_ui.text_8c0a063f39")
    )
    thread = QThread(self)
    worker = _ZipmodGlobalIndexWorker(sources)
    worker.moveToThread(thread)
    bridge = _ZipmodGlobalIndexUiBridge(self, progress, thread)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_global_thread = thread
    self.koi_zipmod_global_worker = worker
    self.koi_zipmod_global_bridge = bridge


def organize_zipmods_by_author_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.organize_zipmods_by_author_ui.text_fa1bfd237b"))
        _update_zipmod_author_organize_button_state(self)
        return
    process_check = check_running_game_processes()
    if not process_check.checked:
        QMessageBox.warning(
            self,
            tr("modrepo.organize_zipmods_by_author_ui.text_game_check_title"),
            tr(
                "modrepo.organize_zipmods_by_author_ui.text_game_check_failed",
                error=process_check.error,
            ),
        )
        return
    if process_check.running_processes:
        QMessageBox.warning(
            self,
            tr("modrepo.organize_zipmods_by_author_ui.text_game_running_title"),
            tr(
                "modrepo.organize_zipmods_by_author_ui.text_game_running",
                processes=", ".join(process_check.running_processes),
            ),
        )
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    protected_paths, protect_sideloader, protect_compatibility = load_author_organize_rules(cfg)
    archive_paths = cfg.get(PROTECTED_PATHS_CONFIG_KEY) or []
    rules_dialog = AuthorOrganizeDialog(
        self,
        sources=_global_zipmod_sources(self),
        protected_paths=protected_paths,
        protect_sideloader_modpack=protect_sideloader,
        protect_compatibility_directories=protect_compatibility,
        archive_protected_paths=archive_paths,
    )
    if not rules_dialog.exec():
        return
    options = rules_dialog.options()
    cfg[AUTHOR_RULES_CONFIG_KEY] = list(options["protected_paths"])
    cfg[AUTHOR_SIDELOADER_CONFIG_KEY] = bool(options["protect_sideloader_modpack"])
    cfg[AUTHOR_COMPATIBILITY_CONFIG_KEY] = bool(options["protect_compatibility_directories"])
    save_config = getattr(self, "save_config", None)
    if callable(save_config):
        save_config()
    progress = QProgressDialog(tr("modrepo.organize_zipmods_by_author_ui.text_9de7d852ce"), tr("modrepo.check_mod_check_queue.text_4d0b4688c7"), 0, 0, self)
    progress.setWindowTitle(tr("modrepo.organize_zipmods_by_author_ui.text_02401f2c66"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(
        self, True, tr("modrepo.organize_zipmods_by_author_ui.text_c27aaad1f1")
    )
    thread = QThread(self)
    worker = _ZipmodAuthorOrganizeWorker(getattr(self, "koi_paths", {}) or {}, options)
    worker.moveToThread(thread)
    bridge = _ZipmodAuthorOrganizeUiBridge(self, progress, thread)
    _allow_progress_close_without_reopen(progress, worker.cancel)
    progress.show()

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_author_thread = thread
    self.koi_zipmod_author_worker = worker
    self.koi_zipmod_author_bridge = bridge


def render_global_zipmod_index_result(self, result):
    _set_zipmod_status_cache(self, _status_rows_from_global_index_result(result))
    from ui.mod_repository.state import ensure_mod_repository_events

    ensure_mod_repository_events(self).indexChanged.emit(result)
    unique_count = int(
        getattr(result, "unique_guid_count", 0)
        or getattr(result, "unique_guids", 0)
        or 0
    )
    bad_rows = []
    duplicate_rows = []
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        source_root = source.root or ""
        if not source.scan:
            continue
        for item in source.scan.bad_files:
            bad_rows.append(
                [
                    _zipmod_bad_reason(item),
                    _zipmod_bad_file_name(item),
                    _zipmod_bad_path_text(item),
                    source_label,
                    _zipmod_bad_display_path(item, source_root),
                ]
            )
        for item in source.scan.duplicates:
            duplicate_rows.append(
                [
                    getattr(item, "guid", "") or "-",
                    getattr(item, "name", "") or "-",
                    getattr(item, "version", "") or "-",
                    getattr(item, "author", "") or "-",
                    getattr(item, "relative_path", "")
                    or getattr(item, "file_name", "")
                    or "-",
                    source_label,
                ]
            )
    lines = [
        tr("modrepo.render_global_zipmod_index_result.text_8bc3ca2948"),
        "=" * 48,
        tr("modrepo.render_global_zipmod_index_result.text_e46389fcd1", value1=getattr(result, 'cache_path', '') or '-'),
        tr("modrepo.render_global_zipmod_index_result.text_a5c5101378", value1=_stamp(getattr(result, 'updated_at', 0.0))),
        "",
        tr("modrepo.render_global_zipmod_index_result.text_6439154939", value1=result.scanned_sources, value2=result.total_sources),
        tr("modrepo.render_global_zipmod_index_result.text_626189225f", value1=result.total_valid_entries),
        tr("modrepo.render_global_zipmod_index_result.text_f4b5a15f56", value1=unique_count),
        tr("modrepo.render_global_zipmod_index_result.text_4506065561", value1=result.duplicate_count),
        tr("modrepo.render_global_zipmod_index_result.text_5b4ce30bbc", value1=result.bad_file_count),
        "",
    ]
    if bad_rows:
        lines.append(tr("modrepo.render_global_zipmod_index_result.text_8d02b97afb"))
        for reason, _name, _rel, source_label, full_path in bad_rows[:200]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 200:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_4ee77e176a", value1=len(bad_rows) - 200))
        lines.append("")
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        lines.append(f"[{source.source_label}]")
        lines.append(f"source_key：{source.source_key or '-'}")
        lines.append(tr("modrepo.render_zipmod_scan_result.text_c75343a74e", value1=source.root or '-'))
        if source.skipped_reason:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_03ab717f1e", value1=source.skipped_reason))
        elif source.scan:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_410e544bdf"))
            lines.append(
                tr("modrepo.show_global_zipmod_index_status.text_cc5086c7d3", value1=len(source.scan.index), value2=len(source.scan.duplicates), value3=len(source.scan.bad_files))
            )
            for warning in source.scan.warnings[:3]:
                lines.append(tr("modrepo.render_global_zipmod_index_result.text_20584602f1", value1=warning))
        else:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_365aaeb24e"))
        lines.append("")
    lines.extend(_compatibility_report_lines(getattr(result, "compatibility", None)))
    lines.append("")
    if result.warnings:
        lines.append(tr("modrepo.render_global_zipmod_index_result.text_6074578667"))
        for warning in result.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    if duplicate_rows:
        lines.append(tr("modrepo.render_global_zipmod_index_result.text_3c33a78823"))
        for guid, name, version, author, rel, source_label in duplicate_rows[:200]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(
                f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}"
            )
        if len(duplicate_rows) > 200:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_4ee77e176a", value1=len(duplicate_rows) - 200))
        lines.append("")

    lines.append(
        tr("modrepo.render_global_zipmod_index_result.text_2bddfa14cc")
    )
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = None
    self.koi_zipmod_last_label = tr("modrepo.render_global_zipmod_index_result.text_2cfdc5c095")
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    if hasattr(self, "log"):
        self.log(
            tr("modrepo.render_global_zipmod_index_result.text_f2d8a1a322", value1=result.scanned_sources, value2=result.total_sources, value3=unique_count, value4=result.bad_file_count)
        )
    _update_zipmod_author_organize_button_state(self)


def render_zipmod_author_organize_result(self, result):
    _global_zipmod_status_rows(self, force=True)
    summary_lines = [
        tr("modrepo.render_zipmod_author_organize_result.text_db2816295f", value1=getattr(result, 'scanned', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_0a8e802600", value1=getattr(result, 'moved', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_7c5bf967f9", value1=getattr(result, 'recycled_duplicates', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_120b166d7e", value1=getattr(result, 'skipped_existing', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_abcbbca37c", value1=getattr(result, 'skipped_excluded', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_skipped_protected", value1=getattr(result, 'skipped_protected', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_skipped_mixed", value1=getattr(result, 'skipped_mixed', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_skipped_unknown", value1=getattr(result, 'skipped_unknown', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_skipped_unhandled", value1=getattr(result, 'skipped_unhandled', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_2d14e68fcc", value1=getattr(result, 'skipped_missing', 0)),
        tr("modrepo.render_zipmod_author_organize_result.text_58d2896c5a", value1=getattr(result, 'skipped_outside_root', 0)),
        tr(
            "modrepo.render_zipmod_author_organize_result.text_sideloader_cache",
            deleted=len(getattr(result, "sideloader_cache_deleted", []) or []),
            missing=len(getattr(result, "sideloader_cache_missing", []) or []),
        ),
    ]
    lines = [
        tr("modrepo.render_zipmod_author_organize_result.text_12cc516883"),
        "=" * 48,
        *summary_lines,
        "",
    ]
    roots = list(getattr(result, "destination_roots", []) or [])
    if roots:
        lines.append(tr("modrepo.render_zipmod_author_organize_result.text_03c77699b6"))
        for path in roots[:12]:
            lines.append(f"- {path}")
        if len(roots) > 12:
            lines.append(tr("modrepo.render_zipmod_author_organize_result.text_55f47606c1", value1=len(roots) - 12))
        lines.append("")
    warnings = list(getattr(result, "warnings", []) or [])
    errors = list(getattr(result, "errors", []) or [])
    cache_errors = list(getattr(result, "sideloader_cache_errors", []) or [])
    cache_skipped_reason = str(getattr(result, "sideloader_cache_skipped_reason", "") or "")
    if cache_skipped_reason:
        warnings.append(
            tr(
                "modrepo.render_zipmod_author_organize_result.text_sideloader_cache_skipped",
                reason=cache_skipped_reason,
            )
        )
    if cache_errors:
        warnings.extend(
            tr(
                "modrepo.render_zipmod_author_organize_result.text_sideloader_cache_error",
                error=item,
            )
            for item in cache_errors
        )
    if warnings:
        lines.append(tr("modrepo.render_zipmod_author_organize_result.text_3857afe0ca"))
        for item in warnings[:20]:
            lines.append(f"- {item}")
        if len(warnings) > 20:
            lines.append(tr("modrepo.render_zipmod_author_organize_result.text_f8046df3cc", value1=len(warnings) - 20))
        lines.append("")
    if errors:
        lines.append(tr("modrepo.copy_available_mods_from_mod_check_queue.text_60c44c4287"))
        for item in errors[:20]:
            lines.append(f"- {item}")
        if len(errors) > 20:
            lines.append(tr("modrepo.render_zipmod_author_organize_result.text_c1130a089d", value1=len(errors) - 20))
        lines.append("")
    lines.append(
        tr("modrepo.render_zipmod_author_organize_result.text_344300d514")
    )
    _log_zipmod_report(self, lines)
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    _update_zipmod_author_organize_button_state(self)
    if hasattr(self, "log"):
        self.log(
            tr("modrepo.render_zipmod_author_organize_result.text_63b4d2d3c0", value1=getattr(result, 'moved', 0), value2=getattr(result, 'recycled_duplicates', 0), value3=getattr(result, 'skipped_total', 0), value4=len(errors))
        )
    QMessageBox.information(self, tr("modrepo.render_zipmod_author_organize_result.text_12cc516883"), "\n".join(summary_lines))


def show_global_zipmod_index_status(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    _stop_zipmod_preview_timer(self)
    rows = _global_zipmod_status_rows(self, force=True)
    lines = [tr("modrepo.show_global_zipmod_index_status.text_5bb8a784e3"), "=" * 48]
    if not rows:
        lines.append(tr("modrepo.show_global_zipmod_index_status.text_c3293a7051"))
        _set_zipmod_preview_rows(self, [])
    else:
        total_valid = 0
        for row in rows:
            total_valid += int(row.get("total_valid", 0) or 0)
            lines.append(f"[{row.get('source_label') or row.get('source_key')}]")
            lines.append(f"source_key：{row.get('source_key') or '-'}")
            lines.append(tr("modrepo.show_global_zipmod_index_status.text_7500f8aa9d", value1=str(row.get('game') or '-').upper()))
            lines.append(tr("modrepo.render_zipmod_scan_result.text_c75343a74e", value1=row.get('source_root') or '-'))
            lines.append(
                tr("modrepo.show_global_zipmod_index_status.text_cc5086c7d3", value1=row.get('total_valid', 0), value2=row.get('duplicate_count', 0), value3=row.get('bad_file_count', 0))
            )
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_a5c5101378", value1=_stamp(float(row.get('updated_at') or 0))))
            lines.append("")
        lines.append(tr("modrepo.show_global_zipmod_index_status.text_2682ab824a", value1=total_valid))
        lines.append(
            tr("modrepo.show_global_zipmod_index_status.text_ea19aea716")
        )
        lines.append("")
        compatibility_reports = load_global_zipmod_compatibility_status()
        lines.extend(_compatibility_report_lines(compatibility_reports))
        self.koi_zipmod_preview_mode = "global_cache"
        label = getattr(self, "koi_zipmod_preview_info", None)
        if label is not None:
            _set_zipmod_preview_info(
                self,
                tr("modrepo.show_global_zipmod_index_status.text_206e17d627", value1=total_valid),
                tr("modrepo.show_global_zipmod_index_status.text_ae468e2bb6", value1=total_valid),
            )
    _log_zipmod_report(self, lines)
    _update_zipmod_author_organize_button_state(self)
    compatibility_reports = load_global_zipmod_compatibility_status()
    configured_sources = {
        str(item.get("source_key") or ""): str(item.get("root") or "")
        for item in _global_zipmod_sources(self)
    }
    scans: dict[str, object] = {}
    for report in compatibility_reports:
        source_key = str(report.get("source_key") or "")
        if not source_key:
            continue
        if not (
            int(report.get("severe_count", 0) or 0)
            or int(report.get("warning_count", 0) or 0)
            or int(report.get("duplicate_guid_count", 0) or 0)
        ):
            continue
        root = str(report.get("root") or configured_sources.get(source_key) or "")
        try:
            scan = load_global_zipmod_scan(source_key, root or None)
        except Exception:
            scan = None
        if scan is not None:
            scans[source_key] = scan
    show_compatibility_review(self, compatibility_reports, scans)


def render_zipmod_scan_result(self, result, path: str, label: str):
    index, duplicates, bad_files = result.index, result.duplicates, result.bad_files
    bad_rows = [
        [
            _zipmod_bad_reason(item),
            _zipmod_bad_file_name(item),
            _zipmod_bad_path_text(item),
            label,
            _zipmod_bad_display_path(item, path),
        ]
        for item in bad_files
    ]
    duplicate_rows = [
        [
            getattr(item, "guid", "") or "-",
            getattr(item, "name", "") or "-",
            getattr(item, "version", "") or "-",
            getattr(item, "author", "") or "-",
            getattr(item, "relative_path", "") or getattr(item, "file_name", "") or "-",
            label,
        ]
        for item in duplicates
    ]
    lines = [
        tr("modrepo.render_zipmod_scan_result.text_dd0aa5ce7f", value1=label),
        tr("modrepo.render_zipmod_scan_result.text_c75343a74e", value1=path),
        "",
        tr("modrepo.render_zipmod_scan_result.text_cb69811c4c", value1=len(index)),
        tr("modrepo.render_global_zipmod_index_result.text_4506065561", value1=len(duplicates)),
        tr("modrepo.render_zipmod_scan_result.text_716392b016", value1=len(bad_files)),
        "",
    ]
    if bad_rows:
        lines.append(tr("modrepo.render_global_zipmod_index_result.text_8d02b97afb"))
        for reason, _name, _rel, source_label, full_path in bad_rows[:100]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 100:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_4ee77e176a", value1=len(bad_rows) - 100))
        lines.append("")
    if result.warnings:
        lines.extend(result.warnings or [])
        lines.append("")
    if index:
        lines.append(tr("modrepo.render_zipmod_scan_result.text_6341125917"))
        for i, (guid, info) in enumerate(sorted(index.items()), 1):
            if i > 200:
                lines.append(tr("modrepo.render_zipmod_scan_result.text_bc94caedef", value1=len(index) - 200))
                break
            version = f" v{info.version}" if info.version else ""
            author = f" | {info.author}" if info.author else ""
            enabled = tr("modrepo.render_zipmod_scan_result.text_d4e9ca3dd4") if info.enabled else tr("modrepo.render_zipmod_scan_result.text_be70be5a2e")
            assets = (
                tr("modrepo.render_zipmod_scan_result.text_d6769d2c4b", value1=getattr(info, 'assetbundle_count', 0), value2=getattr(info, 'bundle_candidate_count', 0), value3=getattr(info, 'texture_file_count', 0), value4=getattr(info, 'thumbnail_count', 0), value5=getattr(info, 'list_file_count', 0))
            )
            migrations = (
                tr("modrepo.render_zipmod_scan_result.text_1eed9eefa3", value1=len(getattr(info, 'migration_guids', []) or []))
                if getattr(info, "migration_guids", None)
                else ""
            )
            total = (
                tr("modrepo.render_zipmod_scan_result.text_dece0be3ef", value1=getattr(info, 'total_entries', 0))
                if getattr(info, "total_entries", 0)
                else ""
            )
            lines.append(
                f"- {guid} | {info.name}{version}{author} | {enabled}{assets}{total}{migrations} | {info.relative_path}"
            )
        lines.append("")
    if duplicates:
        lines.append(tr("modrepo.render_global_zipmod_index_result.text_3c33a78823"))
        for guid, name, version, author, rel, source_label in duplicate_rows[:100]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(
                f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}"
            )
        if len(duplicate_rows) > 100:
            lines.append(tr("modrepo.render_global_zipmod_index_result.text_4ee77e176a", value1=len(duplicate_rows) - 100))
        lines.append("")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = index
    self.koi_zipmod_last_label = label
    _set_zipmod_preview_rows(self, _preview_rows_from_scan(result, label, ""))
    if hasattr(self, "log"):
        self.log(
            tr("modrepo.render_zipmod_scan_result.text_b7421e2d22", value1=label, value2=len(index), value3=len(bad_files))
        )


def export_zipmod_index(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    index = getattr(self, "koi_zipmod_last_index", None)
    if not index:
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.export_zipmod_index.text_ac1d875877"),
        )
        return
    label = getattr(self, "koi_zipmod_last_label", "mod").replace(" ", "_")
    path, _ = QFileDialog.getSaveFileName(
        self,
        tr("modrepo.export_zipmod_index.text_402e92683a"),
        f"{label}_index.json",
        tr("modrepo.export_zipmod_index.text_151c072032"),
    )
    if not path:
        return
    save_zipmod_index(Path(path), index)
    if hasattr(self, "log"):
        self.log(tr("modrepo.export_zipmod_index.text_00a0e17fe3", value1=path))


def clear_zipmod_cache_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.add_game_character_cards_to_mod_check_queue.text_36f372546a"))
        return
    reply = QMessageBox.question(
        self,
        tr("modrepo.scan.clear"),
        tr("modrepo.clear_zipmod_cache_ui.text_7aa4d96c09"),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    try:
        _reset_zipmod_thumbnail_service(self)
        clear_result = clear_zipmod_cache_detail()
        _set_zipmod_status_cache(self, [])
        self.koi_zipmod_preview_default_rows = []
        self.koi_zipmod_preview_default_total = 0
        _set_zipmod_preview_rows(self, [])
        _show_zipmod_mod_usage_table(self)
        _update_zipmod_author_organize_button_state(self)
        from ui.mod_repository.state import ensure_mod_repository_events

        ensure_mod_repository_events(self).indexChanged.emit(None)
        QMessageBox.information(
            self,
            tr("modrepo.copy_available_mods_from_mod_check_queue.text_33246f6a5e"),
            (
                tr("modrepo.clear_zipmod_cache_ui.text_bd899cc159", value1=clear_result.global_index_count, value2=clear_result.global_source_count, value3=clear_result.manifest_cache_count, value4=clear_result.total_count)
            ),
        )
        if hasattr(self, "log"):
            self.log(
                tr("modrepo.clear_zipmod_cache_ui.text_bf61105fce", value1=clear_result.global_index_count, value2=clear_result.global_source_count, value3=clear_result.manifest_cache_count, value4=clear_result.total_count)
            )
    except Exception as exc:
        QMessageBox.warning(self, tr("modrepo.clear_zipmod_cache_ui.text_640f1248bc"), str(exc))
