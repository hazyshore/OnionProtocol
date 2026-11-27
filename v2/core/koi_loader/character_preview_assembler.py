from __future__ import annotations


from app.i18n import tr
import json
import math
import shutil
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .character_preview_builder import CharacterPreviewBuildReport, CharacterPreviewPart
from .obj_preview import ObjMesh, load_obj_mesh


@dataclass
class PreviewTransform:
    """Global transform applied to assembled preview OBJ files."""

    scale: float = 1.0
    offset: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    source_bounds_min: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    source_bounds_max: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    target_bounds_min: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    target_bounds_max: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharacterPreviewAssemblyPart:
    """One part in the normalized one-click preview assembly."""

    index: int
    role: str
    group: str
    slot_index: int
    slot_name: str
    item_id: int
    display_name: str
    source_obj_path: str
    assembled_obj_path: str
    visible: bool = True
    load_order: int = 999
    list_name: str = ""
    main_ab: str = ""
    main_data: str = ""
    source_path_id: str = ""
    match_kind: str = ""
    score: float = 0.0
    vertex_count: int = 0
    triangle_count: int = 0
    parent_key: str = ""
    accessory_type_id: int = 0
    add_move_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    renderer_path_id: str = ""
    renderer_type: str = ""
    game_object_path_id: str = ""
    game_object_name: str = ""
    transform_path_id: str = ""
    transform_path: str = ""
    transform_local_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    transform_local_rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    transform_local_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    transform_world_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    transform_world_rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    transform_world_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    material_path_ids: List[str] = field(default_factory=list)
    root_bone_path_id: str = ""
    bone_count: int = 0
    placement_role: str = ""
    placement_offset: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    original_bounds_min: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    original_bounds_max: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    assembled_bounds_min: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    assembled_bounds_max: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharacterPreviewAssemblyReport:
    """Normalized scene manifest used by the first one-click character preview.

    The assembler is deliberately geometry-light. It does not rebuild Unity's
    skeleton, bind poses, blend shapes, dynamic bones or material graph yet.
    Its job is to take the precise OBJ parts selected by the previous pipeline,
    normalize them into one preview coordinate space, and produce a stable load
    plan that the existing 3D viewers can consume.
    """

    card_path: str
    game: str
    game_title: str
    preview_dir: str
    assembly_dir: str
    source_preview_report: str = ""
    assembled_count: int = 0
    visible_count: int = 0
    mesh_count: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    obj_paths: List[str] = field(default_factory=list)
    visible_obj_paths: List[str] = field(default_factory=list)
    parts: List[CharacterPreviewAssemblyPart] = field(default_factory=list)
    role_counts: Dict[str, int] = field(default_factory=dict)
    group_counts: Dict[str, int] = field(default_factory=dict)
    visibility_groups: Dict[str, List[int]] = field(default_factory=dict)
    transform: PreviewTransform = field(default_factory=PreviewTransform)
    warnings: List[str] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_ROLE_VISIBILITY_DEFAULT = {
    "unknown": False,
}

_ROLE_GROUP_LABELS = {
    "body": tr("report.module.text_720c230fe9"),
    "face": tr("report.module.text_6d0c59efa9"),
    "head": tr("report.module.text_60c0c8849b"),
    "hair_front": tr("report.module.text_51a5ade303"),
    "hair_back": tr("report.module.text_0fd04a12d8"),
    "hair_side": tr("report.module.text_b53bc444af"),
    "hair": tr("report.candidate_priority.text_14705f3192"),
    "clothes_top": tr("report.module.text_95ffea3008"),
    "clothes_bottom": tr("report.module.text_78e5fee7c4"),
    "underwear": tr("report.module.text_03317f23e7"),
    "gloves": tr("report.module.text_77b1a53aa2"),
    "legwear": tr("report.module.text_01b3538725"),
    "shoes": tr("report.module.text_6ff5d6338c"),
    "accessory": tr("report.candidate_priority.text_2074803eff"),
    "unknown": tr("report.module.text_face982a4a"),
}

_ROLE_GROUP_LABELS.update(
    {
        "eye": tr("report.scan_game_base_resources.text_f3a75d548d"),
        "eyeline": tr("report.module.text_678622ac9b"),
        "eyebrow": tr("report.module.text_5c77079d7e"),
        "noseline": tr("report.module.text_498402cd91"),
        "accessory_hair_pin": "??/??",
        "accessory_headtop": "??/??",
        "accessory_face": "??/??",
        "accessory_neck": "??/??",
        "accessory_chest": "??/??",
        "accessory_back": "??/??",
        "accessory_waist": "??/??",
        "accessory_arm": "??/??",
        "accessory_hand": "??/??",
        "accessory_leg": "??/??",
        "accessory_foot": "??/??",
        "accessory_body": "??/??",
    }
)

_ROLE_PLACEMENT_OFFSETS: Dict[str, Tuple[float, float, float]] = {
    "accessory_hair_pin": (-0.08, 0.05, 0.02),
    "accessory_headtop": (0.0, 0.08, 0.0),
    "accessory_face": (0.0, 0.0, -0.04),
    "accessory_neck": (0.0, -0.08, -0.02),
    "accessory_chest": (0.0, -0.12, -0.03),
    "accessory_back": (0.0, -0.12, 0.08),
    "accessory_waist": (0.0, -0.28, 0.0),
    "accessory_arm": (0.16, -0.18, 0.0),
    "accessory_hand": (0.2, -0.34, -0.02),
    "accessory_leg": (0.08, -0.55, 0.0),
    "accessory_foot": (0.08, -0.72, 0.02),
    "accessory_body": (0.0, -0.16, 0.0),
}

