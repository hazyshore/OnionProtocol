from core.koi_loader.card_conversion import (
    apply_character_card_game_conversion,
    build_character_card_conversion_report,
)
from core.koi_loader.character_data import KoiBlock, KoiCharacterData
from core.koi_loader.errors import SafeWriteError
from core.koi_loader.game_profiles import detect_profile_from_header
from core.koi_loader.plugin_compat import build_plugin_compatibility_report


def _card(header: str, *, version: str = "0.0.6", parameter_version: str = "0.0.6", personality: int = 0):
    card = KoiCharacterData()
    card.header_bytes = header.encode("utf-8")
    card.version_bytes = version.encode("utf-8")
    card.blocks["Parameter"] = KoiBlock(
        name="Parameter",
        version=parameter_version,
        raw=b"",
        data={"version": parameter_version, "personality": personality},
    )
    card.original_order = ["Parameter"]
    card.serialized_order = ["Parameter"]
    return card


def _kk_attribute():
    return {
        "hinnyo": False,
        "harapeko": True,
        "donkan": False,
        "choroi": False,
        "bitch": False,
        "mutturi": True,
        "dokusyo": False,
        "ongaku": True,
        "kappatu": False,
        "ukemi": True,
        "friendly": False,
        "kireizuki": True,
        "taida": False,
        "sinsyutu": False,
        "hitori": False,
        "undo": False,
        "majime": True,
        "likeGirls": False,
        "ExtendedSaveData": None,
    }


def _kks_card_with_about_and_interest():
    card = _card("KoiKatuCharaSun", personality=11)
    card.blocks["Parameter"].data["interest"] = {"answer": [-1, -1], "ExtendedSaveData": None}
    card.blocks["About"] = KoiBlock(
        name="About",
        version="0.0.0",
        raw=b"",
        data={
            "version": "0.0.0",
            "language": 0,
            "userID": "user",
            "dataID": "data",
            "ExtendedSaveData": None,
        },
    )
    card.original_order.append("About")
    card.serialized_order.append("About")
    return card


def _kk_card_with_plugins():
    card = _card("KoiKatuChara", version="0.0.5", parameter_version="0.0.5")
    card.blocks["KKEx"] = KoiBlock(
        name="KKEx",
        version="3",
        raw=b"",
        data={
            "KKABMPlugin.ABMData": {},
            "com.bepis.sideloader.universalautoresolver": {},
            "PluginListTool": {},
            "orange.spork.advikplugin": {},
            "unknown.plugin.example": {},
        },
    )
    card.original_order.insert(0, "KKEx")
    card.serialized_order.insert(0, "KKEx")
    return card


def test_kks_to_kk_report_flags_personality_downgrade():
    card = _card("KoiKatuCharaSun", personality=39)

    report = build_character_card_conversion_report(card, "kk")

    assert report.can_convert
    assert report.target_header == "KoiKatuChara"
    assert any("性格 ID" in item for item in report.changes)
    assert any("目标游戏不支持原性格 ID" in item for item in report.warnings)


def test_kks_to_kk_conversion_updates_header_versions_and_personality():
    card = _card("KoiKatuCharaSun", personality=39)

    changes = apply_character_card_game_conversion(card, "kk")

    param = card.blocks["Parameter"]
    assert card.header == "KoiKatuChara"
    assert card.version == "0.0.5"
    assert param.version == "0.0.5"
    assert param.data["version"] == "0.0.5"
    assert param.data["personality"] == 0
    assert param.changed
    assert any("性格 ID" in item for item in changes)


def test_kk_to_kks_report_upgrades_markers_without_resource_claims():
    card = _card("KoiKatuChara", version="0.0.5", parameter_version="0.0.5")
    card.blocks["Parameter"].data["attribute"] = _kk_attribute()

    report = build_character_card_conversion_report(card, "kks")

    assert report.can_convert
    assert report.target_header == "KoiKatuCharaSun"
    assert any("Header 标记" in item for item in report.changes)
    assert any("Parameter.attribute" in item for item in report.changes)
    assert any("About block" in item for item in report.changes)
    assert any("Parameter.interest" in item for item in report.changes)
    assert any("Sunshine 专用内容" in item or "不变" in item for item in report.warnings)
    assert any("Mod/插件依赖" in item for item in report.skipped)


