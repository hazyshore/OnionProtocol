from pathlib import Path

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QObject, QPointF, QRectF, QSize, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QPainter, QPen, QPixmap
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
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QFrame,
    QVBoxLayout,
    QSizePolicy,
    QWidget,
)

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
_LEFT_EDITOR_MIN_WIDTH = 640
_LEFT_EDITOR_MAX_WIDTH = 780
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
_EDITOR_QUEUE_COLUMNS = ("角色卡", "类型", "状态")
_CHARACTER_CARD_TYPES = {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character"}
_EDITOR_QUEUE_CHARACTER_FILE_TYPES = _CHARACTER_CARD_TYPES | {"character"}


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
)
from ui.resource_browser_v2.image_utils import _fit_manage_preview_pixmap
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
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.setToolTip("性格名称来自 KKManager 1.10 映射；会根据卡片 Header 自动区分 KK / KKS，实际写回 personality 整数 ID。")
    return combo


def _value_combo(options: tuple[tuple[int, str], ...], *, placeholder: str = "不修改 / 保持原值") -> QComboBox:
    combo = QComboBox()
    combo.setObjectName("PathLineEdit")
    combo.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.addItem(placeholder, None)
    for value, label in options:
        combo.addItem(str(label), int(value))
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
        combo.addItem(f"未映射 ID {target}", target)
        combo.setCurrentIndex(combo.count() - 1)
    finally:
        combo.blockSignals(False)


def _check_box(label: str) -> QCheckBox:
    check = QCheckBox(label)
    check.setObjectName("KoiEditorCheckBox")
    check.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    return check


def _checkbox_grid(fields: tuple[tuple[str, str], ...], *, columns: int = 3) -> tuple[QWidget, dict[str, QCheckBox]]:
    widget = QWidget()
    layout = QGridLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(8)
    layout.setVerticalSpacing(2)
    checks: dict[str, QCheckBox] = {}
    for index, (key, label) in enumerate(fields):
        check = _check_box(label)
        checks[key] = check
        layout.addWidget(check, index // columns, index % columns)
    for column in range(columns):
        layout.setColumnStretch(column, 1)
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
    combo.addItem("不修改 / 保持原值", None)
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
    spin.setSpecialValueText("未设置")
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.PlusMinus)
    spin.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    spin.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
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
    if tooltip:
        button.setToolTip(tooltip)
    button.clicked.connect(callback)
    return button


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


def _add_editor_queue_row(self, path: str, *, name: str, game: str, status: str = "待处理") -> None:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return
    row = table.rowCount()
    table.insertRow(row)
    table.setItem(row, 0, _editor_queue_item(name or Path(path).stem, path=path))
    table.setItem(row, 1, _editor_queue_item(_editor_queue_type_label(game), path=path))
    table.setItem(row, 2, _editor_queue_item(status, path=path))
    table.resizeRowToContents(row)


def add_cards_to_editor_queue(self, paths: list[str], *, source_label: str = "", card_metadata: dict | None = None) -> tuple[list[str], list[str]]:
    table = getattr(self, "koi_editor_queue_table", None)
    if table is None:
        return [], ["角色卡编辑队列尚未初始化。"]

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
                rejected.append(f"{p.name}：已在队列中")
                continue
            if not p.is_file() or p.suffix.lower() != ".png":
                rejected.append(f"{p.name}：不是 PNG 角色卡")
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
                        rejected.append(f"{p.name}：不是角色卡")
                        continue
                    game = "kks" if info.card_type == "kks_character" else "kk"
                    name = str(getattr(info, "character_name", "") or "").strip()
                    if not name:
                        edit_info = load_character_edit_info(p)
                        name = edit_info.display_name
                        game = str(edit_info.game_key or game)
                except Exception as exc:
                    rejected.append(f"{p.name}：读取失败：{exc}")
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
        prefix = f"来自{source_label}的角色卡" if source_label else "角色卡"
        _set_editor_report_text(self, f"{prefix}已加入编辑队列：{len(accepted)} 张。")
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已加入编辑队列：{len(accepted)} 张")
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
        self.setWindowTitle("更换角色卡预览图")
        self.target_size = target_size
        reader = QImageReader(image_path)
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            raise ValueError("无法读取选择的图片。")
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
        slider_label = QLabel("裁剪范围")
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
        self.hint_label.setText(
            f"输出分辨率：{output_size.width()} x {output_size.height()}。"
            f"模板比例：{self.target_size.width()} x {self.target_size.height()}。"
            "拖动粉色框选择区域，滚轮或滑条调整裁剪范围。"
        )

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
                if len(paths) == 1 and _is_character_card_path(paths[0]):
                    self.window.koi_editor_path_line.setText(paths[0])
                    load_edit_card(self.window)
                elif len(paths) == 1:
                    set_new_preview_image(self.window, paths[0], show_message=True)
                elif any(Path(path).suffix.lower() == ".png" for path in paths):
                    accepted, rejected = add_cards_to_editor_queue(self.window, paths, source_label="拖放")
                    if rejected and not accepted:
                        QMessageBox.information(self.window, "提示", "\n".join(rejected[:12]))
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
    lines = [
        f"将把当前角色卡转换为 {target_label}。",
        "",
        "会先自动备份原文件。",
        "大部分内容会保留。",
        "",
        "继续吗？",
    ]
    if getattr(report, "warnings", None):
        lines.insert(3, "部分插件效果可能不同。")
    return "\n".join(lines)


