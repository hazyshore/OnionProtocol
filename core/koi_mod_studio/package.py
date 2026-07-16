from __future__ import annotations

import json
import hashlib
import os
import shutil
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from core.koi_loader.zipmod_reader import read_zipmod_manifest

from .chalist import build_chalist_csv, parse_chalist_csv, validate_list_entry
from .manifest import build_manifest_xml, validate_manifest
from .project import (
    ModProject,
    ensure_within_workspace,
    normalize_relative_path,
    save_mod_project,
    sha256_file,
)


StatusCallback = Callable[[str], None]
MAX_IMPORT_ENTRIES = 50_000
MAX_IMPORT_UNCOMPRESSED_BYTES = 64 * 1024 * 1024 * 1024


@dataclass
class BuildDiagnostic:
    severity: str
    code: str
    message: str
    path: str = ""
    step: str = ""
    resource_id: str = ""
    field: str = ""
    fix_target: str = ""


@dataclass
class ModBuildReport:
    ok: bool
    project_id: str
    output_path: str = ""
    diagnostics: list[BuildDiagnostic] = field(default_factory=list)
    entries: list[str] = field(default_factory=list)
    source_unchanged: bool = True
    input_fingerprint: str = ""
    output_sha256: str = ""
    generated_at: str = field(
        default_factory=lambda: (
            datetime.now().astimezone().isoformat(timespec="seconds")
        )
    )

    @property
    def blocked_count(self) -> int:
        return sum(item.severity == "error" for item in self.diagnostics)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["blocked_count"] = self.blocked_count
        return data


@dataclass
class RuntimeValidationResult:
    ok: bool
    guid_found: bool
    log_paths: list[str] = field(default_factory=list)
    matches: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


_DIAGNOSTIC_STEPS = {
    "manifest": "project",
    "legacy_manifest": "project",
    "guid_conflict": "project",
    "missing_asset": "source",
    "unsafe_asset": "source",
    "model_format": "source",
    "bone_contract": "model",
    "analysis_stale": "model",
    "bundle_name": "prefab",
    "prefab_name": "prefab",
    "main_data_missing": "prefab",
    "material_slot": "material",
    "material_texture": "material",
    "missing_thumbnail": "list",
    "unsafe_thumbnail": "list",
    "missing_list": "list",
    "list_entry": "list",
    "duplicate_id": "list",
    "id_conflict": "list",
    "duplicate_target": "list",
    "main_ab_missing": "list",
    "thumb_ab_missing": "list",
    "unity_environment": "validation",
    "missing_bundle": "build",
    "bundle_mapping": "build",
    "low_level_pending": "safe_edit",
    "low_level_unverified": "build",
    "unsafe_bundle": "build",
}


def _diag(
    severity: str,
    code: str,
    message: str,
    path: str = "",
    *,
    step: str = "",
    resource_id: str = "",
    field: str = "",
    fix_target: str = "",
) -> BuildDiagnostic:
    target_step = step or _DIAGNOSTIC_STEPS.get(code, "validation")
    return BuildDiagnostic(
        severity,
        code,
        message,
        path,
        target_step,
        resource_id,
        field,
        fix_target or target_step,
    )


def _identity_conflicts(
    project: ModProject, roots: Iterable[str | Path]
) -> list[BuildDiagnostic]:
    diagnostics: list[BuildDiagnostic] = []
    wanted_ids = {(entry.category, entry.item_id) for entry in project.list_entries}
    source = (
        Path(project.source_zipmod).resolve()
        if project.source_zipmod and Path(project.source_zipmod).exists()
        else None
    )
    seen_files: set[str] = set()
    for raw_root in roots:
        root = Path(raw_root)
        if not root.is_dir():
            continue
        for candidate in root.rglob("*.zipmod"):
            try:
                resolved = candidate.resolve()
                key = str(resolved).casefold()
                if key in seen_files or (source is not None and resolved == source):
                    continue
                seen_files.add(key)
                manifest = read_zipmod_manifest(candidate)
                if (
                    manifest
                    and str(manifest.get("guid") or "").casefold()
                    == project.manifest.guid.casefold()
                ):
                    diagnostics.append(
                        _diag("error", "guid_conflict", f"发现相同 GUID：{candidate}")
                    )
                if not wanted_ids:
                    continue
                with zipfile.ZipFile(candidate, "r") as archive:
                    for name in archive.namelist():
                        if "abdata/list/characustom/" not in name.replace(
                            "\\", "/"
                        ).casefold() or not name.lower().endswith(".csv"):
                            continue
                        try:
                            entry = parse_chalist_csv(archive.read(name))
                        except Exception:
                            continue
                        if (entry.category, entry.item_id) in wanted_ids:
                            diagnostics.append(
                                _diag(
                                    "error",
                                    "id_conflict",
                                    f"{entry.category} ID {entry.item_id} 已存在：{candidate}",
                                    name,
                                )
                            )
            except Exception:
                continue
    return diagnostics


