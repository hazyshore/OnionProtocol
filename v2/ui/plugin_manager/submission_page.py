from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from core.koi_loader.plugin_cloud_catalog import normalize_plugin_cloud_config
from core.koi_loader.plugin_submission import (
    PluginUploadBatch,
    PluginUploadBatchReceipt,
    discard_plugin_upload_batch,
    get_plugin_submission_capabilities,
    infer_plugin_submission_source_game,
    prepare_plugin_upload_directory,
    submit_plugin_upload_batch,
)


class PluginSubmissionWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(str, object)
    failed = Signal(str, str, str)

    def __init__(self, action: str, payload: dict) -> None:
        super().__init__()
        self.action = action
        self.payload = payload
        self.cancelled = False

    @Slot()
    def run(self) -> None:
        try:
            config = normalize_plugin_cloud_config(self.payload.get("cloud_config"))
            if self.action == "capabilities":
                result = get_plugin_submission_capabilities(config)
            elif self.action == "prepare":
                result = prepare_plugin_upload_directory(
                    self.payload["source"],
                    self.payload["game"],
                    progress_callback=lambda current, total, label: self.progress.emit(current, total, label),
                    cancel_check=lambda: self.cancelled,
                )
            elif self.action == "submit":
                result = submit_plugin_upload_batch(
                    config,
                    self.payload["batch"],
                    progress_callback=lambda current, total, label: self.progress.emit(current, total, label),
                    cancel_check=lambda: self.cancelled,
                )
            else:
                raise RuntimeError("unsupported submission action")
            self.finished.emit(self.action, result)
        except Exception as exc:
            self.failed.emit(self.action, str(getattr(exc, "code", "submission_failed")), str(exc))

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True


class _SubmissionUiBridge(QObject):
    def __init__(self, window, thread: QThread, progress: QProgressDialog | None) -> None:
        super().__init__(window)
        self.window = window
        self.thread = thread
        self.progress = progress

    @Slot(int, int, str)
    def progress_changed(self, current: int, total: int, label: str) -> None:
        if self.progress is None:
            return
        maximum = max(1, int(total))
        self.progress.setMaximum(maximum)
        self.progress.setValue(min(maximum, max(0, int(current))))
        key = f"plugin.submission.progress.{label}"
        self.progress.setLabelText(tr(key))

    @Slot(str, object)
    def task_finished(self, action: str, result) -> None:
        _finish_submission_task(self.window, action, result, self.progress)

    @Slot(str, str, str)
    def task_failed(self, action: str, code: str, detail: str) -> None:
        _fail_submission_task(self.window, action, code, detail, self.progress)

    @Slot()
    def thread_finished(self) -> None:
        _clear_submission_thread(self.window, self.thread, self)


