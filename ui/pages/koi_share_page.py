from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize, QRectF
from PySide6.QtGui import QColor, QDesktopServices, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QSizePolicy,
    QWidget,
)
from PySide6.QtCore import QUrl

from core.koi_tools import build_multi_card_share_package, detect_card
from core.koi_loader.g_pack_baseline import is_builtin_guid_baseline_path
from ui.dialogs import fix_progress_dialog_width
from ui.pages.koi_share_options import (
    _checkbox_checked,
    _configured_mod_dirs,
    _detect_card_info,
    _folder_only_block_reason,
    _g_pack_baseline_display_text,
    _g_pack_baseline_json_path,
    _game_from_card,
    _is_path_inside,
    _paths_for_game,
    _share_export_gender_for_card,
    _share_folder_only,
    _share_package_layout,
)
from ui.pages.koi_share_import import (
    _share_copy_skip_existing,
    _share_import_collect_files,
    _share_import_extract_package,
    _share_import_load_info,
    _share_import_meta_for_card,
    _share_import_mod_target_map,
    _share_import_target_for_card,
)
from ui.pages.koi_share_reconcile import setup_share_import_tab, setup_share_reconcile_tab
from ui.queue_widgets import DropListWidget
from app.icon_resources import icon_file_path

try:
    from PySide6.QtSvg import QSvgRenderer
except Exception:
    QSvgRenderer = None


_CHARACTER_CARD_TYPES = {
    "kk_character",
    "kk_character_sp",
    "kk_character_steam",
    "kks_character",
}
_SHARE_ALLOWED_CARD_TYPES = _CHARACTER_CARD_TYPES | {"clothes", "scene"}
_G_PACK_BASELINE_JSON_NAME = "G大整合_guid_mod.json"
_SHARE_CARD_PREVIEW_SIZE = QSize(71, 100)
_SHARE_CARD_ITEM_SIZE = QSize(90, 144)


def _share_path_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve(strict=False)).lower()
    except Exception:
        return str(path or "").strip().lower()


def _share_delete_icon_path(self) -> str:
    path = icon_file_path("laji.svg", getattr(self, "icons_dir", ""))
    if path:
        return path
    fallback = Path(__file__).resolve().parents[2] / "icons" / "laji.svg"
    return str(fallback) if fallback.is_file() else ""


