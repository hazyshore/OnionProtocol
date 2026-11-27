from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QObject, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractScrollArea, QGraphicsOpacityEffect, QScrollBar


OVERLAY_SCROLLBAR_OBJECT_NAME = "OnionOverlayScrollBar"
OVERLAY_SCROLLBAR_INSTALLED_PROPERTY = "_onion_overlay_scrollbars_installed"
OVERLAY_SCROLLBAR_STYLE = """
    QScrollBar:vertical {
        background: transparent;
        border: none;
        width: 8px;
        margin: 0px;
    }
    QScrollBar::handle:vertical {
        background: rgba(160, 164, 178, 150);
        border-radius: 4px;
        min-height: 36px;
    }
    QScrollBar::handle:vertical:hover {
        background: rgba(196, 200, 214, 195);
        border-radius: 4px;
    }
    QScrollBar:horizontal {
        background: transparent;
        border: none;
        height: 8px;
        margin: 0px;
    }
    QScrollBar::handle:horizontal {
        background: rgba(160, 164, 178, 150);
        border-radius: 4px;
        min-width: 36px;
    }
    QScrollBar::handle:horizontal:hover {
        background: rgba(196, 200, 214, 195);
        border-radius: 4px;
    }
    QScrollBar::add-line,
    QScrollBar::sub-line {
        width: 0px;
        height: 0px;
        border: none;
        background: transparent;
    }
    QScrollBar::add-page,
    QScrollBar::sub-page {
        background: transparent;
    }
"""


class RoundedOverlayScrollBar(QScrollBar):
    """QScrollBar with a custom-painted rounded handle.

    Qt's stylesheet border-radius is unreliable for scrollbar handles on some
    Windows styles, so overlay scrollbars paint the thumb directly while keeping
    QScrollBar's range, value, wheel, and drag behavior.
    """

    def __init__(self, orientation: Qt.Orientation, parent=None):
        super().__init__(orientation, parent)
        self._handle_color = QColor(160, 164, 178, 150)
        self._handle_hover_color = QColor(196, 200, 214, 195)
        self._handle_radius = 4
        self._minimum_handle_length = 36
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)

    def getHandleColor(self) -> QColor:  # noqa: N802 - Qt property accessor
        return QColor(self._handle_color)

    def setHandleColor(self, color: QColor) -> None:  # noqa: N802 - Qt property accessor
        value = QColor(color)
        if value.isValid():
            self._handle_color = value
            self.update()

    def getHandleHoverColor(self) -> QColor:  # noqa: N802 - Qt property accessor
        return QColor(self._handle_hover_color)

    def setHandleHoverColor(self, color: QColor) -> None:  # noqa: N802 - Qt property accessor
        value = QColor(color)
        if value.isValid():
            self._handle_hover_color = value
            self.update()

    def getHandleRadius(self) -> int:  # noqa: N802 - Qt property accessor
        return int(self._handle_radius)

    def setHandleRadius(self, radius: int) -> None:  # noqa: N802 - Qt property accessor
        self._handle_radius = max(0, int(radius))
        self.update()

    def getMinimumHandleLength(self) -> int:  # noqa: N802 - Qt property accessor
        return int(self._minimum_handle_length)

    def setMinimumHandleLength(self, length: int) -> None:  # noqa: N802 - Qt property accessor
        self._minimum_handle_length = max(1, int(length))
        self.update()

    def apply_theme_tokens(self, handle_color: str, hover_color: str, radius: int | None = None) -> None:
        self.setHandleColor(QColor(str(handle_color or "")))
        self.setHandleHoverColor(QColor(str(hover_color or "")))
        if radius is not None:
            self.setHandleRadius(int(radius))

    handleColor = Property(QColor, getHandleColor, setHandleColor)
    handleHoverColor = Property(QColor, getHandleHoverColor, setHandleHoverColor)
    handleRadius = Property(int, getHandleRadius, setHandleRadius)
    minimumHandleLength = Property(int, getMinimumHandleLength, setMinimumHandleLength)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        if self.maximum() <= self.minimum():
            return

        rect = self._handle_rect()
        if rect.isEmpty():
            return

        color = self._handle_hover_color if self.underMouse() else self._handle_color
        radius = min(float(self._handle_radius), rect.width() / 2.0, rect.height() / 2.0)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(rect, radius, radius)
        finally:
            painter.end()

    def _handle_rect(self) -> QRectF:
        track_length = self.height() if self.orientation() == Qt.Orientation.Vertical else self.width()
        cross_length = self.width() if self.orientation() == Qt.Orientation.Vertical else self.height()
        if track_length <= 0 or cross_length <= 0:
            return QRectF()

        scroll_span = max(1, self.maximum() - self.minimum())
        total_span = scroll_span + max(1, self.pageStep())
        handle_length = int(round(track_length * max(1, self.pageStep()) / total_span))
        handle_length = max(self._minimum_handle_length, handle_length)
        handle_length = min(track_length, handle_length)
        available = max(0, track_length - handle_length)
        offset = int(round((self.value() - self.minimum()) * available / scroll_span))

        if self.orientation() == Qt.Orientation.Vertical:
            return QRectF(0.0, float(offset), float(cross_length), float(handle_length))
        return QRectF(float(offset), 0.0, float(handle_length), float(cross_length))


