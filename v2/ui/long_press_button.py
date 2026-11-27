

from app.i18n import tr
from PySide6.QtWidgets import QPushButton
from PySide6.QtCore import Qt, QTimer, Signal, QElapsedTimer, QRectF
from PySide6.QtGui import QIcon, QPainter, QColor, QLinearGradient, QPainterPath, QFontMetrics, QPen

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
        self._hint_text = tr("ui.init.text_25e61bb9b5")
        self._visual_state = "default"
        self._theme_colors = {
            "primary_button_text": "#151722",
            "primary_button_bg_start": "#bd93f9",
            "primary_button_bg_end": "#ff79c6",
            "primary_button_hover_start": "#caa9fa",
            "primary_button_hover_end": "#ff92d0",
            "primary_button_pressed_start": "#a97ee4",
            "primary_button_pressed_end": "#e865b0",
            "primary_button_border": "#ff91d0",
            "primary_button_border_hover": "#ffc0df",
            "primary_button_disabled_bg": "#2b2d3a",
            "primary_button_disabled_text": "#7f859d",
            "primary_button_hint_text": "#2a2036",
            "primary_button_progress_start": "#caa9fa",
            "primary_button_progress_mid": "#ff79c6",
            "primary_button_progress_end": "#e865b0",
            "success": "#50fa7b",
            "warning": "#f1fa8c",
            "danger": "#dc2626",
        }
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

    def setThemeColors(self, colors):
        if isinstance(colors, dict):
            self._theme_colors.update({str(key): str(value) for key, value in colors.items() if value})
            self.update()

    def _theme_color(self, key, fallback):
        return self._theme_colors.get(key, fallback)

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

    def _cyberpunk_path(self, rect):
        major_cut = min(22.0, max(14.0, rect.height() * 0.48), rect.width() * 0.10)
        minor_cut = min(8.0, max(4.0, rect.height() * 0.16))
        path = QPainterPath()
        path.moveTo(rect.left() + major_cut, rect.top())
        path.lineTo(rect.right() - minor_cut, rect.top())
        path.lineTo(rect.right(), rect.top() + minor_cut)
        path.lineTo(rect.right(), rect.bottom() - major_cut)
        path.lineTo(rect.right() - major_cut, rect.bottom())
        path.lineTo(rect.left() + minor_cut, rect.bottom())
        path.lineTo(rect.left(), rect.bottom() - minor_cut)
        path.lineTo(rect.left(), rect.top() + major_cut)
        path.closeSubpath()
        return path

    def _uses_cyberpunk_primary_style(self) -> bool:
        return (
            self._theme_color("primary_button_bg_start", "").lower() == "#fcee0a"
            and self._theme_color("primary_button_text", "").lower() == "#05070d"
        )

    def _draw_cyberpunk_circuit(self, painter, rect, *, color, alpha=95, progress=None):
        width = rect.width()
        height = rect.height()
        left = rect.left()
        top = rect.top()
        right = rect.right()
        bottom = rect.bottom()

        if progress is not None:
            painter.save()
            painter.setClipRect(QRectF(left, top, width * max(0.0, min(1.0, progress)), height))

        line_color = QColor(color)
        line_color.setAlpha(alpha)
        node_color = QColor(color)
        node_color.setAlpha(min(255, alpha + 45))

        pen = QPen(line_color, 1.25)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        y1 = top + height * 0.28
        y2 = top + height * 0.48
        y3 = bottom - height * 0.26
        x1 = left + width * 0.09
        x2 = left + width * 0.26
        x3 = left + width * 0.44
        x4 = left + width * 0.63
        x5 = left + width * 0.82

        traces = [
            ((left + 14, y1), (x2, y1), (x2 + 14, y1 + 9), (x3, y1 + 9)),
            ((x3 + 24, y1 + 6), (x4, y1 + 6), (x4 + 12, y1 - 5), (right - 22, y1 - 5)),
            ((x1, y3), (x2 + 30, y3), (x2 + 42, y3 - 10), (x3 + 42, y3 - 10)),
            ((x4 - 14, y3 - 2), (x5, y3 - 2), (x5 + 12, y3 - 13), (right - 34, y3 - 13)),
            ((x2 - 8, y2), (x2 - 8, y3 - 5)),
            ((x4 + 20, y1 + 12), (x4 + 20, y3 - 8)),
            ((left + 34, top + 10), (x1 + 26, top + 10), (x1 + 34, top + 16), (x2 + 8, top + 16)),
            ((x2 + 54, top + 12), (x3 + 34, top + 12), (x3 + 42, top + 7), (x4 - 10, top + 7)),
            ((x4 + 40, top + 11), (x5 + 24, top + 11), (x5 + 34, top + 17), (right - 38, top + 17)),
            ((left + 54, bottom - 10), (x1 + 42, bottom - 10), (x1 + 52, bottom - 17), (x2 + 34, bottom - 17)),
            ((x3 - 20, bottom - 11), (x4 - 42, bottom - 11), (x4 - 32, bottom - 18), (x4 + 22, bottom - 18)),
            ((x5 - 28, bottom - 9), (right - 58, bottom - 9), (right - 46, bottom - 17), (right - 22, bottom - 17)),
            ((x1 + 8, y1 + 13), (x1 + 8, y2 + 8), (x1 + 23, y2 + 8)),
            ((x3 + 10, y1 + 17), (x3 + 10, y3 - 16), (x3 + 26, y3 - 16)),
            ((x5 + 18, y1 + 18), (x5 + 18, y3 - 18), (x5 + 2, y3 - 18)),
        ]
        for trace in traces:
            for start, end in zip(trace, trace[1:]):
                painter.drawLine(int(start[0]), int(start[1]), int(end[0]), int(end[1]))

        painter.setPen(Qt.NoPen)
        painter.setBrush(node_color)
        node_size = 4.0
        for x, y in (
            (x2, y1),
            (x3, y1 + 9),
            (x4 + 12, y1 - 5),
            (x2 + 30, y3),
            (x3 + 42, y3 - 10),
            (x5, y3 - 2),
            (right - 34, y3 - 13),
            (x1 + 34, top + 16),
            (x3 + 42, top + 7),
            (x5 + 34, top + 17),
            (x1 + 52, bottom - 17),
            (x4 - 32, bottom - 18),
            (right - 46, bottom - 17),
            (x1 + 8, y2 + 8),
            (x3 + 10, y3 - 16),
            (x5 + 18, y1 + 18),
        ):
            painter.drawRect(QRectF(x - node_size / 2, y - node_size / 2, node_size, node_size))

        if progress is not None:
            painter.restore()

    def _draw_cyberpunk_primary_button(self, painter, rect):
        path = self._cyberpunk_path(rect)

        if self.isEnabled():
            state = self._visual_state
            if state == "success":
                base_start, base_end, border = self._theme_color("success", "#39ff14"), "#b8ff54", self._theme_color("success", "#39ff14")
            elif state in {"partial", "blocked"}:
                base_start, base_end, border = "#fcee0a", "#ffb000", "#ff003c"
            elif state == "failed":
                base_start, base_end, border = self._theme_color("danger", "#ff003c"), "#ff5a4f", "#fcee0a"
            elif self.isDown():
                base_start = self._theme_color("primary_button_pressed_start", "#e5d600")
                base_end = self._theme_color("primary_button_pressed_end", "#b9ae00")
                border = self._theme_color("primary_button_border_hover", "#ff003c")
            elif self.underMouse():
                base_start = self._theme_color("primary_button_hover_start", "#fff75a")
                base_end = self._theme_color("primary_button_hover_end", "#fcee0a")
                border = self._theme_color("primary_button_border_hover", "#ff003c")
            else:
                base_start = self._theme_color("primary_button_bg_start", "#fcee0a")
                base_end = self._theme_color("primary_button_bg_end", "#fcee0a")
                border = self._theme_color("primary_button_border", "#fcee0a")
        else:
            base_start = self._theme_color("primary_button_disabled_bg", "#1b2230")
            base_end = self._theme_color("primary_button_disabled_bg", "#1b2230")
            border = "#33415f"

        base_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        base_gradient.setColorAt(0.0, QColor(base_start))
        base_gradient.setColorAt(0.58, QColor("#fcee0a") if self.isEnabled() else QColor(base_end))
        base_gradient.setColorAt(1.0, QColor(base_end))
        painter.fillPath(path, base_gradient)

        painter.save()
        painter.setClipPath(path)
        shadow = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        shadow.setColorAt(0.0, QColor(255, 255, 255, 28))
        shadow.setColorAt(0.48, QColor(255, 255, 255, 0))
        shadow.setColorAt(1.0, QColor(5, 7, 13, 34))
        painter.fillRect(rect, shadow)

        self._draw_cyberpunk_circuit(painter, rect, color="#05070d", alpha=82)

        if self.isEnabled() and self._progress > 0:
            progress_width = rect.width() * self._progress
            progress_rect = QRectF(rect.left(), rect.top(), progress_width, rect.height())
            charge_gradient = QLinearGradient(progress_rect.left(), progress_rect.top(), progress_rect.right(), progress_rect.bottom())
            charge_gradient.setColorAt(0.0, QColor(255, 0, 60, 82))
            charge_gradient.setColorAt(0.58, QColor(252, 238, 10, 36))
            charge_gradient.setColorAt(1.0, QColor(0, 240, 255, 115))
            painter.fillRect(progress_rect, charge_gradient)

            self._draw_cyberpunk_circuit(painter, rect, color="#00f0ff", alpha=215, progress=self._progress)
            if self._progress > 0.04:
                self._draw_cyberpunk_circuit(painter, rect, color="#ff003c", alpha=145, progress=max(0.0, self._progress - 0.08))

            head_x = rect.left() + progress_width
            head_gradient = QLinearGradient(head_x - 20, rect.top(), head_x + 8, rect.top())
            head_gradient.setColorAt(0.0, QColor(0, 240, 255, 0))
            head_gradient.setColorAt(0.6, QColor(0, 240, 255, 150))
            head_gradient.setColorAt(1.0, QColor(255, 255, 255, 205))
            painter.fillRect(QRectF(head_x - 20, rect.top(), 28, rect.height()), head_gradient)
            painter.setPen(QPen(QColor("#00f0ff"), 1.6))
            painter.drawLine(int(head_x), int(rect.top() + 4), int(head_x), int(rect.bottom() - 4))

        painter.restore()

        border_color = QColor(border)
        painter.setPen(QPen(border_color, 1.4))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

        accent = QColor("#00f0ff")
        accent.setAlpha(190 if self.underMouse() or self._progress > 0 else 120)
        painter.setPen(QPen(accent, 1.1))
        painter.drawLine(int(rect.left() + 9), int(rect.top() + 5), int(rect.left() + 42), int(rect.top() + 5))
        painter.drawLine(int(rect.right() - 42), int(rect.bottom() - 5), int(rect.right() - 9), int(rect.bottom() - 5))

        if self.isEnabled() and self.underMouse():
            painter.fillPath(path, QColor(255, 255, 255, 16))

        self._draw_icon_and_text(painter, rect)

    def _draw_icon_and_text(self, painter, rect):
        text = self.text().strip()
        icon = self.icon()
        icon_size = self.iconSize()
        has_icon = not icon.isNull() and icon_size.width() > 0 and icon_size.height() > 0
        show_hint = self.isEnabled() and self._hint_text and self._progress < 1.0 and text.startswith(tr("ui.draw_icon_and_text.text_79cc871ca9"))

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
            text_color = QColor(self._theme_color("primary_button_disabled_text", "#7f859d"))
        else:
            text_color = QColor(self._theme_color("primary_button_text", "#151722"))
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
            hint = self._hint_text if self._progress <= 0.02 else tr("ui.draw_icon_and_text.text_d34e118c4f", value1=int(self._progress * 100))
            hint_font = painter.font()
            hint_font.setPointSize(max(8, hint_font.pointSize() - 2))
            hint_font.setBold(False)
            painter.setFont(hint_font)
            painter.setPen(QColor(self._theme_color("primary_button_hint_text", "#dbeafe")))
            hint_rect = QRectF(rect.left(), rect.bottom() - 18, rect.width(), 15)
            painter.drawText(hint_rect, Qt.AlignCenter, hint)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.TextAntialiasing)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)

            rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
            if self._uses_cyberpunk_primary_style():
                self._draw_cyberpunk_primary_button(painter, rect)
                return

            radius = 4.0 if self._uses_cyberpunk_primary_style() else 14.0
            path = self._rounded_path(rect, radius)

            if self.isEnabled():
                state = self._visual_state
                state_colors = {
                    "success": (self._theme_color("success", "#16a34a"), "#86efac", self._theme_color("success", "#16a34a")),
                    "partial": ("#f1fa8c", "#ffb86c", "#ffd166"),
                    "blocked": ("#f1fa8c", "#ffb86c", "#ffd166"),
                    "failed": (self._theme_color("danger", "#dc2626"), "#fb7185", self._theme_color("danger", "#dc2626")),
                    "default": (
                        self._theme_color("primary_button_bg_start", "#bd93f9"),
                        self._theme_color("primary_button_bg_end", "#ff79c6"),
                        self._theme_color("primary_button_border", "#ff91d0"),
                    ),
                }
                c0, c1, cb = state_colors.get(state, state_colors["default"])
                base_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
                base_gradient.setColorAt(0.0, QColor(c0))
                base_gradient.setColorAt(1.0, QColor(c1))
                border_color = QColor(self._theme_color("primary_button_border_hover", "#ffc0df")) if self.underMouse() else QColor(cb)
            else:
                base_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
                base_gradient.setColorAt(0.0, QColor(self._theme_color("primary_button_disabled_bg", "#2b2d3a")))
                base_gradient.setColorAt(1.0, QColor(self._theme_color("primary_button_disabled_bg", "#2b2d3a")))
                border_color = QColor("#2f3548")

            painter.fillPath(path, base_gradient)

            if self.isEnabled() and self._progress > 0:
                painter.save()
                painter.setClipPath(path)
                progress_rect = QRectF(rect.left(), rect.top(), rect.width() * self._progress, rect.height())
                progress_gradient = QLinearGradient(progress_rect.left(), progress_rect.top(), progress_rect.right(), progress_rect.bottom())
                progress_gradient.setColorAt(0.0, QColor(self._theme_color("primary_button_progress_start", "#caa9fa")))
                progress_gradient.setColorAt(0.55, QColor(self._theme_color("primary_button_progress_mid", "#ff79c6")))
                progress_gradient.setColorAt(1.0, QColor(self._theme_color("primary_button_progress_end", "#e865b0")))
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