def _set_editor_summary(self, info=None, *, message: str = ""):
    title = getattr(self, "koi_editor_summary_title", None)
    meta = getattr(self, "koi_editor_summary_meta", None)
    detail = getattr(self, "koi_editor_summary_detail", None)
    extra = getattr(self, "koi_editor_summary_extra", None)
    if title is None or meta is None or detail is None or extra is None:
        return
    if info is None:
        title.setText("未载入角色卡")
        meta.setText(message or "拖入 PNG 角色卡开始编辑")
        detail.setText("当前预览与可写字段会在读取后同步。")
        extra.setText("")
        return

    display_name = info.display_name or Path(info.source_path).stem
    title.setText(display_name)
    meta.setText(f"{info.game_label or '未知类型'} / {info.personality_name or info.personality or '性格未读取'}")
    detail.setText(f"血型：{info.blood_type_name or '未读取'}    社团：{info.club_activities_name or '未读取'}")
    extra.setText(f"生日：{info.birthday or '未设置'}    H接受项：{sum(1 for v in info.denials.values() if v)} / {len(info.denials)}")


def _format_float_values(values: list[float], *, columns: int = 4) -> list[str]:
    if not values:
        return ["未解析到 shapeValueFace。"]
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
        return f"卡片扩展解析失败：{exc}"
    lines = [
        "卡片详情",
        f"路径：{parsed.source_path}",
        f"游戏倾向：{parsed.profile_title}",
        f"Header：{parsed.header}",
        f"版本：{parsed.version}",
        f"ProductNo：{parsed.product_no}",
        "",
        "Custom",
        f"- Custom chunks：{parsed.custom.chunk_count}",
        f"- Head ID：{parsed.custom.face_style.head_id}",
        f"- Hair IDs：{parsed.custom.hair.part_ids or '未解析'}",
        "",
        "Coordinate",
        f"- 坐标套数：{len(parsed.coordinate.sets)}",
    ]
    for coord in parsed.coordinate.sets[:8]:
        lines.extend(
            [
                f"  [{coord.index}] clothes={coord.clothes_part_ids or '无'}",
                f"      sub={coord.sub_part_ids or '无'}",
                f"      accessories={coord.accessory_ids or '无'}",
            ]
        )
    warnings = list(parsed.warnings) + list(parsed.custom.warnings) + list(parsed.coordinate.warnings)
    if warnings:
        lines.extend(["", "警告："])
        lines.extend(f"- {item}" for item in warnings)
    return "\n".join(lines)


def _face_shape_text(path: str) -> str:
    try:
        parsed = parse_character_card_ids(path)
    except Exception as exc:
        return f"捏脸数据解析失败：{exc}"
    face = parsed.custom.face_style
    lines = [
        "捏脸 / 脸部数据",
        f"Face version：{face.version or '未知'}",
        f"Head ID：{face.head_id}",
        f"Eyebrow ID：{face.eyebrow_id}",
        f"Pupil IDs：{face.pupil_ids or '未解析'}",
        f"Eyeline：{face.eyeline_up_id} / {face.eyeline_down_id}",
        f"Skin ID：{face.skin_id}",
        f"Detail ID / power：{face.detail_id} / {face.detail_power:.4f}",
        f"Mole ID：{face.mole_id}",
        f"Base makeup：eyeshadow={face.base_makeup.eyeshadow_id}, cheek={face.base_makeup.cheek_id}, lip={face.base_makeup.lip_id}",
        "",
        f"shapeValueFace 数量：{len(face.shape_value_face)}",
        "",
    ]
    lines.extend(_format_float_values(face.shape_value_face))
    hints = face.texture_hints()
    if hints:
        lines.extend(["", "脸部贴图线索："])
        for key, values in hints.items():
            lines.append(f"- {key}: {', '.join(values[:12])}")
    if face.warnings:
        lines.extend(["", "警告："])
        lines.extend(f"- {item}" for item in face.warnings)
    return "\n".join(lines)


def _update_card_preview(self, path: str = ""):
    label = getattr(self, "koi_editor_preview_label", None)
    if label is None:
        return
    if not path or not Path(path).is_file():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText("拖入角色卡")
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
        label.setText("无法读取预览")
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
        label.setText("拖入新预览图")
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
        QMessageBox.warning(self, "图片读取失败", "无法读取拖入的新预览图。")
        return False

    self.koi_editor_new_preview_path = str(path)
    label.setProperty("_preview_path", str(path))
    label.setText("")
    label.setPixmap(_fit_manage_preview_pixmap(pixmap, target))
    if show_message:
        _set_editor_report_text(self, f"已放入新的角色卡预览图：\n{path}")
    return True


