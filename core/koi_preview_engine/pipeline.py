from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .assembly import assemble_preview_scene
from .context import KoiPreviewContext
from .data import build_asset_report
from .export import build_preview_manifest, export_precise_assets
from .types import PreviewOutputPaths, PreviewSceneStats


@dataclass
class KoiPreviewPipelineResult:
    asset_report: Any
    export_report: Any
    preview_report: Any
    assembly_report: Any
    output_dir: Path

    @property
    def stats(self) -> PreviewSceneStats:
        return PreviewSceneStats.from_assembly_report(self.assembly_report)

    @property
    def paths(self) -> PreviewOutputPaths:
        return PreviewOutputPaths.from_reports(self.output_dir, self.preview_report, self.assembly_report)

    @property
    def visible_obj_paths(self) -> list[Path]:
        return list(self.paths.visible_obj_paths)


def run_one_click_preview(context: KoiPreviewContext) -> KoiPreviewPipelineResult:
    context.emit("???????????? ID ?????...")
    asset_report = build_asset_report(context, coordinate_index=0)

    context.emit(f"??????????? resolved={asset_report.resolved_count}?????????...")
    export_report = export_precise_assets(
        context,
        asset_report,
        locate_report=None,
        max_meshes_per_target=6,
        max_textures_per_target=10,
        max_materials_per_target=6,
        fallback_same_bundle_meshes=2,
    )

    context.emit(f"????????? Mesh={export_report.exported_mesh_count}?????????...")
    preview_report = build_preview_manifest(context, export_report)

    context.emit(f"??????????? selected={preview_report.selected_count}???????...")
    assembly_report = assemble_preview_scene(context, preview_report)

    return KoiPreviewPipelineResult(
        asset_report=asset_report,
        export_report=export_report,
        preview_report=preview_report,
        assembly_report=assembly_report,
        output_dir=context.output_dir,
    )
