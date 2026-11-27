import base64
from pathlib import Path

import msgpack

from core.koi_loader.character_data import KoiBlock, KoiCharacterData
from core.koi_loader.dependency_reader import extract_zipmod_requirements_from_file
from core.koi_loader.mod_check_parser import parse_card_mod_check_data
from core.koi_loader.msgpack_selective import (
    find_msgpack_map_value_spans,
    iter_msgpack_map_entries,
    msgpack_value_end,
    unpack_msgpack_span,
)


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _write_card(path: Path) -> None:
    shader_records = msgpack.packb(
        [{"ShaderName": "KKUTS", "MaterialName": "body"}],
        use_bin_type=True,
    )
    resolve_info = msgpack.packb(
        {"ModID": "com.example.clothes", "Slot": 12, "CategoryNo": 105},
        use_bin_type=True,
    )
    kkex = {
        "com.bepis.sideloader.universalautoresolver": [
            "1",
            {"info": [resolve_info]},
        ],
        "com.deathweasel.bepinex.materialeditor": [
            "1",
            {"MaterialShaderList": shader_records},
        ],
    }
    kkex_raw = msgpack.packb(kkex, use_bin_type=True)
    card = KoiCharacterData()
    card.png_bytes = PNG_1X1
    card.header_bytes = b"KoiKatuChara"
    card.version_bytes = b"0.0.0"
    card.face_image = b"face"
    card.blocks["KKEx"] = KoiBlock("KKEx", "3", kkex_raw, kkex)
    card.blocks["LargeUnknown"] = KoiBlock(
        "LargeUnknown",
        "1",
        b"x" * (4 * 1024 * 1024),
        None,
    )
    card.original_order = ["KKEx", "LargeUnknown"]
    card.serialized_order = ["KKEx", "LargeUnknown"]
    path.write_bytes(card.to_bytes())


def test_combined_parser_reads_only_kkex_block_for_character_card(tmp_path, monkeypatch):
    card_path = tmp_path / "character.png"
    _write_card(card_path)

    def reject_full_read(_path):
        raise AssertionError("optimized parser must not call Path.read_bytes")

    monkeypatch.setattr(Path, "read_bytes", reject_full_read)
    requirements, shaders = parse_card_mod_check_data(
        card_path,
        use_structured_fallback=True,
        file_type="character",
    )

    assert [item.guid for item in requirements] == ["com.example.clothes"]
    assert requirements[0].category == "105"
    assert requirements[0].slot == "12"
    assert [item.shader_name for item in shaders] == ["KKUTS"]


def test_strict_file_fallback_finds_record_across_chunk_boundary(tmp_path):
    path = tmp_path / "legacy-card.bin"
    marker = b"ModID\x00com.example.legacy\x00Slot"
    path.write_bytes(b"x" * 1017 + marker + b"tail")

    requirements = extract_zipmod_requirements_from_file(
        path,
        chunk_size=1024,
        source="queue_modid",
    )

    assert [item.guid for item in requirements] == ["com.example.legacy"]


def test_selective_msgpack_skips_large_binary_and_finds_nested_value():
    packed = msgpack.packb(
        {
            "large": b"x" * (4 * 1024 * 1024),
            "nested": [1, {"Target": b"wanted"}],
            "float": 1.25,
        },
        use_bin_type=True,
    )

    assert msgpack_value_end(packed) == len(packed)
    assert [str(key) for key, _start, _end in iter_msgpack_map_entries(packed)] == [
        "large",
        "nested",
        "float",
    ]
    spans = find_msgpack_map_value_spans(packed, "target")
    assert len(spans) == 1
    assert unpack_msgpack_span(packed, *spans[0]) == b"wanted"
