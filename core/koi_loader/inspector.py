from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

from .character_data import (
    ANSWER_FIELDS,
    ATTRIBUTE_FIELDS,
    BLOOD_TYPE_OPTIONS,
    CLUB_ACTIVITY_OPTIONS,
    DENIAL_FIELDS,
    SKIN_EFFECT_FIELDS,
    WEAK_POINT_OPTIONS,
    KoiCharacterData,
    KoiCharacterEditInfo,
)
from .personality import coerce_personality_id, personality_display

_MAX_STRING = 500
_MAX_BYTES_PREVIEW = 48
_MAX_ITEMS = 80
_MAX_DEPTH = 7


def _safe_json_value(value: Any, *, depth: int = 0) -> Any:
    """Convert msgpack/Python data to a UI/export friendly JSON value.

    The inspector is intentionally conservative: large binary blobs are summarized,
    nested structures are clipped, and unknown Python objects are represented with
    type/repr metadata rather than being stringified into noisy edit fields.
    """
    if depth > _MAX_DEPTH:
        return {"__truncated__": "max_depth"}
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > _MAX_STRING:
            return value[:_MAX_STRING] + f"…（截断，原长度 {len(value)}）"
        return value
    if isinstance(value, bytes):
        preview = value[:_MAX_BYTES_PREVIEW].hex(" ")
        result: Dict[str, Any] = {"__type__": "bytes", "length": len(value), "preview_hex": preview}
        try:
            text = value[:_MAX_BYTES_PREVIEW].decode("utf-8", errors="strict")
            if text and all(ch.isprintable() or ch.isspace() for ch in text):
                result["preview_text"] = text
        except Exception:
            pass
        return result
    if isinstance(value, dict):
        items = list(value.items())
        result: Dict[str, Any] = {}
        for idx, (key, item) in enumerate(items[:_MAX_ITEMS]):
            safe_key = str(key)
            if len(safe_key) > 160:
                safe_key = safe_key[:160] + "…"
            result[safe_key] = _safe_json_value(item, depth=depth + 1)
        if len(items) > _MAX_ITEMS:
            result["__truncated_items__"] = len(items) - _MAX_ITEMS
        return result
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        result = [_safe_json_value(item, depth=depth + 1) for item in seq[:_MAX_ITEMS]]
        if len(seq) > _MAX_ITEMS:
            result.append({"__truncated_items__": len(seq) - _MAX_ITEMS})
        return result
    return {"__type__": type(value).__name__, "repr": repr(value)[:_MAX_STRING]}


def character_block_overview(card: KoiCharacterData) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for name in card.original_order:
        block = card.blocks.get(name)
        if block is None:
            continue
        parsed_type = type(block.data).__name__ if block.data is not None else "raw"
        item_count = 0
        if isinstance(block.data, dict):
            item_count = len(block.data)
        elif isinstance(block.data, (list, tuple)):
            item_count = len(block.data)
        rows.append({
            "name": block.name,
            "version": block.version,
            "raw_size": len(block.raw),
            "parsed_type": parsed_type,
            "item_count": item_count,
            "parse_error": block.parse_error,
            "changed": block.changed,
        })
    return rows


def character_inspection_dict(card: KoiCharacterData) -> Dict[str, Any]:
    info = card.get_edit_info()
    blocks: Dict[str, Any] = {}
    for name in card.original_order:
        block = card.blocks.get(name)
        if block is None:
            continue
        blocks[name] = {
            "name": block.name,
            "version": block.version,
            "raw_size": len(block.raw),
            "can_pack": block.can_pack,
            "parse_error": block.parse_error,
            "data": _safe_json_value(block.data) if block.data is not None else {"__type__": "raw_bytes", "length": len(block.raw)},
        }
    return {
        "source_path": card.source_path,
        "product_no": card.product_no,
        "header": card.header,
        "version": card.version,
        "face_image_size": len(card.face_image),
        "png_size": len(card.png_bytes),
        "edit_summary": asdict(info),
        "block_overview": character_block_overview(card),
        "blocks": blocks,
        "warnings": list(card.warnings),
    }


def character_inspection_json(card: KoiCharacterData) -> str:
    return json.dumps(character_inspection_dict(card), ensure_ascii=False, indent=2)


def export_character_inspection_json(source: str | Path, target: str | Path) -> str:
    card = KoiCharacterData.load(source)
    text = character_inspection_json(card)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return str(target)


