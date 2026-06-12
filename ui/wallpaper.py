"""整窗壁纸渲染层。

QSS 的 background-image 既不支持 cover 缩放也不支持蒙版叠加，所以壁纸用一个
自绘 QWidget：cover-fit 缩放裁切 + 半透明蒙版。它作为 WindowShell 最底层子
widget（lower() 沉底），不参与布局，靠几何同步铺满。无壁纸时 paintEvent 直接
返回，对原有主题零影响。
"""

from PySide6.QtCore import Qt, QRect, QRectF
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
        color = QColor(overlay_color) if overlay_color else QColor(0, 0, 0)
        if not color.isValid():
            color = QColor(0, 0, 0)
        self._overlay_color = color
        self._overlay_opacity = max(0.0, min(1.0, float(overlay_opacity)))
        self.update()
        return True

    def clear_wallpaper(self) -> None:
        self._pixmap = None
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
        scaled = self._pixmap.scaled(
            rect.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (scaled.width() - rect.width()) // 2
        y = (scaled.height() - rect.height()) // 2
        source = QRect(x, y, rect.width(), rect.height())
        painter.drawPixmap(rect, scaled, source)
        if self._overlay_opacity > 0.0:
            overlay = QColor(self._overlay_color)
            overlay.setAlphaF(self._overlay_opacity)
            painter.fillRect(rect, overlay)
