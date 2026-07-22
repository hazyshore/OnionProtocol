import base64

import msgpack
import pytest

from core.koi_loader.character_data import KoiBlock, KoiCharacterData
from core.koi_loader.errors import SafeWriteError
from core.koi_loader.kkex_data import (
    MaterialTextureReplacement,
    analyze_kkex,
    apply_material_texture_replacements,
    detect_image_format,
)


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _card(*, risky: bool = False, wrapper: str = "list") -> KoiCharacterData:
    texture_dict = msgpack.packb({"body": PNG_1X1, "mask": PNG_1X1}, use_bin_type=True)
    usage = msgpack.packb([{"TexID": "body"}, {"TexID": "body"}, {"TexID": "mask"}], use_bin_type=True)
    material = {"TextureDictionary": texture_dict, "MaterialTexturePropertyList": usage}
    material_value = ["1.0", material] if wrapper == "list" else {"version": "1.0", "data": material}
    kkex = {
        "com.deathweasel.bepinex.materialeditor": material_value,
        "com.bepis.sideloader.universalautoresolver": ["1", {"info": [msgpack.packb({"ModID": "mod.a", "Slot": "body"}, use_bin_type=True)]}],
        "MigrationHelper": ["1", {"Info": msgpack.packb({"mod.a": "2.0"}, use_bin_type=True)}],
    }
    if risky:
        kkex["KSOX"] = ["1", {"embedded": PNG_1X1}]
    card = KoiCharacterData()
    card.png_bytes = PNG_1X1
    card.header_bytes = b"KoiKatuChara"
    card.version_bytes = b"0.0.0"
    card.face_image = PNG_1X1
    raw = msgpack.packb(kkex, use_bin_type=True)
    card.blocks["KKEx"] = KoiBlock("KKEx", "3", raw, kkex)
    card.blocks["Unknown"] = KoiBlock("Unknown", "1", b"opaque", None)
    card.original_order = ["KKEx", "Unknown"]
    card.serialized_order = ["KKEx", "Unknown"]
    return card


def test_analyze_kkex_decodes_plugins_material_textures_and_refs():
    analysis = analyze_kkex(_card())

    assert len(analysis.plugins) == 3
    assert len(analysis.textures) == 2
    assert analysis.textures[0].usage_count in {1, 2}
    assert analysis.uar_entries[0]["ModID"] == "mod.a"
    assert analysis.migration_mods[0]["version"] == "2.0"
    assert analysis.embedded_images


def test_analyze_kkex_accepts_dictionary_plugin_wrapper():
    analysis = analyze_kkex(_card(wrapper="dict"))
    assert analysis.material_editor_present
    assert {item.tex_id_text for item in analysis.textures} == {"body", "mask"}


def test_apply_replacement_marks_only_kkex_and_round_trips():
    card = _card()
    report = apply_material_texture_replacements(
        card,
        [MaterialTextureReplacement("body", PNG_1X1, PNG_1X1)],
    )

    assert report.replaced[0]["tex_id"] == "body"
    assert card.blocks["KKEx"].changed
    assert not card.blocks["Unknown"].changed
    assert card.blocks["Unknown"].raw == b"opaque"


def test_risky_plugin_reference_blocks_replacement():
    with pytest.raises(SafeWriteError):
        apply_material_texture_replacements(
            _card(risky=True),
            [MaterialTextureReplacement("body", PNG_1X1, PNG_1X1)],
        )


def test_invalid_format_is_not_replaceable():
    assert detect_image_format(b"not an image") == "BIN"
    with pytest.raises(SafeWriteError):
        apply_material_texture_replacements(
            _card(),
            [MaterialTextureReplacement("body", b"not an image", PNG_1X1)],
        )
