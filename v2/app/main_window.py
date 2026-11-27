import sys
import os
import shutil
import json
import ctypes
import ctypes.wintypes
import hashlib
import time
from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QPushButton, QCheckBox, QTextEdit, QLineEdit, QFileDialog,
    QMessageBox, QComboBox, QLabel, QFrame, QButtonGroup, QStackedWidget, QListView, QListWidget, QSizePolicy,
    QSpinBox, QApplication,
    QGraphicsDropShadowEffect,
    QAbstractScrollArea,
)
from PySide6.QtCore import Qt, QTimer, QUrl, QSize, QPropertyAnimation, QEasingCurve, QEvent, QRectF
from PySide6.QtGui import (
    QIcon, QDesktopServices, QAction, QPixmap, QPainter, QColor, QPalette, QBrush, QCursor,
    QTextCharFormat, QTextCursor, QPainterPath, QPen, QRegion,
)

from app.card_browser_title_toolbar import CARD_BROWSER_PAGE_INDEX, CardBrowserTitleToolbarController
from app.i18n import (
    LANGUAGE_CONFIG_KEY,
    configure_i18n,
    detect_system_locale,
    install_qt_translator,
    normalize_locale,
    tr,
)
from app.constants import (
    EXTRA_TOOL_SCAN_DRIVES, EXTRA_TOOL_SCAN_PARENT_DIRS,
    WINRAR_MIN_RECOMMENDED_VERSION, WINRAR_LATEST_REFERENCE_VERSION,
    SEVENZIP_MIN_RECOMMENDED_VERSION, SEVENZIP_LATEST_REFERENCE_VERSION,
)
from app.version import APP_VERSION_DISPLAY, app_display_name, release_channel_label
from core.utils import *
from core import forum_checkin
from core.tool_versions import detect_tool_version, format_tool_version_log, build_environment_warnings
from core.pack_options import (
    normalize_pack_compression_level,
    normalize_pack_dictionary_size,
    normalize_pack_method,
    normalize_pack_solid_block_size,
    normalize_pack_thread_count,
    normalize_pack_word_size,
    pack_compression_level_value,
)
from core.update_checker import (
    UPDATE_CHECK_CONFIG_KEY,
    UPDATE_STATUS_AVAILABLE,
    UPDATE_STATUS_DISABLED,
    UPDATE_STATUS_ERROR,
    UPDATE_STATUS_UNCONFIGURED,
    UPDATE_STATUS_UP_TO_DATE,
    normalize_update_check_config,
    update_notes_text,
)
from ui.dialogs import MissingToolDialog
from ui.long_press_button import LongPressActionButton
from ui.queue_widgets import DropListWidget
from ui.title_bar import DraculaTitleBar
from ui.wallpaper import AnimatedWallpaperHost
from ui.rich_text import resolve_rich_text
from ui.themed_rich_label import AnimatedRichTextLabel
from ui.cards import create_card as build_card, add_form_label as build_form_label
from ui.cut_corner_overlay import set_cut_corner_overlay
from ui.floating_scrollbars import RoundedOverlayScrollBar
from ui.scrollbar_fade import install_scrollbar_fade_for_widgets
from ui.styles import get_stylesheet
from ui.themes import (
    CONFIG_THEME_KEY,
    DEFAULT_THEME_ID,
    apply_background_transparency,
    background_is_active,
    ensure_user_theme_dir,
    load_theme,
    resolve_theme_background,
    theme_color,
    theme_effect_color,
    theme_effect_radius,
    theme_font,
    theme_shape,
)
from ui.pages.log_page import setup_log_page
from ui.pages.settings_page import setup_settings_page
from ui.pages.about_page import refresh_about_theme_local_styles, refresh_about_update_status, setup_about_page
from ui.pages.koi_card_manage_page import setup_koi_card_manage_page
from ui.pages.koi_editor_page import setup_koi_editor_page
from ui.pages.koi_share_page import setup_koi_share_page
from ui.pages.koi_coordinate_page import setup_koi_coordinate_page
from ui.mod_repository import auto_load_zipmod_index_on_startup, setup_koi_zipmod_page
from ui.mod_completion import setup_mod_completion_page
from ui.mod_upgrade import setup_mod_upgrade_page
from ui.plugin_manager import setup_plugin_manager_page, start_configured_plugin_scans_on_startup
from ui.pages.koi_scene_page import setup_koi_scene_page
from ui.pages.checkin_page import setup_checkin_page
from ui.pages.unpack_page import setup_unpack_page
from ui.pages.pack_page import (
    combo_actual_text,
    set_combo_value,
    set_combo_disabled_display,
    setup_pack_page,
    sync_pack_compression_detail_options,
)
from workers.unpack_worker import UnpackWorker
from workers.pack_worker import PackWorker
from workers.update_check_worker import UpdateCheckWorker
from app.icon_resources import app_icon_path, icon_dir_available, icon_exists, icon_file_path

try:
    from PySide6.QtSvg import QSvgRenderer
except Exception:
    QSvgRenderer = None


def _safe_path_exists(path: Path) -> bool:
    """Return False when Windows exposes a drive that cannot be queried."""
    try:
        return path.exists()
    except OSError:
        return False


def _safe_path_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_path_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