def validate_project(
    project: ModProject,
    *,
    conflict_roots: Iterable[str | Path] = (),
    phase: str = "package",
) -> list[BuildDiagnostic]:
    if phase not in {"readiness", "package"}:
        raise ValueError(f"未知校验阶段：{phase}")
    compatibility = project.workflow.mode == "safe_edit"
    legacy_template_identity = project.workflow.mode == "template_retarget" and bool(
        project.build_options.get("preserve_template_identity")
    )
    if compatibility or legacy_template_identity:
        structural_manifest_errors = validate_manifest(
            project.manifest, compatibility=True
        )
        strict_manifest_errors = validate_manifest(project.manifest)
        diagnostics = [
            _diag("error", "manifest", message)
            for message in structural_manifest_errors
        ]
        diagnostics.extend(
            _diag("warning", "legacy_manifest", message)
            for message in strict_manifest_errors
            if message not in structural_manifest_errors
        )
    elif project.workflow.mode == "bundle_retarget" and phase == "readiness":
        diagnostics = [
            _diag("warning", "manifest_deferred", message, step="metadata")
            for message in validate_manifest(project.manifest)
        ]
    else:
        diagnostics = [
            _diag("error", "manifest", message)
            for message in validate_manifest(project.manifest)
        ]
    models = [asset for asset in project.assets if asset.kind == "model"]
    if (
        phase == "readiness"
        and project.workflow.mode
        in {"new_build", "rebuild_imported", "template_retarget"}
        and not models
    ):
        diagnostics.append(
            _diag(
                "error",
                "missing_model",
                "Unity 构建路线至少需要一个 FBX 模型。",
                step="source",
            )
        )
    if phase == "readiness" and project.workflow.mode == "bundle_retarget":
        if not project.builtin_template.template_id:
            diagnostics.append(
                _diag("error", "builtin_template", "项目缺少内置模板记录。", step="builtin_template")
            )
        if not project.imported_models:
            diagnostics.append(
                _diag("error", "missing_model", "请导入 FBX、GLB 或 glTF 模型。", step="model_import")
            )
        if project.imported_scenes and not any(
            item.enabled and item.confirmed
            for item in project.renderer_operations
        ):
            diagnostics.append(
                _diag(
                    "error",
                    "missing_renderer_operation",
                    "请在 Renderer/Mesh 步骤明确确认至少一个 Replace/Merge 操作。",
                    step="mesh_mapping",
                )
            )
        if (
            project.build_options.get("component_donor_required")
            and not project.component_donor.bundle_path
        ):
            diagnostics.append(
                _diag("error", "component_donor", "当前类型需要同类组件供体 Bundle。", step="component_donor")
            )
    if phase == "readiness" and project.workflow.mode == "safe_edit":
        imported = project.root / "Imported"
        if (
            not project.source_zipmod
            or not imported.is_dir()
            or not any(item.is_file() for item in imported.rglob("*"))
        ):
            diagnostics.append(
                _diag(
                    "error",
                    "missing_imported_source",
                    "安全编辑项目缺少已导入的 zipmod 副本。",
                    step="source",
                )
            )
    ids: set[tuple[str, int]] = set()
    main_targets: set[tuple[str, str]] = set()
    for entry in project.list_entries:
        list_severity = (
            "warning" if compatibility or legacy_template_identity else "error"
        )
        diagnostics.extend(
            _diag(list_severity, "list_entry", message, entry.name)
            for message in validate_list_entry(entry)
        )
        category_matches = (
            (
                project.mod_type == "accessory"
                and entry.category.startswith("accessory_")
            )
            or (project.mod_type == "hair" and entry.category.startswith("hair_"))
            or (
                project.mod_type == "clothing"
                and entry.category
                in {
                    "top",
                    "bottom",
                    "bra",
                    "shorts",
                    "gloves",
                    "pantyhose",
                    "socks",
                    "shoes",
                }
            )
        )
        if not category_matches:
            severity = "warning" if compatibility else "error"
            message = (
                f"类别 {entry.category} 与项目 Mod 类型 {project.mod_type} 不一致。"
            )
            if compatibility:
                message += " 既有混合 Mod 将按原列表保留。"
            diagnostics.append(
                _diag(
                    severity,
                    "category_mod_type",
                    message,
                    entry.name,
                    step="list",
                    field="category",
                )
            )
        id_key = (entry.category, entry.item_id)
        if id_key in ids:
            diagnostics.append(
                _diag(
                    list_severity,
                    "duplicate_id",
                    f"类别 {entry.category} 中 ID {entry.item_id} 重复。",
                )
            )
        ids.add(id_key)
        target_key = (entry.main_ab.casefold(), entry.main_data.casefold())
        if target_key in main_targets:
            diagnostics.append(
                _diag(
                    "warning",
                    "duplicate_target",
                    f"多个列表条目指向 {entry.main_ab}/{entry.main_data}。",
                )
            )
        main_targets.add(target_key)
    if not project.list_entries:
        diagnostics.append(
            _diag(
                "warning" if compatibility else "error",
                "missing_list",
                "未解析到当前工具支持的 ChaListData 条目；兼容模式将保留 Imported 中的原始列表。"
                if compatibility
                else "项目至少需要一个 ChaListData 条目。",
            )
        )
    for asset in project.assets:
        try:
            path = ensure_within_workspace(project.root, asset.source_path)
        except ValueError as exc:
            diagnostics.append(
                _diag(
                    "error",
                    "unsafe_asset",
                    str(exc),
                    asset.source_path,
                    resource_id=asset.resource_id,
                )
            )
            continue
        if not path.is_file():
            diagnostics.append(
                _diag(
                    "error",
                    "missing_asset",
                    "资源文件不存在。",
                    asset.source_path,
                    resource_id=asset.resource_id,
                )
            )
        if asset.kind == "model" and path.suffix.lower() != ".fbx":
            diagnostics.append(
                _diag(
                    "error",
                    "model_format",
                    "模型制作仅接受 FBX。",
                    asset.source_path,
                    resource_id=asset.resource_id,
                )
            )
        if asset.kind == "model" and project.workflow.mode == "new_build":
            bundle_name = asset.bundle_name.replace("\\", "/").strip()
            if not bundle_name:
                diagnostics.append(
                    _diag(
                        "error",
                        "bundle_name",
                        "模型的 Bundle 名称不能为空。",
                        asset.source_path,
                        resource_id=asset.resource_id,
                        field="bundle_name",
                    )
                )
            else:
                try:
                    normalize_relative_path(bundle_name, allow_empty=False)
                except ValueError as exc:
                    diagnostics.append(
                        _diag("error", "bundle_name", str(exc), asset.source_path)
                    )
                if bundle_name.casefold().startswith("abdata/"):
                    diagnostics.append(
                        _diag(
                            "error",
                            "bundle_name",
                            "Bundle 名称从 chara/ 开始，不要包含 abdata/ 前缀。",
                            asset.source_path,
                        )
                    )
                if not bundle_name.casefold().endswith(".unity3d"):
                    diagnostics.append(
                        _diag(
                            "error",
                            "bundle_name",
                            "KK/KKS 角色资源 Bundle 应以 .unity3d 结尾。",
                            asset.source_path,
                        )
                    )
            if not (asset.prefab_name or asset.name).strip():
                diagnostics.append(
                    _diag(
                        "error",
                        "prefab_name",
                        "模型的 Prefab 名称不能为空。",
                        asset.source_path,
                    )
                )
        if (
            asset.kind == "model"
            and project.mod_type in {"clothing", "hair"}
            and not asset.required_bones
        ):
            diagnostics.append(
                _diag(
                    "error",
                    "bone_contract",
                    "服装/发型模型必须声明需要校验的 KK 骨骼。",
                    asset.source_path,
                    resource_id=asset.resource_id,
                )
            )
        if (
            phase == "readiness"
            and asset.kind == "model"
            and project.workflow.mode == "new_build"
        ):
            reference = project.analysis_cache.get(asset.resource_id)
            current_hash = sha256_file(path) if path.is_file() else ""
            result_exists = False
            if reference is not None and reference.result_path:
                try:
                    result_exists = ensure_within_workspace(
                        project.root, reference.result_path
                    ).is_file()
                except ValueError:
                    result_exists = False
            expected_unity = "2019.4.9f1" if project.target_game == "kks" else "5.6.2f1"
            if (
                reference is None
                or reference.source_sha256 != current_hash
                or reference.unity_version != expected_unity
                or not result_exists
            ):
                diagnostics.append(
                    _diag(
                        "error",
                        "analysis_stale",
                        "模型尚未分析，或来源变化后分析结果已过期。",
                        asset.source_path,
                        resource_id=asset.resource_id,
                    )
                )
            if not asset.prefab.layer.strip():
                diagnostics.append(
                    _diag(
                        "error",
                        "prefab_layer",
                        "Prefab Layer 不能为空。",
                        asset.source_path,
                        step="prefab",
                        resource_id=asset.resource_id,
                        field="layer",
                    )
                )
            if project.mod_type == "accessory" and not asset.attachment_point.strip():
                diagnostics.append(
                    _diag(
                        "error",
                        "attachment_point",
                        "静态饰品必须选择 ChaListData 挂点。",
                        asset.source_path,
                        step="prefab",
                        resource_id=asset.resource_id,
                        field="attachment_point",
                    )
                )
        for binding in asset.material_bindings:
            if not binding.source_material.strip():
                diagnostics.append(
                    _diag(
                        "error",
                        "material_slot",
                        "材质映射名称不能为空。",
                        asset.source_path,
                        resource_id=asset.resource_id,
                    )
                )
            for property_name, texture_path in binding.texture_slots.items():
                if not property_name.strip():
                    diagnostics.append(
                        _diag(
                            "error",
                            "material_slot",
                            "贴图属性名不能为空。",
                            asset.source_path,
                            resource_id=asset.resource_id,
                        )
                    )
                try:
                    texture = ensure_within_workspace(project.root, texture_path)
                    if not texture.is_file():
                        diagnostics.append(
                            _diag(
                                "error",
                                "material_texture",
                                "材质映射贴图不存在。",
                                texture_path,
                                resource_id=asset.resource_id,
                            )
                        )
                except ValueError as exc:
                    diagnostics.append(
                        _diag(
                            "error",
                            "material_texture",
                            str(exc),
                            texture_path,
                            resource_id=asset.resource_id,
                        )
                    )
    if project.thumbnail_path:
        try:
            thumb = ensure_within_workspace(project.root, project.thumbnail_path)
            if not thumb.is_file():
                diagnostics.append(
                    _diag(
                        "error",
                        "missing_thumbnail",
                        "缩略图文件不存在。",
                        project.thumbnail_path,
                    )
                )
        except ValueError as exc:
            diagnostics.append(
                _diag("error", "unsafe_thumbnail", str(exc), project.thumbnail_path)
            )
    elif phase == "readiness" and project.workflow.mode == "new_build":
        diagnostics.append(
            _diag(
                "error", "missing_thumbnail", "新建 Mod 必须设置缩略图。", step="list"
            )
        )
    if phase == "readiness" and project.workflow.mode == "new_build":
        asset_ids = {asset.resource_id for asset in models}
        for entry in project.list_entries:
            if not entry.asset_id or entry.asset_id not in asset_ids:
                diagnostics.append(
                    _diag(
                        "error",
                        "list_asset_link",
                        f"列表条目尚未关联项目模型：{entry.name}",
                        entry.name,
                        step="list",
                        field="asset_id",
                    )
                )
    if project.workflow.mode == "rebuild_imported":
        from .rebuild import rebuild_artifact_is_current, validate_rebuild_target

        if not project.rebuild_targets:
            diagnostics.append(
                _diag(
                    "error",
                    "missing_rebuild_target",
                    "Unity 重建路线至少需要一个 MainData 重建目标。",
                    step="rebuild_target",
                )
            )
        for target in project.rebuild_targets:
            diagnostics.extend(
                _diag(
                    "error",
                    "rebuild_target",
                    message,
                    target.main_data or target.bundle_path,
                    step="rebuild_mapping",
                )
                for message in validate_rebuild_target(project, target, phase=phase)
            )
            if phase == "package" and not rebuild_artifact_is_current(project, target):
                diagnostics.append(
                    _diag(
                        "error",
                        "rebuild_stale",
                        f"重建产物不存在、未验证或已经过期：{target.main_data}",
                        step="build",
                    )
                )
    if project.workflow.mode == "template_retarget":
        from .template_retarget import validate_template_step

        diagnostics.extend(validate_template_step(project, phase=phase))
    if project.workflow.mode == "bundle_retarget":
        try:
            from .builtin_template import builtin_project_sources_unchanged

            builtin_project_sources_unchanged(project)
        except Exception as exc:
            diagnostics.append(
                _diag("error", "builtin_template_changed", str(exc), step="builtin_template")
            )
        if phase == "package":
            artifact = project.bundle_patch_artifact
            if not artifact.verified or artifact.stale or not artifact.output_path:
                diagnostics.append(
                    _diag("error", "bundle_patch_stale", "Bundle 换芯产物不存在、未验证或已经过期。", step="build")
                )
    pending_low_level = [
        item
        for item in project.low_level_operations
        if item.enabled and not item.applied
    ]
    if phase == "package" and pending_low_level:
        diagnostics.append(
            _diag(
                "error",
                "low_level_pending",
                f"存在 {len(pending_low_level)} 个未应用的低层 Bundle 编辑，请先生成并回读副本。",
                step="safe_edit",
            )
        )
    bundle_outputs = project.build_options.get("bundle_outputs") or {}
    if not isinstance(bundle_outputs, dict):
        diagnostics.append(
            _diag("error", "bundle_mapping", "Bundle 产物映射格式无效。")
        )
        bundle_outputs = {}
    imported_abdata = project.root / "Imported" / "abdata"
    imported_bundle_paths = (
        [
            path
            for path in imported_abdata.rglob("*")
            if path.is_file()
            and path.suffix.lower()
            in {".unity3d", ".assetbundle", ".bundle", ".assets"}
        ]
        if imported_abdata.is_dir()
        else []
    )
    if phase == "package" and not bundle_outputs and not imported_bundle_paths:
        diagnostics.append(
            _diag(
                "warning" if compatibility else "error",
                "missing_bundle",
                "未检测到当前工具识别的 AssetBundle；兼容模式仍可保留并重新打包原始内容。"
                if compatibility
                else (
                    "尚无 Bundle 换芯产物；请先保存并回读 Bundle。"
                    if project.workflow.mode == "bundle_retarget"
                    else "尚无 Unity 构建产物；请先运行 Unity 构建。"
                ),
            )
        )
    elif phase == "package":
        available_ab = {
            str(name).replace("\\", "/").casefold().removeprefix("abdata/")
            for name in bundle_outputs
        }
        available_ab.update(
            path.relative_to(imported_abdata).as_posix().casefold()
            for path in imported_bundle_paths
        )
        available_prefabs = {
            (asset.prefab_name or asset.name or Path(asset.source_path).stem).casefold()
            for asset in project.assets
            if asset.kind == "model"
        }
        for archive_name, local_path in bundle_outputs.items():
            try:
                normalize_relative_path(archive_name, allow_empty=False)
                source = ensure_within_workspace(project.root, local_path)
                if not source.is_file():
                    diagnostics.append(
                        _diag(
                            "error",
                            "missing_bundle",
                            "Bundle 构建产物不存在。",
                            str(local_path),
                        )
                    )
            except ValueError as exc:
                diagnostics.append(
                    _diag("error", "unsafe_bundle", str(exc), str(local_path))
                )
        for entry in project.list_entries:
            if entry.main_ab.casefold().removeprefix("abdata/") not in available_ab:
                diagnostics.append(
                    _diag(
                        "warning" if compatibility else "error",
                        "main_ab_missing",
                        f"MainAB 没有对应构建产物：{entry.main_ab}",
                        entry.name,
                    )
                )
            if (
                not project.source_zipmod
                and project.workflow.mode not in {"template_retarget", "bundle_retarget"}
                and entry.main_data.casefold() not in available_prefabs
            ):
                diagnostics.append(
                    _diag(
                        "error",
                        "main_data_missing",
                        f"MainData 没有对应 Prefab：{entry.main_data}",
                        entry.name,
                    )
                )
            if (
                entry.thumb_ab
                and entry.thumb_ab.casefold().removeprefix("abdata/")
                not in available_ab
            ):
                diagnostics.append(
                    _diag(
                        "warning" if compatibility else "error",
                        "thumb_ab_missing",
                        f"ThumbAB 没有对应构建产物：{entry.thumb_ab}",
                        entry.name,
                    )
                )
    conflicts = _identity_conflicts(project, conflict_roots)
    if compatibility or legacy_template_identity:
        for item in conflicts:
            item.severity = "warning"
    diagnostics.extend(conflicts)
    return diagnostics


