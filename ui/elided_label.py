from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel, QSizePolicy


class ElidedLabel(QLabel):
    """Single-line label that elides text to fit its current width."""

    def __init__(self, text="", parent=None, elide_mode=Qt.TextElideMode.ElideMiddle):
        super().__init__("", parent)
        self._full_text = ""
        self._elide_mode = elide_mode
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setText(text)

    def setText(self, text):  # noqa: N802 - Qt override
        self._full_text = str(text or "")
        self.setToolTip(self._full_text)
        self._refresh_elided_text()

    def fullText(self):
        return self._full_text

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh_elided_text()

    def sizeHint(self):  # noqa: N802 - Qt override
        hint = super().sizeHint()
        return QSize(0, hint.height())

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())

    def _refresh_elided_text(self):
        metrics = QFontMetrics(self.font())
        margins = self.contentsMargins()
        available_width = max(0, self.width() - margins.left() - margins.right())
        if available_width <= 0:
            visible_text = self._full_text
        else:
            visible_text = metrics.elidedText(self._full_text, self._elide_mode, available_width)
        if super().text() != visible_text:
            super().setText(visible_text)
