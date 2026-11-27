

from app.i18n import tr
import colorsys
import hashlib
import json
import os
import re
import shutil
import zipfile
import base64
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


CONFIG_THEME_KEY = "theme"
DEFAULT_THEME_ID = "builtin:mahiro_rust_pastel"
LEGACY_DEFAULT_THEME_ID = "builtin:default_dark"
SOLID_DARK_PURPLE_THEME_ID = "builtin:solid_dark_purple"
BUILTIN_THEME_FILE_NAMES = frozenset({"mahiro_rust_pastel.json", "default_dark.json"})
MAHIRO_DEFAULT_THEME_JSON_Z85 = (
    "eNrNWkuP5LYR/isD7WEvE0Otfs/VF18W9jUIAoGiyG5h1WJbj5kdD/p/+BzknHMA/50c4n9hvl8iqZ61E3gvs131sVisKlaRRb1lAzyjCyifUT80pMueises"
    "qbOn7ALOTU/KfhrG8gqGEbXZY9aBC6K8T5z38JeHX3/5+b//+ud//v3Lr//4mbJrNMC+uY5cUEYJYBrPpKf//76jtIcfejISSJgkPV+2+ianvy9oBNnTW3bt"
    "0XODXsTwEZyG7OlvWducziMT1zV0/sdM63Ntus/0T9VOKPv7jTFaNI6ICapOORXyAWMMcM0wpxX/vcYHjPnvgv1GCO/472HqMYBIDcI2cSWJFZckiWL4gQpk"
    "SNygtnZgnFKCduTULVWD4epmAFWL6rI68fFHVOM9E9rUqAI9x27wkWNH9GXk+hSbdbGpJYUrs95s9rutpHBNdnh/OK4kZc0oB3jcAKCsxAUfIICSUJ4J1wzB"
    "HT7WijgQLPTdVzu4VVRmVrm2Fd4pg1PC/lBtcC4JZY3QlVG3++OuxoqqRIIcUmMpqhJZH1GFAQ+t51dnrc8Noc7kCwGHGh9YkDQdJ+x2EENGqEhfo57bqN6j"
    "lRDPadxK1RFihDSN2+mIYY7Y2AG1CMpQ/QBrtBUeV9SS2ZGxVnVRbZgpKlCfkPQbtUQuLMGJCguLDdyz1VTTOArJGNMYyTWJmp2GvmDQte8Mg0b+MCARQwe4"
    "qQ+GpcTvwXq1LTxZmrvdFMW6Yj7rmwvoXzVDh7NinKUdqW4Ib4XxjWI6phlV2EOoVVcU7jPMOGrDnWaruXWgKmJJ8w38LARqX9Olk6mHKDzdjKulxwWUkExi"
    "kToanwELPK0YpVc87sF4nlOHCULqDz4JBocdc9QL6Lum4/6v9vvjiu9n0J3E8mtIl7rRJL0bqmNx2DJnnlrC8tqHnP/jwP6zCbN9ka9Z/PJk5/vuxiLzArqx"
    "gSy5getVBOKbzHjf0HR344Fev844qxtfpgreOadDrcdS2ZDxf5wQ37BplEqAmskJN5mQbAZPa4pRDmNPulOCjyDpqKVefchKQy6TiBiHXWh23Vx85lozeVDY"
    "bBMlNy84NEQTGQLQOOlctsyuhqv3iDG9ypcWSCZKVw4jWhhRThwxNzsKNUdQbjr3OaNE1jTMuX5sbouPCZyGiP40NGlJJ/2QDMyXpqvJSxlTZvW1wSvrph+Y"
    "guoAUmYYm7ENibHi20DuEhQPeoUYpor/PxY6GhgM77Wrkyo3gR3iYgLqh1dpVxjP8qp+xwf4q3fCPTLH3Kzq9BAaJKulp5o+raSGzLZzyOj+NDPt1A7RI2BL"
    "BhQ0mNmLQbCvjykAcfkzdaJzhA1l1ajEmHdpFjdVbLKWnMhdDhTAqAt4duDgdOBZOFmLNY79/uNqoeSnEoUNiadfcYdwJ9J1VTH9oqAvHgYUikp1tzEonuWX"
    "Snzp3mCMkw3ZUi6V7m3IogmW65B9dvfWoOi30AF/DjPVv6VLP5O2RuGEzpOwXngUIYIm4kXFVOfFsBslKhVRNmQmzDK7xJnLjAFJmo+abSpNncmL7lFVfdwJ"
    "OdFhB45KVpVwoebG5IMl5za7QvlAtYh09fKZt9mt7V1jwlbSpc5BhTeGKlcSet+W9MHReFXXxIjp7OtlAE4dM4ygH4OZegZFXR060HpAYcagWGWK4IiAdFMN"
    "3AHKkbNJTGWNjHjHJIkaFgIu3Bu8MfdFQWzQvdHAegfRkGDMoKXIiRnr7sDQAy7NPeGh4Z4rRAtJDJCIQBZWOVZjcNO2CaNLVPSEzxscFflyB2LZ+hpK708N"
    "BCPpY4UkhEyV3wA+dExwTmTxMdHA1kNk3ycgPgy7X2LskpICB28bfAC5VKS8kut0TRyFbFTczRykO1KJQ4mHXD6ZiAHkirpFJTkoeS62hYVvYS4S9D27ysd3"
    "kg1bvEHa4MCC3Piz508FN+s2hg4TutFpgUxD0oEpb8yRYbFuQ1SPEok8MIdzvdXd0XTGDzRRHR1sXggf1jw0qoFWrzpYcDUqtjZbaXa/motTty6NCIhSGN3h"
    "rajzB3YaCO+rWSc4PdjfGOFec1qGajUnhHBIWgqZxrbpULwD8vvaqF5z8Y/roFLnhQLq3g6rwcx09C7vS51YLmnWUnOE9OhK+jGRsUFf39NJ4DjergyJKjxR"
    "sWaDkRJDYNJfyhZUqI3r/P9tQLOfYWnLXWrDLYtQYTdvLlY54ySLOy+OBmIeaDRXkpaa5PZTjMWWRB5doOJ9n1SLmEISVZGxF09YXEayw8wOjGklOD/YFTKA"
    "eDYR45dVOPXe2dwHnBGoUb9gEYNL94wdianKL5B3tYJ86PKxS4yApO/SC6sb0JJTwksSEGokakdJTNRTFj+RwJUqKYcOsCdtO3//cNZkQGfQ1V6SVfa/sZzV"
    "jfwtCINL07Jnu08NHcoSx8NfwXeoYQ/5pCOl5n9LuoG0YHh8+PgtGCCgKj98ooiPlOCN/ch2OeJt6I7mRkDvads817QLqpuJ1qqdRRvQpakIe5vcW1RetfY7"
    "QxCQgwWRpeSY5+z19Qyu/LuSnqo3DeUXusT1o/o10DkP+teFCloV+mdLbbra6Z9fqM5Frn9e+WWz2Oi3tpemHs90hEvQBb7w6Cr9r1VPGU6jitCh+YnqnOvW"
    "T4glfDzn0DUjjGn8c1/Oqtlbhjp+dc2eMGgHJB8BnfdtsUK6lM1tXuzeLWDWvX+XhOJmfeXwNQJ2UoA6SX+VCP5WermSDnXGruzvML7yHcVLMJ1Ixjb7jCn9"
    "FBHnL79TRrMtc1MgmVDtZeV/y2LXc3urhMLNOGQW8Mw66iHzbouYFvJShzfVdHVWdkp1n+/r84bn4kcyFsmqbx2ZzOpef+V07vO86jLNJ/R6g9EuVCKW7nZ4"
    "Pne4KBalyLcyHV9BXdMDG/sgcWwgc/nOEM+kb36iQxh5tb75jUA7bk5sYpYZ47Gj3yaibeil1ndiF0Tiyenen5K94/dP7ro9GmbWtyH/Ww3+HIFXLAbeMX93"
    "4DXddRrZ1LHg0se4hQdaf+nu7Th51LWeJwPGi8eg/fKbiGD52JqqQUsBcJeDDsFKoD+IjZvY+srHt6LdhUjHUMRGTqMweTVhPbBoqjffM4YmsFtUsRXYjbmF"
    "b2R8TTxfeB9sphSKL32uFnOW/LqLzk9Pqe3gOi20uSOxZ2IrUZGdz49SnkmaK5Ug3Rt54nOhxO6xPtdJZeD0Jzbx73z0DAtZPprL75tIhQ/99xtNWkVE"
)
THEME_FILE_EXTENSION = ".json"
THEME_PACKAGE_EXTENSION = ".optheme"
THEME_FOLDER_MANIFEST = "theme.json"
MIN_THEME_SCHEMA_VERSION = 1
CURRENT_THEME_SCHEMA_VERSION = 2
DEFAULT_BACKGROUND_TOKEN = "_default"

# 字体文件声明键：单独收集到 LoadedTheme.font_files，绝不进 fonts 字号字典。
FONT_FILE_KEYS = ("family_file", "mono_family_file")

# 壁纸激活时要转半透明的背景 token；页面容器背景固定透明，避免卡片之间再盖一层底色。
WALLPAPER_SURFACE_TOKENS = ("app_bg", "body_bg")
WALLPAPER_PAGE_TOKENS = ("page_bg",)
WALLPAPER_TITLEBAR_TOKENS = ("titlebar_bg",)
WALLPAPER_PANEL_TOKENS = (
    "sidebar_bg",
    "panel_bg",
    "queue_panel_bg",
    "nav_bg_hover",
    "nav_bg_checked",
    "nav_bg_checked_hover",
)
WALLPAPER_FIELD_TOKENS = (
    "field_bg",
    "field_bg_alt",
    "field_hover_bg",
    "field_focus_bg",
    "field_disabled_bg",
    "combo_open_bg",
    "combo_arrow_bg",
    "combo_arrow_hover_bg",
    "combo_arrow_open_bg",
    "combo_popup_bg",
    "checkin_cookie_bg",
    "checkin_feature_bg",
)
WALLPAPER_DISPLAY_TOKENS = (
    "queue_bg",
    "queue_bg_deep",
    "table_bg",
    "table_bg_alt",
    "dialog_panel_bg",
    "tab_pane_bg",
    "checkin_status_bg",
)


