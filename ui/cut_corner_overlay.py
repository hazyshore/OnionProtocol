from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


class CutCornerOverlay(QWidget):
    def __init__(self, target: QWidget):
        super().__init__(target)
        self._target = target
        self._enabled = False
        self._cut_size = 12
        self._border = QColor("#303448")
        self._hover_border = QColor("#3a4057")
        self._focus_border = QColor("#bd93f9")
        self._outside = QColor("#242633")
        self._draw_full_outline = True
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.hide()
        target.installEventFilter(self)

    def set_theme(
        self,
        enabled: bool,
        *,
        cut_size: int,
        border: str,
        hover_border: str,
        focus_border: str,
        outside: str,
        full_outline: bool = True,
    ) -> None:
        self._enabled = bool(enabled)
        self._cut_size = max(6, min(32, int(cut_size or 12)))
        self._border = QColor(str(border or "#303448"))
        self._hover_border = QColor(str(hover_border or border or "#3a4057"))
        self._focus_border = QColor(str(focus_border or hover_border or border or "#bd93f9"))
        self._outside = QColor(str(outside or "#242633"))
        self._draw_full_outline = bool(full_outline)
        self._sync_geometry()
        self.setVisible(self._enabled and self._target.isVisible())
        self.update()

    def eventFilter(self, watched, event):
        if watched is self._target and event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.Move,
            QEvent.Type.FocusIn,
            QEvent.Type.FocusOut,
            QEvent.Type.Enter,
            QEvent.Type.Leave,
            QEvent.Type.EnabledChange,
            QEvent.Type.StyleChange,
        }:
            self._sync_geometry()
            self.setVisible(self._enabled and self._target.isVisible())
            self.update()
        return super().eventFilter(watched, event)

    def _sync_geometry(self) -> None:
        self.setGeometry(self._target.rect())
        self.raise_()

    def paintEvent(self, event):
        if not self._enabled:
            return

        rect = self.rect()
        if rect.width() <= 4 or rect.height() <= 4:
            return

        inset = 1.0
        left = rect.left() + inset
        top = rect.top() + inset
        right = rect.right() - inset
        bottom = rect.bottom() - inset
        cut = min(self._cut_size, max(6, int(right - left) // 5), max(6, int(bottom - top) // 2))

        polygon = QPolygonF(
            [
                QPointF(left, top),
                QPointF(right, top),
                QPointF(right, bottom - cut),
                QPointF(right - cut, bottom),
                QPointF(left, bottom),
            ]
        )
        corner = QPolygonF(
            [
                QPointF(right, bottom - cut),
                QPointF(right, bottom),
                QPointF(right - cut, bottom),
            ]
        )

        if self._target.hasFocus():
            border = self._focus_border
        elif self._target.underMouse():
            border = self._hover_border
        else:
            border = self._border

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._outside)
            painter.drawPolygon(corner)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border, 1.3))
            if self._draw_full_outline:
                outline = QPolygonF(polygon)
                outline.append(polygon.at(0))
                painter.drawPolyline(outline)
        finally:
            painter.end()


def set_cut_corner_overlay(
    widget: QWidget,
    enabled: bool,
    *,
    cut_size: int,
    border: str,
    hover_border: str,
    focus_border: str,
    outside: str,
    full_outline: bool = True,
) -> None:
    overlay = widget.property("_theme_cut_corner_overlay")
    if not isinstance(overlay, CutCornerOverlay):
        overlay = CutCornerOverlay(widget)
        widget.setProperty("_theme_cut_corner_overlay", overlay)
    overlay.set_theme(
        enabled,
        cut_size=cut_size,
        border=border,
        hover_border=hover_border,
        focus_border=focus_border,
        outside=outside,
        full_outline=full_outline,
    )
