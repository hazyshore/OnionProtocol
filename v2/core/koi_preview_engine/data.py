from __future__ import annotations

import re
from collections import Counter
from typing import Any

from core.koi_loader.character_data import KoiCharacterData
from core.koi_loader.custom_coordinate_parser import _decode_nested_msgpack, _to_int, _try_unpack
from core.koi_loader.dependency_reader import extract_requirements_from_card
from core.koi_loader.precise_chara_index import build_precise_card_asset_report

from .context import KoiPreviewContext


def build_asset_report(context: KoiPreviewContext, *, coordinate_index: int = 0) -> Any:
    return build_precise_card_asset_report(
        context.card_path,
        context.characustom_index_path,
        context.chara_asset_index_path,
        game=context.game,
        coordinate_index=coordinate_index,
        mods_root=context.mods_root,
    )


def choose_preview_coordinate_index(context: KoiPreviewContext) -> int:
    """Pick the card's active outfit, falling back to UAR dependency hints."""

    status_coordinate = _status_coordinate_index(context)
    if status_coordinate is not None:
        return status_coordinate

    try:
        requirements = extract_requirements_from_card(context.card_path)
    except Exception:
        return 0
    counts: Counter[int] = Counter()
    for req in requirements:
        text = f"{getattr(req, 'property_name', '')} {getattr(req, 'source', '')}"
        match = re.search(r"\boutfit([0-6])\b", text, flags=re.IGNORECASE)
        if match:
            counts[int(match.group(1))] += 1
    if not counts:
        return 0
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def _status_coordinate_index(context: KoiPreviewContext) -> int | None:
    try:
        card = KoiCharacterData.load(context.card_path)
    except Exception:
        return None
    block = card.blocks.get("Status")
    if not block:
        return None
    value = _decode_nested_msgpack(_try_unpack(block.raw))
    if not isinstance(value, dict):
        return None
    for key in ("coordinateType", "coordinate", "coordinateIndex", "nowCoordinate"):
        found = _to_int(value.get(key))
        if found is not None and 0 <= found <= 6:
            return int(found)
    return None