DEFAULT_THEME_COLORS: dict[str, str] = {
    "app_bg": "#1e1f29",
    "window_border": "#2f3142",
    "body_bg": "#181818",
    "sidebar_bg": "#1b1d29",
    "sidebar_border": "#2a2d3d",
    "titlebar_bg": "#21252b",
    "titlebar_border": "#191a21",
    "titlebar_text": "#f8f8f2",
    "titlebar_subtitle": "#bd93f9",
    "update_alert_on": "#50fa7b",
    "update_alert_off": "#bd93f9",
    "titlebar_muted": "#8b91a8",
    "titlebar_button": "#d7dce9",
    "titlebar_button_border": "#21252b",
    "titlebar_button_hover_bg": "#343746",
    "titlebar_button_hover_text": "#ffffff",
    "titlebar_button_hover_border": "#44475a",
    "titlebar_button_pressed_bg": "#2b2d3a",
    "titlebar_button_pressed_text": "#ffffff",
    "titlebar_button_pressed_border": "#6272a4",
    "titlebar_close_hover_bg": "#ff5555",
    "titlebar_close_hover_text": "#ffffff",
    "titlebar_close_hover_border": "#ff5555",
    "titlebar_close_pressed_bg": "#d94141",
    "titlebar_close_pressed_text": "#ffffff",
    "titlebar_close_pressed_border": "#d94141",
    "titlebar_logo_bg": "#343241",
    "titlebar_logo_border": "#4a4264",
    "page_title_text": "#f8f8f2",
    "page_title_glow": "#000000",
    "page_bg": "#1e1f29",
    "panel_bg": "#242633",
    "queue_panel_bg": "#222431",
    "panel_border": "#303448",
    "panel_border_hover": "#3a4057",
    "field_bg": "#1f2029",
    "field_bg_alt": "#22242e",
    "field_hover_bg": "#1f2230",
    "field_focus_bg": "#232531",
    "field_disabled_bg": "#1a1c25",
    "field_border": "#343746",
    "field_border_hover": "#49506a",
    "field_border_focus": "#bd93f9",
    "selection_bg": "#44475a",
    "selection_text": "#ffffff",
    "placeholder_text": "#707b99",
    "disabled_text": "#717a96",
    "queue_bg": "#1f2029",
    "queue_bg_deep": "#1a1b24",
    "queue_border": "#44475a",
    "queue_border_deep": "#292d3d",
    "queue_badge_bg": "#303448",
    "queue_badge_text": "#B4D2FF",
    "queue_badge_border": "#3b4260",
    "button_bg": "#3a3e52",
    "button_bg_hover": "#454a62",
    "button_bg_pressed": "#303448",
    "button_text": "#f8f8f2",
    "button_hover_text": "#ffffff",
    "button_pressed_text": "#ffffff",
    "button_border": "#444a61",
    "button_border_hover": "#5a627d",
    "button_disabled_bg": "#2b2d3a",
    "button_disabled_text": "#7f859d",
    "primary_button_text": "#151722",
    "primary_button_bg_start": "#bd93f9",
    "primary_button_bg_end": "#ff79c6",
    "primary_button_hover_start": "#caa9fa",
    "primary_button_hover_end": "#ff92d0",
    "primary_button_pressed_start": "#a97ee4",
    "primary_button_pressed_end": "#e865b0",
    "primary_button_border": "#ff91d0",
    "primary_button_border_hover": "#ffc0df",
    "primary_button_disabled_bg": "#2b2d3a",
    "primary_button_disabled_text": "#7f859d",
    "primary_button_hint_text": "#2a2036",
    "primary_button_progress_start": "#caa9fa",
    "primary_button_progress_mid": "#ff79c6",
    "primary_button_progress_end": "#e865b0",
    "progress_bg": "#171923",
    "progress_fill": "#50fa7b",
    "progress_text": "#f8f8f2",
    "slider_track": "#454956",
    "slider_fill": "#5d9cec",
    "slider_handle": "#f4f6fb",
    "slider_handle_hover": "#ffffff",
    "slider_handle_border": "#282a36",
    "checkbox_text": "#f8f8f2",
    "checkbox_disabled_text": "#717a96",
    "checkbox_indicator_bg": "#1f2029",
    "checkbox_indicator_border": "#6282a4",
    "checkbox_indicator_hover_bg": "#212434",
    "checkbox_indicator_hover_border": "#bd93f9",
    "checkbox_checked_bg": "#a989d7",
    "checkbox_checked_border": "#a989d7",
    "checkbox_checked_hover_bg": "#b796e1",
    "checkbox_checked_hover_border": "#c4a7ea",
    "combo_popup_bg": "#282a36",
    "combo_popup_text": "#B4D2FF",
    "combo_selected_bg": "#343746",
    "combo_selected_text": "#ffffff",
    "combo_open_bg": "#232531",
    "combo_open_text": "#B4D2FF",
    "combo_open_border": "#bd93f9",
    "combo_arrow_bg": "#1f2029",
    "combo_arrow_hover_bg": "#252837",
    "combo_arrow_open_bg": "#303448",
    "combo_arrow_border": "#303448",
    "nav_bg_hover": "#242633",
    "nav_bg_checked": "#303448",
    "nav_bg_checked_hover": "#34384a",
    "nav_border_checked": "#444a61",
    "nav_text_hover": "#c5cce0",
    "nav_text_checked": "#ffffff",
    "nav_text_checked_hover": "#ffffff",
    "nav_icon_hover": "#c5cce0",
    "nav_icon_checked": "#ffffff",
    "nav_glow_hover": "#000000",
    "nav_glow_checked": "#000000",
    "resource_browser_selected_bg": "#303448",
    "resource_browser_selected_text": "#ffffff",
    "resource_browser_selected_count": "#B4D2FF",
    "resource_browser_selected_outline": "#242633",
    "resource_browser_thumb_border": "#44475a",
    "resource_browser_thumb_hover_border": "#6272a4",
    "resource_browser_thumb_selected_border": "#bd93f9",
    "text": "#f8f8f2",
    "text_strong": "#ffffff",
    "text_soft": "#dfe4ff",
    "text_muted": "#8f98b3",
    "text_dim": "#707b99",
    "text_nav": "#c5cce0",
    "text_value": "#B4D2FF",
    "text_value_soft": "#bfd4ff",
    "path_text": "#B4D2FF",
    "text_title": "#e8ddff",
    "report_text": "#f8f8f2",
    "card_title_text": "#ffffff",
    "card_body_text": "#8f98b3",
    "card_title_glow": "#000000",
    "card_body_glow": "#000000",
    "form_label_text": "#ffffff",
    "accent": "#ff79c6",
    "accent_hover": "#ff92d0",
    "accent_soft": "#bd93f9",
    "accent_soft_hover": "#caa9fa",
    "accent_alt": "#89b4fa",
    "accent_alt_2": "#a6e3a1",
    "success": "#50fa7b",
    "success_text": "#b8f5c7",
    "warning": "#f1fa8c",
    "danger": "#ff5555",
    "checkin_status_bg": "#303448",
    "checkin_status_text": "#B4D2FF",
    "checkin_status_border": "#3b4260",
    "checkin_status_running_border": "#89b4fa",
    "checkin_status_success_text": "#b8f5c7",
    "checkin_status_success_border": "#50fa7b",
    "checkin_status_error_text": "#ff5555",
    "checkin_status_error_border": "#ff5555",
    "checkin_cookie_bg": "#303448",
    "checkin_cookie_text": "#ff5555",
    "checkin_cookie_border": "#ff5555",
    "checkin_cookie_saved_text": "#b8f5c7",
    "checkin_cookie_saved_border": "#50fa7b",
    "checkin_feature_bg": "#1f2029",
    "checkin_feature_text": "#f8f8f2",
    "checkin_feature_border": "#303448",
    "checkin_feature_enabled_text": "#b8f5c7",
    "checkin_feature_enabled_border": "#50fa7b",
    "checkin_ready_text": "#ff5555",
    "checkin_ready_ok_text": "#b8f5c7",
    "dark_text": "#0f1320",
    "tab_pane_bg": "#151823",
    "tab_bg": "#181c28",
    "tab_hover_bg": "#202638",
    "tab_border": "#2f3548",
    "table_bg": "#1a1b24",
    "table_bg_alt": "#1f2230",
    "table_text": "#B4D2FF",
    "table_border": "#292d3d",
    "table_grid": "#303448",
    "table_header_bg": "#242633",
    "table_header_text": "#edf2ff",
    "table_header_border": "#303448",
    "table_selection_bg": "#343746",
    "table_selection_text": "#ffffff",
    "table_corner_bg": "#242633",
    "dialog_bg": "#282a36",
    "dialog_panel_bg": "#242633",
    "dialog_text": "#f8f8f2",
    "dialog_text_muted": "#8f98b3",
    "dialog_border": "#343746",
    "scrollbar_bg": "#343746",
    "scrollbar_handle": "#44475a",
}


SOURCE_COLOR_TOKENS: dict[str, str] = {
    "#1e1f29": "app_bg",
    "#181818": "body_bg",
    "#2f3142": "window_border",
    "#1b1d29": "sidebar_bg",
    "#2a2d3d": "sidebar_border",
    "#21252b": "titlebar_bg",
    "#191a21": "titlebar_border",
    "#282a36": "dialog_bg",
    "#343241": "titlebar_logo_bg",
    "#4a4264": "titlebar_logo_border",
    "#242633": "panel_bg",
    "#222431": "queue_panel_bg",
    "#303448": "panel_border",
    "#3a4057": "panel_border_hover",
    "#1f2029": "field_bg",
    "#22242e": "field_bg_alt",
    "#232531": "field_focus_bg",
    "#202331": "field_focus_bg",
    "#1a1c25": "field_disabled_bg",
    "#343746": "field_border",
    "#33384c": "field_border",
    "#49506a": "field_border_hover",
    "#4a5068": "field_border_hover",
    "#4d5570": "field_border_hover",
    "#bd93f9": "field_border_focus",
    "#ff91d0": "primary_button_border",
    "#ffc0df": "primary_button_border_hover",
    "#a97ee4": "primary_button_pressed_start",
    "#e865b0": "primary_button_pressed_end",
    "#1a1b24": "queue_bg_deep",
    "#44475a": "queue_border",
    "#292d3d": "queue_border_deep",
    "#3a3e52": "button_bg",
    "#454a62": "button_bg_hover",
    "#272a38": "button_disabled_bg",
    "#444a61": "button_border",
    "#5a627d": "button_border_hover",
    "#747c95": "button_disabled_text",
    "#34384a": "nav_bg_checked_hover",
    "#f8f8f2": "text",
    "#ffffff": "text_strong",
    "#dfe4ff": "text_soft",
    "#d7e1f2": "text_soft",
    "#8f98b3": "text_muted",
    "#707b99": "text_dim",
    "#c5cce0": "text_nav",
    "#B4D2FF": "text_value",
    "#bfd4ff": "text_value_soft",
    "#e8ddff": "text_title",
    "#d9b9ff": "text_title",
    "#ff79c6": "accent",
    "#ff92d0": "accent_hover",
    "#caa9fa": "accent_soft_hover",
    "#89b4fa": "accent_alt",
    "#a6e3a1": "accent_alt_2",
    "#50fa7b": "success",
    "#b8f5c7": "success_text",
    "#f1fa8c": "warning",
    "#ff5555": "danger",
    "#0f1320": "dark_text",
    "#151722": "dark_text",
    "#343044": "selection_bg",
    "#212434": "checkbox_indicator_hover_bg",
    "#536078": "checkbox_indicator_border",
    "#5b6f93": "checkbox_indicator_border",
    "#9c89c8": "checkbox_indicator_hover_border",
    "#a989d7": "checkbox_checked_bg",
    "#b796e1": "checkbox_checked_hover_bg",
    "#c4a7ea": "checkbox_checked_hover_border",
    "#151823": "tab_pane_bg",
    "#181c28": "tab_bg",
    "#202638": "tab_hover_bg",
    "#2f3548": "tab_border",
}


DEFAULT_THEME_FONTS: dict[str, str | int] = {
    "family": "Microsoft YaHei",
    "mono_family": "Consolas, 'Cascadia Mono', 'Microsoft YaHei'",
    "size_tiny": 9,
    "size_small": 10,
    "size_base": 11,
    "size_control": 12,
    "size_nav": 13,
    "size_tab": 14,
    "size_title": 15,
    "size_window_button": 16,
    "size_heading": 18,
    "size_display": 22,
    "size_logo": 24,
    "weight_normal": 500,
    "weight_medium": 600,
    "weight_semibold": 700,
    "weight_nav": 760,
    "weight_bold": 800,
    "weight_title": 900,
}


SOURCE_FONT_SIZE_TOKENS: dict[str, str] = {
    "9": "size_tiny",
    "10": "size_small",
    "11": "size_base",
    "12": "size_control",
    "13": "size_nav",
    "14": "size_tab",
    "15": "size_title",
    "16": "size_window_button",
    "18": "size_heading",
    "22": "size_display",
    "24": "size_logo",
}


SOURCE_FONT_WEIGHT_TOKENS: dict[str, str] = {
    "600": "weight_medium",
    "700": "weight_semibold",
    "760": "weight_nav",
    "800": "weight_bold",
    "900": "weight_title",
    "bold": "weight_bold",
}


DEFAULT_THEME_SHAPE: dict[str, int] = {
    "radius_xs": 2,
    "radius_sm": 6,
    "radius_md": 8,
    "radius_lg": 14,
    "radius_xl": 16,
    "window_radius": 16,
    "radius_pill": 22,
    "radius_slider_track": 1,
    "radius_slider_handle": 6,
    "radius_scrollbar": 8,
    "border_width": 1,
    "border_width_strong": 2,
    "border_width_accent": 3,
    "panel_cut_corner_size": 0,
    "button_cut_corner_size": 0,
    "field_cut_corner_size": 0,
}


DEFAULT_THEME_EFFECTS: dict[str, dict[str, str | int | bool]] = {
    "card_title_glow": {"enabled": False, "color": "#000000", "radius": 14},
    "card_body_glow": {"enabled": False, "color": "#000000", "radius": 14},
    "page_title_glow": {"enabled": False, "color": "#000000", "radius": 12},
    "nav_hover_glow": {"enabled": False, "color": "#000000", "radius": 16},
    "nav_checked_glow": {"enabled": False, "color": "#000000", "radius": 16},
}


