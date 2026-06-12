from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QLabel, QSizePolicy


class ThemedCard(QGroupBox):
    def __init__(self, title: str = ""):
        super().__init__(title)
        self._cut_corner_enabled = False
        self._cut_corner_margin_applied = False
        self._cyberpunk_hovered = False
        self._cyberpunk_bg = QColor("#242633")
        self._cyberpunk_border = QColor("#303448")
        self._cyberpunk_hover_border = QColor("#3a4057")
        self._cyberpunk_cut_size = 20

    def set_cut_corner_style(
        self,
        enabled: bool,
        *,
        background: str,
        border: str,
        hover_border: str,
        cut_size: int = 20,
        bg_alpha: float | None = None,
    ) -> None:
        self._cut_corner_enabled = bool(enabled)
        self._cyberpunk_bg = QColor(str(background or "#242633"))
        if bg_alpha is not None and self._cyberpunk_bg.isValid():
            self._cyberpunk_bg.setAlphaF(max(0.0, min(1.0, float(bg_alpha))))
        self._cyberpunk_border = QColor(str(border or "#303448"))
        self._cyberpunk_hover_border = QColor(str(hover_border or border or "#3a4057"))
        self._cyberpunk_cut_size = max(8, min(36, int(cut_size or 20)))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, self._cut_corner_enabled)
        self.setProperty("cutCornerPanel", self._cut_corner_enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        self._sync_cut_corner_content_margins()
        self.update()

    def _sync_cut_corner_content_margins(self) -> None:
        layout = self.layout()
        if layout is None:
            return

        base = layout.property("_cut_corner_base_margins")
        if base is None or not self._cut_corner_margin_applied:
            margins = layout.contentsMargins()
            base = (margins.left(), margins.top(), margins.right(), margins.bottom())
            layout.setProperty("_cut_corner_base_margins", base)

        left, top, right, bottom = (int(value) for value in base)
        if not self._cut_corner_enabled:
            layout.setContentsMargins(left, top, right, bottom)
            self._cut_corner_margin_applied = False
            return

        safe_margin = self._cyberpunk_cut_size + 4
        layout.setContentsMargins(left, top, max(right, safe_margin), max(bottom, safe_margin))
        self._cut_corner_margin_applied = True

    def enterEvent(self, event):
        self._cyberpunk_hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._cyberpunk_hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if not self._cut_corner_enabled:
            super().paintEvent(event)
            return

        inset = 1.0
        rect = self.rect()
        left = rect.left() + inset
        top = rect.top() + inset
        right = rect.right() - inset
        bottom = rect.bottom() - inset
        width = max(1.0, right - left)
        height = max(1.0, bottom - top)
        cut = min(self._cyberpunk_cut_size, max(8, int(width) // 6), max(8, int(height) // 3))
        polygon = QPolygonF(
            [
                QPointF(left, top),
                QPointF(right, top),
                QPointF(right, bottom - cut),
                QPointF(right - cut, bottom),
                QPointF(left, bottom),
            ]
        )

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._cyberpunk_bg)
            painter.drawPolygon(polygon)

            border = self._cyberpunk_hover_border if self._cyberpunk_hovered else self._cyberpunk_border
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border, 1.4))
            outline = QPolygonF(polygon)
            outline.append(polygon.at(0))
            painter.drawPolyline(outline)
        finally:
            painter.end()


def create_card(title="", object_name=""):
    """创建内部标题卡片。

    不使用 QGroupBox 原生悬浮标题，标题作为 QLabel 放入卡片内部，
    视觉层次更稳定，布局利用率也更高。
    """
    card = ThemedCard("")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    if object_name:
        card.setObjectName(object_name)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(12, 8, 12, 10)
    card_layout.setSpacing(5)
    if title:
        title_label = QLabel(title)
        title_label.setObjectName("CardTitle")
        card_layout.addWidget(title_label)
    return card, card_layout


def add_form_label(layout, text):
    label = QLabel(text)
    label.setObjectName("FormLabel")
    layout.addWidget(label)
    return label
