import base64
import binascii
import struct
import zlib

import msgpack
import pytest

from core.koi_loader.character_data import KoiBlock, KoiCharacterData
from core.koi_loader.errors import SafeWriteError
from core.koi_loader.kkex_data import (
    KSOXTextureReplacement,
    MaterialTextureReplacement,
    analyze_kkex,
    apply_kkex_texture_replacements,
    apply_ksox_texture_replacements,
    apply_material_texture_replacements,
    detect_image_format,
)


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _png_rgba(r: int, g: int, b: int, a: int = 255) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes((0, r, g, b, a)))) + chunk(b"IEND", b"")


PNG_ALT = _png_rgba(30, 180, 220)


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


def _card_with_ksox(version: int = 2) -> KoiCharacterData:
    card = _card()
    kkex = card.blocks["KKEx"].data
    if version == 2:
        lookup = msgpack.packb({0: {8: 7830, 10: 9088}, 1: {10: 9088}}, use_bin_type=True)
        kkex["KSOX"] = [2, {"_TextureID_7830": PNG_1X1, "_TextureID_9088": PNG_ALT, "Lookup": lookup}]
    else:
        kkex["KSOX"] = [1, {"EyeOver": PNG_ALT, "EyeUnder": b"", "BodyOver": b""}]
    card.blocks["KKEx"].raw = msgpack.packb(kkex, use_bin_type=True)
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


def test_analyze_ksox_v2_textures_and_lookup_usage():
    analysis = analyze_kkex(_card_with_ksox())

    assert analysis.ksox_present
    assert {item.texture_key for item in analysis.ksox_textures} == {"_TextureID_7830", "_TextureID_9088"}
    eye = next(item for item in analysis.ksox_textures if item.tex_id == 9088)
    assert eye.usage_count == 2
    assert eye.replaceable
    assert eye.image_format == "PNG"


def test_apply_ksox_v2_replacement_preserves_lookup_material_and_unknown_block():
    card = _card_with_ksox()
    ksox = card.blocks["KKEx"].data["KSOX"][1]
    original_lookup = ksox["Lookup"]
    original_material = card.blocks["KKEx"].data["com.deathweasel.bepinex.materialeditor"]

    report = apply_ksox_texture_replacements(
        card,
        [KSOXTextureReplacement("_TextureID_9088", PNG_1X1, PNG_ALT)],
    )

    assert report.replaced[0]["plugin"] == "KSOX"
    assert ksox["_TextureID_9088"] == PNG_1X1
    assert ksox["Lookup"] == original_lookup
    assert card.blocks["KKEx"].data["com.deathweasel.bepinex.materialeditor"] == original_material
    assert card.blocks["KKEx"].changed
    assert card.blocks["Unknown"].raw == b"opaque"
    reparsed = msgpack.unpackb(card.blocks["KKEx"].to_bytes(), raw=False, strict_map_key=False)
    assert reparsed["KSOX"][1]["_TextureID_9088"] == PNG_1X1


def test_apply_ksox_v1_named_eye_slot():
    card = _card_with_ksox(version=1)
    apply_kkex_texture_replacements(
        card,
        [KSOXTextureReplacement("EyeOver", PNG_1X1, PNG_ALT)],
    )
    assert card.blocks["KKEx"].data["KSOX"][1]["EyeOver"] == PNG_1X1


def test_ksox_replacement_rejects_stale_original_data():
    with pytest.raises(SafeWriteError):
        apply_ksox_texture_replacements(
            _card_with_ksox(),
            [KSOXTextureReplacement("_TextureID_9088", PNG_1X1, b"stale")],
        )


def test_combined_texture_write_rolls_back_if_one_plugin_replacement_fails():
    card = _card_with_ksox()
    before = msgpack.packb(card.blocks["KKEx"].data, use_bin_type=True)
    with pytest.raises(SafeWriteError):
        apply_kkex_texture_replacements(
            card,
            [
                MaterialTextureReplacement("body", PNG_ALT, PNG_1X1),
                KSOXTextureReplacement("_TextureID_missing", PNG_1X1, PNG_ALT),
            ],
        )
    assert msgpack.packb(card.blocks["KKEx"].data, use_bin_type=True) == before
    assert not card.blocks["KKEx"].changed
