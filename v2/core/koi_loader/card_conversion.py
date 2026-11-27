from __future__ import annotations


from app.i18n import tr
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
            tr("report.to_text.text_6c8d33c6b8"),
            tr("report.to_text.text_d5c8002153", value1=self.source_label),
            tr("report.to_text.text_d5c5dc8633", value1=self.target_label),
            f"- Header：{self.source_header or tr("report.to_text.text_d9c32a4c3d")} -> {self.target_header or tr("report.to_text.text_329b024b33")}",
        ]
        if self.source_version or self.target_version:
            lines.append(tr("report.to_text.text_46b97878b4", value1=self.source_version or tr("report.to_text.text_d9c32a4c3d"), value2=self.target_version or tr("report.to_text.text_46b24ed86c")))
        if self.changes:
            lines.extend(["", tr("report.to_text.text_acc6a59a2e")])
            lines.extend(f"- {item}" for item in self.changes)
        if self.skipped:
            lines.extend(["", tr("report.to_text.text_f7ea30e901")])
            lines.extend(f"- {item}" for item in self.skipped)
        if self.warnings:
            lines.extend(["", tr("report.to_text.text_75faa0f2c6")])
            lines.extend(f"- {item}" for item in self.warnings)
        if self.blocked:
            lines.extend(["", tr("report.to_text.text_30409ebf3e")])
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
        raise SafeWriteError(tr("report.normalize_target_game.text_c93fd281c4", value1=target_game))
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
            report.warnings.append(tr("report.inspect_custom_coordinate.text_621a32bc3d", value1=exc))

    coordinate = card.blocks.get("Coordinate")
    if coordinate is not None and coordinate.raw:
        try:
            parsed_coordinate = parse_coordinate_block(coordinate.raw)
            if parsed_coordinate.warnings:
                report.warnings.extend(f"Coordinate：{item}" for item in parsed_coordinate.warnings)
            if parsed_coordinate.sets:
                report.skipped.append(
                    tr("report.inspect_custom_coordinate.text_64f8ffd848", value1=len(parsed_coordinate.sets))
                )
        except Exception as exc:
            report.warnings.append(tr("report.inspect_custom_coordinate.text_4fb2996845", value1=exc))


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
        report.blocked.append(tr("report.build_character_card_conversion_report.text_aeae081f1a", value1=report.target_label))
        return report
    if new_header == card.header:
        report.blocked.append(tr("report.build_character_card_conversion_report.text_8cefbc4cdb", value1=card.header))
        return report

    report.changes.append(tr("report.build_character_card_conversion_report.text_18ed6bbfea", value1=card.header, value2=new_header))
    if str(card.version or "") == source_param_version:
        report.changes.append(tr("report.build_character_card_conversion_report.text_63fd9daa54", value1=source_param_version, value2=target_param_version))
    else:
        report.skipped.append(tr("report.build_character_card_conversion_report.text_7707919e10", value1=card.version or tr("report.build_character_card_conversion_report.text_82ca4a6ba6")))

    block = card.blocks.get("Parameter")
    param = _parameter_dict(card)
    if block is None:
        report.warnings.append(tr("report.build_character_card_conversion_report.text_7f07cd1296"))
    else:
        if str(block.version or "") == source_param_version:
            report.changes.append(f"Parameter block version：{source_param_version} -> {target_param_version}")
        else:
            report.skipped.append(tr("report.build_character_card_conversion_report.text_9a6eb62116", value1=block.version or tr("report.build_character_card_conversion_report.text_82ca4a6ba6")))
        old_param_version = str(param.get("version", "") or "")
        if old_param_version == source_param_version:
            report.changes.append(f"Parameter.version：{source_param_version} -> {target_param_version}")
        elif old_param_version:
            report.skipped.append(tr("report.build_character_card_conversion_report.text_905cfe534f", value1=old_param_version))

    personality_id = coerce_personality_id(param.get("personality") or param.get("personalityId") or param.get("personalityID"))
    if personality_id is not None and not is_personality_id_allowed(personality_id, game=target, include_story_only=True):
        fallback = _KKS_ONLY_PERSONALITY_FALLBACK
        report.changes.append(
            tr("report.build_character_card_conversion_report.text_1778d77c8c", value1=personality_display(personality_id, game=source), value2=personality_display(fallback, game=target))
        )
        report.warnings.append(tr("report.build_character_card_conversion_report.text_5639ed40eb"))

    _normalised_attr, added_attr, removed_attr = _normalise_attribute_dict(param.get("attribute"), target)
    if added_attr or removed_attr:
        parts = []
        if added_attr:
            parts.append(tr("report.build_character_card_conversion_report.text_4908886d8d", value1=len(added_attr)))
        if removed_attr:
            parts.append(tr("report.build_character_card_conversion_report.text_cc5402b90c", value1=len(removed_attr)))
        report.changes.append(tr("report.build_character_card_conversion_report.text_990d629212", value1=report.target_label, value2='，'.join(parts)))

    if target == "kks":
        if "About" in card.blocks:
            report.skipped.append(tr("report.build_character_card_conversion_report.text_88618a09ca"))
        else:
            report.changes.append(tr("report.build_character_card_conversion_report.text_5629dac1d7"))
        if "interest" in param:
            report.skipped.append(tr("report.build_character_card_conversion_report.text_afe42236ad"))
        else:
            report.changes.append(tr("report.build_character_card_conversion_report.text_f823c7d848"))
    else:
        if "About" in card.blocks:
            report.changes.append(tr("report.build_character_card_conversion_report.text_d5d422f8b6"))
        if "interest" in param:
            report.changes.append(tr("report.build_character_card_conversion_report.text_eecfacdc50"))

    report.skipped.append(tr("report.build_character_card_conversion_report.text_c7e447be5a"))
    if target == "kk":
        report.warnings.append(tr("report.build_character_card_conversion_report.text_0df3943f6d"))
    else:
        report.warnings.append(tr("report.build_character_card_conversion_report.text_9b66d11353"))
    _inspect_custom_coordinate(card, report)
    plugin_report = build_plugin_compatibility_report(card, target)
    if plugin_report.has_plugins:
        report.changes.append(tr("report.build_character_card_conversion_report.text_4f896d5ec7", value1=len(plugin_report.source_keys)))
        report.warnings.extend(plugin_report.notes[:12])
        report.skipped.append(tr("report.build_character_card_conversion_report.text_3bb244c99e"))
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

    return list(report.changes + [tr("report.apply_character_card_game_conversion.text_20584602f1", value1=item) for item in report.warnings])


def inspect_character_card_game_conversion(source: str | Path, target_game: str) -> CharacterCardConversionReport:
    return build_character_card_conversion_report(KoiCharacterData.load(source), target_game)


def convert_character_card_game(
    source: str | Path,
    target_game: str,
    *,
    output_path: str | Path | None = None,
) -> SaveCharacterResult:
    card = KoiCharacterData.load(source)
    report = build_character_card_conversion_report(card, target_game)
    if not report.can_convert:
        raise SafeWriteError("；".join(report.blocked))
    apply_character_card_game_conversion(card, target_game)
    result = (
        card.save_as(output_path, verify=True)
        if output_path is not None
        else card.overwrite_with_backup(verify=True)
    )
    result.message = report.to_text()
    return result
