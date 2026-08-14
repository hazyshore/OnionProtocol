import json
import tempfile
import unittest
from pathlib import Path

from ui.resource_browser_v2.browser.style import ResourceBrowserStyleMixin
from ui.styles import get_stylesheet
from ui.themes import (
    DEFAULT_THEME_COLORS,
    DEFAULT_THEME_FONTS,
    DEFAULT_THEME_ID,
    SOLID_DARK_PURPLE_THEME_ID,
    list_theme_options,
    load_theme,
    resolve_theme_background,
    theme_effect_color,
    theme_effect_radius,
)


class _ResourceBrowserStyleProbe(ResourceBrowserStyleMixin):
    _embedded = False


class ThemeLoaderTests(unittest.TestCase):
    def test_missing_theme_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme = load_theme(str(Path(tmp) / "missing.json"), tmp)
        self.assertEqual(theme.ref, DEFAULT_THEME_ID)
        self.assertTrue(theme.errors)
        self.assertEqual(theme.theme_id, "mahiro_rust_pastel")
        self.assertEqual(theme.colors["panel_bg"], "#ffffff")

    def test_default_builtin_theme_is_mahiro(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(DEFAULT_THEME_ID, root)
        self.assertEqual(theme.ref, DEFAULT_THEME_ID)
        self.assertEqual(theme.theme_id, "mahiro_rust_pastel")
        self.assertEqual(theme.name, "默认主题")
        self.assertEqual(theme.description, "")
        self.assertFalse(theme.errors)
        self.assertEqual(theme.colors["app_bg"], "#fffafd")
        self.assertEqual(theme.colors["titlebar_logo_border"], "#f48cac")
        self.assertEqual(theme.colors["resource_browser_thumb_border"], "#5796df")
        self.assertEqual(theme.colors["resource_browser_thumb_hover_border"], "#78b4f0")
        self.assertEqual(theme.colors["resource_browser_thumb_selected_border"], "#f48cac")

        resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, theme.colors["app_bg"])
        thumb_index = resource_browser_stylesheet.rfind("QLabel#ResourceBrowserThumb {")
        self.assertNotEqual(thumb_index, -1)
        thumb_rule = resource_browser_stylesheet[thumb_index:resource_browser_stylesheet.find("}", thumb_index)]
        self.assertIn("border: 2px solid #5796df;", thumb_rule)
        thumb_hover_index = resource_browser_stylesheet.rfind("QFrame#ResourceBrowserCard:hover QLabel#ResourceBrowserThumb")
        self.assertNotEqual(thumb_hover_index, -1)
        thumb_hover_rule = resource_browser_stylesheet[
            thumb_hover_index:resource_browser_stylesheet.find("}", thumb_hover_index)
        ]
        self.assertIn("border: 2px solid #78b4f0;", thumb_hover_rule)
        thumb_selected_index = resource_browser_stylesheet.rfind('QLabel#ResourceBrowserThumb[selected="true"]')
        self.assertNotEqual(thumb_selected_index, -1)
        thumb_selected_rule = resource_browser_stylesheet[
            thumb_selected_index:resource_browser_stylesheet.find("}", thumb_selected_index)
        ]
        self.assertIn("border: 2px solid #f48cac;", thumb_selected_rule)

        options = list_theme_options(root)
        default_option = next(option for option in options if option.ref == DEFAULT_THEME_ID)
        self.assertEqual(default_option.description, "")

    def test_solid_dark_purple_builtin_keeps_legacy_default_palette(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(SOLID_DARK_PURPLE_THEME_ID, root)
        self.assertEqual(theme.ref, SOLID_DARK_PURPLE_THEME_ID)
        self.assertEqual(theme.theme_id, "solid_dark_purple")
        self.assertEqual(theme.name, "暗蓝灰")
        self.assertEqual(theme.description, "原默认深色主题")
        self.assertEqual(theme.colors["panel_bg"], DEFAULT_THEME_COLORS["panel_bg"])

    def test_titlebar_background_is_owned_by_topbar(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "re_zero_isekai", root)
        stylesheet = get_stylesheet(theme, 1.0)

        topbar_index = stylesheet.rfind("QFrame#TopBar {")
        self.assertNotEqual(topbar_index, -1)
        topbar_rule = stylesheet[topbar_index:stylesheet.find("}", topbar_index)]
        self.assertIn("background-color: rgba(10, 6, 16, 0.420);", topbar_rule)
        self.assertIn("border-top-right-radius: 16px;", topbar_rule)

        brand_index = stylesheet.rfind("QFrame#TitleBrandBox,")
        self.assertNotEqual(brand_index, -1)
        title_region_rule = stylesheet[brand_index:stylesheet.find("}", brand_index)]
        self.assertIn("QFrame#TitleMainArea", title_region_rule)
        self.assertIn("background-color: transparent;", title_region_rule)
        self.assertNotIn("background-color: rgba(10, 6, 16, 0.420);", title_region_rule)

    def test_custom_theme_overrides_known_color_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme_dir = Path(tmp) / "themes"
            theme_dir.mkdir()
            path = theme_dir / "custom.json"
            path.write_text(
                json.dumps({
                    "name": "Custom",
                    "description": "A compact custom theme.",
                    "colors": {
                        "panel_bg": "#123456",
                        "accent": "#abcdef",
                        "resource_browser_thumb_border": "#010203",
                        "resource_browser_thumb_hover_border": "#112233",
                        "resource_browser_thumb_selected_border": "#445566",
                    },
                    "fonts": {
                        "family": "Arial",
                        "size_title": 17,
                        "weight_title": 850,
                    },
                    "shape": {
                        "radius_md": 10,
                        "window_radius": 4,
                        "border_width": 2,
                    },
                    "effects": {
                        "card_title_glow": {
                            "enabled": True,
                            "color": "#445566",
                            "radius": 11,
                        },
                    },
                    "components": {
                        "card": {
                            "background": "#654321",
                            "cut_corner_size": 18,
                        },
                        "button": {
                            "background": "#102030",
                            "text": "#ddeeff",
                        },
                        "primary_button": {
                            "background": "#0055ff",
                            "text": "#ffffff",
                        },
                        "window_controls": {
                            "hover_text": "#112233",
                            "close_hover_background": "#aa0000",
                        },
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            options = list_theme_options(tmp)
            custom_option = next(option for option in options if option.ref == str(path.resolve()))
        self.assertEqual(theme.name, "Custom")
        self.assertEqual(theme.description, "A compact custom theme.")
        self.assertEqual(theme.colors["panel_bg"], "#654321")
        self.assertEqual(theme.colors["accent"], "#abcdef")
        self.assertEqual(theme.colors["resource_browser_thumb_border"], "#010203")
        self.assertEqual(theme.colors["resource_browser_thumb_hover_border"], "#112233")
        self.assertEqual(theme.colors["resource_browser_thumb_selected_border"], "#445566")
        self.assertEqual(theme.colors["button_bg"], "#102030")
        self.assertEqual(theme.colors["button_text"], "#ddeeff")
        self.assertEqual(theme.colors["primary_button_bg_start"], "#0055ff")
        self.assertEqual(theme.colors["primary_button_text"], "#ffffff")
        self.assertEqual(theme.colors["card_title_glow"], "#445566")
        self.assertEqual(theme.colors["titlebar_button_hover_text"], "#112233")
        self.assertEqual(theme.colors["titlebar_close_hover_bg"], "#aa0000")
        self.assertEqual(theme.colors["text"], DEFAULT_THEME_COLORS["text"])
        self.assertEqual(theme.fonts["family"], "Arial")
        self.assertEqual(theme.fonts["size_title"], 17)
        self.assertEqual(theme.fonts["weight_title"], 850)
        self.assertEqual(theme.shape["radius_md"], 10)
        self.assertEqual(theme.shape["window_radius"], 4)
        self.assertEqual(theme.shape["border_width"], 2)
        self.assertEqual(theme.shape["panel_cut_corner_size"], 18)
        self.assertEqual(theme_effect_color(theme, "card_title_glow"), "#445566")
        self.assertEqual(theme_effect_radius(theme, "card_title_glow"), 11)
        self.assertEqual(custom_option.description, "A compact custom theme.")

    def test_schema2_palette_semantic_and_component_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme_dir = Path(tmp) / "themes"
            theme_dir.mkdir()
            path = theme_dir / "schema2.json"
            path.write_text(
                json.dumps({
                    "schema_version": 2,
                    "id": "schema2_theme",
                    "meta": {
                        "name": "Schema Two",
                        "description": "Uses palette, semantic colors, and component states.",
                    },
                    "palette": {
                        "surface": "#101820",
                        "hover": "#203040",
                        "pressed": "#304050",
                        "text": "#ddeeff",
                        "accent": "#44aaff",
                        "border": "#556677",
                    },
                    "semantic": {
                        "panel_bg": "{palette.surface}",
                        "text": "{palette.text}",
                        "accent": "{palette.accent}",
                    },
                    "colors": {
                        "button_border": "{palette.border}",
                    },
                    "effects": {
                        "page_title_glow": {
                            "enabled": True,
                            "color": "{semantic.accent}",
                            "radius": 10,
                        },
                    },
                    "components": {
                        "card": {
                            "style": "liquid_glass",
                            "normal": {
                                "bg": "{semantic.panel_bg}",
                                "border": "{palette.border}",
                            },
                            "glass": {
                                "enabled": True,
                                "tint_color": "{semantic.panel_bg}",
                                "highlight_color": "#ffffff",
                                "shadow_color": "{palette.accent}",
                                "rim_color": "{palette.border}",
                                "alpha": 0.4,
                                "highlight_alpha": 2,
                                "shadow_alpha": -1,
                                "rim_alpha": 0.55,
                                "hover_boost": 0.08,
                            },
                        },
                        "button": {
                            "style": "cyberpunk_hard_edge",
                            "normal": {
                                "bg": "{semantic.panel_bg}",
                                "text": "{semantic.text}",
                                "border": "{colors.button_border}",
                            },
                            "hover": {
                                "bg": "{palette.hover}",
                                "text": "{semantic.accent}",
                                "border": "{semantic.accent}",
                            },
                            "pressed": {
                                "bg": "{palette.pressed}",
                                "text": "#ffffff",
                            },
                            "shape": {
                                "radius": 0,
                                "border_width": 2,
                            },
                        },
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            options = list_theme_options(tmp)
            option = next(option for option in options if option.ref == str(path.resolve()))
        self.assertFalse(theme.errors)
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "Schema Two")
        self.assertEqual(theme.description, "Uses palette, semantic colors, and component states.")
        self.assertEqual(option.description, "Uses palette, semantic colors, and component states.")
        self.assertEqual(theme.colors["panel_bg"], "#101820")
        self.assertEqual(theme.colors["text"], "#ddeeff")
        self.assertEqual(theme.colors["accent"], "#44aaff")
        self.assertEqual(theme.colors["button_bg"], "#101820")
        self.assertEqual(theme.colors["button_text"], "#ddeeff")
        self.assertEqual(theme.colors["button_border"], "#556677")
        self.assertEqual(theme.colors["button_bg_hover"], "#203040")
        self.assertEqual(theme.colors["button_hover_text"], "#44aaff")
        self.assertEqual(theme.colors["button_border_hover"], "#44aaff")
        self.assertEqual(theme.colors["button_bg_pressed"], "#304050")
        self.assertEqual(theme.colors["button_pressed_text"], "#ffffff")
        self.assertEqual(theme.shape["radius_md"], 0)
        self.assertEqual(theme.shape["window_radius"], 16)
        self.assertEqual(theme.shape["border_width"], 2)
        self.assertEqual(theme.components["card"]["style"], "liquid_glass")
        self.assertEqual(theme.components["card"]["glass"]["tint_color"], "#101820")
        self.assertEqual(theme.components["card"]["glass"]["shadow_color"], "#44aaff")
        self.assertEqual(theme.components["card"]["glass"]["highlight_alpha"], 1.0)
        self.assertEqual(theme.components["card"]["glass"]["shadow_alpha"], 0.0)
        self.assertEqual(theme.components["button"]["background"], "{semantic.panel_bg}")
        self.assertEqual(theme.components["button"]["hover_text"], "{semantic.accent}")
        self.assertEqual(theme_effect_color(theme, "page_title_glow"), "#44aaff")
        self.assertEqual(theme_effect_radius(theme, "page_title_glow"), 10)

    def test_resource_browser_thumb_tokens_derive_from_theme_borders(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme_dir = Path(tmp) / "themes"
            theme_dir.mkdir()
            path = theme_dir / "legacy-thumb.json"
            path.write_text(
                json.dumps({
                    "name": "Legacy Thumb",
                    "colors": {
                        "panel_border": "#111111",
                        "panel_border_hover": "#222222",
                        "resource_browser_selected_outline": "#333333",
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, "#000000")
        self.assertEqual(theme.colors["resource_browser_thumb_border"], "#111111")
        self.assertEqual(theme.colors["resource_browser_thumb_hover_border"], "#222222")
        self.assertEqual(theme.colors["resource_browser_thumb_selected_border"], "#222222")
        self.assertIn("border: 1px solid #111111;", resource_browser_stylesheet)
        self.assertIn("border: 2px solid #222222;", resource_browser_stylesheet)
        self.assertIn("border: 2px solid #222222;", resource_browser_stylesheet)

    def test_update_alert_color_picks_distant_non_background_theme_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "update-alert.json"
            path.write_text(
                json.dumps({
                    "name": "Update Alert",
                    "colors": {
                        "app_bg": "#101010",
                        "body_bg": "#101010",
                        "page_bg": "#101010",
                        "panel_bg": "#101010",
                        "titlebar_bg": "#101010",
                        "titlebar_subtitle": "#ff6688",
                        "accent": "#ff6688",
                        "accent_alt_2": "#101010",
                        "accent_alt": "#101010",
                        "accent_soft": "#ff6688",
                        "warning": "#ff77aa",
                        "success": "#20c06b",
                        "danger": "#ff6688",
                        "text_value": "#101010",
                        "path_text": "#101010",
                        "primary_button_border_hover": "#101010",
                        "field_border_focus": "#ff6688",
                        "nav_text_hover": "#ff6688",
                        "panel_border_hover": "#101010",
                        "titlebar_button": "#ff6688",
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
        self.assertEqual(theme.colors["update_alert_off"], "#ff6688")
        self.assertEqual(theme.colors["update_alert_on"], "#20c06b")

    def test_update_alert_explicit_theme_tokens_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "update-alert-explicit.json"
            path.write_text(
                json.dumps({
                    "name": "Update Alert Explicit",
                    "colors": {
                        "titlebar_subtitle": "#ff6688",
                        "warning": "#20c06b",
                        "update_alert_on": "#123456",
                        "update_alert_off": "#654321",
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
        self.assertEqual(theme.colors["update_alert_on"], "#123456")
        self.assertEqual(theme.colors["update_alert_off"], "#654321")

    def test_stylesheet_uses_theme_colors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.json"
            path.write_text(
                json.dumps({
                    "name": "Custom",
                    "colors": {
                        "panel_bg": "#123456",
                        "panel_border": "#654987",
                        "field_hover_bg": "#ddeeff",
                        "checkbox_checked_bg": "#2244ff",
                        "primary_button_bg_start": "#0055ff",
                        "table_header_bg": "#ccddee",
                        "combo_open_bg": "#eef6ff",
                        "combo_arrow_open_bg": "#dbeafe",
                        "text_value": "#abcdef",
                        "queue_bg": "#334455",
                        "checkin_status_bg": "#112244",
                        "checkin_cookie_saved_border": "#22dd88",
                        "checkin_feature_enabled_text": "#33ee99",
                        "checkin_ready_ok_text": "#44ffaa",
                    },
                    "fonts": {
                        "family": "Arial",
                        "size_title": 17,
                        "weight_title": 850,
                    },
                    "shape": {
                        "radius_md": 10,
                        "border_width": 2,
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            stylesheet = get_stylesheet(theme)
        self.assertIn("#123456", stylesheet)
        self.assertIn("#ddeeff", stylesheet)
        self.assertIn("#2244ff", stylesheet)
        self.assertIn("#0055ff", stylesheet)
        self.assertIn("#ccddee", stylesheet)
        self.assertIn("#eef6ff", stylesheet)
        self.assertIn("#dbeafe", stylesheet)
        self.assertIn("#abcdef", stylesheet)
        self.assertIn("#334455", stylesheet)
        self.assertIn("#112244", stylesheet)
        self.assertIn("#22dd88", stylesheet)
        self.assertIn("#33ee99", stylesheet)
        self.assertIn("#44ffaa", stylesheet)
        self.assertIn("font-family: 'Arial'", stylesheet)
        self.assertIn("font-size: 14px", stylesheet)
        self.assertIn("font-weight: 850", stylesheet)
        self.assertIn("border-radius: 10px", stylesheet)
        separator_index = stylesheet.rfind("QFrame#UnpackPackSeparator")
        self.assertNotEqual(separator_index, -1)
        separator_rule = stylesheet[separator_index:stylesheet.find("}", separator_index)]
        self.assertIn("background-color: #654987;", separator_rule)

    def test_themed_dialog_titlebar_uses_shared_title_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.json"
            path.write_text(
                json.dumps({
                    "name": "Custom",
                    "colors": {
                        "dialog_bg": "#111827",
                        "dialog_border": "#334155",
                        "dialog_text": "#f8fafc",
                        "titlebar_bg": "#223344",
                        "titlebar_border": "#445566",
                        "titlebar_text": "#ddeeff",
                    },
                    "shape": {
                        "radius_md": 10,
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            stylesheet = get_stylesheet(theme)
        self.assertIn("QFrame#ThemedDialogShell", stylesheet)
        self.assertIn("background-color: #111827;", stylesheet)
        themed_dialog_index = stylesheet.rfind('QDialog[themedDialog="true"]')
        self.assertNotEqual(themed_dialog_index, -1)
        themed_dialog_rule = stylesheet[themed_dialog_index:stylesheet.find("}", themed_dialog_index)]
        self.assertIn("background-color: transparent;", themed_dialog_rule)
        self.assertIn("border: none;", themed_dialog_rule)
        shell_index = stylesheet.rfind("QFrame#ThemedDialogShell")
        self.assertNotEqual(shell_index, -1)
        shell_rule = stylesheet[shell_index:stylesheet.find("}", shell_index)]
        self.assertIn("border-radius: 10px;", shell_rule)
        titlebar_index = stylesheet.rfind("QFrame#ThemedDialogTitleBar")
        self.assertNotEqual(titlebar_index, -1)
        titlebar_rule = stylesheet[titlebar_index:stylesheet.find("}", titlebar_index)]
        self.assertIn("background-color: #223344;", titlebar_rule)
        self.assertIn("border-bottom: 1px solid #445566;", titlebar_rule)
        self.assertIn("border-top-left-radius: 10px;", titlebar_rule)
        self.assertIn("border-top-right-radius: 10px;", titlebar_rule)
        content_index = stylesheet.rfind("QFrame#ThemedDialogContent")
        self.assertNotEqual(content_index, -1)
        content_rule = stylesheet[content_index:stylesheet.find("}", content_index)]
        self.assertIn("border-bottom-left-radius: 10px;", content_rule)
        self.assertIn("border-bottom-right-radius: 10px;", content_rule)
        title_index = stylesheet.rfind("QLabel#ThemedDialogTitleLabel")
        self.assertNotEqual(title_index, -1)
        title_rule = stylesheet[title_index:stylesheet.find("}", title_index)]
        self.assertIn("color: #ddeeff;", title_rule)

    def test_non_card_browser_sliders_use_theme_tokens_with_fixed_fade(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "slider_theme.json"
            path.write_text(
                json.dumps({
                    "name": "Slider Theme",
                    "colors": {
                        "slider_track": "#102030",
                        "slider_fill": "#405060",
                        "slider_handle": "#708090",
                        "slider_handle_hover": "#a0b0c0",
                        "slider_handle_border": "#d0e0f0",
                    },
                    "shape": {
                        "radius_slider_track": 2,
                        "radius_slider_handle": 5,
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            stylesheet = get_stylesheet(theme)
            resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, "#000000")

        self.assertEqual(theme.colors["slider_track"], "#102030")
        self.assertEqual(theme.colors["slider_fill"], "#405060")
        self.assertEqual(theme.colors["slider_handle"], "#708090")
        self.assertEqual(theme.shape["radius_slider_track"], 2)
        self.assertEqual(theme.shape["radius_slider_handle"], 5)
        self.assertIn("QSlider#KoiEditorRoundedSlider::groove:horizontal", stylesheet)
        self.assertIn("background: rgba(16, 32, 48, 0.165);", stylesheet)
        self.assertIn("background: rgba(64, 80, 96, 0.420);", stylesheet)
        self.assertIn("background: rgba(112, 128, 144, 0.824);", stylesheet)
        self.assertIn("background: rgba(160, 176, 192, 0.920);", stylesheet)
        self.assertIn("border: 1px solid rgba(208, 224, 240, 0.780);", stylesheet)
        self.assertIn("QSlider#ResourceBrowserThumbSlider::groove:horizontal", resource_browser_stylesheet)
        self.assertIn("background: rgba(16, 32, 48, 0.165);", resource_browser_stylesheet)
        self.assertIn("background: rgba(64, 80, 96, 0.420);", resource_browser_stylesheet)
        self.assertIn("background: rgba(112, 128, 144, 0.824);", resource_browser_stylesheet)
        self.assertIn("background: rgba(160, 176, 192, 0.920);", resource_browser_stylesheet)
        self.assertIn("border: 1px solid rgba(208, 224, 240, 0.780);", resource_browser_stylesheet)
        card_slider_index = stylesheet.rfind("QSlider#CardBrowserTitleThumbSlider::groove:horizontal")
        self.assertNotEqual(card_slider_index, -1)
        card_slider_rule = stylesheet[card_slider_index:stylesheet.find("}", card_slider_index)]
        self.assertIn("rgba(71, 85, 105, 42)", card_slider_rule)
        self.assertNotIn("rgba(16, 32, 48, 0.165)", card_slider_rule)

    def test_slider_tokens_derive_from_theme_context_when_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old_theme.json"
            path.write_text(
                json.dumps({
                    "name": "Old Theme",
                    "colors": {
                        "panel_border": "#112233",
                        "accent": "#445566",
                        "text_strong": "#778899",
                        "accent_hover": "#aabbcc",
                        "panel_bg": "#ddeeff",
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)

        self.assertEqual(theme.colors["slider_track"], "#112233")
        self.assertEqual(theme.colors["slider_fill"], "#445566")
        self.assertEqual(theme.colors["slider_handle"], "#778899")
        self.assertEqual(theme.colors["slider_handle_hover"], "#aabbcc")
        self.assertEqual(theme.colors["slider_handle_border"], "#ddeeff")

    def test_invalid_font_and_shape_values_report_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text(
                json.dumps({
                    "name": "Broken",
                    "fonts": {
                        "size_title": 99,
                        "weight_title": "heavy",
                    },
                    "shape": {
                        "radius_md": -1,
                        "border_width": 99,
                        "panel_cut_corner_size": -4,
                    },
                    "effects": {
                        "card_title_glow": {
                            "enabled": "yes",
                            "color": "not-a-color",
                            "radius": 99,
                        },
                    },
                    "components": {
                        "card": {
                            "background": "missing.token",
                            "cut_corner_size": 99,
                        },
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
        self.assertTrue(theme.errors)
        self.assertEqual(theme.fonts["size_title"], 15)
        self.assertEqual(theme.fonts["weight_title"], 900)
        self.assertEqual(theme.shape["radius_md"], 8)
        self.assertEqual(theme.shape["border_width"], 1)
        self.assertEqual(theme.shape["panel_cut_corner_size"], 0)
        self.assertEqual(theme_effect_color(theme, "card_title_glow"), "#000000")

    def test_bundled_cyberpunk_theme_loads_without_font_overrides(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "cyberpunk_2077.json", root)
        self.assertEqual(theme.theme_id, "cyberpunk_2077")
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "CyberPunk 2077")
        self.assertEqual(theme.description, "夜之城没有活着的传奇")
        self.assertIn("cut-corner", theme.meta["tags"])
        self.assertFalse(theme.errors)
        self.assertEqual(theme.colors["accent"], "#fcee0a")
        self.assertEqual(theme.colors["accent_alt"], "#00f0ff")
        self.assertEqual(theme.colors["app_bg"], "#05070d")
        self.assertEqual(theme.colors["body_bg"], "#04070d")
        self.assertEqual(theme.colors["panel_bg"], "#0d1320")
        self.assertEqual(theme.colors["queue_panel_bg"], "#060a12")
        self.assertEqual(theme.colors["queue_badge_bg"], "#171500")
        self.assertEqual(theme.colors["queue_badge_text"], "#fcee0a")
        self.assertEqual(theme.colors["queue_badge_border"], "#00f0ff")
        self.assertEqual(theme.colors["page_title_text"], "#ff5a4f")
        self.assertEqual(theme.colors["page_title_glow"], "#8c2020")
        self.assertEqual(theme.colors["card_title_text"], "#ff5a4f")
        self.assertEqual(theme.colors["card_body_text"], "#00f0ff")
        self.assertEqual(theme.colors["report_text"], "#00f0ff")
        self.assertEqual(theme.colors["card_title_glow"], "#8c2020")
        self.assertEqual(theme.colors["card_body_glow"], "#000000")
        self.assertEqual(theme.colors["form_label_text"], "#00f0ff")
        self.assertEqual(theme.colors["button_text"], "#00f0ff")
        self.assertEqual(theme.colors["primary_button_text"], "#05070d")
        self.assertEqual(theme.colors["checkbox_text"], "#00f0ff")
        self.assertEqual(theme.colors["checkbox_checked_bg"], "#00f0ff")
        self.assertEqual(theme.colors["checkbox_indicator_hover_border"], "#fcee0a")
        self.assertEqual(theme.colors["combo_selected_bg"], "#101827")
        self.assertEqual(theme.colors["combo_selected_text"], "#fcee0a")
        self.assertEqual(theme.colors["nav_text_hover"], "#00f0ff")
        self.assertEqual(theme.colors["nav_text_checked"], "#fcee0a")
        self.assertEqual(theme.colors["nav_icon_hover"], "#00f0ff")
        self.assertEqual(theme.colors["nav_icon_checked"], "#fcee0a")
        self.assertEqual(theme.colors["nav_glow_hover"], "#00f0ff")
        self.assertEqual(theme.colors["nav_glow_checked"], "#fcee0a")
        self.assertEqual(theme.fonts, DEFAULT_THEME_FONTS)
        self.assertEqual(theme.shape["window_radius"], 0)
        self.assertEqual(theme.shape["panel_cut_corner_size"], 22)
        self.assertEqual(theme.shape["button_cut_corner_size"], 0)
        self.assertEqual(theme.shape["field_cut_corner_size"], 0)
        self.assertEqual(theme.components["card"]["style"], "hard_edge")
        self.assertEqual(theme.components["card"]["cut_corner_size"], 22)
        self.assertEqual(theme.components["button"]["style"], "cyberpunk_hard_edge")
        self.assertEqual(theme.components["button"]["background"], "#101827")
        self.assertEqual(theme.components["button"]["left_border"], "#00f0ff")
        self.assertEqual(theme.components["button"]["cut_corner_size"], 0)
        self.assertEqual(theme.components["primary_button"]["style"], "cyberpunk_hard_edge")
        self.assertEqual(theme.components["primary_button"]["left_border_width"], 4)
        self.assertEqual(theme.components["primary_button"]["right_border"], "#ff003c")
        self.assertEqual(theme.components["input"]["cut_corner_size"], 0)
        self.assertEqual(theme.components["window_controls"]["hover_text"], "#00f0ff")
        self.assertEqual(theme.components["window_controls"]["hover_border"], "#00f0ff")
        self.assertEqual(theme.components["window_controls"]["close_hover_background"], "#ff003c")
        self.assertEqual(theme.components["window_controls"]["close_hover_border"], "#fcee0a")
        self.assertEqual(theme_effect_color(theme, "card_title_glow"), "#8c2020")
        self.assertEqual(theme_effect_radius(theme, "card_title_glow"), 9)

        stylesheet = get_stylesheet(theme, 1.0)
        log_rule_index = stylesheet.rfind("QWidget#LogPage QTextEdit#LogConsole")
        self.assertNotEqual(log_rule_index, -1)
        self.assertIn("QTextEdit#LogText", stylesheet[log_rule_index:stylesheet.find("}", log_rule_index)])
        self.assertIn("color: #00f0ff;", stylesheet[log_rule_index:stylesheet.find("}", log_rule_index)])
        self.assertIn("image: url(:/icons/theme/cyberpunk-checkbox.svg);", stylesheet)
        self.assertIn("image: url(:/icons/theme/cyberpunk-checkbox-checked.svg);", stylesheet)
        self.assertIn("QTabWidget#KoiShareTabs QPushButton#PrimaryActionButton", stylesheet)
        self.assertIn("QStackedWidget#ContentStack QPushButton,\n            QDialog QPushButton,\n            QMessageBox QPushButton {\n                background-color: #101827;", stylesheet)
        self.assertIn("border-left: 3px solid #00f0ff;", stylesheet)
        self.assertIn("QStackedWidget#ContentStack QPushButton#PrimaryActionButton,\n            QDialog QPushButton#PrimaryActionButton,\n            QMessageBox QPushButton#PrimaryActionButton {\n                background: #fcee0a;", stylesheet)
        self.assertIn("border-left: 4px solid #00f0ff;", stylesheet)
        self.assertIn("border-right: 4px solid #ff003c;", stylesheet)
        self.assertIn("QTabWidget#KoiShareTabs QTabBar::tab:hover {\n                color: #00f0ff;", stylesheet)
        self.assertIn("QTabWidget#KoiShareTabs QTabBar::tab:selected {\n                color: #fcee0a;", stylesheet)
        self.assertIn("QPushButton#TitleBarButton:hover {\n                background-color: #101827;\n                color: #00f0ff;\n                border-color: #00f0ff;", stylesheet)
        self.assertIn("QPushButton#TitleBarButton:pressed {\n                background-color: #171500;\n                color: #fcee0a;\n                border-color: #fcee0a;", stylesheet)
        self.assertIn("QPushButton#TitleBarCloseButton:hover {\n                background-color: #ff003c;\n                color: #05070d;", stylesheet)
        self.assertIn("QPushButton#TitleBarCloseButton:pressed {\n                background-color: #7a0818;\n                color: #fcee0a;\n                border-color: #ff003c;", stylesheet)
        self.assertIn("QComboBox QAbstractItemView::item:hover {\n                background-color: #101827;\n                color: #00f0ff;", stylesheet)
        self.assertIn("QComboBox QAbstractItemView::item:selected {\n                background-color: #101827;\n                color: #fcee0a;", stylesheet)
        badge_rule_index = stylesheet.rfind("QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge")
        self.assertNotEqual(badge_rule_index, -1)
        badge_rule = stylesheet[badge_rule_index:stylesheet.find("}", badge_rule_index)]
        self.assertIn("background-color: #171500;", badge_rule)
        self.assertIn("color: #fcee0a;", badge_rule)
        self.assertIn("border: 2px solid #00f0ff;", badge_rule)
        selected_rule_index = stylesheet.rfind("QComboBox QAbstractItemView::item:selected")
        self.assertNotEqual(selected_rule_index, -1)
        selected_rule = stylesheet[selected_rule_index:stylesheet.find("}", selected_rule_index)]
        self.assertIn("border: none;", selected_rule)
        self.assertIn("outline: 0px;", selected_rule)
        self.assertIn('QLineEdit[cutCornerField="true"]', stylesheet)
        self.assertIn("border-radius: 0px;", stylesheet)

    def test_plugin_manager_combo_drop_down_uses_parent_rounded_background(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(DEFAULT_THEME_ID, root)
        stylesheet = get_stylesheet(theme, 1.0)
        selector = "QWidget#PluginManagerPage QComboBox#ValueComboBox::drop-down,"
        rule_index = stylesheet.find(selector)
        self.assertNotEqual(rule_index, -1)
        rule = stylesheet[rule_index:stylesheet.find("}", rule_index)]
        self.assertIn("background-color: transparent;", rule)
        self.assertIn("border-top-right-radius: 8px;", rule)
        self.assertIn("border-bottom-right-radius: 8px;", rule)

    def test_bundled_persona5_theme_loads_schema2_state_groups(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "persona5.json", root)
        self.assertEqual(theme.theme_id, "persona5")
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "Persona 5")
        self.assertFalse(theme.errors)
        self.assertEqual(theme.colors["accent"], "#e60012")
        self.assertEqual(theme.colors["accent_alt"], "#00e5f0")
        self.assertEqual(theme.colors["button_bg"], "#050505")
        self.assertEqual(theme.colors["button_text"], "#f7f7f2")
        self.assertEqual(theme.colors["button_bg_hover"], "#f7f7f2")
        self.assertEqual(theme.colors["button_hover_text"], "#050505")
        self.assertEqual(theme.colors["primary_button_text"], "#ffffff")
        self.assertEqual(theme.colors["path_text"], "#f7f7f2")
        self.assertEqual(theme.colors["combo_arrow_bg"], "#050505")
        self.assertEqual(theme.colors["combo_arrow_border"], "#e60012")
        self.assertEqual(theme.colors["combo_arrow_open_bg"], "#8f0008")
        self.assertEqual(theme.colors["queue_badge_bg"], "#f7f7f2")
        self.assertEqual(theme.colors["queue_badge_text"], "#050505")
        self.assertEqual(theme.colors["queue_badge_border"], "#e60012")
        self.assertEqual(theme.shape["panel_cut_corner_size"], 0)
        self.assertEqual(theme.shape["button_cut_corner_size"], 0)
        self.assertEqual(theme.shape["field_cut_corner_size"], 0)
        self.assertEqual(theme.components["button"]["style"], "hard_edge")
        self.assertEqual(theme.components["primary_button"]["hover_text"], "#050505")
        self.assertEqual(theme.components["primary_button"]["pressed_text"], "#ffffff")

        stylesheet = get_stylesheet(theme, 1.0)
        self.assertIn("QStackedWidget#ContentStack QPushButton", stylesheet)
        self.assertIn("border-left: 4px solid #e60012;", stylesheet)
        self.assertIn("border-right: 5px solid #00e5f0;", stylesheet)
        self.assertIn("background: #f7f7f2;", stylesheet)
        path_rule_index = stylesheet.rfind("QWidget#SettingsPage QLineEdit#PathLineEdit")
        self.assertNotEqual(path_rule_index, -1)
        path_rule = stylesheet[path_rule_index:stylesheet.find("}", path_rule_index)]
        self.assertIn("color: #f7f7f2;", path_rule)
        badge_rule_index = stylesheet.rfind("QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge")
        self.assertNotEqual(badge_rule_index, -1)
        badge_rule = stylesheet[badge_rule_index:stylesheet.find("}", badge_rule_index)]
        self.assertIn("background-color: #f7f7f2;", badge_rule)
        self.assertIn("color: #050505;", badge_rule)
        self.assertIn("border: 2px solid #e60012;", badge_rule)
        combo_rule_index = stylesheet.rfind("QComboBox QAbstractItemView::item:hover")
        self.assertNotEqual(combo_rule_index, -1)
        combo_rule = stylesheet[combo_rule_index:stylesheet.find("}", combo_rule_index)]
        self.assertIn("background-color: #e60012;", combo_rule)
        self.assertIn("border: none;", combo_rule)
        self.assertIn("outline: 0px;", combo_rule)
        self.assertIn("QWidget#KoiEditorPage QComboBox QAbstractItemView", stylesheet)
        self.assertIn("QListView#ComboPopupView::item:focus", stylesheet)
        combo_arrow_rule_index = stylesheet.rfind("QComboBox::drop-down,")
        self.assertNotEqual(combo_arrow_rule_index, -1)
        combo_arrow_rule = stylesheet[combo_arrow_rule_index:stylesheet.find("}", combo_arrow_rule_index)]
        self.assertIn("background-color: #050505;", combo_arrow_rule)
        self.assertIn("border-top-right-radius: 0px;", combo_arrow_rule)

    def test_bundled_nier_automata_theme_loads_schema2_terminal_palette(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "nier_automata.json", root)
        self.assertEqual(theme.theme_id, "nier_automata")
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "NieR Automata")
        self.assertFalse(theme.errors)
        self.assertIn("terminal", theme.meta["tags"])
        self.assertEqual(theme.colors["app_bg"], "#d3ccb8")
        self.assertEqual(theme.colors["body_bg"], "#c6bea8")
        self.assertEqual(theme.colors["panel_bg"], "#ded8c8")
        self.assertEqual(theme.colors["text"], "#2f2a22")
        self.assertEqual(theme.colors["text_value"], "#2f2a22")
        self.assertEqual(theme.colors["path_text"], "#2f2a22")
        self.assertEqual(theme.colors["selection_bg"], "#2f2a22")
        self.assertEqual(theme.colors["selection_text"], "#ded8c8")
        self.assertEqual(theme.colors["combo_selected_bg"], "#2f2a22")
        self.assertEqual(theme.colors["combo_selected_text"], "#ded8c8")
        self.assertEqual(theme.colors["resource_browser_selected_bg"], "#b8af98")
        self.assertEqual(theme.colors["resource_browser_selected_text"], "#2f2a22")
        self.assertEqual(theme.colors["resource_browser_selected_count"], "#575043")
        self.assertEqual(theme.colors["resource_browser_selected_outline"], "#5f584b")
        self.assertEqual(theme.colors["queue_badge_bg"], "#2f2a22")
        self.assertEqual(theme.colors["queue_badge_text"], "#ded8c8")
        self.assertEqual(theme.colors["primary_button_bg_start"], "#2f2a22")
        self.assertEqual(theme.colors["primary_button_bg_end"], "#2f2a22")
        self.assertEqual(theme.shape["radius_md"], 2)
        self.assertEqual(theme.shape["panel_cut_corner_size"], 0)
        self.assertEqual(theme.shape["button_cut_corner_size"], 0)
        self.assertEqual(theme.shape["field_cut_corner_size"], 0)
        self.assertEqual(theme.components["card"]["style"], "terminal_panel")
        self.assertEqual(theme.components["button"]["style"], "terminal_flat")
        self.assertEqual(theme.components["primary_button"]["style"], "terminal_flat")

        stylesheet = get_stylesheet(theme, 1.0)
        self.assertIn("QWidget#RootWidget", stylesheet)
        self.assertIn("background-color: #ded8c8;", stylesheet)
        path_rule_index = stylesheet.rfind("QWidget#SettingsPage QLineEdit#PathLineEdit")
        self.assertNotEqual(path_rule_index, -1)
        path_rule = stylesheet[path_rule_index:stylesheet.find("}", path_rule_index)]
        self.assertIn("color: #2f2a22;", path_rule)
        badge_rule_index = stylesheet.rfind("QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge")
        self.assertNotEqual(badge_rule_index, -1)
        badge_rule = stylesheet[badge_rule_index:stylesheet.find("}", badge_rule_index)]
        self.assertIn("background-color: #2f2a22;", badge_rule)
        self.assertIn("color: #ded8c8;", badge_rule)
        self.assertIn("border: 2px solid #8b7a58;", badge_rule)
        fast_queue_rule_index = stylesheet.rfind("QListWidget#FastPlainQueue::item")
        self.assertNotEqual(fast_queue_rule_index, -1)
        fast_queue_rule = stylesheet[fast_queue_rule_index:stylesheet.find("}", fast_queue_rule_index)]
        self.assertIn("color: #2f2a22;", fast_queue_rule)
        combo_rule_index = stylesheet.rfind("QComboBox QAbstractItemView::item:hover")
        self.assertNotEqual(combo_rule_index, -1)
        combo_rule = stylesheet[combo_rule_index:stylesheet.find("}", combo_rule_index)]
        self.assertIn("background-color: #2f2a22;", combo_rule)
        self.assertIn("color: #ded8c8;", combo_rule)
        resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, "#d3ccb8")
        tag_selected_index = resource_browser_stylesheet.rfind('QPushButton#ResourceBrowserTagPickerRow[selected="true"]')
        self.assertNotEqual(tag_selected_index, -1)
        tag_selected_rule = resource_browser_stylesheet[
            tag_selected_index:resource_browser_stylesheet.find("}", tag_selected_index)
        ]
        self.assertIn("background-color: #b8af98;", tag_selected_rule)
        self.assertIn("color: #2f2a22;", tag_selected_rule)
        thumb_selected_index = resource_browser_stylesheet.rfind('QLabel#ResourceBrowserThumb[selected="true"]')
        self.assertNotEqual(thumb_selected_index, -1)
        thumb_selected_rule = resource_browser_stylesheet[
            thumb_selected_index:resource_browser_stylesheet.find("}", thumb_selected_index)
        ]
        self.assertIn("background-color: #b8af98;", thumb_selected_rule)
        self.assertIn("border: 2px solid #2f2a22;", thumb_selected_rule)

    def test_bundled_death_stranding_theme_loads_bridges_terminal_palette(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "death_stranding.json", root)
        self.assertEqual(theme.theme_id, "death_stranding")
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "Death Stranding")
        self.assertFalse(theme.errors)
        self.assertIn("holographic", theme.meta["tags"])
        self.assertEqual(theme.colors["app_bg"], "#05080b")
        self.assertEqual(theme.colors["body_bg"], "#0b1014")
        self.assertEqual(theme.colors["panel_bg"], "#0f1a20")
        self.assertEqual(theme.colors["text"], "#dff7f8")
        self.assertEqual(theme.colors["accent"], "#38a7d8")
        self.assertEqual(theme.colors["accent_alt"], "#71d7ea")
        self.assertEqual(theme.colors["sidebar_bg"], "#05080b")
        self.assertEqual(theme.colors["nav_bg_checked"], "#1f668f")
        self.assertEqual(theme.colors["nav_text_checked"], "#dff7f8")
        self.assertEqual(theme.colors["queue_badge_bg"], "#05080b")
        self.assertEqual(theme.colors["queue_badge_text"], "#d66a35")
        self.assertEqual(theme.colors["queue_badge_border"], "#71d7ea")
        self.assertEqual(theme.colors["combo_selected_bg"], "#1f668f")
        self.assertEqual(theme.colors["combo_selected_text"], "#dff7f8")
        self.assertEqual(theme.colors["resource_browser_selected_bg"], "#1f668f")
        self.assertEqual(theme.colors["resource_browser_selected_text"], "#dff7f8")
        self.assertEqual(theme.colors["resource_browser_selected_count"], "#c8fbff")
        self.assertEqual(theme.colors["resource_browser_selected_outline"], "#71d7ea")
        self.assertEqual(theme.shape["radius_md"], 2)
        self.assertEqual(theme.shape["panel_cut_corner_size"], 0)
        self.assertEqual(theme.shape["button_cut_corner_size"], 0)
        self.assertEqual(theme.shape["field_cut_corner_size"], 0)
        self.assertEqual(theme.components["card"]["style"], "hard_edge")
        self.assertEqual(theme.components["button"]["style"], "hard_edge")
        self.assertEqual(theme.components["button"]["left_border"], "#71d7ea")
        self.assertEqual(theme.components["primary_button"]["right_border"], "#71d7ea")
        self.assertEqual(theme.colors["titlebar_close_hover_bg"], "#b52b2a")
        self.assertEqual(theme.colors["page_title_text"], "#c8fbff")
        self.assertEqual(theme_effect_color(theme, "page_title_glow"), "#38a7d8")
        self.assertEqual(theme_effect_radius(theme, "page_title_glow"), 10)
        self.assertEqual(theme_effect_color(theme, "nav_checked_glow"), "#38a7d8")
        self.assertEqual(theme_effect_radius(theme, "nav_checked_glow"), 10)

        stylesheet = get_stylesheet(theme, 1.0)
        self.assertIn("QStackedWidget#ContentStack QPushButton", stylesheet)
        self.assertIn("border-left: 3px solid #71d7ea;", stylesheet)
        self.assertIn("QStackedWidget#ContentStack QPushButton#PrimaryActionButton", stylesheet)
        self.assertIn("background: #1f668f;", stylesheet)
        self.assertIn("border-right: 4px solid #71d7ea;", stylesheet)
        badge_rule_index = stylesheet.rfind("QGroupBox#KoiShareQueuePanel QLabel#QueueCountBadge")
        self.assertNotEqual(badge_rule_index, -1)
        badge_rule = stylesheet[badge_rule_index:stylesheet.find("}", badge_rule_index)]
        self.assertIn("background-color: #05080b;", badge_rule)
        self.assertIn("color: #d66a35;", badge_rule)
        self.assertIn("border: 2px solid #71d7ea;", badge_rule)

        resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, "#05080b")
        tag_selected_index = resource_browser_stylesheet.rfind('QPushButton#ResourceBrowserTagPickerRow[selected="true"]')
        self.assertNotEqual(tag_selected_index, -1)
        tag_selected_rule = resource_browser_stylesheet[
            tag_selected_index:resource_browser_stylesheet.find("}", tag_selected_index)
        ]
        self.assertIn("background-color: #1f668f;", tag_selected_rule)
        self.assertIn("color: #dff7f8;", tag_selected_rule)

    def test_bundled_color_series_themes_load_schema2(self):
        root = Path(__file__).resolve().parents[1]
        expected = {
            "amber_dark": ("Amber Dark", "#f59e0b"),
            "amber_light": ("Amber Light", "#d97706"),
            "blue_dark": ("Blue Dark", "#3b82f6"),
            "green_dark": ("Green Dark", "#22c55e"),
            "green_light": ("Green Light", "#16a34a"),
            "pink_dark": ("Pink Dark", "#ec4899"),
            "pink_light": ("Pink Light", "#db2777"),
            "purple_dark": ("Purple Dark", "#8b5cf6"),
            "purple_light": ("Purple Light", "#7c3aed"),
            "slate_light": ("Slate Light", "#475569"),
            "teal_dark": ("Teal Dark", "#14b8a6"),
            "teal_light": ("Teal Light", "#0d9488"),
        }
        for theme_id, (name, accent) in expected.items():
            with self.subTest(theme_id=theme_id):
                theme = load_theme(root / "themes" / f"{theme_id}.json", root)
                self.assertEqual(theme.theme_id, theme_id)
                self.assertEqual(theme.schema_version, 2)
                self.assertEqual(theme.name, name)
                self.assertFalse(theme.errors)
                self.assertIn("color-series", theme.meta["tags"])
                self.assertEqual(theme.colors["accent"], accent)
                self.assertEqual(theme.shape["panel_cut_corner_size"], 0)
                self.assertEqual(theme.shape["button_cut_corner_size"], 0)
                self.assertEqual(theme.shape["field_cut_corner_size"], 0)

    def test_bundled_dark_color_series_use_tinted_backgrounds(self):
        root = Path(__file__).resolve().parents[1]
        expected_backgrounds = {
            "amber_dark": ("#0b0602", "#160d04"),
            "blue_dark": ("#04070d", "#0a101c"),
            "green_dark": ("#030804", "#07120c"),
            "pink_dark": ("#090407", "#130910"),
            "purple_dark": ("#08050d", "#100a1a"),
            "teal_dark": ("#020807", "#061312"),
        }
        for theme_id, (app_bg, panel_bg) in expected_backgrounds.items():
            with self.subTest(theme_id=theme_id):
                theme = load_theme(root / "themes" / f"{theme_id}.json", root)
                self.assertEqual(theme.colors["app_bg"], app_bg)
                self.assertEqual(theme.colors["panel_bg"], panel_bg)

    def test_bundled_dark_color_series_use_brighter_text(self):
        root = Path(__file__).resolve().parents[1]
        for theme_id in ("amber_dark", "blue_dark", "green_dark", "pink_dark", "purple_dark", "teal_dark"):
            with self.subTest(theme_id=theme_id):
                theme = load_theme(root / "themes" / f"{theme_id}.json", root)
                self.assertEqual(theme.colors["text"], "#ffffff")
                self.assertEqual(theme.colors["text_soft"], "#eef4ff")
                self.assertEqual(theme.colors["text_dim"], "#b8c4d6")
                self.assertEqual(theme.colors["button_text"], "#ffffff")
                self.assertEqual(theme.colors["text_nav"], "#f5f9ff")

    def test_bundled_sunglasses_white_theme_loads_prank_palette(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "sunglasses_white.json", root)
        self.assertEqual(theme.theme_id, "sunglasses_white")
        self.assertEqual(theme.schema_version, 2)
        self.assertEqual(theme.name, "Sunglasses White")
        self.assertEqual(theme.description, "请佩戴墨镜使用此主题。")
        self.assertFalse(theme.errors)
        self.assertIn("prank", theme.meta["tags"])
        self.assertEqual(theme.colors["app_bg"], "#ffffff")
        self.assertEqual(theme.colors["panel_bg"], "#ffffff")
        self.assertEqual(theme.colors["text"], "#000000")
        self.assertEqual(theme.colors["text_soft"], "#050505")
        self.assertEqual(theme.colors["button_bg"], "#ffffff")
        self.assertEqual(theme.colors["button_text"], "#000000")
        self.assertEqual(theme.colors["primary_button_bg_start"], "#ffffff")
        self.assertEqual(theme_effect_color(theme, "page_title_glow"), "#000000")
        self.assertEqual(theme_effect_color(theme, "card_title_glow"), "#000000")

    def test_bundled_dark_theme_keeps_default_checkbox_indicator(self):
        theme = load_theme(SOLID_DARK_PURPLE_THEME_ID, Path(__file__).resolve().parents[1])
        stylesheet = get_stylesheet(theme, 1.0)
        self.assertNotIn("cyberpunk-checkbox.svg", stylesheet)
        self.assertNotIn("QStackedWidget#ContentStack QPushButton", stylesheet)

    def test_bundled_thumb_borders_stay_distinct_from_backgrounds(self):
        root = Path(__file__).resolve().parents[1]
        refs = [
            DEFAULT_THEME_ID,
            SOLID_DARK_PURPLE_THEME_ID,
            *sorted((root / "themes").glob("*.json")),
            *sorted((root / "themes").glob("*/theme.json")),
        ]

        def rgb(value: str):
            text = str(value or "").strip()
            if not text.startswith("#") or len(text) != 7:
                return None
            return tuple(int(text[index:index + 2], 16) for index in (1, 3, 5))

        def distance(first: str, second: str) -> float:
            first_rgb = rgb(first)
            second_rgb = rgb(second)
            if first_rgb is None or second_rgb is None:
                return 999.0
            return sum((a - b) ** 2 for a, b in zip(first_rgb, second_rgb)) ** 0.5

        for ref in refs:
            theme = load_theme(ref, root)
            normal = theme.colors["resource_browser_thumb_border"]
            hover = theme.colors["resource_browser_thumb_hover_border"]
            selected = theme.colors["resource_browser_thumb_selected_border"]
            tags = theme.meta.get("tags", []) if isinstance(theme.meta, dict) else []
            backgrounds = {
                "app_bg": theme.colors["app_bg"],
                "page_bg": theme.colors["page_bg"],
                "panel_bg": theme.colors["panel_bg"],
                "resource_browser_selected_bg": theme.colors["resource_browser_selected_bg"],
            }
            with self.subTest(theme=theme.theme_id, relation="normal-vs-selected"):
                self.assertGreaterEqual(distance(normal, selected), 35.0)
            with self.subTest(theme=theme.theme_id, relation="hover-vs-selected"):
                self.assertGreaterEqual(distance(hover, selected), 35.0)
            for token, background in backgrounds.items():
                with self.subTest(theme=theme.theme_id, border="normal", background=token):
                    self.assertGreaterEqual(distance(normal, background), 8.0)
                with self.subTest(theme=theme.theme_id, border="selected", background=token):
                    self.assertGreaterEqual(distance(selected, background), 12.0)


class ThemePackageTests(unittest.TestCase):
    def _write_image(self, path: Path) -> None:
        # 最小合法 PNG（1x1，透明），仅用于让 image 文件存在性校验通过。
        png = bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000d49444154789c6360000002000100"
            "05000100620901d50000000049454e44ae426082"
        )
        path.write_bytes(png)

    def test_folder_theme_loads_with_background_and_pkg_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme_dir = Path(tmp) / "themes"
            pkg = theme_dir / "wall_theme"
            (pkg / "wallpapers").mkdir(parents=True)
            self._write_image(pkg / "wallpapers" / "bg.png")
            (pkg / "theme.json").write_text(
                json.dumps({
                    "name": "Wall",
                    "colors": {"panel_bg": "#123456"},
                    "background": {
                        "image": "wallpapers/bg.png",
                        "overlay_opacity": 0.4,
                        "panel_alpha": 0.5,
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(str(pkg), tmp)
            options = list_theme_options(tmp)
        self.assertFalse(theme.errors)
        self.assertIsNotNone(theme.background)
        self.assertTrue(theme.background["image"].endswith("bg.png"))
        self.assertTrue(Path(theme.background["image"]).is_absolute())
        self.assertEqual(theme.pkg_root, pkg.resolve())
        self.assertEqual(theme.background["overlay_opacity"], 0.4)
        self.assertTrue(any(opt.ref == str(pkg.resolve()) for opt in options))

    def test_optheme_zip_loads_and_caches(self):
        import zipfile as _zip
        import os
        with tempfile.TemporaryDirectory() as tmp:
            theme_dir = Path(tmp) / "themes"
            theme_dir.mkdir()
            zip_path = theme_dir / "shared.optheme"
            png = bytes.fromhex(
                "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                "1f15c4890000000d49444154789c6360000002000100"
                "05000100620901d50000000049454e44ae426082"
            )
            manifest = json.dumps({
                "name": "Shared",
                "colors": {"panel_bg": "#abcdef"},
                "background": {"image": "wallpapers/bg.png", "panel_alpha": 0.5},
            })
            with _zip.ZipFile(zip_path, "w") as archive:
                archive.writestr("theme.json", manifest)
                archive.writestr("wallpapers/bg.png", png)
            # 解压缓存目录隔离到临时 LOCALAPPDATA，避免污染真实缓存。
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = str(Path(tmp) / "appdata")
            try:
                theme = load_theme(str(zip_path), tmp)
                theme2 = load_theme(str(zip_path), tmp)
                self.assertFalse(theme.errors)
                self.assertEqual(theme.name, "Shared")
                self.assertEqual(theme.colors["panel_bg"], "#abcdef")
                self.assertIsNotNone(theme.background)
                self.assertTrue(Path(theme.background["image"]).is_file())
                # 二次加载命中缓存：pkg_root 应一致。
                self.assertEqual(theme.pkg_root, theme2.pkg_root)
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old

    def test_legacy_json_without_background_is_unchanged(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "default_dark.json", root)
        self.assertIsNone(theme.background)
        self.assertEqual(theme.font_files, ())
        self.assertEqual(theme.ref, SOLID_DARK_PURPLE_THEME_ID)
        # colors 保持纯 hex（未被透明转换污染）。
        self.assertTrue(theme.colors["panel_bg"].startswith("#"))
        self.assertNotIn("rgba", theme.colors["panel_bg"])

    def test_background_block_parsing_clamps_and_degrades(self):
        from ui.themes import _clean_theme_background
        errors: list[str] = []
        # image 不存在 → 降级 None + 记 error。
        result = _clean_theme_background({"image": "missing.png"}, Path("/nope"), errors)
        self.assertIsNone(result)
        self.assertTrue(errors)

        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "bg.png"
            img.write_bytes(b"x")
            errors2: list[str] = []
            parsed = _clean_theme_background(
                {
                    "image": "bg.png",
                    "overlay_opacity": 5,
                    "panel_alpha": -2,
                    "titlebar_alpha": -3,
                    "field_alpha": 2,
                    "display_alpha": -1,
                    "fit": "tile",
                },
                Path(tmp),
                errors2,
            )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["overlay_opacity"], 1.0)  # 夹到 [0,1]
        self.assertEqual(parsed["panel_alpha"], 0.0)
        self.assertEqual(parsed["titlebar_alpha"], 0.0)
        self.assertEqual(parsed["field_alpha"], 1.0)
        self.assertEqual(parsed["display_alpha"], 0.0)
        self.assertEqual(parsed["fit"], "cover")  # 容错为 cover

    def test_background_transparency_token_conversion(self):
        from ui.themes import apply_background_transparency
        colors = {
            "panel_bg": "#112233",
            "sidebar_bg": "#223344",
            "nav_bg_hover": "#334455",
            "nav_bg_checked": "#445566",
            "nav_bg_checked_hover": "#556677",
            "app_bg": "#445566",
            "page_bg": "#111111",
            "field_bg": "#abcdef",
            "queue_bg": "#010203",
            "checkin_status_bg": "#102030",
            "checkin_cookie_bg": "#203040",
            "titlebar_bg": "#778899",
        }
        # 无 background → 原样返回。
        self.assertEqual(apply_background_transparency(colors, None), colors)
        active = {
            "image": "x.png",
            "surface_alpha": 0.1,
            "panel_alpha": 0.5,
            "field_alpha": 0.6,
            "display_alpha": 0.4,
        }
        converted = apply_background_transparency(colors, active)
        self.assertTrue(converted["panel_bg"].startswith("rgba("))
        self.assertEqual(converted["sidebar_bg"], "rgba(34, 51, 68, 0.500)")
        self.assertEqual(converted["nav_bg_hover"], "rgba(51, 68, 85, 0.500)")
        self.assertEqual(converted["nav_bg_checked"], "rgba(68, 85, 102, 0.500)")
        self.assertEqual(converted["nav_bg_checked_hover"], "rgba(85, 102, 119, 0.500)")
        self.assertTrue(converted["app_bg"].startswith("rgba("))
        self.assertEqual(converted["page_bg"], "rgba(17, 17, 17, 0.000)")
        self.assertEqual(converted["field_bg"], "rgba(171, 205, 239, 0.600)")
        self.assertEqual(converted["queue_bg"], "rgba(1, 2, 3, 0.400)")
        self.assertEqual(converted["checkin_status_bg"], "rgba(16, 32, 48, 0.400)")
        self.assertEqual(converted["checkin_cookie_bg"], "rgba(32, 48, 64, 0.600)")
        # titlebar 不在透明列表，保持不变。
        self.assertEqual(converted["titlebar_bg"], "#778899")
        converted_titlebar = apply_background_transparency(colors, {**active, "titlebar_alpha": 0.35})
        self.assertEqual(converted_titlebar["titlebar_bg"], "rgba(119, 136, 153, 0.350)")

    def test_checkin_tokens_derive_from_theme_when_not_declared(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "liquid_glass_aurora.json", root)
        self.assertFalse(theme.errors)
        self.assertEqual(theme.colors["checkin_status_bg"], theme.colors["queue_badge_bg"])
        self.assertEqual(theme.colors["checkin_status_text"], theme.colors["queue_badge_text"])
        self.assertEqual(theme.colors["checkin_status_border"], theme.colors["queue_badge_border"])
        self.assertEqual(theme.colors["checkin_feature_text"], theme.colors["text"])
        self.assertEqual(theme.colors["checkin_cookie_bg"], theme.colors["field_bg_alt"])
        self.assertEqual(theme.colors["checkin_ready_text"], theme.colors["danger"])

        stylesheet = get_stylesheet(theme, 1.0)
        checkin_page_index = stylesheet.find("QWidget#CheckinPage QScrollArea#CheckinConfigScroll")
        self.assertNotEqual(checkin_page_index, -1)
        checkin_page_rule = stylesheet[checkin_page_index:stylesheet.find("}", checkin_page_index)]
        self.assertIn("background-color: transparent;", checkin_page_rule)
        self.assertIn("rgba(17, 59, 87, 0.460)", stylesheet)

    def test_scrollbar_shape_is_tokenized_in_theme_stylesheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scrollbar_theme.json"
            path.write_text(
                json.dumps({
                    "name": "Scrollbar Theme",
                    "colors": {
                        "scrollbar_bg": "#102030",
                        "scrollbar_handle": "#405060",
                        "accent": "#708090",
                        "accent_hover": "#90a0b0",
                    },
                    "shape": {
                        "radius_scrollbar": 5,
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)
            stylesheet = get_stylesheet(theme, 1.0)

        self.assertEqual(theme.shape["radius_scrollbar"], 5)
        vertical_index = stylesheet.rfind("QScrollBar:vertical")
        self.assertNotEqual(vertical_index, -1)
        vertical_rule = stylesheet[vertical_index:stylesheet.find("}", vertical_index)]
        self.assertIn("background: #102030;", vertical_rule)
        self.assertIn("border-radius: 5px;", vertical_rule)
        handle_index = stylesheet.rfind("QScrollBar::handle:vertical {")
        self.assertNotEqual(handle_index, -1)
        handle_rule = stylesheet[handle_index:stylesheet.find("}", handle_index)]
        self.assertIn("background: #405060;", handle_rule)
        self.assertIn("border-radius: 5px;", handle_rule)
        self.assertIn("margin: 1px 1px;", handle_rule)
        hover_index = stylesheet.rfind("QScrollBar::handle:vertical:hover")
        self.assertNotEqual(hover_index, -1)
        hover_rule = stylesheet[hover_index:stylesheet.find("}", hover_index)]
        self.assertIn("background: #90a0b0;", hover_rule)
        self.assertIn("border-radius: 5px;", hover_rule)
        self.assertIn("margin: 1px 1px;", hover_rule)
        overlay_index = stylesheet.rfind("QScrollBar#OnionOverlayScrollBar:vertical")
        self.assertNotEqual(overlay_index, -1)
        overlay_rule = stylesheet[overlay_index:stylesheet.find("}", overlay_index)]
        self.assertIn("qproperty-handleColor: #405060;", overlay_rule)
        self.assertIn("qproperty-handleHoverColor: #90a0b0;", overlay_rule)
        self.assertIn("qproperty-handleRadius: 5;", overlay_rule)
        resource_overlay_index = stylesheet.rfind("QScrollBar#ResourceBrowserFloatingScrollBar:vertical")
        self.assertNotEqual(resource_overlay_index, -1)
        resource_overlay_rule = stylesheet[resource_overlay_index:stylesheet.find("}", resource_overlay_index)]
        self.assertIn("qproperty-handleColor: #405060;", resource_overlay_rule)
        self.assertIn("qproperty-handleHoverColor: #90a0b0;", resource_overlay_rule)
        self.assertIn("qproperty-handleRadius: 5;", resource_overlay_rule)

    def test_default_theme_overlay_scrollbars_use_mahiro_blue(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(DEFAULT_THEME_ID, root)
        stylesheet = get_stylesheet(theme, 1.0)
        resource_browser_stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, theme.colors["app_bg"])

        self.assertEqual(theme.colors["scrollbar_handle"], "#b9cfee")
        self.assertEqual(theme.colors["accent_hover"], "#5796df")
        overlay_index = stylesheet.rfind("QScrollBar#OnionOverlayScrollBar:vertical")
        overlay_rule = stylesheet[overlay_index:stylesheet.find("}", overlay_index)]
        self.assertIn("qproperty-handleColor: #b9cfee;", overlay_rule)
        self.assertIn("qproperty-handleHoverColor: #5796df;", overlay_rule)
        resource_overlay_index = resource_browser_stylesheet.rfind("QScrollBar#ResourceBrowserFloatingScrollBar:vertical")
        resource_overlay_rule = resource_browser_stylesheet[
            resource_overlay_index:resource_browser_stylesheet.find("}", resource_overlay_index)
        ]
        self.assertIn("qproperty-handleColor: #b9cfee;", resource_overlay_rule)
        self.assertIn("qproperty-handleHoverColor: #5796df;", resource_overlay_rule)

    def test_resource_browser_uses_background_transparency_colors(self):
        root = Path(__file__).resolve().parents[1]
        theme = load_theme(root / "themes" / "liquid_glass_aurora.json", root)
        stylesheet = _ResourceBrowserStyleProbe()._theme_override_stylesheet(theme, "transparent")
        detail_rule_index = stylesheet.find(
            "QLineEdit#ResourceBrowserSearch,\n"
            "            QLineEdit#ResourceBrowserDetailTitle,"
        )
        self.assertNotEqual(detail_rule_index, -1)
        detail_rule = stylesheet[detail_rule_index:stylesheet.find("}", detail_rule_index)]
        self.assertIn("background-color: rgba(223, 246, 255, 0.520);", detail_rule)
        self.assertIn("border: 1px solid #70c9ee;", detail_rule)

    def test_font_file_keys_not_unknown_token_and_collected(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "themes" / "fontpkg"
            (pkg / "fonts").mkdir(parents=True)
            font_file = pkg / "fonts" / "myfont.ttf"
            font_file.write_bytes(b"FAKE-TTF")
            (pkg / "theme.json").write_text(
                json.dumps({
                    "name": "FontPkg",
                    "fonts": {"family": "MyFont", "family_file": "fonts/myfont.ttf"},
                }),
                encoding="utf-8",
            )
            theme = load_theme(str(pkg), tmp)
        # family_file 不应触发"未知字体 token"错误。
        self.assertFalse(any("未知字体" in e for e in theme.errors))
        # 收进 font_files，且不进 fonts 字典。
        self.assertEqual(len(theme.font_files), 1)
        self.assertEqual(theme.font_files[0][0], "family_file")
        self.assertNotIn("family_file", theme.fonts)

    def test_zip_slip_member_rejected(self):
        from ui.themes import _is_safe_zip_member
        self.assertFalse(_is_safe_zip_member("../evil.json"))
        self.assertFalse(_is_safe_zip_member("/etc/passwd"))
        self.assertFalse(_is_safe_zip_member("a/../../b"))
        self.assertTrue(_is_safe_zip_member("theme.json"))
        self.assertTrue(_is_safe_zip_member("wallpapers/bg.png"))

    def test_background_tokens_page_overrides_and_motion_clamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "themes" / "animated"
            (pkg / "wallpapers").mkdir(parents=True)
            self._write_image(pkg / "wallpapers" / "base.png")
            self._write_image(pkg / "wallpapers" / "settings.png")
            (pkg / "theme.json").write_text(
                json.dumps({
                    "name": "Animated",
                    "colors": {"app_bg": "#101820"},
                    "background_tokens": {
                        "calm": {
                            "image": "wallpapers/base.png",
                            "overlay_color": "app_bg",
                            "overlay_opacity": 2,
                            "titlebar_alpha": 0.25,
                            "panel_alpha": 0.4,
                            "transition": "slide",
                            "motion": "float",
                        }
                    },
                    "background_transitions": {
                        "slide": {"type": "slide_fade", "duration_ms": 9000, "distance": 999, "easing": "bad"}
                    },
                    "background_motions": {
                        "float": {"type": "mouse_parallax", "amount": 999, "zoom_safe_area": 2}
                    },
                    "page_backgrounds": {
                        "unpack_pack": "calm",
                        "settings": {
                            "token": "calm",
                            "image": "wallpapers/settings.png",
                            "overlay_opacity": 0.52,
                            "titlebar_alpha": 0.45,
                        },
                        "missing": "nope",
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(str(pkg), tmp)
        self.assertIn("calm", theme.background_tokens)
        self.assertEqual(theme.background_tokens["calm"]["overlay_color"], "#101820")
        self.assertEqual(theme.background_tokens["calm"]["overlay_opacity"], 1.0)
        self.assertEqual(theme.background_tokens["calm"]["titlebar_alpha"], 0.25)
        self.assertEqual(theme.background_transitions["slide"]["duration_ms"], 2000)
        self.assertEqual(theme.background_transitions["slide"]["distance"], 160)
        self.assertEqual(theme.background_transitions["slide"]["easing"], "out_cubic")
        self.assertEqual(theme.background_motions["float"]["amount"], 60.0)
        self.assertEqual(theme.background_motions["float"]["zoom_safe_area"], 1.2)
        unpack = resolve_theme_background(theme, "unpack_pack")
        settings = resolve_theme_background(theme, "settings")
        self.assertIsNotNone(unpack)
        self.assertIsNotNone(settings)
        self.assertTrue(unpack["image"].endswith("base.png"))
        self.assertTrue(settings["image"].endswith("settings.png"))
        self.assertEqual(settings["overlay_opacity"], 0.52)
        self.assertEqual(settings["titlebar_alpha"], 0.45)
        self.assertEqual(settings["transition_config"]["type"], "slide_fade")
        self.assertTrue(any("未知背景 token" in error for error in theme.errors))


class FontRegistryTests(unittest.TestCase):
    def test_register_returns_cached_families_for_same_ref(self):
        from unittest.mock import patch

        from ui.font_registry import FontRegistry

        registry = FontRegistry()
        font_files = (("family_file", Path("fake.otf")),)
        with patch("ui.font_registry.QFontDatabase.addApplicationFont", return_value=7) as add_font, patch(
            "ui.font_registry.QFontDatabase.applicationFontFamilies",
            return_value=["PopRumCute"],
        ):
            first = registry.switch("theme-ref", font_files)
            second = registry.switch("theme-ref", font_files)
        self.assertEqual(first, {"family_file": "PopRumCute"})
        self.assertEqual(second, {"family_file": "PopRumCute"})
        add_font.assert_called_once()


if __name__ == "__main__":
    unittest.main()