class WindowShellFrame(QFrame):
    """Outer frameless-window surface with matched rounded background."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("WindowShell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._background = QColor("#1e1f29")
        self._border = QColor("#2f3142")
        self._corner_radius = 16.0
        self._border_width = 1.0

    def set_chrome_colors(self, background: str, border: str) -> None:
        bg = QColor(background)
        bd = QColor(border)
        if bg.isValid():
            self._background = bg
        if bd.isValid():
            self._border = bd
        self.update()

    def set_chrome_shape(self, radius: float, border_width: float = 1.0) -> None:
        self._corner_radius = max(0.0, float(radius))
        self._border_width = max(0.0, float(border_width))
        self._update_content_clip()
        self.update()

    def chrome_content_margin(self) -> int:
        return int(round(self._border_width))

    def chrome_content_radius(self) -> float:
        return max(0.0, self._corner_radius - self._border_width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_content_clip()

    def _update_content_clip(self) -> None:
        # 顶层窗口不用整数 mask；这里仅裁掉贴边子控件，外层 overlay 再画抗锯齿边。
        rect = self.rect()
        radius = min(self._corner_radius, rect.width() / 2, rect.height() / 2)
        if radius <= 0 or rect.width() <= 0 or rect.height() <= 0:
            self.clearMask()
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), radius, radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def paintEvent(self, event):
        super().paintEvent(event)
        rect = self.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            radius = min(self._corner_radius, rect.width() / 2, rect.height() / 2)
            inset = self._border_width / 2.0
            draw_rect = QRectF(rect).adjusted(inset, inset, -inset, -inset)
            path = QPainterPath()
            path.addRoundedRect(draw_rect, radius, radius)
            painter.fillPath(path, self._background)
        finally:
            painter.end()


class WindowShellBorderOverlay(QWidget):
    """Transparent overlay that keeps the themed window border above page content."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("WindowShellBorderOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._border = QColor("#2f3142")
        self._corner_radius = 16.0
        self._border_width = 1.0

    def set_chrome_colors(self, border: str) -> None:
        color = QColor(border)
        if color.isValid():
            self._border = color
        self.update()

    def set_chrome_shape(self, radius: float, border_width: float = 1.0) -> None:
        self._corner_radius = max(0.0, float(radius))
        self._border_width = max(0.0, float(border_width))
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        rect = self.rect()
        if self._border_width <= 0 or rect.width() <= 0 or rect.height() <= 0:
            return

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            radius = min(self._corner_radius, rect.width() / 2, rect.height() / 2)
            # QRegion 窗口 mask 是整数裁剪，这层稍宽的抗锯齿描边负责遮住圆角台阶。
            edge_width = max(float(self._border_width), 2.0)
            inset = edge_width / 2.0
            draw_rect = QRectF(rect).adjusted(inset, inset, -inset, -inset)
            path = QPainterPath()
            path.addRoundedRect(draw_rect, radius, radius)
            cover = QColor(self._border)
            if cover.alpha() > 190:
                cover.setAlpha(190)
            cover_pen = QPen(cover)
            cover_pen.setWidthF(edge_width)
            cover_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(cover_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            border_pen = QPen(self._border)
            border_pen.setWidthF(float(self._border_width))
            border_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(border_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        finally:
            painter.end()

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except ImportError:
    HAS_DND = False

CONFIG_FILENAME = "OnionProtocol_config.json"
TOOL_PATHS_CONFIG_KEY = "tool_paths"
DEFAULT_WINDOW_SIZE = (1340, 840)
MINIMUM_WINDOW_SIZE = DEFAULT_WINDOW_SIZE
MOD_UPGRADE_PAGE_INDEX = 7
PLUGIN_MANAGER_PAGE_INDEX = 13
MOD_COMPLETION_PAGE_INDEX = 14
SCENE_PAGE_INDEX = 8
CHECKIN_PAGE_INDEX = 9
LOG_PAGE_INDEX = 10
SETTINGS_PAGE_INDEX = 11
ABOUT_PAGE_INDEX = 12
PAGE_BACKGROUND_KEYS = {
    0: "unpack_pack",
    1: "unpack_pack",
    CARD_BROWSER_PAGE_INDEX: "card_browser",
    3: "koi_editor",
    4: "koi_share",
    6: "koi_zipmod",
    MOD_COMPLETION_PAGE_INDEX: "mod_completion",
    MOD_UPGRADE_PAGE_INDEX: "mod_upgrade",
    PLUGIN_MANAGER_PAGE_INDEX: "plugin_manager",
    SCENE_PAGE_INDEX: "koi_scene",
    CHECKIN_PAGE_INDEX: "checkin",
    LOG_PAGE_INDEX: "log",
    SETTINGS_PAGE_INDEX: "settings",
    ABOUT_PAGE_INDEX: "about",
}


def _hex_color_luma(value: str) -> float:
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return 0.0
    try:
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
    except ValueError:
        return 0.0
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class AutoUnpackerApp(QMainWindow):
    def __init__(self, startup_progress=None):
        super().__init__()
        self._startup_progress_callback = startup_progress if callable(startup_progress) else None
        self._startup_progress_value = 0
        self._report_startup_progress(28, "startup.loading.configuration")
        self.setWindowTitle(f"{app_display_name()} V{APP_VERSION_DISPLAY}")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.resize(*DEFAULT_WINDOW_SIZE)
        self.setMinimumSize(*MINIMUM_WINDOW_SIZE)
        self._design_window_size = DEFAULT_WINDOW_SIZE
        self._ui_scale = 1.0
        self._last_applied_ui_scale = None
        self._applying_ui_scale = False
        self._scale_update_pending = False
        self._normal_window_margin = 0
        self._maximized_window_margin = 0
        self._resize_border_width = 7
        
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self.update_btn_anim)
        self.anim_frame = 0
        self.active_btn = None
        self.anim_base_text = ""
        self.task_progress_states = {}

        if os.name == 'nt':
            try: ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("my_auto_unpacker_re_v819")
            except: pass

        from app.paths import resource_root

        resource_dir = resource_root()

        self.icon_path = app_icon_path(resource_dir / 'icon.ico')
        self.icons_dir = ":/icons" if icon_dir_available() else str(resource_dir / 'icons')
        self.setWindowIcon(QIcon(self.icon_path))

        self.app_dir = get_app_dir()
        self.default_unpack_dir = self.app_dir / "Unpacked_Output"
        self.default_pack_dir = self.app_dir / "Packed_Output"
        self.legacy_unpack_dir = Path(os.getcwd()) / "wenjian"
        self.legacy_pack_dir = Path(os.getcwd()) / "packed_output"
        # 不在启动时无条件创建默认输出目录。
        # 只有当用户当前配置实际使用这些目录，或首次运行尚无配置时，
        # 才由 ensure_output_dirs() 创建当前选中的输出目录。
        
        self.config_file = str(self.app_dir / CONFIG_FILENAME)
        self._config_save_suspended = True
        self._config_save_requested_while_suspended = False
        self.language = self.load_startup_language()
        self.language = configure_i18n(self.language, resource_dir)
        app = QApplication.instance()
        if app is not None:
            install_qt_translator(app)
        self._report_startup_progress(32, "startup.loading.appearance")
        ensure_user_theme_dir()
        self.theme_ref = self.load_startup_theme_ref()
        self.current_theme = load_theme(self.theme_ref, self.app_dir)
        self.current_theme = self._register_theme_fonts(self.current_theme)
        self.theme_ref = self.current_theme.ref or DEFAULT_THEME_ID
        self.koi_paths = self.load_startup_koi_paths()
        self.tool_paths = self.load_startup_tool_paths()
        self.checkin_config = self.load_startup_checkin_config()
        self.update_check_config = normalize_update_check_config({})
        self.update_check_result = None
        self._update_check_worker = None
        self._report_startup_progress(36, "startup.loading.tools")
        self.refresh_compression_tool_paths()

        self._report_startup_progress(40, "startup.loading.interface")
        self.setup_menubar()
        self.setup_ui()
        self._report_startup_progress(84, "startup.loading.appearance")
        self.apply_dark_theme()
        self.install_explicit_scrollbar_fade()
        
        self.set_dark_titlebar()
        self._report_startup_progress(92, "startup.loading.configuration")
        self.load_config()
        self._config_save_suspended = False
        if self._config_save_requested_while_suspended or not Path(self.config_file).exists():
            self.save_config()
        QTimer.singleShot(0, lambda: auto_load_zipmod_index_on_startup(self, force=True))
        QTimer.singleShot(0, lambda: start_configured_plugin_scans_on_startup(self))
        self.apply_value_text_colors()
        self._report_startup_progress(97, "startup.loading.finalizing")
        self.ensure_output_dirs()
        self.check_environment_startup()
        QTimer.singleShot(2000, lambda: self.start_update_check(silent=True))

    def _report_startup_progress(self, value, key, **params):
        callback = getattr(self, "_startup_progress_callback", None)
        if callback is None:
            return
        try:
            requested = int(value)
        except (TypeError, ValueError):
            requested = getattr(self, "_startup_progress_value", 0)
        progress = max(getattr(self, "_startup_progress_value", 0), min(100, max(0, requested)))
        self._startup_progress_value = progress
        try:
            message = tr(key, **params)
        except Exception:
            message = str(key or "")
        try:
            callback(progress, message)
        except Exception:
            # Startup feedback must never prevent the application from opening.
            self._startup_progress_callback = None

    def _report_startup_component(self, value, component_key):
        self._report_startup_progress(
            value,
            "startup.loading.component",
            component=tr(component_key),
        )

    # === 标签栏样式：静态样式，避免动态 padding 触发布局反馈循环 ===
    def apply_tab_style(self):
        if not hasattr(self, 'tabs'):
            return

        scale = getattr(self, "_ui_scale", 1.0)
        theme = getattr(self, "current_theme", None)
        def sp(value):
            return max(1, int(round(value * scale)))
        def fs(value):
            return max(8, int(round(value * self._font_scale_factor())))
        tab_radius = theme_shape(theme, "radius_lg")
        tab_top_radius = theme_shape(theme, "radius_md")
        tab_font_size = theme_font(theme, "size_tab")

        tab_style = f"""
            QTabWidget::pane {{
                border: 1px solid {theme_color(theme, "tab_border")};
                border-radius: {sp(tab_radius)}px;
                background: {theme_color(theme, "tab_pane_bg")};
                top: -1px;
            }}
            QTabWidget#KoiEditorTabs::pane,
            QTabWidget#KoiShareTabs::pane,
            QTabWidget#KoiManageTabs::pane {{
                border: none;
                border-radius: 0px;
                background: transparent;
                top: {sp(4)}px;
            }}
            QTabWidget#KoiEditorTabs,
            QTabWidget#KoiShareTabs,
            QTabWidget#KoiManageTabs,
            QTabWidget#KoiEditorTabs > QWidget,
            QTabWidget#KoiShareTabs > QWidget,
            QTabWidget#KoiManageTabs > QWidget,
            QTabWidget#KoiEditorTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiShareTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiManageTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiEditorTabs QStackedWidget,
            QTabWidget#KoiShareTabs QStackedWidget,
            QTabWidget#KoiManageTabs QStackedWidget {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs QTabBar,
            QTabWidget#KoiShareTabs QTabBar,
            QTabWidget#KoiManageTabs QTabBar {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab,
            QTabWidget#KoiShareTabs QTabBar::tab,
            QTabWidget#KoiManageTabs QTabBar::tab {{
                background: transparent;
                background-color: transparent;
                border: none;
                border-bottom: {sp(2)}px solid transparent;
                border-radius: 0px;
                color: {theme_color(theme, "text_muted")};
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:hover,
            QTabWidget#KoiShareTabs QTabBar::tab:hover {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "panel_border_hover")};
                color: {theme_color(theme, "text_value")};
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:selected,
            QTabWidget#KoiShareTabs QTabBar::tab:selected {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "accent")};
                color: {theme_color(theme, "accent")};
            }}
            QTabBar {{
                background: transparent;
            }}
            QTabBar::tab {{
                background: {theme_color(theme, "tab_bg")};
                color: {theme_color(theme, "text_dim")};
                padding-left: {sp(24)}px;
                padding-right: {sp(24)}px;
                height: {sp(36)}px;
                font-size: {fs(tab_font_size)}px;
                border: 1px solid {theme_color(theme, "tab_border")};
                border-bottom: none;
                border-top-left-radius: {sp(tab_top_radius)}px;
                border-top-right-radius: {sp(tab_top_radius)}px;
                margin-right: {sp(4)}px;
            }}
            QTabBar::tab:hover {{
                background: {theme_color(theme, "tab_hover_bg")};
                color: {theme_color(theme, "text_soft")};
            }}
            QTabBar::tab:selected {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme_color(theme, "accent_alt")}, stop:1 {theme_color(theme, "accent_alt_2")});
                color: {theme_color(theme, "dark_text")};
                font-weight: bold;
                border-color: {theme_color(theme, "accent_alt")};
            }}
            QTabBar::scroller {{
                width: 0px;
                height: 0px;
            }}
            QTabBar QToolButton {{
                width: 0px;
                height: 0px;
                border: none;
                margin: 0px;
                padding: 0px;
                background: transparent;
            }}
            QTabWidget#KoiEditorTabs::pane,
            QTabWidget#KoiShareTabs::pane,
            QTabWidget#KoiManageTabs::pane {{
                border: none;
                border-radius: 0px;
                background: transparent;
                background-color: transparent;
                top: {sp(4)}px;
            }}
            QTabWidget#KoiEditorTabs,
            QTabWidget#KoiShareTabs,
            QTabWidget#KoiManageTabs,
            QTabWidget#KoiEditorTabs > QWidget,
            QTabWidget#KoiShareTabs > QWidget,
            QTabWidget#KoiManageTabs > QWidget,
            QTabWidget#KoiEditorTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiShareTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiManageTabs QWidget#qt_tabwidget_stackedwidget,
            QTabWidget#KoiEditorTabs QStackedWidget,
            QTabWidget#KoiShareTabs QStackedWidget,
            QTabWidget#KoiManageTabs QStackedWidget {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs QTabBar,
            QTabWidget#KoiShareTabs QTabBar,
            QTabWidget#KoiManageTabs QTabBar {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab,
            QTabWidget#KoiShareTabs QTabBar::tab,
            QTabWidget#KoiManageTabs QTabBar::tab {{
                background: transparent;
                background-color: transparent;
                border: none;
                border-bottom: {sp(2)}px solid transparent;
                border-radius: 0px;
                color: {theme_color(theme, "text_muted")};
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:hover,
            QTabWidget#KoiShareTabs QTabBar::tab:hover {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "panel_border_hover")};
                color: {theme_color(theme, "text_value")};
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:selected,
            QTabWidget#KoiShareTabs QTabBar::tab:selected {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "accent")};
                color: {theme_color(theme, "accent")};
            }}
        """
        self.tabs.setStyleSheet(tab_style)

    def update_tab_width(self):
        # 旧版会在 resize/show 时按窗口宽度反复重写 padding。
        # 在隐藏滚动箭头后，这会让 QTabBar 的 sizeHint 变大，触发窗口无限变宽。
        # 现在保留钩子但不做动态尺寸修改，等宽交给 QTabBar.setExpanding(True)。
        return
    # ===============================================================

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_tab_width()
        self.update_window_mask()

    def showEvent(self, event):
        super().showEvent(event)
        self.update_tab_width()
        self.request_responsive_ui_scale_update()

    def _set_polished_property(self, widget, name, value):
        if widget is None:
            return
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


    def _scale_for_size(self, width, height):
        design_width, design_height = getattr(self, "_design_window_size", DEFAULT_WINDOW_SIZE)
        width = max(int(width or 0), design_width)
        height = max(int(height or 0), design_height)
        width_ratio = width / max(design_width, 1)
        height_ratio = height / max(design_height, 1)

        # Height is usually the limiting axis for dense tool pages.  Using the
        # smaller ratio keeps enlarged text from pushing controls off-screen.
        fit_ratio = min(width_ratio, height_ratio)
        if fit_ratio <= 1.08:
            return 1.0
        if fit_ratio <= 1.42:
            return 1.22
        return 1.38

    def _target_maximized_size(self):
        screen = self.screen()
        if screen is None:
            handle = self.windowHandle()
            screen = handle.screen() if handle is not None else None
        geometry = screen.availableGeometry() if screen is not None else self.frameGeometry()
        return geometry.width(), geometry.height()

    def _calculate_ui_scale(self):
        """Return a bucketed app-level scale for larger windows.

        Qt/Windows DPI scaling handles monitor density first.  This extra layer
        makes maximized or fullscreen layouts less tiny on large logical
        desktops.  Windowed mode always stays at the designed density, even
        after the user manually resizes the window, so restore/maximize cycles
        cannot leave dense forms stuck in a large-screen scale bucket.
        """
        if self.isMaximized() or self.isFullScreen():
            return self._scale_for_size(*self._target_maximized_size())
        return 1.0

    def _font_scale_factor(self):
        try:
            scale = float(getattr(self, "_ui_scale", 1.0))
        except Exception:
            scale = 1.0
        # Keep tab text at the same nominal scale as the global stylesheet.
        # The global stylesheet no longer applies the old 0.85 compact factor,
        # but it also must not enlarge fixed-height controls at 100% scaling.
        return max(1.0, min(1.42, scale))

    def request_responsive_ui_scale_update(self):
        if getattr(self, "_applying_ui_scale", False) or getattr(self, "_scale_update_pending", False):
            return
        self._scale_update_pending = True
        QTimer.singleShot(0, self._run_responsive_ui_scale_update)

    def _run_responsive_ui_scale_update(self):
        self._scale_update_pending = False
        self.apply_responsive_ui_scale()

    def prepare_window_state_scale(self, maximized):
        target_scale = self._scale_for_size(*self._target_maximized_size()) if maximized else 1.0
        self.apply_responsive_ui_scale(target_scale)

    def scaled_px(self, value):
        try:
            value = float(value)
        except Exception:
            value = 0
        return max(1, int(round(value * getattr(self, "_ui_scale", 1.0))))

    def capture_scalable_dimensions(self):
        if getattr(self, "_scalable_dimensions_captured", False):
            return
        max_default = 16777215
        skip_names = {"LeftMenu", "TitleBrandBox"}
        for widget in self.findChildren(QWidget):
            if widget.objectName() in skip_names or widget.property("_no_auto_scale"):
                continue
            # Store explicit size constraints only.  Default Qt maxima are ignored.
            if widget.minimumHeight() > 0:
                widget.setProperty("_base_min_h", widget.minimumHeight())
            if 0 < widget.maximumHeight() < max_default:
                widget.setProperty("_base_max_h", widget.maximumHeight())
            if widget.minimumWidth() > 0:
                widget.setProperty("_base_min_w", widget.minimumWidth())
            if 0 < widget.maximumWidth() < max_default:
                widget.setProperty("_base_max_w", widget.maximumWidth())
        # Capture every nested layout so page spacing/margins scale with the window too.
        self._scalable_layouts = []
        seen_layouts = set()

        def capture_layout(layout):
            if layout is None or layout.property("_no_auto_scale"):
                return
            key = id(layout)
            if key in seen_layouts:
                return
            seen_layouts.add(key)
            margins = layout.contentsMargins()
            layout.setProperty("_base_margins", (margins.left(), margins.top(), margins.right(), margins.bottom()))
            layout.setProperty("_base_spacing", layout.spacing())
            self._scalable_layouts.append(layout)
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item is None:
                    continue
                capture_layout(item.layout())
                widget = item.widget()
                if widget is not None:
                    if widget.property("_no_auto_scale"):
                        continue
                    capture_layout(widget.layout())

        capture_layout(getattr(self, "root_layout", None))
        self._scalable_dimensions_captured = True

    def _scale_layout(self, layout, margins=None, spacing=None):
        if layout is None:
            return
        if margins is not None:
            layout.setContentsMargins(*(self.scaled_px(v) if v else 0 for v in margins))
        if spacing is not None:
            layout.setSpacing(self.scaled_px(spacing) if spacing else 0)

    def apply_scaled_layout_geometry(self):
        scale = getattr(self, "_ui_scale", 1.0)
        self._normal_window_margin = 0
        self._resize_border_width = self.scaled_px(7)

        self.sidebar_expanded_width = self.scaled_px(180)
        self.sidebar_collapsed_width = self.scaled_px(62)
        if hasattr(self, "sidebar") and not getattr(self, "sidebar_animation", None).state() == QPropertyAnimation.State.Running:
            self.sidebar.setFixedWidth(self.sidebar_expanded_width if getattr(self, "sidebar_expanded", True) else self.sidebar_collapsed_width)

        self._scale_layout(getattr(self, "shell_layout", None), (0, 0, 0, 0), 0)
        self._scale_layout(getattr(self, "body_layout", None), (0, 0, 0, 0), 0)
        self.sync_window_shell_chrome()
        self._scale_layout(getattr(self, "sidebar_layout", None), (9, 14, 9, 14), 8)
        self._scale_layout(getattr(self, "right_layout", None), (18, 16, 18, 16), 12)
        self._scale_layout(getattr(self, "page_header_layout", None), (4, 0, 4, 0), 12)
        self._scale_layout(getattr(self, "page_text_layout", None), (0, 0, 0, 0), 2)
        self._scale_layout(getattr(self, "content_layout", None), (0, 0, 0, 0), 0)

        if hasattr(self, "page_header_accent"):
            self.page_header_accent.setFixedWidth(self.scaled_px(5))
            self.page_header_accent.setMinimumHeight(self.scaled_px(42))
        if hasattr(self, "top_bar") and hasattr(self.top_bar, "apply_scale"):
            self.top_bar.apply_scale(scale)

        buttons = [
            getattr(self, "btn_nav_hide", None), getattr(self, "btn_nav_unpack", None), getattr(self, "btn_nav_pack", None),
            getattr(self, "btn_nav_koi_manage", None), getattr(self, "btn_nav_koi_editor", None), getattr(self, "btn_nav_koi_share", None),
            getattr(self, "btn_nav_koi_zipmod", None), getattr(self, "btn_nav_mod_completion", None), getattr(self, "btn_nav_mod_upgrade", None), getattr(self, "btn_nav_plugin_manager", None), getattr(self, "btn_nav_koi_scene", None),
            getattr(self, "btn_nav_checkin", None), getattr(self, "btn_nav_log", None), getattr(self, "btn_nav_settings", None), getattr(self, "btn_nav_about", None),
        ]
        for button in buttons:
            if button is None:
                continue
            button.setFixedHeight(self.scaled_px(44))
            button.setIconSize(QSize(self.scaled_px(22), self.scaled_px(22)))

        # Scale explicit widget constraints captured after page construction.
        self.capture_scalable_dimensions()
        max_default = 16777215
        skip_names = {"LeftMenu", "TitleBrandBox"}
        for widget in self.findChildren(QWidget):
            if widget.objectName() in skip_names or widget.property("_no_auto_scale"):
                continue
            base = widget.property("_base_min_h")
            if base is not None:
                widget.setMinimumHeight(self.scaled_px(base))
            base = widget.property("_base_max_h")
            if base is not None:
                widget.setMaximumHeight(self.scaled_px(base))
            base = widget.property("_base_min_w")
            if base is not None:
                widget.setMinimumWidth(self.scaled_px(base))
            base = widget.property("_base_max_w")
            if base is not None and int(base) < max_default:
                widget.setMaximumWidth(self.scaled_px(base))

        for layout in getattr(self, "_scalable_layouts", []):
            if layout.property("_no_auto_scale"):
                continue
            margins = layout.property("_base_margins")
            spacing = layout.property("_base_spacing")
            if margins is not None:
                layout.setContentsMargins(*(self.scaled_px(v) if v else 0 for v in margins))
            if spacing is not None and int(spacing) >= 0:
                layout.setSpacing(self.scaled_px(spacing) if int(spacing) else 0)

        self._apply_current_page_edge_mode()
        self.update_window_chrome()

    def _apply_current_page_edge_mode(self):
        if not hasattr(self, "content_stack") or not hasattr(self, "right_layout"):
            return
        current_index = self.content_stack.currentIndex()
        edge_to_edge = current_index == CARD_BROWSER_PAGE_INDEX
        if edge_to_edge:
            self.right_layout.setContentsMargins(0, 0, 0, 0)
            self.right_layout.setSpacing(0)
            if hasattr(self, "content_layout"):
                self.content_layout.setContentsMargins(0, 0, 0, 0)
                self.content_layout.setSpacing(0)
        elif current_index in {0, 3, 4, 6, MOD_COMPLETION_PAGE_INDEX, MOD_UPGRADE_PAGE_INDEX, PLUGIN_MANAGER_PAGE_INDEX, SCENE_PAGE_INDEX, CHECKIN_PAGE_INDEX, LOG_PAGE_INDEX, SETTINGS_PAGE_INDEX, ABOUT_PAGE_INDEX}:
            self._scale_layout(getattr(self, "right_layout", None), (18, 4, 18, 16), 6)
            self._scale_layout(getattr(self, "content_layout", None), (0, 0, 0, 0), 0)
        else:
            self._scale_layout(getattr(self, "right_layout", None), (18, 16, 18, 16), 12)
            self._scale_layout(getattr(self, "content_layout", None), (0, 0, 0, 0), 0)

    def refresh_scaled_card_previews(self):
        # Rescale stored card preview pixmaps after proportional UI scaling changes.
        for label in self.findChildren(QLabel, "KoiEditorPreviewLabel"):
            path = label.property("_preview_path") or ""
            if not path or not Path(str(path)).is_file():
                continue
            pixmap = QPixmap(str(path))
            if pixmap.isNull():
                continue
            target = label.size()
            if target.width() <= 8 or target.height() <= 8:
                target = label.minimumSize()
            label.setPixmap(pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def refresh_queue_placeholder_layouts(self):
        for queue in self.findChildren(DropListWidget):
            try:
                queue.refresh_placeholder_geometry()
            except RuntimeError:
                continue

    def finalize_responsive_layout(self):
        """Finish Qt's polish/layout pass after scale or window-state changes."""
        for layout_name in ("root_layout", "shell_layout", "body_layout", "right_layout", "content_layout"):
            layout = getattr(self, layout_name, None)
            if layout is not None:
                layout.activate()
        self.refresh_queue_placeholder_layouts()
        self.sync_window_shell_chrome()
        self.sync_wallpaper_layer_geometry()
        for widget_name in ("window_shell", "app_body", "right_panel", "sidebar"):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.updateGeometry()
                widget.update()
        self.update()

    def request_post_scale_repaint(self):
        QTimer.singleShot(0, self.finalize_responsive_layout)
        QTimer.singleShot(80, self.finalize_responsive_layout)

    def apply_responsive_ui_scale(self, target_scale=None):
        new_scale = self._calculate_ui_scale() if target_scale is None else float(target_scale)
        last = getattr(self, "_last_applied_ui_scale", None)
        if last is not None and abs(new_scale - last) < 0.02:
            self.request_post_scale_repaint()
            return
        self._applying_ui_scale = True
        try:
            self._ui_scale = new_scale
            self._last_applied_ui_scale = new_scale
            self.apply_dark_theme()
            self.apply_scaled_layout_geometry()
            self.apply_tab_style()
            self.refresh_scaled_card_previews()
            self.apply_value_text_colors()
            self.finalize_responsive_layout()
            self.request_post_scale_repaint()
        finally:
            self._applying_ui_scale = False

    def update_window_chrome(self):
        """同步普通/最大化状态下的外边距和圆角。

        自绘无边框窗口在普通状态保留一点透明边距用于圆角；最大化时去掉这圈边距，
        避免屏幕四周露出空隙。
        """
        is_maximized = self.isMaximized()
        margin = self._maximized_window_margin if is_maximized else self._normal_window_margin
        if hasattr(self, "root_layout"):
            self.root_layout.setContentsMargins(margin, margin, margin, margin)
        self.sync_window_shell_chrome()
        for widget_name in ("window_shell", "top_bar", "app_body", "sidebar", "right_panel"):
            self._set_polished_property(getattr(self, widget_name, None), "isMaximized", is_maximized)
        if hasattr(self, "top_bar"):
            for child_name in ("brand_box", "title_area"):
                self._set_polished_property(getattr(self.top_bar, child_name, None), "isMaximized", is_maximized)
        self.sync_wallpaper_layer_geometry()
        if hasattr(self, "_sync_card_browser_title_toolbar"):
            self._sync_card_browser_title_toolbar()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange:
            self.update_window_chrome()
            self.request_responsive_ui_scale_update()
            self.request_post_scale_repaint()

    def nativeEvent(self, event_type, message):
        # FramelessWindowHint 会拿走系统边框，所以在 Windows 上补回边缘缩放命中测试。
        if os.name == 'nt':
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084 and not self.isMaximized():  # WM_NCHITTEST
                    pos = QCursor.pos()
                    rect = self.frameGeometry()
                    border = getattr(self, "_resize_border_width", 7)

                    on_left = rect.left() <= pos.x() < rect.left() + border
                    on_right = rect.right() - border < pos.x() <= rect.right()
                    on_top = rect.top() <= pos.y() < rect.top() + border
                    on_bottom = rect.bottom() - border < pos.y() <= rect.bottom()

                    if on_top and on_left:
                        return True, 13  # HTTOPLEFT
                    if on_top and on_right:
                        return True, 14  # HTTOPRIGHT
                    if on_bottom and on_left:
                        return True, 16  # HTBOTTOMLEFT
                    if on_bottom and on_right:
                        return True, 17  # HTBOTTOMRIGHT
                    if on_left:
                        return True, 10  # HTLEFT
                    if on_right:
                        return True, 11  # HTRIGHT
                    if on_top:
                        return True, 12  # HTTOP
                    if on_bottom:
                        return True, 15  # HTBOTTOM
            except Exception:
                pass
        return super().nativeEvent(event_type, message)

    def set_dark_titlebar(self):
        theme = getattr(self, "current_theme", None)
        titlebar_bg = theme_color(theme, "titlebar_bg")
        dark_mode = 1 if _hex_color_luma(titlebar_bg) < 140 else 0
        if os.name == 'nt':
            try:
                hwnd = int(self.winId())
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(dark_mode)), 4)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(ctypes.c_int(dark_mode)), 4)
            except: pass

    def _valid_configured_exe(self, path_text, exe_names):
        path_text = str(path_text or "").strip().strip('"')
        if not path_text:
            return ""
        path = Path(path_text).expanduser()
        if _safe_path_is_dir(path):
            for exe in exe_names:
                candidate = path / exe
                if _safe_path_is_file(candidate):
                    return str(candidate)
            return ""
        if _safe_path_is_file(path) and path.name.lower() in {name.lower() for name in exe_names}:
            return str(path)
        return ""

    def find_portable_exe_near_app(self, exe_names):
        """查找随应用放置的便携版压缩工具。"""
        from app.paths import SOURCE_ROOT, resource_root

        app_dir = Path(getattr(self, "app_dir", get_app_dir()))
        folder_names = []
        if any(name.lower() == "winrar.exe" for name in exe_names):
            folder_names.extend(["WinRAR", "winrar"])
        if any(name.lower() == "7z.exe" for name in exe_names):
            folder_names.extend(["7-Zip", "7zip", "7z"])

        candidate_dirs = [app_dir, app_dir / "tools", app_dir / "bin"]
        for parent in (app_dir, app_dir / "tools", app_dir / "bin"):
            for folder_name in folder_names:
                candidate_dirs.append(parent / folder_name)
        if app_dir.resolve() == SOURCE_ROOT:
            candidate_dirs.extend(resource_root() / "third_party" / folder for folder in folder_names)

        seen = set()
        for directory in candidate_dirs:
            try:
                key = str(directory.resolve(strict=False)).lower()
            except Exception:
                key = str(directory).lower()
            if key in seen:
                continue
            seen.add(key)
            for exe in exe_names:
                candidate = directory / exe
                if _safe_path_is_file(candidate):
                    return str(candidate)
        return ""

    def find_exe(self, exe_names, common_paths, configured_path=""):
        # 1) 配置文件中的手动路径优先。
        configured = self._valid_configured_exe(configured_path, exe_names)
        if configured:
            return configured

        # 2) 优先使用安装目录旁的内置/便携工具，避免系统 PATH 中的残留版本抢先。
        portable = self.find_portable_exe_near_app(exe_names)
        if portable:
            return portable

        # 3) 再查系统 PATH。
        for exe in exe_names:
            found = shutil.which(exe)
            if found:
                return found

        # 4) 再按传入的常规路径查找。这里保留 C 盘优先顺序。
        for p in common_paths:
            for exe in exe_names:
                full_path = os.path.join(p, exe)
                if os.path.exists(full_path):
                    return full_path

        # 5) C 盘常规路径找不到后，再对 D/E/F 做轻量扫描。
        return self.find_exe_on_extra_drives(exe_names, common_paths)

    def find_auto_exe(self, exe_names, common_paths):
        return self.find_exe(exe_names, common_paths, configured_path="")

    def choose_healthy_tool_path(
        self,
        name,
        exe_names,
        common_paths,
        configured_path,
        min_recommended,
        latest_reference,
        command_probe=False,
    ):
        configured = self._valid_configured_exe(configured_path, exe_names)
        auto_path = self.find_auto_exe(exe_names, common_paths)
        chosen = configured or auto_path
        info = detect_tool_version(
            name,
            chosen,
            min_recommended,
            latest_reference,
            command_probe=command_probe,
        )
        if configured and info.status == "warn" and auto_path and not is_same_path(configured, auto_path):
            auto_info = detect_tool_version(
                name,
                auto_path,
                min_recommended,
                latest_reference,
                command_probe=command_probe,
            )
            if auto_info.status == "ok":
                self.tool_path_switch_warnings.append(
                    tr("shell.tool.manual_path_fallback", name=name, path=auto_path)
                )
                return auto_path, auto_info
        return chosen, info

    def find_exe_on_extra_drives(self, exe_names, common_paths):
        """在 D/E/F 盘查找 WinRAR/7-Zip。

        只扫描常见安装目录和少量软件目录的一层子目录，避免启动时全盘递归导致卡顿。
        """
        candidate_dirs = []

        # 从 C 盘常规路径中提取相对目录，例如：
        # C:\Program Files\WinRAR -> Program Files\WinRAR
        relative_dirs = []
        for p in common_paths:
            _, tail = os.path.splitdrive(str(p))
            tail = tail.lstrip("\\/")
            if tail and tail not in relative_dirs:
                relative_dirs.append(tail)

        for drive in EXTRA_TOOL_SCAN_DRIVES:
            root = Path(f"{drive}:\\")
            if not _safe_path_exists(root):
                continue

            # 常见标准安装路径：D:\Program Files\WinRAR / E:\Program Files\7-Zip 等。
            for rel in relative_dirs:
                candidate_dirs.append(root / rel)

            # 额外兼容：D:\WinRAR、D:\7-Zip 这种直接装在盘根目录的情况。
            for folder_name in ("WinRAR", "7-Zip", "7zip"):
                candidate_dirs.append(root / folder_name)

            # 轻量扫描常见软件目录的一层子文件夹。
            for parent_name in EXTRA_TOOL_SCAN_PARENT_DIRS:
                parent = root / parent_name
                if not _safe_path_is_dir(parent):
                    continue
                try:
                    for child in parent.iterdir():
                        if not _safe_path_is_dir(child):
                            continue
                        child_name = child.name.lower()
                        if any(key in child_name for key in ("winrar", "7-zip", "7zip")):
                            candidate_dirs.append(child)
                except Exception:
                    continue

        seen = set()
        for directory in candidate_dirs:
            try:
                directory = Path(directory)
                key = str(directory.resolve(strict=False)).lower()
            except Exception:
                key = str(directory).lower()
            if key in seen:
                continue
            seen.add(key)

            for exe in exe_names:
                full_path = directory / exe
                if _safe_path_exists(full_path):
                    return str(full_path)
        return ""

    def refresh_compression_tool_paths(self):
        self.tool_path_switch_warnings = []
        winrar_common_paths = [r"C:\Program Files\WinRAR", r"C:\Program Files (x86)\WinRAR", r"D:\Program Files\WinRAR"]
        sevenzip_common_paths = [r"C:\Program Files\7-Zip", r"C:\Program Files (x86)\7-Zip", r"D:\Program Files\7-Zip"]
        self.winrar_path, self.winrar_version_info = self.choose_healthy_tool_path(
            "WinRAR",
            ["WinRAR.exe"],
            winrar_common_paths,
            (getattr(self, "tool_paths", {}) or {}).get("winrar", ""),
            WINRAR_MIN_RECOMMENDED_VERSION,
            WINRAR_LATEST_REFERENCE_VERSION,
            command_probe=False,
        )
        self.sz_path, self.sz_version_info = self.choose_healthy_tool_path(
            "7-Zip",
            ["7z.exe"],
            sevenzip_common_paths,
            (getattr(self, "tool_paths", {}) or {}).get("sevenzip", ""),
            SEVENZIP_MIN_RECOMMENDED_VERSION,
            SEVENZIP_LATEST_REFERENCE_VERSION,
            command_probe=True,
        )
        self.tool_environment_warnings = build_environment_warnings(self.winrar_version_info, self.sz_version_info)
        self.tool_environment_warnings.extend(self.tool_path_switch_warnings)

    def setup_menubar(self):
        """保留帮助菜单逻辑，但在 PyDracula 风格布局中隐藏原生菜单栏。"""
        menubar = self.menuBar()
        help_menu = menubar.addMenu(tr("menu.help"))
        
        action_mguawu = QAction(tr("menu.help.community"), self)
        action_mguawu.triggered.connect(lambda: QDesktopServices.openUrl(QUrl("https://mguawu.org")))
        help_menu.addAction(action_mguawu)
        
        action_tool = QAction(tr("menu.help.application"), self)
        action_tool.triggered.connect(self.show_about_dialog)
        help_menu.addAction(action_tool)
        menubar.hide()

    def show_about_dialog(self):
        """关于内容已移动到软件设置页；保留这个入口用于菜单或旧信号跳转。"""
        self.switch_page(ABOUT_PAGE_INDEX)

    def sidebar_icon_path(self, file_name):
        return icon_file_path(file_name, self.icons_dir)

    def tinted_svg_icon(self, file_name, color="#cfd3e6", size=22):
        svg_path = self.sidebar_icon_path(file_name)
        if not icon_exists(svg_path):
            return QIcon()

        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if QSvgRenderer is not None:
                renderer = QSvgRenderer(svg_path)
                renderer.render(painter)
            else:
                raw = QPixmap(svg_path).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap((size - raw.width()) // 2, (size - raw.height()) // 2, raw)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), QColor(color))
        finally:
            painter.end()

        return QIcon(pixmap)

    def refresh_sidebar_icons(self):
        theme = getattr(self, "current_theme", None)
        normal_color = theme_color(theme, "text_nav")
        hover_color = theme_color(theme, "nav_icon_hover")
        active_color = theme_color(theme, "nav_icon_checked")
        hover_glow = theme_effect_color(theme, "nav_hover_glow", "nav_glow_hover")
        active_glow = theme_effect_color(theme, "nav_checked_glow", "nav_glow_checked")
        hover_glow_radius = theme_effect_radius(theme, "nav_hover_glow", 16)
        active_glow_radius = theme_effect_radius(theme, "nav_checked_glow", 16)

        def apply_button_glow(button: QPushButton, color_hex: str, radius: int) -> None:
            color = QColor(str(color_hex or "").strip())
            enabled = color.isValid() and color.name().lower() not in {"#000000"}
            if not enabled:
                if button.property("_theme_sidebar_glow"):
                    button.setGraphicsEffect(None)
                    button.setProperty("_theme_sidebar_glow", False)
                return
            effect = QGraphicsDropShadowEffect(button)
            effect.setBlurRadius(radius)
            effect.setOffset(0, 0)
            effect.setColor(color)
            button.setGraphicsEffect(effect)
            button.setProperty("_theme_sidebar_glow", True)

        for button in [
            getattr(self, "btn_nav_hide", None),
            getattr(self, "btn_nav_unpack", None),
            getattr(self, "btn_nav_pack", None),
            getattr(self, "btn_nav_koi_manage", None),
            getattr(self, "btn_nav_koi_editor", None),
            getattr(self, "btn_nav_koi_share", None),
            getattr(self, "btn_nav_koi_zipmod", None),
            getattr(self, "btn_nav_mod_completion", None),
            getattr(self, "btn_nav_mod_upgrade", None),
            getattr(self, "btn_nav_plugin_manager", None),
            getattr(self, "btn_nav_koi_scene", None),
            getattr(self, "btn_nav_checkin", None),
            getattr(self, "btn_nav_log", None),
            getattr(self, "btn_nav_settings", None),
            getattr(self, "btn_nav_about", None),
        ]:
            if not button:
                continue
            icon_file = button.property("iconFile")
            if not icon_file:
                continue
            checked = button.isCheckable() and button.isChecked()
            hovered = button.underMouse()
            if checked:
                icon_color = active_color
                glow_color = active_glow
                glow_radius = active_glow_radius
            elif hovered:
                icon_color = hover_color
                glow_color = hover_glow
                glow_radius = hover_glow_radius
            else:
                icon_color = normal_color
                glow_color = "#000000"
                glow_radius = 0
            button.setIcon(self.tinted_svg_icon(str(icon_file), icon_color, 22))
            button.setIconSize(QSize(22, 22))
            apply_button_glow(button, glow_color, glow_radius)

    def refresh_titlebar_icons(self):
        theme = getattr(self, "current_theme", None)
        title_bar = getattr(self, "top_bar", None)
        if title_bar is None:
            return

        for button in (
            getattr(title_bar, "btn_min", None),
            getattr(title_bar, "btn_max", None),
            getattr(title_bar, "btn_close", None),
        ):
            if button is None:
                continue
            icon_file = button.property("titleIconFile")
            if not icon_file:
                continue
            is_close = bool(button.property("titleCloseButton"))
            if is_close and button.isDown():
                icon_color = theme_color(theme, "titlebar_close_pressed_text")
            elif is_close and button.underMouse():
                icon_color = theme_color(theme, "titlebar_close_hover_text")
            elif button.isDown():
                icon_color = theme_color(theme, "titlebar_button_pressed_text")
            elif button.underMouse():
                icon_color = theme_color(theme, "titlebar_button_hover_text")
            else:
                icon_color = theme_color(theme, "titlebar_button")
            button.setIcon(self.tinted_svg_icon(str(icon_file), icon_color, max(16, button.iconSize().width() or 16)))

    def eventFilter(self, source, event):
        if source is getattr(self, "window_shell", None) and event.type() == QEvent.Type.Resize:
            self.sync_wallpaper_layer_geometry()
            self.sync_window_border_overlay_geometry()
        if isinstance(source, QPushButton):
            if source.objectName() in {"SideMenuButton", "SideMenuUtilityButton"} and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
                QTimer.singleShot(0, self.refresh_sidebar_icons)
            elif source.objectName() in {"TitleBarButton", "TitleBarCloseButton"} and event.type() in (
                QEvent.Type.Enter,
                QEvent.Type.Leave,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
            ):
                QTimer.singleShot(0, self.refresh_titlebar_icons)
        return super().eventFilter(source, event)

    def create_nav_button(self, title, icon_file=""):
        button = QPushButton(title)
        button.setObjectName("SideMenuButton")
        button.setCheckable(True)
        button.setFixedHeight(44)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(title)
        button.setProperty("fullText", title)
        button.setProperty("collapsedText", "")
        button.setProperty("iconFile", icon_file)
        button.installEventFilter(self)
        if icon_file:
            button.setIcon(self.tinted_svg_icon(icon_file, theme_color(getattr(self, "current_theme", None), "text_nav"), 22))
            button.setIconSize(QSize(22, 22))
        return button

    def create_sidebar_toggle_button(self):
        button = QPushButton(tr("nav.toggle"))
        button.setObjectName("SideMenuUtilityButton")
        button.setCheckable(False)
        button.setFixedHeight(44)
        button.setCursor(Qt.PointingHandCursor)
        button.setToolTip(tr("nav.toggle_tooltip"))
        button.setProperty("fullText", tr("nav.toggle"))
        button.setProperty("collapsedText", "")
        button.setProperty("iconFile", "rightLeft.svg")
        button.installEventFilter(self)
        button.setIcon(self.tinted_svg_icon("rightLeft.svg", theme_color(getattr(self, "current_theme", None), "text_nav"), 22))
        button.setIconSize(QSize(22, 22))
        return button

    def update_sidebar_button_texts(self, expanded=None):
        if expanded is None:
            expanded = getattr(self, "sidebar_expanded", True)

        buttons = [
            getattr(self, "btn_nav_hide", None),
            getattr(self, "btn_nav_unpack", None),
            getattr(self, "btn_nav_pack", None),
            getattr(self, "btn_nav_koi_manage", None),
            getattr(self, "btn_nav_koi_editor", None),
            getattr(self, "btn_nav_koi_share", None),
            getattr(self, "btn_nav_koi_zipmod", None),
            getattr(self, "btn_nav_mod_completion", None),
            getattr(self, "btn_nav_mod_upgrade", None),
            getattr(self, "btn_nav_plugin_manager", None),
            getattr(self, "btn_nav_koi_scene", None),
            getattr(self, "btn_nav_checkin", None),
            getattr(self, "btn_nav_log", None),
            getattr(self, "btn_nav_settings", None),
            getattr(self, "btn_nav_about", None),
        ]
        for button in buttons:
            if not button:
                continue
            text_value = button.property("fullText") if expanded else button.property("collapsedText")
            button.setText(str(text_value or ""))
            # 收起时也保持左对齐，避免动画结束时从“左对齐完整文字”切换到
            # “居中图标”导致图标最后几帧向右跳动。
            button.setStyleSheet("text-align: left;")
            button.update()

    def finish_sidebar_animation(self):
        target_width = self.sidebar_expanded_width if self.sidebar_expanded else self.sidebar_collapsed_width
        if hasattr(self, "sidebar"):
            self.sidebar.setFixedWidth(target_width)
        self.update_sidebar_button_texts(self.sidebar_expanded)
        queue = getattr(self, "koi_share_queue", None)
        if queue is not None and hasattr(queue, "refresh_deferred_layout"):
            try:
                queue.refresh_deferred_layout()
            except RuntimeError:
                pass

    def toggle_sidebar(self):
        if not hasattr(self, "sidebar"):
            return

        self.sidebar_expanded = not getattr(self, "sidebar_expanded", True)
        start_width = self.sidebar.width()
        end_width = self.sidebar_expanded_width if self.sidebar_expanded else self.sidebar_collapsed_width

        # 展开时先恢复完整文字；收起时保留文字参与宽度动画，让右侧内容“滑过去”遮住文字。
        self.update_sidebar_button_texts(True)
        if hasattr(self, "top_bar") and hasattr(self.top_bar, "set_title_expanded"):
            self.top_bar.set_title_expanded(self.sidebar_expanded, animated=True)

        if not hasattr(self, "sidebar_animation"):
            self.sidebar.setFixedWidth(end_width)
            self.update_sidebar_button_texts(self.sidebar_expanded)
            if hasattr(self, "top_bar") and hasattr(self.top_bar, "set_title_expanded"):
                self.top_bar.set_title_expanded(self.sidebar_expanded, animated=False)
            return

        self.sidebar_animation.stop()
        self.sidebar.setMinimumWidth(start_width)
        self.sidebar.setMaximumWidth(start_width)
        self.sidebar_animation.setStartValue(start_width)
        self.sidebar_animation.setEndValue(end_width)
        self.sidebar_animation.start()

    def switch_page(self, index):
        if index == 1:
            index = 0
        if hasattr(self, 'content_stack'):
            self.content_stack.setCurrentIndex(index)
        if hasattr(self, 'btn_nav_unpack'):
            self.btn_nav_unpack.setChecked(index == 0)
        if hasattr(self, 'btn_nav_pack'):
            self.btn_nav_pack.setChecked(index == 1)
        if hasattr(self, 'btn_nav_koi_manage'):
            self.btn_nav_koi_manage.setChecked(index == CARD_BROWSER_PAGE_INDEX)
        if hasattr(self, 'btn_nav_koi_editor'):
            self.btn_nav_koi_editor.setChecked(index == 3)
        if hasattr(self, 'btn_nav_koi_share'):
            self.btn_nav_koi_share.setChecked(index == 4)
        if hasattr(self, 'btn_nav_koi_zipmod'):
            self.btn_nav_koi_zipmod.setChecked(index == 6)
        if hasattr(self, 'btn_nav_mod_completion'):
            self.btn_nav_mod_completion.setChecked(index == MOD_COMPLETION_PAGE_INDEX)
        if hasattr(self, 'btn_nav_mod_upgrade'):
            self.btn_nav_mod_upgrade.setChecked(index == MOD_UPGRADE_PAGE_INDEX)
        if hasattr(self, 'btn_nav_plugin_manager'):
            self.btn_nav_plugin_manager.setChecked(index == PLUGIN_MANAGER_PAGE_INDEX)
        if hasattr(self, 'btn_nav_koi_scene'):
            self.btn_nav_koi_scene.setChecked(index == SCENE_PAGE_INDEX)
        if hasattr(self, 'btn_nav_checkin'):
            self.btn_nav_checkin.setChecked(index == CHECKIN_PAGE_INDEX)
        if hasattr(self, 'btn_nav_log'):
            self.btn_nav_log.setChecked(index == LOG_PAGE_INDEX)
        if hasattr(self, 'btn_nav_settings'):
            self.btn_nav_settings.setChecked(index == SETTINGS_PAGE_INDEX)
        if hasattr(self, 'btn_nav_about'):
            self.btn_nav_about.setChecked(index == ABOUT_PAGE_INDEX)

        if hasattr(self, 'page_title'):
            def page_text(page_key):
                return (
                    tr(f"page.{page_key}.title"),
                    tr(f"page.{page_key}.subtitle"),
                    tr(f"page.{page_key}.status"),
                )

            page_meta = {
                0: page_text("unpack_pack"),
                1: page_text("unpack_pack"),
                CARD_BROWSER_PAGE_INDEX: page_text("card_browser"),
                3: page_text("koi_editor"),
                4: page_text("koi_share"),
                6: page_text("koi_zipmod"),
                MOD_COMPLETION_PAGE_INDEX: page_text("mod_completion"),
                MOD_UPGRADE_PAGE_INDEX: page_text("mod_upgrade"),
                PLUGIN_MANAGER_PAGE_INDEX: page_text("plugin_manager"),
                SCENE_PAGE_INDEX: page_text("koi_scene"),
                CHECKIN_PAGE_INDEX: page_text("checkin"),
                LOG_PAGE_INDEX: page_text("log"),
                SETTINGS_PAGE_INDEX: page_text("settings"),
                ABOUT_PAGE_INDEX: page_text("about"),
            }
            title, subtitle, status = page_meta.get(index, page_meta[0])
            self.apply_rich_page_titles(index, title, subtitle)
            if hasattr(self, "top_bar") and hasattr(self.top_bar, "set_page_title"):
                enabled = index in {0, 3, 4, 6, MOD_COMPLETION_PAGE_INDEX, MOD_UPGRADE_PAGE_INDEX, PLUGIN_MANAGER_PAGE_INDEX, SCENE_PAGE_INDEX, CHECKIN_PAGE_INDEX, LOG_PAGE_INDEX, SETTINGS_PAGE_INDEX, ABOUT_PAGE_INDEX}
                title_segments = resolve_rich_text(getattr(self, "current_theme", None), f"page.{self.page_key_for_index(index)}.title", title)
                subtitle_segments = resolve_rich_text(getattr(self, "current_theme", None), f"page.{self.page_key_for_index(index)}.subtitle", subtitle)
                if hasattr(self.top_bar, "set_page_title_segments"):
                    self.top_bar.set_page_title_segments(title_segments, subtitle_segments, title, subtitle, enabled, getattr(self, "current_theme", None))
                else:
                    self.top_bar.set_page_title(title, subtitle, enabled=enabled)
            elif hasattr(self, "top_bar") and hasattr(self.top_bar, "title_label"):
                self.top_bar.title_label.setText(tr("window.fallback_title"))
            if hasattr(self, 'page_header_bar'):
                self.page_header_bar.setVisible(index not in {CARD_BROWSER_PAGE_INDEX, 0, 3, 4, 6, MOD_COMPLETION_PAGE_INDEX, MOD_UPGRADE_PAGE_INDEX, PLUGIN_MANAGER_PAGE_INDEX, SCENE_PAGE_INDEX, CHECKIN_PAGE_INDEX, LOG_PAGE_INDEX, SETTINGS_PAGE_INDEX, ABOUT_PAGE_INDEX})
            self._apply_current_page_edge_mode()
            if hasattr(self, 'side_status'):
                self.side_status.setText(status)

        self._sync_card_browser_title_toolbar()
        self.refresh_sidebar_icons()
        self.apply_page_background_theme(index)
        self.sync_window_border_overlay_geometry()

    def page_key_for_index(self, index) -> str:
        try:
            index = int(index)
        except Exception:
            index = 0
        return PAGE_BACKGROUND_KEYS.get(index, "unpack_pack")

    def current_page_background(self):
        background = getattr(self, "_current_page_background", None)
        if isinstance(background, dict):
            return background
        index = self.content_stack.currentIndex() if hasattr(self, "content_stack") else 0
        background = resolve_theme_background(getattr(self, "current_theme", None), self.page_key_for_index(index))
        self._current_page_background = background
        return background

    def apply_rich_page_titles(self, index, title: str, subtitle: str) -> None:
        theme = getattr(self, "current_theme", None)
        page_key = self.page_key_for_index(index)
        title_segments = resolve_rich_text(theme, f"page.{page_key}.title", title)
        subtitle_segments = resolve_rich_text(theme, f"page.{page_key}.subtitle", subtitle)
        for label, segments, fallback in (
            (getattr(self, "page_title", None), title_segments, title),
            (getattr(self, "page_subtitle", None), subtitle_segments, subtitle),
        ):
            if label is None:
                continue
            if hasattr(label, "set_theme"):
                label.set_theme(theme)
            if hasattr(label, "set_segments"):
                label.set_segments(segments, fallback)
            else:
                label.setText(fallback)

    def apply_page_background_theme(self, index=None):
        if index is None:
            index = self.content_stack.currentIndex() if hasattr(self, "content_stack") else 0
        background = resolve_theme_background(getattr(self, "current_theme", None), self.page_key_for_index(index))
        old_background = getattr(self, "_current_page_background", None)
        self._current_page_background = background
        old_signature = (old_background or {}).get("image") if isinstance(old_background, dict) else None
        new_signature = (background or {}).get("image") if isinstance(background, dict) else None
        if old_signature != new_signature or bool(old_background) != bool(background):
            self.setStyleSheet(get_stylesheet(getattr(self, "current_theme", None), getattr(self, "_ui_scale", 1.0), background))
            self.apply_value_text_colors()
            self.apply_card_panel_shape_theme()
        self.apply_wallpaper_theme()

    def create_card(self, title="", object_name=""):
        # Parent cards immediately during page construction so they never
        # exist as transient top-level windows before entering a layout.
        return build_card(title, object_name, getattr(self, "content_stack", self))

    def add_form_label(self, layout, text):
        return build_form_label(layout, text)

    def create_page_header(self, title, subtitle):
        header = QFrame(getattr(self, "content_frame", self))
        header.setObjectName("PageHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(14, 10, 14, 10)
        header_layout.setSpacing(2)
        title_label = QLabel(title, header)
        title_label.setObjectName("PageSectionTitle")
        subtitle_label = QLabel(subtitle, header)
        subtitle_label.setObjectName("PageSectionSubtitle")
        header_layout.addWidget(title_label)
        header_layout.addWidget(subtitle_label)
        return header

    def setup_card_browser_title_toolbar(self):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is None:
            controller = CardBrowserTitleToolbarController(self)
            self.card_browser_title_controller = controller
        controller.setup()

    def _current_card_browser(self):
        controller = getattr(self, "card_browser_title_controller", None)
        return controller.current_browser() if controller is not None else None

    def _title_card_browser_choose_userdata(self, game: str):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.choose_userdata(game)

    def _on_title_card_browser_search_changed(self, text: str):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.on_search_changed(text)

    def _on_title_card_browser_thumb_changed(self, value: int):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.on_thumb_changed(value)

    def _nudge_title_card_browser_thumb(self, delta: int):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.nudge_thumb(delta)

    def _sync_card_browser_title_toolbar(self):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.sync()

    def set_card_browser_title_status(
        self,
        text: str = "",
        state: str = "normal",
        *,
        source: str = "manual",
        priority: int = 10,
        role: str = "",
        min_visible_ms: int = 0,
    ):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            return controller.set_status(
                text,
                state,
                source=source,
                priority=priority,
                role=role,
                min_visible_ms=min_visible_ms,
            )
        label = getattr(self, "card_browser_title_status_label", None)
        if label is not None:
            try:
                value = str(text or tr("card_browser.title_status.default")).strip() or tr("card_browser.title_status.default")
                state_text = str(state or "normal").strip().lower()
                if state_text == "thumbnail":
                    value = tr("card_browser.title_status.thumbnail")
                elif value.startswith(tr("card_browser.title_status.loading")) or value.startswith(tr("card_browser.title_status.scanning")):
                    value = tr("card_browser.title_status.loading")
                label.setText(value)
            except RuntimeError:
                pass
        return ""

    def clear_card_browser_title_status(self, source: str = "manual"):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.clear_status(source)

    def set_card_browser_background_task(
        self,
        name: str,
        active: bool = True,
        *,
        text: str = "",
        state: str = "thumbnail",
        priority: int = 85,
        min_visible_ms: int = 1200,
    ):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.set_background_task_active(
                name,
                bool(active),
                text=text,
                state=state,
                priority=priority,
                min_visible_ms=min_visible_ms,
            )

    def start_card_browser_title_task(
        self,
        name: str,
        *,
        text: str = "",
        state: str = "normal",
        priority: int = 10,
        role: str = "foreground",
        min_visible_ms: int = 0,
    ) -> str:
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            return controller.start_status_task(
                name,
                text=text,
                state=state,
                priority=priority,
                role=role,
                min_visible_ms=min_visible_ms,
            )
        return ""

    def finish_card_browser_title_task(self, token: str):
        controller = getattr(self, "card_browser_title_controller", None)
        if controller is not None:
            controller.finish_status_task(token)

    def setup_ui(self):
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        central_widget = QWidget()
        central_widget.setObjectName("RootWidget")
        self.setCentralWidget(central_widget)
        self.root_layout = QVBoxLayout(central_widget)
        self.root_layout.setContentsMargins(self._normal_window_margin, self._normal_window_margin, self._normal_window_margin, self._normal_window_margin)
        self.root_layout.setSpacing(0)
        root_layout = self.root_layout

        self.window_shell = WindowShellFrame()
        root_layout.addWidget(self.window_shell, 1)

        # 壁纸层：WindowShell 最底层子 widget，不入布局，靠 Resize 同步几何并 lower() 沉底。
        self.wallpaper_layer = AnimatedWallpaperHost(self.window_shell)
        self.wallpaper_layer.setGeometry(self.window_shell.rect())
        self.wallpaper_layer.lower()

        self.window_border_overlay = WindowShellBorderOverlay(central_widget)
        self.window_border_overlay.setGeometry(self.window_shell.geometry())
        self.window_border_overlay.raise_()
        self.window_shell.installEventFilter(self)

        self.shell_layout = QVBoxLayout(self.window_shell)
        shell_layout = self.shell_layout
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.top_bar = DraculaTitleBar(self, self.icon_path)
        self.top_bar.set_title_expanded(True, animated=False)
        shell_layout.addWidget(self.top_bar)
        self.setup_card_browser_title_toolbar()

        self.app_body = QFrame()
        self.app_body.setObjectName("AppBody")
        self.body_layout = QHBoxLayout(self.app_body)
        body_layout = self.body_layout
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        shell_layout.addWidget(self.app_body, 1)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("LeftMenu")
        self.sidebar_expanded_width = 180
        self.sidebar_collapsed_width = 62
        self.sidebar_expanded = True
        self.sidebar.setFixedWidth(self.sidebar_expanded_width)
        self.sidebar_animation = QPropertyAnimation(self.sidebar, b"minimumWidth", self)
        self.sidebar_animation.setDuration(240)
        self.sidebar_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.sidebar_animation.valueChanged.connect(lambda value: self.sidebar.setMaximumWidth(int(value)))
        self.sidebar_animation.finished.connect(self.finish_sidebar_animation)

        self.sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout = self.sidebar_layout
        sidebar_layout.setContentsMargins(9, 14, 9, 14)
        sidebar_layout.setSpacing(8)

        self.btn_nav_hide = self.create_sidebar_toggle_button()
        self.btn_nav_hide.clicked.connect(self.toggle_sidebar)
        sidebar_layout.addWidget(self.btn_nav_hide)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.btn_nav_unpack = self.create_nav_button(tr("nav.unpack_pack"), "unpack.svg")
        self.btn_nav_koi_manage = self.create_nav_button(tr("nav.card_browser"), "koi.svg")
        self.btn_nav_koi_editor = self.create_nav_button(tr("nav.card_editor"), "CardEdit.svg")
        self.btn_nav_koi_share = self.create_nav_button(tr("nav.share"), "CardShare.svg")
        self.btn_nav_koi_zipmod = self.create_nav_button(tr("nav.mod_repository"), "Modcangku.svg")
        self.btn_nav_mod_completion = self.create_nav_button(tr("nav.mod_completion"), "ModCompletion.svg")
        self.btn_nav_mod_upgrade = self.create_nav_button(tr("nav.mod_upgrade"), "ModUpgrade.svg")
        self.btn_nav_plugin_manager = self.create_nav_button(tr("nav.plugin_manager"), "PluginManager.svg")
        self.btn_nav_koi_scene = self.create_nav_button(tr("nav.scene"), "CardScene.svg")
        self.btn_nav_checkin = self.create_nav_button(tr("nav.checkin"), "checkin.svg")
        self.btn_nav_log = self.create_nav_button(tr("nav.log"), "log.svg")
        self.btn_nav_settings = self.create_nav_button(tr("nav.settings"), "settings.svg")
        self.btn_nav_about = self.create_nav_button(tr("nav.about"), "settings.svg")
        self.nav_group.addButton(self.btn_nav_unpack, 0)
        self.nav_group.addButton(self.btn_nav_koi_manage, CARD_BROWSER_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_koi_editor, 3)
        self.nav_group.addButton(self.btn_nav_koi_share, 4)
        self.nav_group.addButton(self.btn_nav_koi_zipmod, 6)
        self.nav_group.addButton(self.btn_nav_mod_completion, MOD_COMPLETION_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_mod_upgrade, MOD_UPGRADE_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_plugin_manager, PLUGIN_MANAGER_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_koi_scene, SCENE_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_checkin, CHECKIN_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_log, LOG_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_settings, SETTINGS_PAGE_INDEX)
        self.nav_group.addButton(self.btn_nav_about, ABOUT_PAGE_INDEX)
        self.btn_nav_unpack.clicked.connect(lambda: self.switch_page(0))
        self.btn_nav_koi_manage.clicked.connect(lambda: self.switch_page(CARD_BROWSER_PAGE_INDEX))
        self.btn_nav_koi_editor.clicked.connect(lambda: self.switch_page(3))
        self.btn_nav_koi_share.clicked.connect(lambda: self.switch_page(4))
        self.btn_nav_koi_zipmod.clicked.connect(lambda: self.switch_page(6))
        self.btn_nav_mod_completion.clicked.connect(lambda: self.switch_page(MOD_COMPLETION_PAGE_INDEX))
        self.btn_nav_mod_upgrade.clicked.connect(lambda: self.switch_page(MOD_UPGRADE_PAGE_INDEX))
        self.btn_nav_plugin_manager.clicked.connect(lambda: self.switch_page(PLUGIN_MANAGER_PAGE_INDEX))
        self.btn_nav_koi_scene.clicked.connect(lambda: self.switch_page(SCENE_PAGE_INDEX))
        self.btn_nav_checkin.clicked.connect(lambda: self.switch_page(CHECKIN_PAGE_INDEX))
        self.btn_nav_log.clicked.connect(lambda: self.switch_page(LOG_PAGE_INDEX))
        self.btn_nav_settings.clicked.connect(lambda: self.switch_page(SETTINGS_PAGE_INDEX))
        self.btn_nav_about.clicked.connect(lambda: self.switch_page(ABOUT_PAGE_INDEX))
        sidebar_layout.addWidget(self.btn_nav_unpack)
        sidebar_layout.addWidget(self.btn_nav_koi_manage)
        sidebar_layout.addWidget(self.btn_nav_koi_editor)
        sidebar_layout.addWidget(self.btn_nav_koi_share)
        sidebar_layout.addWidget(self.btn_nav_koi_zipmod)
        sidebar_layout.addWidget(self.btn_nav_mod_completion)
        sidebar_layout.addWidget(self.btn_nav_mod_upgrade)
        sidebar_layout.addWidget(self.btn_nav_plugin_manager)
        sidebar_layout.addWidget(self.btn_nav_koi_scene)
        sidebar_layout.addWidget(self.btn_nav_checkin)
        sidebar_layout.addWidget(self.btn_nav_log)
        sidebar_layout.addWidget(self.btn_nav_settings)
        sidebar_layout.addStretch()
        sidebar_layout.addWidget(self.btn_nav_about)

        self.update_sidebar_button_texts(True)
        body_layout.addWidget(self.sidebar)

        self.right_panel = QFrame()
        self.right_panel.setObjectName("RightPanel")
        self.right_layout = QVBoxLayout(self.right_panel)
        right_layout = self.right_layout
        right_layout.setContentsMargins(18, 16, 18, 16)
        right_layout.setSpacing(12)
        body_layout.addWidget(self.right_panel, 1)

        self.page_header_bar = QFrame()
        self.page_header_bar.setObjectName("CurrentPageHeader")
        self.page_header_layout = QHBoxLayout(self.page_header_bar)
        page_header_layout = self.page_header_layout
        page_header_layout.setContentsMargins(4, 0, 4, 0)
        page_header_layout.setSpacing(12)

        self.page_header_accent = QFrame()
        self.page_header_accent.setObjectName("PageHeaderAccent")
        self.page_header_accent.setFixedWidth(5)
        self.page_header_accent.setMinimumHeight(42)
        page_header_layout.addWidget(self.page_header_accent, 0, Qt.AlignmentFlag.AlignVCenter)

        page_text_box = QFrame()
        page_text_box.setObjectName("CurrentPageTextBox")
        self.page_text_layout = QVBoxLayout(page_text_box)
        page_text_layout = self.page_text_layout
        page_text_layout.setContentsMargins(0, 0, 0, 0)
        page_text_layout.setSpacing(2)
        self.page_title = AnimatedRichTextLabel(tr("page.unpack_pack.title"))
        self.page_title.setObjectName("CurrentPageTitle")
        self.page_subtitle = AnimatedRichTextLabel(tr("page.unpack_pack.subtitle"))
        self.page_subtitle.setObjectName("CurrentPageSubtitle")
        page_text_layout.addWidget(self.page_title)
        page_text_layout.addWidget(self.page_subtitle)
        page_header_layout.addWidget(page_text_box, 1)
        right_layout.addWidget(self.page_header_bar)

        self.content_frame = QFrame()
        self.content_frame.setObjectName("ContentFrame")
        self.content_layout = QVBoxLayout(self.content_frame)
        content_layout = self.content_layout
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.content_stack = QStackedWidget()
        self.content_stack.setObjectName("ContentStack")
        self.content_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.tab_unpack_pack = QWidget()
        self.tab_unpack_pack.setObjectName("UnpackPackPage")
        self.unpack_pack_layout = QHBoxLayout(self.tab_unpack_pack)
        unpack_pack_layout = self.unpack_pack_layout
        unpack_pack_layout.setContentsMargins(0, 0, 0, 0)
        unpack_pack_layout.setSpacing(12)
        self.tab_unpack = QWidget()
        self.tab_unpack.setObjectName("UnpackToolPane")
        self.unpack_pack_separator = QFrame()
        self.unpack_pack_separator.setObjectName("UnpackPackSeparator")
        self.unpack_pack_separator.setFixedWidth(1)
        self.tab_pack = QWidget()
        self.tab_pack.setObjectName("PackToolPane")
        unpack_pack_layout.addWidget(self.tab_unpack, 1)
        unpack_pack_layout.addWidget(self.unpack_pack_separator)
        unpack_pack_layout.addWidget(self.tab_pack, 1)
        self.tab_pack_placeholder = QWidget()
        self.tab_koi_manage = QWidget()
        self.tab_koi_editor = QWidget()
        self.tab_koi_share = QWidget()
        self.tab_koi_coordinate = QWidget()
        self.tab_koi_zipmod = QWidget()
        self.tab_mod_completion = QWidget()
        self.tab_mod_upgrade = QWidget()
        self.tab_plugin_manager = QWidget()
        self.tab_koi_scene = QWidget()
        self.tab_checkin = QWidget()
        self.tab_log = QWidget()
        self.tab_settings = QWidget()
        self.tab_about = QWidget()
        self.content_stack.addWidget(self.tab_unpack_pack)
        self.content_stack.addWidget(self.tab_pack_placeholder)
        self.content_stack.addWidget(self.tab_koi_manage)
        self.content_stack.addWidget(self.tab_koi_editor)
        self.content_stack.addWidget(self.tab_koi_share)
        self.content_stack.addWidget(self.tab_koi_coordinate)
        self.content_stack.addWidget(self.tab_koi_zipmod)
        self.content_stack.addWidget(self.tab_mod_upgrade)
        self.content_stack.addWidget(self.tab_koi_scene)
        self.content_stack.addWidget(self.tab_checkin)
        self.content_stack.addWidget(self.tab_log)
        self.content_stack.addWidget(self.tab_settings)
        self.content_stack.addWidget(self.tab_about)
        self.content_stack.addWidget(self.tab_plugin_manager)
        self.content_stack.addWidget(self.tab_mod_completion)
        content_layout.addWidget(self.content_stack, 1)
        right_layout.addWidget(self.content_frame, 1)

        self._report_startup_component(44, "nav.unpack_pack")
        self.setup_unpack_tab()
        self.setup_pack_tab()
        self._report_startup_component(49, "nav.card_browser")
        self.setup_koi_manage_tab()
        self._report_startup_component(54, "nav.card_editor")
        self.setup_koi_editor_tab()
        self._report_startup_component(59, "nav.share")
        self.setup_koi_share_tab()
        self.setup_koi_coordinate_tab()
        self._report_startup_component(64, "nav.mod_repository")
        self.setup_koi_zipmod_tab()
        self._report_startup_component(67, "nav.mod_completion")
        self.setup_mod_completion_tab()
        self._report_startup_component(69, "nav.mod_upgrade")
        self.setup_mod_upgrade_tab()
        self._report_startup_component(73, "nav.plugin_manager")
        self.setup_plugin_manager_tab()
        self._report_startup_component(77, "nav.scene")
        self.setup_koi_scene_tab()
        self.setup_checkin_tab()
        self.setup_log_tab()
        self._report_startup_component(80, "nav.settings")
        self.setup_settings_tab()
        self.setup_about_tab()
        self.bind_action_feedback_reset_events()
        self.capture_scalable_dimensions()
        self.switch_page(0)
        self.apply_responsive_ui_scale()
        self.update_window_chrome()

        self.log_tool_environment()

    def log_tool_environment(self):
        """启动时输出压缩工具路径和版本状态。"""
        for info in (getattr(self, "winrar_version_info", None), getattr(self, "sz_version_info", None)):
            if info:
                self.log(format_tool_version_log(info))
        if getattr(self, "tool_environment_warnings", None):
            self.log(tr("shell.environment.compressor_risk"))

    def start_update_check(self, silent=True):
        """Start a non-blocking app update check."""
        worker = getattr(self, "_update_check_worker", None)
        if worker is not None and worker.isRunning():
            if not silent:
                self.log(tr("update.log.checking"))
                refresh_about_update_status(self, checking=True)
            return

        config = normalize_update_check_config(getattr(self, "update_check_config", {}))
        self.update_check_config = config
        if silent and not config.get("enabled", True):
            return

        refresh_about_update_status(self, checking=True)
        worker = UpdateCheckWorker(config, silent=silent, parent=self)
        self._update_check_worker = worker
        worker.finished_result.connect(self.on_update_check_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def on_update_check_finished(self, result, silent):
        self.update_check_result = result
        self._update_check_worker = None
        refresh_about_update_status(self)
        self.refresh_version_update_alert()

        if result.status == UPDATE_STATUS_AVAILABLE and result.manifest:
            manifest = result.manifest
            skipped = (
                str((getattr(self, "update_check_config", {}) or {}).get("skipped_version") or "").strip()
                == manifest.version
                and not manifest.mandatory
            )
            if not skipped or not silent:
                self.log(tr("update.log.available", latest=manifest.shown_version, current=APP_VERSION_DISPLAY))
            if not silent:
                self.show_update_check_message(result)
            return

        if result.status == UPDATE_STATUS_UP_TO_DATE:
            if not silent:
                self.show_update_check_message(result)
            return

        if result.status in {UPDATE_STATUS_ERROR, UPDATE_STATUS_UNCONFIGURED, UPDATE_STATUS_DISABLED}:
            if not silent:
                self.show_update_check_message(result)
            elif result.status == UPDATE_STATUS_ERROR:
                self.log(tr("update.log.failed", error=result.error or tr("common.unknown")))

    def refresh_version_update_alert(self):
        result = getattr(self, "update_check_result", None)
        manifest = getattr(result, "manifest", None)
        config = getattr(self, "update_check_config", {}) or {}
        skipped = (
            manifest is not None
            and str(config.get("skipped_version") or "").strip() == manifest.version
            and not manifest.mandatory
        )
        active = bool(result is not None and result.status == UPDATE_STATUS_AVAILABLE and manifest and not skipped)
        tooltip = tr("update.alert.tooltip", version=manifest.shown_version) if active else ""
        top_bar = getattr(self, "top_bar", None)
        if top_bar is not None and hasattr(top_bar, "set_version_update_alert"):
            top_bar.set_version_update_alert(active, tooltip)

    def show_update_check_message(self, result):
        if result.status == UPDATE_STATUS_AVAILABLE and result.manifest:
            manifest = result.manifest
            lines = [
                tr("update.message.latest", version=manifest.shown_version),
                tr("update.message.current", version=APP_VERSION_DISPLAY),
            ]
            if manifest.release_date:
                lines.append(tr("update.message.release_date", date=manifest.release_date))
            if manifest.mandatory:
                lines.append(tr("update.message.mandatory"))
            notes = update_notes_text(manifest, limit=6)
            if notes:
                lines.append("")
                lines.append(notes)
            if manifest.action_url:
                lines.append("")
                lines.append(tr("update.message.open_download"))
                reply = QMessageBox.question(
                    self,
                    tr("update.title.available"),
                    "\n".join(lines),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    self.open_update_download_page()
            else:
                QMessageBox.information(self, tr("update.title.available"), "\n".join(lines) + "\n\n" + tr("update.message.no_download"))
            return

        if result.status == UPDATE_STATUS_UP_TO_DATE:
            QMessageBox.information(
                self,
                tr("update.title.check"),
                tr("update.message.up_to_date", version=APP_VERSION_DISPLAY, channel=release_channel_label(result.channel)),
            )
            return

        if result.status == UPDATE_STATUS_DISABLED:
            QMessageBox.information(self, tr("update.title.check"), tr("update.message.disabled"))
            return

        if result.status == UPDATE_STATUS_UNCONFIGURED:
            QMessageBox.information(
                self,
                tr("update.title.check"),
                tr("update.message.unconfigured"),
            )
            return

        QMessageBox.warning(self, tr("update.title.failed"), result.error or tr("update.message.failed"))

    def open_update_download_page(self):
        result = getattr(self, "update_check_result", None)
        manifest = getattr(result, "manifest", None)
        url = manifest.action_url if manifest else ""
        if not url:
            QMessageBox.information(self, tr("update.title.open_download"), tr("update.message.no_download_url"))
            return
        QDesktopServices.openUrl(QUrl(url))

    def skip_current_update_version(self):
        result = getattr(self, "update_check_result", None)
        manifest = getattr(result, "manifest", None)
        if not manifest:
            return
        if manifest.mandatory:
            QMessageBox.information(self, tr("update.title.skip"), tr("update.message.cannot_skip"))
            return
        config = normalize_update_check_config(getattr(self, "update_check_config", {}))
        config["skipped_version"] = manifest.version
        self.update_check_config = config
        self.save_config()
        refresh_about_update_status(self)
        self.refresh_version_update_alert()
        self.log(tr("update.log.skipped", version=manifest.shown_version))

    def setup_log_tab(self):
        setup_log_page(self)

    def setup_koi_manage_tab(self):
        setup_koi_card_manage_page(self)

    def setup_koi_editor_tab(self):
        setup_koi_editor_page(self)

    def setup_koi_share_tab(self):
        setup_koi_share_page(self)

    def setup_koi_coordinate_tab(self):
        setup_koi_coordinate_page(self)

    def setup_koi_zipmod_tab(self):
        setup_koi_zipmod_page(self)

    def setup_mod_completion_tab(self):
        setup_mod_completion_page(self)

    def setup_mod_upgrade_tab(self):
        setup_mod_upgrade_page(self)

    def setup_plugin_manager_tab(self):
        setup_plugin_manager_page(self)

    def _start_mod_upgrade_auto_check(self):
        controller = getattr(self, "mod_upgrade_controller", None)
        if controller is not None:
            settings = (getattr(self, "koi_paths", {}) or {}).get("mod_upgrade") or {}
            if isinstance(settings, dict):
                controller.p2p_button.blockSignals(True)
                controller.p2p_button.setChecked(bool(settings.get("p2p_enabled", False)))
                controller.p2p_button.blockSignals(False)
            controller.auto_check_startup()

    def setup_koi_scene_tab(self):
        setup_koi_scene_page(self)

    def setup_checkin_tab(self):
        setup_checkin_page(self)

    def setup_settings_tab(self):
        setup_settings_page(self)

    def setup_about_tab(self):
        setup_about_page(self)

    def setup_unpack_tab(self):
        setup_unpack_page(self)

    def setup_pack_tab(self):
        setup_pack_page(self)

    def install_explicit_scrollbar_fade(self):
        widgets = [
            *self.findChildren(QAbstractScrollArea),
            getattr(self, "pw_text", None),
            getattr(self, "list_widget_unpack", None),
            getattr(self, "list_widget_pack", None),
            getattr(self, "koi_editor_report", None),
            getattr(self, "koi_share_report", None),
            getattr(self, "koi_coordinate_report", None),
            getattr(self, "koi_zipmod_preview_table", None),
            getattr(self, "koi_zipmod_result", None),
            getattr(self, "koi_scene_result", None),
            getattr(self, "checkin_log_text", None),
            getattr(self, "checkin_zod_cookie", None),
            getattr(self, "checkin_mguawu_cookie", None),
            getattr(self, "checkin_water_content", None),
            getattr(self, "log_text", None),
        ]
        install_scrollbar_fade_for_widgets(*widgets)
        self.apply_overlay_scrollbar_theme()
        QTimer.singleShot(0, self._install_deferred_scrollbar_fade)

    def _install_deferred_scrollbar_fade(self):
        install_scrollbar_fade_for_widgets(*self.findChildren(QAbstractScrollArea))
        self.apply_overlay_scrollbar_theme()

    def apply_overlay_scrollbar_theme(self):
        theme = getattr(self, "current_theme", None)
        handle_color = theme_color(theme, "scrollbar_handle")
        hover_color = theme_color(theme, "accent_hover")
        radius = theme_shape(theme, "radius_scrollbar")
        for bar in self.findChildren(RoundedOverlayScrollBar):
            bar.apply_theme_tokens(handle_color, hover_color, radius)

    def apply_value_text_colors(self):
        """统一修正用户输入值、路径值和下拉选项文字颜色。"""
        theme = getattr(self, "current_theme", None)
        background = self.current_page_background() if hasattr(self, "current_page_background") else getattr(theme, "background", None)
        qss_colors = (
            apply_background_transparency(theme.colors, background)
            if background_is_active(background) else theme
        )

        def qss_color(token: str) -> str:
            return theme_color(qss_colors, token)

        value_hex = theme_color(theme, "text_value")
        path_hex = theme_color(theme, "path_text")
        placeholder_hex = theme_color(theme, "placeholder_text")
        popup_bg_hex = qss_color("combo_popup_bg")
        selected_bg_hex = theme_color(theme, "combo_selected_bg")
        selection_text_hex = theme_color(theme, "combo_selected_text")
        combo_open_bg_hex = qss_color("combo_open_bg")
        combo_open_border_hex = theme_color(theme, "combo_open_border")
        combo_arrow_open_bg_hex = qss_color("combo_arrow_open_bg")
        combo_radius = theme_shape(theme, "radius_sm")
        value_color = QColor(value_hex)
        path_color = QColor(path_hex)
        placeholder_color = QColor(placeholder_hex)
        popup_bg = QColor(theme_color(theme, "combo_popup_bg"))
        selected_bg = QColor(selected_bg_hex)
        selection_text = QColor(selection_text_hex)

        value_widgets = [
            getattr(self, "pw_text", None),
            getattr(self, "unpack_image_key_line", None),
            getattr(self, "pack_pwd", None),
            getattr(self, "pack_image_key_line", None),
            getattr(self, "out_line", None),
            getattr(self, "media_line", None),
            getattr(self, "out_pack_line", None),
            getattr(self, "koi_editor_path_line", None),
            getattr(self, "koi_coordinate_path_line", None),
            getattr(self, "koi_edit_lastname", None),
            getattr(self, "koi_edit_firstname", None),
            getattr(self, "koi_edit_nickname", None),
            getattr(self, "koi_edit_fullname", None),
            getattr(self, "koi_edit_birth_month", None),
            getattr(self, "koi_edit_birth_day", None),
            getattr(self, "koi_edit_comment", None),
            getattr(self, "koi_kk_root_line", None),
            getattr(self, "koi_kks_root_line", None),
            getattr(self, "koi_repo_line", None),
            getattr(self, "koi_zipmod_index_line", None),
            getattr(self, "resource_browser_cache_line", None),
        ]
        for widget in value_widgets:
            if widget is None:
                continue
            palette = widget.palette()
            palette.setColor(QPalette.ColorRole.Text, value_color)
            palette.setColor(QPalette.ColorRole.WindowText, value_color)
            palette.setColor(QPalette.ColorRole.ButtonText, value_color)
            palette.setColor(QPalette.ColorRole.PlaceholderText, placeholder_color)
            palette.setColor(QPalette.ColorRole.Highlight, selected_bg)
            palette.setColor(QPalette.ColorRole.HighlightedText, selection_text)
            widget.setPalette(palette)
            widget.update()

        for cls in (QLineEdit, QComboBox):
            for widget in self.findChildren(cls):
                if widget.objectName() not in {"PathLineEdit", "PathComboBox"}:
                    continue
                palette = widget.palette()
                palette.setColor(QPalette.ColorRole.Text, path_color)
                palette.setColor(QPalette.ColorRole.WindowText, path_color)
                palette.setColor(QPalette.ColorRole.ButtonText, path_color)
                palette.setColor(QPalette.ColorRole.Highlight, selected_bg)
                palette.setColor(QPalette.ColorRole.HighlightedText, selection_text)
                widget.setPalette(palette)
                widget.update()

        combo_style = f"""
            QComboBox,
            QComboBox#ValueComboBox {{
                background-color: {qss_color("field_bg")};
                border: 1px solid {theme_color(theme, "field_border")};
                border-radius: {combo_radius}px;
                color: {value_hex};
                padding: 5px 28px 5px 9px;
                selection-background-color: {selected_bg_hex};
                selection-color: {selection_text_hex};
            }}
            QComboBox#ValueComboBox[compactPackCombo="true"] {{
                padding: 5px 22px 5px 8px;
            }}
            QComboBox:hover,
            QComboBox#ValueComboBox:hover {{
                background-color: {qss_color("field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QComboBox:focus,
            QComboBox#ValueComboBox:focus {{
                background-color: {qss_color("field_focus_bg")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QComboBox:on,
            QComboBox:pressed,
            QComboBox#ValueComboBox:on,
            QComboBox#ValueComboBox:pressed {{
                background-color: {combo_open_bg_hex};
                border-color: {combo_open_border_hex};
                color: {theme_color(theme, "combo_open_text")};
            }}
            QComboBox::drop-down,
            QComboBox#ValueComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid {theme_color(theme, "combo_arrow_border")};
                background-color: {qss_color("combo_arrow_bg")};
                border-top-right-radius: {combo_radius}px;
                border-bottom-right-radius: {combo_radius}px;
            }}
            QComboBox#ValueComboBox[compactPackCombo="true"]::drop-down {{
                width: 22px;
            }}
            QComboBox::drop-down:hover,
            QComboBox#ValueComboBox::drop-down:hover {{
                background-color: {qss_color("combo_arrow_hover_bg")};
                border-left-color: {theme_color(theme, "field_border_hover")};
            }}
            QComboBox::drop-down:on,
            QComboBox::drop-down:pressed,
            QComboBox#ValueComboBox::drop-down:on,
            QComboBox#ValueComboBox::drop-down:pressed {{
                background-color: {combo_arrow_open_bg_hex};
                border-left-color: {combo_open_border_hex};
            }}
            QComboBox::down-arrow,
            QComboBox#ValueComboBox::down-arrow {{
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid {theme_color(theme, "accent_soft")};
                margin-right: 8px;
            }}
            QComboBox#ValueComboBox[compactPackCombo="true"]::down-arrow {{
                margin-right: 6px;
            }}
            QComboBox:hover::down-arrow,
            QComboBox:focus::down-arrow,
            QComboBox::down-arrow:on,
            QComboBox::down-arrow:pressed,
            QComboBox#ValueComboBox:hover::down-arrow,
            QComboBox#ValueComboBox:focus::down-arrow,
            QComboBox#ValueComboBox::down-arrow:on,
            QComboBox#ValueComboBox::down-arrow:pressed {{
                border-top-color: {theme_color(theme, "accent")};
            }}
            QComboBox#ValueComboBox QAbstractItemView,
            QListView#ComboPopupView {{
                background-color: {popup_bg_hex};
                color: {theme_color(theme, "combo_popup_text")};
                border: 1px solid {theme_color(theme, "field_border")};
                border-radius: {combo_radius}px;
                outline: 0px;
                selection-background-color: {selected_bg_hex};
                selection-color: {selection_text_hex};
                show-decoration-selected: 0;
            }}
            QComboBox#ValueComboBox QAbstractItemView::item,
            QListView#ComboPopupView::item {{
                color: {theme_color(theme, "combo_popup_text")};
                min-height: 28px;
                padding: 4px 10px;
                background: transparent;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QComboBox#ValueComboBox QAbstractItemView::item:hover,
            QComboBox#ValueComboBox QAbstractItemView::item:selected,
            QComboBox#ValueComboBox QAbstractItemView::item:focus,
            QListView#ComboPopupView::item:hover,
            QListView#ComboPopupView::item:selected,
            QListView#ComboPopupView::item:focus {{
                color: {selection_text_hex};
                background-color: {selected_bg_hex};
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
        """

        for combo in (
            getattr(self, "pack_format", None),
            getattr(self, "pack_level", None),
            getattr(self, "pack_vol", None),
            getattr(self, "pack_dict_size", None),
            getattr(self, "pack_method", None),
            getattr(self, "pack_word_size", None),
            getattr(self, "pack_solid_block", None),
            getattr(self, "pack_thread_count", None),
            getattr(self, "pack_layers", None),
        ):
            if combo is None:
                continue

            if not isinstance(combo.view(), QListView):
                combo.setView(QListView(combo))
            combo.view().setObjectName("ComboPopupView")

            palette = combo.palette()
            palette.setColor(QPalette.ColorRole.Text, value_color)
            palette.setColor(QPalette.ColorRole.ButtonText, value_color)
            palette.setColor(QPalette.ColorRole.WindowText, value_color)
            palette.setColor(QPalette.ColorRole.HighlightedText, selection_text)
            palette.setColor(QPalette.ColorRole.PlaceholderText, placeholder_color)
            palette.setColor(QPalette.ColorRole.Base, popup_bg)
            palette.setColor(QPalette.ColorRole.Window, popup_bg)
            palette.setColor(QPalette.ColorRole.Highlight, selected_bg)
            combo.setPalette(palette)
            combo.setStyleSheet(combo_style)

            view = combo.view()
            if view is not None:
                view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                view.setUniformItemSizes(True)
                view.setPalette(palette)
                view.setStyleSheet(combo_style)
                if view.viewport():
                    view.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    view.viewport().setPalette(palette)
                    view.viewport().update()

            for index in range(combo.count()):
                combo.setItemData(index, QBrush(value_color), Qt.ItemDataRole.ForegroundRole)
            combo.update()

        popup_view_style = f"""
            QListView#ComboPopupView {{
                background-color: {popup_bg_hex};
                color: {theme_color(theme, "combo_popup_text")};
                border: 1px solid {theme_color(theme, "field_border")};
                border-radius: {combo_radius}px;
                outline: 0px;
                selection-background-color: {selected_bg_hex};
                selection-color: {selection_text_hex};
                show-decoration-selected: 0;
            }}
            QListView#ComboPopupView::item {{
                color: {theme_color(theme, "combo_popup_text")};
                min-height: 28px;
                padding: 4px 10px;
                background: transparent;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QListView#ComboPopupView::item:hover,
            QListView#ComboPopupView::item:selected,
            QListView#ComboPopupView::item:focus {{
                color: {selection_text_hex};
                background-color: {selected_bg_hex};
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
        """

        for combo in self.findChildren(QComboBox):
            if combo.objectName() == "ComboPopupView":
                continue
            if not isinstance(combo.view(), QListView):
                combo.setView(QListView(combo))
            view = combo.view()
            if view is None:
                continue
            combo_text_color = path_color if combo.objectName() == "PathComboBox" else value_color
            combo_palette = combo.palette()
            combo_palette.setColor(QPalette.ColorRole.Text, combo_text_color)
            combo_palette.setColor(QPalette.ColorRole.ButtonText, combo_text_color)
            combo_palette.setColor(QPalette.ColorRole.WindowText, combo_text_color)
            combo_palette.setColor(QPalette.ColorRole.PlaceholderText, placeholder_color)
            combo_palette.setColor(QPalette.ColorRole.Base, popup_bg)
            combo_palette.setColor(QPalette.ColorRole.Window, popup_bg)
            combo_palette.setColor(QPalette.ColorRole.Highlight, selected_bg)
            combo_palette.setColor(QPalette.ColorRole.HighlightedText, selection_text)
            combo.setPalette(combo_palette)
            view.setObjectName("ComboPopupView")
            view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            view.setUniformItemSizes(True)
            view.setPalette(combo_palette)
            view.setStyleSheet(popup_view_style)
            if view.viewport():
                view.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
                view.viewport().setPalette(combo_palette)
                view.viewport().update()

    def apply_report_text_colors(self):
        """同步报告/日志 QTextEdit 的主题文字色，包括已经写入的纯文本日志。"""
        theme = getattr(self, "current_theme", None)
        report_color = QColor(theme_color(theme, "report_text"))
        if not report_color.isValid():
            return

        report_widgets = [
            getattr(self, "log_text", None),
            getattr(self, "koi_batch_summary", None),
            getattr(self, "koi_card_result", None),
            getattr(self, "koi_mod_result", None),
            getattr(self, "koi_scene_result", None),
            getattr(self, "checkin_log_text", None),
            getattr(self, "koi_coordinate_report", None),
            getattr(self, "koi_editor_report", None),
            getattr(self, "koi_editor_detail_view", None),
            getattr(self, "koi_editor_json_view", None),
            getattr(self, "koi_editor_face_view", None),
            getattr(self, "koi_zipmod_result", None),
            getattr(self, "koi_share_import_preview_report", None),
            getattr(self, "koi_reconcile_report", None),
        ]
        fmt = QTextCharFormat()
        fmt.setForeground(report_color)

        for widget in report_widgets:
            if widget is None:
                continue
            palette = widget.palette()
            palette.setColor(QPalette.ColorRole.Text, report_color)
            palette.setColor(QPalette.ColorRole.WindowText, report_color)
            widget.setPalette(palette)

            cursor = widget.textCursor()
            position = cursor.position()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.mergeCharFormat(fmt)
            cursor.clearSelection()
            cursor.setPosition(min(position, len(widget.toPlainText())))
            widget.setTextCursor(cursor)
            widget.setCurrentCharFormat(fmt)
            widget.update()

    def apply_primary_action_button_theme(self):
        theme = getattr(self, "current_theme", None)
        colors = {
            "primary_button_text": theme_color(theme, "primary_button_text"),
            "primary_button_bg_start": theme_color(theme, "primary_button_bg_start"),
            "primary_button_bg_end": theme_color(theme, "primary_button_bg_end"),
            "primary_button_hover_start": theme_color(theme, "primary_button_hover_start"),
            "primary_button_hover_end": theme_color(theme, "primary_button_hover_end"),
            "primary_button_pressed_start": theme_color(theme, "primary_button_pressed_start"),
            "primary_button_pressed_end": theme_color(theme, "primary_button_pressed_end"),
            "primary_button_border": theme_color(theme, "primary_button_border"),
            "primary_button_border_hover": theme_color(theme, "primary_button_border_hover"),
            "primary_button_disabled_bg": theme_color(theme, "primary_button_disabled_bg"),
            "primary_button_disabled_text": theme_color(theme, "primary_button_disabled_text"),
            "primary_button_hint_text": theme_color(theme, "primary_button_hint_text"),
            "primary_button_progress_start": theme_color(theme, "primary_button_progress_start"),
            "primary_button_progress_mid": theme_color(theme, "primary_button_progress_mid"),
            "primary_button_progress_end": theme_color(theme, "primary_button_progress_end"),
            "success": theme_color(theme, "success"),
            "warning": theme_color(theme, "warning"),
            "danger": theme_color(theme, "danger"),
        }
        for button in self.findChildren(LongPressActionButton):
            button.setThemeColors(colors)

    def apply_card_panel_shape_theme(self):
        theme = getattr(self, "current_theme", None)
        cut_size = theme_shape(theme, "panel_cut_corner_size")
        cut_enabled = cut_size > 0
        card_component = getattr(theme, "components", {}).get("card", {}) if hasattr(theme, "components") else {}
        if not isinstance(card_component, dict):
            card_component = {}
        card_style = str(card_component.get("style") or "").strip().lower()
        glass_config = card_component.get("glass")
        if card_style != "liquid_glass" and not (isinstance(glass_config, dict) and glass_config.get("enabled")):
            glass_config = None
        card_alpha = None
        background = self.current_page_background() if hasattr(self, "current_page_background") else getattr(theme, "background", None)
        if background_is_active(background):
            if isinstance(background, dict):
                card_alpha = float(background.get("card_alpha", 0.60))
        for card in self.findChildren(QGroupBox):
            setter = getattr(card, "set_cut_corner_style", None)
            if not callable(setter):
                continue
            name = card.objectName()
            is_queue = name == "KoiShareQueuePanel"
            setter(
                cut_enabled,
                background=theme_color(theme, "queue_panel_bg" if is_queue else "panel_bg"),
                border=theme_color(theme, "panel_border"),
                hover_border=theme_color(theme, "panel_border_hover"),
                cut_size=cut_size,
                bg_alpha=card_alpha,
                radius=theme_shape(theme, "radius_md"),
                border_width=theme_shape(theme, "border_width"),
                glass=glass_config,
            )

    def apply_field_cut_corner_theme(self):
        theme = getattr(self, "current_theme", None)
        cut_size = theme_shape(theme, "field_cut_corner_size")
        enabled = cut_size > 0

        def outside_color_for(widget):
            parent = widget.parentWidget()
            while parent is not None:
                if isinstance(parent, QGroupBox):
                    if parent.objectName() == "KoiShareQueuePanel":
                        return theme_color(theme, "queue_panel_bg")
                    if parent.objectName() == "KoiSharePanel":
                        return theme_color(theme, "panel_bg")
                parent = parent.parentWidget()
            return theme_color(theme, "panel_bg")

        widgets = []
        for cls in (QTextEdit, QLineEdit, QComboBox, QSpinBox, QListWidget):
            widgets.extend(self.findChildren(cls))

        for widget in widgets:
            if widget.objectName() in {"ComboPopupView"}:
                continue
            widget.setProperty("cutCornerField", enabled)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            set_cut_corner_overlay(
                widget,
                enabled,
                cut_size=cut_size,
                border=theme_color(theme, "field_border"),
                hover_border=theme_color(theme, "field_border_hover"),
                focus_border=theme_color(theme, "field_border_focus"),
                outside=outside_color_for(widget),
            )

    def apply_button_cut_corner_theme(self):
        theme = getattr(self, "current_theme", None)
        cut_size = theme_shape(theme, "button_cut_corner_size")
        enabled = cut_size > 0
        content_stack = getattr(self, "content_stack", None)

        def is_content_button(widget):
            parent = widget
            while parent is not None:
                if parent is content_stack:
                    return True
                parent = parent.parentWidget()
            return False

        def outside_color_for(widget):
            parent = widget.parentWidget()
            while parent is not None:
                if isinstance(parent, QGroupBox):
                    if parent.objectName() == "KoiShareQueuePanel":
                        return theme_color(theme, "queue_panel_bg")
                    if parent.objectName() == "KoiSharePanel":
                        return theme_color(theme, "panel_bg")
                parent = parent.parentWidget()
            return theme_color(theme, "page_bg")

        for button in self.findChildren(QPushButton):
            if isinstance(button, LongPressActionButton) or not is_content_button(button) or not enabled:
                button.setProperty("cutCornerButton", False)
                if button.property("_theme_cut_corner_overlay") is not None:
                    set_cut_corner_overlay(
                        button,
                        False,
                        cut_size=cut_size,
                        border=theme_color(theme, "button_border"),
                        hover_border=theme_color(theme, "button_border_hover"),
                        focus_border=theme_color(theme, "field_border_focus"),
                        outside=theme_color(theme, "page_bg"),
                        full_outline=False,
                    )
                continue

            is_primary = button.objectName() == "PrimaryActionButton"
            border = theme_color(theme, "danger" if is_primary else "queue_border")
            hover_border = theme_color(theme, "danger" if is_primary else "accent")
            button.setProperty("cutCornerButton", enabled)
            set_cut_corner_overlay(
                button,
                enabled,
                cut_size=cut_size,
                border=border,
                hover_border=hover_border,
                focus_border=hover_border,
                outside=outside_color_for(button),
                full_outline=False,
            )

    def apply_card_text_glow_theme(self):
        theme = getattr(self, "current_theme", None)
        is_cyberpunk = str(getattr(theme, "name", "") or "").strip().casefold() == "cyberpunk 2077"

        def clear_glow(label: QLabel) -> None:
            if label.property("_theme_text_glow") or label.graphicsEffect() is not None:
                label.setGraphicsEffect(None)
                label.setProperty("_theme_text_glow", False)

        def apply_glow(label: QLabel, color_hex: str, *, radius: int = 14) -> None:
            color = QColor(str(color_hex or "").strip())
            enabled = color.isValid() and color.name().lower() not in {"#000000"}
            if not enabled:
                clear_glow(label)
                return
            effect = QGraphicsDropShadowEffect(label)
            effect.setBlurRadius(radius)
            effect.setOffset(0, 0)
            effect.setColor(color)
            label.setGraphicsEffect(effect)
            label.setProperty("_theme_text_glow", True)

        title_glow = theme_effect_color(theme, "card_title_glow", "card_title_glow")
        body_glow = theme_effect_color(theme, "card_body_glow", "card_body_glow")
        title_glow_radius = theme_effect_radius(theme, "card_title_glow", 14)
        body_glow_radius = theme_effect_radius(theme, "card_body_glow", 14)
        page_title_glow = theme_effect_color(theme, "page_title_glow", "page_title_glow")
        page_title_glow_radius = theme_effect_radius(theme, "page_title_glow", 12)
        for label in self.findChildren(QLabel):
            if label.property("_theme_no_text_glow"):
                clear_glow(label)
                continue
            if label.property("aboutToolStatusGlow"):
                if is_cyberpunk:
                    token = str(label.property("aboutToolStatusGlowToken") or "report_text")
                    apply_glow(label, theme_color(theme, token), radius=12)
                else:
                    clear_glow(label)
                continue
            name = label.objectName()
            if name == "CardTitle":
                apply_glow(label, title_glow, radius=title_glow_radius)
            elif name in {"ToolHintLabel", "ToolDetailLabel", "FormLabel"}:
                apply_glow(label, body_glow, radius=body_glow_radius)
            elif name == "TitlePageTitleLabel":
                apply_glow(label, page_title_glow, radius=page_title_glow_radius)

    def apply_dark_theme(self):
        if not hasattr(self, "current_theme"):
            self.current_theme = load_theme(DEFAULT_THEME_ID, self.app_dir)
            self.theme_ref = self.current_theme.ref
        self._current_page_background = resolve_theme_background(
            self.current_theme,
            self.page_key_for_index(self.content_stack.currentIndex() if hasattr(self, "content_stack") else 0),
        )
        self.setStyleSheet(get_stylesheet(self.current_theme, getattr(self, "_ui_scale", 1.0), self.current_page_background()))
        self.sync_window_shell_chrome()
        title_bar = getattr(self, "top_bar", None)
        logo_frame = getattr(title_bar, "logo_frame", None)
        if logo_frame is not None:
            palette = logo_frame.palette()
            palette.setColor(QPalette.ColorRole.Window, QColor(theme_color(self.current_theme, "titlebar_logo_bg")))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(theme_color(self.current_theme, "titlebar_logo_border")))
            logo_frame.setPalette(palette)
            logo_frame.setProperty("themeBorderColor", theme_color(self.current_theme, "titlebar_logo_border"))
            logo_frame.update()
        self.apply_theme_font_family()
        self.apply_wallpaper_theme()
        self.apply_card_panel_shape_theme()
        self.apply_field_cut_corner_theme()
        self.apply_button_cut_corner_theme()
        self.apply_primary_action_button_theme()
        self.apply_card_text_glow_theme()
        self.apply_report_text_colors()
        self.apply_overlay_scrollbar_theme()
        self.refresh_titlebar_icons()
        self.set_dark_titlebar()
        self.apply_tab_style()
        refresh_local_styles = getattr(self, "refresh_theme_local_styles", None)
        if callable(refresh_local_styles):
            refresh_local_styles()
        refresh_editor_styles = getattr(self, "refresh_koi_editor_theme_local_styles", None)
        if callable(refresh_editor_styles):
            refresh_editor_styles()
        refresh_about_theme_local_styles(self)
        browser = getattr(self, "koi_manage_embedded_resource_browser", None)
        if browser is not None and hasattr(browser, "_apply_style"):
            try:
                browser._apply_style()
            except RuntimeError:
                pass
        card_toolbar = getattr(self, "card_browser_title_controller", None)
        if card_toolbar is not None and hasattr(card_toolbar, "_render_status"):
            try:
                card_toolbar._render_status()
            except RuntimeError:
                pass

    def sync_wallpaper_layer_geometry(self):
        layer = getattr(self, "wallpaper_layer", None)
        shell = getattr(self, "window_shell", None)
        if layer is None or shell is None:
            return
        margin = shell.chrome_content_margin() if hasattr(shell, "chrome_content_margin") else 0
        layer.setGeometry(shell.rect().adjusted(margin, margin, -margin, -margin))
        radius = shell.chrome_content_radius() if hasattr(shell, "chrome_content_radius") else (
            0.0 if self.isMaximized() else 16.0 * float(getattr(self, "_ui_scale", 1.0) or 1.0)
        )
        if hasattr(layer, "set_corner_radius"):
            layer.set_corner_radius(radius)
        layer.lower()

    def sync_window_border_overlay_geometry(self):
        overlay = getattr(self, "window_border_overlay", None)
        shell = getattr(self, "window_shell", None)
        if overlay is None or shell is None:
            return
        if overlay.parent() is shell:
            overlay.setGeometry(shell.rect())
        else:
            overlay.setGeometry(shell.geometry())
        overlay.raise_()

    def current_window_corner_radius(self) -> float:
        theme = getattr(self, "current_theme", None)
        scale = float(getattr(self, "_ui_scale", 1.0) or 1.0)
        return 0.0 if self.isMaximized() else float(theme_shape(theme, "window_radius")) * scale

    def update_window_mask(self) -> None:
        # 透明无边框窗口可以用自绘圆角保留抗锯齿；QRegion mask 是整数裁剪，会制造台阶。
        self.clearMask()

    def sync_window_shell_chrome(self):
        shell = getattr(self, "window_shell", None)
        if shell is None or not hasattr(shell, "set_chrome_shape"):
            return
        scale = float(getattr(self, "_ui_scale", 1.0) or 1.0)
        theme = getattr(self, "current_theme", None)
        radius = self.current_window_corner_radius()
        border_width = 0.0 if self.isMaximized() else max(1.0, round(scale))
        shell.set_chrome_shape(radius, border_width)
        shell.set_chrome_colors(
            theme_color(theme, "app_bg"),
            theme_color(theme, "window_border"),
        )
        overlay = getattr(self, "window_border_overlay", None)
        if overlay is not None:
            overlay.set_chrome_shape(radius, border_width)
            overlay.set_chrome_colors(theme_color(theme, "window_border"))
            self.sync_window_border_overlay_geometry()
        layout = getattr(self, "shell_layout", None)
        if layout is not None:
            margin = int(round(border_width))
            layout.setContentsMargins(margin, margin, margin, margin)
        self.update_window_mask()

    def apply_theme_font_family(self):
        """把主题字体 family 应用到现有控件；只换字体族，不改变字号和字重。"""
        family = str(theme_font(getattr(self, "current_theme", None), "family") or "").strip()
        if not family:
            return
        app = QApplication.instance()
        if app is not None:
            app_font = app.font()
            if app_font.family() != family:
                app_font.setFamily(family)
                app.setFont(app_font)
        widgets = [self]
        try:
            widgets.extend(self.findChildren(QWidget))
        except RuntimeError:
            return
        for widget in widgets:
            if widget is None or widget.property("_theme_no_font_family"):
                continue
            try:
                font = widget.font()
                if font.family() == family:
                    continue
                font.setFamily(family)
                widget.setFont(font)
            except RuntimeError:
                continue

    def apply_wallpaper_theme(self):
        layer = getattr(self, "wallpaper_layer", None)
        if layer is None:
            return
        theme = getattr(self, "current_theme", None)
        background = self.current_page_background() if hasattr(self, "current_page_background") else getattr(theme, "background", None)
        if background_is_active(background) and isinstance(background, dict):
            ok = layer.set_wallpaper(
                background.get("image", ""),
                overlay_color=background.get("overlay_color", "") or theme_color(theme, "app_bg"),
                overlay_opacity=float(background.get("overlay_opacity", 0.0)),
                transition=background.get("transition_config") if isinstance(background.get("transition_config"), dict) else None,
                motion=background.get("motion_config") if isinstance(background.get("motion_config"), dict) else None,
            )
            if ok:
                self.sync_wallpaper_layer_geometry()
                layer.show()
                return
        layer.clear_wallpaper()
        layer.hide()

    def apply_theme_reference(self, theme_ref):
        loaded = load_theme(theme_ref, self.app_dir)
        loaded = self._register_theme_fonts(loaded)
        self.current_theme = loaded
        self.theme_ref = loaded.ref or DEFAULT_THEME_ID
        self.apply_dark_theme()
        if hasattr(self, "content_stack") and hasattr(self, "page_title"):
            self.switch_page(self.content_stack.currentIndex())
        self.apply_value_text_colors()
        if loaded.errors and hasattr(self, "log"):
            for error in loaded.errors:
                self.log(tr("shell.theme.error", error=error))
        return loaded

    def _register_theme_fonts(self, loaded):
        """注册主题包内置字体，并用真实 family 名回填 fonts（注册失败则原样返回）。"""
        font_files = getattr(loaded, "font_files", ()) or ()
        ref = getattr(loaded, "ref", "") or DEFAULT_THEME_ID
        try:
            from ui.font_registry import FontRegistry
            families = FontRegistry.instance().switch(ref, font_files)
        except Exception as exc:
            if hasattr(self, "log"):
                self.log(tr("shell.theme.font_failed", error=exc))
            return loaded
        if not families:
            return loaded
        fonts = dict(loaded.fonts)
        if "family_file" in families:
            fonts["family"] = families["family_file"]
        if "mono_family_file" in families:
            fonts["mono_family"] = families["mono_family_file"]
        from dataclasses import replace as _replace
        return _replace(loaded, fonts=fonts)

    def user_config_file(self) -> Path:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "OnionProtocol" / CONFIG_FILENAME

    def config_load_candidates(self):
        candidates = [Path(self.config_file)]
        for candidate in (Path.cwd() / CONFIG_FILENAME, self.user_config_file()):
            if not any(is_same_path(candidate, existing) for existing in candidates):
                candidates.append(candidate)
        return candidates

    def existing_config_file(self):
        for candidate in self.config_load_candidates():
            try:
                if candidate.exists():
                    return candidate
            except Exception:
                continue
        return None

    def load_startup_koi_paths(self):
        source_config_file = self.existing_config_file()
        if not source_config_file:
            return {}
        try:
            with source_config_file.open('r', encoding='utf-8') as f:
                config = json.load(f)
            koi_paths = config.get("koi_paths", {})
            return koi_paths if isinstance(koi_paths, dict) else {}
        except Exception:
            return {}

    def load_startup_tool_paths(self):
        source_config_file = self.existing_config_file()
        if not source_config_file:
            return {}
        try:
            with source_config_file.open('r', encoding='utf-8') as f:
                config = json.load(f)
            tool_paths = config.get(TOOL_PATHS_CONFIG_KEY, {})
            return tool_paths if isinstance(tool_paths, dict) else {}
        except Exception:
            return {}

    def load_startup_checkin_config(self):
        """Load integrated check-in settings before UI setup."""
        source_config_file = self.existing_config_file()
        if source_config_file:
            try:
                with source_config_file.open("r", encoding="utf-8") as handle:
                    config = json.load(handle)
                if isinstance(config, dict) and forum_checkin.CHECKIN_CONFIG_KEY in config:
                    return forum_checkin.normalize_checkin_config(
                        config.get(forum_checkin.CHECKIN_CONFIG_KEY)
                    )
            except Exception:
                return forum_checkin.normalize_checkin_config({})

        return forum_checkin.normalize_checkin_config({})

    def load_startup_language(self):
        source_config_file = self.existing_config_file()
        if not source_config_file:
            return detect_system_locale()
        try:
            with source_config_file.open('r', encoding='utf-8') as f:
                config = json.load(f)
            raw_language = config.get(LANGUAGE_CONFIG_KEY)
            return normalize_locale(raw_language) if raw_language else detect_system_locale()
        except Exception:
            return detect_system_locale()

    def load_startup_theme_ref(self):
        source_config_file = self.existing_config_file()
        if not source_config_file:
            return DEFAULT_THEME_ID
        try:
            with source_config_file.open('r', encoding='utf-8') as f:
                config = json.load(f)
            return config.get(CONFIG_THEME_KEY, DEFAULT_THEME_ID)
        except Exception:
            return DEFAULT_THEME_ID

    def write_config_file(self, config: dict):
        def write_atomic(path: Path) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            backup = path.with_name(f"{path.name}.bak")
            temporary = path.with_name(f"{path.name}.tmp")
            if path.is_file():
                shutil.copy2(path, backup)
            try:
                with temporary.open('w', encoding='utf-8') as f:
                    json.dump(config, f, ensure_ascii=False, indent=4)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temporary, path)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

        primary = Path(self.config_file)
        try:
            write_atomic(primary)
            return primary
        except Exception as primary_error:
            fallback = self.user_config_file()
            if is_same_path(primary, fallback):
                raise primary_error
            write_atomic(fallback)
            self.config_file = str(fallback)
            self.log(tr("shell.config.fallback", path=fallback))
            return fallback

    def update_btn_anim(self):
        self.update_task_progress_watch()
        if not self.active_btn: return
        frames = ["⏳", "⌛"]; dots = ["", ".", "..", "..."]
        self.active_btn.setText(f"{frames[self.anim_frame % 2]} {self.anim_base_text}{dots[self.anim_frame % 4]}")
        self.anim_frame += 1

    def load_config(self):
        source_config_file = self.existing_config_file()
        if source_config_file:
            try:
                with source_config_file.open('r', encoding='utf-8') as f: config = json.load(f)
                self._ignored_legacy_config_fields = {
                    str(key): value
                    for key, value in config.items()
                    if key == "user_mode" or str(key).startswith("mod_studio_")
                }
                raw_language = config.get(LANGUAGE_CONFIG_KEY, getattr(self, "language", detect_system_locale()))
                normalized_language = normalize_locale(raw_language)
                if normalized_language != getattr(self, "language", normalized_language):
                    normalized_language = getattr(self, "language", normalized_language)
                self.language = normalized_language
                if LANGUAGE_CONFIG_KEY not in config or raw_language != normalized_language:
                    self._config_save_requested_while_suspended = True
                raw_theme_ref = config.get(CONFIG_THEME_KEY, getattr(self, "theme_ref", DEFAULT_THEME_ID))
                loaded_theme = self.apply_theme_reference(raw_theme_ref)
                if CONFIG_THEME_KEY not in config or raw_theme_ref != self.theme_ref or loaded_theme.errors:
                    self._config_save_requested_while_suspended = True
                if "passwords" in config: self.pw_text.setPlainText("\n".join(config["passwords"]))
                if "out_unpack" in config:
                    out_unpack = config["out_unpack"]
                    if is_same_path(out_unpack, self.legacy_unpack_dir):
                        out_unpack = str(self.default_unpack_dir)
                    self.out_line.setText(out_unpack)
                if "unpack_output_to_source" in config and hasattr(self, "cb_unpack_output_to_source"):
                    self.cb_unpack_output_to_source.setChecked(bool(config["unpack_output_to_source"]))
                if "unpack_preserve_relative_paths" in config and hasattr(self, "cb_unpack_preserve_relative_paths"):
                    self.cb_unpack_preserve_relative_paths.setChecked(bool(config["unpack_preserve_relative_paths"]))
                # 自动删除源文件属于高风险操作：每次启动都默认关闭，不从配置文件恢复为开启。
                self.cb_delete.setChecked(False)
                if "keep_temp" in config: self.cb_keep.setChecked(config["keep_temp"])
                if "clear_unpack_queue_done" in config:
                    self.cb_clear_unpack_queue_done.setChecked(bool(config["clear_unpack_queue_done"]))
                if "unpack_image_key" in config and hasattr(self, "unpack_image_key_line"):
                    self.unpack_image_key_line.setText(str(config["unpack_image_key"] or ""))
                    self.update_image_key_preview(self.unpack_image_key_line, self.unpack_image_key_preview, self.unpack_image_key_fingerprint)
                if "pack_pwd" in config: self.pack_pwd.setText(config["pack_pwd"])
                if "pack_onion_encrypt" in config:
                    self.cb_onion_encrypt.setChecked(bool(config["pack_onion_encrypt"]))
                if "pack_export_plain_copy" in config:
                    self.cb_pack_export_plain_copy.setChecked(bool(config["pack_export_plain_copy"]))
                if "pack_key_mode" in config and hasattr(self, "pack_key_mode"):
                    set_combo_value(self.pack_key_mode, PackWorker.normalize_onion_key_mode(config["pack_key_mode"]))
                if "pack_image_key" in config and hasattr(self, "pack_image_key_line"):
                    self.pack_image_key_line.setText(str(config["pack_image_key"] or ""))
                    self.update_image_key_preview(self.pack_image_key_line, self.pack_image_key_preview, self.pack_image_key_fingerprint)
                if "pack_level" in config: set_combo_value(self.pack_level, str(pack_compression_level_value(config["pack_level"])))
                if "pack_vol" in config: self.pack_vol.setCurrentText(config["pack_vol"])
                if "pack_dict_size" in config: self.pack_dict_size.setCurrentText(normalize_pack_dictionary_size(config["pack_dict_size"]))
                if "pack_method" in config: self.pack_method.setCurrentText(normalize_pack_method(config["pack_method"]))
                if "pack_word_size" in config: self.pack_word_size.setCurrentText(normalize_pack_word_size(config["pack_word_size"]))
                if "pack_solid_block" in config:
                    raw_solid = str(config["pack_solid_block"] or "")
                    stable_solid = raw_solid if raw_solid in {"solid", "non_solid"} else normalize_pack_solid_block_size(raw_solid)
                    set_combo_value(self.pack_solid_block, stable_solid)
                if "pack_thread_count" in config: self.pack_thread_count.setCurrentText(normalize_pack_thread_count(config["pack_thread_count"], self.pack_method.currentText()))
                if "pack_layers" in config: self.pack_layers.setCurrentText(config["pack_layers"])
                if "pack_use_media_name" in config:
                    self.cb_pack_use_media_name.setChecked(bool(config["pack_use_media_name"]))
                if "pack_remove_used_media" in config:
                    self.cb_pack_remove_used_media.setChecked(bool(config["pack_remove_used_media"]))
                if "media_pool" in config: self.media_line.setText(config["media_pool"])
                if "out_pack" in config:
                    out_pack = config["out_pack"]
                    if is_same_path(out_pack, self.legacy_pack_dir):
                        out_pack = str(self.default_pack_dir)
                    self.out_pack_line.setText(out_pack)
                self.koi_paths = config.get("koi_paths", {}) if isinstance(config.get("koi_paths", {}), dict) else {}
                self.tool_paths = config.get(TOOL_PATHS_CONFIG_KEY, {}) if isinstance(config.get(TOOL_PATHS_CONFIG_KEY, {}), dict) else {}
                self.update_check_config = normalize_update_check_config(config.get(UPDATE_CHECK_CONFIG_KEY))
                if UPDATE_CHECK_CONFIG_KEY not in config:
                    self._config_save_requested_while_suspended = True
                self.refresh_compression_tool_paths()
                if forum_checkin.CHECKIN_CONFIG_KEY in config:
                    self.checkin_config = forum_checkin.normalize_checkin_config(config.get(forum_checkin.CHECKIN_CONFIG_KEY))
                else:
                    self.checkin_config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
                    self._config_save_requested_while_suspended = True
                try:
                    from ui.pages.checkin_page import load_checkin_configs, refresh_checkin_last_run
                    load_checkin_configs(self)
                    refresh_checkin_last_run(self)
                except Exception:
                    pass
                try:
                    refresh_share_recent = getattr(self, "refresh_share_organize_recent_path_combos", None)
                    if callable(refresh_share_recent):
                        refresh_share_recent()
                    apply_share_organize_options = getattr(self, "apply_share_organize_options_from_config", None)
                    if callable(apply_share_organize_options):
                        apply_share_organize_options()
                except Exception:
                    pass
                try:
                    refresh_reconcile_identity = getattr(self, "refresh_share_reconcile_identity", None)
                    if callable(refresh_reconcile_identity):
                        refresh_reconcile_identity()
                except Exception:
                    pass
                try:
                    from core.koi_tools import configure_zipmod_cache_dir
                    configure_zipmod_cache_dir(self.koi_paths.get("zipmod_index_dir", ""))
                    from core.koi_loader import resource_browser_cache as rb_cache
                    rb_cache.configure_resource_browser_cache_dir(self.koi_paths.get("resource_browser_cache_dir", ""))
                except Exception as exc:
                    self.log(tr("shell.config.mod_index_failed", error=exc))
                try:
                    from ui.pages.settings_page import refresh_cloud_mirror_settings, refresh_koi_path_settings, refresh_theme_settings, refresh_tool_path_settings
                    refresh_theme_settings(self)
                    refresh_koi_path_settings(self)
                    refresh_tool_path_settings(self)
                    refresh_cloud_mirror_settings(self)
                except Exception:
                    pass
                self.apply_value_text_colors()
                self.refresh_pack_key_mode_ui()
                self.log(tr("shell.config.loaded", path=source_config_file))
                if not is_same_path(source_config_file, self.config_file):
                    written_config_file = self.save_config()
                    if written_config_file:
                        self.log(tr("shell.config.synced", path=written_config_file))
            except Exception as e: 
                self.log(tr("shell.config.read_failed", error=e))
        else:
            self.koi_paths = getattr(self, "koi_paths", {}) or {}
            self.tool_paths = getattr(self, "tool_paths", {}) or {}
            self.update_check_config = normalize_update_check_config(getattr(self, "update_check_config", {}))
            self.checkin_config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
            try:
                from ui.pages.checkin_page import load_checkin_configs, refresh_checkin_last_run
                load_checkin_configs(self)
                refresh_checkin_last_run(self)
            except Exception:
                pass
            try:
                refresh_share_recent = getattr(self, "refresh_share_organize_recent_path_combos", None)
                if callable(refresh_share_recent):
                    refresh_share_recent()
                apply_share_organize_options = getattr(self, "apply_share_organize_options_from_config", None)
                if callable(apply_share_organize_options):
                    apply_share_organize_options()
            except Exception:
                pass
            try:
                refresh_reconcile_identity = getattr(self, "refresh_share_reconcile_identity", None)
                if callable(refresh_reconcile_identity):
                    refresh_reconcile_identity()
            except Exception:
                pass
            try:
                from core.koi_tools import configure_zipmod_cache_dir
                configure_zipmod_cache_dir(self.koi_paths.get("zipmod_index_dir", ""))
                from core.koi_loader import resource_browser_cache as rb_cache
                rb_cache.configure_resource_browser_cache_dir(self.koi_paths.get("resource_browser_cache_dir", ""))
            except Exception as exc:
                self.log(tr("shell.config.mod_index_failed", error=exc))
            self.save_config()
            try:
                from ui.pages.settings_page import refresh_cloud_mirror_settings, refresh_koi_path_settings, refresh_theme_settings, refresh_tool_path_settings
                refresh_theme_settings(self)
                refresh_koi_path_settings(self)
                refresh_tool_path_settings(self)
                refresh_cloud_mirror_settings(self)
            except Exception:
                pass
            self.apply_value_text_colors()
            self.log(tr("shell.config.created"))

    def save_config(self):
        if getattr(self, "_config_save_suspended", False):
            self._config_save_requested_while_suspended = True
            return None
        raw_pw = self.pw_text.toPlainText()
        passwords = [p.strip() for p in raw_pw.split('\n') if p.strip()]
        try:
            persist_share_organize_options = getattr(self, "persist_share_organize_options_to_koi_paths", None)
            if callable(persist_share_organize_options):
                persist_share_organize_options()
        except Exception:
            pass
        config = {
            LANGUAGE_CONFIG_KEY: normalize_locale(getattr(self, "language", detect_system_locale())),
            CONFIG_THEME_KEY: getattr(self, "theme_ref", DEFAULT_THEME_ID) or DEFAULT_THEME_ID,
            "passwords": passwords, "out_unpack": self.out_line.text(), "delete_source": False,
            "unpack_output_to_source": self.cb_unpack_output_to_source.isChecked() if hasattr(self, "cb_unpack_output_to_source") else False,
            "unpack_preserve_relative_paths": self.cb_unpack_preserve_relative_paths.isChecked() if hasattr(self, "cb_unpack_preserve_relative_paths") else True,
            "keep_temp": self.cb_keep.isChecked(),
            "clear_unpack_queue_done": self.cb_clear_unpack_queue_done.isChecked(),
            "unpack_image_key": self.unpack_image_key_line.text() if hasattr(self, "unpack_image_key_line") else "",
            "pack_pwd": self.pack_pwd.text(), "pack_onion_encrypt": self.cb_onion_encrypt.isChecked(),
            "pack_export_plain_copy": self.cb_pack_export_plain_copy.isChecked(),
            "pack_key_mode": combo_actual_text(self.pack_key_mode) if hasattr(self, "pack_key_mode") else "password",
            "pack_image_key": self.pack_image_key_line.text() if hasattr(self, "pack_image_key_line") else "",
            "pack_level": combo_actual_text(self.pack_level), "pack_vol": self.pack_vol.currentText(),
            "pack_dict_size": combo_actual_text(self.pack_dict_size), "pack_method": combo_actual_text(self.pack_method),
            "pack_word_size": combo_actual_text(self.pack_word_size), "pack_solid_block": combo_actual_text(self.pack_solid_block),
            "pack_thread_count": self.pack_thread_count.currentText(),
            "pack_layers": combo_actual_text(self.pack_layers),
            "pack_use_media_name": self.cb_pack_use_media_name.isChecked(),
            "pack_remove_used_media": self.cb_pack_remove_used_media.isChecked(),
            "media_pool": self.media_line.text(), "out_pack": self.out_pack_line.text(),
            "koi_paths": getattr(self, "koi_paths", {}) or {},
            TOOL_PATHS_CONFIG_KEY: getattr(self, "tool_paths", {}) or {},
            UPDATE_CHECK_CONFIG_KEY: normalize_update_check_config(getattr(self, "update_check_config", {})),
            forum_checkin.CHECKIN_CONFIG_KEY: forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {})),
        }
        config.update(getattr(self, "_ignored_legacy_config_fields", {}) or {})
        try:
            return self.write_config_file(config)
        except Exception as e:
            self.log(tr("shell.config.save_failed", error=e))
            return None

    def ensure_output_dirs(self, verbose=False):
        targets = [
            (self.out_line.text().strip(), tr("unpack.output.context")),
            (self.out_pack_line.text().strip(), tr("pack.output.context")),
        ]
        for path_text, label in targets:
            if not path_text:
                continue
            try:
                target = Path(path_text)
                existed_before = target.exists()
                target.mkdir(parents=True, exist_ok=True)
                if verbose and not existed_before:
                    self.log(tr("shell.path.created", label=label, path=target))
            except Exception as e:
                self.log(tr("shell.path.create_failed", label=label, path=path_text, error=e))

    def queue_paths(self, list_widget, want_dir=False):
        paths = []
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            data = item.data(Qt.UserRole) if item else ""
            if data == getattr(list_widget, "PLACEHOLDER_MARK", "__queue_placeholder__"):
                continue
            text = str(data or item.text()).strip()
            if not text or "⬇️" in text:
                continue
            path = Path(text)
            if want_dir and path.is_dir():
                paths.append(path)
            elif not want_dir and path.is_file():
                paths.append(path)
        return paths

    def clear_unpack_queue(self):
        removed_count = len(self.queue_paths(self.list_widget_unpack, want_dir=False))
        self.list_widget_unpack.clear_queue()
        self.log(tr("unpack.queue.cleared_manual", count=removed_count))
        self.reset_unpack_button_feedback()

    def clear_pack_queue(self):
        removed_count = len(self.queue_paths(self.list_widget_pack, want_dir=True))
        self.list_widget_pack.clear_queue()
        self.log(tr("pack.queue.cleared_manual", count=removed_count))
        self.reset_pack_button_feedback()

    def set_button_visual_state(self, button, state="default"):
        if hasattr(button, "setVisualState"):
            button.setVisualState(state)
        else:
            button.setProperty("visualState", state)
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()

    def set_action_button_feedback(self, button, message, state="default", icon=None, restore_ms=None, restore_text="", restore_icon=None):
        """在主操作按钮上显示最近任务状态。"""
        if not button:
            return
        button.setEnabled(True)
        button.setText(str(message or ""))
        button.setIcon(icon if icon is not None else QIcon())
        self.set_button_visual_state(button, state)
        if restore_ms and restore_text:
            expected_message = str(message or "")
            def restore_if_unchanged():
                if button.text() == expected_message:
                    button.setText(restore_text)
                    button.setIcon(restore_icon if restore_icon is not None else QIcon())
                    self.set_button_visual_state(button, "default")
            QTimer.singleShot(int(restore_ms), restore_if_unchanged)

    def reset_unpack_button_feedback(self):
        if hasattr(self, "btn_start_unpack"):
            self.btn_start_unpack.setText(tr("unpack.start"))
            self.btn_start_unpack.setIcon(getattr(self, "unpack_start_icon", QIcon()))
            self.set_button_visual_state(self.btn_start_unpack, "default")

    def reset_pack_button_feedback(self):
        if hasattr(self, "btn_start_pack"):
            self.btn_start_pack.setText(tr("pack.start"))
            self.btn_start_pack.setIcon(getattr(self, "pack_start_icon", QIcon()))
            self.set_button_visual_state(self.btn_start_pack, "default")

    def bind_action_feedback_reset_events(self):
        """用户修改输入后，把失败/提示态恢复成可执行默认态。"""
        if hasattr(self, "pw_text"):
            self.pw_text.textChanged.connect(self.reset_unpack_button_feedback)
        if hasattr(self, "list_widget_unpack"):
            self.list_widget_unpack.queueChanged.connect(self.reset_unpack_button_feedback)
        if hasattr(self, "unpack_image_key_line"):
            self.unpack_image_key_line.textChanged.connect(self.reset_unpack_button_feedback)
        for widget_name in (
            "cb_onion_encrypt", "cb_pack_export_plain_copy", "cb_pack_use_media_name", "cb_pack_remove_used_media", "pack_key_mode", "pack_pwd", "pack_image_key_line", "pack_format", "pack_level",
            "pack_vol", "pack_dict_size", "pack_method", "pack_word_size", "pack_solid_block",
            "pack_thread_count", "pack_layers", "media_line", "out_pack_line",
        ):
            widget = getattr(self, widget_name, None)
            if widget is None:
                continue
            if hasattr(widget, "textChanged"):
                widget.textChanged.connect(self.reset_pack_button_feedback)
            if hasattr(widget, "currentTextChanged"):
                widget.currentTextChanged.connect(self.reset_pack_button_feedback)
            if hasattr(widget, "toggled"):
                widget.toggled.connect(self.reset_pack_button_feedback)
        if hasattr(self, "list_widget_pack"):
            self.list_widget_pack.queueChanged.connect(self.reset_pack_button_feedback)
        if hasattr(self, "out_line"):
            self.out_line.textChanged.connect(self.reset_unpack_button_feedback)
        if hasattr(self, "cb_unpack_output_to_source"):
            self.cb_unpack_output_to_source.toggled.connect(self.reset_unpack_button_feedback)
        if hasattr(self, "cb_unpack_preserve_relative_paths"):
            self.cb_unpack_preserve_relative_paths.toggled.connect(self.reset_unpack_button_feedback)

    def apply_worker_result_to_button(self, mode, worker):
        status = getattr(worker, "result_status", "failed") or "failed"
        message = getattr(worker, "result_message", "") or tr(
            "task.result.unpack_failed" if mode == "unpack" else "task.result.pack_failed"
        )
        if mode == "unpack":
            button = self.btn_start_unpack
            default_text = tr("unpack.start")
            default_icon = self.unpack_start_icon
        else:
            button = self.btn_start_pack
            default_text = tr("pack.start")
            default_icon = self.pack_start_icon

        if status == "success":
            self.set_action_button_feedback(button, message, "success", QIcon(), 3000, default_text, default_icon)
        elif status == "partial":
            self.set_action_button_feedback(button, message, "partial", QIcon())
        else:
            self.set_action_button_feedback(button, message, "failed", QIcon())

    def set_task_progress(self, mode, value, message):
        bar = getattr(self, f"{mode}_progress_bar", None)
        label = getattr(self, f"{mode}_progress_label", None)
        try:
            value = max(0, min(100, int(value)))
        except Exception:
            value = 0
        message = str(message or tr("task.progress.processing"))
        state = getattr(self, "task_progress_states", {}).get(mode)
        if state is not None:
            now = time.monotonic()
            if state.get("message") != message:
                state["stage_started_at"] = now
                state["notified_thresholds"] = set()
            state["message"] = message
            state["value"] = value
            state["last_update_at"] = now
        if bar is not None:
            bar.setValue(value)
            if state is not None:
                elapsed = self.format_task_elapsed(time.monotonic() - state["started_at"])
                bar.setFormat(tr("task.progress.elapsed", value=value, elapsed=elapsed))
        if label is not None:
            prefix = tr("task.progress.unpack") if mode == "unpack" else tr("task.progress.pack")
            label.setText(tr("task.progress.label", prefix=prefix, message=message))

    @staticmethod
    def format_task_elapsed(seconds):
        total = max(0, int(seconds or 0))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def begin_task_progress_watch(self, mode):
        now = time.monotonic()
        if not hasattr(self, "task_progress_states"):
            self.task_progress_states = {}
        self.task_progress_states[mode] = {
            "started_at": now,
            "stage_started_at": now,
            "last_update_at": now,
            "message": tr("task.progress.preparing"),
            "value": 0,
            "notified_thresholds": set(),
        }

    def end_task_progress_watch(self, mode):
        states = getattr(self, "task_progress_states", {})
        states.pop(mode, None)
        bar = getattr(self, f"{mode}_progress_bar", None)
        if bar is not None:
            bar.setFormat("%p%")

    def update_task_progress_watch(self):
        now = time.monotonic()
        for mode, state in list(getattr(self, "task_progress_states", {}).items()):
            total_elapsed = now - state["started_at"]
            stage_elapsed = now - state["stage_started_at"]
            idle_elapsed = now - state["last_update_at"]
            value = int(state.get("value", 0) or 0)
            message = str(state.get("message") or tr("task.progress.processing"))
            total_text = self.format_task_elapsed(total_elapsed)
            stage_text = self.format_task_elapsed(stage_elapsed)
            bar = getattr(self, f"{mode}_progress_bar", None)
            label = getattr(self, f"{mode}_progress_label", None)
            prefix = tr("task.progress.unpack") if mode == "unpack" else tr("task.progress.pack")

            if bar is not None:
                bar.setFormat(tr("task.progress.elapsed", value=value, elapsed=total_text))

            suffix = ""
            if idle_elapsed >= 60:
                suffix = tr("task.progress.large_file", elapsed=stage_text)
                threshold = 60
            elif idle_elapsed >= 10:
                suffix = tr("task.progress.still_running", elapsed=stage_text)
                threshold = 10
            else:
                threshold = 0
            if label is not None:
                label.setText(tr("task.progress.label_with_suffix", prefix=prefix, message=message, suffix=suffix))

            notified = state.setdefault("notified_thresholds", set())
            if threshold and threshold not in notified:
                notified.add(threshold)
                if threshold == 60:
                    self.log(tr("task.progress.log_stalled", prefix=prefix, message=message, elapsed=stage_text))
                else:
                    self.log(tr("task.progress.log_running", prefix=prefix, message=message, elapsed=stage_text))

    def set_task_ui_busy(self, busy, mode=""):
        widget_names = (
            "pw_text", "out_line", "cb_unpack_output_to_source", "cb_unpack_preserve_relative_paths",
            "unpack_image_key_line", "btn_unpack_choose_image_key", "btn_unpack_clear_image_key",
            "list_widget_unpack", "btn_clear_unpack_queue", "cb_delete", "cb_keep", "cb_clear_unpack_queue_done",
            "btn_open_unpack_output_dir", "btn_start_unpack", "cb_onion_encrypt", "cb_pack_export_plain_copy", "cb_pack_use_media_name", "cb_pack_remove_used_media", "pack_key_mode", "pack_pwd",
            "pack_image_key_line", "btn_pack_choose_image_key", "btn_pack_clear_image_key", "pack_format", "pack_level",
            "pack_vol", "pack_dict_size", "pack_method", "pack_word_size", "pack_solid_block",
            "pack_thread_count", "pack_layers", "media_line",
            "list_widget_pack", "btn_clear_pack_queue", "btn_open_pack_output_dir", "out_pack_line", "btn_start_pack",
        )
        for name in widget_names:
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(not busy)
        cancel_unpack = getattr(self, "btn_cancel_unpack", None)
        if cancel_unpack is not None:
            cancel_unpack.setVisible(bool(busy and mode == "unpack"))
            cancel_unpack.setEnabled(bool(busy and mode == "unpack"))
        nav_names = (
            "btn_nav_unpack", "btn_nav_pack", "btn_nav_koi_manage", "btn_nav_koi_editor",
            "btn_nav_koi_share", "btn_nav_koi_zipmod", "btn_nav_mod_completion", "btn_nav_mod_upgrade", "btn_nav_plugin_manager",
            "btn_nav_koi_scene", "btn_nav_checkin", "btn_nav_log", "btn_nav_settings", "btn_nav_about",
        )
        allowed_while_busy = {"btn_nav_log"}
        if mode == "unpack":
            allowed_while_busy.add("btn_nav_unpack")
        elif mode == "pack":
            allowed_while_busy.add("btn_nav_pack")
        for name in nav_names:
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(not busy or name in allowed_while_busy)
        if not busy and hasattr(self, "pack_level"):
            sync_pack_compression_detail_options(self, combo_actual_text(self.pack_level))
        if not busy and hasattr(self, "cb_onion_encrypt") and hasattr(self, "pack_layers"):
            set_combo_disabled_display(self.pack_layers, self.cb_onion_encrypt.isChecked())
        if not busy and hasattr(self, "cb_onion_encrypt") and hasattr(self, "cb_pack_export_plain_copy"):
            self.cb_pack_export_plain_copy.setEnabled(True)
        if not busy:
            self.refresh_pack_key_mode_ui()
        if busy:
            if mode == "unpack" and hasattr(self, "btn_start_unpack"):
                self.btn_start_unpack.setEnabled(False)
            if mode == "pack" and hasattr(self, "btn_start_pack"):
                self.btn_start_pack.setEnabled(False)

    def closeEvent(self, event): 
        if (
            (hasattr(self, 'unpack_worker') and self.unpack_worker.isRunning())
            or (hasattr(self, 'pack_worker') and self.pack_worker.isRunning())
        ):
            QMessageBox.warning(self, tr("task.running.title"), tr("task.running.close_blocked"))
            event.ignore()
            return
        plugin_thread = getattr(self, "plugin_scan_thread", None)
        if plugin_thread is not None and plugin_thread.isRunning():
            worker = getattr(self, "plugin_scan_worker", None)
            if worker is not None:
                worker.cancel()
            if not getattr(self, "_plugin_scan_close_pending", False):
                self._plugin_scan_close_pending = True
                plugin_thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
            event.ignore()
            return
        cloud_thread = getattr(self, "plugin_cloud_thread", None)
        if cloud_thread is not None and cloud_thread.isRunning():
            worker = getattr(self, "plugin_cloud_worker", None)
            if worker is not None:
                worker.cancel()
            if not getattr(self, "_plugin_cloud_close_pending", False):
                self._plugin_cloud_close_pending = True
                cloud_thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
            event.ignore()
            return
        submission_thread = getattr(self, "plugin_submission_thread", None)
        if submission_thread is not None and submission_thread.isRunning():
            worker = getattr(self, "plugin_submission_worker", None)
            if worker is not None:
                worker.cancel()
            if not getattr(self, "_plugin_submission_close_pending", False):
                self._plugin_submission_close_pending = True
                submission_thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
            event.ignore()
            return
        requirement_thread = getattr(self, "plugin_requirement_thread", None)
        if requirement_thread is not None and requirement_thread.isRunning():
            worker = getattr(self, "plugin_requirement_worker", None)
            if worker is not None:
                worker.cancel()
            if not getattr(self, "_plugin_requirement_close_pending", False):
                self._plugin_requirement_close_pending = True
                requirement_thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
            event.ignore()
            return
        toggle_thread = getattr(self, "plugin_toggle_thread", None)
        if toggle_thread is not None and toggle_thread.isRunning():
            if not getattr(self, "_plugin_toggle_close_pending", False):
                self._plugin_toggle_close_pending = True
                toggle_thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
            event.ignore()
            return
        upgrade = getattr(self, "mod_upgrade_controller", None)
        if upgrade is not None and getattr(upgrade, "thread", None) is not None:
            thread = upgrade.thread
            upgrade.cancel()
            if thread.isRunning():
                if not getattr(self, "_mod_upgrade_close_pending", False):
                    self._mod_upgrade_close_pending = True
                    thread.finished.connect(lambda: QTimer.singleShot(0, self.close))
                event.ignore()
                return
        if hasattr(self, "plugin_submission_draft"):
            from ui.plugin_manager.submission_page import cleanup_plugin_submission
            cleanup_plugin_submission(self)
        self.save_config()
        event.accept()

    def check_environment_startup(self):
        if not self.winrar_path and not self.sz_path: 
            MissingToolDialog(self, tr("task.environment.no_compressor")).exec()

    def image_key_fingerprint(self, path_text):
        path = Path(str(path_text or "").strip())
        if not path.is_file():
            return ""
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
        except Exception:
            return ""
        return digest.hexdigest()

    def update_image_key_preview(self, line_edit, preview_label=None, fingerprint_label=None):
        path_text = line_edit.text().strip() if line_edit else ""
        path = Path(path_text) if path_text else None
        if preview_label is not None:
            preview_label.setText("")
            preview_label.setPixmap(QPixmap())
            if path and path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    preview_label.setPixmap(
                        pixmap.scaled(
                            preview_label.size(),
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    )
                else:
                    preview_label.setText("KEY")
            else:
                preview_label.setText("KEY")
        if fingerprint_label is not None:
            digest = self.image_key_fingerprint(path_text)
            fingerprint_label.setText(f"SHA256: {digest[:8]}" if digest else "SHA256: -")
            if path_text:
                fingerprint_label.setToolTip(str(path_text))

    def choose_image_key_file(self, line_edit, preview_label=None, fingerprint_label=None, label=None):
        label = label or tr("pack.image_key.label")
        old_path = line_edit.text().strip() if line_edit else ""
        start_dir = str(Path(old_path).parent) if old_path else os.getcwd()
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("shell.image_key.choose", label=label),
            start_dir,
            tr("shell.image_filter"),
        )
        if not path or line_edit is None:
            return
        new_path = str(Path(path))
        line_edit.setText(new_path)
        self.update_image_key_preview(line_edit, preview_label, fingerprint_label)
        self.apply_value_text_colors()
        self.log(tr("shell.setting.selected", label=label, value=new_path))
        if line_edit is getattr(self, "unpack_image_key_line", None):
            self.reset_unpack_button_feedback()
        else:
            self.reset_pack_button_feedback()

    def clear_image_key_file(self, line_edit, preview_label=None, fingerprint_label=None, label=None):
        label = label or tr("pack.image_key.label")
        if line_edit is None:
            return
        old_path = line_edit.text().strip()
        line_edit.clear()
        self.update_image_key_preview(line_edit, preview_label, fingerprint_label)
        self.log(tr("shell.setting.cleared", label=label, value=old_path or tr("common.not_set")))
        if line_edit is getattr(self, "unpack_image_key_line", None):
            self.reset_unpack_button_feedback()
        else:
            self.reset_pack_button_feedback()

    def refresh_pack_key_mode_ui(self):
        onion_enabled = bool(getattr(self, "cb_onion_encrypt", None) and self.cb_onion_encrypt.isChecked())
        key_mode = getattr(self, "pack_key_mode", None)
        mode_text = combo_actual_text(key_mode) if key_mode is not None else "password"
        set_combo_disabled_display(key_mode, not onion_enabled)
        set_combo_disabled_display(getattr(self, "pack_layers", None), onion_enabled)
        password = getattr(self, "pack_pwd", None)
        if password is not None:
            password_needed = (not onion_enabled) or mode_text in {"password", "image+password"}
            password.setEnabled(password_needed)
            if onion_enabled:
                if mode_text == "image":
                    password.setPlaceholderText(tr("pack.password.placeholder_image"))
                elif mode_text == "image+password":
                    password.setPlaceholderText(tr("pack.password.placeholder_image_password"))
                elif mode_text == "builtin":
                    password.setPlaceholderText(tr("pack.password.placeholder_builtin"))
                else:
                    password.setPlaceholderText(tr("pack.password.placeholder_onion"))
            else:
                password.setPlaceholderText(tr("pack.password.placeholder"))
        image_row = getattr(self, "pack_image_key_row", None)
        if image_row is not None:
            image_row.setVisible(onion_enabled and mode_text in {"image", "image+password"})

    def choose_dir(self, line_edit, label=None):
        label = label or tr("shell.path.directory")
        old_path = line_edit.text().strip()
        d = QFileDialog.getExistingDirectory(self, tr("shell.path.choose"), old_path if old_path else os.getcwd())
        if d:
            new_path = str(Path(d))
            if old_path and is_same_path(old_path, new_path):
                self.log(tr("shell.setting.unchanged", label=label, value=new_path))
            else:
                self.log(tr("shell.setting.changed", label=label, old=old_path or tr("common.not_set"), new=new_path))
            line_edit.setText(new_path)
            self.ensure_output_dirs(verbose=True)
            self.apply_value_text_colors()
            if line_edit is getattr(self, "out_line", None):
                self.reset_unpack_button_feedback()
            if line_edit in {getattr(self, "out_pack_line", None), getattr(self, "media_line", None)}:
                self.reset_pack_button_feedback()

    def open_path_in_explorer(self, path_text, label=None):
        """打开指定目录；不存在时只提示，不擅自创建非输出目录。"""
        label = label or tr("shell.path.directory")
        path_text = str(path_text or "").strip()
        if not path_text:
            QMessageBox.information(self, tr("shell.path.open_failed_title"), tr("shell.path.not_set", label=label))
            self.log(tr("shell.path.log_not_set", label=label))
            return
        target = Path(path_text)
        if not target.exists():
            QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.missing", label=label, path=target))
            self.log(tr("shell.path.log_missing", label=label, path=target))
            return
        if not target.is_dir():
            QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.not_directory", label=label, path=target))
            self.log(tr("shell.path.log_not_directory", label=label, path=target))
            return
        ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        if ok:
            self.log(tr("shell.path.log_opened", label=label, path=target))
        else:
            QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.system_rejected", label=label, path=target))
            self.log(tr("shell.path.log_rejected", label=label, path=target))

    def open_dir_from_line(self, line_edit, label=None, *, create_if_missing=None):
        """打开路径输入框对应的目录。

        输出目录如果不存在，会先尝试创建；素材池等普通目录不存在时，只提示不创建。
        """
        label = label or tr("shell.path.directory")
        if create_if_missing is None:
            create_if_missing = line_edit in {
                getattr(self, "out_line", None),
                getattr(self, "out_pack_line", None),
            }
        path_text = line_edit.text().strip() if line_edit else ""
        if not path_text:
            QMessageBox.information(self, tr("shell.path.open_failed_title"), tr("shell.path.not_set", label=label))
            self.log(tr("shell.path.log_not_set", label=label))
            return

        target = Path(path_text)
        if not target.exists():
            if create_if_missing:
                try:
                    target.mkdir(parents=True, exist_ok=True)
                    self.log(tr("shell.path.created", label=label, path=target))
                except Exception as e:
                    QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.missing_create_failed", label=label, path=target, error=e))
                    self.log(tr("shell.path.log_create_failed", label=label, path=target, error=e))
                    return
            else:
                QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.missing", label=label, path=target))
                self.log(tr("shell.path.log_missing", label=label, path=target))
                return

        if not target.is_dir():
            QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.not_directory", label=label, path=target))
            self.log(tr("shell.path.log_not_directory", label=label, path=target))
            return

        ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        if ok:
            self.log(tr("shell.path.log_opened", label=label, path=target))
        else:
            QMessageBox.warning(self, tr("shell.path.open_failed_title"), tr("shell.path.system_rejected", label=label, path=target))
            self.log(tr("shell.path.log_rejected", label=label, path=target))

    def log(self, message): 
        if not hasattr(self, "log_text") or self.log_text is None:
            return
        report_color = QColor(theme_color(getattr(self, "current_theme", None), "report_text"))
        fmt = QTextCharFormat()
        if report_color.isValid():
            fmt.setForeground(report_color)

        cursor = self.log_text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self.log_text.toPlainText():
            cursor.insertBlock()
        cursor.setCharFormat(fmt)
        cursor.insertText(str(message), fmt)
        self.log_text.setTextCursor(cursor)
        self.log_text.setCurrentCharFormat(fmt)
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def clear_log_text(self):
        """清空运行日志页内容。"""
        if hasattr(self, "log_text") and self.log_text is not None:
            self.log_text.clear()

    def start_unpacking(self):
        if hasattr(self, 'unpack_worker') and self.unpack_worker.isRunning():
            return
        self.refresh_compression_tool_paths()
        if not self.winrar_path and not self.sz_path:
            self.set_action_button_feedback(self.btn_start_unpack, tr("unpack.error.no_tool"), "blocked", QIcon(), 3000, tr("unpack.start"), self.unpack_start_icon)
            MissingToolDialog(self, tr("unpack.error.no_tool_dialog")).exec()
            return
        q = [str(p) for p in self.queue_paths(self.list_widget_unpack, want_dir=False)]
        if not q:
            self.set_action_button_feedback(self.btn_start_unpack, tr("unpack.error.no_files"), "blocked", QIcon(), 2500, tr("unpack.start"), self.unpack_start_icon)
            return
        pws = [p.strip() for p in self.pw_text.toPlainText().split('\n') if p.strip()]
        unpack_image_key = self.unpack_image_key_line.text().strip() if hasattr(self, "unpack_image_key_line") else ""
        output_to_source = self.cb_unpack_output_to_source.isChecked() if hasattr(self, "cb_unpack_output_to_source") else False
        preserve_relative_paths = (
            self.cb_unpack_preserve_relative_paths.isChecked()
            if hasattr(self, "cb_unpack_preserve_relative_paths")
            else True
        )
        relative_output_paths = (
            {}
            if output_to_source or not preserve_relative_paths
            else self.list_widget_unpack.folder_drop_relative_parent_map()
        )
        # 未输入密码时保持空列表，让 WinRAR 在遇到加密包时弹出密码输入窗口。
        self.ensure_output_dirs()
        self.begin_task_progress_watch("unpack")
        self.set_task_progress("unpack", 0, tr("unpack.progress.preparing"))
        self.set_task_progress("pack", 0, tr("task.progress.waiting"))
        self.set_task_ui_busy(True, "unpack")
        # 运行时隐藏 package-open 图标，只保留文字与沙漏动画，避免按钮视觉拥挤。
        self.set_button_visual_state(self.btn_start_unpack, "default")
        self.btn_start_unpack.setIcon(QIcon())
        self.btn_start_unpack.setEnabled(False)
        self.active_btn = self.btn_start_unpack
        self.anim_base_text = tr("unpack.progress.running")
        self.anim_frame = 0
        self.anim_timer.start(500)
        self.unpack_worker = UnpackWorker(
            self.winrar_path,
            q,
            self.out_line.text(),
            pws,
            self.cb_delete.isChecked(),
            self.cb_keep.isChecked(),
            self.sz_path,
            self.tool_environment_warnings,
            unpack_image_key,
            output_to_source,
            relative_output_paths,
        )
        self.unpack_worker.log_msg.connect(self.log)
        self.unpack_worker.progress_msg.connect(lambda value, message: self.set_task_progress("unpack", value, message))
        self.unpack_worker.finished_job.connect(self.on_unpack_finished)
        self.unpack_worker.start()

    def cancel_unpacking(self):
        worker = getattr(self, "unpack_worker", None)
        if worker is None or not worker.isRunning():
            return
        button = getattr(self, "btn_cancel_unpack", None)
        if button is not None:
            button.setEnabled(False)
        self.log(tr("unpack.cancel.requested"))
        request_cancel = getattr(worker, "request_cancel", None)
        if callable(request_cancel):
            request_cancel()

    def on_unpack_finished(self):
        self.anim_timer.stop()
        self.active_btn = None
        self.set_task_ui_busy(False, "unpack")
        self.btn_start_unpack.setEnabled(True)
        self.set_task_progress("unpack", 100, getattr(self.unpack_worker, "result_message", tr("unpack.progress.finished")))
        self.end_task_progress_watch("unpack")
        self.apply_worker_result_to_button("unpack", self.unpack_worker)
        if (
            getattr(self, "cb_clear_unpack_queue_done", None) is not None
            and self.cb_clear_unpack_queue_done.isChecked()
            and getattr(self.unpack_worker, "result_status", "") in {"success", "partial"}
        ):
            removed_count = len(self.queue_paths(self.list_widget_unpack, want_dir=False))
            self.list_widget_unpack.clear_queue()
            self.log(tr("unpack.queue.cleared", count=removed_count))

    def start_packing(self):
        if hasattr(self, 'pack_worker') and self.pack_worker.isRunning():
            return
        self.refresh_compression_tool_paths()
        if not self.sz_path:
            self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.no_7zip"), "blocked", QIcon(), 3000, tr("pack.start"), self.pack_start_icon)
            MissingToolDialog(self, tr("pack.error.no_7zip_dialog")).exec()
            return
        q = [str(p) for p in self.queue_paths(self.list_widget_pack, want_dir=True)]
        if not q:
            self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.no_folders"), "blocked", QIcon(), 2500, tr("pack.start"), self.pack_start_icon)
            return
        if not self.media_line.text():
            self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.no_media_pool"), "blocked", QIcon(), 2500, tr("pack.start"), self.pack_start_icon)
            return
        pack_password = self.pack_pwd.text().strip()
        pack_key_mode = combo_actual_text(self.pack_key_mode) if hasattr(self, "pack_key_mode") else "password"
        if self.cb_onion_encrypt.isChecked():
            if pack_key_mode in {"image", "image+password"}:
                if not getattr(self, "pack_image_key_line", None) or not self.pack_image_key_line.text().strip():
                    self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.select_image_key"), "blocked", QIcon(), 2500, tr("pack.start"), self.pack_start_icon)
                    return
                if not Path(self.pack_image_key_line.text().strip()).is_file():
                    self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.image_key_missing"), "blocked", QIcon(), 2500, tr("pack.start"), self.pack_start_icon)
                    return
            if pack_key_mode == "image+password" and not pack_password:
                self.set_action_button_feedback(self.btn_start_pack, tr("pack.error.password_required"), "blocked", QIcon(), 2500, tr("pack.start"), self.pack_start_icon)
                return
            if pack_key_mode == "image":
                pack_password = ""
            if pack_key_mode == "builtin":
                pack_password = ""
        self.ensure_output_dirs()
        self.begin_task_progress_watch("pack")
        self.set_task_progress("pack", 0, tr("pack.progress.preparing"))
        self.set_task_progress("unpack", 0, tr("task.progress.waiting"))
        self.set_task_ui_busy(True, "pack")
        # 运行时隐藏 package-closed 图标，只保留文字与沙漏动画，避免按钮视觉拥挤。
        self.set_button_visual_state(self.btn_start_pack, "default")
        self.btn_start_pack.setIcon(QIcon())
        self.btn_start_pack.setEnabled(False)
        self.active_btn = self.btn_start_pack
        self.anim_base_text = tr("pack.progress.running")
        self.anim_frame = 0
        self.anim_timer.start(500)
        self.pack_worker = PackWorker(
            self.sz_path,
            q,
            self.out_pack_line.text(),
            self.media_line.text(),
            pack_password,
            self.pack_vol.currentText(),
            combo_actual_text(self.pack_level),
            combo_actual_text(self.pack_dict_size),
            combo_actual_text(self.pack_method),
            combo_actual_text(self.pack_word_size),
            combo_actual_text(self.pack_solid_block),
            self.pack_thread_count.currentText(),
            combo_actual_text(self.pack_layers),
            self.cb_onion_encrypt.isChecked(),
            self.tool_environment_warnings,
            self.cb_pack_use_media_name.isChecked(),
            self.cb_pack_export_plain_copy.isChecked(),
            pack_key_mode,
            self.pack_image_key_line.text().strip() if hasattr(self, "pack_image_key_line") else "",
            self.cb_pack_remove_used_media.isChecked(),
        )
        self.pack_worker.log_msg.connect(self.log)
        self.pack_worker.progress_msg.connect(lambda value, message: self.set_task_progress("pack", value, message))
        self.pack_worker.finished_job.connect(self.on_pack_finished)
        self.pack_worker.start()

    def on_pack_finished(self): 
        self.anim_timer.stop()
        self.active_btn = None
        self.set_task_ui_busy(False, "pack")
        self.btn_start_pack.setEnabled(True)
        self.set_task_progress("pack", 100, getattr(self.pack_worker, "result_message", tr("pack.progress.finished")))
        self.end_task_progress_watch("pack")
        self.apply_worker_result_to_button("pack", self.pack_worker)
