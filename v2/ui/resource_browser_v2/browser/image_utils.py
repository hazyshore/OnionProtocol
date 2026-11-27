# 卡片浏览器图像工具：读取尺寸、生成标题并处理路径键。
from __future__ import annotations


from app.i18n import tr
from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QPixmap

from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.path_utils import path_key

MAX_PREVIEW_SOURCE_PIXELS = 80_000_000
MAX_PREVIEW_FALLBACK_BYTES = 16 * 1024 * 1024
APPENDED_DATA_MARKER = "附加"  # i18n: ignore - parser-owned status marker used for classification


# 这个函数块负责处理路径键，服务浏览器网格、侧栏或详情的当前运行路径。
def _path_key(path: str | Path) -> str:
    return path_key(path)


# 这个函数块负责处理文件尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
def _file_size(path: str | Path) -> int:
    try:
        return int(Path(path).stat().st_size)
    except Exception:
        return 0


# 这个函数块负责处理safe图片尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
def _safe_image_size(size: QSize) -> bool:
    if not size.isValid() or size.width() <= 0 or size.height() <= 0:
        return True
    return int(size.width()) * int(size.height()) <= MAX_PREVIEW_SOURCE_PIXELS


# 这个函数块负责读取small图片数据，隐藏底层格式差异。
def _read_small_image(path: str | Path) -> QImage:
    if _file_size(path) > MAX_PREVIEW_FALLBACK_BYTES:
        return QImage()
    try:
        return QImage.fromData(Path(path).read_bytes())
    except Exception:
        return QImage()


# 这个函数块负责处理条目标题，服务浏览器网格、侧栏或详情的当前运行路径。
def _entry_title(item) -> str:
    path = str(getattr(item, "path", "") or "")
    if path:
        return Path(path).name
    value = str(getattr(item, "file_name", "") or "").strip()
    return value or "-"


# 这个函数块负责处理count角色Mod，服务浏览器网格、侧栏或详情的当前运行路径。
def _count_role_mods(card_path: str | Path) -> int:
    path = Path(card_path)
    if not path.is_file():
        return 0
    roots = [path.parent, path.parent / "mods"]
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for mod in root.glob("*.zipmod"):
            seen.add(_path_key(mod))
    return len(seen)


# 这个函数块负责处理count角色coordinates，服务浏览器网格、侧栏或详情的当前运行路径。
def _count_role_coordinates(card_path: str | Path) -> int:
    path = Path(card_path)
    if not path.is_file():
        return 0
    coord_dir = path.parent / "coordinate"
    if not coord_dir.is_dir():
        return 0
    return sum(1 for p in coord_dir.glob("*.png") if p.is_file())


# 这个函数块负责加载previewPixmap数据，保持显示质量；性能由后台调度保证，不靠低质量缩放。
def _load_preview_pixmap(path: str | Path, target: QSize, background_color: str | QColor | None = None) -> QPixmap:
    pix = QPixmap()
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        original_size = reader.size()
        if original_size.isValid():
            if not _safe_image_size(original_size):
                return QPixmap()
        image = reader.read()
        if not image.isNull():
            pix = QPixmap.fromImage(image)
    except Exception:
        pix = QPixmap()
    if pix.isNull():
        image = _read_small_image(path)
        if not image.isNull() and _safe_image_size(image.size()):
            pix = QPixmap.fromImage(image.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            ))
    if pix.isNull() and _file_size(path) <= MAX_PREVIEW_FALLBACK_BYTES:
        fallback = QPixmap(str(path))
        if not fallback.isNull():
            pix = fallback.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
    if pix.isNull():
        return pix
    return _fit_resource_pixmap(pix, target, background_color)


# 这个函数块负责处理条目图片尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
def _entry_image_size(entry: ResourceBrowserEntry) -> QSize:
    if entry.image_width > 0 and entry.image_height > 0:
        return QSize(entry.image_width, entry.image_height)
    try:
        size = QImageReader(str(entry.path)).size()
        if size.isValid():
            if not _safe_image_size(size):
                return QSize(252, 352)
            entry.image_width = size.width()
            entry.image_height = size.height()
            entry.image_size = f"{size.width()} x {size.height()}"
            return size
    except Exception:
        pass
    image = _read_small_image(entry.path)
    if not image.isNull() and _safe_image_size(image.size()):
        entry.image_width = image.width()
        entry.image_height = image.height()
        entry.image_size = f"{image.width()} x {image.height()}"
        return QSize(image.width(), image.height())
    return QSize(252, 352)


# 这个函数块负责处理资源缩略图尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_thumb_size(entry: ResourceBrowserEntry, base_width: int) -> QSize:
    size = _entry_image_size(entry)
    width = max(1, size.width())
    height = max(1, size.height())
    aspect = width / height

    min_side = 72
    max_width = max(min_side, int(base_width * 2.45))
    max_height = max(min_side, int(base_width * 1.45))

    # 这个函数块负责处理clamp，服务浏览器网格、侧栏或详情的当前运行路径。
    def clamp(value: int, minimum: int, maximum: int) -> int:
        return max(minimum, min(maximum, int(value)))

    if aspect >= 1.12:
        thumb_height = clamp(int(base_width * 1.15), min_side, max_height)
        thumb_width = clamp(int(thumb_height * aspect), min_side, max_width)
    else:
        thumb_width = clamp(base_width, min_side, max_width)
        thumb_height = clamp(int(thumb_width / max(aspect, 0.25)), int(base_width * 0.80), max_height)
    return QSize(thumb_width, thumb_height)


