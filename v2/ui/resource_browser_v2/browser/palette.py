# 卡片浏览器调色板：集中卡片、标签和选择状态颜色。
from __future__ import annotations


from app.i18n import tr
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from ui.resource_browser_v2.browser.image_utils import _color_to_hex

# 这个类块封装资源颜色调色板，集中维护浏览器 UI 核心的状态和回调。
class ResourceColorPalette(QWidget):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors: list[QColor] = []
        self._color_rects: list[tuple[QRect, QColor]] = []
        self._hit_rects: list[tuple[QRect, QColor]] = []
        self._hover_index = -1
        self._hover_progresses: list[float] = []
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(16)
        self._hover_timer.timeout.connect(self._advance_hover_animation)
        self.setFixedHeight(30)
        self.setMinimumWidth(180)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    # 这个函数块负责设置colors状态，确保相关控件和缓存同步变化。
    def set_colors(self, colors: list[QColor]) -> None:
        self._colors = colors[:9]
        self._hover_index = -1
        self._hover_progresses = [0.0 for _color in self._colors]
        self._hover_timer.stop()
        self.update()

    # 这个函数块负责处理hex，服务浏览器网格、侧栏或详情的当前运行路径。
    def _hex(self, color: QColor) -> str:
        return _color_to_hex(color)

    # 这个函数块负责处理索引at，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_at(self, pos: QPoint) -> int:
        if self._hit_rects:
            candidates: list[tuple[float, int]] = []
            for index, (rect, _color) in enumerate(self._hit_rects):
                if rect.top() <= pos.y() <= rect.bottom():
                    distance = abs(pos.x() - rect.center().x())
                    if distance <= rect.width() / 2:
                        candidates.append((distance, index))
            if candidates:
                return min(candidates)[1]
        for index, (rect, _color) in enumerate(self._color_rects):
            if rect.adjusted(-2, -2, 2, 2).contains(pos):
                return index
        return -1

    # 这个函数块负责设置hover索引状态，确保相关控件和缓存同步变化。
    def _set_hover_index(self, index: int) -> None:
        if index == self._hover_index:
            return
        self._hover_index = index
        if not self._hover_timer.isActive():
            self._hover_timer.start()

    # 这个函数块负责处理advancehoveranimation，服务浏览器网格、侧栏或详情的当前运行路径。
    def _advance_hover_animation(self) -> None:
        if len(self._hover_progresses) != len(self._colors):
            self._hover_progresses = [0.0 for _color in self._colors]
        changed = False
        step = 0.11
        for index, progress in enumerate(self._hover_progresses):
            target = 1.0 if index == self._hover_index else 0.0
            if abs(progress - target) <= step:
                if progress != target:
                    self._hover_progresses[index] = target
                    changed = True
            elif progress < target:
                self._hover_progresses[index] = min(target, progress + step)
                changed = True
            else:
                self._hover_progresses[index] = max(target, progress - step)
                changed = True
        if changed:
            self.update()
        else:
            self._hover_timer.stop()

    # 这个函数块负责处理easedhover进度，服务浏览器网格、侧栏或详情的当前运行路径。
    def _eased_hover_progress(self, index: int) -> float:
        if index < 0 or index >= len(self._hover_progresses):
            return 0.0
        progress = max(0.0, min(1.0, self._hover_progresses[index]))
        return 1.0 - (1.0 - progress) ** 3

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        self._color_rects = []
        self._hit_rects = []
        if not self._colors:
            return
        if len(self._hover_progresses) != len(self._colors):
            self._hover_progresses = [0.0 for _color in self._colors]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        base_diameter = 17
        hover_extra = 8
        spacing = 6
        progress_values = [self._eased_hover_progress(index) for index in range(len(self._colors))]
        diameters = [base_diameter + hover_extra * progress for progress in progress_values]
        base_total_width = len(self._colors) * base_diameter + (len(self._colors) - 1) * spacing
        base_x = max(0.0, (self.width() - base_total_width) / 2)
        base_centers = [
            base_x + base_diameter / 2 + index * (base_diameter + spacing)
            for index in range(len(self._colors))
        ]
        circle_center_y = 15
        hit_top = circle_center_y - (base_diameter + hover_extra) // 2 - 4
        hovered_color = QColor()
        hovered_draw: tuple[QRect, QColor, float] | None = None
        hovered_progress = 0.0
        for index, color in enumerate(self._colors):
            diameter = diameters[index]
            center_x = base_centers[index]
            for other_index, progress in enumerate(progress_values):
                if other_index == index or progress <= 0.0:
                    continue
                offset = hover_extra * progress / 2
                center_x += offset if other_index < index else -offset
            y = circle_center_y - diameter / 2
            rect = QRect(round(center_x - diameter / 2), round(y), round(diameter), round(diameter))
            self._color_rects.append((rect, color))
            hit_rect = QRect(
                round(base_centers[index] - (base_diameter + spacing) / 2),
                hit_top,
                base_diameter + spacing,
                round(base_diameter + hover_extra + 8),
            )
            self._hit_rects.append((hit_rect, color))
            progress = self._eased_hover_progress(index)
            is_hovered = progress > 0.02
            if index == self._hover_index and is_hovered:
                hovered_color = color
                hovered_progress = progress
                hovered_draw = (rect, color, progress)
                continue
            painter.setPen(QPen(QColor("#ffffff" if is_hovered else "#2d2f36"), 2 if is_hovered else 1))
            painter.setBrush(color)
            painter.drawEllipse(rect)
        if hovered_draw is not None:
            hovered_rect, hovered_color, hovered_progress = hovered_draw
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.setBrush(hovered_color)
            painter.drawEllipse(hovered_rect)
        if self.height() >= 34 and self._hover_index >= 0 and hovered_draw is not None and hovered_color.isValid():
            text = self._hex(hovered_color).upper()
            metrics = painter.fontMetrics()
            label_width = max(54, metrics.horizontalAdvance(text) + 12)
            label_height = 15
            label_x = max(0, min(self.width() - label_width, hovered_rect.center().x() - label_width // 2))
            label_y = 1
            label_rect = QRectF(label_x, label_y, label_width, label_height)
            painter.setPen(QPen(QColor(255, 255, 255, int(220 * hovered_progress)), 1))
            painter.setBrush(QColor(20, 22, 30, int(224 * hovered_progress)))
            painter.drawRoundedRect(label_rect, 5, 5)
            painter.setPen(QColor(248, 248, 242, int(255 * hovered_progress)))
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            index = self._index_at(pos)
            if 0 <= index < len(self._colors):
                text = self._hex(self._colors[index])
                QApplication.clipboard().setText(text)
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                QToolTip.showText(global_pos, tr("card_browser.mousepressevent.text_7dc976141a", value1=text), self)
                event.accept()
                return
        super().mousePressEvent(event)

    # 这个函数块负责处理mouse移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self._index_at(pos)
        self._set_hover_index(index)
        if index >= 0 and index < len(self._colors):
            self.setToolTip(tr("card_browser.mousemoveevent.text_d33636c4bf", value1=self._hex(self._colors[index]).upper()))
        else:
            self.setToolTip("")
        super().mouseMoveEvent(event)

    # 这个函数块负责处理leave事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def leaveEvent(self, event) -> None:
        self.setToolTip("")
        self._set_hover_index(-1)
        super().leaveEvent(event)
