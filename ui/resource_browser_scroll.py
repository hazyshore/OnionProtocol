from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import QGraphicsOpacityEffect, QScrollArea

from ui.floating_scrollbars import RoundedOverlayScrollBar

class ResourceFloatingScrollArea(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._syncing_floating_scrollbar = False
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
        self._floating_scrollbar.valueChanged.connect(self._set_source_scrollbar_value)

    def _sync_floating_scrollbar_value(self, value: int) -> None:
        if self._floating_scrollbar.value() != value:
            self._syncing_floating_scrollbar = True
            try:
                self._floating_scrollbar.setValue(value)
            finally:
                self._syncing_floating_scrollbar = False

    def _sync_floating_scrollbar_range(self, minimum: int, maximum: int) -> None:
        source = self.verticalScrollBar()
        self._syncing_floating_scrollbar = True
        try:
            self._floating_scrollbar.setRange(minimum, maximum)
            self._floating_scrollbar.setPageStep(source.pageStep())
            self._floating_scrollbar.setSingleStep(source.singleStep())
            self._floating_scrollbar.setValue(source.value())
        finally:
            self._syncing_floating_scrollbar = False
        if maximum <= minimum:
            self._scrollbar_effect.setOpacity(0.0)
            self._floating_scrollbar.hide()
        elif self.underMouse():
            self._fade_scrollbar_to(1.0)

    def _set_source_scrollbar_value(self, value: int) -> None:
        if self._syncing_floating_scrollbar:
            return
        self.verticalScrollBar().setValue(int(value))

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

    def _finish_scrollbar_fade(self) -> None:
        if self._scrollbar_effect.opacity() <= 0.01:
            self._floating_scrollbar.hide()

    def enterEvent(self, event) -> None:
        self._fade_scrollbar_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._fade_scrollbar_to(0.0)
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._floating_scrollbar.setGeometry(self.width() - 8, 4, 8, max(0, self.height() - 8))
        self._sync_floating_scrollbar_range(self.verticalScrollBar().minimum(), self.verticalScrollBar().maximum())

