from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import uuid
from typing import Any

from .character_data import KoiBlock, KoiCharacterData, SaveCharacterResult
from .errors import SafeWriteError
from .personality import (
    coerce_personality_id,
    game_label,
    is_personality_id_allowed,
    normalize_game_key,
    personality_display,
)
from .plugin_compat import build_plugin_compatibility_report


@dataclass
class CharacterCardConversionReport:
    source_game: str
    target_game: str
    source_label: str
    target_label: str
    source_header: str
    target_header: str = ""
    source_version: str = ""
    target_version: str = ""
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)

    @property
    def can_convert(self) -> bool:
        return not self.blocked

    def to_text(self) -> str:
        lines = [
            "KK/KKS 转换说明：",
            f"- 当前类型：{self.source_label}",
            f"- 目标类型：{self.target_label}",
            f"- Header：{self.source_header or '未知'} -> {self.target_header or '无法确定'}",
        ]
        if self.source_version or self.target_version:
            lines.append(f"- 卡片版本：{self.source_version or '未知'} -> {self.target_version or '不变'}")
        if self.changes:
            lines.extend(["", "会处理："])
            lines.extend(f"- {item}" for item in self.changes)
        if self.skipped:
            lines.extend(["", "保留："])
            lines.extend(f"- {item}" for item in self.skipped)
        if self.warnings:
            lines.extend(["", "兼容说明："])
            lines.extend(f"- {item}" for item in self.warnings)
        if self.blocked:
            lines.extend(["", "无法转换："])
            lines.extend(f"- {item}" for item in self.blocked)
        return "\n".join(lines)


_PARAMETER_VERSION_BY_GAME = {"kk": "0.0.5", "kks": "0.0.6"}
_KKS_ONLY_PERSONALITY_FALLBACK = 0
_KK_ATTRIBUTE_KEYS = (
    "hinnyo",
    "harapeko",
    "donkan",
    "choroi",
    "bitch",
    "mutturi",
    "dokusyo",
    "ongaku",
    "kappatu",
    "ukemi",
    "friendly",
    "kireizuki",
    "taida",
    "sinsyutu",
    "hitori",
    "undo",
    "majime",
    "likeGirls",
    "ExtendedSaveData",
)
_KKS_ATTRIBUTE_KEYS = (
    "harapeko",
    "choroi",
    "dokusyo",
    "ongaku",
    "okute",
    "friendly",
    "kireizuki",
    "sinsyutu",
    "hitori",
    "active",
    "majime",
    "info",
    "love",
    "talk",
    "nakama",
    "nonbiri",
    "hinnyo",
    "likeGirls",
    "bitch",
    "mutturi",
    "lonely",
    "ukemi",
    "undo",
    "ExtendedSaveData",
)


def _normalize_target_game(target_game: str) -> str:
    target = str(target_game or "").strip().lower()
    if target in {"sun", "sunshine", "koikatsu sunshine", "koikatu sunshine"}:
        target = "kks"
    if target in {"koikatsu", "koikatu"}:
        target = "kk"
    if target not in {"kk", "kks"}:
        raise SafeWriteError(f"不支持的目标游戏类型：{target_game}")
    return target


def _target_header(old_header: str, target: str) -> str:
    if target == "kk":
        return old_header.replace("KoiKatuCharaSun", "KoiKatuChara", 1)
    new_header = old_header
    for marker in ("KoiKatuCharaSP", "KoiKatuCharaS", "KoiKatuChara"):
        if marker in new_header:
            return new_header.replace(marker, "KoiKatuCharaSun", 1)
    return new_header


def _parameter_dict(card: KoiCharacterData) -> dict[str, Any]:
    block = card.blocks.get("Parameter")
    if block is None or not isinstance(block.data, dict):
        return {}
    return block.data


def _stable_uuid_text(card: KoiCharacterData, *, salt: str) -> str:
    seed = "|".join(
        [
            str(card.header or ""),
            str(card.version or ""),
            str(card.product_no or 0),
            str(getattr(card, "source_path", "") or ""),
            salt,
        ]
    )
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _default_about_data(card: KoiCharacterData) -> dict[str, Any]:
    return {
        "version": "0.0.0",
        "language": 0,
        "userID": _stable_uuid_text(card, salt="about-user"),
        "dataID": _stable_uuid_text(card, salt="about-data"),
        "ExtendedSaveData": None,
    }


def _default_interest_data() -> dict[str, Any]:
    return {
        "answer": [-1, -1],
        "ExtendedSaveData": None,
    }


def _attribute_keys_for_game(game: str) -> tuple[str, ...]:
    return _KKS_ATTRIBUTE_KEYS if game == "kks" else _KK_ATTRIBUTE_KEYS


