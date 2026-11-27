# 卡片浏览器流式布局：给旧卡片控件路径保留自适应排列能力。
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout

# 这个类块封装资源Flow布局，集中维护浏览器 UI 核心的状态和回调。
class ResourceFlowLayout(QLayout):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        parent=None,
        *,
        horizontal_spacing: int = 7,
        vertical_spacing: int = 7,
        preferred_item_width: int = 0,
        fill_rows: bool = False,
        max_columns: int = 0,
        expand_last_single: bool = False,
        center_row_items: bool = False,
    ):
        super().__init__(parent)
        self._items = []
        self._horizontal_spacing = int(horizontal_spacing)
        self._vertical_spacing = int(vertical_spacing)
        self._preferred_item_width = max(0, int(preferred_item_width))
        self._fill_rows = bool(fill_rows)
        self._max_columns = max(0, int(max_columns))
        self._expand_last_single = bool(expand_last_single)
        self._center_row_items = bool(center_row_items)

    # 这个函数块负责处理添加条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def addItem(self, item) -> None:
        self._items.append(item)

    # 这个函数块负责处理添加Stretch，服务浏览器网格、侧栏或详情的当前运行路径。
    def addStretch(self, *_args) -> None:
        return

    # 这个函数块负责处理count，服务浏览器网格、侧栏或详情的当前运行路径。
    def count(self) -> int:
        return len(self._items)

    # 这个函数块负责处理条目At，服务浏览器网格、侧栏或详情的当前运行路径。
    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    # 这个函数块负责处理takeAt，服务浏览器网格、侧栏或详情的当前运行路径。
    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    # 这个函数块负责处理移除Widget，服务浏览器网格、侧栏或详情的当前运行路径。
    def removeWidget(self, widget) -> None:
        for index, item in enumerate(list(self._items)):
            if item.widget() is widget:
                self._items.pop(index)
                self.invalidate()
                return

    # 这个函数块负责处理条目is可见，服务浏览器网格、侧栏或详情的当前运行路径。
    def _item_is_visible(self, item) -> bool:
        widget = item.widget()
        if widget is not None and widget.isHidden():
            return False
        return not item.isEmpty()

    # 这个函数块负责处理expandingDirections，服务浏览器网格、侧栏或详情的当前运行路径。
    def expandingDirections(self):
        if self._fill_rows:
            return Qt.Orientation.Horizontal
        return Qt.Orientation(0)

    # 这个函数块负责处理has高度用于宽度，服务浏览器网格、侧栏或详情的当前运行路径。
    def hasHeightForWidth(self) -> bool:
        return True

    # 这个函数块负责处理高度用于宽度，服务浏览器网格、侧栏或详情的当前运行路径。
    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, int(width), 0), test_only=True)

    # 这个函数块负责处理setGeometry，服务浏览器网格、侧栏或详情的当前运行路径。
    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    # 这个函数块负责处理尺寸Hint，服务浏览器网格、侧栏或详情的当前运行路径。
    def sizeHint(self) -> QSize:
        return self.minimumSize()

    # 这个函数块负责处理minimum尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not self._item_is_visible(item):
                continue
            size = size.expandedTo(item.minimumSize())
        if self._preferred_item_width > 0:
            size.setWidth(min(size.width(), self._preferred_item_width))
        left, top, right, bottom = self.getContentsMargins()
        size += QSize(left + right, top + bottom)
        return size

    # 这个函数块负责处理do布局，服务浏览器网格、侧栏或详情的当前运行路径。
    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        left, top, right, bottom = self.getContentsMargins()
        effective = rect.adjusted(left, top, -right, -bottom)
        x = effective.x()
        y = effective.y()
        line_height = 0
        row_items = []

        def place_row() -> None:
            if test_only:
                return
            for row_item, row_x, row_hint in row_items:
                offset = (line_height - row_hint.height()) // 2 if self._center_row_items else 0
                row_item.setGeometry(QRect(QPoint(row_x, y + offset), row_hint))
        visible_items = [item for item in self._items if self._item_is_visible(item)]
        item_width = 0
        columns = 0
        if self._fill_rows and visible_items:
            available_width = max(0, effective.width())
            minimum_item_width = max(item.minimumSize().width() for item in visible_items)
            preferred = max(self._preferred_item_width, minimum_item_width)
            columns = max(1, (available_width + self._horizontal_spacing) // max(1, preferred + self._horizontal_spacing))
            if self._max_columns > 0:
                columns = min(columns, self._max_columns)
            item_width = max(1, (available_width - self._horizontal_spacing * (columns - 1)) // columns)
        for index, item in enumerate(visible_items):
            if item.isEmpty():
                continue
            hint = item.sizeHint().expandedTo(item.minimumSize())
            if item_width > 0:
                hint.setWidth(item_width)
                remaining = len(visible_items) - index
                is_last_single = (
                    self._expand_last_single
                    and columns > 1
                    and remaining == 1
                    and x == effective.x()
                )
                if is_last_single:
                    hint.setWidth(max(1, effective.width()))
            # Word-wrapped card content needs more vertical room as the flow
            # narrows it into columns.  QWidgetItem's width-aware height is
            # the reliable value here; the plain sizeHint still reflects the
            # widget's unconstrained, usually single-line width.
            if item.hasHeightForWidth():
                width_aware_height = item.heightForWidth(hint.width())
                if width_aware_height >= 0:
                    hint.setHeight(max(hint.height(), width_aware_height))
            next_x = x + hint.width() + self._horizontal_spacing
            if (
                next_x - self._horizontal_spacing > effective.x() + effective.width()
                and line_height > 0
            ):
                place_row()
                row_items.clear()
                x = effective.x()
                y += line_height + self._vertical_spacing
                next_x = x + hint.width() + self._horizontal_spacing
                line_height = 0
            row_items.append((item, x, hint))
            x = next_x
            line_height = max(line_height, hint.height())
        place_row()
        return y + line_height - rect.y() + bottom
