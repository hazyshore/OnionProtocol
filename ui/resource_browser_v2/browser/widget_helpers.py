# 卡片浏览器控件 helper：提供图标、绘制和小型 Qt 工具函数。
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QModelIndex, QRect, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from app.icon_resources import icon_file_path
from ui.resource_browser_v2.browser.models import _TREE_FILTER_ROLE

# 这个函数块负责处理资源icon路径，服务浏览器网格、侧栏或详情的当前运行路径。
def _resource_icon_path(name: str) -> str:
    return icon_file_path(name, Path(__file__).resolve().parents[1] / "icons")


# 这个函数块负责处理树索引depth，服务浏览器网格、侧栏或详情的当前运行路径。
def _tree_index_depth(index: QModelIndex) -> int:
    depth = 0
    parent = index.parent()
    while parent.isValid():
        depth += 1
        parent = parent.parent()
    return depth


# 这个函数块负责处理树hasnextsibling，服务浏览器网格、侧栏或详情的当前运行路径。
def _tree_has_next_sibling(index: QModelIndex) -> bool:
    if not index.isValid():
        return False
    model = index.model()
    return index.row() < model.rowCount(index.parent()) - 1


# 这个函数块负责处理树ancestoratdepth，服务浏览器网格、侧栏或详情的当前运行路径。
def _tree_ancestor_at_depth(index: QModelIndex, depth: int) -> QModelIndex:
    chain: list[QModelIndex] = []
    current = index
    while current.isValid():
        chain.append(current)
        current = current.parent()
    chain.reverse()
    if 0 <= depth < len(chain):
        return chain[depth]
    return QModelIndex()


# 这个函数块负责处理树索引键，服务浏览器网格、侧栏或详情的当前运行路径。
def _tree_index_key(index: QModelIndex) -> str:
    data = index.data(_TREE_FILTER_ROLE)
    if isinstance(data, tuple) and len(data) == 2:
        return f"{data[0]}:{data[1]}"
    return f"row:{index.internalId()}:{index.row()}"


# 这个函数块负责绘制tintedicon内容，保持绘制路径独立于数据查询。
def _paint_tinted_icon(painter: QPainter, icon: QIcon, rect: QRect, color: QColor) -> None:
    if icon.isNull() or rect.width() <= 0 or rect.height() <= 0:
        return
    pix = icon.pixmap(rect.size())
    if pix.isNull():
        return
    tinted = QPixmap(pix.size())
    tinted.fill(Qt.GlobalColor.transparent)
    icon_painter = QPainter(tinted)
    icon_painter.drawPixmap(0, 0, pix)
    icon_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    icon_painter.fillRect(tinted.rect(), color)
    icon_painter.end()
    painter.drawPixmap(rect, tinted)

# 这个函数块负责绘制arrowtriangle内容，保持绘制路径独立于数据查询。
def _paint_arrow_triangle(painter: QPainter, rect: QRect, color: QColor, angle: float) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(rect.center())
    painter.rotate(angle)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    size = min(rect.width(), rect.height())
    half = size * 0.34
    path = QPainterPath()
    path.moveTo(-half, -half * 0.55)
    path.lineTo(half, -half * 0.55)
    path.lineTo(0, half * 0.70)
    path.closeSubpath()
    painter.drawPath(path)
    painter.restore()


# 这个函数块负责绘制文件夹outline内容，保持绘制路径独立于数据查询。
def _paint_folder_outline(painter: QPainter, rect: QRect, color: QColor) -> None:
    if rect.width() <= 0 or rect.height() <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color)
    pen.setWidthF(1.35)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    x = float(rect.left()) + 1.0
    y = float(rect.top()) + 3.0
    w = float(rect.width()) - 2.0
    h = float(rect.height()) - 5.0
    tab_w = min(w * 0.42, 9.0)
    tab_h = min(h * 0.30, 5.0)
    path = QPainterPath()
    path.moveTo(x + 1.5, y + tab_h)
    path.lineTo(x + 2.2, y + 1.0)
    path.quadTo(x + 2.2, y, x + 3.2, y)
    path.lineTo(x + tab_w, y)
    path.lineTo(x + tab_w + 2.4, y + tab_h)
    path.lineTo(x + w - 1.5, y + tab_h)
    path.quadTo(x + w, y + tab_h, x + w, y + tab_h + 1.5)
    path.lineTo(x + w, y + h - 1.5)
    path.quadTo(x + w, y + h, x + w - 1.5, y + h)
    path.lineTo(x + 1.5, y + h)
    path.quadTo(x, y + h, x, y + h - 1.5)
    path.lineTo(x, y + tab_h + 1.5)
    path.quadTo(x, y + tab_h, x + 1.5, y + tab_h)
    painter.drawPath(path)
    painter.restore()
