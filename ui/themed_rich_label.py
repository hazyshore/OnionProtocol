from __future__ import annotations

import math
import random
import time
from typing import Any

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel

from ui.rich_text import resolve_segment_style, segments_to_plain_text
from ui.themes import LoadedTheme, theme_color


class ThemedRichTextLabel(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._theme: LoadedTheme | None = None
        self._segments: list[dict[str, Any]] = [{"text": text}]
        self._phase = 0.0
        self.setText(text)

    def set_theme(self, theme: LoadedTheme | None) -> None:
        self._theme = theme
        self.update()

    def set_segments(self, segments: list[dict[str, Any]], fallback_text: str = "") -> None:
        self._segments = [dict(segment) for segment in segments] if segments else [{"text": fallback_text}]
        super().setText(segments_to_plain_text(self._segments))
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        self._segments = [{"text": str(text or "")}]
        super().setText(str(text or ""))
        self.update()

    def paintEvent(self, event):
        if not self._segments:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            self._paint_segments(painter)
        finally:
            painter.end()

    def _paint_segments(self, painter: QPainter) -> None:
        base_font = QFont(self.font())
        metrics = QFontMetrics(base_font)
        plain = segments_to_plain_text(self._segments)
        available = max(1, self.width() - 2)
        if metrics.horizontalAdvance(plain) > available:
            color = QColor(theme_color(self._theme, "page_title_text"))
            if not color.isValid():
                color = self.palette().color(self.foregroundRole())
            painter.setFont(base_font)
            painter.setPen(color)
            painter.drawText(self.rect(), self.alignment() or (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), metrics.elidedText(plain, Qt.TextElideMode.ElideRight, available))
            return
        total_width = metrics.horizontalAdvance(plain)
        x = 0
        alignment = self.alignment()
        if alignment & Qt.AlignmentFlag.AlignHCenter:
            x = max(0, (self.width() - total_width) // 2)
        elif alignment & Qt.AlignmentFlag.AlignRight:
            x = max(0, self.width() - total_width)
        y = int((self.height() + metrics.ascent() - metrics.descent()) / 2)
        for segment in self._segments:
            text = str(segment.get("text") or "")
            if not text:
                continue
            style = resolve_segment_style(self._theme, segment)
            font = QFont(base_font)
            if style.get("font_weight"):
                try:
                    font.setWeight(QFont.Weight(int(style["font_weight"])))
                except Exception:
                    font.setWeight(int(style["font_weight"]))
            font.setItalic(bool(style.get("italic")))
            font.setUnderline(bool(style.get("underline")))
            painter.setFont(font)
            seg_metrics = QFontMetrics(font)
            width = seg_metrics.horizontalAdvance(text)
            self._paint_segment(painter, text, x, y, width, style)
            x += width

    def _paint_segment(self, painter: QPainter, text: str, x: int, y: int, width: int, style: dict[str, Any]) -> None:
        effect = style.get("effect_config") if isinstance(style.get("effect_config"), dict) else {}
        color = QColor(str(style.get("color") or theme_color(self._theme, "page_title_text")))
        if not color.isValid():
            color = QColor(theme_color(self._theme, "text_strong"))
        alpha_boost = self._animation_alpha(effect)
        glow = effect.get("glow") if isinstance(effect, dict) else None
        if isinstance(glow, dict):
            glow_color = QColor(str(glow.get("color") or color.name()))
            if glow_color.isValid():
                alpha = float(glow.get("alpha", 0.5) or 0.5) * alpha_boost
                layers = max(1, min(4, int(glow.get("layers", 1) or 1)))
                radius = max(1, int(glow.get("radius", 8) or 8))
                for layer in range(layers, 0, -1):
                    layer_color = QColor(glow_color)
                    layer_color.setAlphaF(max(0.0, min(1.0, alpha / (layer + 1))))
                    painter.setPen(layer_color)
                    offset = max(1, int(radius * layer / max(1, layers) / 4))
                    for dx, dy in ((-offset, 0), (offset, 0), (0, -offset), (0, offset)):
                        painter.drawText(x + dx, y + dy, text)
        outline = effect.get("outline") if isinstance(effect, dict) else None
        if isinstance(outline, dict) and int(outline.get("width", 0) or 0) > 0:
            path = QPainterPath()
            path.addText(x, y, painter.font(), text)
            outline_color = QColor(str(outline.get("color") or theme_color(self._theme, "app_bg")))
            painter.setPen(QPen(outline_color, int(outline.get("width", 1) or 1)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        gradient = effect.get("gradient") if isinstance(effect, dict) else None
        if isinstance(gradient, dict):
            start = QColor(str(gradient.get("from") or color.name()))
            end = QColor(str(gradient.get("to") or color.name()))
            brush = QLinearGradient(x, 0, x + max(1, width), 0)
            brush.setColorAt(0.0, start if start.isValid() else color)
            brush.setColorAt(1.0, end if end.isValid() else color)
            painter.setPen(Qt.PenStyle.NoPen)
            path = QPainterPath()
            path.addText(x, y, painter.font(), text)
            painter.fillPath(path, brush)
        else:
            color.setAlphaF(max(0.0, min(1.0, color.alphaF() * alpha_boost)))
            painter.setPen(color)
            painter.drawText(x, y, text)

    def _animation_alpha(self, effect: dict[str, Any]) -> float:
        animation = effect.get("animation") if isinstance(effect, dict) else None
        if not isinstance(animation, dict):
            return 1.0
        if str(animation.get("type") or "none") != "breath":
            return 1.0
        intensity = float(animation.get("intensity", 0.0) or 0.0)
        speed = float(animation.get("speed", 1.0) or 1.0)
        return 1.0 + math.sin(self._phase * speed) * intensity


class AnimatedRichTextLabel(ThemedRichTextLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._started_at = time.monotonic()

    def set_segments(self, segments: list[dict[str, Any]], fallback_text: str = "") -> None:
        super().set_segments(segments, fallback_text)
        self._sync_timer()

    def set_theme(self, theme: LoadedTheme | None) -> None:
        super().set_theme(theme)
        self._sync_timer()

    def _sync_timer(self) -> None:
        animated = False
        for segment in self._segments:
            style = resolve_segment_style(self._theme, segment)
            effect = style.get("effect_config") if isinstance(style.get("effect_config"), dict) else {}
            animation = effect.get("animation") if isinstance(effect, dict) else None
            if isinstance(animation, dict) and str(animation.get("type") or "none") in {"breath", "shine", "glitch"}:
                animated = True
                break
        if animated and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._phase = time.monotonic() - self._started_at
        self.update()

    def _paint_segment(self, painter: QPainter, text: str, x: int, y: int, width: int, style: dict[str, Any]) -> None:
        effect = style.get("effect_config") if isinstance(style.get("effect_config"), dict) else {}
        animation = effect.get("animation") if isinstance(effect, dict) else None
        if isinstance(animation, dict) and str(animation.get("type") or "") == "glitch":
            intensity = min(0.35, float(animation.get("intensity", 0.2) or 0.2))
            if random.random() < 0.18:
                painter.save()
                painter.translate(random.randint(-2, 2) * intensity * 3, random.randint(-1, 1) * intensity * 2)
                super()._paint_segment(painter, text, x, y, width, style)
                painter.restore()
                return
        super()._paint_segment(painter, text, x, y, width, style)