def assemble_character_preview_scene(
    preview_report: CharacterPreviewBuildReport,
    assembly_dir: str | Path | None = None,
    *,
    normalize: bool = True,
    target_height: float = 1.75,
    min_scale: float = 0.0005,
    max_scale: float = 500.0,
    hide_unknown: bool = True,
    copy_materials: bool = True,
    max_meshes: int | None = None,
) -> CharacterPreviewAssemblyReport:
    """Normalize selected preview OBJ files into an assembled scene directory.

    Args:
        preview_report: Output from ``build_character_preview_from_precise_export``.
        assembly_dir: Output directory. Defaults to ``<preview_dir>/assembled_scene``.
        normalize: If true, all OBJ vertices receive the same global transform:
            X/Z centered at origin, bottom Y moved to 0, then scaled to
            ``target_height``. Relative part positions are preserved.
        target_height: Desired approximate scene height after normalization.
        min_scale/max_scale: Safety clamps for pathological OBJ bounds.
        hide_unknown: Keep unknown parts in the manifest but mark them hidden by
            default so one-click preview is less noisy.
        copy_materials: Copy MTL and simple texture sidecars next to assembled
            OBJ files when possible.
        max_meshes: Optional hard limit after the build stage.
    """

    base_dir = Path(preview_report.preview_dir or ".")
    out_dir = Path(assembly_dir) if assembly_dir else base_dir / "assembled_scene"
    obj_dir = out_dir / "objs"
    obj_dir.mkdir(parents=True, exist_ok=True)

    report = CharacterPreviewAssemblyReport(
        card_path=preview_report.card_path,
        game=preview_report.game,
        game_title=preview_report.game_title,
        preview_dir=preview_report.preview_dir,
        assembly_dir=str(out_dir),
        source_preview_report=str(base_dir / "character_preview_manifest.json"),
        warnings=list(preview_report.warnings),
        diagnostics=list(preview_report.diagnostics),
    )

    source_parts = list(preview_report.parts or [])
    if max_meshes is not None:
        source_parts = source_parts[: max(0, int(max_meshes))]
    if not source_parts:
        report.warnings.append(tr("report.assemble_character_preview_scene.text_ca6c95c392"))
        _write_assembly_manifest(report, out_dir)
        return report

    meshes: List[Tuple[CharacterPreviewPart, ObjMesh]] = []
    for part in source_parts:
        path = Path(part.obj_path)
        if not path.exists():
            report.warnings.append(tr("report.assemble_character_preview_scene.text_05b98adb29", value1=path))
            continue
        mesh = load_obj_mesh(path)
        if mesh.is_empty:
            report.warnings.append(tr("report.assemble_character_preview_scene.text_29c6f723b9", value1=path))
            continue
        meshes.append((part, mesh))

    if not meshes:
        report.warnings.append(tr("report.assemble_character_preview_scene.text_6fe976ba29"))
        _write_assembly_manifest(report, out_dir)
        return report

    src_min, src_max = _combined_bounds(mesh for _, mesh in meshes)
    transform = _build_global_transform(
        src_min,
        src_max,
        normalize=normalize,
        target_height=target_height,
        min_scale=min_scale,
        max_scale=max_scale,
    )
    report.transform = transform
    dynamic_offsets = _dynamic_head_hair_offsets(meshes, transform)
    dynamic_offsets.update(_dynamic_body_role_offsets(meshes, transform))
    symmetry_offsets = _dynamic_symmetry_offsets(meshes, transform, dynamic_offsets)
    for key, value in symmetry_offsets.items():
        dynamic_offsets[key] = _add_offsets(dynamic_offsets.get(key, (0.0, 0.0, 0.0)), value)
    accessory_offsets = _dynamic_accessory_anchor_offsets(meshes, transform, dynamic_offsets)
    dynamic_offsets.update(accessory_offsets)
    if dynamic_offsets:
        report.diagnostics.append(f"Dynamic placement offsets prepared: {len(dynamic_offsets)} mesh(es).")
    if symmetry_offsets:
        report.diagnostics.append(f"Symmetric pair fallback offsets applied: {len(symmetry_offsets)} mesh(es).")
    if accessory_offsets:
        report.diagnostics.append(f"Accessory parent/addMove anchors applied: {len(accessory_offsets)} mesh(es).")

    assembled_parts: List[CharacterPreviewAssemblyPart] = []
    for index, (part, mesh) in enumerate(meshes):
        source_path = Path(part.obj_path)
        out_path = _unique_path(obj_dir, f"{index + 1:03d}_{_safe_stem(part.role)}_{_safe_stem(part.display_name)}", ".obj")
        placement_offset = _add_offsets(_placement_offset_for_part(part), dynamic_offsets.get(str(source_path.resolve()).lower(), (0.0, 0.0, 0.0)))
        local_origin = _bounds_center(*_part_transformed_bounds(part, mesh, transform))
        local_rotation = _float3_tuple(part.add_move_rotation, default=(0.0, 0.0, 0.0)) if str(part.role or "").startswith("accessory") else (0.0, 0.0, 0.0)
        local_scale = _float3_tuple(part.add_move_scale, default=(1.0, 1.0, 1.0)) if str(part.role or "").startswith("accessory") else (1.0, 1.0, 1.0)
        unity_position, unity_rotation, unity_scale = _unity_mesh_transform_for_part(part)
        try:
            _write_transformed_obj(
                source_path,
                out_path,
                transform,
                placement_offset=placement_offset,
                unity_position=unity_position,
                unity_rotation=unity_rotation,
                unity_scale=unity_scale,
                local_origin=local_origin,
                local_rotation=local_rotation,
                local_scale=local_scale,
                copy_materials=copy_materials,
                warnings=report.warnings,
            )
        except Exception as exc:
            report.warnings.append(tr("report.assemble_character_preview_scene.text_87fa7bcbf7", value1=source_path, value2=exc))
            continue

        assembled_mesh = load_obj_mesh(out_path)
        lo, hi = mesh.bounds()
        alo, ahi = assembled_mesh.bounds()
        visible = _visible_by_default(part.role, hide_unknown=hide_unknown)
        assembled_parts.append(
            CharacterPreviewAssemblyPart(
                index=len(assembled_parts),
                role=part.role or "unknown",
                group=part.group or "unknown",
                slot_index=part.slot_index,
                slot_name=part.slot_name,
                item_id=part.item_id,
                display_name=part.display_name,
                source_obj_path=str(source_path),
                assembled_obj_path=str(out_path),
                visible=visible,
                load_order=part.load_order,
                list_name=part.list_name,
                main_ab=part.main_ab,
                main_data=part.main_data,
                source_path_id=part.source_path_id,
                match_kind=part.match_kind,
                score=part.score,
                vertex_count=assembled_mesh.vertex_count,
                triangle_count=assembled_mesh.face_count,
                parent_key=part.parent_key,
                accessory_type_id=part.accessory_type_id,
                add_move_position=part.add_move_position,
                add_move_rotation=part.add_move_rotation,
                add_move_scale=part.add_move_scale,
                renderer_path_id=getattr(part, "renderer_path_id", ""),
                renderer_type=getattr(part, "renderer_type", ""),
                game_object_path_id=getattr(part, "game_object_path_id", ""),
                game_object_name=getattr(part, "game_object_name", ""),
                transform_path_id=getattr(part, "transform_path_id", ""),
                transform_path=getattr(part, "transform_path", ""),
                transform_local_position=getattr(part, "transform_local_position", (0.0, 0.0, 0.0)),
                transform_local_rotation=getattr(part, "transform_local_rotation", (0.0, 0.0, 0.0, 1.0)),
                transform_local_scale=getattr(part, "transform_local_scale", (1.0, 1.0, 1.0)),
                transform_world_position=getattr(part, "transform_world_position", (0.0, 0.0, 0.0)),
                transform_world_rotation=getattr(part, "transform_world_rotation", (0.0, 0.0, 0.0, 1.0)),
                transform_world_scale=getattr(part, "transform_world_scale", (1.0, 1.0, 1.0)),
                material_path_ids=list(getattr(part, "material_path_ids", []) or []),
                root_bone_path_id=getattr(part, "root_bone_path_id", ""),
                bone_count=int(getattr(part, "bone_count", 0) or 0),
                placement_role=_placement_role_for_part(part),
                placement_offset=placement_offset,
                original_bounds_min=lo,
                original_bounds_max=hi,
                assembled_bounds_min=alo,
                assembled_bounds_max=ahi,
                note=part.note,
            )
        )

    assembled_parts.sort(key=lambda p: (p.load_order, p.group, p.slot_index, -p.score, p.assembled_obj_path))
    for index, part in enumerate(assembled_parts):
        part.index = index

    report.parts = assembled_parts
    report.obj_paths = [part.assembled_obj_path for part in assembled_parts]
    report.visible_obj_paths = [part.assembled_obj_path for part in assembled_parts if part.visible]
    report.assembled_count = len(assembled_parts)
    report.visible_count = len(report.visible_obj_paths)
    report.mesh_count = len(assembled_parts)
    report.vertex_count = sum(max(0, int(part.vertex_count)) for part in assembled_parts)
    report.triangle_count = sum(max(0, int(part.triangle_count)) for part in assembled_parts)
    report.role_counts = dict(Counter(part.role or "unknown" for part in assembled_parts))
    report.group_counts = dict(Counter(part.group or "unknown" for part in assembled_parts))
    grouped: Dict[str, List[int]] = defaultdict(list)
    for part in assembled_parts:
        grouped[part.role or "unknown"].append(part.index)
    report.visibility_groups = dict(grouped)

    if hide_unknown and report.role_counts.get("unknown"):
        report.diagnostics.append(tr("report.assemble_character_preview_scene.text_8827f37366", value1=report.role_counts['unknown']))
    if any(_has_nonzero_offset(part.placement_offset) for part in assembled_parts):
        report.diagnostics.append(tr("report.assemble_character_preview_scene.text_70b79335e0"))
    if normalize:
        report.diagnostics.append(
            tr("report.assemble_character_preview_scene.text_b91d87fae2", value1=transform.scale, value2=tuple((round(v, 6) for v in transform.offset)))
        )
    else:
        report.diagnostics.append(tr("report.assemble_character_preview_scene.text_c0bbace735"))

    _write_assembly_manifest(report, out_dir)
    return report