def validate_workflow_step(
    project: ModProject,
    step: str,
    *,
    conflict_roots: Iterable[str | Path] = (),
) -> list[BuildDiagnostic]:
    diagnostics = validate_project(
        project, conflict_roots=conflict_roots, phase="readiness"
    )
    return [item for item in diagnostics if item.step == step]


def project_input_fingerprint(project: ModProject) -> str:
    payload = project.to_dict()
    payload.get("workflow", {}).pop("current_step", None)
    build_options = dict(payload.get("build_options") or {})
    for key in ("last_successful_build", "last_unity_build", "preview_paths"):
        build_options.pop(key, None)
    payload["build_options"] = build_options
    for target in payload.get("rebuild_targets", []):
        target["artifact"] = {}
    for target in payload.get("template_targets", []):
        target["artifact"] = {}
    for key in ("bundle_verification", "low_level_artifacts"):
        payload.pop(key, None)
    payload["bundle_patch_artifact"] = {}
    payload["expected_bundle_diff"] = {}
    for transaction in payload.get("bundle_transactions", []):
        transaction["status"] = ""
        transaction["report_path"] = ""
    files: dict[str, str] = {}
    relative_paths = [asset.source_path for asset in project.assets]
    relative_paths.extend(
        texture
        for asset in project.assets
        for binding in asset.material_bindings
        for texture in binding.texture_slots.values()
    )
    relative_paths.extend(
        value
        for model in project.imported_models
        for value in (model.source_path, model.intermediate_path)
        if value
    )
    relative_paths.extend(
        value
        for scene in project.imported_scenes
        for value in (scene.source_path, scene.scene_cache_path)
        if value
    )
    if project.thumbnail_path:
        relative_paths.append(project.thumbnail_path)
    relative_paths.extend(
        operation.bundle_path
        for operation in project.low_level_operations
        if operation.bundle_path
    )
    relative_paths.extend(
        transaction.bundle_path
        for transaction in project.bundle_transactions
        if transaction.bundle_path
    )
    for relative in sorted(set(relative_paths)):
        try:
            path = ensure_within_workspace(project.root, relative)
            files[relative] = sha256_file(path) if path.is_file() else "missing"
        except ValueError:
            files[relative] = "unsafe"
    payload["input_files"] = files
    return hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()


