import csv
from datetime import datetime
import math
import os
from pathlib import Path
import shutil

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QObject, QPointF, QRectF, QSize, Qt, QUrl, Signal, QSignalBlocker, QTimer
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QImage, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QSlider,
    QTabWidget,
    QAbstractSpinBox,
    QHeaderView,
    QProgressDialog,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QTextEdit,
    QFrame,
    QVBoxLayout,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QWidget,
)

from app.i18n import tr
from ui.rounded_tables import wrap_table
from ui.tab_utils import make_tool_tabs_transparent


_COMPACT_FIELD_HEIGHT = 26
_COMPACT_ROW_HEIGHT = 26
_COMPACT_FORM_SPACING = 8
_PREVIEW_FRAME_WIDTH = 140
_PREVIEW_FRAME_HEIGHT = 195
_PREVIEW_LABEL_WIDTH = _PREVIEW_FRAME_WIDTH - 2
_PREVIEW_LABEL_HEIGHT = _PREVIEW_FRAME_HEIGHT - 2
_EDITOR_ACTION_BUTTON_HEIGHT = 28
_EDITOR_ACTION_BUTTON_WIDTHS = (70, 94, 120, 70)
_FIELDS_CARD_HEIGHT = 430
_REPORT_MIN_HEIGHT = 44
_LEFT_EDITOR_MIN_WIDTH = 580
_LEFT_EDITOR_MAX_WIDTH = 690
_TEXTURE_CARD_MIN_WIDTH = 190
_TEXTURE_CARD_PREFERRED_WIDTH = 220
_TEXTURE_CARD_MAX_COLUMNS = 5
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
def _editor_queue_columns() -> tuple[str, str, str]:
    return (tr("editor.queue.column.card"), tr("editor.queue.column.type"), tr("editor.queue.column.status"))
_CHARACTER_CARD_TYPES = {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}
_EDITOR_QUEUE_CHARACTER_FILE_TYPES = _CHARACTER_CARD_TYPES | {"character"}
_BATCH_CONVERSION_OUTPUT_KEYS = {
    "kk": "koi_editor_batch_output_kk",
    "kks": "koi_editor_batch_output_kks",
}


from core.koi_loader.personality import coerce_personality_id, game_label, personality_display, personality_options
from core.koi_loader.character_data import (
    ANSWER_FIELDS,
    ATTRIBUTE_FIELDS,
    BLOOD_TYPE_OPTIONS,
    CLUB_ACTIVITY_OPTIONS,
    DENIAL_FIELDS,
    SKIN_EFFECT_FIELDS,
    WEAK_POINT_OPTIONS,
)

from core.koi_tools import (
    KoiCharacterData,
    convert_character_card_game,
    diff_to_text,
    find_card_backups,
    inspect_character_card_game_conversion,
    build_plugin_compatibility_report,
    restore_backup_to_target,
    detect_card,
    export_character_inspection_json,
    load_character_edit_info,
    parse_character_card_ids,
    preview_low_risk_diff,
    save_low_risk_character_fields,
    analyze_kkex,
    detect_image_format,
    image_dimensions,
    KKExAnalysis,
    KSOXTextureReplacement,
    MaterialTextureReplacement,
)
from ui.resource_browser_v2.image_utils import _fit_manage_preview_pixmap
from ui.resource_browser_v2.browser.flow import ResourceFlowLayout
from ui.floating_scrollbars import FloatingScrollBars


def _path_line(placeholder: str = "") -> QLineEdit:
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)
    return line


def _edit_line(placeholder: str = "") -> QLineEdit:
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setPlaceholderText(placeholder)
    line.setClearButtonEnabled(True)
    line.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line


def _readonly_line(placeholder: str = "") -> QLineEdit:
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)
    line.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line



def _personality_combo() -> QComboBox:
    combo = QComboBox()
    combo.setObjectName("PathLineEdit")
    combo.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.setToolTip(tr("editor.personality.tooltip"))
    return combo


def _value_combo(
    options: tuple[tuple[int, str], ...],
    *,
    label_key_prefix: str | None = None,
    placeholder: str | None = None,
) -> QComboBox:
    combo = QComboBox()
    combo.setObjectName("PathLineEdit")
    combo.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.addItem(placeholder or tr("editor.value.keep"), None)
    for value, label in options:
        translated = tr(f"{label_key_prefix}.{value}") if label_key_prefix else str(label)
        combo.addItem(translated, int(value))
    return combo


def _set_combo_data(combo: QComboBox, value):
    combo.blockSignals(True)
    try:
        if value is None:
            combo.setCurrentIndex(0)
            return
        try:
            target = int(value)
        except Exception:
            combo.setCurrentIndex(0)
            return
        for index in range(combo.count()):
            data = combo.itemData(index)
            if data is not None and int(data) == target:
                combo.setCurrentIndex(index)
                return
        if target < 0:
            combo.setCurrentIndex(0)
            return
        combo.addItem(tr("editor.value.unknown_id", id=target), target)
        combo.setCurrentIndex(combo.count() - 1)
    finally:
        combo.blockSignals(False)


class _ElidingCheckBox(QCheckBox):
    def paintEvent(self, _event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        text_rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
        option.text = self.fontMetrics().elidedText(
            option.text, Qt.TextElideMode.ElideRight, max(0, text_rect.width())
        )
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_CheckBox, option)


def _check_box(label: str) -> QCheckBox:
    check = _ElidingCheckBox(label)
    check.setObjectName("KoiEditorCheckBox")
    check.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    check.setToolTip(label)
    return check


def _checkbox_grid(
    fields: tuple[tuple[str, str], ...],
    *,
    label_key_prefix: str | None = None,
    columns: int = 3,
) -> tuple[QWidget, dict[str, QCheckBox]]:
    widget = QWidget()
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = ResourceFlowLayout(
        widget,
        horizontal_spacing=8,
        vertical_spacing=2,
        preferred_item_width=112,
        fill_rows=True,
        max_columns=columns,
    )
    layout.setContentsMargins(0, 0, 0, 0)
    checks: dict[str, QCheckBox] = {}
    for key, label in fields:
        translated = tr(f"{label_key_prefix}.{key}") if label_key_prefix else label
        check = _check_box(translated)
        checks[key] = check
        layout.addWidget(check)
    return widget, checks


def _set_check_dict(checks: dict[str, QCheckBox], values: dict[str, bool]):
    for key, check in checks.items():
        check.blockSignals(True)
        check.setEnabled(key in values)
        check.setChecked(bool(values.get(key, False)))
        check.blockSignals(False)


def _checks_to_dict(checks: dict[str, QCheckBox]) -> dict[str, bool]:
    return {key: check.isChecked() for key, check in checks.items() if check.isEnabled()}


def _populate_personality_combo(combo: QComboBox, *, header: str = "", current_id=None):
    current_id = coerce_personality_id(current_id)
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(tr("editor.value.keep"), None)
    seen = set()
    for option in personality_options(header=header, include_story_only=True):
        combo.addItem(option.display, option.id)
        seen.add(option.id)
    if current_id is not None and current_id not in seen:
        combo.addItem(personality_display(current_id, header=header) or f"{current_id} - Unknown", current_id)
    if current_id is None:
        combo.setCurrentIndex(0)
    else:
        for index in range(combo.count()):
            if combo.itemData(index) == current_id:
                combo.setCurrentIndex(index)
                break
    combo.blockSignals(False)

def _birth_spin(max_value: int) -> QSpinBox:
    spin = QSpinBox()
    spin.setObjectName("ValueSpinBox")
    spin.setRange(0, max_value)
    spin.setSpecialValueText(tr("editor.value.not_set"))
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.PlusMinus)
    spin.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    spin.setMinimumWidth(88)
    spin.setMaximumWidth(120)
    spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return spin


def _add_field(grid: QGridLayout, row: int, label_text: str, widget):
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(42)
    label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignVCenter)
    grid.addWidget(widget, row, 1, Qt.AlignmentFlag.AlignVCenter)


