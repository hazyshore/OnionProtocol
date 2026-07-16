from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any


CURRENT_PROJECT_SCHEMA = 7
PROJECT_METADATA_DIR = ".onionmod"
PROJECT_METADATA_FILE = "project.json"
WORKSPACE_DIRS = (
    "Source",
    "Textures",
    "Thumbnail",
    "UnityProject",
    "Imported",
    "Build",
    "dist",
    "reports",
    ".backups",
)
SUPPORTED_GAMES = {"kk", "kks"}
SUPPORTED_MOD_TYPES = {"clothing", "hair", "accessory"}
SUPPORTED_WORKFLOW_MODES = {
    "new_build",
    "safe_edit",
    "rebuild_imported",
    "template_retarget",
    "bundle_retarget",
}
MESH_OPERATION_TYPES = {
    "replace_full",
    "replace_submesh",
    "merge_renderer",
    "merge_submeshes",
    "add_renderer",
    "remove_renderer",
}
NORMAL_STRATEGIES = {"source", "target_nearest", "target_order", "recalculate"}
BONE_STRATEGIES = {"source_by_name", "target_nearest", "target_order"}
BLEND_SHAPE_POLICIES = {"source", "preserve_target_order", "block"}
REBUILD_OUTPUT_STRATEGIES = {"safe_split", "replace_bundle"}
TEMPLATE_SOURCE_KINDS = {"rar", "zip", "zipmod", "folder", "bundle"}
TEMPLATE_NODE_ACTIONS = {"protect", "replace", "delete", "merge_target", "block"}
TEMPLATE_OPERATION_TYPES = {
    "remove_placeholder_node",
    "merge_skeleton",
    "replace_renderer_mesh",
    "replace_submesh",
    "merge_submeshes",
    "add_renderer",
    "clone_material",
    "replace_texture",
}


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def normalize_relative_path(value: str | Path, *, allow_empty: bool = True) -> str:
    """Return a safe, portable project-relative path.

    Project data never stores absolute paths for owned assets.  Tool/template
    paths are explicit configuration fields and do not pass through here.
    """

    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        if allow_empty:
            return ""
        raise ValueError("路径不能为空。")
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise ValueError(f"不允许绝对路径：{raw}")
    path = PurePosixPath(raw)
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"路径包含不安全片段：{raw}")
    return path.as_posix()


def ensure_within_workspace(root: str | Path, value: str | Path) -> Path:
    root_path = Path(root).resolve()
    relative = normalize_relative_path(value, allow_empty=False)
    target = (root_path / Path(*PurePosixPath(relative).parts)).resolve(strict=False)
    try:
        target.relative_to(root_path)
    except ValueError as exc:
        raise ValueError(f"路径逃逸工作区：{value}") from exc
    current = root_path
    for part in PurePosixPath(relative).parts[:-1]:
        current = current / part
        if current.exists() and current.is_symlink():
            raise ValueError(f"工作区路径经过符号链接：{current}")
    if target.exists() and target.is_symlink():
        raise ValueError(f"工作区目标是符号链接：{target}")
    return target


@dataclass
class ModManifest:
    guid: str = ""
    name: str = ""
    author: str = ""
    version: str = "1.0.0"
    description: str = ""
    game: str = "Koikatu"
    migration_guids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ModManifest":
        source = data or {}
        return cls(
            guid=_clean_text(source.get("guid")),
            name=_clean_text(source.get("name")),
            author=_clean_text(source.get("author")),
            version=_clean_text(source.get("version")) or "1.0.0",
            description=_clean_text(source.get("description")),
            game=_clean_text(source.get("game")) or "Koikatu",
            migration_guids=[
                _clean_text(item)
                for item in source.get("migration_guids", [])
                if _clean_text(item)
            ],
        )


@dataclass
class WorkflowState:
    mode: str = "new_build"
    current_step: str = "project"

    @classmethod
    def from_dict(
        cls, data: dict[str, Any] | None, *, source_zipmod: str = ""
    ) -> "WorkflowState":
        source = data or {}
        mode = _clean_text(source.get("mode")) or (
            "safe_edit" if source_zipmod else "new_build"
        )
        if mode not in SUPPORTED_WORKFLOW_MODES:
            mode = "safe_edit" if source_zipmod else "new_build"
        return cls(
            mode=mode, current_step=_clean_text(source.get("current_step")) or "project"
        )


@dataclass
class PrefabSettings:
    root_name: str = ""
    layer: str = "Chara"
    attachment_point: str = ""
    generation_mode: str = ""
    position: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    rotation: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    scale: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PrefabSettings":
        source = data or {}

        def vector(name: str, fallback: list[float]) -> list[float]:
            raw = source.get(name)
            if not isinstance(raw, (list, tuple)) or len(raw) != 3:
                return list(fallback)
            try:
                return [float(item) for item in raw]
            except (TypeError, ValueError):
                return list(fallback)

        return cls(
            root_name=_clean_text(source.get("root_name")),
            layer=_clean_text(source.get("layer")) or "Chara",
            attachment_point=_clean_text(source.get("attachment_point")),
            generation_mode=_clean_text(source.get("generation_mode")),
            position=vector("position", [0.0, 0.0, 0.0]),
            rotation=vector("rotation", [0.0, 0.0, 0.0]),
            scale=vector("scale", [1.0, 1.0, 1.0]),
        )


@dataclass
class MaterialBinding:
    renderer_path: str = "*"
    slot_index: int = -1
    source_material: str = "*"
    shader: str = ""
    texture_slots: dict[str, str] = field(default_factory=dict)
    float_properties: dict[str, float] = field(default_factory=dict)
    color_properties: dict[str, list[float]] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "MaterialBinding":
        source = data or {}
        colors: dict[str, list[float]] = {}
        for key, value in (source.get("color_properties") or {}).items():
            if isinstance(value, (list, tuple)) and len(value) in {3, 4}:
                try:
                    colors[str(key)] = [float(item) for item in value]
                except (TypeError, ValueError):
                    continue
        floats: dict[str, float] = {}
        for key, value in (source.get("float_properties") or {}).items():
            try:
                floats[str(key)] = float(value)
            except (TypeError, ValueError):
                continue
        return cls(
            renderer_path=_clean_text(source.get("renderer_path")) or "*",
            slot_index=int(source.get("slot_index", -1)),
            source_material=_clean_text(source.get("source_material")) or "*",
            shader=_clean_text(source.get("shader")),
            texture_slots={
                str(k): normalize_relative_path(str(v), allow_empty=False)
                for k, v in (source.get("texture_slots") or {}).items()
                if str(v).strip()
            },
            float_properties=floats,
            color_properties=colors,
        )


@dataclass
class AnalysisCacheRef:
    source_sha256: str = ""
    unity_version: str = ""
    result_path: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AnalysisCacheRef":
        source = data or {}
        path = _clean_text(source.get("result_path"))
        return cls(
            source_sha256=_clean_text(source.get("source_sha256")),
            unity_version=_clean_text(source.get("unity_version")),
            result_path=normalize_relative_path(path) if path else "",
        )


@dataclass
class SafeEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    bundle_path: str = ""
    object_type: str = ""
    object_name: str = ""
    path_id: int = 0
    property_name: str = ""
    value: Any = None
    replacement_path: str = ""
    applied: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SafeEditOperation":
        replacement = _clean_text(data.get("replacement_path"))
        return cls(
            operation_id=_clean_text(data.get("operation_id")) or uuid.uuid4().hex,
            bundle_path=normalize_relative_path(
                _clean_text(data.get("bundle_path")), allow_empty=False
            ),
            object_type=_clean_text(data.get("object_type")),
            object_name=_clean_text(data.get("object_name")),
            path_id=int(data.get("path_id", 0)),
            property_name=_clean_text(data.get("property_name")),
            value=data.get("value"),
            replacement_path=normalize_relative_path(replacement)
            if replacement
            else "",
            applied=bool(data.get("applied", False)),
        )


@dataclass
class BundleAssetRef:
    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    bundle_path: str = ""
    type_name: str = ""
    name: str = ""
    path_id: int = 0
    main_data: str = ""
    hierarchy_path: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BundleAssetRef":
        return cls(
            resource_id=_clean_text(data.get("resource_id")) or uuid.uuid4().hex,
            bundle_path=normalize_relative_path(
                _clean_text(data.get("bundle_path")), allow_empty=False
            ),
            type_name=_clean_text(data.get("type_name")),
            name=_clean_text(data.get("name")),
            path_id=int(data.get("path_id", 0)),
            main_data=_clean_text(data.get("main_data")),
            hierarchy_path=_clean_text(data.get("hierarchy_path")),
        )