def _date_label(month: int, day: int) -> str:
    if month and day:
        return f"{month:02d}-{day:02d}"
    if month:
        return f"{month:02d}-??"
    if day:
        return f"??-{day:02d}"
    return "未设置"


def _option_label(options: tuple[tuple[int, str], ...], value: Any, fallback: str) -> str:
    try:
        int_value = int(value)
    except Exception:
        return "未读取"
    for option_value, label in options:
        if int(option_value) == int_value:
            return label
    return f"{fallback} {int_value}"


def _bool_label(value: Any) -> str:
    return "是" if bool(value) else "否"


def _append_bool_diffs(
    diffs: List[Dict[str, str]],
    *,
    prefix: str,
    old_values: dict[str, bool],
    new_values: Any,
    fields: tuple[tuple[str, str], ...],
) -> None:
    if not isinstance(new_values, dict):
        return
    for key, label in fields:
        if key not in old_values or key not in new_values:
            continue
        before = bool(old_values.get(key))
        after = bool(new_values.get(key))
        if before != after:
            diffs.append({"field": f"{prefix}：{label}", "before": _bool_label(before), "after": _bool_label(after)})


def preview_low_risk_diff(
    source: str | Path,
    *,
    lastname: str = "",
    firstname: str = "",
    nickname: str = "",
    birth_month: int = 0,
    birth_day: int = 0,
    personality: Any = None,
    comment: str = "",
    blood_type: Any = None,
    club_activities: Any = None,
    weak_point: Any = None,
    answers: Any = None,
    attributes: Any = None,
    denials: Any = None,
    skin_effects: Any = None,
) -> List[Dict[str, str]]:
    card = KoiCharacterData.load(source)
    old: KoiCharacterEditInfo = card.get_edit_info()
    new_personality_id = coerce_personality_id(personality)
    if new_personality_id is None or new_personality_id == old.personality_id:
        personality_after = old.personality_name or old.personality
    else:
        personality_after = personality_display(new_personality_id, header=old.header)
    proposals = [
        ("姓", old.lastname, lastname),
        ("名", old.firstname, firstname),
        ("昵称", old.nickname, nickname),
        ("生日", _date_label(old.birth_month, old.birth_day), _date_label(int(birth_month or 0), int(birth_day or 0))),
        ("性格", old.personality_name or old.personality, personality_after),
    ]
    if blood_type not in (None, "") and old.blood_type >= 0:
        proposals.append(("血型", old.blood_type_name, _option_label(BLOOD_TYPE_OPTIONS, blood_type, "血型")))
    if club_activities not in (None, "") and old.club_activities >= 0:
        proposals.append(("社团", old.club_activities_name, _option_label(CLUB_ACTIVITY_OPTIONS, club_activities, "社团")))
    if weak_point not in (None, "") and old.weak_point >= 0:
        proposals.append(("敏感部位", old.weak_point_name, _option_label(WEAK_POINT_OPTIONS, weak_point, "敏感部位")))
    # Comment is only writable when a known comment-like key exists; still show a
    # diff if the old card exposed one or the user typed one, but label it clearly.
    if old.comment or comment:
        proposals.append(("备注（仅原卡存在备注字段时写回）", old.comment, comment))
    diffs: List[Dict[str, str]] = []
    for field, before, after in proposals:
        before_text = "" if before is None else str(before)
        after_text = "" if after is None else str(after)
        if before_text != after_text:
            diffs.append({"field": field, "before": before_text, "after": after_text})
    _append_bool_diffs(diffs, prefix="提问", old_values=old.answers, new_values=answers, fields=ANSWER_FIELDS)
    _append_bool_diffs(diffs, prefix="特点", old_values=old.attributes, new_values=attributes, fields=ATTRIBUTE_FIELDS)
    _append_bool_diffs(diffs, prefix="H相关", old_values=old.denials, new_values=denials, fields=DENIAL_FIELDS)
    _append_bool_diffs(diffs, prefix="H插件", old_values=old.skin_effects, new_values=skin_effects, fields=SKIN_EFFECT_FIELDS)
    return diffs


def diff_to_text(diffs: List[Dict[str, str]]) -> str:
    if not diffs:
        return "没有检测到字段变化。"
    lines = ["写回差异预览："]
    for item in diffs:
        before = item.get("before") or "（空）"
        after = item.get("after") or "（空）"
        lines.append(f"- {item.get('field', '')}: {before}  →  {after}")
    return "\n".join(lines)
