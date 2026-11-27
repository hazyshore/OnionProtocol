from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QLabel, QSizePolicy


class ThemedCard(QGroupBox):
    def __init__(self, title: str = "", parent=None):
        super().__init__(title, parent)
        self._cut_corner_enabled = False
        self._cut_corner_margin_applied = False
        self._cyberpunk_hovered = False
        self._cyberpunk_bg = QColor("#242633")
        self._cyberpunk_border = QColor("#303448")
        self._cyberpunk_hover_border = QColor("#3a4057")
        self._cyberpunk_cut_size = 20
        self._panel_radius = 8
        self._panel_border_width = 1.2
        self._glass_enabled = False
        self._glass_tint = QColor("#ffffff")
        self._glass_highlight = QColor("#ffffff")
        self._glass_shadow = QColor("#7bd4ff")
        self._glass_rim = QColor("#ffffff")
        self._glass_hover_tint = QColor("#ffffff")
        self._glass_alpha = 0.42
        self._glass_highlight_alpha = 0.34
        self._glass_shadow_alpha = 0.12
        self._glass_rim_alpha = 0.50
        self._glass_hover_boost = 0.12

    def set_cut_corner_style(
        self,
        enabled: bool,
        *,
        background: str,
        border: str,
        hover_border: str,
        cut_size: int = 20,
        bg_alpha: float | None = None,
        radius: int = 8,
        border_width: int = 1,
        glass: dict | None = None,
    ) -> None:
        self._cut_corner_enabled = bool(enabled)
        self._cyberpunk_bg = QColor(str(background or "#242633"))
        if bg_alpha is not None and self._cyberpunk_bg.isValid():
            self._cyberpunk_bg.setAlphaF(max(0.0, min(1.0, float(bg_alpha))))
        self._cyberpunk_border = QColor(str(border or "#303448"))
        self._cyberpunk_hover_border = QColor(str(hover_border or border or "#3a4057"))
        self._cyberpunk_cut_size = max(8, min(36, int(cut_size or 20)))
        self._panel_radius = max(0, min(36, int(radius or 8)))
        self._panel_border_width = max(0.8, min(6.0, float(border_width or 1)))
        self._configure_glass(glass)
        custom_paint = self._cut_corner_enabled or self._glass_enabled
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, custom_paint)
        self.setProperty("cutCornerPanel", custom_paint)
        self.style().unpolish(self)
        self.style().polish(self)
        self._sync_cut_corner_content_margins()
        self.update()

    def _configure_glass(self, glass: dict | None) -> None:
        config = glass if isinstance(glass, dict) else {}
        self._glass_enabled = bool(config) and bool(config.get("enabled", True))
        if not self._glass_enabled:
            return

        def color_value(name: str, fallback: QColor) -> QColor:
            color = QColor(str(config.get(name) or fallback.name()))
            return color if color.isValid() else QColor(fallback)

        def alpha_value(name: str, fallback: float) -> float:
            try:
                return max(0.0, min(1.0, float(config.get(name, fallback))))
            except (TypeError, ValueError):
                return fallback

        self._glass_tint = color_value("tint_color", self._cyberpunk_bg)
        self._glass_highlight = color_value("highlight_color", QColor("#ffffff"))
        self._glass_shadow = color_value("shadow_color", self._cyberpunk_hover_border)
        self._glass_rim = color_value("rim_color", QColor("#ffffff"))
        self._glass_hover_tint = color_value("hover_tint_color", self._glass_highlight)
        self._glass_alpha = alpha_value("alpha", 0.42)
        self._glass_highlight_alpha = alpha_value("highlight_alpha", 0.34)
        self._glass_shadow_alpha = alpha_value("shadow_alpha", 0.12)
        self._glass_rim_alpha = alpha_value("rim_alpha", 0.50)
        self._glass_hover_boost = alpha_value("hover_boost", 0.12)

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
        if not self._cut_corner_enabled and not self._glass_enabled:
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
        if self._cut_corner_enabled:
            polygon = QPolygonF(
                [
                    QPointF(left, top),
                    QPointF(right, top),
                    QPointF(right, bottom - cut),
                    QPointF(right - cut, bottom),
                    QPointF(left, bottom),
                ]
            )
            path = QPainterPath()
            path.addPolygon(polygon)
            path.closeSubpath()
        else:
            path = QPainterPath()
            path.addRoundedRect(QRectF(left, top, width, height), self._panel_radius, self._panel_radius)

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if self._glass_enabled:
                self._paint_liquid_glass(painter, path, QRectF(left, top, width, height))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self._cyberpunk_bg)
                painter.drawPath(path)

            border = self._cyberpunk_hover_border if self._cyberpunk_hovered else self._cyberpunk_border
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border, self._panel_border_width + (0.4 if self._cyberpunk_hovered else 0.0)))
            painter.drawPath(path)
        finally:
            painter.end()

    def _paint_liquid_glass(self, painter: QPainter, path: QPainterPath, bounds: QRectF) -> None:
        hover = self._cyberpunk_hovered
        tint_alpha = min(1.0, self._glass_alpha + (self._glass_hover_boost if hover else 0.0))
        tint = QColor(self._glass_tint)
        tint.setAlphaF(tint_alpha)
        highlight = QColor(self._glass_highlight)
        highlight.setAlphaF(min(1.0, self._glass_highlight_alpha + (self._glass_hover_boost * 0.6 if hover else 0.0)))
        shadow = QColor(self._glass_shadow)
        shadow.setAlphaF(self._glass_shadow_alpha)
        rim = QColor(self._glass_rim)
        rim.setAlphaF(min(1.0, self._glass_rim_alpha + (self._glass_hover_boost * 0.5 if hover else 0.0)))
        hover_tint = QColor(self._glass_hover_tint)
        hover_tint.setAlphaF(self._glass_hover_boost if hover else 0.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawPath(path)

        if self._glass_highlight_alpha > 0.0 or self._glass_shadow_alpha > 0.0:
            base = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
            base.setColorAt(0.00, highlight)
            transparent_tint = QColor(tint)
            transparent_tint.setAlphaF(0.0)
            base.setColorAt(0.45, transparent_tint)
            base.setColorAt(1.00, shadow)
            painter.setBrush(base)
            painter.drawPath(path)

        if hover:
            hover_glow = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
            hover_glow.setColorAt(0.0, hover_tint)
            transparent = QColor(hover_tint)
            transparent.setAlphaF(0.0)
            hover_glow.setColorAt(1.0, transparent)
            painter.setBrush(hover_glow)
            painter.drawPath(path)

        if self._glass_rim_alpha > 0.0:
            radial = QRadialGradient(bounds.topLeft() + QPointF(bounds.width() * 0.18, bounds.height() * 0.10), max(bounds.width(), bounds.height()) * 0.75)
            radial.setColorAt(0.0, rim)
            clear_rim = QColor(rim)
            clear_rim.setAlphaF(0.0)
            radial.setColorAt(0.62, clear_rim)
            painter.setBrush(radial)
            painter.drawPath(path)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(rim, 1.0))
            top_path = QPainterPath()
            top_path.moveTo(bounds.left() + 8, bounds.top() + 1.5)
            top_path.lineTo(bounds.right() - 10, bounds.top() + 1.5)
            top_path.moveTo(bounds.left() + 1.5, bounds.top() + 9)
            top_path.lineTo(bounds.left() + 1.5, bounds.bottom() - 12)
            painter.drawPath(top_path)


def create_card(title="", object_name="", parent=None):
    """创建内部标题卡片。

    不使用 QGroupBox 原生悬浮标题，标题作为 QLabel 放入卡片内部，
    视觉层次更稳定，布局利用率也更高。
    """
    card = ThemedCard("", parent)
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
