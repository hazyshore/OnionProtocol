from types import SimpleNamespace

from ui.pages.settings_page import (
    _settings_path_link,
    _settings_summary_html,
    open_settings_path_link,
)


def test_settings_path_link_registers_target_and_escapes_display_text():
    owner = SimpleNamespace(
        _settings_path_link_targets={},
        current_theme={"card_body_text": "#6b7280"},
    )

    rendered = _settings_path_link(owner, r"D:\Cards & Scenes", "场景目录")

    assert rendered == (
        '<a href="settings-path-0" '
        'style="color: #6b7280; text-decoration: underline;">'
        "D:\\Cards &amp; Scenes</a>"
    )
    assert owner._settings_path_link_targets == {
        "settings-path-0": (r"D:\Cards & Scenes", "场景目录")
    }


def test_open_settings_path_link_delegates_to_main_window_explorer_helper():
    opened = []
    owner = SimpleNamespace(
        _settings_path_link_targets={"settings-path-0": (r"D:\Cards", "卡片目录")},
        open_path_in_explorer=lambda path, label: opened.append((path, label)),
    )

    open_settings_path_link(owner, "settings-path-0")

    assert opened == [(r"D:\Cards", "卡片目录")]


def test_settings_summary_html_preserves_indentation_and_line_breaks():
    assert _settings_summary_html(["KK：已找到", "  - Mods：已找到 | D:\\Cards"]) == (
        "KK：已找到<br/>&nbsp;&nbsp;- Mods：已找到 | D:\\Cards"
    )
