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

from core.koi_tools import (
    batch_available_mod_paths,
    copy_batch_available_mods,
    batch_report_to_text,
    build_batch_koi_report,
    save_batch_report_csv,
    save_batch_report_json,
    save_batch_report_text,
)


_COLUMNS = [
    "文件名",
    "类型",
    "名称",
    "依赖",
    "缺失",
    "可补",
    "未找到",
    "状态",
]

_TYPE_LABELS = {
    "character": "人物卡",
    "coordinate": "坐标/服装卡",
    "scene": "场景卡",
    "png": "PNG",
    "unknown": "未知",
    "error": "错误",
}


def setup_koi_batch_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_batch)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_actions, actions_layout = self.create_card("批处理中心")
    hint = QLabel(
        "批量扫描文件夹中的 KK/KKS 人物卡、坐标卡和场景卡，生成识别摘要与本地 Mod 缺失统计。当前阶段只读分析，不做批量写回，不修改卡片或 zipmod。"
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)

    row = QHBoxLayout()
    btn_select = QPushButton("选择扫描目录")
    btn_select.setObjectName("PrimaryActionButton")
    btn_select.clicked.connect(lambda: select_batch_folder(self))
    btn_scan = QPushButton("开始批量扫描")
    btn_scan.clicked.connect(lambda: run_batch_scan(self))
    btn_open = QPushButton("打开目录")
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
    self.koi_batch_recursive_check = QCheckBox("递归扫描子目录")
    self.koi_batch_recursive_check.setChecked(True)
    self.koi_batch_dependency_check = QCheckBox("同时检查本地 Mod 缺失")
    self.koi_batch_dependency_check.setChecked(True)
    option_row.addWidget(QLabel("目标游戏："))
    option_row.addWidget(self.koi_batch_game_combo)
    option_row.addWidget(self.koi_batch_recursive_check)
    option_row.addWidget(self.koi_batch_dependency_check)
    self.koi_batch_filter_combo = QComboBox()
    self.koi_batch_filter_combo.addItem("全部", "all")
    self.koi_batch_filter_combo.addItem("只看缺失 Mod", "missing")
    self.koi_batch_filter_combo.addItem("只看仓库可补", "available")
    self.koi_batch_filter_combo.addItem("只看仓库未找到", "not_found")
    self.koi_batch_filter_combo.addItem("人物卡", "character")
    self.koi_batch_filter_combo.addItem("坐标/服装卡", "coordinate")
    self.koi_batch_filter_combo.addItem("场景卡", "scene")
    self.koi_batch_filter_combo.currentIndexChanged.connect(lambda *_: populate_batch_table(self, getattr(self, "koi_batch_last_report", None)))
    option_row.addWidget(QLabel("筛选："))
    option_row.addWidget(self.koi_batch_filter_combo)
    option_row.addStretch(1)
    actions_layout.addLayout(option_row)

    self.koi_batch_folder_label = QLabel("未选择扫描目录。")
    self.koi_batch_folder_label.setObjectName("ToolHintLabel")
    self.koi_batch_folder_label.setWordWrap(True)
    actions_layout.addWidget(self.koi_batch_folder_label)
    layout.addWidget(group_actions)

    group_exports, exports_layout = self.create_card("报告导出")
    export_row = QHBoxLayout()
    btn_txt = QPushButton("导出 TXT")
    btn_txt.clicked.connect(lambda: export_batch_report(self, "txt"))
    btn_json = QPushButton("导出 JSON")
    btn_json.clicked.connect(lambda: export_batch_report(self, "json"))
    btn_csv = QPushButton("导出 CSV")
    btn_csv.clicked.connect(lambda: export_batch_report(self, "csv"))
    btn_copy_mods = QPushButton("批量复制可补齐 Mod")
    btn_copy_mods.setObjectName("PrimaryActionButton")
    btn_copy_mods.clicked.connect(lambda: copy_batch_available_mods_ui(self))
    btn_open_selected = QPushButton("打开选中文件位置")
    btn_open_selected.clicked.connect(lambda: open_selected_batch_item(self))
    export_row.addWidget(btn_txt)
    export_row.addWidget(btn_json)
    export_row.addWidget(btn_csv)
    export_row.addWidget(btn_copy_mods)
    export_row.addWidget(btn_open_selected)
    export_row.addStretch(1)
    exports_layout.addLayout(export_row)
    layout.addWidget(group_exports)

    group_result, result_layout = self.create_card("批处理结果")
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_batch_summary = QTextEdit()
    self.koi_batch_summary.setReadOnly(True)
    self.koi_batch_summary.setMinimumHeight(120)
    self.koi_batch_summary.setPlaceholderText("批量扫描摘要会显示在这里。")
    result_layout.addWidget(self.koi_batch_summary, 1)

    self.koi_batch_table = QTableWidget(0, len(_COLUMNS))
    self.koi_batch_table.setHorizontalHeaderLabels(_COLUMNS)
    self.koi_batch_table.setAlternatingRowColors(True)
    self.koi_batch_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    self.koi_batch_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    self.koi_batch_table.verticalHeader().setVisible(False)
    self.koi_batch_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for i in range(1, len(_COLUMNS)):
        self.koi_batch_table.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
    self.koi_batch_table.setMinimumHeight(230)
    self.koi_batch_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    result_layout.addWidget(self.koi_batch_table, 2)
    layout.addWidget(group_result, 1)


