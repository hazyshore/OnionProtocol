from pathlib import Path
import shutil

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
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

from core.koi_tools import (
    copy_files_preserve_names,
    coordinate_info_json,
    export_coordinate_info_json,
    load_coordinate_info,
)


def _path_line(placeholder: str = "") -> QLineEdit:
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)
    return line


def setup_koi_coordinate_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_coordinate)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_input, input_layout = self.create_card("选择坐标 / 服装卡")
    hint = QLabel("第五阶段新增：坐标卡只读分析。当前会识别 KoiKatuClothes、读取基础摘要、提取疑似 Mod 依赖并导出 JSON；暂不开放坐标卡写回。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    input_layout.addWidget(hint)

    row = QHBoxLayout()
    self.koi_coordinate_path_line = _path_line("请选择 .png 坐标卡 / 服装卡")
    btn_choose = QPushButton("选择文件")
    btn_choose.clicked.connect(lambda: choose_coordinate_file(self))
    btn_analyze = QPushButton("开始分析")
    btn_analyze.setObjectName("PrimaryActionButton")
    btn_analyze.clicked.connect(lambda: analyze_coordinate_card(self))
    row.addWidget(self.koi_coordinate_path_line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_analyze)
    input_layout.addLayout(row)
    layout.addWidget(group_input)

    group_result, result_layout = self.create_card("坐标卡分析结果")
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    body = QHBoxLayout()
    preview_box = QFrame()
    preview_box.setObjectName("ToolStatusRow")
    preview_layout = QVBoxLayout(preview_box)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    self.koi_coordinate_preview = QLabel("暂无预览")
    self.koi_coordinate_preview.setObjectName("ToolDetailLabel")
    self.koi_coordinate_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.koi_coordinate_preview.setMinimumSize(120, 140)
    self.koi_coordinate_preview.setMaximumWidth(170)
    self.koi_coordinate_preview.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    self.koi_coordinate_preview.setStyleSheet("border: 1px dashed #44475a; border-radius: 8px; color: #8b91a8;")
    preview_layout.addWidget(self.koi_coordinate_preview)
    body.addWidget(preview_box, 0)

    self.koi_coordinate_report = QTextEdit()
    self.koi_coordinate_report.setReadOnly(True)
    self.koi_coordinate_report.setMinimumHeight(150)
    self.koi_coordinate_report.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_coordinate_report.setPlaceholderText("坐标卡基础信息、候选名称和 Mod 依赖会显示在这里。")
    body.addWidget(self.koi_coordinate_report, 1)
    result_layout.addLayout(body)
    layout.addWidget(group_result, 1)

    group_actions, actions_layout = self.create_card("操作")
    action_hint = QLabel("导入只复制文件，不修改卡片内部数据。目标目录来自 设置 → 恋活路径设置 自动推导。")
    action_hint.setObjectName("ToolHintLabel")
    action_hint.setWordWrap(True)
    actions_layout.addWidget(action_hint)

    action_row = QHBoxLayout()
    self.koi_coordinate_target_combo = QComboBox()
    self.koi_coordinate_target_combo.setObjectName("ValueComboBox")
    btn_copy = QPushButton("另存安全副本")
    btn_copy.clicked.connect(lambda: save_coordinate_copy(self))
    btn_import = QPushButton("导入坐标卡")
    btn_import.clicked.connect(lambda: import_coordinate_card(self))
    btn_open_target = QPushButton("打开目标目录")
    btn_open_target.clicked.connect(lambda: open_coordinate_target(self))
    btn_json = QPushButton("查看 JSON")
    btn_json.clicked.connect(lambda: show_coordinate_json(self))
    btn_export = QPushButton("导出 JSON")
    btn_export.clicked.connect(lambda: export_coordinate_json_file(self))
    action_row.addWidget(self.koi_coordinate_target_combo, 1)
    action_row.addWidget(btn_copy)
    action_row.addWidget(btn_import)
    action_row.addWidget(btn_open_target)
    action_row.addWidget(btn_json)
    action_row.addWidget(btn_export)
    actions_layout.addLayout(action_row)
    layout.addWidget(group_actions)

    refresh_coordinate_targets(self)


def choose_coordinate_file(self):
    path, _ = QFileDialog.getOpenFileName(self, "选择 KK/KKS 坐标卡", "", "PNG 坐标卡 (*.png);;所有文件 (*.*)")
    if path:
        self.koi_coordinate_path_line.setText(path)
        analyze_coordinate_card(self)


def _current_coordinate_path(self) -> str:
    return self.koi_coordinate_path_line.text().strip() if hasattr(self, "koi_coordinate_path_line") else ""


def _set_coordinate_preview(self, path: str):
    if not hasattr(self, "koi_coordinate_preview"):
        return
    pix = QPixmap(path)
    if not pix.isNull():
        self.koi_coordinate_preview.setPixmap(pix.scaled(
            self.koi_coordinate_preview.width() - 8,
            self.koi_coordinate_preview.height() - 8,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))
    else:
        self.koi_coordinate_preview.setPixmap(QPixmap())
        self.koi_coordinate_preview.setText("暂无预览")


def _format_requirements(info) -> list[str]:
    if not info.required_mods:
        return ["Mod 依赖：未提取到"]
    lines = [f"Mod 依赖：{info.required_mod_count} 个"]
    for item in info.required_mods[:80]:
        detail = []
        if item.source:
            detail.append(item.source)
        if item.slot:
            detail.append(f"Slot={item.slot}")
        if item.category:
            detail.append(f"Category={item.category}")
        suffix = f"  ({', '.join(detail)})" if detail else ""
        lines.append(f"- {item.guid}{suffix}")
    if len(info.required_mods) > 80:
        lines.append(f"... 还有 {len(info.required_mods) - 80} 项未显示")
    return lines


def analyze_coordinate_card(self):
    path = _current_coordinate_path(self)
    if not path:
        QMessageBox.information(self, "提示", "请先选择坐标卡 PNG。")
        return
    try:
        info = load_coordinate_info(path)
        self.koi_last_coordinate_info = info
        lines = [
            "读取成功。",
            f"文件：{info.file_name}",
            f"路径：{info.source_path}",
            f"大小：{info.file_size} 字节",
            f"PNG 图像段：{info.png_size} 字节",
            f"附加数据段：{info.extra_size} 字节",
            f"标记：{info.marker or '未读取'}",
            f"Marker Offset：{info.marker_offset}",
            f"ProductNo 猜测：{info.product_no_guess or '未读取'}",
            f"坐标卡名称：{info.coordinate_name or '未稳定读取'}",
            f"KKEx：{'检测到' if info.has_kkex else '未检测到 / 未读取'}",
            f"Additional Accessories：{'检测到' if info.has_additional_accessories else '未检测到'}",
            f"SHA256：{info.sha256}",
            "",
            *_format_requirements(info),
        ]
        if info.string_candidates:
            lines.extend(["", "文本候选："])
            lines.extend(f"- {item}" for item in info.string_candidates[:10])
        if info.warnings:
            lines.extend(["", "警告："])
            lines.extend(f"- {item}" for item in info.warnings)
        self.koi_coordinate_report.setPlainText("\n".join(lines))
        _set_coordinate_preview(self, path)
        if hasattr(self, "log"):
            self.log(f"[坐标卡工具] 已分析：{Path(path).name}，依赖 {info.required_mod_count} 个")
    except Exception as exc:
        self.koi_coordinate_report.setPlainText(f"读取失败：{exc}")
        QMessageBox.warning(self, "读取失败", str(exc))


def _coordinate_target_items(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    return [
        ("KK 坐标/服装卡", cfg.get("kk_coordinate", "")),
        ("KKS 坐标/服装卡", cfg.get("kks_coordinate", "")),
    ]


def refresh_coordinate_targets(self):
    if not hasattr(self, "koi_coordinate_target_combo"):
        return
    current = self.koi_coordinate_target_combo.currentData()
    self.koi_coordinate_target_combo.clear()
    for label, path in _coordinate_target_items(self):
        self.koi_coordinate_target_combo.addItem(f"{label}：{path or '未设置'}", path)
    if current:
        for i in range(self.koi_coordinate_target_combo.count()):
            if self.koi_coordinate_target_combo.itemData(i) == current:
                self.koi_coordinate_target_combo.setCurrentIndex(i)
                break



def save_coordinate_copy(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效坐标卡。")
        return
    source = Path(path)
    default_target = str(source.with_name(f"{source.stem}_copy{source.suffix}"))
    target, _ = QFileDialog.getSaveFileName(self, "另存坐标卡副本", default_target, "PNG 卡片 (*.png);;所有文件 (*.*)")
    if not target:
        return
    try:
        shutil.copy2(source, target)
        self.koi_coordinate_report.append(f"\n已另存安全副本：{target}\n注意：当前阶段不修改坐标卡内部结构。")
        if hasattr(self, "log"):
            self.log(f"[坐标卡工具] 已另存安全副本：{target}")
        QMessageBox.information(self, "完成", "已另存坐标卡安全副本。")
    except Exception as exc:
        QMessageBox.warning(self, "另存失败", str(exc))

def import_coordinate_card(self):
    path = _current_coordinate_path(self)
    target = self.koi_coordinate_target_combo.currentData() if hasattr(self, "koi_coordinate_target_combo") else ""
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效坐标卡。")
        return
    if not target:
        QMessageBox.warning(self, "提示", "目标目录未设置，请先到软件设置里选择 KK/KKS 游戏根目录。")
        return
    copied, errors = copy_files_preserve_names([Path(path)], Path(target))
    if copied:
        QMessageBox.information(self, "完成", f"已导入 {copied} 个文件。")
        if hasattr(self, "log"):
            self.log(f"[坐标卡工具] 已导入坐标卡到：{target}")
    if errors:
        QMessageBox.warning(self, "导入异常", "\n".join(errors[:5]))


def open_coordinate_target(self):
    target = self.koi_coordinate_target_combo.currentData() if hasattr(self, "koi_coordinate_target_combo") else ""
    if not target:
        QMessageBox.information(self, "提示", "目标目录未设置。")
        return
    self.open_path_in_explorer(target)


def _ensure_coordinate_info(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效坐标卡。")
        return None
    try:
        info = getattr(self, "koi_last_coordinate_info", None)
        if info is None or getattr(info, "source_path", "") != path:
            info = load_coordinate_info(path)
            self.koi_last_coordinate_info = info
        return info
    except Exception as exc:
        QMessageBox.warning(self, "读取失败", str(exc))
        return None


def show_coordinate_json(self):
    info = _ensure_coordinate_info(self)
    if not info:
        return
    self.koi_coordinate_report.setPlainText(coordinate_info_json(info))
    if hasattr(self, "log"):
        self.log(f"[坐标卡工具] 已生成 JSON：{Path(info.source_path).name}")


def export_coordinate_json_file(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效坐标卡。")
        return
    source_path = Path(path)
    default_target = str(source_path.with_suffix(".koi_coordinate.json"))
    target, _ = QFileDialog.getSaveFileName(self, "导出坐标卡解析 JSON", default_target, "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    try:
        output = export_coordinate_info_json(path, target)
        self.koi_coordinate_report.setPlainText(f"坐标卡 JSON 已导出：\n{output}")
        if hasattr(self, "log"):
            self.log(f"[坐标卡工具] 已导出 JSON：{output}")
        QMessageBox.information(self, "完成", "坐标卡 JSON 已导出。")
    except Exception as exc:
        self.koi_coordinate_report.setPlainText(f"导出失败：{exc}")
        QMessageBox.warning(self, "导出失败", str(exc))
