# 卡片浏览器标签管理：管理标签树、选择状态和标签计数。
from __future__ import annotations


from app.i18n import tr
from PySide6.QtCore import QEvent, QPoint, QModelIndex, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.auto_tags import (
    BUILTIN_PERSONALITY_GROUP_NAME,
    builtin_auto_tag_label,
)
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import _TREE_COUNT_ROLE
from ui.resource_browser_v2.browser.scroll import ResourceFloatingScrollArea
from ui.resource_browser_v2.browser.widget_helpers import _paint_tinted_icon, _resource_icon_path


_TAG_TREE_KIND_ROLE = Qt.ItemDataRole.UserRole + 80
_TAG_TREE_VALUE_ROLE = Qt.ItemDataRole.UserRole + 81
_TAG_TREE_COUNT_ROLE = Qt.ItemDataRole.UserRole + 82
_TAG_TREE_GROUP_ROLE = Qt.ItemDataRole.UserRole + 83

# i18n: exclude-start - persisted automatic tag values from existing browser metadata
BUILTIN_AUTO_TAGS = {"KK", "KKS", "角色卡", "服装卡", "场景卡"}
# i18n: exclude-end

_GBK_INITIAL_RANGES: tuple[tuple[int, str], ...] = (
    (0xB0A1, "A"),
    (0xB0C5, "B"),
    (0xB2C1, "C"),
    (0xB4EE, "D"),
    (0xB6EA, "E"),
    (0xB7A2, "F"),
    (0xB8C1, "G"),
    (0xB9FE, "H"),
    (0xBBF7, "J"),
    (0xBFA6, "K"),
    (0xC0AC, "L"),
    (0xC2E8, "M"),
    (0xC4C3, "N"),
    (0xC5B6, "O"),
    (0xC5BE, "P"),
    (0xC6DA, "Q"),
    (0xC8BB, "R"),
    (0xC8F6, "S"),
    (0xCBFA, "T"),
    (0xCDDA, "W"),
    (0xCEF4, "X"),
    (0xD1B9, "Y"),
    (0xD4D1, "Z"),
)


# 这个类块封装标签Manager树视图，集中维护浏览器 UI 核心的状态和回调。
class _TagManagerTreeView(QTreeView):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ResourceBrowserTagManagerTree")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(True)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(True)
        self.setIndentation(0)
        self.setMouseTracking(True)
        self.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QTreeView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    # 这个函数块负责处理brancharrowrect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _branch_arrow_rect(self, index: QModelIndex) -> QRect:
        rect = self.visualRect(index).adjusted(0, 2, -2, -2)
        depth = 0
        parent = index.parent()
        while parent.isValid():
            depth += 1
            parent = parent.parent()
        x = rect.left() + 10 + depth * 18
        return QRect(x - 4, rect.center().y() - 8, 18, 16)

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self.indexAt(pos)
        button = event.button() if hasattr(event, "button") else Qt.MouseButton.LeftButton
        model = self.model()
        if (
            button == Qt.MouseButton.LeftButton
            and index.isValid()
            and model is not None
            and model.hasChildren(index)
            and self._branch_arrow_rect(index).contains(pos)
        ):
            self.setExpanded(index, not self.isExpanded(index))
            event.accept()
            return
        super().mousePressEvent(event)


# 这个类块封装标签Manager树Delegate，集中维护浏览器 UI 核心的状态和回调。
class _TagManagerTreeDelegate(QStyledItemDelegate):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tag_tree_icon = QIcon(_resource_icon_path("tag-tree.svg"))
        self.tag_icon = QIcon(_resource_icon_path("tag.svg"))

    # 这个函数块负责处理绘制，服务浏览器网格、侧栏或详情的当前运行路径。
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = option.rect.adjusted(0, 2, -2, -2)
        tree = option.widget
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        bg = QColor(str(tree.property("rb_selected_bg") or "#303139")) if selected else QColor()
        if not selected and hovered:
            bg = QColor(str(tree.property("rb_hover_bg") or "#25272f"))
        if bg.isValid():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(QRectF(rect), 8, 8)

        kind = str(index.data(_TAG_TREE_KIND_ROLE) or "")
        depth = self._depth(index)
        text_color = QColor(str(tree.property("rb_selected_text") or "#f8f8f2")) if selected else QColor(str(tree.property("rb_text") or "#e8e9ef"))
        count_color = QColor(str(tree.property("rb_count") or "#9aa2bd"))
        icon_color = QColor(str(tree.property("rb_icon") or "#9aa2bd"))
        accent = QColor(str(tree.property("rb_accent") or "#bd93f9"))
        left = rect.left() + 10 + depth * 18
        center_y = rect.center().y()
        arrow_slot_width = 16
        icon_size = 22
        icon_slot_width = 29

        if index.model().hasChildren(index):
            self._paint_arrow(painter, left, center_y, tree.isExpanded(index), icon_color)
        left += arrow_slot_width

        icon_rect = QRectF(left, center_y - icon_size / 2 + 3, icon_size, icon_size)
        self._paint_icon(painter, icon_rect, kind, accent if selected else icon_color)
        left += icon_slot_width

        painter.setPen(text_color)
        font = option.font
        font.setBold(True)
        painter.setFont(font)
        count = int(index.data(_TAG_TREE_COUNT_ROLE) or 0)
        count_text = str(count) if count >= 0 else ""
        count_width = painter.fontMetrics().horizontalAdvance(count_text) + 8 if count_text else 0
        text_rect = rect.adjusted(left - rect.left(), 0, -count_width - 8, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(index.data() or ""))
        if count_text:
            painter.setPen(count_color)
            painter.drawText(rect.adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count_text)
        painter.restore()

    # 这个函数块负责处理尺寸Hint，服务浏览器网格、侧栏或详情的当前运行路径。
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex):
        size = super().sizeHint(option, index)
        size.setHeight(34)
        return size

    # 这个函数块负责处理depth，服务浏览器网格、侧栏或详情的当前运行路径。
    def _depth(self, index: QModelIndex) -> int:
        depth = 0
        parent = index.parent()
        while parent.isValid():
            depth += 1
            parent = parent.parent()
        return depth

    # 这个函数块负责绘制arrow内容，保持绘制路径独立于数据查询。
    def _paint_arrow(self, painter: QPainter, x: int, center_y: int, expanded: bool, color: QColor) -> None:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        if expanded:
            points = [QPoint(x + 1, center_y - 2), QPoint(x + 9, center_y - 2), QPoint(x + 5, center_y + 5)]
        else:
            points = [QPoint(x + 2, center_y - 4), QPoint(x + 2, center_y + 4), QPoint(x + 8, center_y)]
        painter.drawPolygon(points)
        painter.restore()

    # 这个函数块负责绘制icon内容，保持绘制路径独立于数据查询。
    def _paint_icon(self, painter: QPainter, rect: QRectF, kind: str, color: QColor) -> None:
        target_icon = self.tag_icon if kind in {"tag", "favorite_tag", "ungrouped_tag"} else self.tag_tree_icon
        if isinstance(target_icon, QIcon) and not target_icon.isNull():
            _paint_tinted_icon(painter, target_icon, rect.toAlignedRect(), color)
            return
        painter.save()
        painter.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if kind in {"group", "favorite"}:
            painter.drawRoundedRect(rect.adjusted(1, 4, -1, -1), 2, 2)
            painter.drawLine(int(rect.left() + 3), int(rect.top() + 4), int(rect.left() + 7), int(rect.top() + 1))
            painter.drawLine(int(rect.left() + 7), int(rect.top() + 1), int(rect.left() + 12), int(rect.top() + 1))
            painter.drawLine(int(rect.left() + 12), int(rect.top() + 1), int(rect.left() + 14), int(rect.top() + 4))
            if kind == "favorite":
                painter.drawLine(int(rect.center().x()), int(rect.top() + 6), int(rect.center().x()), int(rect.bottom() - 3))
                painter.drawLine(int(rect.left() + 5), int(rect.center().y()), int(rect.right() - 5), int(rect.center().y()))
        elif kind in {"tag", "favorite_tag", "ungrouped_tag"}:
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 3, 3)
            painter.drawLine(int(rect.left() + 5), int(rect.top() + 6), int(rect.right() - 5), int(rect.top() + 6))
            if kind == "favorite_tag":
                painter.drawPoint(int(rect.right() - 5), int(rect.bottom() - 5))
        elif kind == "untagged":
            painter.drawEllipse(rect.adjusted(2, 2, -2, -2))
            painter.drawLine(int(rect.left() + 5), int(rect.bottom() - 5), int(rect.right() - 5), int(rect.top() + 5))
        else:
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 3, 3)
            painter.drawLine(int(rect.left() + 5), int(rect.top() + 6), int(rect.right() - 5), int(rect.top() + 6))
            painter.drawLine(int(rect.left() + 5), int(rect.top() + 10), int(rect.right() - 7), int(rect.top() + 10))
        painter.restore()


