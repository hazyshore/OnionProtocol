from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .commands import PreviewCommandStack
from .document import (
    PreviewDocument,
    PreviewMaterialAsset,
    PreviewMeshAsset,
    PreviewNode,
    PreviewRendererComponent,
    PreviewSourceRef,
    PreviewTextureAsset,
    PreviewTransformData,
)
from .patch_plan import build_preview_patch_plan, save_preview_patch_plan
from .patch_validation import save_preview_patch_validation, validate_preview_patch_plan
from .scene import PreviewScene, PreviewSceneMesh


PROJECT_SCHEMA = "onion-preview-project-v1"
PROJECT_DIR_NAME = ".onion_preview_project"


def default_preview_project_dir(document: PreviewDocument | None, *, fallback_root: str | Path | None = None) -> Path:
    root = Path(fallback_root) if fallback_root else Path.cwd()
    if document is not None:
        for mesh in document.meshes.values():
            source = mesh.source_path or mesh.source_ref.source_path
            if not source:
                continue
            try:
                path = Path(source)
                if path.exists():
                    root = path.parent if path.is_file() else path
                    break
            except Exception:
                continue
    return root / PROJECT_DIR_NAME


def save_preview_project(
    document: PreviewDocument,
    project_dir: str | Path,
    *,
    command_stack: PreviewCommandStack | None = None,
) -> Path:
    target = Path(project_dir)
    target.mkdir(parents=True, exist_ok=True)

    scene = document.scene or PreviewScene(title=document.title)
    manifest = {
        "schema": PROJECT_SCHEMA,
        "title": document.title,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "dirty": document.dirty,
        "revision": document.revision,
        "files": {
            "document": "document.json",
            "preview_scene": "preview_scene.json",
            "source_refs": "source_refs.json",
            "edits": "edits.json",
            "patch_plan": "patch_plan.json",
            "patch_validation": "patch_plan_validation.json",
        },
        "stats": document.to_dict().get("stats", {}),
    }

    _write_json(target / "manifest.json", manifest)
    _write_json(target / "document.json", document.to_dict())
    _write_json(target / "preview_scene.json", _scene_to_dict(scene))
    _write_json(target / "source_refs.json", _source_refs_from_document(document))
    _write_json(target / "edits.json", command_stack.to_dict() if command_stack else {"undo": [], "redo": []})
    patch_plan = build_preview_patch_plan(document, command_stack)
    save_preview_patch_plan(patch_plan, target / "patch_plan.json")
    save_preview_patch_validation(
        validate_preview_patch_plan(patch_plan, project_root=Path.cwd()),
        target / "patch_plan_validation.json",
    )
    document.dirty = False
    return target


def load_preview_project(project_dir: str | Path) -> tuple[PreviewDocument, dict[str, Any]]:
    root = Path(project_dir)
    manifest_path = root / "manifest.json"
    document_path = root / "document.json"
    scene_path = root / "preview_scene.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Preview project manifest not found: {manifest_path}")
    if not document_path.exists():
        raise FileNotFoundError(f"Preview project document not found: {document_path}")
    if not scene_path.exists():
        raise FileNotFoundError(f"Preview project scene not found: {scene_path}")

    manifest = _read_json(manifest_path)
    if manifest.get("schema") != PROJECT_SCHEMA:
        raise ValueError(f"Unsupported preview project schema: {manifest.get('schema')}")
    scene = _scene_from_dict(_read_json(scene_path))
    document = _document_from_dict(_read_json(document_path), scene)
    document.dirty = False
    return document, manifest


def load_preview_project_edits(project_dir: str | Path) -> dict[str, Any]:
    edits_path = Path(project_dir) / "edits.json"
    if not edits_path.exists():
        return {"undo": [], "redo": []}
    return _read_json(edits_path)


def _scene_to_dict(scene: PreviewScene) -> dict[str, Any]:
    return {
        "title": scene.title,
        "warnings": list(scene.warnings),
        "meshes": [asdict(mesh) for mesh in scene.meshes],
    }