def _rounded_card_pixmap(path: str | Path, target: QSize) -> QPixmap:
    out = QPixmap(target)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(0, 0, target.width(), target.height())
        clip = QPainterPath()
        clip.addRoundedRect(rect, 8, 8)
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor("#15161d"))

        pix = QPixmap(str(path))
        if not pix.isNull():
            scaled = pix.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (target.width() - scaled.width()) // 2
            y = (target.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
    finally:
        painter.end()
    return out


class ShareCardDeleteHitArea(QPushButton):
    hoverChanged = Signal(bool)

    def __init__(self, icon_path: str = "", parent=None):
        super().__init__(parent)
        self.icon_path = str(icon_path or "")
        self._delete_press = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def enterEvent(self, event):
        self.hoverChanged.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if pos.y() >= self.height() / 2
            else Qt.CursorShape.ArrowCursor
        )
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self._delete_press = bool(event.button() == Qt.MouseButton.LeftButton and pos.y() >= self.height() / 2)
        if self._delete_press:
            super().mousePressEvent(event)
        else:
            self.setDown(False)
            event.accept()

    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self._delete_press and pos.y() >= self.height() / 2:
            super().mouseReleaseEvent(event)
        else:
            self.setDown(False)
            event.accept()
        self._delete_press = False

    def _draw_icon(self, painter: QPainter, rect: QRectF) -> None:
        icon_size = 18
        icon_rect = QRectF(
            rect.center().x() - icon_size / 2,
            rect.center().y() - icon_size / 2 + 32,
            icon_size,
            icon_size,
        )
        if self.icon_path and QSvgRenderer is not None:
            renderer = QSvgRenderer(self.icon_path)
            if renderer.isValid():
                icon = QPixmap(icon_size, icon_size)
                icon.fill(Qt.GlobalColor.transparent)
                icon_painter = QPainter(icon)
                try:
                    icon_painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    renderer.render(icon_painter, QRectF(0, 0, icon_size, icon_size))
                    icon_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    icon_painter.fillRect(icon.rect(), QColor("#ffffff"))
                finally:
                    icon_painter.end()
                painter.drawPixmap(icon_rect.toRect(), icon)
                return
        pix = QPixmap(self.icon_path)
        if not pix.isNull():
            painter.drawPixmap(icon_rect.toRect(), pix.scaled(
                icon_rect.size().toSize(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#ffffff"), 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        x = icon_rect.x()
        y = icon_rect.y()
        painter.drawLine(int(x + 5), int(y + 6), int(x + 17), int(y + 6))
        painter.drawLine(int(x + 8), int(y + 3), int(x + 14), int(y + 3))
        painter.drawRoundedRect(QRectF(x + 6, y + 7, 10, 12), 1.5, 1.5)
        painter.drawLine(int(x + 9), int(y + 10), int(x + 9), int(y + 17))
        painter.drawLine(int(x + 13), int(y + 10), int(x + 13), int(y + 17))
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(self.rect())
            clip = QPainterPath()
            clip.addRoundedRect(rect, 8, 8)
            painter.setClipPath(clip)
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
            gradient.setColorAt(0.34, QColor(0, 0, 0, 18))
            gradient.setColorAt(0.62, QColor(0, 0, 0, 172))
            gradient.setColorAt(1.0, QColor(0, 0, 0, 252))
            painter.fillRect(rect, gradient)
            painter.setPen(QColor("#ffffff"))
            self._draw_icon(painter, rect)
        finally:
            painter.end()


class ShareCardPreviewWidget(QWidget):
    removeClicked = Signal()

    def __init__(self, path_text: str, parent=None, remove_icon_path: str = ""):
        super().__init__(parent)
        self.path_text = str(path_text)
        self.remove_icon_path = str(remove_icon_path or "")
        self._hovered = False
        self.setObjectName("ShareCardPreviewItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self.setFixedSize(_SHARE_CARD_ITEM_SIZE)
        self.setToolTip(self.path_text)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(5)

        self.preview = QLabel()
        self.preview.setObjectName("ShareCardPreviewThumb")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(_SHARE_CARD_PREVIEW_SIZE)
        self.preview.setPixmap(_rounded_card_pixmap(self.path_text, _SHARE_CARD_PREVIEW_SIZE))
        layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title_label = QLabel(Path(self.path_text).name)
        self.title_label.setObjectName("ShareCardPreviewTitle")
        self.title_label.setFixedWidth(_SHARE_CARD_PREVIEW_SIZE.width())
        self.title_label.setFixedHeight(22)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setToolTip(self.path_text)
        layout.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.remove_hit_area = ShareCardDeleteHitArea(self.remove_icon_path, self)
        self.remove_hit_area.setObjectName("ShareCardDeleteHitArea")
        self.remove_hit_area.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_hit_area.setToolTip("从队列中移除")
        self.remove_hit_area.setText("")
        self.remove_hit_area.setFlat(True)
        self.remove_hit_area.clicked.connect(self.removeClicked.emit)
        self.remove_hit_area.hoverChanged.connect(self._set_hovered)
        self.remove_hit_area.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        preview_rect = self.preview.geometry()
        self.remove_hit_area.setGeometry(
            preview_rect.x() - 2,
            preview_rect.y() - 1,
            preview_rect.width() + 2,
            preview_rect.height() + 2,
        )
        self.remove_hit_area.raise_()

    def _set_hovered(self, hovered: bool, event=None):
        self._hovered = bool(hovered)
        self.remove_hit_area.setVisible(self._hovered)
        self.remove_hit_area.raise_()
        self.update()
        if event is not None:
            event.accept()

    def enterEvent(self, event):
        self._set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if self._hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#1d2029"))
                painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)

            thumb_rect = QRectF(self.preview.geometry()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor("#ffffff") if self._hovered else QColor("#2a2d3a"), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(thumb_rect, 8, 8)
        finally:
            painter.end()


class ShareCardQueueWidget(DropListWidget):
    """Drag-and-drop queue for Koikatsu PNG character, clothes, and scene cards."""

    cardsDropped = Signal(list)
    cardsRejected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent=parent, is_dir_only=False, placeholder_text="⬇️ 请将 PNG 角色卡 / 服装卡 / 场景卡拖拽到此处...")
        self.setObjectName("TaskQueue")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setViewMode(self.ViewMode.IconMode)
        self.setResizeMode(self.ResizeMode.Adjust)
        self.setMovement(self.Movement.Static)
        self.setFlow(self.Flow.LeftToRight)
        self.setWrapping(True)
        self.setGridSize(_SHARE_CARD_ITEM_SIZE + QSize(4, 4))
        self.setSpacing(3)
        self.setStyleSheet("""
            QListWidget#TaskQueue {
                background-color: #1b1c25;
                border: 1px solid #2c3040;
                border-radius: 8px;
                padding: 6px;
                outline: none;
            }
            QListWidget#TaskQueue::item,
            QListWidget#TaskQueue::item:hover,
            QListWidget#TaskQueue::item:selected,
            QListWidget#TaskQueue::item:selected:active,
            QListWidget#TaskQueue::item:selected:!active {
                background: transparent;
                border: none;
            }
            QWidget#ShareCardPreviewItem {
                background: transparent;
                border-radius: 8px;
            }
            QLabel#ShareCardPreviewThumb {
                background-color: #15161d;
                color: #ff79c6;
                font-weight: 800;
                border-radius: 8px;
            }
            QLabel#ShareCardPreviewTitle {
                color: #f8f8f2;
                font-size: 9px;
                font-weight: 800;
            }
            QPushButton#ShareCardDeleteHitArea {
                background: transparent;
                border: none;
            }
        """)
        self.setMinimumHeight(96)

    def set_compact_queue_items(self):
        self.setSpacing(3)

    def _looks_like_png_file(self, file_path: str) -> bool:
        path = Path(file_path)
        return path.is_file() and path.suffix.lower() == ".png"

    def _validate_share_card(self, file_path: str) -> tuple[bool, str]:
        path = Path(file_path)
        if not path.is_file():
            return False, "不是普通文件"
        if path.suffix.lower() != ".png":
            return False, "不是 PNG 文件"
        try:
            info = detect_card(
                path,
                use_optional_kkloader=False,
                compute_sha256=False,
                extract_dependencies=False,
            )
        except TypeError:
            # 兼容旧签名，避免因为可选参数差异导致拖拽失效。
            info = detect_card(path)
        except Exception as exc:
            return False, f"识别失败：{exc}"

        if not getattr(info, "is_png", False):
            return False, "不是有效 PNG 文件"
        if not getattr(info, "is_card", False):
            return False, getattr(info, "note", "未识别为恋活卡片") or "未识别为恋活卡片"
        card_type = str(getattr(info, "card_type", "") or "")
        if card_type not in _SHARE_ALLOWED_CARD_TYPES:
            label = str(getattr(info, "card_label", "") or card_type or "未知类型")
            return False, f"不是可分享卡片：{label}"
        return True, ""

    def _local_paths_from_event(self, event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile() and url.toLocalFile()]

    def add_queue_path(self, file_path):
        file_path = str(Path(file_path))
        key = _share_path_key(file_path)
        existing = {_share_path_key(item.data(Qt.ItemDataRole.UserRole)) for item in self._real_items()}
        if key in existing:
            return False

        self.remove_placeholder()
        item = QListWidgetItem("")
        item.setData(Qt.ItemDataRole.UserRole, file_path)
        item.setToolTip(file_path)
        item.setSizeHint(_SHARE_CARD_ITEM_SIZE)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self.addItem(item)

        card = ShareCardPreviewWidget(file_path, self, remove_icon_path=self.remove_icon_path)
        card.removeClicked.connect(lambda item=item: self.remove_queue_item(item))
        self.setItemWidget(item, card)
        if len(self._real_items()) == 1:
            self.setCurrentItem(item)
        self.queueChanged.emit()
        return True


    def dragEnterEvent(self, event):
        paths = self._local_paths_from_event(event)
        if any(self._looks_like_png_file(path) for path in paths):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        paths = self._local_paths_from_event(event)
        if not paths:
            event.ignore()
            return

        accepted: list[str] = []
        rejected: list[str] = []
        for file_path in paths:
            ok, reason = self._validate_share_card(file_path)
            if not ok:
                rejected.append(f"{Path(file_path).name}：{reason}")
                continue
            if self.add_queue_path(file_path):
                accepted.append(str(Path(file_path)))
            else:
                rejected.append(f"{Path(file_path).name}：已在队列中")

        self.ensure_placeholder()
        if accepted:
            self.cardsDropped.emit(accepted)
            event.acceptProposedAction()
        else:
            event.ignore()
        if rejected:
            self.cardsRejected.emit("\n".join(rejected[:12]))


class ShareQueueStatusLabel(QLabel):
    """Compact queue status that keeps counts visible and elides long file names."""

    _MIN_WIDTH = 560
    _MAX_WIDTH = 680

    def __init__(self, parent=None):
        super().__init__(parent)
        self._count_text = "队列：0 张 PNG 卡片"
        self._current_name = ""
        self.setObjectName("ToolHintLabel")
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(self._MIN_WIDTH)
        self.setMaximumWidth(self._MAX_WIDTH)
        self.set_status(0, "")

    def sizeHint(self):
        hint = super().sizeHint()
        width = max(self._MIN_WIDTH, min(hint.width(), self._MAX_WIDTH))
        return QSize(width, hint.height())

    def set_status(self, count: int, current_name: str = ""):
        self._count_text = f"队列：{count} 张 PNG 卡片"
        self._current_name = str(current_name or "")
        tooltip = self._count_text
        if self._current_name:
            tooltip = f"{tooltip}｜当前：{self._current_name}"
        self.setToolTip(tooltip)
        self._refresh_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_text()

    def _refresh_text(self):
        if not self._current_name:
            self.setText(self._count_text)
            return

        full_text = f"{self._count_text}｜当前：{self._current_name}"
        available_width = max(80, self.width() or self.maximumWidth())
        metrics = self.fontMetrics()
        prefix = f"{self._count_text}｜当前："
        name_width = available_width - metrics.horizontalAdvance(prefix) - 4
        if name_width > 24:
            current_name = metrics.elidedText(
                self._current_name,
                Qt.TextElideMode.ElideMiddle,
                name_width,
            )
            text = f"{prefix}{current_name}"
        else:
            text = metrics.elidedText(full_text, Qt.TextElideMode.ElideMiddle, available_width)
        self.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, available_width))


def setup_koi_share_page(window):
    self = window
    root_layout = QVBoxLayout(self.tab_koi_share)
    root_layout.setContentsMargins(0, 0, 0, 0)
    root_layout.setSpacing(8)

    self.koi_share_tabs = QTabWidget()
    self.koi_share_tabs.setObjectName("KoiShareTabs")
    self.koi_share_tabs.setDocumentMode(True)
    package_tab = QWidget()
    import_tab = QWidget()
    reconcile_tab = QWidget()
    self.koi_share_tabs.addTab(package_tab, "生成分享包")
    self.koi_share_tabs.addTab(import_tab, "导入/恢复")
    self.koi_share_tabs.addTab(reconcile_tab, "离线对账")
    root_layout.addWidget(self.koi_share_tabs, 1)

    layout = QVBoxLayout(package_tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card("分享包设置")
    hint = QLabel("把 KK / KKS 角色卡、服装卡或场景卡加入下方队列后，可以生成分享包或仅分类文件夹；导入/恢复可读取本程序生成的分享包，并按导出信息自动判断目标游戏和卡片目录。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    row_opts = QHBoxLayout()
    self.koi_share_include_installed = QCheckBox("包含游戏 Mods 中已安装的依赖")
    self.koi_share_include_installed.setChecked(True)
    self.koi_share_include_installed.setToolTip("勾选后，会把当前游戏 Mods 目录里已经安装、且队列卡片实际引用到的 zipmod 也放进分享包。适合做完整依赖包。")
    self.koi_share_include_repo = QCheckBox("包含本地仓库可补齐的依赖")
    self.koi_share_include_repo.setChecked(True)
    self.koi_share_include_repo.setToolTip("勾选后，会从 Mod 仓库 / 全局索引中查找队列卡片缺少但可补齐的 zipmod，并加入分享包。")
    row_opts.addWidget(self.koi_share_include_installed)
    row_opts.addWidget(self.koi_share_include_repo)
    row_opts.addStretch(1)
    group_layout.addLayout(row_opts)

    row_g_pack = QHBoxLayout()
    self.koi_share_exclude_g_pack = QCheckBox("排除 G大整合中已有的 Mod")
    self.koi_share_exclude_g_pack.setChecked(True)
    self.koi_share_exclude_g_pack.setToolTip("勾选后，命中 G大整合 GUID JSON 的依赖不会放进分享包。")
    self.koi_share_g_pack_json_line = QLineEdit()
    self.koi_share_g_pack_json_line.setObjectName("PathLineEdit")
    self.koi_share_g_pack_json_line.setReadOnly(True)
    self.koi_share_g_pack_json_line.setToolTip("当前使用的 G大整合 GUID 基准。默认使用程序内置基准；也可以手动选择外部 JSON 覆盖。")
    self.koi_share_g_pack_json_line.setPlaceholderText("未选择 G大整合 JSON")
    self.koi_share_g_pack_json_line.setText(_g_pack_baseline_display_text(_g_pack_baseline_json_path(self)))
    btn_choose_g_pack = QPushButton("选择 G大整合 JSON")
    btn_choose_g_pack.setToolTip("手动选择或替换 G大整合 GUID JSON，用于排除圈内常见 Mod。")
    btn_choose_g_pack.clicked.connect(lambda: choose_g_pack_baseline_json(self))
    row_g_pack.addWidget(self.koi_share_exclude_g_pack)
    row_g_pack.addWidget(self.koi_share_g_pack_json_line, 1)
    row_g_pack.addWidget(btn_choose_g_pack)
    group_layout.addLayout(row_g_pack)

    row_structure = QHBoxLayout()
    self.koi_share_layout_grouped = QCheckBox("按角色分组")
    self.koi_share_layout_grouped.setChecked(True)
    self.koi_share_layout_grouped.setToolTip("每张卡片单独一个文件夹，里面分为 card/ 和 mods/。适合按卡片单独分享或检查。")
    self.koi_share_layout_centralized = QCheckBox("集中分类")
    self.koi_share_layout_centralized.setToolTip("所有卡片放在 cards/，所有 Mod 放在 mods/，重复 Mod 只保留一份。适合多人卡片包。")
    self.koi_share_layout_group = QButtonGroup(self)
    self.koi_share_layout_group.setExclusive(True)
    self.koi_share_layout_group.addButton(self.koi_share_layout_grouped)
    self.koi_share_layout_group.addButton(self.koi_share_layout_centralized)
    self.koi_share_folder_only = QCheckBox("仅分类")
    self.koi_share_folder_only.setToolTip("只生成文件夹结构，不压缩成 zip。选择游戏 Mods 文件夹或游戏 Mods 内的卡片时不会生效。")
    for button in (self.koi_share_layout_grouped, self.koi_share_layout_centralized, self.koi_share_folder_only):
        row_structure.addWidget(button)
    row_structure.addStretch(1)
    group_layout.addLayout(row_structure)

    row_actions = QHBoxLayout()
    btn_package = QPushButton("生成分享包")
    self.koi_share_package_button = btn_package
    btn_package.setObjectName("PrimaryActionButton")
    btn_package.clicked.connect(lambda: create_share_package_ui(self))
    self.koi_share_folder_only.toggled.connect(lambda *_: update_share_package_button_text(self))
    btn_open = QPushButton("打开输出目录")
    btn_open.clicked.connect(lambda: open_share_output_dir(self))
    for button in (btn_package, btn_open):
        button.setFixedHeight(30)
        row_actions.addWidget(button)
    row_actions.addStretch(1)
    group_layout.addLayout(row_actions)
    layout.addWidget(group)
    update_share_package_button_text(self)

    group_queue, queue_layout = self.create_card("")
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    queue_header = QHBoxLayout()
    queue_title = QLabel("卡片分享队列")
    queue_title.setObjectName("CardTitle")
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    self.koi_share_queue_status = ShareQueueStatusLabel()
    queue_header.addWidget(self.koi_share_queue_status)
    btn_clear_queue = QPushButton("清空队列")
    btn_clear_queue.setFixedHeight(24)
    btn_clear_queue.clicked.connect(lambda: clear_share_queue(self))
    queue_header.addWidget(btn_clear_queue)
    queue_layout.addLayout(queue_header)
    queue_hint = QLabel("接受可识别的 KK / KKS PNG 角色卡、服装卡与场景卡。普通图片、zipmod 和文件夹会被忽略。")
    queue_hint.setObjectName("ToolHintLabel")
    queue_hint.setWordWrap(True)
    queue_layout.addWidget(queue_hint)

    self.koi_share_queue = ShareCardQueueWidget(self)
    self.koi_share_queue.set_remove_icon_path(_share_delete_icon_path(self))
    self.koi_share_queue.set_compact_queue_items()
    self.koi_share_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_share_queue.queueChanged.connect(lambda: update_share_queue_status(self))
    self.koi_share_queue.currentItemChanged.connect(lambda _current, _previous: update_share_queue_status(self))
    self.koi_share_queue.cardsDropped.connect(lambda paths: on_share_queue_cards_dropped(self, paths))
    self.koi_share_queue.cardsRejected.connect(lambda message: on_share_queue_cards_rejected(self, message))
    queue_layout.addWidget(self.koi_share_queue)
    layout.addWidget(group_queue, 1)

    self.koi_share_last_output = ""
    self.koi_share_queue_card_metadata = {}
    update_share_queue_status(self)
    setup_share_import_tab(self, import_tab, import_or_restore_share_package, open_share_output_dir)
    setup_share_reconcile_tab(self, reconcile_tab, share_queue_paths)


def choose_g_pack_baseline_json(self):
    current = _g_pack_baseline_json_path(self)
    start = str(Path(current).parent) if current and not is_builtin_guid_baseline_path(current) else ""
    path, _ = QFileDialog.getOpenFileName(self, "选择 G大整合 GUID JSON", start, "JSON 文件 (*.json);;所有文件 (*.*)")
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["g_pack_baseline_json"] = path
    if hasattr(self, "save_config"):
        self.save_config()
    line = getattr(self, "koi_share_g_pack_json_line", None)
    if line is not None:
        line.setText(_g_pack_baseline_display_text(path))
    checkbox = getattr(self, "koi_share_exclude_g_pack", None)
    if checkbox is not None:
        checkbox.setChecked(True)
    if hasattr(self, "log"):
        self.log(f"[分享备份导入] 已选择 G大整合 JSON：{path}")


def update_share_package_button_text(self):
    button = getattr(self, "koi_share_package_button", None)
    folder_only = getattr(self, "koi_share_folder_only", None)
    if button is None or folder_only is None:
        return
    button.setText("备份当前队列" if folder_only.isChecked() else "生成分享包")


def _log_share_message(self, message: str) -> None:
    if message and hasattr(self, "log"):
        self.log(f"[分享备份导入] {message}")


def share_queue_paths(self) -> list[str]:
    queue = getattr(self, "koi_share_queue", None)
    if queue is None:
        return []
    paths: list[str] = []
    for row in range(queue.count()):
        item = queue.item(row)
        if not item:
            continue
        raw = item.data(Qt.UserRole)
        if raw and raw != getattr(queue, "PLACEHOLDER_MARK", "__queue_placeholder__"):
            paths.append(str(raw))
    return paths


def _current_card(self) -> str:
    queue = getattr(self, "koi_share_queue", None)
    if queue is not None:
        item = queue.currentItem()
        if item and item.data(Qt.UserRole) != getattr(queue, "PLACEHOLDER_MARK", "__queue_placeholder__"):
            raw = item.data(Qt.UserRole)
            if raw:
                return str(raw)
    paths = share_queue_paths(self)
    return paths[0] if paths else ""



def _select_share_queue_path(self, path: str) -> None:
    queue = getattr(self, "koi_share_queue", None)
    if queue is None or not path:
        return
    target = str(Path(path))
    for row in range(queue.count()):
        item = queue.item(row)
        if not item or item.data(Qt.UserRole) == getattr(queue, "PLACEHOLDER_MARK", "__queue_placeholder__"):
            continue
        if str(Path(str(item.data(Qt.UserRole) or ""))) == target:
            queue.setCurrentItem(item)
            return


def _share_queue_metadata_keys(path: str | Path) -> list[str]:
    text = str(Path(path))
    return [text.lower(), Path(text).name.lower()]


def _share_queue_metadata_for_path(self, path: str | Path) -> dict[str, str]:
    metadata = getattr(self, "koi_share_queue_card_metadata", {}) or {}
    for key in _share_queue_metadata_keys(path):
        value = metadata.get(key)
        if value:
            return dict(value)
    return {}


def _remember_share_queue_metadata(self, path: str | Path, metadata: dict[str, object] | None) -> None:
    if not hasattr(self, "koi_share_queue_card_metadata"):
        self.koi_share_queue_card_metadata = {}
    clean = {
        "game": str((metadata or {}).get("game") or "").strip().lower(),
        "file_type": str((metadata or {}).get("file_type") or "").strip().lower(),
    }
    for key in _share_queue_metadata_keys(path):
        self.koi_share_queue_card_metadata[key] = clean


def add_cards_to_share_queue(self, paths, source_label: str = "外部", card_metadata: dict[str, dict[str, object]] | None = None) -> tuple[list[str], list[str]]:
    """Add supported Koikatsu PNG card files to the share queue from another page.

    Return (accepted, rejected). Accepted means the card is valid and is now in
    the queue, including cards that were already queued.
    """
    queue = getattr(self, "koi_share_queue", None)
    if queue is None:
        return [], ["分享备份导入页面尚未初始化"]

    accepted: list[str] = []
    rejected: list[str] = []
    added: list[str] = []
    already: list[str] = []
    seen_input: set[str] = set()
    existing = {str(Path(p)).lower() for p in share_queue_paths(self)}

    for raw in paths or []:
        if not raw:
            continue
        path = str(Path(str(raw)))
        key = path.lower()
        if key in seen_input:
            continue
        seen_input.add(key)
        ok, reason = queue._validate_share_card(path) if hasattr(queue, "_validate_share_card") else (True, "")
        if not ok:
            rejected.append(f"{Path(path).name}：{reason}")
            continue
        metadata = {}
        if card_metadata:
            metadata = card_metadata.get(path) or card_metadata.get(str(Path(path)).lower()) or card_metadata.get(Path(path).name) or {}
        if key in existing:
            accepted.append(path)
            already.append(path)
            _remember_share_queue_metadata(self, path, metadata)
            continue
        if queue.add_queue_path(path):
            accepted.append(path)
            added.append(path)
            existing.add(key)
            _remember_share_queue_metadata(self, path, metadata)
        else:
            # add_queue_path 返回 False 基本就是重复；仍视为可用队列项。
            accepted.append(path)
            already.append(path)
            existing.add(key)
            _remember_share_queue_metadata(self, path, metadata)

    queue.ensure_placeholder()
    if accepted:
        _select_share_queue_path(self, accepted[0])
    update_share_queue_status(self)

    if accepted or rejected:
        lines = [f"来自{source_label}的卡片已发送到分享队列："]
        lines.append(f"新增：{len(added)} 张｜已在队列：{len(already)} 张｜未加入：{len(rejected)} 项")
        if added:
            lines.append("")
            lines.append("新增卡片：")
            lines.extend(f"- {Path(path).name}" for path in added[:60])
            if len(added) > 60:
                lines.append(f"... 还有 {len(added) - 60} 张已省略")
        if already:
            lines.append("")
            lines.append("已在队列：")
            lines.extend(f"- {Path(path).name}" for path in already[:30])
            if len(already) > 30:
                lines.append(f"... 还有 {len(already) - 30} 张已省略")
        if rejected:
            lines.append("")
            lines.append("未加入：")
            lines.extend(f"- {item}" for item in rejected[:30])
            if len(rejected) > 30:
                lines.append(f"... 还有 {len(rejected) - 30} 项已省略")
        lines.append("")
        lines.append("生成分享包时会处理队列中的全部卡片，自动判断或沿用来源页的 KK / KKS，并按 GUID 去重复制实际依赖 zipmod。")
        _log_share_message(self, "\n".join(lines))
    return accepted, rejected

def update_share_queue_status(self):
    paths = share_queue_paths(self)
    current = _current_card(self)
    label = getattr(self, "koi_share_queue_status", None)
    if label is not None:
        if hasattr(label, "set_status"):
            label.set_status(len(paths), Path(current).name if current else "")
        elif current:
            label.setText(f"队列：{len(paths)} 张 PNG 卡片｜当前：{Path(current).name}")
        else:
            label.setText(f"队列：{len(paths)} 张 PNG 卡片")


def on_share_queue_cards_dropped(self, paths: list[str]):
    update_share_queue_status(self)
    text = [f"已加入分享队列：{len(paths)} 张", ""]
    text.extend(str(path) for path in paths)
    text.append("")
    text.append("生成分享包时会处理队列中的全部卡片，自动判断 KK / KKS，并按 GUID 去重复制实际依赖 zipmod。")
    _log_share_message(self, "\n".join(text))


def on_share_queue_cards_rejected(self, message: str):
    update_share_queue_status(self)
    _log_share_message(self, f"以下文件未加入分享队列：\n{message}")


def clear_share_queue(self):
    queue = getattr(self, "koi_share_queue", None)
    if queue is not None:
        queue.clear_queue()
    if hasattr(self, "koi_share_queue_card_metadata"):
        self.koi_share_queue_card_metadata.clear()
    update_share_queue_status(self)
    _log_share_message(self, "分享队列已清空。")


def create_share_package_ui(self):
    cards = share_queue_paths(self)
    if not cards:
        QMessageBox.information(self, "提示", "请先把有效的 PNG 角色卡、服装卡或场景卡加入分享队列。")
        return

    card_games: dict[str, str] = {}
    card_metadata: dict[str, dict[str, str]] = {}
    invalid: list[str] = []
    for card in cards:
        try:
            info = _detect_card_info(card)
            queued_meta = _share_queue_metadata_for_path(self, card)
            game = str(queued_meta.get("game") or "").strip().lower() or _game_from_card(self, card)
            card_type = str(queued_meta.get("file_type") or getattr(info, "card_type", "") or "").strip().lower()
            card_games[str(Path(card))] = game
            metadata = {
                "game": game,
                "gender": _share_export_gender_for_card(self, card, game, info),
                "file_type": card_type,
            }
            card_metadata[str(Path(card))] = metadata
            card_metadata[Path(card).name] = metadata
        except Exception as exc:
            invalid.append(f"{Path(card).name}：{exc}")
    if invalid:
        QMessageBox.warning(self, "队列中存在无效卡片", "以下项目无法生成分享包：\n" + "\n".join(invalid[:12]))
        return

    include_installed = _checkbox_checked(self, "koi_share_include_installed", True)
    include_repo = _checkbox_checked(self, "koi_share_include_repo", True)
    exclude_g_pack = _checkbox_checked(self, "koi_share_exclude_g_pack", False)
    g_pack_json = _g_pack_baseline_json_path(self) if exclude_g_pack else ""
    if exclude_g_pack and g_pack_json and hasattr(self, "koi_share_g_pack_json_line"):
        self.koi_share_g_pack_json_line.setText(_g_pack_baseline_display_text(g_pack_json))
    if exclude_g_pack and (not g_pack_json or (not is_builtin_guid_baseline_path(g_pack_json) and not Path(g_pack_json).is_file())):
        QMessageBox.warning(self, "G大整合基准未设置", "已勾选“排除 G大整合中已有的 Mod”，但没有找到有效基准。\n\n程序默认内置 G大整合基准；也可以手动选择外部 JSON 覆盖。")
        return
    kk_mods, repo = _paths_for_game(self, "kk")
    kks_mods, _repo2 = _paths_for_game(self, "kks")
    games = set(card_games.values())

    if not include_installed and not include_repo:
        ret = QMessageBox.question(
            self,
            "仅打包卡片",
            "当前没有勾选游戏 Mods 或 Mod 仓库，分享包将只包含卡片和报告，不会包含 zipmod。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
    if include_repo and not repo and not include_installed:
        QMessageBox.warning(self, "路径未设置", "Mod 仓库路径未设置。请先到软件设置配置路径，或勾选游戏 Mods 依赖。")
        return
    if include_installed and "kk" in games and not kk_mods and (not include_repo or not repo):
        QMessageBox.warning(self, "路径未设置", "队列中包含 KK 卡片，但 KK 游戏 Mods 路径未设置，且没有可用 Mod 仓库。")
        return
    if include_installed and "kks" in games and not kks_mods and (not include_repo or not repo):
        QMessageBox.warning(self, "路径未设置", "队列中包含 KKS 卡片，但 KKS 游戏 Mods 路径未设置，且没有可用 Mod 仓库。")
        return

    package_layout = _share_package_layout(self)
    folder_only = _share_folder_only(self)
    if len(cards) == 1:
        first = Path(cards[0])
        default_name = first.with_name(f"{first.stem}_onion_share.zip")
    else:
        default_name = Path(cards[0]).with_name(f"OnionProtocol_卡片分享包_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip")
    if folder_only:
        target = QFileDialog.getExistingDirectory(self, "选择仅分类输出文件夹", str(default_name.with_suffix("")))
        if target:
            reason = _folder_only_block_reason(self, cards, target)
            if reason:
                QMessageBox.warning(self, "仅分类不可用", reason)
                return
    else:
        target, _ = QFileDialog.getSaveFileName(self, "保存卡片+Mod分享包", str(default_name), "Zip 压缩包 (*.zip);;所有文件 (*.*)")
    if not target:
        return
    progress = QProgressDialog("正在准备生成分享包...", "取消", 0, max(len(cards), 1) + 2, self)
    progress.setWindowTitle("生成分享包")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    progress.show()

    def progress_callback(current: int, total: int, message: str) -> bool:
        total = max(int(total or 1), 1)
        current = min(max(int(current or 0), 0), total)
        progress.setMaximum(total)
        progress.setValue(current)
        progress.setLabelText(message or "正在生成分享包...")
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        result = build_multi_card_share_package(
            cards,
            target,
            {"kk": kk_mods, "kks": kks_mods},
            repo,
            card_games=card_games,
            include_installed=include_installed,
            include_repository=include_repo,
            exclude_guid_baseline=exclude_g_pack,
            guid_baseline_path=g_pack_json,
            package_layout=package_layout,
            output_as_folder=folder_only,
            card_metadata=card_metadata,
            progress_callback=progress_callback,
        )
        self.koi_share_last_output = result.package_path
        if hasattr(self, "log"):
            self.log(
                f"[分享备份导入] 已生成分享包：{result.package_path} | 卡片 {len(cards)} 张 | "
                f"zipmod {len(result.included_mods)} 个，G大整合已排除 {len(result.excluded_baseline_guids)} 个，"
                f"未找到 {len(result.missing_guids)} 个。\n{result.report_text}"
            )
        QMessageBox.information(self, "完成", f"分享包已生成：\n{result.package_path}")
    except Exception as exc:
        _log_share_message(self, f"生成分享包失败：{exc}")
        QMessageBox.warning(self, "生成失败", str(exc))
    finally:
        progress.close()


def import_or_restore_share_package(self):
    package, _ = QFileDialog.getOpenFileName(
        self,
        "选择 OnionProtocol 分享包",
        "",
        "OnionProtocol 分享包 (*.zip);;所有文件 (*.*)",
    )
    if not package:
        folder = QFileDialog.getExistingDirectory(self, "或选择仅分类分享文件夹", "")
        if not folder:
            return
        package = folder

    temp_holder = None
    try:
        root, temp_holder = _share_import_extract_package(package)
        cards, mods = _share_import_collect_files(root)
        share_info = _share_import_load_info(root)
        if not cards:
            QMessageBox.warning(self, "无法导入", "没有在分享包中找到 card/cards 文件夹里的 PNG 卡片。")
            return

        card_plan: list[tuple[Path, Path, str]] = []
        folder_games: dict[str, str] = {}
        skipped_cards: list[str] = []
        games: set[str] = set()
        for card in cards:
            try:
                info = detect_card(card, use_optional_kkloader=False)
            except TypeError:
                info = detect_card(card)
            except Exception as exc:
                skipped_cards.append(f"{card.name}：识别失败 {exc}")
                continue
            if not getattr(info, "is_card", False):
                skipped_cards.append(f"{card.name}：不是可识别卡片")
                continue
            imported_meta = _share_import_meta_for_card(root, card, share_info)
            target, game, reason = _share_import_target_for_card(self, card, info, imported_meta)
            if game in {"kk", "kks"}:
                games.add(game)
            if target is None:
                skipped_cards.append(f"{card.name}：{reason}")
                continue
            card_plan.append((card, target, game))
            try:
                rel_parts = card.relative_to(root).parts
                if len(rel_parts) >= 3 and rel_parts[1].lower() == "card":
                    folder_games[str(rel_parts[0])] = game
            except Exception:
                pass

        mod_target_map, missing_mod_targets = _share_import_mod_target_map(self, games)
        mod_targets = list(mod_target_map.values())
        mod_plan: list[tuple[Path, Path]] = []
        skipped_mods: list[str] = []
        for mod in mods:
            try:
                rel_parts = mod.relative_to(root).parts
            except Exception:
                rel_parts = ()
            candidate_targets: list[Path] = []
            if rel_parts and rel_parts[0].lower() == "mods":
                candidate_targets = list(mod_target_map.values())
            elif len(rel_parts) >= 3 and rel_parts[1].lower() == "mods":
                game = folder_games.get(str(rel_parts[0]), "")
                if game in mod_target_map:
                    candidate_targets = [mod_target_map[game]]
            if not candidate_targets:
                skipped_mods.append(f"{mod.name}：无法判断目标 Mods 目录")
                continue
            for target in candidate_targets:
                mod_plan.append((mod, target))
        lines = [
            "即将导入 OnionProtocol 分享包",
            "=" * 42,
            f"来源：{package}",
            f"识别卡片：{len(cards)} 张",
            f"可导入卡片：{len(card_plan)} 张",
            f"zipmod：{len(mods)} 个",
            f"可导入 zipmod：{len(mod_plan)} 项",
            f"涉及游戏：{', '.join(sorted(g.upper() for g in games)) or '-'}",
            "",
            "导入规则：只复制，不移动；同名已存在则跳过，不覆盖。",
            "",
            "卡片目标：",
        ]
        for _card, target, game in card_plan[:10]:
            lines.append(f"- {_card.name} -> {game.upper()}：{target}")
        if len(card_plan) > 10:
            lines.append(f"... 其余 {len(card_plan) - 10} 张已省略")
        lines.extend(["", "Mod 目标："])
        if mod_targets:
            lines.extend(f"- {target}" for target in mod_targets)
        else:
            lines.append("- 无可用 Mods 目标")
        if skipped_cards:
            lines.extend(["", f"将跳过卡片：{len(skipped_cards)} 张"])
            lines.extend(f"- {item}" for item in skipped_cards[:8])
        if skipped_mods:
            lines.extend(["", f"将跳过 Mod：{len(skipped_mods)} 个"])
            lines.extend(f"- {item}" for item in skipped_mods[:8])
        if missing_mod_targets:
            lines.extend(["", "Mods 目录问题："])
            lines.extend(f"- {item}" for item in missing_mod_targets)
        if not card_plan and not mod_plan:
            QMessageBox.warning(self, "无法导入", "\n".join(lines))
            return
        lines.extend(["", "是否继续导入/恢复？"])
        ret = QMessageBox.question(
            self,
            "确认导入/恢复",
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        copied_cards = skipped_existing_cards = copied_mods = skipped_existing_mods = 0
        errors: list[str] = []
        for card, target, _game in card_plan:
            status, detail = _share_copy_skip_existing(card, target)
            if status == "copied":
                copied_cards += 1
            elif status == "skipped":
                skipped_existing_cards += 1
            else:
                errors.append(detail)
        seen_mod_targets: set[tuple[str, str]] = set()
        for mod, target in mod_plan:
            key = (str(target.resolve(strict=False)).lower(), mod.name.lower())
            if key in seen_mod_targets:
                continue
            seen_mod_targets.add(key)
            status, detail = _share_copy_skip_existing(mod, target)
            if status == "copied":
                copied_mods += 1
            elif status == "skipped":
                skipped_existing_mods += 1
            else:
                errors.append(detail)

        report = [
            "导入/恢复完成",
            "=" * 42,
            f"来源：{package}",
            f"卡片复制：{copied_cards}",
            f"卡片同名跳过：{skipped_existing_cards}",
            f"Mod 复制：{copied_mods}",
            f"Mod 同名跳过：{skipped_existing_mods}",
            f"跳过卡片：{len(skipped_cards)}",
            f"跳过 Mod：{len(skipped_mods)}",
            f"异常：{len(errors)}",
        ]
        if skipped_cards:
            report.extend(["", "跳过卡片："])
            report.extend(f"- {item}" for item in skipped_cards[:30])
        if skipped_mods:
            report.extend(["", "跳过 Mod："])
            report.extend(f"- {item}" for item in skipped_mods[:30])
        if errors:
            report.extend(["", "异常："])
            report.extend(f"- {item}" for item in errors[:30])
        text = "\n".join(report)
        if hasattr(self, "log"):
            self.log(f"[分享备份导入] {text}")
        QMessageBox.information(self, "导入/恢复完成", text)
    except zipfile.BadZipFile:
        QMessageBox.warning(self, "无法导入", "选择的文件不是有效 zip 分享包。")
    except Exception as exc:
        QMessageBox.warning(self, "导入/恢复失败", str(exc))
    finally:
        if temp_holder is not None:
            temp_holder.cleanup()


def open_share_output_dir(self):
    raw = getattr(self, "koi_share_last_output", "") or _current_card(self)
    if not raw:
        return
    path = Path(raw)
    target = path.parent if path.is_file() else path
    if target.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
