from __future__ import annotations

from pathlib import Path

from core.koi_loader.character_data import load_character_edit_info_fast


def index_item_missing_personality(data: dict) -> bool:
    return (
        str(data.get("file_type", "") or "").strip().lower() == "character"
        and (
            not (str(data.get("personality_name", "") or "").strip() or str(data.get("personality", "") or "").strip())
            or data.get("personality_id") is None
        )
    )


def apply_fast_character_personality(data: dict, path: str | Path) -> bool:
    if not index_item_missing_personality(data):
        return False
    try:
        edit = load_character_edit_info_fast(path)
    except Exception:
        return False
    if edit.display_name and not str(data.get("name", "") or "").strip():
        data["name"] = edit.display_name
    if edit.nickname and not str(data.get("nickname", "") or "").strip():
        data["nickname"] = edit.nickname
    personality = edit.personality_name or edit.personality
    if personality:
        data["personality"] = personality
    if edit.personality_id is not None:
        data["personality_id"] = edit.personality_id
    if edit.personality_name:
        data["personality_name"] = edit.personality_name
    return not index_item_missing_personality(data)
