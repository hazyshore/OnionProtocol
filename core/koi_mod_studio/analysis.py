from __future__ import annotations

import json
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.koi_loader.zipmod_reader import read_zipmod_manifest

from .chalist import parse_chalist_csv
from .package import MAX_IMPORT_ENTRIES, MAX_IMPORT_UNCOMPRESSED_BYTES
from .project import ModListEntry, ModProject, ensure_within_workspace, sha256_file


@dataclass
class ZipmodInspection:
    path: str
    sha256: str
    manifest: dict[str, Any] = field(default_factory=dict)
    list_entries: list[ModListEntry] = field(default_factory=list)
    bundle_paths: list[str] = field(default_factory=list)
    inferred_game: str = "kk"
    inferred_mod_type: str = "accessory"
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportedObjectRecord:
    type_name: str
    path_id: int
    name: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    hierarchy_path: str = ""
    references: list[int] = field(default_factory=list)
    referenced_by: list[int] = field(default_factory=list)


@dataclass
class ImportedBundleAnalysis:
    source_path: str
    source_sha256: str
    unity_versions: list[str] = field(default_factory=list)
    object_counts: dict[str, int] = field(default_factory=dict)
    objects: list[ImportedObjectRecord] = field(default_factory=list)
    top_level_assets: list[int] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    unresolved_references: list[str] = field(default_factory=list)
    cached: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ImportedBundleAnalysis":
        return cls(
            source_path=str(data.get("source_path") or ""),
            source_sha256=str(data.get("source_sha256") or ""),
            unity_versions=[str(item) for item in data.get("unity_versions", [])],
            object_counts={
                str(k): int(v) for k, v in (data.get("object_counts") or {}).items()
            },
            objects=[ImportedObjectRecord(**item) for item in data.get("objects", [])],
            top_level_assets=[int(item) for item in data.get("top_level_assets", [])],
            dependencies=[str(item) for item in data.get("dependencies", [])],
            unresolved_references=[
                str(item) for item in data.get("unresolved_references", [])
            ],
            cached=bool(data.get("cached", False)),
            errors=[str(item) for item in data.get("errors", [])],
            warnings=[str(item) for item in data.get("warnings", [])],
        )


def _safe_member_name(value: str) -> str:
    normalized = str(value or "").replace("\\", "/").strip("/")
    parts = normalized.split("/")
    if (
        not normalized
        or any(part in {"", ".", ".."} for part in parts)
        or ":" in parts[0]
    ):
        raise ValueError(f"zipmod 包含不安全路径：{value}")
    return normalized


def inspect_zipmod(path: str | Path) -> ZipmodInspection:
    source = Path(path).resolve()
    if not zipfile.is_zipfile(source):
        raise ValueError("所选文件不是有效 zipmod/ZIP。")
    entries: list[ModListEntry] = []
    bundles: list[str] = []
    seen: set[str] = set()
    warnings: list[str] = []
    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_IMPORT_ENTRIES:
            raise ValueError(f"zipmod 条目过多：{len(infos)} > {MAX_IMPORT_ENTRIES}")
        if (
            sum(max(0, item.file_size) for item in infos if not item.is_dir())
            > MAX_IMPORT_UNCOMPRESSED_BYTES
        ):
            raise ValueError("zipmod 解压后体积超过 64 GiB 安全上限。")
        for info in infos:
            if info.is_dir():
                continue
            name = _safe_member_name(info.filename)
            folded = name.casefold()
            if folded in seen:
                raise ValueError(f"zipmod 包含重复路径：{name}")
            seen.add(folded)
            if folded.endswith((".unity3d", ".assetbundle", ".bundle", ".assets")):
                bundles.append(name)
            if "abdata/list/characustom/" in folded and folded.endswith(".csv"):
                try:
                    entries.append(parse_chalist_csv(archive.read(info)))
                except Exception as exc:
                    warnings.append(f"列表无法解析：{name}（{exc}）")
    manifest = read_zipmod_manifest(source) or {}
    game_value = str(manifest.get("game") or "").casefold()
    inferred_game = "kks" if "sunshine" in game_value or "kks" in game_value else "kk"
    categories = {entry.category for entry in entries}
    if any(item.startswith("hair_") for item in categories):
        inferred_type = "hair"
    elif any(
        item
        in {"top", "bottom", "bra", "shorts", "gloves", "pantyhose", "socks", "shoes"}
        for item in categories
    ):
        inferred_type = "clothing"
    else:
        inferred_type = "accessory"
    if not entries:
        warnings.append("未解析到当前支持类别的 ChaListData，Mod 类型需要人工确认。")
    return ZipmodInspection(
        path=str(source),
        sha256=sha256_file(source),
        manifest={str(k): v for k, v in manifest.items()},
        list_entries=entries,
        bundle_paths=sorted(bundles, key=str.casefold),
        inferred_game=inferred_game,
        inferred_mod_type=inferred_type,
        warnings=warnings,
    )


