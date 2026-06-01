from __future__ import annotations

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
_PREVIEW_DIFFUSE_TEXTURE_PROPS = ("_MainTex", "_DetailMask", "_ColorMask", "_LineMask", "_AlphaMask")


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
        report.warnings.append(f"游戏根目录不存在：{root}")
        return report
    if not available:
        report.warnings.append(status_text)
        return report

    targets = _iter_resource_targets(mapping, include_zero_ids=include_zero_ids)
    report.target_count = len(targets)
    if not targets:
        report.warnings.append("精准映射报告中没有可导出的 MainAB/MainData 条目。")
        return report

    out_root.mkdir(parents=True, exist_ok=True)
    bundle_cache: Dict[str, Tuple[bool, str, List[object], Dict[str, object]]] = {}
    preview_texture_root_paths = [path for path in _coerce_path_list(preview_texture_roots) if path.exists()]
    material_binding_index = _load_preview_material_binding_index(preview_material_maps, preview_texture_root_paths, report.warnings)
    face_style = _load_preview_face_style(report.card_path, profile.key, report.warnings)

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
        )
        report.targets.append(target_report)

        if not resource.main_ab:
            target_report.status = "missing_main_ab"
            target_report.note = "该条目没有 MainAB。"
            continue
        if not resource.main_data or resource.main_data.lower() == "p_dummy":
            target_report.status = "dummy" if resource.main_data.lower() == "p_dummy" else "missing_main_data"
            target_report.note = resource.note or "该条目没有可直接导出的 MainData。"
            continue

        bundle_path = resolve_main_ab_path(root, resource.main_ab, profile)
        target_report.bundle_path = str(bundle_path) if bundle_path else ""
        if not bundle_path or not bundle_path.is_file():
            target_report.status = "bundle_missing"
            target_report.note = f"未在游戏目录中找到 MainAB：{resource.main_ab}"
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

        candidates = _collect_candidate_objects(
            objects,
            object_by_pid,
            resource.main_data,
            max_meshes=_mesh_search_limit_for_resource(resource, max_meshes_per_target),
            max_textures=max_textures_per_target,
            max_materials=max_materials_per_target,
            fallback_same_bundle_meshes=fallback_same_bundle_meshes,
        )
        candidates.meshes = _rank_mesh_candidates_for_resource(resource, candidates.meshes)[:max(0, int(max_meshes_per_target or 0))]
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
            material_binding_index=material_binding_index,
            face_style=face_style,
            preview_texture_roots=preview_texture_root_paths,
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
            target_report.note = f"已导出 Mesh {target_report.exported_mesh_count} 个，Texture {target_report.exported_texture_count} 个。"
        elif target_report.candidate_mesh_count:
            target_report.status = "export_failed"
            target_report.note = "找到候选 Mesh，但导出失败或 UnityPy export 不可用。"
        elif target_report.exact_object_count:
            target_report.status = "exact_no_mesh"
            target_report.note = "找到 MainData 同名对象，但未追踪到可导出的 Mesh。"
        else:
            target_report.status = "no_candidate"
            target_report.note = "未找到 MainData 同名对象或可导出的候选 Mesh。"

    # A small manifest makes the output directory self-describing for later UI/preview stages.
    try:
        (out_root / "precise_asset_export_report.json").write_text(precise_asset_export_report_to_json(report), encoding="utf-8")
        (out_root / "precise_asset_export_report.md").write_text(precise_asset_export_report_to_text(report), encoding="utf-8")
    except Exception as exc:
        report.warnings.append(f"写入导出报告失败：{exc}")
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


@dataclass
class _ObjectCandidateSet:
    exact_objects: List[object] = field(default_factory=list)
    referenced_path_ids: Set[str] = field(default_factory=set)
    meshes: List[Tuple[object, str]] = field(default_factory=list)
    textures: List[Tuple[object, str]] = field(default_factory=list)
    materials: List[Tuple[object, str]] = field(default_factory=list)
    textures_by_path_id: Dict[str, object] = field(default_factory=dict)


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


