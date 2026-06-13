from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from .asset_index import CharaAssetIndex, load_chara_asset_index
from .context import default_base_dump_roots, default_chara_asset_index_path, default_material_maps
from .document import (
    PreviewDocument,
    PreviewMaterialAsset,
    PreviewNode,
    PreviewRendererComponent,
    PreviewSourceRef,
    PreviewTextureAsset,
    PreviewTransformData,
)
from .material_graph import (
    MaterialGraphMaterial,
    MaterialGraphRenderer,
    PreviewMaterialGraphIndex,
    load_preview_material_graph_index,
)
from .material_map import PreviewMaterialMapEntry, PreviewMaterialMapIndex, load_preview_material_map_index
from .unity_transform import UnityDumpIndex, UnityTransform, load_unity_dump_index


@dataclass
class PreviewDocumentEnrichmentReport:
    material_graph_paths: list[str]
    material_map_paths: list[str]
    dump_roots: list[str]
    matched_renderers: int = 0
    matched_material_maps: int = 0
    unity_nodes: int = 0
    material_assets: int = 0
    texture_assets: int = 0
    texture_bindings: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def matched_anything(self) -> bool:
        return bool(self.matched_renderers or self.matched_material_maps or self.unity_nodes)

    def summary(self) -> str:
        return (
            f"Unity refs: renderers={self.matched_renderers}, "
            f"material_maps={self.matched_material_maps}, unity_nodes={self.unity_nodes}, "
            f"materials={self.material_assets}, textures={self.texture_assets}, texture_bindings={self.texture_bindings}"
        )


def enrich_document_with_unity_refs(
    document: PreviewDocument | None,
    *,
    project_root: str | Path | None = None,
    material_graph_paths: Iterable[str | Path] | None = None,
    material_map_paths: Iterable[str | Path] | None = None,
    dump_roots: Iterable[str | Path] | None = None,
    chara_asset_index_path: str | Path | None = None,
) -> PreviewDocumentEnrichmentReport:
    root = Path(project_root) if project_root else Path.cwd()
    graph_paths = _default_material_graph_paths(root) if material_graph_paths is None else [Path(path) for path in material_graph_paths]
    map_paths = [] if material_map_paths is None and graph_paths else (
        default_material_maps(root) if material_map_paths is None else [Path(path) for path in material_map_paths]
    )
    roots = default_base_dump_roots(root) if dump_roots is None else [Path(path) for path in dump_roots]
    report = PreviewDocumentEnrichmentReport(
        material_graph_paths=[str(path) for path in graph_paths],
        material_map_paths=[str(path) for path in map_paths],
        dump_roots=[str(path) for path in roots],
    )
    if document is None:
        return report

    graph_indexes = _load_graph_indexes(graph_paths, report)
    material_index = _load_material_map_index(map_paths, report)
    asset_index = load_chara_asset_index(chara_asset_index_path or default_chara_asset_index_path(root))
    dump_cache: dict[str, UnityDumpIndex] = {}

    for mesh_id, mesh_asset in list(document.meshes.items()):
        scene_mesh = document.scene_mesh_for_asset(mesh_id)
        mesh_name = mesh_asset.name or getattr(scene_mesh, "name", "")
        mesh_path_id = _safe_int(mesh_asset.source_ref.path_id) or _path_id_hint(mesh_asset.source_path, mesh_name)
        graph_renderer = _find_graph_renderer(graph_indexes, mesh_path_id=mesh_path_id, mesh_name=mesh_name)
        material_entry = material_index.find(mesh_path_id=mesh_path_id, mesh_name=mesh_name) if material_index else None

        if graph_renderer is not None:
            _apply_graph_renderer(document, mesh_id, graph_renderer, asset_index, dump_cache, report, root)
            report.matched_renderers += 1
            continue
        if material_entry is not None:
            _apply_material_map_entry(document, mesh_id, material_entry, asset_index, report)
            report.matched_material_maps += 1

    if report.matched_anything:
        _prune_empty_role_groups(document)
        _prune_unreferenced_assets(document)
        document.warnings.append(report.summary())
    elif graph_paths or map_paths:
        document.warnings.append("Unity ref enrichment found indexes, but no preview mesh matched them.")
    return report


