from pathlib import Path
from types import SimpleNamespace

from app import main_window
from app.icon_resources import icon_exists
from ui.mod_completion.check_queue import configured_card_directory_roots


def test_mod_completion_keeps_existing_page_indexes_and_appends_new_page():
    source = Path(main_window.__file__).read_text(encoding="utf-8")

    assert main_window.MOD_UPGRADE_PAGE_INDEX == 7
    assert main_window.PLUGIN_MANAGER_PAGE_INDEX == 13
    assert main_window.MOD_COMPLETION_PAGE_INDEX == 14
    assert source.index("sidebar_layout.addWidget(self.btn_nav_koi_zipmod)") < source.index(
        "sidebar_layout.addWidget(self.btn_nav_mod_completion)"
    ) < source.index("sidebar_layout.addWidget(self.btn_nav_mod_upgrade)")
    assert source.index("self.content_stack.addWidget(self.tab_plugin_manager)") < source.index(
        "self.content_stack.addWidget(self.tab_mod_completion)"
    )
    assert icon_exists(":/icons/ModCompletion.svg")


def test_configured_card_roots_split_game_and_card_kind(tmp_path):
    kk_female = tmp_path / "kk-female"
    kk_male = tmp_path / "kk-male"
    kk_coordinate = tmp_path / "kk-coordinate"
    kk_scene = tmp_path / "kk-scene"
    kks_scene = tmp_path / "kks-scene"
    for path in (kk_female, kk_male, kk_coordinate, kk_scene, kks_scene):
        path.mkdir()
    owner = SimpleNamespace(
        koi_paths={
            "kk_female": str(kk_female),
            "kk_male": str(kk_male),
            "kk_coordinate": str(kk_coordinate),
            "kk_scene": str(kk_scene),
            "kks_scene": str(kks_scene),
        }
    )

    assert configured_card_directory_roots(owner, "kk", "character") == [
        kk_female,
        kk_male,
    ]
    assert configured_card_directory_roots(owner, "kk", "coordinate") == [
        kk_coordinate
    ]
    assert configured_card_directory_roots(owner, "kk", "scene") == [kk_scene]
    assert configured_card_directory_roots(owner, "kks", "scene") == [kks_scene]
    assert configured_card_directory_roots(owner, "kks", "character") == []


def test_internal_callers_use_mod_completion_public_api():
    root = Path(main_window.__file__).resolve().parents[1]
    browser_source = (
        root / "ui" / "resource_browser_v2" / "browser" / "actions.py"
    ).read_text(encoding="utf-8")
    import_source = (
        root / "ui" / "resource_browser_v2" / "operations" / "import_share.py"
    ).read_text(encoding="utf-8")

    assert "from ui.mod_completion import" in browser_source
    assert "open_mod_completion_page(owner)" in browser_source
    assert "from ui.mod_completion import create_mod_check_queue_worker" in import_source
