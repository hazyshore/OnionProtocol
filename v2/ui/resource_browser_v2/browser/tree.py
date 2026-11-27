# 卡片浏览器树控件：定制目录树和标签树的绘制与交互。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QByteArray, QEasingCurve, QModelIndex, QMimeData, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFontMetrics, QIcon, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QAbstractItemView, QGraphicsOpacityEffect, QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip, QTreeView

from ui.resource_browser_v2.browser.models import (
    _TREE_BG_COLOR_ROLE,
    _TREE_COUNT_ROLE,
    _TREE_FAVORITE_ROLE,
    _TREE_FILTER_ROLE,
    _TREE_KIND_ROLE,
    _TREE_TEXT_COLOR_ROLE,
)
from ui.floating_scrollbars import RoundedOverlayScrollBar
from ui.resource_browser_v2.browser.widget_helpers import (
    _paint_arrow_triangle,
    _paint_folder_outline,
    _paint_tinted_icon,
    _tree_index_depth,
    _tree_index_key,
)


_FOLDER_ADD_ACTION_TEXT = tr("card_browser.module.text_46de1eafc1")


# 这个类块封装资源文件夹树视图，集中维护浏览器 UI 核心的状态和回调。
class ResourceFolderTreeView(QTreeView):
    folderAddRequested = Signal()
    folderBackgroundColorRequested = Signal(str)
    folderDropRequested = Signal(list, str, bool)
    folderMoveRequested = Signal(str, str)
    folderCopyRequested = Signal(str, str)
    folderRootOrderRequested = Signal(str, str, bool)
    folderExternalDropRequested = Signal(str)
    folderExternalItemsDropRequested = Signal(list, str, bool)
    _FOLDER_MIME = "application/x-onion-resource-folder-key"

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(True)
        self.setMouseTracking(True)
        self.setUniformRowHeights(True)
        self.setVerticalScrollMode(QTreeView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(False)
        self.setIndentation(0)
        self._floating_scrollbar = RoundedOverlayScrollBar(Qt.Orientation.Vertical, self)
        self._floating_scrollbar.setObjectName("ResourceBrowserFloatingScrollBar")
        self._floating_scrollbar.setRange(0, 0)
        self._floating_scrollbar.hide()
        self._scrollbar_effect = QGraphicsOpacityEffect(self._floating_scrollbar)
        self._scrollbar_effect.setOpacity(0.0)
        self._floating_scrollbar.setGraphicsEffect(self._scrollbar_effect)
        self._scrollbar_fade = QPropertyAnimation(self._scrollbar_effect, b"opacity", self)
        self._scrollbar_fade.setDuration(180)
        self._scrollbar_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scrollbar_fade.finished.connect(self._finish_scrollbar_fade)
        self.verticalScrollBar().valueChanged.connect(self._sync_floating_scrollbar_value)
        self.verticalScrollBar().rangeChanged.connect(self._sync_floating_scrollbar_range)
        self._floating_scrollbar.valueChanged.connect(self.verticalScrollBar().setValue)
        self._arrow_angles: dict[str, float] = {}
        self._arrow_targets: dict[str, float] = {}
        self._arrow_timer = QTimer(self)
        self._arrow_timer.setInterval(16)
        self._arrow_timer.timeout.connect(self._advance_arrow_animation)
        self.expanded.connect(lambda index: self._start_arrow_animation(index, 0.0))
        self.collapsed.connect(lambda index: self._start_arrow_animation(index, -90.0))
        self._folder_add_tooltip_provider = None
        self._folder_drag_allowed_provider = None
        self._folder_add_hovered = False
        self._drop_target_key = ""
        self._root_order_drop_key = ""
        self._root_order_drop_before = True
        self._drag_start_pos = None
        self._drag_start_folder_key = ""

    # 这个函数块负责设置文件夹添加提示provider状态，确保相关控件和缓存同步变化。
    def set_folder_add_tooltip_provider(self, provider) -> None:
        self._folder_add_tooltip_provider = provider

    # 这个函数块负责设置文件夹dragallowedprovider状态，确保相关控件和缓存同步变化。
    def set_folder_drag_allowed_provider(self, provider) -> None:
        self._folder_drag_allowed_provider = provider

    # 这个函数块负责处理文件夹dragallowed，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_drag_allowed(self, folder_key: str) -> bool:
        key = str(folder_key or "")
        if not key:
            return False
        provider = self._folder_drag_allowed_provider
        if callable(provider):
            try:
                return bool(provider(key))
            except Exception:
                return False
        return True

    # 这个函数块负责判断文件夹section索引条件，给调用方提供布尔决策。
    def _is_folder_section_index(self, index: QModelIndex) -> bool:
        if not index.isValid():
            return False
        if str(index.data(_TREE_KIND_ROLE) or "") != "section":
            return False
        data = index.data(_TREE_FILTER_ROLE)
        return isinstance(data, tuple) and len(data) == 2 and data == ("section", "folders")

    # 这个函数块负责处理文件夹键来源索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_key_from_index(self, index: QModelIndex) -> str:
        if not index.isValid():
            return ""
        data = index.data(_TREE_FILTER_ROLE)
        if not isinstance(data, tuple) or len(data) != 2 or data[0] != "folder":
            return ""
        return str(data[1] or "")

    # 这个函数块负责处理文件夹键来源mime，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_key_from_mime(self, event) -> str | None:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasFormat(self._FOLDER_MIME):
            return None
        try:
            return bytes(mime.data(self._FOLDER_MIME)).decode("utf-8", errors="ignore")
        except Exception:
            return ""

    # 这个函数块负责判断文件夹索引条件，给调用方提供布尔决策。
    def _is_folder_index(self, index: QModelIndex) -> bool:
        data = index.data(_TREE_FILTER_ROLE) if index.isValid() else None
        return isinstance(data, tuple) and len(data) == 2 and data[0] == "folder"

    # 这个函数块负责判断internal文件夹drag条件，给调用方提供布尔决策。
    def _is_internal_folder_drag(self, event) -> bool:
        return self._folder_key_from_mime(event) is not None

    # 这个函数块负责判断internal卡片drag条件，给调用方提供布尔决策。
    def _is_internal_card_drag(self, event) -> bool:
        mime = event.mimeData() if event is not None else None
        return bool(mime is not None and mime.hasFormat("application/x-onion-resource-card-paths"))

    # 这个函数块负责判断drop文件夹on索引能力是否可用，保护后续操作入口。
    def _can_drop_folder_on_index(self, source_key: str, index: QModelIndex) -> bool:
        if not source_key or not self._folder_drag_allowed(source_key):
            return False
        if not self._is_folder_index(index):
            return False
        target_key = self._folder_key_from_index(index)
        return target_key != source_key

    # 这个函数块负责处理find文件夹索引按键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _find_folder_index_by_key(self, folder_key: str, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        model = self.model()
        if model is None:
            return QModelIndex()
        for row in range(model.rowCount(parent)):
            index = model.index(row, 0, parent)
            if self._is_folder_index(index) and self._folder_key_from_index(index) == str(folder_key or ""):
                return index
            child = self._find_folder_index_by_key(folder_key, index)
            if child.isValid():
                return child
        return QModelIndex()

    # 这个函数块负责判断根目录文件夹索引条件，给调用方提供布尔决策。
    def _is_root_folder_index(self, index: QModelIndex) -> bool:
        return bool(index.isValid() and self._is_folder_index(index) and not index.parent().isValid())

    # 这个函数块负责判断根目录文件夹键条件，给调用方提供布尔决策。
    def _is_root_folder_key(self, folder_key: str) -> bool:
        index = self._find_folder_index_by_key(str(folder_key or ""))
        return self._is_root_folder_index(index)

    # 这个函数块负责处理根目录dropbeforeafter，服务浏览器网格、侧栏或详情的当前运行路径。
    def _root_drop_before_after(self, index: QModelIndex, pos) -> bool | None:
        if not self._is_root_folder_index(index):
            return None
        rect = self.visualRect(index)
        if not rect.isValid():
            return None
        edge = max(6, rect.height() // 3)
        if pos.y() <= rect.top() + edge:
            return True
        if pos.y() >= rect.bottom() - edge:
            return False
        return None

    # 这个函数块负责判断reorder根目录on索引能力是否可用，保护后续操作入口。
    def _can_reorder_root_on_index(self, source_key: str, index: QModelIndex, pos) -> bool:
        if not source_key or not self._is_root_folder_key(source_key):
            return False
        if not self._is_root_folder_index(index):
            return False
        target_key = self._folder_key_from_index(index)
        if target_key == source_key:
            return False
        return self._root_drop_before_after(index, pos) is not None

    # 这个函数块负责设置文件夹drop目标状态，确保相关控件和缓存同步变化。
    def _set_folder_drop_target(self, index: QModelIndex) -> None:
        self._drop_target_key = _tree_index_key(index)
        self._root_order_drop_key = ""

    # 这个函数块负责设置根目录orderdrop目标状态，确保相关控件和缓存同步变化。
    def _set_root_order_drop_target(self, index: QModelIndex, before: bool) -> None:
        self._drop_target_key = ""
        self._root_order_drop_key = _tree_index_key(index)
        self._root_order_drop_before = bool(before)

    # 这个函数块负责清理dropfeedback状态，避免旧数据影响下一次渲染。
    def _clear_drop_feedback(self) -> bool:
        changed = bool(self._drop_target_key or self._root_order_drop_key)
        self._drop_target_key = ""
        self._root_order_drop_key = ""
        return changed

    # 这个函数块负责处理dropped文件夹路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _dropped_folder_paths(self, event) -> list[str]:
        return [path for path in self._dropped_local_paths(event) if Path(path).is_dir()]

    # 这个函数块负责处理droppedlocal路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _dropped_local_paths(self, event) -> list[str]:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return []
        out: list[str] = []
        for url in mime.urls():
            path = url.toLocalFile()
            if path and Path(path).exists():
                out.append(path)
        return out

    # 这个函数块负责处理文件夹drop动作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_drop_action(self, event) -> Qt.DropAction:
        modifiers = event.keyboardModifiers() if event is not None and hasattr(event, "keyboardModifiers") else Qt.KeyboardModifier.NoModifier
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            return Qt.DropAction.CopyAction
        return Qt.DropAction.MoveAction

    # 这个函数块负责处理卡片drop动作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _card_drop_action(self, event) -> Qt.DropAction:
        modifiers = event.keyboardModifiers() if event is not None and hasattr(event, "keyboardModifiers") else Qt.KeyboardModifier.NoModifier
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            return Qt.DropAction.CopyAction
        return Qt.DropAction.MoveAction

    # 这个函数块负责处理externaldrop动作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _external_drop_action(self, event) -> Qt.DropAction:
        modifiers = event.keyboardModifiers() if event is not None and hasattr(event, "keyboardModifiers") else Qt.KeyboardModifier.NoModifier
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            return Qt.DropAction.MoveAction
        return Qt.DropAction.CopyAction

    # 这个函数块负责处理choosedrop动作，服务浏览器网格、侧栏或详情的当前运行路径。
    def _choose_drop_action(self, event, default_action: Qt.DropAction) -> Qt.DropAction:
        modifiers = event.keyboardModifiers() if event is not None and hasattr(event, "keyboardModifiers") else Qt.KeyboardModifier.NoModifier
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return default_action
        pos = event.position().toPoint() if event is not None and hasattr(event, "position") else (event.pos() if event is not None else self.rect().center())
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        copy_action = menu.addAction(tr("card_browser.choose_drop_action.text_cfd2d91fc4"))
        move_action = menu.addAction(tr("card_browser.choose_drop_action.text_d4457236d6"))
        menu.addSeparator()
        cancel_action = menu.addAction(tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"))
        if default_action == Qt.DropAction.MoveAction:
            menu.setDefaultAction(move_action)
        else:
            menu.setDefaultAction(copy_action)
        action = menu.exec(self.viewport().mapToGlobal(pos))
        if action == copy_action:
            return Qt.DropAction.CopyAction
        if action == move_action:
            return Qt.DropAction.MoveAction
        if action == cancel_action:
            return Qt.DropAction.IgnoreAction
        return Qt.DropAction.IgnoreAction

    # 这个函数块负责启动文件夹drag流程，准备线程、信号或临时状态。
    def _start_folder_drag(self, source_key: str) -> None:
        if not source_key or not self._folder_drag_allowed(source_key):
            return
        mime = QMimeData()
        mime.setData(self._FOLDER_MIME, QByteArray(source_key.encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)

    # 这个函数块负责处理启动Drag，服务浏览器网格、侧栏或详情的当前运行路径。
    def startDrag(self, supportedActions) -> None:
        index = self.currentIndex()
        if self._is_folder_index(index):
            source_key = self._folder_key_from_index(index)
            if self._folder_drag_allowed(source_key):
                self._start_folder_drag(source_key)
            return
        super().startDrag(supportedActions)

    # 这个函数块负责处理文件夹添加rect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_add_rect(self, index: QModelIndex) -> QRect:
        rect = self.visualRect(index).adjusted(0, 1, -2, -1)
        font = self.font()
        font.setBold(True)
        title_metrics = QFontMetrics(font)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        action_font = self.font()
        action_font.setBold(True)
        size = action_font.pointSize()
        if size > 0:
            action_font.setPointSize(max(8, size - 1))
        metrics = QFontMetrics(action_font)
        action_text = _FOLDER_ADD_ACTION_TEXT
        width = metrics.horizontalAdvance(action_text) + 6
        x = rect.left() + 12 + title_metrics.horizontalAdvance(text) + 8
        x = min(x, rect.right() - width - 8)
        return QRect(x, rect.top(), width, rect.height())

    # 这个函数块负责处理文件夹添加提示文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _folder_add_tooltip_text(self) -> str:
        provider = self._folder_add_tooltip_provider
        if callable(provider):
            try:
                text = str(provider() or "").strip()
                if text:
                    return text
            except Exception:
                pass
        return tr("card_browser.folder_add_tooltip_text.text_66860d22f6")

    # 这个函数块负责同步floating滚动条value状态，保持浏览器视图和索引缓存一致。
    def _sync_floating_scrollbar_value(self, value: int) -> None:
        if self._floating_scrollbar.value() != value:
            self._floating_scrollbar.setValue(value)

    # 这个函数块负责同步floating滚动条range状态，保持浏览器视图和索引缓存一致。
    def _sync_floating_scrollbar_range(self, minimum: int, maximum: int) -> None:
        source = self.verticalScrollBar()
        self._floating_scrollbar.setRange(minimum, maximum)
        self._floating_scrollbar.setPageStep(source.pageStep())
        self._floating_scrollbar.setSingleStep(source.singleStep())
        self._sync_floating_scrollbar_value(source.value())
        if maximum <= minimum:
            self._scrollbar_effect.setOpacity(0.0)
            self._floating_scrollbar.hide()
        elif self.underMouse():
            self._fade_scrollbar_to(1.0)

    # 这个函数块负责处理fade滚动条到，服务浏览器网格、侧栏或详情的当前运行路径。
    def _fade_scrollbar_to(self, opacity: float) -> None:
        if self.verticalScrollBar().maximum() <= self.verticalScrollBar().minimum():
            opacity = 0.0
        if opacity > 0:
            self._floating_scrollbar.show()
            self._floating_scrollbar.raise_()
        self._scrollbar_fade.stop()
        self._scrollbar_fade.setStartValue(self._scrollbar_effect.opacity())
        self._scrollbar_fade.setEndValue(float(opacity))
        self._scrollbar_fade.start()

    # 这个函数块负责收尾滚动条fade流程，释放临时状态并触发后续刷新。
    def _finish_scrollbar_fade(self) -> None:
        if self._scrollbar_effect.opacity() <= 0.01:
            self._floating_scrollbar.hide()

    # 这个函数块负责处理enter事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def enterEvent(self, event) -> None:
        self._fade_scrollbar_to(1.0)
        super().enterEvent(event)

    # 这个函数块负责处理leave事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def leaveEvent(self, event) -> None:
        self._folder_add_hovered = False
        self._clear_drop_feedback()
        self.unsetCursor()
        QToolTip.hideText()
        self._fade_scrollbar_to(0.0)
        self.viewport().update()
        super().leaveEvent(event)

    # 这个函数块负责处理resize事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._floating_scrollbar.setGeometry(self.width() - 10, 4, 8, max(0, self.height() - 8))
        self._sync_floating_scrollbar_range(self.verticalScrollBar().minimum(), self.verticalScrollBar().maximum())

    # 这个函数块负责处理brancharrowrect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _branch_arrow_rect(self, index: QModelIndex) -> QRect:
        rect = self.visualRect(index)
        depth = _tree_index_depth(index)
        base_x = rect.left() + 6
        step = 24
        size = 12
        x = base_x + depth * step
        return QRect(x, rect.top() + (rect.height() - size) // 2, size, size)

    # 这个函数块负责处理arrowangle，服务浏览器网格、侧栏或详情的当前运行路径。
    def arrow_angle(self, index: QModelIndex) -> float:
        key = _tree_index_key(index)
        if key in self._arrow_angles:
            return self._arrow_angles[key]
        return 0.0 if self.isExpanded(index) else -90.0

    # 这个函数块负责启动arrowanimation流程，准备线程、信号或临时状态。
    def _start_arrow_animation(self, index: QModelIndex, target: float) -> None:
        if not index.isValid():
            return
        key = _tree_index_key(index)
        fallback = -90.0 if target == 0.0 else 0.0
        self._arrow_angles[key] = self._arrow_angles.get(key, fallback)
        self._arrow_targets[key] = target
        if not self._arrow_timer.isActive():
            self._arrow_timer.start()
        self.viewport().update()

    # 这个函数块负责处理advancearrowanimation，服务浏览器网格、侧栏或详情的当前运行路径。
    def _advance_arrow_animation(self) -> None:
        if not self._arrow_targets:
            self._arrow_timer.stop()
            return
        done: list[str] = []
        for key, target in list(self._arrow_targets.items()):
            current = self._arrow_angles.get(key, target)
            delta = target - current
            if abs(delta) <= 5:
                self._arrow_angles[key] = target
                done.append(key)
            else:
                self._arrow_angles[key] = current + delta * 0.36
        for key in done:
            self._arrow_targets.pop(key, None)
        self.viewport().update()
        if not self._arrow_targets:
            self._arrow_timer.stop()

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self.indexAt(pos)
        button = event.button() if hasattr(event, "button") else Qt.MouseButton.LeftButton
        self._drag_start_pos = None
        self._drag_start_folder_key = ""
        if (
            button == Qt.MouseButton.LeftButton
            and event.modifiers() & Qt.KeyboardModifier.AltModifier
            and self._is_folder_index(index)
        ):
            self.folderBackgroundColorRequested.emit(self._folder_key_from_index(index))
            event.accept()
            return
        if (
            button == Qt.MouseButton.LeftButton
            and self._is_folder_section_index(index)
            and self._folder_add_rect(index).contains(pos)
        ):
            self.folderAddRequested.emit()
            event.accept()
            return
        if index.isValid() and self.model().rowCount(index) > 0 and self._branch_arrow_rect(index).contains(pos):
            self.setExpanded(index, not self.isExpanded(index))
            event.accept()
            return
        if button == Qt.MouseButton.LeftButton and self._is_folder_index(index):
            folder_key = self._folder_key_from_index(index)
            if self._folder_drag_allowed(folder_key):
                self._drag_start_pos = pos
                self._drag_start_folder_key = folder_key
        super().mousePressEvent(event)

    # 这个函数块负责处理mouse移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        buttons = event.buttons() if hasattr(event, "buttons") else Qt.MouseButton.NoButton
        if (
            buttons & Qt.MouseButton.LeftButton
            and self._drag_start_pos is not None
            and bool(self._drag_start_folder_key)
            and (pos - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            source_key = str(self._drag_start_folder_key)
            self._drag_start_pos = None
            self._drag_start_folder_key = ""
            self._start_folder_drag(source_key)
            return
        index = self.indexAt(pos)
        hovered = self._is_folder_section_index(index) and self._folder_add_rect(index).contains(pos)
        if hovered:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            if not self._folder_add_hovered:
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self.viewport().mapToGlobal(pos)
                QToolTip.showText(global_pos, self._folder_add_tooltip_text(), self.viewport(), self._folder_add_rect(index))
        else:
            if self._folder_add_hovered:
                QToolTip.hideText()
            self.unsetCursor()
        if hovered != self._folder_add_hovered:
            self.viewport().update()
        self._folder_add_hovered = hovered
        super().mouseMoveEvent(event)

    # 这个函数块负责处理dragEnter事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dragEnterEvent(self, event) -> None:
        if self._is_internal_folder_drag(event):
            event.setDropAction(self._folder_drop_action(event))
            event.accept()
            return
        if self._is_internal_card_drag(event):
            event.setDropAction(self._card_drop_action(event))
            event.accept()
            return
        if self._dropped_folder_paths(event):
            event.acceptProposedAction()
            return
        self._clear_drop_feedback()
        self.viewport().update()
        event.ignore()

    # 这个函数块负责处理drag移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dragMoveEvent(self, event) -> None:
        if self._is_internal_folder_drag(event):
            source_key = self._folder_key_from_mime(event)
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            index = self.indexAt(pos)
            if source_key is not None and self._can_reorder_root_on_index(str(source_key), index, pos):
                before = self._root_drop_before_after(index, pos)
                self._set_root_order_drop_target(index, bool(before))
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                self.viewport().update()
                return
            if source_key is not None and self._is_root_folder_key(str(source_key)):
                if self._clear_drop_feedback():
                    self.viewport().update()
                event.ignore()
                return
            if source_key is not None and self._can_drop_folder_on_index(str(source_key), index):
                self._set_folder_drop_target(index)
                event.setDropAction(self._folder_drop_action(event))
                event.accept()
                self.viewport().update()
                return
            if self._clear_drop_feedback():
                self.viewport().update()
            event.ignore()
            return
        if not self._is_internal_card_drag(event):
            paths = self._dropped_local_paths(event)
            if paths:
                pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                index = self.indexAt(pos)
                if self._is_folder_index(index):
                    self._set_folder_drop_target(index)
                    event.setDropAction(self._external_drop_action(event))
                    event.accept()
                    self.viewport().update()
                    return
                if self._dropped_folder_paths(event):
                    if self._clear_drop_feedback():
                        self.viewport().update()
                    event.acceptProposedAction()
                    return
                if self._clear_drop_feedback():
                    self.viewport().update()
                event.ignore()
                return
            if self._clear_drop_feedback():
                self.viewport().update()
            event.ignore()
            return
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self.indexAt(pos)
        if self._is_folder_index(index):
            self._set_folder_drop_target(index)
            event.setDropAction(self._card_drop_action(event))
            event.accept()
            self.viewport().update()
            return
        if self._clear_drop_feedback():
            self.viewport().update()
        event.ignore()

    # 这个函数块负责处理dragLeave事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dragLeaveEvent(self, event) -> None:
        self._clear_drop_feedback()
        self.viewport().update()
        super().dragLeaveEvent(event)

    # 这个函数块负责处理drop事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def dropEvent(self, event) -> None:
        if self._is_internal_folder_drag(event):
            source_key = self._folder_key_from_mime(event)
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            index = self.indexAt(pos)
            target_key = self._folder_key_from_index(index)
            before = self._root_drop_before_after(index, pos)
            if source_key is not None and before is not None and self._can_reorder_root_on_index(str(source_key), index, pos):
                self._clear_drop_feedback()
                self.viewport().update()
                self.folderRootOrderRequested.emit(str(source_key), target_key, bool(before))
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return
            if source_key is not None and self._is_root_folder_key(str(source_key)):
                self._clear_drop_feedback()
                self.viewport().update()
                event.ignore()
                return
            drop_action = self._choose_drop_action(event, self._folder_drop_action(event))
            self._clear_drop_feedback()
            self.viewport().update()
            if drop_action == Qt.DropAction.IgnoreAction:
                event.ignore()
                return
            if source_key is not None and self._can_drop_folder_on_index(str(source_key), index):
                if drop_action == Qt.DropAction.CopyAction:
                    self.folderCopyRequested.emit(str(source_key), target_key)
                else:
                    self.folderMoveRequested.emit(str(source_key), target_key)
                event.setDropAction(drop_action)
                event.accept()
                return
            event.ignore()
            return
        if not self._is_internal_card_drag(event):
            paths = self._dropped_local_paths(event)
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            index = self.indexAt(pos)
            folder_key = self._folder_key_from_index(index)
            if paths and self._is_folder_index(index):
                drop_action = self._choose_drop_action(event, self._external_drop_action(event))
                self._clear_drop_feedback()
                self.viewport().update()
                if drop_action == Qt.DropAction.IgnoreAction:
                    event.ignore()
                    return
                self.folderExternalItemsDropRequested.emit(paths, folder_key, drop_action == Qt.DropAction.MoveAction)
                event.setDropAction(drop_action)
                event.accept()
                return
            folders = [path for path in paths if Path(path).is_dir()]
            if folders:
                self._clear_drop_feedback()
                self.viewport().update()
                self.folderExternalDropRequested.emit(folders[0])
                event.acceptProposedAction()
                return
            self._clear_drop_feedback()
            self.viewport().update()
            event.ignore()
            return
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self.indexAt(pos)
        folder_key = self._folder_key_from_index(index)
        paths = []
        if event.mimeData() is not None:
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.toLocalFile()]
        self._clear_drop_feedback()
        self.viewport().update()
        if self._is_folder_index(index) and paths:
            drop_action = self._choose_drop_action(event, self._card_drop_action(event))
            if drop_action == Qt.DropAction.IgnoreAction:
                event.ignore()
                return
            self.folderDropRequested.emit(paths, folder_key, drop_action == Qt.DropAction.MoveAction)
            event.setDropAction(drop_action)
            event.accept()
            return
        super().dropEvent(event)

# 这个类块封装资源文件夹树Delegate，集中维护浏览器 UI 核心的状态和回调。
class ResourceFolderTreeDelegate(QStyledItemDelegate):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        parent=None,
        *,
        expand_icon: QIcon | None = None,
        folder_icon: QIcon | None = None,
        folder_open_icon: QIcon | None = None,
        folder_close_icon: QIcon | None = None,
        tag_tree_icon: QIcon | None = None,
        tag_icon: QIcon | None = None,
    ):
        super().__init__(parent)
        self.expand_icon = expand_icon or QIcon()
        self.folder_icon = folder_icon or QIcon()
        self.folder_open_icon = folder_open_icon or QIcon()
        self.folder_close_icon = folder_close_icon or QIcon()
        self.tag_tree_icon = tag_tree_icon or QIcon()
        self.tag_icon = tag_icon or QIcon()

    # 这个函数块负责处理theme颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _theme_color(self, option: QStyleOptionViewItem, name: str, fallback: str) -> QColor:
        widget = getattr(option, "widget", None)
        if widget is not None:
            value = widget.property(name)
            color = QColor(str(value or ""))
            if color.isValid():
                return color
        return QColor(fallback)

    # 这个函数块负责处理绘制，服务浏览器网格、侧栏或详情的当前运行路径。
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        row_rect = option.rect
        rect = row_rect.adjusted(0, 1, -2, -1)
        kind = str(index.data(_TREE_KIND_ROLE) or "")
        if kind == "section":
            font = option.font
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(self._theme_color(option, "rb_section_text", "#858a96"))
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            action_text = _FOLDER_ADD_ACTION_TEXT
            title_metrics = painter.fontMetrics()
            action_font = option.font
            action_font.setBold(True)
            size = action_font.pointSize()
            if size > 0:
                action_font.setPointSize(max(8, size - 1))
            action_metrics = QFontMetrics(action_font)
            action_width = action_metrics.horizontalAdvance(action_text) + 6
            add_rect = QRect(
                min(rect.left() + 12 + title_metrics.horizontalAdvance(text) + 8, rect.right() - action_width - 8),
                rect.top(),
                action_width,
                rect.height(),
            )
            text_rect = QRect(rect.left() + 12, rect.top(), max(8, add_rect.left() - rect.left() - 18), rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            data = index.data(_TREE_FILTER_ROLE)
            if isinstance(data, tuple) and data == ("section", "folders"):
                action_hovered = bool(getattr(option.widget, "_folder_add_hovered", False))
                painter.setPen(
                    self._theme_color(option, "rb_section_action_hover", "#EFDBFF")
                    if action_hovered
                    else self._theme_color(option, "rb_section_action", "#D9B9FF")
                )
                painter.setFont(action_font)
                painter.drawText(add_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, action_text)
            painter.restore()
            return

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        root_order_target = bool(option.widget and getattr(option.widget, "_root_order_drop_key", "") == _tree_index_key(index))
        drop_target = bool(
            option.widget
            and not root_order_target
            and getattr(option.widget, "_drop_target_key", "") == _tree_index_key(index)
        )
        favorite = bool(index.data(_TREE_FAVORITE_ROLE))
        custom_bg = QColor(str(index.data(_TREE_BG_COLOR_ROLE) or ""))
        if drop_target:
            painter.setPen(QPen(self._theme_color(option, "rb_drop_border", "#8ab4ff"), 1.4))
            painter.setBrush(self._theme_color(option, "rb_drop_bg", "#314259"))
            painter.drawRoundedRect(rect, 7, 7)
        elif selected and not root_order_target:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._theme_color(option, "rb_selected_bg", "#37383f"))
            painter.drawRoundedRect(rect, 7, 7)
        elif hovered and not root_order_target:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._theme_color(option, "rb_hover_bg", "#2b2c31"))
            painter.drawRoundedRect(rect, 7, 7)
        if custom_bg.isValid() and not drop_target and not root_order_target:
            bg = QColor(custom_bg)
            center_alpha = 132 if selected else (104 if hovered else 76)
            bg.setAlpha(center_alpha)
            edge = QColor(custom_bg)
            edge.setAlpha(max(12, int(center_alpha * 0.35)))
            transparent = QColor(custom_bg)
            transparent.setAlpha(0)
            bg_rect = rect.adjusted(4, 2, -4, -2)
            gradient = QLinearGradient(bg_rect.left(), bg_rect.center().y(), bg_rect.right(), bg_rect.center().y())
            gradient.setColorAt(0.0, transparent)
            gradient.setColorAt(0.12, edge)
            gradient.setColorAt(0.28, bg)
            gradient.setColorAt(0.72, bg)
            gradient.setColorAt(0.88, edge)
            gradient.setColorAt(1.0, transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(gradient)
            painter.drawRoundedRect(bg_rect, 6, 6)
            if selected:
                painter.setPen(QPen(self._theme_color(option, "rb_custom_selected_outline", "#f4f8ff"), 1.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7, 7)
        if root_order_target:
            line_color = self._theme_color(option, "rb_drop_border", "#ff79c6")
            line_y = rect.top() + 1 if bool(getattr(option.widget, "_root_order_drop_before", True)) else rect.bottom() - 1
            line_rect = QRectF(rect.left() + 12, line_y - 1.5, max(8, rect.width() - 24), 3.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(line_color)
            painter.drawRoundedRect(line_rect, 1.5, 1.5)

        depth = _tree_index_depth(index)
        base_x = rect.left() + 6
        step = 24
        line_color = self._theme_color(option, "rb_tree_line", "#3f424c")
        line_pen = QPen(line_color)
        line_pen.setWidthF(1.0)
        painter.setPen(line_pen)
        for level in range(depth):
            guide_x = base_x + level * step + 5
            painter.drawLine(guide_x, row_rect.top(), guide_x, row_rect.bottom() + 1)
        if depth > 0:
            parent_line_x = base_x + (depth - 1) * step + 5
            mid_y = rect.center().y()
            painter.drawLine(parent_line_x, mid_y, base_x + depth * step - 2, mid_y)

        has_children = index.model().rowCount(index) > 0
        arrow_size = 11
        arrow_rect = QRect(
            base_x + depth * step,
            rect.top() + (rect.height() - arrow_size) // 2,
            arrow_size,
            arrow_size,
        )
        if has_children and option.widget and option.widget.isExpanded(index):
            guide_x = base_x + depth * step + 5
            painter.setPen(line_pen)
            painter.drawLine(guide_x, arrow_rect.bottom() + 2, guide_x, row_rect.bottom() + 1)
        if has_children:
            angle = option.widget.arrow_angle(index) if hasattr(option.widget, "arrow_angle") else 0.0
            _paint_arrow_triangle(painter, arrow_rect, self._theme_color(option, "rb_arrow", "#aeb4c6"), angle)

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        x = arrow_rect.right() + 6
        icon_size = 23
        tag_icon_vertical_offset = 3 if kind in {"tags", "tag_group", "tag"} else 0
        if kind == "folder" and (not isinstance(icon, QIcon) or icon.isNull()):
            icon = self.folder_icon
        if isinstance(icon, QIcon) and not icon.isNull():
            icon_rect = QRect(x, rect.top() + (rect.height() - icon_size) // 2 + 2, icon_size, icon_size)
            if kind == "folder":
                icon_rect.translate(0, 2)
            if kind == "folder":
                expanded = bool(option.widget and option.widget.isExpanded(index))
                folder_state_icon = self.folder_open_icon if expanded else self.folder_close_icon
                icon_color = (
                    self._theme_color(option, "rb_favorite_icon", "#f6c85f")
                    if favorite
                    else self._theme_color(option, "rb_folder_icon", "#cfd2da")
                )
                if folder_state_icon.isNull():
                    _paint_folder_outline(painter, icon_rect, icon_color)
                else:
                    _paint_tinted_icon(painter, folder_state_icon, icon_rect, icon_color)
                if favorite:
                    badge_rect = QRect(icon_rect.right() - 7, icon_rect.top() + 1, 7, 7)
                    painter.setPen(QPen(self._theme_color(option, "rb_favorite_badge_border", "#4a3609"), 0.8))
                    painter.setBrush(self._theme_color(option, "rb_favorite_badge_bg", "#ffe08a"))
                    painter.drawEllipse(badge_rect)
            else:
                _paint_tinted_icon(painter, icon, icon_rect, self._theme_color(option, "rb_icon", "#cfd2da"))
            x = icon_rect.right() + 4
        elif kind in {"tags", "tag_group", "tag"}:
            icon_size = 21
            icon_rect = QRect(x, rect.top() + (rect.height() - icon_size) // 2 + tag_icon_vertical_offset, icon_size, icon_size)
            icon_color = self._theme_color(option, "rb_icon", "#cfd2da")
            custom_icon = self.tag_tree_icon if kind in {"tags", "tag_group"} else self.tag_icon
            if isinstance(custom_icon, QIcon) and not custom_icon.isNull():
                _paint_tinted_icon(painter, custom_icon, icon_rect, icon_color)
            else:
                self._paint_tag_tree_icon(painter, icon_rect, kind, icon_color)
            x = icon_rect.right() + 8

        raw_count = index.data(_TREE_COUNT_ROLE)
        count_text = str(int(raw_count)) if raw_count is not None else ""
        count_width = 44 if count_text else 0
        count_rect = QRect(rect.right() - count_width - 8, rect.top(), count_width, rect.height())
        text_rect = QRect(x, rect.top(), max(8, count_rect.left() - x - 6), rect.height())

        custom_text = QColor(str(index.data(_TREE_TEXT_COLOR_ROLE) or ""))
        if (selected and not root_order_target) or drop_target:
            text_color = self._theme_color(option, "rb_selected_text", "#f4f8ff")
        elif custom_text.isValid():
            text_color = custom_text
        else:
            text_color = self._theme_color(option, "rb_text", "#e7e7ea")
        painter.setPen(text_color)
        font = option.font
        font.setBold(True)
        painter.setFont(font)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        metrics = painter.fontMetrics()
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, metrics.elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width()))

        if count_text:
            painter.setPen(
                self._theme_color(option, "rb_selected_count", "#d9e6ff")
                if ((selected and not root_order_target) or drop_target)
                else self._theme_color(option, "rb_count", "#a0a2aa")
            )
            painter.drawText(count_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count_text)
        painter.restore()

    # 这个函数块负责处理尺寸Hint，服务浏览器网格、侧栏或详情的当前运行路径。
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        base = super().sizeHint(option, index)
        return QSize(base.width(), 23)

    # 这个函数块负责绘制标签树icon内容，保持绘制路径独立于数据查询。
    def _paint_tag_tree_icon(self, painter: QPainter, rect: QRect, kind: str, color: QColor) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        box = QRectF(rect.adjusted(2, 2, -2, -2))
        if kind == "tag_group":
            painter.drawRoundedRect(box.adjusted(0, 3, 0, 0), 2, 2)
            painter.drawLine(int(box.left() + 2), int(box.top() + 3), int(box.left() + 6), int(box.top()))
            painter.drawLine(int(box.left() + 6), int(box.top()), int(box.right() - 3), int(box.top()))
            painter.drawLine(int(box.right() - 3), int(box.top()), int(box.right()), int(box.top() + 3))
        elif kind == "tag":
            painter.drawRoundedRect(box, 3, 3)
            painter.drawLine(int(box.left() + 4), int(box.top() + 5), int(box.right() - 4), int(box.top() + 5))
        else:
            painter.drawRoundedRect(box, 3, 3)
            painter.drawLine(int(box.left() + 4), int(box.top() + 5), int(box.right() - 4), int(box.top() + 5))
            painter.drawLine(int(box.left() + 4), int(box.top() + 9), int(box.right() - 6), int(box.top() + 9))
        painter.restore()