class _PreviewMaterialBindingIndex:
    def __init__(self, bindings: Sequence[_PreviewMaterialBinding]):
        self.bindings = list(bindings)
        self.by_name: Dict[str, List[_PreviewMaterialBinding]] = {}
        for binding in self.bindings:
            for name in (binding.mesh_name, binding.game_object_name):
                key = _preview_norm(name)
                if key:
                    self.by_name.setdefault(key, []).append(binding)

    def find(self, mesh_name: str, main_data: str = "") -> _PreviewMaterialBinding | None:
        for key in _preview_lookup_keys(mesh_name, main_data):
            matches = self.by_name.get(key)
            if matches:
                return matches[0]
        mesh_tokens = _preview_tokens(mesh_name)
        main_tokens = _preview_tokens(main_data)
        scored: List[Tuple[float, _PreviewMaterialBinding]] = []
        for binding in self.bindings:
            score = _preview_binding_score(binding, mesh_name, main_data, mesh_tokens, main_tokens)
            if score > 0:
                scored.append((score, binding))
        if not scored:
            return None
        scored.sort(key=lambda item: (-item[0], item[1].confidence, item[1].material_name))
        return scored[0][1]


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
            add_unique(result.meshes, obj, "referenced", max_meshes)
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
            add_unique(result.meshes, obj, "head_base", max_meshes)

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
            add_unique(result.meshes, obj, "name_related", max_meshes)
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
    material_binding_index: "_PreviewMaterialBindingIndex | None" = None,
    face_style: ParsedFaceStyle | None = None,
    preview_texture_roots: Sequence[Path] = (),
) -> List[PreciseExportedAsset]:
    items: List[PreciseExportedAsset] = []
    material_hints = [material for material in material_exports if material.ok and material.output_path]
    for obj, reason in meshes:
        item = _base_export_item(resource, bundle_path, obj, kind="mesh", match_kind=reason)
        try:
            data = obj.read()
            mesh_name = _safe_obj_name(data) or item.path_id or "Mesh"
            item.name = mesh_name
            obj_path = _unique_path(output_dir, f"Mesh_{mesh_name}", ".obj")
            item.vertex_count, item.triangle_count = _save_mesh_obj(data, obj_path)
            preview_binding = _face_style_preview_binding(mesh_name, resource.main_data, face_style, preview_texture_roots)
            if preview_binding is None and material_binding_index:
                preview_binding = material_binding_index.find(mesh_name, resource.main_data)
            if preview_binding:
                try:
                    _write_preview_binding_mtl(obj_path, preview_binding, resource)
                except Exception:
                    preview_binding = None
            if not preview_binding:
                mtl_source, material_name = _choose_material_export_for_mesh(mesh_name, material_hints)
                if mtl_source and mtl_source.exists():
                    try:
                        mtl_target = obj_path.with_suffix(".mtl")
                        _copy_mtl_with_local_textures(mtl_source, mtl_target)
                        _inject_obj_material(obj_path, mtl_target, material_name)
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


def _write_preview_binding_mtl(obj_path: Path, binding: _PreviewMaterialBinding, resource: Any | None = None) -> None:
    mtl_path = obj_path.with_suffix(".mtl")
    texture_target: Path | None = None
    if binding.texture_path and binding.texture_path.exists():
        texture_target = _unique_path(mtl_path.parent, binding.texture_path.stem, binding.texture_path.suffix or ".png")
        shutil.copyfile(binding.texture_path, texture_target)
    material_name = _safe_filename(binding.material_name or binding.game_object_name or "koi_preview_material", "koi_preview_material")
    diffuse = _resource_preview_diffuse(resource, binding) or binding.diffuse
    _write_mtl(mtl_path, material_name, diffuse, texture_target)
    _inject_obj_material(obj_path, mtl_path, material_name)


def _load_preview_face_style(card_path: str, game: str, warnings: List[str]) -> ParsedFaceStyle | None:
    if not card_path:
        return None
    try:
        parsed = parse_character_card_ids(card_path, game=game or "auto")
        return parsed.custom.face_style
    except Exception as exc:
        warnings.append(f"璇诲彇瑙掕壊鍗¤劯閮ㄦ牱寮忓け璐ワ細{exc}")
        return None


def _face_style_preview_binding(
    mesh_name: str,
    main_data: str,
    face_style: ParsedFaceStyle | None,
    texture_roots: Sequence[Path],
) -> _PreviewMaterialBinding | None:
    if face_style is None:
        return None
    role = _face_mesh_material_role(mesh_name, main_data)
    if not role:
        return None
    texture_names, diffuse = _face_role_texture_names_and_diffuse(face_style, role)
    texture_path = _find_first_preview_texture_path(texture_names, texture_roots)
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
        texture_name=texture_path.stem if texture_path else (texture_names[0] if texture_names else ""),
        texture_path=texture_path,
        texture_property="_MainTex" if texture_path else "",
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