# 这个类块封装标签Manager标签按钮，集中维护浏览器 UI 核心的状态和回调。
class _TagManagerTagButton(QPushButton):
    doubleClicked = Signal(str)

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, tag: str, text: str, parent=None):
        super().__init__(text, parent)
        self._tag = tag

    # 这个函数块负责处理mouseDoubleClick事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit(self._tag)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


# 这个类块封装资源浏览器标签ManagerMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserTagManagerMixin:

    # 这个函数块负责设置标签management可见状态，确保相关控件和缓存同步变化。
    def _set_tag_management_visible(self, visible: bool) -> None:
        self.scroll.setVisible(not visible)
        self.tag_manager_panel.setVisible(visible)

    # 这个函数块负责处理show标签management，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_management(self) -> None:
        self._tag_entry_filter = None
        self._set_tag_management_visible(True)
        tags = self._all_tags()
        counts = self._tag_counts()
        self._ensure_builtin_tag_groups()
        groups = self._normalized_tag_groups()
        total_count, tagged_count = self._tag_management_resource_counts()
        mode = self._tag_manager_mode()
        self.library_label.setText(tr("card_browser.show_tag_management.text_7c5caf11ab", value1=len(tags)))
        self._sync_tag_management_sidebar_count(len(tags))
        self.count_label.setVisible(False)
        self._clear_layout(self.tag_manager_layout)
        self.tag_manager_layout.setContentsMargins(0, 0, 0, 0)
        self.tag_manager_layout.setSpacing(0)
        self._tag_manager_selected_tag = self._tag_manager_current_tag(tags)

        host = QWidget()
        host.setObjectName("ResourceBrowserTagManagerHost")
        host_layout = QHBoxLayout(host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(0)
        self.tag_manager_layout.addWidget(host, 1)

        nav = QWidget()
        nav.setObjectName("ResourceBrowserTagManagerNav")
        nav.setFixedWidth(230)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(18, 18, 18, 14)
        nav_layout.setSpacing(8)
        header = self._make_tag_manager_tree_header(len(groups))
        nav_layout.addWidget(header)
        tree = self._make_tag_manager_tree(tags, counts, groups)
        nav_layout.addWidget(tree, 1)
        host_layout.addWidget(nav)

        list_panel = QWidget()
        list_panel.setObjectName("ResourceBrowserTagManagerListPanel")
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(18, 16, 18, 16)
        list_layout.setSpacing(8)

        if mode == "group":
            self._populate_tag_group_panel(list_layout, counts)
        else:
            self._populate_tag_catalog_panel(list_layout, tags, counts)
        host_layout.addWidget(list_panel, 1)
        self._show_tag_management_detail(tags, tagged_count, total_count)

    # 这个函数块负责创建标签manager树header对象，集中处理默认值和兼容参数。
    def _make_tag_manager_tree_header(self, group_count: int) -> QWidget:
        header = QWidget()
        header.setObjectName("ResourceBrowserTagManagerSectionHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = QLabel(tr("card_browser.make_tag_manager_tree_header.text_c00e912b2d", value1=group_count))
        label.setObjectName("ResourceBrowserTagManagerSectionInline")
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        add_button = QPushButton("+")
        add_button.setObjectName("ResourceBrowserTagManagerAddButton")
        add_button.setProperty("compact", "true")
        add_button.setFixedSize(18, 18)
        add_button.setToolTip(tr("card_browser.make_tag_manager_tree_header.text_baa5cf0be7"))
        add_button.clicked.connect(self._create_tag_group)
        layout.addWidget(add_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    # 这个函数块负责创建标签manager树对象，集中处理默认值和兼容参数。
    def _make_tag_manager_tree(
        self,
        tags: list[str],
        counts: dict[str, int],
        groups: list[dict[str, object]],
    ) -> QTreeView:
        tree = _TagManagerTreeView()
        tree.setItemDelegate(_TagManagerTreeDelegate(tree))
        self._apply_tag_manager_tree_theme_properties(tree)
        model = QStandardItemModel(tree)
        root = model.invisibleRootItem()

        favorite_tags = [
            tag for tag in tags
            if tag in getattr(self, "_favorite_tags", set())
        ]
        root.appendRow(self._tag_manager_tree_item(tr("card_browser.make_tag_manager_tree.text_778fc8f994"), "all", "", len(tags)))
        favorite_item = self._tag_manager_tree_item(tr("card_browser.make_tag_manager_tree.text_f2f4b70390"), "favorite", "", len(favorite_tags))
        for tag in favorite_tags:
            favorite_item.appendRow(self._tag_manager_tree_item(builtin_auto_tag_label(tag), "favorite_tag", tag, counts.get(tag, 0)))
        root.appendRow(favorite_item)

        grouped_tags: set[str] = set()
        for group in groups:
            name = str(group.get("name", "") or "").strip()
            if not name:
                continue
            visible_group_tags = [
                str(tag or "").strip()
                for tag in list(group.get("tags") or [])
                if str(tag or "").strip() and not self._tag_is_hidden_auto_noise(str(tag or "").strip())
            ]
            grouped_tags.update(visible_group_tags)
            display_name = (
                tr("card_browser.ensure_builtin_tag_groups.text_492e0da986")
                if name == BUILTIN_PERSONALITY_GROUP_NAME
                else name
            )
            group_item = self._tag_manager_tree_item(display_name, "group", name, len(visible_group_tags))
            for tag in visible_group_tags:
                group_item.appendRow(self._tag_manager_tree_item(builtin_auto_tag_label(tag), "tag", tag, counts.get(tag, 0), group_name=name))
            root.appendRow(group_item)

        for tag in self._tag_manager_ungrouped_tags(tags, grouped_tags):
            root.appendRow(self._tag_manager_tree_item(builtin_auto_tag_label(tag), "ungrouped_tag", tag, counts.get(tag, 0)))

        tree.setModel(model)
        tree.clicked.connect(self._on_tag_manager_tree_clicked)
        tree.activated.connect(self._on_tag_manager_tree_clicked)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(lambda pos, view=tree: self._show_tag_manager_tree_context_menu(view, pos))
        tree.expanded.connect(lambda index: self._remember_tag_manager_tree_expanded(index, True))
        tree.collapsed.connect(lambda index: self._remember_tag_manager_tree_expanded(index, False))
        self._tag_manager_tree_model = model
        self._tag_manager_tree = tree
        self._restore_tag_manager_tree_state(tree)
        return tree

    # 这个函数块负责应用标签manager树themeproperties结果，把后台数据转换为当前 UI 状态。
    def _apply_tag_manager_tree_theme_properties(self, tree: QTreeView) -> None:
        theme = self._theme() if hasattr(self, "_theme") else None
        if theme is not None:
            from ui.themes import theme_color

            properties = {
                "rb_selected_bg": theme_color(theme, "resource_browser_selected_bg"),
                "rb_selected_text": theme_color(theme, "resource_browser_selected_text"),
                "rb_hover_bg": theme_color(theme, "nav_bg_hover"),
                "rb_text": theme_color(theme, "text_soft"),
                "rb_count": theme_color(theme, "text_dim"),
                "rb_icon": theme_color(theme, "text_muted"),
                "rb_accent": theme_color(theme, "accent"),
            }
        else:
            properties = {}
        for name, value in properties.items():
            tree.setProperty(name, value)

    # 这个函数块负责处理标签manager树条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_tree_item(
        self,
        label: str,
        kind: str,
        value: str,
        count: int,
        *,
        group_name: str = "",
    ) -> QStandardItem:
        item = QStandardItem(str(label or ""))
        item.setEditable(False)
        item.setData(str(kind or ""), _TAG_TREE_KIND_ROLE)
        item.setData(str(value or ""), _TAG_TREE_VALUE_ROLE)
        item.setData(int(count), _TAG_TREE_COUNT_ROLE)
        item.setData(str(group_name or ""), _TAG_TREE_GROUP_ROLE)
        item.setData(self._tag_manager_tree_node_id(str(kind or ""), str(value or ""), str(group_name or "")), Qt.ItemDataRole.UserRole)
        return item

    # 这个函数块负责处理标签manager树nodeid，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_tree_node_id(self, kind: str, value: str, group_name: str = "") -> str:
        kind = str(kind or "")
        value = str(value or "")
        group_name = str(group_name or "")
        if group_name:
            return f"{kind}:{group_name}:{value}"
        return f"{kind}:{value}"

    # 这个函数块负责处理标签managerungrouped标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_ungrouped_tags(self, tags: list[str], grouped_tags: set[str]) -> list[str]:
        return [
            tag for tag in tags
            if tag not in grouped_tags and not self._tag_is_hidden_auto_noise(tag)
        ]

    # 这个函数块负责记住标签manager树expanded状态，供后续恢复和最近路径使用。
    def _remember_tag_manager_tree_expanded(self, index: QModelIndex, expanded: bool) -> None:
        node_id = str(index.data(Qt.ItemDataRole.UserRole) or "")
        if not node_id:
            return
        values = set(getattr(self, "_tag_manager_expanded_nodes", set()) or set())
        if expanded:
            values.add(node_id)
        else:
            values.discard(node_id)
        self._tag_manager_expanded_nodes = values

    # 这个函数块负责处理恢复标签manager树状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _restore_tag_manager_tree_state(self, tree: QTreeView) -> None:
        expanded = set(getattr(self, "_tag_manager_expanded_nodes", set()) or set())
        model = tree.model()
        if model is None:
            return
        selected_index = QModelIndex()
        target_kind = self._tag_manager_mode()
        target_value = str(getattr(self, "_tag_manager_selected_group", "") or "") if target_kind == "group" else ""
        for index in self._iter_tag_manager_tree_indexes(model):
            node_id = str(index.data(Qt.ItemDataRole.UserRole) or "")
            if node_id in expanded:
                tree.expand(index)
            kind = str(index.data(_TAG_TREE_KIND_ROLE) or "")
            value = str(index.data(_TAG_TREE_VALUE_ROLE) or "")
            if target_kind == "all" and kind == "all":
                selected_index = index
            elif target_kind == "favorite" and kind == "favorite":
                selected_index = index
            elif target_kind == "group" and kind == "group" and value == target_value:
                selected_index = index
        if selected_index.isValid():
            tree.setCurrentIndex(selected_index)

    # 这个函数块负责处理iter标签manager树indexes，服务浏览器网格、侧栏或详情的当前运行路径。
    def _iter_tag_manager_tree_indexes(self, model: QStandardItemModel):
        # 这个函数块负责处理walk，服务浏览器网格、侧栏或详情的当前运行路径。
        def walk(parent: QModelIndex = QModelIndex()):
            for row in range(model.rowCount(parent)):
                index = model.index(row, 0, parent)
                yield index
                yield from walk(index)
        yield from walk()

    # 这个函数块负责处理标签manager树clicked事件或后台回调，把外部信号落到当前对象状态。
    def _on_tag_manager_tree_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        kind = str(index.data(_TAG_TREE_KIND_ROLE) or "")
        value = str(index.data(_TAG_TREE_VALUE_ROLE) or "")
        if kind == "all":
            self._set_tag_manager_mode("all")
        elif kind == "favorite":
            self._set_tag_manager_mode("favorite")
        elif kind == "untagged":
            return
        elif kind == "group":
            self._select_tag_group(value)
        elif kind in {"tag", "favorite_tag", "ungrouped_tag"}:
            self._select_tag_for_management(value, refresh=False)

    # 这个函数块负责处理show标签manager树context菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_manager_tree_context_menu(self, tree: QTreeView, pos: QPoint) -> None:
        index = tree.indexAt(pos)
        if not index.isValid():
            return
        kind = str(index.data(_TAG_TREE_KIND_ROLE) or "")
        value = str(index.data(_TAG_TREE_VALUE_ROLE) or "")
        group = str(index.data(_TAG_TREE_GROUP_ROLE) or "")
        global_pos = tree.viewport().mapToGlobal(pos)
        if kind == "group":
            self._show_tag_group_context_menu(value, global_pos)
        elif kind in {"tag", "favorite_tag", "ungrouped_tag"}:
            self._show_tag_context_menu(value, global_pos, group)

    # 这个函数块负责处理populate标签catalogpanel，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_tag_catalog_panel(self, list_layout: QVBoxLayout, tags: list[str], counts: dict[str, int]) -> None:
        search = QLineEdit()
        search.setObjectName("ResourceBrowserTagManagerSearch")
        search.setPlaceholderText(tr("card_browser.populate_tag_catalog_panel.text_f04090805c"))
        search.setClearButtonEnabled(True)
        search_text = str(getattr(self, "_tag_manager_search_text", "") or "")
        search.setText(search_text)
        search.setCursorPosition(len(search_text))
        search.textChanged.connect(self._refresh_tag_management_search)
        list_layout.addWidget(search)
        if search_text:
            search.setFocus()

        tag_scroll = ResourceFloatingScrollArea()
        tag_scroll.setObjectName("ResourceBrowserTagManagerListScroll")
        tag_scroll.setWidgetResizable(True)
        tag_list = QWidget()
        tag_list.setObjectName("ResourceBrowserTagManagerList")
        tag_list_layout = QVBoxLayout(tag_list)
        tag_list_layout.setContentsMargins(0, 0, 0, 0)
        tag_list_layout.setSpacing(10)

        filtered_tags = self._tag_manager_filtered_tags(tags, search_text)
        self._tag_manager_selected_tag = self._tag_manager_current_tag(filtered_tags)
        if not filtered_tags:
            empty = QLabel(tr("card_browser.populate_tag_catalog_panel.text_32a6ea9749"))
            empty.setObjectName("ResourceBrowserTagManagerHint")
            empty.setWordWrap(True)
            tag_list_layout.addWidget(empty)
        else:
            grouped_tags: dict[str, list[str]] = {}
            for tag in filtered_tags:
                grouped_tags.setdefault(self._tag_group_label(tag), []).append(tag)
            for group, group_tags in grouped_tags.items():
                group_label = QLabel(f"{group} ({len(group_tags)})")
                group_label.setObjectName("ResourceBrowserTagManagerGroup")
                tag_list_layout.addWidget(group_label)
                tag_list_layout.addWidget(self._make_tag_grid(group_tags, counts))
        tag_list_layout.addStretch(1)
        tag_scroll.setWidget(tag_list)
        list_layout.addWidget(tag_scroll, 1)

    # 这个函数块负责处理populate标签grouppanel，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_tag_group_panel(self, list_layout: QVBoxLayout, counts: dict[str, int]) -> None:
        group = self._current_tag_group()
        if group is None:
            self._set_tag_manager_mode("all")
            return
        name = str(group.get("name", "") or "").strip()
        group_tags = [
            str(tag or "").strip()
            for tag in list(group.get("tags") or [])
            if str(tag or "").strip() and not self._tag_is_hidden_auto_noise(str(tag or "").strip())
        ]
        header = QWidget()
        header.setObjectName("ResourceBrowserTagGroupHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        display_name = (
            tr("card_browser.ensure_builtin_tag_groups.text_492e0da986")
            if name == BUILTIN_PERSONALITY_GROUP_NAME
            else name
        )
        title = QLabel(f"{display_name} ({len(group_tags)})")
        title.setObjectName("ResourceBrowserTagGroupTitle")
        header_layout.addWidget(title)
        add_button = QPushButton("+")
        add_button.setObjectName("ResourceBrowserTagManagerAddButton")
        add_button.setFixedSize(26, 26)
        add_button.setToolTip(tr("card_browser.populate_tag_group_panel.text_df06c7a718"))
        add_button.clicked.connect(
            lambda _checked=False, value=name, anchor=add_button: self._show_tag_group_tag_picker(value, anchor)
        )
        header_layout.addWidget(add_button)
        header_layout.addStretch(1)
        list_layout.addWidget(header)

        description = QPushButton(str(group.get("description", "") or tr("card_browser.populate_tag_group_panel.text_da42a0ef8a")))
        description.setObjectName("ResourceBrowserTagGroupDescription")
        description.setCursor(Qt.CursorShape.PointingHandCursor)
        description.clicked.connect(lambda _checked=False, value=name: self._edit_tag_group_description(value))
        list_layout.addWidget(description)

        separator = QFrame()
        separator.setObjectName("ResourceBrowserTagGroupSeparator")
        separator.setFrameShape(QFrame.Shape.HLine)
        list_layout.addWidget(separator)

        tag_scroll = ResourceFloatingScrollArea()
        tag_scroll.setObjectName("ResourceBrowserTagManagerListScroll")
        tag_scroll.setWidgetResizable(True)
        tag_list = QWidget()
        tag_list.setObjectName("ResourceBrowserTagManagerList")
        tag_list_layout = QVBoxLayout(tag_list)
        tag_list_layout.setContentsMargins(0, 0, 0, 0)
        tag_list_layout.setSpacing(10)
        if group_tags:
            tag_list_layout.addWidget(self._make_tag_grid(group_tags, counts, group_name=name))
        else:
            empty = QLabel(tr("card_browser.populate_tag_group_panel.text_824ad947b0"))
            empty.setObjectName("ResourceBrowserTagManagerHint")
            tag_list_layout.addWidget(empty)
        tag_list_layout.addStretch(1)
        tag_scroll.setWidget(tag_list)
        list_layout.addWidget(tag_scroll, 1)

    # 这个函数块负责创建标签网格对象，集中处理默认值和兼容参数。
    def _make_tag_grid(self, tags: list[str], counts: dict[str, int], *, group_name: str = "") -> QWidget:
        group_host = QWidget()
        group_host.setObjectName("ResourceBrowserTagManagerGroupGrid")
        group_layout = QGridLayout(group_host)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setHorizontalSpacing(8)
        group_layout.setVerticalSpacing(8)
        for column in range(3):
            group_layout.setColumnStretch(column, 1)
        for index, tag in enumerate(tags):
            row = index // 3
            column = index % 3
            group_layout.addWidget(
                self._make_tag_manager_tag_row(
                    tag,
                    counts.get(tag, 0),
                    selected=tag == self._tag_manager_selected_tag,
                    favorite=tag in getattr(self, "_favorite_tags", set()),
                    group_name=group_name,
                ),
                row,
                column,
                Qt.AlignmentFlag.AlignLeft,
            )
        return group_host

    # 这个函数块负责处理标签manager当前标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_current_tag(self, tags: list[str]) -> str:
        current = str(getattr(self, "_tag_manager_selected_tag", "") or "")
        if current in tags:
            return current
        return tags[0] if tags else ""

    # 这个函数块负责选择标签用于management目标，统一维护选择集合和视觉状态。
    def _select_tag_for_management(self, tag: str, *, refresh: bool = True) -> None:
        tag = str(tag or "").strip()
        if not tag:
            return
        self._tag_manager_pending_single_click = ""
        self._tag_manager_selected_tag = tag
        if refresh:
            self._show_tag_management()

    # 这个函数块负责处理标签managermode，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_mode(self) -> str:
        mode = str(getattr(self, "_tag_manager_current_mode", "all") or "all")
        return mode if mode in {"all", "favorite", "group"} else "all"

    # 这个函数块负责设置标签managermode状态，确保相关控件和缓存同步变化。
    def _set_tag_manager_mode(self, mode: str) -> None:
        self._tag_manager_current_mode = mode if mode in {"all", "favorite", "group"} else "all"
        if self._tag_manager_current_mode != "group":
            self._tag_manager_selected_group = ""
        self._show_tag_management()

    # 这个函数块负责刷新标签management搜索视图或缓存，保持当前筛选和选择语义。
    def _refresh_tag_management_search(self, text: str) -> None:
        self._tag_manager_search_text = str(text or "")
        self._show_tag_management()

    # 这个函数块负责处理标签managerfiltered标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_filtered_tags(self, tags: list[str], query: str) -> list[str]:
        query = str(query or "").strip().lower()
        favorites = getattr(self, "_favorite_tags", set())
        mode = self._tag_manager_mode()
        out = [
            tag
            for tag in tags
            if (mode != "favorite" or tag in favorites)
            and (not query or query in tag.lower())
        ]
        return sorted(out, key=lambda tag: (self._tag_group_label(tag), tag.lower()))

    # 这个函数块负责处理标签group标签文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_group_label(self, tag: str) -> str:
        text = str(tag or "").strip()
        if not text:
            return "#"
        first = text[:1]
        if first.isascii() and first.isalpha():
            return first.upper()
        try:
            encoded = first.encode("gbk")
        except Exception:
            return "#"
        if len(encoded) < 2:
            return "#"
        code = encoded[0] * 256 + encoded[1]
        if code < _GBK_INITIAL_RANGES[0][0]:
            return "#"
        previous = "#"
        for boundary, initial in _GBK_INITIAL_RANGES:
            if code < boundary:
                return previous
            previous = initial
        return previous

    # 这个函数块负责同步标签management侧栏count状态，保持浏览器视图和索引缓存一致。
    def _sync_tag_management_sidebar_count(self, count: int) -> None:
        finder = getattr(self, "_find_tree_item", None)
        if not callable(finder):
            return
        try:
            item = finder(("tags", "manage"))
            if item is not None:
                item.setData(int(count), _TREE_COUNT_ROLE)
        except Exception:
            pass

    # 这个函数块负责刷新侧栏标签树视图或缓存，保持当前筛选和选择语义。
    def _refresh_sidebar_tag_tree(self, group_name: str = "") -> None:
        populate = getattr(self, "_populate_categories", None)
        if callable(populate):
            populate()
        finder = getattr(self, "_find_tree_item", None)
        tree = getattr(self, "category_tree", None)
        if not callable(finder) or tree is None:
            return
        try:
            tag_item = finder(("tags", "manage"))
            if tag_item is not None:
                tree.expand(tag_item.index())
            group_name = str(group_name or "").strip()
            if group_name:
                group_item = finder(("tag_group_manage", group_name))
                if group_item is not None:
                    tree.expand(group_item.index())
        except Exception:
            pass

    # 这个函数块负责处理标签management资源counts，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_management_resource_counts(self) -> tuple[int, int]:
        if getattr(self, "_index_mode", False) and getattr(self, "_index_cache_conn", None) is not None:
            roots_getter = getattr(self, "_index_query_roots", None)
            roots = roots_getter() if callable(roots_getter) else []
            if roots:
                try:
                    total = rb_cache.count_resource_index(self._index_cache_conn, roots=roots)
                    tagged = rb_cache.resource_index_tagged_count(self._index_cache_conn, roots=roots, source="manual")
                    return int(total), int(tagged)
                except Exception:
                    pass
        tagged = sum(1 for entry in self.entries if self._entry_manual_tags(entry))
        return len(self.entries), tagged

    # 这个函数块负责处理ensurebuiltin标签groups，服务浏览器网格、侧栏或详情的当前运行路径。
    def _ensure_builtin_tag_groups(self) -> None:
        personality_tags = self._personality_tags()
        if not personality_tags:
            return
        groups = self._normalized_tag_groups()
        target_index = -1
        for index, group in enumerate(groups):
            if str(group.get("name", "") or "").strip() == BUILTIN_PERSONALITY_GROUP_NAME:
                target_index = index
                break
        if target_index < 0:
            groups.append({"name": BUILTIN_PERSONALITY_GROUP_NAME, "description": "", "tags": personality_tags})
            self._tag_groups = groups
            self._save_tag_metadata()
            return
        current_tags = [
            str(tag or "").strip()
            for tag in list(groups[target_index].get("tags") or [])
            if str(tag or "").strip()
        ]
        changed = False
        for tag in personality_tags:
            if tag not in current_tags:
                current_tags.append(tag)
                changed = True
        if changed:
            groups[target_index]["tags"] = current_tags
            self._tag_groups = groups
            self._save_tag_metadata()

    # 这个函数块负责处理personality标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _personality_tags(self) -> list[str]:
        excluded = set(BUILTIN_AUTO_TAGS)
        index_counts = self._index_tag_counts(file_type="character", source="auto")
        if index_counts:
            return [
                tag for tag, _count in sorted(index_counts.items(), key=lambda item: (-item[1], item[0].lower()))
                if tag and tag not in excluded
            ]
        tags: set[str] = set()
        for entry in list(getattr(self, "entries", []) or []):
            if str(getattr(entry, "file_type", "") or "").strip().lower() != "character":
                continue
            for tag in self._entry_auto_tags(entry):
                text = str(tag or "").strip()
                if text and text not in excluded:
                    tags.add(text)
        counts = self._tag_counts()
        return sorted(tags, key=lambda tag: (-counts.get(tag, 0), tag.lower()))

    # 这个函数块负责处理builtinauto标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _builtin_auto_tags(self) -> set[str]:
        return {*BUILTIN_AUTO_TAGS, *self._personality_tags()}

    # 这个函数块负责处理标签can删除，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_can_delete(self, tag: str) -> bool:
        tag = str(tag or "").strip()
        if not tag:
            return False
        return self._tag_has_manual_usage(tag)

    # 这个函数块负责处理当前标签group，服务浏览器网格、侧栏或详情的当前运行路径。
    def _current_tag_group(self) -> dict[str, object] | None:
        selected = str(getattr(self, "_tag_manager_selected_group", "") or "").strip()
        groups = self._normalized_tag_groups()
        if selected:
            for group in groups:
                if str(group.get("name", "") or "").strip() == selected:
                    return group
        if groups:
            self._tag_manager_selected_group = str(groups[0].get("name", "") or "").strip()
            return groups[0]
        return None

    # 这个函数块负责处理find标签group，服务浏览器网格、侧栏或详情的当前运行路径。
    def _find_tag_group(self, name: str) -> dict[str, object] | None:
        index = self._tag_group_index(name)
        if index >= 0:
            return self._tag_groups[index]
        return None

    # 这个函数块负责处理标签group索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_group_index(self, name: str) -> int:
        name = str(name or "").strip()
        if not name:
            return -1
        groups = self._normalized_tag_groups()
        for index, group in enumerate(groups):
            if str(group.get("name", "") or "").strip() == name:
                return index
        return -1

    # 这个函数块负责选择标签group目标，统一维护选择集合和视觉状态。
    def _select_tag_group(self, name: str) -> None:
        name = str(name or "").strip()
        if self._tag_group_index(name) < 0:
            return
        self._tag_manager_current_mode = "group"
        self._tag_manager_selected_group = name
        self._show_tag_management()

    # 这个函数块负责创建标签group对象，并把初始化细节留在当前模块内。
    def _create_tag_group(self) -> None:
        name, ok = QInputDialog.getText(self, tr("card_browser.make_tag_manager_tree_header.text_baa5cf0be7"), tr("card_browser.create_tag_group.text_37da00f370"))
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return
        if self._tag_group_index(name) >= 0:
            QMessageBox.warning(self, tr("card_browser.create_tag_group.text_3aa581451e"), tr("card_browser.create_tag_group.text_7a37bcbeb5"))
            return
        groups = self._normalized_tag_groups()
        groups.append({"name": name, "description": "", "tags": []})
        self._tag_groups = groups
        self._save_tag_metadata()
        self._refresh_sidebar_tag_tree(name)
        self._select_tag_group(name)

    # 这个函数块负责处理重命名标签group，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_tag_group(self, name: str) -> None:
        groups = self._normalized_tag_groups()
        index = self._tag_group_index(name)
        if index < 0:
            return
        new_name, ok = QInputDialog.getText(self, tr("card_browser.rename_tag_group.text_328bd36796"), tr("card_browser.rename_tag_group.text_80f6cd1e78"), text=name)
        if not ok:
            return
        new_name = str(new_name or "").strip()
        if not new_name or new_name == name:
            return
        if any(
            str(group.get("name", "") or "").strip() == new_name
            for other_index, group in enumerate(groups)
            if other_index != index
        ):
            QMessageBox.warning(self, tr("card_browser.rename_tag_group.text_cacbbdb813"), tr("card_browser.create_tag_group.text_7a37bcbeb5"))
            return
        groups[index]["name"] = new_name
        self._tag_groups = groups
        self._tag_manager_selected_group = new_name
        self._save_tag_metadata()
        self._refresh_sidebar_tag_tree(new_name)
        self._show_tag_management()

    # 这个函数块负责处理删除标签group，服务浏览器网格、侧栏或详情的当前运行路径。
    def _delete_tag_group(self, name: str) -> None:
        group = self._find_tag_group(name)
        if group is None:
            return
        reply = QMessageBox.question(
            self,
            tr("card_browser.delete_tag_group.text_98ccb96830"),
            tr("card_browser.delete_tag_group.text_e47c1400be", value1=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._tag_groups = [
            value for value in self._normalized_tag_groups()
            if str(value.get("name", "") or "").strip() != name
        ]
        self._tag_manager_selected_group = ""
        self._save_tag_metadata()
        self._refresh_sidebar_tag_tree()
        self._show_tag_management()

    # 这个函数块负责处理edit标签groupdescription，服务浏览器网格、侧栏或详情的当前运行路径。
    def _edit_tag_group_description(self, name: str) -> None:
        group = self._find_tag_group(name)
        if group is None:
            return
        text, ok = QInputDialog.getText(
            self,
            tr("card_browser.edit_tag_group_description.text_e636442a5d"),
            tr("card_browser.edit_tag_group_description.text_8390a0c003"),
            text=str(group.get("description", "") or ""),
        )
        if not ok:
            return
        group["description"] = str(text or "").strip()
        self._save_tag_metadata()
        self._show_tag_management()

    # 这个函数块负责处理show标签group标签picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_group_tag_picker(self, name: str, anchor: QWidget) -> None:
        name = str(name or "").strip()
        if self._find_tag_group(name) is None:
            return
        popup = getattr(self, "tag_group_picker_popup", None)
        if popup is None:
            popup = QFrame(self)
            popup.setObjectName("ResourceBrowserTagGroupPickerPopup")
            popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            popup.destroyed.connect(lambda *_: self._forget_tag_group_tag_picker())
            popup_layout = QVBoxLayout(popup)
            popup_layout.setContentsMargins(10, 10, 10, 8)
            popup_layout.setSpacing(8)

            search = QLineEdit()
            search.setObjectName("ResourceBrowserTagGroupPickerSearch")
            search.setPlaceholderText(tr("card_browser.show_tag_group_tag_picker.text_16ad6d3cd0"))
            search.setClearButtonEnabled(True)
            search.textChanged.connect(lambda *_: self._refresh_tag_group_tag_picker())
            search.installEventFilter(self)
            popup_layout.addWidget(search)

            scroll = ResourceFloatingScrollArea()
            scroll.setObjectName("ResourceBrowserTagGroupPickerScroll")
            scroll.setWidgetResizable(True)
            list_host = QWidget()
            list_host.setObjectName("ResourceBrowserTagGroupPickerList")
            list_layout = QVBoxLayout(list_host)
            list_layout.setContentsMargins(0, 0, 0, 0)
            list_layout.setSpacing(6)
            scroll.setWidget(list_host)
            popup_layout.addWidget(scroll, 1)

            footer = QLabel(tr("card_browser.show_tag_group_tag_picker.text_49dfe336c3"))
            footer.setObjectName("ResourceBrowserTagGroupPickerFooter")
            popup_layout.addWidget(footer)

            close_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), popup)
            close_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            close_shortcut.activated.connect(self._close_tag_group_tag_picker)

            self.tag_group_picker_popup = popup
            self.tag_group_picker_search = search
            self.tag_group_picker_list = list_layout
            popup.installEventFilter(self)

        self._tag_group_picker_group = name
        self._position_tag_group_tag_picker(anchor)
        self._refresh_tag_group_tag_picker()
        popup.show()
        popup.raise_()
        if self.tag_group_picker_search is not None:
            self.tag_group_picker_search.setFocus()

    # 这个函数块负责忘记标签group标签picker状态，把用户移除动作同步到缓存。
    def _forget_tag_group_tag_picker(self) -> None:
        self.tag_group_picker_popup = None
        self.tag_group_picker_search = None
        self.tag_group_picker_list = None
        self._tag_group_picker_group = ""

    # 这个函数块负责关闭标签group标签picker相关 UI 或后台资源，避免残留引用。
    def _close_tag_group_tag_picker(self) -> None:
        popup = getattr(self, "tag_group_picker_popup", None)
        if popup is not None:
            popup.close()
        self._forget_tag_group_tag_picker()

    # 这个函数块负责处理position标签group标签picker，服务浏览器网格、侧栏或详情的当前运行路径。
    def _position_tag_group_tag_picker(self, anchor: QWidget) -> None:
        popup = getattr(self, "tag_group_picker_popup", None)
        if popup is None:
            return
        width = 340
        height = min(420, max(300, self.height() - 180))
        pos = anchor.mapTo(self, QPoint(anchor.width() + 8, 0))
        x = pos.x()
        y = max(76, pos.y())
        if x + width > self.width() - 260:
            x = max(12, anchor.mapTo(self, QPoint(0, 0)).x() - width - 8)
        if y + height > self.height() - 20:
            y = max(76, self.height() - height - 20)
        popup.setGeometry(x, y, width, height)

    # 这个函数块负责刷新标签group标签picker视图或缓存，保持当前筛选和选择语义。
    def _refresh_tag_group_tag_picker(self) -> None:
        layout = getattr(self, "tag_group_picker_list", None)
        if layout is None:
            return
        self._clear_layout(layout)
        group_name = str(getattr(self, "_tag_group_picker_group", "") or "").strip()
        group = self._find_tag_group(group_name)
        if group is None:
            self._close_tag_group_tag_picker()
            return
        selected_tags = [
            str(tag or "").strip()
            for tag in list(group.get("tags") or [])
            if str(tag or "").strip() and not self._tag_is_hidden_auto_noise(str(tag or "").strip())
        ]
        selected_set = set(selected_tags)
        query = ""
        search = getattr(self, "tag_group_picker_search", None)
        if search is not None:
            query = search.text().strip().lower()
        all_tags = [tag for tag in self._all_tags() if not query or query in tag.lower()]
        selected = [tag for tag in selected_tags if tag in all_tags]
        others = [tag for tag in all_tags if tag not in selected_set]
        counts = self._tag_counts()

        if selected:
            self._add_tag_group_picker_section(f"{group_name} ({len(selected)})")
            layout.addWidget(self._make_tag_group_picker_grid(group_name, selected, counts, selected=True))
        if selected and others:
            separator = QFrame()
            separator.setObjectName("ResourceBrowserTagGroupPickerSeparator")
            separator.setFrameShape(QFrame.Shape.HLine)
            layout.addWidget(separator)
        if others:
            self._add_tag_group_picker_section(tr("card_browser.refresh_tag_group_tag_picker.text_7794dc7f4a", value1=len(others)))
            layout.addWidget(self._make_tag_group_picker_grid(group_name, others, counts, selected=False))
        if not selected and not others:
            empty = QLabel(tr("card_browser.refresh_tag_group_tag_picker.text_f5d5de26db"))
            empty.setObjectName("ResourceBrowserTagGroupPickerEmpty")
            layout.addWidget(empty)
        layout.addStretch(1)

    # 这个函数块负责处理添加标签grouppickersection，服务浏览器网格、侧栏或详情的当前运行路径。
    def _add_tag_group_picker_section(self, text: str) -> None:
        layout = getattr(self, "tag_group_picker_list", None)
        if layout is None:
            return
        label = QLabel(text)
        label.setObjectName("ResourceBrowserTagGroupPickerSection")
        layout.addWidget(label)

    # 这个函数块负责创建标签grouppicker网格对象，集中处理默认值和兼容参数。
    def _make_tag_group_picker_grid(
        self,
        group_name: str,
        tags: list[str],
        counts: dict[str, int],
        *,
        selected: bool,
    ) -> QWidget:
        host = QWidget()
        host.setObjectName("ResourceBrowserTagGroupPickerGrid")
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        for column in range(2):
            grid.setColumnStretch(column, 1)
        for index, tag in enumerate(tags):
            row = index // 2
            column = index % 2
            grid.addWidget(
                self._make_tag_group_picker_row(group_name, tag, counts.get(tag, 0), selected=selected),
                row,
                column,
            )
        return host

    # 这个函数块负责创建标签grouppicker行对象，集中处理默认值和兼容参数。
    def _make_tag_group_picker_row(self, group_name: str, tag: str, count: int, *, selected: bool) -> QPushButton:
        prefix = "\u2713 " if selected else "\u2022 "
        suffix = f" ({count})" if count > 0 else ""
        button = QPushButton(f"{prefix}{builtin_auto_tag_label(tag)}{suffix}")
        button.setObjectName("ResourceBrowserTagGroupPickerRow")
        button.setProperty("selected", "true" if selected else "false")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(32)
        button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        button.installEventFilter(self)
        button.clicked.connect(
            lambda _checked=False, value=tag, enabled=not selected: self._set_tag_in_group(group_name, value, enabled)
        )
        return button

    # 这个函数块负责设置标签ingroup状态，确保相关控件和缓存同步变化。
    def _set_tag_in_group(self, group_name: str, tag: str, enabled: bool) -> None:
        groups = self._normalized_tag_groups()
        index = self._tag_group_index(group_name)
        if index < 0:
            return
        tag = str(tag or "").strip()
        if not tag:
            return
        tags = [
            str(value or "").strip()
            for value in list(groups[index].get("tags") or [])
            if str(value or "").strip()
        ]
        if enabled and tag not in tags:
            tags.append(tag)
        elif not enabled:
            tags = [value for value in tags if value != tag]
        groups[index]["tags"] = tags
        self._tag_groups = groups
        self._save_tag_metadata()
        self._refresh_sidebar_tag_tree(group_name)
        self._show_tag_management()
        self._refresh_tag_group_tag_picker()
        popup = getattr(self, "tag_group_picker_popup", None)
        if popup is not None:
            popup.show()
            popup.raise_()

    # 这个函数块负责处理事件筛选，服务浏览器网格、侧栏或详情的当前运行路径。
    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            popup = getattr(self, "tag_group_picker_popup", None)
            if popup is not None and (watched is popup or popup.isAncestorOf(watched)):
                self._close_tag_group_tag_picker()
                event.accept()
                return True
        return super().eventFilter(watched, event)

    # 这个函数块负责处理移除标签来源group，服务浏览器网格、侧栏或详情的当前运行路径。
    def _remove_tag_from_group(self, group_name: str, tag: str) -> None:
        group = self._find_tag_group(group_name)
        if group is None:
            return
        group["tags"] = [
            str(value or "").strip()
            for value in list(group.get("tags") or [])
            if str(value or "").strip() and str(value or "").strip() != str(tag or "").strip()
        ]
        self._save_tag_metadata()
        self._refresh_sidebar_tag_tree(group_name)
        self._show_tag_management()

    # 这个函数块负责创建标签managernav行对象，集中处理默认值和兼容参数。
    def _make_tag_manager_nav_row(self, label: str, count: int, *, selected: bool, callback=None) -> QPushButton:
        button = QPushButton(f"{label}    {count}")
        button.setObjectName("ResourceBrowserTagManagerNavRow")
        button.setProperty("selected", "true" if selected else "false")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(34)
        if callback is not None:
            button.clicked.connect(callback)
        return button

    # 这个函数块负责创建标签managergroupheader对象，集中处理默认值和兼容参数。
    def _make_tag_manager_group_header(self, count: int) -> QWidget:
        header = QWidget()
        header.setObjectName("ResourceBrowserTagManagerSectionHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(6)
        label = QLabel(tr("card_browser.make_tag_manager_group_header.text_3e4ee8cf09", value1=count) if count else tr("card_browser.make_tag_manager_group_header.text_1cd262d131"))
        label.setObjectName("ResourceBrowserTagManagerSectionInline")
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        add_button = QPushButton("+")
        add_button.setObjectName("ResourceBrowserTagManagerAddButton")
        add_button.setProperty("compact", "true")
        add_button.setFixedSize(16, 16)
        add_button.setToolTip(tr("card_browser.make_tag_manager_tree_header.text_baa5cf0be7"))
        add_button.clicked.connect(self._create_tag_group)
        layout.addWidget(add_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    # 这个函数块负责创建标签managergroup行对象，集中处理默认值和兼容参数。
    def _make_tag_manager_group_row(self, name: str, count: int, *, selected: bool) -> QPushButton:
        button = QPushButton(f"{name}    {count}")
        button.setObjectName("ResourceBrowserTagManagerGroupRow")
        button.setProperty("selected", "true" if selected else "false")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(34)
        button.clicked.connect(lambda _checked=False, value=name: self._select_tag_group(value))
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda pos, value=name, row=button: self._show_tag_group_context_menu(value, row.mapToGlobal(pos))
        )
        return button

    # 这个函数块负责创建标签manager标签行对象，集中处理默认值和兼容参数。
    def _make_tag_manager_tag_row(
        self,
        tag: str,
        count: int,
        *,
        selected: bool,
        favorite: bool,
        group_name: str = "",
    ) -> QPushButton:
        prefix = "\u2605 " if favorite else ""
        display_tag = builtin_auto_tag_label(tag)
        button = _TagManagerTagButton(tag, f"{prefix}{display_tag}  {count}")
        button.setObjectName("ResourceBrowserTagManagerTagRow")
        button.setProperty("selected", "true" if selected else "false")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(30)
        button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        button.setStyleSheet(self._tag_manager_chip_stylesheet(tag))
        button.setToolTip(f"{display_tag}  ({count})")
        button.clicked.connect(lambda _checked=False, value=tag: self._select_tag_for_management(value))
        button.doubleClicked.connect(lambda value: self._select_tag_for_management(value))
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda pos, value=tag, row=button, group=group_name: self._show_tag_context_menu(value, row.mapToGlobal(pos), group)
        )
        return button

    # 这个函数块负责处理标签managerchipstylesheet，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_manager_chip_stylesheet(self, tag: str) -> str:
        red, green, blue = self._tag_chip_color(tag)
        text_red, text_green, text_blue, text_alpha = self._tag_chip_text_color(tag)
        return f"""
            QPushButton#ResourceBrowserTagManagerTagRow {{
                background-color: rgba({red}, {green}, {blue}, 58);
                color: rgba({text_red}, {text_green}, {text_blue}, {text_alpha});
                border: 1px solid rgba({red}, {green}, {blue}, 138);
                border-radius: 7px;
                padding: 6px 9px 3px 9px;
                text-align: left;
                font-weight: 800;
            }}
            QPushButton#ResourceBrowserTagManagerTagRow:hover {{
                background-color: rgba({red}, {green}, {blue}, 76);
                border-color: rgba({red}, {green}, {blue}, 170);
                color: rgba({text_red}, {text_green}, {text_blue}, {text_alpha});
            }}
            QPushButton#ResourceBrowserTagManagerTagRow:pressed {{
                background-color: rgba({red}, {green}, {blue}, 92);
                border-color: rgba({red}, {green}, {blue}, 190);
            }}
            QPushButton#ResourceBrowserTagManagerTagRow[selected="true"] {{
                background-color: rgba({red}, {green}, {blue}, 86);
                border-color: rgba({red}, {green}, {blue}, 190);
                color: rgba({text_red}, {text_green}, {text_blue}, {text_alpha});
            }}
        """

    # 这个函数块负责处理show标签context菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_context_menu(self, tag: str, global_pos, group_name: str = "") -> None:
        tag = str(tag or "").strip()
        if not tag:
            return
        self._tag_manager_selected_tag = tag
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        remove_from_group_action = None
        if group_name:
            remove_from_group_action = menu.addAction(tr("card_browser.show_tag_context_menu.text_753f2e7d8c"))
            menu.addSeparator()
        favorite_tags = getattr(self, "_favorite_tags", set())
        favorite_action = menu.addAction(tr("card_browser.show_tag_context_menu.text_fcd0c9e5b8") if tag in favorite_tags else tr("card_browser.show_tag_context_menu.text_5553205c02"))
        rename_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_1cd80fd7a8"))
        rename_action.setEnabled(self._tag_has_manual_usage(tag))
        menu.addSeparator()
        delete_action = menu.addAction(tr("card_browser.show_tag_context_menu.text_ff6fe44cc4"))
        delete_action.setEnabled(self._tag_can_delete(tag))

        action = menu.exec(global_pos)
        if remove_from_group_action is not None and action == remove_from_group_action:
            self._remove_tag_from_group(group_name, tag)
        elif action == favorite_action:
            self._toggle_favorite_tag(tag)
        elif action == rename_action:
            self._rename_tag(tag)
        elif action == delete_action:
            self._delete_tag(tag)

    # 这个函数块负责处理show标签groupcontext菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_group_context_menu(self, name: str, global_pos) -> None:
        name = str(name or "").strip()
        if not name:
            return
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        rename_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_1cd80fd7a8"))
        menu.addSeparator()
        delete_action = menu.addAction(tr("card_browser.delete_tag_group.text_98ccb96830"))
        action = menu.exec(global_pos)
        if action == rename_action:
            self._rename_tag_group(name)
        elif action == delete_action:
            self._delete_tag_group(name)

    # 这个函数块负责处理togglefavorite标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_favorite_tag(self, tag: str) -> None:
        favorites = getattr(self, "_favorite_tags", set())
        if tag in favorites:
            favorites.remove(tag)
        else:
            favorites.add(tag)
        self._favorite_tags = favorites
        self._save_tag_metadata()
        self._show_tag_management()

    # 这个函数块负责处理重命名标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_tag(self, tag: str) -> None:
        new_tag, ok = QInputDialog.getText(self, tr("card_browser.rename_tag.text_190d93375e"), tr("card_browser.rename_tag.text_6e4c72bba8"), text=tag)
        if not ok:
            return
        new_tag = str(new_tag or "").strip()
        if not self._detail_tag_text_is_valid(new_tag):
            return
        if new_tag == tag:
            return
        if new_tag in self._all_tags():
            QMessageBox.warning(self, tr("card_browser.rename_tag.text_51e6f3e033"), tr("card_browser.rename_tag.text_1e77036939"))
            return
        use_json_tags = self._index_cache_conn is None
        if use_json_tags:
            for key, values in list(self._tag_metadata.items()):
                changed = False
                renamed: list[str] = []
                for value in list(values or []):
                    text = str(value).strip()
                    if text == tag:
                        text = new_tag
                        changed = True
                    if text and text not in renamed:
                        renamed.append(text)
                if changed:
                    if renamed:
                        self._tag_metadata[key] = renamed
                    else:
                        self._tag_metadata.pop(key, None)
        for entry in self.entries:
            if tag not in self._entry_manual_tags(entry):
                continue
            entry.tags = [new_tag if value == tag else value for value in self._entry_manual_tags(entry)]
            if use_json_tags:
                self._tag_metadata[_path_key(entry.path)] = list(entry.tags)
        for group in self._normalized_tag_groups():
            group["tags"] = [new_tag if value == tag else value for value in list(group.get("tags") or [])]
        favorites = getattr(self, "_favorite_tags", set())
        if tag in favorites:
            favorites.remove(tag)
            favorites.add(new_tag)
        self._favorite_tags = favorites
        self._tag_manager_selected_tag = new_tag
        if self._index_cache_conn is not None:
            try:
                rb_cache.rename_resource_user_tag(self._index_cache_conn, tag, new_tag)
            except Exception:
                pass
        self._save_tag_metadata()
        self._store_report_entries(self.report, self.entries)
        self._store_persistent_browser_snapshot()
        self._populate_categories()
        self._show_tag_management()
        if self.selected_entry is not None:
            self._update_detail_tags(self.selected_entry)

    # 这个函数块负责处理删除标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _delete_tag(self, tag: str) -> None:
        reply = QMessageBox.question(
            self,
            tr("card_browser.show_tag_context_menu.text_ff6fe44cc4"),
            tr("card_browser.delete_tag.text_1d34d74ad6", value1=tag),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        use_json_tags = self._index_cache_conn is None
        if use_json_tags:
            for key, values in list(self._tag_metadata.items()):
                tags = [
                    str(value).strip()
                    for value in list(values or [])
                    if str(value).strip() and str(value).strip() != tag
                ]
                if tags:
                    self._tag_metadata[key] = tags
                else:
                    self._tag_metadata.pop(key, None)
        for entry in self.entries:
            if tag not in self._entry_manual_tags(entry):
                continue
            tags = [value for value in self._entry_manual_tags(entry) if value != tag]
            entry.tags = tags
            if use_json_tags:
                key = _path_key(entry.path)
                if tags:
                    self._tag_metadata[key] = tags
                else:
                    self._tag_metadata.pop(key, None)
        favorites = getattr(self, "_favorite_tags", set())
        favorites.discard(tag)
        self._favorite_tags = favorites
        for group in self._normalized_tag_groups():
            group["tags"] = [
                value for value in list(group.get("tags") or [])
                if str(value or "").strip() != tag
            ]
        self._tag_manager_selected_tag = ""
        if self._index_cache_conn is not None:
            try:
                rb_cache.delete_resource_user_tag(self._index_cache_conn, tag)
            except Exception:
                pass
        self._save_tag_metadata()
        self._store_report_entries(self.report, self.entries)
        self._store_persistent_browser_snapshot()
        self._populate_categories()
        self._show_tag_management()
        if self.selected_entry is not None:
            self._update_detail_tags(self.selected_entry)

    # 这个函数块负责处理show标签management详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_tag_management_detail(self, tags: list[str], tagged_count: int, total_count: int | None = None) -> None:
        self._close_detail_tag_picker()
        self._set_detail_mode(folder=False)
        self.selected_folder_path = None
        self.selected_folder_key = None
        self.selected_entry = None
        self.detail_preview.setVisible(False)
        self.detail_palette.setVisible(False)
        self._set_detail_tag_panel_visible(False)
        self._set_detail_name_text(tr("card_browser.show_tag_management.text_7c5caf11ab", value1=len(tags)), editable=False)
        total = len(self.entries) if total_count is None else int(total_count)
        self.detail_text.setText(self._detail_info_theme_html([
            (tr("card_browser.show_tag_management_detail.text_c6b1cac6c0"), str(len(tags))),
            (tr("card_browser.show_tag_management_detail.text_eeff3c75c4"), str(tagged_count)),
            (tr("card_browser.show_tag_management_detail.text_0ea1d7b06a"), str(max(0, total - tagged_count))),
        ]))
        self.btn_open.setVisible(False)
        single_actions = getattr(self, "detail_single_actions", None)
        if single_actions is not None:
            single_actions.setVisible(False)