def load_character_preview_assembly(path: str | Path) -> CharacterPreviewAssemblyReport:
    """Load an assembly report from ``character_assembly_manifest.json``."""

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    transform_data = data.get("transform") or {}
    parts_data = data.get("parts") or []
    report = CharacterPreviewAssemblyReport(
        card_path=data.get("card_path", ""),
        game=data.get("game", ""),
        game_title=data.get("game_title", ""),
        preview_dir=data.get("preview_dir", ""),
        assembly_dir=data.get("assembly_dir", ""),
        source_preview_report=data.get("source_preview_report", ""),
        assembled_count=int(data.get("assembled_count") or 0),
        visible_count=int(data.get("visible_count") or 0),
        mesh_count=int(data.get("mesh_count") or 0),
        vertex_count=int(data.get("vertex_count") or 0),
        triangle_count=int(data.get("triangle_count") or 0),
        obj_paths=list(data.get("obj_paths") or []),
        visible_obj_paths=list(data.get("visible_obj_paths") or []),
        role_counts=dict(data.get("role_counts") or {}),
        group_counts=dict(data.get("group_counts") or {}),
        visibility_groups=dict(data.get("visibility_groups") or {}),
        warnings=list(data.get("warnings") or []),
        diagnostics=list(data.get("diagnostics") or []),
    )
    report.transform = PreviewTransform(**_coerce_transform_dict(transform_data))
    report.parts = [CharacterPreviewAssemblyPart(**_coerce_part_dict(item)) for item in parts_data]
    return report


def _coerce_transform_dict(data: dict) -> dict:
    defaults = PreviewTransform().to_dict()
    out = {**defaults, **(data or {})}
    for key in ("offset", "source_bounds_min", "source_bounds_max", "target_bounds_min", "target_bounds_max"):
        value = out.get(key) or defaults[key]
        out[key] = tuple(float(x) for x in value)
    out["scale"] = float(out.get("scale") or 1.0)
    return out


def _coerce_part_dict(data: dict) -> dict:
    defaults = CharacterPreviewAssemblyPart(
        index=0,
        role="unknown",
        group="unknown",
        slot_index=0,
        slot_name="",
        item_id=0,
        display_name="part",
        source_obj_path="",
        assembled_obj_path="",
    ).to_dict()
    out = {**defaults, **(data or {})}
    for key in (
        "placement_offset",
        "original_bounds_min",
        "original_bounds_max",
        "assembled_bounds_min",
        "assembled_bounds_max",
        "add_move_position",
        "add_move_rotation",
        "add_move_scale",
        "transform_local_position",
        "transform_local_scale",
        "transform_world_position",
        "transform_world_scale",
    ):
        value = out.get(key) or defaults[key]
        out[key] = tuple(float(x) for x in value)
    for key in ("transform_local_rotation", "transform_world_rotation"):
        value = out.get(key) or defaults[key]
        out[key] = tuple(float(x) for x in value)
    return out