def _object_name(data: Any) -> str:
    return str(getattr(data, "m_Name", "") or "")


def _pointer_key(value: Any) -> tuple[int, int]:
    pointer = getattr(value, "component", value)
    try:
        return int(getattr(pointer, "file_id", 0) or 0), int(
            getattr(pointer, "path_id", 0) or 0
        )
    except (TypeError, ValueError):
        return 0, 0


def _iter_pointers(value: Any):
    if value is None:
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_pointers(item)
        return
    file_id, path_id = _pointer_key(value)
    if path_id:
        yield file_id, path_id


def _typetree_pointers(value: Any, *, depth: int = 0):
    """Yield PPtr pairs from a Unity typetree without retaining raw user data."""

    if depth > 24:
        return
    if isinstance(value, dict):
        path_value = value.get("m_PathID", value.get("path_id"))
        file_value = value.get("m_FileID", value.get("file_id", 0))
        if path_value is not None:
            try:
                path_id = int(path_value or 0)
                file_id = int(file_value or 0)
            except (TypeError, ValueError):
                path_id = 0
                file_id = 0
            if path_id:
                yield file_id, path_id
        for child in value.values():
            yield from _typetree_pointers(child, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _typetree_pointers(child, depth=depth + 1)


def _known_references(type_name: str, data: Any) -> list[tuple[int, int]]:
    fields = {
        "GameObject": ("m_Component",),
        "Transform": ("m_GameObject", "m_Father", "m_Children"),
        "Animator": ("m_GameObject", "m_Avatar", "m_Controller"),
        "SkinnedMeshRenderer": (
            "m_GameObject",
            "m_Mesh",
            "m_Materials",
            "m_Bones",
            "m_RootBone",
        ),
        "MeshRenderer": ("m_GameObject", "m_Materials"),
        "MeshFilter": ("m_GameObject", "m_Mesh"),
        "Material": ("m_Shader",),
        "MonoBehaviour": ("m_GameObject", "m_Script"),
    }.get(type_name, ())
    result: list[tuple[int, int]] = []
    for field_name in fields:
        result.extend(_iter_pointers(getattr(data, field_name, None)) or [])
    if type_name == "Material":
        saved = getattr(data, "m_SavedProperties", None)
        for pair in getattr(saved, "m_TexEnvs", []) or []:
            env = getattr(pair, "second", None) or getattr(pair, "value", None)
            result.extend(_iter_pointers(getattr(env, "m_Texture", None)) or [])
    return result


def analyze_imported_bundle(
    project: ModProject, bundle_relative_path: str | Path
) -> ImportedBundleAnalysis:
    relative = str(bundle_relative_path).replace("\\", "/")
    if relative.startswith("Imported/"):
        relative = relative[len("Imported/") :]
    source = ensure_within_workspace(project.root, f"Imported/{relative}")
    if not source.is_file():
        raise FileNotFoundError(f"Imported Bundle 不存在：{relative}")
    signature = sha256_file(source)
    cache_dir = project.root / "Build" / "Analysis"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"imported-{signature[:20]}.json"
    if cache_path.is_file():
        cached = ImportedBundleAnalysis.from_dict(
            json.loads(cache_path.read_text(encoding="utf-8"))
        )
        cached.cached = True
        return cached
    result = ImportedBundleAnalysis(source_path=relative, source_sha256=signature)
    try:
        import UnityPy  # type: ignore

        env = UnityPy.load(source.read_bytes())
        counts: Counter[str] = Counter()
        environment_files = list(getattr(env, "files", {}).values())
        versions = {
            str(
                getattr(item, "version_engine", "")
                or getattr(item, "unity_version", "")
            )
            for item in environment_files
            if str(
                getattr(item, "version_engine", "")
                or getattr(item, "unity_version", "")
            )
        }
        result.unity_versions = sorted(versions)
        external_paths: list[str] = []
        for environment_file in environment_files:
            for external in getattr(environment_file, "externals", []) or []:
                external_path = str(
                    getattr(external, "path", "") or getattr(external, "name", "") or ""
                ).replace("\\", "/")
                if external_path and external_path not in external_paths:
                    external_paths.append(external_path)
        result.dependencies = sorted(external_paths, key=str.casefold)
        interesting = {
            "GameObject",
            "Transform",
            "Animator",
            "SkinnedMeshRenderer",
            "MeshRenderer",
            "MeshFilter",
            "Mesh",
            "Material",
            "Texture2D",
            "MonoBehaviour",
            "MonoScript",
            "Shader",
        }
        loaded: dict[int, tuple[str, Any]] = {}
        for obj in env.objects:
            type_name = str(getattr(getattr(obj, "type", None), "name", ""))
            counts[type_name] += 1
            if type_name not in interesting or len(result.objects) >= 20_000:
                continue
            try:
                data = obj.read()
                path_id = int(getattr(obj, "path_id", 0))
                loaded[path_id] = (type_name, data)
                details: dict[str, Any] = {}
                if type_name == "Mesh":
                    details = {
                        "vertex_count": int(getattr(data, "m_VertexCount", 0) or 0),
                        "submesh_count": len(getattr(data, "m_SubMeshes", []) or []),
                    }
                elif type_name == "Texture2D":
                    details = {
                        "width": int(getattr(data, "m_Width", 0) or 0),
                        "height": int(getattr(data, "m_Height", 0) or 0),
                        "format": str(getattr(data, "m_TextureFormat", "") or ""),
                    }
                elif type_name in {"SkinnedMeshRenderer", "MeshRenderer"}:
                    details = {
                        "material_slots": len(getattr(data, "m_Materials", []) or [])
                    }
                elif type_name == "MonoBehaviour":
                    try:
                        tree = obj.read_typetree()
                        details = {
                            "serialized_references": [
                                {"file_id": file_id, "path_id": reference}
                                for file_id, reference in sorted(
                                    set(_typetree_pointers(tree))
                                )
                            ]
                        }
                    except Exception:
                        details = {}
                elif type_name == "MonoScript":
                    details = {
                        "class_name": str(getattr(data, "m_ClassName", "") or ""),
                        "namespace": str(getattr(data, "m_Namespace", "") or ""),
                        "assembly_name": str(getattr(data, "m_AssemblyName", "") or ""),
                    }
                elif type_name == "Shader":
                    details = {
                        "shader_name": str(
                            getattr(data, "m_ParsedForm", "")
                            or getattr(data, "m_Name", "")
                            or ""
                        )
                    }
                result.objects.append(
                    ImportedObjectRecord(
                        type_name, path_id, _object_name(data), details
                    )
                )
            except Exception as exc:
                result.warnings.append(
                    f"对象 {type_name}/{getattr(obj, 'path_id', 0)} 无法读取：{exc}"
                )
        result.object_counts = dict(sorted(counts.items()))
        records = {item.path_id: item for item in result.objects}
        reverse: dict[int, set[int]] = {}
        transform_game_objects: dict[int, int] = {}
        game_object_transforms: dict[int, int] = {}
        transform_parents: dict[int, int] = {}
        external: set[str] = set()
        for path_id, (type_name, data) in loaded.items():
            local_refs: set[int] = set()
            references = list(_known_references(type_name, data))
            if path_id in records and type_name == "MonoBehaviour":
                references.extend(
                    (
                        int(item.get("file_id", 0)),
                        int(item.get("path_id", 0)),
                    )
                    for item in records[path_id].details.get(
                        "serialized_references", []
                    )
                )
            for file_id, referenced in references:
                if file_id:
                    if 0 < file_id <= len(external_paths):
                        # Keep the dependency path separately; the object-level
                        # reference remains unresolved until the dependency is
                        # opened and indexed with matching Unity.
                        external.add(f"{external_paths[file_id - 1]}:{referenced}")
                    else:
                        external.add(f"file#{file_id}:{referenced}")
                elif referenced in records:
                    local_refs.add(referenced)
                    reverse.setdefault(referenced, set()).add(path_id)
            if path_id in records:
                records[path_id].references = sorted(local_refs)
            if type_name == "Transform":
                _, game_object_id = _pointer_key(getattr(data, "m_GameObject", None))
                _, parent_id = _pointer_key(getattr(data, "m_Father", None))
                transform_game_objects[path_id] = game_object_id
                if game_object_id:
                    game_object_transforms[game_object_id] = path_id
                transform_parents[path_id] = parent_id
        for path_id, inbound in reverse.items():
            records[path_id].referenced_by = sorted(inbound)

        def transform_path(transform_id: int, visiting: set[int] | None = None) -> str:
            visiting = set(visiting or ())
            if not transform_id or transform_id in visiting:
                return ""
            visiting.add(transform_id)
            game_object_id = transform_game_objects.get(transform_id, 0)
            name = (
                records.get(game_object_id).name
                if game_object_id in records
                else str(transform_id)
            )
            parent = transform_parents.get(transform_id, 0)
            prefix = transform_path(parent, visiting)
            return f"{prefix}/{name}" if prefix else name

        for game_object_id, transform_id in game_object_transforms.items():
            if game_object_id in records:
                records[game_object_id].hierarchy_path = transform_path(transform_id)
            if not transform_parents.get(transform_id, 0):
                result.top_level_assets.append(game_object_id)
        for transform_id, game_object_id in transform_game_objects.items():
            if transform_id in records:
                records[transform_id].hierarchy_path = transform_path(transform_id)
        for path_id, (_type_name, data) in loaded.items():
            if path_id not in records or records[path_id].hierarchy_path:
                continue
            _, game_object_id = _pointer_key(getattr(data, "m_GameObject", None))
            if game_object_id in records:
                records[path_id].hierarchy_path = records[game_object_id].hierarchy_path
        for path_id, (type_name, data) in loaded.items():
            if type_name != "MonoBehaviour" or path_id not in records:
                continue
            _, script_id = _pointer_key(getattr(data, "m_Script", None))
            script = records.get(script_id)
            class_name = ""
            if script is not None:
                class_name = str(script.details.get("class_name") or script.name)
            records[path_id].details.update(
                {
                    "component_type": class_name or "MonoBehaviour",
                    "script_path_id": script_id,
                }
            )
        result.top_level_assets.sort()
        result.unresolved_references = sorted(external)
        if len(result.objects) >= 20_000:
            result.warnings.append("对象明细超过 20,000 项，已截断；类型计数保持完整。")
    except Exception as exc:
        result.errors.append(str(exc))
    cache_path.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result
