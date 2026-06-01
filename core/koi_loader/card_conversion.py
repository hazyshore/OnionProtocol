from __future__ import annotations

from pathlib import Path

from .character_data import KoiCharacterData, SaveCharacterResult
from .errors import SafeWriteError
from .personality import normalize_game_key


def apply_character_card_game_conversion(card: KoiCharacterData, target_game: str) -> list[str]:
    """Apply the lightweight KK/KKS character-card compatibility conversion."""
    target = str(target_game or "").strip().lower()
    if target not in {"kk", "kks"}:
        raise SafeWriteError(f"不支持的目标游戏类型：{target_game}")

    changes: list[str] = []
    old_header = card.header
    if target == "kk":
        new_header = old_header.replace("KoiKatuCharaSun", "KoiKatuChara")
        target_param_version = "0.0.5"
        source_param_version = "0.0.6"
        label = "KK"
    else:
        new_header = old_header
        for marker in ("KoiKatuCharaSP", "KoiKatuCharaS", "KoiKatuChara"):
            if marker in new_header:
                new_header = new_header.replace(marker, "KoiKatuCharaSun", 1)
                break
        target_param_version = "0.0.6"
        source_param_version = "0.0.5"
        label = "KKS"

    if new_header == old_header and normalize_game_key(header=old_header) == target:
        raise SafeWriteError(f"当前角色卡已经识别为 {label} 角色卡。")
    if new_header == old_header:
        raise SafeWriteError(f"无法在 Header 中定位可转换的 KK/KKS 角色卡标记：{old_header}")

    card.header_bytes = new_header.encode("utf-8")
    changes.append(f"Header：{old_header} -> {new_header}")

    block = card.blocks.get("Parameter")
    if block is not None:
        if str(block.version or "") == source_param_version:
            block.version = target_param_version
            changes.append(f"Parameter block version：{source_param_version} -> {target_param_version}")
        if isinstance(block.data, dict):
            old_value = str(block.data.get("version", "") or "")
            if old_value == source_param_version:
                block.data["version"] = target_param_version
                block.changed = True
                changes.append(f"Parameter.version：{source_param_version} -> {target_param_version}")

    return changes


def convert_character_card_game(source: str | Path, target_game: str) -> SaveCharacterResult:
    card = KoiCharacterData.load(source)
    changes = apply_character_card_game_conversion(card, target_game)
    result = card.overwrite_with_backup(verify=True)
    result.message = "\n".join(changes)
    return result
