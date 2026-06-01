from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from core.koi_loader.obj_preview import load_obj_mesh

from .asset_index import CharaAssetIndex, describe_asset, load_chara_asset_index
from .dump_diagnostics import RendererAssetDiagnostic, analyze_unity_dump
from .material_map import (
    PreviewMaterialMapEntry,
    PreviewMaterialMapIndex,
    describe_material_entry,
    load_preview_material_map_index,
    load_renderer_report_index,
    merge_material_map_indexes,
)


@dataclass(frozen=True)
class BoundsInfo:
    minimum: tuple[float, float, float] = (0.0, 0.0, 0.0)
    maximum: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def center(self) -> tuple[float, float, float]:
        return tuple((self.minimum[i] + self.maximum[i]) / 2.0 for i in range(3))  # type: ignore[return-value]

    @property
    def size(self) -> tuple[float, float, float]:
        return tuple(self.maximum[i] - self.minimum[i] for i in range(3))  # type: ignore[return-value]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["center"] = self.center
        data["size"] = self.size
        return data


@dataclass
class HeadPartPositionDiagnostic:
    role: str
    display_name: str
    source_path_id: str = ""
    source_asset: str = ""
    source_obj_path: str = ""
    assembled_obj_path: str = ""
    source_obj_bounds: BoundsInfo = field(default_factory=BoundsInfo)
    assembled_bounds: BoundsInfo = field(default_factory=BoundsInfo)
    material_entry: str = ""
    renderer_root_bone_path_id: int = 0
    renderer_bone_count: int = 0
    reference_mesh_name: str = ""
    reference_renderer: str = ""
    reference_aabb_center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    reference_aabb_extent: tuple[float, float, float] = (0.0, 0.0, 0.0)
    center_delta_to_reference: tuple[float, float, float] = (0.0, 0.0, 0.0)
    size_ratio_to_reference: tuple[float, float, float] = (0.0, 0.0, 0.0)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["source_obj_bounds"] = self.source_obj_bounds.to_dict()
        data["assembled_bounds"] = self.assembled_bounds.to_dict()
        return data


@dataclass
class HeadPositionDiagnosticReport:
    assembly_manifest: str = ""
    chara_asset_index_path: str = ""
    preview_material_map_count: int = 0
    renderer_report_count: int = 0
    base_dump_count: int = 0
    parts: list[HeadPartPositionDiagnostic] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["parts"] = [item.to_dict() for item in self.parts]
        return data


def build_head_position_diagnostic(
    assembly_report: Any,
    *,
    assembly_manifest_path: str | Path | None = None,
    chara_asset_index_path: str | Path | None = None,
    preview_material_map_paths: Iterable[str | Path] = (),
    renderer_report_paths: Iterable[str | Path] = (),
    base_dump_roots: Iterable[str | Path] = (),
) -> HeadPositionDiagnosticReport:
    material_paths = [Path(path) for path in preview_material_map_paths]
    report_paths = [Path(path) for path in renderer_report_paths]
    base_roots = [Path(path) for path in base_dump_roots]
    report = HeadPositionDiagnosticReport(
        assembly_manifest=str(assembly_manifest_path or ""),
        chara_asset_index_path=str(chara_asset_index_path or ""),
        preview_material_map_count=len(material_paths),
        renderer_report_count=len(report_paths),
        base_dump_count=len(base_roots),
    )
    asset_index = load_chara_asset_index(chara_asset_index_path) if chara_asset_index_path else CharaAssetIndex(Path(""))
    material_index = merge_material_map_indexes(
        load_preview_material_map_index(material_paths),
        load_renderer_report_index(report_paths),
    )
    base_renderers = _load_base_renderers(base_roots, chara_asset_index_path)

    for part in getattr(assembly_report, "parts", []) or []:
        role = str(getattr(part, "role", "") or "")
        if role not in {"head", "face", "hair", "hair_front", "hair_back", "hair_side"}:
            continue
        report.parts.append(_part_diagnostic(part, role, asset_index, material_index, base_renderers))
    if not report.parts:
        report.warnings.append("No head/face/hair parts were found in the assembly report.")
    return report