COMPONENT_COLOR_TOKENS: dict[str, dict[str, str]] = {
    "card": {
        "background": "panel_bg",
        "queue_background": "queue_panel_bg",
        "border": "panel_border",
        "hover_border": "panel_border_hover",
        "title_color": "card_title_text",
        "body_color": "card_body_text",
    },
    "button": {
        "background": "button_bg",
        "text": "button_text",
        "hover_background": "button_bg_hover",
        "hover_text": "button_hover_text",
        "pressed_background": "button_bg_pressed",
        "pressed_text": "button_pressed_text",
        "border": "button_border",
        "hover_border": "button_border_hover",
        "disabled_background": "button_disabled_bg",
        "disabled_text": "button_disabled_text",
    },
    "primary_button": {
        "background": "primary_button_bg_start",
        "background_end": "primary_button_bg_end",
        "text": "primary_button_text",
        "hover_background": "primary_button_hover_start",
        "hover_background_end": "primary_button_hover_end",
        "pressed_background": "primary_button_pressed_start",
        "pressed_background_end": "primary_button_pressed_end",
        "border": "primary_button_border",
        "hover_border": "primary_button_border_hover",
        "disabled_background": "primary_button_disabled_bg",
        "disabled_text": "primary_button_disabled_text",
        "hint_text": "primary_button_hint_text",
        "progress_start": "primary_button_progress_start",
        "progress_mid": "primary_button_progress_mid",
        "progress_end": "primary_button_progress_end",
    },
    "input": {
        "background": "field_bg",
        "background_alt": "field_bg_alt",
        "hover_background": "field_hover_bg",
        "focus_background": "field_focus_bg",
        "text": "text_value",
        "border": "field_border",
        "hover_border": "field_border_hover",
        "focus_border": "field_border_focus",
        "placeholder": "placeholder_text",
    },
    "sidebar": {
        "background": "sidebar_bg",
        "border": "sidebar_border",
        "text": "text_nav",
        "hover_text": "nav_text_hover",
        "selected_text": "nav_text_checked",
        "selected_hover_text": "nav_text_checked_hover",
        "hover_background": "nav_bg_hover",
        "selected_background": "nav_bg_checked",
        "selected_hover_background": "nav_bg_checked_hover",
        "selected_border": "nav_border_checked",
        "hover_icon": "nav_icon_hover",
        "selected_icon": "nav_icon_checked",
    },
    "window_controls": {
        "text": "titlebar_button",
        "border": "titlebar_button_border",
        "hover_background": "titlebar_button_hover_bg",
        "hover_text": "titlebar_button_hover_text",
        "hover_border": "titlebar_button_hover_border",
        "pressed_background": "titlebar_button_pressed_bg",
        "pressed_text": "titlebar_button_pressed_text",
        "pressed_border": "titlebar_button_pressed_border",
        "close_hover_background": "titlebar_close_hover_bg",
        "close_hover_text": "titlebar_close_hover_text",
        "close_hover_border": "titlebar_close_hover_border",
        "close_pressed_background": "titlebar_close_pressed_bg",
        "close_pressed_text": "titlebar_close_pressed_text",
        "close_pressed_border": "titlebar_close_pressed_border",
    },
}


COMPONENT_SHAPE_TOKENS: dict[str, dict[str, str]] = {
    "card": {
        "cut_corner_size": "panel_cut_corner_size",
        "radius": "radius_md",
        "border_width": "border_width",
    },
    "button": {
        "cut_corner_size": "button_cut_corner_size",
        "radius": "radius_md",
        "border_width": "border_width",
    },
    "primary_button": {
        "cut_corner_size": "button_cut_corner_size",
        "radius": "radius_md",
        "border_width": "border_width",
    },
    "input": {
        "cut_corner_size": "field_cut_corner_size",
        "radius": "radius_sm",
        "border_width": "border_width",
    },
}


COMPONENT_EXTRA_FIELDS: dict[str, set[str]] = {
    "button": {
        "left_border",
        "hover_left_border",
        "pressed_border",
        "pressed_left_border",
        "disabled_border",
        "disabled_left_border",
        "left_border_width",
        "font_weight",
        "padding_horizontal",
        "padding_vertical",
    },
    "primary_button": {
        "left_border",
        "right_border",
        "hover_left_border",
        "hover_right_border",
        "hover_text",
        "pressed_border",
        "pressed_text",
        "disabled_border",
        "disabled_left_border",
        "disabled_right_border",
        "left_border_width",
        "right_border_width",
        "font_weight",
        "padding_horizontal",
        "padding_vertical",
    },
}


COMPONENT_EXTRA_COLOR_FIELDS: dict[str, set[str]] = {
    "button": {
        "left_border",
        "hover_left_border",
        "pressed_border",
        "pressed_left_border",
        "disabled_border",
        "disabled_left_border",
    },
    "primary_button": {
        "left_border",
        "right_border",
        "hover_left_border",
        "hover_right_border",
        "hover_text",
        "pressed_border",
        "pressed_text",
        "disabled_border",
        "disabled_left_border",
        "disabled_right_border",
    },
}


COLOR_REFERENCES: dict[str, str] = {
    "background.app": "app_bg",
    "background.body": "body_bg",
    "background.page": "page_bg",
    "background.panel": "panel_bg",
    "background.panel_alt": "queue_panel_bg",
    "background.queue": "queue_bg",
    "text.primary": "text",
    "text.strong": "text_strong",
    "text.secondary": "text_soft",
    "text.muted": "text_muted",
    "text.dim": "text_dim",
    "text.title": "text_title",
    "text.value": "text_value",
    "text.path": "path_text",
    "accent.primary": "accent",
    "accent.secondary": "accent_alt",
    "accent.soft": "accent_soft",
    "accent.danger": "danger",
    "accent.success": "success",
    "accent.warning": "warning",
    "border.normal": "panel_border",
    "border.hover": "panel_border_hover",
    "border.focus": "field_border_focus",
    "control.field_bg": "field_bg",
    "control.button_bg": "button_bg",
    "control.selection_bg": "selection_bg",
}


SCHEMA2_SEMANTIC_COLOR_ALIASES: dict[str, str] = {
    "app": "app_bg",
    "body": "body_bg",
    "page": "page_bg",
    "surface": "panel_bg",
    "surface_alt": "queue_panel_bg",
    "panel": "panel_bg",
    "panel_alt": "queue_panel_bg",
    "field": "field_bg",
    "field_border": "field_border",
    "selection": "selection_bg",
    "selection_text": "selection_text",
    "text_primary": "text",
    "text": "text",
    "text_strong": "text_strong",
    "text_secondary": "text_soft",
    "text_muted": "text_muted",
    "text_dim": "text_dim",
    "text_value": "text_value",
    "accent": "accent",
    "accent_hover": "accent_hover",
    "accent_soft": "accent_soft",
    "accent_alt": "accent_alt",
    "success": "success",
    "warning": "warning",
    "danger": "danger",
    "border": "panel_border",
    "border_hover": "panel_border_hover",
    "border_focus": "field_border_focus",
}


COMPONENT_STATE_FIELD_ALIASES: dict[str, dict[str, dict[str, str]]] = {
    "card": {
        "normal": {
            "bg": "background",
            "background": "background",
            "queue_bg": "queue_background",
            "queue_background": "queue_background",
            "border": "border",
            "title": "title_color",
            "title_color": "title_color",
            "body": "body_color",
            "body_color": "body_color",
        },
        "hover": {
            "border": "hover_border",
            "hover_border": "hover_border",
        },
    },
    "button": {
        "normal": {
            "bg": "background",
            "background": "background",
            "text": "text",
            "color": "text",
            "border": "border",
            "left_border": "left_border",
        },
        "hover": {
            "bg": "hover_background",
            "background": "hover_background",
            "text": "hover_text",
            "color": "hover_text",
            "border": "hover_border",
            "left_border": "hover_left_border",
        },
        "pressed": {
            "bg": "pressed_background",
            "background": "pressed_background",
            "text": "pressed_text",
            "color": "pressed_text",
            "border": "pressed_border",
            "left_border": "pressed_left_border",
        },
        "disabled": {
            "bg": "disabled_background",
            "background": "disabled_background",
            "text": "disabled_text",
            "color": "disabled_text",
            "border": "disabled_border",
            "left_border": "disabled_left_border",
        },
    },
    "primary_button": {
        "normal": {
            "bg": "background",
            "background": "background",
            "bg_end": "background_end",
            "background_end": "background_end",
            "text": "text",
            "color": "text",
            "border": "border",
            "left_border": "left_border",
            "right_border": "right_border",
        },
        "hover": {
            "bg": "hover_background",
            "background": "hover_background",
            "bg_end": "hover_background_end",
            "background_end": "hover_background_end",
            "text": "hover_text",
            "color": "hover_text",
            "border": "hover_border",
            "left_border": "hover_left_border",
            "right_border": "hover_right_border",
        },
        "pressed": {
            "bg": "pressed_background",
            "background": "pressed_background",
            "bg_end": "pressed_background_end",
            "background_end": "pressed_background_end",
            "text": "pressed_text",
            "color": "pressed_text",
            "border": "pressed_border",
        },
        "disabled": {
            "bg": "disabled_background",
            "background": "disabled_background",
            "text": "disabled_text",
            "color": "disabled_text",
            "border": "disabled_border",
            "left_border": "disabled_left_border",
            "right_border": "disabled_right_border",
        },
    },
    "input": {
        "normal": {
            "bg": "background",
            "background": "background",
            "bg_alt": "background_alt",
            "background_alt": "background_alt",
            "text": "text",
            "color": "text",
            "border": "border",
            "placeholder": "placeholder",
        },
        "hover": {
            "bg": "hover_background",
            "background": "hover_background",
            "border": "hover_border",
        },
        "focus": {
            "bg": "focus_background",
            "background": "focus_background",
            "border": "focus_border",
        },
    },
    "sidebar": {
        "normal": {
            "bg": "background",
            "background": "background",
            "text": "text",
            "color": "text",
            "border": "border",
        },
        "hover": {
            "bg": "hover_background",
            "background": "hover_background",
            "text": "hover_text",
            "color": "hover_text",
            "icon": "hover_icon",
        },
        "selected": {
            "bg": "selected_background",
            "background": "selected_background",
            "text": "selected_text",
            "color": "selected_text",
            "border": "selected_border",
            "icon": "selected_icon",
        },
        "selected_hover": {
            "bg": "selected_hover_background",
            "background": "selected_hover_background",
            "text": "selected_hover_text",
            "color": "selected_hover_text",
        },
    },
    "window_controls": {
        "normal": {
            "text": "text",
            "color": "text",
            "border": "border",
        },
        "hover": {
            "bg": "hover_background",
            "background": "hover_background",
            "text": "hover_text",
            "color": "hover_text",
            "border": "hover_border",
        },
        "pressed": {
            "bg": "pressed_background",
            "background": "pressed_background",
            "text": "pressed_text",
            "color": "pressed_text",
            "border": "pressed_border",
        },
        "close_hover": {
            "bg": "close_hover_background",
            "background": "close_hover_background",
            "text": "close_hover_text",
            "color": "close_hover_text",
            "border": "close_hover_border",
        },
        "close_pressed": {
            "bg": "close_pressed_background",
            "background": "close_pressed_background",
            "text": "close_pressed_text",
            "color": "close_pressed_text",
            "border": "close_pressed_border",
        },
    },
}


COMPONENT_NESTED_GROUPS = {"normal", "hover", "pressed", "disabled", "focus", "selected", "selected_hover", "close_hover", "close_pressed", "shape"}
COMPONENT_PASSTHROUGH_GROUPS = {"card": {"glass"}}


SOURCE_RADIUS_TOKENS: dict[str, str] = {
    "1": "radius_xs",
    "2": "radius_xs",
    "3": "radius_xs",
    "4": "radius_sm",
    "6": "radius_sm",
    "7": "radius_md",
    "8": "radius_md",
    "14": "radius_lg",
    "16": "radius_xl",
    "22": "radius_pill",
}


SOURCE_BORDER_WIDTH_TOKENS: dict[str, str] = {
    "1": "border_width",
    "2": "border_width_strong",
    "3": "border_width_accent",
}


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$")