def _editor_action_button(text: str, callback, tooltip: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("KoiEditorActionButton")
    button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    button.setMinimumWidth(92)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    # The left editor card opts out of global maximize scaling.  Keep its
    # radius local as well; otherwise the application stylesheet enlarges the
    # radius while this 28 px button stays fixed, which Qt can paint square.
    button.setStyleSheet(f"border-radius: {_EDITOR_ACTION_BUTTON_HEIGHT // 2}px;")
    if tooltip:
        button.setToolTip(tooltip)
    button.clicked.connect(callback)
    return button


def _koi_editor_theme_uses_hard_edge_buttons(window) -> bool:
    theme = getattr(window, "current_theme", None)
    components = getattr(theme, "components", {})
    button_config = components.get("button", {}) if isinstance(components, dict) else {}
    style = str(button_config.get("style", "")).strip().lower()
    return "hard_edge" in style or button_config.get("radius") == 0


def refresh_koi_editor_theme_local_styles(window):
    """Reapply only the local sizing workaround without overriding theme shapes."""
    buttons = getattr(window, "koi_editor_header_action_buttons", ())
    if not buttons:
        return
    local_style = "" if _koi_editor_theme_uses_hard_edge_buttons(window) else (
        f"border-radius: {_EDITOR_ACTION_BUTTON_HEIGHT // 2}px;"
    )
    for button in buttons:
        if button is not None:
            button.setStyleSheet(local_style)


class _EditorFlowHeader(QWidget):
    def __init__(self, object_name: str):
        super().__init__()
        self.setObjectName(object_name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.flow_layout = ResourceFlowLayout(self, horizontal_spacing=8, vertical_spacing=6)
        self.flow_layout.setContentsMargins(0, 0, 0, 0)

    def sizeHint(self) -> QSize:
        width = self.width() if self.width() > 0 else 600
        return QSize(width, self.flow_layout.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self.flow_layout.minimumSize().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()


def _editor_flow_header(title: QLabel, buttons: tuple[QPushButton, ...], object_name: str) -> QWidget:
    header = _EditorFlowHeader(object_name)
    header.flow_layout.addWidget(title)
    for button in buttons:
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header.flow_layout.addWidget(button)
    return header


def _editor_queue_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve(strict=False)).casefold()
    except Exception:
        return str(path or "").replace("\\", "/").casefold()


def _editor_queue_type_label(game: str) -> str:
    value = str(game or "").strip().lower()
    if value == "kks":
        return "KKS"
    if value == "kk":
        return "KK"
    return "-"


def _editor_queue_metadata_for_path(card_metadata: dict | None, path: Path) -> dict[str, object]:
    if not card_metadata:
        return {}
    path_text = str(path)
    return (
        card_metadata.get(path_text)
        or card_metadata.get(path_text.lower())
        or card_metadata.get(path.name)
        or card_metadata.get(path.name.lower())
        or {}
    )


def _editor_queue_metadata_is_character(metadata: dict[str, object] | None) -> bool:
    file_type = str((metadata or {}).get("file_type") or "").strip().lower()
    return file_type in _EDITOR_QUEUE_CHARACTER_FILE_TYPES


def _editor_queue_game_from_metadata(metadata: dict[str, object] | None) -> str:
    game = str((metadata or {}).get("game") or "").strip().lower()
    if game in {"kk", "kks"}:
        return game
    file_type = str((metadata or {}).get("file_type") or "").strip().lower()
    if file_type == "kks_character":
        return "kks"
    if file_type in {"kk_character", "kk_character_sp", "kk_character_steam", "character"}:
        return "kk"
    return ""


def _editor_queue_item(text: object, *, path: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(str(text or ""))
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if path:
        item.setData(Qt.ItemDataRole.UserRole, str(path))
    return item


def _selected_editor_queue_row(self) -> int:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return -1
    rows = table.selectionModel().selectedRows() if table.selectionModel() is not None else []
    if rows:
        return rows[-1].row()
    return table.currentRow()


def _selected_editor_queue_path(self) -> str:
    table = getattr(self, "koi_editor_queue_table", None)
    row = _selected_editor_queue_row(self)
    if table is None or row < 0:
        return ""
    item = table.item(row, 0)
    return str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""


def _editor_queue_paths(self) -> list[str]:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return []
    paths: list[str] = []
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        path = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
        if path:
            paths.append(path)
    return paths


def _set_editor_queue_status(self, path: str, status: str) -> None:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return
    key = _editor_queue_key(path)
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        row_path = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
        if _editor_queue_key(row_path) == key:
            table.setItem(row, 2, _editor_queue_item(status, path=row_path))
            return


def _update_editor_queue_buttons(self) -> None:
    table = getattr(self, "koi_editor_queue_table", None)
    count = table.rowCount() if table is not None else 0
    selected = bool(_selected_editor_queue_path(self))
    for name in ("koi_editor_queue_clear_button", "koi_editor_queue_to_kk_button", "koi_editor_queue_to_kks_button"):
        button = getattr(self, name, None)
        if button is not None:
            button.setEnabled(count > 0)
    for name in ("koi_editor_queue_load_button", "koi_editor_queue_remove_button"):
        button = getattr(self, name, None)
        if button is not None:
            button.setEnabled(selected)


def _add_editor_queue_row(self, path: str, *, name: str, game: str, status: str | None = None) -> None:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return
    row = table.rowCount()
    table.insertRow(row)
    table.setItem(row, 0, _editor_queue_item(name or Path(path).stem, path=path))
    table.setItem(row, 1, _editor_queue_item(_editor_queue_type_label(game), path=path))
    table.setItem(row, 2, _editor_queue_item(status or tr("editor.queue.status.pending"), path=path))
    table.resizeRowToContents(row)


def add_cards_to_editor_queue(self, paths: list[str], *, source_label: str = "", card_metadata: dict | None = None) -> tuple[list[str], list[str]]:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return [], [tr("editor.queue.not_initialized")]

    existing = {_editor_queue_key(path) for path in _editor_queue_paths(self)}
    accepted: list[str] = []
    rejected: list[str] = []
    old_updates = table.updatesEnabled()
    signal_blocker = QSignalBlocker(table)
    table.setUpdatesEnabled(False)
    try:
        for raw in paths or []:
            path = str(raw or "").strip()
            if not path:
                continue
            p = Path(path)
            key = _editor_queue_key(p)
            if key in existing:
                rejected.append(tr("editor.queue.reject.duplicate", name=p.name))
                continue
            if not p.is_file() or p.suffix.lower() != ".png":
                rejected.append(tr("editor.queue.reject.not_png", name=p.name))
                continue
            metadata = _editor_queue_metadata_for_path(card_metadata, p)
            if _editor_queue_metadata_is_character(metadata):
                game = _editor_queue_game_from_metadata(metadata) or "kk"
                name = str(metadata.get("name") or "").strip() or p.stem
            else:
                try:
                    info = detect_card(
                        p,
                        use_optional_kkloader=False,
                        compute_sha256=False,
                        extract_dependencies=False,
                    )
                    if info.card_type not in _CHARACTER_CARD_TYPES:
                        rejected.append(tr("editor.queue.reject.not_character", name=p.name))
                        continue
                    game = "kks" if info.card_type == "kks_character" else "kk"
                    name = str(getattr(info, "character_name", "") or "").strip()
                    if not name:
                        edit_info = load_character_edit_info(p)
                        name = edit_info.display_name
                        game = str(edit_info.game_key or game)
                except Exception as exc:
                    rejected.append(tr("editor.queue.reject.read_failed", name=p.name, error=exc))
                    continue
            _add_editor_queue_row(self, str(p), name=name or p.stem, game=game)
            existing.add(key)
            accepted.append(str(p))
    finally:
        table.setUpdatesEnabled(old_updates)
        del signal_blocker
        table.viewport().update()
        table.update()

    _update_editor_queue_buttons(self)
    if accepted:
        key = "editor.queue.added_from" if source_label else "editor.queue.added"
        _set_editor_report_text(self, tr(key, source=source_label, count=len(accepted)))
        if hasattr(self, "log"):
            self.log(tr("editor.log.queue_added", count=len(accepted)))
    return accepted, rejected


def _mark_no_auto_scale_tree(widget: QWidget):
    """让指定区域不参与全局窗口缩放，避免上方固定区域被压扁或撑开。"""
    def mark_layout(layout):
        if layout is None:
            return
        layout.setProperty("_no_auto_scale", True)
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item is None:
                continue
            mark_layout(item.layout())
            child_widget = item.widget()
            if child_widget is not None:
                child_widget.setProperty("_no_auto_scale", True)
                mark_layout(child_widget.layout())

    if widget is None:
        return
    widget.setProperty("_no_auto_scale", True)
    mark_layout(widget.layout())
    for child in widget.findChildren(QWidget):
        child.setProperty("_no_auto_scale", True)
        mark_layout(child.layout())


def _dropped_image_path(event) -> str:
    mime = event.mimeData()
    if mime is None or not mime.hasUrls():
        return ""
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        path = url.toLocalFile()
        if path and Path(path).suffix.lower() in _IMAGE_SUFFIXES:
            return path
    return ""


def _dropped_image_paths(event) -> list[str]:
    mime = event.mimeData()
    if mime is None or not mime.hasUrls():
        return []
    out: list[str] = []
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        path = url.toLocalFile()
        if path and Path(path).suffix.lower() in _IMAGE_SUFFIXES:
            out.append(path)
    return out


def _show_editor_load_progress(self, message: str | None = None) -> QProgressDialog:
    progress = QProgressDialog(
        message or tr("editor.read.loading"),
        "",
        0,
        4,
        self,
    )
    progress.setWindowTitle(tr("editor.read.loading_title"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.setCancelButton(None)
    progress.show()
    QApplication.processEvents()
    return progress


def _is_character_card_path(path: str) -> bool:
    if not path or Path(path).suffix.lower() != ".png":
        return False
    try:
        KoiCharacterData.load(path)
        return True
    except Exception:
        return False


def _image_draw_rect(image: QImage, bounds) -> QRectF:
    if image.isNull() or bounds.width() <= 0 or bounds.height() <= 0:
        return QRectF()
    scale = min(bounds.width() / image.width(), bounds.height() / image.height())
    width = image.width() * scale
    height = image.height() * scale
    return QRectF(
        bounds.x() + (bounds.width() - width) / 2,
        bounds.y() + (bounds.height() - height) / 2,
        width,
        height,
    )


def _largest_crop_rect(image: QImage, aspect: float) -> QRectF:
    if image.isNull():
        return QRectF()
    width = float(image.width())
    height = width / aspect
    if height > image.height():
        height = float(image.height())
        width = height * aspect
    x = (image.width() - width) / 2
    y = (image.height() - height) / 2
    return QRectF(x, y, width, height)


class _KoiPreviewCropWidget(QWidget):
    cropScaleChanged = Signal(int)
    cropOutputSizeChanged = Signal(QSize)

    def __init__(self, image: QImage, aspect: float, parent=None):
        super().__init__(parent)
        self.image = image
        self.aspect = aspect
        self.crop_scale = 100
        self.crop_rect = _largest_crop_rect(image, aspect)
        self._drag_offset = QPointF()
        self._dragging = False
        self.setMinimumSize(360, 430)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)

    def sizeHint(self):
        return QSize(420, 500)

    def set_crop_scale(self, value: int):
        base = _largest_crop_rect(self.image, self.aspect)
        if base.isNull():
            return
        self.crop_scale = max(25, min(100, int(value)))
        scale = self.crop_scale / 100.0
        center = self.crop_rect.center() if not self.crop_rect.isNull() else base.center()
        width = base.width() * scale
        height = base.height() * scale
        self.crop_rect = QRectF(center.x() - width / 2, center.y() - height / 2, width, height)
        self._clamp_crop()
        self.update()
        self.cropOutputSizeChanged.emit(self.output_size())

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        steps = max(1, round(abs(delta) / 120))
        direction = -1 if delta > 0 else 1
        value = max(25, min(100, self.crop_scale + direction * steps * 5))
        if value != self.crop_scale:
            self.set_crop_scale(value)
            self.cropScaleChanged.emit(value)
        event.accept()

    def _draw_rect(self) -> QRectF:
        return _image_draw_rect(self.image, self.rect().adjusted(10, 10, -10, -10))

    def _screen_crop_rect(self) -> QRectF:
        draw = self._draw_rect()
        if draw.isNull() or self.image.isNull():
            return QRectF()
        sx = draw.width() / self.image.width()
        sy = draw.height() / self.image.height()
        return QRectF(
            draw.x() + self.crop_rect.x() * sx,
            draw.y() + self.crop_rect.y() * sy,
            self.crop_rect.width() * sx,
            self.crop_rect.height() * sy,
        )

    def _image_pos_from_widget(self, pos) -> QPointF:
        draw = self._draw_rect()
        if draw.isNull() or self.image.isNull():
            return QPointF()
        x = (pos.x() - draw.x()) * self.image.width() / draw.width()
        y = (pos.y() - draw.y()) * self.image.height() / draw.height()
        return QPointF(x, y)

    def _clamp_crop(self):
        if self.image.isNull() or self.crop_rect.isNull():
            return
        width = min(self.crop_rect.width(), self.image.width())
        height = width / self.aspect
        if height > self.image.height():
            height = self.image.height()
            width = height * self.aspect
        x = min(max(self.crop_rect.x(), 0.0), max(0.0, self.image.width() - width))
        y = min(max(self.crop_rect.y(), 0.0), max(0.0, self.image.height() - height))
        self.crop_rect = QRectF(x, y, width, height)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._screen_crop_rect().contains(event.position()):
            self._dragging = True
            image_pos = self._image_pos_from_widget(event.position())
            self._drag_offset = image_pos - self.crop_rect.topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            image_pos = self._image_pos_from_widget(event.position())
            self.crop_rect.moveTopLeft(image_pos - self._drag_offset)
            self._clamp_crop()
            self.update()
            self.cropOutputSizeChanged.emit(self.output_size())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor("#1f2029"))
        draw = self._draw_rect()
        if draw.isNull():
            return
        painter.drawImage(draw, self.image)
        crop = self._screen_crop_rect()
        overlay = QColor(0, 0, 0, 115)
        painter.fillRect(QRectF(draw.left(), draw.top(), draw.width(), crop.top() - draw.top()), overlay)
        painter.fillRect(QRectF(draw.left(), crop.bottom(), draw.width(), draw.bottom() - crop.bottom()), overlay)
        painter.fillRect(QRectF(draw.left(), crop.top(), crop.left() - draw.left(), crop.height()), overlay)
        painter.fillRect(QRectF(crop.right(), crop.top(), draw.right() - crop.right(), crop.height()), overlay)
        painter.setPen(QPen(QColor("#ff79c6"), 2))
        painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        painter.drawRoundedRect(crop, 5, 5)
        painter.setPen(QPen(QColor(255, 255, 255, 155), 1))
        for i in (1, 2):
            x = crop.left() + crop.width() * i / 3
            y = crop.top() + crop.height() * i / 3
            painter.drawLine(int(x), int(crop.top()), int(x), int(crop.bottom()))
            painter.drawLine(int(crop.left()), int(y), int(crop.right()), int(y))

    def output_size(self) -> QSize:
        rect = self.crop_rect.toAlignedRect().intersected(self.image.rect())
        return rect.size() if rect.isValid() else QSize()

    def cropped_image(self, target_size: QSize | None = None) -> QImage:
        rect = self.crop_rect.toAlignedRect().intersected(self.image.rect())
        cropped = self.image.copy(rect)
        if cropped.isNull():
            return QImage()
        if target_size is None or not target_size.isValid() or target_size == cropped.size():
            return cropped
        return cropped.scaled(
            target_size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )


class KoiPreviewCropDialog(QDialog):
    def __init__(self, image_path: str, target_size: QSize, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("editor.crop.title"))
        self.target_size = target_size
        reader = QImageReader(image_path)
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            raise ValueError(tr("editor.crop.read_failed"))
        self.source_image = image.convertToFormat(QImage.Format.Format_ARGB32)
        aspect = target_size.width() / max(1, target_size.height())

        layout = QVBoxLayout(self)
        self.hint_label = QLabel()
        self.hint_label.setObjectName("ToolHintLabel")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self.crop_widget = _KoiPreviewCropWidget(self.source_image, aspect, self)
        self.crop_widget.cropOutputSizeChanged.connect(self._update_hint)
        layout.addWidget(self.crop_widget, 1)

        slider_row = QHBoxLayout()
        slider_label = QLabel(tr("editor.crop.range"))
        slider_label.setObjectName("FormLabel")
        self.scale_slider = QSlider(Qt.Orientation.Horizontal)
        self.scale_slider.setObjectName("KoiEditorRoundedSlider")
        self.scale_slider.setRange(25, 100)
        self.scale_slider.setValue(100)
        self.scale_slider.valueChanged.connect(self.crop_widget.set_crop_scale)
        self.crop_widget.cropScaleChanged.connect(self.scale_slider.setValue)
        slider_row.addWidget(slider_label)
        slider_row.addWidget(self.scale_slider, 1)
        layout.addLayout(slider_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, 650)
        self._update_hint(self.crop_widget.output_size())

    def _update_hint(self, output_size: QSize | None = None):
        if output_size is None or not output_size.isValid():
            output_size = self.crop_widget.output_size()
        self.hint_label.setText(tr(
            "editor.crop.hint",
            width=output_size.width(),
            height=output_size.height(),
            target_width=self.target_size.width(),
            target_height=self.target_size.height(),
        ))

    def output_image(self) -> QImage:
        return self.crop_widget.cropped_image()


class _KoiEditorDropFilter(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def eventFilter(self, watched, event):
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if _dropped_image_paths(event):
                event.acceptProposedAction()
                return True
        elif event_type == QEvent.Type.Drop:
            paths = _dropped_image_paths(event)
            if paths:
                if len(paths) == 1:
                    # Card detection itself parses the PNG and can take a few
                    # seconds for KKEx-heavy cards, so show feedback before
                    # deciding whether this is a card or an ordinary image.
                    progress = _show_editor_load_progress(
                        self.window, tr("editor.read.loading_check")
                    )
                    try:
                        is_card = _is_character_card_path(paths[0])
                    finally:
                        progress.close()
                        progress.deleteLater()
                    if is_card:
                        self.window.koi_editor_path_line.setText(paths[0])
                        load_edit_card(self.window)
                    else:
                        set_new_preview_image(self.window, paths[0], show_message=True)
                elif any(Path(path).suffix.lower() == ".png" for path in paths):
                    accepted, rejected = add_cards_to_editor_queue(
                        self.window, paths, source_label=tr("editor.source.drag_drop")
                    )
                    if rejected and not accepted:
                        QMessageBox.information(self.window, tr("common.information"), "\n".join(rejected[:12]))
                else:
                    set_new_preview_image(self.window, paths[0], show_message=True)
                event.acceptProposedAction()
                return True
        return False


def _install_editor_drop_support(self):
    drop_filter = _KoiEditorDropFilter(self)
    self.koi_editor_drop_filter = drop_filter
    for widget in [self.tab_koi_editor, *self.tab_koi_editor.findChildren(QWidget)]:
        widget.setAcceptDrops(True)
        widget.installEventFilter(drop_filter)


def _set_editor_text_tab(self, widget_name: str, text: str):
    widget = getattr(self, widget_name, None)
    if widget is None:
        self.koi_editor_report.setPlainText(text)
        return
    widget.setPlainText(text)
    tabs = getattr(self, "koi_editor_tabs", None)
    if tabs is not None:
        tabs.setCurrentWidget(widget)


def _set_editor_report_text(self, text: str):
    self.koi_editor_report.setPlainText(text)
    tabs = getattr(self, "koi_editor_tabs", None)
    if tabs is not None:
        tabs.setCurrentWidget(self.koi_editor_report)


def _append_editor_report_text(self, text: str):
    self.koi_editor_report.append(text)
    tabs = getattr(self, "koi_editor_tabs", None)
    if tabs is not None:
        tabs.setCurrentWidget(self.koi_editor_report)


def _conversion_confirm_text(report, target_label: str) -> str:
    lines = [tr("editor.convert.confirm", target=target_label)]
    if getattr(report, "warnings", None):
        lines.insert(-1, tr("editor.convert.plugin_warning"))
    return "\n".join(lines)


def _set_editor_summary(self, info=None, *, message: str = ""):
    title = getattr(self, "koi_editor_summary_title", None)
    meta = getattr(self, "koi_editor_summary_meta", None)
    detail = getattr(self, "koi_editor_summary_detail", None)
    extra = getattr(self, "koi_editor_summary_extra", None)
    if title is None or meta is None or detail is None or extra is None:
        return
    if info is None:
        title.setText(tr("editor.summary.not_loaded"))
        meta.setText(message or tr("editor.summary.drop_to_start"))
        detail.setText(tr("editor.summary.sync_hint"))
        extra.setText("")
        return

    display_name = info.display_name or Path(info.source_path).stem
    title.setText(display_name)
    meta.setText(tr(
        "editor.summary.meta",
        game=info.game_label or tr("common.unknown"),
        personality=info.personality_name or info.personality or tr("editor.value.not_read"),
    ))
    detail.setText(tr(
        "editor.summary.detail",
        blood=info.blood_type_name or tr("editor.value.not_read"),
        club=tr(f"editor.option.club.{info.club_activities}") if info.club_activities is not None else tr("editor.value.not_read"),
    ))
    extra.setText(tr(
        "editor.summary.extra",
        birthday=info.birthday or tr("editor.value.not_set"),
        enabled=sum(1 for value in info.denials.values() if value),
        total=len(info.denials),
    ))


def _format_float_values(values: list[float], *, columns: int = 4) -> list[str]:
    if not values:
        return [tr("editor.face.no_shape_values")]
    lines: list[str] = []
    for start in range(0, len(values), columns):
        parts = []
        for index, value in enumerate(values[start : start + columns], start):
            parts.append(f"{index:02d}: {float(value):.4f}")
        lines.append("    ".join(parts))
    return lines


def _parsed_card_detail_text(path: str) -> str:
    try:
        parsed = parse_character_card_ids(path)
    except Exception as exc:
        return tr("editor.detail.parse_failed", error=exc)
    lines = [
        tr("editor.detail.title"),
        tr("editor.report.path", value=parsed.source_path),
        tr("editor.detail.game_profile", value=parsed.profile_title),
        f"Header：{parsed.header}",
        tr("editor.report.version", value=parsed.version),
        f"ProductNo：{parsed.product_no}",
        "",
        "Custom",
        f"- Custom chunks：{parsed.custom.chunk_count}",
        f"- Head ID：{parsed.custom.face_style.head_id}",
        f"- Hair IDs: {parsed.custom.hair.part_ids or tr('editor.value.not_parsed')}",
        "",
        "Coordinate",
        tr("editor.detail.coordinate_count", count=len(parsed.coordinate.sets)),
    ]
    for coord in parsed.coordinate.sets[:8]:
        lines.extend(
            [
                f"  [{coord.index}] clothes={coord.clothes_part_ids or tr('common.none')}",
                f"      sub={coord.sub_part_ids or tr('common.none')}",
                f"      accessories={coord.accessory_ids or tr('common.none')}",
            ]
        )
    warnings = list(parsed.warnings) + list(parsed.custom.warnings) + list(parsed.coordinate.warnings)
    if warnings:
        lines.extend(["", tr("editor.report.warnings")])
        lines.extend(f"- {item}" for item in warnings)
    return "\n".join(lines)


def _face_shape_text(path: str) -> str:
    try:
        parsed = parse_character_card_ids(path)
    except Exception as exc:
        return tr("editor.face.parse_failed", error=exc)
    face = parsed.custom.face_style
    lines = [
        tr("editor.face.title"),
        f"Face version: {face.version or tr('common.unknown')}",
        f"Head ID：{face.head_id}",
        f"Eyebrow ID：{face.eyebrow_id}",
        f"Pupil IDs: {face.pupil_ids or tr('editor.value.not_parsed')}",
        f"Eyeline：{face.eyeline_up_id} / {face.eyeline_down_id}",
        f"Skin ID：{face.skin_id}",
        f"Detail ID / power：{face.detail_id} / {face.detail_power:.4f}",
        f"Mole ID：{face.mole_id}",
        f"Base makeup：eyeshadow={face.base_makeup.eyeshadow_id}, cheek={face.base_makeup.cheek_id}, lip={face.base_makeup.lip_id}",
        "",
        tr("editor.face.shape_count", count=len(face.shape_value_face)),
        "",
    ]
    lines.extend(_format_float_values(face.shape_value_face))
    hints = face.texture_hints()
    if hints:
        lines.extend(["", tr("editor.face.texture_hints")])
        for key, values in hints.items():
            lines.append(f"- {key}: {', '.join(values[:12])}")
    if face.warnings:
        lines.extend(["", tr("editor.report.warnings")])
        lines.extend(f"- {item}" for item in face.warnings)
    return "\n".join(lines)


def _update_card_preview(self, path: str = ""):
    label = getattr(self, "koi_editor_preview_label", None)
    if label is None:
        return
    if not path or not Path(path).is_file():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText(tr("editor.preview.drop_card"))
        return
    target = QSize(max(10, label.width()), max(10, label.height()))
    if target.width() <= 8 or target.height() <= 8:
        target = QSize(_PREVIEW_LABEL_WIDTH, _PREVIEW_LABEL_HEIGHT)

    pixmap = QPixmap()
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original_size = reader.size()
        if original_size.isValid():
            scaled_size = QSize(original_size)
            scaled_size.scale(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            reader.setScaledSize(scaled_size)
        image = reader.read()
        if not image.isNull():
            pixmap = QPixmap.fromImage(image)
    except Exception:
        pixmap = QPixmap()

    if pixmap.isNull():
        fallback = QPixmap(path)
        if not fallback.isNull():
            pixmap = fallback.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.FastTransformation,
            )

    if pixmap.isNull():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText(tr("editor.preview.unreadable"))
        return
    label.setProperty("_preview_path", path)
    label.setText("")
    label.setPixmap(_fit_manage_preview_pixmap(pixmap, target))


def set_new_preview_image(self, path: str = "", *, show_message: bool = False) -> bool:
    label = getattr(self, "koi_editor_new_preview_label", None)
    if label is None:
        return False
    if not path or not Path(path).is_file():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText(tr("editor.preview.drop_new"))
        self.koi_editor_new_preview_path = ""
        return False

    target = QSize(max(10, label.width()), max(10, label.height()))
    if target.width() <= 8 or target.height() <= 8:
        target = QSize(_PREVIEW_LABEL_WIDTH, _PREVIEW_LABEL_HEIGHT)

    pixmap = QPixmap()
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original_size = reader.size()
        if original_size.isValid():
            scaled_size = QSize(original_size)
            scaled_size.scale(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            reader.setScaledSize(scaled_size)
        image = reader.read()
        if not image.isNull():
            pixmap = QPixmap.fromImage(image)
    except Exception:
        pixmap = QPixmap()

    if pixmap.isNull():
        QMessageBox.warning(self, tr("editor.image.read_failed_title"), tr("editor.preview.drop_read_failed"))
        return False

    self.koi_editor_new_preview_path = str(path)
    label.setProperty("_preview_path", str(path))
    label.setText("")
    label.setPixmap(_fit_manage_preview_pixmap(pixmap, target))
    if show_message:
        _set_editor_report_text(self, tr("editor.preview.new_loaded", path=path))
    return True


def _texture_key(value) -> str:
    return f"{type(value).__name__}:{value!s}"


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            widget.deleteLater()
        elif child_layout is not None:
            _clear_layout(child_layout)


def _bytes_preview_pixmap(data: bytes, target: QSize = QSize(150, 150)) -> QPixmap:
    image = QImage.fromData(data)
    if image.isNull():
        return QPixmap()
    scaled = image.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return QPixmap.fromImage(scaled)


class _TexturePreviewLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def _normal_encoding(image: QImage) -> str:
    """Guess the packed normal convention used by the source texture.

    MaterialEditor cards commonly store DXT5nm-like normals (green/alpha),
    while ordinary imported normal PNGs use RGB.  This is only for preview;
    the original bytes are never rewritten.
    """
    sample = image.pixelColor(image.width() // 2, image.height() // 2)
    if sample.blue() > sample.red() + 24 and sample.blue() > sample.green() + 24:
        return "rgb"
    if image.hasAlphaChannel() and sample.alpha() < 245:
        return "green_alpha"
    return "rgb"


def _decoded_normal_pixmap(data: bytes, target: QSize, *, lit: bool = False) -> QPixmap:
    image = QImage.fromData(data)
    if image.isNull():
        return QPixmap()
    scaled = image.convertToFormat(QImage.Format.Format_RGBA8888).scaled(
        target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    encoding = _normal_encoding(scaled)
    output = QImage(scaled.size(), QImage.Format.Format_RGBA8888)
    if lit:
        lx, ly, lz = 0.35, -0.45, 0.82
        length = math.sqrt(lx * lx + ly * ly + lz * lz)
        lx, ly, lz = lx / length, ly / length, lz / length
    for y in range(scaled.height()):
        for x in range(scaled.width()):
            color = scaled.pixelColor(x, y)
            if encoding == "green_alpha":
                nx = color.alpha() / 127.5 - 1.0
                ny = color.green() / 127.5 - 1.0
            else:
                nx = color.red() / 127.5 - 1.0
                ny = color.green() / 127.5 - 1.0
            length_sq = nx * nx + ny * ny
            nz = math.sqrt(max(0.0, 1.0 - length_sq))
            if lit:
                intensity = max(0.0, nx * lx + ny * ly + nz * lz)
                value = int(255 * (0.16 + 0.84 * intensity))
                output.setPixelColor(x, y, QColor(value, value, value, 255))
            else:
                output.setPixelColor(
                    x,
                    y,
                    QColor(
                        int((nx * 0.5 + 0.5) * 255),
                        int((ny * 0.5 + 0.5) * 255),
                        int((nz * 0.5 + 0.5) * 255),
                        255,
                    ),
                )
    return QPixmap.fromImage(output)


def _texture_preview_pixmap(item: dict, target: QSize, mode: str = "raw") -> QPixmap:
    data = item.get("data", b"")
    if mode == "normal":
        return _decoded_normal_pixmap(data, target)
    if mode == "lit":
        return _decoded_normal_pixmap(data, target, lit=True)
    return _bytes_preview_pixmap(data, target)


class _TextureZoomView(QScrollArea):
    zoomChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("KoiEditorTextureZoomView")
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().installEventFilter(self)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setObjectName("KoiEditorTextureZoomImage")
        self._label.installEventFilter(self)
        self.setWidget(self._label)
        self._item: dict | None = None
        self._mode = "raw"
        self._fit_scale = 1.0
        self._scale = 1.0
        self._source_size = QSize(1, 1)
        self._dragging = False
        self._drag_start = None
        self._drag_scroll_start = (0, 0)

    def set_preview(self, item: dict, mode: str = "raw") -> None:
        self._item = item
        self._mode = mode or "raw"
        width = int(item.get("width", 0) or 0)
        height = int(item.get("height", 0) or 0)
        if width <= 0 or height <= 0:
            source = QImage.fromData(item.get("data", b""))
            width, height = max(1, source.width()), max(1, source.height())
        self._source_size = QSize(width, height)
        self.fit_to_window()

    def fit_to_window(self) -> None:
        if self._item is None:
            return
        viewport = self.viewport().size()
        if viewport.width() <= 8 or viewport.height() <= 8:
            QTimer.singleShot(0, self.fit_to_window)
            return
        self._fit_scale = min(
            viewport.width() / max(1, self._source_size.width()),
            viewport.height() / max(1, self._source_size.height()),
            1.0,
        )
        self._scale = self._fit_scale
        self._render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._item is not None:
            # Keep the initial fit useful when the dialog is resized, while
            # leaving an explicit zoom level untouched afterwards.
            if abs(self._scale - self._fit_scale) < 1e-6:
                self.fit_to_window()

    def _viewport_position(self, watched, event):
        point = event.position().toPoint()
        if watched is self._label:
            return self._label.mapTo(self.viewport(), point)
        return point

    def eventFilter(self, watched, event):
        if not hasattr(self, "_label"):
            return super().eventFilter(watched, event)
        if watched in (self.viewport(), self._label):
            event_type = event.type()
            if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._dragging = True
                self._drag_start = self._viewport_position(watched, event)
                self._drag_scroll_start = (
                    self.horizontalScrollBar().value(),
                    self.verticalScrollBar().value(),
                )
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if event_type == QEvent.Type.MouseMove and self._dragging and self._drag_start is not None:
                current = self._viewport_position(watched, event)
                delta = current - self._drag_start
                self.horizontalScrollBar().setValue(self._drag_scroll_start[0] - delta.x())
                self.verticalScrollBar().setValue(self._drag_scroll_start[1] - delta.y())
                return True
            if event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._dragging = False
                self._drag_start = None
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
                return True
            if event_type == QEvent.Type.Wheel and self._item is not None:
                delta = event.angleDelta().y()
                if delta:
                    self._zoom_at(self._viewport_position(watched, event), delta)
                    return True
        return super().eventFilter(watched, event)

    def _center_offset(self) -> tuple[int, int]:
        viewport = self.viewport().size()
        return (
            max(0, (viewport.width() - self._label.width()) // 2),
            max(0, (viewport.height() - self._label.height()) // 2),
        )

    def _zoom_at(self, cursor, delta: int) -> None:
        if self._item is None or delta == 0:
            return
        direction = 1 if delta > 0 else -1
        old_scale = self._scale
        old_offset = self._center_offset()
        old_scroll = (
            self.horizontalScrollBar().value(),
            self.verticalScrollBar().value(),
        )
        minimum = max(0.02, self._fit_scale * 0.2)
        maximum = max(minimum, self._fit_scale * 8.0)
        self._scale = max(minimum, min(maximum, self._scale * (1.2 if direction > 0 else 1 / 1.2)))
        self._render()
        factor = self._scale / max(1e-6, old_scale)
        # Scrollbar ranges are recalculated after the label geometry update;
        # apply the anchor on the next event-loop turn so the new range is
        # already available.
        QTimer.singleShot(
            0,
            lambda: self._set_scroll_anchor(cursor, old_scroll, old_offset, factor),
        )

    def _set_scroll_anchor(self, cursor, old_scroll, old_offset, factor) -> None:
        new_offset = self._center_offset()
        self.horizontalScrollBar().setValue(
            round((old_scroll[0] + cursor.x() - old_offset[0]) * factor + new_offset[0] - cursor.x())
        )
        self.verticalScrollBar().setValue(
            round((old_scroll[1] + cursor.y() - old_offset[1]) * factor + new_offset[1] - cursor.y())
        )
    def wheelEvent(self, event):
        if self._item is None or event.angleDelta().y() == 0:
            super().wheelEvent(event)
            return
        self._zoom_at(event.position().toPoint(), event.angleDelta().y())
        event.accept()

    def _render(self) -> None:
        if self._item is None:
            return
        size = QSize(
            max(1, int(self._source_size.width() * self._scale)),
            max(1, int(self._source_size.height() * self._scale)),
        )
        pixmap = _texture_preview_pixmap(self._item, size, self._mode)
        if pixmap.isNull():
            self._label.clear()
            return
        self._label.setFixedSize(pixmap.size())
        self._label.setPixmap(pixmap)
        percent = int(round(self._scale / max(1e-6, self._fit_scale) * 100))
        self.zoomChanged.emit(percent)


def _show_texture_preview_dialog(parent, item: dict) -> None:
    dialog = QDialog(parent)
    dialog.setObjectName("KoiEditorTexturePreviewDialog")
    dialog.setWindowTitle(tr("editor.texture.preview_title"))
    dialog.setMinimumSize(560, 520)
    dialog.resize(820, 720)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(10)

    heading = QLabel(_format_texture_meta(item))
    heading.setObjectName("KoiEditorTexturePreviewMeta")
    heading.setWordWrap(True)
    layout.addWidget(heading)

    preview = _TextureZoomView()
    preview.setMinimumSize(480, 420)
    layout.addWidget(preview, 1)

    zoom_hint = QLabel(tr("editor.texture.preview_zoom_hint"))
    zoom_hint.setObjectName("KoiEditorTexturePreviewHint")
    zoom_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(zoom_hint)

    properties = tuple(item.get("properties") or ())
    combo = None
    if any(name in {"NormalMap", "NormalMap2"} for name in properties):
        combo = QComboBox()
        combo.setObjectName("KoiEditorTexturePreviewDialogMode")
        combo.addItem(tr("editor.texture.preview_raw"), "raw")
        combo.addItem(tr("editor.texture.preview_normal"), "normal")
        combo.addItem(tr("editor.texture.preview_lit"), "lit")
        source_combo = item.get("preview_mode_combo")
        if source_combo is not None:
            current = source_combo.currentData()
            index = combo.findData(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        layout.addWidget(combo)

    def refresh(_index=0):
        mode = combo.currentData() if combo is not None else "raw"
        preview.set_preview(item, mode)

    preview.zoomChanged.connect(
        lambda percent: zoom_hint.setText(
            f"{tr('editor.texture.preview_zoom_hint')} · {percent}%"
        )
    )

    if combo is not None:
        combo.currentIndexChanged.connect(refresh)
    QTimer.singleShot(0, refresh)
    dialog.exec()


def _format_texture_meta(item: dict) -> str:
    fmt = item.get("format", "BIN")
    width = int(item.get("width", 0) or 0)
    height = int(item.get("height", 0) or 0)
    size = int(item.get("size", len(item.get("data", b""))) or 0)
    if size >= 1024 * 1024:
        size_text = f"{size / (1024 * 1024):.2f} MB"
    elif size >= 1024:
        size_text = f"{size / 1024:.1f} KB"
    else:
        size_text = f"{size} B"
    dimension = f"{width}×{height}" if width and height else tr("editor.texture.unknown_dimension")
    details = [dimension, size_text, fmt]
    if item.get("tex_id") is not None:
        details.insert(0, f"TexID: {item['tex_id']}")
    if item.get("usage_count") is not None:
        details.append(tr("editor.texture.usage", count=item.get("usage_count", 0)))
    if item.get("risk_plugins"):
        details.append(tr("editor.texture.risk_short", plugins=", ".join(item["risk_plugins"])))
    result = " | ".join(details)
    properties = tuple(item.get("properties") or ())
    if properties:
        result += "\n" + tr("editor.texture.properties", properties=", ".join(properties))
    return result


def _make_texture_card(self, item: dict, *, replaceable: bool, grid_kind: str):
    frame = QFrame()
    frame.setObjectName("KoiEditorTextureCard")
    frame.setProperty("textureKind", grid_kind)
    frame.setMinimumWidth(_TEXTURE_CARD_MIN_WIDTH)
    frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.setSpacing(5)

    check = QCheckBox(tr("editor.texture.select"))
    check.setObjectName("KoiEditorTextureCheckBox")
    layout.addWidget(check)
    image = _TexturePreviewLabel()
    image.setObjectName("KoiEditorTexturePreview")
    image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    image.setCursor(Qt.CursorShape.PointingHandCursor)
    image.setToolTip(tr("editor.texture.preview_click_hint"))
    image.clicked.connect(lambda row=item: _show_texture_preview_dialog(self, row))
    image.setMinimumSize(164, 150)
    image.setMaximumHeight(170)
    preview_target = QSize(164, 150)
    pixmap = _texture_preview_pixmap(item, preview_target)
    if pixmap.isNull():
        image.setText(tr("editor.texture.unpreviewable"))
    else:
        image.setPixmap(pixmap)
    layout.addWidget(image)

    properties = tuple(item.get("properties") or ())
    if any(name in {"NormalMap", "NormalMap2"} for name in properties):
        preview_mode = QComboBox()
        preview_mode.setObjectName("KoiEditorTexturePreviewMode")
        preview_mode.addItem(tr("editor.texture.preview_raw"), "raw")
        preview_mode.addItem(tr("editor.texture.preview_normal"), "normal")
        preview_mode.addItem(tr("editor.texture.preview_lit"), "lit")
        preview_mode.currentIndexChanged.connect(
            lambda _index, row=item, combo=preview_mode: _update_texture_preview(
                row, combo.currentData()
            )
        )
        layout.addWidget(preview_mode)
        item["preview_mode_combo"] = preview_mode

    source = QLabel(str(item.get("source", "")))
    source.setObjectName("KoiEditorTextureSource")
    source.setWordWrap(True)
    layout.addWidget(source)
    meta = QLabel(_format_texture_meta(item))
    meta.setObjectName("KoiEditorTextureMeta")
    meta.setWordWrap(True)
    layout.addWidget(meta)
    if item.get("risk_plugins"):
        warning = QLabel(tr("editor.texture.risk", plugins=", ".join(item["risk_plugins"])))
        warning.setObjectName("KoiEditorTextureWarning")
        warning.setWordWrap(True)
        layout.addWidget(warning)
    replace_button = QPushButton(tr("editor.texture.replace"))
    replace_button.setObjectName("KoiEditorTextureReplaceButton")
    replace_button.setEnabled(bool(replaceable))
    replace_button.clicked.connect(lambda _checked=False, row=item: _replace_texture_item(self, row))
    layout.addWidget(replace_button)

    item["checkbox"] = check
    item["image_label"] = image
    item["meta_label"] = meta
    item["replace_button"] = replace_button
    item["frame"] = frame
    return frame


def _update_texture_preview(item: dict, mode: str = "raw") -> None:
    label = item.get("image_label")
    if label is None:
        return
    target = QSize(max(10, label.width()), max(10, label.height()))
    if target.width() <= 8 or target.height() <= 8:
        target = QSize(164, 150)
    pixmap = _texture_preview_pixmap(item, target, mode)
    if pixmap.isNull():
        label.setText(tr("editor.texture.unpreviewable"))
    else:
        label.setText("")
        label.setPixmap(pixmap)


def _populate_texture_grid(self, layout, items: list[dict], *, grid_kind: str):
    _clear_layout(layout)
    if not items:
        empty = QLabel(tr("editor.texture.none"))
        empty.setObjectName("KoiEditorTextureEmpty")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(empty)
        return
    for item in items:
        card = _make_texture_card(self, item, replaceable=bool(item.get("replaceable")), grid_kind=grid_kind)
        layout.addWidget(card)


def _refresh_texture_summary(self):
    label = getattr(self, "koi_editor_texture_summary", None)
    if label is None:
        return
    pending = len(getattr(self, "koi_editor_texture_replacements", {}))
    total_bytes = sum(len(item.get("replacement_data") or item.get("data", b"")) for item in getattr(self, "koi_editor_texture_records", []))
    label.setText(tr("editor.texture.summary", count=len(getattr(self, "koi_editor_texture_records", [])), pending=pending, size=total_bytes))


def _refresh_texture_views(self, analysis: KKExAnalysis | None):
    self.koi_editor_texture_records = []
    if analysis is None:
        _populate_texture_grid(self, self.koi_editor_embedded_grid, [], grid_kind="embedded")
        _populate_texture_grid(self, self.koi_editor_material_grid, [], grid_kind="material")
        _populate_texture_grid(self, self.koi_editor_ksox_grid, [], grid_kind="ksox")
        _refresh_texture_summary(self)
        return

    ksox_by_data: dict[bytes, list] = {}
    for texture in analysis.ksox_textures:
        ksox_by_data.setdefault(texture.data, []).append(texture)

    embedded: list[dict] = []
    for image in analysis.embedded_images:
        matches = ksox_by_data.get(image.data, []) if image.source == "Block:KKEx" else []
        source = image.source
        if len(matches) == 1:
            source = tr("editor.texture.ksox_source", tex_id=matches[0].tex_id_text)
        embedded.append({
            "source": source,
            "index": image.index,
            "data": image.data,
            "format": image.image_format,
            "width": image.width,
            "height": image.height,
            "size": image.size,
            "replaceable": False,
            "kind": "embedded",
        })
    material: list[dict] = []
    for texture in analysis.textures:
        item = {
            "source": "MaterialEditor",
            "tex_id": texture.tex_id_text,
            "tex_id_value": texture.tex_id,
            "data": texture.data,
            "format": texture.image_format,
            "width": texture.width,
            "height": texture.height,
            "size": texture.size,
            "usage_count": texture.usage_count,
            "properties": list(texture.properties),
            "materials": list(texture.materials),
            "risk_plugins": list(texture.risk_plugins),
            "replaceable": texture.replaceable,
            "kind": "material",
        }
        material.append(item)
    ksox: list[dict] = []
    for texture in analysis.ksox_textures:
        item = {
            "source": tr("editor.texture.ksox_source", tex_id=texture.tex_id_text),
            "tex_id": texture.tex_id_text,
            "texture_key": texture.texture_key,
            "data": texture.data,
            "format": texture.image_format,
            "width": texture.width,
            "height": texture.height,
            "size": texture.size,
            "usage_count": texture.usage_count,
            "risk_plugins": list(texture.risk_plugins),
            "replaceable": texture.replaceable,
            "kind": "ksox",
        }
        ksox.append(item)
    self.koi_editor_texture_records = embedded + material + ksox
    _populate_texture_grid(self, self.koi_editor_embedded_grid, embedded, grid_kind="embedded")
    _populate_texture_grid(self, self.koi_editor_material_grid, material, grid_kind="material")
    _populate_texture_grid(self, self.koi_editor_ksox_grid, ksox, grid_kind="ksox")
    _refresh_texture_summary(self)


def _replace_texture_item(self, item: dict):
    kind = item.get("kind")
    if not item.get("replaceable") or kind not in {"material", "ksox"}:
        return
    path, _ = QFileDialog.getOpenFileName(self, tr("editor.texture.choose"), "", tr("editor.file.image_filter"))
    if not path:
        return
    try:
        data = Path(path).read_bytes()
        fmt = detect_image_format(data)
        if fmt not in {"PNG", "WEBP"}:
            raise ValueError(tr("editor.texture.only_png_webp"))
        original_data = item.setdefault("original_data", item["data"])
        if kind == "material":
            replacement = MaterialTextureReplacement(
                tex_id=item["tex_id_value"],
                replacement_bytes=data,
                original_bytes=original_data,
            )
            replacement_key = (kind, item["tex_id_value"])
        else:
            replacement = KSOXTextureReplacement(
                texture_key=item["texture_key"],
                replacement_bytes=data,
                original_bytes=original_data,
            )
            replacement_key = (kind, item["texture_key"])
        self.koi_editor_texture_replacements[_texture_key(replacement_key)] = replacement
        item["replacement_data"] = data
        item["data"] = data
        item["format"] = fmt
        item["size"] = len(data)
        item["width"], item["height"] = image_dimensions(data, fmt)
        combo = item.get("preview_mode_combo")
        _update_texture_preview(item, combo.currentData() if combo is not None else "raw")
        item["meta_label"].setText(_format_texture_meta(item))
        _refresh_texture_summary(self)
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.texture.replace_failed_title"), str(exc))


def _set_texture_selection(self, selected: bool):
    for item in getattr(self, "koi_editor_texture_records", []):
        checkbox = item.get("checkbox")
        if checkbox is not None:
            checkbox.setChecked(selected)


def _invert_texture_selection(self):
    for item in getattr(self, "koi_editor_texture_records", []):
        checkbox = item.get("checkbox")
        if checkbox is not None:
            checkbox.setChecked(not checkbox.isChecked())


def _export_selected_textures(self):
    selected = [item for item in getattr(self, "koi_editor_texture_records", []) if item.get("checkbox") and item["checkbox"].isChecked()]
    if not selected:
        QMessageBox.information(self, tr("common.information"), tr("editor.texture.select_first"))
        return
    target = QFileDialog.getExistingDirectory(self, tr("editor.texture.export_dir"))
    if not target:
        return
    output = Path(target)
    output.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    for index, item in enumerate(selected, 1):
        fmt = str(item.get("format", "BIN")).lower()
        stem = str(item.get("tex_id") or f"image_{index:03d}")
        safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in stem).strip(".") or f"image_{index:03d}"
        name = f"{safe}.{fmt}"
        counter = 2
        while name.casefold() in used or (output / name).exists():
            name = f"{safe}_{counter}.{fmt}"
            counter += 1
        used.add(name.casefold())
        (output / name).write_bytes(item.get("replacement_data") or item.get("data", b""))
    _set_editor_report_text(self, tr("editor.texture.exported", count=len(selected), path=str(output)))


def _refresh_kkex_views(self, card=None):
    analysis = None
    if card is not None:
        try:
            analysis = analyze_kkex(card)
        except Exception as exc:
            analysis = KKExAnalysis(warnings=[str(exc)])
    self.koi_last_kkex_analysis = analysis
    tree = getattr(self, "koi_editor_kkex_tree", None)
    detail = getattr(self, "koi_editor_kkex_detail", None)
    if tree is not None:
        tree.clear()
        tree.setHeaderLabels([tr("editor.kkex.plugin"), tr("editor.kkex.version"), tr("editor.kkex.fields"), tr("editor.kkex.size")])
        if analysis is not None:
            for plugin in analysis.plugins:
                item = QTreeWidgetItem([plugin.name, str(plugin.version or ""), str(len(plugin.keys)), str(plugin.raw_size)])
                item.setData(0, Qt.ItemDataRole.UserRole, plugin)
                tree.addTopLevelItem(item)
        tree.expandAll()
    if detail is not None:
        if analysis is None:
            detail.setPlainText(tr("editor.kkex.not_loaded"))
        else:
            lines = [
                tr("editor.kkex.summary", version=analysis.version, plugins=len(analysis.plugins), textures=len(analysis.textures)),
                tr("editor.kkex.mod_summary", uar=len(analysis.uar_entries), migration=len(analysis.migration_mods), madevil=len(analysis.madevil_resolution), plugin_list=len(analysis.plugin_list_tool)),
            ]
            if analysis.warnings:
                lines.extend(["", tr("editor.report.warnings"), *[f"- {warning}" for warning in analysis.warnings]])
            detail.setPlainText("\n".join(lines))
    _refresh_texture_views(self, analysis)


def _show_kkex_plugin_detail(self):
    item = self.koi_editor_kkex_tree.currentItem()
    plugin = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
    if plugin is None:
        return
    lines = [
        f"{plugin.name}",
        tr("editor.kkex.version", value=plugin.version or tr("common.unknown")),
        tr("editor.kkex.size", value=plugin.raw_size),
        tr("editor.kkex.fields", value=len(plugin.keys)),
    ]
    if plugin.keys:
        lines.extend(["", *[f"- {key}" for key in plugin.keys]])
    if plugin.preview_lines:
        lines.extend(["", *plugin.preview_lines])
    if plugin.error:
        lines.extend(["", tr("editor.report.warnings"), plugin.error])
    self.koi_editor_kkex_detail.setPlainText("\n".join(lines))


def _export_kkex_json(self):
    analysis = getattr(self, "koi_last_kkex_analysis", None)
    if analysis is None or not analysis.has_kkex:
        QMessageBox.information(self, tr("common.information"), tr("editor.kkex.not_available"))
        return
    source = Path(_current_source_path(self))
    target, _ = QFileDialog.getSaveFileName(self, tr("editor.kkex.export_json"), str(source.with_suffix(".kkex.json")), tr("editor.file.json_filter"))
    if target:
        Path(target).write_text(analysis.to_json(), encoding="utf-8")
        _set_editor_report_text(self, tr("editor.kkex.exported", path=target))


def _export_kkex_bin(self):
    analysis = getattr(self, "koi_last_kkex_analysis", None)
    if analysis is None or not analysis.raw_bytes:
        QMessageBox.information(self, tr("common.information"), tr("editor.kkex.not_available"))
        return
    source = Path(_current_source_path(self))
    target, _ = QFileDialog.getSaveFileName(self, tr("editor.kkex.export_bin"), str(source.with_suffix(".kkex.bin")), tr("editor.file.bin_filter"))
    if target:
        Path(target).write_bytes(analysis.raw_bytes)
        _set_editor_report_text(self, tr("editor.kkex.exported", path=target))


class _KKExPluginTree(QTreeWidget):
    """Plugin tree whose initial columns follow its viewport, not screen DPI."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._default_columns_applied = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self._default_columns_applied:
            # The viewport receives its final tab/splitter geometry after the
            # show event.  Applying on the next event-loop turn prevents fixed
            # logical pixels from overflowing at 125%-150% Windows scaling.
            QTimer.singleShot(0, self._apply_default_column_widths)

    def _apply_default_column_widths(self):
        if self._default_columns_applied or not self.isVisible():
            return
        available = self.viewport().width()
        # QStackedWidget can briefly show a newly inserted page at a tiny
        # construction-time geometry.  Waiting for a real editor viewport
        # avoids permanently recording those placeholder dimensions.
        if available < 320:
            return
        self.setColumnWidth(0, round(available * 0.68))
        self.setColumnWidth(1, round(available * 0.08))
        self.setColumnWidth(2, round(available * 0.08))
        # Column 3 is Stretch and therefore receives the remaining ~16%.
        self._default_columns_applied = True


def _build_kkex_view(self):
    panel = QWidget()
    panel.setObjectName("KoiEditorKKExPanel")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(8, 8, 8, 8)
    toolbar = _EditorFlowHeader("KoiEditorKKExToolbar")
    refresh = QPushButton(tr("editor.kkex.refresh"))
    refresh.setObjectName("KoiEditorHeaderActionButton")
    refresh.clicked.connect(lambda: load_edit_card(self))
    export_json = QPushButton(tr("editor.kkex.export_json"))
    export_json.setObjectName("KoiEditorHeaderActionButton")
    export_json.clicked.connect(lambda: _export_kkex_json(self))
    export_bin = QPushButton(tr("editor.kkex.export_bin"))
    export_bin.setObjectName("KoiEditorHeaderActionButton")
    export_bin.clicked.connect(lambda: _export_kkex_bin(self))
    toolbar.flow_layout.addWidget(refresh)
    toolbar.flow_layout.addWidget(export_json)
    toolbar.flow_layout.addWidget(export_bin)
    layout.addWidget(toolbar)
    splitter = QSplitter(Qt.Orientation.Vertical)
    splitter.setObjectName("KoiEditorKKExSplitter")
    splitter.setHandleWidth(8)
    tree = _KKExPluginTree()
    tree.setObjectName("KoiEditorKKExTree")
    tree.viewport().setObjectName("KoiEditorKKExViewport")
    tree.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    tree.setHeaderLabels([tr("editor.kkex.plugin"), tr("editor.kkex.version"), tr("editor.kkex.fields"), tr("editor.kkex.size")])
    tree_header = tree.header()
    tree_header.setStretchLastSection(False)
    for column in range(3):
        tree_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    tree_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
    # The first three sections remain interactive so their right edge follows
    # the pointer; the final size section absorbs later window resizing.
    tree.currentItemChanged.connect(lambda *_: _show_kkex_plugin_detail(self))
    detail = QTextEdit()
    detail.setObjectName("KoiEditorKKExDetail")
    detail.setReadOnly(True)
    splitter.addWidget(tree)
    splitter.addWidget(detail)
    # Keep the plugin inventory as the primary view by default.  The detail
    # pane remains draggable, but should not consume half the page on first
    # open (especially on shorter, high-DPI displays).
    splitter.setStretchFactor(0, 4)
    splitter.setStretchFactor(1, 1)
    splitter.setSizes([720, 180])
    layout.addWidget(splitter, 1)
    self.koi_editor_kkex_splitter = splitter
    self.koi_editor_kkex_tree = tree
    self.koi_editor_kkex_detail = detail
    return panel


def _build_texture_view(self):
    panel = QWidget()
    panel.setObjectName("KoiEditorTexturePanel")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(8, 8, 8, 8)
    toolbar = _EditorFlowHeader("KoiEditorTextureToolbarHost")
    for text, callback in (
        (tr("editor.texture.select_all"), lambda: _set_texture_selection(self, True)),
        (tr("editor.texture.select_none"), lambda: _set_texture_selection(self, False)),
        (tr("editor.texture.invert"), lambda: _invert_texture_selection(self)),
        (tr("editor.texture.export_selected"), lambda: _export_selected_textures(self)),
    ):
        button = QPushButton(text)
        button.setObjectName("KoiEditorTextureToolbar")
        button.clicked.connect(callback)
        toolbar.flow_layout.addWidget(button)
    self.koi_editor_texture_summary = QLabel()
    self.koi_editor_texture_summary.setObjectName("KoiEditorTextureSummary")
    self.koi_editor_texture_summary.setWordWrap(True)
    self.koi_editor_texture_summary.setMinimumWidth(210)
    toolbar.flow_layout.addWidget(self.koi_editor_texture_summary)
    layout.addWidget(toolbar)
    tabs = QTabWidget()
    tabs.setObjectName("KoiEditorTextureTabs")

    def texture_scroll_panel():
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("KoiEditorTextureScroll")
        # Texture cards reflow inside the viewport.  A horizontal scrollbar
        # would conceal the layout bug and leave the last column half visible.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        content.setObjectName("KoiEditorTextureFlowContent")
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        flow = ResourceFlowLayout(
            content,
            horizontal_spacing=12,
            vertical_spacing=12,
            preferred_item_width=_TEXTURE_CARD_PREFERRED_WIDTH,
            fill_rows=True,
            max_columns=_TEXTURE_CARD_MAX_COLUMNS,
        )
        flow.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(content)
        return scroll, content, flow

    embedded_scroll, embedded_content, embedded_grid = texture_scroll_panel()
    material_scroll, material_content, material_grid = texture_scroll_panel()
    ksox_scroll, ksox_content, ksox_grid = texture_scroll_panel()
    tabs.addTab(embedded_scroll, tr("editor.texture.embedded_tab"))
    tabs.addTab(material_scroll, tr("editor.texture.material_tab"))
    tabs.addTab(ksox_scroll, tr("editor.texture.ksox_tab"))
    layout.addWidget(tabs, 1)
    self.koi_editor_texture_tabs = tabs
    self.koi_editor_embedded_grid = embedded_grid
    self.koi_editor_material_grid = material_grid
    self.koi_editor_ksox_grid = ksox_grid
    self.koi_editor_texture_flow_contents = (
        embedded_content,
        material_content,
        ksox_content,
    )
    self.koi_editor_texture_records = []
    self.koi_editor_texture_replacements = {}
    _refresh_texture_summary(self)
    return panel


def setup_koi_editor_page(window):
    self = window
    self.tab_koi_editor.setObjectName("KoiEditorPage")
    layout = QVBoxLayout(self.tab_koi_editor)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.setProperty("_no_auto_scale", True)

    self.koi_editor_path_line = _path_line(tr("editor.select.placeholder"))
    self.koi_editor_path_line.setParent(self.tab_koi_editor)
    self.koi_editor_path_line.hide()
    self.koi_editor_new_preview_path = ""

    group_fields, fields_card_layout = self.create_card("", "KoiSharePanel")
    fields_card_layout.setContentsMargins(0, 0, 0, 0)
    fields_card_layout.setSpacing(0)

    fields_scroll = QScrollArea()
    fields_scroll.setObjectName("KoiEditorFieldsScroll")
    fields_scroll.setFrameShape(QFrame.Shape.NoFrame)
    fields_scroll.setWidgetResizable(True)
    fields_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    fields_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    fields_scroll.viewport().setAutoFillBackground(False)
    fields_scroll.setStyleSheet(
        "QScrollArea#KoiEditorFieldsScroll { background: transparent; border: none; }"
        "QScrollArea#KoiEditorFieldsScroll QWidget#qt_scrollarea_viewport { background: transparent; }"
        "QScrollArea#KoiEditorFieldsScroll QWidget#KoiEditorFieldsContent { background: transparent; }"
    )

    fields_content = QWidget()
    fields_content.setObjectName("KoiEditorFieldsContent")
    fields_content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    fields_layout = QVBoxLayout(fields_content)
    _apply_editor_card_layout(fields_layout)
    fields_scroll.setWidget(fields_content)
    fields_card_layout.addWidget(fields_scroll)
    self.koi_editor_fields_scroll = fields_scroll
    self.koi_editor_fields_scrollbars = FloatingScrollBars(fields_scroll)
    main_splitter = QSplitter(Qt.Orientation.Horizontal)
    main_splitter.setObjectName("KoiEditorSplitter")
    main_splitter.setChildrenCollapsible(False)
    main_splitter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    # 基础字段放在左侧窄栏，右侧留给详情、JSON 和捏脸数据。
    group_fields.setProperty("_no_auto_scale", True)
    group_fields.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    group_fields.setMinimumWidth(_LEFT_EDITOR_MIN_WIDTH)
    group_fields.setMaximumWidth(_LEFT_EDITOR_MAX_WIDTH)
    group_fields.setMinimumHeight(_FIELDS_CARD_HEIGHT)
    fields_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    title_label = QLabel(tr("editor.read_write"))
    title_label.setObjectName("CardTitle")
    action_buttons = [
        _editor_action_button(tr("editor.save_as"), lambda: save_edit_card_as(self)),
        _editor_action_button(tr("editor.overwrite"), lambda: overwrite_edit_card(self)),
        _editor_action_button(tr("editor.convert"), lambda: convert_edit_card_game(self), tr("editor.convert_tooltip")),
    ]
    for button in action_buttons:
        button.setObjectName("KoiEditorHeaderActionButton")
    btn_replace_preview = QPushButton(tr("editor.replace_preview"))
    btn_replace_preview.setObjectName("KoiEditorHeaderActionButton")
    btn_replace_preview.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_replace_preview.setToolTip(tr("editor.replace_preview_tooltip"))
    btn_replace_preview.clicked.connect(lambda: replace_card_preview_image(self))
    self.koi_editor_header_action_buttons = (*action_buttons, btn_replace_preview)
    self.refresh_koi_editor_theme_local_styles = lambda: refresh_koi_editor_theme_local_styles(self)
    refresh_koi_editor_theme_local_styles(self)
    fields_layout.addWidget(
        _editor_flow_header(
            title_label,
            (*action_buttons, btn_replace_preview),
            "KoiEditorFieldsHeader",
        )
    )

    summary_frame = QFrame()
    summary_frame.setObjectName("KoiEditorSummaryFrame")
    summary_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    summary_frame.setMinimumWidth(220)
    summary_frame.setFixedHeight(_PREVIEW_FRAME_HEIGHT + 22)
    summary_layout = QVBoxLayout(summary_frame)
    summary_layout.setContentsMargins(12, 12, 12, 12)
    summary_layout.setSpacing(8)
    self.koi_editor_summary_title = QLabel()
    self.koi_editor_summary_title.setObjectName("CardTitle")
    self.koi_editor_summary_title.setWordWrap(True)
    self.koi_editor_summary_meta = QLabel()
    self.koi_editor_summary_meta.setObjectName("FormLabel")
    self.koi_editor_summary_meta.setWordWrap(True)
    self.koi_editor_summary_detail = QLabel()
    self.koi_editor_summary_detail.setObjectName("FormLabel")
    self.koi_editor_summary_detail.setWordWrap(True)
    self.koi_editor_summary_extra = QLabel()
    self.koi_editor_summary_extra.setObjectName("FormLabel")
    self.koi_editor_summary_extra.setWordWrap(True)
    summary_layout.addWidget(self.koi_editor_summary_title)
    summary_layout.addWidget(self.koi_editor_summary_meta)
    summary_layout.addWidget(self.koi_editor_summary_detail)
    summary_layout.addWidget(self.koi_editor_summary_extra)
    summary_layout.addStretch(1)
    _set_editor_summary(self)

    preview_widget = QWidget()
    preview_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    preview_row = QHBoxLayout(preview_widget)
    preview_row.setContentsMargins(0, 0, 0, 0)
    preview_row.setSpacing(12)

    def preview_column(title: str, label: QLabel) -> QWidget:
        column = QWidget()
        column.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        column_layout = QVBoxLayout(column)
        column_layout.setContentsMargins(0, 0, 0, 0)
        column_layout.setSpacing(4)
        title_label = QLabel(title)
        title_label.setObjectName("FormLabel")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setFixedHeight(18)
        frame = QFrame()
        frame.setObjectName("KoiEditorPreviewFrame")
        frame.setProperty("_no_auto_scale", True)
        frame.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        frame.setFixedSize(_PREVIEW_FRAME_WIDTH, _PREVIEW_FRAME_HEIGHT)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.setSpacing(0)
        label.setObjectName("KoiEditorPreviewLabel")
        label.setProperty("koiEditorReadWritePreview", True)
        label.setProperty("_no_auto_scale", True)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setMinimumSize(_PREVIEW_LABEL_WIDTH, _PREVIEW_LABEL_HEIGHT)
        label.setMaximumSize(_PREVIEW_LABEL_WIDTH, _PREVIEW_LABEL_HEIGHT)
        label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        frame_layout.addWidget(label, 1)
        column_layout.addWidget(title_label)
        column_layout.addWidget(frame)
        return column

    self.koi_editor_preview_label = QLabel(tr("editor.preview.drop_card"))
    self.koi_editor_new_preview_label = QLabel(tr("editor.preview.drop_new"))
    preview_row.addWidget(preview_column(tr("editor.preview.current"), self.koi_editor_preview_label))
    preview_row.addSpacing(8)
    preview_row.addWidget(preview_column(tr("editor.preview.new"), self.koi_editor_new_preview_label))

    form_widget = QWidget()
    form_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    form_layout = QVBoxLayout(form_widget)
    form_layout.setContentsMargins(0, 0, 0, 0)
    form_layout.setSpacing(5)

    top_fields_widget = QWidget()
    top_fields_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    grid = QGridLayout(top_fields_widget)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(_COMPACT_FORM_SPACING)
    grid.setColumnMinimumWidth(0, 42)
    grid.setColumnMinimumWidth(1, 184)
    grid.setColumnStretch(0, 0)
    grid.setColumnStretch(1, 1)
    for row_index in range(8):
        grid.setRowMinimumHeight(row_index, _COMPACT_ROW_HEIGHT)

    self.koi_edit_lastname = _edit_line(tr("editor.field.lastname_placeholder"))
    self.koi_edit_firstname = _edit_line(tr("editor.field.firstname_placeholder"))
    self.koi_edit_nickname = _edit_line(tr("editor.field.nickname_placeholder"))
    self.koi_edit_personality = _personality_combo()
    _populate_personality_combo(self.koi_edit_personality)
    self.koi_edit_fullname = _readonly_line(tr("editor.field.fullname_placeholder"))
    self.koi_edit_blood_type = _value_combo(BLOOD_TYPE_OPTIONS)
    self.koi_edit_club_activities = _value_combo(
        CLUB_ACTIVITY_OPTIONS, label_key_prefix="editor.option.club"
    )
    self.koi_edit_birth_month = _birth_spin(12)
    self.koi_edit_birth_day = _birth_spin(31)
    self.koi_edit_comment = _edit_line(tr("editor.field.comment_placeholder"))

    birth_row = QHBoxLayout()
    birth_row.setContentsMargins(0, 0, 0, 0)
    birth_row.setSpacing(8)
    month_label = QLabel(tr("editor.field.month"))
    month_label.setObjectName("FormLabel")
    month_label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    month_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    birth_row.addWidget(month_label)
    birth_row.addWidget(self.koi_edit_birth_month)
    day_label = QLabel(tr("editor.field.day"))
    day_label.setObjectName("FormLabel")
    day_label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    day_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    birth_row.addWidget(day_label)
    birth_row.addWidget(self.koi_edit_birth_day)
    birth_row.setStretch(1, 1)
    birth_row.setStretch(3, 1)

    birth_widget = QWidget()
    birth_widget.setLayout(birth_row)
    birth_widget.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    birth_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    _add_field(grid, 0, tr("editor.field.lastname"), self.koi_edit_lastname)
    _add_field(grid, 1, tr("editor.field.firstname"), self.koi_edit_firstname)
    _add_field(grid, 2, tr("editor.field.nickname"), self.koi_edit_nickname)
    _add_field(grid, 3, tr("editor.field.personality"), self.koi_edit_personality)
    _add_field(grid, 4, tr("editor.field.fullname"), self.koi_edit_fullname)
    _add_field(grid, 5, tr("editor.field.comment"), self.koi_edit_comment)
    _add_field(grid, 6, tr("editor.field.blood"), self.koi_edit_blood_type)
    _add_field(grid, 7, tr("editor.field.club"), self.koi_edit_club_activities)
    form_layout.addWidget(top_fields_widget)

    lower_grid = QGridLayout()
    lower_grid.setContentsMargins(0, 0, 0, 0)
    lower_grid.setHorizontalSpacing(8)
    lower_grid.setVerticalSpacing(5)
    lower_grid.setColumnMinimumWidth(0, 42)
    lower_grid.setColumnStretch(0, 0)
    lower_grid.setColumnStretch(1, 1)
    birth_form_label = QLabel(tr("editor.field.birthday"))
    birth_form_label.setObjectName("FormLabel")
    birth_form_label.setMinimumWidth(42)
    birth_form_label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    birth_form_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    lower_grid.addWidget(birth_form_label, 0, 0, Qt.AlignmentFlag.AlignVCenter)
    lower_grid.addWidget(birth_widget, 0, 1, Qt.AlignmentFlag.AlignVCenter)
    form_layout.addLayout(lower_grid)

    profile_tabs = QTabWidget()
    profile_tabs.setObjectName("KoiEditorTabs")
    make_tool_tabs_transparent(profile_tabs)
    profile_tabs.tabBar().setUsesScrollButtons(True)
    profile_tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
    profile_tabs.tabBar().setExpanding(False)
    profile_tabs.setFixedHeight(296)
    profile_tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    self.koi_editor_profile_tabs = profile_tabs

    answer_widget, self.koi_edit_answer_checks = _checkbox_grid(
        ANSWER_FIELDS, label_key_prefix="editor.option.answer", columns=3
    )
    attribute_widget, self.koi_edit_attribute_checks = _checkbox_grid(
        ATTRIBUTE_FIELDS, label_key_prefix="editor.option.attribute", columns=3
    )

    h_widget = QWidget()
    h_layout = QVBoxLayout(h_widget)
    h_layout.setContentsMargins(0, 0, 0, 0)
    h_layout.setSpacing(6)
    weak_row = QHBoxLayout()
    weak_row.setContentsMargins(0, 0, 0, 0)
    weak_label = QLabel(tr("editor.field.weak_point"))
    weak_label.setObjectName("FormLabel")
    weak_label.setMinimumWidth(64)
    self.koi_edit_weak_point = _value_combo(
        WEAK_POINT_OPTIONS, label_key_prefix="editor.option.weak_point"
    )
    weak_row.addWidget(weak_label)
    weak_row.addWidget(self.koi_edit_weak_point, 1)
    h_layout.addLayout(weak_row)
    denial_widget, self.koi_edit_denial_checks = _checkbox_grid(
        DENIAL_FIELDS, label_key_prefix="editor.option.denial", columns=2
    )
    skin_widget, self.koi_edit_skin_effect_checks = _checkbox_grid(
        SKIN_EFFECT_FIELDS, label_key_prefix="editor.option.skin_effect", columns=1
    )
    h_layout.addWidget(denial_widget)
    h_layout.addWidget(skin_widget)
    h_layout.addStretch(1)

    profile_tabs.addTab(answer_widget, tr("editor.tab.questions"))
    profile_tabs.addTab(attribute_widget, tr("editor.tab.attributes"))
    profile_tabs.addTab(h_widget, tr("editor.tab.adult"))

    preview_top_row = QHBoxLayout()
    preview_top_row.setContentsMargins(0, 0, 0, 0)
    preview_top_row.setSpacing(22)
    preview_top_row.addWidget(summary_frame, 1, Qt.AlignmentFlag.AlignTop)
    preview_top_row.addWidget(preview_widget, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
    fields_layout.addLayout(preview_top_row)

    edit_content_row = QHBoxLayout()
    edit_content_row.setContentsMargins(0, 0, 0, 0)
    edit_content_row.setSpacing(18)
    edit_content_row.addWidget(form_widget, 1, Qt.AlignmentFlag.AlignTop)
    edit_content_row.addWidget(profile_tabs, 1, Qt.AlignmentFlag.AlignTop)
    fields_layout.addLayout(edit_content_row)

    _set_check_dict(self.koi_edit_answer_checks, {})
    _set_check_dict(self.koi_edit_attribute_checks, {})
    _set_check_dict(self.koi_edit_denial_checks, {})
    _set_check_dict(self.koi_edit_skin_effect_checks, {})

    queue_title = QLabel(tr("editor.queue.title"))
    queue_title.setObjectName("CardTitle")
    self.koi_editor_queue_load_button = QPushButton(tr("editor.queue.load"))
    self.koi_editor_queue_load_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_load_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_load_button.clicked.connect(lambda: load_selected_editor_queue_card(self))
    self.koi_editor_queue_remove_button = QPushButton(tr("editor.queue.remove"))
    self.koi_editor_queue_remove_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_remove_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_remove_button.clicked.connect(lambda: remove_selected_editor_queue_card(self))
    self.koi_editor_queue_clear_button = QPushButton(tr("editor.queue.clear"))
    self.koi_editor_queue_clear_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_clear_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_clear_button.clicked.connect(lambda: clear_editor_queue(self))
    self.koi_editor_queue_to_kk_button = QPushButton(tr("editor.queue.to_kk"))
    self.koi_editor_queue_to_kk_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_to_kk_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_to_kk_button.clicked.connect(lambda: batch_convert_editor_queue(self, "kk"))
    self.koi_editor_queue_to_kks_button = QPushButton(tr("editor.queue.to_kks"))
    self.koi_editor_queue_to_kks_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_to_kks_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_to_kks_button.clicked.connect(lambda: batch_convert_editor_queue(self, "kks"))
    queue_buttons = (
        self.koi_editor_queue_load_button,
        self.koi_editor_queue_remove_button,
        self.koi_editor_queue_clear_button,
        self.koi_editor_queue_to_kk_button,
        self.koi_editor_queue_to_kks_button,
    )
    fields_layout.addWidget(
        _editor_flow_header(queue_title, queue_buttons, "KoiEditorQueueHeader")
    )

    editor_queue_columns = _editor_queue_columns()
    self.koi_editor_queue_table = QTableWidget(0, len(editor_queue_columns))
    self.koi_editor_queue_table.setObjectName("KoiEditorQueueTable")
    self.koi_editor_queue_table.setHorizontalHeaderLabels(editor_queue_columns)
    self.koi_editor_queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    self.koi_editor_queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    self.koi_editor_queue_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    self.koi_editor_queue_table.setAlternatingRowColors(True)
    self.koi_editor_queue_table.setWordWrap(False)
    self.koi_editor_queue_table.verticalHeader().setVisible(False)
    self.koi_editor_queue_table.verticalHeader().setDefaultSectionSize(28)
    self.koi_editor_queue_table.setMinimumHeight(128)
    self.koi_editor_queue_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    queue_header_view = self.koi_editor_queue_table.horizontalHeader()
    queue_header_view.setFixedHeight(22)
    queue_header_view.setStretchLastSection(False)
    queue_header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    queue_header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
    queue_header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
    self.koi_editor_queue_table.setColumnWidth(1, 58)
    self.koi_editor_queue_table.setColumnWidth(2, 168)
    self.koi_editor_queue_table.itemSelectionChanged.connect(lambda: _update_editor_queue_buttons(self))
    self.koi_editor_queue_table.itemDoubleClicked.connect(lambda *_: load_selected_editor_queue_card(self))
    self.koi_editor_queue_scrollbars = FloatingScrollBars(self.koi_editor_queue_table)
    self.koi_editor_queue_table_frame = wrap_table(self.koi_editor_queue_table)
    fields_layout.addWidget(self.koi_editor_queue_table_frame, 1)
    _update_editor_queue_buttons(self)

    def refresh_fullname():
        text = " ".join(part for part in (self.koi_edit_lastname.text().strip(), self.koi_edit_firstname.text().strip()) if part).strip()
        self.koi_edit_fullname.setText(text)

    self.koi_edit_lastname.textChanged.connect(refresh_fullname)
    self.koi_edit_firstname.textChanged.connect(refresh_fullname)

    _mark_no_auto_scale_tree(group_fields)
    main_splitter.addWidget(group_fields)

    group_report, report_layout = self.create_card("", "KoiShareQueuePanel")
    _apply_editor_card_layout(report_layout)
    group_report.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    group_report.setMinimumHeight(0)
    report_title = QLabel(tr("editor.info.title"))
    report_title.setObjectName("CardTitle")
    btn_diff = QPushButton(tr("editor.diff"))
    btn_diff.setObjectName("KoiEditorHeaderActionButton")
    btn_diff.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_diff.setToolTip(tr("editor.diff"))
    btn_diff.clicked.connect(lambda: preview_edit_diff(self))
    btn_blocks = QPushButton("Block")
    btn_blocks.setObjectName("KoiEditorHeaderActionButton")
    btn_blocks.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_blocks.setToolTip(tr("editor.block_tooltip"))
    btn_blocks.clicked.connect(lambda: show_block_overview(self))
    btn_json = QPushButton("JSON")
    btn_json.setObjectName("KoiEditorHeaderActionButton")
    btn_json.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_json.setToolTip(tr("editor.json_tooltip"))
    btn_json.clicked.connect(lambda: show_inspection_json(self))
    btn_export_json = QPushButton(tr("editor.export_json"))
    btn_export_json.setObjectName("KoiEditorHeaderActionButton")
    btn_export_json.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_export_json.setToolTip(tr("editor.export_json_tooltip"))
    btn_export_json.clicked.connect(lambda: export_inspection_json_file(self))
    btn_plugin = QPushButton(tr("editor.plugin"))
    btn_plugin.setObjectName("KoiEditorHeaderActionButton")
    btn_plugin.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_plugin.setToolTip(tr("editor.plugin_tooltip"))
    btn_plugin.clicked.connect(lambda: show_plugin_compatibility_report(self))
    report_layout.addWidget(
        _editor_flow_header(
            report_title,
            (btn_diff, btn_blocks, btn_json, btn_export_json, btn_plugin),
            "KoiEditorReportHeader",
        )
    )
    self.koi_editor_tabs = QTabWidget()
    self.koi_editor_tabs.setObjectName("KoiEditorTabs")
    make_tool_tabs_transparent(self.koi_editor_tabs)
    self.koi_editor_tabs.tabBar().setUsesScrollButtons(True)
    self.koi_editor_tabs.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
    self.koi_editor_tabs.tabBar().setExpanding(False)
    self.koi_editor_tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report = QTextEdit()
    self.koi_editor_report.setReadOnly(True)
    self.koi_editor_report.setMinimumHeight(_REPORT_MIN_HEIGHT)
    self.koi_editor_report.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report.setPlaceholderText(tr("editor.report.placeholder"))
    self.koi_editor_detail_view = QTextEdit()
    self.koi_editor_detail_view.setReadOnly(True)
    self.koi_editor_detail_view.setPlaceholderText(tr("editor.detail.placeholder"))
    self.koi_editor_json_view = QTextEdit()
    self.koi_editor_json_view.setReadOnly(True)
    self.koi_editor_json_view.setPlaceholderText(tr("editor.json.placeholder"))
    self.koi_editor_face_view = QTextEdit()
    self.koi_editor_face_view.setReadOnly(True)
    self.koi_editor_face_view.setPlaceholderText(tr("editor.face.placeholder"))
    for tab in (self.koi_editor_report, self.koi_editor_detail_view, self.koi_editor_json_view, self.koi_editor_face_view):
        tab.setObjectName("KoiEditorTextView")
        tab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report_scrollbars = FloatingScrollBars(self.koi_editor_report)
    self.koi_editor_detail_scrollbars = FloatingScrollBars(self.koi_editor_detail_view)
    self.koi_editor_json_scrollbars = FloatingScrollBars(self.koi_editor_json_view)
    self.koi_editor_face_scrollbars = FloatingScrollBars(self.koi_editor_face_view)
    self.koi_editor_tabs.addTab(self.koi_editor_report, tr("editor.tab.report"))
    self.koi_editor_tabs.addTab(self.koi_editor_detail_view, tr("editor.tab.details"))
    self.koi_editor_tabs.addTab(self.koi_editor_json_view, tr("editor.tab.json"))
    self.koi_editor_tabs.addTab(self.koi_editor_face_view, tr("editor.tab.face"))
    self.koi_editor_kkex_view = _build_kkex_view(self)
    self.koi_editor_texture_view = _build_texture_view(self)
    self.koi_editor_tabs.addTab(self.koi_editor_kkex_view, tr("editor.tab.kkex"))
    self.koi_editor_tabs.addTab(self.koi_editor_texture_view, tr("editor.tab.texture"))
    report_layout.addWidget(self.koi_editor_tabs, 1)
    main_splitter.addWidget(group_report)
    main_splitter.setStretchFactor(0, 0)
    main_splitter.setStretchFactor(1, 1)
    main_splitter.setSizes([600, 900])
    layout.addWidget(main_splitter, 1)
    layout.setStretch(0, 1)
    _install_editor_drop_support(self)


def _apply_editor_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def choose_edit_card(self):
    path, _ = QFileDialog.getOpenFileName(
        self, tr("editor.file.choose_card"), "", tr("editor.file.png_filter")
    )
    if path:
        self.koi_editor_path_line.setText(path)
        load_edit_card(self)


def load_selected_editor_queue_card(self):
    path = _selected_editor_queue_path(self)
    if not path:
        QMessageBox.information(self, tr("common.information"), tr("editor.queue.select_first"))
        return
    if not Path(path).is_file():
        QMessageBox.warning(self, tr("editor.read.failed_title"), tr("editor.queue.file_missing"))
        _set_editor_queue_status(self, path, tr("editor.queue.status.missing"))
        return
    self.koi_editor_path_line.setText(path)
    load_edit_card(self)


def remove_selected_editor_queue_card(self):
    table = getattr(self, "koi_editor_queue_table", None)
    row = _selected_editor_queue_row(self)
    if table is None or row < 0:
        return
    table.removeRow(row)
    _update_editor_queue_buttons(self)


def clear_editor_queue(self):
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return
    table.setRowCount(0)
    _update_editor_queue_buttons(self)
    _set_editor_report_text(self, tr("editor.queue.cleared"))


def _refresh_editor_queue_type(self, path: str) -> None:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return
    try:
        info = load_character_edit_info(path)
        game = str(info.game_key or "")
        name = str(info.display_name or Path(path).stem)
    except Exception:
        return
    key = _editor_queue_key(path)
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        row_path = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
        if _editor_queue_key(row_path) == key:
            table.setItem(row, 0, _editor_queue_item(name, path=row_path))
            table.setItem(row, 1, _editor_queue_item(_editor_queue_type_label(game), path=row_path))
            return


def _batch_conversion_output_parent(self, target_game: str) -> str:
    key = _BATCH_CONVERSION_OUTPUT_KEYS.get(str(target_game or "").lower(), "")
    config = getattr(self, "koi_paths", {}) or {}
    return str(config.get(key, "") or "").strip() if key else ""


def _persist_batch_conversion_output_parent(self, target_game: str, path: str) -> None:
    key = _BATCH_CONVERSION_OUTPUT_KEYS.get(str(target_game or "").lower(), "")
    if not key:
        return
    config = getattr(self, "koi_paths", None)
    if not isinstance(config, dict):
        config = {}
        self.koi_paths = config
    config[key] = str(path)
    save = getattr(self, "save_config", None)
    if callable(save):
        save()


def _validate_batch_conversion_output_parent(path_text: str) -> tuple[bool, str]:
    text = str(path_text or "").strip()
    if not text:
        return False, "missing"
    try:
        path = Path(text)
        if not path.exists() or not path.is_dir():
            return False, "unavailable"
        if not os.access(path, os.W_OK):
            return False, "not_writable"
    except OSError:
        return False, "unavailable"
    return True, ""


class _BatchConversionDialog(QDialog):
    def __init__(self, window, target_game: str, entries: list[dict]):
        super().__init__(window)
        self.window = window
        self.target_game = target_game
        self.target_label = "KKS" if target_game == "kks" else "KK"
        self.convert_count = sum(1 for item in entries if item.get("game") and item.get("game") != target_game)
        self.copy_count = sum(1 for item in entries if item.get("game") == target_game)
        self.invalid_count = sum(1 for item in entries if not item.get("game"))
        self.task_folder_name = f"Character_Cards_to_{self.target_label}_{datetime.now():%Y%m%d_%H%M%S}"

        self.setWindowTitle(tr("editor.batch_convert.settings_title", target=self.target_label))
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = QLabel(tr("editor.batch_convert.settings_heading", target=self.target_label))
        title.setObjectName("CardTitle")
        layout.addWidget(title)

        summary = QLabel(
            tr(
                "editor.batch_convert.plan_summary",
                total=len(entries),
                convert=self.convert_count,
                copy=self.copy_count,
                invalid=self.invalid_count,
            )
        )
        summary.setObjectName("ToolDetailLabel")
        summary.setWordWrap(True)
        layout.addWidget(summary)

        path_label = QLabel(tr("editor.batch_convert.output_parent"))
        path_label.setObjectName("FormLabel")
        layout.addWidget(path_label)

        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_line = QLineEdit(_batch_conversion_output_parent(window, target_game))
        self.path_line.setObjectName("PathLineEdit")
        self.path_line.setReadOnly(True)
        self.path_line.setPlaceholderText(tr("editor.batch_convert.output_placeholder"))
        path_row.addWidget(self.path_line, 1)
        self.browse_button = QPushButton()
        self.browse_button.clicked.connect(self.choose_output_parent)
        path_row.addWidget(self.browse_button)
        layout.addLayout(path_row)

        self.path_status = QLabel()
        self.path_status.setObjectName("ToolHintLabel")
        self.path_status.setWordWrap(True)
        layout.addWidget(self.path_status)

        self.output_preview = QLabel()
        self.output_preview.setObjectName("ToolDetailLabel")
        self.output_preview.setWordWrap(True)
        layout.addWidget(self.output_preview)

        self.copy_existing_check = QCheckBox(
            tr("editor.batch_convert.copy_existing", target=self.target_label)
        )
        self.copy_existing_check.setChecked(True)
        self.copy_existing_check.toggled.connect(self._refresh_state)
        layout.addWidget(self.copy_existing_check)

        self.preserve_structure_check = QCheckBox(tr("editor.batch_convert.preserve_structure"))
        self.preserve_structure_check.setChecked(True)
        layout.addWidget(self.preserve_structure_check)

        hint = QLabel(tr("editor.batch_convert.source_unchanged"))
        hint.setObjectName("ToolHintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._accept_if_valid)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            tr("editor.batch_convert.start")
        )
        layout.addWidget(self.buttons)
        self._refresh_state()

    @property
    def output_parent(self) -> Path:
        return Path(self.path_line.text().strip())

    def choose_output_parent(self) -> None:
        current = self.path_line.text().strip()
        valid, _reason = _validate_batch_conversion_output_parent(current)
        start = current if valid else str(Path.home())
        selected = QFileDialog.getExistingDirectory(
            self,
            tr("editor.batch_convert.choose_output", target=self.target_label),
            start,
        )
        if not selected:
            return
        selected_path = str(Path(selected).resolve())
        self.path_line.setText(selected_path)
        _persist_batch_conversion_output_parent(self.window, self.target_game, selected_path)
        self._refresh_state()

    def _refresh_state(self) -> None:
        path_text = self.path_line.text().strip()
        valid, reason = _validate_batch_conversion_output_parent(path_text)
        if valid:
            self.browse_button.setText(tr("editor.batch_convert.change_output"))
            self.path_status.setText(tr("editor.batch_convert.output_ready"))
            self.output_preview.setText(
                tr(
                    "editor.batch_convert.actual_output",
                    path=str(Path(path_text) / self.task_folder_name),
                )
            )
        else:
            self.browse_button.setText(tr("editor.batch_convert.reselect_output"))
            if reason == "missing":
                self.path_status.setText(tr("editor.batch_convert.output_missing"))
            elif reason == "not_writable":
                self.path_status.setText(
                    tr("editor.batch_convert.output_not_writable", path=path_text)
                )
            else:
                self.path_status.setText(
                    tr("editor.batch_convert.output_unavailable", path=path_text)
                )
            self.output_preview.clear()
        has_work = self.convert_count > 0 or (
            self.copy_count > 0 and self.copy_existing_check.isChecked()
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid and has_work)

    def _accept_if_valid(self) -> None:
        valid, _reason = _validate_batch_conversion_output_parent(self.path_line.text())
        if not valid:
            QMessageBox.warning(
                self,
                tr("editor.batch_convert.output_invalid_title"),
                tr("editor.batch_convert.output_missing"),
            )
            self._refresh_state()
            return
        self.accept()


def _inspect_batch_conversion_entries(paths: list[str]) -> list[dict]:
    entries: list[dict] = []
    for raw_path in paths:
        path = str(raw_path)
        try:
            info = load_character_edit_info(path)
            game = str(info.game_key or "").strip().lower()
            if game not in {"kk", "kks"}:
                raise ValueError(tr("editor.queue.reject.not_character", name=Path(path).name))
            entries.append({"path": path, "game": game, "error": ""})
        except Exception as exc:
            entries.append({"path": path, "game": "", "error": str(exc)})
    return entries


def _batch_common_source_root(paths: list[str]) -> Path | None:
    if not paths:
        return None
    try:
        parents = [str(Path(path).resolve(strict=False).parent) for path in paths]
        root = Path(os.path.commonpath(parents))
    except (OSError, ValueError):
        return None
    if root == Path(root.anchor):
        return None
    return root


def _unique_batch_output_path(task_root: Path, relative: Path, reserved: set[str]) -> Path:
    relative = Path(*[part for part in relative.parts if part not in {"", ".", ".."}])
    if not relative.parts:
        relative = Path("character.png")
    candidate = task_root / relative
    counter = 1
    while str(candidate.relative_to(task_root)).casefold() in reserved or candidate.exists():
        counter += 1
        candidate = candidate.with_name(f"{relative.stem}_{counter}{relative.suffix}")
    reserved.add(str(candidate.relative_to(task_root)).casefold())
    return candidate


def _create_batch_task_root(parent: Path, folder_name: str) -> Path:
    candidate = parent / folder_name
    counter = 1
    while candidate.exists():
        counter += 1
        candidate = parent / f"{folder_name}_{counter}"
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def _write_batch_conversion_record(task_root: Path, records: list[dict]) -> Path:
    report = task_root / "conversion_record.csv"
    fields = (
        "source_path",
        "source_game",
        "target_game",
        "action",
        "output_path",
        "status",
        "error",
    )
    with report.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({field: item.get(field, "") for field in fields} for item in records)
    return report


def _show_batch_conversion_complete(self, target_label: str, summary: str, task_root: Path) -> None:
    box = QMessageBox(self)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(tr("editor.batch_convert.title", target=target_label))
    box.setText(summary)
    box.setInformativeText(tr("editor.batch_convert.completed_path", path=str(task_root)))
    open_button = box.addButton(tr("batch.open_folder"), QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Close)
    box.exec()
    if box.clickedButton() is open_button:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(task_root)))


def batch_convert_editor_queue(self, target_game: str):
    target = str(target_game or "").strip().lower()
    if target not in {"kk", "kks"}:
        QMessageBox.warning(self, tr("editor.convert.unavailable"), tr("editor.convert.unsupported_target", target=target_game))
        return
    paths = _editor_queue_paths(self)
    if not paths:
        QMessageBox.information(self, tr("common.information"), tr("editor.queue.empty"))
        return

    target_label = "KKS" if target == "kks" else "KK"
    entries = _inspect_batch_conversion_entries(paths)
    dialog = _BatchConversionDialog(self, target, entries)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return

    try:
        task_root = _create_batch_task_root(dialog.output_parent, dialog.task_folder_name)
    except Exception as exc:
        QMessageBox.warning(
            self,
            tr("editor.batch_convert.output_invalid_title"),
            tr("editor.batch_convert.create_output_failed", error=exc),
        )
        return

    valid_source_paths = [item["path"] for item in entries if item.get("game")]
    common_root = (
        _batch_common_source_root(valid_source_paths)
        if dialog.preserve_structure_check.isChecked()
        else None
    )
    reserved_outputs: set[str] = set()

    progress = QProgressDialog(
        tr("editor.batch_convert.running", target=target_label), tr("common.cancel"), 0, len(paths), self
    )
    progress.setWindowTitle(tr("editor.batch_convert.title", target=target_label))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.show()

    converted = copied = skipped = failed = processed = 0
    records: list[dict] = []
    lines = [tr("editor.batch_convert.result_title", target=target_label)]
    for index, entry in enumerate(entries, start=1):
        if progress.wasCanceled():
            break
        path = entry["path"]
        progress.setValue(index - 1)
        progress.setLabelText(tr("editor.batch_convert.processing", current=index, total=len(paths), name=Path(path).name))
        QApplication.processEvents()
        source_game = str(entry.get("game") or "")
        source_label = source_game.upper()
        action = "convert" if source_game and source_game != target else "copy"
        output_path = ""
        error = str(entry.get("error") or "")
        try:
            if not source_game:
                raise ValueError(error or tr("editor.queue.reject.not_character", name=Path(path).name))
            if source_game == target and not dialog.copy_existing_check.isChecked():
                skipped += 1
                _set_editor_queue_status(self, path, tr("editor.queue.status.already_target", target=target_label))
                action = "skip"
                records.append(
                    {
                        "source_path": path,
                        "source_game": source_game,
                        "target_game": target,
                        "action": action,
                        "output_path": "",
                        "status": "skipped",
                        "error": "",
                    }
                )
                processed += 1
                continue

            source_path = Path(path)
            relative = Path(source_path.name)
            if common_root is not None:
                try:
                    relative = source_path.resolve(strict=False).relative_to(common_root)
                except (OSError, ValueError):
                    pass
            output = _unique_batch_output_path(task_root, relative, reserved_outputs)
            output.parent.mkdir(parents=True, exist_ok=True)
            output_path = str(output)
            if source_game == target:
                shutil.copy2(source_path, output)
                copied += 1
                _set_editor_queue_status(
                    self,
                    path,
                    tr("editor.queue.status.copied_original", target=target_label),
                )
                lines.append(
                    tr("editor.batch_convert.item_copied", name=source_path.name, output=output)
                )
            else:
                convert_character_card_game(path, target, output_path=output)
                converted += 1
                _set_editor_queue_status(
                    self,
                    path,
                    tr(
                        "editor.queue.status.converted_to",
                        source=source_label,
                        target=target_label,
                    ),
                )
                lines.append(
                    tr(
                        "editor.batch_convert.item_converted",
                        name=source_path.name,
                        source=source_label,
                        target=target_label,
                        output=output,
                    )
                )
            records.append(
                {
                    "source_path": path,
                    "source_game": source_game,
                    "target_game": target,
                    "action": action,
                    "output_path": output_path,
                    "status": "completed",
                    "error": "",
                }
            )
        except Exception as exc:
            failed += 1
            _set_editor_queue_status(self, path, tr("editor.queue.status.failed"))
            lines.append(tr("editor.batch_convert.item_failed", name=Path(path).name, error=exc))
            if output_path:
                try:
                    Path(output_path).unlink(missing_ok=True)
                except OSError:
                    pass
            records.append(
                {
                    "source_path": path,
                    "source_game": source_game,
                    "target_game": target,
                    "action": action,
                    "output_path": output_path,
                    "status": "failed",
                    "error": str(exc),
                }
            )
        processed += 1
    if not progress.wasCanceled():
        progress.setValue(len(paths))
    progress.close()

    remaining = max(0, len(entries) - processed)
    if remaining:
        for entry in entries[processed:]:
            source_game = str(entry.get("game") or "")
            records.append(
                {
                    "source_path": entry["path"],
                    "source_game": source_game,
                    "target_game": target,
                    "action": "not_processed",
                    "output_path": "",
                    "status": "cancelled",
                    "error": "",
                }
            )
    try:
        report_path = _write_batch_conversion_record(task_root, records)
        lines.append("")
        lines.append(tr("editor.batch_convert.record_path", path=report_path))
    except Exception as exc:
        lines.append("")
        lines.append(tr("editor.batch_convert.record_failed", error=exc))

    summary = tr(
        "editor.batch_convert.output_summary",
        converted=converted,
        copied=copied,
        skipped=skipped,
        failed=failed,
        remaining=remaining,
    )
    lines.insert(1, summary)
    lines.insert(2, tr("editor.batch_convert.completed_path", path=task_root))
    _set_editor_report_text(self, "\n".join(lines))
    if hasattr(self, "log"):
        self.log(tr("editor.log.batch_convert", target=target_label, summary=summary))
    _show_batch_conversion_complete(self, target_label, summary, task_root)


def _current_source_path(self) -> str:
    return self.koi_editor_path_line.text().strip() if hasattr(self, "koi_editor_path_line") else ""


def _set_spin_value(spin: QSpinBox, value: int):
    try:
        spin.setValue(int(value or 0))
    except Exception:
        spin.setValue(0)


def load_edit_card(self):
    if not _guard_pending_texture_changes(self, tr("editor.read.success")):
        return
    path = _current_source_path(self)
    if not path:
        QMessageBox.information(self, tr("common.information"), tr("editor.read.select_first"))
        return
    progress = _show_editor_load_progress(self)
    try:
        progress.setLabelText(tr("editor.read.loading_fields"))
        QApplication.processEvents()
        info = load_character_edit_info(path)
        progress.setValue(1)
        progress.setLabelText(tr("editor.read.loading_card"))
        QApplication.processEvents()
        self.koi_edit_lastname.setText(info.lastname)
        self.koi_edit_firstname.setText(info.firstname)
        self.koi_edit_nickname.setText(info.nickname)
        _populate_personality_combo(self.koi_edit_personality, header=info.header, current_id=info.personality_id)
        self.koi_edit_fullname.setText(info.display_name)
        _set_combo_data(self.koi_edit_blood_type, info.blood_type)
        _set_combo_data(self.koi_edit_club_activities, info.club_activities)
        _set_combo_data(self.koi_edit_weak_point, info.weak_point)
        _set_check_dict(self.koi_edit_answer_checks, info.answers)
        _set_check_dict(self.koi_edit_attribute_checks, info.attributes)
        _set_check_dict(self.koi_edit_denial_checks, info.denials)
        _set_check_dict(self.koi_edit_skin_effect_checks, info.skin_effects)
        _set_spin_value(self.koi_edit_birth_month, info.birth_month)
        _set_spin_value(self.koi_edit_birth_day, info.birth_day)
        self.koi_edit_comment.setText(info.comment)
        self.koi_last_edit_info = info
        full_card = KoiCharacterData.load(path)
        progress.setValue(2)
        progress.setLabelText(tr("editor.read.loading_textures"))
        QApplication.processEvents()
        self.koi_last_edit_card = full_card
        self.koi_editor_texture_replacements = {}
        _refresh_kkex_views(self, full_card)
        progress.setValue(3)
        progress.setLabelText(tr("editor.read.loading_preview"))
        QApplication.processEvents()
        _set_editor_summary(self, info)
        _update_card_preview(self, path)
        club = tr(f"editor.option.club.{info.club_activities}") if info.club_activities is not None else tr("editor.value.not_read")
        weak_point = tr(f"editor.option.weak_point.{info.weak_point}") if info.weak_point is not None else tr("editor.value.not_read")
        lines = [
            tr("editor.read.success"),
            tr("editor.report.path", value=info.source_path),
            tr("editor.report.card_type", value=info.game_label),
            f"Header：{info.header}",
            tr("editor.report.version", value=info.version),
            f"ProductNo：{info.product_no}",
            tr("editor.report.display_name", value=info.display_name or tr("editor.value.not_read")),
            tr("editor.report.nickname", value=info.nickname or tr("editor.value.not_read")),
            tr("editor.report.personality", value=info.personality_name or info.personality or tr("editor.value.not_read")),
            tr("editor.report.blood", value=info.blood_type_name or tr("editor.value.not_read")),
            tr("editor.report.club", value=club),
            tr("editor.report.birthday", value=info.birthday or tr("editor.value.not_set")),
            tr("editor.report.weak_point", value=weak_point),
            tr("editor.report.count", label=tr("editor.tab.questions"), enabled=sum(info.answers.values()), total=len(info.answers)),
            tr("editor.report.count", label=tr("editor.tab.attributes"), enabled=sum(info.attributes.values()), total=len(info.attributes)),
            tr("editor.report.count", label=tr("editor.report.adult_acceptance"), enabled=sum(info.denials.values()), total=len(info.denials)),
            tr("editor.report.present", label="Parameter", value=tr("editor.value.present") if info.has_parameter else tr("editor.value.missing")),
            tr("editor.report.present", label="About", value=tr("editor.value.present") if info.has_about else tr("editor.value.missing")),
            tr("editor.report.present", label="KKEx", value=tr("editor.value.present") if info.has_kkex else tr("editor.value.missing")),
            tr("editor.report.present", label="Block", value=", ".join(info.blocks) if info.blocks else tr("editor.value.not_read")),
        ]
        if info.warnings:
            lines.append("")
            lines.append(tr("editor.report.warnings"))
            lines.extend(f"- {item}" for item in info.warnings)
        _set_editor_report_text(self, "\n".join(lines))
        if hasattr(self, "koi_editor_detail_view"):
            self.koi_editor_detail_view.setPlainText(_parsed_card_detail_text(path))
        if hasattr(self, "koi_editor_face_view"):
            self.koi_editor_face_view.setPlainText(_face_shape_text(path))
        if hasattr(self, "log"):
            self.log(tr("editor.log.read", name=Path(path).name))
    except Exception as exc:
        _update_card_preview(self, "")
        _set_editor_summary(self, message=tr("editor.read.check_png"))
        for name in ("koi_editor_detail_view", "koi_editor_json_view", "koi_editor_face_view", "koi_editor_kkex_detail"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.clear()
        if hasattr(self, "koi_editor_kkex_tree"):
            self.koi_editor_kkex_tree.clear()
        if hasattr(self, "koi_editor_texture_replacements"):
            self.koi_editor_texture_replacements = {}
        _refresh_texture_views(self, None)
        _set_editor_report_text(self, tr("editor.read.failed", error=exc))
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))
    finally:
        progress.setValue(4)
        progress.close()
        progress.deleteLater()


def _field_values(self):
    return {
        "lastname": self.koi_edit_lastname.text(),
        "firstname": self.koi_edit_firstname.text(),
        "nickname": self.koi_edit_nickname.text(),
        "birth_month": self.koi_edit_birth_month.value(),
        "birth_day": self.koi_edit_birth_day.value(),
        "personality": self.koi_edit_personality.currentData(),
        "comment": self.koi_edit_comment.text(),
        "blood_type": self.koi_edit_blood_type.currentData(),
        "club_activities": self.koi_edit_club_activities.currentData(),
        "weak_point": self.koi_edit_weak_point.currentData(),
        "answers": _checks_to_dict(self.koi_edit_answer_checks),
        "attributes": _checks_to_dict(self.koi_edit_attribute_checks),
        "denials": _checks_to_dict(self.koi_edit_denial_checks),
        "skin_effects": _checks_to_dict(self.koi_edit_skin_effect_checks),
    }


def _pending_texture_replacements(self) -> list[MaterialTextureReplacement | KSOXTextureReplacement]:
    return list(getattr(self, "koi_editor_texture_replacements", {}).values())


def _clear_texture_replacements(self):
    if hasattr(self, "koi_editor_texture_replacements"):
        self.koi_editor_texture_replacements.clear()
    for item in getattr(self, "koi_editor_texture_records", []):
        if item.get("kind") in {"material", "ksox"} and item.get("replacement_data"):
            item["replacement_data"] = None
    _refresh_texture_summary(self)


def _guard_pending_texture_changes(self, action: str = "") -> bool:
    if not _pending_texture_replacements(self):
        return True
    reply = QMessageBox.question(
        self,
        tr("editor.texture.unsaved_title"),
        tr("editor.texture.unsaved_confirm", action=action or tr("common.continue")),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply == QMessageBox.StandardButton.Yes:
        _clear_texture_replacements(self)
        if hasattr(self, "koi_last_kkex_analysis"):
            _refresh_texture_views(self, self.koi_last_kkex_analysis)
        return True
    return False


def _ensure_source_for_inspection(self) -> str:
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("editor.source.invalid"))
        return ""
    return source


def _diff_text_for_current_fields(self) -> str:
    source = _ensure_source_for_inspection(self)
    if not source:
        return ""
    diffs = preview_low_risk_diff(source, **_field_values(self))
    pending = _pending_texture_replacements(self)
    if pending:
        for item in pending:
            if isinstance(item, KSOXTextureReplacement):
                field = tr("editor.texture.diff_field_ksox", tex_id=item.texture_key)
            else:
                field = tr("editor.texture.diff_field", tex_id=item.tex_id)
            diffs.append({
                "field": field,
                "before": tr("editor.texture.diff_original", size=len(item.original_bytes)),
                "after": tr("editor.texture.diff_replacement", size=len(item.replacement_bytes)),
            })
    return diff_to_text(diffs)


def _confirm_write_diff(self) -> bool:
    text = _diff_text_for_current_fields(self)
    if not text:
        return False
    _set_editor_report_text(self, text)
    reply = QMessageBox.question(
        self,
        tr("editor.diff.title"),
        tr("editor.diff.confirm", diff=text),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return reply == QMessageBox.StandardButton.Yes


def preview_edit_diff(self):
    text = _diff_text_for_current_fields(self)
    if text:
        _set_editor_report_text(self, text)
        QMessageBox.information(self, tr("editor.diff.title"), text)


def show_block_overview(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    try:
        card = KoiCharacterData.load(source)
        rows = card.block_overview()
        lines = [tr("editor.block.title")]
        for item in rows:
            status = tr("editor.block.parseable") if not item.get("parse_error") else tr("editor.block.parse_failed", error=item.get("parse_error"))
            lines.append(
                f"- {item.get('name')} | version={item.get('version')} | size={item.get('raw_size')} | "
                f"type={item.get('parsed_type')} | items={item.get('item_count')} | {status}"
            )
        _set_editor_text_tab(self, "koi_editor_detail_view", "\n".join(lines))
        if hasattr(self, "log"):
            self.log(tr("editor.log.block_viewed", name=Path(source).name))
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_detail_view", tr("editor.block.read_failed", error=exc))
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))


def show_inspection_json(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    try:
        card = KoiCharacterData.load(source)
        _set_editor_text_tab(self, "koi_editor_json_view", card.export_inspection_json())
        if hasattr(self, "log"):
            self.log(tr("editor.log.json_generated", name=Path(source).name))
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_json_view", tr("editor.json.generate_failed", error=exc))
        QMessageBox.warning(self, tr("editor.generate.failed_title"), str(exc))


def export_inspection_json_file(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    source_path = Path(source)
    default_target = str(source_path.with_suffix(".koi_inspection.json"))
    target, _ = QFileDialog.getSaveFileName(
        self, tr("editor.json.export_title"), default_target, tr("editor.file.json_filter")
    )
    if not target:
        return
    try:
        output = export_character_inspection_json(source, target)
        _set_editor_report_text(self, tr("editor.json.exported", path=output))
        if hasattr(self, "log"):
            self.log(tr("editor.log.json_exported", path=output))
        QMessageBox.information(self, tr("common.completed"), tr("editor.json.export_completed"))
    except Exception as exc:
        _set_editor_report_text(self, tr("editor.json.export_failed", error=exc))
        QMessageBox.warning(self, tr("editor.export.failed_title"), str(exc))



def show_card_backups(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    backups = find_card_backups(source)
    if not backups:
        _set_editor_report_text(self, tr("editor.backup.none_in_directory"))
        QMessageBox.information(self, tr("editor.backup.title"), tr("editor.backup.none"))
        return
    lines = [tr("editor.backup.files")]
    for i, item in enumerate(backups[:80], 1):
        lines.append(tr("editor.backup.item", index=i, name=item.file_name, size=item.size, path=item.path))
    _set_editor_report_text(self, "\n".join(lines))
    if hasattr(self, "log"):
        self.log(tr("editor.log.backups_found", count=len(backups), name=Path(source).name))


def restore_latest_backup(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    backups = find_card_backups(source)
    if not backups:
        QMessageBox.information(self, tr("editor.backup.restore_title"), tr("editor.backup.none_restorable"))
        return
    latest = backups[0]
    reply = QMessageBox.question(
        self,
        tr("editor.backup.restore_latest"),
        tr("editor.backup.restore_confirm", backup=latest.path, target=source),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    try:
        restored = restore_backup_to_target(latest.path, source)
        load_edit_card(self)
        _append_editor_report_text(self, tr("editor.backup.restored", path=restored))
        if hasattr(self, "log"):
            self.log(tr("editor.log.backup_restored", name=Path(source).name))
        QMessageBox.information(self, tr("common.completed"), tr("editor.backup.restore_completed"))
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.backup.restore_failed_title"), str(exc))


def _qimage_to_png_bytes(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError(tr("editor.crop.encode_failed"))
    return bytes(buffer.data())


def replace_card_preview_image(self):
    if not _guard_pending_texture_changes(self, tr("editor.replace_preview")):
        return
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("editor.source.open_or_drop"))
        return
    try:
        card = KoiCharacterData.load(source)
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))
        return

    current_preview = QImage.fromData(card.png_bytes, "PNG")
    target_size = current_preview.size()
    if current_preview.isNull() or not target_size.isValid() or target_size.width() <= 0 or target_size.height() <= 0:
        target_size = QSize(252, 352)

    image_path = str(getattr(self, "koi_editor_new_preview_path", "") or "").strip()
    if not image_path or not Path(image_path).is_file():
        image_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("editor.preview.choose_new"),
            "",
            tr("editor.file.image_filter"),
        )
    if not image_path:
        return
    try:
        dialog = KoiPreviewCropDialog(image_path, target_size, self)
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.image.read_failed_title"), str(exc))
        return
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return

    output = dialog.output_image()
    if output.isNull():
        QMessageBox.warning(self, tr("editor.crop.failed_title"), tr("editor.crop.empty"))
        return
    output_size = output.size()
    reply = QMessageBox.question(
        self,
        tr("editor.preview.replace_confirm_title"),
        tr("editor.preview.replace_confirm"),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    try:
        card.png_bytes = _qimage_to_png_bytes(output)
        preview_label = getattr(self, "koi_editor_preview_label", None)
        if preview_label is not None:
            preview_label.setPixmap(QPixmap())
        result = card.overwrite_with_backup(verify=True)
        load_edit_card(self)
        _set_editor_report_text(
            self,
            "\n".join(
                [
                    tr("editor.preview.replaced"),
                    tr("editor.report.original", value=result.output_path),
                    tr("editor.report.backup", value=result.backup_path or tr("common.none")),
                    tr("editor.report.size", width=output_size.width(), height=output_size.height()),
                    tr("editor.report.verified", value=tr("editor.value.verified") if result.verified else tr("editor.value.not_verified")),
                ]
            )
        )
        if hasattr(self, "log"):
            self.log(tr("editor.log.preview_replaced", name=Path(source).name))
        set_new_preview_image(self, "")
        QMessageBox.information(self, tr("common.completed"), tr("editor.preview.replace_completed"))
    except Exception as exc:
        _set_editor_report_text(self, tr("editor.preview.replace_failed", error=exc))
        QMessageBox.warning(self, tr("editor.replace.failed_title"), str(exc))


def save_edit_card_as(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("editor.source.invalid"))
        return
    source_path = Path(source)
    default_target = str(source_path.with_name(f"{source_path.stem}_edited{source_path.suffix}"))
    target, _ = QFileDialog.getSaveFileName(
        self, tr("editor.save_as.title"), default_target, tr("editor.file.png_filter")
    )
    if not target:
        return
    if not _confirm_write_diff(self):
        return
    try:
        result = save_low_risk_character_fields(
            source,
            target,
            overwrite=False,
            texture_replacements=_pending_texture_replacements(self),
            **_field_values(self),
        )
        _clear_texture_replacements(self)
        load_edit_card(self)
        msg = [
            tr("editor.save_as.completed"),
            tr("editor.report.output", value=result.output_path),
            tr("editor.report.verified", value=tr("editor.value.verified") if result.verified else tr("editor.value.not_verified")),
        ]
        _set_editor_report_text(self, "\n".join(msg))
        if hasattr(self, "log"):
            self.log(tr("editor.log.saved_as", path=result.output_path))
        QMessageBox.information(self, tr("common.completed"), tr("editor.save_as.verified"))
    except Exception as exc:
        _set_editor_report_text(self, tr("editor.save_as.failed", error=exc))
        QMessageBox.warning(self, tr("editor.save_as.failed_title"), str(exc))


def overwrite_edit_card(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("editor.source.invalid"))
        return
    reply = QMessageBox.question(
        self,
        tr("editor.overwrite.confirm_title"),
        tr("editor.overwrite.confirm"),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    if not _confirm_write_diff(self):
        return
    try:
        result = save_low_risk_character_fields(
            source,
            None,
            overwrite=True,
            texture_replacements=_pending_texture_replacements(self),
            **_field_values(self),
        )
        _clear_texture_replacements(self)
        load_edit_card(self)
        msg = [
            tr("editor.overwrite.completed"),
            tr("editor.report.original", value=result.output_path),
            tr("editor.report.backup", value=result.backup_path or tr("common.none")),
            tr("editor.report.verified", value=tr("editor.value.verified") if result.verified else tr("editor.value.not_verified")),
        ]
        _set_editor_report_text(self, "\n".join(msg))
        if hasattr(self, "log"):
            self.log(tr("editor.log.overwritten", name=Path(source).name))
        QMessageBox.information(self, tr("common.completed"), tr("editor.overwrite.verified"))
    except Exception as exc:
        _set_editor_report_text(self, tr("editor.overwrite.failed", error=exc))
        QMessageBox.warning(self, tr("editor.overwrite.failed_title"), str(exc))


def convert_edit_card_game(self):
    if not _guard_pending_texture_changes(self, tr("editor.convert")):
        return
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, tr("common.information"), tr("editor.source.invalid"))
        return
    try:
        info = getattr(self, "koi_last_edit_info", None)
        if not info or str(Path(getattr(info, "source_path", ""))) != str(Path(source)):
            info = load_character_edit_info(source)
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.read.failed_title"), str(exc))
        return
    target_game = "kk" if str(info.game_key).lower() == "kks" else "kks"
    target_label = "KKS / Koikatsu Sunshine" if target_game == "kks" else "KK / Koikatu"
    if target_game == info.game_key:
        QMessageBox.information(self, tr("editor.convert.not_needed_title"), tr("editor.convert.already_target", target=target_label))
        return

    try:
        report = inspect_character_card_game_conversion(source, target_game)
    except Exception as exc:
        QMessageBox.warning(self, tr("editor.convert.check_failed_title"), str(exc))
        return
    report_text = report.to_text()
    _set_editor_report_text(self, report_text)
    if not report.can_convert:
        QMessageBox.warning(self, tr("editor.convert.unavailable"), report_text)
        return
    reply = QMessageBox.question(
        self,
        tr("editor.convert.confirm_title"),
        _conversion_confirm_text(report, target_label),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    try:
        result = convert_character_card_game(source, target_game)
        load_edit_card(self)
        lines = [
            tr("editor.convert.completed"),
            tr("editor.report.target_type", value=target_label),
            tr("editor.report.original", value=result.output_path),
            tr("editor.report.backup", value=result.backup_path or tr("common.none")),
            tr("editor.report.verified", value=tr("editor.value.verified") if result.verified else tr("editor.value.not_verified")),
        ]
        if result.message:
            lines.extend(["", result.message])
        _set_editor_report_text(self, "\n".join(lines))
        if hasattr(self, "log"):
            self.log(tr("editor.log.converted", target=target_label, name=Path(source).name))
        QMessageBox.information(self, tr("editor.convert.completed_title"), tr("editor.convert.verified"))
    except Exception as exc:
        _set_editor_report_text(self, tr("editor.convert.failed", error=exc))
        QMessageBox.warning(self, tr("editor.convert.failed_title"), str(exc))


def show_plugin_compatibility_report(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    try:
        card = KoiCharacterData.load(source)
        info = getattr(self, "koi_last_edit_info", None)
        current_game = str(getattr(info, "game_key", "") or "").lower() if info is not None else ""
        target_game = "kk" if current_game == "kks" else "kks"
        report = build_plugin_compatibility_report(card, target_game)
        text = report.to_text()
        _set_editor_text_tab(self, "koi_editor_detail_view", text)
        if hasattr(self, "log"):
            self.log(tr("editor.log.plugin_viewed", name=Path(source).name))
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_detail_view", tr("editor.plugin.check_failed", error=exc))
        QMessageBox.warning(self, tr("editor.check.failed_title"), str(exc))


def clear_edit_fields(self):
    for name in (
        "koi_edit_lastname",
        "koi_edit_firstname",
        "koi_edit_nickname",
        "koi_edit_personality",
        "koi_edit_fullname",
        "koi_edit_comment",
        "koi_edit_blood_type",
        "koi_edit_club_activities",
        "koi_edit_weak_point",
    ):
        widget = getattr(self, name, None)
        if widget:
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(0)
            else:
                widget.clear()
    for checks_name in (
        "koi_edit_answer_checks",
        "koi_edit_attribute_checks",
        "koi_edit_denial_checks",
        "koi_edit_skin_effect_checks",
    ):
        for check in getattr(self, checks_name, {}).values():
            check.setEnabled(False)
            check.setChecked(False)
    if hasattr(self, "koi_edit_birth_month"):
        self.koi_edit_birth_month.setValue(0)
    if hasattr(self, "koi_edit_birth_day"):
        self.koi_edit_birth_day.setValue(0)


def clear_current_edit_card(self):
    if not _guard_pending_texture_changes(self, tr("editor.cleared")):
        return
    if hasattr(self, "koi_editor_path_line"):
        self.koi_editor_path_line.clear()
    clear_edit_fields(self)
    _populate_personality_combo(self.koi_edit_personality)
    _update_card_preview(self, "")
    _set_editor_summary(self)
    self.koi_last_edit_info = None
    self.koi_last_kkex_analysis = None
    _clear_texture_replacements(self)
    _refresh_kkex_views(self, None)
    for name in ("koi_editor_detail_view", "koi_editor_json_view", "koi_editor_face_view", "koi_editor_kkex_detail"):
        widget = getattr(self, name, None)
        if widget is not None:
            widget.clear()
    _set_editor_report_text(self, tr("editor.cleared"))
