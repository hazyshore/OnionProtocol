from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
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
    batch_report_to_text,
    build_batch_koi_report,
    save_batch_report_csv,
    save_batch_report_json,
    save_batch_report_text,
)
from core.koi_loader.batch_tools import batch_status_label


def _batch_columns() -> list[str]:
    return [tr(f"batch.column.{key}") for key in ("file", "type", "name", "required", "missing", "available", "not_found", "status")]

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
    for key in ("all", "missing", "available", "not_found", "character", "coordinate", "scene"):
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
    export_row.addWidget(btn_txt)
    export_row.addWidget(btn_json)
    export_row.addWidget(btn_csv)
    export_row.addWidget(btn_copy_mods)
    export_row.addWidget(btn_open_selected)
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
    result_layout.addWidget(self.koi_batch_table, 2)
    layout.addWidget(group_result, 1)


def select_batch_folder(self):
    folder = QFileDialog.getExistingDirectory(self, tr("batch.file.choose_folder"), str(Path.home()))
    if not folder:
        return
    self.koi_batch_folder = folder
    self.koi_batch_folder_label.setText(folder)
    if hasattr(self, "log"):
        self.log(tr("batch.log.folder_selected", path=folder))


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
            if col in {3, 4, 5, 6}:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, col, cell)
    table.resizeRowsToContents()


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