@dataclass(frozen=True)
class LoadedTheme:
    ref: str
    theme_id: str
    schema_version: int
    name: str
    description: str
    meta: dict[str, Any]
    colors: dict[str, str]
    fonts: dict[str, str | int]
    shape: dict[str, int]
    effects: dict[str, dict[str, str | int | bool]]
    components: dict[str, dict[str, Any]]
    path: Path | None = None
    errors: tuple[str, ...] = ()
    background: dict[str, Any] | None = None
    font_files: tuple[tuple[str, Path], ...] = ()
    pkg_root: Path | None = None
    background_tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    background_transitions: dict[str, dict[str, Any]] = field(default_factory=dict)
    background_motions: dict[str, dict[str, Any]] = field(default_factory=dict)
    page_backgrounds: dict[str, dict[str, Any]] = field(default_factory=dict)
    rich_text_roles: dict[str, dict[str, Any]] = field(default_factory=dict)
    text_effects: dict[str, dict[str, Any]] = field(default_factory=dict)
    rich_text: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ThemePackage:
    """统一三种主题形式后的句柄：一个根目录 + 一份 theme.json + 原始 ref。

    - .json 文件：pkg_root = 文件所在目录，manifest = 该文件
    - 文件夹式：pkg_root = 文件夹，manifest = theme.json（兜底首个 *.json）
    - .optheme 包：pkg_root = 解压缓存目录，manifest = pkg_root/theme.json
    """

    ref: str
    pkg_root: Path
    manifest: Path


@dataclass(frozen=True)
class ThemeOption:
    ref: str
    name: str
    description: str = ""
    path: Path | None = None
    error: str = ""


def user_theme_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "OnionProtocol" / "themes"


def bundled_theme_dir(app_dir: str | Path) -> Path:
    return Path(app_dir) / "themes"


def theme_dirs(app_dir: str | Path) -> list[Path]:
    from app.paths import SOURCE_ROOT, resource_root

    dirs = [bundled_theme_dir(app_dir)]
    if Path(app_dir).resolve() == SOURCE_ROOT:
        dirs.append(resource_root() / "themes")
    dirs.append(user_theme_dir())
    unique: list[Path] = []
    for directory in dirs:
        if not any(_same_path(directory, existing) for existing in unique):
            unique.append(directory)
    return unique


def ensure_user_theme_dir() -> Path:
    directory = user_theme_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def theme_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "OnionProtocol" / "theme_cache"


def _optheme_cache_key(zip_path: Path) -> str:
    try:
        stat = zip_path.stat()
        signature = f"{zip_path.resolve()}|{int(stat.st_mtime)}|{stat.st_size}"
    except Exception:
        signature = str(zip_path)
    return hashlib.sha1(signature.encode("utf-8", "replace")).hexdigest()[:16]


def _is_safe_zip_member(name: str) -> bool:
    """zip slip 防护：拒绝绝对路径或包含 .. 的成员。"""
    normalized = name.replace("\\", "/")
    if not normalized or normalized.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    parts = [part for part in normalized.split("/") if part]
    return ".." not in parts


def extract_optheme(zip_path: Path) -> Path:
    """把 .optheme 解压到缓存目录并返回根目录；已存在且含 theme.json 则复用。"""
    cache_root = theme_cache_dir()
    target = cache_root / _optheme_cache_key(zip_path)
    if (target / THEME_FOLDER_MANIFEST).is_file():
        return target
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            if member.endswith("/"):
                continue
            if not _is_safe_zip_member(member):
                continue
            destination = target / member
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, destination.open("wb") as handle:
                shutil.copyfileobj(source, handle)
    return target


def _folder_manifest(directory: Path) -> Path | None:
    manifest = directory / THEME_FOLDER_MANIFEST
    if manifest.is_file():
        return manifest
    try:
        candidates = sorted(directory.glob(f"*{THEME_FILE_EXTENSION}"))
    except Exception:
        candidates = []
    return candidates[0] if candidates else None


def resolve_theme_package(theme_ref: str, app_dir: str | Path) -> ThemePackage | None:
    """把 .json / 文件夹 / .optheme 三种形式统一为 (pkg_root, manifest)。"""
    raw = str(theme_ref or "").strip()
    if not raw:
        return None
    if raw == DEFAULT_THEME_ID:
        return None
    if raw == LEGACY_DEFAULT_THEME_ID or raw == SOLID_DARK_PURPLE_THEME_ID:
        return None
    candidates: list[Path] = []
    path = Path(raw)
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.append(path)
        for directory in theme_dirs(app_dir):
            candidates.append(directory / raw)
            lowered = raw.lower()
            if not lowered.endswith(THEME_FILE_EXTENSION) and not lowered.endswith(THEME_PACKAGE_EXTENSION):
                candidates.append(directory / f"{raw}{THEME_FILE_EXTENSION}")
                candidates.append(directory / f"{raw}{THEME_PACKAGE_EXTENSION}")
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            continue
        try:
            if resolved.is_dir():
                manifest = _folder_manifest(resolved)
                if manifest is not None:
                    return ThemePackage(ref=str(resolved), pkg_root=resolved, manifest=manifest)
                continue
            if not resolved.is_file():
                continue
        except Exception:
            continue
        suffix = resolved.suffix.lower()
        if suffix == THEME_PACKAGE_EXTENSION:
            try:
                pkg_root = extract_optheme(resolved)
            except Exception:
                continue
            manifest = pkg_root / THEME_FOLDER_MANIFEST
            if not manifest.is_file():
                manifest = _folder_manifest(pkg_root) or manifest
            return ThemePackage(ref=str(resolved), pkg_root=pkg_root, manifest=manifest)
        # 普通 .json（或任意被指定的文件）
        return ThemePackage(ref=str(resolved), pkg_root=resolved.parent, manifest=resolved)
    return None


def default_theme() -> LoadedTheme:
    try:
        raw = zlib.decompress(base64.b64decode(MAHIRO_DEFAULT_THEME_JSON_Z85)).decode("utf-8")
        data = json.loads(raw)
    except Exception as exc:
        fallback = solid_dark_purple_theme()
        return replace(
            fallback,
            ref=DEFAULT_THEME_ID,
            theme_id="mahiro_rust_pastel",
            name=tr("theme.mahiro_rust_pastel.name"),
            description="",
            errors=tuple((*fallback.errors, tr("theme.default_theme.text_11d2fe963b", value1=exc))),
        )
    theme = _load_theme_data(
        data,
        pkg_root=Path(__file__).resolve().parents[1],
        pkg_ref=DEFAULT_THEME_ID,
        path=None,
    )
    colors = dict(theme.colors)
    colors["resource_browser_thumb_border"] = "#5796df"
    colors["resource_browser_thumb_hover_border"] = "#78b4f0"
    colors["resource_browser_thumb_selected_border"] = "#f48cac"
    return replace(
        theme,
        name=tr("theme.mahiro_rust_pastel.name"),
        colors=colors,
    )


def solid_dark_purple_theme(ref: str = SOLID_DARK_PURPLE_THEME_ID, errors: tuple[str, ...] = ()) -> LoadedTheme:
    return LoadedTheme(
        ref=ref,
        theme_id="solid_dark_purple",
        schema_version=CURRENT_THEME_SCHEMA_VERSION,
        name=tr("theme.solid_dark_purple.name"),
        description=tr("theme.solid_dark_purple.description"),
        meta={"tags": ["dark", "charcoal-navy", "color-series", "builtin"]},
        colors=dict(DEFAULT_THEME_COLORS),
        fonts=dict(DEFAULT_THEME_FONTS),
        shape=dict(DEFAULT_THEME_SHAPE),
        effects=_default_effects_for_colors(DEFAULT_THEME_COLORS),
        components={},
        errors=errors,
        background_tokens={},
        background_transitions={},
        background_motions={},
        page_backgrounds={},
        rich_text_roles={},
        text_effects={},
        rich_text={},
    )


def list_theme_options(app_dir: str | Path) -> list[ThemeOption]:
    default = default_theme()
    options = [
        ThemeOption(ref=DEFAULT_THEME_ID, name=default.name, description=default.description, error="；".join(default.errors)),
        ThemeOption(ref=SOLID_DARK_PURPLE_THEME_ID, name=tr("theme.solid_dark_purple.name"), description=tr("theme.solid_dark_purple.description")),
    ]
    seen: set[str] = {DEFAULT_THEME_ID.lower(), SOLID_DARK_PURPLE_THEME_ID.lower(), LEGACY_DEFAULT_THEME_ID.lower()}

    def _add(ref: str, manifest: Path | None, source: Path) -> None:
        key = ref.lower()
        if key in seen:
            return
        seen.add(key)
        name, description, error = _read_theme_display_info(manifest) if manifest else (source.stem, "", tr("theme.add.text_393daeb2d7"))
        options.append(ThemeOption(ref=ref, name=name or source.stem, description=description, path=source, error=error))

    for directory in theme_dirs(app_dir):
        try:
            entries = sorted(directory.iterdir())
        except Exception:
            continue
        for entry in entries:
            try:
                if entry.is_dir():
                    manifest = _folder_manifest(entry)
                    if manifest is None:
                        continue
                    _add(str(entry.resolve()), manifest, entry)
                    continue
                suffix = entry.suffix.lower()
                if suffix == THEME_FILE_EXTENSION:
                    if entry.name in BUILTIN_THEME_FILE_NAMES:
                        continue
                    _add(str(entry.resolve()), entry.resolve(), entry)
                elif suffix == THEME_PACKAGE_EXTENSION:
                    manifest = _optheme_manifest_for_listing(entry)
                    _add(str(entry.resolve()), manifest, entry)
            except Exception:
                continue
    return options


def _optheme_manifest_for_listing(zip_path: Path) -> Path | None:
    """列表展示需要真实 manifest 路径，这里走解压复用逻辑（命中缓存则不重复解压）。"""
    try:
        pkg_root = extract_optheme(zip_path)
    except Exception:
        return None
    manifest = pkg_root / THEME_FOLDER_MANIFEST
    if manifest.is_file():
        return manifest
    return _folder_manifest(pkg_root)


def load_theme(theme_ref: Any, app_dir: str | Path) -> LoadedTheme:
    ref = _normalize_theme_ref(theme_ref)
    if not ref or ref == DEFAULT_THEME_ID:
        return default_theme()
    if ref == SOLID_DARK_PURPLE_THEME_ID or ref == LEGACY_DEFAULT_THEME_ID:
        return solid_dark_purple_theme(ref=ref)
    package = resolve_theme_package(ref, app_dir)
    if package is None or not package.manifest.is_file():
        fallback = default_theme()
        return replace(fallback, errors=tuple((*fallback.errors, tr("theme.load_theme.text_b24903466a", value1=ref))))
    return _load_theme_package(package)


def resolve_theme_path(theme_ref: str, app_dir: str | Path) -> Path | None:
    """兼容旧调用：返回主题 manifest 的真实路径（.json / 文件夹内 / 解压后）。"""
    package = resolve_theme_package(theme_ref, app_dir)
    if package is None:
        return None
    try:
        if package.manifest.is_file():
            return package.manifest.resolve()
    except Exception:
        return None
    return None


def theme_color(theme: LoadedTheme | dict[str, str] | None, token: str) -> str:
    colors = theme.colors if isinstance(theme, LoadedTheme) else theme
    if isinstance(colors, dict):
        value = colors.get(token)
        if isinstance(value, str) and value:
            return value
    return DEFAULT_THEME_COLORS.get(token, "#ffffff")


def theme_font(theme: LoadedTheme | None, token: str) -> str | int:
    fonts = theme.fonts if isinstance(theme, LoadedTheme) else None
    if isinstance(fonts, dict):
        value = fonts.get(token)
        if value is not None:
            return value
    return DEFAULT_THEME_FONTS.get(token, "")


def theme_shape(theme: LoadedTheme | None, token: str) -> int:
    shape = theme.shape if isinstance(theme, LoadedTheme) else None
    if isinstance(shape, dict):
        value = shape.get(token)
        if isinstance(value, int):
            return value
    return DEFAULT_THEME_SHAPE.get(token, 0)


def theme_effect_enabled(theme: LoadedTheme | None, effect: str) -> bool:
    value = _theme_effect_value(theme, effect, "enabled")
    return bool(value)


def theme_effect_color(theme: LoadedTheme | None, effect: str, fallback_token: str = "") -> str:
    if not theme_effect_enabled(theme, effect):
        return "#000000"
    value = _theme_effect_value(theme, effect, "color")
    if isinstance(value, str) and value:
        return value
    return theme_color(theme, fallback_token) if fallback_token else "#000000"


def theme_effect_radius(theme: LoadedTheme | None, effect: str, fallback: int = 12) -> int:
    value = _theme_effect_value(theme, effect, "radius")
    if isinstance(value, int):
        return value
    return fallback


def _theme_effect_value(theme: LoadedTheme | None, effect: str, field: str) -> str | int | bool | None:
    effects = theme.effects if isinstance(theme, LoadedTheme) else None
    if isinstance(effects, dict):
        config = effects.get(effect)
        if isinstance(config, dict):
            return config.get(field)
    return DEFAULT_THEME_EFFECTS.get(effect, {}).get(field)