def select_batch_folder(self):
    folder = QFileDialog.getExistingDirectory(self, "选择批量扫描目录", str(Path.home()))
    if not folder:
        return
    self.koi_batch_folder = folder
    self.koi_batch_folder_label.setText(folder)
    if hasattr(self, "log"):
        self.log(f"[批处理中心] 已选择扫描目录：{folder}")


def open_batch_folder(self):
    folder = str(getattr(self, "koi_batch_folder", "") or "")
    if not folder:
        QMessageBox.information(self, "提示", "请先选择扫描目录。")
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
        QMessageBox.information(self, "提示", "请先选择扫描目录。")
        return
    game = _selected_game(self)
    mods, repo = _paths_from_settings(self, game)
    check_dependencies = bool(getattr(self, "koi_batch_dependency_check", None) and self.koi_batch_dependency_check.isChecked())
    if check_dependencies and not mods:
        ret = QMessageBox.question(
            self,
            "Mods 目录未设置",
            "当前目标游戏 Mods 目录未设置，仍然可以批量识别卡片，但无法判断已安装/缺失 Mod。是否继续？",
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
            self.log(f"[批处理中心] 扫描完成：PNG {report.scanned_files}，卡片 {report.card_files}，缺失 Mod {report.total_missing}。")
    except Exception as exc:
        QMessageBox.warning(self, "批量扫描失败", str(exc))
    finally:
        QApplication.restoreOverrideCursor()


def _summary_text(report) -> str:
    lines = [
        f"目录：{report.root}",
        f"目标游戏：{report.game.upper()} | 递归：{'是' if report.recursive else '否'}",
        f"扫描 PNG：{report.scanned_files}",
        f"识别卡片：{report.card_files} | 人物卡：{report.character_cards} | 坐标/服装卡：{report.coordinate_cards} | 场景卡：{report.scene_cards}",
        f"普通 PNG：{report.ordinary_png} | 未知附加数据：{report.unknown_png} | 错误：{report.error_files}",
        f"所需 Mod：{report.total_required} | 缺失：{report.total_missing} | 仓库可补：{report.total_available} | 仓库未找到：{report.total_not_found}",
        f"游戏 Zipmod 索引：{report.game_zipmod_count} | 仓库 Zipmod 索引：{report.repo_zipmod_count}",
    ]
    if report.warnings:
        lines.append("")
        lines.append("警告：")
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
            _TYPE_LABELS.get(item.file_type, item.file_type),
            item.name or item.nickname or "-",
            str(item.required_count),
            str(item.missing_count),
            str(item.available_count),
            str(item.not_found_count),
            item.status,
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
        QMessageBox.information(self, "提示", "请先在批处理结果里选择一行。")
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
        QMessageBox.information(self, "提示", "请先执行批量扫描。")
        return
    paths = batch_available_mod_paths(report)
    if not paths:
        QMessageBox.information(self, "提示", "当前批处理报告里没有仓库可补齐的 Mod。")
        return
    game = _selected_game(self)
    mods, _repo = _paths_from_settings(self, game)
    if not mods:
        QMessageBox.warning(self, "目标目录未设置", "当前目标游戏 Mods 目录未设置，请先到软件设置里配置 KK/KKS 游戏根目录。")
        return
    reply = QMessageBox.question(
        self,
        "批量复制可补齐 Mod",
        f"将从本地 Mod 仓库复制 {len(paths)} 个唯一 zipmod 到：\n{mods}\n\n不会覆盖同名文件，重名会自动改名。继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    copied, errors = copy_batch_available_mods(report, mods)
    lines = [f"批量复制完成：{copied} 个。", f"目标目录：{mods}"]
    if errors:
        lines.append("")
        lines.append("异常：")
        lines.extend(f"- {err}" for err in errors[:40])
    self.koi_batch_summary.setPlainText("\n".join(lines))
    if hasattr(self, "log"):
        self.log(f"[批处理中心] 批量复制可补齐 Mod 完成：{copied} 个，异常 {len(errors)} 个。")
    if errors:
        QMessageBox.warning(self, "复制完成但有异常", "\n".join(errors[:10]))
    else:
        QMessageBox.information(self, "完成", f"已复制 {copied} 个 Mod。")

def export_batch_report(self, kind: str):
    report = getattr(self, "koi_batch_last_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先执行批量扫描。")
        return
    suffix = {"txt": ".koi_batch_report.txt", "json": ".koi_batch_report.json", "csv": ".koi_batch_report.csv"}.get(kind, ".txt")
    filter_text = {"txt": "文本文件 (*.txt)", "json": "JSON 文件 (*.json)", "csv": "CSV 文件 (*.csv)"}.get(kind, "所有文件 (*.*)")
    default = str(Path(report.root) / (Path(report.root).name + suffix))
    target, _ = QFileDialog.getSaveFileName(self, "导出批处理报告", default, f"{filter_text};;所有文件 (*.*)")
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
            self.log(f"[批处理中心] 已导出批处理报告：{target}")
        QMessageBox.information(self, "完成", f"已导出：\n{target}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", str(exc))