def _apply_graph_renderer(
    document: PreviewDocument,
    mesh_id: str,
    graph_renderer: MaterialGraphRenderer,
    asset_index: CharaAssetIndex,
    dump_cache: dict[str, UnityDumpIndex],
    report: PreviewDocumentEnrichmentReport,
    project_root: Path,
) -> None:
    renderer = _renderer_for_mesh(document, mesh_id)
    if renderer is None:
        return
    node = document.nodes.get(renderer.node_id)
    mesh_asset = document.meshes.get(mesh_id)
    if mesh_asset is None:
        return

    mesh_ref = PreviewSourceRef(
        type_name=graph_renderer.mesh_type or "Mesh",
        path_id=str(graph_renderer.mesh_ref.path_id or ""),
        object_name=graph_renderer.mesh_name or mesh_asset.name,
        source_path=graph_renderer.mesh_source_path or mesh_asset.source_path,
        bundle_path=graph_renderer.mesh_container,
    )
    mesh_asset.name = graph_renderer.mesh_name or mesh_asset.name
    mesh_asset.source_ref = mesh_ref

    renderer.renderer_type = "SkinnedMeshRenderer"
    renderer.source_ref = PreviewSourceRef(
        type_name="SkinnedMeshRenderer",
        path_id=str(graph_renderer.renderer_path_id or ""),
        object_name=graph_renderer.game_object_name or graph_renderer.renderer_file_name,
        source_path=graph_renderer.source_path,
    )

    if node is not None:
        _apply_graph_node(document, node, graph_renderer, dump_cache, report)

    material_ids = _material_ids_from_graph(document, graph_renderer, report)
    if material_ids:
        renderer.material_ids = material_ids
        _sync_scene_mesh_material(document, mesh_id, material_ids, project_root, report)

    asset = asset_index.get(graph_renderer.mesh_ref.path_id)
    if asset is not None and not mesh_ref.bundle_path:
        mesh_asset.source_ref = replace(mesh_asset.source_ref, bundle_path=asset.container or asset.package_name)


def _apply_graph_node(
    document: PreviewDocument,
    mesh_node: PreviewNode,
    graph_renderer: MaterialGraphRenderer,
    dump_cache: dict[str, UnityDumpIndex],
    report: PreviewDocumentEnrichmentReport,
) -> None:
    dump_index = _dump_index_for_renderer(graph_renderer, dump_cache, report)
    transform = _transform_for_game_object(dump_index, graph_renderer.game_object_ref.path_id) if dump_index else None
    if transform is None:
        mesh_node.name = graph_renderer.game_object_name or mesh_node.name
        mesh_node.source_ref = PreviewSourceRef(
            type_name="GameObject",
            path_id=str(graph_renderer.game_object_ref.path_id or ""),
            object_name=graph_renderer.game_object_name,
            source_path=graph_renderer.source_path,
        )
        return

    unity_node_id = _ensure_unity_transform_node(document, dump_index, transform, report)
    _reparent_node(document, mesh_node.id, unity_node_id)
    mesh_node.name = graph_renderer.mesh_name or mesh_node.name


def _material_ids_from_graph(
    document: PreviewDocument,
    graph_renderer: MaterialGraphRenderer,
    report: PreviewDocumentEnrichmentReport,
) -> list[str]:
    material_ids: list[str] = []
    for index, material in enumerate(graph_renderer.materials):
        material_id = f"material:path:{material.material_ref.path_id}" if material.material_ref.path_id else f"material:{graph_renderer.renderer_path_id}:{index}"
        if material_id not in document.materials:
            document.materials[material_id] = PreviewMaterialAsset(id=material_id, name=material.name or f"Material {index + 1}")
            report.material_assets += 1
        target = document.materials[material_id]
        _apply_graph_material(document, target, material, report)
        material_ids.append(material_id)
    return material_ids