def _scene_from_dict(data: dict[str, Any]) -> PreviewScene:
    scene = PreviewScene(title=str(data.get("title") or "Preview Scene"))
    scene.warnings = [str(item) for item in data.get("warnings") or []]
    for raw in data.get("meshes") or []:
        if not isinstance(raw, dict):
            continue
        scene.meshes.append(
            PreviewSceneMesh(
                name=str(raw.get("name") or ""),
                positions=[float(value) for value in raw.get("positions") or []],
                indices=[int(value) for value in raw.get("indices") or []],
                texture_coordinates=[float(value) for value in raw.get("texture_coordinates") or []],
                color=_rgba_tuple(raw.get("color")),
                visible=bool(raw.get("visible", True)),
                source_path=str(raw.get("source_path") or ""),
                mtllib=str(raw.get("mtllib") or ""),
                material_name=str(raw.get("material_name") or ""),
                material_texture=str(raw.get("material_texture") or ""),
                texture_path=str(raw.get("texture_path") or ""),
                material_texture_path=str(raw.get("material_texture_path") or ""),
                diffuse_color=_rgb_tuple_or_none(raw.get("diffuse_color")),
                shader_info=dict(raw.get("shader_info") or {}),
            )
        )
    return scene


def _document_from_dict(data: dict[str, Any], scene: PreviewScene) -> PreviewDocument:
    document = PreviewDocument(title=str(data.get("title") or scene.title), scene=scene)
    document.root_ids = [str(item) for item in data.get("root_ids") or []]
    document.nodes = {
        str(key): _node_from_dict(value)
        for key, value in (data.get("nodes") or {}).items()
        if isinstance(value, dict)
    }
    document.meshes = {
        str(key): _mesh_from_dict(value)
        for key, value in (data.get("meshes") or {}).items()
        if isinstance(value, dict)
    }
    document.materials = {
        str(key): _material_from_dict(value)
        for key, value in (data.get("materials") or {}).items()
        if isinstance(value, dict)
    }
    document.textures = {
        str(key): _texture_from_dict(value)
        for key, value in (data.get("textures") or {}).items()
        if isinstance(value, dict)
    }
    document.renderers = {
        str(key): _renderer_from_dict(value)
        for key, value in (data.get("renderers") or {}).items()
        if isinstance(value, dict)
    }
    document.warnings = [str(item) for item in data.get("warnings") or []]
    document.revision = _safe_int(data.get("revision"))
    document.dirty = bool(data.get("dirty"))
    return document


def _source_refs_from_document(document: PreviewDocument) -> dict[str, Any]:
    return {
        "nodes": {key: asdict(value.source_ref) for key, value in document.nodes.items() if _has_source(value.source_ref)},
        "meshes": {key: asdict(value.source_ref) for key, value in document.meshes.items() if _has_source(value.source_ref)},
        "materials": {key: asdict(value.source_ref) for key, value in document.materials.items() if _has_source(value.source_ref)},
        "textures": {key: asdict(value.source_ref) for key, value in document.textures.items() if _has_source(value.source_ref)},
        "renderers": {key: asdict(value.source_ref) for key, value in document.renderers.items() if _has_source(value.source_ref)},
    }


def _node_from_dict(data: dict[str, Any]) -> PreviewNode:
    return PreviewNode(
        id=str(data.get("id") or ""),
        name=str(data.get("name") or ""),
        role=str(data.get("role") or "node"),
        parent_id=str(data.get("parent_id") or ""),
        children=[str(item) for item in data.get("children") or []],
        renderer_ids=[str(item) for item in data.get("renderer_ids") or []],
        transform=_transform_from_dict(data.get("transform") or {}),
        source_ref=_source_ref_from_dict(data.get("source_ref") or {}),
    )


