import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.i18n import (
    CatalogError,
    available_locales,
    configure_i18n,
    current_locale,
    detect_system_locale,
    startup_locale_from_config,
    normalize_locale,
    tr,
    tr_for_locale,
    tr_rich,
    trn,
)
from core.update_checker import load_update_manifest
from app.sponsorship import sponsor_channel_for_locale


ROOT = Path(__file__).resolve().parents[1]


class I18nTests(unittest.TestCase):
    def tearDown(self):
        configure_i18n("zh-CN", ROOT)

    def test_normalizes_supported_aliases(self):
        self.assertEqual(normalize_locale("zh_CN"), "zh-CN")
        self.assertEqual(normalize_locale("zh-Hans"), "zh-CN")
        self.assertEqual(normalize_locale("zh_HK"), "zh-TW")
        self.assertEqual(normalize_locale("zh_Hant_HK"), "zh-TW")
        self.assertEqual(normalize_locale("en_GB"), "en-US")
        self.assertEqual(normalize_locale("ja"), "ja-JP")
        self.assertEqual(normalize_locale("ko_KR"), "ko-KR")
        self.assertEqual(normalize_locale("ru"), "ru-RU")
        self.assertEqual(normalize_locale("ru_UA"), "ru-RU")

    def test_first_run_uses_simplified_chinese_only_for_simplified_locales(self):
        self.assertEqual(detect_system_locale("zh_CN"), "zh-CN")
        self.assertEqual(detect_system_locale("zh-Hans-SG"), "zh-CN")
        self.assertEqual(detect_system_locale("zh_HK"), "zh-TW")
        self.assertEqual(detect_system_locale("ja_JP"), "ja-JP")
        self.assertEqual(detect_system_locale("ko_KR"), "ko-KR")
        self.assertEqual(detect_system_locale("ru_RU"), "ru-RU")
        self.assertEqual(detect_system_locale("ru_UA"), "ru-RU")
        self.assertEqual(detect_system_locale("de_DE"), "en-US")

    def test_sponsor_channel_follows_locale_region(self):
        self.assertEqual(sponsor_channel_for_locale("zh-CN"), "afdian")
        self.assertEqual(sponsor_channel_for_locale("zh-TW"), "afdian")
        for locale in ("en-US", "ja-JP", "ko-KR", "ru-RU"):
            with self.subTest(locale=locale):
                self.assertEqual(sponsor_channel_for_locale(locale), "kofi")

    def test_startup_locale_reads_legacy_alias_before_ui_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            config.write_text(json.dumps({"language": "en_US"}), encoding="utf-8")
            self.assertEqual(
                startup_locale_from_config([Path(tmp) / "missing.json", config]),
                "en-US",
            )

    def test_loads_all_shipped_catalogs(self):
        configure_i18n("en-US", ROOT)
        self.assertEqual(current_locale(), "en-US")
        self.assertEqual(
            [item.locale for item in available_locales()],
            ["zh-CN", "en-US", "zh-TW", "ja-JP", "ko-KR", "ru-RU"],
        )
        self.assertEqual(tr("nav.settings"), "Settings")

    def test_formats_parameters_and_plurals(self):
        configure_i18n("en-US", ROOT)
        self.assertEqual(trn("common.files.count", 1), "1 file")
        self.assertEqual(trn("common.files.count", 3), "3 files")
        self.assertIn("7", tr("settings.paths.scan_line", count=7))

    def test_translates_for_target_locale_without_changing_current_locale(self):
        configure_i18n("zh-CN", ROOT)
        self.assertEqual(
            tr_for_locale("en-US", "common.restart_required.title"),
            "Restart Required",
        )
        self.assertEqual(
            tr_for_locale("ja-JP", "common.restart_required.title"),
            "再起動が必要です",
        )
        self.assertEqual(current_locale(), "zh-CN")

    def test_language_restart_dialog_uses_newly_selected_locale(self):
        from PySide6.QtWidgets import QMessageBox
        from ui.pages import settings_page

        expected = {
            "en-US": ("English", "Restart Required", "OK"),
            "ja-JP": ("日本語", "再起動が必要です", "確認"),
        }
        for locale, (name, title, button_text) in expected.items():
            with self.subTest(locale=locale):
                configure_i18n("zh-CN", ROOT)
                captured = {}

                class FakeDialog:
                    def __init__(self, _parent, **kwargs):
                        captured.update(kwargs)

                    def exec(self):
                        captured["executed"] = True

                status = SimpleNamespace(setText=lambda text: captured.update(status=text))
                window = SimpleNamespace(
                    language="zh-CN",
                    language_combo=SimpleNamespace(
                        currentData=lambda: locale,
                        currentText=lambda: name,
                    ),
                    language_status_label=status,
                    save_config=lambda: captured.update(saved=True),
                )
                with patch.object(settings_page, "ThemedMessageBox", FakeDialog):
                    settings_page.apply_selected_language(window)

                self.assertTrue(captured["saved"])
                self.assertTrue(captured["executed"])
                self.assertEqual(captured["title"], title)
                self.assertEqual(
                    captured["button_texts"][QMessageBox.StandardButton.Ok],
                    button_text,
                )
                self.assertIn(name, captured["status"])
                self.assertEqual(current_locale(), "zh-CN")

    def test_rich_text_uses_language_specific_order_and_theme_roles(self):
        expected_titles = {
            "zh-CN": "卡片浏览器",
            "en-US": "Card Browser",
            "zh-TW": "卡片瀏覽器",
            "ja-JP": "カードブラウザー",
            "ko-KR": "캐릭터 카드 브라우저",
            "ru-RU": "Браузер карт",
        }
        for locale, expected in expected_titles.items():
            with self.subTest(locale=locale):
                configure_i18n(locale, ROOT)
                segments = tr_rich("page.card_browser.title", theme_id="re_zero_isekai")
                self.assertEqual("".join(item["text"] for item in segments), expected)
                self.assertEqual(segments[0]["role"], "title_ice")

    def test_default_theme_name_is_localized_consistently(self):
        expected_names = {
            "zh-CN": "默认主题",
            "en-US": "Default Theme",
            "zh-TW": "預設主題",
            "ja-JP": "デフォルトテーマ",
            "ko-KR": "기본 테마",
            "ru-RU": "Тема по умолчанию",
        }
        for locale, expected in expected_names.items():
            with self.subTest(locale=locale):
                configure_i18n(locale, ROOT)
                self.assertEqual(tr("theme.mahiro_rust_pastel.name"), expected)
                self.assertEqual(
                    tr("theme.builtin_mahiro_rust_pastel.name"), expected
                )

    def test_russian_plural_rules(self):
        configure_i18n("ru-RU", ROOT)
        expected = {
            1: "1 файл",
            2: "2 файла",
            5: "5 файлов",
            11: "11 файлов",
            21: "21 файл",
        }
        for count, text in expected.items():
            with self.subTest(count=count):
                self.assertEqual(trn("common.files.count", count), text)

    def test_update_manifest_selects_localized_title_and_notes(self):
        configure_i18n("en-US", ROOT)
        manifest = load_update_manifest(
            {
                "version": "9.0",
                "title": {"zh-CN": "更新", "en-US": "Update"},
                "notes": {"zh_CN": ["中文"], "en_US": ["English"]},
            }
        )
        self.assertEqual(manifest.title, "Update")
        self.assertEqual(manifest.notes, ["English"])

    def test_catalog_rejects_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            locale_root = root / "locales"
            (locale_root / "zh-CN").mkdir(parents=True)
            (locale_root / "en-US").mkdir(parents=True)
            manifest = {
                "locales": [
                    {"id": "zh-CN", "name": "中文", "files": ["common.json"]},
                    {"id": "en-US", "name": "English", "files": ["common.json"]},
                ]
            }
            (locale_root / "locales.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            payload = {
                "strings": {"bad": "<b>bad</b>"},
                "plurals": {},
                "rich_text": {},
                "theme_rich_text": {},
            }
            for locale in ("zh-CN", "en-US"):
                (locale_root / locale / "common.json").write_text(
                    json.dumps(payload), encoding="utf-8"
                )
            with self.assertRaises(CatalogError):
                configure_i18n("zh-CN", root)


if __name__ == "__main__":
    unittest.main()