def _apply_graph_material(
    document: PreviewDocument,
    target: PreviewMaterialAsset,
    material: MaterialGraphMaterial,
    report: PreviewDocumentEnrichmentReport,
) -> None:
    target.name = material.name or target.name
    target.mtllib = material.file_name or target.mtllib
    target.source_ref = PreviewSourceRef(
        type_name="Material",
        path_id=str(material.material_ref.path_id or ""),
        object_name=material.name,
        source_path=material.source_path,
        bundle_path=material.container,
    )
    texture_ids: list[str] = []
    for slot in sorted(material.texture_slots, key=lambda item: _texture_slot_priority(item.property_name)):
        if not (slot.texture_ref.path_id or slot.texture_name or slot.texture_source_path):
            continue
        texture_id = f"texture:path:{slot.texture_ref.path_id}" if slot.texture_ref.path_id else f"texture:{target.id}:{slot.property_name}"
        if texture_id not in document.textures:
            document.textures[texture_id] = PreviewTextureAsset(id=texture_id, name=slot.texture_name or slot.property_name)
            report.texture_assets += 1
        texture = document.textures[texture_id]
        texture.name = slot.texture_name or texture.name
        texture.path = slot.texture_source_path or texture.path
        texture.source_ref = PreviewSourceRef(
            type_name=slot.texture_type or "Texture2D",
            path_id=str(slot.texture_ref.path_id or ""),
            object_name=slot.texture_name,
            source_path=slot.texture_source_path,
            bundle_path=slot.texture_container,
        )
        texture_ids.append(texture_id)
    if texture_ids:
        target.texture_ids = texture_ids


def _sync_scene_mesh_material(
    document: PreviewDocument,
    mesh_id: str,
    material_ids: list[str],
    project_root: Path,
    report: PreviewDocumentEnrichmentReport,
) -> None:
    scene_mesh = document.scene_mesh_for_asset(mesh_id)
    if scene_mesh is None:
        return
    for material_id in material_ids:
        material = document.materials.get(material_id)
        if material is None:
            continue
        scene_mesh.material_name = material.name or scene_mesh.material_name
        if material.color:
            scene_mesh.color = material.color
        if getattr(material, "shader_info", None):
            scene_mesh.shader_info = dict(material.shader_info)
        texture = _best_texture_for_material(document, material, project_root)
        if texture is None:
            continue
        if texture.path:
            scene_mesh.texture_path = texture.path
            scene_mesh.material_texture_path = texture.path
        scene_mesh.material_texture = texture.name or scene_mesh.material_texture
        report.texture_bindings += 1
        return


def _best_texture_for_material(
    document: PreviewDocument,
    material: PreviewMaterialAsset,
    project_root: Path,
) -> PreviewTextureAsset | None:
    for texture_id in material.texture_ids:
        texture = document.textures.get(texture_id)
        if texture is None:
            continue
        resolved = _resolve_texture_image(texture, project_root)
        if resolved:
            texture.path = str(resolved)
            texture.source_ref = replace(texture.source_ref, source_path=str(resolved))
            return texture
        if texture.path:
            return texture
    return None


def _resolve_texture_image(texture: PreviewTextureAsset, project_root: Path) -> Path | None:
    for raw in (texture.path, texture.source_ref.source_path):
        if not raw:
            continue
        path = Path(raw)
        if path.exists() and path.is_file() and _is_supported_texture_file(path):
            return path
    names = [texture.name, texture.source_ref.object_name]
    for name in names:
        name = str(name or "").strip()
        if not name:
            continue
        direct = Path(name)
        candidates: list[Path] = []
        if direct.suffix:
            candidates.extend(_texture_search_dirs(project_root, name))
        else:
            for ext in (".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp"):
                candidates.extend(_texture_search_dirs(project_root, name + ext))
            for directory in _texture_directories(project_root):
                candidates.extend(sorted(directory.glob(name + ".*")))
        for candidate in candidates:
            if candidate.exists() and candidate.is_file() and _is_supported_texture_file(candidate):
                return candidate
    return None


