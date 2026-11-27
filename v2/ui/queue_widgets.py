

from app.i18n import tr
import os
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QPushButton, QLabel, QHBoxLayout, QVBoxLayout,
    QListWidget, QListWidgetItem, QAbstractItemView
)
from PySide6.QtCore import Qt, Signal, QRectF, QSize
from PySide6.QtGui import QPainter, QColor, QPixmap
from app.icon_resources import icon_exists, normalize_resource_path

try:
    from PySide6.QtSvg import QSvgRenderer
except Exception:
    QSvgRenderer = None

class QueueRemoveButton(QPushButton):
    """队列项左侧删除按钮。

    使用自绘，避免不同 Qt / 字体环境下文本基线导致 × 不居中的问题。
    """
    def __init__(self, parent=None, icon_path="", button_size=22, icon_size=20):
        super().__init__(parent)
        self.setObjectName("QueueRemoveButton")
        self.setFixedSize(button_size, button_size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr("ui.init.text_21c0345508"))
        self.setText("")
        self.icon_path = normalize_resource_path(icon_path)
        self.icon_size = int(icon_size)

    def _tinted_icon(self, color: QColor, size: int) -> QPixmap:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        if not self.icon_path or not icon_exists(self.icon_path):
            return pixmap

        painter = QPainter(pixmap)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if QSvgRenderer is not None:
                renderer = QSvgRenderer(self.icon_path)
                renderer.render(painter)
            else:
                raw = QPixmap(self.icon_path).scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap((size - raw.width()) // 2, (size - raw.height()) // 2, raw)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), color)
        finally:
            painter.end()
        return pixmap

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)

            if self.icon_path:
                if self.isDown():
                    icon_color = QColor("#fecaca")
                elif self.underMouse():
                    icon_color = QColor("#ffffff")
                else:
                    icon_color = QColor("#fca5a5")
                icon = self._tinted_icon(icon_color, self.icon_size)
                icon_x = (self.width() - icon.width()) // 2
                icon_y = (self.height() - icon.height()) // 2
                painter.drawPixmap(icon_x, icon_y, icon)
            else:
                if self.isDown():
                    bg = QColor("#b91c1c")
                    border = QColor("#fecaca")
                elif self.underMouse():
                    bg = QColor("#ef4444")
                    border = QColor("#fca5a5")
                else:
                    bg = QColor(248, 113, 113, 42)
                    border = QColor(248, 113, 113, 96)

                painter.setBrush(bg)
                painter.setPen(border)
                painter.drawEllipse(rect)

                font = self.font()
                font.setPointSize(13)
                font.setBold(True)
                painter.setFont(font)
                icon_color = QColor("#ffffff") if self.underMouse() or self.isDown() else QColor("#fca5a5")
                painter.setPen(icon_color)
                painter.drawText(rect, Qt.AlignCenter, "×")
        finally:
            painter.end()

class QueueItemWidget(QWidget):
    """文件队列单项：鼠标悬停时在左侧显示删除按钮。"""
    removeClicked = Signal()

    def __init__(
        self,
        path_text,
        parent=None,
        remove_icon_path="",
        row_height=32,
        contents_margins=(4, 3, 6, 3),
        row_spacing=7,
        remove_button_size=22,
        remove_icon_size=20,
    ):
        super().__init__(parent)
        self.path_text = str(path_text)
        self.setObjectName("QueueItemRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self.setFixedHeight(row_height)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(*contents_margins)
        layout.setSpacing(row_spacing)

        self.btn_remove = QueueRemoveButton(
            self,
            icon_path=remove_icon_path,
            button_size=remove_button_size,
            icon_size=remove_icon_size,
        )
        self.btn_remove.setVisible(False)
        self.btn_remove.clicked.connect(self.removeClicked.emit)
        layout.addWidget(self.btn_remove, 0, Qt.AlignVCenter)

        self.label = QLabel(self.path_text)
        self.label.setObjectName("QueueItemText")
        self.label.setToolTip(self.path_text)
        self.label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.label.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.label, 1, Qt.AlignVCenter)

    def enterEvent(self, event):
        self.btn_remove.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.btn_remove.setVisible(False)
        super().leaveEvent(event)

