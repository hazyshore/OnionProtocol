from __future__ import annotations

from app.paths import resource_root

import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize, QRectF, QTimer, QEvent, QObject, QThread, Slot, QSignalBlocker
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QHeaderView,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QSizePolicy,
    QWidget,
)
from PySide6.QtCore import QUrl

from app.i18n import tr
from core.koi_tools import detect_card
from core.koi_loader.author_rules import DEFAULT_AUTHOR_RULES
from core.koi_loader.g_pack_baseline import is_builtin_guid_baseline_path
from core.koi_loader.resource_cleanup import (
    CleanupOptions,
    CleanupPlan,
    cleanup_plan_from_manifest,
    cleanup_manifest_path,
    cleanup_records_root,
)
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.rounded_tables import wrap_table
from ui.resource_browser_v2.browser.flow import ResourceFlowLayout
from ui.tab_utils import make_tool_tabs_transparent
from ui.pages.koi_share_options import (
    _checkbox_checked,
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
from ui.pages.koi_share_reconcile import (
    ledger_owned_guids_for_owner,
    ledger_owner_options,
    setup_share_import_tab,
    setup_share_reconcile_tab,
)
from ui.pages.koi_share_organize_workers import (
    ShareOrganizeScanWorker,
    SharePackageBuildWorker,
    ShareCleanupScanWorker,
    ShareCleanupExecuteWorker,
    ShareCleanupIndexWorker,
)
from ui.pages.koi_share_author_rules import AuthorRulesDialog
from ui.pages.koi_share_organize_utils import (
    classify_mixed_file as _classify_organize_file,
    mixed_safe_group_name as _organize_safe_group_name,
    mixed_size_bytes as _organize_size_bytes,
    mixed_size_label as _organize_size_label,
    mixed_target_label as _organize_target_label,
    share_organize_file_type as _share_organize_file_type,
    share_organize_path_is_visible as _share_organize_path_is_visible,
    share_scene_author_for_card as _share_scene_author_for_card,
)
from ui.queue_widgets import DropListWidget
from ui.mod_completion.card_queue_scan import (
    CardFolderScanBridge,
    CardFolderScanDialog,
    CardFolderScanWorker,
)
from ui.themes import apply_background_transparency, background_is_active, theme_color, theme_font, theme_shape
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
_SHARE_ALLOWED_QUEUE_FILE_TYPES = _SHARE_ALLOWED_CARD_TYPES | {"character", "coordinate"}
_G_PACK_BASELINE_JSON_NAME = "G大整合_guid_mod.json"  # i18n: ignore - canonical bundled data file name.
_SHARE_CARD_PREVIEW_SIZE = QSize(71, 100)
_SHARE_CARD_ITEM_SIZE = QSize(90, 144)
_SHARE_CARD_DELETE_BUTTON_SIZE = QSize(32, 28)
def _share_organize_columns() -> list[str]:
    return [
        tr("share.organize.column.file"),
        tr("share.organize.column.type"),
        tr("share.organize.column.name"),
        tr("share.organize.column.action"),
        tr("share.organize.column.size"),
        tr("share.organize.column.status"),
        tr("share.organize.column.path"),
    ]
_SHARE_ORGANIZE_FILE_COLUMN = 0
_SHARE_ORGANIZE_DEPENDENCY_COLUMNS: set[int] = set()
_SHARE_ORGANIZE_DEFAULT_ROW_HEIGHT = 30
_SHARE_ORGANIZE_TABLE_RENDER_LIMIT = 1000
_SHARE_ORGANIZE_OPTIONS_KEY = "share_organize_options"


def _share_path_key(path: str | Path) -> str:
    try:
        return str(Path(path).resolve(strict=False)).lower()
    except Exception:
        return str(path or "").strip().lower()


def _metadata_marks_shareable_card(metadata: dict[str, object] | None) -> bool:
    file_type = str((metadata or {}).get("file_type") or "").strip().lower()
    return file_type in _SHARE_ALLOWED_QUEUE_FILE_TYPES


def _share_delete_icon_path(self) -> str:
    path = icon_file_path("laji.svg", getattr(self, "icons_dir", ""))
    if path:
        return path
    fallback = resource_root() / "icons" / "laji.svg"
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


def _share_card_placeholder_pixmap(target: QSize) -> QPixmap:
    out = QPixmap(target)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, target.width(), target.height())
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        painter.setBrush(QColor("#15161d"))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
    finally:
        painter.end()
    return out