def apply_theme_to_stylesheet(stylesheet: str, theme: LoadedTheme | dict[str, str] | None) -> str:
    colors = theme.colors if isinstance(theme, LoadedTheme) else theme
    if not isinstance(colors, dict):
        colors = DEFAULT_THEME_COLORS
    fonts = theme.fonts if isinstance(theme, LoadedTheme) else DEFAULT_THEME_FONTS
    shape = theme.shape if isinstance(theme, LoadedTheme) else DEFAULT_THEME_SHAPE

    def replace_color(match: re.Match[str]) -> str:
        source = match.group(0)
        token = SOURCE_COLOR_TOKENS.get(source) or SOURCE_COLOR_TOKENS.get(source.upper()) or SOURCE_COLOR_TOKENS.get(source.lower())
        if not token:
            return source
        return colors.get(token, DEFAULT_THEME_COLORS.get(token, source))

    def replace_font_size(match: re.Match[str]) -> str:
        source = match.group(1)
        token = SOURCE_FONT_SIZE_TOKENS.get(source)
        if not token:
            return match.group(0)
        return f"font-size: {fonts.get(token, DEFAULT_THEME_FONTS[token])}px"

    def replace_font_weight(match: re.Match[str]) -> str:
        source = match.group(1).strip()
        token = SOURCE_FONT_WEIGHT_TOKENS.get(source)
        if not token:
            return match.group(0)
        return f"font-weight: {fonts.get(token, DEFAULT_THEME_FONTS[token])}"

    def replace_radius(match: re.Match[str]) -> str:
        source = match.group(1)
        token = SOURCE_RADIUS_TOKENS.get(source)
        if not token:
            return match.group(0)
        return f"border-radius: {shape.get(token, DEFAULT_THEME_SHAPE[token])}px"

    def replace_border_width(match: re.Match[str]) -> str:
        prefix, source = match.group(1), match.group(2)
        token = SOURCE_BORDER_WIDTH_TOKENS.get(source)
        if not token:
            return match.group(0)
        return f"{prefix}{shape.get(token, DEFAULT_THEME_SHAPE[token])}px"

    themed = re.sub(r"#[0-9A-Fa-f]{3,6}\b", replace_color, stylesheet)
    mono_family = str(fonts.get("mono_family", DEFAULT_THEME_FONTS["mono_family"]))
    family = str(fonts.get("family", DEFAULT_THEME_FONTS["family"]))
    themed = re.sub(r"font-family:\s*Consolas,\s*'Cascadia Mono',\s*'Microsoft YaHei';", f"font-family: {mono_family};", themed)
    themed = re.sub(r"font-family:\s*Consolas,\s*'Microsoft YaHei';", f"font-family: {mono_family};", themed)
    themed = re.sub(r"font-family:\s*'Microsoft YaHei';", f"font-family: '{family}';", themed)
    themed = re.sub(r"font-size:\s*(\d+)px", replace_font_size, themed)
    themed = re.sub(r"font-weight:\s*(bold|\d+)", replace_font_weight, themed)
    themed = re.sub(r"border-radius:\s*(\d+)px", replace_radius, themed)
    themed = re.sub(r"(border(?:-(?!radius\b)[a-z-]+)?\s*:\s*)([123])px", replace_border_width, themed)
    return themed


def _load_theme_file(path: Path) -> LoadedTheme:
    """兼容旧调用：按单文件 manifest 加载，pkg_root 取文件所在目录。"""
    package = ThemePackage(ref=str(path.resolve()), pkg_root=path.resolve().parent, manifest=path.resolve())
    return _load_theme_package(package)


def _load_theme_package(package: ThemePackage) -> LoadedTheme:
    path = package.manifest
    pkg_root = package.pkg_root
    pkg_ref = package.ref
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as exc:
        fallback = default_theme()
        return replace(fallback, path=path, errors=tuple((*fallback.errors, tr("theme.load_theme_package.text_0ad9065e89", value1=exc))))
    if not isinstance(data, dict):
        fallback = default_theme()
        return replace(fallback, path=path, errors=tuple((*fallback.errors, tr("theme.load_theme_package.text_4a8fafae64"))))
    return _load_theme_data(data, pkg_root=pkg_root, pkg_ref=pkg_ref, path=path)


def _load_theme_data(
    data: dict[str, Any],
    *,
    pkg_root: Path,
    pkg_ref: str,
    path: Path | None,
) -> LoadedTheme:
    errors: list[str] = []
    schema_version = _parse_int(data.get("schema_version") or 1) or 1
    if not MIN_THEME_SCHEMA_VERSION <= schema_version <= CURRENT_THEME_SCHEMA_VERSION:
        errors.append(tr("theme.load_theme_data.text_17edc9408e", value1=schema_version, value2=CURRENT_THEME_SCHEMA_VERSION))
        schema_version = CURRENT_THEME_SCHEMA_VERSION
    fallback_stem = path.stem if path is not None else "builtin_theme"
    theme_id = _clean_identifier(data.get("id") or fallback_stem) or fallback_stem
    meta = _clean_theme_meta(data.get("meta", {}), errors)
    colors = dict(DEFAULT_THEME_COLORS)
    explicit_color_tokens: set[str] = set()
    color_refs: dict[str, dict[str, str]] = {"colors": colors, "color": colors}
    if schema_version >= 2:
        palette = _resolve_theme_color_namespace(data.get("palette", {}), colors, color_refs, errors, "palette")
        color_refs["palette"] = palette
        semantic = _resolve_theme_color_namespace(data.get("semantic", {}), colors, color_refs, errors, "semantic")
        color_refs["semantic"] = semantic
        explicit_color_tokens.update(_semantic_color_tokens(semantic))
        _apply_schema2_semantic_colors(colors, semantic)
    raw_colors = data.get("colors", {})
    if not isinstance(raw_colors, dict):
        errors.append(tr("theme.load_theme_data.text_77b0b5090e"))
        raw_colors = {}
    for key, value in raw_colors.items():
        token = str(key or "").strip()
        if token not in DEFAULT_THEME_COLORS:
            errors.append(tr("theme.load_theme_data.text_2d3d9418aa", value1=token))
            continue
        color = _resolve_theme_color(value, colors, color_refs)
        if color is None:
            errors.append(tr("theme.load_theme_data.text_85e0364d47", value1=token, value2=value))
            continue
        explicit_color_tokens.add(token)
        colors[token] = color
    raw_source_colors = data.get("source_colors", {})
    if isinstance(raw_source_colors, dict):
        for source, value in raw_source_colors.items():
            token = SOURCE_COLOR_TOKENS.get(str(source or "").strip())
            color = str(value or "").strip()
            if not token:
                errors.append(tr("theme.load_theme_data.text_ae18f7e0eb", value1=source))
                continue
            if not _is_hex_color(color):
                errors.append(tr("theme.load_theme_data.text_eb0266b3b2", value1=source, value2=color))
                continue
            explicit_color_tokens.add(token)
            colors[token] = _normalize_hex(color)
    fonts = dict(DEFAULT_THEME_FONTS)
    font_files: tuple[tuple[str, Path], ...] = ()
    raw_fonts = data.get("fonts", data.get("font", {}))
    if raw_fonts:
        if not isinstance(raw_fonts, dict):
            errors.append(tr("theme.load_theme_data.text_0218c4ff80"))
        else:
            # 字体文件声明（family_file/mono_family_file）单独收集，不进字号字典。
            font_files = _collect_font_files(raw_fonts, pkg_root, errors)
            merge_fonts = {k: v for k, v in raw_fonts.items() if k not in FONT_FILE_KEYS}
            _merge_theme_fonts(fonts, merge_fonts, errors)
    rich_text_roles = _clean_rich_text_roles(data.get("rich_text_roles", {}), colors, fonts, color_refs, errors)
    shape = dict(DEFAULT_THEME_SHAPE)
    raw_shape = data.get("shape", {})
    if raw_shape:
        if not isinstance(raw_shape, dict):
            errors.append(tr("theme.load_theme_data.text_e5ce33c8d9"))
        else:
            _merge_theme_shape(shape, raw_shape, errors)
    raw_components = data.get("components", {})
    if schema_version >= 2:
        raw_components = _normalize_schema2_components(raw_components, errors)
    components = _clean_theme_components(raw_components, errors)
    _apply_theme_components(colors, shape, components, errors, color_refs)
    _apply_contextual_theme_color_defaults(colors, explicit_color_tokens)
    effects = _default_effects_for_colors(colors)
    raw_effects = data.get("effects", {})
    if raw_effects:
        if not isinstance(raw_effects, dict):
            errors.append(tr("theme.load_theme_data.text_1a5a385e1c"))
        else:
            _merge_theme_effects(effects, raw_effects, colors, errors, color_refs)
    text_effects = _clean_text_effects(data.get("text_effects", {}), colors, color_refs, errors)
    rich_text = _clean_rich_text(data.get("rich_text", {}), errors)
    colors["card_title_glow"] = str(effects["card_title_glow"]["color"])
    colors["card_body_glow"] = str(effects["card_body_glow"]["color"])
    colors["page_title_glow"] = str(effects["page_title_glow"]["color"])
    colors["nav_glow_hover"] = str(effects["nav_hover_glow"]["color"])
    colors["nav_glow_checked"] = str(effects["nav_checked_glow"]["color"])
    name = str(data.get("name") or meta.get("name") or fallback_stem).strip() or fallback_stem
    description = _clean_theme_description(
        data.get("description")
        or data.get("desc")
        or data.get("summary")
        or meta.get("description")
        or meta.get("desc")
        or meta.get("summary")
    )
    background = _clean_theme_background(data.get("background"), pkg_root, errors, color_refs, colors)
    background_transitions = _clean_background_transitions(data.get("background_transitions", {}), errors)
    background_motions = _clean_background_motions(data.get("background_motions", {}), errors)
    background_tokens = _clean_background_tokens(data.get("background_tokens", {}), pkg_root, errors, color_refs, colors)
    if background is not None:
        background_tokens.setdefault(DEFAULT_BACKGROUND_TOKEN, dict(background))
    page_backgrounds = _clean_page_backgrounds(
        data.get("page_backgrounds", {}),
        background_tokens,
        pkg_root,
        errors,
        color_refs,
        colors,
    )
    return LoadedTheme(
        ref=pkg_ref,
        theme_id=theme_id,
        schema_version=schema_version,
        name=name,
        description=description,
        meta=meta,
        colors=colors,
        fonts=fonts,
        shape=shape,
        effects=effects,
        components=components,
        path=path.resolve() if path is not None else None,
        errors=tuple(errors),
        background=background,
        font_files=font_files,
        pkg_root=pkg_root,
        background_tokens=background_tokens,
        background_transitions=background_transitions,
        background_motions=background_motions,
        page_backgrounds=page_backgrounds,
        rich_text_roles=rich_text_roles,
        text_effects=text_effects,
        rich_text=rich_text,
    )


def _collect_font_files(raw_fonts: dict, pkg_root: Path | None, errors: list[str]) -> tuple[tuple[str, Path], ...]:
    """从 fonts 块提取 family_file/mono_family_file，解析为相对 pkg_root 的绝对路径。"""
    collected: list[tuple[str, Path]] = []
    for key in FONT_FILE_KEYS:
        raw = raw_fonts.get(key)
        if raw is None:
            continue
        rel = str(raw or "").strip()
        if not rel:
            continue
        path = Path(rel)
        if not path.is_absolute() and pkg_root is not None:
            path = (pkg_root / rel)
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path
        if not resolved.is_file():
            errors.append(tr("theme.collect_font_files.text_2e0f9c7508", value1=rel))
            continue
        collected.append((key, resolved))
    return tuple(collected)


def _clamp_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, num))


