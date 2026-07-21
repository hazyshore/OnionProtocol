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

from app.i18n import tr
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

    group_input, input_layout = self.create_card(tr("coordinate.select.title"))
    hint = QLabel(tr("coordinate.select.hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    input_layout.addWidget(hint)

    row = QHBoxLayout()
    self.koi_coordinate_path_line = _path_line(tr("coordinate.select.placeholder"))
    btn_choose = QPushButton(tr("coordinate.select.file"))
    btn_choose.clicked.connect(lambda: choose_coordinate_file(self))
    btn_analyze = QPushButton(tr("coordinate.analyze"))
    btn_analyze.setObjectName("PrimaryActionButton")
    btn_analyze.clicked.connect(lambda: analyze_coordinate_card(self))
    row.addWidget(self.koi_coordinate_path_line, 1)
    row.addWidget(btn_choose)
    row.addWidget(btn_analyze)
    input_layout.addLayout(row)
    layout.addWidget(group_input)

    group_result, result_layout = self.create_card(tr("coordinate.result.title"))
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    body = QHBoxLayout()
    preview_box = QFrame()
    preview_box.setObjectName("ToolStatusRow")
    preview_layout = QVBoxLayout(preview_box)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    self.koi_coordinate_preview = QLabel(tr("coordinate.preview.none"))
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
    self.koi_coordinate_report.setPlaceholderText(tr("coordinate.result.placeholder"))
    body.addWidget(self.koi_coordinate_report, 1)
    result_layout.addLayout(body)
    layout.addWidget(group_result, 1)

    group_actions, actions_layout = self.create_card(tr("coordinate.actions.title"))
    action_hint = QLabel(tr("coordinate.actions.hint"))
    action_hint.setObjectName("ToolHintLabel")
    action_hint.setWordWrap(True)
    actions_layout.addWidget(action_hint)

    action_row = QHBoxLayout()
    self.koi_coordinate_target_combo = QComboBox()
    self.koi_coordinate_target_combo.setObjectName("ValueComboBox")
    btn_copy = QPushButton(tr("coordinate.action.copy"))
    btn_copy.clicked.connect(lambda: save_coordinate_copy(self))
    btn_import = QPushButton(tr("coordinate.action.import"))
    btn_import.clicked.connect(lambda: import_coordinate_card(self))
    btn_open_target = QPushButton(tr("coordinate.action.open_target"))
    btn_open_target.clicked.connect(lambda: open_coordinate_target(self))
    btn_json = QPushButton(tr("coordinate.action.view_json"))
    btn_json.clicked.connect(lambda: show_coordinate_json(self))
    btn_export = QPushButton(tr("coordinate.action.export_json"))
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
    path, _ = QFileDialog.getOpenFileName(self, tr("coordinate.file.choose"), "", tr("coordinate.file.png_filter"))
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
        self.koi_coordinate_preview.setText(tr("coordinate.preview.none"))


def _format_requirements(info) -> list[str]:
    if not info.required_mods:
        return [tr("coordinate.requirements.none")]
    lines = [tr("coordinate.requirements.count", count=info.required_mod_count)]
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
        lines.append(tr("coordinate.requirements.omitted", count=len(info.required_mods) - 80))
    return lines


def analyze_coordinate_card(self):
    path = _current_coordinate_path(self)
    if not path:
        QMessageBox.information(self, tr("common.information"), tr("coordinate.select.first"))
        return
    try:
        info = load_coordinate_info(path)
        self.koi_last_coordinate_info = info
        lines = [
            tr("coordinate.read.success"),
            tr("coordinate.report.file", value=info.file_name),
            tr("coordinate.report.path", value=info.source_path),
            tr("coordinate.report.size", value=info.file_size),
            tr("coordinate.report.png_size", value=info.png_size),
            tr("coordinate.report.extra_size", value=info.extra_size),
            tr("coordinate.report.marker", value=info.marker or tr("editor.value.not_read")),
            f"Marker Offset：{info.marker_offset}",
            tr("coordinate.report.product", value=info.product_no_guess or tr("editor.value.not_read")),
            tr("coordinate.report.name", value=info.coordinate_name or tr("coordinate.value.unstable")),
            tr("coordinate.report.field", label="KKEx", value=tr("coordinate.value.detected") if info.has_kkex else tr("coordinate.value.not_detected_or_read")),
            tr("coordinate.report.field", label="Additional Accessories", value=tr("coordinate.value.detected") if info.has_additional_accessories else tr("common.not_detected")),
            f"SHA256：{info.sha256}",
            "",
            *_format_requirements(info),
        ]
        if info.string_candidates:
            lines.extend(["", tr("coordinate.report.text_candidates")])
            lines.extend(f"- {item}" for item in info.string_candidates[:10])
        if info.warnings:
            lines.extend(["", tr("editor.report.warnings")])
            lines.extend(f"- {item}" for item in info.warnings)
        self.koi_coordinate_report.setPlainText("\n".join(lines))
        _set_coordinate_preview(self, path)
        if hasattr(self, "log"):
            self.log(tr("coordinate.log.analyzed", name=Path(path).name, count=info.required_mod_count))
    except Exception as exc:
        self.koi_coordinate_report.setPlainText(tr("editor.read.failed", error=exc))
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))


