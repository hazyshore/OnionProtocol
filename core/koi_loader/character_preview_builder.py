from __future__ import annotations


from app.i18n import tr
import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .obj_preview import load_obj_mesh
from .custom_coordinate_parser import parse_character_card_ids
from .precise_asset_exporter import PreciseAssetExportReport, PreciseExportedAsset, PreciseTargetExportReport


@dataclass
class CharacterPreviewPart:
    """One OBJ selected for the character-card driven preview scene."""

    group: str
    slot_index: int
    slot_name: str
    item_id: int
    list_name: str = ""
    main_ab: str = ""
    main_data: str = ""
    source_path_id: str = ""
    obj_path: str = ""
    display_name: str = ""
    source_name: str = ""
    match_kind: str = ""
    vertex_count: int = 0
    triangle_count: int = 0
    score: float = 0.0
    role: str = ""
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
    load_order: int = 999
    geometry_key: str = ""
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharacterPreviewBuildReport:
    """A lightweight scene manifest for one-click character preview.

    This report intentionally does not try to rebuild Unity's full hierarchy or
    bone bindings. It selects the most useful exported OBJ parts and writes a
    manifest that the existing preview widgets can load directly.
    """

    card_path: str
    game: str
    game_title: str
    export_dir: str
    preview_dir: str
    source_export_report: str = ""
    selected_count: int = 0
    skipped_count: int = 0
    duplicate_skipped_count: int = 0
    tiny_skipped_count: int = 0
    fallback_skipped_count: int = 0
    mesh_count: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    obj_paths: List[str] = field(default_factory=list)
    parts: List[CharacterPreviewPart] = field(default_factory=list)
    group_counts: Dict[str, int] = field(default_factory=dict)
    role_counts: Dict[str, int] = field(default_factory=dict)
    face_style: Dict[str, Any] = field(default_factory=dict)
    face_texture_hints: Dict[str, List[str]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_GROUP_PRIORITY = {
    "body": 0,
    "face": 1,
    "head": 1,
    "hair": 2,
    "clothes": 3,
    "composite_clothes": 3,
    "coordinate": 3,
    "accessory": 4,
}

_SLOT_HINT_PRIORITY = {
    "base": 0,
    "body": 0,
    "head": 1,
    "face": 1,
    "front": 2,
    "maegami": 2,
    "back": 3,
    "ushiro": 3,
    "side": 4,
    "hair": 4,
    "top": 10,
    "jacket": 10,
    "shirt": 10,
    "bottom": 20,
    "skirt": 20,
    "bra": 30,
    "shorts": 31,
    "gloves": 40,
    "pantyhose": 41,
    "socks": 42,
    "shoes": 50,
    "shoe": 50,
}

_MATCH_SCORE = {
    "referenced": 120.0,
    "head_base": 116.0,
    "exact": 110.0,
    "name_related": 82.0,
    "trusted_same_bundle_fallback": 72.0,
    "candidate": 58.0,
    "same_bundle_fallback": 18.0,
}

_ROLE_LOAD_ORDER = {
    "body": 0,
    "face": 5,
    "eye": 6,
    "eyeline": 7,
    "eyebrow": 7,
    "noseline": 7,
    "head": 8,
    "hair_front": 20,
    "hair_back": 22,
    "hair_side": 24,
    "hair": 26,
    "clothes_top": 40,
    "clothes_bottom": 45,
    "underwear": 50,
    "gloves": 55,
    "legwear": 60,
    "shoes": 70,
    "accessory_hair_pin": 82,
    "accessory_headtop": 84,
    "accessory_face": 86,
    "accessory_neck": 88,
    "accessory_chest": 89,
    "accessory_back": 90,
    "accessory_waist": 91,
    "accessory_arm": 92,
    "accessory_hand": 93,
    "accessory_leg": 94,
    "accessory_foot": 95,
    "accessory_body": 96,
    "accessory": 98,
    "unknown": 999,
}

_ACCESSORY_PARENT_ROLE_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("accessory_hair_pin", ("hair", "kami")),
    ("accessory_headtop", ("headtop", "head", "forehead")),
    ("accessory_face", ("face", "eye", "mouth", "nose", "ear", "megane")),
    ("accessory_neck", ("neck", "n_neck")),
    ("accessory_chest", ("chest", "breast", "bust", "mune")),
    ("accessory_back", ("back", "spine", "shoulder")),
    ("accessory_waist", ("waist", "kosi", "hip", "pelvis")),
    ("accessory_arm", ("arm", "elbo", "wrist")),
    ("accessory_hand", ("hand", "finger")),
    ("accessory_leg", ("leg", "thigh", "knee", "calf")),
    ("accessory_foot", ("foot", "ankle")),
    ("accessory_body", ("body", "dou")),
)

