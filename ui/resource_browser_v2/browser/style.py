# 卡片浏览器样式 mixin：根据主题生成卡片、侧栏和滚动条样式。
from __future__ import annotations

from dataclasses import replace

from ui.themes import (
    LoadedTheme,
    apply_background_transparency,
    background_is_active,
    default_theme,
    theme_color,
    theme_font,
    theme_shape,
)
from ui.floating_scrollbars import RoundedOverlayScrollBar


# 这个函数块负责处理rgba，服务浏览器网格、侧栏或详情的当前运行路径。
def _rgba(color: str, alpha: float) -> str:
    text = str(color or "").strip()
    if text.startswith("#"):
        raw = text[1:]
        if len(raw) == 3:
            raw = "".join(ch * 2 for ch in raw)
        if len(raw) == 6:
            try:
                r = int(raw[0:2], 16)
                g = int(raw[2:4], 16)
                b = int(raw[4:6], 16)
            except ValueError:
                return text
            return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.3f})"
    return text


# 这个类块封装资源浏览器样式Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserStyleMixin:
    # 这个函数块负责处理theme，服务浏览器网格、侧栏或详情的当前运行路径。
    def _theme(self):
        owner = getattr(self, "owner_window", None)
        return getattr(owner, "current_theme", None) or default_theme()

    # 这个函数块负责处理theme用于资源浏览器styles，服务浏览器网格、侧栏或详情的当前运行路径。
    def _theme_for_resource_browser_styles(self, theme):
        if isinstance(theme, LoadedTheme):
            owner = getattr(self, "owner_window", None)
            current_background = None
            if owner is not None:
                getter = getattr(owner, "current_page_background", None)
                if callable(getter):
                    current_background = getter()
            background = current_background if isinstance(current_background, dict) else theme.background
            if not background_is_active(background):
                return theme
            return replace(
                theme,
                colors=apply_background_transparency(theme.colors, background),
            )
        return theme

    # 这个函数块负责应用树themeproperties结果，把后台数据转换为当前 UI 状态。
    def _apply_tree_theme_properties(self, theme) -> None:
        tree = getattr(self, "category_tree", None)
        if tree is None:
            return
        properties = {
            "rb_section_text": theme_color(theme, "text_soft"),
            "rb_section_action": theme_color(theme, "accent_soft"),
            "rb_section_action_hover": theme_color(theme, "accent"),
            "rb_selected_bg": theme_color(theme, "resource_browser_selected_bg"),
            "rb_selected_text": theme_color(theme, "resource_browser_selected_text"),
            "rb_hover_bg": theme_color(theme, "nav_bg_hover"),
            "rb_drop_bg": theme_color(theme, "combo_selected_bg"),
            "rb_drop_border": theme_color(theme, "accent"),
            "rb_tree_line": theme_color(theme, "panel_border"),
            "rb_arrow": theme_color(theme, "text_muted"),
            "rb_icon": theme_color(theme, "text_muted"),
            "rb_folder_icon": theme_color(theme, "text_muted"),
            "rb_favorite_icon": theme_color(theme, "warning"),
            "rb_favorite_badge_bg": theme_color(theme, "warning"),
            "rb_favorite_badge_border": theme_color(theme, "text_value"),
            "rb_text": theme_color(theme, "text_soft"),
            "rb_count": theme_color(theme, "text_dim"),
            "rb_selected_count": theme_color(theme, "resource_browser_selected_count"),
            "rb_custom_selected_outline": theme_color(theme, "resource_browser_selected_outline"),
        }
        for name, value in properties.items():
            tree.setProperty(name, value)
        try:
            tree.viewport().update()
        except RuntimeError:
            pass

    # 这个函数块负责应用widgetthemeproperties结果，把后台数据转换为当前 UI 状态。
    def _apply_widget_theme_properties(self, theme) -> None:
        theme = self._theme_for_resource_browser_styles(theme)
        properties = {
            "rb_card_title_text": theme_color(theme, "text_strong"),
            "rb_card_selected_title_bg": theme_color(theme, "resource_browser_selected_bg"),
            "rb_card_selected_title_text": theme_color(theme, "resource_browser_selected_text"),
            "rb_card_thumb_bg": theme_color(theme, "page_bg"),
            "rb_card_thumb_border": theme_color(theme, "resource_browser_thumb_border"),
            "rb_card_thumb_hover_border": theme_color(theme, "resource_browser_thumb_hover_border"),
            "rb_card_thumb_selected_border": theme_color(theme, "resource_browser_thumb_selected_border"),
            "rb_card_selected_outline": theme_color(theme, "resource_browser_thumb_selected_border"),
            "rb_stack_frame_bg": theme_color(theme, "panel_bg"),
            "rb_stack_frame_border": theme_color(theme, "panel_border"),
            "rb_stack_accent": theme_color(theme, "accent"),
            "rb_stack_badge_bg": theme_color(theme, "accent"),
            "rb_stack_badge_text": theme_color(theme, "primary_button_text"),
            "rb_preview_bg": theme_color(theme, "page_bg"),
            "rb_duplicate_keep_bg": theme_color(theme, "success"),
            "rb_duplicate_keep_text": theme_color(theme, "primary_button_text"),
            "rb_duplicate_keep_border": theme_color(theme, "success"),
            "rb_duplicate_delete_bg": theme_color(theme, "danger"),
            "rb_duplicate_delete_text": theme_color(theme, "resource_browser_selected_text"),
            "rb_duplicate_delete_border": theme_color(theme, "danger"),
        }
        targets = [self]
        root = self.centralWidget()
        if root is not None:
            targets.append(root)
        for target in targets:
            for name, value in properties.items():
                target.setProperty(name, value)

    # 这个函数块负责处理previewbackground颜色，服务浏览器网格、侧栏或详情的当前运行路径。
    def _preview_background_color(self) -> str:
        root = self.centralWidget()
        for target in (root, self):
            if target is None:
                continue
            try:
                value = str(target.property("rb_preview_bg") or "").strip()
            except RuntimeError:
                value = ""
            if value:
                return value
        theme_getter = getattr(self, "_theme", None)
        theme = theme_getter() if callable(theme_getter) else default_theme()
        return theme_color(theme, "panel_bg")

    # 这个函数块负责处理themeoverridestylesheet，服务浏览器网格、侧栏或详情的当前运行路径。
    def _theme_override_stylesheet(self, theme, browser_bg: str) -> str:
        theme = self._theme_for_resource_browser_styles(theme)
        page_bg = browser_bg if self._embedded else theme_color(theme, "app_bg")
        thumb_border = theme_color(theme, "resource_browser_thumb_border")
        thumb_hover_border = theme_color(theme, "resource_browser_thumb_hover_border")
        thumb_selected_border = theme_color(theme, "resource_browser_thumb_selected_border")
        return f"""
            QWidget#ResourceBrowserRoot {{
                background-color: {page_bg};
                color: {theme_color(theme, "text")};
                border-color: {theme_color(theme, "window_border")};
                font-family: '{theme_font(theme, "family")}';
                font-size: {theme_font(theme, "size_base")}px;
            }}
            QFrame#ResourceBrowserChrome {{
                background-color: {theme_color(theme, "titlebar_bg")};
                border-bottom-color: {theme_color(theme, "titlebar_border")};
            }}
            QWidget#ResourceBrowserBody,
            QSplitter#ResourceBrowserMainSplitter,
            QWidget#ResourceBrowserMiddle,
            QWidget#ResourceBrowserMiddleContent,
            QWidget#ResourceBrowserGridHost,
            QScrollArea#ResourceBrowserScroll,
            QScrollArea#ResourceBrowserDetailScroll,
            QScrollArea#ResourceBrowserScroll > QWidget,
            QScrollArea#ResourceBrowserScroll > QWidget > QWidget,
            QScrollArea#ResourceBrowserDetailScroll > QWidget,
            QScrollArea#ResourceBrowserDetailScroll > QWidget > QWidget {{
                background-color: {page_bg};
                color: {theme_color(theme, "text")};
            }}
            QSplitter#ResourceBrowserMainSplitter::handle:horizontal {{
                background-color: transparent;
                margin: 0px;
            }}
            QSplitter#ResourceBrowserMainSplitter::handle:horizontal:hover {{
                background-color: transparent;
                border-left: 1px solid {theme_color(theme, "accent")};
            }}
            QTreeView#ResourceBrowserSidebar {{
                background-color: {page_bg};
                border-right: 1px solid {theme_color(theme, "panel_border")};
                color: {theme_color(theme, "text_soft")};
            }}
            QWidget#ResourceBrowserDetail {{
                background-color: {page_bg};
                border-left: 1px solid {theme_color(theme, "panel_border")};
            }}
            QLabel#ResourceBrowserChromeTitle,
            QLabel#ResourceBrowserTitle,
            QLabel#ResourceBrowserCardTitle,
            QLineEdit#ResourceBrowserDetailTitle,
            QLabel#ResourceBrowserDetailKey,
            QLabel#ResourceBrowserTagGroupTitle,
            QLabel#ResourceBrowserTagManagerTitle {{
                color: {theme_color(theme, "text_title")};
            }}
            QLabel#ResourceBrowserHint,
            QLabel#ResourceBrowserCardSub,
            QLabel#ResourceBrowserCardSize,
            QLabel#ResourceBrowserDetailText,
            QLabel#ResourceBrowserDetailValue,
            QLabel#ResourceBrowserEmptyTags,
            QLabel#ResourceBrowserTagPickerFooter,
            QLabel#ResourceBrowserTagPickerEmpty,
            QLabel#ResourceBrowserTagManagerHint,
            QPushButton#ResourceBrowserTagGroupDescription {{
                color: {theme_color(theme, "text_muted")};
            }}
            QLabel#ResourceBrowserToolbarIcon,
            QPushButton#ResourceBrowserChromeIconButton,
            QPushButton#ResourceBrowserWindowButton,
            QPushButton#ResourceBrowserCloseButton {{
                color: {theme_color(theme, "titlebar_button")};
            }}
            QPushButton#ResourceBrowserChromeIconButton:hover,
            QPushButton#ResourceBrowserWindowButton:hover,
            QPushButton#ResourceBrowserThumbButton:hover {{
                background-color: {theme_color(theme, "titlebar_button_hover_bg")};
                color: {theme_color(theme, "text_strong")};
            }}
            QPushButton#ResourceBrowserThumbButton,
            QLabel#ResourceBrowserThumbMark,
            QLabel#ResourceBrowserToolbarIconMuted {{
                color: {theme_color(theme, "text_dim")};
            }}
            QLineEdit#ResourceBrowserSearch,
            QLineEdit#ResourceBrowserDetailTitle,
            QLineEdit#ResourceBrowserTagInput,
            QLineEdit#ResourceBrowserTagPickerSearch,
            QLineEdit#ResourceBrowserTagManagerSearch,
            QLineEdit#ResourceBrowserTagGroupPickerSearch {{
                background-color: {theme_color(theme, "field_bg")};
                color: {theme_color(theme, "text_value")};
                border: 1px solid {theme_color(theme, "field_border")};
                selection-background-color: {theme_color(theme, "selection_bg")};
                selection-color: {theme_color(theme, "selection_text")};
            }}
            QLineEdit#ResourceBrowserSearch:hover,
            QLineEdit#ResourceBrowserDetailTitle:hover,
            QLineEdit#ResourceBrowserTagInput:hover,
            QLineEdit#ResourceBrowserTagManagerSearch:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QLineEdit#ResourceBrowserSearch:focus,
            QLineEdit#ResourceBrowserDetailTitle:focus,
            QLineEdit#ResourceBrowserTagInput:focus,
            QLineEdit#ResourceBrowserTagPickerSearch:focus,
            QLineEdit#ResourceBrowserTagManagerSearch:focus,
            QLineEdit#ResourceBrowserTagGroupPickerSearch:focus {{
                background-color: {theme_color(theme, "field_focus_bg")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QFrame#ResourceBrowserDetailSeparator,
            QFrame#ResourceBrowserTagGroupSeparator,
            QFrame#ResourceBrowserTagGroupPickerSeparator {{
                background-color: {theme_color(theme, "panel_border")};
            }}
            QLabel#ResourceBrowserDetailSection,
            QLabel#ResourceBrowserTagPickerSection,
            QLabel#ResourceBrowserTagManagerSection,
            QLabel#ResourceBrowserTagManagerSectionInline,
            QLabel#ResourceBrowserTagManagerGroup,
            QLabel#ResourceBrowserTagGroupPickerSection {{
                color: {theme_color(theme, "text_soft")};
            }}
            QFrame#ResourceBrowserTagPickerPopup,
            QFrame#ResourceBrowserTagGroupPickerPopup,
            QMenu#ResourceBrowserTagContextMenu {{
                background-color: {theme_color(theme, "dialog_bg")};
                color: {theme_color(theme, "dialog_text")};
                border: 1px solid {theme_color(theme, "dialog_border")};
            }}
            QWidget#ResourceBrowserTagPickerHeader {{
                border-bottom-color: {theme_color(theme, "dialog_border")};
            }}
            QPushButton#ResourceBrowserTagPickerIconButton,
            QPushButton#ResourceBrowserTagPickerRow,
            QPushButton#ResourceBrowserTagManagerNavRow,
            QPushButton#ResourceBrowserTagManagerGroupRow,
            QPushButton#ResourceBrowserTagManagerTagRow,
            QPushButton#ResourceBrowserTagGroupPickerRow {{
                background-color: transparent;
                color: {theme_color(theme, "text_soft")};
            }}
            QPushButton#ResourceBrowserTagPickerIconButton:hover,
            QPushButton#ResourceBrowserTagPickerRow:hover,
            QPushButton#ResourceBrowserTagManagerNavRow:hover,
            QPushButton#ResourceBrowserTagManagerGroupRow:hover,
            QPushButton#ResourceBrowserTagManagerTagRow:hover,
            QPushButton#ResourceBrowserTagGroupDescription:hover,
            QPushButton#ResourceBrowserTagGroupPickerRow:hover,
            QMenu#ResourceBrowserTagContextMenu::item:selected {{
                background-color: {theme_color(theme, "nav_bg_hover")};
                color: {theme_color(theme, "text_strong")};
            }}
            QPushButton#ResourceBrowserTagPickerRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerNavRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerGroupRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerTagRow[selected="true"],
            QPushButton#ResourceBrowserTagGroupPickerRow[selected="true"] {{
                background-color: {theme_color(theme, "resource_browser_selected_bg")};
                color: {theme_color(theme, "resource_browser_selected_text")};
            }}
            QPushButton#ResourceBrowserTagPickerRow[create="true"],
            QPushButton#ResourceBrowserTagChip,
            QFrame#ResourceBrowserTagRow {{
                background-color: {theme_color(theme, "field_bg_alt")};
                color: {theme_color(theme, "text_soft")};
                border: 1px solid {theme_color(theme, "panel_border")};
            }}
            QPushButton#ResourceBrowserTagChip:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QPushButton#ResourceBrowserInlineAddButton,
            QPushButton#ResourceBrowserEmptyTagAddButton {{
                color: {theme_color(theme, "accent_soft")};
            }}
            QPushButton#ResourceBrowserInlineAddButton:hover,
            QPushButton#ResourceBrowserEmptyTagAddButton:hover,
            QPushButton#ResourceBrowserInlineAddButton[wide="true"],
            QPushButton#ResourceBrowserInlineAddButton[wide="true"]:hover,
            QPushButton#ResourceBrowserTagManagerAddButton,
            QPushButton#ResourceBrowserTagManagerAddButton:hover {{
                background-color: {theme_color(theme, "button_bg")};
                color: {theme_color(theme, "button_text")};
            }}
            QSlider#ResourceBrowserThumbSlider::groove:horizontal,
            QSlider#ResourceBrowserThumbSlider::add-page:horizontal {{
                background: {_rgba(theme_color(theme, "slider_track"), 0.165)};
                height: 3px;
                border-radius: {theme_shape(theme, "radius_slider_track")}px;
            }}
            QSlider#ResourceBrowserThumbSlider::sub-page:horizontal {{
                background: {_rgba(theme_color(theme, "slider_fill"), 0.420)};
                height: 3px;
                border-radius: {theme_shape(theme, "radius_slider_track")}px;
            }}
            QSlider#ResourceBrowserThumbSlider::handle:horizontal {{
                background: {_rgba(theme_color(theme, "slider_handle"), 0.824)};
                border: 1px solid {_rgba(theme_color(theme, "slider_handle_border"), 0.780)};
                width: 12px;
                height: 12px;
                margin: -5px 0px;
                border-radius: {theme_shape(theme, "radius_slider_handle")}px;
            }}
            QSlider#ResourceBrowserThumbSlider::handle:horizontal:hover {{
                background: {_rgba(theme_color(theme, "slider_handle_hover"), 0.920)};
            }}
            QScrollBar#ResourceBrowserFloatingScrollBar:vertical {{
                background: transparent;
                border: none;
                width: 8px;
                margin: 0px;
                qproperty-handleColor: {theme_color(theme, "scrollbar_handle")};
                qproperty-handleHoverColor: {theme_color(theme, "accent_hover")};
                qproperty-handleRadius: {theme_shape(theme, "radius_scrollbar")};
                qproperty-minimumHandleLength: 36;
            }}
            QScrollBar#ResourceBrowserFloatingScrollBar::add-line,
            QScrollBar#ResourceBrowserFloatingScrollBar::sub-line {{
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }}
            QScrollBar#ResourceBrowserFloatingScrollBar::add-page,
            QScrollBar#ResourceBrowserFloatingScrollBar::sub-page {{
                background: transparent;
            }}
            QFrame#ResourceBrowserDuplicateBar {{
                background-color: {_rgba(theme_color(theme, "panel_bg"), 0.720)};
                border: 1px solid {theme_color(theme, "panel_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
            }}
            QLabel#ResourceBrowserDuplicateLabel {{
                color: {theme_color(theme, "text_strong")};
                font-weight: 700;
            }}
            QFrame#ResourceBrowserScanProgress {{
                background-color: {theme_color(theme, "panel_bg")};
                border-top: 1px solid {theme_color(theme, "panel_border")};
            }}
            QProgressBar#ResourceBrowserScanProgressBar {{
                background-color: {theme_color(theme, "progress_bg")};
                color: {theme_color(theme, "progress_text")};
                border: 1px solid {theme_color(theme, "panel_border")};
            }}
            QProgressBar#ResourceBrowserScanProgressBar::chunk {{
                background-color: {theme_color(theme, "progress_fill")};
            }}
            QLabel#ResourceBrowserScanProgressLabel {{
                color: {theme_color(theme, "text_strong")};
            }}
            QPushButton#ResourceBrowserScanCancelButton {{
                color: {theme_color(theme, "text_soft")};
            }}
            QPushButton#ResourceBrowserScanCancelButton:hover {{
                background-color: {theme_color(theme, "nav_bg_hover")};
                color: {theme_color(theme, "text_strong")};
            }}
            QPushButton,
            QPushButton#ResourceBrowserActionButton,
            QPushButton#ResourceBrowserSortButton,
            QPushButton#ResourceBrowserDetailActionButton,
            QPushButton#ResourceBrowserUserDataButton {{
                background-color: {theme_color(theme, "button_bg")};
                color: {theme_color(theme, "button_text")};
                border: 1px solid {theme_color(theme, "button_border")};
                border-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QPushButton:hover,
            QPushButton#ResourceBrowserActionButton:hover,
            QPushButton#ResourceBrowserSortButton:hover,
            QPushButton#ResourceBrowserDetailActionButton:hover,
            QPushButton#ResourceBrowserUserDataButton:hover {{
                background-color: {theme_color(theme, "button_bg_hover")};
                color: {theme_color(theme, "button_hover_text")};
                border-color: {theme_color(theme, "button_border_hover")};
            }}
            QPushButton#ResourceBrowserActionButton:checked {{
                background-color: {theme_color(theme, "button_bg_pressed")};
                color: {theme_color(theme, "button_pressed_text")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QPushButton:pressed,
            QPushButton#ResourceBrowserActionButton:pressed,
            QPushButton#ResourceBrowserSortButton:pressed,
            QPushButton#ResourceBrowserDetailActionButton:pressed,
            QPushButton#ResourceBrowserUserDataButton:pressed {{
                background-color: {theme_color(theme, "button_bg_pressed")};
                color: {theme_color(theme, "button_pressed_text")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QPushButton:disabled,
            QPushButton#ResourceBrowserActionButton:disabled,
            QPushButton#ResourceBrowserSortButton:disabled,
            QPushButton#ResourceBrowserDetailActionButton:disabled {{
                background-color: {theme_color(theme, "button_disabled_bg")};
                color: {theme_color(theme, "button_disabled_text")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QFrame#ResourceBrowserCard:hover {{
                background-color: {theme_color(theme, "queue_bg_deep")};
            }}
            QFrame#ResourceBrowserCard:hover QLabel#ResourceBrowserThumb {{
                border: 2px solid {thumb_hover_border};
            }}
            QLabel#ResourceBrowserThumb,
            QLabel#ResourceBrowserDetailPreview {{
                background-color: {theme_color(theme, "page_bg")};
                color: {theme_color(theme, "accent")};
            }}
            QLabel#ResourceBrowserThumb {{
                border: 2px solid {thumb_border};
            }}
            QLabel#ResourceBrowserDetailPreview {{
                border: 1px solid {theme_color(theme, "panel_border")};
            }}
            QLabel#ResourceBrowserThumb[selected="true"] {{
                background-color: {theme_color(theme, "resource_browser_selected_bg")};
                border: 2px solid {thumb_selected_border};
            }}
            QLabel#ResourceBrowserDetailPreview {{
                border-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QWidget#ResourceBrowserTagManager,
            QWidget#ResourceBrowserTagManagerHost,
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel,
            QWidget#ResourceBrowserTagManagerList,
            QWidget#ResourceBrowserTagManagerGroupGrid,
            QTreeView#ResourceBrowserTagManagerTree,
            QScrollArea#ResourceBrowserTagManagerListScroll,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget > QWidget {{
                background-color: {page_bg};
                color: {theme_color(theme, "text")};
            }}
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel {{
                border-right: 1px solid {theme_color(theme, "panel_border")};
            }}
        """

    # 这个函数块负责应用样式结果，把后台数据转换为当前 UI 状态。
    def _apply_style(self) -> None:
        theme = self._theme_for_resource_browser_styles(self._theme())
        root_border = "none" if self._embedded else "1px solid #292c36"
        root_radius = "0px" if self._embedded else "12px"
        root_bottom_right_radius = "16px" if self._embedded else root_radius
        browser_bg = "transparent" if self._embedded else "#14151b"
        base_style = (
        """
            QWidget#ResourceBrowserRoot {
                background-color: __BROWSER_BG__;
                color: #f8f8f2;
                border: __ROOT_BORDER__;
                border-radius: __ROOT_RADIUS__;
                border-bottom-right-radius: __ROOT_BOTTOM_RIGHT_RADIUS__;
                font-family: 'Microsoft YaHei';
                font-size: 12px;
            }
            QFrame#ResourceBrowserChrome {
                background-color: __BROWSER_BG__;
                border-bottom: 1px solid #242733;
            }
            QWidget#ResourceBrowserBody {
                background-color: __BROWSER_BG__;
            }
            QSplitter#ResourceBrowserMainSplitter {
                background-color: __BROWSER_BG__;
            }
            QSplitter#ResourceBrowserMainSplitter::handle:horizontal {
                background-color: transparent;
                margin: 0px;
            }
            QSplitter#ResourceBrowserMainSplitter::handle:horizontal:hover {
                background-color: transparent;
                border-left: 1px solid #5d9cec;
            }
            QLabel#ResourceBrowserChromeTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QFrame#ResourceBrowserChromeSeparator {
                background-color: #292c36;
                border: none;
            }
            QPushButton#ResourceBrowserChromeIconButton,
            QPushButton#ResourceBrowserWindowButton,
            QPushButton#ResourceBrowserCloseButton {
                background-color: transparent;
                color: #f8f8f2;
                border: none;
                border-radius: 6px;
                padding: 0px;
                font-size: 17px;
                font-weight: 500;
            }
            QPushButton#ResourceBrowserChromeIconButton:hover,
            QPushButton#ResourceBrowserWindowButton:hover {
                background-color: #252832;
            }
            QPushButton#ResourceBrowserThumbButton {
                background-color: transparent;
                color: #9aa2bd;
                border: none;
                border-radius: 12px;
                padding: 0px;
                font-size: 16px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserThumbButton:hover {
                background-color: #252832;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserUserDataButton {
                background-color: #3a3d52;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserUserDataButton:hover {
                background-color: #454961;
                color: #ffffff;
            }
            QPushButton#ResourceBrowserUserDataButton:pressed {
                background-color: #303348;
            }
            QPushButton#ResourceBrowserCloseButton:hover {
                background-color: #c43d4b;
                color: #ffffff;
            }
            QTreeView#ResourceBrowserSidebar {
                background-color: __BROWSER_BG__;
                border: none;
                border-right: 1px solid #242733;
                color: #dfe1e8;
                padding: 8px 6px;
                outline: 0;
                font-size: 12px;
                font-weight: 700;
            }
            QTreeView#ResourceBrowserSidebar::item {
                border: none;
                padding: 0px;
            }
            QTreeView#ResourceBrowserSidebar::branch {
                background: transparent;
            }
            QWidget#ResourceBrowserMiddle {
                background-color: __BROWSER_BG__;
            }
            QWidget#ResourceBrowserGridHost {
                background-color: __BROWSER_BG__;
            }
            QLabel#ResourceBrowserToolbarIcon {
                color: #f8f8f2;
                font-size: 22px;
                font-weight: 400;
            }
            QLabel#ResourceBrowserToolbarIconMuted {
                color: #555a66;
                font-size: 22px;
                font-weight: 400;
            }
            QLabel#ResourceBrowserTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QToolTip {
                color: #f8f8f2;
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 6px;
                padding: 6px 8px;
            }
            QLabel#ResourceBrowserThumbMark {
                color: #5f6470;
                font-size: 15px;
                font-weight: 700;
            }
            QLineEdit#ResourceBrowserSearch {
                background-color: #171820;
                color: #f8f8f2;
                border: 1px solid #292c36;
                border-radius: 8px;
                padding: 6px 10px;
                selection-background-color: #4f7ac4;
            }
            QLineEdit#ResourceBrowserSearch:focus {
                border-color: #5d9cec;
            }
            QLineEdit#ResourceBrowserDetailTitle {
                background-color: #15161d;
                border: 1px solid #282b35;
                border-radius: 8px;
                color: #f8f8f2;
                font-weight: 800;
                padding: 8px 10px;
                selection-background-color: #2f8cff;
                selection-color: #ffffff;
            }
            QLineEdit#ResourceBrowserDetailTitle:focus {
                border-color: #6272a4;
            }
            QLineEdit#ResourceBrowserTagInput {
                background-color: #15161d;
                color: #f8f8f2;
                border: 1px solid #282b35;
                border-radius: 8px;
                padding: 4px 8px;
                selection-background-color: #2f8cff;
            }
            QLineEdit#ResourceBrowserTagInput:focus {
                border-color: #6272a4;
            }
            QFrame#ResourceBrowserDetailSeparator {
                background-color: #2c2f39;
                border: none;
                max-height: 1px;
            }
            QLabel#ResourceBrowserDetailSection {
                color: #aeb4c6;
                font-weight: 800;
            }
            QWidget#ResourceBrowserTagRowInline {
                background: transparent;
            }
            QPushButton#ResourceBrowserTagChip {
                background-color: #30323b;
                color: #f4f4f5;
                border: 1px solid #50535f;
                border-radius: 7px;
                padding: 4px 9px;
                font-weight: 700;
                text-align: left;
            }
            QPushButton#ResourceBrowserTagChip:hover {
                background-color: #383b46;
                border-color: #6a6f80;
            }
            QPushButton#ResourceBrowserInlineAddButton {
                background-color: transparent;
                color: #8f96aa;
                border: none;
                border-radius: 8px;
                padding: 0px 6px;
                font-size: 20px;
                font-weight: 400;
            }
            QPushButton#ResourceBrowserInlineAddButton:hover {
                color: #f4f4f5;
                background-color: #2b2d35;
            }
            QPushButton#ResourceBrowserInlineAddButton[wide="true"] {
                background-color: #2b2d35;
                color: #f4f4f5;
                font-size: 14px;
                font-weight: 800;
                padding: 0px 9px;
            }
            QPushButton#ResourceBrowserInlineAddButton[wide="true"]:hover {
                background-color: #343742;
            }
            QWidget#ResourceBrowserEmptyTagRow {
                background-color: transparent;
            }
            QPushButton#ResourceBrowserEmptyTagAddButton {
                background-color: transparent;
                color: #9ba4bd;
                border: none;
                border-radius: 6px;
                font-size: 22px;
                font-weight: 400;
                padding: 0px;
            }
            QPushButton#ResourceBrowserEmptyTagAddButton:hover {
                color: #f4f4f5;
                background-color: #2b2d35;
            }
            QFrame#ResourceBrowserTagPickerPopup {
                background-color: #121319;
                border: 1px solid #2c2f39;
                border-radius: 10px;
            }
            QWidget#ResourceBrowserTagPickerHeader {
                background-color: transparent;
                border-bottom: 1px solid #2c2f38;
            }
            QLineEdit#ResourceBrowserTagPickerSearch {
                background-color: transparent;
                color: #f4f4f5;
                border: none;
                padding: 7px 4px;
                font-size: 15px;
                font-weight: 700;
                selection-background-color: #2f8cff;
            }
            QPushButton#ResourceBrowserTagPickerIconButton {
                background-color: transparent;
                color: #d5d8e0;
                border: none;
                border-radius: 7px;
                font-size: 15px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagPickerIconButton:hover {
                background-color: #2a2c34;
                color: #ffffff;
            }
            QScrollArea#ResourceBrowserTagPickerScroll,
            QWidget#ResourceBrowserTagPickerList {
                background-color: transparent;
                border: none;
            }
            QLabel#ResourceBrowserTagPickerSection {
                color: #9fa5b6;
                font-size: 14px;
                font-weight: 900;
                padding: 10px 4px 4px 4px;
            }
            QLabel#ResourceBrowserTagPickerEmpty {
                color: #858b9e;
                font-weight: 700;
                padding: 8px 6px;
            }
            QPushButton#ResourceBrowserTagPickerRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 7px;
                padding: 7px 10px;
                text-align: left;
                font-size: 14px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagPickerRow:hover {
                background-color: #22252d;
            }
            QPushButton#ResourceBrowserTagPickerRow[selected="true"] {
                background-color: #253b59;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserTagPickerRow[create="true"] {
                background-color: #282a31;
                border: 1px solid #4b4f5b;
                color: #f8f8f2;
            }
            QLabel#ResourceBrowserTagPickerFooter {
                color: #8f96aa;
                padding: 4px 8px 8px 8px;
            }
            QLabel#ResourceBrowserEmptyTags {
                color: #8f96aa;
                font-weight: 700;
            }
            QWidget#ResourceBrowserTagManager {
                background-color: #111218;
            }
            QWidget#ResourceBrowserTagManagerHost,
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel,
            QWidget#ResourceBrowserTagManagerList,
            QWidget#ResourceBrowserTagManagerGroupGrid {
                background-color: #111218;
            }
            QTreeView#ResourceBrowserTagManagerTree {
                background-color: #111218;
                color: #e8e9ef;
                border: none;
                outline: none;
                font-weight: 800;
            }
            QScrollArea#ResourceBrowserTagManagerListScroll,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget,
            QScrollArea#ResourceBrowserTagManagerListScroll > QWidget > QWidget {
                background-color: #111218;
                border: none;
            }
            QWidget#ResourceBrowserTagManagerNav,
            QWidget#ResourceBrowserTagManagerListPanel {
                border-right: 1px solid #242733;
            }
            QLineEdit#ResourceBrowserTagManagerSearch {
                background-color: #15161d;
                color: #f4f4f5;
                border: 1px solid #282b35;
                border-radius: 8px;
                padding: 7px 10px;
                selection-background-color: #2f8cff;
            }
            QPushButton#ResourceBrowserTagManagerNavRow,
            QPushButton#ResourceBrowserTagManagerGroupRow,
            QPushButton#ResourceBrowserTagManagerTagRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 8px;
                padding: 8px 10px;
                text-align: left;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagManagerNavRow:hover,
            QPushButton#ResourceBrowserTagManagerGroupRow:hover,
            QPushButton#ResourceBrowserTagManagerTagRow:hover {
                background-color: #25272f;
            }
            QPushButton#ResourceBrowserTagManagerNavRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerGroupRow[selected="true"],
            QPushButton#ResourceBrowserTagManagerTagRow[selected="true"] {
                background-color: #303139;
                color: #f8f8f2;
            }
            QPushButton#ResourceBrowserTagManagerAddButton {
                background-color: #303139;
                color: #dfe3ea;
                border: none;
                border-radius: 5px;
                padding: 0px;
                font-size: 16px;
                font-weight: 400;
            }
            QPushButton#ResourceBrowserTagManagerAddButton:hover {
                background-color: #3b3d46;
                color: #ffffff;
            }
            QLabel#ResourceBrowserTagManagerSection,
            QLabel#ResourceBrowserTagManagerGroup {
                color: #8f96aa;
                font-weight: 900;
                padding: 10px 4px 4px 4px;
            }
            QLabel#ResourceBrowserTagManagerSectionInline {
                color: #8f96aa;
                font-weight: 900;
                padding: 0px;
            }
            QWidget#ResourceBrowserTagManagerSectionHeader {
                background-color: transparent;
            }
            QPushButton#ResourceBrowserTagManagerAddButton[compact="true"] {
                border-radius: 4px;
                font-size: 12px;
                font-weight: 500;
            }
            QWidget#ResourceBrowserTagGroupHeader {
                background-color: transparent;
            }
            QLabel#ResourceBrowserTagGroupTitle {
                color: #f4f4f5;
                font-size: 20px;
                font-weight: 900;
                padding: 0px;
            }
            QPushButton#ResourceBrowserTagGroupDescription {
                background-color: transparent;
                color: #8f96aa;
                border: none;
                border-radius: 6px;
                padding: 0px;
                text-align: left;
                font-size: 14px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagGroupDescription:hover {
                color: #d7dbe5;
                background-color: #1b1d24;
            }
            QFrame#ResourceBrowserTagGroupSeparator {
                background-color: #2a2d35;
                border: none;
                max-height: 1px;
            }
            QFrame#ResourceBrowserTagGroupPickerPopup {
                background-color: #14151a;
                border: 1px solid #30333b;
                border-radius: 10px;
            }
            QLineEdit#ResourceBrowserTagGroupPickerSearch {
                background-color: transparent;
                color: #f4f4f5;
                border: none;
                border-bottom: 1px solid #2a2d35;
                padding: 8px 8px 10px 8px;
                font-size: 15px;
                font-weight: 800;
                selection-background-color: #2f8cff;
            }
            QScrollArea#ResourceBrowserTagGroupPickerScroll,
            QScrollArea#ResourceBrowserTagGroupPickerScroll > QWidget,
            QScrollArea#ResourceBrowserTagGroupPickerScroll > QWidget > QWidget,
            QWidget#ResourceBrowserTagGroupPickerList {
                background-color: transparent;
                border: none;
            }
            QWidget#ResourceBrowserTagGroupPickerGrid {
                background-color: transparent;
                border: none;
            }
            QLabel#ResourceBrowserTagGroupPickerSection {
                color: #aeb4c6;
                font-size: 14px;
                font-weight: 900;
                padding: 8px 4px 2px 4px;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow {
                background-color: transparent;
                color: #e8e9ef;
                border: none;
                border-radius: 7px;
                padding: 6px 8px;
                text-align: left;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow:hover {
                background-color: #25272f;
            }
            QPushButton#ResourceBrowserTagGroupPickerRow[selected="true"] {
                background-color: #253b59;
                color: #f8f8f2;
            }
            QFrame#ResourceBrowserTagGroupPickerSeparator {
                background-color: #2a2d35;
                border: none;
                max-height: 1px;
                margin: 6px 0px;
            }
            QLabel#ResourceBrowserTagGroupPickerFooter,
            QLabel#ResourceBrowserTagGroupPickerEmpty {
                color: #8f96aa;
                font-weight: 700;
                padding: 6px 8px;
            }
            QLabel#ResourceBrowserTagManagerTitle {
                color: #f8f8f2;
                font-size: 14px;
                font-weight: 800;
            }
            QLabel#ResourceBrowserTagManagerHint {
                color: #8f96aa;
                font-weight: 700;
            }
            QFrame#ResourceBrowserTagRow {
                background-color: #24262f;
                border: 1px solid #333744;
                border-radius: 8px;
            }
            QMenu#ResourceBrowserTagContextMenu {
                background-color: #191a20;
                color: #f4f4f5;
                border: 1px solid #3a3d48;
                border-radius: 8px;
                padding: 6px;
            }
            QMenu#ResourceBrowserTagContextMenu::item {
                padding: 8px 26px 8px 12px;
                border-radius: 6px;
            }
            QMenu#ResourceBrowserTagContextMenu::item:selected {
                background-color: #2a2d35;
            }
            QMenu#ResourceBrowserTagContextMenu::separator {
                height: 1px;
                background: #30333c;
                margin: 5px 4px;
            }
            QSlider#ResourceBrowserThumbSlider::groove:horizontal {
                background: rgba(69, 73, 86, 0.165);
                height: 3px;
                border-radius: 1px;
            }
            QSlider#ResourceBrowserThumbSlider::sub-page:horizontal {
                background: rgba(93, 156, 236, 0.420);
                height: 3px;
                border-radius: 1px;
            }
            QSlider#ResourceBrowserThumbSlider::add-page:horizontal {
                background: rgba(69, 73, 86, 0.165);
                height: 3px;
                border-radius: 1px;
            }
            QSlider#ResourceBrowserThumbSlider::handle:horizontal {
                background: rgba(244, 246, 251, 0.824);
                border: 1px solid rgba(40, 42, 54, 0.780);
                width: 12px;
                height: 12px;
                margin: -5px 0px;
                border-radius: 6px;
            }
            QSlider#ResourceBrowserThumbSlider::handle:horizontal:hover {
                background: rgba(255, 255, 255, 0.920);
            }
            QLabel#ResourceBrowserHint,
            QLabel#ResourceBrowserCardSub,
            QLabel#ResourceBrowserDetailText {
                color: #9aa2bd;
            }
            QWidget#ResourceBrowserMultiDetail {
                background: transparent;
            }
            QLabel#ResourceBrowserDetailKey {
                color: #f8f8f2;
                font-weight: 700;
            }
            QLabel#ResourceBrowserDetailValue {
                color: #b8bfd3;
                font-weight: 700;
            }
            QScrollArea#ResourceBrowserScroll,
            QScrollArea#ResourceBrowserDetailScroll {
                background: __BROWSER_BG__;
                border: none;
            }
            QScrollArea#ResourceBrowserDetailScroll > QWidget,
            QScrollArea#ResourceBrowserDetailScroll > QWidget > QWidget {
                background: __BROWSER_BG__;
            }
            QFrame#ResourceBrowserActionToolbar {
                background-color: transparent;
                border: none;
            }
            QFrame#ResourceBrowserDuplicateBar {
                background-color: #242631;
                border: 1px solid #343746;
                border-radius: 6px;
            }
            QLabel#ResourceBrowserDuplicateLabel {
                color: #f4f4f5;
                font-weight: 800;
            }
            QFrame#ResourceBrowserScanProgress {
                background-color: #15161d;
                border-top: 1px solid #272a34;
            }
            QProgressBar#ResourceBrowserScanProgressBar {
                background-color: #2b2f3a;
                border: none;
                border-radius: 10px;
                color: #f8f8f2;
                font-weight: 800;
                height: 24px;
                text-align: center;
            }
            QProgressBar#ResourceBrowserScanProgressBar::chunk {
                background-color: #5d9cec;
                border-radius: 10px;
            }
            QLabel#ResourceBrowserScanProgressLabel {
                color: #f4f4f5;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserScanCancelButton {
                background-color: transparent;
                color: #cfd3df;
                border: none;
                border-radius: 7px;
                font-size: 18px;
                font-weight: 700;
                padding: 0px;
            }
            QPushButton#ResourceBrowserScanCancelButton:hover {
                background-color: #2a2d36;
                color: #ffffff;
            }
            QPushButton#ResourceBrowserActionButton {
                background-color: #343746;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 5px 12px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserSortButton {
                background-color: #343746;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 0px;
                font-size: 16px;
                font-weight: 900;
            }
            QPushButton#ResourceBrowserActionButton:hover,
            QPushButton#ResourceBrowserSortButton:hover {
                background-color: #40445a;
            }
            QPushButton#ResourceBrowserActionButton:checked {
                background-color: #4b526b;
                color: #ffffff;
            }
            QPushButton#ResourceBrowserActionButton:disabled,
            QPushButton#ResourceBrowserSortButton:disabled {
                background-color: #242631;
                color: #6f7488;
            }
            QWidget#ResourceBrowserSingleActions,
            QWidget#ResourceBrowserSelectionActions {
                background-color: transparent;
                border: none;
            }
            QPushButton#ResourceBrowserDetailActionButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 5px 8px;
                font-weight: 800;
            }
            QPushButton#ResourceBrowserDetailActionButton:hover {
                background-color: #44475a;
            }
            QPushButton#ResourceBrowserDetailActionButton:disabled {
                background-color: #262833;
                color: #6f7488;
            }
            QFrame#ResourceBrowserCard {
                background-color: transparent;
                border: none;
                border-radius: 8px;
            }
            QFrame#ResourceBrowserCard:hover {
                background-color: #1d2029;
                border: none;
            }
            QFrame#ResourceBrowserCard[selected="true"] {
                border: none;
                background-color: transparent;
            }
            QLabel#ResourceBrowserThumb,
            QLabel#ResourceBrowserDetailPreview {
                background-color: #15161d;
                color: #ff79c6;
                font-weight: 800;
            }
            QLabel#ResourceBrowserThumb {
                border: 2px solid transparent;
                border-radius: 8px;
            }
            QFrame#ResourceBrowserCard:hover QLabel#ResourceBrowserThumb {
                border: 2px solid #3f506c;
            }
            QLabel#ResourceBrowserThumb[selected="true"] {
                border: 2px solid transparent;
                background-color: #15161d;
            }
            QLabel#ResourceBrowserDetailPreview {
                border-radius: 8px;
            }
            QLabel#ResourceBrowserCardTitle,
            QLineEdit#ResourceBrowserDetailTitle {
                color: #f8f8f2;
                font-weight: 800;
            }
            QLabel#ResourceBrowserCardTitle {
                font-size: 8px;
            }
            QLabel#ResourceBrowserCardSize {
                color: #8f96aa;
                font-size: 7px;
                font-weight: 700;
            }
            QLabel#ResourceBrowserCardSub {
                font-size: 7px;
            }
            QWidget#ResourceBrowserDetail {
                background-color: __BROWSER_BG__;
                border-left: 1px solid #292c36;
            }
            QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 7px 10px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #44475a;
            }
        """.replace("__ROOT_BORDER__", root_border)
            .replace("__ROOT_RADIUS__", root_radius)
            .replace("__ROOT_BOTTOM_RIGHT_RADIUS__", root_bottom_right_radius)
            .replace("__BROWSER_BG__", browser_bg)
        )
        self.setStyleSheet(f"{base_style}\n{self._theme_override_stylesheet(theme, browser_bg)}")
        self._apply_tree_theme_properties(theme)
        self._apply_widget_theme_properties(theme)
        self._apply_scrollbar_theme_properties(theme)

    # 这个函数块负责应用滚动条themeproperties结果，把后台数据转换为当前 UI 状态。
    def _apply_scrollbar_theme_properties(self, theme) -> None:
        handle_color = theme_color(theme, "scrollbar_handle")
        hover_color = theme_color(theme, "accent_hover")
        radius = theme_shape(theme, "radius_scrollbar")
        for bar in self.findChildren(RoundedOverlayScrollBar):
            bar.apply_theme_tokens(handle_color, hover_color, radius)