# 这个函数块负责处理fit资源Pixmap，服务浏览器网格、侧栏或详情的当前运行路径。
def _fit_resource_pixmap(pix: QPixmap, target: QSize, background_color: str | QColor | None = None) -> QPixmap:
    if pix.isNull() or not target.isValid() or target.width() <= 0 or target.height() <= 0:
        return pix
    scaled = pix.scaled(
        target,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QPixmap(target)
    fill = QColor(background_color) if background_color is not None else QColor("#1f2029")
    if not fill.isValid():
        fill = QColor("#1f2029")
    out.fill(fill)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, target.width(), target.height()), 8, 8)
    painter.setClipPath(clip)
    x = (target.width() - scaled.width()) // 2
    y = (target.height() - scaled.height()) // 2
    painter.drawPixmap(x, y, scaled)
    painter.end()
    return out


# 这个函数块负责处理图片尺寸文本，服务浏览器网格、侧栏或详情的当前运行路径。
def _image_size_text(path: str | Path) -> str:
    try:
        size = QImageReader(str(path)).size()
        if size.isValid():
            return f"{size.width()} x {size.height()}"
    except Exception:
        pass
    return ""


# 这个函数块负责处理formatbytes，服务浏览器网格、侧栏或详情的当前运行路径。
def _format_bytes(size: int) -> str:
    value = float(max(0, size))
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if value < 1024 or unit == "TB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.2f} TB"


# 这个函数块负责处理formatmtime，服务浏览器网格、侧栏或详情的当前运行路径。
def _format_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y/%m/%d %H:%M")
    except Exception:
        return "-"


# 这个函数块负责处理formatctime，服务浏览器网格、侧栏或详情的当前运行路径。
def _format_ctime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_ctime).strftime("%Y/%m/%d %H:%M")
    except Exception:
        return "-"


# 这个函数块负责处理颜色到hex，服务浏览器网格、侧栏或详情的当前运行路径。
def _color_to_hex(color: QColor) -> str:
    return f"#{color.red():02X}{color.green():02X}{color.blue():02X}"


# 这个函数块负责处理hex到颜色，服务浏览器网格、侧栏或详情的当前运行路径。
def _hex_to_color(value: str) -> QColor:
    color = QColor(str(value or ""))
    return color if color.isValid() else QColor()


# 这个函数块负责处理详情infohtml，服务浏览器网格、侧栏或详情的当前运行路径。
def _detail_info_html(
    rows: list[tuple[str, str]],
    *,
    heading_color: str = "#9aa2bd",
    label_color: str = "#f8f8f2",
    value_color: str = "#b8bfd3",
) -> str:
    row_html = []
    for label, value in rows:
        row_html.append(
            "<tr>"
            f"<td style='padding:3px 0; color:{escape(label_color)};'>{escape(label)}</td>"
            f"<td align='right' style='padding:3px 0 3px 8px; color:{escape(value_color)}; font-weight:700;'>{escape(value)}</td>"
            "</tr>"
        )
    return (
        f"<div style='color:{escape(heading_color)}; font-weight:800; margin-bottom:7px;'>{escape(tr('card_browser.info.basic'))}</div>"
        "<table width='100%' cellspacing='0' cellpadding='0' style='line-height:1.45;'>"
        + "".join(row_html)
        + "</table>"
    )


# 这个函数块负责处理资源type文本，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_type_text(entry: ResourceBrowserEntry) -> str:
    file_type = str(entry.file_type or "")
    if file_type in {"character", "coordinate", "scene"}:
        return entry.subtitle or tr("batch.label.unknown")
    if entry.cached_resource_type:
        return entry.cached_resource_type
    item = entry.item
    extra_size = int(getattr(item, "extra_size", 0) or 0)
    status = str(getattr(item, "status", "") or "")
    label = str(getattr(item, "label", "") or "")
    if file_type == "unknown" or (extra_size > 0 and not getattr(item, "is_card", False)):
        if extra_size > 0 or APPENDED_DATA_MARKER in status or APPENDED_DATA_MARKER in label:
            return tr("card_browser.resource_type_text.text_146ac2f66d")
    return tr("card_browser.resource_type_text.text_9698d03b9b")


# 这个函数块负责处理extract图片调色板，服务浏览器网格、侧栏或详情的当前运行路径。
def _extract_image_palette(path: str | Path, limit: int = 9) -> list[QColor]:
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            scaled = QSize(size)
            scaled.scale(QSize(96, 96), Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(scaled)
        image = reader.read()
    except Exception:
        return []
    if image.isNull():
        return []
    counts: dict[tuple[int, int, int], int] = {}
    step_x = max(1, image.width() // 80)
    step_y = max(1, image.height() // 80)
    for y in range(0, image.height(), step_y):
        for x in range(0, image.width(), step_x):
            color = image.pixelColor(x, y)
            if color.alpha() < 40:
                continue
            r = min(255, (color.red() // 32) * 32 + 16)
            g = min(255, (color.green() // 32) * 32 + 16)
            b = min(255, (color.blue() // 32) * 32 + 16)
            counts[(r, g, b)] = counts.get((r, g, b), 0) + 1
    selected: list[QColor] = []
    for (r, g, b), _count in sorted(counts.items(), key=lambda item: item[1], reverse=True):
        candidate = QColor(r, g, b)
        too_close = False
        for existing in selected:
            distance = (
                abs(existing.red() - r)
                + abs(existing.green() - g)
                + abs(existing.blue() - b)
            )
            if distance < 58:
                too_close = True
                break
        if not too_close:
            selected.append(candidate)
        if len(selected) >= limit:
            break
    return selected
