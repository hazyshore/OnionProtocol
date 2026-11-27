"""整窗壁纸渲染层。

QSS 的 background-image 既不支持 cover 缩放也不支持蒙版叠加，所以壁纸用一个
自绘 QWidget：cover-fit 缩放裁切 + 半透明蒙版。它作为 WindowShell 最底层子
widget（lower() 沉底），不参与布局，靠几何同步铺满。无壁纸时 paintEvent 直接
返回，对原有主题零影响。
"""

import math
import time

from PySide6.QtCore import QEvent, QPointF, QTimer, Qt, QRect, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget


class WallpaperLayer(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._pixmap: QPixmap | None = None
        self._overlay_color = QColor(0, 0, 0)
        self._overlay_opacity = 0.0
        self._corner_radius = 0.0
        self._layer_opacity = 1.0
        self._offset = QPointF(0.0, 0.0)
        self._zoom = 1.0
        self._image_path = ""
        self.hide()

    def has_wallpaper(self) -> bool:
        return self._pixmap is not None and not self._pixmap.isNull()

    def set_corner_radius(self, radius: float) -> None:
        radius = max(0.0, float(radius))
        if abs(self._corner_radius - radius) < 0.1:
            return
        self._corner_radius = radius
        self.update()

    def set_wallpaper(
        self,
        image_path: str,
        *,
        overlay_color: str = "",
        overlay_opacity: float = 0.0,
    ) -> bool:
        pixmap = QPixmap(str(image_path)) if image_path else QPixmap()
        if pixmap.isNull():
            self.clear_wallpaper()
            return False
        self._pixmap = pixmap
        self._image_path = str(image_path or "")
        color = QColor(overlay_color) if overlay_color else QColor(0, 0, 0)
        if not color.isValid():
            color = QColor(0, 0, 0)
        self._overlay_color = color
        self._overlay_opacity = max(0.0, min(1.0, float(overlay_opacity)))
        self.update()
        return True

    def set_render_state(self, *, opacity: float = 1.0, offset: QPointF | None = None, zoom: float = 1.0) -> None:
        self._layer_opacity = max(0.0, min(1.0, float(opacity)))
        self._offset = QPointF(offset or QPointF(0.0, 0.0))
        self._zoom = max(1.0, float(zoom))
        self.update()

    def clear_wallpaper(self) -> None:
        self._pixmap = None
        self._image_path = ""
        self.update()

    def paintEvent(self, event):
        if self._pixmap is None or self._pixmap.isNull():
            return
        rect = self.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setOpacity(self._layer_opacity)
            radius = min(self._corner_radius, rect.width() / 2, rect.height() / 2)
            if radius > 0:
                path = QPainterPath()
                path.addRoundedRect(QRectF(rect), radius, radius)
                painter.setClipPath(path)
            self._draw_wallpaper(painter, rect)
        finally:
            painter.end()

    def _draw_wallpaper(self, painter: QPainter, rect: QRect) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        # cover：按比例放大铺满后居中裁切。
        target_size = rect.size()
        if self._zoom > 1.0:
            target_size.setWidth(max(rect.width(), int(round(rect.width() * self._zoom))))
            target_size.setHeight(max(rect.height(), int(round(rect.height() * self._zoom))))
        scaled = self._pixmap.scaled(
            target_size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (scaled.width() - rect.width()) // 2 + int(round(self._offset.x()))
        y = (scaled.height() - rect.height()) // 2 + int(round(self._offset.y()))
        x = max(0, min(max(0, scaled.width() - rect.width()), x))
        y = max(0, min(max(0, scaled.height() - rect.height()), y))
        source = QRect(x, y, rect.width(), rect.height())
        painter.drawPixmap(rect, scaled, source)
        if self._overlay_opacity > 0.0:
            overlay = QColor(self._overlay_color)
            overlay.setAlphaF(self._overlay_opacity)
            painter.fillRect(rect, overlay)


class AnimatedWallpaperHost(QWidget):
    """双层壁纸宿主：负责页面背景转场和轻量动态位移。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._current = WallpaperLayer(self)
        self._next = WallpaperLayer(self)
        self._current.setGeometry(self.rect())
        self._next.setGeometry(self.rect())
        self._next.hide()
        self._corner_radius = 0.0
        self._current_path = ""
        self._transition: dict | None = None
        self._motion: dict | None = None
        self._transition_start = 0.0
        self._transition_timer = QTimer(self)
        self._transition_timer.setInterval(16)
        self._transition_timer.timeout.connect(self._tick_transition)
        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(16)
        self._motion_timer.timeout.connect(self._tick_motion)
        self._mouse_target = QPointF(0.0, 0.0)
        self._motion_offset = QPointF(0.0, 0.0)
        self._drift_phase = 0.0
        if parent is not None:
            parent.installEventFilter(self)
            parent.setMouseTracking(True)
        self.hide()

    def has_wallpaper(self) -> bool:
        return self._current.has_wallpaper()

    def set_corner_radius(self, radius: float) -> None:
        self._corner_radius = max(0.0, float(radius))
        self._current.set_corner_radius(self._corner_radius)
        self._next.set_corner_radius(self._corner_radius)

    def set_wallpaper(
        self,
        image_path: str,
        *,
        overlay_color: str = "",
        overlay_opacity: float = 0.0,
        transition: dict | None = None,
        motion: dict | None = None,
    ) -> bool:
        image_path = str(image_path or "")
        if not image_path:
            self.clear_wallpaper()
            return False
        if self._current_path == image_path and self._current.has_wallpaper():
            ok = self._current.set_wallpaper(image_path, overlay_color=overlay_color, overlay_opacity=overlay_opacity)
            self._motion = dict(motion or {}) if motion else None
            self._sync_motion_timer()
            if ok:
                self._current.setGeometry(self.rect())
                self._current.show()
                self._next.hide()
                self.show()
            return ok
        if not self._current.has_wallpaper():
            ok = self._current.set_wallpaper(image_path, overlay_color=overlay_color, overlay_opacity=overlay_opacity)
            self._current.set_render_state(opacity=1.0, zoom=self._motion_zoom(motion))
            self._current_path = image_path if ok else ""
            self._motion = dict(motion or {}) if motion else None
            self._sync_motion_timer()
            if ok:
                self._current.setGeometry(self.rect())
                self._current.show()
                self._next.hide()
                self.show()
            else:
                self.hide()
            return ok
        ok = self._next.set_wallpaper(image_path, overlay_color=overlay_color, overlay_opacity=overlay_opacity)
        if not ok:
            return False
        self._transition = dict(transition or {})
        self._motion = dict(motion or {}) if motion else None
        self._transition_start = time.monotonic()
        self._next.setGeometry(self.rect())
        self._next.set_corner_radius(self._corner_radius)
        self._next.show()
        self._next.raise_()
        self._transition_timer.start()
        self._sync_motion_timer()
        self._current_path = image_path
        self.show()
        self._tick_transition()
        return True

    def clear_wallpaper(self) -> None:
        self._transition_timer.stop()
        self._motion_timer.stop()
        self._current.clear_wallpaper()
        self._next.clear_wallpaper()
        self._current_path = ""
        self._motion = None
        self.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._current.setGeometry(self.rect())
        self._next.setGeometry(self.rect())

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.MouseMove and self._motion:
            pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
            rect = self.rect()
            if rect.width() > 0 and rect.height() > 0:
                x = (pos.x() / rect.width()) - 0.5
                y = (pos.y() / rect.height()) - 0.5
                amount = float(self._motion.get("amount", 0.0) or 0.0)
                self._mouse_target = QPointF(x * amount, y * amount)
        return super().eventFilter(watched, event)

    def _transition_duration(self) -> int:
        return int((self._transition or {}).get("duration_ms") or 280)

    def _motion_zoom(self, motion: dict | None = None) -> float:
        config = motion if isinstance(motion, dict) else self._motion
        if not isinstance(config, dict):
            return 1.0
        return float(config.get("zoom_safe_area", 1.0) or 1.0)

    def _ease(self, progress: float) -> float:
        easing = str((self._transition or {}).get("easing") or "out_cubic")
        progress = max(0.0, min(1.0, progress))
        if easing == "linear":
            return progress
        if easing == "in_out_cubic":
            return 4 * progress * progress * progress if progress < 0.5 else 1 - pow(-2 * progress + 2, 3) / 2
        return 1 - pow(1 - progress, 3)

    def _tick_transition(self) -> None:
        duration = max(1, self._transition_duration())
        progress = (time.monotonic() - self._transition_start) * 1000.0 / duration
        eased = self._ease(progress)
        kind = str((self._transition or {}).get("type") or "crossfade")
        distance = float((self._transition or {}).get("distance") or 0.0)
        direction = str((self._transition or {}).get("direction") or "from_right")
        old_offset = QPointF(0.0, 0.0)
        new_offset = QPointF(0.0, 0.0)
        old_zoom = 1.0
        new_zoom = self._motion_zoom()
        if kind == "slide_fade":
            dx, dy = self._direction_vector(direction, distance)
            old_offset = QPointF(-dx * eased * 0.6, -dy * eased * 0.6)
            new_offset = QPointF(dx * (1.0 - eased), dy * (1.0 - eased))
        elif kind == "zoom_fade":
            old_zoom = 1.0 + 0.04 * eased
            new_zoom = max(new_zoom, 1.04 - 0.04 * eased)
        self._current.set_render_state(opacity=1.0 - eased, offset=old_offset, zoom=old_zoom)
        self._next.set_render_state(opacity=eased, offset=new_offset, zoom=new_zoom)
        if progress >= 1.0:
            self._transition_timer.stop()
            self._current, self._next = self._next, self._current
            self._next.hide()
            self._next.clear_wallpaper()
            self._current.raise_()
            self._current.set_render_state(opacity=1.0, zoom=self._motion_zoom())

    def _direction_vector(self, direction: str, distance: float) -> tuple[float, float]:
        if direction in {"from_left", "to_right"}:
            return -distance, 0.0
        if direction in {"from_top", "to_bottom"}:
            return 0.0, -distance
        if direction in {"from_bottom", "to_top"}:
            return 0.0, distance
        return distance, 0.0

    def _sync_motion_timer(self) -> None:
        if self._motion and self.has_wallpaper():
            if not self._motion_timer.isActive():
                self._motion_timer.start()
        else:
            self._motion_timer.stop()

    def _tick_motion(self) -> None:
        if not self._motion or not self._current.has_wallpaper() or self._transition_timer.isActive():
            return
        kind = str(self._motion.get("type") or "mouse_parallax")
        smooth = float(self._motion.get("smooth", 0.12) or 0.12)
        if kind == "slow_drift":
            amount = float(self._motion.get("amount", 0.0) or 0.0)
            speed = float(self._motion.get("speed", 1.0) or 1.0)
            self._drift_phase += 0.016 * speed
            target = QPointF(math.sin(self._drift_phase) * amount, math.cos(self._drift_phase * 0.7) * amount)
        else:
            target = self._mouse_target
        self._motion_offset = QPointF(
            self._motion_offset.x() + (target.x() - self._motion_offset.x()) * smooth,
            self._motion_offset.y() + (target.y() - self._motion_offset.y()) * smooth,
        )
        self._current.set_render_state(opacity=1.0, offset=self._motion_offset, zoom=self._motion_zoom())