def _safe_archive_name(name: str) -> str:
    normalized = normalize_relative_path(name, allow_empty=False)
    if normalized.casefold() == "manifest.xml":
        return "manifest.xml"
    return normalized


def _safe_extract_zip(source: Path, destination: Path) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_IMPORT_ENTRIES:
            raise ValueError(f"zipmod 条目过多：{len(infos)} > {MAX_IMPORT_ENTRIES}")
        total_size = sum(max(0, info.file_size) for info in infos if not info.is_dir())
        if total_size > MAX_IMPORT_UNCOMPRESSED_BYTES:
            raise ValueError("zipmod 解压后体积超过 64 GiB 安全上限。")
        for info in infos:
            if info.is_dir():
                continue
            name = _safe_archive_name(info.filename)
            folded = name.casefold()
            if folded in seen:
                raise ValueError(f"压缩包包含重复路径：{name}")
            seen.add(folded)
            target = destination.joinpath(*PurePosixPath(name).parts).resolve(
                strict=False
            )
            try:
                target.relative_to(destination.resolve())
            except ValueError as exc:
                raise ValueError(f"压缩包路径逃逸：{name}") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            names.append(name)
    return names


def import_zipmod(
    project: ModProject, source: str | Path, *, status: StatusCallback | None = None
) -> list[str]:
    source_path = Path(source).resolve()
    if not zipfile.is_zipfile(source_path):
        raise ValueError("所选文件不是有效 zipmod/ZIP。")
    imported = project.root / "Imported"
    temp_dir = Path(tempfile.mkdtemp(prefix="import.", dir=str(project.root / "Build")))
    previous = project.root / "Build" / "Imported.previous"
    try:
        if status:
            status("正在安全检查并解包 zipmod...")
        names = _safe_extract_zip(source_path, temp_dir)
        if previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
        if imported.exists():
            os.replace(imported, previous)
        try:
            os.replace(temp_dir, imported)
        except Exception:
            if previous.exists() and not imported.exists():
                os.replace(previous, imported)
            raise
        project.source_zipmod = str(source_path)
        project.source_sha256 = sha256_file(source_path)
        if project.workflow.mode != "rebuild_imported":
            project.workflow.mode = "safe_edit"
            project.workflow.current_step = "package"
        manifest = read_zipmod_manifest(source_path)
        if manifest:
            project.manifest.guid = str(manifest.get("guid") or project.manifest.guid)
            project.manifest.name = str(manifest.get("name") or project.manifest.name)
            project.manifest.version = str(
                manifest.get("version") or project.manifest.version
            )
            project.manifest.author = str(
                manifest.get("author") or project.manifest.author
            )
            project.manifest.description = str(
                manifest.get("description") or project.manifest.description
            )
            project.manifest.migration_guids = list(
                manifest.get("migration_guids") or []
            )
        imported_entries = []
        for csv_path in sorted(imported.rglob("*.csv")):
            normalized = csv_path.relative_to(imported).as_posix().casefold()
            if "abdata/list/characustom/" not in normalized:
                continue
            try:
                imported_entries.append(parse_chalist_csv(csv_path.read_bytes()))
            except Exception:
                continue
        if imported_entries:
            project.list_entries = imported_entries
        save_mod_project(project)
        shutil.rmtree(previous, ignore_errors=True)
        return names
    except Exception:
        if previous.exists():
            if imported.exists():
                shutil.rmtree(imported, ignore_errors=True)
            os.replace(previous, imported)
        raise
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
        if previous.exists() and not imported.exists():
            os.replace(previous, imported)


