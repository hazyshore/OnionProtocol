from __future__ import annotations

from typing import Any

from core.koi_loader.character_preview_builder import build_character_preview_from_precise_export
from core.koi_loader.precise_asset_exporter import export_precise_character_assets

from .context import KoiPreviewContext, default_material_graphs, default_material_maps


def export_precise_assets(
    context: KoiPreviewContext,
    asset_report: Any,
    *,
    locate_report: Any = None,
    max_meshes_per_target: int = 8,
    max_textures_per_target: int = 12,
    max_materials_per_target: int = 8,
    fallback_same_bundle_meshes: int = 0,
) -> Any:
    return export_precise_character_assets(
        asset_report,
        context.game_root,
        context.output_dir,
        game=context.game,
        locate_report=locate_report,
        max_meshes_per_target=max_meshes_per_target,
        max_textures_per_target=max_textures_per_target,
        max_materials_per_target=max_materials_per_target,
        fallback_same_bundle_meshes=fallback_same_bundle_meshes,
        preview_material_maps=default_material_maps(context.project_root, context.material_map_roots),
        preview_material_graphs=default_material_graphs(context.project_root, context.material_map_roots),
        preview_texture_roots=list(context.texture_roots),
    )


def build_preview_manifest(context: KoiPreviewContext, export_report: Any) -> Any:
    return build_character_preview_from_precise_export(
        export_report,
        context.output_dir / "one_click_preview",
        max_meshes=96,
        per_target_limit=3,
        include_fallback=False,
        min_vertices=3,
        min_triangles=1,
    )