class QueuePlaceholderWidget(QWidget):
    """文件队列空状态提示。使用自定义组件，避免 QListWidget::item 样式把提示文字吞掉。"""
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setObjectName("QueuePlaceholderRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(4)

        self.label = QLabel(str(text or ""))
        self.label.setObjectName("QueuePlaceholderText")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addStretch(1)
        layout.addWidget(self.label)
        layout.addStretch(1)

class DropListWidget(QListWidget):
    PLACEHOLDER_MARK = "__queue_placeholder__"
    FOLDER_DROP_ROOT_ROLE = int(Qt.ItemDataRole.UserRole) + 1
    queueChanged = Signal()
    folderScanFinished = Signal(int, int, str)

    def __init__(self, parent=None, is_dir_only=False, placeholder_text=""):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(132)
        self.setSpacing(2)
        self.is_dir_only = is_dir_only
        self.placeholder_text = placeholder_text
        self.remove_icon_path = ""
        self.queue_item_row_height = 32
        self.queue_item_size_hint_height = 36
        self.queue_item_margins = (4, 3, 6, 3)
        self.queue_item_spacing = 7
        self.queue_remove_button_size = 22
        self.queue_remove_icon_size = 20
        self.use_item_widgets = True
        self.accept_folder_drop = False
        self.folder_scan_recursive = True
        self.folder_scan_filter = None
        self.filter_direct_files = True
        self.drop_paths_handler = None
        self.folder_drop_handler = None
        if placeholder_text:
            self.ensure_placeholder()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_placeholder_geometry()

    def _is_placeholder_item(self, item):
        return bool(item) and item.data(Qt.UserRole) == self.PLACEHOLDER_MARK

    def _real_items(self):
        return [
            self.item(i)
            for i in range(self.count())
            if not self._is_placeholder_item(self.item(i))
        ]

    def real_count(self):
        return len(self._real_items())

    def set_folder_drop_scan(self, enabled, recursive=True, file_filter=None, filter_direct_files=True):
        self.accept_folder_drop = bool(enabled)
        self.folder_scan_recursive = bool(recursive)
        self.folder_scan_filter = file_filter
        self.filter_direct_files = bool(filter_direct_files)

    def set_drop_paths_handler(self, handler):
        self.drop_paths_handler = handler if callable(handler) else None

    def set_folder_drop_handler(self, handler):
        """Handle folders asynchronously instead of scanning them in dropEvent."""
        self.folder_drop_handler = handler if callable(handler) else None

    def should_accept_dropped_file(self, file_path):
        if self.is_dir_only and not os.path.isdir(file_path):
            return False
        if not self.is_dir_only and not os.path.isfile(file_path):
            return False
        if (
            self.filter_direct_files
            and self.folder_scan_filter
            and not self.drop_paths_handler
            and not self.folder_scan_filter(file_path)
        ):
            return False
        return True

    def set_placeholder_text(self, text):
        self.placeholder_text = str(text or "")
        self.ensure_placeholder()

    def set_remove_icon_path(self, icon_path):
        self.remove_icon_path = str(icon_path or "")

    def set_compact_queue_items(self):
        self.queue_item_row_height = 20
        self.queue_item_size_hint_height = 22
        self.queue_item_margins = (3, 1, 5, 1)
        self.queue_item_spacing = 4
        self.queue_remove_button_size = 18
        self.queue_remove_icon_size = 18
        self.setSpacing(1)

    def set_fast_plain_queue_items(self):
        self.queue_item_row_height = 26
        self.queue_item_size_hint_height = 28
        self.queue_item_margins = (3, 2, 5, 2)
        self.queue_item_spacing = 4
        self.queue_remove_button_size = 18
        self.queue_remove_icon_size = 18
        self.setSpacing(1)
        self.use_item_widgets = False
        self.setObjectName("FastPlainQueue")
        self.setUniformItemSizes(True)

    def ensure_placeholder(self):
        if not self.placeholder_text:
            return
        has_real = bool(self._real_items())
        # 移除多余占位项。
        for i in reversed(range(self.count())):
            item = self.item(i)
            if self._is_placeholder_item(item) and (has_real or i > 0):
                self.takeItem(i)
        if not has_real and self.count() == 0:
            # QListWidgetItem 本体不绘制文字，空状态提示由 QueuePlaceholderWidget 负责显示。
            # 这样不会被全局 QListWidget::item 的透明文字样式影响。
            item = QListWidgetItem("")
            item.setData(Qt.UserRole, self.PLACEHOLDER_MARK)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setSizeHint(self.placeholder_size_hint())
            self.addItem(item)
            self.setItemWidget(item, QueuePlaceholderWidget(self.placeholder_text, self))
        self.refresh_placeholder_geometry()

    def placeholder_size_hint(self):
        height = max(82, min(118, self.viewport().height() - 18))
        return QSize(0, height)

    def refresh_placeholder_geometry(self):
        if not self.placeholder_text:
            return
        for i in range(self.count()):
            item = self.item(i)
            if not self._is_placeholder_item(item):
                continue
            item.setSizeHint(self.placeholder_size_hint())
            widget = self.itemWidget(item)
            if widget is not None:
                widget.updateGeometry()
                widget.update()
            self.viewport().update()
            break

    def remove_placeholder(self):
        for i in reversed(range(self.count())):
            item = self.item(i)
            if self._is_placeholder_item(item):
                self.takeItem(i)

    def _existing_path_set(self):
        return {
            os.path.normpath(str(item.data(Qt.UserRole)))
            for item in self._real_items()
        }

    def add_queue_path(self, file_path, emit_changed=True, source_root=""):
        file_path = os.path.normpath(str(file_path))
        existing = self._existing_path_set()
        if file_path in existing:
            return False

        self.remove_placeholder()
        self._append_queue_item(file_path, source_root=source_root)
        if emit_changed:
            self.queueChanged.emit()
        return True

    def _append_queue_item(self, file_path, source_root=""):
        # QListWidgetItem 自身不显示文字，只保存真实路径。
        # 文字交给 QueueItemWidget 绘制，避免委托文本和自定义行组件叠在一起产生“虚影”。
        item = QListWidgetItem("" if self.use_item_widgets else file_path)
        item.setData(Qt.UserRole, file_path)
        item.setData(self.FOLDER_DROP_ROOT_ROLE, os.path.normpath(str(source_root)) if source_root else "")
        item.setToolTip(file_path)
        item.setSizeHint(QSize(0, self.queue_item_size_hint_height))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.addItem(item)

        if not self.use_item_widgets:
            return

        row_widget = QueueItemWidget(
            file_path,
            self,
            remove_icon_path=self.remove_icon_path,
            row_height=self.queue_item_row_height,
            contents_margins=self.queue_item_margins,
            row_spacing=self.queue_item_spacing,
            remove_button_size=self.queue_remove_button_size,
            remove_icon_size=self.queue_remove_icon_size,
        )
        row_widget.removeClicked.connect(lambda item=item: self.remove_queue_item(item))
        self.setItemWidget(item, row_widget)

    def add_queue_paths(self, paths, source_root=""):
        added = 0
        existing = self._existing_path_set()
        pending = []
        for path in paths:
            file_path = os.path.normpath(str(path))
            if file_path in existing:
                continue
            existing.add(file_path)
            pending.append(file_path)
        if not pending:
            return 0
        added = self.append_prepared_queue_paths(pending, emit_changed=False, source_root=source_root)
        self.queueChanged.emit()
        return added

    def append_prepared_queue_paths(self, paths, *, emit_changed=True, source_root=""):
        """Append normalized, deduplicated paths prepared by a caller.

        Large folder imports use this in small GUI-thread batches.  The fast
        plain queue takes the native bulk insertion path to avoid constructing
        tens of thousands of rows one by one.
        """
        prepared = [os.path.normpath(str(path)) for path in paths if str(path or "").strip()]
        if not prepared:
            return 0

        self.remove_placeholder()
        normalized_source_root = os.path.normpath(str(source_root)) if source_root else ""
        old_updates = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        try:
            if not self.use_item_widgets:
                start_row = self.count()
                self.addItems(prepared)
                for offset, file_path in enumerate(prepared):
                    item = self.item(start_row + offset)
                    item.setData(Qt.UserRole, file_path)
                    item.setData(self.FOLDER_DROP_ROOT_ROLE, normalized_source_root)
                    item.setToolTip(file_path)
                    item.setSizeHint(QSize(0, self.queue_item_size_hint_height))
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            else:
                for file_path in prepared:
                    self._append_queue_item(file_path, source_root=normalized_source_root)
        finally:
            self.setUpdatesEnabled(old_updates)
            if old_updates:
                self.viewport().update()
        if emit_changed:
            self.queueChanged.emit()
        return len(prepared)

    def folder_drop_relative_parent_map(self):
        """返回从文件夹拖入的文件及其相对父目录，供输出层级复刻使用。"""
        relative_parents = {}
        for item in self._real_items():
            file_path = str(item.data(Qt.UserRole) or "").strip()
            source_root = str(item.data(self.FOLDER_DROP_ROOT_ROLE) or "").strip()
            if not file_path or not source_root:
                continue
            try:
                relative_parent = Path(file_path).parent.relative_to(Path(source_root))
            except (OSError, ValueError):
                continue
            relative_parents[os.path.normpath(file_path)] = str(relative_parent)
        return relative_parents

    def remove_queue_item(self, item):
        row = self.row(item)
        if row >= 0:
            self.takeItem(row)
            self.ensure_placeholder()
            self.queueChanged.emit()

    def clear_queue(self):
        self.clear()
        self.ensure_placeholder()
        self.queueChanged.emit()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
            added = 0
            scanned = 0
            folder_count = 0
            last_folder = ""
            pending_paths = []
            pending_folders = []
            for url in event.mimeData().urls():
                file_path = url.toLocalFile()
                if os.path.isdir(file_path):
                    last_folder = file_path
                    if self.is_dir_only:
                        if self.drop_paths_handler:
                            pending_paths.append(file_path)
                        else:
                            if self.add_queue_path(file_path):
                                added += 1
                    elif self.accept_folder_drop:
                        folder_count += 1
                        if self.folder_drop_handler:
                            pending_folders.append(file_path)
                        else:
                            candidates = self.scan_folder_drop_candidates(file_path)
                            scanned += len(candidates)
                            if self.drop_paths_handler:
                                pending_paths.extend(candidates)
                            else:
                                added += self.add_queue_paths(candidates, source_root=file_path)
                    continue
                if not self.should_accept_dropped_file(file_path):
                    continue
                if self.drop_paths_handler:
                    pending_paths.append(file_path)
                elif self.add_queue_path(file_path):
                    added += 1
            if self.drop_paths_handler and pending_paths:
                before = self.real_count()
                self.drop_paths_handler(pending_paths)
                added += max(0, self.real_count() - before)
            if self.folder_drop_handler and pending_folders:
                self.folder_drop_handler(pending_folders)
            self.ensure_placeholder()
            if folder_count and not self.folder_drop_handler:
                self.folderScanFinished.emit(added, scanned, os.path.normpath(last_folder))
        else:
            event.ignore()

    def scan_folder_drop_candidates(self, folder_path):
        root = Path(folder_path)
        if not root.is_dir():
            return []
        iterator = root.rglob("*") if self.folder_scan_recursive else root.glob("*")
        candidates = []
        for path in iterator:
            try:
                if not path.is_file():
                    continue
                if self.folder_scan_filter and not self.folder_scan_filter(path):
                    continue
                candidates.append(str(path))
            except Exception:
                continue
        return sorted(candidates, key=lambda item: item.lower())
