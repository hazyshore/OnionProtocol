from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .asset_index import CharaAssetIndex, describe_asset, load_chara_asset_index
from .material_map import PreviewMaterialMapIndex, describe_material_entry, load_preview_material_map_index


def head_summary_from_assembly(
    assembly_report: Any,
    asset_index: CharaAssetIndex | None = None,
    material_map_index: PreviewMaterialMapIndex | None = None,
) -> list[dict[str, object]]:
    """Return compact diagnostics for head/face/hair parts in an assembled scene."""
    rows: list[dict[str, object]] = []
    for part in getattr(assembly_report, "parts", []) or []:
        role = str(getattr(part, "role", "") or "")
        if role not in {"head", "face", "hair", "hair_front", "hair_back", "hair_side"}:
            continue
        material_entry = material_map_index.find(
            mesh_path_id=getattr(part, "source_path_id", ""),
            mesh_name=getattr(part, "source_name", "") or getattr(part, "display_name", ""),
        ) if material_map_index else None
        rows.append({
            "role": role,
            "display_name": getattr(part, "display_name", ""),
            "match_kind": getattr(part, "match_kind", ""),
            "vertex_count": int(getattr(part, "vertex_count", 0) or 0),
            "triangle_count": int(getattr(part, "triangle_count", 0) or 0),
            "source_path_id": getattr(part, "source_path_id", "") or "",
            "source_asset": describe_asset(asset_index.get(getattr(part, "source_path_id", ""))) if asset_index else "",
            "material_entry": describe_material_entry(material_entry),
            "bounds_min": list(getattr(part, "assembled_bounds_min", []) or []),
            "bounds_max": list(getattr(part, "assembled_bounds_max", []) or []),
            "source_obj_path": getattr(part, "source_obj_path", "") or getattr(part, "obj_path", ""),
        })
    return rows


def pipeline_summary_text(
    result: Any,
    chara_asset_index_path: str | Path | None = None,
    preview_material_map_paths: list[str | Path] | None = None,
) -> str:
    assembly = result.assembly_report
    roles = Counter(getattr(assembly, "role_counts", {}) or {})
    asset_index = load_chara_asset_index(chara_asset_index_path) if chara_asset_index_path else None
    material_map_index = load_preview_material_map_index(preview_material_map_paths or [])
    lines = [
        "KK preview engine pipeline",
        f"Output: {result.output_dir}",
        f"Resolved: {result.asset_report.resolved_count}",
        f"Exported Mesh: {result.export_report.exported_mesh_count}",
        f"Selected: {result.preview_report.selected_count}",
        f"Assembled: {assembly.assembled_count}",
        f"Vertices: {assembly.vertex_count}",
        f"Triangles: {assembly.triangle_count}",
        "Roles: " + (", ".join(f"{key}={value}" for key, value in sorted(roles.items())) or "none"),
    ]
    head_rows = head_summary_from_assembly(assembly, asset_index, material_map_index)
    if head_rows:
        lines.append("")
        lines.append("Head / Hair diagnostics:")
        for item in head_rows:
            source_text = ""
            if item.get("source_path_id"):
                source_text = f" | path_id={item['source_path_id']}"
            if item.get("source_asset"):
                source_text += f" | {item['source_asset']}"
            if item.get("material_entry"):
                source_text += f" | {item['material_entry']}"
            lines.append(
                f"- {item['role']} | {item['display_name']} | {item['match_kind']} | "
                f"v={item['vertex_count']} t={item['triangle_count']} | "
                f"bounds={item['bounds_min']}..{item['bounds_max']}"
                f"{source_text}"
            )
    return "\n".join(lines)