_TRUSTED_FALLBACK_ROLES = {
    "hair_front",
    "hair_back",
    "hair_side",
    "hair",
    "clothes_top",
    "clothes_bottom",
    "underwear",
    "gloves",
    "legwear",
    "shoes",
}

_FALLBACK_TOKEN_STOPWORDS = {
    "a",
    "b",
    "c",
    "cf",
    "cm",
    "co",
    "f",
    "m",
    "o",
    "p",
}

# Meshes below this are usually empty helpers, collision slivers or exporter
# ghosts. Keep the threshold intentionally tiny so small accessories survive.
_DEFAULT_MIN_VERTICES = 3
_DEFAULT_MIN_TRIANGLES = 1


def build_character_preview_from_precise_export(
    export_report: PreciseAssetExportReport,
    preview_dir: str | Path | None = None,
    *,
    max_meshes: int = 32,
    per_target_limit: int = 2,
    include_fallback: bool = False,
    copy_selected_objs: bool = False,
    min_vertices: int = _DEFAULT_MIN_VERTICES,
    min_triangles: int = _DEFAULT_MIN_TRIANGLES,
) -> CharacterPreviewBuildReport:
    """Build a one-click preview manifest from precise exported OBJ assets.

    Args:
        export_report: Result from ``export_precise_character_assets``.
        preview_dir: Directory where manifest files are written. Defaults to a
            ``one_click_preview`` child of the export directory.
        max_meshes: Global OBJ limit to keep the UI responsive.
        per_target_limit: How many OBJ candidates to keep from one card slot.
            Hair and clothing slots may keep more when the candidate quality is
            high, because a single KK/KKS part can export as several Meshes.
        include_fallback: Include low-confidence same-bundle fallbacks. The UI
            default should stay False to avoid summoning a whole prop closet.
        copy_selected_objs: If True, selected OBJ files are copied into
            ``preview_dir/objs`` with best-effort MTL/texture sidecars.
        min_vertices/min_triangles: Drop near-empty OBJ exports from the preview
            manifest while keeping them in the raw export report.
    """

    out_root = Path(export_report.output_dir or ".")
    scene_dir = Path(preview_dir) if preview_dir else out_root / "one_click_preview"
    scene_dir.mkdir(parents=True, exist_ok=True)

    report = CharacterPreviewBuildReport(
        card_path=export_report.card_path,
        game=export_report.game,
        game_title=export_report.game_title,
        export_dir=str(out_root),
        preview_dir=str(scene_dir),
        warnings=list(export_report.warnings),
    )

    if export_report.card_path:
        try:
            parsed_card = parse_character_card_ids(export_report.card_path, game=export_report.game)
            report.face_style = parsed_card.custom.face_style.to_dict()
            report.face_texture_hints = parsed_card.custom.face_style.texture_hints()
            face = parsed_card.custom.face_style
            report.diagnostics.append(
                "face_style="
                f"head={face.head_id} eyebrow={face.eyebrow_id} "
                f"pupil={','.join(str(pid) for pid in face.pupil_ids) or '0'} "
                f"eyeline={face.eyeline_up_id}/{face.eyeline_down_id}"
            )
        except Exception as exc:
            report.warnings.append(f"Failed to parse face style from card: {exc}")

    raw_candidates = _mesh_candidates(export_report, include_fallback=include_fallback)
    if not raw_candidates:
        report.warnings.append(tr("report.build_character_preview_from_precise_export.text_27a7bf2fe9"))
        _write_preview_manifest(report, scene_dir)
        return report

    candidates: List[CharacterPreviewPart] = []
    seen_geometry: set[str] = set()
    for part in raw_candidates:
        if int(part.vertex_count or 0) < min_vertices or int(part.triangle_count or 0) < min_triangles:
            report.tiny_skipped_count += 1
            continue
        if part.match_kind == "same_bundle_fallback" and not include_fallback:
            report.fallback_skipped_count += 1
            continue
        key = part.geometry_key or _mesh_geometry_key(part)
        if key in seen_geometry:
            report.duplicate_skipped_count += 1
            continue
        seen_geometry.add(key)
        candidates.append(part)

    if not candidates:
        report.warnings.append(tr("report.build_character_preview_from_precise_export.text_ae142de963"))
        _write_preview_manifest(report, scene_dir)
        return report

    grouped: Dict[Tuple[str, int, int, str], List[CharacterPreviewPart]] = defaultdict(list)
    for part in candidates:
        key = (part.group, part.slot_index, part.item_id, part.main_data)
        grouped[key].append(part)

    selected: List[CharacterPreviewPart] = []
    # First keep one representative from every resolved target, then spend the
    # remaining budget on multi-mesh hair/clothes/accessories. This keeps late
    # MoreAccessories slots visible instead of letting early hair slots consume
    # the whole preview budget.
    ordered_keys = sorted(grouped, key=lambda k: (_group_order(k[0]), k[1], k[2], k[3]))
    ranked_groups: List[Tuple[Tuple[str, int, int, str], List[CharacterPreviewPart], int]] = []
    for key in ordered_keys:
        bucket = grouped[key]
        bucket.sort(key=lambda p: (-p.score, p.load_order, -p.vertex_count, -p.triangle_count, p.obj_path))
        bucket_limit = _dynamic_target_limit(bucket[0], per_target_limit)
        ranked_groups.append((key, bucket, bucket_limit))
        if bucket:
            selected.append(bucket[0])
            if len(selected) >= max_meshes:
                break

    if len(selected) < max_meshes:
        selected_paths = {str(Path(part.obj_path).resolve()).lower() for part in selected if part.obj_path}
        for _key, bucket, bucket_limit in ranked_groups:
            for part in bucket[1:bucket_limit]:
                path_key = str(Path(part.obj_path).resolve()).lower() if part.obj_path else ""
                if path_key and path_key in selected_paths:
                    continue
                if path_key:
                    selected_paths.add(path_key)
                selected.append(part)
                if len(selected) >= max_meshes:
                    break
            if len(selected) >= max_meshes:
                break

    selected.sort(key=lambda p: (p.load_order, _group_order(p.group), _slot_order(p.slot_name), p.slot_index, -p.score, p.obj_path))

    report.skipped_count = max(0, len(raw_candidates) - len(selected))
    if copy_selected_objs:
        selected = [_copy_part_obj(part, scene_dir / "objs", report.warnings) for part in selected]

    report.parts = selected
    report.obj_paths = [part.obj_path for part in selected if part.obj_path]
    report.selected_count = len(report.parts)
    report.mesh_count = len(report.parts)
    report.vertex_count = sum(max(0, int(part.vertex_count)) for part in report.parts)
    report.triangle_count = sum(max(0, int(part.triangle_count)) for part in report.parts)
    report.group_counts = dict(Counter(part.group or "unknown" for part in report.parts))
    report.role_counts = dict(Counter(part.role or "unknown" for part in report.parts))

    fallback_total = sum(
        1
        for target in export_report.targets
        for item in target.items
        if item.ok and item.kind == "mesh" and item.output_path and item.match_kind == "same_bundle_fallback"
        and not _trusted_fallback_reason(target, item, _role_for_item(item))
    )
    if fallback_total and not include_fallback:
        report.warnings.append(tr("report.build_character_preview_from_precise_export.text_6749bcb8d0", value1=fallback_total))
    if report.duplicate_skipped_count:
        report.diagnostics.append(tr("report.build_character_preview_from_precise_export.text_72034b27e3", value1=report.duplicate_skipped_count))
    if report.tiny_skipped_count:
        report.diagnostics.append(tr("report.build_character_preview_from_precise_export.text_dc491ca1e2", value1=report.tiny_skipped_count))
    if len(selected) >= max_meshes and len(candidates) > len(selected):
        report.warnings.append(tr("report.build_character_preview_from_precise_export.text_e7b88ba582", value1=max_meshes))

    _write_preview_manifest(report, scene_dir)
    return report