def _texture_search_dirs(project_root: Path, filename: str) -> list[Path]:
    return [directory / filename for directory in _texture_directories(project_root)]


def _texture_directories(project_root: Path) -> list[Path]:
    roots: list[Path] = []
    for directory in (
        project_root / "chara upack" / "Texture2D",
        project_root / "chara_upack" / "Texture2D",
    ):
        if directory.exists() and directory.is_dir():
            roots.append(directory)
    dump_root = project_root / "54 dump"
    if dump_root.exists() and dump_root.is_dir():
        for child in sorted(dump_root.iterdir(), key=lambda item: item.name.lower()):
            texture_dir = child / "Texture2D"
            if texture_dir.exists() and texture_dir.is_dir():
                roots.append(texture_dir)
    seen: set[str] = set()
    out: list[Path] = []
    for directory in roots:
        key = str(directory.resolve()).lower()
        if key not in seen:
            out.append(directory)
            seen.add(key)
    return out


def _is_supported_texture_file(path: Path) -> bool:
    return path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp"}


def _texture_slot_priority(property_name: str) -> tuple[int, str]:
    name = str(property_name or "").lower()
    ordered = (
        "_maintex",
        "_basemap",
        "_basecolor",
        "_colormap",
        "_diffuse",
        "_albedo",
        "_detail",
        "_overtex",
        "_line",
        "_texture",
        "_texture2",
        "_mask",
        "_normal",
        "_bump",
    )
    for index, marker in enumerate(ordered):
        if marker in name:
            return index, name
    return len(ordered), name


def _apply_material_map_entry(
    document: PreviewDocument,
    mesh_id: str,
    entry: PreviewMaterialMapEntry,
    asset_index: CharaAssetIndex,
    report: PreviewDocumentEnrichmentReport,
) -> None:
    renderer = _renderer_for_mesh(document, mesh_id)
    mesh_asset = document.meshes.get(mesh_id)
    if renderer is None or mesh_asset is None:
        return
    node = document.nodes.get(renderer.node_id)
    if node is not None and entry.game_object_name:
        node.name = entry.game_object_name
        node.source_ref = PreviewSourceRef(
            type_name="GameObject",
            object_name=entry.game_object_name,
            source_path=entry.game_object_file,
        )
    mesh_asset.name = entry.mesh_name or mesh_asset.name
    asset = asset_index.get(entry.mesh_path_id)
    mesh_asset.source_ref = PreviewSourceRef(
        type_name=getattr(asset, "type", "") or "Mesh",
        path_id=str(entry.mesh_path_id or ""),
        object_name=entry.mesh_name or mesh_asset.name,
        source_path=getattr(asset, "source", "") or mesh_asset.source_path,
        bundle_path=entry.mesh_container or getattr(asset, "container", ""),
    )
    renderer.source_ref = replace(renderer.source_ref, object_name=entry.game_object_name or renderer.source_ref.object_name)
    for index, candidate in enumerate(entry.material_candidates):
        material_id = renderer.material_ids[index] if index < len(renderer.material_ids) else f"material:map:{entry.mesh_path_id}:{index}"
        if material_id not in document.materials:
            document.materials[material_id] = PreviewMaterialAsset(id=material_id, name=candidate.material_name or f"Material {index + 1}")
            renderer.material_ids.append(material_id)
            report.material_assets += 1
        material = document.materials[material_id]
        material.name = candidate.material_name or material.name
        material.mtllib = candidate.material_file_name or material.mtllib
        material.source_ref = PreviewSourceRef(
            type_name="Material",
            object_name=candidate.material_name,
            source_path=candidate.material_file_name,
        )
        for texture_name in candidate.texture_names:
            texture_id = f"texture:map:{_stable_key(texture_name)}"
            if texture_id not in document.textures:
                document.textures[texture_id] = PreviewTextureAsset(
                    id=texture_id,
                    name=texture_name,
                    source_ref=PreviewSourceRef(type_name="Texture2D", object_name=texture_name),
                )
                report.texture_assets += 1
            if texture_id not in material.texture_ids:
                material.texture_ids.append(texture_id)


