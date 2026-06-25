# 卡片浏览器 v2 图片 helper：复用卡片图像适配和缩略图输入处理。
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap


# 这个函数块负责处理fit卡片previewPixmap，供卡片浏览器 v2 调用链复用。
def fit_card_preview_pixmap(pix: QPixmap, target: QSize) -> QPixmap:
    if pix.isNull() or not target.isValid() or target.width() <= 0 or target.height() <= 0:
        return pix
    scaled = pix.scaled(
        target,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, min(scaled.width() - target.width(), ((scaled.width() - target.width()) // 2) + 4))
    y = max(0, min(scaled.height() - target.height(), ((scaled.height() - target.height()) // 2) + 4))
    cropped = scaled.copy(x, y, target.width(), target.height())
    image = cropped.toImage()

    # 这个函数块负责处理corner颜色，供卡片浏览器 v2 调用链复用。
    def corner_color(x_range: range, y_range: range) -> QColor:
        for yy in y_range:
            if yy < 0 or yy >= image.height():
                continue
            for xx in x_range:
                if xx < 0 or xx >= image.width():
                    continue
                color = image.pixelColor(xx, yy)
                if color.alpha() > 32:
                    color.setAlpha(255)
                    return color
        return QColor("#1f2029")

    probe = min(28, max(4, target.width() // 4), max(4, target.height() // 4))
    left = range(0, probe)
    right = range(image.width() - 1, max(image.width() - probe - 1, -1), -1)
    top = range(0, probe)
    bottom = range(image.height() - 1, max(image.height() - probe - 1, -1), -1)

    filled = QPixmap(target)
    filled.fill(Qt.GlobalColor.transparent)
    painter = QPainter(filled)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, target.width(), target.height()), 8, 8)
    painter.setClipPath(clip)
    painter.fillRect(0, 0, target.width() // 2 + 1, target.height() // 2 + 1, corner_color(left, top))
    painter.fillRect(target.width() // 2, 0, target.width(), target.height() // 2 + 1, corner_color(right, top))
    painter.fillRect(0, target.height() // 2, target.width() // 2 + 1, target.height(), corner_color(left, bottom))
    painter.fillRect(target.width() // 2, target.height() // 2, target.width(), target.height(), corner_color(right, bottom))
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return filled


_fit_manage_preview_pixmap = fit_card_preview_pixmap
