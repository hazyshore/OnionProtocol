# 卡片浏览器绘制网格：使用轻量绘制路径渲染大量卡片。
from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QMimeData, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDrag, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ui.resource_browser_v2.browser.color_utils import resource_browser_qcolor
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个函数块负责处理widget颜色，服务浏览器网格、侧栏或详情的当前运行路径。
def _widget_color(widget: QWidget, name: str, fallback: str) -> QColor:
    current = widget
    while current is not None:
        try:
            color = resource_browser_qcolor(current.property(name))
            if color.isValid():
                return color
            current = current.parentWidget()
        except RuntimeError:
            break
    return resource_browser_qcolor(fallback)


# 这个类块封装绘制模式网格条目，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class PaintedGridItem:
    entry: ResourceBrowserEntry
    key: str
    thumb_key: str
    thumb_spec: str
    rect: QRect
    thumb_rect: QRect
    title_rect: QRect
    subtitle_rect: QRect
    thumb_size_text: str


# 这个类块封装资源绘制模式网格宿主，集中维护浏览器 UI 核心的状态和回调。
class ResourcePaintedGridHost(QWidget):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, browser, parent=None) -> None:
        super().__init__(parent)
        self.browser = browser
        self._items: list[PaintedGridItem] = []
        self._hover_key = ""
        self._drag_start_pos = None
        self._drag_entry: ResourceBrowserEntry | None = None
        self._drag_started = False
        self._deferred_click_modifiers = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    # 这个函数块负责设置条目状态，确保相关控件和缓存同步变化。
    def set_items(self, items: list[PaintedGridItem]) -> None:
        self._items = list(items or [])
        self.update()

    # 这个函数块负责清理条目状态，避免旧数据影响下一次渲染。
    def clear_items(self) -> None:
        self._items = []
        self._hover_key = ""
        self.update()

    # 这个函数块负责处理条目at，服务浏览器网格、侧栏或详情的当前运行路径。
    def item_at(self, pos) -> PaintedGridItem | None:
        for item in reversed(self._items):
            if item.rect.contains(pos):
                return item
        return None

    # 这个函数块负责处理rect用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def rect_for_key(self, key: str) -> QRect | None:
        item = self.item_for_key(key)
        return QRect(item.rect) if item is not None else None

    # 这个函数块负责处理条目用于键，服务浏览器网格、侧栏或详情的当前运行路径。
    def item_for_key(self, key: str) -> PaintedGridItem | None:
        target = _path_key(key)
        for item in self._items:
            if item.key == target:
                return item
        return None

    # 这个函数块负责处理leave事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def leaveEvent(self, event) -> None:
        old_key = self._hover_key
        self._hover_key = ""
        self._drag_start_pos = None
        self._drag_entry = None
        self._drag_started = False
        self._deferred_click_modifiers = None
        rect = self.rect_for_key(old_key)
        if rect is not None:
            self.update(rect.adjusted(-3, -3, 3, 3))
        super().leaveEvent(event)

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        item = self.item_at(event.position().toPoint() if hasattr(event, "position") else event.pos())
        if item is None:
            super().mousePressEvent(event)
            return
        self._drag_start_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self._drag_entry = item.entry
        self._drag_started = False
        modifiers = event.modifiers()
        keep_multi_selection = (
            item.key in set(getattr(self.browser, "selected_entry_keys", set()) or set())
            and not (modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        )
        if keep_multi_selection:
            self._deferred_click_modifiers = modifiers
            event.accept()
            return
        self._deferred_click_modifiers = None
        self.browser._handle_card_clicked(item.entry, event.modifiers())
        self.update()
        event.accept()

    # 这个函数块负责处理mouse移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        item = self.item_at(pos)
        key = item.key if item is not None else ""
        if key != self._hover_key:
            old_key = self._hover_key
            self._hover_key = key
            for changed_key in (old_key, key):
                rect = self.rect_for_key(changed_key)
                if rect is not None:
                    self.update(rect.adjusted(-3, -3, 3, 3))
        if (
            self._drag_start_pos is not None
            and self._drag_entry is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (pos - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._drag_started = True
            self._deferred_click_modifiers = None
            self._start_drag(self._drag_entry)
            self._drag_start_pos = None
            self._drag_entry = None
            event.accept()
            return
        super().mouseMoveEvent(event)

    # 这个函数块负责处理mouseRelease事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._deferred_click_modifiers is not None and not self._drag_started:
            modifiers = self._deferred_click_modifiers
            entry = self._drag_entry
            self._deferred_click_modifiers = None
            self._drag_start_pos = None
            self._drag_entry = None
            self._drag_started = False
            if entry is not None:
                self.browser._handle_card_clicked(entry, modifiers)
                self.update()
                event.accept()
                return
        self._drag_start_pos = None
        self._drag_entry = None
        self._drag_started = False
        self._deferred_click_modifiers = None
        super().mouseReleaseEvent(event)

    # 这个函数块负责启动drag流程，准备线程、信号或临时状态。
    def _start_drag(self, entry: ResourceBrowserEntry) -> None:
        paths_provider = getattr(self.browser, "_card_drag_paths", None)
        paths: list[str] = []
        if callable(paths_provider):
            try:
                paths = [str(value) for value in list(paths_provider(entry) or []) if str(value or "").strip()]
            except Exception:
                paths = []
        if not paths:
            paths = [entry.path]
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            return
        mime = QMimeData()
        resolved = [path.resolve(strict=False) for path in files]
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in resolved])
        mime.setData("application/x-onion-resource-card-paths", "\n".join(str(path) for path in resolved).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        key = _path_key(entry.path)
        item = self.item_for_key(key)
        if item is not None:
            pix = self.browser._painted_thumbnail_for_entry(entry, item.thumb_rect.size(), key=item.thumb_key)
            if isinstance(pix, QPixmap) and not pix.isNull():
                drag.setPixmap(pix.scaled(
                    96,
                    128,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)

    # 这个函数块负责处理context菜单事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def contextMenuEvent(self, event) -> None:
        item = self.item_at(event.pos())
        if item is None:
            super().contextMenuEvent(event)
            return
        self.browser._show_card_context_menu(item.entry, event.globalPos())
        event.accept()

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            bg = _widget_color(self, "rb_preview_bg", "#f4f8ff")
            if bg.alpha() > 0:
                painter.fillRect(event.rect(), bg)
            clip = event.rect().adjusted(-8, -8, 8, 8)
            selected = set(getattr(self.browser, "selected_entry_keys", set()) or set())
            for item in self._items:
                if not item.rect.intersects(clip):
                    continue
                self._paint_item(painter, item, item.key in selected, item.key == self._hover_key)
        finally:
            painter.end()

    # 这个函数块负责绘制条目内容，保持绘制路径独立于数据查询。
    def _paint_item(self, painter: QPainter, item: PaintedGridItem, selected: bool, hovered: bool) -> None:
        thumb_bg = _widget_color(self, "rb_card_thumb_bg", "#f4f8ff")
        thumb_border = _widget_color(
            self,
            "rb_card_thumb_selected_border" if selected else ("rb_card_thumb_hover_border" if hovered else "rb_card_thumb_border"),
            "#4d9cff" if selected else "#9eb3cf",
        )
        title_text = _widget_color(self, "rb_card_title_text", "#233047")
        selected_title_bg = _widget_color(self, "rb_card_selected_title_bg", "#4d9cff")
        selected_title_text = _widget_color(self, "rb_card_selected_title_text", "#ffffff")
        accent = _widget_color(self, "rb_stack_accent", "#ff6fa8")

        thumb_rect = QRectF(item.thumb_rect)
        path = QPainterPath()
        path.addRoundedRect(thumb_rect.adjusted(1, 1, -1, -1), 8, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(thumb_bg)
        painter.drawPath(path)

        pix = self.browser._painted_thumbnail_for_entry(item.entry, item.thumb_rect.size(), key=item.thumb_key)
        if isinstance(pix, QPixmap) and not pix.isNull():
            painter.save()
            try:
                painter.setClipPath(path)
                painter.drawPixmap(item.thumb_rect, pix, pix.rect())
            finally:
                painter.restore()
        else:
            painter.setPen(accent)
            painter.drawText(item.thumb_rect, Qt.AlignmentFlag.AlignCenter, tr("card_browser.show_entry_detail.text_ebb36ae2ca"))

        painter.setPen(QPen(thumb_border, 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        metrics = QFontMetrics(self.font())
        title = metrics.elidedText(item.entry.title, Qt.TextElideMode.ElideMiddle, max(4, item.title_rect.width() - 4))
        title_rect = QRect(item.title_rect)
        if selected and title.strip():
            text_width = min(title_rect.width(), metrics.horizontalAdvance(title) + 6)
            text_rect = QRect(
                title_rect.x() + max(0, (title_rect.width() - text_width) // 2),
                title_rect.y(),
                text_width,
                title_rect.height(),
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(selected_title_bg)
            painter.drawRoundedRect(QRectF(text_rect.adjusted(0, 2, 0, -2)), 2, 2)
            painter.setPen(selected_title_text)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, title)
        else:
            painter.setPen(title_text)
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignCenter, title)

        subtitle = metrics.elidedText(str(item.entry.subtitle or ""), Qt.TextElideMode.ElideRight, max(4, item.subtitle_rect.width() - 4))
        painter.setPen(_widget_color(self, "rb_card_sub_text", "#7b8da8"))
        painter.drawText(item.subtitle_rect, Qt.AlignmentFlag.AlignCenter, subtitle)

        try:
            self._paint_duplicate_badge(painter, item, metrics)
        except Exception:
            pass

    # 这个函数块负责绘制重复卡片角标，保持绘制路径独立于业务状态。
    def _paint_duplicate_badge(self, painter: QPainter, item: PaintedGridItem, metrics: QFontMetrics) -> None:
        role = str(getattr(item.entry, "duplicate_role", "") or "").strip().lower()
        if role not in {"keep", "delete"}:
            return
        text = tr("card_browser.paint_duplicate_badge.text_d046ac70de") if role == "keep" else tr("card_browser.paint_duplicate_badge.text_3a45c3f0d2")
        if role == "keep":
            bg = _widget_color(self, "rb_duplicate_keep_bg", "#50fa7b")
            fg = _widget_color(self, "rb_duplicate_keep_text", "#151722")
            border = _widget_color(self, "rb_duplicate_keep_border", "#50fa7b")
        else:
            bg = _widget_color(self, "rb_duplicate_delete_bg", "#ff5555")
            fg = _widget_color(self, "rb_duplicate_delete_text", "#ffffff")
            border = _widget_color(self, "rb_duplicate_delete_border", "#ff5555")
        text_width = int(metrics.horizontalAdvance(text))
        width = int(min(max(34, text_width + 12), max(34, int(item.thumb_rect.width()) - 10)))
        height = 20
        rect = QRectF(item.thumb_rect.left() + 7, item.thumb_rect.top() + 7, width, height)
        painter.save()
        saved = True
        try:
            painter.setPen(QPen(border, 1))
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(fg)
            painter.drawText(rect.toRect(), Qt.AlignmentFlag.AlignCenter, metrics.elidedText(text, Qt.TextElideMode.ElideRight, width - 8))
        finally:
            if saved:
                painter.restore()
