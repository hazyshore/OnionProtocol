from pathlib import Path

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

from core.koi_tools import copy_files_preserve_names, detect_card


def _set_readonly_path_line(line: QLineEdit, placeholder: str = ""):
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)


def setup_koi_card_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_card)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_input, input_layout = self.create_card("选择角色卡 / 服装卡")
    desc = QLabel("支持直接选择 PNG 卡片。当前使用自研 OnionKoiLoader 基础层识别 KK / KKS 人物卡、服装卡和后置数据；若环境中存在 kkloader，仅作为可选深度读取补充。")
    desc.setObjectName("ToolHintLabel")
    desc.setWordWrap(True)
    input_layout.addWidget(desc)

    row = QHBoxLayout()
    self.koi_card_path_line = QLineEdit()
    _set_readonly_path_line(self.koi_card_path_line, "请选择 .png 角色卡或服装卡")
    btn_choose = QPushButton("选择文件")
    btn_choose.clicked.connect(lambda: choose_card_file(self))
    btn_detect = QPushButton("开始识别")
    btn_detect.setObjectName("PrimaryActionButton")
    btn_detect.clicked.connect(lambda: detect_selected_card(self))
    row.addWidget(self.koi_card_path_line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_detect)
    input_layout.addLayout(row)
    layout.addWidget(group_input)

    group_result, result_layout = self.create_card("识别结果")
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    body = QHBoxLayout()
    preview_box = QFrame()
    preview_box.setObjectName("ToolStatusRow")
    preview_layout = QVBoxLayout(preview_box)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    self.koi_card_preview = QLabel("暂无预览")
    self.koi_card_preview.setObjectName("ToolDetailLabel")
    self.koi_card_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    self.koi_card_preview.setMinimumSize(120, 140)
    self.koi_card_preview.setMaximumWidth(170)
    self.koi_card_preview.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    self.koi_card_preview.setStyleSheet("border: 1px dashed #44475a; border-radius: 8px; color: #8b91a8;")
    preview_layout.addWidget(self.koi_card_preview)
    body.addWidget(preview_box, 0)

    self.koi_card_result = QTextEdit()
    self.koi_card_result.setReadOnly(True)
    self.koi_card_result.setMinimumHeight(120)
    self.koi_card_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_card_result.setPlaceholderText("识别结果会显示在这里。")
    body.addWidget(self.koi_card_result, 1)
    result_layout.addLayout(body)
    layout.addWidget(group_result, 1)

    group_import, import_layout = self.create_card("导入到游戏目录")
    import_hint = QLabel("导入只复制文件，不修改卡片内部数据。目标目录来自 设置 → 恋活路径设置 自动推导。")
    import_hint.setObjectName("ToolHintLabel")
    import_hint.setWordWrap(True)
    import_layout.addWidget(import_hint)
    import_row = QHBoxLayout()
    self.koi_import_target_combo = QComboBox()
    self.koi_import_target_combo.setObjectName("ValueComboBox")
    btn_import = QPushButton("导入当前卡片")
    btn_import.clicked.connect(lambda: import_current_card(self))
    btn_open_target = QPushButton("打开目标目录")
    btn_open_target.clicked.connect(lambda: open_selected_import_target(self))
    import_row.addWidget(self.koi_import_target_combo, 1)
    import_row.addWidget(btn_import)
    import_row.addWidget(btn_open_target)
    import_layout.addLayout(import_row)
    layout.addWidget(group_import)
    layout.addStretch(1)

    refresh_koi_import_targets(self)


def choose_card_file(self):
    path, _ = QFileDialog.getOpenFileName(self, "选择 KK/KKS 卡片", "", "PNG 卡片 (*.png);;所有文件 (*.*)")
    if path:
        self.koi_card_path_line.setText(path)
        detect_selected_card(self)