@dataclass
class BundleDocumentRef:
    """A stable reference to an indexed Bundle object.

    The reference is intentionally project-relative.  It can therefore be
    used by the low-level editor without ever granting it access to the
    original zipmod or game directory.
    """

    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    bundle_path: str = ""
    type_name: str = ""
    name: str = ""
    path_id: int = 0
    hierarchy_path: str = ""
    main_data: str = ""
    references: list[int] = field(default_factory=list)
    referenced_by: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.bundle_path:
            self.bundle_path = normalize_relative_path(self.bundle_path)
        self.resource_id = _clean_text(self.resource_id) or uuid.uuid4().hex
        self.path_id = int(self.path_id or 0)
        self.references = sorted({int(value) for value in self.references})
        self.referenced_by = sorted({int(value) for value in self.referenced_by})

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BundleDocumentRef":
        source = data or {}
        return cls(
            resource_id=_clean_text(source.get("resource_id")) or uuid.uuid4().hex,
            bundle_path=_clean_text(source.get("bundle_path")),
            type_name=_clean_text(source.get("type_name")),
            name=_clean_text(source.get("name")),
            path_id=int(source.get("path_id", 0) or 0),
            hierarchy_path=_clean_text(source.get("hierarchy_path")),
            main_data=_clean_text(source.get("main_data")),
            references=[int(value) for value in source.get("references", [])],
            referenced_by=[int(value) for value in source.get("referenced_by", [])],
        )


@dataclass
class LowLevelEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    bundle_path: str = ""
    operation_type: str = "set_property"
    object_type: str = ""
    object_name: str = ""
    path_id: int = 0
    typetree_path: str = ""
    old_value: Any = None
    new_value: Any = None
    replacement_path: str = ""
    enabled: bool = True
    applied: bool = False
    status: str = "pending"
    error: str = ""

    def __post_init__(self) -> None:
        if self.bundle_path:
            self.bundle_path = normalize_relative_path(self.bundle_path)
        if self.replacement_path:
            self.replacement_path = normalize_relative_path(self.replacement_path)
        self.operation_id = _clean_text(self.operation_id) or uuid.uuid4().hex
        self.path_id = int(self.path_id or 0)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "LowLevelEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            bundle_path=_clean_text(source.get("bundle_path")),
            operation_type=_clean_text(source.get("operation_type")) or "set_property",
            object_type=_clean_text(source.get("object_type")),
            object_name=_clean_text(source.get("object_name")),
            path_id=int(source.get("path_id", 0) or 0),
            typetree_path=_clean_text(source.get("typetree_path")),
            old_value=source.get("old_value"),
            new_value=source.get("new_value"),
            replacement_path=_clean_text(source.get("replacement_path")),
            enabled=bool(source.get("enabled", True)),
            applied=bool(source.get("applied", False)),
            status=_clean_text(source.get("status")) or "pending",
            error=_clean_text(source.get("error")),
        )


@dataclass
class BundleEditTransaction:
    transaction_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    target_id: str = ""
    bundle_path: str = ""
    baseline_path: str = ""
    working_path: str = ""
    output_path: str = ""
    source_sha256: str = ""
    input_fingerprint: str = ""
    operations: list[LowLevelEditOperation] = field(default_factory=list)
    status: str = "pending"
    report_path: str = ""

    def __post_init__(self) -> None:
        for name in (
            "bundle_path",
            "baseline_path",
            "working_path",
            "output_path",
            "report_path",
        ):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BundleEditTransaction":
        source = data or {}
        return cls(
            transaction_id=_clean_text(source.get("transaction_id"))
            or uuid.uuid4().hex[:12],
            target_id=_clean_text(source.get("target_id")),
            bundle_path=_clean_text(source.get("bundle_path")),
            baseline_path=_clean_text(source.get("baseline_path")),
            working_path=_clean_text(source.get("working_path")),
            output_path=_clean_text(source.get("output_path")),
            source_sha256=_clean_text(source.get("source_sha256")),
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            operations=[
                LowLevelEditOperation.from_dict(item)
                for item in source.get("operations", [])
            ],
            status=_clean_text(source.get("status")) or "pending",
            report_path=_clean_text(source.get("report_path")),
        )


@dataclass
class LowLevelArtifactState:
    input_fingerprint: str = ""
    baseline_sha256: str = ""
    preview_report: str = ""
    build_report: str = ""
    output_bundle: str = ""
    verified: bool = False
    stale: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "LowLevelArtifactState":
        source = data or {}
        return cls(
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            baseline_sha256=_clean_text(source.get("baseline_sha256")),
            preview_report=_clean_text(source.get("preview_report")),
            build_report=_clean_text(source.get("build_report")),
            output_bundle=_clean_text(source.get("output_bundle")),
            verified=bool(source.get("verified", False)),
            stale=bool(source.get("stale", False)),
        )


@dataclass
class BundleVerificationReport:
    ok: bool = False
    bundle_path: str = ""
    unity_version: str = ""
    object_count: int = 0
    path_ids_before: list[int] = field(default_factory=list)
    path_ids_after: list[int] = field(default_factory=list)
    missing_references: list[str] = field(default_factory=list)
    changed_objects: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BundleVerificationReport":
        source = data or {}
        return cls(
            ok=bool(source.get("ok", False)),
            bundle_path=_clean_text(source.get("bundle_path")),
            unity_version=_clean_text(source.get("unity_version")),
            object_count=int(source.get("object_count", 0) or 0),
            path_ids_before=[int(value) for value in source.get("path_ids_before", [])],
            path_ids_after=[int(value) for value in source.get("path_ids_after", [])],
            missing_references=[
                str(value) for value in source.get("missing_references", [])
            ],
            changed_objects=[str(value) for value in source.get("changed_objects", [])],
            errors=[str(value) for value in source.get("errors", [])],
            warnings=[str(value) for value in source.get("warnings", [])],
        )


