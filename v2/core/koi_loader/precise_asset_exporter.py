from __future__ import annotations


from app.i18n import tr
import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .asset_exporter import (
    _inject_obj_material,
    _material_diffuse_color,
    _material_texture_candidates,
    _save_image_preview,
    _save_mesh_obj,
    _safe_filename,
    _unique_path,
    _write_mtl,
)
from .base_asset_resolver import CharacterResourceResolveReport, ResolvedKoiResource
from .base_bundle_locator import PreciseBundleLocateReport, resolve_main_ab_path
from .custom_coordinate_parser import parse_character_card_ids
from .face_style_parser import ParsedFaceStyle
from .game_profiles import get_game_profile
from .unity_asset_reader import _mesh_stats, _safe_obj_name, _safe_type_name, unitypy_status
from .zipmod_preview_index import extract_zipmod_bundle


@dataclass
class PreciseExportedAsset:
    """One exported file from a MainAB/MainData-driven bundle lookup."""

    group: str
    slot_index: int
    slot_name: str
    item_id: int
    list_name: str = ""
    main_ab: str = ""
    main_data: str = ""
    kind: str = ""
    type_name: str = ""
    name: str = ""
    path_id: str = ""
    match_kind: str = "candidate"
    bundle_path: str = ""
    output_path: str = ""
    width: int = 0
    height: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    accessory_type_id: int = 0
    parent_key: str = ""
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
    ok: bool = True
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseTargetExportReport:
    """Export result for one resolved character resource target."""

    group: str
    slot_index: int
    slot_name: str
    item_id: int
    list_name: str = ""
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    bundle_path: str = ""
    status: str = "skipped"
    note: str = ""
    exact_object_count: int = 0
    referenced_object_count: int = 0
    candidate_mesh_count: int = 0
    candidate_texture_count: int = 0
    candidate_material_count: int = 0
    exported_mesh_count: int = 0
    exported_texture_count: int = 0
    exported_material_count: int = 0
    failed_count: int = 0
    accessory_type_id: int = 0
    parent_key: str = ""
    add_move_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    items: List[PreciseExportedAsset] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseAssetExportReport:
    """Full preview/export package report for character-card precise resources."""

    card_path: str
    game: str
    game_title: str
    game_root: str
    output_dir: str
    unitypy_available: bool = False
    unitypy_error: str = ""
    target_count: int = 0
    processed_target_count: int = 0
    exported_mesh_count: int = 0
    exported_texture_count: int = 0
    exported_material_count: int = 0
    failed_count: int = 0
    obj_paths: List[str] = field(default_factory=list)
    texture_paths: List[str] = field(default_factory=list)
    targets: List[PreciseTargetExportReport] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_MESH_TYPES = {"Mesh"}
_TEXTURE_TYPES = {"Texture2D", "Sprite"}
_MATERIAL_TYPES = {"Material"}
_RENDERER_TYPES = {"SkinnedMeshRenderer", "MeshRenderer", "Renderer"}
_EXACT_TYPES = {"GameObject", "MonoBehaviour", "Transform"}
_PREVIEW_DIFFUSE_TEXTURE_ROLES = {"diffuse_candidate", "line", "alpha"}
_PREVIEW_DIFFUSE_TEXTURE_PROPS = ("_MainTex", "_MainTex02", "_ColorMask", "_ColorMask02", "_DetailMask", "_LineMask", "_AlphaMask")
_CHALIST_TEXTURE_PROP_MAP = {
    "MainTex": "_MainTex",
    "MainTex02": "_MainTex02",
    "ColorMaskTex": "_ColorMask",
    "ColorMask02Tex": "_ColorMask02",
    "OverBodyMask": "_AlphaMask",
    "OverBraMask": "_AlphaMask",
}


