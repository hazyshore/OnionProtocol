from PySide6.QtWidgets import QPushButton
from PySide6.QtCore import Qt, QTimer, Signal, QElapsedTimer, QRectF
from PySide6.QtGui import QIcon, QPainter, QColor, QLinearGradient, QPainterPath, QFontMetrics

class LongPressActionButton(QPushButton):
    """带长按进度填充效果的大操作按钮。

    说明：这是针对当前 PySide6 主线单独实现的轻量版本，效果参考 SiliconUI 的长按确认按钮，
    但不依赖 PyQt5 / SiliconUI 包，避免切换框架和引入额外分发成本。
    """
    longPressed = Signal()

    def __init__(self, text="", parent=None, hold_duration_ms=850):
        super().__init__(text, parent)
        self._hold_duration_ms = max(300, int(hold_duration_ms))
        self._progress = 0.0
        self._confirmed = False
        self._hint_text = "按住确认启动"
        self._visual_state = "default"
        self._elapsed = QElapsedTimer()

        self._hold_timer = QTimer(self)
        self._hold_timer.setInterval(16)
        self._hold_timer.timeout.connect(self._advance_hold_progress)

        self._rewind_timer = QTimer(self)
        self._rewind_timer.setInterval(16)
        self._rewind_timer.timeout.connect(self._rewind_progress)

        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setMinimumHeight(48)

    def setHintText(self, text):
        self._hint_text = str(text or "")
        self.update()

    def setVisualState(self, state="default"):
        """设置按钮视觉状态：default / success / partial / failed / blocked。"""
        state = str(state or "default").lower()
        if state not in {"default", "success", "partial", "failed", "blocked"}:
            state = "default"
        self._visual_state = state
        self.update()

    def visualState(self):
        return self._visual_state

    def setHoldDuration(self, milliseconds):
        self._hold_duration_ms = max(300, int(milliseconds))

    def _set_progress(self, value):
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _advance_hold_progress(self):
        if not self.isEnabled() or not self.isDown():
            self._hold_timer.stop()
            self._start_rewind()
            return

        elapsed = self._elapsed.elapsed()
        self._set_progress(elapsed / self._hold_duration_ms)
        if self._progress >= 1.0 and not self._confirmed:
            self._confirmed = True
            self._hold_timer.stop()
            self._set_progress(1.0)
            self.longPressed.emit()
            QTimer.singleShot(180, self._start_rewind_if_enabled)

    def _start_rewind_if_enabled(self):
        if self.isEnabled():
            self._start_rewind()

    def _start_rewind(self):
        self._hold_timer.stop()
        if self._progress > 0:
            self._rewind_timer.start()

    def _rewind_progress(self):
        if self._progress <= 0:
            self._rewind_timer.stop()
            self._set_progress(0.0)
            return
        self._set_progress(self._progress - 0.075)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._confirmed = False
            self._rewind_timer.stop()
            self._elapsed.restart()
            self._set_progress(0.0)
            self._hold_timer.start()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._hold_timer.stop()
        if not self._confirmed:
            self._start_rewind()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def setEnabled(self, enabled):
        super().setEnabled(enabled)
        if not enabled:
            self._hold_timer.stop()
            self._rewind_timer.stop()
            self._progress = 0.0
        self.update()

    def _rounded_path(self, rect, radius):
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path

    def _draw_icon_and_text(self, painter, rect):
        text = self.text().strip()
        icon = self.icon()
        icon_size = self.iconSize()
        has_icon = not icon.isNull() and icon_size.width() > 0 and icon_size.height() > 0
        show_hint = self.isEnabled() and self._hint_text and self._progress < 1.0 and text.startswith("开始")

        painter.setFont(self.font())
        fm = QFontMetrics(self.font())
        text_width = fm.horizontalAdvance(text)
        icon_width = icon_size.width() if has_icon else 0
        gap = 8 if has_icon and text_width > 0 else 0
        total_width = icon_width + gap + text_width

        main_height = rect.height() - (16 if show_hint else 0)
        main_top = rect.top() + (0 if not show_hint else 2)
        center_y = main_top + main_height / 2
        start_x = rect.left() + (rect.width() - total_width) / 2

        if not self.isEnabled():
            text_color = QColor("#8b949e")
        elif self._progress >= 0.82:
            text_color = QColor("#07111f")
        else:
            text_color = QColor("#0f1320")
        painter.setPen(text_color)

        current_x = start_x
        if has_icon:
            mode = QIcon.Disabled if not self.isEnabled() else QIcon.Normal
            pixmap = icon.pixmap(icon_size, mode)
            painter.drawPixmap(int(current_x), int(center_y - icon_size.height() / 2), pixmap)
            current_x += icon_width + gap

        text_rect = QRectF(current_x, center_y - fm.height() / 2 - 1, text_width + 2, fm.height() + 2)
        painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, text)

        if show_hint:
            hint = self._hint_text if self._progress <= 0.02 else f"确认进度 {int(self._progress * 100):02d}%"
            hint_font = painter.font()
            hint_font.setPointSize(max(8, hint_font.pointSize() - 2))
            hint_font.setBold(False)
            painter.setFont(hint_font)
            painter.setPen(QColor("#203047") if self._progress >= 0.82 else QColor("#31506c"))
            hint_rect = QRectF(rect.left(), rect.bottom() - 18, rect.width(), 15)
            painter.drawText(hint_rect, Qt.AlignCenter, hint)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.TextAntialiasing)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)

            rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
            radius = 14.0
            path = self._rounded_path(rect, radius)

            if self.isEnabled():
                state = self._visual_state
                state_colors = {
                    "success": ("#50fa7b", "#8be9fd", "#7ef7b2"),
                    "partial": ("#f1fa8c", "#ffb86c", "#ffd166"),
                    "blocked": ("#f1fa8c", "#ffb86c", "#ffd166"),
                    "failed": ("#ff5555", "#ff79c6", "#ff8a9a"),
                    "default": ("#bd93f9", "#ff79c6", "#bd93f9"),
                }
                c0, c1, cb = state_colors.get(state, state_colors["default"])
                base_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
                base_gradient.setColorAt(0.0, QColor(c0))
                base_gradient.setColorAt(1.0, QColor(c1))
                border_color = QColor("#ffffff") if self.underMouse() and state in {"failed", "success", "partial", "blocked"} else (QColor("#e0b8ff") if self.underMouse() else QColor(cb))
            else:
                base_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
                base_gradient.setColorAt(0.0, QColor("#38445c"))
                base_gradient.setColorAt(1.0, QColor("#313849"))
                border_color = QColor("#2f3548")

            painter.fillPath(path, base_gradient)

            if self.isEnabled() and self._progress > 0:
                painter.save()
                painter.setClipPath(path)
                progress_rect = QRectF(rect.left(), rect.top(), rect.width() * self._progress, rect.height())
                progress_gradient = QLinearGradient(progress_rect.left(), progress_rect.top(), progress_rect.right(), progress_rect.bottom())
                progress_gradient.setColorAt(0.0, QColor("#8be9fd"))
                progress_gradient.setColorAt(0.55, QColor("#bd93f9"))
                progress_gradient.setColorAt(1.0, QColor("#ff79c6"))
                painter.fillRect(progress_rect, progress_gradient)
                painter.restore()

            if self.isEnabled() and self.underMouse():
                painter.fillPath(path, QColor(255, 255, 255, 22))
            if self.isEnabled() and self.isDown():
                painter.fillPath(path, QColor(8, 15, 25, 34))

            painter.setPen(border_color)
            painter.drawPath(path)

            shine_rect = QRectF(rect.left() + 2, rect.top() + 2, rect.width() - 4, max(6, rect.height() * 0.45))
            shine_path = self._rounded_path(shine_rect, radius - 3)
            painter.fillPath(shine_path, QColor(255, 255, 255, 18))

            self._draw_icon_and_text(painter, rect)
        finally:
            painter.end()