def _clean_theme_background(
    raw: Any,
    pkg_root: Path | None,
    errors: list[str],
    color_refs: dict[str, dict[str, str]] | None = None,
    colors: dict[str, str] | None = None,
    label: str = "background",
) -> dict[str, Any] | None:
    """解析 background 块；image 不存在则降级为 None（不显示壁纸，不报致命错误）。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_theme_background.text_25bd26fc04", value1=label))
        return None
    image_rel = str(raw.get("image") or "").strip()
    if not image_rel:
        return None
    image_path = Path(image_rel)
    if not image_path.is_absolute() and pkg_root is not None:
        image_path = pkg_root / image_rel
    try:
        image_path = image_path.resolve()
    except Exception:
        pass
    if not image_path.is_file():
        errors.append(tr("theme.clean_theme_background.text_5cec3a34c5", value1=image_rel))
        return None

    fit = str(raw.get("fit") or "cover").strip().lower()
    if fit != "cover":
        fit = "cover"
    overlay_color = str(raw.get("overlay_color") or "").strip()
    if overlay_color and colors is not None:
        resolved = _resolve_theme_color(overlay_color, colors, color_refs)
        overlay_color = resolved or overlay_color
    if overlay_color and not _is_hex_color(overlay_color):
        errors.append(tr("theme.clean_theme_background.text_8673fc44e0", value1=overlay_color))
        overlay_color = ""
    return {
        "image": str(image_path),
        "fit": fit,
        "overlay_color": _normalize_hex(overlay_color) if overlay_color else "",
        "overlay_opacity": _clamp_float(raw.get("overlay_opacity"), 0.35, 0.0, 1.0),
        "surface_alpha": _clamp_float(raw.get("surface_alpha"), 0.0, 0.0, 1.0),
        "panel_alpha": _clamp_float(raw.get("panel_alpha"), 0.55, 0.0, 1.0),
        "titlebar_alpha": _clamp_float(raw.get("titlebar_alpha"), 1.0, 0.0, 1.0),
        "field_alpha": _clamp_float(raw.get("field_alpha"), 1.0, 0.0, 1.0),
        "display_alpha": _clamp_float(raw.get("display_alpha"), 1.0, 0.0, 1.0),
        "card_alpha": _clamp_float(raw.get("card_alpha"), 0.60, 0.0, 1.0),
    }


def _clean_background_transitions(raw: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_background_transitions.text_d3034f73c8"))
        return {}
    allowed_types = {"crossfade", "slide_fade", "zoom_fade"}
    allowed_directions = {"from_right", "from_left", "from_top", "from_bottom", "to_right", "to_left", "to_top", "to_bottom"}
    allowed_easing = {"linear", "out_cubic", "in_out_cubic"}
    result: dict[str, dict[str, Any]] = {}
    for name, value in raw.items():
        token = _clean_identifier(name)
        if not token or not isinstance(value, dict):
            errors.append(tr("theme.clean_background_transitions.text_481b1fa888", value1=name))
            continue
        kind = str(value.get("type") or "crossfade").strip().lower()
        if kind not in allowed_types:
            errors.append(tr("theme.clean_background_transitions.text_215e2e323c", value1=kind))
            kind = "crossfade"
        direction = str(value.get("direction") or "from_right").strip().lower()
        if direction not in allowed_directions:
            direction = "from_right"
        easing = str(value.get("easing") or "out_cubic").strip().lower()
        if easing not in allowed_easing:
            easing = "out_cubic"
        result[token] = {
            "type": kind,
            "duration_ms": int(round(_clamp_float(value.get("duration_ms"), 280, 80, 2000))),
            "direction": direction,
            "distance": int(round(_clamp_float(value.get("distance"), 42, 0, 160))),
            "easing": easing,
        }
    return result


def _clean_background_motions(raw: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_background_motions.text_d8f8cebd83"))
        return {}
    allowed_types = {"mouse_parallax", "slow_drift"}
    result: dict[str, dict[str, Any]] = {}
    for name, value in raw.items():
        token = _clean_identifier(name)
        if not token or not isinstance(value, dict):
            errors.append(tr("theme.clean_background_motions.text_5b6f67b97e", value1=name))
            continue
        kind = str(value.get("type") or "mouse_parallax").strip().lower()
        if kind not in allowed_types:
            errors.append(tr("theme.clean_background_motions.text_3198609cbe", value1=kind))
            kind = "mouse_parallax"
        result[token] = {
            "type": kind,
            "amount": _clamp_float(value.get("amount"), 12.0, 0.0, 60.0),
            "smooth": _clamp_float(value.get("smooth"), 0.12, 0.01, 1.0),
            "zoom_safe_area": _clamp_float(value.get("zoom_safe_area"), 1.05, 1.0, 1.2),
            "speed": _clamp_float(value.get("speed"), 1.0, 0.05, 5.0),
        }
    return result


def _clean_background_tokens(
    raw: Any,
    pkg_root: Path | None,
    errors: list[str],
    color_refs: dict[str, dict[str, str]],
    colors: dict[str, str],
) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_background_tokens.text_32222229dc"))
        return {}
    result: dict[str, dict[str, Any]] = {}
    for name, value in raw.items():
        token = _clean_identifier(name)
        if not token:
            continue
        config = _clean_theme_background(value, pkg_root, errors, color_refs, colors, f"background_tokens.{token}")
        if config is None:
            continue
        if isinstance(value, dict):
            transition = str(value.get("transition") or "").strip()
            motion = str(value.get("motion") or "").strip()
            if transition:
                config["transition"] = transition
            if motion:
                config["motion"] = motion
        result[token] = config
    return result


def _clean_page_backgrounds(
    raw: Any,
    background_tokens: dict[str, dict[str, Any]],
    pkg_root: Path | None,
    errors: list[str],
    color_refs: dict[str, dict[str, str]],
    colors: dict[str, str],
) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_page_backgrounds.text_0d15e09d20"))
        return {}
    alpha_fields = {
        "overlay_opacity",
        "surface_alpha",
        "panel_alpha",
        "titlebar_alpha",
        "field_alpha",
        "display_alpha",
        "card_alpha",
    }
    result: dict[str, dict[str, Any]] = {}
    for page, value in raw.items():
        page_key = _clean_identifier(page)
        if not page_key:
            continue
        base: dict[str, Any] = {}
        override = value
        if isinstance(value, str):
            token = value.strip()
            if token not in background_tokens:
                errors.append(tr("theme.clean_page_backgrounds.text_6c5e6daa33", value1=page_key, value2=token))
                continue
            config = dict(background_tokens[token])
            config["token"] = token
            result[page_key] = config
            continue
        if not isinstance(value, dict):
            errors.append(tr("theme.clean_page_backgrounds.text_7e555d46b4", value1=page_key))
            continue
        token = str(value.get("token") or "").strip()
        if token:
            if token not in background_tokens:
                errors.append(tr("theme.clean_page_backgrounds.text_27e6954ca9", value1=page_key, value2=token))
            else:
                base = dict(background_tokens[token])
                base["token"] = token
        if value.get("image"):
            parsed = _clean_theme_background(value, pkg_root, errors, color_refs, colors, f"page_backgrounds.{page_key}")
            if parsed is not None:
                base.update(parsed)
        elif not base:
            errors.append(tr("theme.clean_page_backgrounds.text_7177269781", value1=page_key))
            continue
        overlay_color = str(value.get("overlay_color") or "").strip()
        if overlay_color:
            resolved = _resolve_theme_color(overlay_color, colors, color_refs)
            if resolved:
                base["overlay_color"] = resolved
        for field_name in alpha_fields:
            if field_name in value:
                base[field_name] = _clamp_float(value.get(field_name), float(base.get(field_name, 0.0)), 0.0, 1.0)
        for field_name in ("transition", "motion"):
            text = str(value.get(field_name) or "").strip()
            if text:
                base[field_name] = text
        result[page_key] = base
    return result


def _clean_rich_text_roles(
    raw: Any,
    colors: dict[str, str],
    fonts: dict[str, str | int],
    color_refs: dict[str, dict[str, str]],
    errors: list[str],
) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_rich_text_roles.text_708b7bd765"))
        return {}
    result: dict[str, dict[str, Any]] = {}
    for name, value in raw.items():
        token = _clean_identifier(name)
        if not token or not isinstance(value, dict):
            errors.append(tr("theme.clean_rich_text_roles.text_41c51cdc81", value1=name))
            continue
        role: dict[str, Any] = {}
        for field_name in ("color", "fill"):
            if field_name in value:
                color = _resolve_theme_color(value.get(field_name), colors, color_refs)
                if color:
                    role[field_name] = color
                else:
                    errors.append(tr("theme.clean_rich_text_roles.text_623bda3edd", value1=token, value2=field_name, value3=value.get(field_name)))
        if "font_weight" in value:
            weight_value = value.get("font_weight")
            if isinstance(weight_value, str) and weight_value in fonts:
                weight_value = fonts[weight_value]
            parsed = _parse_int(weight_value)
            if parsed is not None:
                role["font_weight"] = max(100, min(1000, parsed))
        if "effect" in value:
            role["effect"] = str(value.get("effect") or "").strip()
        for flag in ("italic", "underline"):
            if flag in value:
                role[flag] = bool(value.get(flag))
        result[token] = role
    return result


def _clean_text_effects(
    raw: Any,
    colors: dict[str, str],
    color_refs: dict[str, dict[str, str]],
    errors: list[str],
) -> dict[str, dict[str, Any]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_text_effects.text_57cb451f71"))
        return {}
    result: dict[str, dict[str, Any]] = {}
    allowed_animations = {"none", "breath", "shine", "glitch"}
    for name, value in raw.items():
        token = _clean_identifier(name)
        if not token or not isinstance(value, dict):
            errors.append(tr("theme.clean_text_effects.text_e15f50b694", value1=name))
            continue
        effect: dict[str, Any] = {}
        fill = _resolve_theme_color(value.get("fill"), colors, color_refs) if "fill" in value else None
        if fill:
            effect["fill"] = fill
        for group in ("outline", "glow", "gradient", "shadow"):
            raw_group = value.get(group)
            if not isinstance(raw_group, dict):
                continue
            clean: dict[str, Any] = {}
            for key, raw_value in raw_group.items():
                key_text = str(key or "").strip()
                if key_text in {"color", "from", "to"}:
                    color = _resolve_theme_color(raw_value, colors, color_refs)
                    if color:
                        clean[key_text] = color
                elif key_text in {"width", "radius", "layers"}:
                    clean[key_text] = int(round(_clamp_float(raw_value, 1, 0, 64)))
                elif key_text == "alpha":
                    clean[key_text] = _clamp_float(raw_value, 1.0, 0.0, 1.0)
                elif key_text == "direction":
                    clean[key_text] = str(raw_value or "horizontal").strip().lower()
            if clean:
                effect[group] = clean
        raw_animation = value.get("animation")
        if isinstance(raw_animation, dict):
            kind = str(raw_animation.get("type") or "none").strip().lower()
            if kind not in allowed_animations:
                kind = "none"
            effect["animation"] = {
                "type": kind,
                "intensity": _clamp_float(raw_animation.get("intensity"), 0.15, 0.0, 0.35 if kind == "glitch" else 1.0),
                "speed": _clamp_float(raw_animation.get("speed"), 1.0, 0.05, 5.0),
            }
        result[token] = effect
    return result


def _clean_rich_text(raw: Any, errors: list[str]) -> dict[str, Any]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        errors.append(tr("theme.clean_rich_text.text_63c3b5cd1d"))
        return {}

    def clean_segments(value: Any, label: str) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            errors.append(tr("theme.clean_segments.text_ab232d2955", value1=label))
            return []
        segments: list[dict[str, Any]] = []
        for index, item in enumerate(value):
            if isinstance(item, str):
                segments.append({"text": item})
                continue
            if not isinstance(item, dict):
                errors.append(tr("theme.clean_segments.text_00eb39a893", value1=label, value2=index))
                continue
            text = str(item.get("text") or "")
            segment: dict[str, Any] = {"text": text}
            for key in ("role", "color", "effect", "font_weight"):
                if key in item:
                    segment[key] = str(item.get(key) or "").strip()
            for flag in ("italic", "underline"):
                if flag in item:
                    segment[flag] = bool(item.get(flag))
            segments.append(segment)
        return segments

    result: dict[str, Any] = {}
    for key, value in raw.items():
        text_key = str(key or "").strip()
        if not text_key:
            continue
        if isinstance(value, list):
            result[text_key] = clean_segments(value, f"rich_text.{text_key}")
        elif isinstance(value, dict):
            localized: dict[str, list[dict[str, Any]]] = {}
            for locale, locale_value in value.items():
                locale_key = str(locale or "").strip()
                if not locale_key:
                    continue
                localized[locale_key] = clean_segments(locale_value, f"rich_text.{text_key}.{locale_key}")
            result[text_key] = localized
        else:
            errors.append(tr("theme.clean_rich_text.text_2c33febf79", value1=text_key))
    return result


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    value = str(hex_color or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return hex_color
    try:
        r = int(value[0:2], 16)
        g = int(value[2:4], 16)
        b = int(value[4:6], 16)
    except ValueError:
        return hex_color
    a = max(0.0, min(1.0, float(alpha)))
    return f"rgba({r}, {g}, {b}, {a:.3f})"


def resolve_theme_background(theme: LoadedTheme | None, page_key: str | None = None) -> dict[str, Any] | None:
    """返回当前页面最终壁纸配置；页面未配置时回退旧 background。"""
    if not isinstance(theme, LoadedTheme):
        return None
    key = _clean_identifier(page_key or "")
    background: dict[str, Any] | None = None
    if key and isinstance(theme.page_backgrounds, dict):
        page_background = theme.page_backgrounds.get(key)
        if isinstance(page_background, dict) and page_background.get("image"):
            background = dict(page_background)
    if background is None and isinstance(theme.background, dict) and theme.background.get("image"):
        background = dict(theme.background)
        background.setdefault("token", DEFAULT_BACKGROUND_TOKEN)
    if not background:
        return None
    transition_name = str(background.get("transition") or "").strip()
    motion_name = str(background.get("motion") or "").strip()
    if transition_name and transition_name in theme.background_transitions:
        background["transition_config"] = dict(theme.background_transitions[transition_name])
    if motion_name and motion_name in theme.background_motions:
        background["motion_config"] = dict(theme.background_motions[motion_name])
    return background


def background_is_active(theme: LoadedTheme | dict[str, Any] | None) -> bool:
    background = theme if isinstance(theme, dict) else getattr(theme, "background", None)
    return bool(isinstance(background, dict) and background.get("image"))


def apply_background_transparency(colors: dict[str, str], background: dict[str, Any] | None) -> dict[str, str]:
    """壁纸激活时把指定背景 token 转为 rgba，让壁纸透出；否则原样返回。"""
    if not isinstance(background, dict) or not background.get("image"):
        return colors
    surface_alpha = float(background.get("surface_alpha", 0.0))
    titlebar_alpha = float(background.get("titlebar_alpha", 1.0))
    panel_alpha = float(background.get("panel_alpha", 0.55))
    field_alpha = float(background.get("field_alpha", 1.0))
    display_alpha = float(background.get("display_alpha", 1.0))
    result = dict(colors)

    def apply_alpha(tokens: tuple[str, ...], alpha: float) -> None:
        for token in tokens:
            if token in result:
                result[token] = _hex_to_rgba(result[token], alpha)

    apply_alpha(WALLPAPER_SURFACE_TOKENS, surface_alpha)
    apply_alpha(WALLPAPER_PAGE_TOKENS, 0.0)
    if titlebar_alpha < 1.0:
        apply_alpha(WALLPAPER_TITLEBAR_TOKENS, titlebar_alpha)
    apply_alpha(WALLPAPER_PANEL_TOKENS, panel_alpha)
    if field_alpha < 1.0:
        apply_alpha(WALLPAPER_FIELD_TOKENS, field_alpha)
    if display_alpha < 1.0:
        apply_alpha(WALLPAPER_DISPLAY_TOKENS, display_alpha)
    return result


def _read_theme_display_info(path: Path) -> tuple[str, str, str]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            meta = data.get("meta")
            if not isinstance(meta, dict):
                meta = {}
            return (
                str(data.get("name") or meta.get("name") or path.stem),
                _clean_theme_description(
                    data.get("description")
                    or data.get("desc")
                    or data.get("summary")
                    or meta.get("description")
                    or meta.get("desc")
                    or meta.get("summary")
                ),
                "",
            )
    except Exception as exc:
        return path.stem, "", str(exc)
    return path.stem, "", ""


def _clean_theme_description(value: Any) -> str:
    text = str(value or "").strip()
    return " ".join(text.split())


def _clean_identifier(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^a-zA-Z0-9_.-]+", "_", text)
    return text.strip("_.-")


def _clean_theme_meta(value: Any, errors: list[str]) -> dict[str, Any]:
    if not value:
        return {}
    if not isinstance(value, dict):
        errors.append(tr("theme.clean_theme_meta.text_9e3e8fe3b2"))
        return {}
    meta: dict[str, Any] = {}
    for key, raw in value.items():
        token = str(key or "").strip()
        if not token:
            continue
        if isinstance(raw, (str, int, float, bool)) or raw is None:
            meta[token] = raw
        elif isinstance(raw, list):
            meta[token] = [str(item) for item in raw if str(item).strip()]
        else:
            errors.append(tr("theme.clean_theme_meta.text_bd9cf08931", value1=token))
    return meta


def _resolve_theme_color_namespace(
    value: Any,
    colors: dict[str, str],
    refs: dict[str, dict[str, str]],
    errors: list[str],
    label: str,
) -> dict[str, str]:
    if not value:
        return {}
    if not isinstance(value, dict):
        errors.append(tr("theme.resolve_theme_color_namespace.text_673d227aa0", value1=label))
        return {}
    namespace: dict[str, str] = {}
    local_refs = dict(refs)
    local_refs[label] = namespace
    pending = {str(key or "").strip(): raw for key, raw in value.items() if str(key or "").strip()}
    for _ in range(max(1, len(pending))):
        progressed = False
        for key, raw in list(pending.items()):
            color = _resolve_theme_color(raw, colors, local_refs)
            if color is None:
                continue
            namespace[key] = color
            pending.pop(key)
            progressed = True
        if not pending or not progressed:
            break
    for key, raw in pending.items():
        errors.append(tr("theme.resolve_theme_color_namespace.text_b175962b9c", value1=label, value2=key, value3=raw))
    return namespace


def _apply_schema2_semantic_colors(colors: dict[str, str], semantic: dict[str, str]) -> None:
    for key, color in semantic.items():
        token = SCHEMA2_SEMANTIC_COLOR_ALIASES.get(key, key)
        if token in DEFAULT_THEME_COLORS:
            colors[token] = color


def _semantic_color_tokens(semantic: dict[str, str]) -> set[str]:
    tokens: set[str] = set()
    for key in semantic:
        token = SCHEMA2_SEMANTIC_COLOR_ALIASES.get(key, key)
        if token in DEFAULT_THEME_COLORS:
            tokens.add(token)
    return tokens


UPDATE_ALERT_CANDIDATE_TOKENS = (
    "accent_alt_2",
    "accent_alt",
    "accent_soft",
    "warning",
    "success",
    "danger",
    "text_value",
    "path_text",
    "primary_button_border_hover",
    "field_border_focus",
    "nav_text_hover",
    "panel_border_hover",
    "titlebar_button",
)

UPDATE_ALERT_BACKGROUND_TOKENS = (
    "app_bg",
    "body_bg",
    "page_bg",
    "titlebar_bg",
    "panel_bg",
    "queue_panel_bg",
    "sidebar_bg",
    "field_bg",
    "field_bg_alt",
)


def _derive_update_alert_colors(colors: dict[str, str], explicit_tokens: set[str]) -> None:
    if "update_alert_off" not in explicit_tokens:
        colors["update_alert_off"] = colors.get("titlebar_subtitle", DEFAULT_THEME_COLORS["titlebar_subtitle"])
    if "update_alert_on" in explicit_tokens:
        return
    colors["update_alert_on"] = _pick_update_alert_on_color(colors, colors["update_alert_off"])


def _pick_update_alert_on_color(colors: dict[str, str], base_color: str) -> str:
    base_rgb = _hex_to_rgb(base_color)
    primary_rgb = _hex_to_rgb(colors.get("accent", ""))
    titlebar_bg_rgb = _hex_to_rgb(colors.get("titlebar_bg", ""))
    background_rgbs = [
        rgb
        for token in UPDATE_ALERT_BACKGROUND_TOKENS
        for rgb in [_hex_to_rgb(colors.get(token, ""))]
        if rgb is not None
    ]
    best_color = colors.get("warning", DEFAULT_THEME_COLORS["update_alert_on"])
    best_score = -1.0
    seen: set[str] = set()
    for token in UPDATE_ALERT_CANDIDATE_TOKENS:
        color = colors.get(token)
        rgb = _hex_to_rgb(color)
        if rgb is None:
            continue
        normalized = _normalize_hex(str(color))
        if normalized.lower() in seen:
            continue
        seen.add(normalized.lower())
        if base_rgb is not None and _rgb_distance(rgb, base_rgb) < 0.20:
            continue
        if background_rgbs and min(_rgb_distance(rgb, bg) for bg in background_rgbs) < 0.10:
            continue
        if titlebar_bg_rgb is not None and _contrast_ratio(rgb, titlebar_bg_rgb) < 1.45:
            continue
        score = 0.0
        if primary_rgb is not None:
            score += _hue_distance(rgb, primary_rgb) * 2.1
        if base_rgb is not None:
            score += _rgb_distance(rgb, base_rgb)
        if titlebar_bg_rgb is not None:
            score += min(_contrast_ratio(rgb, titlebar_bg_rgb), 7.0) * 0.10
        score += _color_saturation(rgb) * 0.35
        if score > best_score:
            best_score = score
            best_color = normalized
    return best_color


def _hex_to_rgb(value: str | None) -> tuple[int, int, int] | None:
    text = str(value or "").strip()
    if not _is_hex_color(text):
        return None
    raw = _normalize_hex(text).lstrip("#")
    try:
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return None


def _rgb_distance(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    return sum((a - b) ** 2 for a, b in zip(first, second)) ** 0.5 / 441.6729559300637


def _rgb_to_hls(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    red, green, blue = (channel / 255.0 for channel in rgb)
    return colorsys.rgb_to_hls(red, green, blue)


def _hue_distance(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    first_hue = _rgb_to_hls(first)[0]
    second_hue = _rgb_to_hls(second)[0]
    distance = abs(first_hue - second_hue)
    return min(distance, 1.0 - distance) * 2.0


def _color_saturation(rgb: tuple[int, int, int]) -> float:
    return _rgb_to_hls(rgb)[2]


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    values = []
    for channel in rgb:
        value = channel / 255.0
        values.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]


def _contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    light = max(_relative_luminance(first), _relative_luminance(second))
    dark = min(_relative_luminance(first), _relative_luminance(second))
    return (light + 0.05) / (dark + 0.05)


def _apply_contextual_theme_color_defaults(colors: dict[str, str], explicit_tokens: set[str]) -> None:
    """让新增页面 token 跟随当前主题，而不是继承默认深色的局部配色。"""
    derived_tokens = {
        "checkin_status_bg": "queue_badge_bg",
        "checkin_status_text": "queue_badge_text",
        "checkin_status_border": "queue_badge_border",
        "checkin_status_running_border": "accent_alt",
        "checkin_status_success_text": "success_text",
        "checkin_status_success_border": "success",
        "checkin_status_error_text": "danger",
        "checkin_status_error_border": "danger",
        "checkin_cookie_bg": "field_bg_alt",
        "checkin_cookie_text": "danger",
        "checkin_cookie_border": "danger",
        "checkin_cookie_saved_text": "success_text",
        "checkin_cookie_saved_border": "success",
        "checkin_feature_bg": "field_bg_alt",
        "checkin_feature_text": "text",
        "checkin_feature_border": "field_border",
        "checkin_feature_enabled_text": "success_text",
        "checkin_feature_enabled_border": "success",
        "checkin_ready_text": "danger",
        "checkin_ready_ok_text": "success_text",
        "resource_browser_thumb_border": "panel_border",
        "resource_browser_thumb_hover_border": "panel_border_hover",
        "resource_browser_thumb_selected_border": "panel_border_hover",
        "slider_track": "panel_border",
        "slider_fill": "accent",
        "slider_handle": "text_strong",
        "slider_handle_hover": "accent_hover",
        "slider_handle_border": "panel_bg",
    }
    for token, source in derived_tokens.items():
        if token in explicit_tokens:
            continue
        colors[token] = colors.get(source, DEFAULT_THEME_COLORS.get(source, DEFAULT_THEME_COLORS[token]))
    _derive_update_alert_colors(colors, explicit_tokens)


def _normalize_schema2_components(value: Any, errors: list[str]) -> Any:
    if not value or not isinstance(value, dict):
        return value
    components: dict[str, dict[str, Any]] = {}
    allowed = set(COMPONENT_COLOR_TOKENS) | set(COMPONENT_SHAPE_TOKENS)
    for name, raw_config in value.items():
        component = str(name or "").strip()
        if component not in allowed or not isinstance(raw_config, dict):
            components[component] = raw_config
            continue
        flat: dict[str, Any] = {}
        for key, raw in raw_config.items():
            field = str(key or "").strip()
            if field in COMPONENT_NESTED_GROUPS and isinstance(raw, dict):
                _flatten_schema2_component_group(component, field, raw, flat, errors)
                continue
            flat[field] = raw
        components[component] = flat
    return components


def _flatten_schema2_component_group(
    component: str,
    group: str,
    raw_group: dict,
    target: dict[str, Any],
    errors: list[str],
) -> None:
    if group == "shape":
        for key, raw in raw_group.items():
            target[str(key or "").strip()] = raw
        return
    aliases = COMPONENT_STATE_FIELD_ALIASES.get(component, {}).get(group, {})
    for key, raw in raw_group.items():
        field = str(key or "").strip()
        mapped = aliases.get(field)
        if mapped is None:
            errors.append(tr("theme.flatten_schema2_component_group.text_1bccd30223", value1=component, value2=group, value3=field))
            continue
        target[mapped] = raw


def _clean_theme_components(value: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    if not value:
        return {}
    if not isinstance(value, dict):
        errors.append(tr("theme.clean_theme_components.text_1dba00cace"))
        return {}
    components: dict[str, dict[str, Any]] = {}
    allowed = set(COMPONENT_COLOR_TOKENS) | set(COMPONENT_SHAPE_TOKENS)
    for name, raw_config in value.items():
        component = str(name or "").strip()
        if component not in allowed:
            errors.append(tr("theme.clean_theme_components.text_04d8ecd7ac", value1=component))
            continue
        if not isinstance(raw_config, dict):
            errors.append(tr("theme.clean_theme_components.text_41a7957b33", value1=component))
            continue
        components[component] = dict(raw_config)
    return components


def _apply_theme_components(
    colors: dict[str, str],
    shape: dict[str, int],
    components: dict[str, dict[str, Any]],
    errors: list[str],
    color_refs: dict[str, dict[str, str]] | None = None,
) -> None:
    for component, config in components.items():
        color_tokens = COMPONENT_COLOR_TOKENS.get(component, {})
        shape_tokens = COMPONENT_SHAPE_TOKENS.get(component, {})
        extra_fields = COMPONENT_EXTRA_FIELDS.get(component, set())
        extra_color_fields = COMPONENT_EXTRA_COLOR_FIELDS.get(component, set())
        known_keys = set(color_tokens) | set(shape_tokens) | extra_fields | {"style"} | COMPONENT_PASSTHROUGH_GROUPS.get(component, set())
        for key, value in config.items():
            field = str(key or "").strip()
            if field not in known_keys:
                errors.append(tr("theme.apply_theme_components.text_15f0c059fe", value1=component, value2=field))
                continue
            if field == "style":
                continue
            if field == "glass":
                normalized = _normalize_component_glass(value, colors, errors, color_refs)
                if normalized is None:
                    config.pop(field, None)
                else:
                    config[field] = normalized
                continue
            if field in extra_fields:
                if field in extra_color_fields:
                    color = _resolve_theme_color(value, colors, color_refs)
                    if color is None:
                        errors.append(tr("theme.apply_theme_components.text_699a76e612", value1=component, value2=field, value3=value))
                        continue
                    config[field] = color
                continue
            if field in color_tokens:
                color = _resolve_theme_color(value, colors, color_refs)
                if color is None:
                    errors.append(tr("theme.apply_theme_components.text_699a76e612", value1=component, value2=field, value3=value))
                    continue
                colors[color_tokens[field]] = color
                continue
            if field in shape_tokens:
                parsed = _parse_int(value)
                token = shape_tokens[field]
                if parsed is None:
                    errors.append(tr("theme.apply_theme_components.text_093fe21de2", value1=component, value2=field, value3=value))
                    continue
                if token.endswith("_cut_corner_size"):
                    if not 0 <= parsed <= 48:
                        errors.append(tr("theme.apply_theme_components.text_9724706c8b", value1=component, value2=field, value3=parsed))
                        continue
                elif token.startswith("radius_") or token == "window_radius":
                    if not 0 <= parsed <= 36:
                        errors.append(tr("theme.apply_theme_components.text_44e440325f", value1=component, value2=field, value3=parsed))
                        continue
                elif token.startswith("border_width"):
                    if not 0 <= parsed <= 6:
                        errors.append(tr("theme.apply_theme_components.text_ab14c118d8", value1=component, value2=field, value3=parsed))
                        continue
                shape[token] = parsed


def _normalize_component_glass(
    value: Any,
    colors: dict[str, str],
    errors: list[str],
    color_refs: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        errors.append(tr("theme.normalize_component_glass.text_fb0230908a"))
        return None
    result: dict[str, Any] = {}
    color_fields = {
        "tint_color",
        "highlight_color",
        "shadow_color",
        "rim_color",
        "hover_tint_color",
    }
    float_fields = {
        "alpha",
        "highlight_alpha",
        "shadow_alpha",
        "rim_alpha",
        "hover_boost",
    }
    bool_fields = {"enabled"}
    allowed = color_fields | float_fields | bool_fields
    for key, raw in value.items():
        field = str(key or "").strip()
        if field not in allowed:
            errors.append(tr("theme.normalize_component_glass.text_29edd3ab46", value1=field))
            continue
        if field in color_fields:
            color = _resolve_theme_color(raw, colors, color_refs)
            if color is None:
                errors.append(tr("theme.normalize_component_glass.text_307c2b685c", value1=field, value2=raw))
                continue
            result[field] = color
            continue
        if field in bool_fields:
            result[field] = bool(raw)
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            errors.append(tr("theme.normalize_component_glass.text_b6467ca87e", value1=field, value2=raw))
            continue
        result[field] = max(0.0, min(1.0, number))
    return result


def _default_effects_for_colors(colors: dict[str, str]) -> dict[str, dict[str, str | int | bool]]:
    effects = {name: dict(config) for name, config in DEFAULT_THEME_EFFECTS.items()}
    legacy_map = {
        "card_title_glow": "card_title_glow",
        "card_body_glow": "card_body_glow",
        "page_title_glow": "page_title_glow",
        "nav_hover_glow": "nav_glow_hover",
        "nav_checked_glow": "nav_glow_checked",
    }
    for effect, color_token in legacy_map.items():
        color = colors.get(color_token, "#000000")
        if _is_enabled_color(color):
            effects[effect]["enabled"] = True
            effects[effect]["color"] = color
        else:
            effects[effect]["enabled"] = False
            effects[effect]["color"] = "#000000"
    return effects


def _merge_theme_effects(
    target: dict[str, dict[str, str | int | bool]],
    raw_effects: dict,
    colors: dict[str, str],
    errors: list[str],
    color_refs: dict[str, dict[str, str]] | None = None,
) -> None:
    for key, value in raw_effects.items():
        effect = str(key or "").strip()
        if effect not in DEFAULT_THEME_EFFECTS:
            errors.append(tr("theme.merge_theme_effects.text_6e40e1648b", value1=effect))
            continue
        if not isinstance(value, dict):
            errors.append(tr("theme.merge_theme_effects.text_6248b38a54", value1=effect))
            continue
        config = dict(target.get(effect, DEFAULT_THEME_EFFECTS[effect]))
        for field, raw in value.items():
            token = str(field or "").strip()
            if token == "enabled":
                if not isinstance(raw, bool):
                    errors.append(tr("theme.merge_theme_effects.text_0d5a930f85", value1=effect))
                    continue
                config["enabled"] = raw
            elif token == "color":
                color = _resolve_theme_color(raw, colors, color_refs)
                if color is None:
                    errors.append(tr("theme.merge_theme_effects.text_ef2953532b", value1=effect, value2=raw))
                    continue
                config["color"] = color
            elif token == "radius":
                parsed = _parse_int(raw)
                if parsed is None or not 0 <= parsed <= 64:
                    errors.append(tr("theme.merge_theme_effects.text_d9136ada8f", value1=effect, value2=raw))
                    continue
                config["radius"] = parsed
            else:
                errors.append(tr("theme.merge_theme_effects.text_31fbc2682b", value1=effect, value2=token))
        if not bool(config.get("enabled")):
            config["color"] = "#000000"
        elif not _is_enabled_color(str(config.get("color") or "")):
            config["enabled"] = False
            config["color"] = "#000000"
        target[effect] = config


def _resolve_theme_color(value: Any, colors: dict[str, str], refs: dict[str, dict[str, str]] | None = None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.startswith("{") and raw.endswith("}"):
        raw = raw[1:-1].strip()
    if raw.startswith("$"):
        raw = raw[1:].strip()
    if _is_hex_color(raw):
        return _normalize_hex(raw)
    token = COLOR_REFERENCES.get(raw) or raw
    if "." in token:
        namespace, name = token.split(".", 1)
        namespace = namespace.strip()
        name = name.strip()
        if namespace in {"color", "colors"}:
            token = name
        elif refs and namespace in refs:
            value = refs[namespace].get(name)
            if isinstance(value, str) and value:
                return value
            return None
    if token in colors:
        return colors[token]
    if refs:
        for namespace in ("semantic", "palette"):
            scoped = refs.get(namespace)
            if isinstance(scoped, dict):
                value = scoped.get(token)
                if isinstance(value, str) and value:
                    return value
    return None


def _is_enabled_color(value: str) -> bool:
    color = str(value or "").strip()
    return _is_hex_color(color) and _normalize_hex(color).lower() != "#000000"


def _merge_theme_fonts(target: dict[str, str | int], raw_fonts: dict, errors: list[str]) -> None:
    for key, value in raw_fonts.items():
        token = str(key or "").strip()
        if token not in DEFAULT_THEME_FONTS:
            errors.append(tr("theme.merge_theme_fonts.text_46ed7686d1", value1=token))
            continue
        if token in {"family", "mono_family"}:
            text = str(value or "").strip()
            if not text:
                errors.append(tr("theme.merge_theme_fonts.text_032a1c113e", value1=token))
                continue
            target[token] = text
            continue
        parsed = _parse_int(value)
        if parsed is None:
            errors.append(tr("theme.merge_theme_fonts.text_30af6b99e9", value1=token, value2=value))
            continue
        if token.startswith("size_"):
            if not 7 <= parsed <= 32:
                errors.append(tr("theme.merge_theme_fonts.text_e441e2e551", value1=token, value2=parsed))
                continue
        elif token.startswith("weight_"):
            if not 100 <= parsed <= 1000:
                errors.append(tr("theme.merge_theme_fonts.text_9a19b6bf9b", value1=token, value2=parsed))
                continue
        target[token] = parsed


def _merge_theme_shape(target: dict[str, int], raw_shape: dict, errors: list[str]) -> None:
    for key, value in raw_shape.items():
        token = str(key or "").strip()
        if token not in DEFAULT_THEME_SHAPE:
            errors.append(tr("theme.merge_theme_shape.text_2eab42fa8e", value1=token))
            continue
        parsed = _parse_int(value)
        if parsed is None:
            errors.append(tr("theme.merge_theme_fonts.text_30af6b99e9", value1=token, value2=value))
            continue
        if token.endswith("_cut_corner_size"):
            if not 0 <= parsed <= 48:
                errors.append(tr("theme.merge_theme_shape.text_677b7eced4", value1=token, value2=parsed))
                continue
        elif token.startswith("radius_") or token == "window_radius":
            if not 0 <= parsed <= 36:
                errors.append(tr("theme.merge_theme_shape.text_208bc6695d", value1=token, value2=parsed))
                continue
        elif token.startswith("border_width"):
            if not 0 <= parsed <= 6:
                errors.append(tr("theme.merge_theme_shape.text_f2b4c9a710", value1=token, value2=parsed))
                continue
        target[token] = parsed


def _parse_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return int(round(float(value)))
    except Exception:
        return None


def _normalize_theme_ref(value: Any) -> str:
    if isinstance(value, dict):
        raw = str(value.get("path") or value.get("ref") or value.get("id") or DEFAULT_THEME_ID).strip()
    else:
        raw = str(value or DEFAULT_THEME_ID).strip()
    if not raw:
        return DEFAULT_THEME_ID
    if raw == LEGACY_DEFAULT_THEME_ID:
        return SOLID_DARK_PURPLE_THEME_ID
    try:
        path = Path(raw)
        name = path.name
        if name == "mahiro_rust_pastel.json":
            return DEFAULT_THEME_ID
        if name == "default_dark.json":
            return SOLID_DARK_PURPLE_THEME_ID
    except Exception:
        pass
    return raw


def _is_hex_color(value: str) -> bool:
    return bool(_HEX_COLOR_RE.match(value or ""))


def _normalize_hex(value: str) -> str:
    value = value.strip()
    if len(value) == 4:
        return "#" + "".join(ch * 2 for ch in value[1:])
    return value


def _same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except Exception:
        return str(first).lower() == str(second).lower()
