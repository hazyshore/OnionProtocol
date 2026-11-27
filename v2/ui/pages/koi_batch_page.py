from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QProgressDialog,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)

from app.i18n import tr
from core.koi_tools import (
    batch_available_mod_paths,
    copy_batch_available_mods,
    build_batch_koi_report,
    build_timeline_rename_plan,
    load_timeline_rename_manifest,
    save_batch_report_csv,
    save_batch_report_json,
    save_batch_report_text,
    SceneTimelineInfo,
)
from core.koi_loader.batch_tools import batch_status_label
from ui.pages.koi_timeline_organizer import (
    TimelineOrganizerOptionsDialog,
    TimelineOrganizerWorker,
    latest_timeline_manifest,
)
from ui.resource_browser_v2.browser.operation_backend import sync_completed_file_operation_storage
from ui.resource_browser_v2.browser.operation_dialogs import BulkRenamePreviewDialog
from ui.resource_browser_v2.browser.operation_models import ResourceOperationSyncConfig
from ui.rounded_tables import wrap_table


def _batch_columns() -> list[str]:
    return [tr(f"batch.column.{key}") for key in ("file", "type", "name", "timeline", "required", "missing", "available", "not_found", "status")]

def _batch_type_label(value: str) -> str:
    return tr(f"batch.type.{value}") if value in {"character", "coordinate", "scene", "png", "unknown", "error"} else value


