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


CURRENT_PROJECT_SCHEMA = 3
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
SUPPORTED_WORKFLOW_MODES = {"new_build", "safe_edit", "rebuild_imported"}
MESH_OPERATION_TYPES = {
    "replace_full",
    "replace_submesh",
    "merge_renderer",
    "merge_submeshes",
}
NORMAL_STRATEGIES = {"source", "target_nearest", "target_order", "recalculate"}
BONE_STRATEGIES = {"source_by_name", "target_nearest", "target_order"}
BLEND_SHAPE_POLICIES = {"source", "preserve_target_order", "block"}
REBUILD_OUTPUT_STRATEGIES = {"safe_split", "replace_bundle"}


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
    rebuild_targets: list[RebuildTarget] = field(default_factory=list)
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
                "rebuild_targets": [asdict(item) for item in self.rebuild_targets],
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
    "rebuild_targets",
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
) -> ModProject:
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
        workflow=WorkflowState(mode="new_build", current_step="project"),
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
        rebuild_targets=[
            RebuildTarget.from_dict(item) for item in data.get("rebuild_targets", [])
        ],
        blender_path=_clean_text(data.get("blender_path")),
        unknown_fields={
            k: v for k, v in data.items() if k not in _KNOWN_PROJECT_FIELDS
        },
    )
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
