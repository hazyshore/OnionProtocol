# 卡片浏览器排序：维护按名称、时间、类型等排序规则。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QMenu, QPushButton

from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


_SORT_LABELS = {
    "time": tr("card_browser.module.text_89b4aa6364"),
    "name": tr("card_browser.module.text_364bd1bf05"),
    "size": tr("card_browser.module.text_fd20702c73"),
}


# 这个类块封装资源排序按钮，集中维护浏览器 UI 核心的状态和回调。
class ResourceSortButton(QPushButton):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText("")

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        key = str(self.property("sort_key") or "name")
        descending = bool(self.property("sort_descending"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = self.palette().buttonText().color()
        if not color.isValid():
            color = QColor("#f8f8f2")
        if not self.isEnabled():
            color = QColor("#6f7488")
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        rect = self.rect().adjusted(11, 7, -11, -7)
        if key == "time":
            self._paint_time_icon(painter, rect, descending, color)
        elif key == "size":
            self._paint_size_icon(painter, rect, descending, color)
        else:
            self._paint_name_icon(painter, rect, descending, color)
        painter.end()

    # 这个函数块负责绘制arrow内容，保持绘制路径独立于数据查询。
    def _paint_arrow(self, painter: QPainter, x: float, top: float, bottom: float, descending: bool) -> None:
        if descending:
            painter.drawLine(int(x), int(top), int(x), int(bottom))
            painter.drawLine(int(x), int(bottom), int(x - 3), int(bottom - 3))
            painter.drawLine(int(x), int(bottom), int(x + 3), int(bottom - 3))
        else:
            painter.drawLine(int(x), int(bottom), int(x), int(top))
            painter.drawLine(int(x), int(top), int(x - 3), int(top + 3))
            painter.drawLine(int(x), int(top), int(x + 3), int(top + 3))

    # 这个函数块负责绘制nameicon内容，保持绘制路径独立于数据查询。
    def _paint_name_icon(self, painter: QPainter, rect, descending: bool, color: QColor) -> None:
        top_text, bottom_text = ("Z", "A") if descending else ("A", "Z")
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSize(7)
        painter.setFont(font)
        painter.setPen(color)
        text_rect = QRectF(rect.left(), rect.top() - 1, 12, rect.height() + 2)
        painter.drawText(QRectF(text_rect.left(), text_rect.top(), text_rect.width(), text_rect.height() / 2), Qt.AlignmentFlag.AlignCenter, top_text)
        painter.drawText(QRectF(text_rect.left(), text_rect.center().y() - 1, text_rect.width(), text_rect.height() / 2), Qt.AlignmentFlag.AlignCenter, bottom_text)
        painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        self._paint_arrow(painter, rect.right() - 3, rect.top() + 1, rect.bottom() - 1, not descending)

    # 这个函数块负责绘制timeicon内容，保持绘制路径独立于数据查询。
    def _paint_time_icon(self, painter: QPainter, rect, descending: bool, color: QColor) -> None:
        clock = QRectF(rect.left(), rect.top() + 1, 13, 13)
        painter.setPen(QPen(color, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawEllipse(clock)
        center = clock.center()
        painter.drawLine(center, QPointF(center.x(), center.y() - 4))
        painter.drawLine(center, QPointF(center.x() + 3, center.y() + 1.5))
        self._paint_arrow(painter, rect.right() - 3, rect.top() + 1, rect.bottom() - 1, descending)

    # 这个函数块负责绘制尺寸icon内容，保持绘制路径独立于数据查询。
    def _paint_size_icon(self, painter: QPainter, rect, descending: bool, color: QColor) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        widths = [12, 8.5, 5] if descending else [5, 8.5, 12]
        left = rect.left()
        top = rect.top() + 2
        for index, width in enumerate(widths):
            y = top + index * 5
            painter.drawRoundedRect(QRectF(left, y, width, 2.7), 1.3, 1.3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        self._paint_arrow(painter, rect.right() - 3, rect.top() + 1, rect.bottom() - 1, descending)


# 这个类块封装资源浏览器排序Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserSortMixin:
    # 这个函数块负责创建排序按钮对象，集中处理默认值和兼容参数。
    def _make_sort_button(self) -> QPushButton:
        button = ResourceSortButton()
        button.setObjectName("ResourceBrowserSortButton")
        button.setFixedSize(42, 30)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self._show_sort_menu)
        self.resource_btn_sort = button
        self._update_sort_button()
        return button

    # 这个函数块负责处理show排序菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_sort_menu(self) -> None:
        button = getattr(self, "resource_btn_sort", None)
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")

        for mode, label in (("time", tr("card_browser.show_sort_menu.text_3d136b7951")), ("name", tr("card_browser.show_sort_menu.text_0ad2250713")), ("size", tr("card_browser.show_sort_menu.text_ee9a3bcc8e"))):
            direction = self._sort_direction_text(mode)
            action = menu.addAction(f"{label}（{direction}）")
            action.setCheckable(True)
            action.setChecked(str(getattr(self, "_sort_key", "name") or "name") == mode)
            action.triggered.connect(lambda _checked=False, value=mode: self._set_sort_mode(value))

        if button is not None:
            menu.exec(button.mapToGlobal(button.rect().bottomRight()))
        else:
            menu.exec()

    # 这个函数块负责设置排序mode状态，确保相关控件和缓存同步变化。
    def _set_sort_mode(self, mode: str) -> None:
        mode = str(mode or "name").strip().lower()
        if mode not in _SORT_LABELS:
            mode = "name"
        changed = mode != str(getattr(self, "_sort_key", "name") or "name")
        if changed:
            self._sort_key = mode
            self._sort_descending = mode in {"time", "size"}
        else:
            self._sort_descending = not bool(getattr(self, "_sort_descending", False))
        self._update_sort_button()
        self._apply_filters()

    # 这个函数块负责处理toggle排序direction，服务浏览器网格、侧栏或详情的当前运行路径。
    def _toggle_sort_direction(self) -> None:
        self._sort_descending = not bool(getattr(self, "_sort_descending", False))
        self._update_sort_button()
        self._apply_filters()

    # 这个函数块负责更新排序按钮状态，避免调用方直接改多个控件。
    def _update_sort_button(self) -> None:
        button = getattr(self, "resource_btn_sort", None)
        if button is None:
            return
        key = str(getattr(self, "_sort_key", "name") or "name")
        label = _SORT_LABELS.get(key, tr("card_browser.module.text_364bd1bf05"))
        descending = bool(getattr(self, "_sort_descending", False))
        button.setProperty("sort_key", key)
        button.setProperty("sort_descending", descending)
        button.setToolTip(tr("card_browser.update_sort_button.text_c05da34d73", value1=label, value2=self._sort_direction_text(key)))
        button.update()

    # 这个函数块负责处理默认排序descending用于，服务浏览器网格、侧栏或详情的当前运行路径。
    def _default_sort_descending_for(self, key: str) -> bool:
        return str(key or "").strip().lower() in {"time", "size"}

    # 这个函数块负责处理排序direction文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _sort_direction_text(self, key: str = "", descending: bool | None = None) -> str:
        key = str(key or getattr(self, "_sort_key", "name") or "name")
        if descending is None:
            current_key = str(getattr(self, "_sort_key", "name") or "name")
            descending = (
                bool(getattr(self, "_sort_descending", False))
                if key == current_key
                else self._default_sort_descending_for(key)
            )
        if key == "time":
            return tr("card_browser.sort_direction_text.text_8ecc9b2da4") if descending else tr("card_browser.sort_direction_text.text_92d45bf447")
        if key == "size":
            return tr("card_browser.sort_direction_text.text_a371df7ff9") if descending else tr("card_browser.sort_direction_text.text_5c315dc43c")
        return tr("card_browser.sort_direction_text.text_7461ab0245") if descending else tr("card_browser.sort_direction_text.text_eb3ea4848c")

    # 这个函数块负责处理条目排序value，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_sort_value(self, entry: ResourceBrowserEntry):
        key = str(getattr(self, "_sort_key", "name") or "name")
        path = Path(str(getattr(entry, "path", "") or ""))
        if key == "time":
            try:
                return int(path.stat().st_mtime_ns)
            except Exception:
                return 0
        if key == "size":
            size = int(getattr(getattr(entry, "item", None), "file_size", 0) or 0)
            if size > 0:
                return size
            try:
                return int(path.stat().st_size)
            except Exception:
                return 0
        return path.name.casefold()

    # 这个函数块负责处理排序条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _sort_entries(self, entries: list[ResourceBrowserEntry]) -> list[ResourceBrowserEntry]:
        key = str(getattr(self, "_sort_key", "name") or "name")
        descending = bool(getattr(self, "_sort_descending", False))
        if key == "name":
            return sorted(
                entries,
                key=lambda entry: (
                    self._entry_sort_value(entry),
                    _path_key(getattr(entry, "path", "")),
                ),
                reverse=descending,
            )
        direction = -1 if descending else 1
        return sorted(
            entries,
            key=lambda entry: (
                int(self._entry_sort_value(entry) or 0) * direction,
                Path(str(getattr(entry, "path", "") or "")).name.casefold(),
                _path_key(getattr(entry, "path", "")),
            ),
        )
