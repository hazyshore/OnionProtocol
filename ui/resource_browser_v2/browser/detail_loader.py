# 卡片浏览器详情加载器：把单选详情里的慢速图片读取从点击主路径移出。
from __future__ import annotations

from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

from ui.resource_browser_v2.browser.image_utils import (
    _color_to_hex,
    _extract_image_palette,
    _file_size,
    _format_mtime,
    _image_size_text,
    _read_small_image,
    _safe_image_size,
)


@dataclass(frozen=True)
class DetailLoadRequest:
    token: int
    path: str
    width: int
    height: int
    background_color: str
    palette_hex: tuple[str, ...] = ()
    image_size: str = ""


@dataclass(frozen=True)
class DetailLoadResult:
    token: int
    path: str
    image: QImage
    image_size: str
    file_size: int
    modified_text: str
    palette_hex: tuple[str, ...]
    ok: bool = True


class ResourceDetailLoader(QObject):
    ready = Signal(object)
    _future_done = Signal(object, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._executor: ThreadPoolExecutor | None = None
        self._active: Future | None = None
        self._active_request: DetailLoadRequest | None = None
        self._future_done.connect(self._handle_future_done, Qt.ConnectionType.QueuedConnection)

    def request(self, request: DetailLoadRequest) -> None:
        self.cancel()
        future = self._executor_instance().submit(_load_detail_result, request)
        self._active = future
        self._active_request = request
        future.add_done_callback(lambda done_future, queued_request=request: self._post_future_done(done_future, queued_request))

    def cancel(self) -> None:
        future = self._active
        if isinstance(future, Future):
            future.cancel()
        self._active = None
        self._active_request = None

    def shutdown(self) -> None:
        self.cancel()
        executor = self._executor
        self._executor = None
        if isinstance(executor, ThreadPoolExecutor):
            executor.shutdown(wait=False, cancel_futures=True)

    def _executor_instance(self) -> ThreadPoolExecutor:
        if not isinstance(self._executor, ThreadPoolExecutor):
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="resource-detail")
        return self._executor

    def _post_future_done(self, future: Future, request: DetailLoadRequest) -> None:
        try:
            self._future_done.emit(future, request)
        except RuntimeError:
            pass

    @Slot(object, object)
    def _handle_future_done(self, future: Future, request: DetailLoadRequest) -> None:
        if self._active is not future:
            return
        self._active = None
        self._active_request = None
        try:
            result = future.result()
        except CancelledError:
            return
        except Exception:
            result = DetailLoadResult(
                token=request.token,
                path=request.path,
                image=QImage(),
                image_size=str(request.image_size or ""),
                file_size=_file_size(request.path),
                modified_text=_format_mtime(Path(request.path)),
                palette_hex=tuple(request.palette_hex),
                ok=False,
            )
        try:
            self.ready.emit(result)
        except RuntimeError:
            pass


def _load_detail_result(request: DetailLoadRequest) -> DetailLoadResult:
    path = Path(request.path)
    size = QSize(max(1, int(request.width)), max(1, int(request.height)))
    image = _load_preview_image(path, size, request.background_color)
    palette_hex = tuple(value for value in request.palette_hex if str(value or "").strip())
    if not palette_hex:
        colors = _extract_image_palette(path)
        palette_hex = tuple(_color_to_hex(color) for color in colors if color.isValid())
    image_size = str(request.image_size or "") or _image_size_text(path)
    return DetailLoadResult(
        token=int(request.token),
        path=str(request.path),
        image=image,
        image_size=image_size,
        file_size=_file_size(path),
        modified_text=_format_mtime(path),
        palette_hex=palette_hex,
    )


def _load_preview_image(path: str | Path, target: QSize, background_color: str) -> QImage:
    image = QImage()
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original_size = reader.size()
        if original_size.isValid() and not _safe_image_size(original_size):
            return QImage()
        image = reader.read()
    except Exception:
        image = QImage()
    if image.isNull():
        image = _read_small_image(path)
    if image.isNull():
        return QImage()
    return _fit_preview_image(image, target, background_color)


def _fit_preview_image(image: QImage, target: QSize, background_color: str) -> QImage:
    if image.isNull() or not target.isValid() or target.width() <= 0 or target.height() <= 0:
        return QImage()
    scaled = image.scaled(
        target,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QImage(target, QImage.Format.Format_ARGB32_Premultiplied)
    fill = QColor(background_color or "#1f2029")
    if not fill.isValid():
        fill = QColor("#1f2029")
    out.fill(fill)
    painter = QPainter(out)
    x = (target.width() - scaled.width()) // 2
    y = (target.height() - scaled.height()) // 2
    painter.drawImage(x, y, scaled)
    painter.end()
    return out