def _coordinate_target_items(self):
    cfg = getattr(self, "koi_paths", {}) or {}
    return [
        (tr("coordinate.target.kk"), cfg.get("kk_coordinate", "")),
        (tr("coordinate.target.kks"), cfg.get("kks_coordinate", "")),
    ]


def refresh_coordinate_targets(self):
    if not hasattr(self, "koi_coordinate_target_combo"):
        return
    current = self.koi_coordinate_target_combo.currentData()
    self.koi_coordinate_target_combo.clear()
    for label, path in _coordinate_target_items(self):
        self.koi_coordinate_target_combo.addItem(tr("coordinate.target.item", label=label, path=path or tr("common.not_set")), path)
    if current:
        for i in range(self.koi_coordinate_target_combo.count()):
            if self.koi_coordinate_target_combo.itemData(i) == current:
                self.koi_coordinate_target_combo.setCurrentIndex(i)
                break



def save_coordinate_copy(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.select.valid"))
        return
    source = Path(path)
    default_target = str(source.with_name(f"{source.stem}_copy{source.suffix}"))
    target, _ = QFileDialog.getSaveFileName(self, tr("coordinate.copy.title"), default_target, tr("editor.file.png_filter"))
    if not target:
        return
    try:
        shutil.copy2(source, target)
        self.koi_coordinate_report.append(tr("coordinate.copy.report", path=target))
        if hasattr(self, "log"):
            self.log(tr("coordinate.log.copied", path=target))
        QMessageBox.information(self, tr("common.completed"), tr("coordinate.copy.completed"))
    except Exception as exc:
        QMessageBox.warning(self, tr("coordinate.copy.failed_title"), str(exc))

def import_coordinate_card(self):
    path = _current_coordinate_path(self)
    target = self.koi_coordinate_target_combo.currentData() if hasattr(self, "koi_coordinate_target_combo") else ""
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.select.valid"))
        return
    if not target:
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.target.not_set_settings"))
        return
    copied, errors = copy_files_preserve_names([Path(path)], Path(target))
    if copied:
        QMessageBox.information(self, tr("common.completed"), tr("coordinate.import.completed", count=copied))
        if hasattr(self, "log"):
            self.log(tr("coordinate.log.imported", path=target))
    if errors:
        QMessageBox.warning(self, tr("coordinate.import.error_title"), "\n".join(errors[:5]))


def open_coordinate_target(self):
    target = self.koi_coordinate_target_combo.currentData() if hasattr(self, "koi_coordinate_target_combo") else ""
    if not target:
        QMessageBox.information(self, tr("common.information"), tr("coordinate.target.not_set"))
        return
    self.open_path_in_explorer(target)


def _ensure_coordinate_info(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.select.valid"))
        return None
    try:
        info = getattr(self, "koi_last_coordinate_info", None)
        if info is None or getattr(info, "source_path", "") != path:
            info = load_coordinate_info(path)
            self.koi_last_coordinate_info = info
        return info
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))
        return None


def show_coordinate_json(self):
    info = _ensure_coordinate_info(self)
    if not info:
        return
    self.koi_coordinate_report.setPlainText(coordinate_info_json(info))
    if hasattr(self, "log"):
        self.log(tr("coordinate.log.json_generated", name=Path(info.source_path).name))


def export_coordinate_json_file(self):
    path = _current_coordinate_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("coordinate.select.valid"))
        return
    source_path = Path(path)
    default_target = str(source_path.with_suffix(".koi_coordinate.json"))
    target, _ = QFileDialog.getSaveFileName(self, tr("coordinate.json.export_title"), default_target, tr("editor.file.json_filter"))
    if not target:
        return
    try:
        output = export_coordinate_info_json(path, target)
        self.koi_coordinate_report.setPlainText(tr("coordinate.json.exported", path=output))
        if hasattr(self, "log"):
            self.log(tr("coordinate.log.json_exported", path=output))
        QMessageBox.information(self, tr("common.completed"), tr("coordinate.json.completed"))
    except Exception as exc:
        self.koi_coordinate_report.setPlainText(tr("coordinate.json.failed", error=exc))
        QMessageBox.warning(self, tr("editor.export.failed_title"), str(exc))