class ShareCardDeleteHitArea(QPushButton):
    hoverChanged = Signal(bool)

    def __init__(self, icon_path: str = "", parent=None):
        super().__init__(parent)
        self.icon_path = str(icon_path or "")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def enterEvent(self, event):
        self.hoverChanged.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
        else:
            self.setDown(False)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
        else:
            self.setDown(False)
            event.accept()

    def _draw_icon(self, painter: QPainter, rect: QRectF) -> None:
        icon_size = 16
        icon_rect = QRectF(
            rect.center().x() - icon_size / 2,
            rect.center().y() - icon_size / 2,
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
        painter.drawLine(int(x + 3), int(y + 5), int(x + 13), int(y + 5))
        painter.drawLine(int(x + 6), int(y + 2), int(x + 10), int(y + 2))
        painter.drawRoundedRect(QRectF(x + 4, y + 6, 8, 10), 1.5, 1.5)
        painter.drawLine(int(x + 7), int(y + 8), int(x + 7), int(y + 14))
        painter.drawLine(int(x + 10), int(y + 8), int(x + 10), int(y + 14))
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(self.rect())
            painter.setPen(QPen(QColor(255, 255, 255, 185), 1.0))
            painter.setBrush(QColor(0, 0, 0, 190))
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
            painter.setPen(QColor("#ffffff"))
            self._draw_icon(painter, rect)
        finally:
            painter.end()


class ShareCardPreviewWidget(QWidget):
    removeClicked = Signal()

    def __init__(self, path_text: str, parent=None, remove_icon_path: str = "", removable: bool = True, defer_thumbnail: bool = False):
        super().__init__(parent)
        self.path_text = str(path_text)
        self.remove_icon_path = str(remove_icon_path or "")
        self.removable = bool(removable)
        self._hovered = False
        self._thumbnail_loaded = False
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
        if defer_thumbnail:
            self.preview.setPixmap(_share_card_placeholder_pixmap(_SHARE_CARD_PREVIEW_SIZE))
        else:
            self.load_thumbnail()
        layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title_label = QLabel(Path(self.path_text).name)
        self.title_label.setObjectName("ShareCardPreviewTitle")
        self.title_label.setFixedWidth(_SHARE_CARD_PREVIEW_SIZE.width())
        self.title_label.setFixedHeight(22)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setToolTip(self.path_text)
        layout.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.remove_hit_area = None
        if self.removable:
            self.remove_hit_area = ShareCardDeleteHitArea(self.remove_icon_path, self)
            self.remove_hit_area.setObjectName("ShareCardDeleteHitArea")
            self.remove_hit_area.setCursor(Qt.CursorShape.PointingHandCursor)
            self.remove_hit_area.setToolTip(tr("share.queue.remove"))
            self.remove_hit_area.setText("")
            self.remove_hit_area.setFlat(True)
            self.remove_hit_area.clicked.connect(self.removeClicked.emit)
            self.remove_hit_area.hoverChanged.connect(self._set_hovered)
            self.remove_hit_area.hide()

    def load_thumbnail(self) -> None:
        if self._thumbnail_loaded:
            return
        self._thumbnail_loaded = True
        self.preview.setPixmap(_rounded_card_pixmap(self.path_text, _SHARE_CARD_PREVIEW_SIZE))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.remove_hit_area is None:
            return
        preview_rect = self.preview.geometry()
        button_width = _SHARE_CARD_DELETE_BUTTON_SIZE.width()
        button_height = _SHARE_CARD_DELETE_BUTTON_SIZE.height()
        self.remove_hit_area.setGeometry(
            preview_rect.x() + (preview_rect.width() - button_width) // 2,
            preview_rect.y() + preview_rect.height() - button_height - 6,
            button_width,
            button_height,
        )
        self.remove_hit_area.raise_()

    def _set_hovered(self, hovered: bool, event=None):
        self._hovered = bool(hovered)
        if self.remove_hit_area is not None:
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
            theme = getattr(self.window(), "current_theme", None)
            thumb_rect = QRectF(self.preview.geometry()).adjusted(0.5, 0.5, -0.5, -0.5)
            border_color = QColor(theme_color(theme, "panel_border_hover" if self._hovered else "queue_border"))
            painter.setPen(QPen(border_color, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(thumb_rect, theme_shape(theme, "radius_md"), theme_shape(theme, "radius_md"))
        finally:
            painter.end()


class ShareCardQueueWidget(DropListWidget):
    """Drag-and-drop queue for Koikatsu PNG character, clothes, and scene cards."""

    cardsDropped = Signal(list)
    foldersDropped = Signal(list)
    cardsRejected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent=parent, is_dir_only=False, placeholder_text=tr("share.queue.drop_placeholder"))
        self.setObjectName("TaskQueue")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setViewMode(self.ViewMode.IconMode)
        self.setResizeMode(self.ResizeMode.Fixed)
        self.setMovement(self.Movement.Static)
        self.setFlow(self.Flow.LeftToRight)
        self.setWrapping(True)
        self.setGridSize(_SHARE_CARD_ITEM_SIZE + QSize(4, 4))
        self.setUniformItemSizes(True)
        self.setSpacing(3)
        self.preview_items_removable = True
        self._layout_refresh_timer = QTimer(self)
        self._layout_refresh_timer.setSingleShot(True)
        self._layout_refresh_timer.setInterval(120)
        self._layout_refresh_timer.timeout.connect(self.refresh_deferred_layout)
        self._pending_thumbnail_widgets: list[ShareCardPreviewWidget] = []
        self._thumbnail_load_timer = QTimer(self)
        self._thumbnail_load_timer.setSingleShot(True)
        self._thumbnail_load_timer.setInterval(25)
        self._thumbnail_load_timer.timeout.connect(self._load_deferred_thumbnails)
        self.apply_theme_styles()
        self.setMinimumHeight(96)

    def apply_theme_styles(self):
        owner = self.window()
        theme = getattr(owner, "current_theme", None)
        background_getter = getattr(owner, "current_page_background", None)
        background = background_getter() if callable(background_getter) else getattr(theme, "background", None)
        qss_colors = (
            apply_background_transparency(theme.colors, background)
            if background_is_active(background) else theme
        )

        def qss_color(token: str) -> str:
            return theme_color(qss_colors, token)

        radius = theme_shape(theme, "radius_md")
        self.setStyleSheet(f"""
            QListWidget#TaskQueue {{
                background-color: {qss_color("queue_bg_deep")};
                border: 1px solid {theme_color(theme, "queue_border_deep")};
                border-radius: {radius}px;
                padding: 8px;
                outline: none;
            }}
            QListWidget#TaskQueue::item,
            QListWidget#TaskQueue::item:hover,
            QListWidget#TaskQueue::item:selected,
            QListWidget#TaskQueue::item:selected:active,
            QListWidget#TaskQueue::item:selected:!active {{
                background: transparent;
                border: none;
            }}
            QWidget#ShareCardPreviewItem {{
                background: transparent;
                border-radius: {radius}px;
            }}
            QLabel#ShareCardPreviewThumb {{
                background-color: {qss_color("tab_pane_bg")};
                color: {theme_color(theme, "accent")};
                font-weight: 800;
                border-radius: {radius}px;
            }}
            QLabel#ShareCardPreviewTitle {{
                color: {theme_color(theme, "text")};
                font-size: {theme_font(theme, "size_tiny")}px;
                font-weight: {theme_font(theme, "weight_bold")};
            }}
            QPushButton#ShareCardDeleteHitArea {{
                background: transparent;
                border: none;
            }}
        """)

    def set_compact_queue_items(self):
        self.setSpacing(3)

    def _schedule_deferred_layout(self, delay_ms: int = 120):
        timer = getattr(self, "_layout_refresh_timer", None)
        if timer is None:
            return
        timer.start(max(0, int(delay_ms)))

    def refresh_deferred_layout(self):
        if hasattr(self, "doItemsLayout"):
            self.doItemsLayout()
        elif hasattr(self, "scheduleDelayedItemsLayout"):
            self.scheduleDelayedItemsLayout()
        self.viewport().update()
        self.update()

    def _queue_deferred_thumbnail(self, card: ShareCardPreviewWidget) -> None:
        self._pending_thumbnail_widgets.append(card)
        if not self._thumbnail_load_timer.isActive():
            self._thumbnail_load_timer.start(25)

    def _live_preview_widget_ids(self) -> set[int]:
        live: set[int] = set()
        for item in self._real_items():
            widget = self.itemWidget(item)
            if widget is not None:
                live.add(id(widget))
        return live

    def _load_deferred_thumbnails(self) -> None:
        live_ids = self._live_preview_widget_ids()
        loaded = 0
        remaining: list[ShareCardPreviewWidget] = []
        for card in self._pending_thumbnail_widgets:
            if id(card) not in live_ids:
                continue
            if loaded >= 2:
                remaining.append(card)
                continue
            try:
                card.load_thumbnail()
                loaded += 1
            except RuntimeError:
                continue
        self._pending_thumbnail_widgets = remaining
        if self._pending_thumbnail_widgets:
            self._thumbnail_load_timer.start(35)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_deferred_layout()

    def _looks_like_png_file(self, file_path: str) -> bool:
        path = Path(file_path)
        return path.is_file() and path.suffix.lower() == ".png"

    def _validate_share_card(self, file_path: str) -> tuple[bool, str]:
        path = Path(file_path)
        if not path.is_file():
            return False, tr("share.queue.reject.not_file")
        if path.suffix.lower() != ".png":
            return False, tr("share.queue.reject.not_png")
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
            return False, tr("share.queue.reject.detect_failed", error=exc)

        if not getattr(info, "is_png", False):
            return False, tr("share.queue.reject.invalid_png")
        if not getattr(info, "is_card", False):
            return False, getattr(info, "note", tr("share.queue.reject.not_card")) or tr("share.queue.reject.not_card")
        card_type = str(getattr(info, "card_type", "") or "")
        if card_type not in _SHARE_ALLOWED_CARD_TYPES:
            label = str(getattr(info, "card_label", "") or card_type or tr("common.unknown"))
            return False, tr("share.queue.reject.not_shareable", type=label)
        return True, ""

    def _local_paths_from_event(self, event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile() and url.toLocalFile()]

    def add_queue_path(self, file_path, emit_changed: bool = True):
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

        card = ShareCardPreviewWidget(
            file_path,
            self,
            remove_icon_path=self.remove_icon_path,
            removable=getattr(self, "preview_items_removable", True),
            defer_thumbnail=True,
        )
        if getattr(self, "preview_items_removable", True):
            card.removeClicked.connect(lambda item=item: self.remove_queue_item(item))
        self.setItemWidget(item, card)
        self._queue_deferred_thumbnail(card)
        if len(self._real_items()) == 1:
            self.setCurrentItem(item)
        self._schedule_deferred_layout(0)
        if emit_changed:
            self.queueChanged.emit()
        return True

    def remove_queue_item(self, item):
        super().remove_queue_item(item)
        self._schedule_deferred_layout(0)

    def clear_queue(self):
        self._pending_thumbnail_widgets = []
        self._thumbnail_load_timer.stop()
        super().clear_queue()
        self._schedule_deferred_layout(0)


    def dragEnterEvent(self, event):
        paths = self._local_paths_from_event(event)
        if any(Path(path).is_dir() or self._looks_like_png_file(path) for path in paths):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        dropped = self._local_paths_from_event(event)
        if not dropped:
            event.ignore()
            return

        folder_paths = [path for path in dropped if Path(path).is_dir()]
        paths = [path for path in dropped if not Path(path).is_dir()]
        if folder_paths:
            self.foldersDropped.emit(folder_paths)

        if not paths:
            event.acceptProposedAction()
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
                rejected.append(tr("share.queue.reject.duplicate", name=Path(file_path).name))

        self.ensure_placeholder()
        if accepted:
            self.cardsDropped.emit(accepted)
            event.acceptProposedAction()
        else:
            event.ignore()
        if rejected:
            self.cardsRejected.emit("\n".join(rejected[:12]))


class _SharePackageCardDropFilter(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def _png_paths_from_event(self, event) -> list[str]:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return []
        paths: list[str] = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() == ".png":
                paths.append(str(path))
        return paths

    def eventFilter(self, source, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self._png_paths_from_event(event):
                event.acceptProposedAction()
                return True
            return False
        if event_type == QEvent.Type.Drop:
            paths = self._png_paths_from_event(event)
            if not paths:
                return False
            add_cards_to_share_queue(self.owner, paths, source_label=tr("share.queue.source.drop"))
            event.acceptProposedAction()
            return True
        return False


class ShareRecentPathComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PathComboBox")
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if self.lineEdit() is not None:
            self.lineEdit().setObjectName("PathLineEdit")
            self.lineEdit().setReadOnly(True)
            self.lineEdit().installEventFilter(self)

    def eventFilter(self, source, event) -> bool:
        if source is self.lineEdit() and self.count() > 0:
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self.showPopup()
                return True
        return super().eventFilter(source, event)

    def text(self) -> str:
        return self.currentText()

    def setText(self, text: str) -> None:
        value = str(text or "")
        index = self.findText(value)
        if index >= 0:
            self.setCurrentIndex(index)
        elif self.lineEdit() is not None:
            self.lineEdit().setText(value)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.count() > 0:
            self.showPopup()


class ShareQueueStatusLabel(QLabel):
    """Compact queue status that keeps counts visible and elides long file names."""

    _MIN_WIDTH = 560
    _MAX_WIDTH = 680

    def __init__(self, parent=None):
        super().__init__(parent)
        self._count_text = tr("share.queue.count", count=0)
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
        self._count_text = tr("share.queue.count", count=count)
        self._current_name = str(current_name or "")
        tooltip = self._count_text
        if self._current_name:
            tooltip = tr("share.queue.current", count=self._count_text, name=self._current_name)
        self.setToolTip(tooltip)
        self._refresh_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_text()

    def _refresh_text(self):
        if not self._current_name:
            self.setText(self._count_text)
            return

        full_text = tr("share.queue.current", count=self._count_text, name=self._current_name)
        available_width = max(80, self.width() or self.maximumWidth())
        metrics = self.fontMetrics()
        prefix = tr("share.queue.current_prefix", count=self._count_text)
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


class _ShareOrganizeUiBridge(QObject):
    def __init__(self, page, progress: QProgressDialog, thread: QThread, on_finished, fail_title: str):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.on_finished_callback = on_finished
        self.fail_title = str(fail_title or tr("share.operation.failed_title"))
        self._done = False

    def _finish_thread(self) -> None:
        if self._done:
            return
        self._done = True
        try:
            if self.thread is not None and self.thread.isRunning():
                self.thread.quit()
        except RuntimeError:
            pass

    @Slot()
    def on_cancel_requested(self) -> None:
        try:
            self.progress.setCancelButtonText(tr("share.progress.cancelling"))
            self.progress.setLabelText(tr("share.progress.cancelling_wait"))
        except RuntimeError:
            pass

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str) -> None:
        try:
            total = int(total or 0)
            current = int(current or 0)
            if total > 0:
                total = max(total, 1)
                current = min(max(current, 0), total)
                self.progress.setRange(0, total)
                self.progress.setValue(current)
            else:
                self.progress.setRange(0, 1)
                self.progress.setValue(0)
            self.progress.setLabelText(str(message or tr("share.progress.processing")))
        except RuntimeError:
            pass

    @Slot(object)
    def on_finished(self, result) -> None:
        try:
            self.progress.close()
            self.on_finished_callback(result)
        finally:
            self._finish_thread()

    @Slot(str)
    def on_failed(self, error: str) -> None:
        try:
            self.progress.close()
            _set_share_organize_busy(self.page, False)
            _log_share_message(self.page, tr("share.operation.failed", title=self.fail_title, error=error or tr("share.error.unknown")))
            QMessageBox.warning(self.page, self.fail_title, str(error or tr("share.error.unknown")))
        finally:
            self._finish_thread()


def setup_koi_share_page(window):
    self = window
    root_layout = QVBoxLayout(self.tab_koi_share)
    root_layout.setContentsMargins(0, 0, 0, 0)
    root_layout.setSpacing(8)

    self.koi_share_tabs = QTabWidget()
    self.koi_share_tabs.setObjectName("KoiShareTabs")
    make_tool_tabs_transparent(self.koi_share_tabs)
    package_tab = QWidget()
    import_tab = QWidget()
    organize_tab = QWidget()
    reconcile_tab = QWidget()
    for tab in (package_tab, import_tab, organize_tab, reconcile_tab):
        tab.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    self.koi_share_tabs.addTab(package_tab, tr("share.tab.package"))
    self.koi_share_tabs.addTab(import_tab, tr("share.tab.import"))
    self.koi_share_tabs.addTab(organize_tab, tr("share.tab.organize"))
    self.koi_share_tabs.addTab(reconcile_tab, tr("share.tab.reconcile"))
    root_layout.addWidget(self.koi_share_tabs, 1)

    layout = QVBoxLayout(package_tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card(tr("share.package.settings"), "KoiSharePanel")
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
    hint = QLabel(tr("share.package.hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    row_opts = QHBoxLayout()
    self.koi_share_include_installed = QCheckBox(tr("share.package.include_installed"))
    self.koi_share_include_installed.setChecked(True)
    self.koi_share_include_installed.setToolTip(tr("share.package.include_installed_tip"))
    self.koi_share_include_repo = QCheckBox(tr("share.package.include_repo"))
    self.koi_share_include_repo.setChecked(True)
    self.koi_share_include_repo.setToolTip(tr("share.package.include_repo_tip"))
    row_opts.addWidget(self.koi_share_include_installed)
    row_opts.addWidget(self.koi_share_include_repo)
    row_opts.addStretch(1)
    group_layout.addLayout(row_opts)

    row_g_pack = QHBoxLayout()
    self.koi_share_exclude_g_pack = QCheckBox(tr("share.gpack.exclude"))
    self.koi_share_exclude_g_pack.setChecked(True)
    self.koi_share_exclude_g_pack.setToolTip(tr("share.gpack.exclude_tip"))
    self.koi_share_g_pack_json_line = QLineEdit()
    self.koi_share_g_pack_json_line.setObjectName("PathLineEdit")
    self.koi_share_g_pack_json_line.setReadOnly(True)
    self.koi_share_g_pack_json_line.setToolTip(tr("share.gpack.current_tip"))
    self.koi_share_g_pack_json_line.setPlaceholderText(tr("share.gpack.not_selected"))
    self.koi_share_g_pack_json_line.setText(_g_pack_baseline_display_text(_g_pack_baseline_json_path(self)))
    btn_choose_g_pack = QPushButton(tr("share.gpack.choose"))
    btn_choose_g_pack.setToolTip(tr("share.gpack.choose_tip"))
    btn_choose_g_pack.clicked.connect(lambda: choose_g_pack_baseline_json(self))
    row_g_pack.addWidget(self.koi_share_exclude_g_pack)
    row_g_pack.addWidget(self.koi_share_g_pack_json_line, 1)
    row_g_pack.addWidget(btn_choose_g_pack)
    group_layout.addLayout(row_g_pack)

    row_reconcile = QHBoxLayout()
    row_reconcile.addWidget(QLabel(tr("share.package.reconcile_exclusion")))
    self.koi_share_reconcile_owner_combo = QComboBox()
    self.koi_share_reconcile_owner_combo.setObjectName("ValueComboBox")
    self.koi_share_reconcile_owner_combo.setToolTip(tr("share.package.reconcile_exclusion_tip"))
    row_reconcile.addWidget(self.koi_share_reconcile_owner_combo, 1)
    group_layout.addLayout(row_reconcile)

    row_structure = QHBoxLayout()
    self.koi_share_layout_grouped = QCheckBox(tr("share.layout.grouped"))
    self.koi_share_layout_grouped.setChecked(True)
    self.koi_share_layout_grouped.setToolTip(tr("share.layout.grouped_tip"))
    self.koi_share_layout_centralized = QCheckBox(tr("share.layout.centralized"))
    self.koi_share_layout_centralized.setToolTip(tr("share.layout.centralized_tip"))
    self.koi_share_layout_group = QButtonGroup(self)
    self.koi_share_layout_group.setExclusive(True)
    self.koi_share_layout_group.addButton(self.koi_share_layout_grouped)
    self.koi_share_layout_group.addButton(self.koi_share_layout_centralized)
    self.koi_share_folder_only = QCheckBox(tr("share.layout.folder_only"))
    self.koi_share_folder_only.setToolTip(tr("share.layout.folder_only_tip"))
    self.koi_share_folder_only.hide()
    for button in (self.koi_share_layout_grouped, self.koi_share_layout_centralized):
        row_structure.addWidget(button)
    row_structure.addStretch(1)
    group_layout.addLayout(row_structure)

    row_actions = QHBoxLayout()
    btn_package = QPushButton(tr("share.package.generate"))
    self.koi_share_package_button = btn_package
    btn_package.setObjectName("PrimaryActionButton")
    btn_package.clicked.connect(lambda: create_share_package_ui(self))
    self.koi_share_folder_only.toggled.connect(lambda *_: update_share_package_button_text(self))
    btn_open = QPushButton(tr("share.open_output"))
    btn_open.clicked.connect(lambda: open_share_output_dir(self))
    for button in (btn_package, btn_open):
        button.setFixedHeight(30)
        row_actions.addWidget(button)
    row_actions.addStretch(1)
    group_layout.addLayout(row_actions)
    layout.addWidget(group)
    update_share_package_button_text(self)
    self.refresh_share_package_reconcile_owner_combo = lambda: refresh_share_package_reconcile_owner_combo(self)
    refresh_share_package_reconcile_owner_combo(self)

    group_queue, queue_layout = self.create_card("", "KoiShareQueuePanel")
    queue_layout.setContentsMargins(18, 14, 18, 16)
    queue_layout.setSpacing(8)
    group_queue.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    queue_header = QHBoxLayout()
    queue_title = QLabel(tr("share.queue.title"))
    queue_title.setObjectName("CardTitle")
    queue_header.addWidget(queue_title)
    queue_header.addStretch(1)
    self.koi_share_queue_status = ShareQueueStatusLabel()
    queue_header.addWidget(self.koi_share_queue_status)
    btn_clear_queue = QPushButton(tr("share.queue.clear"))
    btn_clear_queue.setFixedHeight(24)
    btn_clear_queue.clicked.connect(lambda: clear_share_queue(self))
    queue_header.addWidget(btn_clear_queue)
    queue_layout.addLayout(queue_header)
    queue_hint = QLabel(tr("share.queue.hint"))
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
    self.koi_share_queue.foldersDropped.connect(lambda folders: add_card_folders_to_share_queue(self, folders))
    self.koi_share_queue.cardsRejected.connect(lambda message: on_share_queue_cards_rejected(self, message))
    queue_layout.addWidget(self.koi_share_queue)
    layout.addWidget(group_queue, 1)

    package_drop_filter = _SharePackageCardDropFilter(self)
    self.koi_share_package_card_drop_filter = package_drop_filter
    package_drop_widgets = [package_tab, *package_tab.findChildren(QWidget)]
    for widget in package_drop_widgets:
        widget.setAcceptDrops(True)
        widget.installEventFilter(package_drop_filter)

    self.koi_share_last_output = ""
    self.koi_share_queue_card_metadata = {}
    update_share_queue_status(self)
    self.refresh_share_organize_recent_path_combos = lambda: refresh_share_organize_recent_path_combos(self)
    self.apply_share_organize_options_from_config = lambda: apply_share_organize_options_from_config(self)
    self.persist_share_organize_options_to_koi_paths = lambda: persist_share_organize_options_to_koi_paths(self)
    self.refresh_theme_local_styles = lambda: refresh_share_theme_local_styles(self)
    setup_share_import_tab(
        self,
        import_tab,
        choose_share_import_package_file,
        choose_share_import_package_folder,
        choose_share_import_target_folder,
        _set_share_import_package,
        create_share_import_preview_widget,
        preview_share_import_package,
        import_or_restore_share_package,
        open_share_output_dir,
    )
    setup_share_organize_tab(self, organize_tab)
    setup_share_reconcile_tab(self, reconcile_tab, share_queue_paths)


def refresh_share_theme_local_styles(self) -> None:
    for queue in self.findChildren(ShareCardQueueWidget):
        queue.apply_theme_styles()


def _share_organize_mode(self) -> str:
    return str(getattr(self, "koi_share_organize_mode", "queue") or "queue")


def _selected_share_cleanup_source(self) -> str:
    return _normalize_share_recent_folder(
        _line_path_text(
            getattr(self, "koi_share_cleanup_source_line", None),
            getattr(self, "koi_share_cleanup_source_folder", ""),
        )
    )


def _selected_share_cleanup_output(self) -> str:
    return _normalize_share_recent_folder(
        _line_path_text(
            getattr(self, "koi_share_cleanup_output_line", None),
            getattr(self, "koi_share_cleanup_output_folder", ""),
        )
    )


def _cleanup_options_from_ui(self) -> CleanupOptions:
    source = _selected_share_cleanup_source(self)
    return CleanupOptions(
        source_root=source,
        output_parent=_selected_share_cleanup_output(self),
        recursive=True,
        normalize_mods=_checkbox_checked(self, "koi_share_cleanup_normalize_mods_check", False),
        split_scene_timeline=_checkbox_checked(self, "koi_share_cleanup_split_scene_check", True),
        skip_unrelated_archives=_checkbox_checked(self, "koi_share_cleanup_skip_archives_check", True),
        skip_unrelated_resources=_checkbox_checked(self, "koi_share_cleanup_skip_resources_check", False),
        author_grouping=self.koi_share_cleanup_author_group_combo.currentData(),
        author_rules=self.koi_share_cleanup_author_rules,
        split_generations=_checkbox_checked(self, "koi_share_cleanup_split_generations_check", True),
        remove_invalid_layers=_checkbox_checked(self, "koi_share_cleanup_remove_invalid_check", True),
        flatten_generations=_checkbox_checked(self, "koi_share_cleanup_flatten_check", False),
        clean_garbage=_checkbox_checked(self, "koi_share_cleanup_clean_garbage_check", False),
        strict_duplicate_check=_checkbox_checked(self, "koi_share_cleanup_strict_check", True),
        move_source_files=_checkbox_checked(self, "koi_share_cleanup_move_sources_check", False),
    ).normalized()


def _share_author_grouping_changed(self) -> None:
    self.koi_share_cleanup_author_rules_button.setVisible(
        self.koi_share_cleanup_author_group_combo.currentData() == "rules"
    )
    if bool(getattr(self, "_share_organize_options_loading", False)):
        return
    # A changed rule must not execute an old preview with stale destinations.
    self.koi_share_cleanup_plan = None
    self.koi_share_cleanup_entries = []
    if hasattr(self, "koi_share_cleanup_status_label"):
        self.koi_share_cleanup_status_label.setText(tr("share.cleanup.status.not_scanned"))
        refresh_share_organize_table(self)
    _remember_share_organize_options(self)
    _refresh_share_organize_action_buttons(self)


def edit_share_author_rules(self) -> None:
    dialog = AuthorRulesDialog(self.koi_share_cleanup_author_rules, self)
    if dialog.exec() == dialog.DialogCode.Accepted:
        self.koi_share_cleanup_author_rules = dialog.editor.toPlainText()
        _share_author_grouping_changed(self)


def _cleanup_entry_dict(entry) -> dict[str, object]:
    return entry.to_dict() if hasattr(entry, "to_dict") else dict(entry or {})


def refresh_share_cleanup_table(self, table: QTableWidget) -> int:
    entries = [_cleanup_entry_dict(item) for item in list(getattr(self, "koi_share_cleanup_entries", []) or [])]
    visible = entries[:_SHARE_ORGANIZE_TABLE_RENDER_LIMIT]
    columns = [
        tr("share.cleanup.column.file"), tr("share.cleanup.column.type"),
        tr("share.cleanup.column.game"), tr("share.cleanup.column.generation"),
        tr("share.cleanup.column.owner"), tr("share.cleanup.column.reason"),
        tr("share.cleanup.column.target"), tr("share.cleanup.column.size"),
        tr("share.cleanup.column.status"), tr("share.cleanup.column.error"),
    ]
    _set_share_organize_table_headers(table, columns)
    table.setRowCount(len(visible))
    for row, data in enumerate(visible):
        source = str(data.get("source") or "")
        values = [
            Path(source).name, data.get("category") or data.get("kind") or "",
            data.get("game") or tr("share.cleanup.shared"),
            tr("share.cleanup.shared") if data.get("generation") == "shared" else data.get("generation") or "unknown",
            data.get("author") or data.get("name") or "",
            data.get("reason") or "", data.get("target") or "", f"{int(data.get('size_bytes') or 0):,}",
            data.get("status") or "pending", data.get("error") or "",
        ]
        for column, value in enumerate(values):
            _set_share_organize_cell(table, row, column, value, path=source)
        table.setRowHeight(row, _SHARE_ORGANIZE_DEFAULT_ROW_HEIGHT)
    return len(entries)


def _set_share_organize_table_headers(table: QTableWidget, columns: list[str]) -> None:
    if table.columnCount() != len(columns):
        table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)


def _apply_share_organize_table_widths(table: QTableWidget, mode: str) -> None:
    if mode == "cleanup":
        widths = [180, 90, 80, 90, 140, 180, 360, 100, 110, 260]
    else:
        widths = [250, 96, 190, 140, 90, 130, 440]
    for column, width in enumerate(widths):
        if column < table.columnCount():
            table.setColumnWidth(column, width)


def _set_share_organize_cell(table: QTableWidget, row: int, column: int, value: object, *, path: str = "") -> None:
    item = QTableWidgetItem(str(value))
    item.setToolTip(str(path or value))
    if column == _SHARE_ORGANIZE_FILE_COLUMN and path:
        item.setData(Qt.ItemDataRole.UserRole, str(path))
    if column in _SHARE_ORGANIZE_DEPENDENCY_COLUMNS:
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    table.setItem(row, column, item)


def _filter_share_organize_visible_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [row for row in rows if _share_organize_path_is_visible(str(row.get("path") or row.get("file_name") or ""))]


def refresh_share_queue_organize_table(self, table: QTableWidget) -> int:
    folder_rows = _filter_share_organize_visible_rows(list(getattr(self, "koi_share_organize_folder_rows", []) or []))
    self.koi_share_organize_folder_rows = folder_rows
    visible_rows = folder_rows[:_SHARE_ORGANIZE_TABLE_RENDER_LIMIT]
    _set_share_organize_table_headers(table, _share_organize_columns())
    table.setRowCount(len(visible_rows))
    for row, data in enumerate(visible_rows):
        path = str(data.get("path") or "")
        values = [
            data.get("file_name", ""),
            data.get("type_label", ""),
            data.get("name", ""),
            data.get("action_label", ""),
            data.get("size_label", ""),
            data.get("status", ""),
            path,
        ]
        for column, value in enumerate(values):
            _set_share_organize_cell(table, row, column, value, path=path)
        table.setRowHeight(row, _SHARE_ORGANIZE_DEFAULT_ROW_HEIGHT)
    return len(folder_rows)


def refresh_share_organize_table(self) -> None:
    table = getattr(self, "koi_share_organize_table", None)
    if table is None:
        return
    table.setSortingEnabled(False)
    table.setUpdatesEnabled(False)
    table.blockSignals(True)
    try:
        if _share_organize_mode(self) == "cleanup":
            count = refresh_share_cleanup_table(self, table)
            _apply_share_organize_table_widths(table, "cleanup")
        else:
            count = refresh_share_queue_organize_table(self, table)
            _apply_share_organize_table_widths(table, "queue")
        count_label = getattr(self, "koi_share_organize_table_count", None)
        if count_label is not None:
            if count > _SHARE_ORGANIZE_TABLE_RENDER_LIMIT:
                count_label.setText(tr("share.organize.count_limited", count=count, limit=_SHARE_ORGANIZE_TABLE_RENDER_LIMIT))
            else:
                count_label.setText(tr("share.organize.count", count=count))
    finally:
        table.blockSignals(False)
        table.setUpdatesEnabled(True)
        table.setSortingEnabled(True)


def _select_share_queue_from_organize_table(self) -> None:
    if _share_organize_mode(self) != "queue":
        return
    table = getattr(self, "koi_share_organize_table", None)
    if table is None or table.currentRow() < 0:
        return
    item = table.item(table.currentRow(), _SHARE_ORGANIZE_FILE_COLUMN)
    path = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
    if path:
        _select_share_queue_path(self, path)


def _set_line_path(line: QLineEdit | QComboBox | None, path: str) -> None:
    if line is not None:
        if hasattr(line, "setText"):
            line.setText(str(path or ""))
        elif isinstance(line, QComboBox):
            line.setCurrentText(str(path or ""))


def _line_path_text(line: QLineEdit | QComboBox | None, fallback: str = "") -> str:
    if line is None:
        return str(fallback or "").strip()
    if hasattr(line, "text"):
        return str(line.text() or "").strip()
    if isinstance(line, QComboBox):
        return str(line.currentText() or "").strip()
    return str(fallback or "").strip()


def _share_output_separation_block_reason(source_dir: str | Path, output_dir: str | Path) -> str:
    source = str(source_dir or "").strip()
    output = str(output_dir or "").strip()
    if not source or not output:
        return ""
    if _is_path_inside(output, source):
        return tr("share.organize.error.output_inside_source")
    if _is_path_inside(source, output):
        return tr("share.organize.error.source_inside_output")
    return ""


def _selected_share_organize_source_folder(self) -> str:
    return _line_path_text(
        getattr(self, "koi_share_organize_source_line", None),
        str(getattr(self, "koi_share_organize_source_folder", "") or ""),
    )


def _selected_share_organize_output_folder(self) -> str:
    return _line_path_text(
        getattr(self, "koi_share_organize_output_line", None),
        str(getattr(self, "koi_share_organize_output_folder", "") or ""),
    )


def _share_folder_exists(path: str | Path) -> bool:
    return bool(str(path or "").strip()) and Path(str(path)).is_dir()


def _share_queue_has_actionable_scan_rows(self) -> bool:
    rows = list(getattr(self, "koi_share_organize_folder_rows", []) or [])
    return any(str(row.get("target_kind") or "") == "card" for row in rows)


def _refresh_share_queue_action_buttons(self) -> None:
    busy = bool(getattr(self, "koi_share_organize_busy", False))
    source_ready = _share_folder_exists(_selected_share_organize_source_folder(self))
    scan_button = getattr(self, "koi_share_organize_scan_button", None)
    execute_button = getattr(self, "koi_share_organize_button", None)
    if scan_button is not None:
        scan_button.setEnabled((not busy) and source_ready)
    if execute_button is not None:
        execute_button.setEnabled((not busy) and source_ready and _share_queue_has_actionable_scan_rows(self))


def _refresh_share_organize_action_buttons(self) -> None:
    _refresh_share_queue_action_buttons(self)
    busy = bool(getattr(self, "koi_share_organize_busy", False))
    source_ready = _share_folder_exists(_selected_share_cleanup_source(self))
    entries = list(getattr(self, "koi_share_cleanup_entries", []) or [])
    scan_button = getattr(self, "koi_share_cleanup_scan_button", None)
    execute_button = getattr(self, "koi_share_cleanup_execute_button", None)
    if scan_button is not None:
        scan_button.setEnabled((not busy) and source_ready)
    if execute_button is not None:
        execute_button.setEnabled((not busy) and bool(entries))


def _set_share_organize_busy(self, busy: bool) -> None:
    self.koi_share_organize_busy = bool(busy)
    for attr_name in (
        "koi_share_organize_mode_combo",
        "koi_share_organize_source_line",
        "koi_share_organize_output_line",
        "koi_share_organize_choose_source_button",
        "koi_share_organize_choose_output_button",
        "koi_share_organize_open_source_button",
        "koi_share_organize_open_output_button",
        "koi_share_organize_source_recursive_check",
        "koi_share_organize_move_sources_check",
        "koi_share_organize_skip_scene_check",
        "koi_share_organize_strict_duplicate_check",
        "koi_share_organize_fill_mods",
        "koi_share_organize_layout_grouped",
        "koi_share_organize_layout_centralized",
        "koi_share_package_button",
        "koi_share_cleanup_source_line",
        "koi_share_cleanup_output_line",
        "koi_share_cleanup_choose_source_button",
        "koi_share_cleanup_choose_output_button",
        "koi_share_cleanup_open_source_button",
        "koi_share_cleanup_open_output_button",
        "koi_share_cleanup_scan_button",
        "koi_share_cleanup_execute_button",
        "koi_share_cleanup_restore_button",
        "koi_share_cleanup_move_sources_check",
        "koi_share_cleanup_author_group_combo",
        "koi_share_cleanup_author_rules_button",
    ):
        widget = getattr(self, attr_name, None)
        if widget is not None and hasattr(widget, "setEnabled"):
            widget.setEnabled(not bool(busy))
    _refresh_share_organize_action_buttons(self)


def _share_organize_progress_dialog(self, title: str, label: str, maximum: int = 0) -> QProgressDialog:
    progress = QProgressDialog(label, tr("common.cancel"), 0, max(int(maximum or 0), 0), self)
    progress.setWindowTitle(title)
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    return progress


def _start_share_organize_worker(self, worker: QObject, progress: QProgressDialog, on_finished, fail_title: str) -> None:
    if bool(getattr(self, "koi_share_organize_busy", False)):
        progress.close()
        QMessageBox.information(self, tr("share.organize.busy_title"), tr("share.organize.busy"))
        return
    thread = QThread(self)
    worker.moveToThread(thread)
    bridge = _ShareOrganizeUiBridge(self, progress, thread, on_finished, fail_title)
    # The worker's long-running ``run`` method occupies its QThread event
    # loop, so a queued cancel slot would not run until after the scan ended.
    # ``cancel`` only flips a boolean and is safe to invoke directly.
    progress.canceled.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    progress.canceled.connect(bridge.on_cancel_requested)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.on_failed, Qt.ConnectionType.QueuedConnection)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.deleteLater)
    thread.finished.connect(thread.deleteLater)
    self.koi_share_organize_thread = thread
    self.koi_share_organize_worker = worker
    self.koi_share_organize_bridge = bridge
    _set_share_organize_busy(self, True)

    def clear_refs() -> None:
        if getattr(self, "koi_share_organize_thread", None) is thread:
            self.koi_share_organize_thread = None
        self.koi_share_organize_worker = None
        self.koi_share_organize_bridge = None

    thread.finished.connect(clear_refs)
    thread.start()


def _normalize_share_recent_folder(folder: str | Path) -> str:
    text = str(folder or "").strip().strip('"')
    if not text:
        return ""
    try:
        return str(Path(text).resolve(strict=False))
    except Exception:
        return text


def _share_recent_path_bucket(self) -> dict:
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    bucket = self.koi_paths.get("share_organize_recent_paths")
    if not isinstance(bucket, dict):
        bucket = {}
        self.koi_paths["share_organize_recent_paths"] = bucket
    return bucket


def _share_recent_paths(self, key: str) -> list[str]:
    bucket = _share_recent_path_bucket(self)
    values = bucket.get(key, [])
    out: list[str] = []
    seen: set[str] = set()
    for raw in list(values or []):
        folder = _normalize_share_recent_folder(raw)
        marker = _share_path_key(folder)
        if not folder or marker in seen or not Path(folder).is_dir():
            continue
        out.append(folder)
        seen.add(marker)
        if len(out) >= 10:
            break
    return out


def _refresh_share_recent_path_combo(self, attr_name: str, key: str, current_text: str = "") -> None:
    combo = getattr(self, attr_name, None)
    if not isinstance(combo, QComboBox):
        return
    current = str(current_text or combo.currentText() or "").strip()
    paths = _share_recent_paths(self, key)
    combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItems(paths)
        if current:
            index = combo.findText(current)
            if index >= 0:
                combo.setCurrentIndex(index)
            elif combo.lineEdit() is not None:
                combo.lineEdit().setText(current)
        elif combo.lineEdit() is not None:
            combo.lineEdit().clear()
    finally:
        combo.blockSignals(False)


def _remember_share_recent_path(self, key: str, folder: str | Path, attr_name: str = "") -> None:
    folder = _normalize_share_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        return
    bucket = _share_recent_path_bucket(self)
    recent = _share_recent_paths(self, key)
    marker = _share_path_key(folder)
    recent = [value for value in recent if _share_path_key(value) != marker]
    recent.insert(0, folder)
    bucket[key] = recent[:10]
    if hasattr(self, "save_config"):
        self.save_config()
    if attr_name:
        _refresh_share_recent_path_combo(self, attr_name, key, folder)


def _apply_share_organize_source_folder(self, folder: str | Path, *, remember: bool = True) -> None:
    if bool(getattr(self, "koi_share_organize_busy", False)):
        QMessageBox.information(self, tr("share.organize.busy_title"), tr("share.organize.busy"))
        return
    folder = _normalize_share_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        return
    output = _selected_share_organize_output_folder(self)
    reason = _share_output_separation_block_reason(folder, output)
    if reason:
        QMessageBox.warning(self, tr("share.organize.source_unavailable_title"), reason)
        return
    self.koi_share_organize_source_folder = folder
    _set_line_path(getattr(self, "koi_share_organize_source_line", None), folder)
    if remember:
        _remember_share_recent_path(self, "queue_source", folder, "koi_share_organize_source_line")
    self.koi_share_organize_folder_rows = []
    refresh_share_organize_table(self)
    _refresh_share_organize_action_buttons(self)


def scan_share_organize_folder_ui(self) -> None:
    if bool(getattr(self, "koi_share_organize_busy", False)):
        QMessageBox.information(self, tr("share.organize.busy_title"), tr("share.organize.busy"))
        return
    source = _selected_share_organize_source_folder(self)
    if not source:
        QMessageBox.information(self, tr("share.organize.choose_card_folder_title"), tr("share.organize.choose_card_folder_scan"))
        return
    root = Path(source)
    if not root.is_dir():
        QMessageBox.warning(self, tr("share.organize.source_unavailable"), tr("share.organize.invalid_card_folder"))
        return
    output = _selected_share_organize_output_folder(self)
    reason = _share_output_separation_block_reason(root, output)
    if reason:
        QMessageBox.warning(self, tr("share.organize.source_unavailable_title"), reason)
        return
    self.koi_share_organize_source_folder = str(root)
    recursive = _checkbox_checked(self, "koi_share_organize_source_recursive_check", True)
    output_root = _selected_share_organize_output_folder(self)
    worker = ShareOrganizeScanWorker(
        root=root,
        recursive=recursive,
        output_root=output_root,
        layout_mode=_queue_organize_layout_mode(self),
        title=tr("share.organize.scan_card_folder"),
        mode="queue",
        classify_file=_classify_organize_file,
        safe_group_name=_organize_safe_group_name,
        size_label=_organize_size_label,
        size_bytes=_organize_size_bytes,
    )

    def finish_scan(result) -> None:
        _set_share_organize_busy(self, False)
        rows = list((result or {}).get("rows") or [])
        self.koi_share_organize_folder_rows = rows
        card_count = sum(1 for row in rows if str(row.get("target_kind") or "") == "card")
        if not rows:
            if bool((result or {}).get("cancelled")):
                QMessageBox.information(
                    self,
                    tr("share.organize.scan_cancelled"),
                    tr("share.organize.scan_cancelled_empty", scanned=(result or {}).get("scanned", 0)),
                )
            else:
                QMessageBox.information(self, tr("share.organize.none_found_title"), tr("share.organize.none_found"))
            refresh_share_organize_table(self)
            _refresh_share_organize_action_buttons(self)
            return
        refresh_share_organize_table(self)
        _refresh_share_organize_action_buttons(self)
        if bool((result or {}).get("cancelled")):
            QMessageBox.information(
                self,
                tr("share.organize.scan_cancelled"),
                tr("share.organize.scan_summary", scanned=(result or {}).get("scanned", 0), items=len(rows), cards=card_count),
            )
        else:
            QMessageBox.information(
                self,
                tr("share.organize.scan_completed"),
                tr("share.organize.scan_completed_summary", items=len(rows), cards=card_count),
            )
        _log_share_message(
            self,
            tr("share.organize.log.scan_completed", root=root, scanned=(result or {}).get("scanned", 0), items=len(rows), cards=card_count),
        )

    progress = _share_organize_progress_dialog(self, tr("share.organize.scan_card_folder"), tr("share.organize.scanning_card_folder"))
    _start_share_organize_worker(self, worker, progress, finish_scan, tr("share.organize.scan_failed"))


def choose_share_organize_source_folder(self) -> None:
    current = str(getattr(self, "koi_share_organize_source_folder", "") or "")
    folder = QFileDialog.getExistingDirectory(self, tr("share.organize.choose_card_folder"), current)
    if not folder:
        return
    _apply_share_organize_source_folder(self, folder, remember=True)


def _apply_share_organize_output_folder(self, folder: str | Path, *, remember: bool = True) -> None:
    folder = _normalize_share_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        return
    source = _selected_share_organize_source_folder(self)
    reason = _share_output_separation_block_reason(source, folder)
    if reason:
        QMessageBox.warning(self, tr("share.organize.output_unavailable_title"), reason)
        return
    self.koi_share_organize_output_folder = folder
    _set_line_path(getattr(self, "koi_share_organize_output_line", None), folder)
    if remember:
        _remember_share_recent_path(self, "queue_output", folder, "koi_share_organize_output_line")
    _refresh_queue_target_labels(self)
    _refresh_share_organize_action_buttons(self)


def choose_share_organize_output_folder(self) -> None:
    current = str(getattr(self, "koi_share_organize_output_folder", "") or "")
    folder = QFileDialog.getExistingDirectory(self, tr("share.organize.choose_output_folder"), current)
    if not folder:
        return
    _apply_share_organize_output_folder(self, folder, remember=True)


def open_share_organize_folder_path(self, folder: str | Path, label: str = "") -> None:
    folder = _normalize_share_recent_folder(folder)
    if not folder or not Path(folder).is_dir():
        QMessageBox.warning(self, tr("share.organize.folder_unavailable"), tr("share.organize.choose_valid_folder", label=label or tr("share.organize.folder")))
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def _share_cleanup_output_folder_for_open(self) -> str:
    """Resolve the real cleanup output when the optional path field is blank."""
    plan = getattr(self, "koi_share_cleanup_plan", None)
    result = getattr(self, "koi_share_cleanup_result", None)
    # Once execution completes, open the timestamped task folder rather than
    # the optional parent selected in the output field.
    if result is not None and (plan is None or getattr(result, "plan", None) is plan):
        result_output_text = str(getattr(result, "output_root", "") or "").strip()
        result_output = Path(result_output_text) if result_output_text else None
        if result_output is not None and result_output.is_dir():
            return str(result_output)
    if isinstance(plan, CleanupPlan):
        planned_output_text = str(plan.options.output_root or "").strip()
        planned_output = Path(planned_output_text) if planned_output_text else None
        if planned_output is not None and planned_output.is_dir():
            return str(planned_output)
    explicit_output = _selected_share_cleanup_output(self)
    if explicit_output and Path(explicit_output).is_dir():
        return explicit_output
    if isinstance(plan, CleanupPlan) and planned_output is not None:
        output_parent = Path(str(plan.options.output_parent or planned_output.parent))
        if output_parent.is_dir():
            return str(output_parent)
    last_output_text = str(getattr(self, "koi_share_cleanup_last_output", "") or "").strip()
    last_output = Path(last_output_text) if last_output_text else None
    return str(last_output) if last_output is not None and last_output.is_dir() else ""


def _activate_share_recent_path(self, key: str, folder: str) -> None:
    folder = _normalize_share_recent_folder(folder)
    if not folder:
        return
    if key == "queue_source":
        _apply_share_organize_source_folder(self, folder, remember=True)
    elif key == "queue_output":
        _apply_share_organize_output_folder(self, folder, remember=True)


def refresh_share_organize_recent_path_combos(self) -> None:
    _refresh_share_recent_path_combo(self, "koi_share_organize_source_line", "queue_source")
    _refresh_share_recent_path_combo(self, "koi_share_organize_output_line", "queue_output")


def _set_share_organize_mode(self, mode: str) -> None:
    normalized_mode = str(mode or "").strip().lower()
    mode = normalized_mode if normalized_mode in {"queue", "cleanup"} else "queue"
    self.koi_share_organize_mode = mode
    combo = getattr(self, "koi_share_organize_mode_combo", None)
    if combo is not None:
        index = combo.findData(mode)
        if index >= 0 and combo.currentIndex() != index:
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
    queue_panel = getattr(self, "koi_share_organize_queue_panel", None)
    cleanup_panel = getattr(self, "koi_share_cleanup_panel", None)
    if queue_panel is not None:
        queue_panel.setVisible(mode == "queue")
    if cleanup_panel is not None:
        cleanup_panel.setVisible(mode == "cleanup")
    refresh_share_organize_table(self)
    _refresh_share_organize_action_buttons(self)


def _queue_organize_layout_mode(self) -> str:
    button = getattr(self, "koi_share_organize_layout_centralized", None)
    return "centralized" if button is not None and button.isChecked() else "grouped"


def _share_organize_options_bucket(self) -> dict:
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    bucket = self.koi_paths.get(_SHARE_ORGANIZE_OPTIONS_KEY)
    if not isinstance(bucket, dict):
        bucket = {}
        self.koi_paths[_SHARE_ORGANIZE_OPTIONS_KEY] = bucket
    return bucket


def _share_organize_current_options(self) -> dict[str, object]:
    return {
        "mode": _share_organize_mode(self),
        "queue": {
            "recursive": _checkbox_checked(self, "koi_share_organize_source_recursive_check", True),
            "move_sources": _checkbox_checked(self, "koi_share_organize_move_sources_check", False),
            "skip_scene_cards": _checkbox_checked(self, "koi_share_organize_skip_scene_check", False),
            "strict_duplicate_check": _checkbox_checked(self, "koi_share_organize_strict_duplicate_check", False),
            "fill_mods": _checkbox_checked(self, "koi_share_organize_fill_mods", True),
            "exclude_g_pack": _checkbox_checked(self, "koi_share_organize_exclude_g_pack", True),
            "layout": _queue_organize_layout_mode(self),
        },
        "cleanup": {
            "source": _selected_share_cleanup_source(self),
            "normalize_mods": _checkbox_checked(self, "koi_share_cleanup_normalize_mods_check", False),
            "split_scene_timeline": _checkbox_checked(self, "koi_share_cleanup_split_scene_check", True),
            "skip_unrelated_archives": _checkbox_checked(self, "koi_share_cleanup_skip_archives_check", True),
            "skip_unrelated_resources": _checkbox_checked(self, "koi_share_cleanup_skip_resources_check", False),
            "author_grouping": self.koi_share_cleanup_author_group_combo.currentData(),
            "author_rules": self.koi_share_cleanup_author_rules,
            "split_generations": _checkbox_checked(self, "koi_share_cleanup_split_generations_check", True),
            "remove_invalid_layers": _checkbox_checked(self, "koi_share_cleanup_remove_invalid_check", True),
            "flatten_generations": _checkbox_checked(self, "koi_share_cleanup_flatten_check", False),
            "clean_garbage": _checkbox_checked(self, "koi_share_cleanup_clean_garbage_check", False),
            "strict_duplicate_check": _checkbox_checked(self, "koi_share_cleanup_strict_check", True),
            "move_source_files": _checkbox_checked(self, "koi_share_cleanup_move_sources_check", False),
        },
    }


def persist_share_organize_options_to_koi_paths(self) -> None:
    bucket = _share_organize_options_bucket(self)
    bucket.pop("mixed", None)
    bucket.update(_share_organize_current_options(self))
    recent = _share_recent_path_bucket(self)
    recent.pop("mixed_source", None)
    recent.pop("mixed_output", None)


def _remember_share_organize_options(self) -> None:
    if bool(getattr(self, "_share_organize_options_loading", False)):
        return
    persist_share_organize_options_to_koi_paths(self)
    if hasattr(self, "save_config"):
        self.save_config()


def _set_checkbox_from_config(self, attr_name: str, options: dict, key: str) -> None:
    if key not in options:
        return
    widget = getattr(self, attr_name, None)
    if widget is not None and hasattr(widget, "setChecked"):
        widget.setChecked(bool(options.get(key)))


def apply_share_organize_options_from_config(self) -> None:
    cfg = (getattr(self, "koi_paths", {}) or {}).get(_SHARE_ORGANIZE_OPTIONS_KEY)
    if not isinstance(cfg, dict):
        _refresh_share_organize_action_buttons(self)
        return
    self._share_organize_options_loading = True
    try:
        queue_options = cfg.get("queue", {}) if isinstance(cfg.get("queue", {}), dict) else {}
        cleanup_options = cfg.get("cleanup", {}) if isinstance(cfg.get("cleanup", {}), dict) else {}
        self.koi_share_cleanup_author_rules = str(cleanup_options.get("author_rules", DEFAULT_AUTHOR_RULES))
        grouping = cleanup_options.get("author_grouping") or ("preserve" if cleanup_options.get("preserve_top_level_folders") else "none")
        combo = self.koi_share_cleanup_author_group_combo
        combo.setCurrentIndex(max(0, combo.findData(grouping)))

        for attr_name, key in (
            ("koi_share_cleanup_source_line", "source"),
        ):
            if cleanup_options.get(key):
                _set_line_path(getattr(self, attr_name, None), cleanup_options.get(key))
        for attr_name, key in (
            ("koi_share_cleanup_normalize_mods_check", "normalize_mods"),
            ("koi_share_cleanup_split_scene_check", "split_scene_timeline"),
            ("koi_share_cleanup_skip_archives_check", "skip_unrelated_archives"),
            ("koi_share_cleanup_skip_resources_check", "skip_unrelated_resources"),
            ("koi_share_cleanup_split_generations_check", "split_generations"),
            ("koi_share_cleanup_remove_invalid_check", "remove_invalid_layers"),
            ("koi_share_cleanup_flatten_check", "flatten_generations"),
            ("koi_share_cleanup_clean_garbage_check", "clean_garbage"),
            ("koi_share_cleanup_strict_check", "strict_duplicate_check"),
            ("koi_share_cleanup_move_sources_check", "move_source_files"),
        ):
            _set_checkbox_from_config(self, attr_name, cleanup_options, key)

        _set_checkbox_from_config(self, "koi_share_organize_source_recursive_check", queue_options, "recursive")
        _set_checkbox_from_config(self, "koi_share_organize_move_sources_check", queue_options, "move_sources")
        _set_checkbox_from_config(self, "koi_share_organize_skip_scene_check", queue_options, "skip_scene_cards")
        _set_checkbox_from_config(self, "koi_share_organize_strict_duplicate_check", queue_options, "strict_duplicate_check")
        _set_checkbox_from_config(self, "koi_share_organize_fill_mods", queue_options, "fill_mods")
        _set_checkbox_from_config(self, "koi_share_organize_exclude_g_pack", queue_options, "exclude_g_pack")
        queue_layout = str(queue_options.get("layout") or "").strip().lower()
        if queue_layout == "centralized" and getattr(self, "koi_share_organize_layout_centralized", None) is not None:
            self.koi_share_organize_layout_centralized.setChecked(True)
        elif queue_layout == "grouped" and getattr(self, "koi_share_organize_layout_grouped", None) is not None:
            self.koi_share_organize_layout_grouped.setChecked(True)

        mode = str(cfg.get("mode") or "").strip().lower()
        if mode in {"queue", "cleanup"}:
            _set_share_organize_mode(self, mode)
    finally:
        self._share_organize_options_loading = False
    _refresh_queue_target_labels(self)
    _refresh_share_organize_action_buttons(self)


def _refresh_queue_target_labels(self) -> None:
    rows = list(getattr(self, "koi_share_organize_folder_rows", []) or [])
    output_root = str(getattr(self, "koi_share_organize_output_folder", "") or "")
    layout_mode = _queue_organize_layout_mode(self)
    for row in rows:
        target_label, action_label, target_subdir = _organize_target_label(
            str(row.get("target_kind") or ""),
            output_root,
            layout_mode,
            str(row.get("group_name") or _organize_safe_group_name(row)),
            str(row.get("file_type") or ""),
            str(row.get("scene_author") or ""),
            bool(row.get("scene_timeline_present", False)),
        )
        row["target_label"] = target_label
        row["action_label"] = action_label
        row["target_subdir"] = target_subdir
    refresh_share_organize_table(self)


def _apply_cleanup_path(self, attr: str, value: str) -> None:
    value = _normalize_share_recent_folder(value)
    if not value:
        return
    setattr(self, f"koi_share_cleanup_{attr}_folder", value)
    _set_line_path(getattr(self, f"koi_share_cleanup_{attr}_line", None), value)
    _remember_share_recent_path(self, f"cleanup_{attr}", value)
    _refresh_share_organize_action_buttons(self)


def _commit_share_cleanup_manual_path(self, attr: str) -> None:
    """Accept paths typed or pasted from Explorer, including quoted paths."""
    line = getattr(self, f"koi_share_cleanup_{attr}_line", None)
    if line is None:
        return
    raw = _line_path_text(line)
    value = _normalize_share_recent_folder(raw) if raw else ""
    setattr(self, f"koi_share_cleanup_{attr}_folder", value)
    if value != raw:
        line.blockSignals(True)
        try:
            _set_line_path(line, value)
        finally:
            line.blockSignals(False)
    # Do not persist the optional output path. Keeping this field blank makes
    # every run create a fresh sibling task directory, rather than placing the
    # next result inside the previous run's generated folder.
    if attr == "source" and value:
        _remember_share_recent_path(self, "cleanup_source", value)
        _remember_share_organize_options(self)
    _refresh_share_organize_action_buttons(self)


def choose_share_cleanup_source(self) -> None:
    folder = QFileDialog.getExistingDirectory(self, tr("share.cleanup.choose_source"), _selected_share_cleanup_source(self))
    if folder:
        _apply_cleanup_path(self, "source", folder)


def choose_share_cleanup_output(self) -> None:
    folder = QFileDialog.getExistingDirectory(self, tr("share.cleanup.choose_output"), _selected_share_cleanup_output(self))
    if folder:
        _apply_cleanup_path(self, "output", folder)


def scan_share_cleanup_ui(self) -> None:
    if bool(getattr(self, "koi_share_organize_busy", False)):
        QMessageBox.information(self, tr("share.organize.busy_title"), tr("share.organize.busy"))
        return
    try:
        options = _cleanup_options_from_ui(self)
    except ValueError as exc:
        QMessageBox.warning(self, tr("share.cleanup.scan_failed"), str(exc))
        return
    if not options.source_root or not Path(options.source_root).is_dir():
        QMessageBox.warning(self, tr("share.cleanup.invalid_title"), tr("share.cleanup.invalid_source", path=options.source_root))
        return
    self.koi_share_cleanup_source_folder = options.source_root
    _set_line_path(getattr(self, "koi_share_cleanup_source_line", None), options.source_root)
    worker = ShareCleanupScanWorker(options)

    def finish_scan(payload) -> None:
        _set_share_organize_busy(self, False)
        plan = (payload or {}).get("plan")
        if plan is None:
            return
        self.koi_share_cleanup_plan = plan
        self.koi_share_cleanup_entries = list(plan.entries)
        status_label = getattr(self, "koi_share_cleanup_status_label", None)
        if status_label is not None:
            status_label.setText(
                tr("share.cleanup.status.scan_cancelled", count=len(plan.entries))
                if bool((payload or {}).get("cancelled"))
                else tr("share.cleanup.status.scanned", count=len(plan.entries))
            )
        refresh_share_organize_table(self)
        _refresh_share_organize_action_buttons(self)
        QMessageBox.information(self, tr("share.cleanup.scan_done"), tr("share.cleanup.scan_summary", count=len(plan.entries), bytes=plan.scanned_bytes))

    progress = _share_organize_progress_dialog(self, tr("share.cleanup.scan"), tr("share.cleanup.scanning"))
    _start_share_organize_worker(self, worker, progress, finish_scan, tr("share.cleanup.scan_failed"))


def execute_share_cleanup_ui(self) -> None:
    plan = getattr(self, "koi_share_cleanup_plan", None)
    if not isinstance(plan, CleanupPlan):
        QMessageBox.information(self, tr("share.cleanup.execute"), tr("share.cleanup.scan_first"))
        return
    # This destructive choice is read again at execution time.  Turning the
    # checkbox off after a scan must always prevent source deletion.
    plan.options.move_source_files = _checkbox_checked(
        self,
        "koi_share_cleanup_move_sources_check",
        False,
    )
    if plan.options.move_source_files:
        answer = QMessageBox.warning(
            self,
            tr("share.cleanup.move_confirm_title"),
            tr("share.cleanup.move_confirm_text"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
    worker = ShareCleanupExecuteWorker(plan)

    def finish_execute(result) -> None:
        _set_share_organize_busy(self, False)
        self.koi_share_cleanup_result = result
        self.koi_share_cleanup_entries = list(result.plan.entries)
        self.koi_share_cleanup_last_output = result.output_root
        self.koi_share_last_output = result.output_root
        status_label = getattr(self, "koi_share_cleanup_status_label", None)
        if status_label is not None:
            status_label.setText(
                tr(
                    "share.cleanup.status.completed",
                    copied=result.copied,
                    mods=result.normalized,
                    packed=result.mod_packed,
                    restructured=result.mod_restructured,
                    standardized=result.mod_standardized,
                    moved=result.moved,
                    ignored=result.ignored,
                    awaiting=result.awaiting_review,
                    errors=result.errors,
                )
            )
        refresh_share_organize_table(self)
        _refresh_share_organize_action_buttons(self)
        QMessageBox.information(
            self,
            tr("share.cleanup.completed"),
            tr(
                "share.cleanup.result_summary",
                copied=result.copied,
                mods=result.normalized,
                packed=result.mod_packed,
                restructured=result.mod_restructured,
                standardized=result.mod_standardized,
                moved=result.moved,
                source_garbage=result.source_garbage_recycled,
                empty_directories=result.empty_directories_removed,
                ignored=result.ignored,
                skipped=result.skipped,
                errors=result.errors,
            ),
        )

    progress = _share_organize_progress_dialog(self, tr("share.cleanup.execute"), tr("share.cleanup.executing"), max(len(plan.entries), 1))
    _start_share_organize_worker(self, worker, progress, finish_execute, tr("share.cleanup.execute_failed"))


def restore_share_cleanup_manifest_ui(self) -> None:
    path, _ = QFileDialog.getOpenFileName(self, tr("share.cleanup.restore_title"), str(cleanup_records_root()), tr("share.file.json_filter"))
    if not path:
        return
    try:
        plan = cleanup_plan_from_manifest(path)
    except Exception as exc:
        QMessageBox.warning(self, tr("share.cleanup.restore_failed"), str(exc))
        return
    self.koi_share_cleanup_plan = plan
    self.koi_share_cleanup_entries = list(plan.entries)
    self._share_organize_options_loading = True
    try:
        self.koi_share_cleanup_author_rules = plan.options.author_rules
        self.koi_share_cleanup_author_group_combo.setCurrentIndex(
            self.koi_share_cleanup_author_group_combo.findData(plan.options.author_grouping)
        )
    finally:
        self._share_organize_options_loading = False
    status_label = getattr(self, "koi_share_cleanup_status_label", None)
    if status_label is not None:
        status_label.setText(tr("share.cleanup.status.restored", count=len(plan.entries)))
    output_parent = plan.options.output_parent or str(Path(plan.options.output_root).parent)
    for attr, value in (("source", plan.options.source_root), ("output", output_parent)):
        _set_line_path(getattr(self, f"koi_share_cleanup_{attr}_line", None), value)
    refresh_share_organize_table(self)
    _refresh_share_organize_action_buttons(self)
    QMessageBox.information(self, tr("share.cleanup.restored"), tr("share.cleanup.restore_summary", count=len(plan.entries)))


def add_share_cleanup_cards_to_queue(self) -> None:
    result = getattr(self, "koi_share_cleanup_result", None)
    if result is None:
        QMessageBox.information(self, tr("share.cleanup.add_queue"), tr("share.cleanup.execute_first"))
        return
    cards: list[str] = []
    metadata: dict[str, dict[str, object]] = {}
    for entry in result.plan.entries:
        data = _cleanup_entry_dict(entry)
        if data.get("kind") != "card":
            continue
        target = Path(result.output_root) / str(data.get("target") or "")
        if target.is_file() and target.suffix.casefold() == ".png":
            cards.append(str(target))
            metadata[str(target)] = {"game": data.get("game") or "", "file_type": data.get("kind") or "character", "scene_author": data.get("author") or ""}
    accepted, rejected = add_cards_to_share_queue(self, cards, tr("share.cleanup.source_label"), metadata)
    QMessageBox.information(self, tr("share.cleanup.add_queue"), tr("share.cleanup.queue_summary", added=len(accepted), rejected=len(rejected)))


def import_share_cleanup_output(self) -> None:
    output = str(getattr(self, "koi_share_cleanup_last_output", "") or "")
    if not output or not Path(output).is_dir():
        QMessageBox.information(self, tr("share.cleanup.import"), tr("share.cleanup.execute_first"))
        return
    _set_share_import_package(self, output)
    import_or_restore_share_package(self)


def index_share_cleanup_output(self) -> None:
    output = str(getattr(self, "koi_share_cleanup_last_output", "") or "")
    if not output or not Path(output).is_dir():
        QMessageBox.information(self, tr("share.cleanup.index"), tr("share.cleanup.execute_first"))
        return
    worker = ShareCleanupIndexWorker(output)

    def finish_index(payload) -> None:
        _set_share_organize_busy(self, False)
        result = (payload or {}).get("result")
        QMessageBox.information(self, tr("share.cleanup.index_done"), tr("share.cleanup.index_summary", result=result or ""))

    progress = _share_organize_progress_dialog(self, tr("share.cleanup.index"), tr("share.cleanup.indexing"))
    _start_share_organize_worker(self, worker, progress, finish_index, tr("share.cleanup.index_failed"))


def open_share_cleanup_artifact(self, kind: str) -> None:
    output_path = str(getattr(self, "koi_share_cleanup_last_output", "") or "")
    if not output_path:
        return
    output = Path(output_path)
    target = cleanup_manifest_path(output) if kind == "manifest" else output / "cleanup_report.txt"
    if target.is_file():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


def setup_share_organize_tab(self, tab: QWidget) -> None:
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card(tr("share.organize.settings"), "KoiSharePanel")
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
    mode_row = QHBoxLayout()
    mode_row.addWidget(QLabel(tr("share.organize.type")))
    self.koi_share_organize_mode_combo = QComboBox()
    self.koi_share_organize_mode_combo.setObjectName("ValueComboBox")
    self.koi_share_organize_mode_combo.addItem(tr("share.organize.mode.repository"), "queue")
    self.koi_share_organize_mode_combo.addItem(tr("share.organize.mode.cleanup"), "cleanup")
    self.koi_share_organize_mode_combo.currentIndexChanged.connect(
        lambda *_: _set_share_organize_mode(self, self.koi_share_organize_mode_combo.currentData())
    )
    self.koi_share_organize_mode_combo.currentIndexChanged.connect(lambda *_: _remember_share_organize_options(self))
    mode_row.addWidget(self.koi_share_organize_mode_combo)
    mode_row.addStretch(1)
    group_layout.addLayout(mode_row)

    self.koi_share_organize_queue_panel = QWidget()
    queue_layout = QVBoxLayout(self.koi_share_organize_queue_panel)
    queue_layout.setContentsMargins(0, 0, 0, 0)
    queue_layout.setSpacing(8)
    hint = QLabel(tr("share.organize.repository_hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    queue_layout.addWidget(hint)

    self.koi_share_organize_fill_mods = QCheckBox(tr("share.organize.fill_mods"))
    self.koi_share_organize_fill_mods.setChecked(True)
    self.koi_share_organize_fill_mods.setToolTip(tr("share.organize.fill_mods_tip"))
    self.koi_share_organize_fill_mods.toggled.connect(lambda *_: _remember_share_organize_options(self))

    row_filters = QHBoxLayout()
    self.koi_share_organize_exclude_g_pack = QCheckBox(tr("share.gpack.exclude"))
    self.koi_share_organize_exclude_g_pack.setChecked(True)
    self.koi_share_organize_exclude_g_pack.toggled.connect(lambda *_: _remember_share_organize_options(self))
    self.koi_share_organize_g_pack_json_line = QLineEdit()
    self.koi_share_organize_g_pack_json_line.setObjectName("PathLineEdit")
    self.koi_share_organize_g_pack_json_line.setReadOnly(True)
    self.koi_share_organize_g_pack_json_line.setText(_g_pack_baseline_display_text(_g_pack_baseline_json_path(self)))
    btn_choose_g_pack = QPushButton(tr("share.gpack.choose"))
    btn_choose_g_pack.clicked.connect(lambda: choose_g_pack_baseline_json(self))
    row_filters.addWidget(self.koi_share_organize_exclude_g_pack)
    row_filters.addWidget(self.koi_share_organize_g_pack_json_line, 1)
    row_filters.addWidget(btn_choose_g_pack)
    queue_layout.addLayout(row_filters)

    self.koi_share_organize_layout_grouped = QCheckBox(tr("share.layout.grouped"))
    self.koi_share_organize_layout_grouped.setChecked(True)
    self.koi_share_organize_layout_grouped.setToolTip(tr("share.organize.grouped_tip"))
    self.koi_share_organize_layout_centralized = QCheckBox(tr("share.layout.centralized"))
    self.koi_share_organize_layout_centralized.setToolTip(tr("share.organize.centralized_tip"))
    self.koi_share_organize_layout_group = QButtonGroup(self)
    self.koi_share_organize_layout_group.setExclusive(True)
    self.koi_share_organize_layout_group.addButton(self.koi_share_organize_layout_grouped)
    self.koi_share_organize_layout_group.addButton(self.koi_share_organize_layout_centralized)
    self.koi_share_organize_layout_grouped.toggled.connect(lambda *_: _refresh_queue_target_labels(self))
    self.koi_share_organize_layout_centralized.toggled.connect(lambda *_: _refresh_queue_target_labels(self))
    self.koi_share_organize_layout_grouped.toggled.connect(lambda *_: _remember_share_organize_options(self))
    self.koi_share_organize_layout_centralized.toggled.connect(lambda *_: _remember_share_organize_options(self))

    row_source_folder = QHBoxLayout()
    row_source_folder.addWidget(QLabel(tr("share.organize.card_folder")))
    self.koi_share_organize_source_folder = ""
    self.koi_share_organize_source_line = ShareRecentPathComboBox()
    if self.koi_share_organize_source_line.lineEdit() is not None:
        self.koi_share_organize_source_line.lineEdit().setPlaceholderText(tr("share.organize.card_folder_placeholder"))
    self.koi_share_organize_source_line.setToolTip(tr("share.organize.recent_card_folders"))
    self.koi_share_organize_source_line.activated[int].connect(
        lambda index: _activate_share_recent_path(self, "queue_source", self.koi_share_organize_source_line.itemText(index))
    )
    _refresh_share_recent_path_combo(self, "koi_share_organize_source_line", "queue_source")
    btn_choose_source_folder = QPushButton(tr("share.organize.choose_folder"))
    self.koi_share_organize_choose_source_button = btn_choose_source_folder
    btn_choose_source_folder.clicked.connect(lambda: choose_share_organize_source_folder(self))
    btn_open_source_folder = QPushButton(tr("share.organize.open_folder"))
    self.koi_share_organize_open_source_button = btn_open_source_folder
    btn_open_source_folder.clicked.connect(
        lambda: open_share_organize_folder_path(self, _selected_share_organize_source_folder(self), tr("share.organize.card_folder"))
    )
    row_source_folder.addWidget(self.koi_share_organize_source_line, 1)
    row_source_folder.addWidget(btn_choose_source_folder)
    row_source_folder.addWidget(btn_open_source_folder)
    queue_layout.addLayout(row_source_folder)

    row_output_folder = QHBoxLayout()
    row_output_folder.addWidget(QLabel(tr("share.organize.output_folder")))
    self.koi_share_organize_output_folder = ""
    self.koi_share_organize_output_line = ShareRecentPathComboBox()
    if self.koi_share_organize_output_line.lineEdit() is not None:
        self.koi_share_organize_output_line.lineEdit().setPlaceholderText(tr("share.organize.output_placeholder"))
    self.koi_share_organize_output_line.setToolTip(tr("share.organize.output_tip"))
    self.koi_share_organize_output_line.activated[int].connect(
        lambda index: _activate_share_recent_path(self, "queue_output", self.koi_share_organize_output_line.itemText(index))
    )
    _refresh_share_recent_path_combo(self, "koi_share_organize_output_line", "queue_output")
    btn_choose_output_folder = QPushButton(tr("share.organize.choose_output"))
    self.koi_share_organize_choose_output_button = btn_choose_output_folder
    btn_choose_output_folder.clicked.connect(lambda: choose_share_organize_output_folder(self))
    btn_open_output_folder = QPushButton(tr("share.organize.open_folder"))
    self.koi_share_organize_open_output_button = btn_open_output_folder
    btn_open_output_folder.clicked.connect(
        lambda: open_share_organize_folder_path(self, _selected_share_organize_output_folder(self), tr("share.organize.output_folder"))
    )
    row_output_folder.addWidget(self.koi_share_organize_output_line, 1)
    row_output_folder.addWidget(btn_choose_output_folder)
    row_output_folder.addWidget(btn_open_output_folder)
    queue_layout.addLayout(row_output_folder)

    # These options are lengthy in Chinese and there are seven of them.  A
    # single horizontal row overflows the compact share pane at 100% scaling;
    # use the shared wrapping layout so every checkbox remains fully visible.
    row_source_options = ResourceFlowLayout(horizontal_spacing=14, vertical_spacing=6)
    self.koi_share_organize_source_recursive_check = QCheckBox(tr("share.organize.recursive_cards"))
    self.koi_share_organize_source_recursive_check.setChecked(True)
    self.koi_share_organize_move_sources_check = QCheckBox(tr("share.organize.move_sources"))
    self.koi_share_organize_move_sources_check.setChecked(False)
    self.koi_share_organize_move_sources_check.setToolTip(tr("share.organize.move_sources_tip"))
    self.koi_share_organize_skip_scene_check = QCheckBox(tr("share.organize.skip_scene"))
    self.koi_share_organize_skip_scene_check.setToolTip(tr("share.organize.skip_scene_tip"))
    self.koi_share_organize_strict_duplicate_check = QCheckBox(tr("share.organize.strict_duplicates"))
    self.koi_share_organize_strict_duplicate_check.setToolTip(tr("share.organize.strict_duplicates_tip"))
    self.koi_share_organize_source_recursive_check.toggled.connect(lambda *_: _remember_share_organize_options(self))
    self.koi_share_organize_move_sources_check.toggled.connect(lambda *_: _remember_share_organize_options(self))
    self.koi_share_organize_skip_scene_check.toggled.connect(lambda *_: _remember_share_organize_options(self))
    self.koi_share_organize_strict_duplicate_check.toggled.connect(lambda *_: _remember_share_organize_options(self))
    row_source_options.addWidget(self.koi_share_organize_source_recursive_check)
    row_source_options.addWidget(self.koi_share_organize_move_sources_check)
    row_source_options.addWidget(self.koi_share_organize_skip_scene_check)
    row_source_options.addWidget(self.koi_share_organize_strict_duplicate_check)
    row_source_options.addWidget(self.koi_share_organize_fill_mods)
    row_source_options.addWidget(self.koi_share_organize_layout_grouped)
    row_source_options.addWidget(self.koi_share_organize_layout_centralized)
    queue_layout.addLayout(row_source_options)

    row_actions = QHBoxLayout()
    btn_scan_organize = QPushButton(tr("share.organize.scan_repository"))
    self.koi_share_organize_scan_button = btn_scan_organize
    btn_scan_organize.setFixedHeight(30)
    btn_scan_organize.clicked.connect(lambda: scan_share_organize_folder_ui(self))
    btn_organize = QPushButton(tr("share.organize.execute"))
    self.koi_share_organize_button = btn_organize
    btn_organize.setObjectName("PrimaryActionButton")
    btn_organize.setFixedHeight(30)
    btn_organize.clicked.connect(lambda: organize_share_queue_ui(self))
    btn_scan_organize.setEnabled(False)
    btn_organize.setEnabled(False)
    row_actions.addWidget(btn_scan_organize)
    row_actions.addWidget(btn_organize)
    row_actions.addStretch(1)
    queue_layout.addLayout(row_actions)
    group_layout.addWidget(self.koi_share_organize_queue_panel)

    self.koi_share_cleanup_panel = QWidget()
    cleanup_layout = QVBoxLayout(self.koi_share_cleanup_panel)
    cleanup_layout.setContentsMargins(0, 0, 0, 0)
    cleanup_layout.setSpacing(7)
    cleanup_hint = QLabel(tr("share.cleanup.hint"))
    cleanup_hint.setObjectName("ToolHintLabel")
    cleanup_hint.setWordWrap(True)
    cleanup_layout.addWidget(cleanup_hint)

    def path_row(label_key: str, attr_prefix: str, placeholder_key: str, choose_slot) -> None:
        row = QHBoxLayout()
        row.addWidget(QLabel(tr(label_key)))
        line = QLineEdit()
        line.setObjectName("PathLineEdit")
        line.setReadOnly(False)
        line.setClearButtonEnabled(True)
        line.setPlaceholderText(tr(placeholder_key))
        line.setToolTip(tr(placeholder_key))
        setattr(self, f"koi_share_cleanup_{attr_prefix}_line", line)
        line.textChanged.connect(lambda *_: _refresh_share_organize_action_buttons(self))
        line.editingFinished.connect(
            lambda attr=attr_prefix: _commit_share_cleanup_manual_path(self, attr)
        )
        choose = QPushButton(tr("share.cleanup.choose"))
        setattr(self, f"koi_share_cleanup_choose_{attr_prefix}_button", choose)
        choose.clicked.connect(choose_slot)
        open_button = None
        if attr_prefix in {"source", "output"}:
            open_button = QPushButton(tr("share.organize.open_folder"))
            setattr(self, f"koi_share_cleanup_open_{attr_prefix}_button", open_button)
            if attr_prefix == "output":
                open_button.clicked.connect(
                    lambda: open_share_organize_folder_path(
                        self,
                        _share_cleanup_output_folder_for_open(self),
                        tr(label_key),
                    )
                )
            else:
                open_button.clicked.connect(lambda: open_share_organize_folder_path(self, _line_path_text(line), tr(label_key)))
        row.addWidget(line, 1)
        row.addWidget(choose)
        if open_button is not None:
            row.addWidget(open_button)
        cleanup_layout.addLayout(row)

    path_row("share.cleanup.source", "source", "share.cleanup.source_placeholder", lambda: choose_share_cleanup_source(self))
    path_row("share.cleanup.output", "output", "share.cleanup.output_placeholder", lambda: choose_share_cleanup_output(self))

    # Let grouping controls and switches wrap instead of clipping long labels.
    options_row = ResourceFlowLayout(horizontal_spacing=14, vertical_spacing=6, center_row_items=True)
    author_group = QWidget(self.koi_share_cleanup_panel)
    author_row = QHBoxLayout(author_group)
    author_row.setContentsMargins(0, 0, 0, 0)
    author_row.addWidget(QLabel(tr("share.cleanup.author_grouping")))
    self.koi_share_cleanup_author_group_combo = QComboBox(author_group)
    for mode in ("none", "preserve", "rules"):
        self.koi_share_cleanup_author_group_combo.addItem(tr(f"share.cleanup.author_grouping.{mode}"), mode)
    self.koi_share_cleanup_author_group_combo.setToolTip(tr("share.cleanup.author_grouping.tip"))
    self.koi_share_cleanup_author_rules = DEFAULT_AUTHOR_RULES
    self.koi_share_cleanup_author_rules_button = QPushButton(tr("share.cleanup.author_rules.title"), author_group)
    self.koi_share_cleanup_author_rules_button.clicked.connect(lambda: edit_share_author_rules(self))
    self.koi_share_cleanup_author_rules_button.hide()
    author_row.addWidget(self.koi_share_cleanup_author_group_combo)
    author_row.addWidget(self.koi_share_cleanup_author_rules_button)
    self.koi_share_cleanup_author_group_combo.currentIndexChanged.connect(lambda *_: _share_author_grouping_changed(self))
    options_row.addWidget(author_group)
    cleanup_checks = (
        ("koi_share_cleanup_normalize_mods_check", "share.cleanup.normalize_mods", "share.cleanup.tip.normalize_mods", False),
        ("koi_share_cleanup_split_scene_check", "share.cleanup.split_scene_timeline", "share.cleanup.tip.split_scene_timeline", True),
        ("koi_share_cleanup_skip_archives_check", "share.cleanup.skip_unrelated_archives", "share.cleanup.tip.skip_unrelated_archives", True),
        ("koi_share_cleanup_skip_resources_check", "share.cleanup.skip_unrelated_resources", "share.cleanup.tip.skip_unrelated_resources", False),
        ("koi_share_cleanup_split_generations_check", "share.cleanup.split_generations", "share.cleanup.tip.split_generations", True),
        ("koi_share_cleanup_remove_invalid_check", "share.cleanup.remove_invalid", "share.cleanup.tip.remove_invalid", True),
        ("koi_share_cleanup_flatten_check", "share.cleanup.flatten", "share.cleanup.tip.flatten", False),
        ("koi_share_cleanup_clean_garbage_check", "share.cleanup.clean_garbage", "share.cleanup.tip.clean_garbage", False),
        ("koi_share_cleanup_strict_check", "share.cleanup.strict", "share.cleanup.tip.strict", True),
        ("koi_share_cleanup_move_sources_check", "share.cleanup.move_sources", "share.cleanup.tip.move_sources", False),
    )
    for attr_name, label_key, tooltip_key, checked in cleanup_checks:
        checkbox = QCheckBox(tr(label_key))
        checkbox.setChecked(checked)
        checkbox.setToolTip(tr(tooltip_key))
        checkbox.toggled.connect(lambda *_: _remember_share_organize_options(self))
        setattr(self, attr_name, checkbox)
        options_row.addWidget(checkbox)
    cleanup_layout.addLayout(options_row)

    cleanup_actions = QHBoxLayout()
    self.koi_share_cleanup_status_label = QLabel(tr("share.cleanup.status.not_scanned"))
    self.koi_share_cleanup_status_label.setObjectName("ToolHintLabel")
    self.koi_share_cleanup_status_label.setMinimumWidth(180)
    self.koi_share_cleanup_scan_button = QPushButton(tr("share.cleanup.scan"))
    self.koi_share_cleanup_execute_button = QPushButton(tr("share.cleanup.execute"))
    self.koi_share_cleanup_execute_button.setObjectName("PrimaryActionButton")
    self.koi_share_cleanup_restore_button = QPushButton(tr("share.cleanup.restore"))
    self.koi_share_cleanup_scan_button.clicked.connect(lambda: scan_share_cleanup_ui(self))
    self.koi_share_cleanup_execute_button.clicked.connect(lambda: execute_share_cleanup_ui(self))
    self.koi_share_cleanup_restore_button.clicked.connect(lambda: restore_share_cleanup_manifest_ui(self))
    cleanup_actions.addWidget(self.koi_share_cleanup_status_label, 1)
    cleanup_actions.addWidget(self.koi_share_cleanup_scan_button)
    cleanup_actions.addWidget(self.koi_share_cleanup_execute_button)
    cleanup_actions.addWidget(self.koi_share_cleanup_restore_button)
    cleanup_layout.addLayout(cleanup_actions)
    self.koi_share_cleanup_entries = []
    self.koi_share_cleanup_plan = None
    group_layout.addWidget(self.koi_share_cleanup_panel)

    layout.addWidget(group)

    table_group, table_layout = self.create_card("", "KoiShareQueuePanel")
    table_layout.setContentsMargins(18, 14, 18, 16)
    table_layout.setSpacing(8)
    table_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    table_header = QHBoxLayout()
    table_title = QLabel(tr("share.organize.file_list"))
    self.koi_share_organize_table_title = table_title
    table_title.setObjectName("CardTitle")
    table_header.addWidget(table_title)
    table_header.addStretch(1)
    self.koi_share_organize_table_count = QLabel("")
    self.koi_share_organize_table_count.setObjectName("ToolHintLabel")
    table_header.addWidget(self.koi_share_organize_table_count)
    table_layout.addLayout(table_header)

    columns = _share_organize_columns()
    self.koi_share_organize_table = QTableWidget(0, len(columns))
    self.koi_share_organize_table.setObjectName("KoiCardTable")
    self.koi_share_organize_table.setHorizontalHeaderLabels(columns)
    self.koi_share_organize_table.setAlternatingRowColors(True)
    self.koi_share_organize_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    self.koi_share_organize_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    self.koi_share_organize_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    self.koi_share_organize_table.setSortingEnabled(True)
    self.koi_share_organize_table.setWordWrap(False)
    self.koi_share_organize_table.setTextElideMode(Qt.TextElideMode.ElideRight)
    self.koi_share_organize_table.verticalHeader().setVisible(False)
    self.koi_share_organize_table.verticalHeader().setDefaultSectionSize(_SHARE_ORGANIZE_DEFAULT_ROW_HEIGHT)
    self.koi_share_organize_table.verticalHeader().setMinimumSectionSize(_SHARE_ORGANIZE_DEFAULT_ROW_HEIGHT)
    header_view = self.koi_share_organize_table.horizontalHeader()
    header_view.setStretchLastSection(False)
    header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
    header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
    header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
    header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
    header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
    for column in range(5, self.koi_share_organize_table.columnCount()):
        header_view.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    _apply_share_organize_table_widths(self.koi_share_organize_table, "queue")
    self.koi_share_organize_table.itemSelectionChanged.connect(lambda: _select_share_queue_from_organize_table(self))
    self.koi_share_organize_table_frame = wrap_table(
        self.koi_share_organize_table
    )
    table_layout.addWidget(self.koi_share_organize_table_frame, 1)
    layout.addWidget(table_group, 1)
    _set_share_organize_mode(self, "queue")
    apply_share_organize_options_from_config(self)
    refresh_share_organize_table(self)


def organize_share_queue_ui(self) -> None:
    if bool(getattr(self, "koi_share_organize_busy", False)):
        QMessageBox.information(self, tr("share.organize.busy_title"), tr("share.organize.busy"))
        return
    source_folder = _selected_share_organize_source_folder(self)
    if not source_folder:
        QMessageBox.information(self, tr("share.organize.choose_card_folder_title"), tr("share.organize.choose_card_folder"))
        return
    if not Path(source_folder).is_dir():
        QMessageBox.warning(self, tr("share.organize.source_unavailable"), tr("share.organize.invalid_card_folder"))
        return
    if not _share_queue_has_actionable_scan_rows(self):
        QMessageBox.information(self, tr("share.organize.scan_first_title"), tr("share.organize.scan_repository_first"))
        return
    output_folder = _selected_share_organize_output_folder(self)
    if not output_folder:
        choose_share_organize_output_folder(self)
        output_folder = _selected_share_organize_output_folder(self)
    if not output_folder:
        return
    if not Path(output_folder).is_dir():
        QMessageBox.warning(self, tr("share.organize.output_unavailable"), tr("share.organize.invalid_output"))
        return
    reason = _share_output_separation_block_reason(source_folder, output_folder)
    if reason:
        QMessageBox.warning(self, tr("share.organize.output_unavailable_title"), reason)
        return
    cards_override, card_metadata_override = _share_organize_folder_card_payload(self)
    if not cards_override:
        QMessageBox.information(self, tr("share.organize.no_cards_title"), tr("share.organize.no_cards"))
        return
    create_share_package_ui(
        self,
        force_folder_only=True,
        target_override=output_folder or None,
        source_root_override=source_folder or None,
        cards_override=cards_override,
        card_metadata_override=card_metadata_override,
        package_layout_override=(
            "organized_categories"
            if _checkbox_checked(self, "koi_share_organize_layout_centralized", False)
            else "grouped"
        ),
        include_installed_override=_checkbox_checked(self, "koi_share_organize_fill_mods", True),
        include_repo_override=_checkbox_checked(self, "koi_share_organize_fill_mods", True),
        exclude_g_pack_override=_checkbox_checked(self, "koi_share_organize_exclude_g_pack", True),
        move_source_after_success=_checkbox_checked(self, "koi_share_organize_move_sources_check", True),
        skip_scene_cards=_checkbox_checked(self, "koi_share_organize_skip_scene_check", False),
        strict_duplicate_check=_checkbox_checked(self, "koi_share_organize_strict_duplicate_check", False),
        action_label=tr("share.tab.organize"),
    )


def choose_g_pack_baseline_json(self):
    current = _g_pack_baseline_json_path(self)
    start = str(Path(current).parent) if current and not is_builtin_guid_baseline_path(current) else ""
    path, _ = QFileDialog.getOpenFileName(self, tr("share.gpack.choose_title"), start, tr("share.file.json_filter"))
    if not path:
        return
    self.koi_paths = getattr(self, "koi_paths", {}) or {}
    self.koi_paths["g_pack_baseline_json"] = path
    if hasattr(self, "save_config"):
        self.save_config()
    for line_name in ("koi_share_g_pack_json_line", "koi_share_organize_g_pack_json_line"):
        line = getattr(self, line_name, None)
        if line is not None:
            line.setText(_g_pack_baseline_display_text(path))
    for checkbox_name in ("koi_share_exclude_g_pack", "koi_share_organize_exclude_g_pack"):
        checkbox = getattr(self, checkbox_name, None)
        if checkbox is not None:
            checkbox.setChecked(True)
    if hasattr(self, "log"):
        self.log(tr("share.log.gpack_selected", path=path))


def update_share_package_button_text(self):
    button = getattr(self, "koi_share_package_button", None)
    folder_only = getattr(self, "koi_share_folder_only", None)
    if button is None or folder_only is None:
        return
    button.setText(tr("share.package.backup_queue") if folder_only.isChecked() else tr("share.package.generate"))


def refresh_share_package_reconcile_owner_combo(self) -> None:
    combo = getattr(self, "koi_share_reconcile_owner_combo", None)
    if combo is None:
        return
    current_key = str(combo.currentData() or "")
    combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItem(tr("share.package.no_reconcile_exclusion"), "")
        ledger = getattr(self, "koi_reconcile_peer_ledger", None)
        for option in ledger_owner_options(ledger):
            owner_key = str(option.get("owner_key") or "")
            if not owner_key:
                continue
            combo.addItem(str(option.get("label") or owner_key), owner_key)
        if current_key:
            for index in range(combo.count()):
                if str(combo.itemData(index) or "") == current_key:
                    combo.setCurrentIndex(index)
                    break
    finally:
        combo.blockSignals(False)
    combo.setEnabled(combo.count() > 1)
    if combo.count() <= 1:
        combo.setToolTip(tr("share.package.reconcile_import_tip"))
    else:
        combo.setToolTip(tr("share.package.reconcile_exclusion_tip"))


def _share_reconcile_exclude_guids(self) -> tuple[set[str], str]:
    combo = getattr(self, "koi_share_reconcile_owner_combo", None)
    if combo is None:
        return set(), ""
    owner_key = str(combo.currentData() or "").strip()
    if not owner_key:
        return set(), ""
    ledger = getattr(self, "koi_reconcile_peer_ledger", None)
    label = combo.currentText().strip()
    return ledger_owned_guids_for_owner(ledger, owner_key), label


def _remove_source_cards_after_organize(
    cards: list[str],
    output_dir: str | Path,
    progress_callback=None,
) -> tuple[int, int, list[str]]:
    output = Path(output_dir)
    if not output.is_dir():
        return 0, len(cards), [tr("share.organize.move.output_missing")]
    source_paths = [Path(card) for card in cards if str(card or "").strip()]
    wanted_names = {path.name for path in source_paths}
    copied_by_name: dict[str, list[Path]] = {name: [] for name in wanted_names}
    for candidate in output.rglob("*"):
        if candidate.is_file() and candidate.name in copied_by_name:
            copied_by_name[candidate.name].append(candidate)

    moved = 0
    skipped = 0
    errors: list[str] = []
    total = max(len(source_paths), 1)
    for index, source in enumerate(source_paths, 1):
        if progress_callback is not None and progress_callback(index - 1, total, tr("share.organize.move.progress", current=index, total=len(source_paths), name=source.name)) is False:
            break
        if not source.is_file():
            skipped += 1
            continue
        try:
            source_key = str(source.resolve(strict=False)).lower()
        except Exception:
            source_key = str(source).lower()
        copied_candidates = []
        for candidate in copied_by_name.get(source.name, []):
            try:
                candidate_key = str(candidate.resolve(strict=False)).lower()
            except Exception:
                candidate_key = str(candidate).lower()
            if candidate_key != source_key:
                copied_candidates.append(candidate)
        if not copied_candidates:
            skipped += 1
            continue
        try:
            source.unlink()
            moved += 1
        except Exception as exc:
            errors.append(f"{source.name}：{exc}")
    if progress_callback is not None:
        progress_callback(total, total, tr("share.organize.move.completed"))
    return moved, skipped, errors


def _log_share_message(self, message: str) -> None:
    if message and hasattr(self, "log"):
        self.log(tr("share.log.organize_import", message=message))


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
        "scene_author": str((metadata or {}).get("scene_author") or "").strip(),
    }
    for key in _share_queue_metadata_keys(path):
        self.koi_share_queue_card_metadata[key] = clean


def _share_organize_folder_card_payload(self) -> tuple[list[str], dict[str, dict[str, object]]]:
    rows = list(getattr(self, "koi_share_organize_folder_rows", []) or [])
    cards: list[str] = []
    metadata: dict[str, dict[str, object]] = {}
    seen: set[str] = set()
    for row in rows:
        if str(row.get("target_kind") or "") != "card":
            continue
        path = str(row.get("path") or "").strip()
        if not path:
            continue
        key = _share_path_key(path)
        if key in seen:
            continue
        seen.add(key)
        cards.append(path)
        item_metadata = {
            "game": str(row.get("game") or ""),
            "file_type": str(row.get("file_type") or ""),
            "scene_author": str(row.get("scene_author") or ""),
            "scene_timeline_present": bool(row.get("scene_timeline_present", False)),
            "scene_timeline_classification": str(row.get("scene_timeline_classification") or "static"),
            "organize_scene_by_timeline": str(row.get("file_type") or "") == "scene",
        }
        metadata[str(Path(path))] = item_metadata
        metadata[Path(path).name] = item_metadata
    return cards, metadata


def add_cards_to_share_queue(self, paths, source_label: str = "", card_metadata: dict[str, dict[str, object]] | None = None) -> tuple[list[str], list[str]]:
    """Add supported Koikatsu PNG card files to the share queue from another page.

    Return (accepted, rejected). Accepted means the card is valid and is now in
    the queue, including cards that were already queued.
    """
    queue = getattr(self, "koi_share_queue", None)
    if queue is None:
        return [], [tr("share.queue.not_initialized")]

    accepted: list[str] = []
    rejected: list[str] = []
    added: list[str] = []
    already: list[str] = []
    seen_input: set[str] = set()
    existing = {str(Path(p)).lower() for p in share_queue_paths(self)}

    old_updates = queue.updatesEnabled()
    signal_blocker = QSignalBlocker(queue)
    queue.setUpdatesEnabled(False)
    try:
        for raw in paths or []:
            if not raw:
                continue
            path = str(Path(str(raw)))
            key = path.lower()
            if key in seen_input:
                continue
            seen_input.add(key)
            metadata = {}
            if card_metadata:
                metadata = card_metadata.get(path) or card_metadata.get(str(Path(path)).lower()) or card_metadata.get(Path(path).name) or {}
            path_obj = Path(path)
            if _metadata_marks_shareable_card(metadata):
                if not path_obj.is_file():
                    rejected.append(tr("share.queue.reject.named", name=path_obj.name, reason=tr("share.queue.reject.not_file")))
                    continue
                if path_obj.suffix.lower() != ".png":
                    rejected.append(tr("share.queue.reject.named", name=path_obj.name, reason=tr("share.queue.reject.not_png")))
                    continue
                ok, reason = True, ""
            else:
                ok, reason = queue._validate_share_card(path) if hasattr(queue, "_validate_share_card") else (True, "")
            if not ok:
                rejected.append(tr("share.queue.reject.named", name=path_obj.name, reason=reason))
                continue
            if key in existing:
                accepted.append(path)
                already.append(path)
                _remember_share_queue_metadata(self, path, metadata)
                continue
            if queue.add_queue_path(path, emit_changed=False):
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
    finally:
        queue.setUpdatesEnabled(old_updates)
        del signal_blocker
        queue.viewport().update()
        queue.update()
    if accepted:
        _select_share_queue_path(self, accepted[0])
    update_share_queue_status(self)

    if accepted or rejected:
        lines = [tr("share.queue.sent_from", source=source_label or tr("share.queue.source.external"))]
        lines.append(tr("share.queue.add_summary", added=len(added), existing=len(already), rejected=len(rejected)))
        if added:
            lines.append("")
            lines.append(tr("share.queue.added_cards"))
            lines.extend(f"- {Path(path).name}" for path in added[:60])
            if len(added) > 60:
                lines.append(tr("share.queue.cards_omitted", count=len(added) - 60))
        if already:
            lines.append("")
            lines.append(tr("share.queue.already_present"))
            lines.extend(f"- {Path(path).name}" for path in already[:30])
            if len(already) > 30:
                lines.append(tr("share.queue.cards_omitted", count=len(already) - 30))
        if rejected:
            lines.append("")
            lines.append(tr("share.queue.not_added"))
            lines.extend(f"- {item}" for item in rejected[:30])
            if len(rejected) > 30:
                lines.append(tr("share.queue.items_omitted", count=len(rejected) - 30))
        lines.append("")
        lines.append(tr("share.queue.package_behavior"))
        _log_share_message(self, "\n".join(lines))
    return accepted, rejected


def _share_folder_card_validator(path: str):
    """Validate one PNG for folder drops without touching the GUI thread."""
    try:
        info = _detect_card_info(path)
    except Exception as exc:
        return False, tr("share.queue.reject.detect_failed", error=exc), {}
    if not getattr(info, "is_png", False):
        return False, tr("share.queue.reject.invalid_png"), {}
    if not getattr(info, "is_card", False):
        return False, getattr(info, "note", tr("share.queue.reject.not_card")) or tr("share.queue.reject.not_card"), {}
    card_type = str(getattr(info, "card_type", "") or "").strip().lower()
    if card_type not in _SHARE_ALLOWED_CARD_TYPES:
        label = str(getattr(info, "card_label", "") or card_type or tr("common.unknown"))
        return False, tr("share.queue.reject.not_shareable", type=label), {}
    return True, "", {"file_type": card_type}


def add_card_folders_to_share_queue(self, folders) -> None:
    """Scan dropped card folders asynchronously, then append valid cards."""
    folder_paths = [
        os.path.abspath(str(path))
        for path in folders or []
        if str(path or "").strip() and os.path.isdir(str(path))
    ]
    if not folder_paths or bool(getattr(self, "koi_share_card_folder_scan_active", False)):
        return

    dialog = CardFolderScanDialog(self)
    bridge = CardFolderScanBridge(self)
    thread = QThread(self)
    worker = CardFolderScanWorker(folder_paths, _share_folder_card_validator)
    worker.moveToThread(thread)
    operation_finished = False
    self.koi_share_card_folder_scan_active = True
    self.koi_share_card_folder_scan_dialog = dialog
    self.koi_share_card_folder_scan_bridge = bridge
    self.koi_share_card_folder_scan_thread = thread
    self.koi_share_card_folder_scan_worker = worker

    def finalize_operation() -> None:
        nonlocal operation_finished
        if operation_finished:
            return
        operation_finished = True
        dialog.mark_finished()
        dialog.close()
        if getattr(self, "koi_share_card_folder_scan_dialog", None) is dialog:
            self.koi_share_card_folder_scan_active = False
            self.koi_share_card_folder_scan_dialog = None
            self.koi_share_card_folder_scan_bridge = None
            self.koi_share_card_folder_scan_thread = None
            self.koi_share_card_folder_scan_worker = None

    def finish_scan(accepted, metadata, rejected, errors, cancelled) -> None:
        thread.quit()
        if cancelled:
            finalize_operation()
            return
        accepted_paths = list(accepted or [])
        if accepted_paths:
            add_cards_to_share_queue(
                self,
                accepted_paths,
                source_label=tr("share.queue.source.drop"),
                card_metadata=dict(metadata or {}),
            )
        if rejected:
            _log_share_message(
                self,
                tr("share.queue.rejected_report", message="\n".join(str(item) for item in list(rejected)[:30])),
            )
        if errors:
            _log_share_message(self, "\n".join(str(item) for item in errors[:20]))
        finalize_operation()

    def fail_scan(error: str) -> None:
        thread.quit()
        finalize_operation()
        QMessageBox.warning(
            self,
            tr("modrepo.card_folder_scan.title"),
            tr("modrepo.card_folder_scan.failed", value1=str(error or "")),
        )

    def cleanup_thread() -> None:
        bridge.deleteLater()
        thread.deleteLater()

    worker.progress.connect(dialog.update_progress, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(bridge.receive_finished, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(bridge.receive_failed, Qt.ConnectionType.QueuedConnection)
    bridge.scanFinished.connect(finish_scan)
    bridge.scanFailed.connect(fail_scan)
    dialog.cancelRequested.connect(worker.cancel, Qt.ConnectionType.DirectConnection)
    thread.started.connect(worker.run)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(bridge.receive_thread_finished, Qt.ConnectionType.QueuedConnection)
    bridge.scanThreadFinished.connect(cleanup_thread)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    thread.start()

def update_share_queue_status(self):
    paths = share_queue_paths(self)
    current = _current_card(self)
    label = getattr(self, "koi_share_queue_status", None)
    if label is not None:
        if hasattr(label, "set_status"):
            label.set_status(len(paths), Path(current).name if current else "")
        elif current:
            label.setText(tr("share.queue.current", count=tr("share.queue.count", count=len(paths)), name=Path(current).name))
        else:
            label.setText(tr("share.queue.count", count=len(paths)))
    refresh_share_organize_table(self)


def on_share_queue_cards_dropped(self, paths: list[str]):
    update_share_queue_status(self)
    text = [tr("share.queue.dropped", count=len(paths)), ""]
    text.extend(str(path) for path in paths)
    text.append("")
    text.append(tr("share.queue.package_behavior_detect"))
    _log_share_message(self, "\n".join(text))


def on_share_queue_cards_rejected(self, message: str):
    update_share_queue_status(self)
    _log_share_message(self, tr("share.queue.rejected_report", message=message))


def clear_share_queue(self):
    queue = getattr(self, "koi_share_queue", None)
    if queue is not None:
        queue.clear_queue()
    if hasattr(self, "koi_share_queue_card_metadata"):
        self.koi_share_queue_card_metadata.clear()
    update_share_queue_status(self)
    _log_share_message(self, tr("share.queue.cleared"))


def create_share_package_ui(
    self,
    *,
    force_folder_only: bool = False,
    package_layout_override: str | None = None,
    include_installed_override: bool | None = None,
    include_repo_override: bool | None = None,
    exclude_g_pack_override: bool | None = None,
    target_override: str | None = None,
    source_root_override: str | None = None,
    cards_override: list[str] | None = None,
    card_metadata_override: dict[str, dict[str, object]] | None = None,
    move_source_after_success: bool = False,
    skip_scene_cards: bool = False,
    strict_duplicate_check: bool = False,
    action_label: str | None = None,
):
    action_label = str(action_label or tr("share.package.generate"))
    cards = list(cards_override or share_queue_paths(self))
    if not cards:
        QMessageBox.information(self, tr("common.information"), tr("share.package.queue_empty"))
        return

    card_games: dict[str, str] = {}
    card_metadata: dict[str, dict[str, str]] = {}
    invalid: list[str] = []
    skipped_scene_card_paths: list[str] = []
    for card in cards:
        try:
            info = _detect_card_info(card)
            override_meta = {}
            if card_metadata_override:
                override_meta = (
                    card_metadata_override.get(str(Path(card)))
                    or card_metadata_override.get(str(Path(card)).lower())
                    or card_metadata_override.get(Path(card).name)
                    or {}
                )
            queued_meta = dict(override_meta or _share_queue_metadata_for_path(self, card))
            game = str(queued_meta.get("game") or "").strip().lower() or _game_from_card(self, card)
            card_type = str(queued_meta.get("file_type") or getattr(info, "card_type", "") or "").strip().lower()
            normalized_type = _share_organize_file_type(card_type)
            card_games[str(Path(card))] = game
            metadata = {
                "game": game,
                "gender": _share_export_gender_for_card(self, card, game, info),
                "file_type": card_type,
                "organize_file_type": normalized_type,
                "scene_author": str(queued_meta.get("scene_author") or "").strip()
                or (_share_scene_author_for_card(card, info) if normalized_type == "scene" else ""),
                "scene_timeline_present": bool(queued_meta.get("scene_timeline_present", False)),
                "scene_timeline_classification": str(
                    queued_meta.get("scene_timeline_classification") or "static"
                ),
                "organize_scene_by_timeline": bool(queued_meta.get("organize_scene_by_timeline", False)),
            }
            card_metadata[str(Path(card))] = metadata
            card_metadata[Path(card).name] = metadata
            if skip_scene_cards and normalized_type == "scene":
                skipped_scene_card_paths.append(card)
        except Exception as exc:
            invalid.append(tr("share.queue.reject.named", name=Path(card).name, reason=exc))
    if invalid:
        QMessageBox.warning(self, tr("share.package.invalid_cards_title"), tr("share.package.invalid_cards", items="\n".join(invalid[:12])))
        return
    if skipped_scene_card_paths:
        skipped_scene_keys = {str(Path(path)).lower() for path in skipped_scene_card_paths}
        cards = [card for card in cards if str(Path(card)).lower() not in skipped_scene_keys]
        skipped_scene_count = len(skipped_scene_card_paths)
        if not cards:
            message = tr("share.package.no_non_scene", count=skipped_scene_count)
            _log_share_message(self, tr("share.package.action_completed", action=action_label, message=message))
            QMessageBox.information(self, tr("common.completed"), message)
            return
        active_card_keys = {str(Path(card)).lower() for card in cards}
        card_games = {
            path: game
            for path, game in card_games.items()
            if str(Path(path)).lower() in active_card_keys
        }
    else:
        skipped_scene_count = 0

    include_installed = (
        bool(include_installed_override)
        if include_installed_override is not None
        else _checkbox_checked(self, "koi_share_include_installed", True)
    )
    include_repo = (
        bool(include_repo_override)
        if include_repo_override is not None
        else _checkbox_checked(self, "koi_share_include_repo", True)
    )
    exclude_g_pack = (
        bool(exclude_g_pack_override)
        if exclude_g_pack_override is not None
        else _checkbox_checked(self, "koi_share_exclude_g_pack", False)
    )
    g_pack_json = _g_pack_baseline_json_path(self) if exclude_g_pack else ""
    if exclude_g_pack and g_pack_json and hasattr(self, "koi_share_g_pack_json_line"):
        self.koi_share_g_pack_json_line.setText(_g_pack_baseline_display_text(g_pack_json))
    if exclude_g_pack and (not g_pack_json or (not is_builtin_guid_baseline_path(g_pack_json) and not Path(g_pack_json).is_file())):
        QMessageBox.warning(self, tr("share.gpack.missing_title"), tr("share.gpack.missing"))
        return
    kk_mods, repo = _paths_for_game(self, "kk")
    kks_mods, _repo2 = _paths_for_game(self, "kks")
    games = set(card_games.values())

    if not include_installed and not include_repo:
        ret = QMessageBox.question(
            self,
            tr("share.package.cards_only_title"),
            tr("share.package.cards_only_confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
    if include_repo and not repo and not include_installed:
        QMessageBox.warning(self, tr("share.package.path_missing_title"), tr("share.package.repo_missing"))
        return
    if include_installed and "kk" in games and not kk_mods and (not include_repo or not repo):
        QMessageBox.warning(self, tr("share.package.path_missing_title"), tr("share.package.game_mods_missing", game="KK"))
        return
    if include_installed and "kks" in games and not kks_mods and (not include_repo or not repo):
        QMessageBox.warning(self, tr("share.package.path_missing_title"), tr("share.package.game_mods_missing", game="KKS"))
        return

    package_layout = package_layout_override or _share_package_layout(self)
    folder_only = True if force_folder_only else _share_folder_only(self)
    reconcile_exclude_guids: set[str] = set()
    reconcile_exclude_label = ""
    if not force_folder_only:
        reconcile_exclude_guids, reconcile_exclude_label = _share_reconcile_exclude_guids(self)
    if len(cards) == 1:
        first = Path(cards[0])
        suffix = "_onion_organized" if force_folder_only else "_onion_share"
        default_name = first.with_name(f"{first.stem}{suffix}.zip")
    else:
        # i18n: ignore - canonical generated file names are kept stable for compatibility.
        prefix = "OnionProtocol_卡片整理" if force_folder_only else "OnionProtocol_卡片分享包"
        default_name = Path(cards[0]).with_name(f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip")
    if folder_only:
        if target_override:
            target = str(target_override)
        else:
            target = QFileDialog.getExistingDirectory(
                self,
                tr("share.organize.choose_output_folder") if force_folder_only else tr("share.package.choose_folder_output"),
                str(default_name.with_suffix("")),
            )
        if target:
            if force_folder_only and source_root_override:
                reason = _share_output_separation_block_reason(source_root_override, target)
                if reason:
                    QMessageBox.warning(self, tr("share.organize.unavailable"), reason)
                    return
            reason = _folder_only_block_reason(self, cards, target)
            if reason:
                QMessageBox.warning(self, tr("share.organize.unavailable") if force_folder_only else tr("share.package.folder_only_unavailable"), reason)
                return
    else:
        target, _ = QFileDialog.getSaveFileName(self, tr("share.package.save_title"), str(default_name), tr("share.file.zip_filter"))
    if not target:
        return
    request = {
        "cards": list(cards),
        "target": str(target),
        "game_mods_paths": {"kk": kk_mods, "kks": kks_mods},
        "repo": repo,
        "card_games": dict(card_games),
        "include_installed": include_installed,
        "include_repo": include_repo,
        "exclude_g_pack": exclude_g_pack,
        "g_pack_json": g_pack_json,
        "package_layout": package_layout,
        "folder_only": folder_only,
        "card_metadata": dict(card_metadata),
        "reconcile_exclude_guids": set(reconcile_exclude_guids),
        "reconcile_exclude_label": reconcile_exclude_label,
        "move_source_after_success": move_source_after_success,
        "skipped_scene_cards": skipped_scene_count,
        "strict_duplicate_check": strict_duplicate_check,
        "action_label": action_label,
    }
    worker = SharePackageBuildWorker(
        request,
        remove_source_cards_after_organize=_remove_source_cards_after_organize,
    )

    def finish_package(data) -> None:
        _set_share_organize_busy(self, False)
        payload = dict(data or {})
        result = payload.get("result")
        request = dict(payload.get("request") or {})
        moved_source_text = str(payload.get("moved_source_text") or "")
        move_errors = list(payload.get("move_errors") or [])
        cancelled = bool(payload.get("cancelled"))
        skipped_scene_cards = int(request.get("skipped_scene_cards", 0) or 0)
        skipped_scene_text = tr("share.organize.skip_scene_line", count=skipped_scene_cards) if skip_scene_cards else ""
        if result is None:
            message = str(payload.get("error") or tr("share.package.cancelled", action=action_label))
            _log_share_message(self, tr("share.package.cancelled_report", action=action_label, message=message))
            QMessageBox.information(self, tr("share.package.cancelled_title", action=action_label), message)
            return
        self.koi_share_last_output = result.package_path
        if move_errors and hasattr(self, "log"):
            self.log(tr("share.organize.move.failed", errors="\n".join(move_errors[:20])))
        if hasattr(self, "log"):
            reconcile_text = (
                tr("share.package.log.reconcile_excluded", count=len(result.excluded_reconcile_guids))
                if reconcile_exclude_label else ""
            )
            prefix = tr("share.package.log.cancelled_prefix") if cancelled else tr("share.package.log.completed_prefix", action=action_label)
            self.log(
                tr(
                    "share.package.log.result",
                    prefix=prefix,
                    path=result.package_path,
                    cards=len(cards),
                    mods=len(result.included_mods),
                    baseline=len(result.excluded_baseline_guids),
                    missing=len(result.missing_guids),
                    reconcile=reconcile_text,
                    moved=moved_source_text,
                    scenes=skipped_scene_text,
                    report=result.report_text,
                )
            )
        reconcile_done_text = (
            tr("share.package.reconcile_done", label=reconcile_exclude_label, count=len(result.excluded_reconcile_guids))
            if reconcile_exclude_label else ""
        )
        collision_text = tr(
            "share.organize.collision_summary",
            renamed=int(getattr(result, "collision_renamed", 0) or 0),
            same_size=int(getattr(result, "collision_skipped_same_size", 0) or 0),
            same_hash=int(getattr(result, "collision_skipped_same_hash", 0) or 0),
        )
        if int(getattr(result, "collision_hash_errors", 0) or 0):
            collision_text += tr("share.organize.hash_error_summary", count=int(getattr(result, "collision_hash_errors", 0) or 0))
        if cancelled:
            QMessageBox.information(self, tr("share.package.cancelled_title", action=action_label), tr("share.package.incomplete", path=result.package_path, moved=moved_source_text, scenes=skipped_scene_text, collisions=collision_text))
        else:
            QMessageBox.information(self, tr("common.completed"), tr("share.package.completed", action=action_label, path=result.package_path, reconcile=reconcile_done_text, moved=moved_source_text, scenes=skipped_scene_text, collisions=collision_text))

    progress = _share_organize_progress_dialog(self, action_label, tr("share.package.preparing", action=action_label), max(len(cards), 1) + 2)
    _start_share_organize_worker(self, worker, progress, finish_package, tr("share.package.failed_title", action=action_label))


def choose_share_import_package_file(self) -> None:
    package, _ = QFileDialog.getOpenFileName(
        self,
        tr("share.import.choose_package_title"),
        "",
        tr("share.import.package_filter"),
    )
    if package:
        _set_share_import_package(self, package)


def choose_share_import_package_folder(self) -> None:
    folder = QFileDialog.getExistingDirectory(self, tr("share.import.choose_folder_title"), "")
    if folder:
        _set_share_import_package(self, folder)


def choose_share_import_target_folder(self) -> None:
    folder = QFileDialog.getExistingDirectory(self, tr("share.import.choose_target_title"), "")
    if not folder:
        return
    self.koi_share_import_target_folder = folder
    line = getattr(self, "koi_share_import_target_folder_line", None)
    if line is not None:
        line.setText(folder)
    preview_share_import_package(self)


def create_share_import_preview_widget(parent=None):
    preview = ShareCardQueueWidget(parent)
    preview.preview_items_removable = False
    preview.setAcceptDrops(False)
    preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    preview.setMinimumHeight(220)
    preview.setMaximumHeight(320)
    preview.setViewportMargins(0, 0, 0, 6)
    preview.set_placeholder_text(tr("share.import.preview_placeholder"))
    return preview


def _set_share_import_package(self, package: str) -> None:
    _clear_share_import_cache(self)
    self.koi_share_import_package = str(package or "")
    line = getattr(self, "koi_share_import_package_line", None)
    if line is not None:
        line.setText(self.koi_share_import_package)
    preview_share_import_package(self)


def _clear_share_import_cache(self) -> None:
    cache = getattr(self, "koi_share_import_cache", None)
    if isinstance(cache, dict):
        temp_holder = cache.get("temp_holder")
        if temp_holder is not None:
            try:
                temp_holder.cleanup()
            except Exception:
                pass
    self.koi_share_import_cache = None


def _selected_share_import_package(self) -> str:
    line = getattr(self, "koi_share_import_package_line", None)
    value = str(line.text() if line is not None else getattr(self, "koi_share_import_package", "") or "").strip()
    return value


def _selected_share_import_target_mode(self) -> str:
    combo = getattr(self, "koi_share_import_target_combo", None)
    if combo is None:
        return "folder"
    return str(combo.currentData() or "folder")


def _selected_share_import_target_folder(self) -> str:
    line = getattr(self, "koi_share_import_target_folder_line", None)
    return str(line.text() if line is not None else getattr(self, "koi_share_import_target_folder", "") or "").strip()


def _share_import_selected_parts(self) -> tuple[bool, bool]:
    cards_check = getattr(self, "koi_share_import_cards_check", None)
    mods_check = getattr(self, "koi_share_import_mods_check", None)
    include_cards = cards_check.isChecked() if cards_check is not None else True
    include_mods = mods_check.isChecked() if mods_check is not None else True
    return bool(include_cards), bool(include_mods)


def _share_import_package_cache_key(package: str | Path) -> tuple[str, int, int]:
    path = Path(package)
    try:
        stat = path.stat()
        return (str(path.resolve(strict=False)), int(stat.st_mtime_ns), int(stat.st_size))
    except Exception:
        return (str(path), 0, 0)


def _share_import_base(self, package: str | Path) -> dict:
    key = _share_import_package_cache_key(package)
    cache = getattr(self, "koi_share_import_cache", None)
    if isinstance(cache, dict) and cache.get("key") == key:
        return cache

    _clear_share_import_cache(self)
    root, temp_holder = _share_import_extract_package(package)
    cards, mods = _share_import_collect_files(root)
    share_info = _share_import_load_info(root)

    card_records: list[dict[str, object]] = []
    skipped_detect: list[str] = []
    for card in cards:
        try:
            info = detect_card(card, use_optional_kkloader=False)
        except TypeError:
            info = detect_card(card)
        except Exception as exc:
            skipped_detect.append(tr("share.import.detect_failed", name=card.name, error=exc))
            continue
        if not getattr(info, "is_card", False):
            skipped_detect.append(tr("share.import.not_card", name=card.name))
            continue
        imported_meta = _share_import_meta_for_card(root, card, share_info)
        try:
            rel = card.relative_to(root)
            rel_parts = rel.parts
        except Exception:
            rel = Path(card.name)
            rel_parts = rel.parts
        card_records.append({
            "card": card,
            "info": info,
            "meta": imported_meta,
            "rel": rel,
            "rel_parts": rel_parts,
        })
    detected_cards = [
        record["card"]
        for record in card_records
        if isinstance(record.get("card"), Path)
    ]

    cache = {
        "key": key,
        "package": str(package),
        "root": root,
        "temp_holder": temp_holder,
        "candidate_cards": cards,
        "cards": detected_cards,
        "mods": mods,
        "share_info": share_info,
        "card_records": card_records,
        "skipped_detect": skipped_detect,
    }
    self.koi_share_import_cache = cache
    return cache


def _share_import_build_plan(
    self,
    package: str | Path,
    *,
    target_mode: str = "folder",
    target_folder: str = "",
    include_cards: bool = True,
    include_mods: bool = True,
):
    base = _share_import_base(self, package)
    root = Path(base.get("root"))
    cards = list(base.get("cards") or [])
    mods = list(base.get("mods") or [])

    card_plan: list[tuple[Path, Path | None, str]] = []
    folder_games: dict[str, str] = {}
    skipped_cards: list[str] = list(base.get("skipped_detect") or [])
    games: set[str] = set()
    folder_base = Path(target_folder) if str(target_folder or "").strip() else None

    for record in base.get("card_records") or []:
        card = record.get("card")
        info = record.get("info")
        imported_meta = record.get("meta") or {}
        rel = record.get("rel") or Path(getattr(card, "name", ""))
        rel_parts = record.get("rel_parts") or ()
        if not isinstance(card, Path):
            continue
        target, game, reason = _share_import_target_for_card(self, card, info, imported_meta)
        if game in {"kk", "kks"}:
            games.add(game)
        if len(rel_parts) >= 3 and rel_parts[1].lower() == "card" and game in {"kk", "kks"}:
            folder_games[str(rel_parts[0])] = game
        if not include_cards:
            continue
        if target_mode == "folder":
            card_plan.append((card, folder_base / rel.parent if folder_base is not None else None, game))
        elif target is None:
            skipped_cards.append(tr("share.queue.reject.named", name=card.name, reason=reason))
        else:
            card_plan.append((card, target, game))

    mod_plan: list[tuple[Path, Path | None]] = []
    skipped_mods: list[str] = []
    missing_mod_targets: list[str] = []
    mod_targets: list[Path] = []
    if include_mods:
        if target_mode == "folder":
            for mod in mods:
                try:
                    rel = mod.relative_to(root)
                except Exception:
                    rel = Path("mods") / mod.name
                mod_plan.append((mod, folder_base / rel.parent if folder_base is not None else None))
            if folder_base is not None:
                mod_targets = [folder_base]
        else:
            mod_target_map, missing_mod_targets = _share_import_mod_target_map(self, games)
            mod_targets = list(mod_target_map.values())
            for mod in mods:
                try:
                    rel_parts = mod.relative_to(root).parts
                except Exception:
                    rel_parts = ()
                candidate_targets: list[Path] = []
                rel_folded = [str(part).casefold() for part in rel_parts]
                # A Mod placed in the cleanup output's shared ``Mod`` folder,
                # or in a manually chosen author/package folder, is shared by
                # every game represented by the detected cards. Explicit KK /
                # KKS scopes remain restricted to that game's Mods directory.
                explicit_game = ""
                if any(part in {"kks", "sunshine", "ks", "kksmod", "kksmods"} for part in rel_folded):
                    explicit_game = "kks"
                elif any(part in {"kk", "koikatu", "koikatsu", "kkmod", "kkmods"} for part in rel_folded):
                    explicit_game = "kk"
                if explicit_game in mod_target_map:
                    candidate_targets = [mod_target_map[explicit_game]]
                elif rel_parts and rel_folded[0] in {"mods", "mod", "zipmods", "zipmod", "共享", "shared", "通用"}:
                    candidate_targets = list(mod_target_map.values())
                elif len(rel_parts) >= 3 and rel_folded[1] in {"mods", "mod", "zipmods", "zipmod"}:
                    game = folder_games.get(str(rel_parts[0]), "")
                    if game in mod_target_map:
                        candidate_targets = [mod_target_map[game]]
                elif mod_target_map:
                    # Arbitrary extracted folders (for example
                    # ``人物卡orMOD`` or an author's name) contain shared KK /
                    # KKS Mods. Use the card-derived games rather than
                    # requiring a literal ``Mods`` directory.
                    candidate_targets = list(mod_target_map.values())
                if not candidate_targets:
                    skipped_mods.append(tr("share.import.mod_target_unknown", name=mod.name))
                    continue
                for target in candidate_targets:
                    mod_plan.append((mod, target))

    return {
        "package": str(package),
        "root": root,
        "temp_holder": None,
        "cards": cards,
        "mods": mods,
        "share_info": base.get("share_info") or {},
        "card_plan": card_plan,
        "mod_plan": mod_plan,
        "skipped_cards": skipped_cards,
        "skipped_mods": skipped_mods,
        "missing_mod_targets": missing_mod_targets,
        "mod_targets": mod_targets,
        "games": games,
        "target_mode": target_mode,
        "target_folder": str(target_folder or ""),
        "include_cards": include_cards,
        "include_mods": include_mods,
    }


def _share_import_plan_text(plan: dict, *, preview: bool = True) -> str:
    target_mode = str(plan.get("target_mode") or "folder")
    card_plan = plan.get("card_plan") or []
    mod_plan = plan.get("mod_plan") or []
    games = plan.get("games") or set()
    lines = [
        tr("share.import.plan.preview_title") if preview else tr("share.import.plan.import_title"),
        "=" * 42,
        tr("share.import.plan.source", value=plan.get("package")),
        tr("share.import.plan.target", value=tr("share.import.target_folder_short") if target_mode == "folder" else tr("share.import.target_game_short")),
        tr("share.import.plan.detected_cards", count=len(plan.get("cards") or [])),
        tr("share.import.plan.card_count", count=len(card_plan)),
        tr("share.import.plan.mod_count", count=len(plan.get("mods") or [])),
        tr("share.import.plan.mod_items", count=len(mod_plan)),
        tr("share.import.plan.games", value=", ".join(sorted(g.upper() for g in games)) or "-"),
        "",
        tr("share.import.plan.rule"),
    ]
    if target_mode == "folder" and not str(plan.get("target_folder") or "").strip():
        lines.extend(["", tr("share.import.plan.choose_folder_hint")])

    lines.extend(["", tr("share.import.plan.card_targets")])
    if card_plan:
        for card, target, game in card_plan[:12]:
            target_text = str(target) if target is not None else tr("share.import.plan.pending_folder")
            game_text = game.upper() if game in {"kk", "kks"} else "-"
            lines.append(f"- {card.name} -> {game_text}：{target_text}")
        if len(card_plan) > 12:
            lines.append(tr("share.import.plan.cards_omitted", count=len(card_plan) - 12))
    else:
        lines.append(tr("share.import.plan.none"))

    lines.extend(["", tr("share.import.plan.mod_targets")])
    if mod_plan:
        shown: set[str] = set()
        for mod, target in mod_plan[:16]:
            target_text = str(target) if target is not None else tr("share.import.plan.pending_folder")
            line = f"- {mod.name} -> {target_text}"
            if line in shown:
                continue
            shown.add(line)
            lines.append(line)
        if len(mod_plan) > 16:
            lines.append(tr("share.import.plan.items_omitted", count=len(mod_plan) - 16))
    else:
        lines.append(tr("share.import.plan.none"))

    skipped_cards = plan.get("skipped_cards") or []
    skipped_mods = plan.get("skipped_mods") or []
    missing_mod_targets = plan.get("missing_mod_targets") or []
    if skipped_cards:
        lines.extend(["", tr("share.import.plan.skip_cards", count=len(skipped_cards))])
        lines.extend(f"- {item}" for item in skipped_cards[:12])
    if skipped_mods:
        lines.extend(["", tr("share.import.plan.skip_mods", count=len(skipped_mods))])
        lines.extend(f"- {item}" for item in skipped_mods[:12])
    if missing_mod_targets:
        lines.extend(["", tr("share.import.plan.mod_path_issues")])
        lines.extend(f"- {item}" for item in missing_mod_targets)
    return "\n".join(lines)


def _refresh_share_import_card_preview(self, cards: list[Path] | None = None) -> None:
    preview = getattr(self, "koi_share_import_card_preview", None)
    if preview is None:
        return
    try:
        preview.clear_queue()
        for card in cards or []:
            preview.add_queue_path(str(card))
        preview.ensure_placeholder()
        if hasattr(preview, "refresh_deferred_layout"):
            preview.refresh_deferred_layout()
    except RuntimeError:
        pass


def preview_share_import_package(self) -> None:
    package = _selected_share_import_package(self)
    report = getattr(self, "koi_share_import_preview_report", None)
    if not package:
        if report is not None:
            report.clear()
        _refresh_share_import_card_preview(self, [])
        return
    include_cards, include_mods = _share_import_selected_parts(self)
    temp_holder = None
    try:
        plan = _share_import_build_plan(
            self,
            package,
            target_mode=_selected_share_import_target_mode(self),
            target_folder=_selected_share_import_target_folder(self),
            include_cards=include_cards,
            include_mods=include_mods,
        )
        temp_holder = plan.get("temp_holder")
        text = _share_import_plan_text(plan, preview=True)
        _refresh_share_import_card_preview(self, plan.get("cards") or [])
        if report is not None:
            report.setPlainText(text)
    except zipfile.BadZipFile:
        _refresh_share_import_card_preview(self, [])
        if report is not None:
            report.setPlainText(tr("share.import.preview_bad_zip"))
    except Exception as exc:
        _refresh_share_import_card_preview(self, [])
        if report is not None:
            report.setPlainText(tr("share.import.preview_failed", error=exc))
    finally:
        if temp_holder is not None:
            temp_holder.cleanup()


def import_or_restore_share_package(self):
    package = _selected_share_import_package(self)
    if not package:
        choose_share_import_package_file(self)
        package = _selected_share_import_package(self)
        if not package:
            return
    target_mode = _selected_share_import_target_mode(self)
    target_folder = _selected_share_import_target_folder(self)
    include_cards, include_mods = _share_import_selected_parts(self)
    if not include_cards and not include_mods:
        QMessageBox.information(self, tr("common.information"), tr("share.import.select_part"))
        return
    if target_mode == "folder" and not target_folder:
        QMessageBox.information(self, tr("common.information"), tr("share.import.choose_folder_first"))
        return

    temp_holder = None
    try:
        plan = _share_import_build_plan(
            self,
            package,
            target_mode=target_mode,
            target_folder=target_folder,
            include_cards=include_cards,
            include_mods=include_mods,
        )
        temp_holder = plan.get("temp_holder")
        card_plan = plan.get("card_plan") or []
        mod_plan = plan.get("mod_plan") or []
        skipped_cards = plan.get("skipped_cards") or []
        skipped_mods = plan.get("skipped_mods") or []
        if not card_plan and not mod_plan:
            QMessageBox.warning(self, tr("share.import.unavailable_title"), _share_import_plan_text(plan, preview=False))
            return

        ret = QMessageBox.question(
            self,
            tr("share.import.confirm_title"),
            tr("share.import.confirm", plan=_share_import_plan_text(plan, preview=False)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        copied_cards = skipped_existing_cards = copied_mods = skipped_existing_mods = 0
        errors: list[str] = []
        for card, target, _game in card_plan:
            if target is None:
                errors.append(tr("share.import.target_missing", name=card.name))
                continue
            status, detail = _share_copy_skip_existing(card, target)
            if status == "copied":
                copied_cards += 1
            elif status == "skipped":
                skipped_existing_cards += 1
            else:
                errors.append(detail)
        seen_mod_targets: set[tuple[str, str]] = set()
        for mod, target in mod_plan:
            if target is None:
                errors.append(tr("share.import.target_missing", name=mod.name))
                continue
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
            tr("share.import.completed_title"),
            "=" * 42,
            tr("share.import.plan.source", value=package),
            tr("share.import.result.cards_copied", count=copied_cards),
            tr("share.import.result.cards_existing", count=skipped_existing_cards),
            tr("share.import.result.mods_copied", count=copied_mods),
            tr("share.import.result.mods_existing", count=skipped_existing_mods),
            tr("share.import.result.cards_skipped", count=len(skipped_cards)),
            tr("share.import.result.mods_skipped", count=len(skipped_mods)),
            tr("share.import.result.errors", count=len(errors)),
        ]
        if skipped_cards:
            report.extend(["", tr("share.import.result.skipped_cards")])
            report.extend(f"- {item}" for item in skipped_cards[:30])
        if skipped_mods:
            report.extend(["", tr("share.import.result.skipped_mods")])
            report.extend(f"- {item}" for item in skipped_mods[:30])
        if errors:
            report.extend(["", tr("share.import.result.error_section")])
            report.extend(f"- {item}" for item in errors[:30])
        text = "\n".join(report)
        if hasattr(self, "log"):
            self.log(tr("share.log.organize_import", message=text))
        if target_mode == "folder" and target_folder:
            self.koi_share_last_output = target_folder
        QMessageBox.information(self, tr("share.import.completed_title"), text)
    except zipfile.BadZipFile:
        QMessageBox.warning(self, tr("share.import.unavailable_title"), tr("share.import.bad_zip"))
    except Exception as exc:
        QMessageBox.warning(self, tr("share.import.failed_title"), str(exc))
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