@dataclass
class TransferPolicy:
    normal_strategy: str = "source"
    bone_strategy: str = "source_by_name"
    blend_shape_policy: str = "block"
    nearest_max_distance: float = 0.0
    recalculate_angle: float = 60.0

    def __post_init__(self) -> None:
        if self.normal_strategy not in NORMAL_STRATEGIES:
            self.normal_strategy = "source"
        if self.bone_strategy not in BONE_STRATEGIES:
            self.bone_strategy = "source_by_name"
        if self.blend_shape_policy not in BLEND_SHAPE_POLICIES:
            self.blend_shape_policy = "block"
        self.nearest_max_distance = max(0.0, float(self.nearest_max_distance or 0.0))
        self.recalculate_angle = max(
            0.0, min(180.0, float(self.recalculate_angle or 60.0))
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TransferPolicy":
        source = data or {}
        return cls(
            normal_strategy=_clean_text(source.get("normal_strategy")) or "source",
            bone_strategy=_clean_text(source.get("bone_strategy")) or "source_by_name",
            blend_shape_policy=_clean_text(source.get("blend_shape_policy")) or "block",
            nearest_max_distance=float(source.get("nearest_max_distance", 0.0) or 0.0),
            recalculate_angle=float(source.get("recalculate_angle", 60.0) or 60.0),
        )


@dataclass
class ComponentDecision:
    component_path: str = ""
    type_name: str = ""
    action: str = "block"
    reason: str = ""

    def __post_init__(self) -> None:
        if self.action not in {"preserve", "template_handler", "drop", "block"}:
            self.action = "block"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComponentDecision":
        return cls(
            component_path=_clean_text(data.get("component_path")),
            type_name=_clean_text(data.get("type_name")),
            action=_clean_text(data.get("action")) or "block",
            reason=_clean_text(data.get("reason")),
        )


@dataclass
class MeshOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_full"
    target_renderer_path: str = ""
    target_submesh: int = -1
    source_asset_id: str = ""
    source_renderer_path: str = ""
    source_submesh: int = -1
    target_parent_path: str = ""
    transfer: TransferPolicy = field(default_factory=TransferPolicy)
    material_mapping: dict[str, str] = field(default_factory=dict)
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.operation_type not in MESH_OPERATION_TYPES:
            self.operation_type = "replace_full"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MeshOperation":
        return cls(
            operation_id=_clean_text(data.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(data.get("operation_type")) or "replace_full",
            target_renderer_path=_clean_text(data.get("target_renderer_path")),
            target_submesh=int(data.get("target_submesh", -1)),
            source_asset_id=_clean_text(data.get("source_asset_id")),
            source_renderer_path=_clean_text(data.get("source_renderer_path")),
            source_submesh=int(data.get("source_submesh", -1)),
            target_parent_path=_clean_text(data.get("target_parent_path")),
            transfer=TransferPolicy.from_dict(data.get("transfer")),
            material_mapping={
                str(k): str(v) for k, v in (data.get("material_mapping") or {}).items()
            },
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class RebuildArtifactState:
    input_fingerprint: str = ""
    preview_report: str = ""
    build_report: str = ""
    output_bundle: str = ""
    verified: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RebuildArtifactState":
        source = data or {}
        return cls(
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            preview_report=normalize_relative_path(
                _clean_text(source.get("preview_report"))
            )
            if source.get("preview_report")
            else "",
            build_report=normalize_relative_path(
                _clean_text(source.get("build_report"))
            )
            if source.get("build_report")
            else "",
            output_bundle=normalize_relative_path(
                _clean_text(source.get("output_bundle"))
            )
            if source.get("output_bundle")
            else "",
            verified=bool(source.get("verified", False)),
        )


@dataclass
class RebuildTarget:
    target_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    bundle_path: str = ""
    main_data: str = ""
    output_strategy: str = "safe_split"
    dependency_paths: list[str] = field(default_factory=list)
    dependency_hashes: dict[str, str] = field(default_factory=dict)
    operations: list[MeshOperation] = field(default_factory=list)
    component_decisions: list[ComponentDecision] = field(default_factory=list)
    artifact: RebuildArtifactState = field(default_factory=RebuildArtifactState)

    def __post_init__(self) -> None:
        self.bundle_path = normalize_relative_path(self.bundle_path, allow_empty=False)
        self.dependency_paths = [
            normalize_relative_path(path, allow_empty=False)
            for path in self.dependency_paths
        ]
        if self.output_strategy not in REBUILD_OUTPUT_STRATEGIES:
            self.output_strategy = "safe_split"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RebuildTarget":
        return cls(
            target_id=_clean_text(data.get("target_id")) or uuid.uuid4().hex[:12],
            bundle_path=_clean_text(data.get("bundle_path")),
            main_data=_clean_text(data.get("main_data")),
            output_strategy=_clean_text(data.get("output_strategy")) or "safe_split",
            dependency_paths=[str(item) for item in data.get("dependency_paths", [])],
            dependency_hashes={
                str(k): str(v) for k, v in (data.get("dependency_hashes") or {}).items()
            },
            operations=[
                MeshOperation.from_dict(item) for item in data.get("operations", [])
            ],
            component_decisions=[
                ComponentDecision.from_dict(item)
                for item in data.get("component_decisions", [])
            ],
            artifact=RebuildArtifactState.from_dict(data.get("artifact")),
        )


@dataclass
class TemplateSourceRef:
    source_kind: str = ""
    source_path: str = ""
    source_sha256: str = ""
    source_size: int = 0
    source_mtime_ns: int = 0
    imported_root: str = ""
    bundle_path: str = ""
    csv_path: str = ""
    manifest_path: str = ""
    thumbnail_paths: list[str] = field(default_factory=list)
    unity_version: str = ""
    archive_entries: list[str] = field(default_factory=list)
    companion_sha256: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source_kind and self.source_kind not in TEMPLATE_SOURCE_KINDS:
            self.source_kind = ""
        for name in ("imported_root", "bundle_path", "csv_path", "manifest_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))
        self.thumbnail_paths = [
            normalize_relative_path(item, allow_empty=False)
            for item in self.thumbnail_paths
            if str(item).strip()
        ]

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TemplateSourceRef":
        source = data or {}
        return cls(
            source_kind=_clean_text(source.get("source_kind")),
            source_path=_clean_text(source.get("source_path")),
            source_sha256=_clean_text(source.get("source_sha256")),
            source_size=int(source.get("source_size", 0) or 0),
            source_mtime_ns=int(source.get("source_mtime_ns", 0) or 0),
            imported_root=_clean_text(source.get("imported_root")),
            bundle_path=_clean_text(source.get("bundle_path")),
            csv_path=_clean_text(source.get("csv_path")),
            manifest_path=_clean_text(source.get("manifest_path")),
            thumbnail_paths=[str(item) for item in source.get("thumbnail_paths", [])],
            unity_version=_clean_text(source.get("unity_version")),
            archive_entries=[str(item) for item in source.get("archive_entries", [])],
            companion_sha256={
                str(key): str(value)
                for key, value in (source.get("companion_sha256") or {}).items()
            },
        )


@dataclass
class BuiltinTemplateRef:
    template_id: str = ""
    version: int = 0
    archive_sha256: str = ""
    project_archive: str = ""
    imported_root: str = ""
    bundle_path: str = ""
    bundle_sha256: str = ""
    unity_version: str = ""
    main_ab: str = ""
    main_data: str = ""
    merge_parent: str = ""
    renderer_path: str = ""

    def __post_init__(self) -> None:
        for name in ("project_archive", "imported_root", "bundle_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))
        self.version = int(self.version or 0)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BuiltinTemplateRef":
        source = data or {}
        return cls(
            template_id=_clean_text(source.get("template_id")),
            version=int(source.get("version", 0) or 0),
            archive_sha256=_clean_text(source.get("archive_sha256")),
            project_archive=_clean_text(source.get("project_archive")),
            imported_root=_clean_text(source.get("imported_root")),
            bundle_path=_clean_text(source.get("bundle_path")),
            bundle_sha256=_clean_text(source.get("bundle_sha256")),
            unity_version=_clean_text(source.get("unity_version")),
            main_ab=_clean_text(source.get("main_ab")),
            main_data=_clean_text(source.get("main_data")),
            merge_parent=_clean_text(source.get("merge_parent")),
            renderer_path=_clean_text(source.get("renderer_path")),
        )


@dataclass
class ComponentDonorRef:
    source_kind: str = ""
    source_path: str = ""
    source_sha256: str = ""
    imported_root: str = ""
    bundle_path: str = ""
    bundle_sha256: str = ""
    main_data: str = ""
    component_types: list[str] = field(default_factory=list)
    compatible_mod_type: str = ""

    def __post_init__(self) -> None:
        for name in ("imported_root", "bundle_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))
        self.component_types = sorted(
            {_clean_text(item) for item in self.component_types if _clean_text(item)},
            key=str.casefold,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ComponentDonorRef":
        source = data or {}
        return cls(
            source_kind=_clean_text(source.get("source_kind")),
            source_path=_clean_text(source.get("source_path")),
            source_sha256=_clean_text(source.get("source_sha256")),
            imported_root=_clean_text(source.get("imported_root")),
            bundle_path=_clean_text(source.get("bundle_path")),
            bundle_sha256=_clean_text(source.get("bundle_sha256")),
            main_data=_clean_text(source.get("main_data")),
            component_types=[str(item) for item in source.get("component_types", [])],
            compatible_mod_type=_clean_text(source.get("compatible_mod_type")),
        )


@dataclass
class ImportedModelDocument:
    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    source_path: str = ""
    source_sha256: str = ""
    intermediate_path: str = ""
    renderers: list[dict[str, Any]] = field(default_factory=list)
    bones: list[dict[str, Any]] = field(default_factory=list)
    materials: list[dict[str, Any]] = field(default_factory=list)
    textures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name in ("source_path", "intermediate_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ImportedModelDocument":
        source = data or {}
        return cls(
            resource_id=_clean_text(source.get("resource_id")) or uuid.uuid4().hex,
            source_path=_clean_text(source.get("source_path")),
            source_sha256=_clean_text(source.get("source_sha256")),
            intermediate_path=_clean_text(source.get("intermediate_path")),
            renderers=list(source.get("renderers") or []),
            bones=list(source.get("bones") or []),
            materials=list(source.get("materials") or []),
            textures=[str(item) for item in source.get("textures", [])],
            warnings=[str(item) for item in source.get("warnings", [])],
        )


@dataclass
class ImportedSceneDocument:
    """Versioned scene index produced by the built-in FBX/glTF engine.

    Large vertex buffers live in ``scene_cache_path``.  The project file keeps
    only stable identifiers and summaries so opening a project never decodes a
    complete FBX on the UI thread.
    """

    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    source_path: str = ""
    source_sha256: str = ""
    scene_cache_path: str = ""
    scene_cache_sha256: str = ""
    engine: str = "ufbx"
    engine_version: str = ""
    source_format: str = "fbx"
    nodes: list[dict[str, Any]] = field(default_factory=list)
    renderers: list[dict[str, Any]] = field(default_factory=list)
    skins: list[dict[str, Any]] = field(default_factory=list)
    morphs: list[dict[str, Any]] = field(default_factory=list)
    materials: list[dict[str, Any]] = field(default_factory=list)
    textures: list[dict[str, Any]] = field(default_factory=list)
    animations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name in ("source_path", "scene_cache_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ImportedSceneDocument":
        source = data or {}
        return cls(
            resource_id=_clean_text(source.get("resource_id")) or uuid.uuid4().hex,
            source_path=_clean_text(source.get("source_path")),
            source_sha256=_clean_text(source.get("source_sha256")),
            scene_cache_path=_clean_text(source.get("scene_cache_path")),
            scene_cache_sha256=_clean_text(source.get("scene_cache_sha256")),
            engine=_clean_text(source.get("engine")) or "ufbx",
            engine_version=_clean_text(source.get("engine_version")),
            source_format=_clean_text(source.get("source_format")) or "fbx",
            nodes=list(source.get("nodes") or []),
            renderers=list(source.get("renderers") or []),
            skins=list(source.get("skins") or []),
            morphs=list(source.get("morphs") or []),
            materials=list(source.get("materials") or []),
            textures=list(source.get("textures") or []),
            animations=list(source.get("animations") or []),
            warnings=[str(item) for item in source.get("warnings", [])],
        )


@dataclass
class RendererEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_full"
    source_scene_id: str = ""
    source_renderer_id: str = ""
    target_renderer_path: str = ""
    source_submesh: int = -1
    target_submesh: int = -1
    target_parent_path: str = ""
    transfer: TransferPolicy = field(default_factory=TransferPolicy)
    material_mapping: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    confirmed: bool = False

    def __post_init__(self) -> None:
        if self.operation_type not in MESH_OPERATION_TYPES:
            self.operation_type = "replace_full"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RendererEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "replace_full",
            source_scene_id=_clean_text(source.get("source_scene_id")),
            source_renderer_id=_clean_text(source.get("source_renderer_id")),
            target_renderer_path=_clean_text(source.get("target_renderer_path")),
            source_submesh=int(source.get("source_submesh", -1)),
            target_submesh=int(source.get("target_submesh", -1)),
            target_parent_path=_clean_text(source.get("target_parent_path")),
            transfer=TransferPolicy.from_dict(source.get("transfer")),
            material_mapping={
                str(key): str(value)
                for key, value in (source.get("material_mapping") or {}).items()
            },
            enabled=bool(source.get("enabled", True)),
            confirmed=bool(source.get("confirmed", False)),
        )


@dataclass
class FrameEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "rename"
    target_path: str = ""
    source_scene_id: str = ""
    source_node_id: str = ""
    parent_path: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "FrameEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "rename",
            target_path=_clean_text(source.get("target_path")),
            source_scene_id=_clean_text(source.get("source_scene_id")),
            source_node_id=_clean_text(source.get("source_node_id")),
            parent_path=_clean_text(source.get("parent_path")),
            payload=dict(source.get("payload") or {}),
            enabled=bool(source.get("enabled", True)),
        )


@dataclass
class BoneEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "map"
    renderer_path: str = ""
    source_bone_path: str = ""
    target_bone_path: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    confirmed: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BoneEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "map",
            renderer_path=_clean_text(source.get("renderer_path")),
            source_bone_path=_clean_text(source.get("source_bone_path")),
            target_bone_path=_clean_text(source.get("target_bone_path")),
            payload=dict(source.get("payload") or {}),
            enabled=bool(source.get("enabled", True)),
            confirmed=bool(source.get("confirmed", False)),
        )


@dataclass
class MorphEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "import"
    renderer_path: str = ""
    channel_name: str = ""
    frame_index: int = -1
    source_scene_id: str = ""
    source_morph_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "MorphEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "import",
            renderer_path=_clean_text(source.get("renderer_path")),
            channel_name=_clean_text(source.get("channel_name")),
            frame_index=int(source.get("frame_index", -1)),
            source_scene_id=_clean_text(source.get("source_scene_id")),
            source_morph_id=_clean_text(source.get("source_morph_id")),
            payload=dict(source.get("payload") or {}),
            enabled=bool(source.get("enabled", True)),
        )


@dataclass
class AssetEditOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "rename"
    asset_type: str = ""
    target_path_id: int = 0
    source_bundle: str = ""
    source_path_id: int = 0
    payload: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AssetEditOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "rename",
            asset_type=_clean_text(source.get("asset_type")),
            target_path_id=int(source.get("target_path_id", 0) or 0),
            source_bundle=_clean_text(source.get("source_bundle")),
            source_path_id=int(source.get("source_path_id", 0) or 0),
            payload=dict(source.get("payload") or {}),
            enabled=bool(source.get("enabled", True)),
        )


@dataclass
class EditorTransaction:
    transaction_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    baseline_sha256: str = ""
    input_fingerprint: str = ""
    operation_ids: list[str] = field(default_factory=list)
    preview_report: str = ""
    output_path: str = ""
    status: str = "pending"
    applied_at: str = ""

    def __post_init__(self) -> None:
        for name in ("preview_report", "output_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "EditorTransaction":
        source = data or {}
        return cls(
            transaction_id=_clean_text(source.get("transaction_id")) or uuid.uuid4().hex,
            name=_clean_text(source.get("name")),
            baseline_sha256=_clean_text(source.get("baseline_sha256")),
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            operation_ids=[str(item) for item in source.get("operation_ids", [])],
            preview_report=_clean_text(source.get("preview_report")),
            output_path=_clean_text(source.get("output_path")),
            status=_clean_text(source.get("status")) or "pending",
            applied_at=_clean_text(source.get("applied_at")),
        )


@dataclass
class MacroDocument:
    macro_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    baseline_sha256: str = ""
    commands: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "MacroDocument":
        source = data or {}
        return cls(
            macro_id=_clean_text(source.get("macro_id")) or uuid.uuid4().hex,
            name=_clean_text(source.get("name")),
            baseline_sha256=_clean_text(source.get("baseline_sha256")),
            commands=[dict(item) for item in source.get("commands", [])],
            created_at=_clean_text(source.get("created_at")),
        )


@dataclass
class BundleStructuralOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_mesh"
    target_path_id: int = 0
    target_path: str = ""
    source_resource_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    confirmed: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BundleStructuralOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "replace_mesh",
            target_path_id=int(source.get("target_path_id", 0) or 0),
            target_path=_clean_text(source.get("target_path")),
            source_resource_id=_clean_text(source.get("source_resource_id")),
            payload=dict(source.get("payload") or {}),
            enabled=bool(source.get("enabled", True)),
            confirmed=bool(source.get("confirmed", False)),
        )


@dataclass
class ExpectedBundleDiff:
    added_path_ids: list[int] = field(default_factory=list)
    removed_path_ids: list[int] = field(default_factory=list)
    changed_path_ids: list[int] = field(default_factory=list)
    changed_containers: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ExpectedBundleDiff":
        source = data or {}
        return cls(
            added_path_ids=sorted({int(item) for item in source.get("added_path_ids", [])}),
            removed_path_ids=sorted({int(item) for item in source.get("removed_path_ids", [])}),
            changed_path_ids=sorted({int(item) for item in source.get("changed_path_ids", [])}),
            changed_containers=sorted(
                {str(item) for item in source.get("changed_containers", [])},
                key=str.casefold,
            ),
        )


@dataclass
class BundlePatchArtifact:
    input_fingerprint: str = ""
    baseline_path: str = ""
    preview_path: str = ""
    output_path: str = ""
    report_path: str = ""
    verified: bool = False
    stale: bool = False

    def __post_init__(self) -> None:
        for name in ("baseline_path", "preview_path", "output_path", "report_path"):
            value = getattr(self, name)
            if value:
                setattr(self, name, normalize_relative_path(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BundlePatchArtifact":
        source = data or {}
        return cls(
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            baseline_path=_clean_text(source.get("baseline_path")),
            preview_path=_clean_text(source.get("preview_path")),
            output_path=_clean_text(source.get("output_path")),
            report_path=_clean_text(source.get("report_path")),
            verified=bool(source.get("verified", False)),
            stale=bool(source.get("stale", False)),
        )


@dataclass
class TemplateNodeDecision:
    node_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    hierarchy_path: str = ""
    type_name: str = "GameObject"
    action: str = "protect"
    reason: str = ""
    protected: bool = False

    def __post_init__(self) -> None:
        if self.action not in TEMPLATE_NODE_ACTIONS:
            self.action = "block"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TemplateNodeDecision":
        return cls(
            node_id=_clean_text(data.get("node_id")) or uuid.uuid4().hex,
            hierarchy_path=_clean_text(data.get("hierarchy_path")),
            type_name=_clean_text(data.get("type_name")) or "GameObject",
            action=_clean_text(data.get("action")) or "protect",
            reason=_clean_text(data.get("reason")),
            protected=bool(data.get("protected", False)),
        )


@dataclass
class ComponentReferenceBinding:
    binding_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    component_path: str = ""
    component_type: str = ""
    property_path: str = ""
    old_target_path: str = ""
    new_target_path: str = ""
    status: str = "pending"

    def __post_init__(self) -> None:
        if self.status not in {"pending", "mapped", "external", "blocked"}:
            self.status = "pending"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComponentReferenceBinding":
        return cls(
            binding_id=_clean_text(data.get("binding_id")) or uuid.uuid4().hex,
            component_path=_clean_text(data.get("component_path")),
            component_type=_clean_text(data.get("component_type")),
            property_path=_clean_text(data.get("property_path")),
            old_target_path=_clean_text(data.get("old_target_path")),
            new_target_path=_clean_text(data.get("new_target_path")),
            status=_clean_text(data.get("status")) or "pending",
        )


@dataclass
class BoneMapping:
    source_path: str = ""
    source_name: str = ""
    target_path: str = ""
    target_name: str = ""
    method: str = "pending"
    status: str = "pending"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "BoneMapping":
        source = data or {}
        return cls(
            source_path=_clean_text(source.get("source_path")),
            source_name=_clean_text(source.get("source_name")),
            target_path=_clean_text(source.get("target_path")),
            target_name=_clean_text(source.get("target_name")),
            method=_clean_text(source.get("method")) or "pending",
            status=_clean_text(source.get("status")) or "pending",
        )


@dataclass
class RendererReplacement:
    replacement_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_full"
    target_renderer_path: str = ""
    source_asset_id: str = ""
    source_renderer_path: str = ""
    root_bone_path: str = ""
    material_mapping: dict[int, int] = field(default_factory=dict)
    confirmed: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RendererReplacement":
        source = data or {}
        return cls(
            replacement_id=_clean_text(source.get("replacement_id"))
            or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type")) or "replace_full",
            target_renderer_path=_clean_text(source.get("target_renderer_path")),
            source_asset_id=_clean_text(source.get("source_asset_id")),
            source_renderer_path=_clean_text(source.get("source_renderer_path")),
            root_bone_path=_clean_text(source.get("root_bone_path")),
            material_mapping={
                int(key): int(value)
                for key, value in (source.get("material_mapping") or {}).items()
            },
            confirmed=bool(source.get("confirmed", False)),
        )


@dataclass
class SubmeshOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_submesh"
    target_renderer_path: str = ""
    target_submesh: int = -1
    source_asset_id: str = ""
    source_renderer_path: str = ""
    source_submesh: int = -1
    material_slot: int = -1
    topology: str = "triangles"
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "SubmeshOperation":
        source = data or {}
        return cls(
            operation_id=_clean_text(source.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(source.get("operation_type"))
            or "replace_submesh",
            target_renderer_path=_clean_text(source.get("target_renderer_path")),
            target_submesh=int(source.get("target_submesh", -1)),
            source_asset_id=_clean_text(source.get("source_asset_id")),
            source_renderer_path=_clean_text(source.get("source_renderer_path")),
            source_submesh=int(source.get("source_submesh", -1)),
            material_slot=int(source.get("material_slot", -1)),
            topology=_clean_text(source.get("topology")) or "triangles",
            enabled=bool(source.get("enabled", True)),
        )


@dataclass
class ComponentReferenceMap:
    mapping_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    component_path: str = ""
    component_type: str = ""
    property_path: str = ""
    source_target_path: str = ""
    destination_target_path: str = ""
    handler: str = "generic_pptr"
    status: str = "pending"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ComponentReferenceMap":
        source = data or {}
        return cls(
            mapping_id=_clean_text(source.get("mapping_id")) or uuid.uuid4().hex,
            component_path=_clean_text(source.get("component_path")),
            component_type=_clean_text(source.get("component_type")),
            property_path=_clean_text(source.get("property_path")),
            source_target_path=_clean_text(source.get("source_target_path")),
            destination_target_path=_clean_text(source.get("destination_target_path")),
            handler=_clean_text(source.get("handler")) or "generic_pptr",
            status=_clean_text(source.get("status")) or "pending",
        )


@dataclass
class TemplateRetargetOperation:
    operation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    operation_type: str = "replace_renderer_mesh"
    target_path: str = ""
    source_asset_id: str = ""
    source_path: str = ""
    source_renderer_path: str = ""
    target_parent_path: str = ""
    target_slot: int = -1
    source_slot: int = -1
    enabled: bool = True
    confirmed: bool = False
    reason: str = ""

    def __post_init__(self) -> None:
        if self.operation_type not in TEMPLATE_OPERATION_TYPES:
            self.operation_type = "replace_renderer_mesh"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TemplateRetargetOperation":
        return cls(
            operation_id=_clean_text(data.get("operation_id")) or uuid.uuid4().hex,
            operation_type=_clean_text(data.get("operation_type"))
            or "replace_renderer_mesh",
            target_path=_clean_text(data.get("target_path")),
            source_asset_id=_clean_text(data.get("source_asset_id")),
            source_path=_clean_text(data.get("source_path")),
            source_renderer_path=_clean_text(data.get("source_renderer_path")),
            target_parent_path=_clean_text(data.get("target_parent_path")),
            target_slot=int(data.get("target_slot", -1)),
            source_slot=int(data.get("source_slot", -1)),
            enabled=bool(data.get("enabled", True)),
            confirmed=bool(data.get("confirmed", False)),
            reason=_clean_text(data.get("reason")),
        )


@dataclass
class TemplateMaterialOverride:
    override_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    renderer_path: str = ""
    slot_index: int = 0
    template_material: str = ""
    shader: str = ""
    texture_slots: dict[str, str] = field(default_factory=dict)
    float_properties: dict[str, float] = field(default_factory=dict)
    color_properties: dict[str, list[float]] = field(default_factory=dict)
    keywords: list[str] = field(default_factory=list)
    render_queue: int = -1

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TemplateMaterialOverride":
        source = data or {}
        return cls(
            override_id=_clean_text(source.get("override_id")) or uuid.uuid4().hex,
            renderer_path=_clean_text(source.get("renderer_path")),
            slot_index=int(source.get("slot_index", 0)),
            template_material=_clean_text(source.get("template_material")),
            shader=_clean_text(source.get("shader")),
            texture_slots={
                str(key): normalize_relative_path(str(value), allow_empty=False)
                for key, value in (source.get("texture_slots") or {}).items()
                if str(value).strip()
            },
            float_properties={
                str(key): float(value)
                for key, value in (source.get("float_properties") or {}).items()
            },
            color_properties={
                str(key): [float(item) for item in value]
                for key, value in (source.get("color_properties") or {}).items()
                if isinstance(value, (list, tuple)) and len(value) in {3, 4}
            },
            keywords=[str(item) for item in source.get("keywords", [])],
            render_queue=int(source.get("render_queue", -1)),
        )


@dataclass
class TemplateBuildState:
    input_fingerprint: str = ""
    input_stat_fingerprint: str = ""
    preview_report: str = ""
    build_report: str = ""
    output_bundle: str = ""
    verified: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TemplateBuildState":
        source = data or {}
        return cls(
            input_fingerprint=_clean_text(source.get("input_fingerprint")),
            input_stat_fingerprint=_clean_text(source.get("input_stat_fingerprint")),
            preview_report=normalize_relative_path(
                _clean_text(source.get("preview_report"))
            )
            if source.get("preview_report")
            else "",
            build_report=normalize_relative_path(
                _clean_text(source.get("build_report"))
            )
            if source.get("build_report")
            else "",
            output_bundle=normalize_relative_path(
                _clean_text(source.get("output_bundle"))
            )
            if source.get("output_bundle")
            else "",
            verified=bool(source.get("verified", False)),
        )


@dataclass
class TemplateBundleContract:
    target_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    bundle_path: str = ""
    main_data: str = ""
    root_path: str = ""
    merge_parent: str = "N_move"
    layer: str = "Chara"
    node_decisions: list[TemplateNodeDecision] = field(default_factory=list)
    component_bindings: list[ComponentReferenceBinding] = field(default_factory=list)
    bone_mappings: list[BoneMapping] = field(default_factory=list)
    renderer_replacements: list[RendererReplacement] = field(default_factory=list)
    submesh_operations: list[SubmeshOperation] = field(default_factory=list)
    component_reference_maps: list[ComponentReferenceMap] = field(default_factory=list)
    operations: list[TemplateRetargetOperation] = field(default_factory=list)
    material_overrides: list[TemplateMaterialOverride] = field(default_factory=list)
    required_components: list[str] = field(default_factory=list)
    dependency_paths: list[str] = field(default_factory=list)
    artifact: TemplateBuildState = field(default_factory=TemplateBuildState)

    def __post_init__(self) -> None:
        if self.bundle_path:
            self.bundle_path = normalize_relative_path(self.bundle_path)
        self.dependency_paths = [
            normalize_relative_path(item, allow_empty=False)
            for item in self.dependency_paths
            if str(item).strip()
        ]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TemplateBundleContract":
        return cls(
            target_id=_clean_text(data.get("target_id")) or uuid.uuid4().hex[:12],
            bundle_path=_clean_text(data.get("bundle_path")),
            main_data=_clean_text(data.get("main_data")),
            root_path=_clean_text(data.get("root_path")),
            merge_parent=_clean_text(data.get("merge_parent")) or "N_move",
            layer=_clean_text(data.get("layer")) or "Chara",
            node_decisions=[
                TemplateNodeDecision.from_dict(item)
                for item in data.get("node_decisions", [])
            ],
            component_bindings=[
                ComponentReferenceBinding.from_dict(item)
                for item in data.get("component_bindings", [])
            ],
            bone_mappings=[
                BoneMapping.from_dict(item) for item in data.get("bone_mappings", [])
            ],
            renderer_replacements=[
                RendererReplacement.from_dict(item)
                for item in data.get("renderer_replacements", [])
            ],
            submesh_operations=[
                SubmeshOperation.from_dict(item)
                for item in data.get("submesh_operations", [])
            ],
            component_reference_maps=[
                ComponentReferenceMap.from_dict(item)
                for item in data.get("component_reference_maps", [])
            ],
            operations=[
                TemplateRetargetOperation.from_dict(item)
                for item in data.get("operations", [])
            ],
            material_overrides=[
                TemplateMaterialOverride.from_dict(item)
                for item in data.get("material_overrides", [])
            ],
            required_components=[
                str(item) for item in data.get("required_components", [])
            ],
            dependency_paths=[str(item) for item in data.get("dependency_paths", [])],
            artifact=TemplateBuildState.from_dict(data.get("artifact")),
        )


@dataclass(init=False)
class ModAsset:
    kind: str
    source_path: str
    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    bundle_name: str = ""
    prefab_name: str = ""
    prefab: PrefabSettings = field(default_factory=PrefabSettings)
    material_bindings: list[MaterialBinding] = field(default_factory=list)
    required_bones: list[str] = field(default_factory=list)

    def __init__(
        self,
        kind: str,
        source_path: str,
        resource_id: str = "",
        name: str = "",
        bundle_name: str = "",
        prefab_name: str = "",
        prefab: PrefabSettings | None = None,
        material_bindings: list[MaterialBinding] | None = None,
        required_bones: list[str] | None = None,
        *,
        shader: str = "",
        material_slots: dict[str, str] | None = None,
        attachment_point: str = "",
    ) -> None:
        self.kind = str(kind)
        self.source_path = str(source_path)
        self.resource_id = str(resource_id or "")
        self.name = str(name or "")
        self.bundle_name = str(bundle_name or "")
        self.prefab_name = str(prefab_name or "")
        self.prefab = prefab or PrefabSettings()
        self.material_bindings = list(material_bindings or [])
        self.required_bones = list(required_bones or [])
        self.__post_init__()
        if attachment_point:
            self.attachment_point = attachment_point
        if material_slots is not None:
            self.material_slots = material_slots
        if shader:
            self.shader = shader

    def __post_init__(self) -> None:
        self.source_path = normalize_relative_path(self.source_path, allow_empty=False)
        self.resource_id = self.resource_id.strip() or uuid.uuid4().hex
        if not self.prefab.root_name:
            self.prefab.root_name = self.prefab_name or self.name
        if not self.prefab_name:
            self.prefab_name = self.prefab.root_name

    @property
    def shader(self) -> str:
        return next(
            (binding.shader for binding in self.material_bindings if binding.shader), ""
        )

    @shader.setter
    def shader(self, value: str) -> None:
        if not self.material_bindings:
            self.material_bindings.append(MaterialBinding())
        self.material_bindings[0].shader = str(value or "").strip()

    @property
    def material_slots(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for binding in self.material_bindings:
            texture = binding.texture_slots.get("_MainTex")
            if texture:
                result[binding.source_material or "*"] = texture
        return result

    @material_slots.setter
    def material_slots(self, values: dict[str, str]) -> None:
        shader = self.shader
        self.material_bindings = [
            MaterialBinding(
                source_material=str(name),
                shader=shader,
                texture_slots={"_MainTex": str(path)},
            )
            for name, path in (values or {}).items()
        ]

    @property
    def attachment_point(self) -> str:
        return self.prefab.attachment_point

    @attachment_point.setter
    def attachment_point(self, value: str) -> None:
        self.prefab.attachment_point = str(value or "").strip()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModAsset":
        source_path = _clean_text(data.get("source_path"))
        bindings = [
            MaterialBinding.from_dict(item)
            for item in data.get("material_bindings", [])
        ]
        if not bindings and (data.get("shader") or data.get("material_slots")):
            legacy_shader = _clean_text(data.get("shader"))
            bindings = [
                MaterialBinding(
                    source_material=str(name),
                    shader=legacy_shader,
                    texture_slots={"_MainTex": str(path)},
                )
                for name, path in (data.get("material_slots") or {}).items()
            ] or [MaterialBinding(shader=legacy_shader)]
        prefab_data = dict(data.get("prefab") or {})
        prefab_data.setdefault("root_name", _clean_text(data.get("prefab_name")))
        prefab_data.setdefault(
            "attachment_point", _clean_text(data.get("attachment_point"))
        )
        return cls(
            kind=_clean_text(data.get("kind")),
            source_path=source_path,
            resource_id=_clean_text(data.get("resource_id"))
            or uuid.uuid5(uuid.NAMESPACE_URL, source_path).hex,
            name=_clean_text(data.get("name")),
            bundle_name=_clean_text(data.get("bundle_name")),
            prefab_name=_clean_text(data.get("prefab_name")),
            prefab=PrefabSettings.from_dict(prefab_data),
            material_bindings=bindings,
            required_bones=[
                _clean_text(item)
                for item in data.get("required_bones", [])
                if _clean_text(item)
            ],
        )


@dataclass
class ModListEntry:
    category: str
    item_id: int
    name: str
    main_ab: str
    main_data: str
    thumb_ab: str = ""
    thumb_tex: str = ""
    asset_id: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModListEntry":
        return cls(
            category=_clean_text(data.get("category")),
            item_id=int(data.get("item_id", 0)),
            name=_clean_text(data.get("name")),
            main_ab=_clean_text(data.get("main_ab")),
            main_data=_clean_text(data.get("main_data")),
            thumb_ab=_clean_text(data.get("thumb_ab")),
            thumb_tex=_clean_text(data.get("thumb_tex")),
            asset_id=_clean_text(data.get("asset_id")),
            extra={str(k): str(v) for k, v in (data.get("extra") or {}).items()},
        )


@dataclass
class ModProject:
    root: Path
    project_id: str
    target_game: str
    mod_type: str
    manifest: ModManifest
    schema_version: int = CURRENT_PROJECT_SCHEMA
    workflow: WorkflowState = field(default_factory=WorkflowState)
    unity_editor: str = ""
    unity_template: str = ""
    game_root: str = ""
    assets: list[ModAsset] = field(default_factory=list)
    list_entries: list[ModListEntry] = field(default_factory=list)
    thumbnail_path: str = ""
    source_zipmod: str = ""
    source_sha256: str = ""
    build_options: dict[str, Any] = field(default_factory=dict)
    analysis_cache: dict[str, AnalysisCacheRef] = field(default_factory=dict)
    safe_edit_operations: list[SafeEditOperation] = field(default_factory=list)
    bundle_assets: list[BundleAssetRef] = field(default_factory=list)
    bundle_documents: list[BundleDocumentRef] = field(default_factory=list)
    low_level_operations: list[LowLevelEditOperation] = field(default_factory=list)
    bundle_transactions: list[BundleEditTransaction] = field(default_factory=list)
    bundle_verification: dict[str, BundleVerificationReport] = field(
        default_factory=dict
    )
    low_level_artifacts: dict[str, LowLevelArtifactState] = field(default_factory=dict)
    rebuild_targets: list[RebuildTarget] = field(default_factory=list)
    template_source: TemplateSourceRef = field(default_factory=TemplateSourceRef)
    template_targets: list[TemplateBundleContract] = field(default_factory=list)
    builtin_template: BuiltinTemplateRef = field(default_factory=BuiltinTemplateRef)
    component_donor: ComponentDonorRef = field(default_factory=ComponentDonorRef)
    imported_models: list[ImportedModelDocument] = field(default_factory=list)
    imported_scenes: list[ImportedSceneDocument] = field(default_factory=list)
    structural_operations: list[BundleStructuralOperation] = field(default_factory=list)
    renderer_operations: list[RendererEditOperation] = field(default_factory=list)
    frame_operations: list[FrameEditOperation] = field(default_factory=list)
    bone_operations: list[BoneEditOperation] = field(default_factory=list)
    morph_operations: list[MorphEditOperation] = field(default_factory=list)
    asset_operations: list[AssetEditOperation] = field(default_factory=list)
    editor_transactions: list[EditorTransaction] = field(default_factory=list)
    macro_documents: list[MacroDocument] = field(default_factory=list)
    expected_bundle_diff: ExpectedBundleDiff = field(default_factory=ExpectedBundleDiff)
    bundle_patch_artifact: BundlePatchArtifact = field(default_factory=BundlePatchArtifact)
    blender_path: str = ""
    unknown_fields: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()
        self.target_game = self.target_game.lower().strip()
        self.mod_type = self.mod_type.lower().strip()
        if self.target_game not in SUPPORTED_GAMES:
            raise ValueError(f"不支持的目标游戏：{self.target_game}")
        if self.mod_type not in SUPPORTED_MOD_TYPES:
            raise ValueError(f"不支持的 Mod 类型：{self.mod_type}")
        if self.thumbnail_path:
            self.thumbnail_path = normalize_relative_path(self.thumbnail_path)

    @property
    def metadata_path(self) -> Path:
        return self.root / PROJECT_METADATA_DIR / PROJECT_METADATA_FILE

    @property
    def dist_dir(self) -> Path:
        return self.root / "dist"

    def owned_path(self, relative: str | Path) -> Path:
        return ensure_within_workspace(self.root, relative)

    def to_dict(self) -> dict[str, Any]:
        payload = dict(self.unknown_fields)
        payload.update(
            {
                "schema_version": self.schema_version,
                "project_id": self.project_id,
                "target_game": self.target_game,
                "mod_type": self.mod_type,
                "manifest": asdict(self.manifest),
                "workflow": asdict(self.workflow),
                "unity_editor": self.unity_editor,
                "unity_template": self.unity_template,
                "game_root": self.game_root,
                "assets": [asdict(item) for item in self.assets],
                "list_entries": [asdict(item) for item in self.list_entries],
                "thumbnail_path": self.thumbnail_path,
                "source_zipmod": self.source_zipmod,
                "source_sha256": self.source_sha256,
                "build_options": self.build_options,
                "analysis_cache": {
                    key: asdict(value) for key, value in self.analysis_cache.items()
                },
                "safe_edit_operations": [
                    asdict(item) for item in self.safe_edit_operations
                ],
                "bundle_assets": [asdict(item) for item in self.bundle_assets],
                "bundle_documents": [asdict(item) for item in self.bundle_documents],
                "low_level_operations": [
                    asdict(item) for item in self.low_level_operations
                ],
                "bundle_transactions": [
                    asdict(item) for item in self.bundle_transactions
                ],
                "bundle_verification": {
                    key: asdict(value)
                    for key, value in self.bundle_verification.items()
                },
                "low_level_artifacts": {
                    key: asdict(value)
                    for key, value in self.low_level_artifacts.items()
                },
                "rebuild_targets": [asdict(item) for item in self.rebuild_targets],
                "template_source": asdict(self.template_source),
                "template_targets": [asdict(item) for item in self.template_targets],
                "builtin_template": asdict(self.builtin_template),
                "component_donor": asdict(self.component_donor),
                "imported_models": [asdict(item) for item in self.imported_models],
                "imported_scenes": [asdict(item) for item in self.imported_scenes],
                "structural_operations": [
                    asdict(item) for item in self.structural_operations
                ],
                "renderer_operations": [
                    asdict(item) for item in self.renderer_operations
                ],
                "frame_operations": [asdict(item) for item in self.frame_operations],
                "bone_operations": [asdict(item) for item in self.bone_operations],
                "morph_operations": [asdict(item) for item in self.morph_operations],
                "asset_operations": [asdict(item) for item in self.asset_operations],
                "editor_transactions": [
                    asdict(item) for item in self.editor_transactions
                ],
                "macro_documents": [asdict(item) for item in self.macro_documents],
                "expected_bundle_diff": asdict(self.expected_bundle_diff),
                "bundle_patch_artifact": asdict(self.bundle_patch_artifact),
                "blender_path": self.blender_path,
            }
        )
        return payload


_KNOWN_PROJECT_FIELDS = {
    "schema_version",
    "project_id",
    "target_game",
    "mod_type",
    "manifest",
    "unity_editor",
    "unity_template",
    "game_root",
    "assets",
    "list_entries",
    "thumbnail_path",
    "source_zipmod",
    "source_sha256",
    "build_options",
    "workflow",
    "analysis_cache",
    "safe_edit_operations",
    "bundle_assets",
    "bundle_documents",
    "low_level_operations",
    "bundle_transactions",
    "bundle_verification",
    "low_level_artifacts",
    "rebuild_targets",
    "template_source",
    "template_targets",
    "builtin_template",
    "component_donor",
    "imported_models",
    "imported_scenes",
    "structural_operations",
    "renderer_operations",
    "frame_operations",
    "bone_operations",
    "morph_operations",
    "asset_operations",
    "editor_transactions",
    "macro_documents",
    "expected_bundle_diff",
    "bundle_patch_artifact",
    "blender_path",
}


def create_mod_project(
    root: str | Path,
    *,
    target_game: str = "kk",
    mod_type: str = "accessory",
    name: str = "New Mod",
    author: str = "",
    guid: str = "",
    workflow_mode: str = "new_build",
) -> ModProject:
    if workflow_mode not in SUPPORTED_WORKFLOW_MODES:
        raise ValueError(f"不支持的工作模式：{workflow_mode}")
    root_path = Path(root).resolve()
    root_path.mkdir(parents=True, exist_ok=True)
    for directory in WORKSPACE_DIRS:
        (root_path / directory).mkdir(parents=True, exist_ok=True)
    project_id = uuid.uuid4().hex
    if not guid:
        slug = (
            "".join(ch.lower() if ch.isalnum() else "." for ch in name).strip(".")
            or project_id[:8]
        )
        guid = f"onion.{slug}.{project_id[:8]}"
    project = ModProject(
        root=root_path,
        project_id=project_id,
        target_game=target_game,
        mod_type=mod_type,
        manifest=ModManifest(
            guid=guid,
            name=name,
            author=author,
            game="KoikatsuSunshine" if target_game.lower() == "kks" else "Koikatu",
        ),
        workflow=WorkflowState(
            mode=workflow_mode,
            current_step={
                "bundle_retarget": "builtin_template",
                "template_retarget": "template_source",
                "safe_edit": "package",
                "rebuild_imported": "rebuild_target",
            }.get(workflow_mode, "project"),
        ),
    )
    save_mod_project(project)
    return project


def load_mod_project(path: str | Path) -> ModProject:
    candidate = Path(path)
    if candidate.is_dir():
        metadata = candidate / PROJECT_METADATA_DIR / PROJECT_METADATA_FILE
        root = candidate
    else:
        metadata = candidate
        root = (
            metadata.parent.parent
            if metadata.parent.name == PROJECT_METADATA_DIR
            else metadata.parent
        )
    data = json.loads(metadata.read_text(encoding="utf-8"))
    schema = int(data.get("schema_version", 1))
    if schema > CURRENT_PROJECT_SCHEMA:
        raise ValueError(
            f"项目格式版本 {schema} 高于当前支持版本 {CURRENT_PROJECT_SCHEMA}。"
        )
    source_zipmod = _clean_text(data.get("source_zipmod"))
    assets = [ModAsset.from_dict(item) for item in data.get("assets", [])]
    list_entries = [
        ModListEntry.from_dict(item) for item in data.get("list_entries", [])
    ]
    for entry in list_entries:
        if entry.asset_id:
            continue
        matches = [
            asset
            for asset in assets
            if asset.kind == "model"
            and asset.bundle_name.casefold() == entry.main_ab.casefold()
            and (asset.prefab_name or asset.name).casefold()
            == entry.main_data.casefold()
        ]
        if len(matches) == 1:
            entry.asset_id = matches[0].resource_id
    project = ModProject(
        root=root,
        schema_version=CURRENT_PROJECT_SCHEMA,
        project_id=_clean_text(data.get("project_id")) or uuid.uuid4().hex,
        target_game=_clean_text(data.get("target_game")) or "kk",
        mod_type=_clean_text(data.get("mod_type")) or "accessory",
        manifest=ModManifest.from_dict(data.get("manifest")),
        workflow=WorkflowState.from_dict(
            data.get("workflow"), source_zipmod=source_zipmod
        ),
        unity_editor=_clean_text(data.get("unity_editor")),
        unity_template=_clean_text(data.get("unity_template")),
        game_root=_clean_text(data.get("game_root")),
        assets=assets,
        list_entries=list_entries,
        thumbnail_path=_clean_text(data.get("thumbnail_path")),
        source_zipmod=source_zipmod,
        source_sha256=_clean_text(data.get("source_sha256")),
        build_options=dict(data.get("build_options") or {}),
        analysis_cache={
            str(key): AnalysisCacheRef.from_dict(value)
            for key, value in (data.get("analysis_cache") or {}).items()
        },
        safe_edit_operations=[
            SafeEditOperation.from_dict(item)
            for item in data.get("safe_edit_operations", [])
        ],
        bundle_assets=[
            BundleAssetRef.from_dict(item) for item in data.get("bundle_assets", [])
        ],
        bundle_documents=[
            BundleDocumentRef.from_dict(item)
            for item in data.get("bundle_documents", [])
        ],
        low_level_operations=[
            LowLevelEditOperation.from_dict(item)
            for item in data.get("low_level_operations", [])
        ],
        bundle_transactions=[
            BundleEditTransaction.from_dict(item)
            for item in data.get("bundle_transactions", [])
        ],
        bundle_verification={
            str(key): BundleVerificationReport.from_dict(value)
            for key, value in (data.get("bundle_verification") or {}).items()
        },
        low_level_artifacts={
            str(key): LowLevelArtifactState.from_dict(value)
            for key, value in (data.get("low_level_artifacts") or {}).items()
        },
        rebuild_targets=[
            RebuildTarget.from_dict(item) for item in data.get("rebuild_targets", [])
        ],
        template_source=TemplateSourceRef.from_dict(data.get("template_source")),
        template_targets=[
            TemplateBundleContract.from_dict(item)
            for item in data.get("template_targets", [])
        ],
        builtin_template=BuiltinTemplateRef.from_dict(data.get("builtin_template")),
        component_donor=ComponentDonorRef.from_dict(data.get("component_donor")),
        imported_models=[
            ImportedModelDocument.from_dict(item)
            for item in data.get("imported_models", [])
        ],
        imported_scenes=[
            ImportedSceneDocument.from_dict(item)
            for item in data.get("imported_scenes", [])
        ],
        structural_operations=[
            BundleStructuralOperation.from_dict(item)
            for item in data.get("structural_operations", [])
        ],
        renderer_operations=[
            RendererEditOperation.from_dict(item)
            for item in data.get("renderer_operations", [])
        ],
        frame_operations=[
            FrameEditOperation.from_dict(item)
            for item in data.get("frame_operations", [])
        ],
        bone_operations=[
            BoneEditOperation.from_dict(item)
            for item in data.get("bone_operations", [])
        ],
        morph_operations=[
            MorphEditOperation.from_dict(item)
            for item in data.get("morph_operations", [])
        ],
        asset_operations=[
            AssetEditOperation.from_dict(item)
            for item in data.get("asset_operations", [])
        ],
        editor_transactions=[
            EditorTransaction.from_dict(item)
            for item in data.get("editor_transactions", [])
        ],
        macro_documents=[
            MacroDocument.from_dict(item)
            for item in data.get("macro_documents", [])
        ],
        expected_bundle_diff=ExpectedBundleDiff.from_dict(
            data.get("expected_bundle_diff")
        ),
        bundle_patch_artifact=BundlePatchArtifact.from_dict(
            data.get("bundle_patch_artifact")
        ),
        blender_path=_clean_text(data.get("blender_path")),
        unknown_fields={
            k: v for k, v in data.items() if k not in _KNOWN_PROJECT_FIELDS
        },
    )
    if schema < 5:
        # v4 stored the intent to merge a skeleton but had no persisted bone
        # mapping.  Keep the operation while forcing a fresh confirmation in
        # the v5 workflow instead of silently treating it as complete.
        for target in project.template_targets:
            for operation in target.operations:
                if operation.operation_type == "merge_skeleton":
                    operation.confirmed = False
                    if not operation.reason:
                        operation.reason = "v5 迁移后需要重新生成并确认骨骼映射"
    if schema < 7 and not project.imported_scenes:
        # Keep the Blender/GLB intermediate as a read-only fallback.  The
        # built-in engine reindexes the original FBX only when the user starts
        # a new edit, so migration never invalidates a previously built output.
        project.imported_scenes = [
            ImportedSceneDocument(
                resource_id=item.resource_id,
                source_path=item.source_path,
                source_sha256=item.source_sha256,
                scene_cache_path=item.intermediate_path,
                engine="legacy_gltf",
                source_format=Path(item.source_path).suffix.lstrip(".").casefold()
                or "gltf",
                nodes=[],
                renderers=list(item.renderers),
                skins=[{"bones": list(item.bones)}] if item.bones else [],
                materials=list(item.materials),
                textures=[{"name": value} for value in item.textures],
                warnings=[
                    *item.warnings,
                    "旧模型缓存尚未由内置 FBX 引擎重新索引。",
                ],
            )
            for item in project.imported_models
        ]
    if schema < 7 and not project.renderer_operations:
        operation_map = {
            "replace_renderer": "replace_full",
            "replace_mesh": "replace_full",
            "add_renderer": "add_renderer",
            "replace_submesh": "replace_submesh",
            "merge_renderer": "merge_renderer",
            "merge_submeshes": "merge_submeshes",
        }
        project.renderer_operations = [
            RendererEditOperation(
                operation_id=item.operation_id,
                operation_type=operation_map.get(item.operation_type, "replace_full"),
                source_scene_id=item.source_resource_id,
                source_renderer_id=str(
                    item.payload.get("source_renderer_id")
                    or item.payload.get("source_renderer_index", "")
                ),
                target_renderer_path=item.target_path,
                source_submesh=int(item.payload.get("source_submesh", -1)),
                target_submesh=int(item.payload.get("target_submesh", -1)),
                target_parent_path=str(item.payload.get("target_parent_path") or ""),
                enabled=item.enabled,
                confirmed=item.confirmed,
            )
            for item in project.structural_operations
            if item.operation_type in operation_map
        ]
    if schema < CURRENT_PROJECT_SCHEMA:
        save_mod_project(project)
    return project


def save_mod_project(project: ModProject) -> Path:
    for directory in WORKSPACE_DIRS:
        (project.root / directory).mkdir(parents=True, exist_ok=True)
    metadata_dir = project.root / PROJECT_METADATA_DIR
    metadata_dir.mkdir(parents=True, exist_ok=True)
    target = metadata_dir / PROJECT_METADATA_FILE
    payload = json.dumps(project.to_dict(), ensure_ascii=False, indent=2) + "\n"
    if target.is_file():
        existing = target.read_text(encoding="utf-8", errors="replace")
        if existing != payload:
            backup_dir = project.root / ".backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup = backup_dir / f"project-{os.stat(target).st_mtime_ns}.json"
            if not backup.exists():
                shutil.copy2(target, backup)
            backups = sorted(
                backup_dir.glob("project-*.json"),
                key=lambda path: path.stat().st_mtime_ns,
                reverse=True,
            )
            for stale in backups[20:]:
                stale.unlink(missing_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix="project.", suffix=".tmp", dir=str(metadata_dir)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return target


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def copy_asset_into_project(
    project: ModProject, source: str | Path, directory: str
) -> str:
    source_path = Path(source).resolve()
    if directory not in {"Source", "Textures", "Thumbnail"}:
        raise ValueError(f"不允许的资源目录：{directory}")
    target_dir = project.root / directory
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source_path.name
    counter = 2
    while target.exists() and sha256_file(target) != sha256_file(source_path):
        target = target_dir / f"{source_path.stem}_{counter}{source_path.suffix}"
        counter += 1
    if not target.exists():
        shutil.copy2(source_path, target)
    return target.relative_to(project.root).as_posix()