def setup_koi_editor_page(window):
    self = window
    self.tab_koi_editor.setObjectName("KoiEditorPage")
    layout = QVBoxLayout(self.tab_koi_editor)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.setProperty("_no_auto_scale", True)

    self.koi_editor_path_line = _path_line("请选择 KK/KKS 人物卡 PNG")
    self.koi_editor_path_line.setParent(self.tab_koi_editor)
    self.koi_editor_path_line.hide()
    self.koi_editor_new_preview_path = ""

    group_fields, fields_layout = self.create_card("", "KoiSharePanel")
    _apply_editor_card_layout(fields_layout)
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

    fields_header = QHBoxLayout()
    fields_header.setContentsMargins(0, 0, 0, 0)
    fields_header.setSpacing(8)
    title_label = QLabel("读写")
    title_label.setObjectName("CardTitle")
    fields_header.addWidget(title_label)
    fields_header.addStretch(1)
    action_buttons = [
        _editor_action_button("另存为新卡", lambda: save_edit_card_as(self)),
        _editor_action_button("覆盖原卡并备份", lambda: overwrite_edit_card(self)),
        _editor_action_button("转换KK/KKS", lambda: convert_edit_card_game(self), "转换前会显示处理说明；覆盖原卡前会先备份。"),
    ]
    for button in action_buttons:
        button.setObjectName("KoiEditorHeaderActionButton")
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        fields_header.addWidget(button)
    btn_replace_preview = QPushButton("更换预览图")
    btn_replace_preview.setObjectName("KoiEditorHeaderActionButton")
    btn_replace_preview.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_replace_preview.setToolTip("优先使用右上新预览图；未放入时会弹出文件选择。")
    btn_replace_preview.clicked.connect(lambda: replace_card_preview_image(self))
    fields_header.addWidget(btn_replace_preview)
    fields_layout.addLayout(fields_header)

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

    self.koi_editor_preview_label = QLabel("拖入角色卡")
    self.koi_editor_new_preview_label = QLabel("拖入新预览图")
    preview_row.addWidget(preview_column("当前角色卡", self.koi_editor_preview_label))
    preview_row.addSpacing(8)
    preview_row.addWidget(preview_column("新预览图", self.koi_editor_new_preview_label))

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

    self.koi_edit_lastname = _edit_line("姓 / lastname")
    self.koi_edit_firstname = _edit_line("名 / firstname")
    self.koi_edit_nickname = _edit_line("昵称 / nickname")
    self.koi_edit_personality = _personality_combo()
    _populate_personality_combo(self.koi_edit_personality)
    self.koi_edit_fullname = _readonly_line("由 姓 + 名 自动生成，只读")
    self.koi_edit_blood_type = _value_combo(BLOOD_TYPE_OPTIONS)
    self.koi_edit_club_activities = _value_combo(CLUB_ACTIVITY_OPTIONS)
    self.koi_edit_birth_month = _birth_spin(12)
    self.koi_edit_birth_day = _birth_spin(31)
    self.koi_edit_birth_month.setFixedWidth(120)
    self.koi_edit_birth_day.setFixedWidth(120)
    self.koi_edit_comment = _edit_line("只在原卡存在备注字段时写回")

    birth_row = QHBoxLayout()
    birth_row.setContentsMargins(0, 0, 0, 0)
    birth_row.setSpacing(8)
    month_label = QLabel("月")
    month_label.setObjectName("FormLabel")
    month_label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    month_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    birth_row.addWidget(month_label)
    birth_row.addWidget(self.koi_edit_birth_month)
    birth_row.addStretch(1)
    day_label = QLabel("日")
    day_label.setObjectName("FormLabel")
    day_label.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    day_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    birth_row.addWidget(day_label)
    birth_row.addWidget(self.koi_edit_birth_day)
    birth_row.addStretch(1)
    birth_row.setStretch(2, 1)
    birth_row.setStretch(5, 1)

    birth_widget = QWidget()
    birth_widget.setLayout(birth_row)
    birth_widget.setFixedHeight(_COMPACT_FIELD_HEIGHT)
    birth_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    _add_field(grid, 0, "姓", self.koi_edit_lastname)
    _add_field(grid, 1, "名", self.koi_edit_firstname)
    _add_field(grid, 2, "昵称", self.koi_edit_nickname)
    _add_field(grid, 3, "性格", self.koi_edit_personality)
    _add_field(grid, 4, "完整名", self.koi_edit_fullname)
    _add_field(grid, 5, "备注", self.koi_edit_comment)
    _add_field(grid, 6, "血型", self.koi_edit_blood_type)
    _add_field(grid, 7, "社团", self.koi_edit_club_activities)
    form_layout.addWidget(top_fields_widget)

    lower_grid = QGridLayout()
    lower_grid.setContentsMargins(0, 0, 0, 0)
    lower_grid.setHorizontalSpacing(8)
    lower_grid.setVerticalSpacing(5)
    lower_grid.setColumnMinimumWidth(0, 42)
    lower_grid.setColumnStretch(0, 0)
    lower_grid.setColumnStretch(1, 1)
    birth_form_label = QLabel("生日")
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
    profile_tabs.setFixedHeight(296)
    profile_tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    answer_widget, self.koi_edit_answer_checks = _checkbox_grid(ANSWER_FIELDS, columns=3)
    attribute_widget, self.koi_edit_attribute_checks = _checkbox_grid(ATTRIBUTE_FIELDS, columns=3)

    h_widget = QWidget()
    h_layout = QVBoxLayout(h_widget)
    h_layout.setContentsMargins(0, 0, 0, 0)
    h_layout.setSpacing(6)
    weak_row = QHBoxLayout()
    weak_row.setContentsMargins(0, 0, 0, 0)
    weak_label = QLabel("敏感部位")
    weak_label.setObjectName("FormLabel")
    weak_label.setFixedWidth(64)
    self.koi_edit_weak_point = _value_combo(WEAK_POINT_OPTIONS)
    weak_row.addWidget(weak_label)
    weak_row.addWidget(self.koi_edit_weak_point, 1)
    h_layout.addLayout(weak_row)
    denial_widget, self.koi_edit_denial_checks = _checkbox_grid(DENIAL_FIELDS, columns=2)
    skin_widget, self.koi_edit_skin_effect_checks = _checkbox_grid(SKIN_EFFECT_FIELDS, columns=1)
    h_layout.addWidget(denial_widget)
    h_layout.addWidget(skin_widget)
    h_layout.addStretch(1)

    profile_tabs.addTab(answer_widget, "提问")
    profile_tabs.addTab(attribute_widget, "特点")
    profile_tabs.addTab(h_widget, "H相关")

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

    queue_header = QHBoxLayout()
    queue_header.setContentsMargins(0, 4, 0, 0)
    queue_header.setSpacing(8)
    queue_title = QLabel("编辑队列")
    queue_title.setObjectName("CardTitle")
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    self.koi_editor_queue_load_button = QPushButton("载入编辑")
    self.koi_editor_queue_load_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_load_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_load_button.clicked.connect(lambda: load_selected_editor_queue_card(self))
    self.koi_editor_queue_remove_button = QPushButton("移除")
    self.koi_editor_queue_remove_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_remove_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_remove_button.clicked.connect(lambda: remove_selected_editor_queue_card(self))
    self.koi_editor_queue_clear_button = QPushButton("清空")
    self.koi_editor_queue_clear_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_clear_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_clear_button.clicked.connect(lambda: clear_editor_queue(self))
    self.koi_editor_queue_to_kk_button = QPushButton("批量转KK")
    self.koi_editor_queue_to_kk_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_to_kk_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_to_kk_button.clicked.connect(lambda: batch_convert_editor_queue(self, "kk"))
    self.koi_editor_queue_to_kks_button = QPushButton("批量转KKS")
    self.koi_editor_queue_to_kks_button.setObjectName("KoiEditorHeaderActionButton")
    self.koi_editor_queue_to_kks_button.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    self.koi_editor_queue_to_kks_button.clicked.connect(lambda: batch_convert_editor_queue(self, "kks"))
    for button in (
        self.koi_editor_queue_load_button,
        self.koi_editor_queue_remove_button,
        self.koi_editor_queue_clear_button,
        self.koi_editor_queue_to_kk_button,
        self.koi_editor_queue_to_kks_button,
    ):
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        queue_header.addWidget(button)
    fields_layout.addLayout(queue_header)

    self.koi_editor_queue_table = QTableWidget(0, len(_EDITOR_QUEUE_COLUMNS))
    self.koi_editor_queue_table.setObjectName("KoiEditorQueueTable")
    self.koi_editor_queue_table.setHorizontalHeaderLabels(_EDITOR_QUEUE_COLUMNS)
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
    fields_layout.addWidget(self.koi_editor_queue_table, 1)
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
    report_header = QHBoxLayout()
    report_header.setContentsMargins(0, 0, 0, 0)
    report_header.setSpacing(8)
    report_title = QLabel("信息")
    report_title.setObjectName("CardTitle")
    report_header.addWidget(report_title)
    report_header.addStretch(1)
    btn_diff = QPushButton("预览写回差异")
    btn_diff.setObjectName("KoiEditorHeaderActionButton")
    btn_diff.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_diff.setToolTip("预览写回差异")
    btn_diff.clicked.connect(lambda: preview_edit_diff(self))
    btn_blocks = QPushButton("Block")
    btn_blocks.setObjectName("KoiEditorHeaderActionButton")
    btn_blocks.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_blocks.setToolTip("查看 Block 概览")
    btn_blocks.clicked.connect(lambda: show_block_overview(self))
    btn_json = QPushButton("JSON")
    btn_json.setObjectName("KoiEditorHeaderActionButton")
    btn_json.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_json.setToolTip("查看解析 JSON")
    btn_json.clicked.connect(lambda: show_inspection_json(self))
    btn_export_json = QPushButton("导出JSON")
    btn_export_json.setObjectName("KoiEditorHeaderActionButton")
    btn_export_json.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_export_json.setToolTip("导出解析 JSON")
    btn_export_json.clicked.connect(lambda: export_inspection_json_file(self))
    for button in (btn_diff, btn_blocks, btn_json, btn_export_json):
        report_header.addWidget(button)
    btn_plugin = QPushButton("插件兼容")
    btn_plugin.setObjectName("KoiEditorHeaderActionButton")
    btn_plugin.setFixedHeight(_EDITOR_ACTION_BUTTON_HEIGHT)
    btn_plugin.setToolTip("查看 KKEx 插件键的兼容性提示")
    btn_plugin.clicked.connect(lambda: show_plugin_compatibility_report(self))
    report_header.addWidget(btn_plugin)
    report_layout.addLayout(report_header)
    self.koi_editor_tabs = QTabWidget()
    self.koi_editor_tabs.setObjectName("KoiEditorTabs")
    make_tool_tabs_transparent(self.koi_editor_tabs)
    self.koi_editor_tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report = QTextEdit()
    self.koi_editor_report.setReadOnly(True)
    self.koi_editor_report.setMinimumHeight(_REPORT_MIN_HEIGHT)
    self.koi_editor_report.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report.setPlaceholderText("读取结果、备份路径和验证结果会显示在这里。")
    self.koi_editor_detail_view = QTextEdit()
    self.koi_editor_detail_view.setReadOnly(True)
    self.koi_editor_detail_view.setPlaceholderText("读取角色卡后显示 Custom / Coordinate 摘要。")
    self.koi_editor_json_view = QTextEdit()
    self.koi_editor_json_view.setReadOnly(True)
    self.koi_editor_json_view.setPlaceholderText("点击“查看解析 JSON”后显示完整解析 JSON。")
    self.koi_editor_face_view = QTextEdit()
    self.koi_editor_face_view.setReadOnly(True)
    self.koi_editor_face_view.setPlaceholderText("读取角色卡后显示捏脸与脸部纹理线索。")
    for tab in (self.koi_editor_report, self.koi_editor_detail_view, self.koi_editor_json_view, self.koi_editor_face_view):
        tab.setObjectName("KoiEditorTextView")
        tab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_editor_report_scrollbars = FloatingScrollBars(self.koi_editor_report)
    self.koi_editor_detail_scrollbars = FloatingScrollBars(self.koi_editor_detail_view)
    self.koi_editor_json_scrollbars = FloatingScrollBars(self.koi_editor_json_view)
    self.koi_editor_face_scrollbars = FloatingScrollBars(self.koi_editor_face_view)
    self.koi_editor_tabs.addTab(self.koi_editor_report, "报告")
    self.koi_editor_tabs.addTab(self.koi_editor_detail_view, "卡片详情")
    self.koi_editor_tabs.addTab(self.koi_editor_json_view, "解析 JSON")
    self.koi_editor_tabs.addTab(self.koi_editor_face_view, "捏脸数据")
    report_layout.addWidget(self.koi_editor_tabs, 1)
    main_splitter.addWidget(group_report)
    main_splitter.setStretchFactor(0, 0)
    main_splitter.setStretchFactor(1, 1)
    main_splitter.setSizes([640, 760])
    layout.addWidget(main_splitter, 1)
    layout.setStretch(0, 1)
    _install_editor_drop_support(self)