def head_position_report_to_json(report: HeadPositionDiagnosticReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def head_position_report_to_text(report: HeadPositionDiagnosticReport) -> str:
    lines = [
        "# Head Position Diagnostics",
        "",
        f"Assembly manifest: {report.assembly_manifest or '-'}",
        f"Asset index: {report.chara_asset_index_path or '-'}",
        f"Material maps: {report.preview_material_map_count}",
        f"Renderer reports: {report.renderer_report_count}",
        f"Base dumps: {report.base_dump_count}",
    ]
    for part in report.parts:
        lines.extend([
            "",
            f"## {part.role}: {part.display_name}",
            f"- Source PathID: {part.source_path_id or '-'}",
            f"- Source asset: {part.source_asset or '-'}",
            f"- Source OBJ bounds: {part.source_obj_bounds.minimum} .. {part.source_obj_bounds.maximum}",
            f"- Source OBJ center/size: {part.source_obj_bounds.center} / {part.source_obj_bounds.size}",
            f"- Assembled bounds: {part.assembled_bounds.minimum} .. {part.assembled_bounds.maximum}",
            f"- Assembled center/size: {part.assembled_bounds.center} / {part.assembled_bounds.size}",
        ])
        if part.material_entry:
            lines.append(f"- Renderer/material: {part.material_entry}")
        if part.reference_mesh_name:
            lines.append(f"- Reference: {part.reference_mesh_name} | {part.reference_renderer}")
            lines.append(f"- Reference AABB center/extent: {part.reference_aabb_center} / {part.reference_aabb_extent}")
            lines.append(f"- Delta assembled-center minus reference-center: {part.center_delta_to_reference}")
            lines.append(f"- Size ratio assembled/reference: {part.size_ratio_to_reference}")
        if part.notes:
            lines.extend(f"- Note: {note}" for note in part.notes)
    if report.warnings:
        lines.append("")
        lines.append("## Warnings")
        lines.extend(f"- {warning}" for warning in report.warnings)
    return "\n".join(lines)


def _part_diagnostic(
    part: Any,
    role: str,
    asset_index: CharaAssetIndex,
    material_index: PreviewMaterialMapIndex,
    base_renderers: list[RendererAssetDiagnostic],
) -> HeadPartPositionDiagnostic:
    source_path_id = str(getattr(part, "source_path_id", "") or "")
    source_obj_path = str(getattr(part, "source_obj_path", "") or "")
    assembled_obj_path = str(getattr(part, "assembled_obj_path", "") or "")
    source_bounds = _obj_bounds(source_obj_path)
    assembled_bounds = BoundsInfo(
        minimum=_float3(getattr(part, "assembled_bounds_min", (0.0, 0.0, 0.0))),
        maximum=_float3(getattr(part, "assembled_bounds_max", (0.0, 0.0, 0.0))),
    )
    asset = asset_index.get(source_path_id)
    material_entry = material_index.find(mesh_path_id=source_path_id, mesh_name=getattr(part, "display_name", ""))
    reference = _reference_for_part(role, str(getattr(part, "display_name", "") or ""), base_renderers)
    out = HeadPartPositionDiagnostic(
        role=role,
        display_name=str(getattr(part, "display_name", "") or ""),
        source_path_id=source_path_id,
        source_asset=describe_asset(asset) if asset else "",
        source_obj_path=source_obj_path,
        assembled_obj_path=assembled_obj_path,
        source_obj_bounds=source_bounds,
        assembled_bounds=assembled_bounds,
        material_entry=describe_material_entry(material_entry),
        renderer_root_bone_path_id=material_entry.root_bone_path_id if material_entry else 0,
        renderer_bone_count=material_entry.bone_count if material_entry else 0,
    )
    if reference:
        out.reference_mesh_name = reference.mesh_name
        out.reference_renderer = Path(reference.source_file).name
        out.reference_aabb_center = reference.aabb_center
        out.reference_aabb_extent = reference.aabb_extent
        reference_size = tuple(value * 2.0 for value in reference.aabb_extent)
        out.center_delta_to_reference = _delta(assembled_bounds.center, reference.aabb_center)
        out.size_ratio_to_reference = _ratio(assembled_bounds.size, reference_size)
    if not material_entry:
        out.notes.append("No renderer/material map entry was found for this part.")
    if not reference:
        out.notes.append("No matching base-dump reference renderer was found.")
    return out


def _load_base_renderers(base_roots: list[Path], chara_asset_index_path: str | Path | None) -> list[RendererAssetDiagnostic]:
    out: list[RendererAssetDiagnostic] = []
    for root in base_roots:
        dump_report = analyze_unity_dump(root, chara_asset_index_path=chara_asset_index_path)
        out.extend(dump_report.renderers)
    return out


def _reference_for_part(role: str, display_name: str, base_renderers: list[RendererAssetDiagnostic]) -> RendererAssetDiagnostic | None:
    if role in {"head", "face"} or "face" in display_name.lower():
        return _first_mesh(base_renderers, "cm_O_face")
    if "eyeline" in display_name.lower():
        return _first_mesh(base_renderers, "cm_O_eyeline")
    if "mayu" in display_name.lower() or "brow" in display_name.lower():
        return _first_mesh(base_renderers, "cm_O_mayu")
    return None


def _first_mesh(rows: list[RendererAssetDiagnostic], mesh_name: str) -> RendererAssetDiagnostic | None:
    for item in rows:
        if item.mesh_name == mesh_name:
            return item
    return None


def _obj_bounds(path: str) -> BoundsInfo:
    if not path:
        return BoundsInfo()
    mesh = load_obj_mesh(path)
    lo, hi = mesh.bounds()
    return BoundsInfo(minimum=_float3(lo), maximum=_float3(hi))


def _float3(value: Any) -> tuple[float, float, float]:
    try:
        items = list(value)
        return (float(items[0]), float(items[1]), float(items[2]))
    except Exception:
        return (0.0, 0.0, 0.0)


def _delta(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(left[index] - right[index] for index in range(3))  # type: ignore[return-value]


def _ratio(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    out = []
    for index in range(3):
        denom = right[index]
        out.append(left[index] / denom if abs(denom) > 1e-8 else 0.0)
    return tuple(out)  # type: ignore[return-value]