def _find_first_preview_texture_path(texture_names: Sequence[str], roots: Sequence[Path]) -> Path | None:
    for texture_name in texture_names:
        found = _find_preview_texture_path(texture_name, roots)
        if found is not None:
            return found
    return None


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
            warnings.append(f"预览材质表不存在，已跳过：{map_path}")
            continue
        try:
            data = json.loads(map_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(f"读取预览材质表失败：{map_path} | {exc}")
            continue
        for entry in data.get("entries") or []:
            binding = _binding_from_preview_material_entry(entry, roots)
            if binding:
                bindings.append(binding)
    if not bindings:
        warnings.append("已提供预览材质表，但没有生成可绑定到 OBJ 的材质候选。")
        return None
    return _PreviewMaterialBindingIndex(bindings)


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
    )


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
        return False, f"UnityPy 导入失败：{exc}", [], {}
    try:
        env = UnityPy.load(str(bundle_path))
        objects = list(getattr(env, "objects", []))
        by_pid = {_path_id_of(obj): obj for obj in objects if _path_id_of(obj)}
        return True, "", objects, by_pid
    except Exception as exc:
        return False, f"UnityPy 读取 AssetBundle 失败：{exc}", [], {}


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
    if main_norm and (norm in main_norm or main_norm in norm):
        return True
    # Exact numeric id suffix plus at least one semantic token reduces random bundle noise.
    has_semantic = any(t in norm for t in ("hair", "top", "shoes", "shoe", "bot", "cloth", "body", "cf", "cm"))
    for token in tokens:
        token_norm = _norm_name(token)
        if len(token_norm) >= 4 and token_norm in norm:
            return True
        if has_semantic and token_norm.isdigit() and (norm.endswith(token_norm) or f"_{token_norm}" in norm):
            return True
    return False


def precise_asset_export_report_to_json(report: PreciseAssetExportReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_asset_export_report_to_text(report: PreciseAssetExportReport) -> str:
    lines: List[str] = []
    lines.append("# 角色卡精准本体资源导出报告")
    lines.append("")
    lines.append(f"角色卡：{report.card_path}")
    lines.append(f"游戏类型：{report.game_title} ({report.game})")
    lines.append(f"游戏根目录：{report.game_root}")
    lines.append(f"输出目录：{report.output_dir}")
    lines.append(f"UnityPy：{'可用' if report.unitypy_available else '不可用'}")
    if report.unitypy_error:
        lines.append(f"UnityPy 信息：{report.unitypy_error}")
    lines.append(
        f"统计：targets={report.target_count}, processed={report.processed_target_count}, "
        f"mesh={report.exported_mesh_count}, texture={report.exported_texture_count}, material={report.exported_material_count}, failed={report.failed_count}"
    )
    lines.append("")

    for target in report.targets:
        lines.append(f"## {target.slot_name} / ID {target.item_id}")
        lines.append(f"- 状态：{target.status}")
        if target.list_name:
            lines.append(f"- List：{target.list_name}")
        if target.name:
            lines.append(f"- Name：{target.name}")
        lines.append(f"- MainAB：{target.main_ab or '无'}")
        lines.append(f"- MainData：{target.main_data or '无'}")
        if target.bundle_path:
            lines.append(f"- Bundle：{target.bundle_path}")
        lines.append(
            f"- 候选：exact={target.exact_object_count}, refs={target.referenced_object_count}, "
            f"mesh={target.candidate_mesh_count}, texture={target.candidate_texture_count}, material={target.candidate_material_count}"
        )
        lines.append(
            f"- 导出：mesh={target.exported_mesh_count}, texture={target.exported_texture_count}, "
            f"material={target.exported_material_count}, failed={target.failed_count}"
        )
        if target.note:
            lines.append(f"- 备注：{target.note}")
        if target.items:
            lines.append("- 文件：")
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
                lines.append(f"- 警告：{warning}")
        lines.append("")

    if report.obj_paths:
        lines.append("## 可预览 OBJ")
        for path in report.obj_paths[:120]:
            lines.append(f"- {path}")
        lines.append("")
    if report.warnings:
        lines.append("## 全局警告")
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