def detect_selected_card(self):
    path = self.koi_card_path_line.text().strip()
    if not path:
        QMessageBox.information(self, "提示", "请先选择一个 PNG 文件。")
        return
    info = detect_card(path)
    self.koi_last_card_info = info
    lines = [
        f"文件：{info.file_name}",
        f"路径：{info.path}",
        f"大小：{info.file_size} 字节",
        f"PNG：{'是' if info.is_png else '否'}",
        f"PNG 图像段：{getattr(info, 'png_size', 0)} 字节",
        f"附加数据段：{getattr(info, 'extra_size', 0)} 字节",
        f"识别：{info.card_label}",
        f"标记：{info.marker or '无'}",
        f"版本：{getattr(info, 'version', '') or '未读取'}",
        f"ProductNo：{getattr(info, 'product_no', '') or '未读取'}",
        f"KKEx：{'检测到' if info.has_kkex else '未检测到 / 未读取'}",
        f"疑似 Mod 依赖：{getattr(info, 'required_mod_count', 0)} 个",
        f"解析器：{getattr(info, 'parser', 'OnionKoiLoader')}",
        f"角色名：{info.character_name or '未读取'}",
        f"昵称：{info.nickname or '未读取'}",
        f"SHA256：{info.sha256 or '未计算'}",
        f"备注：{info.note or '无'}",
    ]
    self.koi_card_result.setPlainText("\n".join(lines))
    if hasattr(self, "log"):
        self.log(f"[角色卡识别] {info.file_name} → {info.card_label}")

    if info.is_png:
        pix = QPixmap(info.path)
        if not pix.isNull():
            self.koi_card_preview.setPixmap(pix.scaled(
                self.koi_card_preview.width() - 8,
                self.koi_card_preview.height() - 8,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            return
    self.koi_card_preview.setPixmap(QPixmap())
    self.koi_card_preview.setText("暂无预览")


def _target_items(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    return [
        ("KK 女性角色卡", cfg.get("kk_female", "")),
        ("KK 男性角色卡", cfg.get("kk_male", "")),
        ("KK 坐标/服装卡", cfg.get("kk_coordinate", "")),
        ("KK 场景卡", cfg.get("kk_scene", "")),
        ("KKS 女性角色卡", cfg.get("kks_female", "")),
        ("KKS 男性角色卡", cfg.get("kks_male", "")),
        ("KKS 坐标/服装卡", cfg.get("kks_coordinate", "")),
        ("KKS 场景卡", cfg.get("kks_scene", "")),
    ]


def refresh_koi_import_targets(self):
    if not hasattr(self, "koi_import_target_combo"):
        return
    current = self.koi_import_target_combo.currentData()
    self.koi_import_target_combo.clear()
    for label, path in _target_items(self):
        display = f"{label}：{path or '未设置'}"
        self.koi_import_target_combo.addItem(display, path)
    if current:
        for i in range(self.koi_import_target_combo.count()):
            if self.koi_import_target_combo.itemData(i) == current:
                self.koi_import_target_combo.setCurrentIndex(i)
                break


def import_current_card(self):
    path = self.koi_card_path_line.text().strip()
    target = self.koi_import_target_combo.currentData() if hasattr(self, "koi_import_target_combo") else ""
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效卡片文件。")
        return
    if not target:
        QMessageBox.warning(self, "提示", "目标目录未设置，请先到软件设置里选择 KK/KKS 游戏根目录。")
        return
    copied, errors = copy_files_preserve_names([Path(path)], Path(target))
    if copied:
        QMessageBox.information(self, "完成", f"已导入 {copied} 个文件。")
        if hasattr(self, "log"):
            self.log(f"[角色卡识别] 已导入卡片到：{target}")
    if errors:
        QMessageBox.warning(self, "导入异常", "\n".join(errors[:5]))


def open_selected_import_target(self):
    target = self.koi_import_target_combo.currentData() if hasattr(self, "koi_import_target_combo") else ""
    if not target:
        QMessageBox.information(self, "提示", "目标目录未设置。")
        return
    self.open_path_in_explorer(target)
