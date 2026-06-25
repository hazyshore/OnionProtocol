# 卡片浏览器绘制缩略图解码：为 painted grid 提供 RGBA 解码结果。
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath

from ui.resource_browser_v2.browser.image_utils import MAX_PREVIEW_SOURCE_PIXELS


# 这个类块封装绘制模式缩略图Decode结果，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class PaintedThumbnailDecodeResult:
    path: str
    key: str
    width: int
    height: int
    generation: int
    session: int
    data: bytes
    bytes_per_line: int = 0
    image_width: int = 0
    image_height: int = 0
    error: str = ""

    # 这个函数块负责处理ok，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def ok(self) -> bool:
        return bool(self.data) and self.width > 0 and self.height > 0 and not self.error


# 这个函数块负责处理parsebackground颜色，服务浏览器网格、侧栏或详情的当前运行路径。
def _parse_background_color(value: str) -> tuple[int, int, int, int]:
    text = str(value or "").strip()
    if text.startswith("#"):
        text = text[1:]
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) == 6:
        try:
            return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), 255
        except ValueError:
            pass
    return 31, 32, 41, 255


# 这个函数块负责处理decode绘制模式缩略图rgba，服务浏览器网格、侧栏或详情的当前运行路径。
def decode_painted_thumbnail_rgba(
    *,
    path: str,
    key: str,
    width: int,
    height: int,
    generation: int,
    session: int,
    background_color: str,
) -> PaintedThumbnailDecodeResult:
    target_width = max(1, int(width or 1))
    target_height = max(1, int(height or 1))
    file_path = Path(path)
    image = QImage()
    image_width = 0
    image_height = 0
    try:
        reader = QImageReader(str(file_path))
        reader.setAutoTransform(True)
        source_size = reader.size()
        if source_size.isValid():
            image_width = int(source_size.width())
            image_height = int(source_size.height())
            if image_width * image_height > MAX_PREVIEW_SOURCE_PIXELS:
                return PaintedThumbnailDecodeResult(
                    path=str(path),
                    key=str(key),
                    width=target_width,
                    height=target_height,
                    generation=int(generation),
                    session=int(session),
                    data=b"",
                    image_width=image_width,
                    image_height=image_height,
                    error="image-too-large",
                )
            scaled_size = QSize(source_size)
            scaled_size.scale(QSize(target_width, target_height), Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(scaled_size)
        image = reader.read()
    except Exception as exc:
        return PaintedThumbnailDecodeResult(
            path=str(path),
            key=str(key),
            width=target_width,
            height=target_height,
            generation=int(generation),
            session=int(session),
            data=b"",
            error=type(exc).__name__,
        )

    if image.isNull():
        return PaintedThumbnailDecodeResult(
            path=str(path),
            key=str(key),
            width=target_width,
            height=target_height,
            generation=int(generation),
            session=int(session),
            data=b"",
            image_width=image_width,
            image_height=image_height,
            error="read-failed",
        )
    if image_width <= 0 or image_height <= 0:
        image_width = int(image.width())
        image_height = int(image.height())
    if image_width * image_height > MAX_PREVIEW_SOURCE_PIXELS:
        return PaintedThumbnailDecodeResult(
            path=str(path),
            key=str(key),
            width=target_width,
            height=target_height,
            generation=int(generation),
            session=int(session),
            data=b"",
            image_width=image_width,
            image_height=image_height,
            error="image-too-large",
        )

    fitted = image.scaled(
        target_width,
        target_height,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    canvas = QImage(target_width, target_height, QImage.Format.Format_RGBA8888)
    canvas.fill(QColor(*_parse_background_color(background_color)))
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, target_width, target_height), 8, 8)
        painter.setClipPath(clip)
        x = (target_width - fitted.width()) // 2
        y = (target_height - fitted.height()) // 2
        painter.drawImage(x, y, fitted)
    finally:
        painter.end()
    canvas = canvas.convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(canvas.bits())
    return PaintedThumbnailDecodeResult(
        path=str(path),
        key=str(key),
        width=target_width,
        height=target_height,
        generation=int(generation),
        session=int(session),
        data=data,
        bytes_per_line=int(canvas.bytesPerLine()),
        image_width=image_width,
        image_height=image_height,
    )
