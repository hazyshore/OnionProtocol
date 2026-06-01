from __future__ import annotations

from typing import Any

from core.koi_loader.precise_chara_index import build_precise_card_asset_report

from .context import KoiPreviewContext


def build_asset_report(context: KoiPreviewContext, *, coordinate_index: int = 0) -> Any:
    return build_precise_card_asset_report(
        context.card_path,
        context.characustom_index_path,
        context.chara_asset_index_path,
        game=context.game,
        coordinate_index=coordinate_index,
    )
