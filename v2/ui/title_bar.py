

from app.i18n import tr
import os
import os
from pathlib import Path

from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QHBoxLayout, QVBoxLayout
from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve, QSize, QTimer
from PySide6.QtGui import QPixmap, QIcon, QFont, QColor, QPainter, QPen
from app.icon_resources import icon_dir_available, icon_exists, icon_file_path
from app.version import APP_VERSION_SHORT
from ui.themed_rich_label import AnimatedRichTextLabel


class TitleLogoFrame(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TitleLogoFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        palette = self.palette()
        palette.setColor(self.backgroundRole(), QColor("#343241"))
        palette.setColor(self.foregroundRole(), QColor("#4a4264"))
        self.setPalette(palette)

    def paintEvent(self, event):
        background = self.palette().color(self.backgroundRole())
        border = QColor(str(self.property("themeBorderColor") or ""))
        if not border.isValid():
            border = self.palette().color(self.foregroundRole())
        if not background.isValid():
            background = QColor("#343241")
        if not border.isValid():
            border = QColor("#4a4264")

        inset = 1.0
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(border, 2.0))
            painter.setBrush(background)
            painter.drawEllipse(rect)
        finally:
            painter.end()


class DraculaTitleBar(QFrame):
    """PyDracula 风格伪标题栏。

    这里不再让标题栏自己单独裁切一组文字，而是把标题栏拆成两段：
    左侧品牌区的宽度始终与左侧菜单栏同步，Hide 收起时由右侧标题区自然滑过去遮住文字；
    右侧标题区和窗口按钮保持稳定，不会出现按钮漂移或文字残影。
    """
    def __init__(self, parent=None, icon_path=""):
        super().__init__(parent)
        self._drag_pos = None
        self._title_expanded = True
        self._base_brand_expanded_width = 180
        self._base_brand_collapsed_width = 62
        self._ui_scale = 1.0
        self._page_title_enabled = False
        self._brand_expanded_width = self._base_brand_expanded_width
        self._brand_collapsed_width = self._base_brand_collapsed_width
        self.setObjectName("TopBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(52)
        self._icon_path = icon_path
        self._resource_dir = Path(icon_path).resolve().parent if icon_path else Path.cwd()
        self._icons_dir = ":/icons" if icon_dir_available() else str(self._resource_dir / "icons")
        self._max_icon_loaded = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(0)

        self.brand_box = QFrame()
        self.brand_box.setObjectName("TitleBrandBox")
        self.brand_box.setMinimumWidth(self._brand_expanded_width)
        self.brand_box.setMaximumWidth(self._brand_expanded_width)
        self.brand_box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 品牌区使用固定坐标，而不是把文字放进会随宽度重新排布的布局。
        # 这样 Hide 收起时，标题文字不会被布局挤动，只会被逐渐裁切遮住。
        brand_layout = QHBoxLayout(self.brand_box)
        brand_layout.setContentsMargins(4, 0, 0, 0)
        brand_layout.setSpacing(0)

        self.logo_frame = TitleLogoFrame(self.brand_box)
        self.logo_frame.setFixedSize(44, 44)
        logo_layout = QVBoxLayout(self.logo_frame)
        logo_layout.setContentsMargins(5, 5, 5, 5)
        logo_layout.setSpacing(0)

        self.icon_label = QLabel()
        self.icon_label.setObjectName("TitleIcon")
        if icon_path and icon_exists(icon_path):
            self.icon_label.setPixmap(QPixmap(icon_path).scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.icon_label.setText("OP")
        self.icon_label.setAlignment(Qt.AlignCenter)
        logo_layout.addWidget(self.icon_label)
        brand_layout.addWidget(self.logo_frame, 0, Qt.AlignVCenter)
        brand_layout.addStretch(1)

        self.brand_text = QFrame(self.brand_box)
        self.brand_text.setObjectName("TitleBrandText")
        self.brand_text.setFixedSize(112, 36)
        self.brand_text.move(62, 8)
        brand_text_layout = QVBoxLayout(self.brand_text)
        brand_text_layout.setContentsMargins(0, 0, 0, 0)
        brand_text_layout.setSpacing(0)
        self.brand_title = QLabel("Onion Protocol")
        self.brand_title.setObjectName("BrandTitleLabel")
        self.brand_subtitle = QLabel(tr("ui.init.text_ee3ce07c4c", value1=APP_VERSION_SHORT))
        self.brand_subtitle.setObjectName("BrandSubtitleLabel")
        self.brand_subtitle.setProperty("updateAlert", False)
        self.brand_subtitle.setProperty("updateAlertPhase", "off")
        brand_text_layout.addWidget(self.brand_title)
        brand_text_layout.addWidget(self.brand_subtitle)
        self.brand_text.raise_()
        layout.addWidget(self.brand_box, 0)

        self.title_area = QFrame()
        self.title_area.setObjectName("TitleMainArea")
        title_area_layout = QHBoxLayout(self.title_area)
        self.title_area_layout = title_area_layout
        title_area_layout.setContentsMargins(14, 0, 0, 0)
        title_area_layout.setSpacing(8)

        self.title_label = QLabel(tr("ui.init.text_d18edc09a5"))
        self.title_label.setObjectName("WindowTitleLabel")
        self.title_label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        title_area_layout.addWidget(self.title_label, 1)

        self.page_title_group = QFrame()
        self.page_title_group.setObjectName("TitlePageGroup")
        self.page_title_group.setVisible(False)
        page_title_layout = QHBoxLayout(self.page_title_group)
        page_title_layout.setContentsMargins(0, 0, 0, 0)
        page_title_layout.setSpacing(7)

        self.page_title_accent = QFrame()
        self.page_title_accent.setObjectName("TitlePageAccent")
        page_title_layout.addWidget(self.page_title_accent, 0, Qt.AlignVCenter)

        self.page_title_text_box = QFrame()
        self.page_title_text_box.setObjectName("TitlePageTextBox")
        page_text_layout = QVBoxLayout(self.page_title_text_box)
        page_text_layout.setContentsMargins(0, 0, 0, 0)
        page_text_layout.setSpacing(0)
        self.page_title_label = AnimatedRichTextLabel("")
        self.page_title_label.setObjectName("TitlePageTitleLabel")
        self.page_title_label.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
        self.page_subtitle_label = AnimatedRichTextLabel("")
        self.page_subtitle_label.setObjectName("TitlePageSubtitleLabel")
        self.page_subtitle_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        page_text_layout.addWidget(self.page_title_label)
        page_text_layout.addWidget(self.page_subtitle_label)
        page_title_layout.addWidget(self.page_title_text_box, 1, Qt.AlignVCenter)
        title_area_layout.addWidget(self.page_title_group, 1)
        self._apply_page_title_scale()

        self.btn_min = self.create_title_button("line.svg", "—", tr("card_browser.init.text_ca8223c5fc"))
        if parent is not None:
            self.btn_min.installEventFilter(parent)
            self.btn_min.clicked.connect(parent.showMinimized)
        title_area_layout.addWidget(self.btn_min)

        self.btn_max = self.create_title_button("zuidahua.svg", "□", tr("card_browser.init.text_572113a0f6"))
        self._max_icon_loaded = not self.btn_max.icon().isNull()
        if parent is not None:
            self.btn_max.installEventFilter(parent)
            self.btn_max.clicked.connect(self.toggle_max_restore)
        title_area_layout.addWidget(self.btn_max)

        self.btn_close = self.create_title_button("X.svg", "×", tr("card_browser.show_detail_tag_picker.text_6c14bd7f6f"), close=True)
        if parent is not None:
            self.btn_close.installEventFilter(parent)
            self.btn_close.clicked.connect(parent.close)
        title_area_layout.addWidget(self.btn_close)

        layout.addWidget(self.title_area, 1)

        self._brand_animation = QPropertyAnimation(self.brand_box, b"minimumWidth", self)
        self._brand_animation.setDuration(240)
        self._brand_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._brand_animation.valueChanged.connect(lambda value: self.brand_box.setMaximumWidth(int(value)))
        self._brand_animation.finished.connect(self.finish_title_animation)
        self._version_update_alert_phase = False
        self._version_update_alert_timer = QTimer(self)
        self._version_update_alert_timer.setInterval(620)
        self._version_update_alert_timer.timeout.connect(self._toggle_version_update_alert)


    def _scaled(self, value):
        return max(1, int(round(value * getattr(self, "_ui_scale", 1.0))))

    def resizeEvent(self, event):
        super().resizeEvent(event)

    def apply_scale(self, scale=1.0):
        """Apply proportional UI scaling to fixed title-bar geometry."""
        try:
            scale = float(scale)
        except Exception:
            scale = 1.0
        scale = max(0.72, min(1.45, scale))
        self._ui_scale = scale
        self._brand_expanded_width = self._scaled(self._base_brand_expanded_width)
        self._brand_collapsed_width = self._scaled(self._base_brand_collapsed_width)

        self.setFixedHeight(self._scaled(52))
        self.brand_box.setMinimumWidth(self._brand_expanded_width if self._title_expanded else self._brand_collapsed_width)
        self.brand_box.setMaximumWidth(self._brand_expanded_width if self._title_expanded else self._brand_collapsed_width)
        self.logo_frame.setFixedSize(self._scaled(44), self._scaled(44))
        self.logo_frame.style().unpolish(self.logo_frame)
        self.logo_frame.style().polish(self.logo_frame)
        if getattr(self, "_icon_path", "") and icon_exists(self._icon_path):
            self.icon_label.setPixmap(QPixmap(self._icon_path).scaled(self._scaled(28), self._scaled(28), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._lock_brand_text_position()
        for button in (self.btn_min, self.btn_max, self.btn_close):
            button.setFixedSize(self._scaled(34), self._scaled(30))
            button.setIconSize(QSize(self._scaled(14), self._scaled(14)))
        self._apply_page_title_scale()

    def _apply_page_title_scale(self):
        if not hasattr(self, "page_title_group"):
            return
        self.page_title_group.setFixedHeight(self._scaled(34))
        self.page_title_accent.setFixedSize(self._scaled(3), self._scaled(27))
        self.page_title_text_box.setMinimumHeight(self._scaled(30))
        self.page_title_label.setFixedHeight(self._scaled(16))
        self.page_subtitle_label.setFixedHeight(self._scaled(12))

        title_font = QFont(self.page_title_label.font())
        title_font.setPixelSize(self._scaled(13))
        title_font.setWeight(QFont.Weight.ExtraBold)
        self.page_title_label.setFont(title_font)

        subtitle_font = QFont(self.page_subtitle_label.font())
        subtitle_font.setPixelSize(self._scaled(10))
        subtitle_font.setWeight(QFont.Weight.DemiBold)
        self.page_subtitle_label.setFont(subtitle_font)

    def set_page_title(self, title="", subtitle="", enabled=False):
        enabled = bool(enabled)
        self._page_title_enabled = enabled
        if hasattr(self, "page_title_group"):
            self.page_title_label.setText(title or "")
            self.page_subtitle_label.setText(subtitle or "")
            self.page_title_group.setVisible(enabled)
            self.title_label.setVisible(not enabled)
            self._apply_page_title_scale()

    def set_page_title_segments(self, title_segments=None, subtitle_segments=None, title="", subtitle="", enabled=False, theme=None):
        self.set_page_title(title, subtitle, enabled)
        if not hasattr(self, "page_title_group"):
            return
        for label, segments, fallback in (
            (self.page_title_label, title_segments, title),
            (self.page_subtitle_label, subtitle_segments, subtitle),
        ):
            if hasattr(label, "set_theme"):
                label.set_theme(theme)
            if hasattr(label, "set_segments"):
                label.set_segments(segments or [{"text": fallback or ""}], fallback)

    def set_window_title_visible(self, visible=True):
        if getattr(self, "_page_title_enabled", False):
            self.title_label.setVisible(False)
            return
        self.title_label.setVisible(bool(visible))

    def set_version_update_alert(self, active=False, tooltip=""):
        active = bool(active)
        if not hasattr(self, "brand_subtitle"):
            return
        self.brand_subtitle.setToolTip(str(tooltip or ""))
        if active:
            self._version_update_alert_phase = True
            self._set_brand_subtitle_alert_phase(True, True)
            if not self._version_update_alert_timer.isActive():
                self._version_update_alert_timer.start()
            return
        self._version_update_alert_timer.stop()
        self._version_update_alert_phase = False
        self._set_brand_subtitle_alert_phase(False, False)

    def _toggle_version_update_alert(self):
        self._version_update_alert_phase = not bool(getattr(self, "_version_update_alert_phase", False))
        self._set_brand_subtitle_alert_phase(True, self._version_update_alert_phase)

    def _set_brand_subtitle_alert_phase(self, active, phase_on):
        label = getattr(self, "brand_subtitle", None)
        if label is None:
            return
        label.setProperty("updateAlert", bool(active))
        label.setProperty("updateAlertPhase", "on" if phase_on else "off")
        label.style().unpolish(label)
        label.style().polish(label)
        label.update()

    def finish_title_animation(self):
        brand_width = self._brand_expanded_width if self._title_expanded else self._brand_collapsed_width
        self.brand_box.setMinimumWidth(brand_width)
        self.brand_box.setMaximumWidth(brand_width)
        self._lock_brand_text_position()

    def _lock_brand_text_position(self):
        """固定品牌文字坐标，避免 Hide 动画时被布局挤动。"""
        if hasattr(self, "brand_text"):
            self.brand_text.setFixedSize(self._scaled(112), self._scaled(36))
            self.brand_text.move(self._scaled(62), self._scaled(8))
            self.brand_text.raise_()

    def set_title_expanded(self, expanded=True, animated=True):
        """让标题栏左侧品牌区与左侧菜单同步伸缩。"""
        expanded = bool(expanded)
        self._title_expanded = expanded
        target_width = self._brand_expanded_width if expanded else self._brand_collapsed_width

        if not animated:
            self._brand_animation.stop()
            self.brand_box.setMinimumWidth(target_width)
            self.brand_box.setMaximumWidth(target_width)
            self._lock_brand_text_position()
            return

        self._lock_brand_text_position()
        self._brand_animation.stop()
        start_width = self.brand_box.width()
        if start_width <= 0:
            start_width = self._brand_expanded_width if not expanded else self._brand_collapsed_width
        self.brand_box.setMinimumWidth(start_width)
        self.brand_box.setMaximumWidth(start_width)
        self._brand_animation.setStartValue(start_width)
        self._brand_animation.setEndValue(target_width)
        self._brand_animation.start()


    def find_title_icon(self, file_name):
        candidates = [file_name]
        if file_name.lower() == "x.svg":
            candidates.append("x.svg")
        for name in candidates:
            path = icon_file_path(name, self._icons_dir)
            if path:
                return path
        return ""

    def create_title_button(self, icon_file, fallback_text, tooltip, close=False):
        button = QPushButton("")
        button.setObjectName("TitleBarCloseButton" if close else "TitleBarButton")
        button.setToolTip(tooltip)
        button.setFixedSize(34, 30)
        button.setProperty("titleIconFile", icon_file)
        button.setProperty("titleCloseButton", bool(close))
        icon_path = self.find_title_icon(icon_file)
        if icon_path:
            button.setIcon(QIcon(icon_path))
            button.setIconSize(QSize(14, 14))
        else:
            button.setText(fallback_text)
        return button

    def toggle_max_restore(self):
        window = self.window()
        if window.isMaximized():
            prepare_scale = getattr(window, "prepare_window_state_scale", None)
            if callable(prepare_scale):
                prepare_scale(False)
            window.showNormal()
            if not self._max_icon_loaded:
                self.btn_max.setText("□")
        else:
            prepare_scale = getattr(window, "prepare_window_state_scale", None)
            if callable(prepare_scale):
                prepare_scale(True)
            window.showMaximized()
            if not self._max_icon_loaded:
                self.btn_max.setText("❐")

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_max_restore()
            event.accept()
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton and not self.window().isMaximized():
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)
