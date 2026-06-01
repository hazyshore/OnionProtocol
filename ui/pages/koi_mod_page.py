from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QComboBox,
    QTextEdit,
    QVBoxLayout,
    QSizePolicy,
)

from core.koi_tools import analyze_card_mod_dependencies, copy_files_preserve_names
from core.koi_loader.zipmod_cache import lookup_zipmod_info
from core.koi_loader.dependency_analysis import dependency_resolution_note, dependency_source_label


def _set_path_line(line: QLineEdit, placeholder: str):
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)


def setup_koi_mod_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_mod)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_input, input_layout = self.create_card("选择待检查卡片")
    hint = QLabel("第三阶段使用结构化依赖分析：优先解析 KKEx / Universal Auto Resolver，失败时再退回轻量 GUID 扫描。仍只做本地检查，不做云端下载。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    input_layout.addWidget(hint)

    row_file = QHBoxLayout()
    self.koi_mod_card_line = QLineEdit()
    _set_path_line(self.koi_mod_card_line, "请选择 .png 卡片")
    btn_card = QPushButton("选择卡片")
    btn_card.clicked.connect(lambda: choose_mod_card(self))
    row_file.addWidget(self.koi_mod_card_line, 1)
    row_file.addWidget(btn_card)
    input_layout.addLayout(row_file)

    row_target = QHBoxLayout()
    self.koi_mod_game_combo = QComboBox()
    self.koi_mod_game_combo.setObjectName("ValueComboBox")
    self.koi_mod_game_combo.addItem("检查 KK Mods", "kk")
    self.koi_mod_game_combo.addItem("检查 KKS Mods", "kks")
    btn_check = QPushButton("开始检查")
    btn_check.setObjectName("PrimaryActionButton")
    btn_check.clicked.connect(lambda: run_mod_check(self))
    row_target.addWidget(self.koi_mod_game_combo, 1)
    row_target.addWidget(btn_check)
    input_layout.addLayout(row_target)
    layout.addWidget(group_input)

    group_result, result_layout = self.create_card("缺失 Mod 报告")
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_mod_result = QTextEdit()
    self.koi_mod_result.setReadOnly(True)
    self.koi_mod_result.setMinimumHeight(140)
    self.koi_mod_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_mod_result.setPlaceholderText("检查结果会显示在这里。")
    result_layout.addWidget(self.koi_mod_result)
    row_actions = QHBoxLayout()
    btn_copy = QPushButton("复制可补齐 Mod")
    btn_copy.clicked.connect(lambda: copy_available_missing_mods(self))
    btn_export = QPushButton("导出报告")
    btn_export.clicked.connect(lambda: export_mod_report(self))
    btn_open_mods = QPushButton("打开 Mods 目录")
    btn_open_mods.clicked.connect(lambda: open_current_mods_dir(self))
    row_actions.addWidget(btn_copy)
    row_actions.addWidget(btn_export)
    row_actions.addWidget(btn_open_mods)
    row_actions.addStretch(1)
    result_layout.addLayout(row_actions)
    layout.addWidget(group_result, 1)


def choose_mod_card(self):
    path, _ = QFileDialog.getOpenFileName(self, "选择 KK/KKS 卡片", "", "PNG 卡片 (*.png);;所有文件 (*.*)")
    if path:
        self.koi_mod_card_line.setText(path)


def _paths_for_current_game(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    game = self.koi_mod_game_combo.currentData() if hasattr(self, "koi_mod_game_combo") else "kk"
    mods_path = cfg.get(f"{game}_mods", "")
    return game, mods_path, cfg.get("mod_repository", "")


def _format_req(req):
    parts = [req.guid]
    if req.source:
        parts.append(f"来源：{dependency_source_label(req.source)}")
    detail = []
    if req.slot:
        detail.append(f"Slot={req.slot}")
    local_slot = getattr(req, "local_slot", "")
    if local_slot:
        detail.append(f"LocalSlot={local_slot}")
    if req.category:
        detail.append(f"Category={req.category}")
    if req.property_name:
        detail.append(f"Property={req.property_name}")
    ext_id = getattr(req, "ext_id", "")
    if ext_id:
        detail.append(f"ExtID={ext_id}")
    if detail:
        parts.append(" / ".join(detail))
    return " | ".join(parts)


def run_mod_check(self):
    card = self.koi_mod_card_line.text().strip()
    if not card or not Path(card).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效卡片。")
        return
    game, mods_path, repo_path = _paths_for_current_game(self)
    if not mods_path:
        QMessageBox.warning(self, "提示", "游戏 Mods 目录未设置，请先到软件设置里选择游戏根目录。")
        return

    report = analyze_card_mod_dependencies(card, mods_path, repo_path, game=game)

    lines = []
    lines.append(f"卡片：{report.card_path}")
    lines.append(f"检查目标：{report.game.upper()}")
    lines.append(f"游戏 Mods：{report.game_mods_path}")
    lines.append(f"Mod 仓库：{report.repository_path or '未设置'}")
    lines.append("")
    lines.append(f"OnionKoiLoader 提取 GUID：{len(report.required)}")
    lines.append(f"游戏已安装：{len(report.installed)}")
    lines.append(f"游戏缺失：{len(report.missing)}")
    lines.append(f"仓库可补齐：{len(report.available)}")
    lines.append(f"仓库未找到：{len(report.not_found)}")
    lines.append("")

    if report.available:
        lines.append("仓库可补齐：")
        for req in report.available:
            info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
            name = info.name if info else "未知"
            rel = info.relative_path if info else ""
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {name} | {rel}{note_text}")
        lines.append("")
    if report.not_found:
        lines.append("仓库未找到：")
        for req in report.not_found:
            lines.append(f"- {_format_req(req)}")
        lines.append("")
    if report.installed:
        lines.append("已安装：")
        for req in report.installed[:120]:
            info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {info.name if info else '未知'}{note_text}")
        if len(report.installed) > 120:
            lines.append(f"... 已安装列表过长，剩余 {len(report.installed) - 120} 项已省略")
        lines.append("")

    source_count = {}
    for req in report.required:
        source_count[req.source] = source_count.get(req.source, 0) + 1
    if source_count:
        lines.append("解析来源统计：")
        for source, count in sorted(source_count.items(), key=lambda item: item[0]):
            lines.append(f"- {source or 'unknown'}：{count}")
        lines.append("")

    if report.game_duplicates or report.repo_duplicates or report.game_bad_files or report.repo_bad_files or report.warnings:
        lines.append("扫描提示：")
        if report.game_duplicates:
            lines.append(f"- 游戏 Mods 重复 GUID：{len(report.game_duplicates)}")
        if report.repo_duplicates:
            lines.append(f"- Mod 仓库重复 GUID：{len(report.repo_duplicates)}")
        if report.game_bad_files:
            lines.append(f"- 游戏 Mods 无法读取 manifest：{len(report.game_bad_files)}")
        if report.repo_bad_files:
            lines.append(f"- Mod 仓库无法读取 manifest：{len(report.repo_bad_files)}")
        for item in report.warnings:
            lines.append(f"- {item}")

    self.koi_mod_result.setPlainText("\n".join(lines))
    self.koi_mod_last_result = report
    if hasattr(self, "log"):
        self.log(f"[Mod 缺失检查] 所需 {len(report.required)}，缺失 {len(report.missing)}，仓库可补齐 {len(report.available)}。")


def copy_available_missing_mods(self):
    report = getattr(self, "koi_mod_last_result", None)
    if not report:
        QMessageBox.information(self, "提示", "请先运行一次缺失检查。")
        return
    if not report.available:
        QMessageBox.information(self, "提示", "没有可从仓库补齐的 Mod。")
        return
    if QMessageBox.question(self, "确认复制", f"将复制 {len(report.available)} 个 zipmod 到：\n{report.game_mods_path}\n\n不会覆盖同名文件。是否继续？") != QMessageBox.StandardButton.Yes:
        return
    files = []
    for req in report.available:
        resolution = report.resolution_for(req.guid) if hasattr(report, "resolution_for") else None
        raw = str(getattr(resolution, "path", "") or "") if resolution is not None else ""
        if raw:
            files.append(Path(raw))
            continue
        info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
        if info is not None:
            files.append(Path(info.path))
    copied, errors = copy_files_preserve_names(files, Path(report.game_mods_path))
    msg = f"已复制 {copied} 个 Mod。"
    if errors:
        msg += "\n\n异常：\n" + "\n".join(errors[:8])
    QMessageBox.information(self, "复制完成", msg)
    if hasattr(self, "log"):
        self.log(f"[Mod 缺失检查] 已复制可补齐 Mod：{copied} 个。")


def export_mod_report(self):
    text = self.koi_mod_result.toPlainText() if hasattr(self, "koi_mod_result") else ""
    if not text.strip():
        QMessageBox.information(self, "提示", "没有可导出的报告。")
        return
    path, _ = QFileDialog.getSaveFileName(self, "导出缺失报告", "kk_mod_missing_report.txt", "文本文件 (*.txt);;所有文件 (*.*)")
    if not path:
        return
    Path(path).write_text(text, encoding="utf-8")
    if hasattr(self, "log"):
        self.log(f"[Mod 缺失检查] 已导出报告：{path}")


def open_current_mods_dir(self):
    _, mods_path, _ = _paths_for_current_game(self)
    if not mods_path:
        QMessageBox.information(self, "提示", "Mods 目录未设置。")
        return
    self.open_path_in_explorer(mods_path)
