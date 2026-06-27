from types import SimpleNamespace
from unittest.mock import patch

from ui.resource_browser_v2 import shared


def test_selected_game_prefers_only_configured_kks_mods_when_card_is_ambiguous():
    page = SimpleNamespace(
        koi_manage_current_game="kk",
        koi_paths={"kk_mods": "", "kks_mods": r"D:\KKS\mods"},
    )

    with (
        patch.object(shared, "_game_from_card_marker", return_value=""),
        patch.object(shared, "_game_from_configured_path", return_value=""),
    ):
        assert shared._selected_game(page, path=r"D:\scene_cards\example.png") == "kks"

    assert page.koi_manage_current_game == "kks"