def _ensure_unity_transform_node(
    document: PreviewDocument,
    dump_index: UnityDumpIndex,
    transform: UnityTransform,
    report: PreviewDocumentEnrichmentReport,
) -> str:
    node_id = f"unity:transform:{transform.path_id}"
    if node_id in document.nodes:
        return node_id

    game_object = dump_index.game_objects.get(transform.game_object_path_id)
    parent_id = _unity_root_node(document)
    if transform.father_path_id and transform.father_path_id in dump_index.transforms:
        parent_id = _ensure_unity_transform_node(document, dump_index, dump_index.transforms[transform.father_path_id], report)

    node = PreviewNode(
        id=node_id,
        name=(game_object.name if game_object else "") or f"Transform {transform.path_id}",
        role="game_object",
        parent_id=parent_id,
        transform=PreviewTransformData(
            local_position=tuple(transform.local_position),
            local_rotation=_quaternion_to_euler_degrees(transform.local_rotation),
            local_scale=tuple(transform.local_scale),
        ),
        source_ref=PreviewSourceRef(
            type_name="GameObject",
            path_id=str(game_object.path_id if game_object else transform.game_object_path_id),
            object_name=game_object.name if game_object else "",
            source_path=game_object.source_path if game_object else transform.source_path,
        ),
    )
    document.nodes[node_id] = node
    if parent_id in document.nodes and node_id not in document.nodes[parent_id].children:
        document.nodes[parent_id].children.append(node_id)
    report.unity_nodes += 1
    return node_id


def _unity_root_node(document: PreviewDocument) -> str:
    node_id = "node:unity_hierarchy"
    if node_id in document.nodes:
        return node_id
    parent_id = document.root_ids[0] if document.root_ids else ""
    node = PreviewNode(id=node_id, name="Unity Hierarchy", role="unity", parent_id=parent_id)
    document.nodes[node_id] = node
    if parent_id and parent_id in document.nodes and node_id not in document.nodes[parent_id].children:
        document.nodes[parent_id].children.insert(0, node_id)
    elif not document.root_ids:
        document.root_ids.append(node_id)
    return node_id


def _reparent_node(document: PreviewDocument, node_id: str, parent_id: str) -> None:
    node = document.nodes.get(node_id)
    if node is None or node.parent_id == parent_id:
        return
    old_parent = document.nodes.get(node.parent_id)
    if old_parent is not None:
        old_parent.children = [child for child in old_parent.children if child != node_id]
    node.parent_id = parent_id
    parent = document.nodes.get(parent_id)
    if parent is not None and node_id not in parent.children:
        parent.children.append(node_id)


def _prune_empty_role_groups(document: PreviewDocument) -> None:
    for node_id, node in list(document.nodes.items()):
        if node.role != "group" or node.children or node.renderer_ids:
            continue
        parent = document.nodes.get(node.parent_id)
        if parent is not None:
            parent.children = [child for child in parent.children if child != node_id]
        document.nodes.pop(node_id, None)


def _prune_unreferenced_assets(document: PreviewDocument) -> None:
    used_material_ids = {material_id for renderer in document.renderers.values() for material_id in renderer.material_ids}
    for material_id in list(document.materials):
        if material_id not in used_material_ids:
            document.materials.pop(material_id, None)
    used_texture_ids = {texture_id for material in document.materials.values() for texture_id in material.texture_ids}
    for texture_id in list(document.textures):
        if texture_id not in used_texture_ids:
            document.textures.pop(texture_id, None)


def _renderer_for_mesh(document: PreviewDocument, mesh_id: str) -> PreviewRendererComponent | None:
    for renderer in document.renderers.values():
        if renderer.mesh_id == mesh_id:
            return renderer
    return None


def _find_graph_renderer(
    indexes: Iterable[PreviewMaterialGraphIndex],
    *,
    mesh_path_id: int = 0,
    mesh_name: str = "",
) -> MaterialGraphRenderer | None:
    for index in indexes:
        renderer = index.find_renderer(mesh_path_id=mesh_path_id, mesh_name=mesh_name)
        if renderer is not None:
            return renderer
    return None