def _iter_files(root: Path) -> Iterable[tuple[str, Path]]:
    if not root.exists():
        return
    for path in sorted(
        (item for item in root.rglob("*") if item.is_file()),
        key=lambda item: item.relative_to(root).as_posix().casefold(),
    ):
        if path.is_symlink():
            raise ValueError(f"构建输入不允许符号链接：{path}")
        yield path.relative_to(root).as_posix(), path


def _write_report(project: ModProject, report: ModBuildReport) -> None:
    report_dir = project.root / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "latest_build.json").write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Onion Mod 构建报告",
        "",
        f"成功：{'是' if report.ok else '否'}",
        f"产物：{report.output_path or '无'}",
        "",
        "## 诊断",
    ]
    lines.extend(
        f"- [{item.severity.upper()}] {item.code}: {item.message}"
        for item in report.diagnostics
    )
    (report_dir / "latest_build.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def build_zipmod(
    project: ModProject, *, status: StatusCallback | None = None
) -> ModBuildReport:
    diagnostics = validate_project(
        project,
        conflict_roots=project.build_options.get("conflict_roots") or (),
        phase="package",
    )
    report = ModBuildReport(
        ok=False,
        project_id=project.project_id,
        diagnostics=diagnostics,
        input_fingerprint=project_input_fingerprint(project),
    )
    if any(item.severity == "error" for item in diagnostics):
        _write_report(project, report)
        return report
    source_hash_before = (
        sha256_file(project.source_zipmod)
        if project.source_zipmod and Path(project.source_zipmod).is_file()
        else ""
    )
    template_source = (
        Path(project.template_source.source_path)
        if project.workflow.mode == "template_retarget"
        and project.template_source.source_path
        else None
    )
    template_hash_before = (
        project.template_source.source_sha256 if template_source is not None else ""
    )
    staging = Path(tempfile.mkdtemp(prefix="zipmod.", dir=str(project.root / "Build")))
    try:
        if status:
            status("正在组装 zipmod 文件树...")
        imported = project.root / "Imported"
        if imported.exists() and project.workflow.mode not in {
            "template_retarget",
            "bundle_retarget",
        }:
            shutil.copytree(imported, staging, dirs_exist_ok=True)
        identity_compatibility = project.workflow.mode == "safe_edit" or (
            project.workflow.mode == "template_retarget"
            and bool(project.build_options.get("preserve_template_identity"))
        )
        (staging / "manifest.xml").write_bytes(
            build_manifest_xml(project.manifest, compatibility=identity_compatibility)
        )
        if project.source_zipmod:
            existing_list_root = staging / "abdata" / "list" / "characustom"
            if existing_list_root.is_dir():
                for csv_path in existing_list_root.rglob("*.csv"):
                    try:
                        parse_chalist_csv(csv_path.read_bytes())
                    except Exception:
                        continue
                    csv_path.unlink()
        list_root = (
            staging
            / "abdata"
            / "list"
            / "characustom"
            / "onion"
            / project.project_id[:12]
        )
        list_root.mkdir(parents=True, exist_ok=True)
        for index, entry in enumerate(project.list_entries, start=1):
            safe_category = "".join(
                ch for ch in entry.category if ch.isalnum() or ch in "_-"
            )
            (list_root / f"{index:02d}_{safe_category}.csv").write_bytes(
                build_chalist_csv(entry, compatibility=identity_compatibility)
            )
        for archive_name, local_path in (
            project.build_options.get("bundle_outputs") or {}
        ).items():
            safe_name = _safe_archive_name(str(archive_name))
            source = ensure_within_workspace(project.root, str(local_path))
            target = staging.joinpath(*PurePosixPath(safe_name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

        files = list(_iter_files(staging))
        folded: set[str] = set()
        for name, _ in files:
            if name.casefold() in folded:
                raise ValueError(f"构建文件树包含重复路径：{name}")
            folded.add(name.casefold())
        output_name = f"[{project.manifest.author}] {project.manifest.name} v{project.manifest.version}.zipmod"
        output_name = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in output_name)
        project.dist_dir.mkdir(parents=True, exist_ok=True)
        final_path = project.dist_dir / output_name
        pending_path = final_path.with_suffix(final_path.suffix + ".pending")
        if pending_path.exists():
            pending_path.unlink()
        if status:
            status("正在写入确定性 zipmod...")
        with zipfile.ZipFile(
            pending_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as archive:
            for name, path in files:
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, path.read_bytes())
        verify_diagnostics, entries = verify_zipmod(
            pending_path,
            expected_guid=project.manifest.guid,
            target_game=project.target_game,
            compatibility=identity_compatibility,
        )
        report.diagnostics.extend(verify_diagnostics)
        report.entries = entries
        if any(item.severity == "error" for item in report.diagnostics):
            pending_path.unlink(missing_ok=True)
        else:
            os.replace(pending_path, final_path)
            report.ok = True
            report.output_path = str(final_path)
            report.output_sha256 = sha256_file(final_path)
        source_hash_after = (
            sha256_file(project.source_zipmod) if source_hash_before else ""
        )
        report.source_unchanged = source_hash_before == source_hash_after
        if template_source is not None:
            from .template_retarget import _source_digest

            report.source_unchanged = report.source_unchanged and (
                template_source.exists()
                and _source_digest(template_source, project.template_source.source_kind)
                == template_hash_before
            )
        if project.workflow.mode == "bundle_retarget":
            try:
                from .builtin_template import builtin_project_sources_unchanged

                builtin_project_sources_unchanged(project)
            except Exception:
                report.source_unchanged = False
        if not report.source_unchanged:
            report.ok = False
            report.diagnostics.append(
                _diag("error", "source_changed", "来源 zipmod 在构建过程中发生变化。")
            )
        if report.ok:
            project.build_options["last_successful_build"] = {
                "output_path": report.output_path,
                "input_fingerprint": report.input_fingerprint,
                "output_sha256": report.output_sha256,
            }
            save_mod_project(project)
        _write_report(project, report)
        return report
    except Exception as exc:
        report.diagnostics.append(_diag("error", "build_exception", str(exc)))
        _write_report(project, report)
        return report
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def verify_zipmod(
    path: str | Path,
    *,
    expected_guid: str = "",
    target_game: str = "kk",
    compatibility: bool = False,
) -> tuple[list[BuildDiagnostic], list[str]]:
    target = Path(path)
    diagnostics: list[BuildDiagnostic] = []
    entries: list[str] = []
    if not zipfile.is_zipfile(target):
        return [_diag("error", "invalid_zip", "产物不是有效 ZIP。")], entries
    try:
        with zipfile.ZipFile(target, "r") as archive:
            entries = [
                item.filename for item in archive.infolist() if not item.is_dir()
            ]
            folded = [name.casefold() for name in entries]
            if len(folded) != len(set(folded)):
                diagnostics.append(
                    _diag("error", "duplicate_path", "zipmod 包含重复路径。")
                )
            if "manifest.xml" not in folded:
                diagnostics.append(
                    _diag("error", "missing_manifest", "zipmod 缺少 manifest.xml。")
                )
            if not any("abdata/list/characustom/" in name for name in folded):
                diagnostics.append(
                    _diag(
                        "warning" if compatibility else "error",
                        "missing_chalist",
                        "zipmod 缺少 characustom 列表。",
                    )
                )
            bundle_names = [
                name
                for name in entries
                if name.lower().endswith((".unity3d", ".assetbundle", ".bundle"))
            ]
            if not bundle_names:
                diagnostics.append(
                    _diag(
                        "warning" if compatibility else "error",
                        "missing_bundle",
                        "zipmod 缺少 AssetBundle。",
                    )
                )
            try:
                import UnityPy  # type: ignore

                expected_version = "2019.4.9f1" if target_game == "kks" else "5.6.2f1"
                for name in bundle_names:
                    env = UnityPy.load(archive.read(name))
                    versions = {
                        str(
                            getattr(file, "version_engine", "")
                            or getattr(file, "unity_version", "")
                        )
                        for file in env.files.values()
                    } - {""}
                    if versions and expected_version not in versions:
                        diagnostics.append(
                            _diag(
                                "warning" if compatibility else "error",
                                "unity_version",
                                f"{name} 的 Unity 版本 {sorted(versions)} 不符合 {expected_version}。",
                                name,
                            )
                        )
            except ImportError:
                diagnostics.append(
                    _diag(
                        "warning",
                        "unitypy_missing",
                        "未安装 UnityPy，跳过 Bundle 深度回读。",
                    )
                )
            except Exception as exc:
                diagnostics.append(
                    _diag(
                        "warning" if compatibility else "error",
                        "bundle_read",
                        f"Bundle 回读失败：{exc}",
                    )
                )
    except Exception as exc:
        diagnostics.append(_diag("error", "zip_read", f"zipmod 回读失败：{exc}"))
    manifest = read_zipmod_manifest(target)
    if not manifest:
        diagnostics.append(_diag("error", "manifest_parse", "manifest.xml 无法解析。"))
    elif (
        expected_guid
        and str(manifest.get("guid") or "").casefold() != expected_guid.casefold()
    ):
        diagnostics.append(
            _diag("error", "guid_mismatch", "构建后 manifest GUID 与项目不一致。")
        )
    return diagnostics, entries


def install_zipmod_copy(
    project: ModProject,
    package_path: str | Path,
    mods_dir: str | Path,
    *,
    allow_disabled_conflict: bool = False,
) -> Path:
    package = Path(package_path).resolve()
    diagnostics, _ = verify_zipmod(
        package,
        expected_guid=project.manifest.guid,
        target_game=project.target_game,
        compatibility=project.workflow.mode == "safe_edit",
    )
    if any(item.severity == "error" for item in diagnostics):
        raise ValueError("产物校验未通过，禁止安装。")
    mods = Path(mods_dir).resolve()
    mods.mkdir(parents=True, exist_ok=True)
    conflicts: list[Path] = []
    for candidate in mods.rglob("*.zipmod"):
        manifest = read_zipmod_manifest(candidate)
        if (
            manifest
            and str(manifest.get("guid") or "").casefold()
            == project.manifest.guid.casefold()
        ):
            conflicts.append(candidate)
    if conflicts and not allow_disabled_conflict:
        raise FileExistsError(
            "Mods 中已存在相同 GUID：" + "；".join(str(path) for path in conflicts[:5])
        )
    last_build = project.build_options.get("last_successful_build") or {}
    expected_output = str(last_build.get("output_path") or "")
    expected_fingerprint = str(last_build.get("input_fingerprint") or "")
    expected_package_hash = str(last_build.get("output_sha256") or "")
    # Schema-v1 projects and direct API callers may not have a recorded build.
    # Once a v2 successful-build record exists it becomes authoritative.
    if last_build:
        if not expected_output or Path(expected_output).resolve() != package:
            raise ValueError("所选产物不是当前项目最后一次成功构建的产物。")
        if (
            not expected_fingerprint
            or expected_fingerprint != project_input_fingerprint(project)
        ):
            raise ValueError("项目内容已在构建后变化，旧产物已过期，禁止安装。")
        if expected_package_hash and sha256_file(package) != expected_package_hash:
            raise ValueError("构建产物哈希与成功构建记录不一致，禁止安装。")
    target = mods / (package.name + ".disabled" if conflicts else package.name)
    if conflicts:
        counter = 2
        base = target
        while target.exists():
            target = base.with_name(f"{base.name}.{counter}")
            counter += 1
    if target.exists():
        raise FileExistsError(f"安装目标已存在：{target}")
    pending = target.with_suffix(target.suffix + ".installing")
    shutil.copy2(package, pending)
    if sha256_file(package) != sha256_file(pending):
        pending.unlink(missing_ok=True)
        raise IOError("安装副本哈希校验失败。")
    os.replace(pending, target)
    installed_manifest = read_zipmod_manifest(target)
    if not installed_manifest:
        target.unlink(missing_ok=True)
        raise IOError("安装后无法读取 manifest.xml。")
    if (
        str(installed_manifest.get("guid") or "").casefold()
        != project.manifest.guid.casefold()
    ):
        target.unlink(missing_ok=True)
        raise IOError("安装后 GUID 回读不一致。")
    if str(installed_manifest.get("version") or "") != project.manifest.version:
        target.unlink(missing_ok=True)
        raise IOError("安装后版本回读不一致。")
    return target


def validate_sideloader_logs(
    project: ModProject, bepinex_dir: str | Path
) -> RuntimeValidationResult:
    root = Path(bepinex_dir)
    candidates: list[Path] = []
    for path in (
        root / "LogOutput.log",
        root / "LogOutput.log.1",
        root / "output_log.txt",
        root.parent / "output_log.txt",
    ):
        if path.is_file():
            candidates.append(path)
    logs_dir = root / "LogOutput"
    if logs_dir.is_dir():
        candidates.extend(
            sorted(
                logs_dir.glob("*.log"),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )[:5]
        )
    unique = []
    seen = set()
    for path in candidates:
        key = str(path.resolve()).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    guid = project.manifest.guid.casefold()
    matches: list[str] = []
    errors: list[str] = []
    for path in unique:
        try:
            with path.open("rb") as handle:
                size = path.stat().st_size
                handle.seek(max(0, size - 4 * 1024 * 1024))
                text = handle.read().decode("utf-8", errors="replace")
            for line in text.splitlines():
                lowered = line.casefold()
                if guid in lowered:
                    matches.append(f"{path.name}: {line.strip()[:500]}")
                    if any(
                        token in lowered
                        for token in ("error", "exception", "failed", "invalid")
                    ):
                        errors.append(line.strip()[:500])
        except Exception as exc:
            errors.append(f"无法读取 {path}: {exc}")
    found = bool(matches)
    if not unique:
        errors.append("未找到 BepInEx/Sideloader 日志。请先启动一次游戏。")
    elif not found:
        errors.append(f"日志中未找到 Mod GUID：{project.manifest.guid}")
    return RuntimeValidationResult(
        ok=found and not errors,
        guid_found=found,
        log_paths=[str(path) for path in unique],
        matches=matches,
        errors=errors,
    )