class FloatingScrollBars(QObject):
    """Overlay scrollbars on top of a scroll area without reserving gutter space."""

    def __init__(
        self,
        area: QAbstractScrollArea,
        *,
        thickness: int = 8,
        margin: int = 0,
        vertical: bool = True,
        horizontal: bool = True,
    ):
        super().__init__(area)
        self.area = area
        self.thickness = int(thickness)
        self.margin = int(margin)
        self._vertical_enabled = bool(vertical)
        self._horizontal_enabled = bool(horizontal)
        self._updating = False

        self.source_vertical = area.verticalScrollBar()
        self.source_horizontal = area.horizontalScrollBar()
        area.setProperty(OVERLAY_SCROLLBAR_INSTALLED_PROPERTY, True)
        if self._vertical_enabled:
            area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if self._horizontal_enabled:
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.vertical = RoundedOverlayScrollBar(Qt.Orientation.Vertical, area)
        self.horizontal = RoundedOverlayScrollBar(Qt.Orientation.Horizontal, area)
        for bar in (self.vertical, self.horizontal):
            bar.setObjectName(OVERLAY_SCROLLBAR_OBJECT_NAME)
            bar.setProperty("_onion_scrollbar_fade_installed", True)
            bar.hide()

        self._vertical_effect = self._make_effect(self.vertical)
        self._horizontal_effect = self._make_effect(self.horizontal)
        self._vertical_fade = self._make_animation(self._vertical_effect)
        self._horizontal_fade = self._make_animation(self._horizontal_effect)
        self._vertical_fade.finished.connect(lambda: self._hide_if_faded(self.vertical))
        self._horizontal_fade.finished.connect(lambda: self._hide_if_faded(self.horizontal))
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(900)
        self._hide_timer.timeout.connect(self._fade_out_if_idle)

        self.source_vertical.valueChanged.connect(lambda value: self._sync_value(self.vertical, value))
        self.source_horizontal.valueChanged.connect(lambda value: self._sync_value(self.horizontal, value))
        self.source_vertical.rangeChanged.connect(lambda *_: self._sync_ranges())
        self.source_horizontal.rangeChanged.connect(lambda *_: self._sync_ranges())
        self.vertical.valueChanged.connect(lambda value: self._set_source_value(self.source_vertical, value))
        self.horizontal.valueChanged.connect(lambda value: self._set_source_value(self.source_horizontal, value))

        area.installEventFilter(self)
        area.viewport().installEventFilter(self)
        self.vertical.installEventFilter(self)
        self.horizontal.installEventFilter(self)
        self._sync_ranges()
        self.reposition()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        event_type = event.type()
        if event_type in {QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Polish}:
            self.reposition()
            self._sync_ranges()
        elif event_type in {QEvent.Type.Enter, QEvent.Type.MouseMove}:
            self._fade_to(1.0)
        elif event_type == QEvent.Type.Wheel:
            self._fade_to(1.0)
            if not self._area_under_mouse():
                self._hide_timer.start()
        elif event_type == QEvent.Type.Leave:
            QTimer.singleShot(40, self._fade_out_if_idle)
        return False

    def reposition(self) -> None:
        viewport = self.area.viewport().geometry()
        if viewport.width() <= 0 or viewport.height() <= 0:
            return
        thickness = self.thickness
        margin = self.margin
        self.vertical.setGeometry(
            viewport.right() - thickness - margin + 1,
            viewport.top() + margin,
            thickness,
            max(0, viewport.height() - margin * 2),
        )
        self.horizontal.setGeometry(
            viewport.left() + margin,
            viewport.bottom() - thickness - margin + 1,
            max(0, viewport.width() - margin * 2),
            thickness,
        )
        self.vertical.raise_()
        self.horizontal.raise_()

    def _make_effect(self, bar: QScrollBar) -> QGraphicsOpacityEffect:
        effect = QGraphicsOpacityEffect(bar)
        effect.setOpacity(0.0)
        bar.setGraphicsEffect(effect)
        return effect

    def _make_animation(self, effect: QGraphicsOpacityEffect) -> QPropertyAnimation:
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(180)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        return animation

    def _sync_ranges(self) -> None:
        self._sync_bar(self.vertical, self.source_vertical, self._vertical_enabled)
        self._sync_bar(self.horizontal, self.source_horizontal, self._horizontal_enabled)
        self.reposition()

    def _sync_bar(self, overlay: QScrollBar, source: QScrollBar, enabled: bool) -> None:
        if not enabled:
            overlay.hide()
            return
        self._updating = True
        try:
            overlay.setRange(source.minimum(), source.maximum())
            overlay.setPageStep(source.pageStep())
            overlay.setSingleStep(source.singleStep())
            overlay.setValue(source.value())
        finally:
            self._updating = False
        if overlay.maximum() <= overlay.minimum():
            overlay.hide()
        elif self._area_under_mouse():
            overlay.show()

    def _sync_value(self, overlay: QScrollBar, value: int) -> None:
        if overlay.value() != value:
            self._updating = True
            try:
                overlay.setValue(value)
            finally:
                self._updating = False
        if self._area_under_mouse():
            self._fade_to(1.0)
        else:
            self._fade_to(0.0)

    def _set_source_value(self, source: QScrollBar, value: int) -> None:
        if self._updating:
            return
        source.setValue(value)

    def _fade_to(self, opacity: float) -> None:
        self._fade_bar(self.vertical, self._vertical_effect, self._vertical_fade, opacity)
        self._fade_bar(self.horizontal, self._horizontal_effect, self._horizontal_fade, opacity)

    def _fade_bar(
        self,
        bar: QScrollBar,
        effect: QGraphicsOpacityEffect,
        animation: QPropertyAnimation,
        opacity: float,
    ) -> None:
        if (
            bar.maximum() <= bar.minimum()
            or (bar is self.vertical and not self._vertical_enabled)
            or (bar is self.horizontal and not self._horizontal_enabled)
        ):
            opacity = 0.0
        if opacity > 0:
            bar.show()
            bar.raise_()
        animation.stop()
        animation.setStartValue(effect.opacity())
        animation.setEndValue(float(opacity))
        animation.start()

    def _fade_out_if_idle(self) -> None:
        if not self._area_under_mouse():
            self._fade_to(0.0)

    def _hide_if_faded(self, bar: QScrollBar) -> None:
        effect = bar.graphicsEffect()
        if isinstance(effect, QGraphicsOpacityEffect) and effect.opacity() <= 0.01:
            bar.hide()

    def _area_under_mouse(self) -> bool:
        return (
            self.area.underMouse()
            or self.area.viewport().underMouse()
            or self.vertical.underMouse()
            or self.horizontal.underMouse()
        )
