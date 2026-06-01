from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImageReader, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel


_FILE_COLUMN = 0
_PREVIEW_CACHE_LIMIT = 80
_PREVIEW_LOAD_DELAY_MS = 120


def _path_match_key(path: str | Path) -> str:
    return str(path or "").replace("\\", "/").rstrip("/").lower()


def _selected_card_path(self) -> str:
    table = getattr(self, "koi_manage_table", None)
    if table is None or table.currentRow() < 0:
        return ""
    item = table.item(table.currentRow(), _FILE_COLUMN)
    return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""


def clear_manage_preview(self):
    timer = getattr(self, "koi_manage_preview_timer", None)
    if timer is not None:
        timer.stop()
    self.koi_manage_preview_pending_path = ""
    label = getattr(self, "koi_manage_preview_label", None)
    if label:
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText("选择卡片")


def _manage_preview_cache_key(path: str | Path, label: QLabel) -> str:
    return f"{_path_match_key(path)}|{max(10, label.width())}x{max(10, label.height())}"


def _set_manage_preview_pixmap(self, path: str | Path, pix: QPixmap) -> None:
    label = getattr(self, "koi_manage_preview_label", None)
    if label is None:
        return
    if pix.isNull():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText("无法读取预览")
        return
    label.setProperty("_preview_path", str(path or ""))
    label.setText("")
    label.setPixmap(pix)


def _fit_manage_preview_pixmap(pix: QPixmap, target: QSize) -> QPixmap:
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


def _remember_manage_preview_cache(self, key: str, pix: QPixmap) -> None:
    cache = getattr(self, "koi_manage_preview_cache", None)
    if not isinstance(cache, dict):
        cache = {}
        self.koi_manage_preview_cache = cache
    cache[key] = pix
    if len(cache) > _PREVIEW_CACHE_LIMIT:
        for old_key in list(cache.keys())[: max(1, len(cache) - _PREVIEW_CACHE_LIMIT)]:
            cache.pop(old_key, None)


def update_manage_preview_from_selection(self):
    """Debounced preview update; selection changes must stay lightweight."""
    path = _selected_card_path(self)
    label = getattr(self, "koi_manage_preview_label", None)
    if label is None:
        return
    if not path or not Path(path).is_file():
        clear_manage_preview(self)
        return

    self.koi_manage_preview_pending_path = path
    key = _manage_preview_cache_key(path, label)
    cache = getattr(self, "koi_manage_preview_cache", {}) or {}
    cached = cache.get(key)
    if isinstance(cached, QPixmap) and not cached.isNull():
        _set_manage_preview_pixmap(self, path, cached)
        return

    if label.property("_preview_path") != path:
        label.setPixmap(QPixmap())
        label.setText("读取预览...")
    timer = getattr(self, "koi_manage_preview_timer", None)
    if timer is not None:
        timer.start(_PREVIEW_LOAD_DELAY_MS)
    else:
        _load_manage_preview_now(self)


def _load_manage_preview_now(self):
    path = str(getattr(self, "koi_manage_preview_pending_path", "") or "")
    label = getattr(self, "koi_manage_preview_label", None)
    if label is None:
        return
    if not path or not Path(path).is_file():
        clear_manage_preview(self)
        return

    current_path = _selected_card_path(self)
    if current_path and _path_match_key(current_path) != _path_match_key(path):
        self.koi_manage_preview_pending_path = current_path
        timer = getattr(self, "koi_manage_preview_timer", None)
        if timer is not None:
            timer.start(0)
        else:
            _load_manage_preview_now(self)
        return

    key = _manage_preview_cache_key(path, label)
    cache = getattr(self, "koi_manage_preview_cache", {}) or {}
    cached = cache.get(key)
    if isinstance(cached, QPixmap) and not cached.isNull():
        _set_manage_preview_pixmap(self, path, cached)
        return

    target = QSize(max(10, label.width()), max(10, label.height()))
    pix = QPixmap()
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original_size = reader.size()
        if original_size.isValid():
            scaled_size = QSize(original_size)
            scaled_size.scale(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            reader.setScaledSize(scaled_size)
        image = reader.read()
        if not image.isNull():
            pix = QPixmap.fromImage(image)
    except Exception:
        pix = QPixmap()

    if pix.isNull():
        fallback = QPixmap(path)
        if not fallback.isNull():
            pix = fallback.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.FastTransformation,
            )

    if pix.isNull():
        label.setProperty("_preview_path", "")
        label.setPixmap(QPixmap())
        label.setText("无法读取预览")
        return

    pix = _fit_manage_preview_pixmap(pix, target)
    _remember_manage_preview_cache(self, key, pix)
    _set_manage_preview_pixmap(self, path, pix)