def _build_global_transform(
    src_min: Tuple[float, float, float],
    src_max: Tuple[float, float, float],
    *,
    normalize: bool,
    target_height: float,
    min_scale: float,
    max_scale: float,
) -> PreviewTransform:
    if not normalize:
        return PreviewTransform(scale=1.0, offset=(0.0, 0.0, 0.0), source_bounds_min=src_min, source_bounds_max=src_max, target_bounds_min=src_min, target_bounds_max=src_max)

    sx = float(src_max[0] - src_min[0])
    sy = float(src_max[1] - src_min[1])
    sz = float(src_max[2] - src_min[2])
    extent = sy if sy > 1e-8 else max(sx, sy, sz, 1.0)
    requested = float(target_height or 1.75)
    scale = requested / extent if extent > 1e-8 else 1.0
    scale = max(float(min_scale), min(float(max_scale), scale))
    cx = (src_min[0] + src_max[0]) / 2.0
    cz = (src_min[2] + src_max[2]) / 2.0
    # Apply v' = (v + offset) * scale.  This centers X/Z and puts the scene feet at Y=0.
    offset = (-cx, -src_min[1], -cz)
    tgt_min = _apply_point(src_min, scale, offset)
    tgt_max = _apply_point(src_max, scale, offset)
    # If scale is positive, min/max ordering survives. Keep explicit min/max in case a future transform flips axes.
    target_min = tuple(min(a, b) for a, b in zip(tgt_min, tgt_max))
    target_max = tuple(max(a, b) for a, b in zip(tgt_min, tgt_max))
    return PreviewTransform(
        scale=scale,
        offset=offset,
        source_bounds_min=src_min,
        source_bounds_max=src_max,
        target_bounds_min=target_min,
        target_bounds_max=target_max,
    )


def _combined_bounds(meshes: Iterable[ObjMesh]) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    mins = [math.inf, math.inf, math.inf]
    maxs = [-math.inf, -math.inf, -math.inf]
    found = False
    for mesh in meshes:
        if mesh.is_empty:
            continue
        lo, hi = mesh.bounds()
        for i in range(3):
            mins[i] = min(mins[i], float(lo[i]))
            maxs[i] = max(maxs[i], float(hi[i]))
        found = True
    if not found:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    return (mins[0], mins[1], mins[2]), (maxs[0], maxs[1], maxs[2])