def setup_koi_batch_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_batch)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_actions, actions_layout = self.create_card(tr("batch.title"))
    hint = QLabel(tr("batch.hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)

    row = QHBoxLayout()
    btn_select = QPushButton(tr("batch.select_folder"))
    btn_select.setObjectName("PrimaryActionButton")
    btn_select.clicked.connect(lambda: select_batch_folder(self))
    btn_scan = QPushButton(tr("batch.scan"))
    btn_scan.clicked.connect(lambda: run_batch_scan(self))
    btn_open = QPushButton(tr("batch.open_folder"))
    btn_open.clicked.connect(lambda: open_batch_folder(self))
    row.addWidget(btn_select)
    row.addWidget(btn_scan)
    row.addWidget(btn_open)
    row.addStretch(1)
    actions_layout.addLayout(row)

    option_row = QHBoxLayout()
    self.koi_batch_game_combo = QComboBox()
    self.koi_batch_game_combo.addItem("KK", "kk")
    self.koi_batch_game_combo.addItem("KKS", "kks")
    self.koi_batch_recursive_check = QCheckBox(tr("batch.recursive"))
    self.koi_batch_recursive_check.setChecked(True)
    self.koi_batch_dependency_check = QCheckBox(tr("batch.check_dependencies"))
    self.koi_batch_dependency_check.setChecked(True)
    option_row.addWidget(QLabel(tr("batch.target_game")))
    option_row.addWidget(self.koi_batch_game_combo)
    option_row.addWidget(self.koi_batch_recursive_check)
    option_row.addWidget(self.koi_batch_dependency_check)
    self.koi_batch_filter_combo = QComboBox()
    for key in ("all", "missing", "available", "not_found", "character", "coordinate", "scene", "timeline_static", "timeline_dynamic", "timeline_animation", "timeline_unknown", "timeline_sfx"):
        self.koi_batch_filter_combo.addItem(tr(f"batch.filter.{key}"), key)
    self.koi_batch_filter_combo.currentIndexChanged.connect(lambda *_: populate_batch_table(self, getattr(self, "koi_batch_last_report", None)))
    option_row.addWidget(QLabel(tr("batch.filter.label")))
    option_row.addWidget(self.koi_batch_filter_combo)
    option_row.addStretch(1)
    actions_layout.addLayout(option_row)

    self.koi_batch_folder_label = QLabel(tr("batch.folder.none"))
    self.koi_batch_folder_label.setObjectName("ToolHintLabel")
    self.koi_batch_folder_label.setWordWrap(True)
    actions_layout.addWidget(self.koi_batch_folder_label)
    layout.addWidget(group_actions)

    group_exports, exports_layout = self.create_card(tr("batch.export.title"))
    export_row = QHBoxLayout()
    btn_txt = QPushButton(tr("batch.export.txt"))
    btn_txt.clicked.connect(lambda: export_batch_report(self, "txt"))
    btn_json = QPushButton(tr("batch.export.json"))
    btn_json.clicked.connect(lambda: export_batch_report(self, "json"))
    btn_csv = QPushButton(tr("batch.export.csv"))
    btn_csv.clicked.connect(lambda: export_batch_report(self, "csv"))
    btn_copy_mods = QPushButton(tr("batch.copy_mods"))
    btn_copy_mods.setObjectName("PrimaryActionButton")
    btn_copy_mods.clicked.connect(lambda: copy_batch_available_mods_ui(self))
    btn_open_selected = QPushButton(tr("batch.open_selected"))
    btn_open_selected.clicked.connect(lambda: open_selected_batch_item(self))
    btn_timeline_organize = QPushButton(tr("timeline.organizer.action"))
    btn_timeline_organize.clicked.connect(lambda: organize_batch_timeline(self))
    btn_timeline_undo = QPushButton(tr("timeline.organizer.undo"))
    btn_timeline_undo.clicked.connect(lambda: undo_batch_timeline(self))
    export_row.addWidget(btn_txt)
    export_row.addWidget(btn_json)
    export_row.addWidget(btn_csv)
    export_row.addWidget(btn_copy_mods)
    export_row.addWidget(btn_open_selected)
    export_row.addWidget(btn_timeline_organize)
    export_row.addWidget(btn_timeline_undo)
    export_row.addStretch(1)
    exports_layout.addLayout(export_row)
    layout.addWidget(group_exports)

    group_result, result_layout = self.create_card(tr("batch.result.title"))
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_batch_summary = QTextEdit()
    self.koi_batch_summary.setReadOnly(True)
    self.koi_batch_summary.setMinimumHeight(120)
    self.koi_batch_summary.setPlaceholderText(tr("batch.result.placeholder"))
    result_layout.addWidget(self.koi_batch_summary, 1)

    columns = _batch_columns()
    self.koi_batch_table = QTableWidget(0, len(columns))
    self.koi_batch_table.setHorizontalHeaderLabels(columns)
    self.koi_batch_table.setAlternatingRowColors(True)
    self.koi_batch_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    self.koi_batch_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    self.koi_batch_table.verticalHeader().setVisible(False)
    self.koi_batch_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for i in range(1, len(columns)):
        self.koi_batch_table.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
    self.koi_batch_table.setMinimumHeight(230)
    self.koi_batch_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_batch_table_frame = wrap_table(self.koi_batch_table)
    result_layout.addWidget(self.koi_batch_table_frame, 2)
    layout.addWidget(group_result, 1)


def select_batch_folder(self):
    folder = QFileDialog.getExistingDirectory(self, tr("batch.file.choose_folder"), str(Path.home()))
    if not folder:
        return
    self.koi_batch_folder = folder
    self.koi_batch_folder_label.setText(folder)
    if hasattr(self, "log"):
        self.log(tr("batch.log.folder_selected", path=folder))
    QTimer.singleShot(0, lambda: offer_timeline_recovery(self, folder))


def open_batch_folder(self):
    folder = str(getattr(self, "koi_batch_folder", "") or "")
    if not folder:
        QMessageBox.information(self, tr("common.information"), tr("batch.folder.select_first"))
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def _selected_game(self) -> str:
    combo = getattr(self, "koi_batch_game_combo", None)
    if combo is None:
        return "kk"
    return str(combo.currentData() or "kk")


def _paths_from_settings(self, game: str):
    cfg = getattr(self, "koi_paths", {}) or {}
    return cfg.get(f"{game}_mods", ""), cfg.get("mod_repository", "")


def _all_mod_paths_from_settings(self) -> dict[str, str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    paths: dict[str, str] = {}
    for key in ("kk", "kks"):
        value = str(cfg.get(f"{key}_mods", "") or "").strip()
        if value:
            paths[key] = value
    return paths


def run_batch_scan(self):
    folder = str(getattr(self, "koi_batch_folder", "") or "")
    if not folder:
        QMessageBox.information(self, tr("common.information"), tr("batch.folder.select_first"))
        return
    game = _selected_game(self)
    mods, repo = _paths_from_settings(self, game)
    check_dependencies = bool(getattr(self, "koi_batch_dependency_check", None) and self.koi_batch_dependency_check.isChecked())
    if check_dependencies and not mods:
        ret = QMessageBox.question(
            self,
            tr("batch.mods_missing_title"),
            tr("batch.mods_missing_confirm"),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        report = build_batch_koi_report(
            folder,
            recursive=bool(self.koi_batch_recursive_check.isChecked()),
            game=game,
            game_mods_path=mods,
            game_mods_paths_by_game=_all_mod_paths_from_settings(self),
            repository_path=repo,
            check_dependencies=check_dependencies,
        )
        self.koi_batch_last_report = report
        self.koi_batch_summary.setPlainText(_summary_text(report))
        populate_batch_table(self, report)
        if hasattr(self, "log"):
            self.log(tr("batch.log.scan_completed", png=report.scanned_files, cards=report.card_files, missing=report.total_missing))
    except Exception as exc:
        QMessageBox.warning(self, tr("batch.scan_failed_title"), str(exc))
    finally:
        QApplication.restoreOverrideCursor()


def _summary_text(report) -> str:
    lines = [
        tr("batch.summary.root", value=report.root),
        tr("batch.summary.mode", game=report.game.upper(), recursive=tr("common.yes") if report.recursive else tr("common.no")),
        tr("batch.summary.png", count=report.scanned_files),
        tr("batch.summary.cards", cards=report.card_files, characters=report.character_cards, coordinates=report.coordinate_cards, scenes=report.scene_cards),
        tr(
            "timeline.batch.summary",
            static=report.scene_timeline_static,
            dynamic=report.scene_timeline_dynamic,
            animation=report.scene_timeline_animation,
            unknown=report.scene_timeline_unknown,
            sfx=report.scene_sfx_cards,
        ),
        tr("batch.summary.other", ordinary=report.ordinary_png, unknown=report.unknown_png, errors=report.error_files),
        tr("batch.summary.dependencies", required=report.total_required, missing=report.total_missing, available=report.total_available, not_found=report.total_not_found),
        tr("batch.summary.indexes", game=report.game_zipmod_count, repo=report.repo_zipmod_count),
    ]
    if report.warnings:
        lines.append("")
        lines.append(tr("editor.report.warnings"))
        lines.extend([f"- {warning}" for warning in report.warnings[:20]])
    return "\n".join(lines)


def _batch_item_visible(self, item) -> bool:
    combo = getattr(self, "koi_batch_filter_combo", None)
    mode = str(combo.currentData() if combo else "all")
    if mode == "all":
        return True
    if mode in {"character", "coordinate", "scene"}:
        return item.file_type == mode
    if mode.startswith("timeline_"):
        if item.file_type != "scene":
            return False
        key = mode.removeprefix("timeline_")
        if key == "sfx":
            return bool(item.scene_sfx_detected)
        return item.scene_timeline_classification == key
    if mode == "missing":
        return item.missing_count > 0
    if mode == "available":
        return item.available_count > 0
    if mode == "not_found":
        return item.not_found_count > 0
    return True


def populate_batch_table(self, report):
    table = self.koi_batch_table
    table.setRowCount(0)
    if report is None:
        return
    for item in report.items:
        if not _batch_item_visible(self, item):
            continue
        row = table.rowCount()
        table.insertRow(row)
        values = [
            item.file_name,
            _batch_type_label(item.file_type),
            item.name or item.nickname or "-",
            _batch_timeline_text(item),
            str(item.required_count),
            str(item.missing_count),
            str(item.available_count),
            str(item.not_found_count),
            batch_status_label(item.status),
        ]
        for col, value in enumerate(values):
            cell = QTableWidgetItem(value)
            cell.setToolTip(item.path if col == 0 else value)
            if col == 0:
                cell.setData(Qt.ItemDataRole.UserRole, item.path)
            if col in {4, 5, 6, 7}:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, col, cell)
    table.resizeRowsToContents()


def _batch_timeline_text(item) -> str:
    if item.file_type != "scene":
        return "-"
    label = tr(f"timeline.classification.{item.scene_timeline_classification}")
    if item.scene_timeline_duration_known:
        total = max(0, int(float(item.scene_timeline_duration_seconds or 0.0)))
        label += f" · {total // 60}m{total % 60:02d}"
    if item.scene_sfx_detected:
        label += " · SFX"
    return label


def _timeline_items_for_current_scope(self) -> list[tuple[Path, SceneTimelineInfo]]:
    report = getattr(self, "koi_batch_last_report", None)
    table = getattr(self, "koi_batch_table", None)
    if report is None or table is None:
        return []
    selected_rows = sorted({index.row() for index in table.selectionModel().selectedRows()})
    rows = selected_rows if selected_rows else list(range(table.rowCount()))
    paths: list[str] = []
    for row in rows:
        cell = table.item(row, 0)
        path = str(cell.data(Qt.ItemDataRole.UserRole) if cell else "")
        if path:
            paths.append(path)
    by_path = {str(item.path): item for item in report.items}
    output: list[tuple[Path, SceneTimelineInfo]] = []
    for path in paths:
        item = by_path.get(path)
        if item is None or item.file_type != "scene":
            continue
        output.append(
            (
                Path(path),
                SceneTimelineInfo(
                    classification=item.scene_timeline_classification,
                    timeline_present=item.scene_timeline_present,
                    duration_seconds=item.scene_timeline_duration_seconds,
                    duration_known=item.scene_timeline_duration_known,
                    sfx_detected=item.scene_sfx_detected,
                    classification_confidence=item.scene_timeline_confidence,
                    warnings=list(item.scene_timeline_warnings),
                ),
            )
        )
    return output


def _timeline_organizer_settings(self) -> dict:
    cfg = getattr(self, "koi_paths", {}) or {}
    value = cfg.get("timeline_organizer", {})
    return dict(value) if isinstance(value, dict) else {}


def _save_timeline_organizer_settings(self, options=None, *, manifest: str = "") -> None:
    cfg = getattr(self, "koi_paths", {}) or {}
    bucket = dict(cfg.get("timeline_organizer", {}) or {})
    if options is not None:
        bucket.update(
            {
                "author_mode": options.author_mode,
                "author": options.author,
                "tag_mode": options.tag_mode,
                "tags": list(options.tags),
                "sfx_mode": options.sfx_mode,
                "filename_template": options.filename_template,
            }
        )
    if manifest:
        bucket["last_manifest"] = manifest
    cfg["timeline_organizer"] = bucket
    self.koi_paths = cfg
    if hasattr(self, "save_config"):
        self.save_config()


def organize_batch_timeline(self) -> None:
    report = getattr(self, "koi_batch_last_report", None)
    if report is None:
        QMessageBox.information(self, tr("common.information"), tr("batch.scan_first"))
        return
    items = _timeline_items_for_current_scope(self)
    if not items:
        QMessageBox.information(self, tr("common.information"), tr("timeline.organizer.no_items"))
        return
    dialog = TimelineOrganizerOptionsDialog(saved=_timeline_organizer_settings(self), parent=self)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    options = dialog.options()
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        plan = build_timeline_rename_plan(items, root=report.root, options=options)
    except Exception as exc:
        QMessageBox.warning(self, tr("timeline.organizer.error.title"), str(exc))
        return
    finally:
        QApplication.restoreOverrideCursor()
    ready = [entry for entry in plan.entries if entry.status == "ready"]
    if not ready:
        reasons = "\n".join(f"- {Path(entry.source).name}: {entry.reason}" for entry in plan.entries[:20])
        QMessageBox.information(self, tr("timeline.organizer.preview.title"), tr("timeline.organizer.nothing_to_do", reasons=reasons))
        return
    preview = BulkRenamePreviewDialog(
        [(Path(entry.source), Path(entry.target)) for entry in ready],
        self,
    )
    preview.setWindowTitle(tr("timeline.organizer.preview.title"))
    if preview.exec() != QDialog.DialogCode.Accepted:
        return
    _save_timeline_organizer_settings(self, options)
    _start_timeline_worker(self, plan=plan, mode="apply")


def undo_batch_timeline(self) -> None:
    report = getattr(self, "koi_batch_last_report", None)
    folder = str(getattr(report, "root", "") or getattr(self, "koi_batch_folder", "") or "")
    settings = _timeline_organizer_settings(self)
    configured = Path(str(settings.get("last_manifest", "") or ""))
    manifest = configured if configured.is_file() else latest_timeline_manifest(folder)
    if manifest is None or not manifest.is_file():
        QMessageBox.information(self, tr("common.information"), tr("timeline.organizer.undo.none"))
        return
    reply = QMessageBox.question(
        self,
        tr("timeline.organizer.undo"),
        tr("timeline.organizer.undo.confirm", path=manifest),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    _start_timeline_worker(self, undo_manifest=str(manifest), mode="undo")


def offer_timeline_recovery(self, folder: str) -> None:
    manifest = latest_timeline_manifest(folder)
    if manifest is None:
        return
    try:
        plan = load_timeline_rename_manifest(manifest)
    except Exception:
        return
    if plan.status not in {"prepared", "applying", "rolling_back", "recovery_required"}:
        return
    reply = QMessageBox.question(
        self,
        tr("timeline.organizer.recovery.title"),
        tr("timeline.organizer.recovery.confirm", path=manifest),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply == QMessageBox.StandardButton.Yes:
        _start_timeline_worker(self, recover_manifest=str(manifest), mode="recover")


def _start_timeline_worker(
    self,
    *,
    plan=None,
    undo_manifest: str = "",
    recover_manifest: str = "",
    mode: str,
) -> None:
    if getattr(self, "_timeline_organizer_thread", None) is not None:
        QMessageBox.information(self, tr("common.information"), tr("timeline.organizer.busy"))
        return
    progress = QProgressDialog(tr("timeline.organizer.progress"), tr("common.cancel"), 0, 1, self)
    progress.setWindowTitle(tr("timeline.organizer.progress.title"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    thread = QThread(self)
    worker = TimelineOrganizerWorker(
        plan=plan,
        undo_manifest=undo_manifest,
        recover_manifest=recover_manifest,
    )
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.ready.connect(lambda total: progress.setMaximum(max(1, total)))
    worker.progress.connect(lambda done, total, text: _update_timeline_progress(progress, done, total, text))
    progress.canceled.connect(worker.cancel)
    worker.finished.connect(lambda result: _finish_timeline_worker(self, result, mode, progress))
    worker.finished.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    self._timeline_organizer_thread = thread
    self._timeline_organizer_worker = worker
    thread.start()


def _update_timeline_progress(progress, done: int, total: int, text: str) -> None:
    progress.setMaximum(max(1, total))
    progress.setValue(min(done, max(1, total)))
    progress.setLabelText(tr("timeline.organizer.progress.item", value=text))


def _operation_sync_config(self) -> ResourceOperationSyncConfig:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots = tuple(
        str(cfg.get(key) or "")
        for key in ("kk_scene", "kks_scene")
        if str(cfg.get(key) or "").strip()
    )
    report = getattr(self, "koi_batch_last_report", None)
    folder = str(getattr(report, "root", "") or getattr(self, "koi_batch_folder", "") or "")
    return ResourceOperationSyncConfig(
        folder=folder,
        cache_base=str(cfg.get("resource_browser_cache_dir", "") or ""),
        index_roots=roots,
    )


def _finish_timeline_worker(self, result, mode: str, progress) -> None:
    progress.close()
    self._timeline_organizer_thread = None
    self._timeline_organizer_worker = None
    sync_errors: list[str] = []
    if result.completed:
        config = _operation_sync_config(self)
        for item in result.completed:
            synced = sync_completed_file_operation_storage(
                config,
                item.get("source", ""),
                item.get("target", ""),
                is_dir=False,
                mode="move",
            )
            sync_errors.extend(synced.errors)
    if result.manifest_path:
        _save_timeline_organizer_settings(self, manifest=result.manifest_path)
    errors = [*result.errors, *sync_errors]
    message = tr(
        "timeline.organizer.result",
        completed=len(result.completed),
        skipped=len(result.skipped),
        errors=len(errors),
    )
    if result.rolled_back:
        message += "\n" + tr("timeline.organizer.result.rolled_back")
    if errors:
        message += "\n\n" + "\n".join(f"- {value}" for value in errors[:12])
        QMessageBox.warning(self, tr("timeline.organizer.result.title"), message)
    else:
        QMessageBox.information(self, tr("timeline.organizer.result.title"), message)
    if hasattr(self, "log"):
        self.log(f"[Timeline] {mode}: {message}")
    if result.completed or result.rolled_back:
        QTimer.singleShot(0, lambda: run_batch_scan(self))


def open_selected_batch_item(self):
    table = getattr(self, "koi_batch_table", None)
    if not table or table.currentRow() < 0:
        QMessageBox.information(self, tr("common.information"), tr("batch.select_row"))
        return
    cell = table.item(table.currentRow(), 0)
    path = cell.data(Qt.ItemDataRole.UserRole) if cell else ""
    if not path:
        return
    target = Path(path)
    if target.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))


def copy_batch_available_mods_ui(self):
    report = getattr(self, "koi_batch_last_report", None)
    if report is None:
        QMessageBox.information(self, tr("common.information"), tr("batch.scan_first"))
        return
    paths = batch_available_mod_paths(report)
    if not paths:
        QMessageBox.information(self, tr("common.information"), tr("batch.no_available_mods"))
        return
    game = _selected_game(self)
    mods, _repo = _paths_from_settings(self, game)
    if not mods:
        QMessageBox.warning(self, tr("batch.target_missing_title"), tr("batch.target_missing"))
        return
    reply = QMessageBox.question(
        self,
        tr("batch.copy_mods"),
        tr("batch.copy_confirm", count=len(paths), path=mods),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    copied, errors = copy_batch_available_mods(report, mods)
    lines = [tr("batch.copy_completed", count=copied), tr("batch.target_path", path=mods)]
    if errors:
        lines.append("")
        lines.append(tr("batch.errors"))
        lines.extend(f"- {err}" for err in errors[:40])
    self.koi_batch_summary.setPlainText("\n".join(lines))
    if hasattr(self, "log"):
        self.log(tr("batch.log.copy_completed", copied=copied, errors=len(errors)))
    if errors:
        QMessageBox.warning(self, tr("batch.copy_issues_title"), "\n".join(errors[:10]))
    else:
        QMessageBox.information(self, tr("common.completed"), tr("batch.copied", count=copied))

def export_batch_report(self, kind: str):
    report = getattr(self, "koi_batch_last_report", None)
    if report is None:
        QMessageBox.information(self, tr("common.information"), tr("batch.scan_first"))
        return
    suffix = {"txt": ".koi_batch_report.txt", "json": ".koi_batch_report.json", "csv": ".koi_batch_report.csv"}.get(kind, ".txt")
    filter_text = tr(f"batch.file.{kind}_filter") if kind in {"txt", "json", "csv"} else tr("common.all_files_filter")
    default = str(Path(report.root) / (Path(report.root).name + suffix))
    target, _ = QFileDialog.getSaveFileName(self, tr("batch.export.dialog_title"), default, f"{filter_text};;{tr('common.all_files_filter')}")
    if not target:
        return
    try:
        if kind == "json":
            save_batch_report_json(target, report)
        elif kind == "csv":
            save_batch_report_csv(target, report)
        else:
            save_batch_report_text(target, report)
        if hasattr(self, "log"):
            self.log(tr("batch.log.exported", path=target))
        QMessageBox.information(self, tr("common.completed"), tr("batch.exported", path=target))
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.export.failed_title"), str(exc))
