from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

from .character_data import KoiCharacterData, KoiCharacterEditInfo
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
) -> List[Dict[str, str]]:
    card = KoiCharacterData.load(source)
    old: KoiCharacterEditInfo = card.get_edit_info()
    proposals = [
        ("姓", old.lastname, lastname),
        ("名", old.firstname, firstname),
        ("昵称", old.nickname, nickname),
        ("生日", _date_label(old.birth_month, old.birth_day), _date_label(int(birth_month or 0), int(birth_day or 0))),
        ("性格", old.personality_name or old.personality, personality_display(coerce_personality_id(personality), header=old.header) if personality is not None else old.personality_name),
    ]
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
