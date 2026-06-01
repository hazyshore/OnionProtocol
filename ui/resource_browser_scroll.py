from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import QGraphicsOpacityEffect, QScrollArea, QScrollBar

_FLOATING_SCROLLBAR_STYLE = """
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
    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical {
        height: 0px;
        width: 0px;
        border: none;
        background: transparent;
    }
    QScrollBar::add-page:vertical,
    QScrollBar::sub-page:vertical {
        background: transparent;
    }
"""

class ResourceFloatingScrollArea(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._floating_scrollbar = QScrollBar(Qt.Orientation.Vertical, self)
        self._floating_scrollbar.setObjectName("ResourceBrowserFloatingScrollBar")
        self._floating_scrollbar.setStyleSheet(_FLOATING_SCROLLBAR_STYLE)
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

    def _sync_floating_scrollbar_value(self, value: int) -> None:
        if self._floating_scrollbar.value() != value:
            self._floating_scrollbar.setValue(value)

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

