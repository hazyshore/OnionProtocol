# 卡片浏览器卡片控件：定义单个资源卡片的缩略图、标题和选中呈现。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QMimeData, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDrag, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QSizePolicy, QVBoxLayout

from ui.resource_browser_v2.browser.color_utils import resource_browser_qcolor
from ui.resource_browser_v2.browser.image_utils import _load_preview_pixmap, _resource_thumb_size
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个函数块负责处理ancestor颜色，服务浏览器网格、侧栏或详情的当前运行路径。
def _ancestor_color(widget, name: str, fallback: str) -> QColor:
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


# 这个函数块负责处理ancestor颜色any，服务浏览器网格、侧栏或详情的当前运行路径。
def _ancestor_color_any(widget, names: tuple[str, ...], fallback: str) -> QColor:
    for name in names:
        color = _ancestor_color(widget, name, "")
        if color.isValid():
            return color
    return QColor(fallback)


# 这个类块封装资源标题标签文本，集中维护浏览器 UI 核心的状态和回调。
class ResourceTitleLabel(QLabel):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._selected = False
        self._cached_width = -1
        self._cached_text = ""
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    # 这个函数块负责设置已选状态，确保相关控件和缓存同步变化。
    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.setProperty("selected", self._selected)
        self.update()

    # 这个函数块负责处理set文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def setText(self, text: str) -> None:
        self._cached_width = -1
        self._cached_text = ""
        super().setText(text)

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        metrics = QFontMetrics(self.font())
        available_width = max(4, self.width() - 4)
        if self._cached_width != available_width:
            self._cached_width = available_width
            self._cached_text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideMiddle, available_width)
        text = self._cached_text
        text_width = min(self.width(), metrics.horizontalAdvance(text) + 4)
        text_height = min(self.height(), metrics.height())
        x = max(0, (self.width() - text_width) // 2)
        y = max(0, (self.height() - text_height) // 2)
        text_rect = QRect(x, y, text_width, text_height)
        if self._selected and text.strip():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_ancestor_color(self, "rb_card_selected_title_bg", "#2f8cff"))
            painter.drawRoundedRect(QRectF(text_rect), 2, 2)
        painter.setPen(
            _ancestor_color(self, "rb_card_selected_title_text", "#ffffff")
            if self._selected
            else _ancestor_color(self, "rb_card_title_text", "#f8f8f2")
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

# 这个类块封装资源Preview标签文本，集中维护浏览器 UI 核心的状态和回调。
class ResourcePreviewLabel(QLabel):
    _THUMB_RADIUS = 8

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None):
        super().__init__(parent)
        self._selected = False
        self._display_pixmap = QPixmap()

    # 这个函数块负责处理setPixmap，服务浏览器网格、侧栏或详情的当前运行路径。
    def setPixmap(self, pixmap: QPixmap) -> None:
        if pixmap.isNull():
            self._display_pixmap = QPixmap()
            super().setPixmap(QPixmap())
            self.update()
            return
        self._display_pixmap = pixmap
        super().setText("")
        super().setPixmap(pixmap)
        self.update()

    # 这个函数块负责处理set文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def setText(self, text: str) -> None:
        if str(text or ""):
            self._display_pixmap = QPixmap()
            super().setPixmap(QPixmap())
        super().setText(text)

    # 这个函数块负责设置已选状态，确保相关控件和缓存同步变化。
    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.setProperty("selected", self._selected)
        self.update()

    # 这个函数块负责处理enter事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    # 这个函数块负责处理leave事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        border_width = 2
        inset = border_width / 2.0
        rect = QRectF(inset, inset, self.width() - border_width, self.height() - border_width)
        radius = max(1.0, min(float(self._THUMB_RADIUS), rect.width() / 2.0, rect.height() / 2.0))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ancestor_color_any(self, ("rb_card_thumb_bg", "rb_preview_bg"), "#15161d"))
        painter.drawPath(path)

        pixmap = self._display_pixmap
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            painter.save()
            painter.setClipPath(path)
            painter.drawPixmap(self.rect(), pixmap, pixmap.rect())
            painter.restore()
        else:
            painter.setPen(_ancestor_color(self, "rb_stack_accent", "#ff79c6"))
            painter.drawText(self.rect(), self.alignment(), self.text())

        if self._selected:
            border_color = _ancestor_color_any(
                self,
                ("rb_card_thumb_selected_border", "rb_card_selected_outline"),
                "#6ecbff",
            )
        elif self.underMouse():
            border_color = _ancestor_color(self, "rb_card_thumb_hover_border", "#3f506c")
        else:
            border_color = _ancestor_color(self, "rb_card_thumb_border", "#44475a")
        painter.setPen(QPen(border_color, border_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()

# 这个类块封装资源StackPreview标签文本，集中维护浏览器 UI 核心的状态和回调。
class ResourceStackPreviewLabel(QLabel):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._stack_paths: list[str] = []
        self._stack_pixmaps: list[QPixmap] = []
        self._stack_file_types: list[str] = []
        self._stack_count = 0
        self._previous_stack_count = 0
        self._stack_progress = 1.0
        self._incoming_stack_path = ""
        self._stack_timer = QTimer(self)
        self._stack_timer.setInterval(16)
        self._stack_timer.timeout.connect(self._advance_stack_animation)

    # 这个函数块负责清理stack状态，避免旧数据影响下一次渲染。
    def clear_stack(self) -> None:
        self._stack_timer.stop()
        self._stack_paths = []
        self._stack_pixmaps = []
        self._stack_file_types = []
        self._stack_count = 0
        self._previous_stack_count = 0
        self._stack_progress = 1.0
        self._incoming_stack_path = ""
        self.update()

    # 这个函数块负责处理setPixmap，服务浏览器网格、侧栏或详情的当前运行路径。
    def setPixmap(self, pixmap: QPixmap) -> None:
        self.clear_stack()
        super().setPixmap(pixmap)

    # 这个函数块负责处理set文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def setText(self, text: str) -> None:
        self.clear_stack()
        super().setText(text)

    # 这个函数块负责设置stack条目状态，确保相关控件和缓存同步变化。
    def set_stack_entries(self, paths: list[str], total_count: int, file_types: list[str] | None = None) -> None:
        previous_paths = list(self._stack_paths)
        previous_count = int(self._stack_count)
        pairs = [
            (str(path), str(file_type or "").strip().lower())
            for path, file_type in zip(list(paths or []), list(file_types or []))
            if str(path or "").strip()
        ]
        if not pairs:
            pairs = [(str(path), "") for path in list(paths or []) if str(path or "").strip()]
        pairs = pairs[-4:]
        paths = [path for path, _file_type in pairs]
        if total_count <= 1 or not paths:
            self.clear_stack()
            return
        self._stack_count = int(total_count)
        self._previous_stack_count = previous_count
        loaded_paths: list[str] = []
        pixmaps: list[QPixmap] = []
        loaded_types: list[str] = []
        background = _ancestor_color(self, "rb_preview_bg", "#1f2029")
        for path, file_type in pairs:
            target = self._stack_target_size(file_type)
            pix = _load_preview_pixmap(path, target, background_color=background)
            if not pix.isNull():
                loaded_paths.append(path)
                pixmaps.append(pix)
                loaded_types.append(file_type)
        if not pixmaps:
            self.clear_stack()
            return
        added = [path for path in loaded_paths if path not in previous_paths]
        self._incoming_stack_path = added[-1] if added else ""
        if self._stack_count <= previous_count:
            self._incoming_stack_path = ""
        self._stack_paths = loaded_paths
        self._stack_pixmaps = pixmaps
        self._stack_file_types = loaded_types
        super().setPixmap(QPixmap())
        super().setText("")
        if self._incoming_stack_path:
            self._stack_progress = 0.0
            self._stack_timer.start()
        else:
            self._stack_progress = 1.0
            self._stack_timer.stop()
        self.update()

    # 这个函数块负责处理advancestackanimation，服务浏览器网格、侧栏或详情的当前运行路径。
    def _advance_stack_animation(self) -> None:
        self._stack_progress = min(1.0, self._stack_progress + 0.09)
        if self._stack_progress >= 1.0:
            self._stack_timer.stop()
        self.update()

    # 这个函数块负责处理stack目标尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
    def _stack_target_size(self, file_type: str = "") -> QSize:
        kind = str(file_type or "").strip().lower()
        if kind == "scene":
            width = max(72, min(int(self.width() * 0.56), self.width() - 104))
            return QSize(width, max(40, int(width * 9 / 16)))
        height = max(104, min(int(self.height() * 0.66), self.height() - 104))
        return QSize(max(72, int(height / 1.42)), height)

    # 这个函数块负责处理stack卡片rect，服务浏览器网格、侧栏或详情的当前运行路径。
    def _stack_card_rect(self, pix: QPixmap, center_x: float, center_y: float, file_type: str = "") -> QRectF:
        # 多选叠卡外框用卡片标准比例，而不是用图像内容把场景卡撑得过宽。
        available = self._stack_target_size(file_type)
        scaled = pix.scaled(
            available,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        return QRectF(
            center_x - scaled.width() / 2,
            center_y - scaled.height() / 2,
            scaled.width(),
            scaled.height(),
        )

    # 这个函数块负责处理绘制事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def paintEvent(self, event) -> None:
        if not self._stack_pixmaps:
            super().paintEvent(event)
            return

        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        progress = 1.0 - pow(1.0 - self._stack_progress, 3)
        slap_bump = 1.0 - abs(2.0 * self._stack_progress - 1.0)
        center_x = self.width() / 2
        center_y = self.height() * 0.47
        offsets = [(-14, -9, -6), (-5, -3, 2), (5, 4, -2), (14, 9, 5)]
        cards = list(zip(self._stack_paths, self._stack_pixmaps, self._stack_file_types))
        start = max(0, len(offsets) - len(cards))
        incoming: tuple[str, QPixmap, str, tuple[int, int, int]] | None = None
        for (path, pix, file_type), (dx, dy, angle) in zip(cards, offsets[start:]):
            if path == self._incoming_stack_path:
                incoming = (path, pix, file_type, (dx, dy, angle))
                continue
            x = center_x + dx
            y = center_y + dy
            rect = self._stack_card_rect(pix, x, y, file_type)
            painter.save()
            painter.translate(rect.center())
            painter.rotate(angle)
            local = QRectF(-rect.width() / 2, -rect.height() / 2, rect.width(), rect.height())
            painter.drawPixmap(local.toRect(), pix)
            painter.setPen(QPen(_ancestor_color(self, "rb_stack_accent", "#6ecbff"), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(local, 7, 7)
            painter.restore()

        if incoming is not None:
            _path, pix, file_type, (dx, dy, angle) = incoming
            final_x = center_x + dx
            final_y = center_y + dy
            x = final_x + (self.width() * 0.56) * (1.0 - progress)
            y = final_y - 34 * (1.0 - progress)
            rect = self._stack_card_rect(pix, x, y, file_type)
            painter.save()
            painter.translate(rect.center())
            painter.rotate(angle + 20 * (1.0 - progress))
            scale = 1.0 + 0.035 * slap_bump
            painter.scale(scale, scale)
            local = QRectF(-rect.width() / 2, -rect.height() / 2, rect.width(), rect.height())
            painter.setPen(QPen(_ancestor_color(self, "rb_stack_accent", "#6ecbff"), 2.0))
            painter.drawPixmap(local.toRect(), pix)
            painter.setPen(QPen(_ancestor_color(self, "rb_stack_badge_text", "#ffffff"), 1.1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(local, 7, 7)
            painter.restore()

        badge = tr("card_browser.paintevent.text_f0673c80fe", value1=self._stack_count)
        metrics = painter.fontMetrics()
        badge_width = max(44, metrics.horizontalAdvance(badge) + 18)
        badge_rect = QRectF(self.width() - badge_width - 12, 12, badge_width, 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ancestor_color(self, "rb_stack_badge_bg", "#bd93f9"))
        painter.drawRoundedRect(badge_rect, 13, 13)
        painter.setPen(_ancestor_color(self, "rb_stack_badge_text", "#ffffff"))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)
        painter.end()

# 这个类块封装资源卡片，集中维护浏览器 UI 核心的状态和回调。
class ResourceCard(QFrame):
    clicked = Signal(object, object)
    contextRequested = Signal(object, object)
    _TITLE_HEIGHT = 15
    _SUBTITLE_HEIGHT = 11
    _MARGIN_TOP = 2
    _MARGIN_RIGHT = 2
    _MARGIN_BOTTOM = 5
    _MARGIN_LEFT = 2
    _SPACING = 4

    # 这个函数块负责处理chrome宽度，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def chrome_width(cls) -> int:
        return cls._MARGIN_LEFT + cls._MARGIN_RIGHT

    # 这个函数块负责处理卡片高度用于缩略图，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def card_height_for_thumb(cls, thumb_height: int) -> int:
        return (
            int(thumb_height)
            + cls._TITLE_HEIGHT
            + cls._SUBTITLE_HEIGHT
            + cls._MARGIN_TOP
            + cls._MARGIN_BOTTOM
            + cls._SPACING * 2
        )

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, entry: ResourceBrowserEntry, thumb_width: int | QSize, parent=None):
        super().__init__(parent)
        self.entry = entry
        self._drag_start_pos = None
        self._deferred_click_modifiers = None
        self._drag_started = False
        self.drag_paths_provider = None
        self.setObjectName("ResourceBrowserCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            self._MARGIN_LEFT,
            self._MARGIN_TOP,
            self._MARGIN_RIGHT,
            self._MARGIN_BOTTOM,
        )
        layout.setSpacing(self._SPACING)

        if isinstance(thumb_width, QSize):
            thumb_size = thumb_width
        else:
            thumb_size = _resource_thumb_size(entry, thumb_width)
        self.preview = ResourcePreviewLabel()
        self.preview.setObjectName("ResourceBrowserThumb")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(thumb_size)
        self.preview.setText(tr("card_browser.show_entry_detail.text_ebb36ae2ca"))
        layout.addWidget(self.preview)

        title = ResourceTitleLabel(entry.title)
        title.setObjectName("ResourceBrowserCardTitle")
        title.setFixedWidth(thumb_size.width())
        title.setFixedHeight(self._TITLE_HEIGHT)
        title.setWordWrap(False)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setToolTip(entry.title)
        self.title_label = title
        layout.addWidget(title)

        self.size_label = QLabel(entry.image_size or " ", self)
        self.size_label.setObjectName("ResourceBrowserCardSize")
        self.size_label.setFixedWidth(thumb_size.width())
        self.size_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.size_label.hide()

        subtitle = self._subtitle_text(entry)
        sub = QLabel(subtitle)
        sub.setObjectName("ResourceBrowserCardSub")
        sub.setFixedWidth(thumb_size.width())
        sub.setFixedHeight(self._SUBTITLE_HEIGHT)
        sub.setWordWrap(False)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setToolTip(subtitle)
        self.subtitle_label = sub
        layout.addWidget(sub)

        self._apply_thumb_geometry(thumb_size)

    # 这个函数块负责应用缩略图geometry结果，把后台数据转换为当前 UI 状态。
    def _apply_thumb_geometry(self, thumb_size: QSize) -> None:
        thumb_size = QSize(max(1, int(thumb_size.width())), max(1, int(thumb_size.height())))
        self.preview.setFixedSize(thumb_size)
        self.title_label.setFixedWidth(thumb_size.width())
        self.size_label.setFixedWidth(thumb_size.width())
        self.subtitle_label.setFixedWidth(thumb_size.width())
        card_width = thumb_size.width() + self._MARGIN_LEFT + self._MARGIN_RIGHT
        card_height = self.card_height_for_thumb(thumb_size.height())
        self.setFixedSize(card_width, card_height)

    # 这个函数块负责处理rebind，服务浏览器网格、侧栏或详情的当前运行路径。
    def rebind(self, entry: ResourceBrowserEntry, thumb_width: int | QSize) -> None:
        self.entry = entry
        self._drag_start_pos = None
        self._deferred_click_modifiers = None
        self._drag_started = False
        if isinstance(thumb_width, QSize):
            thumb_size = thumb_width
        else:
            thumb_size = _resource_thumb_size(entry, thumb_width)
        self._apply_thumb_geometry(thumb_size)
        self.preview.setText(tr("card_browser.show_entry_detail.text_ebb36ae2ca"))
        self.title_label.setText(entry.title)
        self.title_label.setToolTip(entry.title)
        self.size_label.setText(entry.image_size or " ")
        subtitle = self._subtitle_text(entry)
        self.subtitle_label.setText(subtitle)
        self.subtitle_label.setToolTip(subtitle)
        self.set_selected(False)

    # 这个函数块负责处理subtitle文本，服务浏览器网格、侧栏或详情的当前运行路径。
    def _subtitle_text(self, entry: ResourceBrowserEntry) -> str:
        base = str(entry.subtitle or "").strip()
        if str(entry.file_type or "").strip().lower() != "character":
            return base
        blocked = {"KK", "KKS", tr("card_browser.organize_current_manage_folder.text_5faece5e08"), tr("card_browser.organize_current_manage_folder.text_65bef0dc74"), tr("card_browser.organize_current_manage_folder.text_f02fb4430f")}
        personality = next(
            (
                str(tag).strip()
                for tag in list(getattr(entry, "auto_tags", []) or [])
                if str(tag).strip() and str(tag).strip() not in blocked
            ),
            "",
        )
        if not personality or personality in base:
            return base
        return f"{base} / {personality}" if base else personality

    # 这个函数块负责设置缩略图状态，确保相关控件和缓存同步变化。
    def set_thumbnail(self, pix: QPixmap) -> None:
        if pix.isNull():
            self.preview.setPixmap(QPixmap())
            self.preview.setText(tr("card_browser.apply_loaded_entry_detail.text_6fd0592e68"))
            return
        self.preview.setText("")
        self.preview.setPixmap(pix)

    # 这个函数块负责处理mousePress事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            self._drag_started = False
            modifiers = event.modifiers()
            keep_multi_selection = (
                bool(self.property("selected"))
                and not (modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
            )
            if keep_multi_selection:
                self._deferred_click_modifiers = modifiers
                event.accept()
                return
            self._deferred_click_modifiers = None
            self.clicked.emit(self.entry, event.modifiers())
        elif event.button() == Qt.MouseButton.RightButton:
            self.contextRequested.emit(self.entry, event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self.mapToGlobal(event.pos()))
            event.accept()
            return
        super().mousePressEvent(event)

    # 这个函数块负责处理mouse移动事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if (pos - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            super().mouseMoveEvent(event)
            return
        paths = []
        provider = getattr(self, "drag_paths_provider", None)
        if callable(provider):
            try:
                paths = [str(value) for value in list(provider(self.entry) or []) if str(value or "").strip()]
            except Exception:
                paths = []
        if not paths:
            paths = [self.entry.path]
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            super().mouseMoveEvent(event)
            return

        self._drag_started = True
        self._deferred_click_modifiers = None
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path.resolve(strict=False))) for path in files])
        mime.setData("application/x-onion-resource-card-paths", "\n".join(str(path.resolve(strict=False)) for path in files).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pix = self.preview.pixmap()
        if pix is not None and not pix.isNull():
            drag.setPixmap(pix.scaled(
                96,
                128,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.CopyAction)
        self._drag_start_pos = None
        event.accept()

    # 这个函数块负责处理mouseRelease事件，服务浏览器网格、侧栏或详情的当前运行路径。
    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._deferred_click_modifiers is not None and not self._drag_started:
            modifiers = self._deferred_click_modifiers
            self._deferred_click_modifiers = None
            self._drag_start_pos = None
            self.clicked.emit(self.entry, modifiers)
            event.accept()
            return
        self._deferred_click_modifiers = None
        self._drag_start_pos = None
        self._drag_started = False
        super().mouseReleaseEvent(event)

    # 这个函数块负责设置已选状态，确保相关控件和缓存同步变化。
    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        self.preview.set_selected(bool(selected))
        self.title_label.set_selected(bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)
        self.preview.style().unpolish(self.preview)
        self.preview.style().polish(self.preview)


# 这个类块封装资源Placeholder卡片，集中维护浏览器 UI 核心的状态和回调。
class ResourcePlaceholderCard(QFrame):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, thumb_size: QSize, parent=None):
        super().__init__(parent)
        thumb_size = QSize(max(1, int(thumb_size.width())), max(1, int(thumb_size.height())))
        self.setObjectName("ResourceBrowserCard")
        self.setProperty("placeholder", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            ResourceCard._MARGIN_LEFT,
            ResourceCard._MARGIN_TOP,
            ResourceCard._MARGIN_RIGHT,
            ResourceCard._MARGIN_BOTTOM,
        )
        layout.setSpacing(ResourceCard._SPACING)

        preview = ResourcePreviewLabel()
        preview.setObjectName("ResourceBrowserThumb")
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setFixedSize(thumb_size)
        preview.setText(tr("card_browser.init.text_514c33af5c"))
        self.preview = preview
        layout.addWidget(preview)

        title = ResourceTitleLabel("")
        title.setObjectName("ResourceBrowserCardTitle")
        title.setFixedWidth(thumb_size.width())
        title.setFixedHeight(ResourceCard._TITLE_HEIGHT)
        self.title_label = title
        layout.addWidget(title)

        sub = QLabel("")
        sub.setObjectName("ResourceBrowserCardSub")
        sub.setFixedWidth(thumb_size.width())
        sub.setFixedHeight(ResourceCard._SUBTITLE_HEIGHT)
        self.subtitle_label = sub
        layout.addWidget(sub)

        self.rebind(thumb_size)

    # 这个函数块负责处理rebind，服务浏览器网格、侧栏或详情的当前运行路径。
    def rebind(self, thumb_size: QSize) -> None:
        thumb_size = QSize(max(1, int(thumb_size.width())), max(1, int(thumb_size.height())))
        self.preview.setFixedSize(thumb_size)
        self.preview.setText(tr("card_browser.init.text_514c33af5c"))
        self.title_label.setFixedWidth(thumb_size.width())
        self.subtitle_label.setFixedWidth(thumb_size.width())
        self.setFixedSize(
            thumb_size.width() + ResourceCard.chrome_width(),
            ResourceCard.card_height_for_thumb(thumb_size.height()),
        )