def _apply_editor_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(8)


def choose_edit_card(self):
    path, _ = QFileDialog.getOpenFileName(self, "选择要编辑的 KK/KKS 人物卡", "", "PNG 卡片 (*.png);;所有文件 (*.*)")
    if path:
        self.koi_editor_path_line.setText(path)
        load_edit_card(self)


def load_selected_editor_queue_card(self):
    path = _selected_editor_queue_path(self)
    if not path:
        QMessageBox.information(self, "提示", "请先在编辑队列中选择一张角色卡。")
        return
    if not Path(path).is_file():
        QMessageBox.warning(self, "读取失败", "选中的角色卡文件不存在。")
        _set_editor_queue_status(self, path, "文件不存在")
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
    _set_editor_report_text(self, "编辑队列已清空。")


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


def batch_convert_editor_queue(self, target_game: str):
    target = str(target_game or "").strip().lower()
    if target not in {"kk", "kks"}:
        QMessageBox.warning(self, "无法转换", f"不支持的目标类型：{target_game}")
        return
    paths = _editor_queue_paths(self)
    if not paths:
        QMessageBox.information(self, "提示", "编辑队列为空。")
        return

    target_label = "KKS" if target == "kks" else "KK"
    reply = QMessageBox.question(
        self,
        f"批量转{target_label}",
        f"将把编辑队列中的角色卡批量转换为 {target_label}。\n\n转换前会逐张自动备份原文件。\n\n继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    progress = QProgressDialog(f"正在批量转{target_label}...", "取消", 0, len(paths), self)
    progress.setWindowTitle(f"批量转{target_label}")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.show()

    done = skipped = failed = 0
    lines = [f"批量转{target_label}结果："]
    for index, path in enumerate(paths, start=1):
        if progress.wasCanceled():
            break
        progress.setValue(index - 1)
        progress.setLabelText(f"正在处理：{index}/{len(paths)}\n{Path(path).name}")
        QApplication.processEvents()
        try:
            info = load_character_edit_info(path)
            if str(info.game_key or "").strip().lower() == target:
                skipped += 1
                _set_editor_queue_status(self, path, f"已是{target_label}")
                continue
            result = convert_character_card_game(path, target)
            done += 1
            _set_editor_queue_status(self, path, "完成")
            _refresh_editor_queue_type(self, path)
            lines.append(f"- {Path(path).name}：完成，备份：{result.backup_path or '无'}")
        except Exception as exc:
            failed += 1
            _set_editor_queue_status(self, path, "失败")
            lines.append(f"- {Path(path).name}：失败：{exc}")
    progress.setValue(len(paths))
    progress.close()

    current = _current_source_path(self)
    if current and _editor_queue_key(current) in {_editor_queue_key(path) for path in paths} and Path(current).is_file():
        try:
            load_edit_card(self)
        except Exception:
            pass

    summary = f"完成 {done} 张，跳过 {skipped} 张，失败 {failed} 张。"
    lines.insert(1, summary)
    _set_editor_report_text(self, "\n".join(lines))
    if hasattr(self, "log"):
        self.log(f"[角色卡编辑] 批量转{target_label}：{summary}")
    QMessageBox.information(self, f"批量转{target_label}", summary)


def _current_source_path(self) -> str:
    return self.koi_editor_path_line.text().strip() if hasattr(self, "koi_editor_path_line") else ""


def _set_spin_value(spin: QSpinBox, value: int):
    try:
        spin.setValue(int(value or 0))
    except Exception:
        spin.setValue(0)


def load_edit_card(self):
    path = _current_source_path(self)
    if not path:
        QMessageBox.information(self, "提示", "请先选择人物卡 PNG。")
        return
    try:
        info = load_character_edit_info(path)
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
        _set_editor_summary(self, info)
        _update_card_preview(self, path)
        lines = [
            "读取成功。",
            f"路径：{info.source_path}",
            f"卡片类型：{info.game_label}",
            f"Header：{info.header}",
            f"版本：{info.version}",
            f"ProductNo：{info.product_no}",
            f"显示名：{info.display_name or '未读取'}",
            f"昵称：{info.nickname or '未读取'}",
            f"性格：{info.personality_name or info.personality or '未读取'}",
            f"血型：{info.blood_type_name or '未读取'}",
            f"社团：{info.club_activities_name or '未读取'}",
            f"生日：{info.birthday or '未设置'}",
            f"敏感部位：{info.weak_point_name or '未读取'}",
            f"提问：{sum(1 for v in info.answers.values() if v)} / {len(info.answers)}",
            f"特点：{sum(1 for v in info.attributes.values() if v)} / {len(info.attributes)}",
            f"H接受项：{sum(1 for v in info.denials.values() if v)} / {len(info.denials)}",
            f"Parameter：{'存在' if info.has_parameter else '缺失'}",
            f"About：{'存在' if info.has_about else '缺失'}",
            f"KKEx：{'存在' if info.has_kkex else '缺失'}",
            f"Block：{', '.join(info.blocks) if info.blocks else '未读取'}",
        ]
        if info.warnings:
            lines.append("")
            lines.append("警告：")
            lines.extend(f"- {item}" for item in info.warnings)
        _set_editor_report_text(self, "\n".join(lines))
        if hasattr(self, "koi_editor_detail_view"):
            self.koi_editor_detail_view.setPlainText(_parsed_card_detail_text(path))
        if hasattr(self, "koi_editor_face_view"):
            self.koi_editor_face_view.setPlainText(_face_shape_text(path))
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已读取：{Path(path).name}")
    except Exception as exc:
        _update_card_preview(self, "")
        _set_editor_summary(self, message="读取失败，请检查角色卡 PNG。")
        for name in ("koi_editor_detail_view", "koi_editor_json_view", "koi_editor_face_view"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.clear()
        _set_editor_report_text(self, f"读取失败：{exc}")
        QMessageBox.warning(self, "读取失败", str(exc))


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


def _ensure_source_for_inspection(self) -> str:
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效人物卡。")
        return ""
    return source


def _diff_text_for_current_fields(self) -> str:
    source = _ensure_source_for_inspection(self)
    if not source:
        return ""
    diffs = preview_low_risk_diff(source, **_field_values(self))
    return diff_to_text(diffs)


def _confirm_write_diff(self) -> bool:
    text = _diff_text_for_current_fields(self)
    if not text:
        return False
    _set_editor_report_text(self, text)
    reply = QMessageBox.question(
        self,
        "写回差异预览",
        text + "\n\n确认继续写回吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return reply == QMessageBox.StandardButton.Yes


def preview_edit_diff(self):
    text = _diff_text_for_current_fields(self)
    if text:
        _set_editor_report_text(self, text)
        QMessageBox.information(self, "写回差异预览", text)


def show_block_overview(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    try:
        card = KoiCharacterData.load(source)
        rows = card.block_overview()
        lines = ["Block 概览："]
        for item in rows:
            status = "可解析" if not item.get("parse_error") else f"解析失败：{item.get('parse_error')}"
            lines.append(
                f"- {item.get('name')} | version={item.get('version')} | size={item.get('raw_size')} | "
                f"type={item.get('parsed_type')} | items={item.get('item_count')} | {status}"
            )
        _set_editor_text_tab(self, "koi_editor_detail_view", "\n".join(lines))
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已查看 Block 概览：{Path(source).name}")
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_detail_view", f"读取 Block 概览失败：{exc}")
        QMessageBox.warning(self, "读取失败", str(exc))


def show_inspection_json(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    try:
        card = KoiCharacterData.load(source)
        _set_editor_text_tab(self, "koi_editor_json_view", card.export_inspection_json())
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已生成解析 JSON：{Path(source).name}")
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_json_view", f"生成解析 JSON 失败：{exc}")
        QMessageBox.warning(self, "生成失败", str(exc))


def export_inspection_json_file(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    source_path = Path(source)
    default_target = str(source_path.with_suffix(".koi_inspection.json"))
    target, _ = QFileDialog.getSaveFileName(self, "导出角色卡解析 JSON", default_target, "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    try:
        output = export_character_inspection_json(source, target)
        _set_editor_report_text(self, f"解析 JSON 已导出：\n{output}")
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已导出解析 JSON：{output}")
        QMessageBox.information(self, "完成", "解析 JSON 已导出。")
    except Exception as exc:
        _set_editor_report_text(self, f"导出解析 JSON 失败：{exc}")
        QMessageBox.warning(self, "导出失败", str(exc))



def show_card_backups(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    backups = find_card_backups(source)
    if not backups:
        _set_editor_report_text(self, "没有在当前目录找到该角色卡的备份文件。")
        QMessageBox.information(self, "备份", "没有找到备份文件。")
        return
    lines = ["备份文件："]
    for i, item in enumerate(backups[:80], 1):
        lines.append(f"{i}. {item.file_name} | {item.size} 字节 | {item.path}")
    _set_editor_report_text(self, "\n".join(lines))
    if hasattr(self, "log"):
        self.log(f"[角色卡编辑] 找到备份 {len(backups)} 个：{Path(source).name}")


def restore_latest_backup(self):
    source = _ensure_source_for_inspection(self)
    if not source:
        return
    backups = find_card_backups(source)
    if not backups:
        QMessageBox.information(self, "恢复备份", "没有找到可恢复的备份文件。")
        return
    latest = backups[0]
    reply = QMessageBox.question(
        self,
        "恢复最近备份",
        f"将把最近备份恢复到当前角色卡：\n\n备份：{latest.path}\n目标：{source}\n\n恢复前会再次备份当前文件。继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    try:
        restored = restore_backup_to_target(latest.path, source)
        load_edit_card(self)
        _append_editor_report_text(self, f"\n已恢复最近备份：{restored}")
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已恢复最近备份：{Path(source).name}")
        QMessageBox.information(self, "完成", "已恢复最近备份，并重新读取验证。")
    except Exception as exc:
        QMessageBox.warning(self, "恢复失败", str(exc))


def _qimage_to_png_bytes(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError("裁剪后的图片无法编码为 PNG。")
    return bytes(buffer.data())


def replace_card_preview_image(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, "提示", "请先从卡片浏览器进入角色卡，或把角色卡 PNG 拖到此页面读取。")
        return
    try:
        card = KoiCharacterData.load(source)
    except Exception as exc:
        QMessageBox.warning(self, "读取失败", str(exc))
        return

    current_preview = QImage.fromData(card.png_bytes, "PNG")
    target_size = current_preview.size()
    if current_preview.isNull() or not target_size.isValid() or target_size.width() <= 0 or target_size.height() <= 0:
        target_size = QSize(252, 352)

    image_path = str(getattr(self, "koi_editor_new_preview_path", "") or "").strip()
    if not image_path or not Path(image_path).is_file():
        image_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择新的角色卡预览图",
            "",
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp);;PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg);;所有文件 (*.*)",
        )
    if not image_path:
        return
    try:
        dialog = KoiPreviewCropDialog(image_path, target_size, self)
    except Exception as exc:
        QMessageBox.warning(self, "图片读取失败", str(exc))
        return
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return

    output = dialog.output_image()
    if output.isNull():
        QMessageBox.warning(self, "裁剪失败", "没有生成有效的裁剪图片。")
        return
    output_size = output.size()
    reply = QMessageBox.question(
        self,
        "确认更换预览图",
        "将覆盖当前角色卡的外层 PNG 预览图，角色卡内部数据会保持不变。\n\n覆盖前会自动创建备份。继续吗？",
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
                    "角色卡预览图已更换。",
                    f"原文件：{result.output_path}",
                    f"备份：{result.backup_path or '无'}",
                    f"尺寸：{output_size.width()} x {output_size.height()}",
                    f"验证：{'通过' if result.verified else '未验证'}",
                ]
            )
        )
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已更换预览图并备份：{Path(source).name}")
        set_new_preview_image(self, "")
        QMessageBox.information(self, "完成", "已更换角色卡预览图，并创建备份。")
    except Exception as exc:
        _set_editor_report_text(self, f"更换角色卡预览图失败：{exc}")
        QMessageBox.warning(self, "更换失败", str(exc))


def save_edit_card_as(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效人物卡。")
        return
    source_path = Path(source)
    default_target = str(source_path.with_name(f"{source_path.stem}_edited{source_path.suffix}"))
    target, _ = QFileDialog.getSaveFileName(self, "另存为新角色卡", default_target, "PNG 卡片 (*.png);;所有文件 (*.*)")
    if not target:
        return
    if not _confirm_write_diff(self):
        return
    try:
        result = save_low_risk_character_fields(source, target, overwrite=False, **_field_values(self))
        msg = [
            "另存完成。",
            f"输出：{result.output_path}",
            f"验证：{'通过' if result.verified else '未验证'}",
        ]
        _set_editor_report_text(self, "\n".join(msg))
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已另存为：{result.output_path}")
        QMessageBox.information(self, "完成", "已另存为新角色卡，并完成重新读取验证。")
    except Exception as exc:
        _set_editor_report_text(self, f"另存失败：{exc}")
        QMessageBox.warning(self, "另存失败", str(exc))


def overwrite_edit_card(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效人物卡。")
        return
    reply = QMessageBox.question(
        self,
        "确认覆盖",
        "将覆盖原角色卡。软件会先创建备份，并在写回后重新读取验证。\n\n仍要继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    if not _confirm_write_diff(self):
        return
    try:
        result = save_low_risk_character_fields(source, None, overwrite=True, **_field_values(self))
        msg = [
            "覆盖完成。",
            f"原文件：{result.output_path}",
            f"备份：{result.backup_path or '无'}",
            f"验证：{'通过' if result.verified else '未验证'}",
        ]
        _set_editor_report_text(self, "\n".join(msg))
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已覆盖并备份：{Path(source).name}")
        QMessageBox.information(self, "完成", "已覆盖原角色卡，备份已创建，验证通过。")
    except Exception as exc:
        _set_editor_report_text(self, f"覆盖失败：{exc}")
        QMessageBox.warning(self, "覆盖失败", str(exc))


def convert_edit_card_game(self):
    source = _current_source_path(self)
    if not source or not Path(source).is_file():
        QMessageBox.warning(self, "提示", "请先选择有效人物卡。")
        return
    try:
        info = getattr(self, "koi_last_edit_info", None)
        if not info or str(Path(getattr(info, "source_path", ""))) != str(Path(source)):
            info = load_character_edit_info(source)
    except Exception as exc:
        QMessageBox.warning(self, "读取失败", str(exc))
        return
    target_game = "kk" if str(info.game_key).lower() == "kks" else "kks"
    target_label = "KKS / Koikatsu Sunshine" if target_game == "kks" else "KK / Koikatu"
    if target_game == info.game_key:
        QMessageBox.information(self, "无需转换", f"当前角色卡已经识别为 {target_label}。")
        return

    try:
        report = inspect_character_card_game_conversion(source, target_game)
    except Exception as exc:
        QMessageBox.warning(self, "转换检查失败", str(exc))
        return
    report_text = report.to_text()
    _set_editor_report_text(self, report_text)
    if not report.can_convert:
        QMessageBox.warning(self, "无法转换", report_text)
        return
    reply = QMessageBox.question(
        self,
        "确认转换角色卡类型",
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
            "转换完成。",
            f"目标类型：{target_label}",
            f"原文件：{result.output_path}",
            f"备份：{result.backup_path or '无'}",
            f"验证：{'通过' if result.verified else '未验证'}",
        ]
        if result.message:
            lines.extend(["", result.message])
        _set_editor_report_text(self, "\n".join(lines))
        if hasattr(self, "log"):
            self.log(f"[角色卡编辑] 已转换角色卡类型为 {target_label}：{Path(source).name}")
        QMessageBox.information(self, "转换完成", "已覆盖原角色卡并创建备份，转换后重新读取验证通过。")
    except Exception as exc:
        _set_editor_report_text(self, f"转换失败：{exc}")
        QMessageBox.warning(self, "转换失败", str(exc))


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
            self.log(f"[角色卡编辑] 已查看插件兼容：{Path(source).name}")
    except Exception as exc:
        _set_editor_text_tab(self, "koi_editor_detail_view", f"插件兼容检查失败：{exc}")
        QMessageBox.warning(self, "检查失败", str(exc))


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
    if hasattr(self, "koi_editor_path_line"):
        self.koi_editor_path_line.clear()
    clear_edit_fields(self)
    _populate_personality_combo(self.koi_edit_personality)
    _update_card_preview(self, "")
    _set_editor_summary(self)
    self.koi_last_edit_info = None
    for name in ("koi_editor_detail_view", "koi_editor_json_view", "koi_editor_face_view"):
        widget = getattr(self, name, None)
        if widget is not None:
            widget.clear()
    _set_editor_report_text(self, "已清除当前角色卡。可从卡片浏览器进入，或直接把角色卡 PNG 拖到此页面读取。")
