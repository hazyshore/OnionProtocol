from dataclasses import replace as _dataclass_replace

from ui.themes import (
    DEFAULT_THEME_COLORS,
    LoadedTheme,
    apply_background_transparency,
    apply_theme_to_stylesheet,
    background_is_active,
    default_theme,
    theme_color,
    theme_font,
    theme_shape,
)


VALUE_TEXT_COLOR = DEFAULT_THEME_COLORS["text_value"]
CARD_TITLE_COLOR = "#D9B9FF"
REPORT_TEXT_FONT_SIZE = 14


def _is_cyberpunk_theme(theme: LoadedTheme | dict[str, str] | None) -> bool:
    name = getattr(theme, "name", "") if theme is not None else ""
    return str(name).strip().casefold() == "cyberpunk 2077"


def _component_config(theme: LoadedTheme | dict[str, str] | None, name: str) -> dict:
    if isinstance(theme, LoadedTheme) and isinstance(theme.components, dict):
        config = theme.components.get(name)
        if isinstance(config, dict):
            return config
    return {}


def _component_value(theme: LoadedTheme | dict[str, str] | None, component: str, key: str, fallback):
    config = _component_config(theme, component)
    value = config.get(key)
    return fallback if value is None or value == "" else value


def _component_color(theme: LoadedTheme | dict[str, str] | None, component: str, key: str, fallback: str) -> str:
    value = _component_value(theme, component, key, fallback)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#"):
            return text
        color_map = theme.colors if isinstance(theme, LoadedTheme) else theme
        if (isinstance(color_map, dict) and text in color_map) or text in DEFAULT_THEME_COLORS:
            resolved = theme_color(theme, text)
            return resolved
    return str(fallback)


def _component_int(theme: LoadedTheme | dict[str, str] | None, component: str, key: str, fallback: int) -> int:
    value = _component_value(theme, component, key, fallback)
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(fallback)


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


