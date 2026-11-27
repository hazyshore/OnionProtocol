import time

from core.koi_loader.mod_check_cache import (
    MOD_CHECK_CARD_CACHE_VERSION,
    ModCheckCardCacheRecord,
    load_mod_check_card_cache_many,
    write_mod_check_card_cache,
)
from core.koi_loader.models import MaterialShaderRequirement, ModRequirement
from core.koi_loader.zipmod_cache import _path_key


def test_mod_check_cache_round_trip_and_file_change_invalidation(tmp_path):
    card = tmp_path / "card.png"
    cache = tmp_path / "cache.sqlite3"
    card.write_bytes(b"card")
    stat = card.stat()
    record = ModCheckCardCacheRecord(
        path=str(card.resolve()),
        path_key=_path_key(card),
        file_size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        file_type="character",
        parser_version=MOD_CHECK_CARD_CACHE_VERSION,
        requirements=[ModRequirement("com.example.cached", source="uar_modid")],
        shader_requirements=[MaterialShaderRequirement("KKUTS")],
        updated_at=time.time(),
    )

    write_mod_check_card_cache([record], cache_path=cache)
    loaded = load_mod_check_card_cache_many(
        [(card, "character")],
        cache_path=cache,
    )

    assert [item.guid for item in loaded[_path_key(card)].requirements] == [
        "com.example.cached"
    ]
    assert [
        item.shader_name for item in loaded[_path_key(card)].shader_requirements
    ] == ["KKUTS"]

    card.write_bytes(b"changed")
    assert load_mod_check_card_cache_many(
        [(card, "character")],
        cache_path=cache,
    ) == {}