def _dump_index_for_renderer(
    renderer: MaterialGraphRenderer,
    dump_cache: dict[str, UnityDumpIndex],
    report: PreviewDocumentEnrichmentReport,
) -> UnityDumpIndex | None:
    source = Path(renderer.source_path) if renderer.source_path else None
    if not source:
        return None
    root = source.parent.parent if source.parent.name.lower() == "skinnedmeshrenderer" else source.parent
    key = str(root.resolve()).lower() if root.exists() else str(root).lower()
    if key in dump_cache:
        return dump_cache[key]
    try:
        dump_cache[key] = load_unity_dump_index(root)
        if str(root) not in report.dump_roots:
            report.dump_roots.append(str(root))
        return dump_cache[key]
    except Exception as exc:
        report.warnings.append(f"Failed to load Unity dump index: {root} | {exc}")
        return None


def _transform_for_game_object(dump_index: UnityDumpIndex | None, game_object_path_id: int) -> UnityTransform | None:
    if dump_index is None or not game_object_path_id:
        return None
    for transform in dump_index.transforms.values():
        if transform.game_object_path_id == game_object_path_id:
            return transform
    return None


def _default_material_graph_paths(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for directory in (root, root / "material_map_json", root / "map json"):
        if not directory.exists() or not directory.is_dir():
            continue
        for name in (
            "preview_material_graph_index.json",
            "preview_material_graph_54_index.json",
            "preview_material_graph.json",
            "preview_material_graph_54.json",
        ):
            path = directory / name
            if path.exists() and path.is_file():
                candidates.append(path)
        candidates.extend(sorted(directory.glob("*material_graph*_index.json")))
    seen: set[str] = set()
    out: list[Path] = []
    for path in candidates:
        key = str(path.resolve()).lower()
        if key not in seen:
            out.append(path)
            seen.add(key)
    return out


def _load_graph_indexes(paths: Iterable[Path], report: PreviewDocumentEnrichmentReport) -> list[PreviewMaterialGraphIndex]:
    indexes: list[PreviewMaterialGraphIndex] = []
    for path in paths:
        try:
            indexes.append(load_preview_material_graph_index(path))
        except Exception as exc:
            report.warnings.append(f"Failed to load material graph: {path} | {exc}")
    return indexes


def _load_material_map_index(paths: Iterable[Path], report: PreviewDocumentEnrichmentReport) -> PreviewMaterialMapIndex | None:
    paths = list(paths)
    if not paths:
        return None
    try:
        return load_preview_material_map_index(paths)
    except Exception as exc:
        report.warnings.append(f"Failed to load material maps: {exc}")
        return None


def _path_id_hint(*values: str) -> int:
    import re

    for value in values:
        text = str(value or "")
        for pattern in (
            r"#(?P<id>-?\d+)\b",
            r"path[_ -]?id[_ -]?(?P<id>-?\d+)\b",
            r"\bPathID[_ -]?(?P<id>-?\d+)\b",
        ):
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                return _safe_int(match.group("id"))
    return 0


def _safe_int(value) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0


def _stable_key(value: str) -> str:
    import re

    return re.sub(r"[^a-zA-Z0-9_]+", "_", str(value or "").strip().lower()).strip("_") or "item"


def _quaternion_to_euler_degrees(q: tuple[float, float, float, float]) -> tuple[float, float, float]:
    import math

    x, y, z, w = q
    t0 = 2.0 * (w * x + y * z)
    t1 = 1.0 - 2.0 * (x * x + y * y)
    roll = math.atan2(t0, t1)
    t2 = 2.0 * (w * y - z * x)
    t2 = max(-1.0, min(1.0, t2))
    pitch = math.asin(t2)
    t3 = 2.0 * (w * z + x * y)
    t4 = 1.0 - 2.0 * (y * y + z * z)
    yaw = math.atan2(t3, t4)
    return (math.degrees(roll), math.degrees(pitch), math.degrees(yaw))
