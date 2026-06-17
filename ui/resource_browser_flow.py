from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout

class ResourceFlowLayout(QLayout):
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
    ):
        super().__init__(parent)
        self._items = []
        self._horizontal_spacing = int(horizontal_spacing)
        self._vertical_spacing = int(vertical_spacing)
        self._preferred_item_width = max(0, int(preferred_item_width))
        self._fill_rows = bool(fill_rows)
        self._max_columns = max(0, int(max_columns))
        self._expand_last_single = bool(expand_last_single)

    def addItem(self, item) -> None:
        self._items.append(item)

    def addStretch(self, *_args) -> None:
        return

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def removeWidget(self, widget) -> None:
        for index, item in enumerate(list(self._items)):
            if item.widget() is widget:
                self._items.pop(index)
                self.invalidate()
                return

    def _item_is_visible(self, item) -> bool:
        widget = item.widget()
        if widget is not None and widget.isHidden():
            return False
        return not item.isEmpty()

    def expandingDirections(self):
        if self._fill_rows:
            return Qt.Orientation.Horizontal
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, int(width), 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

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

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        left, top, right, bottom = self.getContentsMargins()
        effective = rect.adjusted(left, top, -right, -bottom)
        x = effective.x()
        y = effective.y()
        line_height = 0
        visible_items = [item for item in self._items if self._item_is_visible(item)]
        item_width = 0
        columns = 0
        if self._fill_rows and visible_items:
            available_width = max(0, effective.width())
            preferred = self._preferred_item_width or max(item.minimumSize().width() for item in visible_items)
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
            next_x = x + hint.width() + self._horizontal_spacing
            if next_x - self._horizontal_spacing > effective.right() and line_height > 0:
                x = effective.x()
                y += line_height + self._vertical_spacing
                next_x = x + hint.width() + self._horizontal_spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + bottom