def _mesh_candidates(export_report: PreciseAssetExportReport, *, include_fallback: bool) -> List[CharacterPreviewPart]:
    out: List[CharacterPreviewPart] = []
    seen_paths: set[str] = set()
    for target in export_report.targets:
        for item in target.items:
            if not item.ok or item.kind != "mesh" or not item.output_path:
                continue
            path = Path(item.output_path)
            if not path.exists():
                continue
            role = _role_for_item(item)
            match_kind = item.match_kind
            fallback_reason = ""
            if item.match_kind == "same_bundle_fallback" and not include_fallback:
                fallback_reason = _trusted_fallback_reason(target, item, role)
                if not fallback_reason:
                    # Counted later from raw export report so the user still sees why
                    # a seemingly exported mesh did not enter the scene.
                    continue
                match_kind = "trusted_same_bundle_fallback"
            norm_path = str(path.resolve()).lower()
            if norm_path in seen_paths:
                continue
            seen_paths.add(norm_path)
            vertex_count = int(item.vertex_count or 0)
            triangle_count = int(item.triangle_count or 0)
            if vertex_count <= 0 or triangle_count <= 0:
                mesh = load_obj_mesh(path)
                vertex_count = mesh.vertex_count
                triangle_count = mesh.face_count
            parent_key = str(getattr(item, "parent_key", "") or "")
            if not parent_key and role.startswith("accessory"):
                parent_key = _accessory_parent_key(f"{item.slot_name} {item.main_data}")
            score = _score_mesh_item(item, role, match_kind=match_kind, vertex_count=vertex_count, triangle_count=triangle_count)
            note = _note_for_item(item)
            if fallback_reason:
                note = f"{note}; trusted_fallback={fallback_reason}" if note else f"trusted_fallback={fallback_reason}"
            part = CharacterPreviewPart(
                group=item.group,
                slot_index=item.slot_index,
                slot_name=item.slot_name,
                item_id=item.item_id,
                list_name=item.list_name,
                main_ab=item.main_ab,
                main_data=item.main_data,
                source_path_id=item.path_id,
                obj_path=str(path),
                display_name=_display_name_for_item(item, role),
                source_name=item.name,
                match_kind=match_kind,
                vertex_count=vertex_count,
                triangle_count=triangle_count,
                score=score,
                role=role,
                parent_key=parent_key,
                accessory_type_id=int(getattr(item, "accessory_type_id", 0) or 0),
                add_move_position=_coerce_float3(getattr(item, "add_move_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
                add_move_rotation=_coerce_float3(getattr(item, "add_move_rotation", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
                add_move_scale=_coerce_float3(getattr(item, "add_move_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
                renderer_path_id=str(getattr(item, "renderer_path_id", "") or ""),
                renderer_type=str(getattr(item, "renderer_type", "") or ""),
                game_object_path_id=str(getattr(item, "game_object_path_id", "") or ""),
                game_object_name=str(getattr(item, "game_object_name", "") or ""),
                transform_path_id=str(getattr(item, "transform_path_id", "") or ""),
                transform_path=str(getattr(item, "transform_path", "") or ""),
                transform_local_position=_coerce_float3(getattr(item, "transform_local_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
                transform_local_rotation=_coerce_quat4(getattr(item, "transform_local_rotation", (0.0, 0.0, 0.0, 1.0))),
                transform_local_scale=_coerce_float3(getattr(item, "transform_local_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
                transform_world_position=_coerce_float3(getattr(item, "transform_world_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
                transform_world_rotation=_coerce_quat4(getattr(item, "transform_world_rotation", (0.0, 0.0, 0.0, 1.0))),
                transform_world_scale=_coerce_float3(getattr(item, "transform_world_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
                material_path_ids=[str(value) for value in (getattr(item, "material_path_ids", []) or [])],
                root_bone_path_id=str(getattr(item, "root_bone_path_id", "") or ""),
                bone_count=int(getattr(item, "bone_count", 0) or 0),
                load_order=_ROLE_LOAD_ORDER.get(role, 999),
                note=note,
            )
            part.geometry_key = _mesh_geometry_key(part)
            out.append(part)
    return out


def _score_mesh_item(
    item: PreciseExportedAsset,
    role: str = "",
    *,
    match_kind: str | None = None,
    vertex_count: int | None = None,
    triangle_count: int | None = None,
) -> float:
    vertices = int(item.vertex_count if vertex_count is None else vertex_count or 0)
    triangles = int(item.triangle_count if triangle_count is None else triangle_count or 0)
    effective_match_kind = match_kind or item.match_kind
    score = _MATCH_SCORE.get(effective_match_kind, 50.0)
    score += max(0, min(vertices, 50_000)) / 5000.0
    score += max(0, min(triangles, 80_000)) / 10000.0
    score -= _slot_order(item.slot_name) / 100.0

    # Prefer meshes whose name echoes the MainData suffix. It is a tiny nudge,
    # not a hard rule, because KK/KKS object names are not perfectly uniform.
    main_suffix = _numeric_suffix(item.main_data)
    source_norm = _norm_text(item.name)
    if main_suffix and main_suffix in str(item.name or ""):
        score += 8.0
    if item.main_data and _norm_text(item.main_data) in source_norm:
        score += 10.0
    if role.startswith("hair") and any(token in source_norm for token in ("hair", "kami")):
        score += 4.0
    if role.startswith("clothes") and any(token in source_norm for token in ("top", "bot", "cloth", "skirt", "wear")):
        score += 4.0
    if role == "shoes" and any(token in source_norm for token in ("shoe", "shoes")):
        score += 4.0
    if vertices <= 0 or triangles <= 0:
        score -= 100.0
    elif vertices < 20:
        score -= 8.0
    if role in {"head", "face"} and any(token in source_norm for token in ("gag", "namida", "tooth", "tang", "canine")):
        score -= 35.0
    if effective_match_kind == "same_bundle_fallback":
        score -= 35.0
    return score


def _trusted_fallback_reason(target: PreciseTargetExportReport, item: PreciseExportedAsset, role: str) -> str:
    if role not in _TRUSTED_FALLBACK_ROLES:
        return ""
    candidate_count = int(target.candidate_mesh_count or 0)
    exported_count = int(target.exported_mesh_count or 0)
    if role in {"hair_front", "hair_back", "hair_side", "hair"} and candidate_count <= 4 and exported_count <= 4:
        if any(token in _norm_text(item.name) for token in ("hair", "kami")):
            return "hair_family_fallback"
    if int(target.candidate_mesh_count or 0) != 1 or int(target.exported_mesh_count or 0) != 1:
        return ""
    mesh_tokens = _meaningful_tokens(item.name)
    target_tokens = _meaningful_tokens(f"{item.list_name} {item.main_data} {item.slot_name} {target.name}")
    overlap = sorted(mesh_tokens & target_tokens)
    if not overlap:
        return ""
    return f"single_mesh_token_overlap:{','.join(overlap[:4])}"


def _meaningful_tokens(value: str) -> set[str]:
    raw_tokens = re.split(r"[^a-z0-9]+", _norm_text_with_separators(value))
    out: set[str] = set()
    for token in raw_tokens:
        if len(token) < 3 or token.isdigit() or token in _FALLBACK_TOKEN_STOPWORDS:
            continue
        out.add(token)
        alpha_prefix = re.sub(r"\d+$", "", token)
        if len(alpha_prefix) >= 3 and alpha_prefix not in _FALLBACK_TOKEN_STOPWORDS:
            out.add(alpha_prefix)
    return out


def _norm_text_with_separators(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower())


def _role_for_item(item: PreciseExportedAsset) -> str:
    group = str(item.group or "").lower()
    slot = str(item.slot_name or "").lower()
    list_name = str(item.list_name or "").lower()
    source_name = str(item.name or "").lower()
    hay = f"{group} {slot} {list_name} {item.main_data} {source_name}".lower()
    if "accessory" in group or "access" in hay or "acc" in hay or "parent a_n_" in hay:
        return _accessory_role_for_item(item, hay)
    if "hair" in group or "hair" in hay or "kami" in hay:
        if any(x in hay for x in ("front", "maegami", "_f_")):
            return "hair_front"
        if any(x in hay for x in ("back", "ushiro", "_b_")):
            return "hair_back"
        if any(x in hay for x in ("side", "yoko", "_s_")):
            return "hair_side"
        return "hair"
    if any(x in hay for x in ("hitomi", "pupil", "eyehi")):
        return "eye"
    if "eyeline" in hay:
        return "eyeline"
    if any(x in hay for x in ("mayuge", "mayu", "brow")):
        return "eyebrow"
    if "noseline" in hay:
        return "noseline"
    if any(x in hay for x in ("face", "head")):
        return "face" if "face" in hay else "head"
    if "body" in hay:
        return "body"
    if any(x in hay for x in ("shoes", "shoe", "co_shoes")):
        return "shoes"
    if any(x in hay for x in ("socks", "pantyhose", "stocking", "tights")):
        return "legwear"
    if "gloves" in hay or "glove" in hay:
        return "gloves"
    if any(x in hay for x in ("bra", "shorts", "underwear")):
        return "underwear"
    if any(x in hay for x in ("top", "jacket", "shirt", "co_top")):
        return "clothes_top"
    if any(x in hay for x in ("bottom", "skirt", "pants", "co_bot")):
        return "clothes_bottom"
    if "cloth" in hay or "coordinate" in group or "clothes" in group:
        return "clothes_top"
    return "unknown"


def _accessory_role_for_item(item: PreciseExportedAsset, hay: str = "") -> str:
    text = hay or f"{item.group} {item.slot_name} {item.list_name} {item.main_data}".lower()
    parent = _accessory_parent_key(text)
    for role, tokens in _ACCESSORY_PARENT_ROLE_RULES:
        if any(token in parent for token in tokens):
            return role
    for role, tokens in _ACCESSORY_PARENT_ROLE_RULES:
        if any(token in text for token in tokens):
            return role
    return "accessory"


def _accessory_parent_key(text: str) -> str:
    match = re.search(r"parent\s+([a-z0-9_]+)", str(text or "").lower())
    return match.group(1) if match else ""


def _dynamic_target_limit(part: CharacterPreviewPart, base_limit: int) -> int:
    base = max(1, int(base_limit or 1))
    if part.role in {"hair_front", "hair_back", "hair_side", "hair"}:
        return 1
    if part.role in {"underwear", "legwear", "shoes"}:
        return 1
    if part.role in {"clothes_top", "clothes_bottom"}:
        return max(base, 2)
    if part.role in {"face", "head", "eye", "eyeline", "eyebrow", "noseline"}:
        return max(base, 8)
    if part.role in {"body"}:
        return 1
    if part.role.startswith("accessory"):
        return max(base, 2)
    return base


def _mesh_geometry_key(part: CharacterPreviewPart) -> str:
    name = _norm_text(part.source_name or Path(part.obj_path).stem)
    main = _norm_text(part.main_data)
    if str(part.role or "").startswith("accessory"):
        renderer = _norm_text(getattr(part, "renderer_path_id", "") or getattr(part, "transform_path", ""))
        return (
            f"{part.role}|slot{int(part.slot_index or 0)}|type{int(part.accessory_type_id or 0)}|"
            f"{main}|{name}|{renderer}|v{int(part.vertex_count or 0)}|t{int(part.triangle_count or 0)}"
        )
    # Keep main_data in the key so two different slots that coincidentally share
    # a generic mesh name do not erase each other.
    return f"{part.role}|{main}|{name}|v{int(part.vertex_count or 0)}|t{int(part.triangle_count or 0)}"


def _coerce_float3(value: Any, *, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return default
    out: List[float] = []
    for item in value[:3]:
        try:
            out.append(float(item))
        except Exception:
            return default
    return (out[0], out[1], out[2])


def _coerce_quat4(value: Any) -> Tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 4:
        return (0.0, 0.0, 0.0, 1.0)
    try:
        return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
    except Exception:
        return (0.0, 0.0, 0.0, 1.0)


def _display_name_for_item(item: PreciseExportedAsset, role: str = "") -> str:
    slot = item.slot_name or item.group or "part"
    name = item.name or item.main_data or Path(item.output_path).stem
    role_prefix = f"{role} | " if role else ""
    return f"{role_prefix}{slot} ID {item.item_id} | {name}"


def _note_for_item(item: PreciseExportedAsset) -> str:
    chunks = []
    if item.match_kind:
        chunks.append(f"match={item.match_kind}")
    if item.main_data:
        chunks.append(f"MainData={item.main_data}")
    if item.main_ab:
        chunks.append(f"MainAB={item.main_ab}")
    if item.bundle_path:
        chunks.append(f"Bundle={item.bundle_path}")
    return "; ".join(chunks)


def _numeric_suffix(value: str) -> str:
    text = str(value or "")
    digits = ""
    for ch in reversed(text):
        if ch.isdigit():
            digits = ch + digits
        elif digits:
            break
    return digits


def _norm_text(value: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", str(value or "").lower())


def _group_order(group: str) -> int:
    g = str(group or "").lower()
    for key, rank in _GROUP_PRIORITY.items():
        if key in g:
            return rank
    return 9


def _slot_order(slot_name: str) -> int:
    value = str(slot_name or "").lower()
    for key, rank in _SLOT_HINT_PRIORITY.items():
        if key in value:
            return rank
    return 99


def _copy_part_obj(part: CharacterPreviewPart, target_dir: Path, warnings: List[str]) -> CharacterPreviewPart:
    source = Path(part.obj_path)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = _unique_path(target_dir, f"{_safe_stem(part.display_name)}_{source.stem}", source.suffix or ".obj")
    try:
        shutil.copyfile(source, target)
        # Copy sidecar MTL and referenced texture paths when possible. The
        # original OBJ path is kept in the note for recovery.
        mtl = source.with_suffix(".mtl")
        if mtl.exists():
            mtl_target = target.with_suffix(".mtl")
            shutil.copyfile(mtl, mtl_target)
            _copy_mtl_texture_sidecars(mtl, mtl_target.parent, warnings)
        copied = CharacterPreviewPart(**part.to_dict())
        copied.obj_path = str(target)
        copied.note = (copied.note + "; " if copied.note else "") + f"copied_from={source}"
        return copied
    except Exception as exc:
        warnings.append(tr("report.copy_part_obj.text_f017f1368d", value1=source, value2=target, value3=exc))
        return part


def _copy_mtl_texture_sidecars(mtl_path: Path, target_dir: Path, warnings: List[str]) -> None:
    try:
        text = mtl_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.lower().startswith(("map_kd ", "map_d ", "map_bump ", "bump ")):
            continue
        # MTL paths may be quoted or may contain spaces. Keep a permissive last-token fallback.
        raw = stripped.split(maxsplit=1)[1].strip().strip('"') if len(stripped.split(maxsplit=1)) > 1 else ""
        if not raw:
            continue
        tex = (mtl_path.parent / raw).resolve()
        if not tex.exists() or not tex.is_file():
            continue
        try:
            target = _unique_path(target_dir, tex.stem, tex.suffix or ".png")
            shutil.copyfile(tex, target)
        except Exception as exc:
            warnings.append(tr("report.copy_mtl_texture_sidecars.text_5e1f822910", value1=tex, value2=exc))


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


def _write_preview_manifest(report: CharacterPreviewBuildReport, scene_dir: Path) -> None:
    (scene_dir / "character_preview_manifest.json").write_text(character_preview_report_to_json(report), encoding="utf-8")
    (scene_dir / "character_preview_manifest.md").write_text(character_preview_report_to_text(report), encoding="utf-8")
    (scene_dir / "obj_paths.txt").write_text("\n".join(report.obj_paths), encoding="utf-8")
    (scene_dir / "preview_load_plan.json").write_text(json.dumps(_preview_load_plan(report), ensure_ascii=False, indent=2), encoding="utf-8")


def _preview_load_plan(report: CharacterPreviewBuildReport) -> dict:
    return {
        "schema": "onion-koi-character-preview-v2",
        "card_path": report.card_path,
        "game": report.game,
        "preview_dir": report.preview_dir,
        "mesh_count": report.mesh_count,
        "vertex_count": report.vertex_count,
        "triangle_count": report.triangle_count,
        "group_counts": report.group_counts,
        "role_counts": report.role_counts,
        "parts": [
            {
                "index": index,
                "role": part.role,
                "load_order": part.load_order,
                "display_name": part.display_name,
                "obj_path": part.obj_path,
                "main_ab": part.main_ab,
                "main_data": part.main_data,
                "source_path_id": part.source_path_id,
                "list_name": part.list_name,
                "item_id": part.item_id,
                "parent_key": part.parent_key,
                "accessory_type_id": part.accessory_type_id,
                "add_move_position": list(part.add_move_position),
                "add_move_rotation": list(part.add_move_rotation),
                "add_move_scale": list(part.add_move_scale),
                "match_kind": part.match_kind,
                "score": part.score,
                "transform_hint": {"scale": 1.0, "offset": [0.0, 0.0, 0.0], "rotation": [0.0, 0.0, 0.0]},
            }
            for index, part in enumerate(report.parts)
        ],
    }


def character_preview_report_to_json(report: CharacterPreviewBuildReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def character_preview_report_to_text(report: CharacterPreviewBuildReport) -> str:
    lines: List[str] = []
    lines.append(tr("report.character_preview_report_to_text.text_d29f365496"))
    lines.append("")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.game_title, value2=report.game))
    lines.append(tr("report.character_preview_report_to_text.text_8d1586f957", value1=report.export_dir))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_ad1f720fd5", value1=report.preview_dir))
    lines.append(
        tr("report.character_preview_report_to_text.text_bcc43e52a9", value1=report.selected_count, value2=report.skipped_count, value3=report.duplicate_skipped_count, value4=report.tiny_skipped_count, value5=report.vertex_count, value6=report.triangle_count)
    )
    if report.group_counts:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_e14c2915ed") + ", ".join(f"{k}={v}" for k, v in sorted(report.group_counts.items())))
    if report.role_counts:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_45f7ed4341") + ", ".join(f"{k}={v}" for k, v in sorted(report.role_counts.items())))
    lines.append("")
    if report.parts:
        lines.append(tr("report.character_preview_report_to_text.text_d6f02e1bb6"))
        for index, part in enumerate(report.parts, start=1):
            lines.append(f"### {index}. {part.display_name}")
            lines.append(tr("report.character_preview_report_to_text.text_c3faea4e75", value1=part.role, value2=part.load_order))
            lines.append(tr("report.character_preview_report_to_text.text_9d061a588b", value1=part.group, value2=part.slot_index, value3=part.slot_name))
            if part.parent_key:
                lines.append(f"- ParentKey：{part.parent_key}")
            lines.append(f"- ID：{part.item_id}")
            if part.list_name:
                lines.append(f"- List：{part.list_name}")
            if part.main_ab:
                lines.append(f"- MainAB：{part.main_ab}")
            if part.main_data:
                lines.append(f"- MainData：{part.main_data}")
            lines.append(f"- OBJ：{part.obj_path}")
            lines.append(tr("report.character_preview_assembly_report_to_text.text_ce3fcc9338", value1=part.vertex_count, value2=part.triangle_count))
            lines.append(tr("report.character_preview_assembly_report_to_text.text_5a1c7146c9", value1=part.match_kind, value2=part.score))
            if part.geometry_key:
                lines.append(tr("report.character_preview_report_to_text.text_027a4ca480", value1=part.geometry_key))
            if part.note:
                lines.append(tr("report.character_preview_assembly_report_to_text.text_3833cc1e5e", value1=part.note))
            lines.append("")
    if report.obj_paths:
        lines.append(tr("report.character_preview_report_to_text.text_2c94a35ee2"))
        for path in report.obj_paths:
            lines.append(f"- {path}")
        lines.append("")
    if report.diagnostics:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_91b4a12c51"))
        for item in report.diagnostics[:80]:
            lines.append(f"- {item}")
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_preview_assembly_report_to_text.text_cda4950d84"))
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def save_character_preview_report(report: CharacterPreviewBuildReport, target: str | Path) -> None:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(character_preview_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(character_preview_report_to_text(report), encoding="utf-8")