def _normalise_attribute_dict(attribute: Any, target_game: str) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    if not isinstance(attribute, dict):
        return None, [], []
    target_keys = _attribute_keys_for_game(target_game)
    target_set = set(target_keys)
    added = [key for key in target_keys if key not in attribute]
    removed = [key for key in attribute.keys() if key not in target_set]
    normalised: dict[str, Any] = {}
    for key in target_keys:
        if key == "ExtendedSaveData":
            normalised[key] = attribute.get(key, None)
        else:
            normalised[key] = bool(attribute.get(key, False))
    return normalised, added, removed


def _set_block(card: KoiCharacterData, name: str, *, version: str, data: Any) -> KoiBlock:
    block = KoiBlock(name=name, version=version, raw=b"", data=data, changed=True)
    card.blocks[name] = block
    if name not in card.original_order:
        card.original_order.append(name)
    if name not in card.serialized_order:
        card.serialized_order.append(name)
    return block


def _remove_block(card: KoiCharacterData, name: str) -> bool:
    existed = name in card.blocks
    card.blocks.pop(name, None)
    if name in card.original_order:
        card.original_order = [item for item in card.original_order if item != name]
    if name in card.serialized_order:
        card.serialized_order = [item for item in card.serialized_order if item != name]
    return existed


def _inspect_custom_coordinate(card: KoiCharacterData, report: CharacterCardConversionReport) -> None:
    try:
        from .custom_coordinate_parser import parse_coordinate_block, parse_custom_block
    except Exception:
        return

    custom = card.blocks.get("Custom")
    if custom is not None and custom.raw:
        try:
            parsed_custom = parse_custom_block(custom.raw)
            if parsed_custom.warnings:
                report.warnings.extend(f"Custom：{item}" for item in parsed_custom.warnings)
            if parsed_custom.hair.warnings:
                report.warnings.extend(f"Custom.hair：{item}" for item in parsed_custom.hair.warnings)
        except Exception as exc:
            report.warnings.append(f"Custom 块未能读取详情，转换时保留原数据：{exc}")

    coordinate = card.blocks.get("Coordinate")
    if coordinate is not None and coordinate.raw:
        try:
            parsed_coordinate = parse_coordinate_block(coordinate.raw)
            if parsed_coordinate.warnings:
                report.warnings.extend(f"Coordinate：{item}" for item in parsed_coordinate.warnings)
            if parsed_coordinate.sets:
                report.skipped.append(
                    f"Coordinate 服装/饰品 ID 不变（检测到 {len(parsed_coordinate.sets)} 套坐标）。"
                )
        except Exception as exc:
            report.warnings.append(f"Coordinate 块未能读取详情，转换时保留原数据：{exc}")


def build_character_card_conversion_report(card: KoiCharacterData, target_game: str) -> CharacterCardConversionReport:
    target = _normalize_target_game(target_game)
    source = normalize_game_key(header=card.header)
    target_param_version = _PARAMETER_VERSION_BY_GAME[target]
    source_param_version = _PARAMETER_VERSION_BY_GAME.get(source, "")
    new_header = _target_header(card.header, target)
    new_version = target_param_version if str(card.version or "") == source_param_version else str(card.version or "")
    report = CharacterCardConversionReport(
        source_game=source,
        target_game=target,
        source_label=game_label(game=source),
        target_label=game_label(game=target),
        source_header=card.header,
        target_header=new_header,
        source_version=str(card.version or ""),
        target_version=new_version,
    )

    if source == target and new_header == card.header:
        report.blocked.append(f"当前角色卡已经识别为 {report.target_label}。")
        return report
    if new_header == card.header:
        report.blocked.append(f"无法在 Header 中定位可转换的 KK/KKS 角色卡标记：{card.header}")
        return report

    report.changes.append(f"Header 标记：{card.header} -> {new_header}")
    if str(card.version or "") == source_param_version:
        report.changes.append(f"卡片版本：{source_param_version} -> {target_param_version}")
    else:
        report.skipped.append(f"卡片版本不变：{card.version or '空'}。")

    block = card.blocks.get("Parameter")
    param = _parameter_dict(card)
    if block is None:
        report.warnings.append("未找到 Parameter block；只能修改外层 Header，角色基础参数不会调整。")
    else:
        if str(block.version or "") == source_param_version:
            report.changes.append(f"Parameter block version：{source_param_version} -> {target_param_version}")
        else:
            report.skipped.append(f"Parameter block version 保持 {block.version or '空'}。")
        old_param_version = str(param.get("version", "") or "")
        if old_param_version == source_param_version:
            report.changes.append(f"Parameter.version：{source_param_version} -> {target_param_version}")
        elif old_param_version:
            report.skipped.append(f"Parameter.version 保持 {old_param_version}。")

    personality_id = coerce_personality_id(param.get("personality") or param.get("personalityId") or param.get("personalityID"))
    if personality_id is not None and not is_personality_id_allowed(personality_id, game=target, include_story_only=True):
        fallback = _KKS_ONLY_PERSONALITY_FALLBACK
        report.changes.append(
            "性格 ID："
            f"{personality_display(personality_id, game=source)} -> {personality_display(fallback, game=target)}"
        )
        report.warnings.append("目标游戏不支持原性格 ID，已准备降级到可读取的默认性格；语音/性格表现不会等价。")

    _normalised_attr, added_attr, removed_attr = _normalise_attribute_dict(param.get("attribute"), target)
    if added_attr or removed_attr:
        parts = []
        if added_attr:
            parts.append(f"写入 {len(added_attr)} 项")
        if removed_attr:
            parts.append(f"移除 {len(removed_attr)} 项")
        report.changes.append(f"Parameter.attribute：按 {report.target_label} 键集整理（{'，'.join(parts)}）。")

    if target == "kks":
        if "About" in card.blocks:
            report.skipped.append("About block 已存在，将保留。")
        else:
            report.changes.append("About block：写入 KKS About block。")
        if "interest" in param:
            report.skipped.append("Parameter.interest 已存在，将保留。")
        else:
            report.changes.append("Parameter.interest：写入 KKS interest 结构。")
    else:
        if "About" in card.blocks:
            report.changes.append("About block：移除 KKS 专属 About 元数据。")
        if "interest" in param:
            report.changes.append("Parameter.interest：移除 KKS 专属兴趣结构。")

    report.skipped.append("Mod/插件依赖、衣服/头发/饰品 ID、捏脸结构和贴图引用不变。")
    if target == "kk":
        report.warnings.append("KKS 独有资源、海岛少女性格、Sunshine DLC 或 KKS 专用插件数据在 KK 中可能无法正常显示。")
    else:
        report.warnings.append("KK 卡转到 KKS 后，Sunshine 专用内容以游戏加载结果为准。")
    _inspect_custom_coordinate(card, report)
    plugin_report = build_plugin_compatibility_report(card, target)
    if plugin_report.has_plugins:
        report.changes.append(f"KKEx 插件键：识别到 {len(plugin_report.source_keys)} 项。")
        report.warnings.extend(plugin_report.notes[:12])
        report.skipped.append("KKEx 插件数据保留原值。")
    return report