def _single_slider_stylesheet(
    selector: str,
    theme: LoadedTheme | dict[str, str] | None,
    *,
    track_height: int,
    handle_size: int,
) -> str:
    track_radius = theme_shape(theme, "radius_slider_track")
    handle_radius = theme_shape(theme, "radius_slider_handle")
    handle_margin = -max(0, (handle_size - track_height) // 2)
    return f"""
            {selector}::groove:horizontal,
            {selector}::add-page:horizontal {{
                background: {_rgba(theme_color(theme, "slider_track"), 0.165)};
                height: {track_height}px;
                border-radius: {track_radius}px;
            }}
            {selector}::sub-page:horizontal {{
                background: {_rgba(theme_color(theme, "slider_fill"), 0.420)};
                height: {track_height}px;
                border-radius: {track_radius}px;
            }}
            {selector}::handle:horizontal {{
                background: {_rgba(theme_color(theme, "slider_handle"), 0.824)};
                border: 1px solid {_rgba(theme_color(theme, "slider_handle_border"), 0.780)};
                width: {handle_size}px;
                height: {handle_size}px;
                margin: {handle_margin}px 0px;
                border-radius: {handle_radius}px;
            }}
            {selector}::handle:horizontal:hover {{
                background: {_rgba(theme_color(theme, "slider_handle_hover"), 0.920)};
            }}
        """


def _cyberpunk_checkbox_stylesheet(theme: LoadedTheme | dict[str, str] | None) -> str:
    if not _is_cyberpunk_theme(theme):
        return ""
    selectors = """
            QCheckBox::indicator,
            QWidget#UnpackToolPane QCheckBox::indicator,
            QWidget#PackToolPane QCheckBox::indicator,
            QTabWidget#KoiShareTabs QCheckBox::indicator,
            QCheckBox#MissingModPersonCheck::indicator
    """
    hover_selectors = """
            QCheckBox::indicator:hover,
            QWidget#UnpackToolPane QCheckBox::indicator:hover,
            QWidget#PackToolPane QCheckBox::indicator:hover,
            QTabWidget#KoiShareTabs QCheckBox::indicator:hover,
            QCheckBox#MissingModPersonCheck::indicator:hover
    """
    checked_selectors = """
            QCheckBox::indicator:checked,
            QWidget#UnpackToolPane QCheckBox::indicator:checked,
            QWidget#PackToolPane QCheckBox::indicator:checked,
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked,
            QCheckBox#MissingModPersonCheck::indicator:checked
    """
    checked_hover_selectors = """
            QCheckBox::indicator:checked:hover,
            QWidget#UnpackToolPane QCheckBox::indicator:checked:hover,
            QWidget#PackToolPane QCheckBox::indicator:checked:hover,
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked:hover,
            QCheckBox#MissingModPersonCheck::indicator:checked:hover
    """
    disabled_selectors = """
            QCheckBox::indicator:disabled,
            QWidget#UnpackToolPane QCheckBox::indicator:disabled,
            QWidget#PackToolPane QCheckBox::indicator:disabled,
            QTabWidget#KoiShareTabs QCheckBox::indicator:disabled,
            QCheckBox#MissingModPersonCheck::indicator:disabled
    """
    return f"""
            QCheckBox,
            QWidget#UnpackToolPane QCheckBox,
            QWidget#PackToolPane QCheckBox,
            QTabWidget#KoiShareTabs QCheckBox {{
                spacing: 8px;
            }}
            {selectors} {{
                width: 24px;
                height: 24px;
                border: none;
                border-radius: 0px;
                background: transparent;
                image: url(:/icons/theme/cyberpunk-checkbox.svg);
            }}
            {hover_selectors} {{
                border: none;
                background: transparent;
                image: url(:/icons/theme/cyberpunk-checkbox-hover.svg);
            }}
            {checked_selectors} {{
                border: none;
                background: transparent;
                image: url(:/icons/theme/cyberpunk-checkbox-checked.svg);
            }}
            {checked_hover_selectors} {{
                border: none;
                background: transparent;
                image: url(:/icons/theme/cyberpunk-checkbox-checked-hover.svg);
            }}
            {disabled_selectors} {{
                border: none;
                background: transparent;
                image: url(:/icons/theme/cyberpunk-checkbox-disabled.svg);
            }}
        """


def _cyberpunk_share_controls_stylesheet(theme: LoadedTheme | dict[str, str] | None) -> str:
    if not _is_cyberpunk_theme(theme):
        return ""
    return """
            QTabWidget#KoiShareTabs QTabBar {
                border-bottom: 1px solid #1a2336;
            }
            QTabWidget#KoiShareTabs QTabBar::tab {
                color: #dbefff;
                background: transparent;
                border: none;
                border-bottom: 3px solid transparent;
                border-radius: 0px;
                padding: 7px 26px 9px 26px;
                margin: 0px 12px 0px 0px;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:hover {
                color: #00f0ff;
                border-bottom-color: #00f0ff;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:selected {
                color: #fcee0a;
                border-bottom-color: #fcee0a;
            }
            QTabWidget#KoiShareTabs QPushButton {
                background-color: #101827;
                color: #00f0ff;
                border: 1px solid #31415f;
                border-left: 3px solid #00f0ff;
                border-radius: 0px;
                padding: 6px 13px;
            }
            QTabWidget#KoiShareTabs QPushButton:hover {
                background-color: #171b0c;
                color: #fcee0a;
                border-color: #fcee0a;
                border-left-color: #fcee0a;
            }
            QTabWidget#KoiShareTabs QPushButton:pressed {
                background-color: #05070d;
                color: #ff5a4f;
                border-color: #ff5a4f;
                border-left-color: #ff5a4f;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton {
                background: #fcee0a;
                color: #05070d;
                border: 1px solid #fcee0a;
                border-left: 4px solid #00f0ff;
                border-right: 4px solid #ff003c;
                border-radius: 0px;
                font-weight: 900;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:hover {
                background: #fff75a;
                color: #05070d;
                border-color: #00f0ff;
                border-left-color: #00f0ff;
                border-right-color: #ff003c;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:pressed {
                background: #c8bd00;
                color: #05070d;
                border-color: #ff003c;
            }
        """


def _cyberpunk_button_stylesheet(theme: LoadedTheme | dict[str, str] | None) -> str:
    button_style = str(_component_value(theme, "button", "style", "")).strip()
    primary_style = str(_component_value(theme, "primary_button", "style", button_style)).strip()
    if "hard_edge" not in {button_style, primary_style} and not _is_cyberpunk_theme(theme):
        return ""
    button_radius = _component_int(theme, "button", "radius", theme_shape(theme, "radius_md"))
    button_border_width = _component_int(theme, "button", "border_width", theme_shape(theme, "border_width"))
    button_left_width = _component_int(theme, "button", "left_border_width", 0)
    button_padding_v = _component_int(theme, "button", "padding_vertical", 6)
    button_padding_h = _component_int(theme, "button", "padding_horizontal", 13)
    button_weight = _component_int(theme, "button", "font_weight", int(theme_font(theme, "weight_semibold")))

    primary_radius = _component_int(theme, "primary_button", "radius", button_radius)
    primary_border_width = _component_int(theme, "primary_button", "border_width", button_border_width)
    primary_left_width = _component_int(theme, "primary_button", "left_border_width", 0)
    primary_right_width = _component_int(theme, "primary_button", "right_border_width", 0)
    primary_padding_v = _component_int(theme, "primary_button", "padding_vertical", button_padding_v)
    primary_padding_h = _component_int(theme, "primary_button", "padding_horizontal", button_padding_h)
    primary_weight = _component_int(theme, "primary_button", "font_weight", int(theme_font(theme, "weight_title")))

    button_bg = _component_color(theme, "button", "background", theme_color(theme, "button_bg"))
    button_text = _component_color(theme, "button", "text", theme_color(theme, "button_text"))
    button_border = _component_color(theme, "button", "border", theme_color(theme, "button_border"))
    button_left = _component_color(theme, "button", "left_border", button_border)
    button_hover_bg = _component_color(theme, "button", "hover_background", theme_color(theme, "button_bg_hover"))
    button_hover_text = _component_color(theme, "button", "hover_text", theme_color(theme, "button_hover_text"))
    button_hover_border = _component_color(theme, "button", "hover_border", theme_color(theme, "button_border_hover"))
    button_hover_left = _component_color(theme, "button", "hover_left_border", button_hover_border)
    button_pressed_bg = _component_color(theme, "button", "pressed_background", theme_color(theme, "button_bg_pressed"))
    button_pressed_text = _component_color(theme, "button", "pressed_text", theme_color(theme, "button_pressed_text"))
    button_pressed_border = _component_color(theme, "button", "pressed_border", theme_color(theme, "field_border_focus"))
    button_pressed_left = _component_color(theme, "button", "pressed_left_border", button_pressed_border)
    button_disabled_bg = _component_color(theme, "button", "disabled_background", theme_color(theme, "button_disabled_bg"))
    button_disabled_text = _component_color(theme, "button", "disabled_text", theme_color(theme, "button_disabled_text"))
    button_disabled_border = _component_color(theme, "button", "disabled_border", theme_color(theme, "panel_border"))
    button_disabled_left = _component_color(theme, "button", "disabled_left_border", button_disabled_border)

    primary_bg = _component_color(theme, "primary_button", "background", theme_color(theme, "primary_button_bg_start"))
    primary_text = _component_color(theme, "primary_button", "text", theme_color(theme, "primary_button_text"))
    primary_border = _component_color(theme, "primary_button", "border", theme_color(theme, "primary_button_border"))
    primary_left = _component_color(theme, "primary_button", "left_border", primary_border)
    primary_right = _component_color(theme, "primary_button", "right_border", primary_border)
    primary_hover_bg = _component_color(theme, "primary_button", "hover_background", theme_color(theme, "primary_button_hover_start"))
    primary_hover_text = _component_color(theme, "primary_button", "hover_text", primary_text)
    primary_hover_border = _component_color(theme, "primary_button", "hover_border", theme_color(theme, "primary_button_border_hover"))
    primary_hover_left = _component_color(theme, "primary_button", "hover_left_border", primary_hover_border)
    primary_hover_right = _component_color(theme, "primary_button", "hover_right_border", primary_right)
    primary_pressed_bg = _component_color(theme, "primary_button", "pressed_background", theme_color(theme, "primary_button_pressed_start"))
    primary_pressed_text = _component_color(theme, "primary_button", "pressed_text", primary_text)
    primary_pressed_border = _component_color(theme, "primary_button", "pressed_border", theme_color(theme, "primary_button_border_hover"))
    primary_disabled_bg = _component_color(theme, "primary_button", "disabled_background", theme_color(theme, "primary_button_disabled_bg"))
    primary_disabled_text = _component_color(theme, "primary_button", "disabled_text", theme_color(theme, "primary_button_disabled_text"))
    primary_disabled_border = _component_color(theme, "primary_button", "disabled_border", theme_color(theme, "panel_border"))
    primary_disabled_left = _component_color(theme, "primary_button", "disabled_left_border", primary_disabled_border)
    primary_disabled_right = _component_color(theme, "primary_button", "disabled_right_border", primary_disabled_border)

    return f"""
            QStackedWidget#ContentStack QPushButton,
            QDialog QPushButton,
            QMessageBox QPushButton {{
                background-color: {button_bg};
                color: {button_text};
                border: {button_border_width}px solid {button_border};
                border-left: {button_left_width}px solid {button_left};
                border-radius: {button_radius}px;
                padding: {button_padding_v}px {button_padding_h}px;
                font-weight: {button_weight};
            }}
            QStackedWidget#ContentStack QPushButton:hover,
            QDialog QPushButton:hover,
            QMessageBox QPushButton:hover {{
                background-color: {button_hover_bg};
                color: {button_hover_text};
                border-color: {button_hover_border};
                border-left-color: {button_hover_left};
            }}
            QStackedWidget#ContentStack QPushButton:pressed,
            QDialog QPushButton:pressed,
            QMessageBox QPushButton:pressed {{
                background-color: {button_pressed_bg};
                color: {button_pressed_text};
                border-color: {button_pressed_border};
                border-left-color: {button_pressed_left};
            }}
            QStackedWidget#ContentStack QPushButton:disabled,
            QDialog QPushButton:disabled,
            QMessageBox QPushButton:disabled {{
                background-color: {button_disabled_bg};
                color: {button_disabled_text};
                border-color: {button_disabled_border};
                border-left-color: {button_disabled_left};
            }}
            QStackedWidget#ContentStack QPushButton#PrimaryActionButton,
            QDialog QPushButton#PrimaryActionButton,
            QMessageBox QPushButton#PrimaryActionButton {{
                background: {primary_bg};
                color: {primary_text};
                border: {primary_border_width}px solid {primary_border};
                border-left: {primary_left_width}px solid {primary_left};
                border-right: {primary_right_width}px solid {primary_right};
                border-radius: {primary_radius}px;
                padding: {primary_padding_v}px {primary_padding_h}px;
                font-weight: {primary_weight};
            }}
            QStackedWidget#ContentStack QPushButton#PrimaryActionButton:hover,
            QDialog QPushButton#PrimaryActionButton:hover,
            QMessageBox QPushButton#PrimaryActionButton:hover {{
                background: {primary_hover_bg};
                color: {primary_hover_text};
                border-color: {primary_hover_border};
                border-left-color: {primary_hover_left};
                border-right-color: {primary_hover_right};
            }}
            QStackedWidget#ContentStack QPushButton#PrimaryActionButton:pressed,
            QDialog QPushButton#PrimaryActionButton:pressed,
            QMessageBox QPushButton#PrimaryActionButton:pressed {{
                background: {primary_pressed_bg};
                color: {primary_pressed_text};
                border-color: {primary_pressed_border};
            }}
            QStackedWidget#ContentStack QPushButton#PrimaryActionButton:disabled,
            QDialog QPushButton#PrimaryActionButton:disabled,
            QMessageBox QPushButton#PrimaryActionButton:disabled {{
                background: {primary_disabled_bg};
                color: {primary_disabled_text};
                border-color: {primary_disabled_border};
                border-left-color: {primary_disabled_left};
                border-right-color: {primary_disabled_right};
            }}
        """


def _cyberpunk_combo_stylesheet(theme: LoadedTheme | dict[str, str] | None) -> str:
    if not _is_cyberpunk_theme(theme):
        return ""
    selected_bg = theme_color(theme, "combo_selected_bg")
    selected_text = theme_color(theme, "combo_selected_text")
    hover_bg = theme_color(theme, "field_hover_bg")
    hover_text = theme_color(theme, "accent_soft")
    return f"""
            QComboBox QAbstractItemView::item:hover,
            QListView#ComboPopupView::item:hover,
            QDialog QComboBox QAbstractItemView::item:hover,
            QProgressDialog QComboBox QAbstractItemView::item:hover,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item:hover,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:hover,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:hover {{
                background-color: {hover_bg};
                color: {hover_text};
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QComboBox QAbstractItemView::item:selected,
            QListView#ComboPopupView::item:selected,
            QDialog QComboBox QAbstractItemView::item:selected,
            QProgressDialog QComboBox QAbstractItemView::item:selected,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item:selected,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:selected,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:selected {{
                background-color: {selected_bg};
                color: {selected_text};
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
        """


def _cyberpunk_about_page_stylesheet(theme: LoadedTheme | dict[str, str] | None) -> str:
    if not _is_cyberpunk_theme(theme):
        return ""
    return f"""
            QWidget#AboutPage QLabel#ToolDetailLabel[aboutToolDetail="true"],
            QWidget#AboutPage QLabel#SettingsText[aboutInfoText="true"],
            QWidget#AboutPage QLabel#SettingsText[aboutCreditRole="true"] {{
                color: {theme_color(theme, "report_text")};
            }}
        """


def _base_dark_stylesheet():
    return """
            QMainWindow {
                background-color: transparent;
            }
            QWidget#RootWidget {
                background-color: transparent;
                color: #f8f8f2;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
            }
            QFrame#WindowShell {
                background: transparent;
                border: none;
                border-radius: 0px;
            }
            QFrame#WindowShell[isMaximized="true"] {
                border: none;
                border-radius: 0px;
            }
            QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QLabel#TaskProgressLabel {
                color: #dfe4ff;
                font-weight: 700;
                padding: 2px 4px;
            }
            QProgressBar#TaskProgressBar {
                min-height: 16px;
                max-height: 16px;
                border: 1px solid #3b4260;
                border-radius: 6px;
                background-color: #171923;
                color: #f8f8f2;
                text-align: center;
                font-size: 10px;
                font-weight: 700;
                padding: 2px;
            }
            QProgressBar#TaskProgressBar::chunk {
                border-radius: 4px;
                background-color: #50fa7b;
                margin: 0px;
            }
            QToolTip {
                color: #f8f8f2;
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 6px;
                padding: 6px 8px;
            }

            QDialog, QMessageBox {
                background-color: #282a36;
                color: #f8f8f2;
                font-family: 'Microsoft YaHei';
                font-size: 13px;
            }
            QDialog[themedDialog="true"] {
                background: transparent;
                background-color: transparent;
                border: none;
            }
            QMessageBox QLabel,
            QDialog QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QMessageBox QPushButton,
            QDialog QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: 1px solid #444a61;
                border-radius: 8px;
                padding: 7px 14px;
                font-size: 11px;
                font-weight: 700;
                min-width: 68px;
            }
            QMessageBox QPushButton:hover,
            QDialog QPushButton:hover {
                background-color: #44475a;
                color: #ffffff;
            }
            QMessageBox QPushButton:pressed,
            QDialog QPushButton:pressed {
                background-color: #343746;
            }
            QDialog QPushButton[koiOutlinedButton="true"] {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QDialog QPushButton[koiOutlinedButton="true"]:hover {
                background-color: #454a62;
                color: #ffffff;
                border-color: #5a627d;
            }
            QDialog QPushButton[koiOutlinedButton="true"]:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QDialog QPushButton[koiOutlinedButton="true"]:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QDialog QComboBox#UnusedModArchiveComboBox {
                border-radius: 8px;
            }
            QDialog QComboBox#UnusedModArchiveComboBox::drop-down {
                border-top-right-radius: 8px;
                border-bottom-right-radius: 8px;
            }
            QDialog QPushButton#TitleBarCloseButton {
                background-color: transparent;
                border: none;
                border-radius: 4px;
                color: #d7dce9;
                font-size: 12px;
                font-weight: 800;
                min-width: 18px;
                max-width: 18px;
                min-height: 18px;
                max-height: 18px;
                padding: 0px;
            }
            QDialog QPushButton#TitleBarCloseButton:hover {
                background-color: #ff5555;
                color: #ffffff;
            }
            QDialog QPushButton#TitleBarCloseButton:pressed {
                background-color: #d94141;
                color: #ffffff;
            }

            QFrame#TopBar {
                background-color: #21252b;
                border-top-left-radius: 16px;
                border-top-right-radius: 16px;
                border-bottom: 1px solid #191a21;
            }
            QFrame#TopBar[isMaximized="true"] {
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
            }
            QFrame#TitleBrandBox {
                background: transparent;
                border: none;
                border-top-left-radius: 16px;
            }
            QFrame#TitleBrandBox[isMaximized="true"] {
                border-top-left-radius: 0px;
            }
            QFrame#TitleLogoFrame {
                background-color: transparent;
                border: none;
            }
            QLabel#TitleIcon {
                background: transparent;
                color: #bd93f9;
                font-size: 12px;
                font-weight: 900;
            }
            QFrame#TitleBrandText {
                background: transparent;
                border: none;
            }
            QFrame#TitleMainArea {
                background: transparent;
                border: none;
                border-top-right-radius: 16px;
            }
            QFrame#TitleMainArea[isMaximized="true"] {
                border-top-right-radius: 0px;
            }
            QLabel#BrandTitleLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 13px;
                font-weight: 800;
            }
            QLabel#BrandSubtitleLabel {
                color: #bd93f9;
                background: transparent;
                font-size: 11px;
                font-weight: 600;
            }
            QLabel#BrandSubtitleLabel[updateAlert="true"][updateAlertPhase="on"] {
                color: #f1fa8c;
                font-weight: 900;
            }
            QLabel#BrandSubtitleLabel[updateAlert="true"][updateAlertPhase="off"] {
                color: #bd93f9;
                font-weight: 760;
            }
            QLabel#WindowTitleLabel {
                color: #f8f8f2;
                font-size: 13px;
                font-weight: 600;
                background: transparent;
            }
            QFrame#TitlePageGroup {
                background: transparent;
                border: none;
            }
            QFrame#TitlePageAccent {
                background-color: #ff79c6;
                border: none;
                border-radius: 2px;
            }
            QFrame#TitlePageTextBox {
                background: transparent;
                border: none;
            }
            QLabel#TitlePageTitleLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QLabel#TitlePageSubtitleLabel {
                color: #8b91a8;
                background: transparent;
            }
            QFrame#CardBrowserTitleToolbar {
                background: transparent;
                border: none;
            }
            QPushButton#CardBrowserTitleIconButton {
                background-color: transparent;
                color: #f8f8f2;
                border: none;
                border-radius: 6px;
                padding: 0px;
                font-size: 18px;
                font-weight: 700;
            }
            QLabel#CardBrowserTitleText {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 900;
            }
            QFrame#CardBrowserTitleSeparator {
                background-color: #343746;
                border: none;
            }
            QLabel#CardBrowserTitleLibrary {
                color: #f8f8f2;
                background: transparent;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#CardBrowserTitleUserDataButton {
                background-color: #3a3d52;
                color: #f8f8f2;
                border: none;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: 800;
            }
            QPushButton#CardBrowserTitleUserDataButton:hover {
                background-color: #454961;
                color: #ffffff;
            }
            QPushButton#CardBrowserTitleUserDataButton:pressed {
                background-color: #303348;
            }
            QFrame#CardBrowserTitleThumbControl {
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }
            QPushButton#CardBrowserTitleThumbButton {
                background-color: transparent;
                color: #7f838c;
                border: none;
                border-radius: 0px;
                padding: 0px;
                font-size: 16px;
                font-weight: 700;
            }
            QPushButton#CardBrowserTitleThumbButton:hover {
                background-color: transparent;
                color: #ffffff;
            }
            QSlider#CardBrowserTitleThumbSlider::groove:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::sub-page:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::add-page:horizontal {
                background: #55575d;
                height: 3px;
                border-radius: 1px;
            }
            QSlider#CardBrowserTitleThumbSlider::handle:horizontal {
                background: #f8f8f8;
                border: none;
                width: 14px;
                height: 14px;
                margin: -6px 0px;
                border-radius: 7px;
            }
            QLineEdit#CardBrowserTitleSearch {
                background-color: #1b1d26;
                color: #f8f8f2;
                border: 1px solid #343746;
                border-radius: 8px;
                padding: 6px 10px;
                selection-background-color: #4f7ac4;
            }
            QLineEdit#CardBrowserTitleSearch:focus {
                border-color: #6272a4;
            }
            QPushButton#TitleBarButton, QPushButton#TitleBarCloseButton {
                background-color: transparent;
                border: none;
                border-radius: 6px;
                color: #d7dce9;
                font-size: 16px;
                font-weight: 800;
                padding: 0px;
            }
            QPushButton#TitleBarButton:hover {
                background-color: #343746;
                color: #ffffff;
            }
            QPushButton#TitleBarCloseButton:hover {
                background-color: #ff5555;
                color: #ffffff;
            }
            QFrame#AppBody {
                background-color: #181818;
                border-bottom-left-radius: 16px;
                border-bottom-right-radius: 16px;
            }
            QFrame#AppBody[isMaximized="true"] {
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
            }
            QFrame#LeftMenu {
                background-color: #1b1d29;
                border-right: 1px solid #2a2d3d;
                border-bottom-left-radius: 16px;
            }
            QFrame#LeftMenu[isMaximized="true"] {
                border-bottom-left-radius: 0px;
            }
            QPushButton#SideMenuButton {
                background-color: transparent;
                color: #c5cce0;
                border: 1px solid transparent;
                border-left: 3px solid transparent;
                border-radius: 8px;
                padding: 8px 9px 8px 8px;
                text-align: left;
                font-size: 13px;
                font-weight: 760;
            }
            QPushButton#SideMenuButton:hover {
                background-color: #242633;
                color: #edf2ff;
                border-color: #303448;
                border-left-color: #606a86;
            }
            QPushButton#SideMenuButton:checked {
                background-color: #303448;
                color: #ffffff;
                border-color: #444a61;
                border-left-color: #ff79c6;
            }
            QPushButton#SideMenuButton:checked:hover {
                background-color: #34384a;
                border-color: #525a72;
                border-left-color: #ff92d0;
            }
            QPushButton#SideMenuUtilityButton {
                background-color: transparent;
                color: #9aa4b2;
                border: 1px solid transparent;
                border-left: 3px solid transparent;
                border-radius: 8px;
                padding: 8px 9px 8px 8px;
                text-align: left;
                font-size: 12px;
                font-weight: 760;
            }
            QPushButton#SideMenuUtilityButton:hover {
                background-color: #242633;
                color: #d7e1f2;
                border-color: #303448;
            }

            QPushButton#CleanLogButton {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 0px;
                margin: 0px;
            }
            QPushButton#CleanLogButton:hover {
                background-color: #343746;
                border: 1px solid #4b4f66;
            }
            QPushButton#CleanLogButton:pressed {
                background-color: #2b2d3a;
                border: 1px solid #bd93f9;
            }

            QFrame#RightPanel {
                background-color: #1e1f29;
                border-bottom-right-radius: 16px;
            }
            QFrame#RightPanel[isMaximized="true"] {
                border-bottom-right-radius: 0px;
            }
            QScrollArea#ContentScrollArea {
                background: transparent;
                border: none;
            }
            QScrollArea#ContentScrollArea > QWidget > QWidget {
                background: transparent;
            }
            QScrollArea#KoiModelScrollArea,
            QScrollArea#KoiModelScrollArea > QWidget,
            QWidget#KoiModelScrollContent,
            QScrollArea#SettingsScrollArea,
            QScrollArea#SettingsScrollArea > QWidget,
            QScrollArea#SettingsScrollArea > QWidget > QWidget,
            QWidget#SettingsScrollContent,
            QScrollArea#AboutScrollArea,
            QScrollArea#AboutScrollArea > QWidget,
            QScrollArea#AboutScrollArea > QWidget > QWidget,
            QWidget#AboutScrollContent {
                background-color: #1e1f29;
                border: none;
            }
            QFrame#CurrentPageHeader {
                background: transparent;
            }
            QFrame#CurrentPageTextBox {
                background: transparent;
                border: none;
            }
            QFrame#PageHeaderAccent {
                background-color: #ff79c6;
                border-radius: 3px;
                min-height: 42px;
                max-width: 5px;
            }
            QLabel#CurrentPageTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 22px;
                font-weight: 800;
            }
            QLabel#CurrentPageSubtitle {
                color: #8b91a8;
                background: transparent;
                font-size: 12px;
            }
            QFrame#ContentFrame {
                background-color: transparent;
                border: none;
            }
            QStackedWidget#ContentStack {
                background-color: transparent;
                border: none;
            }
            QWidget#UnpackPackPage,
            QWidget#UnpackToolPane,
            QWidget#PackToolPane {
                background-color: transparent;
                border: none;
            }
            QFrame#UnpackPackSeparator {
                background-color: #35384a;
                border: none;
                min-width: 1px;
                max-width: 1px;
            }
            QFrame#PageHeader {
                background-color: #242631;
                border: 1px solid #303241;
                border-radius: 8px;
            }
            QLabel#PageSectionTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
            }
            QLabel#PageSectionSubtitle {
                color: #8b91a8;
                background: transparent;
                font-size: 12px;
            }
            QLabel#PlainSectionTitle,
            QLabel#CardTitle {
                color: #D9B9FF;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
                padding: 0px;
            }
            QLabel#SettingsTitle {
                color: #f8f8f2;
                background: transparent;
                font-size: 15px;
                font-weight: 800;
            }
            QLabel#SettingsText {
                color: #cfd3e6;
                background: transparent;
                font-size: 10px;
            }


            QFrame#ToolStatusRow {
                background: transparent;
                border: none;
            }
            QLabel#ToolNameLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 11px;
                font-weight: 800;
            }
            QLabel#ToolStatusOk {
                color: #50fa7b;
                background: transparent;
                font-size: 10px;
                font-weight: 800;
            }
            QLabel#ToolStatusWarn {
                color: #f1fa8c;
                background: transparent;
                font-size: 10px;
                font-weight: 800;
            }
            QLabel#ToolStatusMissing {
                color: #ff79c6;
                background: transparent;
                font-size: 12px;
                font-weight: 800;
            }
            QLabel#ToolDetailLabel {
                color: #cfd3e6;
                background: transparent;
                font-size: 10px;
            }
            QLabel#ImageKeyPreview {
                color: #8b91a8;
                background: rgba(255, 255, 255, 0.04);
                border: 1px solid #44475a;
                border-radius: 6px;
                font-size: 9px;
                font-weight: 800;
            }
            QLabel#ToolHintLabel {
                color: #8b91a8;
                background: transparent;
                font-size: 10px;
                padding-top: 2px;
            }
            QLabel#AboutAppIcon {
                color: #bd93f9;
                background: transparent;
                font-size: 24px;
                font-weight: 900;
            }

            QGroupBox {
                background-color: #282a36;
                border: 1px solid #343746;
                border-radius: 8px;
                margin-top: 0px;
                padding: 0px;
                color: #f8f8f2;
                font-weight: 700;
            }
            QGroupBox::title {
                color: transparent;
                background: transparent;
                height: 0px;
                padding: 0px;
                margin: 0px;
            }
            QGroupBox QLabel {
                color: #f8f8f2;
                background: transparent;
            }
            QGroupBox#KoiSharePanel,
            QGroupBox#KoiShareQueuePanel {
                background-color: #242633;
                border: 1px solid #303448;
                border-radius: 8px;
                margin-top: 0px;
                padding: 0px;
            }
            QGroupBox#KoiSharePanel:hover,
            QGroupBox#KoiShareQueuePanel:hover {
                border-color: #3a4057;
            }
            QGroupBox#KoiSharePanel QLabel#CardTitle,
            QGroupBox#KoiShareQueuePanel QLabel#CardTitle {
                color: #e8ddff;
                font-size: 15px;
                font-weight: 900;
                padding-bottom: 1px;
            }
            QWidget#CheckinPage QGroupBox#KoiSharePanel QLabel#CheckinSiteTitle {
                color: #ffffff;
                font-size: 24px;
                font-weight: 500;
                padding: 0px;
            }
            QWidget#CheckinPage QGroupBox#KoiSharePanel QLabel#CheckinLastRunLabel {
                color: #8f98b3;
                font-size: 12px;
                font-weight: 700;
                padding: 0px;
            }
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge,
            QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge {
                color: #ffffff;
                background-color: #303448;
                border: 1px solid #6272a4;
                border-radius: 6px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#CheckinPage QGroupBox#KoiSharePanel QLabel#QueueCountBadge {
                color: #B4D2FF;
                background-color: #303448;
                border: 2px solid #3b4260;
                border-radius: 6px;
                padding: 4px 16px;
                font-size: 11px;
                font-weight: 900;
            }
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="running"] {
                border-color: #89b4fa;
            }
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="success"] {
                border-color: #50fa7b;
                color: #b8f5c7;
            }
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="error"] {
                border-color: #ff5555;
                color: #ffb3b3;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinCookieState {
                color: #ffb3b3;
                background-color: #303448;
                border: 1px solid #ff5555;
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 10px;
                font-weight: 800;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinCookieState[cookieSaved="true"] {
                color: #b8f5c7;
                border-color: #50fa7b;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinFeaturePill {
                color: #d7ddff;
                background-color: #25283a;
                border: 1px solid #3a4057;
                border-radius: 6px;
                padding: 2px 9px;
                font-size: 11px;
                font-weight: 800;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinFeaturePill[waterEnabled="true"] {
                color: #b8f5c7;
                border-color: #50fa7b;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinFeatureSummary {
                color: #f8f8f2;
                font-size: 13px;
                font-weight: 900;
                padding-top: 1px;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinFeatureSummary[waterEnabled="true"] {
                color: #b8f5c7;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinReadyHint {
                color: #ffb3b3;
                font-size: 12px;
                font-weight: 700;
                padding-top: 1px;
            }
            QGroupBox#KoiSharePanel QLabel#CheckinReadyHint[ready="true"] {
                color: #b8f5c7;
            }
            QGroupBox#KoiSharePanel QLabel#ToolHintLabel,
            QGroupBox#KoiShareQueuePanel QLabel#ToolHintLabel {
                color: #8f98b3;
            }
            QGroupBox#KoiShareQueuePanel {
                background-color: #222431;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton {
                background-color: #303448;
                color: #e8ddff;
                border: 1px solid #454b66;
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 11px;
                font-weight: 800;
                min-width: 112px;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:hover,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:hover {
                background-color: #3b4260;
                color: #ffffff;
                border-color: #5b6385;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:pressed,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:pressed {
                background-color: #292d3e;
            }
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:disabled,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:disabled {
                color: #8f98b3;
                background-color: #282b3a;
                border-color: #363b51;
            }

            QWidget#SettingsPage QLineEdit,
            QWidget#SettingsPage QComboBox,
            QWidget#SettingsPage QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#SettingsPage QLineEdit:hover,
            QWidget#SettingsPage QComboBox:hover,
            QWidget#SettingsPage QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#SettingsPage QLineEdit:focus,
            QWidget#SettingsPage QComboBox:focus,
            QWidget#SettingsPage QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#SettingsPage QLineEdit:disabled,
            QWidget#SettingsPage QComboBox:disabled,
            QWidget#SettingsPage QSpinBox:disabled {
                background-color: #1a1c25;
                border-color: #2b2f3f;
                color: #717a96;
            }
            QWidget#SettingsPage QLineEdit[readOnly="true"] {
                background-color: #1b1d29;
                color: #a9bdf1;
            }
            QWidget#SettingsPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#SettingsPage QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#SettingsPage QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#SettingsPage QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QWidget#SettingsPage QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#SettingsPage QComboBox:focus::down-arrow,
            QWidget#SettingsPage QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }
            QWidget#SettingsPage QComboBox QAbstractItemView::item:hover,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }
            QWidget#SettingsPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#SettingsPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#SettingsPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#SettingsPage QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QWidget#AboutPage QLabel#SettingsTitle {
                color: #e8ddff;
                font-size: 15px;
                font-weight: 900;
            }
            QWidget#AboutPage QLabel#SettingsText {
                color: #cfd7f2;
                font-size: 10px;
            }
            QWidget#AboutPage QLabel#ToolNameLabel {
                color: #edf2ff;
            }
            QWidget#AboutPage QLabel#ToolDetailLabel {
                color: #c4cce2;
            }
            QWidget#AboutPage QLabel#ToolHintLabel {
                color: #8f98b3;
            }
            QWidget#AboutPage QLabel#AboutAppIcon {
                color: #d9b9ff;
            }
            QWidget#AboutPage QLabel#AboutSponsorLogo {
                color: #d9b9ff;
                background: transparent;
                border: none;
                padding: 0px;
            }
            QWidget#LogPage QLineEdit {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#LogPage QLineEdit:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#LogPage QLineEdit:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#LogPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#LogPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#LogPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#LogPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#LogPage QPushButton#CleanLogButton {
                background-color: #303448;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 0px;
                margin: 0px;
            }
            QWidget#LogPage QPushButton#CleanLogButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
            }
            QWidget#LogPage QPushButton#CleanLogButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#LogPage QTextEdit#LogConsole {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #b8f5c7;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiScenePage QLineEdit,
            QWidget#KoiScenePage QComboBox,
            QWidget#KoiScenePage QSpinBox,
            QWidget#KoiZipmodPage QLineEdit,
            QWidget#KoiZipmodPage QComboBox,
            QWidget#KoiZipmodPage QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#KoiScenePage QLineEdit:hover,
            QWidget#KoiScenePage QComboBox:hover,
            QWidget#KoiScenePage QSpinBox:hover,
            QWidget#KoiZipmodPage QLineEdit:hover,
            QWidget#KoiZipmodPage QComboBox:hover,
            QWidget#KoiZipmodPage QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#KoiScenePage QLineEdit:focus,
            QWidget#KoiScenePage QComboBox:focus,
            QWidget#KoiScenePage QSpinBox:focus,
            QWidget#KoiZipmodPage QLineEdit:focus,
            QWidget#KoiZipmodPage QComboBox:focus,
            QWidget#KoiZipmodPage QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#KoiScenePage QLineEdit::placeholder,
            QWidget#KoiZipmodPage QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#KoiScenePage QComboBox,
            QWidget#KoiZipmodPage QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#KoiScenePage QComboBox::drop-down,
            QWidget#KoiZipmodPage QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#KoiScenePage QComboBox::drop-down:hover,
            QWidget#KoiZipmodPage QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QWidget#KoiScenePage QComboBox::down-arrow,
            QWidget#KoiZipmodPage QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#KoiScenePage QComboBox:focus::down-arrow,
            QWidget#KoiScenePage QComboBox:hover::down-arrow,
            QWidget#KoiZipmodPage QComboBox:focus::down-arrow,
            QWidget#KoiZipmodPage QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView::item,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }
            QWidget#KoiScenePage QPushButton,
            QWidget#CheckinPage QPushButton,
            QWidget#KoiZipmodPage QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiScenePage QPushButton:hover,
            QWidget#CheckinPage QPushButton:hover,
            QWidget#KoiZipmodPage QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#KoiScenePage QPushButton:pressed,
            QWidget#CheckinPage QPushButton:pressed,
            QWidget#KoiZipmodPage QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#KoiScenePage QPushButton:disabled,
            QWidget#CheckinPage QPushButton:disabled,
            QWidget#KoiZipmodPage QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QWidget#KoiScenePage QPushButton#PrimaryActionButton,
            QWidget#CheckinPage QPushButton#PrimaryActionButton,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QWidget#KoiScenePage QPushButton#PrimaryActionButton:hover,
            QWidget#CheckinPage QPushButton#PrimaryActionButton:hover,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QWidget#KoiScenePage QTextEdit,
            QWidget#KoiZipmodPage QTextEdit {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #d7e1f2;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#KoiZipmodPage QTableWidget {
                background-color: #1a1b24;
                alternate-background-color: #1f2230;
                color: #bfd4ff;
                border: 1px solid #292d3d;
                border-radius: 8px;
                gridline-color: #303448;
                selection-background-color: #343044;
                selection-color: #ffffff;
                font-size: 10px;
            }
            QWidget#KoiZipmodPage QHeaderView::section {
                background-color: #242633;
                color: #edf2ff;
                border: none;
                border-right: 1px solid #303448;
                border-bottom: 1px solid #303448;
                padding: 5px 7px;
                font-size: 10px;
                font-weight: 800;
            }
            QWidget#KoiZipmodPage QTableWidget#ZipmodPreviewTable QHeaderView::section {
                padding: 1px 7px;
            }
            QWidget#KoiEditorPage QLineEdit,
            QWidget#KoiEditorPage QComboBox,
            QWidget#KoiEditorPage QSpinBox,
            QWidget#KoiScenePage QLineEdit,
            QWidget#KoiScenePage QComboBox,
            QWidget#KoiScenePage QSpinBox,
            QWidget#KoiZipmodPage QLineEdit,
            QWidget#KoiZipmodPage QComboBox,
            QWidget#KoiZipmodPage QSpinBox,
            QWidget#UnpackToolPane QLineEdit,
            QWidget#UnpackToolPane QComboBox,
            QWidget#UnpackToolPane QSpinBox,
            QWidget#PackToolPane QLineEdit,
            QWidget#PackToolPane QComboBox,
            QWidget#PackToolPane QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QWidget#KoiEditorPage QLineEdit:hover,
            QWidget#KoiEditorPage QComboBox:hover,
            QWidget#KoiEditorPage QSpinBox:hover,
            QWidget#KoiScenePage QLineEdit:hover,
            QWidget#KoiScenePage QComboBox:hover,
            QWidget#KoiScenePage QSpinBox:hover,
            QWidget#KoiZipmodPage QLineEdit:hover,
            QWidget#KoiZipmodPage QComboBox:hover,
            QWidget#KoiZipmodPage QSpinBox:hover,
            QWidget#UnpackToolPane QLineEdit:hover,
            QWidget#UnpackToolPane QComboBox:hover,
            QWidget#UnpackToolPane QSpinBox:hover,
            QWidget#PackToolPane QLineEdit:hover,
            QWidget#PackToolPane QComboBox:hover,
            QWidget#PackToolPane QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QWidget#KoiEditorPage QLineEdit:focus,
            QWidget#KoiEditorPage QComboBox:focus,
            QWidget#KoiEditorPage QSpinBox:focus,
            QWidget#KoiScenePage QLineEdit:focus,
            QWidget#KoiScenePage QComboBox:focus,
            QWidget#KoiScenePage QSpinBox:focus,
            QWidget#KoiZipmodPage QLineEdit:focus,
            QWidget#KoiZipmodPage QComboBox:focus,
            QWidget#KoiZipmodPage QSpinBox:focus,
            QWidget#UnpackToolPane QLineEdit:focus,
            QWidget#UnpackToolPane QComboBox:focus,
            QWidget#UnpackToolPane QSpinBox:focus,
            QWidget#PackToolPane QLineEdit:focus,
            QWidget#PackToolPane QComboBox:focus,
            QWidget#PackToolPane QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QWidget#KoiEditorPage QLineEdit::placeholder,
            QWidget#UnpackToolPane QLineEdit::placeholder,
            QWidget#PackToolPane QLineEdit::placeholder {
                color: #707b99;
            }
            QWidget#KoiEditorPage QComboBox,
            QWidget#UnpackToolPane QComboBox,
            QWidget#PackToolPane QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QWidget#KoiEditorPage QComboBox::drop-down,
            QWidget#UnpackToolPane QComboBox::drop-down,
            QWidget#PackToolPane QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QWidget#KoiEditorPage QComboBox::down-arrow,
            QWidget#UnpackToolPane QComboBox::down-arrow,
            QWidget#PackToolPane QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QWidget#KoiEditorPage QComboBox:hover::down-arrow,
            QWidget#KoiEditorPage QComboBox:focus::down-arrow,
            QWidget#UnpackToolPane QComboBox:hover::down-arrow,
            QWidget#UnpackToolPane QComboBox:focus::down-arrow,
            QWidget#PackToolPane QComboBox:hover::down-arrow,
            QWidget#PackToolPane QComboBox:focus::down-arrow {
                border-top-color: #ff79c6;
            }
            QWidget#KoiEditorPage QPushButton,
            QWidget#UnpackToolPane QPushButton,
            QWidget#PackToolPane QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiEditorPage QPushButton:hover,
            QWidget#UnpackToolPane QPushButton:hover,
            QWidget#PackToolPane QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QWidget#KoiEditorPage QPushButton:pressed,
            QWidget#UnpackToolPane QPushButton:pressed,
            QWidget#PackToolPane QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton,
            QWidget#PackToolPane QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton:hover,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton:hover,
            QWidget#PackToolPane QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QWidget#KoiEditorPage QTextEdit,
            QWidget#UnpackToolPane QTextEdit,
            QWidget#PackToolPane QTextEdit {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                color: #d7e1f2;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 8px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QWidget#UnpackToolPane QTextEdit#PasswordBook {
                min-height: 48px;
                color: #bfd4ff;
            }
            QWidget#UnpackToolPane QCheckBox,
            QWidget#PackToolPane QCheckBox {
                spacing: 6px;
                color: #edf2ff;
                font-size: 11px;
                font-weight: 700;
                background: transparent;
            }
            QWidget#UnpackToolPane QCheckBox::indicator,
            QWidget#PackToolPane QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border-radius: 4px;
                border: 1px solid #536078;
                background-color: #1b1d29;
            }
            QWidget#UnpackToolPane QCheckBox::indicator:hover,
            QWidget#PackToolPane QCheckBox::indicator:hover {
                border-color: #bd93f9;
            }
            QWidget#UnpackToolPane QCheckBox::indicator:checked,
            QWidget#PackToolPane QCheckBox::indicator:checked {
                background-color: #bd93f9;
                border-color: #bd93f9;
            }
            QWidget#UnpackToolPane QListWidget#TaskQueue,
            QWidget#PackToolPane QListWidget#TaskQueue {
                background-color: #1a1b24;
                border: 1px solid #292d3d;
                border-radius: 8px;
                padding: 8px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs::pane {
                background: transparent;
                border: none;
                top: 4px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs::tab-bar {
                left: 0px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs > QWidget {
                background: transparent;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                padding: 7px 10px 8px 10px;
                margin: 0px 4px 0px 0px;
                min-height: 20px;
                font-size: 11px;
                font-weight: 800;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QSlider#KoiEditorRoundedSlider::groove:horizontal,
            QSlider#KoiEditorRoundedSlider::add-page:horizontal {
                background: rgba(69, 73, 86, 0.165);
                height: 6px;
                border-radius: 3px;
            }
            QSlider#KoiEditorRoundedSlider::sub-page:horizontal {
                background: rgba(189, 147, 249, 0.420);
                height: 6px;
                border-radius: 3px;
            }
            QSlider#KoiEditorRoundedSlider::handle:horizontal {
                background: rgba(217, 185, 255, 0.824);
                border: 1px solid rgba(40, 42, 54, 0.780);
                width: 16px;
                height: 16px;
                margin: -6px 0px;
                border-radius: 8px;
            }
            QSlider#KoiEditorRoundedSlider::handle:horizontal:hover {
                background: rgba(255, 121, 198, 0.920);
            }
            QScrollBar#OnionOverlayScrollBar:vertical {
                background: transparent;
                border: none;
                width: 8px;
                margin: 0px;
                qproperty-handleColor: rgba(160, 164, 178, 150);
                qproperty-handleHoverColor: rgba(196, 200, 214, 195);
                qproperty-handleRadius: 4;
                qproperty-minimumHandleLength: 36;
            }
            QScrollBar#ResourceBrowserFloatingScrollBar:vertical {
                background: transparent;
                border: none;
                width: 8px;
                margin: 0px;
                qproperty-handleColor: rgba(160, 164, 178, 150);
                qproperty-handleHoverColor: rgba(196, 200, 214, 195);
                qproperty-handleRadius: 4;
                qproperty-minimumHandleLength: 36;
            }
            QScrollBar#OnionOverlayScrollBar::handle:vertical {
                background: rgba(160, 164, 178, 150);
                min-height: 36px;
                border-radius: 4px;
            }
            QScrollBar#OnionOverlayScrollBar::handle:vertical:hover {
                background: rgba(196, 200, 214, 195);
                border-radius: 4px;
            }
            QScrollBar#OnionOverlayScrollBar:horizontal {
                background: transparent;
                border: none;
                height: 8px;
                margin: 0px;
                qproperty-handleColor: rgba(160, 164, 178, 150);
                qproperty-handleHoverColor: rgba(196, 200, 214, 195);
                qproperty-handleRadius: 4;
                qproperty-minimumHandleLength: 36;
            }
            QScrollBar#OnionOverlayScrollBar::handle:horizontal {
                background: rgba(160, 164, 178, 150);
                min-width: 36px;
                border-radius: 4px;
            }
            QScrollBar#OnionOverlayScrollBar::handle:horizontal:hover {
                background: rgba(196, 200, 214, 195);
                border-radius: 4px;
            }
            QScrollBar#OnionOverlayScrollBar::add-line,
            QScrollBar#OnionOverlayScrollBar::sub-line {
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar#OnionOverlayScrollBar::add-page,
            QScrollBar#OnionOverlayScrollBar::sub-page {
                background: transparent;
            }
            QScrollBar#ResourceBrowserFloatingScrollBar::add-line,
            QScrollBar#ResourceBrowserFloatingScrollBar::sub-line {
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar#ResourceBrowserFloatingScrollBar::add-page,
            QScrollBar#ResourceBrowserFloatingScrollBar::sub-page {
                background: transparent;
            }

            QLabel#FormLabel {
                color: #f8f8f2;
                background: transparent;
                font-size: 11px;
            }
            QFrame#KoiEditorSummaryFrame,
            QFrame#KoiEditorPreviewFrame,
            QFrame#KoiCardManagePreviewFrame {
                background-color: #1f2029;
                border: 1px solid #44475a;
                border-radius: 8px;
            }
            QLabel#KoiEditorPreviewLabel {
                color: #ff79c6;
                font-size: 18px;
                font-weight: 800;
                background: transparent;
            }
            QLabel#KoiEditorPreviewLabel[koiEditorReadWritePreview="true"] {
                font-size: 22px;
            }
            QSplitter#KoiEditorSplitter::handle {
                background-color: #343746;
                margin: 0px 5px;
                border-radius: 2px;
            }
            QSplitter#KoiEditorSplitter::handle:hover {
                background-color: #bd93f9;
            }
            QSplitter#KoiReconcileSplitter::handle:horizontal {
                background-color: #343746;
                width: 6px;
                margin: 0px 3px;
                border-radius: 2px;
            }
            QSplitter#KoiReconcileDiffSplitter::handle:vertical {
                background-color: #343746;
                height: 6px;
                margin: 3px 0px;
                border-radius: 2px;
            }
            QSplitter#KoiReconcileSplitter::handle:hover,
            QSplitter#KoiReconcileDiffSplitter::handle:hover {
                background-color: #6272a4;
            }
            QTabWidget#KoiEditorTabs::pane {
                background: transparent;
                border: none;
                border-radius: 0px;
                top: 4px;
            }
            QTabWidget#KoiEditorTabs::tab-bar {
                alignment: left;
                background: transparent;
            }
            QTabWidget#KoiEditorTabs QTabBar {
                background: transparent;
                border: none;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                padding: 5px 10px;
                min-height: 22px;
                font-size: 11px;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QTabWidget#KoiEditorTabs QTabBar QToolButton {
                background: transparent;
                color: #B4D2FF;
                border: none;
            }
            QTableWidget#KoiEditorQueueTable {
                background-color: #1f2029;
                alternate-background-color: #232531;
                color: #d7e1f2;
                border: 1px solid #343746;
                border-radius: 8px;
                gridline-color: #343746;
                selection-background-color: #343746;
                selection-color: #ffffff;
                font-size: 10px;
            }
            QTableWidget#KoiEditorQueueTable::item {
                padding: 4px 7px;
                border: none;
            }
            QTableWidget#KoiEditorQueueTable::item:selected {
                background-color: #343746;
                color: #ffffff;
            }
            QTableWidget#KoiEditorQueueTable QHeaderView::section {
                background-color: #282a36;
                color: #d9b9ff;
                border: none;
                border-bottom: 1px solid #343746;
                padding: 2px 7px;
                font-size: 10px;
                font-weight: 800;
            }
            QGroupBox#LogCard {
                margin-top: 0px;
            }

            QTableWidget#KoiCardTable,
            QTableWidget {
                background-color: #1f2029;
                background-clip: border;
                alternate-background-color: #232531;
                color: #B4D2FF;
                border: 1px solid #343746;
                border-radius: 8px;
                gridline-color: #343746;
                selection-background-color: #343746;
                selection-color: #ffffff;
                font-size: 10px;
            }
            QTabWidget#KoiShareTabs QTreeWidget#KoiReconcileDiffTree {
                padding-bottom: 6px;
            }
            QTableWidget::viewport,
            QTableView::viewport,
            QTreeWidget::viewport {
                background-color: #1f2029;
                border-radius: 8px;
            }
            QTableWidget::item {
                padding: 4px 6px;
                border: none;
            }
            QTableWidget::item:selected {
                background-color: #343746;
                color: #ffffff;
            }
            QFrame#RoundedTableFrame {
                background-color: #1f2029;
                border: 1px solid #343746;
                border-radius: 10px;
            }
            QFrame#RoundedTableFrame QTableView,
            QFrame#RoundedTableFrame QTableWidget,
            QFrame#RoundedTableFrame QTableView::viewport,
            QFrame#RoundedTableFrame QTableWidget::viewport {
                background-color: #1f2029;
                border: none;
                border-radius: 0px;
            }
            QFrame#RoundedTableFrame QHeaderView::section:first {
                border-top-left-radius: 9px;
            }
            QFrame#RoundedTableFrame QHeaderView::section:last {
                border-top-right-radius: 9px;
            }
            QHeaderView::section {
                background-color: #282a36;
                color: #D9B9FF;
                border: none;
                border-right: 1px solid #343746;
                border-bottom: 1px solid #343746;
                padding: 5px 7px;
                font-size: 10px;
                font-weight: 800;
            }
            QHeaderView {
                background: transparent;
            }
            QHeaderView::section:first,
            QTableCornerButton::section {
                border-top-left-radius: 8px;
            }
            QHeaderView::section:last {
                border-top-right-radius: 8px;
            }
            QHeaderView::section:vertical:last {
                border-top-right-radius: 0px;
            }
            QTableCornerButton::section {
                background-color: #282a36;
                border: none;
                border-right: 1px solid #343746;
                border-bottom: 1px solid #343746;
            }

            QTextEdit, QListWidget, QLineEdit, QComboBox, QSpinBox {
                background-color: #1f2029;
                border: 1px solid #343746;
                border-radius: 8px;
                padding: 5px;
                color: #B4D2FF;
                font-size: 11px;
                selection-background-color: #bd93f9;
                selection-color: #1e1f29;
            }
            QTextEdit:focus, QListWidget:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
                border: 1px solid #bd93f9;
                background-color: #232531;
            }
            QTextEdit#PasswordBook {
                min-height: 52px;
                color: #B4D2FF;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit,
            QLineEdit#ValueLineEdit,
            QComboBox#ValueComboBox,
            QSpinBox#ValueSpinBox {
                color: #B4D2FF;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit[readOnly="true"] {
                color: #B4D2FF;
                background-color: #22242e;
            }
            QComboBox#PathComboBox {
                color: #B4D2FF;
                background-color: #22242e;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QComboBox#PathComboBox::drop-down {
                width: 28px;
                border: none;
                background: transparent;
            }
            QComboBox#PathComboBox QAbstractItemView {
                background-color: #22242e;
                color: #f8f8f2;
                border: 1px solid #44475a;
                selection-background-color: #44475a;
                selection-color: #ffffff;
            }
            QLineEdit#PathLineEdit::placeholder,
            QLineEdit#ValueLineEdit::placeholder {
                color: #7f8ca8;
            }
            QSpinBox#ValueSpinBox::up-button,
            QSpinBox#ValueSpinBox::down-button {
                width: 18px;
                border: 1px solid #44475a;
                background: #343746;
            }
            QSpinBox#ValueSpinBox::up-button:hover,
            QSpinBox#ValueSpinBox::down-button:hover {
                background: #44475a;
            }
            QTextEdit#LogConsole {
                background-color: #191a21;
                border: 1px solid #303241;
                border-radius: 8px;
                color: #50fa7b;
                font-family: Consolas, 'Cascadia Mono', 'Microsoft YaHei';
                font-size: 10px;
                padding: 7px;
            }
            QListWidget#TaskQueue {
                background-color: #1f2029;
                border: 1px dashed #44475a;
                border-radius: 8px;
                padding: 8px;
                outline: 0px;
            }
            QListWidget::item {
                padding: 0px;
                margin: 1px 0px;
                border: none;
                background-color: transparent;
                color: transparent;
                outline: 0px;
            }
            QListWidget::item:hover, QListWidget::item:selected {
                background-color: transparent;
                color: transparent;
            }
            QListWidget#FastPlainQueue::item {
                padding: 4px 8px;
                margin: 1px 0px;
                border: none;
                background-color: transparent;
                font-family: Consolas, 'Microsoft YaHei';
                font-size: 10px;
            }
            QListWidget#FastPlainQueue::item:hover,
            QListWidget#FastPlainQueue::item:selected {
                background-color: transparent;
            }
            QWidget#QueueItemRow {
                background-color: transparent;
                border-radius: 8px;
            }
            QWidget#QueueItemRow:hover {
                background-color: #343746;
            }
            QLabel#QueueItemText {
                color: #f8f8f2;
                background: transparent;
                font-family: Consolas, 'Microsoft YaHei';
                font-size: 10px;
            }
            QWidget#QueuePlaceholderRow {
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }
            QLabel#QueuePlaceholderText {
                color: #8b91a8;
                background: transparent;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
            }
            QPushButton#QueueRemoveButton {
                background: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }

            QLineEdit[readOnly="true"] {
                color: #B4D2FF;
                background-color: #22242e;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #bd93f9;
                margin-right: 8px;
            }
            QComboBox QAbstractItemView {
                background-color: #282a36;
                color: #B4D2FF;
                border: 1px solid #44475a;
                border-radius: 8px;
                selection-background-color: #44475a;
            }


            QTabWidget#KoiManageTabs::pane {
                border: none;
                border-radius: 0px;
                background: transparent;
                top: 4px;
            }
            QTabWidget#KoiManageTabs,
            QTabWidget#KoiManageTabs > QWidget,
            QTabWidget#KoiManageTabs QTabBar {
                background: transparent;
            }
            QTabWidget#KoiManageTabs QTabBar::tab {
                background: #181c28;
                color: #9aa4b2;
                padding: 6px 18px;
                min-height: 22px;
                border: 1px solid #2f3548;
                border-bottom: none;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
                margin-right: 4px;
                font-size: 11px;
                font-weight: 700;
            }
            QTabWidget#KoiManageTabs QTabBar::tab:selected {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #89b4fa, stop:1 #a6e3a1);
                color: #0f1320;
                border-color: #89b4fa;
            }
            QTabWidget#KoiManageTabs QTabBar::tab:hover {
                background: #202638;
                color: #d7e1f2;
            }

            QTabWidget#KoiShareTabs {
                background: transparent;
            }
            QTabWidget#KoiShareTabs::pane {
                border: none;
                background: transparent;
                top: 4px;
            }
            QTabWidget#KoiShareTabs::tab-bar {
                left: 0px;
            }
            QTabWidget#KoiShareTabs > QWidget {
                background: transparent;
            }
            QWidget#CheckinPage QScrollArea#CheckinConfigScroll,
            QWidget#CheckinPage QWidget#CheckinConfigViewport,
            QWidget#CheckinPage QWidget#CheckinConfigPage {
                background-color: transparent;
            }
            QWidget#CheckinPage QWidget#CheckinConfigPage QLabel#FormLabel {
                font-size: 14px;
                padding-top: 8px;
            }
            QWidget#CheckinPage QWidget#CheckinConfigPage QLabel#ToolHintLabel {
                font-size: 13px;
                padding-top: 8px;
            }
            QWidget#CheckinPage QTabWidget#KoiShareTabs QLineEdit,
            QWidget#CheckinPage QTabWidget#KoiShareTabs QTextEdit,
            QWidget#CheckinPage QTabWidget#KoiShareTabs QComboBox {
                font-size: 14px;
                padding: 8px 12px;
            }
            QWidget#CheckinPage QTabWidget#KoiShareTabs QCheckBox {
                font-size: 14px;
            }
            QTabWidget#KoiShareTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QTabWidget#KoiShareTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                padding: 7px 10px 8px 10px;
                min-height: 20px;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                margin: 0px 4px 0px 0px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QTabWidget#KoiShareTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }
            QTabWidget#KoiEditorTabs {
                background: transparent;
            }
            QTabWidget#KoiEditorTabs::pane {
                border: none;
                background: transparent;
                top: 4px;
            }
            QTabWidget#KoiEditorTabs::tab-bar {
                left: 0px;
            }
            QTabWidget#KoiEditorTabs > QWidget {
                background: transparent;
            }
            QTabWidget#KoiEditorTabs QTabBar {
                background-color: transparent;
                border: none;
                padding: 0px;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab {
                background: transparent;
                color: #9aa4b2;
                padding: 7px 20px 8px 20px;
                min-height: 20px;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                margin: 0px 10px 0px 0px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:hover {
                background-color: transparent;
                color: #d7e1f2;
                border-bottom-color: #44475a;
            }
            QTabWidget#KoiEditorTabs QTabBar::tab:selected {
                background: transparent;
                color: #f8f8f2;
                border-bottom-color: #ff79c6;
            }

            QPushButton {
                background-color: #3b3e51;
                color: #f8f8f2;
                border: 1px solid #444a61;
                border-radius: 8px;
                padding: 5px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #44475a;
                color: #ffffff;
            }
            QPushButton:pressed {
                background-color: #343746;
            }
            QPushButton:disabled {
                background-color: #2b2d3a;
                color: #7f859d;
            }
            QPushButton#KoiEditorActionButton {
                padding-left: 2px;
                padding-right: 2px;
            }
            QPushButton#KoiEditorHeaderActionButton {
                padding-left: 12px;
                padding-right: 12px;
            }
            QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #1e1f29;
                border: none;
                border-radius: 8px;
                font-size: 13px;
                font-weight: 800;
            }
            QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
            }
            QPushButton#PrimaryActionButton:disabled {
                background: #343746;
                color: #8b91a8;
            }

            QScrollBar:vertical {
                background: #1f2029;
                border: none;
                width: 8px;
                margin: 0px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #44475a;
                min-height: 36px;
                border-radius: 4px;
                margin: 1px 1px;
            }
            QScrollBar::handle:vertical:hover {
                background: #bd93f9;
                border-radius: 4px;
                margin: 1px 1px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
                width: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent;
            }
            QScrollBar:horizontal {
                background: #1f2029;
                border: none;
                height: 8px;
                margin: 0px;
                border-radius: 4px;
            }
            QScrollBar::handle:horizontal {
                background: #44475a;
                min-width: 36px;
                border-radius: 4px;
                margin: 1px 1px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #bd93f9;
                border-radius: 4px;
                margin: 1px 1px;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                background: transparent;
            }

            QCheckBox {
                spacing: 6px;
                color: #f8f8f2;
                font-size: 11px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border-radius: 4px;
                border: 1px solid #6282a4;
                background-color: #1f2029;
            }
            QCheckBox::indicator:hover {
                border: 1px solid #bd93f9;
            }
            QCheckBox::indicator:checked {
                background-color: #bd93f9;
                border: 1px solid #bd93f9;
            }

            QTabWidget#KoiShareTabs QLineEdit,
            QTabWidget#KoiShareTabs QComboBox,
            QTabWidget#KoiShareTabs QSpinBox {
                background-color: #1b1d29;
                border: 1px solid #33384c;
                border-radius: 6px;
                padding: 5px 9px;
                color: #bfd4ff;
                selection-background-color: #bd93f9;
                selection-color: #151722;
            }
            QTabWidget#KoiShareTabs QLineEdit:hover,
            QTabWidget#KoiShareTabs QComboBox:hover,
            QTabWidget#KoiShareTabs QSpinBox:hover {
                border-color: #49506a;
                background-color: #1f2230;
            }
            QTabWidget#KoiShareTabs QLineEdit:focus,
            QTabWidget#KoiShareTabs QComboBox:focus,
            QTabWidget#KoiShareTabs QSpinBox:focus {
                border-color: #ff79c6;
                background-color: #202331;
            }
            QTabWidget#KoiShareTabs QLineEdit:disabled,
            QTabWidget#KoiShareTabs QComboBox:disabled,
            QTabWidget#KoiShareTabs QSpinBox:disabled {
                background-color: #1a1c25;
                border-color: #2b2f3f;
                color: #717a96;
            }
            QTabWidget#KoiShareTabs QLineEdit[readOnly="true"] {
                background-color: #1b1d29;
                color: #a9bdf1;
            }
            QTabWidget#KoiShareTabs QLineEdit::placeholder {
                color: #707b99;
            }
            QTabWidget#KoiShareTabs QComboBox {
                padding-right: 28px;
                min-height: 20px;
            }
            QTabWidget#KoiShareTabs QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                border: none;
                border-left: 1px solid #303448;
                background: transparent;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QTabWidget#KoiShareTabs QComboBox::drop-down:hover {
                background-color: #252837;
                border-left-color: #4d5570;
            }
            QTabWidget#KoiShareTabs QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #d9b9ff;
                margin-right: 8px;
            }
            QTabWidget#KoiShareTabs QComboBox:focus::down-arrow,
            QTabWidget#KoiShareTabs QComboBox:hover::down-arrow {
                border-top-color: #ff79c6;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView {
                background-color: #1b1d29;
                color: #d7e1f2;
                border: 1px solid #4a5068;
                border-radius: 6px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #343044;
                selection-color: #ffffff;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item {
                min-height: 24px;
                padding: 5px 9px;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:hover,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:selected {
                background-color: #343044;
                color: #ffffff;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }

            QTabWidget#KoiShareTabs QPushButton {
                background-color: #3a3e52;
                color: #eef3ff;
                border: 1px solid #444a61;
                border-radius: 7px;
                padding: 5px 12px;
                font-size: 11px;
                font-weight: 800;
            }
            QTabWidget#KoiShareTabs QPushButton:hover {
                background-color: #454a62;
                border-color: #5a627d;
                color: #ffffff;
            }
            QTabWidget#KoiShareTabs QPushButton:pressed {
                background-color: #303448;
                border-color: #bd93f9;
            }
            QTabWidget#KoiShareTabs QPushButton:disabled {
                background-color: #272a38;
                border-color: #303448;
                color: #747c95;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #bd93f9, stop:1 #ff79c6);
                color: #151722;
                border: 1px solid #ff91d0;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 900;
                padding: 5px 13px;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #caa9fa, stop:1 #ff92d0);
                border-color: #ffc0df;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:pressed {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #a97ee4, stop:1 #e865b0);
                border-color: #ff79c6;
            }
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:disabled {
                background: #323546;
                border-color: #3a4054;
                color: #858ca4;
            }

            QTabWidget#KoiShareTabs QCheckBox {
                spacing: 6px;
                color: #edf2ff;
                font-size: 11px;
                font-weight: 700;
                background: transparent;
            }
            QTabWidget#KoiShareTabs QCheckBox:hover {
                color: #ffffff;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator {
                width: 14px;
                height: 14px;
                border-radius: 4px;
                border: 1px solid #5b6f93;
                background-color: #1b1d29;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:hover {
                border-color: #9c89c8;
                background-color: #212434;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked {
                border: 1px solid #a989d7;
                background-color: #a989d7;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked:hover {
                border-color: #c4a7ea;
                background-color: #b796e1;
            }
            QTabWidget#KoiShareTabs QCheckBox::indicator:disabled {
                border-color: #343746;
                background-color: #20222d;
            }
        """



def _scale_dark_stylesheet(stylesheet: str, ui_scale: float = 1.0, text_factor: float = 1.0) -> str:
    """Scale stylesheet pixel values while keeping text legible.

    The app uses Qt Widgets and many card sizes are declared in QSS.  Scaling
    those pixel values together keeps the visual layout proportional when the
    window is resized.  Text follows the same scale so small Chinese glyphs do
    not collapse into an aliased, pixel-like shape at 100% Windows scaling.
    """
    import re

    try:
        scale = float(ui_scale)
    except Exception:
        scale = 1.0
    scale = max(0.72, min(1.45, scale))
    if scale <= 1.0:
        font_scale = scale * text_factor
    else:
        # Keep typography and controls in the same visual proportion on large
        # maximized windows; the old 1.35 slope made the relationship harder
        # to reason about once the compact 0.85 factor was removed.
        font_scale = text_factor + (scale - 1.0)
    font_scale = max(0.62, min(1.42, font_scale))

    def scale_px_value(raw: str, factor: float) -> str:
        value = int(raw)
        if value == 0:
            return "0px"
        # Borders and hairlines should remain visible even when scaling down.
        return f"{max(1, int(round(value * factor)))}px"

    def scale_line(line: str) -> str:
        factor = font_scale if "font-size:" in line else scale
        return re.sub(r"(?<![#\w])(\d+)px\b", lambda m: scale_px_value(m.group(1), factor), line)

    return "\n".join(scale_line(line) for line in stylesheet.splitlines())


def _theme_override_stylesheet(theme: LoadedTheme | dict[str, str] | None = None) -> str:
    button_radius = _component_int(theme, "button", "radius", theme_shape(theme, "radius_md"))
    button_border_width = _component_int(theme, "button", "border_width", theme_shape(theme, "border_width"))
    button_padding_v = _component_int(theme, "button", "padding_vertical", 6)
    button_padding_h = _component_int(theme, "button", "padding_horizontal", 13)
    button_weight = _component_int(theme, "button", "font_weight", int(theme_font(theme, "weight_semibold")))
    primary_radius = _component_int(theme, "primary_button", "radius", button_radius)
    primary_border_width = _component_int(theme, "primary_button", "border_width", button_border_width)
    primary_padding_v = _component_int(theme, "primary_button", "padding_vertical", button_padding_v)
    primary_padding_h = _component_int(theme, "primary_button", "padding_horizontal", button_padding_h)
    primary_weight = _component_int(theme, "primary_button", "font_weight", int(theme_font(theme, "weight_title")))
    primary_bg = _component_color(theme, "primary_button", "background", theme_color(theme, "primary_button_bg_start"))
    primary_bg_end = _component_color(theme, "primary_button", "background_end", theme_color(theme, "primary_button_bg_end"))
    primary_hover_bg = _component_color(theme, "primary_button", "hover_background", theme_color(theme, "primary_button_hover_start"))
    primary_hover_bg_end = _component_color(theme, "primary_button", "hover_background_end", theme_color(theme, "primary_button_hover_end"))
    primary_pressed_bg = _component_color(theme, "primary_button", "pressed_background", theme_color(theme, "primary_button_pressed_start"))
    primary_pressed_bg_end = _component_color(theme, "primary_button", "pressed_background_end", theme_color(theme, "primary_button_pressed_end"))
    # Ordinary buttons opt into theme borders by default, including buttons
    # created by QDialogButtonBox. More specific icon/close/primary selectors
    # retain their own appearance; koiOutlinedButton remains legacy support.
    return f"""
            QPushButton,
            QDialog QPushButton,
            QMessageBox QPushButton {{
                border: {button_border_width}px solid {theme_color(theme, "button_border")};
            }}
            QFrame#WindowShell {{
                background: transparent;
                border: none;
                border-radius: 0px;
            }}
            QFrame#AppBody {{
                background-color: {theme_color(theme, "body_bg")};
            }}
            QFrame#RightPanel,
            QFrame#ContentFrame,
            QStackedWidget#ContentStack {{
                background-color: {theme_color(theme, "page_bg")};
            }}
            QFrame#UnpackPackSeparator {{
                background-color: {theme_color(theme, "panel_border")};
                border: none;
            }}
            QWidget#PluginManagerPage {{
                background: transparent;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs {{
                background: transparent;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs::pane {{
                background: transparent;
                border: none;
                border-radius: 0px;
                top: 4px;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs::tab-bar {{
                left: 0px;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs > QWidget,
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QWidget#qt_tabwidget_stackedwidget,
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QStackedWidget,
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar::tab {{
                background: transparent;
                background-color: transparent;
                color: {theme_color(theme, "text_muted")};
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                padding: 7px 20px 8px 20px;
                margin: 0px 10px 0px 0px;
                min-height: 20px;
                font-size: {theme_font(theme, "size_tab")}px;
                font-weight: 800;
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar::tab:hover {{
                background: transparent;
                background-color: transparent;
                color: {theme_color(theme, "text_value")};
                border-bottom-color: {theme_color(theme, "panel_border_hover")};
            }}
            QWidget#PluginManagerPage QTabWidget#PluginManagerTabs QTabBar::tab:selected {{
                background: transparent;
                background-color: transparent;
                color: {theme_color(theme, "accent")};
                border-bottom-color: {theme_color(theme, "accent")};
            }}
            QWidget#PluginManagerPage QPushButton {{
                background-color: {_component_color(theme, "button", "background", theme_color(theme, "button_bg"))};
                color: {_component_color(theme, "button", "text", theme_color(theme, "button_text"))};
                border: {button_border_width}px solid {_component_color(theme, "button", "border", theme_color(theme, "button_border"))};
                border-radius: {button_radius}px;
                padding: {button_padding_v}px {button_padding_h}px;
                font-weight: {button_weight};
            }}
            QWidget#PluginManagerPage QPushButton:hover {{
                background-color: {_component_color(theme, "button", "hover_background", theme_color(theme, "button_bg_hover"))};
                color: {_component_color(theme, "button", "hover_text", theme_color(theme, "button_hover_text"))};
                border-color: {_component_color(theme, "button", "hover_border", theme_color(theme, "button_border_hover"))};
            }}
            QWidget#PluginManagerPage QPushButton:pressed {{
                background-color: {_component_color(theme, "button", "pressed_background", theme_color(theme, "button_bg_pressed"))};
                color: {_component_color(theme, "button", "pressed_text", theme_color(theme, "button_pressed_text"))};
                border-color: {_component_color(theme, "button", "pressed_border", theme_color(theme, "field_border_focus"))};
            }}
            QWidget#PluginManagerPage QPushButton:disabled {{
                background-color: {_component_color(theme, "button", "disabled_background", theme_color(theme, "button_disabled_bg"))};
                color: {_component_color(theme, "button", "disabled_text", theme_color(theme, "button_disabled_text"))};
                border-color: {_component_color(theme, "button", "disabled_border", theme_color(theme, "panel_border"))};
            }}
            QWidget#PluginManagerPage QPushButton#PrimaryActionButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {primary_bg}, stop:1 {primary_bg_end});
                color: {_component_color(theme, "primary_button", "text", theme_color(theme, "primary_button_text"))};
                border: {primary_border_width}px solid {_component_color(theme, "primary_button", "border", theme_color(theme, "primary_button_border"))};
                border-radius: {primary_radius}px;
                padding: {primary_padding_v}px {primary_padding_h}px;
                font-weight: {primary_weight};
            }}
            QWidget#PluginManagerPage QPushButton#PrimaryActionButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {primary_hover_bg}, stop:1 {primary_hover_bg_end});
                color: {_component_color(theme, "primary_button", "hover_text", theme_color(theme, "primary_button_text"))};
                border-color: {_component_color(theme, "primary_button", "hover_border", theme_color(theme, "primary_button_border_hover"))};
            }}
            QWidget#PluginManagerPage QPushButton#PrimaryActionButton:pressed {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {primary_pressed_bg}, stop:1 {primary_pressed_bg_end});
                color: {_component_color(theme, "primary_button", "pressed_text", theme_color(theme, "primary_button_text"))};
                border-color: {_component_color(theme, "primary_button", "pressed_border", theme_color(theme, "primary_button_border_hover"))};
            }}
            QWidget#PluginManagerPage QTableView,
            QWidget#PluginManagerPage QTextEdit {{
                background: {theme_color(theme, "field_bg")};
                border: 1px solid {theme_color(theme, "panel_border")};
                border-radius: {theme_shape(theme, "radius_input")}px;
            }}
            QScrollBar:vertical {{
                background: {theme_color(theme, "scrollbar_bg")};
                border: none;
                width: 8px;
                margin: 0px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar::handle:vertical {{
                background: {theme_color(theme, "scrollbar_handle")};
                min-height: 36px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
                margin: 1px 1px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {theme_color(theme, "accent_hover")};
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
                margin: 1px 1px;
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{
                height: 0px;
                width: 0px;
                border: none;
                background: transparent;
            }}
            QScrollBar::add-page:vertical,
            QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            QScrollBar:horizontal {{
                background: {theme_color(theme, "scrollbar_bg")};
                border: none;
                height: 8px;
                margin: 0px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar::handle:horizontal {{
                background: {theme_color(theme, "scrollbar_handle")};
                min-width: 36px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
                margin: 1px 1px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: {theme_color(theme, "accent_hover")};
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
                margin: 1px 1px;
            }}
            QScrollBar::add-line:horizontal,
            QScrollBar::sub-line:horizontal {{
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }}
            QScrollBar::add-page:horizontal,
            QScrollBar::sub-page:horizontal {{
                background: transparent;
            }}
            QScrollBar#OnionOverlayScrollBar:vertical {{
                background: transparent;
                border: none;
                width: 8px;
                margin: 0px;
                qproperty-handleColor: {theme_color(theme, "scrollbar_handle")};
                qproperty-handleHoverColor: {theme_color(theme, "accent_hover")};
                qproperty-handleRadius: {theme_shape(theme, "radius_scrollbar")};
                qproperty-minimumHandleLength: 36;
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
            QScrollBar#OnionOverlayScrollBar::handle:vertical {{
                background: {theme_color(theme, "scrollbar_handle")};
                min-height: 36px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar#OnionOverlayScrollBar::handle:vertical:hover {{
                background: {theme_color(theme, "accent_hover")};
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar#OnionOverlayScrollBar:horizontal {{
                background: transparent;
                border: none;
                height: 8px;
                margin: 0px;
                qproperty-handleColor: {theme_color(theme, "scrollbar_handle")};
                qproperty-handleHoverColor: {theme_color(theme, "accent_hover")};
                qproperty-handleRadius: {theme_shape(theme, "radius_scrollbar")};
                qproperty-minimumHandleLength: 36;
            }}
            QScrollBar#OnionOverlayScrollBar::handle:horizontal {{
                background: {theme_color(theme, "scrollbar_handle")};
                min-width: 36px;
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar#OnionOverlayScrollBar::handle:horizontal:hover {{
                background: {theme_color(theme, "accent_hover")};
                border-radius: {theme_shape(theme, "radius_scrollbar")}px;
            }}
            QScrollBar#OnionOverlayScrollBar::add-line,
            QScrollBar#OnionOverlayScrollBar::sub-line {{
                width: 0px;
                height: 0px;
                border: none;
                background: transparent;
            }}
            QScrollBar#OnionOverlayScrollBar::add-page,
            QScrollBar#OnionOverlayScrollBar::sub-page {{
                background: transparent;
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
            QScrollArea#KoiModelScrollArea,
            QScrollArea#KoiModelScrollArea > QWidget,
            QWidget#KoiModelScrollContent,
            QScrollArea#SettingsScrollArea,
            QScrollArea#SettingsScrollArea > QWidget,
            QScrollArea#SettingsScrollArea > QWidget > QWidget,
            QWidget#SettingsScrollContent,
            QScrollArea#AboutScrollArea,
            QScrollArea#AboutScrollArea > QWidget,
            QScrollArea#AboutScrollArea > QWidget > QWidget,
            QWidget#AboutScrollContent {{
                background-color: {theme_color(theme, "page_bg")};
                border: none;
            }}
            QFrame#TopBar {{
                background-color: {theme_color(theme, "titlebar_bg")};
                border-bottom-color: {theme_color(theme, "titlebar_border")};
                border-top-left-radius: {theme_shape(theme, "window_radius")}px;
                border-top-right-radius: {theme_shape(theme, "window_radius")}px;
            }}
            QFrame#TopBar[isMaximized="true"] {{
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
            }}
            QFrame#TitleBrandBox,
            QFrame#TitleMainArea {{
                background: transparent;
                background-color: transparent;
            }}
            QFrame#TitleLogoFrame {{
                background-color: transparent;
                border: none;
            }}
            QLabel#TitleIcon,
            QLabel#BrandSubtitleLabel {{
                color: {theme_color(theme, "titlebar_subtitle")};
            }}
            QLabel#BrandSubtitleLabel[updateAlert="true"][updateAlertPhase="on"] {{
                color: {theme_color(theme, "update_alert_on")};
                font-weight: 900;
            }}
            QLabel#BrandSubtitleLabel[updateAlert="true"][updateAlertPhase="off"] {{
                color: {theme_color(theme, "update_alert_off")};
                font-weight: 760;
            }}
            QLabel#BrandTitleLabel,
            QLabel#WindowTitleLabel,
            QPushButton#CardBrowserTitleIconButton,
            QLabel#CardBrowserTitleText,
            QLabel#CardBrowserTitleLibrary {{
                color: {theme_color(theme, "titlebar_text")};
            }}
            QLabel#TitlePageTitleLabel {{
                color: {theme_color(theme, "page_title_text")};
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
            QTabWidget#KoiManageTabs QStackedWidget,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs > QWidget,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QWidget#qt_tabwidget_stackedwidget,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QStackedWidget {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs::pane,
            QTabWidget#KoiShareTabs::pane,
            QTabWidget#KoiManageTabs::pane,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs::pane {{
                background: transparent;
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }}
            QTabWidget#KoiEditorTabs QTabBar,
            QTabWidget#KoiShareTabs QTabBar,
            QTabWidget#KoiManageTabs QTabBar,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab,
            QTabWidget#KoiShareTabs QTabBar::tab,
            QTabWidget#KoiManageTabs QTabBar::tab,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab {{
                background: transparent;
                background-color: transparent;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:hover,
            QTabWidget#KoiShareTabs QTabBar::tab:hover,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:hover {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "panel_border_hover")};
            }}
            QTabWidget#KoiEditorTabs QTabBar::tab:selected,
            QTabWidget#KoiShareTabs QTabBar::tab:selected,
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:selected {{
                background: transparent;
                background-color: transparent;
                border-bottom-color: {theme_color(theme, "accent")};
            }}
            QLabel#TitlePageSubtitleLabel {{
                color: {theme_color(theme, "titlebar_muted")};
            }}
            QFrame#TitlePageAccent {{
                background-color: {theme_color(theme, "accent")};
            }}
            QPushButton#TitleBarButton,
            QPushButton#TitleBarCloseButton {{
                color: {theme_color(theme, "titlebar_button")};
                border: 1px solid {theme_color(theme, "titlebar_button_border")};
            }}
            QPushButton#CardBrowserTitleIconButton {{
                color: {theme_color(theme, "titlebar_button")};
            }}
            QPushButton#CardBrowserTitleIconButton:hover {{
                background-color: {theme_color(theme, "titlebar_button_hover_bg")};
                color: {theme_color(theme, "text_strong")};
            }}
            QLabel#CardBrowserTitleText,
            QLabel#CardBrowserTitleLibrary {{
                color: {theme_color(theme, "text_title")};
            }}
            QFrame#CardBrowserTitleSeparator {{
                background-color: {theme_color(theme, "panel_border")};
            }}
            QPushButton#CardBrowserTitleUserDataButton {{
                background-color: {theme_color(theme, "button_bg")};
                color: {theme_color(theme, "button_text")};
                border: 1px solid {theme_color(theme, "button_border")};
            }}
            QPushButton#CardBrowserTitleUserDataButton:hover {{
                background-color: {theme_color(theme, "button_bg_hover")};
                color: {theme_color(theme, "button_hover_text")};
                border-color: {theme_color(theme, "button_border_hover")};
            }}
            QFrame#CardBrowserTitleThumbControl {{
                background-color: transparent;
                border: none;
            }}
            QPushButton#CardBrowserTitleThumbButton {{
                color: {theme_color(theme, "text_dim")};
                background-color: transparent;
            }}
            QPushButton#CardBrowserTitleThumbButton:hover {{
                color: {theme_color(theme, "accent")};
                background-color: {theme_color(theme, "titlebar_button_hover_bg")};
            }}
            QSlider#CardBrowserTitleThumbSlider::groove:horizontal,
            QSlider#CardBrowserTitleThumbSlider::add-page:horizontal {{
                background: rgba(71, 85, 105, 42);
                height: 3px;
                border-radius: 1px;
            }}
            QSlider#CardBrowserTitleThumbSlider::sub-page:horizontal {{
                background: rgba(71, 85, 105, 42);
                height: 3px;
                border-radius: 1px;
            }}
            QSlider#CardBrowserTitleThumbSlider::handle:horizontal {{
                background: rgba(71, 85, 105, 210);
                border: 1px solid {theme_color(theme, "panel_bg")};
                width: 14px;
                height: 14px;
                margin: -6px 0px;
                border-radius: 7px;
            }}
            {_single_slider_stylesheet("QSlider#KoiEditorRoundedSlider", theme, track_height=6, handle_size=16)}
            QLineEdit#CardBrowserTitleSearch {{
                background-color: {theme_color(theme, "field_bg")};
                color: {theme_color(theme, "text_value")};
                border: 1px solid {theme_color(theme, "field_border")};
                selection-background-color: {theme_color(theme, "selection_bg")};
                selection-color: {theme_color(theme, "selection_text")};
            }}
            QLineEdit#CardBrowserTitleSearch:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QLineEdit#CardBrowserTitleSearch:focus {{
                background-color: {theme_color(theme, "field_focus_bg")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QPushButton#TitleBarButton:hover {{
                background-color: {theme_color(theme, "titlebar_button_hover_bg")};
                color: {theme_color(theme, "titlebar_button_hover_text")};
                border-color: {theme_color(theme, "titlebar_button_hover_border")};
            }}
            QPushButton#TitleBarButton:pressed {{
                background-color: {theme_color(theme, "titlebar_button_pressed_bg")};
                color: {theme_color(theme, "titlebar_button_pressed_text")};
                border-color: {theme_color(theme, "titlebar_button_pressed_border")};
            }}
            QPushButton#TitleBarCloseButton:hover {{
                background-color: {theme_color(theme, "titlebar_close_hover_bg")};
                color: {theme_color(theme, "titlebar_close_hover_text")};
                border-color: {theme_color(theme, "titlebar_close_hover_border")};
            }}
            QPushButton#TitleBarCloseButton:pressed {{
                background-color: {theme_color(theme, "titlebar_close_pressed_bg")};
                color: {theme_color(theme, "titlebar_close_pressed_text")};
                border-color: {theme_color(theme, "titlebar_close_pressed_border")};
            }}
            QFrame#ThemedDialogShell {{
                background-color: {theme_color(theme, "dialog_bg")};
                border: 1px solid {theme_color(theme, "dialog_border")};
                border-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QFrame#ThemedDialogTitleBar {{
                background-color: {theme_color(theme, "titlebar_bg")};
                border-bottom: 1px solid {theme_color(theme, "titlebar_border")};
                border-top-left-radius: {theme_shape(theme, "radius_md")}px;
                border-top-right-radius: {theme_shape(theme, "radius_md")}px;
                border-bottom-left-radius: 0px;
                border-bottom-right-radius: 0px;
            }}
            QFrame#ThemedDialogContent {{
                background-color: {theme_color(theme, "dialog_bg")};
                border: none;
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
                border-bottom-left-radius: {theme_shape(theme, "radius_md")}px;
                border-bottom-right-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QLabel#ThemedDialogTitleLabel {{
                background: transparent;
                color: {theme_color(theme, "titlebar_text")};
                font-size: {theme_font(theme, "size_title")}px;
                font-weight: {theme_font(theme, "weight_title")};
            }}
            QLabel#ThemedDialogIconLabel {{
                background: transparent;
            }}
            QLabel#ThemedMessageIcon {{
                background: transparent;
                color: {theme_color(theme, "accent")};
                font-size: {theme_font(theme, "size_heading")}px;
                font-weight: {theme_font(theme, "weight_title")};
            }}
            QLabel#ThemedMessageText,
            QLabel#ThemedProgressLabel {{
                background: transparent;
                color: {theme_color(theme, "dialog_text")};
            }}
            QDialog QPushButton#TitleBarCloseButton {{
                background-color: transparent;
                border: none;
                border-radius: {min(4, theme_shape(theme, "radius_sm"))}px;
                color: {theme_color(theme, "titlebar_button")};
                font-size: {theme_font(theme, "size_control")}px;
                font-weight: {theme_font(theme, "weight_bold")};
                min-width: 18px;
                max-width: 18px;
                min-height: 18px;
                max-height: 18px;
                padding: 0px;
            }}
            QDialog QPushButton#TitleBarCloseButton:hover {{
                background-color: {theme_color(theme, "titlebar_close_hover_bg")};
                color: {theme_color(theme, "titlebar_close_hover_text")};
                border: none;
            }}
            QDialog QPushButton#TitleBarCloseButton:pressed {{
                background-color: {theme_color(theme, "titlebar_close_pressed_bg")};
                color: {theme_color(theme, "titlebar_close_pressed_text")};
                border: none;
            }}
            QDialog,
            QMessageBox,
            QProgressDialog,
            QFileDialog,
            QInputDialog {{
                background-color: {theme_color(theme, "dialog_bg")};
                color: {theme_color(theme, "dialog_text")};
                font-family: '{theme_font(theme, "family")}';
                font-size: {theme_font(theme, "size_base")}px;
            }}
            QDialog[themedDialog="true"] {{
                background: transparent;
                background-color: transparent;
                border: none;
            }}
            QDialog QWidget,
            QMessageBox QWidget,
            QProgressDialog QWidget,
            QFileDialog QWidget,
            QInputDialog QWidget {{
                background-color: {theme_color(theme, "dialog_bg")};
                color: {theme_color(theme, "dialog_text")};
            }}
            QDialog QLabel,
            QMessageBox QLabel,
            QProgressDialog QLabel,
            QFileDialog QLabel,
            QInputDialog QLabel {{
                background: transparent;
                color: {theme_color(theme, "dialog_text")};
            }}
            QProgressDialog QProgressBar,
            QDialog QProgressBar {{
                background-color: {theme_color(theme, "progress_bg")};
                border: 1px solid {theme_color(theme, "dialog_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                color: {theme_color(theme, "progress_text")};
                text-align: center;
                min-height: 16px;
                max-height: 16px;
                padding: 2px;
                font-size: {theme_font(theme, "size_small")}px;
                font-weight: {theme_font(theme, "weight_semibold")};
            }}
            QProgressDialog QProgressBar::chunk,
            QDialog QProgressBar::chunk {{
                background-color: {theme_color(theme, "progress_fill")};
                border-radius: {max(0, int(theme_shape(theme, "radius_sm")) - 2)}px;
                margin: 0px;
            }}
            QGroupBox#KoiSharePanel {{
                background-color: {theme_color(theme, "panel_bg")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QWidget#CheckinPage QScrollArea#CheckinConfigScroll,
            QWidget#CheckinPage QWidget#CheckinConfigViewport,
            QWidget#CheckinPage QWidget#CheckinConfigPage {{
                background-color: transparent;
            }}
            QWidget#CheckinPage QWidget#CheckinConfigPage QLabel#FormLabel {{
                font-size: 14px;
                padding-top: 8px;
            }}
            QWidget#CheckinPage QWidget#CheckinConfigPage QLabel#ToolHintLabel {{
                font-size: 13px;
                padding-top: 8px;
            }}
            QWidget#CheckinPage QTabWidget#KoiShareTabs QLineEdit,
            QWidget#CheckinPage QTabWidget#KoiShareTabs QTextEdit,
            QWidget#CheckinPage QTabWidget#KoiShareTabs QComboBox {{
                font-size: 14px;
                padding: 8px 12px;
            }}
            QWidget#CheckinPage QTabWidget#KoiShareTabs QCheckBox {{
                font-size: 14px;
            }}
            QGroupBox#KoiShareQueuePanel {{
                background-color: {theme_color(theme, "queue_panel_bg")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QWidget#CheckinPage QGroupBox#KoiSharePanel QLabel#CheckinSiteTitle {{
                color: {theme_color(theme, "text_strong")};
                font-size: 24px;
                font-weight: 500;
                padding: 0px;
            }}
            QWidget#CheckinPage QGroupBox#KoiSharePanel QLabel#CheckinLastRunLabel {{
                color: {theme_color(theme, "text_muted")};
                font-size: 12px;
                font-weight: 700;
                padding: 0px;
            }}
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge,
            QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge {{
                color: {theme_color(theme, "queue_badge_text")};
                background-color: {theme_color(theme, "queue_badge_bg")};
                border: 2px solid {theme_color(theme, "queue_badge_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                padding: 3px 12px;
                font-size: 11px;
                font-weight: 900;
            }}
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge {{
                color: {theme_color(theme, "checkin_status_text")};
                background-color: {theme_color(theme, "checkin_status_bg")};
                border-color: {theme_color(theme, "checkin_status_border")};
                padding: 4px 16px;
                font-size: 11px;
            }}
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="running"] {{
                border-color: {theme_color(theme, "checkin_status_running_border")};
            }}
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="success"] {{
                color: {theme_color(theme, "checkin_status_success_text")};
                border-color: {theme_color(theme, "checkin_status_success_border")};
            }}
            QGroupBox#KoiSharePanel QLabel#QueueCountBadge[checkinState="error"] {{
                color: {theme_color(theme, "checkin_status_error_text")};
                border-color: {theme_color(theme, "checkin_status_error_border")};
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinCookieState {{
                color: {theme_color(theme, "checkin_cookie_text")};
                background-color: {theme_color(theme, "checkin_cookie_bg")};
                border: 2px solid {theme_color(theme, "checkin_cookie_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                padding: 2px 8px;
                font-size: 10px;
                font-weight: 900;
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinCookieState[cookieSaved="true"] {{
                color: {theme_color(theme, "checkin_cookie_saved_text")};
                border-color: {theme_color(theme, "checkin_cookie_saved_border")};
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinFeaturePill {{
                color: {theme_color(theme, "checkin_feature_text")};
                background-color: {theme_color(theme, "checkin_feature_bg")};
                border: 1px solid {theme_color(theme, "checkin_feature_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                padding: 2px 9px;
                font-size: 11px;
                font-weight: 800;
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinFeaturePill[waterEnabled="true"] {{
                color: {theme_color(theme, "checkin_feature_enabled_text")};
                border-color: {theme_color(theme, "checkin_feature_enabled_border")};
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinFeatureSummary {{
                color: {theme_color(theme, "checkin_feature_text")};
                font-size: 13px;
                font-weight: 900;
                padding-top: 1px;
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinFeatureSummary[waterEnabled="true"] {{
                color: {theme_color(theme, "checkin_feature_enabled_text")};
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinReadyHint {{
                color: {theme_color(theme, "checkin_ready_text")};
                font-size: 12px;
                font-weight: 700;
                padding-top: 1px;
            }}
            QGroupBox#KoiSharePanel QLabel#CheckinReadyHint[ready="true"] {{
                color: {theme_color(theme, "checkin_ready_ok_text")};
            }}
            QGroupBox#KoiSharePanel[cutCornerPanel="true"],
            QGroupBox#KoiShareQueuePanel[cutCornerPanel="true"] {{
                background-color: transparent;
                border: none;
                border-radius: 0px;
            }}
            QGroupBox#KoiSharePanel:hover,
            QGroupBox#KoiShareQueuePanel:hover {{
                border-color: {theme_color(theme, "panel_border_hover")};
            }}
            QListWidget#TaskQueue {{
                background-color: {theme_color(theme, "queue_bg")};
                border-color: {theme_color(theme, "queue_border")};
            }}
            QListWidget#FastPlainQueue {{
                background-color: {theme_color(theme, "queue_bg")};
                border-color: {theme_color(theme, "queue_border")};
                color: {theme_color(theme, "report_text")};
                selection-background-color: {theme_color(theme, "selection_bg")};
                selection-color: {theme_color(theme, "selection_text")};
            }}
            QListWidget#FastPlainQueue::item {{
                background-color: transparent;
                color: {theme_color(theme, "report_text")};
            }}
            QListWidget#FastPlainQueue::item:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                color: {theme_color(theme, "text_strong")};
            }}
            QListWidget#FastPlainQueue::item:selected {{
                background-color: {theme_color(theme, "selection_bg")};
                color: {theme_color(theme, "selection_text")};
            }}
            QLineEdit#PathLineEdit[readOnly="true"],
            QComboBox#PathComboBox {{
                background-color: {theme_color(theme, "field_bg_alt")};
            }}
            QProgressBar#TaskProgressBar {{
                background-color: {theme_color(theme, "progress_bg")};
                border-color: {theme_color(theme, "field_border")};
                color: {theme_color(theme, "progress_text")};
            }}
            QProgressBar#TaskProgressBar::chunk {{
                background-color: {theme_color(theme, "progress_fill")};
            }}
            QWidget#LogPage QTextEdit#LogConsole,
            QWidget#KoiScenePage QTextEdit,
            QWidget#KoiZipmodPage QTextEdit,
            QWidget#KoiEditorPage QTextEdit,
            QWidget#UnpackToolPane QTextEdit,
            QWidget#PackToolPane QTextEdit,
            QTabWidget#KoiShareTabs QTextEdit,
            QTextEdit#LogText,
            QTextEdit#LogConsole {{
                background-color: {theme_color(theme, "queue_bg")};
                border-color: {theme_color(theme, "queue_border")};
                color: {theme_color(theme, "report_text")};
                font-size: {REPORT_TEXT_FONT_SIZE}px;
                selection-background-color: {theme_color(theme, "selection_bg")};
                selection-color: {theme_color(theme, "selection_text")};
                placeholder-text-color: {theme_color(theme, "placeholder_text")};
            }}
            QTextEdit,
            QListWidget,
            QLineEdit,
            QComboBox,
            QSpinBox,
            QDialog QTextEdit,
            QDialog QListWidget,
            QDialog QLineEdit,
            QDialog QComboBox,
            QDialog QSpinBox,
            QProgressDialog QTextEdit,
            QProgressDialog QListWidget,
            QProgressDialog QLineEdit,
            QProgressDialog QComboBox,
            QProgressDialog QSpinBox,
            QWidget#LogPage QLineEdit,
            QWidget#KoiEditorPage QLineEdit,
            QWidget#KoiEditorPage QComboBox,
            QWidget#KoiEditorPage QSpinBox,
            QWidget#UnpackToolPane QLineEdit,
            QWidget#UnpackToolPane QComboBox,
            QWidget#UnpackToolPane QSpinBox,
            QWidget#PackToolPane QLineEdit,
            QWidget#PackToolPane QComboBox,
            QWidget#PackToolPane QSpinBox,
            QTabWidget#KoiShareTabs QLineEdit,
            QTabWidget#KoiShareTabs QComboBox,
            QTabWidget#KoiShareTabs QSpinBox,
            QWidget#SettingsPage QLineEdit,
            QWidget#SettingsPage QComboBox,
            QWidget#SettingsPage QSpinBox {{
                background-color: {theme_color(theme, "field_bg")};
                border-color: {theme_color(theme, "field_border")};
                color: {theme_color(theme, "text_value")};
                selection-background-color: {theme_color(theme, "selection_bg")};
                selection-color: {theme_color(theme, "selection_text")};
            }}
            QTextEdit {{
                font-size: {REPORT_TEXT_FONT_SIZE}px;
            }}
            QTextEdit:hover,
            QListWidget:hover,
            QLineEdit:hover,
            QComboBox:hover,
            QComboBox#ValueComboBox:hover,
            QSpinBox:hover,
            QDialog QTextEdit:hover,
            QDialog QListWidget:hover,
            QDialog QLineEdit:hover,
            QDialog QComboBox:hover,
            QDialog QSpinBox:hover,
            QProgressDialog QTextEdit:hover,
            QProgressDialog QListWidget:hover,
            QProgressDialog QLineEdit:hover,
            QProgressDialog QComboBox:hover,
            QProgressDialog QSpinBox:hover,
            QWidget#LogPage QLineEdit:hover,
            QWidget#KoiEditorPage QLineEdit:hover,
            QWidget#KoiEditorPage QComboBox:hover,
            QWidget#KoiEditorPage QComboBox#ValueComboBox:hover,
            QWidget#KoiEditorPage QSpinBox:hover,
            QWidget#KoiScenePage QLineEdit:hover,
            QWidget#KoiScenePage QComboBox:hover,
            QWidget#KoiScenePage QComboBox#ValueComboBox:hover,
            QWidget#KoiScenePage QSpinBox:hover,
            QWidget#KoiZipmodPage QLineEdit:hover,
            QWidget#KoiZipmodPage QComboBox:hover,
            QWidget#KoiZipmodPage QComboBox#ValueComboBox:hover,
            QWidget#KoiZipmodPage QSpinBox:hover,
            QWidget#UnpackToolPane QLineEdit:hover,
            QWidget#UnpackToolPane QComboBox:hover,
            QWidget#UnpackToolPane QComboBox#ValueComboBox:hover,
            QWidget#UnpackToolPane QSpinBox:hover,
            QWidget#PackToolPane QLineEdit:hover,
            QWidget#PackToolPane QComboBox:hover,
            QWidget#PackToolPane QComboBox#ValueComboBox:hover,
            QWidget#PackToolPane QSpinBox:hover,
            QTabWidget#KoiShareTabs QLineEdit:hover,
            QTabWidget#KoiShareTabs QComboBox:hover,
            QTabWidget#KoiShareTabs QSpinBox:hover,
            QWidget#SettingsPage QLineEdit:hover,
            QWidget#SettingsPage QComboBox:hover,
            QWidget#SettingsPage QSpinBox:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QTextEdit:focus,
            QListWidget:focus,
            QLineEdit:focus,
            QComboBox:focus,
            QComboBox#ValueComboBox:focus,
            QSpinBox:focus,
            QDialog QTextEdit:focus,
            QDialog QListWidget:focus,
            QDialog QLineEdit:focus,
            QDialog QComboBox:focus,
            QDialog QSpinBox:focus,
            QProgressDialog QTextEdit:focus,
            QProgressDialog QListWidget:focus,
            QProgressDialog QLineEdit:focus,
            QProgressDialog QComboBox:focus,
            QProgressDialog QSpinBox:focus,
            QWidget#LogPage QLineEdit:focus,
            QWidget#KoiEditorPage QLineEdit:focus,
            QWidget#KoiEditorPage QComboBox:focus,
            QWidget#KoiEditorPage QComboBox#ValueComboBox:focus,
            QWidget#KoiEditorPage QSpinBox:focus,
            QWidget#KoiScenePage QLineEdit:focus,
            QWidget#KoiScenePage QComboBox:focus,
            QWidget#KoiScenePage QComboBox#ValueComboBox:focus,
            QWidget#KoiScenePage QSpinBox:focus,
            QWidget#KoiZipmodPage QLineEdit:focus,
            QWidget#KoiZipmodPage QComboBox:focus,
            QWidget#KoiZipmodPage QComboBox#ValueComboBox:focus,
            QWidget#KoiZipmodPage QSpinBox:focus,
            QWidget#UnpackToolPane QLineEdit:focus,
            QWidget#UnpackToolPane QComboBox:focus,
            QWidget#UnpackToolPane QComboBox#ValueComboBox:focus,
            QWidget#UnpackToolPane QSpinBox:focus,
            QWidget#PackToolPane QLineEdit:focus,
            QWidget#PackToolPane QComboBox:focus,
            QWidget#PackToolPane QComboBox#ValueComboBox:focus,
            QWidget#PackToolPane QSpinBox:focus,
            QTabWidget#KoiShareTabs QLineEdit:focus,
            QTabWidget#KoiShareTabs QComboBox:focus,
            QTabWidget#KoiShareTabs QSpinBox:focus,
            QWidget#SettingsPage QLineEdit:focus,
            QWidget#SettingsPage QComboBox:focus,
            QWidget#SettingsPage QSpinBox:focus {{
                background-color: {theme_color(theme, "field_focus_bg")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QLineEdit#PathLineEdit[readOnly="true"],
            QComboBox#PathComboBox,
            QTabWidget#KoiShareTabs QLineEdit[readOnly="true"] {{
                background-color: {theme_color(theme, "field_bg_alt")};
                color: {theme_color(theme, "path_text")};
            }}
            QLineEdit#PathLineEdit[readOnly="true"]:hover,
            QComboBox#PathComboBox:hover,
            QTabWidget#KoiShareTabs QLineEdit[readOnly="true"]:hover {{
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
                color: {theme_color(theme, "path_text")};
            }}
            QWidget#SettingsPage QLineEdit#PathLineEdit,
            QWidget#SettingsPage QLineEdit#PathLineEdit[readOnly="true"] {{
                color: {theme_color(theme, "path_text")};
                background-color: {theme_color(theme, "field_bg_alt")};
                border-color: {theme_color(theme, "field_border")};
            }}
            QWidget#SettingsPage QLineEdit#PathLineEdit:hover,
            QWidget#SettingsPage QLineEdit#PathLineEdit[readOnly="true"]:hover {{
                color: {theme_color(theme, "path_text")};
                background-color: {theme_color(theme, "field_hover_bg")};
                border-color: {theme_color(theme, "field_border_hover")};
            }}
            QWidget#SettingsPage QLineEdit#PathLineEdit:focus,
            QWidget#SettingsPage QLineEdit#PathLineEdit[readOnly="true"]:focus {{
                color: {theme_color(theme, "path_text")};
                background-color: {theme_color(theme, "field_focus_bg")};
                border-color: {theme_color(theme, "field_border")};
            }}
            QComboBox:on,
            QComboBox:pressed,
            QComboBox#PathComboBox:on,
            QComboBox#PathComboBox:pressed,
            QComboBox#ValueComboBox:on,
            QComboBox#ValueComboBox:pressed,
            QDialog QComboBox:on,
            QDialog QComboBox:pressed,
            QProgressDialog QComboBox:on,
            QProgressDialog QComboBox:pressed,
            QWidget#KoiEditorPage QComboBox:on,
            QWidget#KoiEditorPage QComboBox:pressed,
            QWidget#KoiEditorPage QComboBox#ValueComboBox:on,
            QWidget#KoiEditorPage QComboBox#ValueComboBox:pressed,
            QWidget#KoiScenePage QComboBox:on,
            QWidget#KoiScenePage QComboBox:pressed,
            QWidget#KoiScenePage QComboBox#ValueComboBox:on,
            QWidget#KoiScenePage QComboBox#ValueComboBox:pressed,
            QWidget#KoiZipmodPage QComboBox:on,
            QWidget#KoiZipmodPage QComboBox:pressed,
            QWidget#KoiZipmodPage QComboBox#ValueComboBox:on,
            QWidget#KoiZipmodPage QComboBox#ValueComboBox:pressed,
            QWidget#UnpackToolPane QComboBox:on,
            QWidget#UnpackToolPane QComboBox:pressed,
            QWidget#UnpackToolPane QComboBox#ValueComboBox:on,
            QWidget#UnpackToolPane QComboBox#ValueComboBox:pressed,
            QWidget#PackToolPane QComboBox:on,
            QWidget#PackToolPane QComboBox:pressed,
            QWidget#PackToolPane QComboBox#ValueComboBox:on,
            QWidget#PackToolPane QComboBox#ValueComboBox:pressed,
            QTabWidget#KoiShareTabs QComboBox:on,
            QTabWidget#KoiShareTabs QComboBox:pressed,
            QWidget#SettingsPage QComboBox:on,
            QWidget#SettingsPage QComboBox:pressed {{
                background-color: {theme_color(theme, "combo_open_bg")};
                border-color: {theme_color(theme, "combo_open_border")};
                color: {theme_color(theme, "combo_open_text")};
                selection-background-color: {theme_color(theme, "combo_selected_bg")};
                selection-color: {theme_color(theme, "combo_selected_text")};
            }}
            QComboBox::drop-down,
            QComboBox#PathComboBox::drop-down,
            QComboBox#ValueComboBox::drop-down,
            QDialog QComboBox::drop-down,
            QProgressDialog QComboBox::drop-down,
            QWidget#KoiEditorPage QComboBox::drop-down,
            QWidget#KoiScenePage QComboBox::drop-down,
            QWidget#KoiZipmodPage QComboBox::drop-down,
            QWidget#UnpackToolPane QComboBox::drop-down,
            QWidget#PackToolPane QComboBox::drop-down,
            QWidget#SettingsPage QComboBox::drop-down,
            QTabWidget#KoiShareTabs QComboBox::drop-down {{
                border-left: 1px solid {theme_color(theme, "combo_arrow_border")};
                background-color: {theme_color(theme, "combo_arrow_bg")};
                border-top-right-radius: {theme_shape(theme, "radius_sm")}px;
                border-bottom-right-radius: {theme_shape(theme, "radius_sm")}px;
            }}
            /* ValueComboBox uses the larger input radius in the base field
               rule; keep its arrow subcontrol clipped to the same corners. */
            QComboBox#ValueComboBox::drop-down {{
                border-top-right-radius: {theme_shape(theme, "radius_md")}px;
                border-bottom-right-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QComboBox::drop-down:hover,
            QComboBox#PathComboBox::drop-down:hover,
            QComboBox#ValueComboBox::drop-down:hover,
            QDialog QComboBox::drop-down:hover,
            QProgressDialog QComboBox::drop-down:hover,
            QWidget#KoiEditorPage QComboBox::drop-down:hover,
            QWidget#KoiScenePage QComboBox::drop-down:hover,
            QWidget#KoiZipmodPage QComboBox::drop-down:hover,
            QWidget#UnpackToolPane QComboBox::drop-down:hover,
            QWidget#PackToolPane QComboBox::drop-down:hover,
            QWidget#SettingsPage QComboBox::drop-down:hover,
            QTabWidget#KoiShareTabs QComboBox::drop-down:hover {{
                background-color: {theme_color(theme, "combo_arrow_hover_bg")};
                border-left-color: {theme_color(theme, "field_border_hover")};
            }}
            QComboBox::drop-down:on,
            QComboBox::drop-down:pressed,
            QComboBox#PathComboBox::drop-down:on,
            QComboBox#PathComboBox::drop-down:pressed,
            QComboBox#ValueComboBox::drop-down:on,
            QComboBox#ValueComboBox::drop-down:pressed,
            QDialog QComboBox::drop-down:on,
            QDialog QComboBox::drop-down:pressed,
            QProgressDialog QComboBox::drop-down:on,
            QProgressDialog QComboBox::drop-down:pressed,
            QWidget#KoiEditorPage QComboBox::drop-down:on,
            QWidget#KoiEditorPage QComboBox::drop-down:pressed,
            QWidget#KoiScenePage QComboBox::drop-down:on,
            QWidget#KoiScenePage QComboBox::drop-down:pressed,
            QWidget#KoiZipmodPage QComboBox::drop-down:on,
            QWidget#KoiZipmodPage QComboBox::drop-down:pressed,
            QWidget#UnpackToolPane QComboBox::drop-down:on,
            QWidget#UnpackToolPane QComboBox::drop-down:pressed,
            QWidget#PackToolPane QComboBox::drop-down:on,
            QWidget#PackToolPane QComboBox::drop-down:pressed,
            QWidget#SettingsPage QComboBox::drop-down:on,
            QWidget#SettingsPage QComboBox::drop-down:pressed,
            QTabWidget#KoiShareTabs QComboBox::drop-down:on,
            QTabWidget#KoiShareTabs QComboBox::drop-down:pressed {{
                background-color: {theme_color(theme, "combo_arrow_open_bg")};
                border-left-color: {theme_color(theme, "combo_open_border")};
            }}
            QWidget#PluginManagerPage QComboBox#ValueComboBox::drop-down,
            QWidget#PluginManagerPage QComboBox#ValueComboBox::drop-down:hover,
            QWidget#PluginManagerPage QComboBox#ValueComboBox::drop-down:on,
            QWidget#PluginManagerPage QComboBox#ValueComboBox::drop-down:pressed {{
                background: transparent;
                background-color: transparent;
                border-left: 1px solid {theme_color(theme, "combo_arrow_border")};
                border-top-right-radius: {theme_shape(theme, "radius_sm")}px;
                border-bottom-right-radius: {theme_shape(theme, "radius_sm")}px;
            }}
            QComboBox::down-arrow,
            QComboBox#PathComboBox::down-arrow,
            QComboBox#ValueComboBox::down-arrow,
            QDialog QComboBox::down-arrow,
            QProgressDialog QComboBox::down-arrow,
            QWidget#KoiEditorPage QComboBox::down-arrow,
            QWidget#KoiScenePage QComboBox::down-arrow,
            QWidget#KoiZipmodPage QComboBox::down-arrow,
            QWidget#UnpackToolPane QComboBox::down-arrow,
            QWidget#PackToolPane QComboBox::down-arrow,
            QWidget#SettingsPage QComboBox::down-arrow,
            QTabWidget#KoiShareTabs QComboBox::down-arrow {{
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid {theme_color(theme, "accent_soft")};
                margin-right: 8px;
            }}
            QComboBox:hover::down-arrow,
            QComboBox:focus::down-arrow,
            QComboBox::down-arrow:on,
            QComboBox::down-arrow:pressed,
            QComboBox#PathComboBox:hover::down-arrow,
            QComboBox#PathComboBox:focus::down-arrow,
            QComboBox#PathComboBox::down-arrow:on,
            QComboBox#PathComboBox::down-arrow:pressed,
            QComboBox#ValueComboBox:hover::down-arrow,
            QComboBox#ValueComboBox:focus::down-arrow,
            QComboBox#ValueComboBox::down-arrow:on,
            QComboBox#ValueComboBox::down-arrow:pressed,
            QDialog QComboBox:hover::down-arrow,
            QDialog QComboBox:focus::down-arrow,
            QDialog QComboBox::down-arrow:on,
            QDialog QComboBox::down-arrow:pressed,
            QProgressDialog QComboBox:hover::down-arrow,
            QProgressDialog QComboBox:focus::down-arrow,
            QProgressDialog QComboBox::down-arrow:on,
            QProgressDialog QComboBox::down-arrow:pressed,
            QWidget#KoiEditorPage QComboBox:hover::down-arrow,
            QWidget#KoiEditorPage QComboBox:focus::down-arrow,
            QWidget#KoiEditorPage QComboBox::down-arrow:on,
            QWidget#KoiEditorPage QComboBox::down-arrow:pressed,
            QWidget#KoiScenePage QComboBox:hover::down-arrow,
            QWidget#KoiScenePage QComboBox:focus::down-arrow,
            QWidget#KoiScenePage QComboBox::down-arrow:on,
            QWidget#KoiScenePage QComboBox::down-arrow:pressed,
            QWidget#KoiZipmodPage QComboBox:hover::down-arrow,
            QWidget#KoiZipmodPage QComboBox:focus::down-arrow,
            QWidget#KoiZipmodPage QComboBox::down-arrow:on,
            QWidget#KoiZipmodPage QComboBox::down-arrow:pressed,
            QWidget#UnpackToolPane QComboBox:hover::down-arrow,
            QWidget#UnpackToolPane QComboBox:focus::down-arrow,
            QWidget#UnpackToolPane QComboBox::down-arrow:on,
            QWidget#UnpackToolPane QComboBox::down-arrow:pressed,
            QWidget#PackToolPane QComboBox:hover::down-arrow,
            QWidget#PackToolPane QComboBox:focus::down-arrow,
            QWidget#PackToolPane QComboBox::down-arrow:on,
            QWidget#PackToolPane QComboBox::down-arrow:pressed,
            QWidget#SettingsPage QComboBox:hover::down-arrow,
            QWidget#SettingsPage QComboBox:focus::down-arrow,
            QWidget#SettingsPage QComboBox::down-arrow:on,
            QWidget#SettingsPage QComboBox::down-arrow:pressed,
            QTabWidget#KoiShareTabs QComboBox:hover::down-arrow,
            QTabWidget#KoiShareTabs QComboBox:focus::down-arrow,
            QTabWidget#KoiShareTabs QComboBox::down-arrow:on,
            QTabWidget#KoiShareTabs QComboBox::down-arrow:pressed {{
                border-top-color: {theme_color(theme, "accent")};
            }}
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab {{
                background: transparent;
                background-color: transparent;
                border: none;
                border-bottom: 2px solid transparent;
                border-radius: 0px;
                color: {theme_color(theme, "text_muted")};
                border-bottom-color: transparent;
            }}
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:hover {{
                background: transparent;
                background-color: transparent;
                color: {theme_color(theme, "text_value")};
                border-bottom-color: {theme_color(theme, "panel_border_hover")};
            }}
            QWidget#KoiEditorPage QTabWidget#KoiEditorTabs QTabBar::tab:selected {{
                background: transparent;
                background-color: transparent;
                color: {theme_color(theme, "accent")};
                border-bottom-color: {theme_color(theme, "accent")};
            }}
            QLineEdit::placeholder,
            QLineEdit#PathLineEdit::placeholder,
            QLineEdit#ValueLineEdit::placeholder,
            QDialog QLineEdit::placeholder,
            QProgressDialog QLineEdit::placeholder,
            QWidget#LogPage QLineEdit::placeholder,
            QWidget#KoiScenePage QLineEdit::placeholder,
            QWidget#KoiZipmodPage QLineEdit::placeholder,
            QTabWidget#KoiShareTabs QLineEdit::placeholder {{
                color: {theme_color(theme, "placeholder_text")};
            }}
            QTextEdit:disabled,
            QListWidget:disabled,
            QLineEdit:disabled,
            QComboBox:disabled,
            QSpinBox:disabled,
            QDialog QTextEdit:disabled,
            QDialog QListWidget:disabled,
            QDialog QLineEdit:disabled,
            QDialog QComboBox:disabled,
            QDialog QSpinBox:disabled,
            QProgressDialog QTextEdit:disabled,
            QProgressDialog QListWidget:disabled,
            QProgressDialog QLineEdit:disabled,
            QProgressDialog QComboBox:disabled,
            QProgressDialog QSpinBox:disabled,
            QWidget#LogPage QLineEdit:disabled,
            QWidget#KoiScenePage QLineEdit:disabled,
            QWidget#KoiScenePage QComboBox:disabled,
            QWidget#KoiScenePage QSpinBox:disabled,
            QWidget#KoiZipmodPage QLineEdit:disabled,
            QWidget#KoiZipmodPage QComboBox:disabled,
            QWidget#KoiZipmodPage QSpinBox:disabled,
            QTabWidget#KoiShareTabs QLineEdit:disabled,
            QTabWidget#KoiShareTabs QComboBox:disabled,
            QTabWidget#KoiShareTabs QSpinBox:disabled,
            QWidget#SettingsPage QLineEdit:disabled,
            QWidget#SettingsPage QComboBox:disabled,
            QWidget#SettingsPage QSpinBox:disabled {{
                background-color: {theme_color(theme, "field_disabled_bg")};
                border-color: {theme_color(theme, "panel_border")};
                color: {theme_color(theme, "disabled_text")};
            }}
            QComboBox QAbstractItemView,
            QComboBox#PathComboBox QAbstractItemView,
            QComboBox#ValueComboBox QAbstractItemView,
            QListView#ComboPopupView,
            QDialog QComboBox QAbstractItemView,
            QProgressDialog QComboBox QAbstractItemView,
            QWidget#KoiEditorPage QComboBox QAbstractItemView,
            QWidget#KoiScenePage QComboBox QAbstractItemView,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView,
            QWidget#SettingsPage QComboBox QAbstractItemView,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView {{
                background-color: {theme_color(theme, "combo_popup_bg")};
                color: {theme_color(theme, "combo_popup_text")};
                border: 1px solid {theme_color(theme, "field_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                outline: 0px;
                selection-background-color: {theme_color(theme, "combo_selected_bg")};
                selection-color: {theme_color(theme, "combo_selected_text")};
                show-decoration-selected: 0;
            }}
            QComboBox QAbstractItemView::item,
            QListView#ComboPopupView::item,
            QDialog QComboBox QAbstractItemView::item,
            QProgressDialog QComboBox QAbstractItemView::item,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item,
            QWidget#SettingsPage QComboBox QAbstractItemView::item,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item {{
                color: {theme_color(theme, "combo_popup_text")};
                background: transparent;
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QComboBox QAbstractItemView::item:hover,
            QComboBox QAbstractItemView::item:selected,
            QListView#ComboPopupView::item:hover,
            QListView#ComboPopupView::item:selected,
            QDialog QComboBox QAbstractItemView::item:hover,
            QDialog QComboBox QAbstractItemView::item:selected,
            QProgressDialog QComboBox QAbstractItemView::item:hover,
            QProgressDialog QComboBox QAbstractItemView::item:selected,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:selected,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:hover,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:selected,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:hover,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:selected,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:hover,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:selected {{
                background-color: {theme_color(theme, "combo_selected_bg")};
                color: {theme_color(theme, "combo_selected_text")};
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QComboBox QAbstractItemView::item:focus,
            QListView#ComboPopupView::item:focus,
            QDialog QComboBox QAbstractItemView::item:focus,
            QProgressDialog QComboBox QAbstractItemView::item:focus,
            QWidget#KoiEditorPage QComboBox QAbstractItemView::item:focus,
            QWidget#KoiScenePage QComboBox QAbstractItemView::item:focus,
            QWidget#KoiZipmodPage QComboBox QAbstractItemView::item:focus,
            QWidget#SettingsPage QComboBox QAbstractItemView::item:focus,
            QTabWidget#KoiShareTabs QComboBox QAbstractItemView::item:focus {{
                border: none;
                border-radius: 0px;
                outline: 0px;
            }}
            QTextEdit[cutCornerField="true"],
            QListWidget[cutCornerField="true"],
            QLineEdit[cutCornerField="true"],
            QComboBox[cutCornerField="true"],
            QSpinBox[cutCornerField="true"] {{
                border: none;
                border-radius: 0px;
            }}
            QTableWidget,
            QTableView,
            QTreeWidget,
            QTableWidget#KoiCardTable,
            QWidget#KoiZipmodPage QTableWidget,
            QTreeWidget#KoiReconcileDiffTree {{
                background-color: {theme_color(theme, "table_bg")};
                background-clip: border;
                alternate-background-color: {theme_color(theme, "table_bg_alt")};
                color: {theme_color(theme, "table_text")};
                border: 1px solid {theme_color(theme, "table_border")};
                border-radius: {theme_shape(theme, "radius_md")}px;
                gridline-color: {theme_color(theme, "table_grid")};
                selection-background-color: {theme_color(theme, "table_selection_bg")};
                selection-color: {theme_color(theme, "table_selection_text")};
            }}
            QTabWidget#KoiShareTabs QTreeWidget#KoiReconcileDiffTree {{
                padding-bottom: 6px;
            }}
            QTableWidget::viewport,
            QTableView::viewport,
            QTreeWidget::viewport,
            QTreeWidget#KoiReconcileDiffTree::viewport {{
                background-color: {theme_color(theme, "table_bg")};
                border-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QTableWidget::item,
            QTableView::item,
            QTreeWidget::item,
            QTreeWidget#KoiReconcileDiffTree::item {{
                background: transparent;
                color: {theme_color(theme, "table_text")};
                border: none;
            }}
            QTableWidget::item:selected,
            QTableView::item:selected,
            QTreeWidget::item:selected,
            QTreeWidget#KoiReconcileDiffTree::item:selected {{
                background-color: {theme_color(theme, "table_selection_bg")};
                color: {theme_color(theme, "table_selection_text")};
            }}
            QHeaderView::section,
            QWidget#KoiZipmodPage QHeaderView::section,
            QTreeWidget#KoiReconcileDiffTree QHeaderView::section {{
                background-color: {theme_color(theme, "table_header_bg")};
                color: {theme_color(theme, "table_header_text")};
                border: none;
                border-right: 1px solid {theme_color(theme, "table_header_border")};
                border-bottom: 1px solid {theme_color(theme, "table_header_border")};
            }}
            QHeaderView,
            QWidget#KoiZipmodPage QHeaderView,
            QTreeWidget#KoiReconcileDiffTree QHeaderView {{
                background: transparent;
            }}
            QHeaderView::section:first,
            QWidget#KoiZipmodPage QHeaderView::section:first,
            QTreeWidget#KoiReconcileDiffTree QHeaderView::section:first,
            QTableCornerButton::section {{
                border-top-left-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QHeaderView::section:last,
            QWidget#KoiZipmodPage QHeaderView::section:last,
            QTreeWidget#KoiReconcileDiffTree QHeaderView::section:last {{
                border-top-right-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QHeaderView::section:vertical:last,
            QWidget#KoiZipmodPage QHeaderView::section:vertical:last,
            QTreeWidget#KoiReconcileDiffTree QHeaderView::section:vertical:last {{
                border-top-right-radius: 0px;
            }}
            QTableCornerButton::section {{
                background-color: {theme_color(theme, "table_corner_bg")};
                border: none;
                border-right: 1px solid {theme_color(theme, "table_header_border")};
                border-bottom: 1px solid {theme_color(theme, "table_header_border")};
            }}
            QTreeWidget#KoiReconcileDiffTree::branch {{
                background-color: {theme_color(theme, "table_bg")};
            }}
            QCheckBox,
            QWidget#UnpackToolPane QCheckBox,
            QWidget#PackToolPane QCheckBox,
            QTabWidget#KoiShareTabs QCheckBox {{
                color: {theme_color(theme, "checkbox_text")};
            }}
            QCheckBox::indicator,
            QWidget#UnpackToolPane QCheckBox::indicator,
            QWidget#PackToolPane QCheckBox::indicator,
            QTabWidget#KoiShareTabs QCheckBox::indicator,
            QCheckBox#MissingModPersonCheck::indicator {{
                background-color: {theme_color(theme, "checkbox_indicator_bg")};
                border: 1px solid {theme_color(theme, "checkbox_indicator_border")};
            }}
            QCheckBox::indicator:hover,
            QWidget#UnpackToolPane QCheckBox::indicator:hover,
            QWidget#PackToolPane QCheckBox::indicator:hover,
            QTabWidget#KoiShareTabs QCheckBox::indicator:hover,
            QCheckBox#MissingModPersonCheck::indicator:hover {{
                background-color: {theme_color(theme, "checkbox_indicator_hover_bg")};
                border-color: {theme_color(theme, "checkbox_indicator_hover_border")};
            }}
            QCheckBox::indicator:checked,
            QWidget#UnpackToolPane QCheckBox::indicator:checked,
            QWidget#PackToolPane QCheckBox::indicator:checked,
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked,
            QCheckBox#MissingModPersonCheck::indicator:checked {{
                background-color: {theme_color(theme, "checkbox_checked_bg")};
                border: 1px solid {theme_color(theme, "checkbox_checked_border")};
            }}
            QCheckBox::indicator:checked:hover,
            QWidget#UnpackToolPane QCheckBox::indicator:checked:hover,
            QWidget#PackToolPane QCheckBox::indicator:checked:hover,
            QTabWidget#KoiShareTabs QCheckBox::indicator:checked:hover,
            QCheckBox#MissingModPersonCheck::indicator:checked:hover {{
                background-color: {theme_color(theme, "checkbox_checked_hover_bg")};
                border-color: {theme_color(theme, "checkbox_checked_hover_border")};
            }}
            QCheckBox:disabled,
            QWidget#UnpackToolPane QCheckBox:disabled,
            QWidget#PackToolPane QCheckBox:disabled,
            QTabWidget#KoiShareTabs QCheckBox:disabled {{
                color: {theme_color(theme, "checkbox_disabled_text")};
            }}
            QCheckBox::indicator:disabled,
            QWidget#UnpackToolPane QCheckBox::indicator:disabled,
            QWidget#PackToolPane QCheckBox::indicator:disabled,
            QTabWidget#KoiShareTabs QCheckBox::indicator:disabled,
            QCheckBox#MissingModPersonCheck::indicator:disabled {{
                background-color: {theme_color(theme, "field_disabled_bg")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QPushButton,
            QMessageBox QPushButton,
            QDialog QPushButton,
            QWidget#SettingsPage QPushButton,
            QWidget#LogPage QPushButton,
            QWidget#KoiScenePage QPushButton,
            QWidget#CheckinPage QPushButton,
            QWidget#KoiZipmodPage QPushButton,
            QWidget#KoiEditorPage QPushButton,
            QWidget#UnpackToolPane QPushButton,
            QWidget#PackToolPane QPushButton,
            QTabWidget#KoiShareTabs QPushButton,
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton {{
                background-color: {theme_color(theme, "button_bg")};
                color: {theme_color(theme, "button_text")};
                border-color: {theme_color(theme, "button_border")};
            }}
            QPushButton:hover,
            QMessageBox QPushButton:hover,
            QDialog QPushButton:hover,
            QWidget#SettingsPage QPushButton:hover,
            QWidget#LogPage QPushButton:hover,
            QWidget#KoiScenePage QPushButton:hover,
            QWidget#CheckinPage QPushButton:hover,
            QWidget#KoiZipmodPage QPushButton:hover,
            QWidget#KoiEditorPage QPushButton:hover,
            QWidget#UnpackToolPane QPushButton:hover,
            QWidget#PackToolPane QPushButton:hover,
            QTabWidget#KoiShareTabs QPushButton:hover,
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:hover,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:hover {{
                background-color: {theme_color(theme, "button_bg_hover")};
                color: {theme_color(theme, "button_hover_text")};
                border-color: {theme_color(theme, "button_border_hover")};
            }}
            QPushButton:pressed,
            QMessageBox QPushButton:pressed,
            QDialog QPushButton:pressed,
            QWidget#SettingsPage QPushButton:pressed,
            QWidget#LogPage QPushButton:pressed,
            QWidget#KoiScenePage QPushButton:pressed,
            QWidget#CheckinPage QPushButton:pressed,
            QWidget#KoiZipmodPage QPushButton:pressed,
            QWidget#KoiEditorPage QPushButton:pressed,
            QWidget#UnpackToolPane QPushButton:pressed,
            QWidget#PackToolPane QPushButton:pressed,
            QTabWidget#KoiShareTabs QPushButton:pressed,
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:pressed,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:pressed {{
                background-color: {theme_color(theme, "button_bg_pressed")};
                color: {theme_color(theme, "button_pressed_text")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QDialog QPushButton#TitleBarCloseButton {{
                background-color: transparent;
                color: {theme_color(theme, "titlebar_button")};
                border: none;
                border-radius: {min(4, theme_shape(theme, "radius_sm"))}px;
                min-width: 18px;
                max-width: 18px;
                min-height: 18px;
                max-height: 18px;
                padding: 0px;
                font-size: {theme_font(theme, "size_control")}px;
                font-weight: {theme_font(theme, "weight_bold")};
            }}
            QDialog QPushButton#TitleBarCloseButton:hover {{
                background-color: {theme_color(theme, "titlebar_close_hover_bg")};
                color: {theme_color(theme, "titlebar_close_hover_text")};
                border: none;
            }}
            QDialog QPushButton#TitleBarCloseButton:pressed {{
                background-color: {theme_color(theme, "titlebar_close_pressed_bg")};
                color: {theme_color(theme, "titlebar_close_pressed_text")};
                border: none;
            }}
            QPushButton#PrimaryActionButton,
            QWidget#KoiScenePage QPushButton#PrimaryActionButton,
            QWidget#CheckinPage QPushButton#PrimaryActionButton,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton,
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton,
            QWidget#PackToolPane QPushButton#PrimaryActionButton,
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme_color(theme, "primary_button_bg_start")}, stop:1 {theme_color(theme, "primary_button_bg_end")});
                color: {theme_color(theme, "primary_button_text")};
                border: 1px solid {theme_color(theme, "primary_button_border")};
            }}
            QPushButton#PrimaryActionButton:hover,
            QWidget#KoiScenePage QPushButton#PrimaryActionButton:hover,
            QWidget#CheckinPage QPushButton#PrimaryActionButton:hover,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton:hover,
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton:hover,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton:hover,
            QWidget#PackToolPane QPushButton#PrimaryActionButton:hover,
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme_color(theme, "primary_button_hover_start")}, stop:1 {theme_color(theme, "primary_button_hover_end")});
                color: {theme_color(theme, "primary_button_text")};
                border-color: {theme_color(theme, "primary_button_border_hover")};
            }}
            QPushButton#PrimaryActionButton:pressed,
            QWidget#KoiScenePage QPushButton#PrimaryActionButton:pressed,
            QWidget#CheckinPage QPushButton#PrimaryActionButton:pressed,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton:pressed,
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton:pressed,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton:pressed,
            QWidget#PackToolPane QPushButton#PrimaryActionButton:pressed,
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:pressed {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme_color(theme, "primary_button_pressed_start")}, stop:1 {theme_color(theme, "primary_button_pressed_end")});
                color: {theme_color(theme, "primary_button_text")};
                border-color: {theme_color(theme, "primary_button_border_hover")};
            }}
            QPushButton:disabled,
            QTabWidget#KoiShareTabs QPushButton:disabled,
            QWidget#SettingsPage QPushButton:disabled,
            QWidget#KoiScenePage QPushButton:disabled,
            QWidget#CheckinPage QPushButton:disabled,
            QWidget#KoiZipmodPage QPushButton:disabled,
            QWidget#KoiEditorPage QPushButton:disabled,
            QWidget#UnpackToolPane QPushButton:disabled,
            QWidget#PackToolPane QPushButton:disabled,
            QGroupBox#KoiSharePanel QPushButton#ZipmodWorkbenchFlipButton:disabled,
            QGroupBox#KoiShareQueuePanel QPushButton#ZipmodWorkbenchFlipButton:disabled {{
                background-color: {theme_color(theme, "button_disabled_bg")};
                color: {theme_color(theme, "button_disabled_text")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QPushButton#PrimaryActionButton:disabled,
            QWidget#KoiScenePage QPushButton#PrimaryActionButton:disabled,
            QWidget#CheckinPage QPushButton#PrimaryActionButton:disabled,
            QWidget#KoiZipmodPage QPushButton#PrimaryActionButton:disabled,
            QWidget#KoiEditorPage QPushButton#PrimaryActionButton:disabled,
            QWidget#UnpackToolPane QPushButton#PrimaryActionButton:disabled,
            QWidget#PackToolPane QPushButton#PrimaryActionButton:disabled,
            QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton:disabled {{
                background: {theme_color(theme, "primary_button_disabled_bg")};
                color: {theme_color(theme, "primary_button_disabled_text")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QWidget#ModUpgradePage QPushButton#SecondaryActionButton,
            QWidget#ModCompletionPage QPushButton#SecondaryActionButton {{
                background-color: {theme_color(theme, "button_bg")};
                color: {theme_color(theme, "button_text")};
                border: {theme_shape(theme, "border_width")}px solid {theme_color(theme, "button_border")};
                border-radius: {theme_shape(theme, "radius_md")}px;
            }}
            QWidget#ModUpgradePage QPushButton#SecondaryActionButton:hover,
            QWidget#ModCompletionPage QPushButton#SecondaryActionButton:hover {{
                background-color: {theme_color(theme, "button_bg_hover")};
                color: {theme_color(theme, "button_hover_text")};
                border-color: {theme_color(theme, "button_border_hover")};
            }}
            QWidget#ModUpgradePage QPushButton#SecondaryActionButton:pressed,
            QWidget#ModUpgradePage QPushButton#SecondaryActionButton:checked,
            QWidget#ModCompletionPage QPushButton#SecondaryActionButton:pressed,
            QWidget#ModCompletionPage QPushButton#SecondaryActionButton:checked {{
                background-color: {theme_color(theme, "button_bg_pressed")};
                color: {theme_color(theme, "button_pressed_text")};
                border-color: {theme_color(theme, "field_border_focus")};
            }}
            QWidget#ModUpgradePage QPushButton#SecondaryActionButton:disabled,
            QWidget#ModCompletionPage QPushButton#SecondaryActionButton:disabled {{
                background-color: {theme_color(theme, "button_disabled_bg")};
                color: {theme_color(theme, "button_disabled_text")};
                border-color: {theme_color(theme, "panel_border")};
            }}
            QMenu#ModCompletionSourceMenu {{
                background-color: {theme_color(theme, "dialog_bg")};
                color: {theme_color(theme, "dialog_text")};
                border: {theme_shape(theme, "border_width")}px solid {theme_color(theme, "dialog_border")};
                border-radius: {theme_shape(theme, "radius_md")}px;
                padding: 5px;
            }}
            QMenu#ModCompletionSourceMenu::item {{
                background-color: transparent;
                color: {theme_color(theme, "dialog_text")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                padding: 7px 24px 7px 12px;
                margin: 1px 0px;
            }}
            QMenu#ModCompletionSourceMenu::item:selected {{
                background-color: {theme_color(theme, "nav_bg_hover")};
                color: {theme_color(theme, "text_strong")};
            }}
            QMenu#ModCompletionSourceMenu::item:disabled {{
                color: {theme_color(theme, "disabled_text")};
            }}
            QMenu#ModCompletionSourceMenu::separator {{
                height: {theme_shape(theme, "border_width")}px;
                background-color: {theme_color(theme, "dialog_border")};
                margin: 5px 7px;
            }}
            QWidget#ModCompletionPage QComboBox#ValueComboBox[modCompletionUsageFilter="true"] {{
                background-color: {theme_color(theme, "field_bg")};
                color: {theme_color(theme, "text_value")};
                border: {theme_shape(theme, "border_width")}px solid {theme_color(theme, "field_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
                padding: 5px 28px 5px 9px;
            }}
            QWidget#ModCompletionPage QComboBox#ValueComboBox[modCompletionUsageFilter="true"]::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 27px;
                background-color: {theme_color(theme, "combo_arrow_bg")};
                border: none;
                border-left: {theme_shape(theme, "border_width")}px solid {theme_color(theme, "combo_arrow_border")};
                border-top-right-radius: {theme_shape(theme, "radius_sm")}px;
                border-bottom-right-radius: {theme_shape(theme, "radius_sm")}px;
            }}
            QWidget#ModCompletionPage QComboBox#ValueComboBox[modCompletionUsageFilter="true"]::drop-down:hover {{
                background-color: {theme_color(theme, "combo_arrow_hover_bg")};
                border-left-color: {theme_color(theme, "field_border_hover")};
            }}
            QWidget#ModCompletionPage QComboBox#ValueComboBox[modCompletionUsageFilter="true"]::drop-down:on,
            QWidget#ModCompletionPage QComboBox#ValueComboBox[modCompletionUsageFilter="true"]::drop-down:pressed {{
                background-color: {theme_color(theme, "combo_arrow_open_bg")};
                border-left-color: {theme_color(theme, "combo_open_border")};
            }}
            QFrame#RoundedTableFrame {{
                background-color: {theme_color(theme, "table_bg")};
                border: 1px solid {theme_color(theme, "table_border")};
                border-radius: 10px;
            }}
            QFrame#RoundedTableFrame QTableView,
            QFrame#RoundedTableFrame QTableWidget,
            QFrame#RoundedTableFrame QTableView::viewport,
            QFrame#RoundedTableFrame QTableWidget::viewport {{
                background-color: {theme_color(theme, "table_bg")};
                border: none;
                border-radius: 0px;
            }}
            QFrame#RoundedTableFrame QHeaderView::section:first {{
                border-top-left-radius: 9px;
            }}
            QFrame#RoundedTableFrame QHeaderView::section:last {{
                border-top-right-radius: 9px;
            }}
            QWidget#RootWidget {{
                font-family: '{theme_font(theme, "family")}';
                font-size: {theme_font(theme, "size_base")}px;
            }}
            QFrame#LeftMenu {{
                background-color: {theme_color(theme, "sidebar_bg")};
                border-right-color: {theme_color(theme, "sidebar_border")};
            }}
            QPushButton#SideMenuButton {{
                background-color: transparent;
                color: {theme_color(theme, "text_nav")};
                border-color: transparent;
                border-left-color: transparent;
            }}
            QPushButton#SideMenuButton:hover {{
                background-color: {theme_color(theme, "nav_bg_hover")};
                color: {theme_color(theme, "nav_text_hover")};
                border-color: {theme_color(theme, "nav_border_checked")};
                border-left-color: {theme_color(theme, "text_muted")};
            }}
            QPushButton#SideMenuButton:checked {{
                background-color: {theme_color(theme, "nav_bg_checked")};
                color: {theme_color(theme, "nav_text_checked")};
                border-color: {theme_color(theme, "nav_border_checked")};
                border-left-color: {theme_color(theme, "accent")};
            }}
            QPushButton#SideMenuButton:checked:hover {{
                background-color: {theme_color(theme, "nav_bg_checked_hover")};
                color: {theme_color(theme, "nav_text_checked_hover")};
                border-color: {theme_color(theme, "nav_border_checked")};
                border-left-color: {theme_color(theme, "accent_hover")};
            }}
            QPushButton#SideMenuUtilityButton {{
                background-color: transparent;
                color: {theme_color(theme, "text_nav")};
                border-color: transparent;
                border-left-color: transparent;
            }}
            QPushButton#SideMenuUtilityButton:hover {{
                background-color: {theme_color(theme, "nav_bg_hover")};
                color: {theme_color(theme, "nav_text_hover")};
                border-color: {theme_color(theme, "nav_border_checked")};
            }}
            QLabel#ToolDetailLabel,
            QGroupBox#KoiSharePanel QLabel#ToolDetailLabel,
            QGroupBox#KoiShareQueuePanel QLabel#ToolDetailLabel {{
                color: {theme_color(theme, "card_body_text")};
            }}
            QLabel#ImageKeyPreview,
            QGroupBox#KoiSharePanel QLabel#ImageKeyPreview,
            QGroupBox#KoiShareQueuePanel QLabel#ImageKeyPreview {{
                color: {theme_color(theme, "text_soft")};
                background: {theme_color(theme, "field_bg_alt")};
                border: 1px solid {theme_color(theme, "field_border")};
                border-radius: {theme_shape(theme, "radius_sm")}px;
            }}
            QLabel#ToolHintLabel,
            QGroupBox#KoiSharePanel QLabel#ToolHintLabel,
            QGroupBox#KoiShareQueuePanel QLabel#ToolHintLabel {{
                color: {theme_color(theme, "card_body_text")};
            }}
            QLabel#SettingsText {{
                color: {theme_color(theme, "card_body_text")};
            }}
            QWidget#AboutPage QLabel#SettingsTitle {{
                color: {theme_color(theme, "text_title")};
            }}
            QWidget#AboutPage QLabel#SettingsText {{
                color: {theme_color(theme, "text_soft")};
            }}
            QWidget#AboutPage QLabel#ToolNameLabel {{
                color: {theme_color(theme, "text_value")};
            }}
            QWidget#AboutPage QLabel#ToolDetailLabel {{
                color: {theme_color(theme, "text")};
            }}
            QWidget#AboutPage QLabel#ToolHintLabel {{
                color: {theme_color(theme, "text_muted")};
            }}
            QWidget#AboutPage QLabel#AboutAppIcon {{
                color: {theme_color(theme, "accent")};
            }}
            QWidget#AboutPage QLabel#AboutSponsorLogo {{
                color: {theme_color(theme, "accent")};
                background: transparent;
                border: none;
                padding: 0px;
            }}
            QWidget#AboutPage QFrame#AboutDivider {{
                color: {theme_color(theme, "panel_border_hover")};
                background-color: {theme_color(theme, "panel_border_hover")};
                max-width: 1px;
            }}
            QLabel#FormLabel {{
                color: {theme_color(theme, "form_label_text")};
            }}
            QLabel#CardTitle {{
                color: {theme_color(theme, "card_title_text")};
                font-size: {theme_font(theme, "size_title")}px;
                font-weight: {theme_font(theme, "weight_title")};
            }}
            QGroupBox#KoiSharePanel QLabel#CardTitle,
            QGroupBox#KoiShareQueuePanel QLabel#CardTitle {{
                color: {theme_color(theme, "card_title_text")};
            }}
            QPushButton#SideMenuButton {{
                font-size: {theme_font(theme, "size_nav")}px;
                font-weight: {theme_font(theme, "weight_nav")};
            }}
            QGroupBox#KoiSharePanel,
            QGroupBox#KoiShareQueuePanel {{
                border-radius: {theme_shape(theme, "radius_md")}px;
                border-width: {theme_shape(theme, "border_width")}px;
            }}
        {_cyberpunk_button_stylesheet(theme)}
        {_cyberpunk_share_controls_stylesheet(theme)}
        {_cyberpunk_combo_stylesheet(theme)}
        {_cyberpunk_about_page_stylesheet(theme)}
        {_cyberpunk_checkbox_stylesheet(theme)}
        QWidget#KoiZipmodPage QPushButton[koiOutlinedButton="true"],
        QWidget#ModCompletionPage QPushButton[koiOutlinedButton="true"],
        QWidget#UnpackPackPage QPushButton[koiOutlinedButton="true"],
        QDialog QPushButton[koiOutlinedButton="true"] {{
            background-color: {theme_color(theme, "button_bg")};
            color: {theme_color(theme, "button_text")};
            border: {button_border_width}px solid {theme_color(theme, "button_border")};
            border-radius: {button_radius}px;
            padding: 5px 12px;
            font-size: {theme_font(theme, "size_small")}px;
            font-weight: {theme_font(theme, "weight_bold")};
        }}
        QWidget#KoiZipmodPage QPushButton[koiOutlinedButton="true"]:hover,
        QWidget#ModCompletionPage QPushButton[koiOutlinedButton="true"]:hover,
        QWidget#UnpackPackPage QPushButton[koiOutlinedButton="true"]:hover,
        QDialog QPushButton[koiOutlinedButton="true"]:hover {{
            background-color: {theme_color(theme, "button_bg_hover")};
            color: {theme_color(theme, "button_hover_text")};
            border-color: {theme_color(theme, "button_border_hover")};
        }}
        QWidget#KoiZipmodPage QPushButton[koiOutlinedButton="true"]:pressed,
        QWidget#ModCompletionPage QPushButton[koiOutlinedButton="true"]:pressed,
        QWidget#UnpackPackPage QPushButton[koiOutlinedButton="true"]:pressed,
        QDialog QPushButton[koiOutlinedButton="true"]:pressed {{
            background-color: {theme_color(theme, "button_bg_pressed")};
            color: {theme_color(theme, "button_pressed_text")};
            border-color: {theme_color(theme, "field_border_focus")};
        }}
        QWidget#KoiZipmodPage QPushButton[koiOutlinedButton="true"]:disabled,
        QWidget#ModCompletionPage QPushButton[koiOutlinedButton="true"]:disabled,
        QWidget#UnpackPackPage QPushButton[koiOutlinedButton="true"]:disabled,
        QDialog QPushButton[koiOutlinedButton="true"]:disabled {{
            background-color: {theme_color(theme, "button_disabled_bg")};
            color: {theme_color(theme, "button_disabled_text")};
            border-color: {theme_color(theme, "panel_border")};
        }}
        QDialog QPushButton#KoiZipmodCompatibilityHelpButton {{
            min-width: 28px;
            max-width: 28px;
            min-height: 28px;
            max-height: 28px;
            padding: 0px;
            border-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QDialog QComboBox#KoiZipmodCompatibilitySeverityFilter,
        QDialog QComboBox#KoiZipmodCompatibilityGroupCombo,
        QDialog QComboBox#KoiZipmodCompatibilityLeftCombo,
        QDialog QComboBox#KoiZipmodCompatibilityRightCombo {{
            border-radius: 8px;
        }}
        QDialog QComboBox#KoiZipmodCompatibilitySeverityFilter::drop-down,
        QDialog QComboBox#KoiZipmodCompatibilityGroupCombo::drop-down,
        QDialog QComboBox#KoiZipmodCompatibilityLeftCombo::drop-down,
        QDialog QComboBox#KoiZipmodCompatibilityRightCombo::drop-down {{
            border-top-right-radius: 8px;
            border-bottom-right-radius: 8px;
        }}
        QTextEdit#KoiZipmodCompatibilityCandidateText {{
            padding: 6px;
        }}
        QLabel#KoiZipmodCompatibilityModIcon {{
            background-color: {theme_color(theme, "table_bg")};
            border: 1px solid {theme_color(theme, "table_border")};
            border-radius: 8px;
            color: {theme_color(theme, "muted_text")};
            padding: 0px;
        }}
        QLabel#KoiZipmodDuplicateRecommendation {{
            background-color: {theme_color(theme, "table_bg")};
            color: {theme_color(theme, "text")};
            border: 1px solid {theme_color(theme, "button_border")};
            border-radius: {theme_shape(theme, "radius_sm")}px;
            padding: 3px 10px;
            font-size: {theme_font(theme, "size_small")}px;
            font-weight: {theme_font(theme, "weight_bold")};
        }}
        QLabel#KoiZipmodDuplicateRecommendation[confidence="exact"] {{
            color: {theme_color(theme, "success_text")};
            border-color: {theme_color(theme, "success")};
        }}
        QLabel#KoiZipmodDuplicateRecommendation[confidence="likely"] {{
            color: {theme_color(theme, "text")};
            border-color: {theme_color(theme, "warning")};
        }}
        QDialog QComboBox#UnusedModArchiveComboBox {{
            border-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QDialog QComboBox#UnusedModArchiveComboBox::drop-down {{
            border-top-right-radius: {theme_shape(theme, "radius_sm")}px;
            border-bottom-right-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QWidget#KoiEditorKKExPanel,
        QWidget#KoiEditorTexturePanel {{
            background-color: {theme_color(theme, "panel_bg")};
            color: {theme_color(theme, "text")};
        }}
        QSplitter#KoiEditorKKExSplitter::handle:vertical {{
            background-color: {theme_color(theme, "panel_border")};
            height: 8px;
            margin: 3px 0px;
            border: none;
            border-radius: 1px;
        }}
        QSplitter#KoiEditorKKExSplitter::handle:vertical:hover {{
            background-color: {theme_color(theme, "panel_border_hover")};
        }}
        QSplitter#KoiEditorKKExSplitter::handle:vertical:pressed {{
            background-color: {theme_color(theme, "accent")};
        }}
        QTabWidget#KoiEditorTextureTabs,
        QTabWidget#KoiEditorTextureTabs > QWidget,
        QTabWidget#KoiEditorTextureTabs QStackedWidget {{
            background-color: transparent;
            border: none;
        }}
        QTabWidget#KoiEditorTextureTabs::pane {{
            background-color: transparent;
            border: none;
        }}
        QTabWidget#KoiEditorTextureTabs QTabBar::tab {{
            background-color: transparent;
            color: {theme_color(theme, "text_dim")};
            border: none;
            border-bottom: 2px solid transparent;
            padding: 6px 10px;
        }}
        QTabWidget#KoiEditorTextureTabs QTabBar::tab:selected {{
            color: {theme_color(theme, "text_strong")};
            border-bottom-color: {theme_color(theme, "accent")};
        }}
        QTreeWidget#KoiEditorKKExTree,
        QTextEdit#KoiEditorKKExDetail {{
            background-color: {theme_color(theme, "field_bg")};
            color: {theme_color(theme, "text")};
            border: 1px solid {theme_color(theme, "panel_border")};
            border-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QTreeWidget#KoiEditorKKExTree {{
            outline: none;
            selection-background-color: {theme_color(theme, "accent_soft")};
            selection-color: {theme_color(theme, "text_strong")};
            show-decoration-selected: 0;
        }}
        QTreeWidget#KoiEditorKKExTree QWidget#KoiEditorKKExViewport {{
            background-color: {theme_color(theme, "field_bg")};
            border: none;
            border-bottom-left-radius: {theme_shape(theme, "radius_sm")}px;
            border-bottom-right-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QTreeWidget#KoiEditorKKExTree::item:selected,
        QTreeWidget#KoiEditorKKExTree::item:selected:active,
        QTreeWidget#KoiEditorKKExTree::item:selected:!active {{
            background-color: {theme_color(theme, "accent_soft")};
            color: {theme_color(theme, "text_strong")};
            border: none;
            outline: none;
        }}
        QTreeWidget#KoiEditorKKExTree::item:focus {{
            border: none;
            outline: none;
        }}
        QFrame#KoiEditorTextureCard {{
            background-color: {theme_color(theme, "field_bg")};
            border: 1px solid {theme_color(theme, "panel_border")};
            border-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QFrame#KoiEditorTextureCard:hover {{
            border-color: {theme_color(theme, "panel_border_hover")};
        }}
        QLabel#KoiEditorTexturePreview {{
            background-color: {theme_color(theme, "table_bg")};
            color: {theme_color(theme, "text_dim")};
            border: 1px solid {theme_color(theme, "panel_border")};
            border-radius: {theme_shape(theme, "radius_sm")}px;
        }}
        QLabel#KoiEditorTextureSource,
        QLabel#KoiEditorTextureMeta,
        QLabel#KoiEditorTextureSummary {{
            color: {theme_color(theme, "text_dim")};
        }}
        QLabel#KoiEditorTextureWarning {{
            color: {theme_color(theme, "warning")};
        }}
        QScrollArea#KoiEditorTextureScroll,
        QScrollArea#KoiEditorTextureScroll > QWidget,
        QScrollArea#KoiEditorTextureScroll QWidget {{
            background-color: transparent;
            border: none;
        }}
        """


def get_stylesheet(
    theme: LoadedTheme | dict[str, str] | None = None,
    ui_scale: float = 1.0,
    background_config: dict | None = None,
):
    active_theme = theme or default_theme()
    # 壁纸激活时把容器/面板背景转为半透明 rgba，让壁纸透出；不影响无壁纸主题。
    if isinstance(active_theme, LoadedTheme):
        active_background = background_config if isinstance(background_config, dict) else active_theme.background
    else:
        active_background = None
    if isinstance(active_theme, LoadedTheme) and background_is_active(active_background):
        active_theme = _dataclass_replace(
            active_theme,
            colors=apply_background_transparency(active_theme.colors, active_background),
        )
    themed = apply_theme_to_stylesheet(_base_dark_stylesheet(), active_theme)
    themed = f"{themed}\n{_theme_override_stylesheet(active_theme)}"
    return _scale_dark_stylesheet(themed, ui_scale)


def get_dark_stylesheet(ui_scale: float = 1.0):
    return get_stylesheet(default_theme(), ui_scale)
