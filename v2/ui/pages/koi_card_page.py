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

from app.i18n import tr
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

    group_input, input_layout = self.create_card(tr("card_tool.select.title"))
    desc = QLabel(tr("card_tool.select.hint"))
    desc.setObjectName("ToolHintLabel")
    desc.setWordWrap(True)
    input_layout.addWidget(desc)

    row = QHBoxLayout()
    self.koi_card_path_line = QLineEdit()
    _set_readonly_path_line(self.koi_card_path_line, tr("card_tool.select.placeholder"))
    btn_choose = QPushButton(tr("coordinate.select.file"))
    btn_choose.clicked.connect(lambda: choose_card_file(self))
    btn_detect = QPushButton(tr("card_tool.detect"))
    btn_detect.setObjectName("PrimaryActionButton")
    btn_detect.clicked.connect(lambda: detect_selected_card(self))
    row.addWidget(self.koi_card_path_line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_detect)
    input_layout.addLayout(row)
    layout.addWidget(group_input)

    group_result, result_layout = self.create_card(tr("card_tool.result.title"))
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    body = QHBoxLayout()
    preview_box = QFrame()
    preview_box.setObjectName("ToolStatusRow")
    preview_layout = QVBoxLayout(preview_box)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    self.koi_card_preview = QLabel(tr("coordinate.preview.none"))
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
    self.koi_card_result.setPlaceholderText(tr("card_tool.result.placeholder"))
    body.addWidget(self.koi_card_result, 1)
    result_layout.addLayout(body)
    layout.addWidget(group_result, 1)

    group_import, import_layout = self.create_card(tr("card_tool.import.title"))
    import_hint = QLabel(tr("coordinate.actions.hint"))
    import_hint.setObjectName("ToolHintLabel")
    import_hint.setWordWrap(True)
    import_layout.addWidget(import_hint)
    import_row = QHBoxLayout()
    self.koi_import_target_combo = QComboBox()
    self.koi_import_target_combo.setObjectName("ValueComboBox")
    btn_import = QPushButton(tr("card_tool.import.current"))
    btn_import.clicked.connect(lambda: import_current_card(self))
    btn_open_target = QPushButton(tr("coordinate.action.open_target"))
    btn_open_target.clicked.connect(lambda: open_selected_import_target(self))
    import_row.addWidget(self.koi_import_target_combo, 1)
    import_row.addWidget(btn_import)
    import_row.addWidget(btn_open_target)
    import_layout.addLayout(import_row)
    layout.addWidget(group_import)
    layout.addStretch(1)

    refresh_koi_import_targets(self)


def choose_card_file(self):
    path, _ = QFileDialog.getOpenFileName(self, tr("card_tool.file.choose"), "", tr("editor.file.png_filter"))
    if path:
        self.koi_card_path_line.setText(path)
        detect_selected_card(self)


def detect_selected_card(self):
    path = self.koi_card_path_line.text().strip()
    if not path:
        QMessageBox.information(self, tr("common.information"), tr("card_tool.select.first"))
        return
    info = detect_card(path)
    self.koi_last_card_info = info
    lines = [
        tr("coordinate.report.file", value=info.file_name),
        tr("coordinate.report.path", value=info.path),
        tr("coordinate.report.size", value=info.file_size),
        tr("card_tool.report.png", value=tr("common.yes") if info.is_png else tr("common.no")),
        tr("coordinate.report.png_size", value=getattr(info, "png_size", 0)),
        tr("coordinate.report.extra_size", value=getattr(info, "extra_size", 0)),
        tr("card_tool.report.detected", value=info.card_label),
        tr("coordinate.report.marker", value=info.marker or tr("common.none")),
        tr("editor.report.version", value=getattr(info, "version", "") or tr("editor.value.not_read")),
        tr("coordinate.report.field", label="ProductNo", value=getattr(info, "product_no", "") or tr("editor.value.not_read")),
        tr("coordinate.report.field", label="KKEx", value=tr("coordinate.value.detected") if info.has_kkex else tr("coordinate.value.not_detected_or_read")),
        tr("card_tool.report.dependencies", count=getattr(info, "required_mod_count", 0)),
        tr("card_tool.report.parser", value=getattr(info, "parser", "OnionKoiLoader")),
        tr("card_tool.report.character", value=info.character_name or tr("editor.value.not_read")),
        tr("editor.report.nickname", value=info.nickname or tr("editor.value.not_read")),
        tr("coordinate.report.field", label="SHA256", value=info.sha256 or tr("card_tool.value.not_calculated")),
        tr("card_tool.report.note", value=info.note or tr("common.none")),
    ]
    self.koi_card_result.setPlainText("\n".join(lines))
    if hasattr(self, "log"):
        self.log(tr("card_tool.log.detected", name=info.file_name, type=info.card_label))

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
    self.koi_card_preview.setText(tr("coordinate.preview.none"))


def _target_items(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    return [
        (tr("card_tool.target.female", game="KK"), cfg.get("kk_female", "")),
        (tr("card_tool.target.male", game="KK"), cfg.get("kk_male", "")),
        (tr("coordinate.target.kk"), cfg.get("kk_coordinate", "")),
        (tr("card_tool.target.scene", game="KK"), cfg.get("kk_scene", "")),
        (tr("card_tool.target.female", game="KKS"), cfg.get("kks_female", "")),
        (tr("card_tool.target.male", game="KKS"), cfg.get("kks_male", "")),
        (tr("coordinate.target.kks"), cfg.get("kks_coordinate", "")),
        (tr("card_tool.target.scene", game="KKS"), cfg.get("kks_scene", "")),
    ]


def refresh_koi_import_targets(self):
    if not hasattr(self, "koi_import_target_combo"):
        return
    current = self.koi_import_target_combo.currentData()
    self.koi_import_target_combo.clear()
    for label, path in _target_items(self):
        display = tr("coordinate.target.item", label=label, path=path or tr("common.not_set"))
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
        QMessageBox.warning(self, tr("common.information"), tr("card_tool.select.valid"))
        return
    if not target:
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.target.not_set_settings"))
        return
    copied, errors = copy_files_preserve_names([Path(path)], Path(target))
    if copied:
        QMessageBox.information(self, tr("common.completed"), tr("coordinate.import.completed", count=copied))
        if hasattr(self, "log"):
            self.log(tr("card_tool.log.imported", path=target))
    if errors:
        QMessageBox.warning(self, tr("coordinate.import.error_title"), "\n".join(errors[:5]))


def open_selected_import_target(self):
    target = self.koi_import_target_combo.currentData() if hasattr(self, "koi_import_target_combo") else ""
    if not target:
        QMessageBox.information(self, tr("common.information"), tr("coordinate.target.not_set"))
        return
    self.open_path_in_explorer(target)