def apply_character_card_game_conversion(card: KoiCharacterData, target_game: str) -> list[str]:
    """Apply a conservative KK/KKS compatibility conversion."""
    report = build_character_card_conversion_report(card, target_game)
    if not report.can_convert:
        raise SafeWriteError("；".join(report.blocked))

    target = report.target_game
    source = report.source_game
    target_param_version = _PARAMETER_VERSION_BY_GAME[target]
    source_param_version = _PARAMETER_VERSION_BY_GAME.get(source, "")
    card.header_bytes = report.target_header.encode("utf-8")

    if str(card.version or "") == source_param_version:
        card.version_bytes = target_param_version.encode("utf-8")
    block = card.blocks.get("Parameter")
    if block is not None:
        if str(block.version or "") == source_param_version:
            block.version = target_param_version
        if isinstance(block.data, dict):
            old_value = str(block.data.get("version", "") or "")
            if old_value == source_param_version:
                block.data["version"] = target_param_version
                block.changed = True
            personality_key = None
            for key in ("personality", "personalityId", "personalityID"):
                if key in block.data:
                    personality_key = key
                    break
            if personality_key is not None:
                personality_id = coerce_personality_id(block.data.get(personality_key))
                if personality_id is not None and not is_personality_id_allowed(personality_id, game=target, include_story_only=True):
                    block.data[personality_key] = _KKS_ONLY_PERSONALITY_FALLBACK
                    block.changed = True
            normalised_attr, _added_attr, _removed_attr = _normalise_attribute_dict(block.data.get("attribute"), target)
            if normalised_attr is not None and normalised_attr != block.data.get("attribute"):
                block.data["attribute"] = normalised_attr
                block.changed = True
        if target == "kks":
            if "interest" not in block.data:
                block.data["interest"] = _default_interest_data()
                block.changed = True
        else:
            if "interest" in block.data:
                block.data.pop("interest", None)
                block.changed = True

    if target == "kks":
        if "About" not in card.blocks:
            _set_block(card, "About", version="0.0.0", data=_default_about_data(card))
    else:
        _remove_block(card, "About")

    return list(report.changes + [f"提示：{item}" for item in report.warnings])


def inspect_character_card_game_conversion(source: str | Path, target_game: str) -> CharacterCardConversionReport:
    return build_character_card_conversion_report(KoiCharacterData.load(source), target_game)


def convert_character_card_game(source: str | Path, target_game: str) -> SaveCharacterResult:
    card = KoiCharacterData.load(source)
    report = build_character_card_conversion_report(card, target_game)
    if not report.can_convert:
        raise SafeWriteError("；".join(report.blocked))
    apply_character_card_game_conversion(card, target_game)
    result = card.overwrite_with_backup(verify=True)
    result.message = report.to_text()
    return result