def _mesh_from_dict(data: dict[str, Any]) -> PreviewMeshAsset:
    return PreviewMeshAsset(
        id=str(data.get("id") or ""),
        name=str(data.get("name") or ""),
        scene_mesh_index=_safe_int(data.get("scene_mesh_index")),
        vertex_count=_safe_int(data.get("vertex_count")),
        triangle_count=_safe_int(data.get("triangle_count")),
        source_path=str(data.get("source_path") or ""),
        source_ref=_source_ref_from_dict(data.get("source_ref") or {}),
    )


def _material_from_dict(data: dict[str, Any]) -> PreviewMaterialAsset:
    return PreviewMaterialAsset(
        id=str(data.get("id") or ""),
        name=str(data.get("name") or ""),
        color=_rgba_tuple(data.get("color")),
        diffuse_color=_rgb_tuple_or_none(data.get("diffuse_color")),
        texture_ids=[str(item) for item in data.get("texture_ids") or []],
        mtllib=str(data.get("mtllib") or ""),
        shader_info=dict(data.get("shader_info") or {}),
        source_ref=_source_ref_from_dict(data.get("source_ref") or {}),
    )


def _texture_from_dict(data: dict[str, Any]) -> PreviewTextureAsset:
    return PreviewTextureAsset(
        id=str(data.get("id") or ""),
        name=str(data.get("name") or ""),
        path=str(data.get("path") or ""),
        source_ref=_source_ref_from_dict(data.get("source_ref") or {}),
    )


def _renderer_from_dict(data: dict[str, Any]) -> PreviewRendererComponent:
    return PreviewRendererComponent(
        id=str(data.get("id") or ""),
        node_id=str(data.get("node_id") or ""),
        mesh_id=str(data.get("mesh_id") or ""),
        material_ids=[str(item) for item in data.get("material_ids") or []],
        renderer_type=str(data.get("renderer_type") or "MeshRenderer"),
        enabled=bool(data.get("enabled", True)),
        source_ref=_source_ref_from_dict(data.get("source_ref") or {}),
    )


def _transform_from_dict(data: dict[str, Any]) -> PreviewTransformData:
    return PreviewTransformData(
        local_position=_vec3_tuple(data.get("local_position"), (0.0, 0.0, 0.0)),
        local_rotation=_vec3_tuple(data.get("local_rotation"), (0.0, 0.0, 0.0)),
        local_scale=_vec3_tuple(data.get("local_scale"), (1.0, 1.0, 1.0)),
        bounds_min=_vec3_tuple(data.get("bounds_min"), (0.0, 0.0, 0.0)),
        bounds_max=_vec3_tuple(data.get("bounds_max"), (0.0, 0.0, 0.0)),
    )


def _source_ref_from_dict(data: dict[str, Any]) -> PreviewSourceRef:
    return PreviewSourceRef(
        type_name=str(data.get("type_name") or ""),
        path_id=str(data.get("path_id") or ""),
        object_name=str(data.get("object_name") or ""),
        source_path=str(data.get("source_path") or ""),
        bundle_path=str(data.get("bundle_path") or ""),
    )


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return data


def _has_source(ref: PreviewSourceRef) -> bool:
    return bool(ref.type_name or ref.path_id or ref.object_name or ref.source_path or ref.bundle_path)


def _vec3_tuple(values: Any, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    out: list[float] = []
    source = values if isinstance(values, (list, tuple)) else fallback
    for index in range(3):
        try:
            out.append(float(source[index]))
        except Exception:
            out.append(float(fallback[index]))
    return out[0], out[1], out[2]


def _rgba_tuple(values: Any) -> tuple[float, float, float, float]:
    fallback = (0.54, 0.70, 0.98, 1.0)
    source = values if isinstance(values, (list, tuple)) else fallback
    out: list[float] = []
    for index in range(4):
        try:
            out.append(float(source[index]))
        except Exception:
            out.append(fallback[index])
    return out[0], out[1], out[2], out[3]


def _rgb_tuple_or_none(values: Any) -> tuple[float, float, float] | None:
    if not isinstance(values, (list, tuple)) or len(values) < 3:
        return None
    return _vec3_tuple(values, (0.0, 0.0, 0.0))


def _safe_int(value: Any) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0