def export_precise_character_assets(
    mapping: CharacterResourceResolveReport | object,
    game_root: str | Path,
    output_dir: str | Path,
    *,
    game: str | None = None,
    locate_report: PreciseBundleLocateReport | None = None,
    include_zero_ids: bool = False,
    max_meshes_per_target: int = 8,
    max_textures_per_target: int = 12,
    max_materials_per_target: int = 8,
    fallback_same_bundle_meshes: int = 4,
    preview_material_maps: str | Path | Sequence[str | Path] | None = None,
    preview_material_graphs: str | Path | Sequence[str | Path] | None = None,
    preview_texture_roots: str | Path | Sequence[str | Path] | None = None,
) -> PreciseAssetExportReport:
    """Export preview-friendly files from precise MainAB/MainData targets.

    This is the first bridge from *resource mapping* to *real preview assets*.
    It stays read-only for the game directory and writes derived OBJ/PNG/MTL
    files under ``output_dir``.

    The matching strategy is deliberately layered:
    1. Find objects named exactly like MainData.
    2. Traverse references from those objects to catch components/renderers/meshes.
    3. Add name-related Mesh/Texture/Material candidates.
    4. If a MainData GameObject exists but no mesh is found, export a small
       same-bundle fallback set so the user still gets something inspectable.
    """

    profile = get_game_profile(game or str(getattr(mapping, "game", "") or "kk"))
    root = Path(game_root)
    out_root = Path(output_dir)
    available, status_text = unitypy_status()
    report = PreciseAssetExportReport(
        card_path=str(getattr(mapping, "card_path", "") or ""),
        game=profile.key,
        game_title=profile.title,
        game_root=str(root),
        output_dir=str(out_root),
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        warnings=list(getattr(mapping, "warnings", []) or []),
    )

    if not root.exists():
        report.warnings.append(tr("report.export_precise_character_assets.text_14ba17d417", value1=root))
        return report
    if not available:
        report.warnings.append(status_text)
        return report

    targets = _iter_resource_targets(mapping, include_zero_ids=include_zero_ids)
    report.target_count = len(targets)
    if not targets:
        report.warnings.append(tr("report.export_precise_character_assets.text_735c92a9ff"))
        return report

    out_root.mkdir(parents=True, exist_ok=True)
    bundle_cache: Dict[str, Tuple[bool, str, List[object], Dict[str, object]]] = {}
    preview_texture_root_paths = [path for path in _coerce_path_list(preview_texture_roots) if path.exists()]
    material_binding_index = _load_preview_material_binding_index(preview_material_maps, preview_texture_root_paths, report.warnings)
    shader_profile_index = _load_preview_shader_profile_index(preview_material_graphs, report.warnings)
    texture_source_index = _load_preview_texture_source_index(
        getattr(mapping, "chara_asset_index_path", None),
        root,
        report.warnings,
    )
    face_style = _load_preview_face_style(report.card_path, profile.key, report.warnings)
    zipmod_bundle_paths = [str(path or "") for path in (getattr(mapping, "mod_zipmod_paths", []) or []) if str(path or "").strip()]
    zipmod_bundle_cache_root = out_root / "_zipmod_bundle_cache"

    for resource in targets:
        target_report = PreciseTargetExportReport(
            group=resource.group,
            slot_index=resource.slot_index,
            slot_name=resource.slot_name,
            item_id=resource.item_id,
            list_name=resource.list_name,
            name=resource.name,
            main_ab=resource.main_ab,
            main_data=resource.main_data,
            accessory_type_id=int(getattr(resource, "accessory_type_id", 0) or 0),
            parent_key=str(getattr(resource, "parent_key", "") or ""),
            add_move_position=_coerce_float3(getattr(resource, "add_move_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
            add_move_rotation=_coerce_float3(getattr(resource, "add_move_rotation", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
            add_move_scale=_coerce_float3(getattr(resource, "add_move_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
        )
        report.targets.append(target_report)

        if not resource.main_ab:
            target_report.status = "missing_main_ab"
            target_report.note = tr("report.export_precise_character_assets.text_ceb5c2c405")
            continue
        if not resource.main_data or resource.main_data.lower() == "p_dummy":
            target_report.status = "dummy" if resource.main_data.lower() == "p_dummy" else "missing_main_data"
            target_report.note = resource.note or tr("report.export_precise_character_assets.text_5847187adb")
            continue

        bundle_path = resolve_main_ab_path(root, resource.main_ab, profile)
        if (not bundle_path or not bundle_path.is_file()) and zipmod_bundle_paths:
            mod_bundle_path = extract_zipmod_bundle(zipmod_bundle_paths, resource.main_ab, zipmod_bundle_cache_root)
            if mod_bundle_path is not None:
                bundle_path = mod_bundle_path
        target_report.bundle_path = str(bundle_path) if bundle_path else ""
        if not bundle_path or not bundle_path.is_file():
            target_report.status = "bundle_missing"
            target_report.note = tr("report.export_precise_character_assets.text_1193bfddbd", value1=resource.main_ab)
            continue

        cache_key = str(bundle_path.resolve()).lower()
        if cache_key not in bundle_cache:
            bundle_cache[cache_key] = _load_bundle_objects(bundle_path)
        ok, error, objects, object_by_pid = bundle_cache[cache_key]
        if not ok:
            target_report.status = "bundle_read_failed"
            target_report.note = error
            target_report.warnings.append(error)
            continue

        report.processed_target_count += 1
        target_dir = out_root / _safe_filename(resource.group or "resource", "resource") / _safe_filename(
            f"{resource.slot_index:02d}_{resource.slot_name}_{resource.item_id}_{resource.main_data}",
            f"slot_{resource.slot_index}",
        )
        target_dir.mkdir(parents=True, exist_ok=True)

        mesh_limit = _mesh_search_limit_for_resource(resource, max_meshes_per_target)
        candidates = _collect_candidate_objects(
            objects,
            object_by_pid,
            resource.main_data,
            max_meshes=mesh_limit,
            max_textures=max_textures_per_target,
            max_materials=max_materials_per_target,
            fallback_same_bundle_meshes=fallback_same_bundle_meshes,
        )
        candidates.meshes = _rank_mesh_candidates_for_resource(resource, candidates.meshes)[:max(0, int(mesh_limit or 0))]
        target_report.exact_object_count = len(candidates.exact_objects)
        target_report.referenced_object_count = len(candidates.referenced_path_ids)
        target_report.candidate_mesh_count = len(candidates.meshes)
        target_report.candidate_texture_count = len(candidates.textures)
        target_report.candidate_material_count = len(candidates.materials)

        texture_exports = _export_textures_for_target(resource, bundle_path, candidates.textures, target_dir / "textures")
        material_exports = _export_materials_for_target(
            resource,
            bundle_path,
            candidates.materials,
            candidates.textures_by_path_id,
            target_dir / "materials",
        )
        mesh_exports = _export_meshes_for_target(
            resource,
            bundle_path,
            candidates.meshes,
            material_exports,
            target_dir / "meshes",
            object_by_pid=object_by_pid,
            material_binding_index=material_binding_index,
            shader_profile_index=shader_profile_index,
            face_style=face_style,
            preview_texture_roots=preview_texture_root_paths,
            texture_source_index=texture_source_index,
        )

        for item in texture_exports + material_exports + mesh_exports:
            target_report.items.append(item)
            if not item.ok:
                target_report.failed_count += 1
                report.failed_count += 1
                continue
            if item.kind == "mesh" and item.output_path:
                target_report.exported_mesh_count += 1
                report.exported_mesh_count += 1
                report.obj_paths.append(item.output_path)
            elif item.kind == "texture" and item.output_path:
                target_report.exported_texture_count += 1
                report.exported_texture_count += 1
                report.texture_paths.append(item.output_path)
            elif item.kind == "material" and item.output_path:
                target_report.exported_material_count += 1
                report.exported_material_count += 1

        if target_report.exported_mesh_count:
            target_report.status = "exported"
            target_report.note = tr("report.export_precise_character_assets.text_0c9bf3d5ef", value1=target_report.exported_mesh_count, value2=target_report.exported_texture_count)
        elif target_report.candidate_mesh_count:
            target_report.status = "export_failed"
            target_report.note = tr("report.export_precise_character_assets.text_1fe6e59a84")
        elif target_report.exact_object_count:
            target_report.status = "exact_no_mesh"
            target_report.note = tr("report.export_precise_character_assets.text_d4f516bc81")
        else:
            target_report.status = "no_candidate"
            target_report.note = tr("report.export_precise_character_assets.text_bac8b6f9aa")

    # A small manifest makes the output directory self-describing for later UI/preview stages.
    try:
        (out_root / "precise_asset_export_report.json").write_text(precise_asset_export_report_to_json(report), encoding="utf-8")
        (out_root / "precise_asset_export_report.md").write_text(precise_asset_export_report_to_text(report), encoding="utf-8")
    except Exception as exc:
        report.warnings.append(tr("report.export_precise_character_assets.text_42ebb3ba78", value1=exc))
    return report


def _mesh_search_limit_for_resource(resource: ResolvedKoiResource, limit: int) -> int:
    base = max(0, int(limit or 0))
    group = str(getattr(resource, "group", "") or "").lower()
    if group in {"head", "face", "body"}:
        return max(base, 16)
    return base


def _rank_mesh_candidates_for_resource(
    resource: ResolvedKoiResource,
    meshes: Sequence[Tuple[object, str]],
) -> List[Tuple[object, str]]:
    group = str(getattr(resource, "group", "") or "").lower()
    main_data = str(getattr(resource, "main_data", "") or "")

    def score(item: Tuple[object, str]) -> Tuple[float, str]:
        obj, reason = item
        try:
            name = _safe_obj_name(obj.read())
        except Exception:
            name = ""
        return (_mesh_candidate_score(group, main_data, name, reason), _norm_name(name))

    return sorted(meshes, key=score, reverse=True)


def _mesh_candidate_score(group: str, main_data: str, mesh_name: str, reason: str) -> float:
    norm = _norm_name(mesh_name)
    score = {
        "body_base": 130.0,
        "head_base": 128.0,
        "referenced": 100.0,
        "exact": 94.0,
        "name_related": 82.0,
        "same_bundle_fallback": 20.0,
    }.get(str(reason or ""), 50.0)
    if main_data and _norm_name(main_data) == norm:
        score += 80.0
    if group in {"head", "face"}:
        head_feature_priority = _head_base_mesh_priority(norm)
        if head_feature_priority:
            score += 220.0 - head_feature_priority
        if norm in {"cf_o_face", "cf_face", "cm_o_face", "cm_face"}:
            score += 160.0
        elif "face" in norm and "atari" not in norm:
            score += 80.0
        if head_feature_priority <= 0 and any(token in norm for token in ("gag", "eye", "hitomi", "mayu", "tooth", "tang", "namida", "nose", "eyeline", "canine", "atari")):
            score -= 120.0
    if group == "body":
        if norm in {"o_body_a", "o_body_b", "cf_o_body", "cm_o_body"}:
            score += 180.0
        elif "body" in norm and "hit" not in norm and "shadow" not in norm:
            score += 80.0
        if any(token in norm for token in ("hit", "shadow", "dankon", "gomu", "mnp")):
            score -= 160.0
    return score


_HEAD_BASE_MESH_PRIORITY = {
    "cf_o_face": 0.0,
    "cm_o_face": 0.0,
    "cf_ohitomi_l": 1.0,
    "cm_ohitomi_l": 1.0,
    "cf_ohitomi_r": 2.0,
    "cm_ohitomi_r": 2.0,
    "cf_o_eyeline": 3.0,
    "cm_o_eyeline": 3.0,
    "cf_o_eyeline_low": 4.0,
    "cm_o_eyeline_low": 4.0,
    "cf_o_mayuge": 5.0,
    "cm_o_mayu": 5.0,
    "cm_o_mayuge": 5.0,
    "cf_o_noseline": 6.0,
    "cm_o_noseline": 6.0,
    "cf_ohitomi_l02": 7.0,
    "cm_ohitomi_l02": 7.0,
    "cf_ohitomi_r02": 8.0,
    "cm_ohitomi_r02": 8.0,
}


def _head_base_mesh_priority(norm_name: str) -> float:
    norm = _norm_name(norm_name)
    if norm in _HEAD_BASE_MESH_PRIORITY:
        return _HEAD_BASE_MESH_PRIORITY[norm] + 1.0
    return 0.0


_BODY_BASE_MESH_PRIORITY = {
    "o_body_a": 1.0,
    "o_body_b": 2.0,
    "cf_o_body": 1.0,
    "cm_o_body": 1.0,
}


def _body_base_mesh_priority(norm_name: str) -> float:
    norm = _norm_name(norm_name)
    if norm in _BODY_BASE_MESH_PRIORITY:
        return _BODY_BASE_MESH_PRIORITY[norm]
    if "body" in norm and not any(token in norm for token in ("hit", "shadow", "silhouette")):
        return 20.0
    return 0.0


@dataclass
class _ObjectCandidateSet:
    exact_objects: List[object] = field(default_factory=list)
    referenced_path_ids: Set[str] = field(default_factory=set)
    meshes: List[Tuple[object, str]] = field(default_factory=list)
    textures: List[Tuple[object, str]] = field(default_factory=list)
    materials: List[Tuple[object, str]] = field(default_factory=list)
    textures_by_path_id: Dict[str, object] = field(default_factory=dict)


@dataclass
class _TransformMetadata:
    path_id: str = ""
    name: str = ""
    game_object_path_id: str = ""
    parent_path_id: str = ""
    path: str = ""
    local_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    local_rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    local_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    world_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    world_rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    world_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)


@dataclass
class _RendererMetadata:
    renderer_path_id: str = ""
    renderer_type: str = ""
    mesh_path_id: str = ""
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


@dataclass
class _PreviewMaterialBinding:
    material_name: str
    mesh_name: str = ""
    game_object_name: str = ""
    confidence: str = ""
    diffuse: Tuple[float, float, float] | None = None
    color_flags: Tuple[int, int, int] = (0, 0, 0)
    texture_name: str = ""
    texture_path: Path | None = None
    texture_property: str = ""
    source: str = ""
    bundle_path: str = ""
    mesh_path_id: str = ""
    material_path_id: str = ""
    texture_path_id: str = ""
    texture_file_id: str = ""
    slot_rank: int = 999
    shader_name: str = ""
    shader_keywords: str = ""


@dataclass(frozen=True)
class _PreviewShaderProfile:
    material_name: str = ""
    mesh_name: str = ""
    shader_name: str = ""
    shader_keywords: str = ""
    material_path_id: str = ""
    mesh_path_id: str = ""
    texture_slots: Tuple[str, ...] = ()
    shader_properties: Tuple[str, ...] = ()


class _PreviewShaderProfileIndex:
    def __init__(self, profiles: Sequence[_PreviewShaderProfile]):
        self.profiles = list(profiles)
        self.by_material_path_id: Dict[str, _PreviewShaderProfile] = {}
        self.by_mesh_path_id: Dict[str, List[_PreviewShaderProfile]] = {}
        self.by_material_name: Dict[str, List[_PreviewShaderProfile]] = {}
        self.by_mesh_name: Dict[str, List[_PreviewShaderProfile]] = {}
        for profile in self.profiles:
            if profile.material_path_id:
                self.by_material_path_id.setdefault(profile.material_path_id, profile)
            if profile.mesh_path_id:
                self.by_mesh_path_id.setdefault(profile.mesh_path_id, []).append(profile)
            material_key = _preview_norm(profile.material_name)
            if material_key:
                self.by_material_name.setdefault(material_key, []).append(profile)
            mesh_key = _preview_norm(profile.mesh_name)
            if mesh_key:
                self.by_mesh_name.setdefault(mesh_key, []).append(profile)

    def find(
        self,
        mesh_name: str,
        main_data: str = "",
        *,
        mesh_path_id: str = "",
        material_path_id: str = "",
        material_name: str = "",
    ) -> _PreviewShaderProfile | None:
        if material_path_id and material_path_id in self.by_material_path_id:
            return self.by_material_path_id[material_path_id]
        if mesh_path_id:
            matches = self.by_mesh_path_id.get(str(mesh_path_id)) or []
            if material_name:
                material_key = _preview_norm(material_name)
                named = [item for item in matches if _preview_norm(item.material_name) == material_key]
                if named:
                    return named[0]
            if matches:
                return matches[0]
        material_key = _preview_norm(material_name)
        if material_key:
            matches = self.by_material_name.get(material_key) or []
            if matches:
                return matches[0]
        for key in _preview_lookup_keys(mesh_name, main_data):
            matches = self.by_mesh_name.get(key) or []
            if matches:
                return matches[0]
        return None


@dataclass(frozen=True)
class _PreviewTextureSource:
    texture_name: str
    source_path: Path
    path_id: str = ""


class _PreviewTextureSourceIndex:
    def __init__(self, sources: Sequence[_PreviewTextureSource]):
        self.by_name: Dict[str, List[_PreviewTextureSource]] = {}
        for source in sources:
            key = _preview_norm(Path(source.texture_name).stem)
            if key:
                self.by_name.setdefault(key, []).append(source)

    def find(self, texture_names: Sequence[str]) -> _PreviewTextureSource | None:
        for texture_name in texture_names:
            key = _preview_norm(Path(str(texture_name or "")).stem)
            if not key:
                continue
            direct = self.by_name.get(key)
            if direct:
                return direct[0]
            low_key = f"{key}_low"
            low = self.by_name.get(low_key)
            if low:
                return low[0]
        return None


class _PreviewMaterialBindingIndex:
    def __init__(self, bindings: Sequence[_PreviewMaterialBinding]):
        self.bindings = list(bindings)
        self.by_name: Dict[str, List[_PreviewMaterialBinding]] = {}
        self.by_mesh_path_id: Dict[Tuple[str, str], List[_PreviewMaterialBinding]] = {}
        for binding in self.bindings:
            for name in (binding.mesh_name, binding.game_object_name):
                key = _preview_norm(name)
                if key:
                    self.by_name.setdefault(key, []).append(binding)
            mesh_pid = str(binding.mesh_path_id or "")
            bundle_key = _preview_bundle_key(binding.bundle_path)
            if mesh_pid and bundle_key:
                self.by_mesh_path_id.setdefault((bundle_key, mesh_pid), []).append(binding)
        for matches in self.by_mesh_path_id.values():
            matches.sort(key=_preview_binding_sort_key)

    def find(self, mesh_name: str, main_data: str = "", *, mesh_path_id: str = "", bundle_path: str = "") -> _PreviewMaterialBinding | None:
        matches = self.find_all(mesh_name, main_data, mesh_path_id=mesh_path_id, bundle_path=bundle_path)
        return matches[0] if matches else None

    def find_all(self, mesh_name: str, main_data: str = "", *, mesh_path_id: str = "", bundle_path: str = "") -> List[_PreviewMaterialBinding]:
        if mesh_path_id and bundle_path:
            matches = self.by_mesh_path_id.get((_preview_bundle_key(bundle_path), str(mesh_path_id)))
            if matches:
                plausible = [match for match in matches if _preview_binding_is_plausible_for_target(match, mesh_name, main_data)]
                if plausible:
                    return _preview_bindings_for_same_material(plausible[0], plausible)
        for key in _preview_lookup_keys(mesh_name, main_data):
            matches = self.by_name.get(key)
            if matches:
                plausible = [match for match in matches if _preview_binding_is_plausible_for_target(match, mesh_name, main_data)]
                if plausible:
                    plausible.sort(key=_preview_binding_sort_key)
                    return _preview_bindings_for_same_material(plausible[0], plausible)
        mesh_tokens = _preview_tokens(mesh_name)
        main_tokens = _preview_tokens(main_data)
        scored: List[Tuple[float, _PreviewMaterialBinding]] = []
        for binding in self.bindings:
            if not _preview_binding_is_plausible_for_target(binding, mesh_name, main_data):
                continue
            score = _preview_binding_score(binding, mesh_name, main_data, mesh_tokens, main_tokens)
            if score > 0:
                scored.append((score, binding))
        if not scored:
            return []
        scored.sort(key=lambda item: (-item[0], item[1].confidence, item[1].material_name))
        return _preview_bindings_for_same_material(scored[0][1], [binding for _, binding in scored])


def _collect_candidate_objects(
    objects: Sequence[object],
    object_by_pid: Dict[str, object],
    main_data: str,
    *,
    max_meshes: int,
    max_textures: int,
    max_materials: int,
    fallback_same_bundle_meshes: int,
) -> _ObjectCandidateSet:
    result = _ObjectCandidateSet()
    main_norm = _norm_name(main_data)
    tokens = _name_tokens(main_data)
    mesh_collect_limit = max(max_meshes, max_meshes * 4)

    # Exact MainData objects, usually GameObject/MonoBehaviour/Transform.
    for obj in objects:
        type_name = _safe_type_name(obj)
        if type_name not in (_EXACT_TYPES | _MESH_TYPES | _TEXTURE_TYPES | _MATERIAL_TYPES | _RENDERER_TYPES):
            continue
        try:
            data = obj.read()
            name = _safe_obj_name(data)
        except Exception:
            continue
        if main_norm and _norm_name(name) == main_norm:
            result.exact_objects.append(obj)
            result.referenced_path_ids.add(_path_id_of(obj))
            _collect_references_from_data(data, result.referenced_path_ids, max_depth=3)
            _collect_prefab_hierarchy_references(obj, object_by_pid, result.referenced_path_ids)

    # Expand one hop through referenced Unity objects. GameObject -> Component -> Renderer -> Mesh/Material is the common treasure map.
    for _ in range(3):
        before = len(result.referenced_path_ids)
        for pid in list(result.referenced_path_ids):
            ref_obj = object_by_pid.get(str(pid))
            if ref_obj is None:
                continue
            try:
                ref_data = ref_obj.read()
            except Exception:
                continue
            _collect_references_from_data(ref_data, result.referenced_path_ids, max_depth=2)
        if len(result.referenced_path_ids) == before:
            break

    referenced_objects = [object_by_pid[pid] for pid in result.referenced_path_ids if pid in object_by_pid]

    def add_unique(bucket: List[Tuple[object, str]], obj, reason: str, limit: int) -> None:
        if limit <= 0 or len(bucket) >= limit:
            return
        pid = _path_id_of(obj)
        for existing, _ in bucket:
            if _path_id_of(existing) == pid:
                return
        bucket.append((obj, reason))

    for obj in referenced_objects:
        type_name = _safe_type_name(obj)
        if type_name == "Mesh":
            add_unique(result.meshes, obj, "referenced", mesh_collect_limit)
        elif type_name in _TEXTURE_TYPES:
            add_unique(result.textures, obj, "referenced", max_textures)
        elif type_name == "Material":
            add_unique(result.materials, obj, "referenced", max_materials)

    if main_norm.startswith(("p_cf_head", "p_cm_head")):
        head_meshes: List[Tuple[float, object]] = []
        for obj in objects:
            if _safe_type_name(obj) != "Mesh":
                continue
            try:
                data = obj.read()
                name = _safe_obj_name(data)
            except Exception:
                name = ""
            priority = _head_base_mesh_priority(_norm_name(name))
            if priority:
                head_meshes.append((priority, obj))
        for _, obj in sorted(head_meshes, key=lambda item: item[0]):
            add_unique(result.meshes, obj, "head_base", mesh_collect_limit)

    if main_norm.startswith(("p_cf_body", "p_cm_body")):
        body_meshes: List[Tuple[float, object]] = []
        for obj in objects:
            if _safe_type_name(obj) != "Mesh":
                continue
            try:
                data = obj.read()
                name = _safe_obj_name(data)
            except Exception:
                name = ""
            priority = _body_base_mesh_priority(_norm_name(name))
            if priority:
                body_meshes.append((priority, obj))
        for _, obj in sorted(body_meshes, key=lambda item: item[0]):
            add_unique(result.meshes, obj, "body_base", mesh_collect_limit)

    # Name-related candidates catch bundles where references are not readable but object names carry the same id suffix.
    for obj in objects:
        type_name = _safe_type_name(obj)
        if type_name not in (_MESH_TYPES | _TEXTURE_TYPES | _MATERIAL_TYPES):
            continue
        try:
            data = obj.read()
            name = _safe_obj_name(data)
        except Exception:
            name = ""
        if not _looks_related(name, main_norm, tokens):
            continue
        if type_name == "Mesh":
            mesh_limit = 10000 if _hair_main_signature(main_norm) else max_meshes
            add_unique(result.meshes, obj, "name_related", mesh_limit)
        elif type_name in _TEXTURE_TYPES:
            add_unique(result.textures, obj, "name_related", max_textures)
        elif type_name == "Material":
            add_unique(result.materials, obj, "name_related", max_materials)

    # If MainData is present but no mesh could be traced, keep a small same-bundle fallback.
    if result.exact_objects and not result.meshes and fallback_same_bundle_meshes > 0:
        for obj in objects:
            if _safe_type_name(obj) == "Mesh":
                add_unique(result.meshes, obj, "same_bundle_fallback", min(max_meshes, fallback_same_bundle_meshes))
                if len(result.meshes) >= min(max_meshes, fallback_same_bundle_meshes):
                    break

    # Cache texture data by path id for material export.
    for obj, _ in result.textures:
        try:
            result.textures_by_path_id[_path_id_of(obj)] = obj.read()
        except Exception:
            pass
    return result


def _export_textures_for_target(
    resource: ResolvedKoiResource,
    bundle_path: Path,
    textures: Sequence[Tuple[object, str]],
    output_dir: Path,
) -> List[PreciseExportedAsset]:
    items: List[PreciseExportedAsset] = []
    for obj, reason in textures:
        item = _base_export_item(resource, bundle_path, obj, kind="texture", match_kind=reason)
        try:
            data = obj.read()
            item.name = _safe_obj_name(data) or item.path_id or "Texture2D"
            suffix = ".png"
            output_path = _unique_path(output_dir, f"{item.type_name}_{item.name}", suffix)
            item.width, item.height = _save_image_preview(data, output_path)
            item.output_path = str(output_path)
        except Exception as exc:
            item.ok = False
            item.error = str(exc)
        items.append(item)
    return items


def _export_materials_for_target(
    resource: ResolvedKoiResource,
    bundle_path: Path,
    materials: Sequence[Tuple[object, str]],
    textures_by_path_id: Dict[str, object],
    output_dir: Path,
) -> List[PreciseExportedAsset]:
    items: List[PreciseExportedAsset] = []
    for obj, reason in materials:
        item = _base_export_item(resource, bundle_path, obj, kind="material", match_kind=reason)
        try:
            data = obj.read()
            mat_name = _safe_obj_name(data) or item.path_id or "Material"
            item.name = mat_name
            diffuse = _material_diffuse_color(data)
            linked_texture: Path | None = None
            tex_candidates = _material_texture_candidates(data, textures_by_path_id)
            if tex_candidates:
                tex_key, tex_data = tex_candidates[0]
                tex_name = _safe_obj_name(tex_data) or tex_key or "Texture2D"
                tex_out = _unique_path(output_dir / "textures", f"{mat_name}_{tex_name}", ".png")
                try:
                    _save_image_preview(tex_data, tex_out)
                    linked_texture = tex_out
                except Exception:
                    linked_texture = None
            mtl_path = _unique_path(output_dir, mat_name, ".mtl")
            _write_mtl(mtl_path, mat_name, diffuse, linked_texture)
            item.output_path = str(mtl_path)
        except Exception as exc:
            item.ok = False
            item.error = str(exc)
        items.append(item)
    return items


def _export_meshes_for_target(
    resource: ResolvedKoiResource,
    bundle_path: Path,
    meshes: Sequence[Tuple[object, str]],
    material_exports: Sequence[PreciseExportedAsset],
    output_dir: Path,
    *,
    object_by_pid: Dict[str, object] | None = None,
    material_binding_index: "_PreviewMaterialBindingIndex | None" = None,
    shader_profile_index: "_PreviewShaderProfileIndex | None" = None,
    face_style: ParsedFaceStyle | None = None,
    preview_texture_roots: Sequence[Path] = (),
    texture_source_index: "_PreviewTextureSourceIndex | None" = None,
) -> List[PreciseExportedAsset]:
    items: List[PreciseExportedAsset] = []
    material_hints = [material for material in material_exports if material.ok and material.output_path]
    renderer_metadata_index = _build_renderer_metadata_index(object_by_pid or {}) if object_by_pid else {}
    for obj, reason in meshes:
        item = _base_export_item(resource, bundle_path, obj, kind="mesh", match_kind=reason)
        try:
            data = obj.read()
            mesh_name = _safe_obj_name(data) or item.path_id or "Mesh"
            item.name = mesh_name
            _apply_renderer_metadata(
                item,
                _renderer_metadata_for_mesh(renderer_metadata_index, _path_id_of(obj), resource.main_data),
            )
            obj_path = _unique_path(output_dir, f"Mesh_{mesh_name}", ".obj")
            item.vertex_count, item.triangle_count = _save_mesh_obj(data, obj_path)
            preview_binding = _face_style_preview_binding(
                mesh_name,
                resource.main_data,
                face_style,
                preview_texture_roots,
                texture_source_index,
            )
            preview_bindings: List[_PreviewMaterialBinding] = [preview_binding] if preview_binding else []
            if preview_binding is None and material_binding_index:
                preview_bindings = material_binding_index.find_all(
                    mesh_name,
                    resource.main_data,
                    mesh_path_id=_path_id_of(obj),
                    bundle_path=str(bundle_path),
                )
                preview_binding = preview_bindings[0] if preview_bindings else None
            hint_bindings = _resource_texture_hint_preview_bindings(resource, object_by_pid or {})
            style_bindings = _kk_body_style_preview_bindings(resource, face_style, texture_source_index)
            if hint_bindings and preview_binding is None:
                preview_bindings = hint_bindings
                preview_binding = preview_bindings[0]
            elif hint_bindings and preview_bindings:
                preview_bindings = _merge_preview_bindings([*hint_bindings, *preview_bindings])
                preview_binding = preview_bindings[0]
            if style_bindings and preview_binding is None:
                preview_bindings = style_bindings
                preview_binding = preview_bindings[0]
            elif style_bindings and preview_bindings:
                preview_bindings = _merge_preview_bindings([*preview_bindings, *style_bindings])
                preview_binding = preview_bindings[0]
            shader_profile = _find_preview_shader_profile(
                shader_profile_index,
                mesh_name,
                resource.main_data,
                mesh_path_id=_path_id_of(obj),
                material_path_id=preview_binding.material_path_id if preview_binding else "",
                material_name=preview_binding.material_name if preview_binding else "",
            )
            if shader_profile is not None and preview_bindings:
                _apply_preview_shader_profile(preview_bindings, shader_profile)
            if preview_binding:
                try:
                    for binding in preview_bindings:
                        _ensure_preview_binding_texture_path(binding, object_by_pid or {}, obj_path.parent / "textures")
                    _write_preview_binding_mtl(obj_path, preview_binding, resource, bindings=preview_bindings)
                except Exception:
                    preview_binding = None
            if not preview_binding:
                mtl_source, material_name = _choose_material_export_for_mesh(mesh_name, material_hints)
                if mtl_source and mtl_source.exists():
                    try:
                        mtl_target = obj_path.with_suffix(".mtl")
                        _copy_mtl_with_local_textures(mtl_source, mtl_target)
                        _inject_obj_material(obj_path, mtl_target, material_name)
                        shader_profile = _find_preview_shader_profile(
                            shader_profile_index,
                            mesh_name,
                            resource.main_data,
                            mesh_path_id=_path_id_of(obj),
                            material_name=material_name,
                        )
                        if shader_profile is not None:
                            _write_kk_shader_sidecar(
                                mtl_target,
                                _binding_from_shader_profile(shader_profile, mesh_name=mesh_name),
                                resource,
                                (),
                            )
                    except Exception:
                        pass
            item.output_path = str(obj_path)
        except Exception as exc:
            item.ok = False
            item.error = str(exc)
        items.append(item)
    return items


def _copy_mtl_with_local_textures(mtl_source: Path, mtl_target: Path) -> None:
    try:
        lines = mtl_source.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        shutil.copyfile(mtl_source, mtl_target)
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
        tex = (mtl_source.parent / raw).resolve() if raw else None
        if not tex or not tex.exists() or not tex.is_file():
            out_lines.append(line)
            continue
        texture_target = _unique_path(mtl_target.parent, tex.stem, tex.suffix or ".png")
        shutil.copyfile(tex, texture_target)
        out_lines.append(f"{chunks[0]} {texture_target.name}")

    mtl_target.parent.mkdir(parents=True, exist_ok=True)
    mtl_target.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def _ensure_preview_binding_texture_path(
    binding: _PreviewMaterialBinding,
    object_by_pid: Dict[str, object],
    output_dir: Path,
) -> None:
    if binding.texture_path and binding.texture_path.exists():
        return
    if not binding.texture_path_id:
        return
    texture_obj = object_by_pid.get(str(binding.texture_path_id))
    if texture_obj is None and binding.bundle_path:
        bundle_path = Path(binding.bundle_path)
        if bundle_path.exists() and bundle_path.is_file():
            ok, _error, _objects, external_by_pid = _load_bundle_objects(bundle_path)
            if ok:
                texture_obj = external_by_pid.get(str(binding.texture_path_id))
    if texture_obj is None:
        return
    try:
        data = texture_obj.read()
    except Exception:
        return
    texture_name = binding.texture_name or _safe_obj_name(data) or binding.texture_path_id or "Texture2D"
    output_path = _unique_path(output_dir, f"{_safe_filename(texture_name, 'Texture2D')}_{binding.texture_path_id}", ".png")
    try:
        _save_image_preview(data, output_path)
    except Exception:
        return
    binding.texture_path = output_path
    binding.texture_name = texture_name


def _resource_texture_hint_preview_binding(
    resource: Any,
    object_by_pid: Dict[str, object],
) -> _PreviewMaterialBinding | None:
    bindings = _resource_texture_hint_preview_bindings(resource, object_by_pid)
    return bindings[0] if bindings else None


def _resource_texture_hint_preview_bindings(
    resource: Any,
    object_by_pid: Dict[str, object],
) -> List[_PreviewMaterialBinding]:
    texture_slots = dict(getattr(resource, "texture_slots", {}) or {})
    if texture_slots:
        bindings: List[_PreviewMaterialBinding] = []
        for chalist_prop, texture_name in texture_slots.items():
            prop = _CHALIST_TEXTURE_PROP_MAP.get(str(chalist_prop), str(chalist_prop))
            if prop not in _PREVIEW_DIFFUSE_TEXTURE_PROPS:
                continue
            found = _find_texture_object_by_names([str(texture_name)], object_by_pid)
            if found is None:
                continue
            found_name, texture_pid = found
            bindings.append(
                _PreviewMaterialBinding(
                    material_name=str(getattr(resource, "main_data", "") or getattr(resource, "list_name", "") or "koi_preview_material"),
                    mesh_name=str(getattr(resource, "main_data", "") or ""),
                    game_object_name=str(getattr(resource, "main_data", "") or ""),
                    confidence="chalist_texture_hint",
                    texture_name=found_name or str(texture_name),
                    texture_property=prop,
                    source="chalist_texture_hint",
                    bundle_path=str(getattr(resource, "main_ab", "") or ""),
                    texture_path_id=texture_pid,
                    slot_rank=_preview_texture_slot_rank(prop),
                )
            )
        return _merge_preview_bindings(bindings)

    texture_names = [str(item or "") for item in list(getattr(resource, "texture_names", []) or []) if str(item or "").strip()]
    if not texture_names:
        return []
    found = _find_texture_object_by_names(texture_names, object_by_pid)
    if found is None:
        return []
    texture_name, texture_pid = found
    return [
        _PreviewMaterialBinding(
            material_name=str(getattr(resource, "main_data", "") or getattr(resource, "list_name", "") or "koi_preview_material"),
            mesh_name=str(getattr(resource, "main_data", "") or ""),
            game_object_name=str(getattr(resource, "main_data", "") or ""),
            confidence="chalist_texture_hint",
            texture_name=texture_name,
            texture_property="_MainTex",
            source="chalist_texture_hint",
            bundle_path=str(getattr(resource, "main_ab", "") or ""),
            texture_path_id=texture_pid,
            slot_rank=10,
        )
    ]


def _find_texture_object_by_names(texture_names: Sequence[str], object_by_pid: Dict[str, object]) -> Tuple[str, str] | None:
    wanted = [_preview_norm(Path(name).stem) for name in texture_names if str(name or "").strip()]
    if not wanted:
        return None
    texture_objects: list[tuple[str, str, str]] = []
    for pid, obj in object_by_pid.items():
        if _safe_type_name(obj) not in _TEXTURE_TYPES:
            continue
        try:
            data = obj.read()
        except Exception:
            continue
        name = _safe_obj_name(data)
        norm = _preview_norm(Path(name).stem)
        if norm:
            texture_objects.append((norm, str(pid), name))
    for wanted_name in wanted:
        for norm, pid, name in texture_objects:
            if wanted_name and wanted_name == norm:
                return name or wanted_name, pid
        for norm, pid, name in texture_objects:
            if wanted_name and (wanted_name in norm or norm in wanted_name):
                return name or wanted_name, pid
    return None


def _write_preview_binding_mtl(
    obj_path: Path,
    binding: _PreviewMaterialBinding,
    resource: Any | None = None,
    *,
    bindings: Sequence[_PreviewMaterialBinding] = (),
) -> None:
    mtl_path = obj_path.with_suffix(".mtl")
    texture_target: Path | None = None
    baked_texture = _bake_kk_preview_texture(mtl_path.parent, binding, resource, bindings or (binding,))
    if baked_texture is not None:
        texture_target = baked_texture
    elif binding.texture_path and binding.texture_path.exists():
        texture_target = _unique_path(mtl_path.parent, binding.texture_path.stem, binding.texture_path.suffix or ".png")
        shutil.copyfile(binding.texture_path, texture_target)
    material_name = _safe_filename(binding.material_name or binding.game_object_name or "koi_preview_material", "koi_preview_material")
    diffuse = _resource_preview_diffuse(resource, binding) or binding.diffuse
    _write_mtl(mtl_path, material_name, diffuse, texture_target)
    _inject_obj_material(obj_path, mtl_path, material_name)
    _write_kk_shader_sidecar(mtl_path, binding, resource, bindings or (binding,))


def _write_kk_shader_sidecar(
    mtl_path: Path,
    binding: _PreviewMaterialBinding,
    resource: Any | None,
    bindings: Sequence[_PreviewMaterialBinding],
) -> None:
    profile = _kk_shader_preview_profile(binding, resource, bindings or (binding,))
    try:
        mtl_path.with_suffix(".kkshader.json").write_text(
            json.dumps(profile, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        return


def _kk_shader_preview_profile(
    binding: _PreviewMaterialBinding,
    resource: Any | None,
    bindings: Sequence[_PreviewMaterialBinding],
) -> Dict[str, Any]:
    family = _preview_material_family(
        getattr(resource, "group", "") if resource is not None else "",
        getattr(resource, "main_data", "") if resource is not None else "",
        getattr(resource, "list_name", "") if resource is not None else "",
        binding.material_name,
        binding.mesh_name,
        binding.game_object_name,
        binding.texture_name,
    )
    slots = tuple(dict.fromkeys(str(item.texture_property or "") for item in bindings if str(item.texture_property or "")))
    shader_text = _preview_norm(f"{binding.shader_name} {binding.shader_keywords} {' '.join(slots)}")
    alpha_mode = "opaque"
    if any(token in shader_text for token in ("transparent", "alphablend", "_alpha", "alphamask")):
        alpha_mode = "blend"
    elif "cutout" in shader_text:
        alpha_mode = "cutout"
    if family in {"body", "head", "face"}:
        alpha_mode = "opaque"
    role_defaults = _kk_shader_role_defaults(family)
    opacity = role_defaults["opacity"]
    if alpha_mode == "blend":
        opacity = min(opacity, 0.74)
    elif alpha_mode == "cutout":
        opacity = min(opacity, 0.92)
    return {
        "schema": "onion-koi-kkshader-preview-v1",
        "material_name": binding.material_name,
        "mesh_name": binding.mesh_name,
        "game_object_name": binding.game_object_name,
        "shader_name": binding.shader_name or _inferred_kk_shader_name(family),
        "shader_keywords": binding.shader_keywords,
        "family": family,
        "alpha_mode": alpha_mode,
        "opacity": opacity,
        "ambient": role_defaults["ambient"],
        "diffuse": role_defaults["diffuse"],
        "specular": role_defaults["specular"],
        "specular_power": role_defaults["specular_power"],
        "roughness": role_defaults["roughness"],
        "detail_strength": 0.26 if "_DetailMask" in slots else 0.0,
        "line_strength": 0.34 if "_LineMask" in slots else 0.0,
        "texture_slots": list(slots),
        "source": binding.source,
    }


def _kk_shader_role_defaults(family: str) -> Dict[str, float]:
    if family in {"body", "head", "face"}:
        return {
            "opacity": 1.0,
            "ambient": 0.50,
            "diffuse": 0.86,
            "specular": 0.12,
            "specular_power": 22.0,
            "roughness": 0.88,
        }
    if family in {"eye", "hitomi"}:
        return {
            "opacity": 1.0,
            "ambient": 0.42,
            "diffuse": 0.82,
            "specular": 0.36,
            "specular_power": 54.0,
            "roughness": 0.46,
        }
    if family in {"eyeline", "eyebrow"}:
        return {
            "opacity": 1.0,
            "ambient": 0.36,
            "diffuse": 0.78,
            "specular": 0.04,
            "specular_power": 12.0,
            "roughness": 0.96,
        }
    if family == "hair":
        return {
            "opacity": 1.0,
            "ambient": 0.40,
            "diffuse": 0.84,
            "specular": 0.22,
            "specular_power": 36.0,
            "roughness": 0.66,
        }
    return {
        "opacity": 1.0,
        "ambient": 0.36,
        "diffuse": 0.86,
        "specular": 0.14,
        "specular_power": 24.0,
        "roughness": 0.80,
    }


def _inferred_kk_shader_name(family: str) -> str:
    if family in {"body", "head", "face"}:
        return "KK/CharaSkin"
    if family in {"eye", "hitomi"}:
        return "KK/CharaEye"
    if family in {"eyeline", "eyebrow"}:
        return "KK/CharaFaceLine"
    if family == "hair":
        return "KK/CharaHair"
    return "KK/PreviewApprox"


def _bake_kk_preview_texture(
    output_dir: Path,
    primary: _PreviewMaterialBinding,
    resource: Any | None,
    bindings: Sequence[_PreviewMaterialBinding],
) -> Path | None:
    try:
        from PIL import Image, ImageChops, ImageOps  # type: ignore
    except Exception:
        return None

    slot_map = _preview_binding_slot_map(bindings)
    base_binding = slot_map.get("_MainTex") or slot_map.get("_MainTex02")
    if base_binding is None and primary.texture_property not in {"_ColorMask", "_ColorMask02", "_DetailMask", "_LineMask", "_AlphaMask"}:
        base_binding = primary
    base_image = _load_preview_binding_image(base_binding) if base_binding else None
    changed = False

    if base_image is None:
        seed = _first_preview_binding_image(bindings)
        size = seed.size if seed is not None else (64, 64)
        diffuse = _resource_preview_diffuse(resource, primary) or primary.diffuse or (0.72, 0.74, 0.80)
        base_image = Image.new("RGBA", size, _rgba255_from_rgb(diffuse))
        changed = True
    else:
        base_image = base_image.convert("RGBA")
        changed = base_binding is not primary

    result = base_image.copy()
    if _should_apply_global_preview_tint(resource):
        tint = Image.new("RGBA", result.size, _resource_preview_color_rgbas(resource)[0])
        result = ImageChops.multiply(result, tint)
        changed = True

    colors = _resource_preview_color_rgbas(resource)
    for prop in ("_ColorMask", "_ColorMask02"):
        mask_image = _load_preview_binding_image(slot_map.get(prop))
        if mask_image is None:
            continue
        result = _apply_kk_color_mask(result, mask_image, colors)
        changed = True

    detail_image = _load_preview_binding_image(slot_map.get("_DetailMask"))
    if detail_image is not None:
        detail = _resize_preview_image(detail_image.convert("L"), result.size)
        detail = ImageOps.autocontrast(detail)
        detail_rgba = Image.merge("RGBA", (detail, detail, detail, Image.new("L", result.size, 255)))
        result = Image.blend(result, ImageChops.multiply(result, detail_rgba), 0.22)
        changed = True

    line_image = _load_preview_binding_image(slot_map.get("_LineMask"))
    if line_image is not None:
        line = _resize_preview_image(line_image.convert("L"), result.size).point(lambda value: int(value * 0.55))
        result = Image.composite(Image.new("RGBA", result.size, (16, 16, 16, 255)), result, line)
        changed = True

    if _should_force_opaque_preview_texture(resource, primary, bindings):
        result.putalpha(255)
        changed = True

    if not changed:
        return None
    material_name = _safe_filename(primary.material_name or primary.game_object_name or "koi_preview_material", "koi_preview_material")
    texture_name = _safe_filename((base_binding.texture_name if base_binding else primary.texture_name) or material_name, "kk_baked")
    output_path = _unique_path(output_dir, f"kk_baked_{material_name}_{texture_name}", ".png")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(str(output_path))
    return output_path


def _preview_binding_slot_map(bindings: Sequence[_PreviewMaterialBinding]) -> Dict[str, _PreviewMaterialBinding]:
    out: Dict[str, _PreviewMaterialBinding] = {}
    for binding in sorted(bindings, key=_preview_binding_sort_key):
        prop = str(binding.texture_property or "")
        if not prop or prop in out:
            continue
        if binding.texture_path and binding.texture_path.exists():
            out[prop] = binding
    return out


def _load_preview_binding_image(binding: _PreviewMaterialBinding | None):
    if binding is None or not binding.texture_path or not binding.texture_path.exists():
        return None
    try:
        from PIL import Image  # type: ignore

        with Image.open(str(binding.texture_path)) as image:
            return image.convert("RGBA").copy()
    except Exception:
        return None


def _first_preview_binding_image(bindings: Sequence[_PreviewMaterialBinding]):
    for binding in sorted(bindings, key=_preview_binding_sort_key):
        image = _load_preview_binding_image(binding)
        if image is not None:
            return image
    return None


def _apply_kk_color_mask(base_image, mask_image, colors: Sequence[Tuple[int, int, int, int]]):
    try:
        from PIL import Image, ImageChops  # type: ignore
    except Exception:
        return base_image
    result = base_image.convert("RGBA")
    mask = _resize_preview_image(mask_image.convert("RGBA"), result.size)
    channels = mask.split()
    for index, channel in enumerate(channels[:4]):
        if index >= len(colors):
            break
        extrema = channel.getextrema()
        if not extrema or extrema[1] <= 0:
            continue
        if index == 3 and extrema[0] >= 240 and extrema[1] >= 250:
            continue
        color_image = Image.new("RGBA", result.size, colors[index])
        multiplied = ImageChops.multiply(result, color_image)
        tinted = Image.blend(multiplied, color_image, 0.12)
        result = Image.composite(tinted, result, channel)
    return result


def _resize_preview_image(image, size: Tuple[int, int]):
    if image.size == size:
        return image
    try:
        from PIL import Image  # type: ignore

        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
    except Exception:
        resample = 1
    return image.resize(size, resample)


def _resource_preview_color_rgbas(resource: Any | None) -> List[Tuple[int, int, int, int]]:
    color_infos = list(getattr(resource, "color_infos", []) or []) if resource is not None else []
    out: List[Tuple[int, int, int, int]] = []
    for color_info in color_infos[:4]:
        rgba = getattr(color_info, "base_color", None)
        if rgba is None and isinstance(color_info, dict):
            rgba = color_info.get("base_color") or color_info.get("baseColor")
        color = _rgba255_from_value(rgba)
        if color is not None:
            out.append(color)
    if not out:
        out = _default_preview_color_rgbas(resource)
    while len(out) < 4:
        out.append(out[-1] if out else (255, 255, 255, 255))
    return out


def _should_apply_global_preview_tint(resource: Any | None) -> bool:
    if resource is None:
        return False
    family = _preview_material_family(
        getattr(resource, "group", "") if resource is not None else "",
        getattr(resource, "main_data", "") if resource is not None else "",
        getattr(resource, "list_name", "") if resource is not None else "",
    )
    if family == "hair":
        return True
    if list(getattr(resource, "color_infos", []) or []):
        return False
    return family in {"body", "head", "hair"}


def _should_force_opaque_preview_texture(
    resource: Any | None,
    primary: _PreviewMaterialBinding,
    bindings: Sequence[_PreviewMaterialBinding],
) -> bool:
    family = _preview_material_family(
        getattr(resource, "group", "") if resource is not None else "",
        getattr(resource, "main_data", "") if resource is not None else "",
        getattr(resource, "list_name", "") if resource is not None else "",
        primary.material_name,
        primary.mesh_name,
        primary.game_object_name,
    )
    if family not in {"body", "head", "face", "hair"}:
        return False
    text = _preview_norm(
        " ".join(
            [
                primary.shader_name,
                primary.shader_keywords,
                primary.material_name,
                *(binding.texture_property for binding in bindings),
            ]
        )
    )
    return "alphamask" not in text and "transparent" not in text and "cutout" not in text


def _default_preview_color_rgbas(resource: Any | None) -> List[Tuple[int, int, int, int]]:
    family = _preview_material_family(
        getattr(resource, "group", "") if resource is not None else "",
        getattr(resource, "main_data", "") if resource is not None else "",
        getattr(resource, "list_name", "") if resource is not None else "",
    )
    if family in {"body", "head"}:
        return [(244, 205, 181, 255)]
    if family == "hair":
        return [(205, 216, 238, 255)]
    return [(255, 255, 255, 255)]


def _rgba255_from_rgb(value: Tuple[float, float, float]) -> Tuple[int, int, int, int]:
    return tuple(int(max(0.0, min(1.0, float(item))) * 255) for item in value[:3]) + (255,)


def _rgba255_from_value(value: Any) -> Tuple[int, int, int, int] | None:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return None
    try:
        values = [float(item) for item in list(value)[:4]]
    except Exception:
        return None
    while len(values) < 4:
        values.append(1.0)
    if any(item > 1.01 for item in values):
        values = [item / 255.0 for item in values]
    return tuple(int(max(0.0, min(1.0, item)) * 255) for item in values[:4])  # type: ignore[return-value]


def _load_preview_face_style(card_path: str, game: str, warnings: List[str]) -> ParsedFaceStyle | None:
    if not card_path:
        return None
    try:
        parsed = parse_character_card_ids(card_path, game=game or "auto")
        return parsed.custom.face_style
    except Exception as exc:
        warnings.append(tr("report.load_preview_face_style.text_06a5f72b59", value1=exc))
        return None


def _face_style_preview_binding(
    mesh_name: str,
    main_data: str,
    face_style: ParsedFaceStyle | None,
    texture_roots: Sequence[Path],
    texture_source_index: _PreviewTextureSourceIndex | None = None,
) -> _PreviewMaterialBinding | None:
    if face_style is None:
        return None
    role = _face_mesh_material_role(mesh_name, main_data)
    if not role:
        return None
    texture_names, diffuse = _face_role_texture_names_and_diffuse(face_style, role)
    texture_path = _find_first_preview_texture_path(texture_names, texture_roots)
    texture_source = None if texture_path else (texture_source_index.find(texture_names) if texture_source_index else None)
    if texture_path is None and texture_source is None:
        return None
    material_name = {
        "eye": "koi_card_eye",
        "eyebrow": "koi_card_eyebrow",
        "eyeline_up": "koi_card_eyeline_up",
        "eyeline_down": "koi_card_eyeline_down",
    }.get(role, "koi_card_face_detail")
    return _PreviewMaterialBinding(
        material_name=material_name,
        mesh_name=mesh_name,
        game_object_name=main_data,
        confidence="card_face_style",
        diffuse=diffuse,
        color_flags=(1, 0, 0),
        texture_name=(texture_path.stem if texture_path else (texture_source.texture_name if texture_source else (texture_names[0] if texture_names else ""))),
        texture_path=texture_path,
        texture_property="_MainTex",
        source="card_face_style",
        bundle_path=str(texture_source.source_path) if texture_source else "",
        texture_path_id=texture_source.path_id if texture_source else "",
        slot_rank=0,
    )


def _face_mesh_material_role(mesh_name: str, main_data: str) -> str:
    text = _preview_norm(f"{mesh_name} {main_data}")
    if "hitomi" in text or "pupil" in text:
        return "eye"
    if "mayuge" in text or "mayu" in text or "brow" in text:
        return "eyebrow"
    if "eyeline" in text:
        if "low" in text or "down" in text:
            return "eyeline_down"
        return "eyeline_up"
    return ""


def _face_role_texture_names_and_diffuse(
    face_style: ParsedFaceStyle,
    role: str,
) -> Tuple[List[str], Tuple[float, float, float] | None]:
    hints = face_style.texture_hints()
    if role == "eye":
        pupil = face_style.pupil[0] if face_style.pupil else None
        return list(hints.get("eye") or []), _rgb_from_rgba(getattr(pupil, "base_color", None))
    if role == "eyebrow":
        return list(hints.get("eyebrow") or []), _rgb_from_rgba(face_style.eyebrow_color)
    if role == "eyeline_up":
        return list(hints.get("eyeline_up") or []), _rgb_from_rgba(face_style.eyeline_color)
    if role == "eyeline_down":
        return list(hints.get("eyeline_down") or []), _rgb_from_rgba(face_style.eyeline_color)
    return [], None


def _kk_body_style_preview_bindings(
    resource: Any | None,
    face_style: ParsedFaceStyle | None,
    texture_source_index: _PreviewTextureSourceIndex | None,
) -> List[_PreviewMaterialBinding]:
    if resource is None or texture_source_index is None:
        return []
    family = _preview_material_family(
        getattr(resource, "group", "") or "",
        getattr(resource, "main_data", "") or "",
        getattr(resource, "list_name", "") or "",
    )
    if family != "body":
        return []
    detail_id = int(getattr(face_style, "detail_id", 0) or 0) if face_style is not None else 0
    suffix = f"{detail_id:02d}"
    specs = (
        ("_DetailMask", [f"cf_body_{suffix}_md", f"cf_body_{suffix}_n", f"cf_body_{suffix}_n_low"]),
        ("_LineMask", [f"cf_body_{suffix}_line", f"cf_body_{suffix}_line_low"]),
    )
    out: List[_PreviewMaterialBinding] = []
    for prop, texture_names in specs:
        source = texture_source_index.find(texture_names)
        if source is None:
            continue
        out.append(
            _PreviewMaterialBinding(
                material_name=str(getattr(resource, "main_data", "") or "koi_body_detail"),
                mesh_name=str(getattr(resource, "main_data", "") or ""),
                game_object_name=str(getattr(resource, "main_data", "") or ""),
                confidence="card_body_style",
                texture_name=source.texture_name,
                texture_property=prop,
                source="card_body_style",
                bundle_path=str(source.source_path),
                texture_path_id=source.path_id,
                slot_rank=_preview_texture_slot_rank(prop),
            )
        )
    return _merge_preview_bindings(out)


def _find_first_preview_texture_path(texture_names: Sequence[str], roots: Sequence[Path]) -> Path | None:
    for texture_name in texture_names:
        found = _find_preview_texture_path(texture_name, roots)
        if found is not None:
            return found
    return None


def _load_preview_texture_source_index(
    chara_asset_index_path: str | Path | None,
    game_root: Path,
    warnings: List[str],
) -> _PreviewTextureSourceIndex | None:
    if not chara_asset_index_path:
        return None
    path = Path(chara_asset_index_path)
    if not path.exists() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        warnings.append(f"Failed to read preview texture source index: {path} | {exc}")
        return None

    base_root = (Path(game_root) / "abdata").resolve()
    sources: List[_PreviewTextureSource] = []
    packages = data.get("packages") or {}
    if not isinstance(packages, dict):
        return None
    for package in packages.values():
        if not isinstance(package, dict):
            continue
        for asset in package.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            if str(asset.get("type") or "") not in _TEXTURE_TYPES:
                continue
            texture_name = str(asset.get("name") or "").strip()
            source = Path(str(asset.get("source") or ""))
            package_name = str(asset.get("package_name") or package.get("package_name") or "").strip()
            path_id = str(asset.get("path_id") or "")
            if not texture_name or not path_id:
                continue
            try:
                resolved = _resolve_preview_texture_source_path(source, package_name, game_root)
                if resolved is None or base_root not in resolved.parents:
                    continue
            except Exception:
                continue
            sources.append(_PreviewTextureSource(texture_name=texture_name, source_path=resolved, path_id=path_id))
    return _PreviewTextureSourceIndex(sources) if sources else None


def _resolve_preview_texture_source_path(source: Path, package_name: str, game_root: Path) -> Path | None:
    if source.exists() and source.is_file():
        return source.resolve()
    package_name = str(package_name or "").strip()
    if not package_name:
        return None
    filename = package_name if package_name.lower().endswith(".unity3d") else f"{package_name}.unity3d"
    candidates = [
        Path(game_root) / "abdata" / "chara" / filename,
        Path(game_root) / "abdata" / "chara" / "54" / filename,
        Path(game_root) / "abdata" / "chara" / "50" / filename,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    return None


def _load_preview_shader_profile_index(
    material_graphs: str | Path | Sequence[str | Path] | None,
    warnings: List[str],
) -> _PreviewShaderProfileIndex | None:
    graph_paths = _coerce_path_list(material_graphs)
    if not graph_paths:
        return None
    profiles: List[_PreviewShaderProfile] = []
    for graph_path in graph_paths:
        if not graph_path.exists() or not graph_path.is_file():
            continue
        try:
            data = json.loads(graph_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(f"Failed to read preview material graph: {graph_path} | {exc}")
            continue
        for renderer in data.get("renderers") or []:
            if not isinstance(renderer, dict):
                continue
            mesh_ref = renderer.get("mesh_ref") or {}
            mesh_path_id = str(mesh_ref.get("path_id") or renderer.get("mesh_path_id") or "")
            mesh_name = str(renderer.get("mesh_name") or renderer.get("game_object_name") or "")
            for material in renderer.get("materials") or []:
                profile = _shader_profile_from_graph_material(material, mesh_name, mesh_path_id)
                if profile is not None:
                    profiles.append(profile)
    return _PreviewShaderProfileIndex(profiles) if profiles else None


def _shader_profile_from_graph_material(
    material: Dict[str, Any],
    mesh_name: str,
    mesh_path_id: str,
) -> _PreviewShaderProfile | None:
    if not isinstance(material, dict):
        return None
    material_ref = material.get("material_ref") or {}
    material_path_id = str(material_ref.get("path_id") or material.get("material_path_id") or "")
    material_name = str(material.get("name") or material.get("material_name") or "")
    shader_name = str(material.get("shader_name") or "")
    shader_keywords = str(material.get("shader_keywords") or "")
    texture_slots = tuple(
        str(slot.get("property_name") or "")
        for slot in material.get("texture_slots") or []
        if isinstance(slot, dict) and str(slot.get("property_name") or "")
    )
    shader_properties = tuple(
        str(prop.get("name") or "")
        for prop in material.get("shader_properties") or []
        if isinstance(prop, dict) and str(prop.get("name") or "")
    )
    if not (material_path_id or material_name or shader_name or shader_keywords or texture_slots or shader_properties):
        return None
    return _PreviewShaderProfile(
        material_name=material_name,
        mesh_name=mesh_name,
        shader_name=shader_name,
        shader_keywords=shader_keywords,
        material_path_id=material_path_id,
        mesh_path_id=str(mesh_path_id or ""),
        texture_slots=texture_slots,
        shader_properties=shader_properties,
    )


def _find_preview_shader_profile(
    shader_profile_index: _PreviewShaderProfileIndex | None,
    mesh_name: str,
    main_data: str = "",
    *,
    mesh_path_id: str = "",
    material_path_id: str = "",
    material_name: str = "",
) -> _PreviewShaderProfile | None:
    if shader_profile_index is None:
        return None
    return shader_profile_index.find(
        mesh_name,
        main_data,
        mesh_path_id=mesh_path_id,
        material_path_id=material_path_id,
        material_name=material_name,
    )


def _apply_preview_shader_profile(
    bindings: Sequence[_PreviewMaterialBinding],
    profile: _PreviewShaderProfile,
) -> None:
    for binding in bindings:
        if not binding.shader_name:
            binding.shader_name = profile.shader_name
        if not binding.shader_keywords:
            binding.shader_keywords = profile.shader_keywords


def _binding_from_shader_profile(profile: _PreviewShaderProfile, *, mesh_name: str = "") -> _PreviewMaterialBinding:
    return _PreviewMaterialBinding(
        material_name=profile.material_name or mesh_name or "koi_preview_material",
        mesh_name=mesh_name or profile.mesh_name,
        game_object_name=profile.mesh_name,
        confidence="shader_profile",
        texture_property="",
        source="material_graph",
        mesh_path_id=profile.mesh_path_id,
        material_path_id=profile.material_path_id,
        shader_name=profile.shader_name,
        shader_keywords=profile.shader_keywords,
    )


def _load_preview_material_binding_index(
    material_maps: str | Path | Sequence[str | Path] | None,
    texture_roots: str | Path | Sequence[str | Path] | None,
    warnings: List[str],
) -> _PreviewMaterialBindingIndex | None:
    map_paths = _coerce_path_list(material_maps)
    if not map_paths:
        return None
    roots = [path for path in _coerce_path_list(texture_roots) if path.exists()]
    bindings: List[_PreviewMaterialBinding] = []
    for map_path in map_paths:
        if not map_path.exists():
            warnings.append(tr("report.load_preview_material_binding_index.text_851f24b0b8", value1=map_path))
            continue
        if map_path.suffix.lower() == ".jsonl":
            bindings.extend(_bindings_from_renderer_texture_jsonl(map_path, warnings))
            continue
        try:
            data = json.loads(map_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(tr("report.load_preview_material_binding_index.text_3d2fe97b21", value1=map_path, value2=exc))
            continue
        for entry in data.get("entries") or []:
            binding = _binding_from_preview_material_entry(entry, roots)
            if binding:
                bindings.append(binding)
    if not bindings:
        warnings.append(tr("report.load_preview_material_binding_index.text_73763485c5"))
        return None
    return _PreviewMaterialBindingIndex(bindings)


def _bindings_from_renderer_texture_jsonl(path: Path, warnings: List[str]) -> List[_PreviewMaterialBinding]:
    bindings: List[_PreviewMaterialBinding] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                text = line.strip()
                if not text:
                    continue
                try:
                    row = json.loads(text)
                except Exception:
                    continue
                binding = _binding_from_renderer_texture_row(row)
                if binding:
                    bindings.append(binding)
    except Exception as exc:
        warnings.append(f"Failed to read renderer texture binding index: {path} | {exc}")
    return bindings


def _binding_from_renderer_texture_row(row: Dict[str, Any]) -> _PreviewMaterialBinding | None:
    if str(row.get("status") or "linked") != "linked":
        return None
    texture_path_id = str(row.get("texture_path_id") or "")
    if not texture_path_id:
        return None
    slot = str(row.get("slot") or "")
    slot_rank = _preview_texture_slot_rank(slot)
    if slot_rank >= 90:
        return None
    return _PreviewMaterialBinding(
        material_name=str(row.get("material_name") or row.get("game_object_name") or "koi_preview_material"),
        mesh_name=str(row.get("mesh_name") or ""),
        game_object_name=str(row.get("game_object_name") or ""),
        confidence="renderer_texture_index",
        texture_name=str(row.get("texture_name") or ""),
        texture_path=Path(row["exported_texture_path"]) if row.get("exported_texture_path") else None,
        texture_property=slot,
        source="renderer_texture_index",
        bundle_path=str(row.get("bundle_path") or ""),
        mesh_path_id=str(row.get("mesh_path_id") or ""),
        material_path_id=str(row.get("material_path_id") or ""),
        texture_path_id=texture_path_id,
        texture_file_id=str(row.get("texture_file_id") or ""),
        slot_rank=slot_rank,
        shader_name=str(row.get("shader_name") or ""),
        shader_keywords=str(row.get("shader_keywords") or ""),
    )


def _binding_from_preview_material_entry(entry: Dict[str, Any], texture_roots: Sequence[Path]) -> _PreviewMaterialBinding | None:
    materials = list(entry.get("material_candidates") or [])
    if not materials:
        return None
    materials.sort(key=lambda item: (-float(item.get("score") or 0), str(item.get("material_name") or "")))
    material = materials[0]
    texture = _best_preview_texture_candidate(material)
    texture_name = str(texture.get("texture_name") or "") if texture else ""
    texture_path = _find_preview_texture_path(texture_name, texture_roots) if texture_name else None
    return _PreviewMaterialBinding(
        material_name=str(material.get("material_name") or entry.get("game_object_name") or "koi_preview_material"),
        mesh_name=str(entry.get("mesh_name") or ""),
        game_object_name=str(entry.get("game_object_name") or ""),
        confidence=str(entry.get("confidence") or ""),
        diffuse=_preview_default_diffuse(entry),
        color_flags=_preview_color_flags(entry),
        texture_name=texture_name,
        texture_path=texture_path,
        texture_property=str(texture.get("property_name") or "") if texture else "",
        shader_name=str(material.get("shader_name") or ""),
        shader_keywords=str(material.get("shader_keywords") or ""),
    )


def _best_preview_texture_candidate(material: Dict[str, Any]) -> Dict[str, Any] | None:
    candidates = []
    for tex in material.get("texture_candidates") or []:
        if not tex.get("texture_name"):
            continue
        role = str(tex.get("preview_role") or "")
        prop = str(tex.get("property_name") or "")
        if role not in _PREVIEW_DIFFUSE_TEXTURE_ROLES and prop not in _PREVIEW_DIFFUSE_TEXTURE_PROPS:
            continue
        prop_rank = _PREVIEW_DIFFUSE_TEXTURE_PROPS.index(prop) if prop in _PREVIEW_DIFFUSE_TEXTURE_PROPS else len(_PREVIEW_DIFFUSE_TEXTURE_PROPS)
        candidates.append((prop_rank, -float(tex.get("score") or 0), str(tex.get("texture_name") or ""), tex))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][3]


def _find_preview_texture_path(texture_name: str, roots: Sequence[Path]) -> Path | None:
    if not texture_name:
        return None
    raw_name = str(texture_name).strip()
    stem_name = Path(raw_name).stem
    wanted = _preview_norm(stem_name)
    suffixes = (".png", ".tga", ".jpg", ".jpeg", ".webp")
    for root in roots:
        direct_candidates = [
            root / raw_name,
            root / "Texture2D" / raw_name,
            root / "Sprite" / raw_name,
        ]
        if Path(raw_name).suffix.lower() not in suffixes:
            for suffix in suffixes:
                direct_candidates.extend(
                    [
                        root / f"{raw_name}{suffix}",
                        root / "Texture2D" / f"{raw_name}{suffix}",
                        root / "Sprite" / f"{raw_name}{suffix}",
                    ]
                )
        for path in direct_candidates:
            if path.exists() and path.is_file():
                return path
    for root in roots:
        try:
            for path in root.rglob("*"):
                if path.is_file() and path.suffix.lower() in suffixes and _preview_norm(path.stem) == wanted:
                    return path
        except Exception:
            continue
    return None


def _preview_default_diffuse(entry: Dict[str, Any]) -> Tuple[float, float, float] | None:
    colors = list(entry.get("default_colors") or [])
    if not colors:
        return None
    first = colors[0]
    try:
        return (
            max(0.0, min(1.0, float(first.get("r", 0.72)))),
            max(0.0, min(1.0, float(first.get("g", 0.74)))),
            max(0.0, min(1.0, float(first.get("b", 0.80)))),
        )
    except Exception:
        return None


def _preview_color_flags(entry: Dict[str, Any]) -> Tuple[int, int, int]:
    values = list(entry.get("color_flags") or [])
    values = (values + [0, 0, 0])[:3]
    out: list[int] = []
    for value in values:
        try:
            out.append(1 if int(value) else 0)
        except Exception:
            out.append(0)
    return out[0], out[1], out[2]


def _resource_preview_diffuse(resource: Any | None, binding: _PreviewMaterialBinding) -> Tuple[float, float, float] | None:
    if resource is None:
        return None
    color_infos = list(getattr(resource, "color_infos", []) or [])
    if not color_infos:
        return None
    index = _first_enabled_color_index(binding.color_flags)
    if index >= len(color_infos):
        index = 0
    color_info = color_infos[index]
    rgba = getattr(color_info, "base_color", None)
    if rgba is None and isinstance(color_info, dict):
        rgba = color_info.get("base_color") or color_info.get("baseColor")
    return _rgb_from_rgba(rgba)


def _first_enabled_color_index(flags: Sequence[int]) -> int:
    for index, flag in enumerate(list(flags)[:3]):
        try:
            if int(flag):
                return index
        except Exception:
            pass
    return 0


def _rgb_from_rgba(value: Any) -> Tuple[float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return None
    try:
        rgb = [float(value[0]), float(value[1]), float(value[2])]
    except Exception:
        return None
    if any(item > 1.01 for item in rgb):
        rgb = [item / 255.0 for item in rgb]
    return tuple(max(0.0, min(1.0, item)) for item in rgb)  # type: ignore[return-value]


def _coerce_path_list(value: str | Path | Sequence[str | Path] | None) -> List[Path]:
    if value is None:
        return []
    if isinstance(value, (str, Path)):
        text = str(value)
        if not text:
            return []
        return [Path(part) for part in text.split(";") if part]
    return [Path(item) for item in value if str(item or "")]


def _preview_binding_sort_key(binding: _PreviewMaterialBinding) -> Tuple[int, str, str]:
    return (_preview_texture_slot_rank(binding.texture_property) if binding.slot_rank >= 999 else binding.slot_rank, binding.material_name, binding.texture_name)


def _preview_bindings_for_same_material(
    selected: _PreviewMaterialBinding,
    bindings: Sequence[_PreviewMaterialBinding],
) -> List[_PreviewMaterialBinding]:
    material_pid = str(selected.material_path_id or "")
    material_name = _preview_norm(selected.material_name)
    mesh_pid = str(selected.mesh_path_id or "")
    out: List[_PreviewMaterialBinding] = []
    for binding in bindings:
        if mesh_pid and str(binding.mesh_path_id or "") and str(binding.mesh_path_id or "") != mesh_pid:
            continue
        if material_pid:
            if str(binding.material_path_id or "") != material_pid:
                continue
        elif material_name and _preview_norm(binding.material_name) != material_name:
            continue
        out.append(binding)
    return _merge_preview_bindings(out or [selected])


def _merge_preview_bindings(bindings: Sequence[_PreviewMaterialBinding]) -> List[_PreviewMaterialBinding]:
    out: List[_PreviewMaterialBinding] = []
    seen: Set[Tuple[str, str]] = set()
    for binding in sorted((item for item in bindings if item is not None), key=_preview_binding_sort_key):
        prop = str(binding.texture_property or "")
        texture_key = str(binding.texture_path_id or binding.texture_name or binding.texture_path or "")
        key = (prop, texture_key)
        if key in seen:
            continue
        seen.add(key)
        out.append(binding)
    return out


def _preview_bundle_key(value: str | Path | None) -> str:
    if not value:
        return ""
    text = str(value).split("!", 1)[0]
    try:
        return str(Path(text).resolve()).lower()
    except Exception:
        return str(Path(text)).replace("\\", "/").lower()


def _preview_texture_slot_rank(slot_name: str) -> int:
    slot = str(slot_name or "")
    if slot in _PREVIEW_DIFFUSE_TEXTURE_PROPS:
        return _PREVIEW_DIFFUSE_TEXTURE_PROPS.index(slot)
    lower = slot.lower()
    if "main" in lower or "base" in lower or "diffuse" in lower or "albedo" in lower:
        return 20
    if "detail" in lower or "color" in lower or "alpha" in lower or "line" in lower:
        return 40
    if "bump" in lower or "normal" in lower:
        return 95
    return 999


def _preview_lookup_keys(mesh_name: str, main_data: str = "") -> List[str]:
    keys: List[str] = []
    for value in (mesh_name, main_data):
        norm = _preview_norm(value)
        if not norm:
            continue
        keys.append(norm)
        keys.append(_preview_strip_prefixes(norm))
        if norm.startswith("mesh_"):
            keys.append(norm[5:])
    return [key for key in dict.fromkeys(keys) if key]


def _preview_binding_score(
    binding: _PreviewMaterialBinding,
    mesh_name: str,
    main_data: str,
    mesh_tokens: Set[str],
    main_tokens: Set[str],
) -> float:
    names = [binding.mesh_name, binding.game_object_name]
    mesh_norm = _preview_norm(mesh_name)
    main_norm = _preview_norm(main_data)
    target_family = _preview_material_family(mesh_name, main_data)
    binding_family = _preview_material_family(*names, binding.material_name, binding.texture_name)
    if target_family and binding_family != target_family:
        return 0.0
    score = 0.0
    for name in names:
        norm = _preview_norm(name)
        stripped = _preview_strip_prefixes(norm)
        if norm and norm == mesh_norm:
            score = max(score, 130.0)
        if stripped and stripped == _preview_strip_prefixes(mesh_norm):
            score = max(score, 118.0)
        if main_norm and stripped and stripped == _preview_strip_prefixes(main_norm):
            score = max(score, 104.0)
        tokens = _preview_tokens(name)
        overlap = len(tokens & (mesh_tokens | main_tokens))
        if overlap:
            score = max(score, 50.0 + overlap * 12.0)
    if binding.confidence == "high":
        score += 5.0
    elif binding.confidence == "low":
        score -= 8.0
    return score


def _preview_binding_is_plausible_for_target(binding: _PreviewMaterialBinding, mesh_name: str, main_data: str) -> bool:
    target_text = _preview_norm(f"{mesh_name} {main_data}")
    material_text = _preview_norm(f"{binding.material_name} {binding.texture_name}")
    if not material_text:
        return False
    if "dummy" in material_text and "dummy" not in target_text:
        return False
    target_family = _preview_material_family(mesh_name, main_data)
    material_family = _preview_material_family(binding.material_name, binding.texture_name)
    if target_family and material_family and target_family != material_family:
        return False
    target_tokens = _preview_tokens(f"{mesh_name} {main_data}")
    material_tokens = _preview_tokens(f"{binding.material_name} {binding.texture_name}")
    if target_tokens & material_tokens:
        return True
    if target_family and material_family == target_family:
        return True
    # Body materials are often named by skin/body texture rather than the mesh.
    if target_family == "body" and any(token in material_text for token in ("body", "skin", "dou")):
        return True
    return False


def _preview_tokens(value: str) -> Set[str]:
    return {
        part
        for part in re.split(r"[^a-z0-9]+", _preview_strip_prefixes(_preview_norm(value)))
        if len(part) > 1 and not part.isdigit() and part not in _PREVIEW_COMMON_TOKENS
    }


def _preview_strip_prefixes(value: str) -> str:
    return re.sub(r"^(mesh_|p_)?(cf_|cm_)?(o_|m_|n_)+", "", value)


def _preview_norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9_]+", "", str(value or "").strip().lower())


_PREVIEW_COMMON_TOKENS = {
    "body",
    "cf",
    "cm",
    "bottom",
    "bot",
    "clothes",
    "face",
    "hair",
    "head",
    "low",
    "hi",
    "md",
    "mc",
    "mt",
    "shoe",
    "shoes",
    "socks",
    "tex",
    "top",
    "mat",
    "mesh",
}


def _preview_material_family(*values: Any) -> str:
    text = " ".join(_preview_norm(value) for value in values if value)
    if not text:
        return ""
    if any(token in text for token in ("hair", "kami")):
        return "hair"
    if any(token in text for token in ("eyeline", "eyeliner")):
        return "eyeline"
    if any(token in text for token in ("mayu", "mayuge", "eyebrow")):
        return "eyebrow"
    if any(token in text for token in ("hitomi", "pupil", "eye")):
        return "eye"
    if any(token in text for token in ("face", "head")):
        return "head"
    if any(token in text for token in ("body", "dou")):
        return "body"
    if any(token in text for token in ("top", "jacket", "shirt", "cloth_top")):
        return "clothes_top"
    if any(token in text for token in ("bot", "bottom", "skirt", "pants", "cloth_bot")):
        return "clothes_bottom"
    if any(token in text for token in ("bra", "shorts", "inner", "underwear")):
        return "underwear"
    if any(token in text for token in ("socks", "stocking", "legwear", "panst")):
        return "legwear"
    if any(token in text for token in ("shoe", "shoes")):
        return "shoes"
    if any(token in text for token in ("acs", "accessory")):
        return "accessory"
    return ""


def _choose_material_export_for_mesh(mesh_name: str, material_exports: Sequence[PreciseExportedAsset]) -> Tuple[Path | None, str]:
    if not material_exports:
        return None, "koi_material"
    mesh_tokens = _material_match_tokens(mesh_name)
    scored: List[Tuple[int, int, PreciseExportedAsset]] = []
    for index, material in enumerate(material_exports):
        mat_name = material.name or Path(material.output_path).stem
        mat_tokens = _material_match_tokens(mat_name)
        overlap = len(mesh_tokens & mat_tokens)
        if mesh_name and mat_name and _norm_name(mesh_name) in _norm_name(mat_name):
            overlap += 2
        if mat_name and mesh_name and _norm_name(mat_name).replace("cf_m_", "").replace("acs_m_", "") in _norm_name(mesh_name):
            overlap += 2
        scored.append((overlap, -index, material))
    scored.sort(reverse=True)
    if not scored or scored[0][0] <= 0:
        return None, "koi_material"
    chosen = scored[0][2]
    return Path(chosen.output_path), _safe_filename(chosen.name or "koi_material", "koi_material")


def _material_match_tokens(value: str) -> Set[str]:
    text = _norm_name(value)
    text = re.sub(r"^(mesh_|cf_m_|acs_m_|cm_m_|o_|cf_o_)", "", text)
    tokens = {part for part in re.split(r"[_\\W]+", text) if len(part) >= 2}
    compact = re.sub(r"[^a-z0-9]+", "", text)
    if compact:
        tokens.add(compact)
    return tokens


def _base_export_item(resource: ResolvedKoiResource, bundle_path: Path, obj, *, kind: str, match_kind: str) -> PreciseExportedAsset:
    return PreciseExportedAsset(
        group=resource.group,
        slot_index=resource.slot_index,
        slot_name=resource.slot_name,
        item_id=resource.item_id,
        list_name=resource.list_name,
        main_ab=resource.main_ab,
        main_data=resource.main_data,
        kind=kind,
        type_name=_safe_type_name(obj),
        path_id=_path_id_of(obj),
        match_kind=match_kind,
        bundle_path=str(bundle_path),
        accessory_type_id=int(getattr(resource, "accessory_type_id", 0) or 0),
        parent_key=str(getattr(resource, "parent_key", "") or ""),
        add_move_position=_coerce_float3(getattr(resource, "add_move_position", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
        add_move_rotation=_coerce_float3(getattr(resource, "add_move_rotation", (0.0, 0.0, 0.0)), default=(0.0, 0.0, 0.0)),
        add_move_scale=_coerce_float3(getattr(resource, "add_move_scale", (1.0, 1.0, 1.0)), default=(1.0, 1.0, 1.0)),
    )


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


def _iter_resource_targets(mapping: CharacterResourceResolveReport | object, *, include_zero_ids: bool) -> List[Any]:
    out: List[Any] = []
    seen: set[Tuple[str, int, str, str, str]] = set()
    if hasattr(mapping, "slots"):
        items = list(getattr(mapping, "slots", []) or [])
        full_hit_report = True
    else:
        items = (
            list(getattr(mapping, "base_parts", []) or [])
            + list(getattr(mapping, "hair", []) or [])
            + list(getattr(mapping, "clothes", []) or [])
        )
        full_hit_report = False

    for item in items:
        status = str(getattr(item, "status", "") or "")
        if full_hit_report:
            if status != "resolved":
                continue
        elif status not in {"resolved", "dummy"}:
            continue
        item_id = int(getattr(item, "item_id", 0) or 0)
        group = str(getattr(item, "group", "") or "")
        main_data = str(getattr(item, "main_data", "") or "")
        zero_id_is_real_composite = group == "composite_clothes" and bool(main_data) and main_data.lower() != "p_dummy"
        zero_id_is_real_base = group in {"head", "face", "body"} and bool(main_data) and main_data.lower() != "p_dummy"
        if not full_hit_report and not include_zero_ids and item_id == 0 and not zero_id_is_real_composite and not zero_id_is_real_base:
            continue
        main_ab = str(getattr(item, "main_ab", "") or "")
        if not main_ab:
            continue
        if full_hit_report and (not main_data or main_data.lower() == "p_dummy"):
            continue
        key = (
            str(getattr(item, "group", "") or ""),
            int(getattr(item, "slot_index", 0) or 0),
            main_ab.lower(),
            main_data.lower(),
            str(getattr(item, "list_name", "") or "").lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _load_bundle_objects(bundle_path: Path) -> Tuple[bool, str, List[object], Dict[str, object]]:
    try:
        import UnityPy  # type: ignore
    except Exception as exc:
        return False, tr("report.unitypy_status.text_ab49a1b83e", value1=exc), [], {}
    try:
        env = UnityPy.load(str(bundle_path))
        objects = list(getattr(env, "objects", []))
        by_pid = {_path_id_of(obj): obj for obj in objects if _path_id_of(obj)}
        return True, "", objects, by_pid
    except Exception as exc:
        return False, tr("report.load_bundle_objects.text_275cc0ee85", value1=exc), [], {}


def _build_renderer_metadata_index(object_by_pid: Dict[str, object]) -> Dict[str, List[_RendererMetadata]]:
    transforms = _build_transform_metadata_index(object_by_pid)
    go_names: Dict[str, str] = {}
    go_transforms: Dict[str, _TransformMetadata] = {}
    mesh_filters_by_go: Dict[str, str] = {}

    for pid, obj in object_by_pid.items():
        try:
            data = obj.read()
        except Exception:
            continue
        type_name = _safe_type_name(obj)
        if type_name == "GameObject":
            go_names[str(pid)] = str(getattr(data, "m_Name", "") or "")
        elif type_name == "Transform":
            go_pid = _ptr_path_id(getattr(data, "m_GameObject", None))
            if go_pid and str(pid) in transforms:
                go_transforms[go_pid] = transforms[str(pid)]
        elif type_name == "MeshFilter":
            go_pid = _ptr_path_id(getattr(data, "m_GameObject", None))
            mesh_pid = _ptr_path_id(getattr(data, "m_Mesh", None))
            if go_pid and mesh_pid:
                mesh_filters_by_go[go_pid] = mesh_pid

    by_mesh: Dict[str, List[_RendererMetadata]] = {}
    for pid, obj in object_by_pid.items():
        type_name = _safe_type_name(obj)
        if type_name not in {"SkinnedMeshRenderer", "MeshRenderer"}:
            continue
        try:
            data = obj.read()
        except Exception:
            continue
        go_pid = _ptr_path_id(getattr(data, "m_GameObject", None))
        mesh_pid = _ptr_path_id(getattr(data, "m_Mesh", None))
        if not mesh_pid and type_name == "MeshRenderer":
            mesh_pid = mesh_filters_by_go.get(go_pid, "")
        if not mesh_pid:
            continue
        transform = go_transforms.get(go_pid, _TransformMetadata())
        meta = _RendererMetadata(
            renderer_path_id=str(pid),
            renderer_type=type_name,
            mesh_path_id=mesh_pid,
            game_object_path_id=go_pid,
            game_object_name=go_names.get(go_pid, ""),
            transform_path_id=transform.path_id,
            transform_path=transform.path,
            transform_local_position=transform.local_position,
            transform_local_rotation=transform.local_rotation,
            transform_local_scale=transform.local_scale,
            transform_world_position=transform.world_position,
            transform_world_rotation=transform.world_rotation,
            transform_world_scale=transform.world_scale,
            material_path_ids=_pptr_list_path_ids(getattr(data, "m_Materials", None)),
            root_bone_path_id=_ptr_path_id(getattr(data, "m_RootBone", None)),
            bone_count=len(_pptr_list_path_ids(getattr(data, "m_Bones", None))),
        )
        by_mesh.setdefault(mesh_pid, []).append(meta)
    for metas in by_mesh.values():
        metas.sort(key=lambda item: (0 if item.renderer_type == "SkinnedMeshRenderer" else 1, item.transform_path, item.renderer_path_id))
    return by_mesh


def _build_transform_metadata_index(object_by_pid: Dict[str, object]) -> Dict[str, _TransformMetadata]:
    raw: Dict[str, _TransformMetadata] = {}
    go_names: Dict[str, str] = {}
    for pid, obj in object_by_pid.items():
        try:
            data = obj.read()
        except Exception:
            continue
        type_name = _safe_type_name(obj)
        if type_name == "GameObject":
            go_names[str(pid)] = str(getattr(data, "m_Name", "") or "")
        elif type_name == "Transform":
            go_pid = _ptr_path_id(getattr(data, "m_GameObject", None))
            raw[str(pid)] = _TransformMetadata(
                path_id=str(pid),
                game_object_path_id=go_pid,
                parent_path_id=_ptr_path_id(getattr(data, "m_Father", None)),
                local_position=_unity_float3(getattr(data, "m_LocalPosition", None), default=(0.0, 0.0, 0.0)),
                local_rotation=_unity_quat4(getattr(data, "m_LocalRotation", None), default=(0.0, 0.0, 0.0, 1.0)),
                local_scale=_unity_float3(getattr(data, "m_LocalScale", None), default=(1.0, 1.0, 1.0)),
            )
    for meta in raw.values():
        meta.name = go_names.get(meta.game_object_path_id, "")

    def resolve(pid: str, stack: Set[str] | None = None) -> _TransformMetadata:
        meta = raw.get(pid)
        if meta is None:
            return _TransformMetadata()
        if meta.path:
            return meta
        if stack is None:
            stack = set()
        if pid in stack:
            meta.path = meta.name or pid
            return meta
        stack.add(pid)
        parent = raw.get(meta.parent_path_id)
        if parent is not None:
            parent_meta = resolve(parent.path_id, stack)
            meta.world_scale = _mul_float3(parent_meta.world_scale, meta.local_scale)
            meta.world_rotation = _quat_mul(parent_meta.world_rotation, meta.local_rotation)
            scaled_local = _mul_float3(meta.local_position, parent_meta.world_scale)
            rotated_local = _quat_rotate(parent_meta.world_rotation, scaled_local)
            meta.world_position = _add_float3(parent_meta.world_position, rotated_local)
            meta.path = f"{parent_meta.path}/{meta.name or pid}" if parent_meta.path else (meta.name or pid)
        else:
            meta.world_position = meta.local_position
            meta.world_rotation = meta.local_rotation
            meta.world_scale = meta.local_scale
            meta.path = meta.name or pid
        stack.discard(pid)
        return meta

    for pid in list(raw):
        resolve(pid)
    return raw


def _renderer_metadata_for_mesh(
    index: Dict[str, List[_RendererMetadata]],
    mesh_path_id: str,
    main_data: str = "",
) -> _RendererMetadata | None:
    matches = index.get(str(mesh_path_id or "")) or []
    if not matches:
        return None
    main_key = _norm_name(main_data)
    if main_key:
        for meta in matches:
            if main_key in _norm_name(meta.transform_path) or main_key in _norm_name(meta.game_object_name):
                return meta
    return matches[0]


def _apply_renderer_metadata(item: PreciseExportedAsset, metadata: _RendererMetadata | None) -> None:
    if metadata is None:
        return
    item.renderer_path_id = metadata.renderer_path_id
    item.renderer_type = metadata.renderer_type
    item.game_object_path_id = metadata.game_object_path_id
    item.game_object_name = metadata.game_object_name
    item.transform_path_id = metadata.transform_path_id
    item.transform_path = metadata.transform_path
    item.transform_local_position = metadata.transform_local_position
    item.transform_local_rotation = metadata.transform_local_rotation
    item.transform_local_scale = metadata.transform_local_scale
    item.transform_world_position = metadata.transform_world_position
    item.transform_world_rotation = metadata.transform_world_rotation
    item.transform_world_scale = metadata.transform_world_scale
    item.material_path_ids = list(metadata.material_path_ids)
    item.root_bone_path_id = metadata.root_bone_path_id
    item.bone_count = metadata.bone_count


def _unity_float3(value: Any, *, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    if value is None:
        return default
    for attrs in (("x", "y", "z"), ("X", "Y", "Z")):
        try:
            return (float(getattr(value, attrs[0])), float(getattr(value, attrs[1])), float(getattr(value, attrs[2])))
        except Exception:
            pass
    return _coerce_float3(value, default=default)


def _unity_quat4(value: Any, *, default: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    if value is None:
        return default
    for attrs in (("x", "y", "z", "w"), ("X", "Y", "Z", "W")):
        try:
            return (
                float(getattr(value, attrs[0])),
                float(getattr(value, attrs[1])),
                float(getattr(value, attrs[2])),
                float(getattr(value, attrs[3])),
            )
        except Exception:
            pass
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        try:
            return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
        except Exception:
            return default
    return default


def _add_float3(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (float(a[0]) + float(b[0]), float(a[1]) + float(b[1]), float(a[2]) + float(b[2]))


def _mul_float3(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (float(a[0]) * float(b[0]), float(a[1]) * float(b[1]), float(a[2]) * float(b[2]))


def _quat_mul(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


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


def _path_id_of(obj) -> str:
    try:
        return str(obj.path_id)
    except Exception:
        return ""


def _ptr_path_id(value) -> str:
    for attr in ("path_id", "m_PathID", "pathID"):
        try:
            pid = getattr(value, attr, None)
            if pid not in (None, "", 0, "0"):
                return str(pid)
        except Exception:
            pass
    return ""


def _collect_references_from_data(data, out: Set[str], *, max_depth: int = 2, _seen: Optional[Set[int]] = None) -> None:
    if data is None or max_depth < 0:
        return
    if _seen is None:
        _seen = set()
    oid = id(data)
    if oid in _seen:
        return
    _seen.add(oid)

    pid = _ptr_path_id(data)
    if pid:
        out.add(pid)
        # UnityPy PPtr can often resolve to data. Use it sparingly to expose nested renderer -> mesh links.
        try:
            reader = getattr(data, "read", None)
            if callable(reader) and max_depth > 0:
                resolved = reader()
                if resolved is not None and id(resolved) not in _seen:
                    _collect_references_from_data(resolved, out, max_depth=max_depth - 1, _seen=_seen)
        except Exception:
            pass
        return

    if isinstance(data, dict):
        iterable = list(data.values())
    elif isinstance(data, (list, tuple, set)):
        iterable = list(data)
    elif isinstance(data, (str, bytes, int, float, bool)):
        return
    else:
        try:
            raw = vars(data)
            iterable = list(raw.values())
        except Exception:
            iterable = []
        # A few UnityPy generated classes expose interesting public attrs but not vars().
        if not iterable:
            for name in ("m_Component", "m_Components", "m_Mesh", "m_Materials", "m_Material", "m_Renderer", "m_Texture", "m_SavedProperties"):
                try:
                    value = getattr(data, name, None)
                    if value is not None:
                        iterable.append(value)
                except Exception:
                    pass
    if max_depth <= 0:
        return
    for value in iterable[:200]:
        _collect_references_from_data(value, out, max_depth=max_depth - 1, _seen=_seen)


def _collect_prefab_hierarchy_references(obj, object_by_pid: Dict[str, object], out: Set[str]) -> None:
    """Follow GameObject -> Transform children -> Renderer links like SB3Utility.

    Generic PPtr crawling can miss UnityPy generated ComponentPair wrappers.
    KK prefabs commonly put the useful SkinnedMeshRenderer on child
    GameObjects, so resolving the Transform hierarchy is the reliable route.
    """

    try:
        data = obj.read()
    except Exception:
        return
    type_name = _safe_type_name(obj)
    if type_name == "GameObject":
        _collect_game_object_hierarchy(data, object_by_pid, out, seen_transforms=set(), seen_objects=set())
    elif type_name == "Transform":
        _collect_transform_hierarchy(data, object_by_pid, out, seen_transforms=set(), seen_objects=set())


def _collect_game_object_hierarchy(
    game_object: Any,
    object_by_pid: Dict[str, object],
    out: Set[str],
    *,
    seen_transforms: Set[str],
    seen_objects: Set[str],
) -> None:
    go_pid = _object_reader_path_id(game_object)
    if go_pid:
        if go_pid in seen_objects:
            return
        seen_objects.add(go_pid)
        out.add(go_pid)
    for comp_pid in _component_path_ids(game_object):
        out.add(comp_pid)
        comp_obj = object_by_pid.get(comp_pid)
        if comp_obj is None:
            continue
        try:
            comp_data = comp_obj.read()
        except Exception:
            continue
        comp_type = _safe_type_name(comp_obj)
        if comp_type == "Transform":
            _collect_transform_hierarchy(comp_data, object_by_pid, out, seen_transforms=seen_transforms, seen_objects=seen_objects)
        elif comp_type in _RENDERER_TYPES:
            _collect_renderer_references(comp_data, out)
        else:
            _collect_references_from_data(comp_data, out, max_depth=2)


def _collect_transform_hierarchy(
    transform: Any,
    object_by_pid: Dict[str, object],
    out: Set[str],
    *,
    seen_transforms: Set[str],
    seen_objects: Set[str],
) -> None:
    transform_pid = _object_reader_path_id(transform)
    if transform_pid:
        if transform_pid in seen_transforms:
            return
        seen_transforms.add(transform_pid)
        out.add(transform_pid)
    go_pid = _ptr_path_id(getattr(transform, "m_GameObject", None))
    if go_pid:
        out.add(go_pid)
        go_obj = object_by_pid.get(go_pid)
        if go_obj is not None:
            try:
                _collect_game_object_hierarchy(go_obj.read(), object_by_pid, out, seen_transforms=seen_transforms, seen_objects=seen_objects)
            except Exception:
                pass
    for child_pid in _pptr_list_path_ids(getattr(transform, "m_Children", None)):
        out.add(child_pid)
        child_obj = object_by_pid.get(child_pid)
        if child_obj is None:
            continue
        try:
            _collect_transform_hierarchy(child_obj.read(), object_by_pid, out, seen_transforms=seen_transforms, seen_objects=seen_objects)
        except Exception:
            continue


def _collect_renderer_references(renderer: Any, out: Set[str]) -> None:
    for attr in ("m_GameObject", "m_Mesh", "m_RootBone", "m_ProbeAnchor", "m_LightProbeAnchor", "m_StaticBatchRoot"):
        pid = _ptr_path_id(getattr(renderer, attr, None))
        if pid:
            out.add(pid)
    for attr in ("m_Materials", "m_Bones"):
        out.update(_pptr_list_path_ids(getattr(renderer, attr, None)))


def _component_path_ids(game_object: Any) -> List[str]:
    out: List[str] = []
    for attr in ("m_Component", "m_Components"):
        components = getattr(game_object, attr, None)
        if not isinstance(components, (list, tuple)):
            continue
        for item in components:
            pid = _ptr_path_id(getattr(item, "component", None))
            if not pid:
                pid = _ptr_path_id(item)
            if pid:
                out.append(pid)
    return out


def _pptr_list_path_ids(value: Any) -> List[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: List[str] = []
    for item in value:
        pid = _ptr_path_id(item)
        if pid:
            out.append(pid)
    return out


def _object_reader_path_id(data: Any) -> str:
    reader = getattr(data, "object_reader", None)
    try:
        pid = getattr(reader, "path_id", None)
        if pid not in (None, "", 0, "0"):
            return str(pid)
    except Exception:
        pass
    return ""


def _norm_name(value: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", str(value or "").lower())


def _name_tokens(value: str) -> set[str]:
    text = str(value or "").lower()
    chunks = re.split(r"[^a-z0-9]+", text)
    tokens: set[str] = {chunk for chunk in chunks if len(chunk) >= 2}
    norm = _norm_name(value)
    for prefix in ("p_", "o_", "cf_", "cm_"):
        if norm.startswith(prefix):
            tokens.add(norm[len(prefix):])
    if norm:
        tokens.add(norm)
        # p_cf_hair_f_06 should match cf_hair_f_31_06 and hair_f_06-ish names.
        parts = norm.split("_")
        if parts and parts[-1].isdigit():
            tokens.add(parts[-1])
            if len(parts[-1]) == 1:
                tokens.add(f"0{parts[-1]}")
    return tokens


def _looks_related(name: str, main_norm: str, tokens: set[str]) -> bool:
    norm = _norm_name(name)
    if not norm:
        return False
    hair_sig = _hair_main_signature(main_norm)
    if hair_sig is not None:
        part, hair_id = hair_sig
        return _hair_name_matches(norm, part, hair_id)
    family = _main_mesh_family(main_norm)
    if family:
        return _mesh_name_matches_family(norm, family)
    if main_norm and (norm in main_norm or main_norm in norm):
        return True
    for token in tokens:
        token_norm = _norm_name(token)
        if token_norm in _GENERIC_RELATED_TOKENS:
            continue
        if len(token_norm) >= 4 and token_norm in norm:
            return True
    return False


def _main_mesh_family(main_norm: str) -> str:
    text = str(main_norm or "")
    if any(token in text for token in ("shoe", "shoes", "boot", "boots")):
        return "shoes"
    if any(token in text for token in ("top", "shirt", "blouse", "jacket", "parka", "sleeve")):
        return "top"
    if any(token in text for token in ("bot", "bottom", "skirt", "pants", "shorts")):
        return "bottom"
    if any(token in text for token in ("socks", "sock", "tights", "stocking", "panst")):
        return "legwear"
    if "glove" in text:
        return "gloves"
    return ""


def _mesh_name_matches_family(norm_name: str, family: str) -> bool:
    name = str(norm_name or "")
    if family == "shoes":
        return any(token in name for token in ("shoe", "shoes", "boot", "boots", "heel", "loafer", "sandal"))
    if family == "top":
        return any(token in name for token in ("top", "tops", "shirt", "blouse", "jacket", "parka", "sleeve", "outer", "inner"))
    if family == "bottom":
        return any(token in name for token in ("bot", "bottom", "skirt", "pants", "shorts", "lower"))
    if family == "legwear":
        return any(token in name for token in ("sock", "socks", "tights", "stocking", "panst"))
    if family == "gloves":
        return "glove" in name or "hand" in name
    return False


_GENERIC_RELATED_TOKENS = {
    "body",
    "chara",
    "cloth",
    "clothes",
    "hair",
    "shoe",
    "shoes",
    "socks",
    "sock",
    "top",
    "bot",
    "bottom",
    "inner",
    "shorts",
    "wear",
}


def _hair_main_signature(main_norm: str) -> Tuple[str, str] | None:
    match = re.search(r"(?:^|_)hair_([bfso])_(\d+)", str(main_norm or ""))
    if not match:
        return None
    return match.group(1), match.group(2).lstrip("0") or "0"


def _hair_name_matches(norm_name: str, part: str, hair_id: str) -> bool:
    padded = f"{int(hair_id):02d}" if str(hair_id).isdigit() else str(hair_id)
    variants = {str(hair_id), padded}
    for value in variants:
        if f"hair_{part}_{value}" in norm_name:
            return True
        if f"hair{part}{value}" in norm_name:
            return True
    return False


def precise_asset_export_report_to_json(report: PreciseAssetExportReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_asset_export_report_to_text(report: PreciseAssetExportReport) -> str:
    lines: List[str] = []
    lines.append(tr("report.precise_asset_export_report_to_text.text_0a7d79a599"))
    lines.append("")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.game_title, value2=report.game))
    lines.append(tr("report.precise_asset_export_report_to_text.text_56fb267e7c", value1=report.game_root))
    lines.append(tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir))
    lines.append(f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")}")
    if report.unitypy_error:
        lines.append(tr("report.precise_asset_export_report_to_text.text_c37212de60", value1=report.unitypy_error))
    lines.append(
        tr("report.precise_asset_export_report_to_text.text_ea301d4521", value1=report.target_count, value2=report.processed_target_count, value3=report.exported_mesh_count, value4=report.exported_texture_count, value5=report.exported_material_count, value6=report.failed_count)
    )
    lines.append("")

    for target in report.targets:
        lines.append(f"## {target.slot_name} / ID {target.item_id}")
        lines.append(tr("report.precise_asset_export_report_to_text.text_b1f0a703e1", value1=target.status))
        if target.list_name:
            lines.append(f"- List：{target.list_name}")
        if target.name:
            lines.append(f"- Name：{target.name}")
        lines.append(f"- MainAB：{target.main_ab or tr("report.precise_asset_export_report_to_text.text_72077749f7")}")
        lines.append(f"- MainData：{target.main_data or tr("report.precise_asset_export_report_to_text.text_72077749f7")}")
        if target.bundle_path:
            lines.append(f"- Bundle：{target.bundle_path}")
        lines.append(
            tr("report.precise_asset_export_report_to_text.text_4d61c1af5f", value1=target.exact_object_count, value2=target.referenced_object_count, value3=target.candidate_mesh_count, value4=target.candidate_texture_count, value5=target.candidate_material_count)
        )
        lines.append(
            tr("report.precise_asset_export_report_to_text.text_9763b44626", value1=target.exported_mesh_count, value2=target.exported_texture_count, value3=target.exported_material_count, value4=target.failed_count)
        )
        if target.note:
            lines.append(tr("report.character_preview_assembly_report_to_text.text_3833cc1e5e", value1=target.note))
        if target.items:
            lines.append(tr("report.precise_asset_export_report_to_text.text_00d3c49753"))
            for item in target.items[:60]:
                status = "OK" if item.ok else "FAIL"
                path = item.output_path or item.error or ""
                extra = []
                if item.vertex_count:
                    extra.append(f"v={item.vertex_count}")
                if item.triangle_count:
                    extra.append(f"tri={item.triangle_count}")
                if item.width or item.height:
                    extra.append(f"{item.width}×{item.height}")
                extra_text = f" ({', '.join(extra)})" if extra else ""
                lines.append(f"  - [{status}] {item.kind}/{item.match_kind}: {item.name or item.path_id}{extra_text} -> {path}")
        if target.warnings:
            for warning in target.warnings[:20]:
                lines.append(tr("report.precise_asset_export_report_to_text.text_546cdaa73e", value1=warning))
        lines.append("")

    if report.obj_paths:
        lines.append(tr("report.precise_asset_export_report_to_text.text_905d7574bf"))
        for path in report.obj_paths[:120]:
            lines.append(f"- {path}")
        lines.append("")
    if report.warnings:
        lines.append(tr("report.precise_asset_export_report_to_text.text_de1eeaef92"))
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def save_precise_asset_export_report(report: PreciseAssetExportReport, target: str | Path) -> None:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(precise_asset_export_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(precise_asset_export_report_to_text(report), encoding="utf-8")
