"""Reusable rounded table shell for Qt item views.

Qt stylesheets can paint a rounded border, but ``border-radius`` does not clip
the viewport or the rows painted by an item view.  Keep the anti-aliased border
on a separate frame and clip only the inset table contents; the outer border
then hides the integer edge of the widget mask.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import (
    QFrame,
    QTableView,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)


def _scaled_corner_radius(widget: QWidget, base_radius: int) -> int:
    """Scale a mask radius with the effective UI font size."""

    font_height = max(1, int(widget.fontMetrics().height()))
    return max(1, int(round(base_radius * font_height / 18.0)))


def apply_rounded_widget_mask(widget: QWidget, *, radius: int = 9) -> None:
    """Clip a widget to a rounded rectangle using a DPI-aware radius."""

    rect = widget.rect()
    base_radius = max(0, int(radius))
    if rect.isEmpty() or base_radius == 0:
        widget.clearMask()
        return
    corner_radius = _scaled_corner_radius(widget, base_radius)
    path = QPainterPath()
    path.addRoundedRect(rect, corner_radius, corner_radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _RoundedTableMixin:
    rounded_mask_radius = 9

    def _sync_rounded_mask(self) -> None:
        apply_rounded_widget_mask(self, radius=self.rounded_mask_radius)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_rounded_mask()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_rounded_mask()


class _RoundedTableMaskFilter(QObject):
    """Apply the same clipping to existing table classes without replacing them."""

    def __init__(self, table: QWidget, radius: int) -> None:
        super().__init__(table)
        self.table = table
        self.radius = max(0, int(radius))

    def eventFilter(self, watched, event) -> bool:
        if watched is self.table and event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.Show,
        }:
            apply_rounded_widget_mask(self.table, radius=self.radius)
        return False


class RoundedTableView(_RoundedTableMixin, QTableView):
    """A frame-less table view whose painted contents stay inside the shell."""

    def __init__(self, parent=None, *, mask_radius: int = 9) -> None:
        super().__init__(parent)
        self.rounded_mask_radius = max(0, int(mask_radius))
        self.setFrameShape(QFrame.Shape.NoFrame)


class RoundedTableWidget(_RoundedTableMixin, QTableWidget):
    """QTableWidget variant for dialogs that still use item-based tables."""

    def __init__(self, *args, mask_radius: int = 9, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.rounded_mask_radius = max(0, int(mask_radius))
        self.setFrameShape(QFrame.Shape.NoFrame)


class RoundedTableFrame(QFrame):
    """Anti-aliased rounded border shell for a clipped, frame-less table."""

    def __init__(self, parent=None, *, border_width: int = 1) -> None:
        super().__init__(parent)
        self.setObjectName("RoundedTableFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.content_layout = QVBoxLayout(self)
        inset = max(0, int(border_width))
        self.content_layout.setContentsMargins(inset, inset, inset, inset)
        self.content_layout.setSpacing(0)
        self._mask_filter: _RoundedTableMaskFilter | None = None

    def addWidget(self, table: QWidget, *, mask_radius: int = 9) -> None:
        """Add the table inside the border inset."""

        if isinstance(table, (QTableView, QTableWidget)):
            table.setFrameShape(QFrame.Shape.NoFrame)
        if not isinstance(table, _RoundedTableMixin):
            self._mask_filter = _RoundedTableMaskFilter(table, mask_radius)
            table.installEventFilter(self._mask_filter)
        self.content_layout.addWidget(table)
        apply_rounded_widget_mask(table, radius=mask_radius)


def wrap_table(
    table: QWidget,
    parent=None,
    *,
    border_width: int = 1,
    mask_radius: int = 9,
) -> RoundedTableFrame:
    """Return a themed rounded shell containing an existing table widget."""

    frame = RoundedTableFrame(parent, border_width=border_width)
    frame.addWidget(table, mask_radius=mask_radius)
    return frame