def build_plugin_submission_tab(window) -> QWidget:
    self = window
    self.plugin_submission_draft = None
    self.plugin_submission_thread = None
    self.plugin_submission_worker = None
    self.plugin_submission_bridge = None
    self.plugin_submission_active_action = ""
    self.plugin_submission_capabilities_checked = False
    self.plugin_submission_enabled = False
    page = QWidget(self.plugin_tabs)
    page.setObjectName("PluginSubmissionPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.setSpacing(8)

    status_row = QHBoxLayout()
    self.plugin_submission_status = QLabel(tr("plugin.submission.not_checked"), page)
    self.plugin_submission_status.setObjectName("ToolHintLabel")
    self.plugin_submission_status.setWordWrap(True)
    self.plugin_submission_recheck = QPushButton(tr("plugin.submission.recheck"), page)
    self.plugin_submission_recheck.clicked.connect(lambda: refresh_plugin_submission_capabilities(self))
    status_row.addWidget(self.plugin_submission_status, 1)
    status_row.addWidget(self.plugin_submission_recheck)
    layout.addLayout(status_row)

    source_row = QHBoxLayout()
    self.plugin_submission_source = QLineEdit(page)
    self.plugin_submission_source.setReadOnly(True)
    self.plugin_submission_source.setPlaceholderText(tr("plugin.submission.source_placeholder"))
    self.plugin_submission_choose_directory = QPushButton(tr("plugin.submission.choose_directory"), page)
    self.plugin_submission_choose_directory.clicked.connect(lambda: _choose_submission_directory(self))
    source_row.addWidget(self.plugin_submission_source, 1)
    source_row.addWidget(self.plugin_submission_choose_directory)
    layout.addLayout(source_row)

    self.plugin_submission_detail = QTextEdit(page)
    self.plugin_submission_detail.setReadOnly(True)
    self.plugin_submission_detail.setPlaceholderText(tr("plugin.submission.detail_empty"))
    layout.addWidget(self.plugin_submission_detail, 1)

    self.plugin_submission_agreement = QCheckBox(tr("plugin.submission.agreement"), page)
    self.plugin_submission_agreement.setEnabled(False)
    self.plugin_submission_agreement.toggled.connect(lambda _checked: _update_submission_controls(self))
    layout.addWidget(self.plugin_submission_agreement)

    actions = QHBoxLayout()
    actions.addStretch()
    self.plugin_submission_submit = QPushButton(tr("plugin.submission.submit"), page)
    self.plugin_submission_submit.setObjectName("PrimaryActionButton")
    self.plugin_submission_submit.setEnabled(False)
    self.plugin_submission_submit.clicked.connect(lambda: _confirm_submission(self))
    actions.addWidget(self.plugin_submission_submit)
    layout.addLayout(actions)
    _update_submission_controls(self)
    return page


def plugin_submission_tab_activated(window) -> None:
    if getattr(window, "plugin_submission_capabilities_checked", False):
        return
    if getattr(window, "plugin_submission_thread", None) is not None:
        return
    window.plugin_submission_status.setText(tr("plugin.submission.checking"))
    _start_submission_task(window, "capabilities", {"cloud_config": _cloud_config(window)}, progress=False)


def refresh_plugin_submission_capabilities(window) -> None:
    if getattr(window, "plugin_submission_thread", None) is not None:
        return
    window.plugin_submission_capabilities_checked = False
    window.plugin_submission_status.setText(tr("plugin.submission.checking"))
    _start_submission_task(window, "capabilities", {"cloud_config": _cloud_config(window)}, progress=False)


def invalidate_plugin_submission_draft(window) -> None:
    batch = getattr(window, "plugin_submission_draft", None)
    if batch is not None and getattr(window, "plugin_submission_active_action", "") != "submit":
        discard_plugin_upload_batch(batch)
        window.plugin_submission_draft = None
        if hasattr(window, "plugin_submission_source"):
            window.plugin_submission_source.clear()
            window.plugin_submission_detail.clear()
            window.plugin_submission_agreement.setChecked(False)
            window.plugin_submission_agreement.setEnabled(False)
            window.plugin_submission_status.setText(
                tr("plugin.submission.ready") if getattr(window, "plugin_submission_enabled", False)
                else tr("plugin.submission.unavailable")
            )
            _update_submission_controls(window)


def cleanup_plugin_submission(window) -> None:
    discard_plugin_upload_batch(getattr(window, "plugin_submission_draft", None))
    window.plugin_submission_draft = None


def _choose_submission_directory(window) -> None:
    path = QFileDialog.getExistingDirectory(window, tr("plugin.submission.choose_directory"))
    if path:
        _prepare_submission_source(window, path)


def _prepare_submission_source(window, path: str) -> None:
    if getattr(window, "plugin_submission_thread", None) is not None:
        return
    invalidate_plugin_submission_draft(window)
    window.plugin_submission_source.setText(str(Path(path)))
    window.plugin_submission_detail.setPlainText(tr("plugin.submission.preparing"))
    window.plugin_submission_agreement.setChecked(False)
    window.plugin_submission_agreement.setEnabled(False)
    selected_game = str(window.plugin_game_combo.currentData() or "kk")
    detected_game = infer_plugin_submission_source_game(
        path,
        getattr(window, "koi_paths", {}) or {},
        selected_game,
    )
    detected_index = window.plugin_game_combo.findData(detected_game)
    if detected_index >= 0 and detected_game != selected_game:
        window.plugin_game_combo.setCurrentIndex(detected_index)
    _start_submission_task(window, "prepare", {
        "cloud_config": _cloud_config(window),
        "source": path,
        "game": str(window.plugin_game_combo.currentData() or detected_game),
    }, progress=True)


def _confirm_submission(window) -> None:
    batch = getattr(window, "plugin_submission_draft", None)
    game = str(window.plugin_game_combo.currentData() or "kk")
    if not isinstance(batch, PluginUploadBatch) or batch.game != game:
        invalidate_plugin_submission_draft(window)
        return
    if not getattr(window, "plugin_submission_enabled", False) or not window.plugin_submission_agreement.isChecked():
        return
    answer = QMessageBox.question(
        window,
        tr("plugin.submission.title"),
        tr(
            "plugin.submission.confirm",
            value1=len(batch.drafts),
            value2=_format_size(batch.size),
        ),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return
    _start_submission_task(window, "submit", {
        "cloud_config": _cloud_config(window),
        "batch": batch,
    }, progress=True)


def _start_submission_task(window, action: str, payload: dict, *, progress: bool) -> None:
    if getattr(window, "plugin_submission_thread", None) is not None:
        return
    dialog = None
    if progress:
        dialog = QProgressDialog(tr("plugin.submission.working"), tr("common.cancel"), 0, 100, window)
        dialog.setWindowTitle(tr("plugin.submission.title"))
        dialog.setAutoClose(False)
        dialog.setValue(0)
        dialog.show()
    thread = QThread(window)
    worker = PluginSubmissionWorker(action, payload)
    worker.moveToThread(thread)
    bridge = _SubmissionUiBridge(window, thread, dialog)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.progress_changed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.task_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.task_failed, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.thread_finished, Qt.ConnectionType.QueuedConnection)
    if dialog:
        dialog.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    window.plugin_submission_thread = thread
    window.plugin_submission_worker = worker
    window.plugin_submission_bridge = bridge
    window.plugin_submission_active_action = action
    if action in {"prepare", "submit"}:
        window.plugin_game_combo.setEnabled(False)
    _update_submission_controls(window)
    thread.start()


def _finish_submission_task(window, action: str, result, progress: QProgressDialog | None) -> None:
    if progress:
        progress.close()
    if action == "capabilities":
        window.plugin_submission_capabilities_checked = True
        window.plugin_submission_enabled = bool(result.get("submissions", False))
        window.plugin_submission_status.setText(
            tr("plugin.submission.ready") if window.plugin_submission_enabled
            else tr("plugin.submission.unavailable")
        )
    elif action == "prepare":
        if not isinstance(result, PluginUploadBatch):
            return
        game = str(window.plugin_game_combo.currentData() or "kk")
        if result.game != game:
            discard_plugin_upload_batch(result)
            window.plugin_submission_status.setText(tr("plugin.submission.game_changed"))
            return
        discard_plugin_upload_batch(getattr(window, "plugin_submission_draft", None))
        window.plugin_submission_draft = result
        window.plugin_submission_agreement.setEnabled(True)
        window.plugin_submission_status.setText(
            tr("plugin.submission.ready") if window.plugin_submission_enabled
            else tr("plugin.submission.unavailable")
        )
        window.plugin_submission_detail.setPlainText(_batch_detail(result))
    elif action == "submit" and isinstance(result, PluginUploadBatchReceipt):
        cleanup_plugin_submission(window)
        window.plugin_submission_source.clear()
        window.plugin_submission_detail.clear()
        window.plugin_submission_agreement.setChecked(False)
        window.plugin_submission_agreement.setEnabled(False)
        _show_submission_receipt(window, result)
    _update_submission_controls(window)


def _fail_submission_task(window, action: str, code: str, detail: str, progress: QProgressDialog | None) -> None:
    if progress:
        progress.close()
    if action == "capabilities":
        window.plugin_submission_capabilities_checked = True
        window.plugin_submission_enabled = False
        window.plugin_submission_status.setText(tr("plugin.submission.unavailable"))
    elif code != "cancelled":
        aliases = {
            "submissions_disabled": "plugin.submission.unavailable",
            "submission_request_conflict": "plugin.submission.error.submission_draft_changed",
            "submission_complete_mismatch": "plugin.submission.error.submission_draft_changed",
            "submission_already_completed": "plugin.submission.error.submission_not_accepted",
            "submission_not_found": "plugin.submission.error.submission_not_accepted",
            "submission_storage_unavailable": "plugin.submission.error.submission_upload_network",
            "submission_object_unavailable": "plugin.submission.error.submission_upload_network",
            "submission_size_mismatch": "plugin.submission.error.submission_draft_changed",
            "submission_hash_mismatch": "plugin.submission.error.submission_draft_changed",
            "submission_manifest_invalid": "plugin.submission.error.submission_prepare_failed",
            "submission_manifest_mismatch": "plugin.submission.error.submission_prepare_failed",
            "submission_file_missing": "plugin.submission.error.submission_prepare_failed",
            "submission_file_invalid": "plugin.submission.error.submission_prepare_failed",
            "submission_file_size_mismatch": "plugin.submission.error.submission_prepare_failed",
            "submission_file_hash_mismatch": "plugin.submission.error.submission_prepare_failed",
            "submission_unlisted_file": "plugin.submission.error.submission_prepare_failed",
        }
        key = aliases.get(code, f"plugin.submission.error.{code}")
        message = tr(key)
        if message == f"[[{key}]]":
            message = code
        if detail and detail != code:
            message += f"\n\n{detail}"
        QMessageBox.warning(window, tr("plugin.submission.title"), message)
    if action == "prepare":
        window.plugin_submission_detail.clear()
        window.plugin_submission_agreement.setEnabled(False)
    _update_submission_controls(window)


def _clear_submission_thread(window, thread: QThread, bridge=None) -> None:
    if getattr(window, "plugin_submission_thread", None) is thread:
        action = getattr(window, "plugin_submission_active_action", "")
        window.plugin_submission_thread = None
        window.plugin_submission_worker = None
        window.plugin_submission_bridge = None
        window.plugin_submission_active_action = ""
        if action in {"prepare", "submit"}:
            window.plugin_game_combo.setEnabled(True)
        _update_submission_controls(window)
    thread.deleteLater()
    if bridge:
        bridge.deleteLater()


def _update_submission_controls(window) -> None:
    if not hasattr(window, "plugin_submission_submit"):
        return
    busy = getattr(window, "plugin_submission_thread", None) is not None
    batch = getattr(window, "plugin_submission_draft", None)
    game = str(window.plugin_game_combo.currentData() or "kk")
    window.plugin_submission_choose_directory.setEnabled(not busy)
    window.plugin_submission_recheck.setEnabled(not busy)
    window.plugin_submission_submit.setEnabled(
        not busy
        and bool(getattr(window, "plugin_submission_enabled", False))
        and isinstance(batch, PluginUploadBatch)
        and batch.game == game
        and bool(batch.drafts)
        and window.plugin_submission_agreement.isChecked()
    )


def _batch_detail(batch: PluginUploadBatch) -> str:
    lines = [
        f"{tr('plugin.submission.game')}: {batch.game.upper()}",
        f"{tr('plugin.submission.source_kind')}: {tr('plugin.submission.kind.directory')}",
        f"{tr('plugin.submission.detected_count')}: {len(batch.drafts)}",
        f"{tr('plugin.submission.bundle_size')}: {_format_size(batch.size)}",
        "",
    ]
    for draft in batch.drafts:
        scan = draft.scan
        name = next(iter(scan.names), draft.original_name)
        version = next(iter(scan.versions), "-")
        lines.append(f"• [{draft.game.upper()}] {name}  {version}")
        lines.append(f"  GUID: {', '.join(scan.guids) or '-'}")
    if batch.local_duplicates:
        lines.extend(("", tr("plugin.submission.local_duplicates")))
        lines.extend(f"- {value}" for value in batch.local_duplicates)
    if batch.ignored_files:
        lines.extend(("", tr("plugin.submission.ignored_files")))
        lines.extend(f"- {value}" for value in batch.ignored_files)
    return "\n".join(lines)


def _show_submission_receipt(window, receipt: PluginUploadBatchReceipt) -> None:
    dialog = QDialog(window)
    dialog.setWindowTitle(tr("plugin.submission.completed"))
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(
        tr(
            "plugin.submission.receipt_hint",
            value1=len(receipt.uploaded),
            value2=len(receipt.skipped),
        ),
        dialog,
    ))
    ids = "\n".join(item.submission_id for item in receipt.uploaded)
    value = QTextEdit(dialog)
    value.setReadOnly(True)
    value.setPlainText(ids or tr("plugin.submission.all_skipped"))
    value.setObjectName("ValueLineEdit")
    layout.addWidget(value)
    buttons = QHBoxLayout()
    copy_button = QPushButton(tr("plugin.submission.copy_id"), dialog)
    close_button = QPushButton(tr("common.close"), dialog)
    copy_button.clicked.connect(lambda: QApplication.clipboard().setText(ids))
    close_button.clicked.connect(dialog.accept)
    buttons.addStretch()
    buttons.addWidget(copy_button)
    buttons.addWidget(close_button)
    layout.addLayout(buttons)
    dialog.exec()


def _cloud_config(window) -> dict[str, object]:
    paths = getattr(window, "koi_paths", {}) or {}
    return dict(paths.get("plugin_cloud") or {}) if isinstance(paths.get("plugin_cloud"), dict) else {}


def _format_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(value)


__all__ = [
    "PluginSubmissionWorker",
    "build_plugin_submission_tab",
    "cleanup_plugin_submission",
    "invalidate_plugin_submission_draft",
    "plugin_submission_tab_activated",
    "refresh_plugin_submission_capabilities",
]