def test_conversion_report_includes_plugin_compatibility_notes():
    card = _kk_card_with_plugins()

    report = build_character_card_conversion_report(card, "kks")

    assert any("KKEx 插件键" in item for item in report.changes)
    assert any("PluginListTool" in item for item in report.warnings)
    assert any("unknown.plugin.example" in item for item in report.warnings)
    assert any("KKEx 插件数据" in item for item in report.skipped)


def test_plugin_compatibility_report_classifies_keys():
    card = _kk_card_with_plugins()

    report = build_plugin_compatibility_report(card, "kks")

    assert report.has_plugins
    assert "KKABMPlugin.ABMData" in report.shared_keys
    assert "PluginListTool" in report.source_specific_keys
    assert "orange.spork.advikplugin" in report.source_specific_keys
    assert "unknown.plugin.example" in report.unknown_keys
    assert report.risk_count == 3


def test_kk_to_kks_conversion_adds_minimal_about_and_interest():
    card = _card("KoiKatuChara", version="0.0.5", parameter_version="0.0.5")
    card.blocks["Parameter"].data["attribute"] = _kk_attribute()

    apply_character_card_game_conversion(card, "kks")

    param = card.blocks["Parameter"]
    about = card.blocks["About"]
    assert card.header == "KoiKatuCharaSun"
    assert param.data["interest"] == {"answer": [-1, -1], "ExtendedSaveData": None}
    assert "taida" not in param.data["attribute"]
    assert "donkan" not in param.data["attribute"]
    assert param.data["attribute"]["harapeko"] is True
    assert param.data["attribute"]["mutturi"] is True
    for key in ("okute", "active", "info", "love", "talk", "nakama", "nonbiri", "lonely"):
        assert key in param.data["attribute"]
        assert param.data["attribute"][key] is False
    assert param.changed
    assert about.version == "0.0.0"
    assert about.changed
    assert about.data["version"] == "0.0.0"
    assert about.data["language"] == 0
    assert about.data["ExtendedSaveData"] is None
    assert about.data["userID"]
    assert about.data["dataID"]
    assert "About" in card.original_order
    assert "About" in card.serialized_order


def test_kks_to_kk_conversion_removes_about_and_interest():
    card = _kks_card_with_about_and_interest()
    card.blocks["Parameter"].data["attribute"] = {
        **_kk_attribute(),
        "okute": False,
        "active": True,
        "info": False,
        "love": False,
        "talk": False,
        "nakama": False,
        "nonbiri": False,
        "lonely": False,
    }

    apply_character_card_game_conversion(card, "kk")

    assert card.header == "KoiKatuChara"
    assert "interest" not in card.blocks["Parameter"].data
    assert "active" not in card.blocks["Parameter"].data["attribute"]
    assert "okute" not in card.blocks["Parameter"].data["attribute"]
    assert card.blocks["Parameter"].data["attribute"]["harapeko"] is True
    assert card.blocks["Parameter"].changed
    assert "About" not in card.blocks
    assert "About" not in card.original_order
    assert "About" not in card.serialized_order


def test_conversion_blocks_same_target():
    card = _card("KoiKatuChara", version="0.0.5", parameter_version="0.0.5")

    report = build_character_card_conversion_report(card, "kk")

    assert not report.can_convert
    assert report.blocked
    try:
        apply_character_card_game_conversion(card, "kk")
    except SafeWriteError as exc:
        assert "已经识别" in str(exc)
    else:
        raise AssertionError("expected SafeWriteError")


def test_profile_detection_prefers_longer_sunshine_marker():
    profile = detect_profile_from_header("【KoiKatuCharaSun】")

    assert profile.key == "kks"