def _write_transformed_obj(
    source: Path,
    target: Path,
    transform: PreviewTransform,
    *,
    placement_offset: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    unity_position: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    unity_rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
    unity_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    local_origin: Tuple[float, float, float] | None = None,
    local_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    local_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    copy_materials: bool,
    warnings: List[str],
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    scale = transform.scale
    offset = transform.offset
    copied_mtl_name = ""
    source_mtl_name = ""

    lines: List[str] = []
    with source.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped.startswith("mtllib "):
                source_mtl_name = stripped.split(maxsplit=1)[1].strip().strip('"') if len(stripped.split(maxsplit=1)) > 1 else ""
                if copy_materials and source_mtl_name:
                    copied_mtl_name = _copy_mtl_and_textures(source, source_mtl_name, target.parent, warnings)
                    if copied_mtl_name:
                        lines.append(f"mtllib {copied_mtl_name}\n")
                    else:
                        lines.append(line)
                else:
                    lines.append(line)
                continue
            if stripped.startswith("v "):
                parts = stripped.split()
                if len(parts) >= 4:
                    try:
                        point = (float(parts[1]), float(parts[2]), float(parts[3]))
                        point = _apply_unity_trs(point, unity_position, unity_rotation, unity_scale)
                        x, y, z = _apply_point(point, scale, offset)
                        if local_origin is not None:
                            x, y, z = _apply_local_srt(
                                (x, y, z),
                                origin=local_origin,
                                rotation_degrees=local_rotation,
                                local_scale=local_scale,
                            )
                        x += float(placement_offset[0])
                        y += float(placement_offset[1])
                        z += float(placement_offset[2])
                        rest = " " + " ".join(parts[4:]) if len(parts) > 4 else ""
                        lines.append(f"v {x:.8f} {y:.8f} {z:.8f}{rest}\n")
                        continue
                    except Exception:
                        pass
            lines.append(line)
    target.write_text("".join(lines), encoding="utf-8", errors="ignore")


def _apply_point(
    point: Tuple[float, float, float],
    scale: float,
    offset: Tuple[float, float, float],
    placement_offset: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Tuple[float, float, float]:
    return (
        (float(point[0]) + float(offset[0])) * float(scale) + float(placement_offset[0]),
        (float(point[1]) + float(offset[1])) * float(scale) + float(placement_offset[1]),
        (float(point[2]) + float(offset[2])) * float(scale) + float(placement_offset[2]),
    )


def _unity_mesh_transform_for_part(
    part: CharacterPreviewPart,
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float, float], Tuple[float, float, float]]:
    if not _uses_unity_mesh_transform(part):
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)
    return (
        _float3_tuple(getattr(part, "transform_world_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
        _quat4_tuple(getattr(part, "transform_world_rotation", (0.0, 0.0, 0.0, 1.0))),
        _float3_tuple(getattr(part, "transform_world_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
    )


def _uses_unity_mesh_transform(part: CharacterPreviewPart) -> bool:
    if str(getattr(part, "renderer_type", "") or "") != "MeshRenderer":
        return False
    return str(getattr(part, "role", "") or "").startswith("accessory")


def _apply_unity_trs(
    point: Tuple[float, float, float],
    position: Tuple[float, float, float],
    rotation: Tuple[float, float, float, float],
    scale: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    scaled = (float(point[0]) * float(scale[0]), float(point[1]) * float(scale[1]), float(point[2]) * float(scale[2]))
    rotated = _quat_rotate(rotation, scaled)
    return (rotated[0] + float(position[0]), rotated[1] + float(position[1]), rotated[2] + float(position[2]))


def _quat_rotate(q: Tuple[float, float, float, float], point: Tuple[float, float, float]) -> Tuple[float, float, float]:
    x, y, z, w = q
    px, py, pz = point
    tx = 2.0 * (y * pz - z * py)
    ty = 2.0 * (z * px - x * pz)
    tz = 2.0 * (x * py - y * px)
    return (
        px + w * tx + (y * tz - z * ty),
        py + w * ty + (z * tx - x * tz),
        pz + w * tz + (x * ty - y * tx),
    )


def _apply_local_srt(
    point: Tuple[float, float, float],
    *,
    origin: Tuple[float, float, float],
    rotation_degrees: Tuple[float, float, float],
    local_scale: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    x = (float(point[0]) - float(origin[0])) * float(local_scale[0])
    y = (float(point[1]) - float(origin[1])) * float(local_scale[1])
    z = (float(point[2]) - float(origin[2])) * float(local_scale[2])
    x, y, z = _rotate_xyz_degrees((x, y, z), rotation_degrees)
    return (x + float(origin[0]), y + float(origin[1]), z + float(origin[2]))


def _rotate_xyz_degrees(
    point: Tuple[float, float, float],
    degrees: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    x, y, z = (float(point[0]), float(point[1]), float(point[2]))
    rx, ry, rz = (math.radians(float(value) % 360.0) for value in degrees)
    if abs(rx) > 1e-8:
        c, s = math.cos(rx), math.sin(rx)
        y, z = y * c - z * s, y * s + z * c
    if abs(ry) > 1e-8:
        c, s = math.cos(ry), math.sin(ry)
        x, z = x * c + z * s, -x * s + z * c
    if abs(rz) > 1e-8:
        c, s = math.cos(rz), math.sin(rz)
        x, y = x * c - y * s, x * s + y * c
    return (x, y, z)


def _placement_role_for_part(part: CharacterPreviewPart) -> str:
    role = str(part.role or "unknown")
    return role if role.startswith("accessory_") else ""


def _placement_offset_for_part(part: CharacterPreviewPart) -> Tuple[float, float, float]:
    if str(part.role or "").startswith("accessory") and str(part.parent_key or "").strip():
        return (0.0, 0.0, 0.0)
    return _ROLE_PLACEMENT_OFFSETS.get(str(part.role or ""), (0.0, 0.0, 0.0))


def _dynamic_head_hair_offsets(
    meshes: Sequence[Tuple[CharacterPreviewPart, ObjMesh]],
    transform: PreviewTransform,
) -> Dict[str, Tuple[float, float, float]]:
    height = max(0.0, float(transform.target_bounds_max[1] - transform.target_bounds_min[1]))
    if height <= 1e-8:
        return {}
    base_y = float(transform.target_bounds_min[1])
    body_bounds = [
        _part_transformed_bounds(part, mesh, transform)
        for part, mesh in meshes
        if str(part.role or "") == "body"
    ]
    if body_bounds:
        body_lo, body_hi = _merge_bounds(body_bounds)
        body_height = max(1e-6, body_hi[1] - body_lo[1])
        head_target_y = body_hi[1] + body_height * 0.24
        hair_target_y = body_hi[1] + body_height * 0.22
        max_up_delta = body_height * 0.24
        max_down_delta = body_height * 0.18
    else:
        # Fallback for partial previews without body geometry.
        head_target_y = base_y + height * 1.04
        hair_target_y = base_y + height * 1.03
        max_up_delta = height * 0.24
        max_down_delta = height * 0.10
    min_delta = height * 0.015
    out: Dict[str, Tuple[float, float, float]] = {}

    head_deltas: List[float] = []
    for part, mesh in meshes:
        role = str(part.role or "")
        if role not in {"head", "face", "eye", "eyeline", "eyebrow", "noseline"}:
            continue
        lo, hi = _part_transformed_bounds(part, mesh, transform)
        center_y = (lo[1] + hi[1]) / 2.0
        delta = _clamp(head_target_y - center_y, -max_down_delta, max_up_delta)
        if abs(delta) < min_delta:
            continue
        source_path = Path(part.obj_path)
        out[str(source_path.resolve()).lower()] = (0.0, delta, 0.0)
        head_deltas.append(delta)

    shared_hair_delta = _median(head_deltas) if head_deltas else None
    for part, mesh in meshes:
        role = str(part.role or "")
        if not _is_hair_role(role):
            continue
        if shared_hair_delta is None:
            lo, hi = _part_transformed_bounds(part, mesh, transform)
            center_y = (lo[1] + hi[1]) / 2.0
            delta = _clamp(hair_target_y - center_y, -max_down_delta, max_up_delta)
        else:
            delta = shared_hair_delta
        if abs(delta) < min_delta:
            continue
        source_path = Path(part.obj_path)
        out[str(source_path.resolve()).lower()] = (0.0, delta, 0.0)
    return out


def _dynamic_body_role_offsets(
    meshes: Sequence[Tuple[CharacterPreviewPart, ObjMesh]],
    transform: PreviewTransform,
) -> Dict[str, Tuple[float, float, float]]:
    body_bounds: list[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = []
    head_bounds: list[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = []
    for part, mesh in meshes:
        role = str(part.role or "")
        bounds = _part_transformed_bounds(part, mesh, transform)
        if role == "body":
            body_bounds.append(bounds)
        elif role in {"face", "head", "eye", "eyeline", "eyebrow", "noseline", "hair", "hair_front", "hair_back", "hair_side"}:
            head_bounds.append(bounds)
    if not body_bounds:
        return {}
    body_lo, body_hi = _merge_bounds(body_bounds)
    body_height = max(1e-6, body_hi[1] - body_lo[1])
    head_lo, head_hi = _merge_bounds(head_bounds) if head_bounds else (body_lo, body_hi)
    torso_center_y = body_lo[1] + body_height * 0.76
    arm_center_y = body_lo[1] + body_height * 0.70
    head_center_y = (head_lo[1] + head_hi[1]) / 2.0
    out: Dict[str, Tuple[float, float, float]] = {}

    for part, mesh in meshes:
        role = str(part.role or "")
        if role not in {"clothes_top", "underwear", "gloves", "accessory_hair_pin", "accessory_headtop"}:
            continue
        lo, hi = _part_transformed_bounds(part, mesh, transform)
        center_y = (lo[1] + hi[1]) / 2.0
        delta = 0.0
        if role == "clothes_top" and lo[1] > body_hi[1] + body_height * 0.18:
            delta = _clamp(torso_center_y - center_y, -body_height * 1.1, 0.0)
        elif role == "underwear" and lo[1] > body_hi[1] + body_height * 0.08:
            pelvis_center_y = body_lo[1] + body_height * 0.55
            delta = _clamp(pelvis_center_y - center_y, -body_height * 1.1, 0.0)
        elif role == "gloves" and lo[1] > body_hi[1] + body_height * 0.18:
            delta = _clamp(arm_center_y - center_y, -body_height * 1.1, 0.0)
        elif role in {"accessory_hair_pin", "accessory_headtop"} and lo[1] > head_hi[1] + body_height * 0.18:
            delta = _clamp(head_center_y - center_y, -body_height * 0.8, 0.0)
        if abs(delta) <= body_height * 0.015:
            continue
        source_path = Path(part.obj_path)
        out[str(source_path.resolve()).lower()] = (0.0, delta, 0.0)
    return out


def _dynamic_accessory_anchor_offsets(
    meshes: Sequence[Tuple[CharacterPreviewPart, ObjMesh]],
    transform: PreviewTransform,
    pre_offsets: Dict[str, Tuple[float, float, float]],
) -> Dict[str, Tuple[float, float, float]]:
    body_bounds: list[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = []
    head_bounds: list[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = []
    hair_bounds: list[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = []
    for part, mesh in meshes:
        role = str(part.role or "")
        source_key = str(Path(part.obj_path).resolve()).lower()
        bounds = _offset_bounds(_part_transformed_bounds(part, mesh, transform), pre_offsets.get(source_key, (0.0, 0.0, 0.0)))
        if role == "body":
            body_bounds.append(bounds)
        elif role in {"face", "head", "eye", "eyeline", "eyebrow", "noseline"}:
            head_bounds.append(bounds)
        elif _is_hair_role(role):
            hair_bounds.append(bounds)
            head_bounds.append(bounds)

    if not body_bounds and not head_bounds and not hair_bounds:
        return {}

    body_lo, body_hi = _merge_bounds(body_bounds) if body_bounds else ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    head_lo, head_hi = _merge_bounds(head_bounds) if head_bounds else (body_lo, body_hi)
    hair_lo, hair_hi = _merge_bounds(hair_bounds) if hair_bounds else (head_lo, head_hi)
    body_height = max(1e-6, body_hi[1] - body_lo[1])
    move_unit = body_height / 100.0
    out: Dict[str, Tuple[float, float, float]] = {}

    for part, mesh in meshes:
        if not str(part.role or "").startswith("accessory"):
            continue
        parent_key = str(part.parent_key or "").strip().lower()
        if not parent_key:
            continue
        source_key = str(Path(part.obj_path).resolve()).lower()
        lo, hi = _part_transformed_bounds(part, mesh, transform)
        center = _bounds_center(lo, hi)
        anchor = _anchor_for_parent_key(parent_key, part.role, body_lo, body_hi, head_lo, head_hi, hair_lo, hair_hi)
        add = tuple(float(v) * move_unit for v in _float3_tuple(part.add_move_position, default=(0.0, 0.0, 0.0)))
        target = (anchor[0] + add[0], anchor[1] + add[1], anchor[2] + add[2])
        out[source_key] = (target[0] - center[0], target[1] - center[1], target[2] - center[2])
    return out


def _dynamic_symmetry_offsets(
    meshes: Sequence[Tuple[CharacterPreviewPart, ObjMesh]],
    transform: PreviewTransform,
    pre_offsets: Dict[str, Tuple[float, float, float]],
) -> Dict[str, Tuple[float, float, float]]:
    by_role: Dict[str, List[Tuple[CharacterPreviewPart, ObjMesh, Tuple[float, float, float], Tuple[float, float, float]]]] = defaultdict(list)
    for part, mesh in meshes:
        role = str(part.role or "")
        if role not in {"gloves", "shoes"}:
            continue
        source_key = str(Path(part.obj_path).resolve()).lower()
        bounds = _offset_bounds(_part_transformed_bounds(part, mesh, transform), pre_offsets.get(source_key, (0.0, 0.0, 0.0)))
        by_role[role].append((part, mesh, bounds[0], bounds[1]))

    out: Dict[str, Tuple[float, float, float]] = {}
    for role, items in by_role.items():
        if len(items) < 2:
            continue
        centers = [_bounds_center(lo, hi) for _, _, lo, hi in items]
        signs = [1 if center[0] > 0.02 else -1 if center[0] < -0.02 else 0 for center in centers]
        if not signs or 0 in signs or len(set(signs)) != 1:
            continue
        ordered = sorted(zip(items, centers), key=lambda item: (item[0][0].source_path_id, item[0][0].obj_path))
        half = len(ordered) // 2
        if half <= 0:
            continue
        for (part, _mesh, _lo, _hi), center in ordered[half:]:
            if abs(center[0]) < 0.05:
                continue
            source_key = str(Path(part.obj_path).resolve()).lower()
            out[source_key] = (-2.0 * center[0], 0.0, 0.0)
    return out


def _anchor_for_parent_key(
    parent_key: str,
    role: str,
    body_lo: Tuple[float, float, float],
    body_hi: Tuple[float, float, float],
    head_lo: Tuple[float, float, float],
    head_hi: Tuple[float, float, float],
    hair_lo: Tuple[float, float, float],
    hair_hi: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    parent = str(parent_key or "").lower()
    head = _bounds_center(head_lo, head_hi)
    hair = _bounds_center(hair_lo, hair_hi)
    body = _bounds_center(body_lo, body_hi)
    if "hair_twin_r" in parent:
        return (hair_hi[0], hair[1], hair[2])
    if "hair_twin_l" in parent:
        return (hair_lo[0], hair[1], hair[2])
    if "hair" in parent:
        return hair
    if "headside" in parent:
        return (head[0], head_lo[1] + (head_hi[1] - head_lo[1]) * 0.46, head[2])
    if "headtop" in parent or "forehead" in parent:
        return (head[0], head_hi[1], head[2])
    if "face" in parent or "eye" in parent or "mouth" in parent or "nose" in parent:
        return (head[0], head_lo[1] + (head_hi[1] - head_lo[1]) * 0.48, head_lo[2])
    if "neck" in parent:
        return (body[0], body_lo[1] + (body_hi[1] - body_lo[1]) * 0.86, body[2])
    if "chest" in parent or "bust" in parent or "mune" in parent:
        return (body[0], body_lo[1] + (body_hi[1] - body_lo[1]) * 0.70, body_lo[2])
    if "waist" in parent or "kosi" in parent or "pelvis" in parent:
        return (body[0], body_lo[1] + (body_hi[1] - body_lo[1]) * 0.52, body[2])
    if "leg" in parent or "knee" in parent or "thigh" in parent:
        return (body[0], body_lo[1] + (body_hi[1] - body_lo[1]) * 0.30, body[2])
    if "foot" in parent or "ankle" in parent:
        return (body[0], body_lo[1] + (body_hi[1] - body_lo[1]) * 0.08, body[2])
    if str(role or "") in {"accessory_hair_pin", "accessory_headtop", "accessory_face"}:
        return head
    return body


def _merge_bounds(
    bounds: Sequence[Tuple[Tuple[float, float, float], Tuple[float, float, float]]],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    mins = tuple(min(item[0][axis] for item in bounds) for axis in range(3))
    maxs = tuple(max(item[1][axis] for item in bounds) for axis in range(3))
    return mins, maxs


def _offset_bounds(
    bounds: Tuple[Tuple[float, float, float], Tuple[float, float, float]],
    offset: Tuple[float, float, float],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    lo, hi = bounds
    return (
        (lo[0] + offset[0], lo[1] + offset[1], lo[2] + offset[2]),
        (hi[0] + offset[0], hi[1] + offset[1], hi[2] + offset[2]),
    )


def _bounds_center(
    lo: Tuple[float, float, float],
    hi: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    return ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)


def _float3_tuple(value: object, *, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return default
    try:
        return (float(value[0]), float(value[1]), float(value[2]))
    except Exception:
        return default


def _quat4_tuple(value: object) -> Tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 4:
        return (0.0, 0.0, 0.0, 1.0)
    try:
        return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
    except Exception:
        return (0.0, 0.0, 0.0, 1.0)


def _is_hair_role(role: str) -> bool:
    return role in {"hair", "hair_front", "hair_back", "hair_side"}


def _clamp(value: float, low: float, high: float) -> float:
    return max(float(low), min(float(high), float(value)))


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _transformed_bounds(
    mesh: ObjMesh,
    transform: PreviewTransform,
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    lo, hi = mesh.bounds()
    corners = (
        (lo[0], lo[1], lo[2]),
        (lo[0], lo[1], hi[2]),
        (lo[0], hi[1], lo[2]),
        (lo[0], hi[1], hi[2]),
        (hi[0], lo[1], lo[2]),
        (hi[0], lo[1], hi[2]),
        (hi[0], hi[1], lo[2]),
        (hi[0], hi[1], hi[2]),
    )
    points = [_apply_point(point, transform.scale, transform.offset) for point in corners]
    mins = tuple(min(point[i] for point in points) for i in range(3))
    maxs = tuple(max(point[i] for point in points) for i in range(3))
    return mins, maxs


def _part_transformed_bounds(
    part: CharacterPreviewPart,
    mesh: ObjMesh,
    transform: PreviewTransform,
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    lo, hi = mesh.bounds()
    unity_position, unity_rotation, unity_scale = _unity_mesh_transform_for_part(part)
    corners = (
        (lo[0], lo[1], lo[2]),
        (lo[0], lo[1], hi[2]),
        (lo[0], hi[1], lo[2]),
        (lo[0], hi[1], hi[2]),
        (hi[0], lo[1], lo[2]),
        (hi[0], lo[1], hi[2]),
        (hi[0], hi[1], lo[2]),
        (hi[0], hi[1], hi[2]),
    )
    points = [
        _apply_point(_apply_unity_trs(point, unity_position, unity_rotation, unity_scale), transform.scale, transform.offset)
        for point in corners
    ]
    mins = tuple(min(point[i] for point in points) for i in range(3))
    maxs = tuple(max(point[i] for point in points) for i in range(3))
    return mins, maxs


def _add_offsets(
    a: Tuple[float, float, float],
    b: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    return (float(a[0]) + float(b[0]), float(a[1]) + float(b[1]), float(a[2]) + float(b[2]))


def _has_nonzero_offset(offset: Tuple[float, float, float]) -> bool:
    return any(abs(float(value)) > 1e-8 for value in offset)


def _copy_mtl_and_textures(source_obj: Path, mtl_name: str, target_dir: Path, warnings: List[str]) -> str:
    mtl_path = (source_obj.parent / mtl_name).resolve()
    if not mtl_path.exists():
        return ""
    target = _unique_path(target_dir, mtl_path.stem, mtl_path.suffix or ".mtl")
    try:
        _copy_mtl_with_local_textures(mtl_path, target, warnings)
        _copy_kk_shader_sidecar(mtl_path, target, warnings)
        return target.name
    except Exception as exc:
        warnings.append(f"???? MTL ???{mtl_path} | {exc}")
        return ""


def _copy_mtl_with_local_textures(mtl_path: Path, target: Path, warnings: List[str]) -> None:
    try:
        lines = mtl_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        shutil.copyfile(mtl_path, target)
        return

    out_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        if not lower.startswith(("map_kd ", "map_d ", "map_bump ", "bump ")):
            out_lines.append(line)
            continue
        chunks = stripped.split(maxsplit=1)
        raw = chunks[1].strip().strip('"') if len(chunks) > 1 else ""
        if not raw:
            out_lines.append(line)
            continue
        tex = (mtl_path.parent / raw).resolve()
        if not tex.exists() or not tex.is_file():
            out_lines.append(line)
            continue
        try:
            texture_target = _unique_path(target.parent, tex.stem, tex.suffix or ".png")
            shutil.copyfile(tex, texture_target)
            keyword = chunks[0]
            out_lines.append(f"{keyword} {texture_target.name}")
        except Exception as exc:
            warnings.append(f"?????????{tex} | {exc}")
            out_lines.append(line)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def _copy_kk_shader_sidecar(source_mtl: Path, target_mtl: Path, warnings: List[str]) -> None:
    source = source_mtl.with_suffix(".kkshader.json")
    if not source.exists() or not source.is_file():
        return
    target = target_mtl.with_suffix(".kkshader.json")
    try:
        shutil.copyfile(source, target)
    except Exception as exc:
        warnings.append(f"Failed to copy KK shader sidecar: {source} | {exc}")


def _visible_by_default(role: str, *, hide_unknown: bool) -> bool:
    role_key = str(role or "unknown")
    if hide_unknown and role_key == "unknown":
        return False
    return bool(_ROLE_VISIBILITY_DEFAULT.get(role_key, True))


def _safe_stem(value: str) -> str:
    text = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(value or "part"))
    return text.strip("._-")[:100] or "part"


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    base = _safe_stem(stem)
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    path = directory / f"{base}{suffix}"
    index = 2
    while path.exists():
        path = directory / f"{base}_{index}{suffix}"
        index += 1
    return path


def _write_assembly_manifest(report: CharacterPreviewAssemblyReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "character_assembly_manifest.json").write_text(character_preview_assembly_report_to_json(report), encoding="utf-8")
    (out_dir / "character_assembly_manifest.md").write_text(character_preview_assembly_report_to_text(report), encoding="utf-8")
    (out_dir / "assembled_obj_paths.txt").write_text("\n".join(report.obj_paths), encoding="utf-8")
    (out_dir / "visible_obj_paths.txt").write_text("\n".join(report.visible_obj_paths), encoding="utf-8")
    (out_dir / "preview_groups.json").write_text(json.dumps(_preview_groups(report), ensure_ascii=False, indent=2), encoding="utf-8")


def _preview_groups(report: CharacterPreviewAssemblyReport) -> dict:
    return {
        "schema": "onion-koi-character-assembly-groups-v1",
        "assembly_dir": report.assembly_dir,
        "visibility_groups": report.visibility_groups,
        "roles": [
            {
                "role": role,
                "label": _ROLE_GROUP_LABELS.get(role, role),
                "count": report.role_counts.get(role, 0),
                "part_indices": report.visibility_groups.get(role, []),
                "visible_by_default": any(
                    part.visible for part in report.parts if part.role == role
                ),
            }
            for role in sorted(report.visibility_groups.keys())
        ],
    }


def character_preview_assembly_report_to_json(report: CharacterPreviewAssemblyReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def character_preview_assembly_report_to_text(report: CharacterPreviewAssemblyReport) -> str:
    lines: List[str] = []
    lines.append(tr("report.character_preview_assembly_report_to_text.text_6574d4c515"))
    lines.append("")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.game_title, value2=report.game))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_ad1f720fd5", value1=report.preview_dir))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_f5ceb71b8a", value1=report.assembly_dir))
    lines.append(
        tr("report.character_preview_assembly_report_to_text.text_7b230d9505", value1=report.assembled_count, value2=report.visible_count, value3=report.vertex_count, value4=report.triangle_count)
    )
    lines.append(
        tr("report.character_preview_assembly_report_to_text.text_0f9a549930", value1=report.transform.scale, value2=tuple((round(v, 6) for v in report.transform.offset)), value3=tuple((round(v, 6) for v in report.transform.source_bounds_min)), value4=tuple((round(v, 6) for v in report.transform.source_bounds_max)))
    )
    if report.group_counts:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_e14c2915ed") + ", ".join(f"{k}={v}" for k, v in sorted(report.group_counts.items())))
    if report.role_counts:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_45f7ed4341") + ", ".join(f"{k}={v}" for k, v in sorted(report.role_counts.items())))
    lines.append("")
    if report.parts:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_d40380acc3"))
        for part in report.parts:
            visible = tr("report.character_preview_assembly_report_to_text.text_71b6771bc7") if part.visible else tr("report.scene_info_to_text.text_bb0e7e01aa")
            label = _ROLE_GROUP_LABELS.get(part.role, part.role)
            lines.append(f"### {part.index + 1}. {part.display_name}")
            lines.append(tr("report.character_preview_assembly_report_to_text.text_362e7511fd", value1=label, value2=part.role, value3=visible, value4=part.load_order))
            lines.append(f"- ID：{part.item_id} | List：{part.list_name or '-'}")
            if part.parent_key:
                lines.append(f"- ParentKey：{part.parent_key}")
                lines.append(
                    f"- AddMove：pos={tuple(round(v, 6) for v in part.add_move_position)}, "
                    f"rot={tuple(round(v, 6) for v in part.add_move_rotation)}, "
                    f"scale={tuple(round(v, 6) for v in part.add_move_scale)}"
                )
            if part.main_ab:
                lines.append(f"- MainAB：{part.main_ab}")
            if part.main_data:
                lines.append(f"- MainData：{part.main_data}")
            lines.append(tr("report.character_preview_assembly_report_to_text.text_f88286f862", value1=part.source_obj_path))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_426f47e2ec", value1=part.assembled_obj_path))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_ce3fcc9338", value1=part.vertex_count, value2=part.triangle_count))
            if part.placement_role:
                lines.append(tr("report.character_preview_assembly_report_to_text.text_87557d30d5", value1=part.placement_role, value2=tuple((round(v, 6) for v in part.placement_offset))))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_d0502e6c7d", value1=tuple((round(v, 6) for v in part.original_bounds_min)), value2=tuple((round(v, 6) for v in part.original_bounds_max))))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_76ac4411fd", value1=tuple((round(v, 6) for v in part.assembled_bounds_min)), value2=tuple((round(v, 6) for v in part.assembled_bounds_max))))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_5a1c7146c9", value1=part.match_kind, value2=part.score))
            if part.note:
                lines.append(tr("report.character_preview_assembly_report_to_text.text_3833cc1e5e", value1=part.note))
            lines.append("")
    if report.visible_obj_paths:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_40e810b575"))
        for path in report.visible_obj_paths:
            lines.append(f"- {path}")
        lines.append("")
    if report.diagnostics:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_91b4a12c51"))
        for item in report.diagnostics[:100]:
            lines.append(f"- {item}")
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_cda4950d84"))
        for item in report.warnings[:100]:
            lines.append(f"- {item}")
    return "\n".join(lines)


def save_character_preview_assembly_report(report: CharacterPreviewAssemblyReport, target: str | Path) -> None:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(character_preview_assembly_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(character_preview_assembly_report_to_text(report), encoding="utf-8")
