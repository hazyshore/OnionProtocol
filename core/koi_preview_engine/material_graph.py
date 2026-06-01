from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .asset_index import CharaAssetIndex, CharaAssetInfo, load_chara_asset_index
from .skinned_mesh import parse_skinned_mesh_renderer_file
from .unity_transform import extract_indented_block, load_unity_dump_index, parse_dump_object_id


_NAME_RE = re.compile(r'string\s+m_Name\s*=\s*"([^"]*)"')
_STRING_FIELD_RE = re.compile(r'string\s+{field}\s*=\s*"([^"]*)"')
_PPTR_RE = re.compile(r"int\s+m_FileID\s*=\s*(-?\d+)\s+SInt64\s+m_PathID\s*=\s*(-?\d+)")
_TEXTURE_SLOT_RE = re.compile(
    r'string\s+first\s*=\s*"([^"]+)"'
    r"(?:(?!\n\s*string\s+first\s*=).)*?"
    r"PPtr<Texture>\s+m_Texture\s+"
    r"int\s+m_FileID\s*=\s*(-?\d+)\s+"
    r"SInt64\s+m_PathID\s*=\s*(-?\d+)",
    re.DOTALL,
)
_SHADER_PROPERTY_RE = re.compile(
    r"SerializedProperty\s+data\s+"
    r'string\s+m_Name\s*=\s*"([^"]*)"'
    r".*?"
    r"(?=\n\s+\[\d+\]\s*\n\s+SerializedProperty\s+data|\n\s+vector\s+m_SubShaders|\Z)",
    re.DOTALL,
)
_SHADER_NAME_RE = re.compile(r'string\s+m_Name\s*=\s*"([^"]*)"')
_INT_FIELD_RE = re.compile(r"int\s+{field}\s*=\s*(-?\d+)")
_UINT_FIELD_RE = re.compile(r"unsigned\s+int\s+{field}\s*=\s*(\d+)")
_FLOAT_DEF_RE = re.compile(r"float\s+m_DefValue\[(\d+)\]\s*=\s*([-+0-9.Ee]+)")
_CONTAINER_RE = re.compile(
    r'string\s+first\s*=\s*"([^"]+)"'
    r"(?:(?!\n\s*string\s+first\s*=).)*?"
    r"PPtr<Object>\s+asset\s+"
    r"int\s+m_FileID\s*=\s*(-?\d+)\s+"
    r"SInt64\s+m_PathID\s*=\s*(-?\d+)",
    re.DOTALL,
)


@dataclass(frozen=True)
class UnityObjectRef:
    file_id: int = 0
    path_id: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass
class MaterialGraphTextureSlot:
    property_name: str
    texture_ref: UnityObjectRef = field(default_factory=UnityObjectRef)
    texture_name: str = ""
    texture_type: str = ""
    texture_container: str = ""
    texture_source_path: str = ""
    resolved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MaterialGraphShaderProperty:
    name: str
    description: str = ""
    property_type: int = 0
    flags: int = 0
    default_values: list[float] = field(default_factory=list)
    default_texture: str = ""
    texture_dimension: int = 0

    @property
    def is_texture(self) -> bool:
        return self.property_type == 4

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MaterialGraphShader:
    name: str = ""
    file_name: str = ""
    source_path: str = ""
    properties: list[MaterialGraphShaderProperty] = field(default_factory=list)

    @property
    def texture_properties(self) -> list[MaterialGraphShaderProperty]:
        return [prop for prop in self.properties if prop.is_texture]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MaterialGraphMaterial:
    material_ref: UnityObjectRef = field(default_factory=UnityObjectRef)
    name: str = ""
    file_name: str = ""
    source_path: str = ""
    container: str = ""
    shader_ref: UnityObjectRef = field(default_factory=UnityObjectRef)
    shader_name: str = ""
    shader_source_path: str = ""
    shader_properties: list[MaterialGraphShaderProperty] = field(default_factory=list)
    shader_keywords: str = ""
    texture_slots: list[MaterialGraphTextureSlot] = field(default_factory=list)
    resolved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MaterialGraphRenderer:
    renderer_path_id: int
    renderer_file_name: str = ""
    source_path: str = ""
    game_object_ref: UnityObjectRef = field(default_factory=UnityObjectRef)
    game_object_name: str = ""
    mesh_ref: UnityObjectRef = field(default_factory=UnityObjectRef)
    mesh_name: str = ""
    mesh_type: str = ""
    mesh_container: str = ""
    mesh_source_path: str = ""
    root_bone_path_id: int = 0
    root_bone_name: str = ""
    bone_count: int = 0
    materials: list[MaterialGraphMaterial] = field(default_factory=list)
    unresolved_material_refs: list[UnityObjectRef] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewMaterialGraph:
    schema: str = "onion-koi-preview-material-graph-v1"
    source_roots: list[str] = field(default_factory=list)
    asset_index_sources: list[str] = field(default_factory=list)
    renderer_count: int = 0
    material_file_count: int = 0
    texture_file_count: int = 0
    shader_file_count: int = 0
    linked_material_count: int = 0
    unresolved_material_count: int = 0
    linked_texture_slot_count: int = 0
    unresolved_texture_slot_count: int = 0
    renderers: list[MaterialGraphRenderer] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewMaterialGraphIndex:
    graph: PreviewMaterialGraph
    renderers_by_path_id: dict[int, MaterialGraphRenderer] = field(default_factory=dict)
    renderers_by_mesh_path_id: dict[int, list[MaterialGraphRenderer]] = field(default_factory=dict)
    materials_by_path_id: dict[int, list[MaterialGraphMaterial]] = field(default_factory=dict)

    @classmethod
    def from_graph(cls, graph: PreviewMaterialGraph) -> "PreviewMaterialGraphIndex":
        index = cls(graph=graph)
        for renderer in graph.renderers:
            if renderer.renderer_path_id:
                index.renderers_by_path_id[renderer.renderer_path_id] = renderer
            if renderer.mesh_ref.path_id:
                index.renderers_by_mesh_path_id.setdefault(renderer.mesh_ref.path_id, []).append(renderer)
            for material in renderer.materials:
                if material.material_ref.path_id:
                    index.materials_by_path_id.setdefault(material.material_ref.path_id, []).append(material)
        return index

    def find_renderer(
        self,
        *,
        renderer_path_id: int | str | None = None,
        mesh_path_id: int | str | None = None,
        mesh_name: str = "",
    ) -> MaterialGraphRenderer | None:
        renderer_id = _safe_int(renderer_path_id)
        if renderer_id:
            renderer = self.renderers_by_path_id.get(renderer_id)
            if renderer is not None:
                return renderer
        mesh_id = _safe_int(mesh_path_id)
        if mesh_id:
            rows = self.renderers_by_mesh_path_id.get(mesh_id) or []
            if rows:
                return rows[0]
        mesh_key = _norm(mesh_name)
        if mesh_key:
            for renderer in self.graph.renderers:
                if _norm(renderer.mesh_name) == mesh_key:
                    return renderer
        return None

    def find_material(self, material_path_id: int | str | None) -> MaterialGraphMaterial | None:
        path_id = _safe_int(material_path_id)
        rows = self.materials_by_path_id.get(path_id) if path_id else None
        return rows[0] if rows else None


@dataclass
class _ContainerAsset:
    ref: UnityObjectRef
    container: str = ""
    name: str = ""
    type_hint: str = ""
    source_path: str = ""


def build_preview_material_graph(
    dump_root: str | Path | Iterable[str | Path],
    *,
    chara_asset_index_path: str | Path | Sequence[str | Path] | None = None,
    shader_dump_root: str | Path | Iterable[str | Path] | None = None,
) -> PreviewMaterialGraph:
    roots = _discover_dump_roots(dump_root)
    graph = PreviewMaterialGraph(source_roots=[str(path) for path in roots])
    if not roots:
        graph.warnings.append("No Unity dump roots were found.")
        return graph

    asset_index = _load_chara_asset_indexes(chara_asset_index_path)
    if asset_index.by_path_id and str(asset_index.source_path) != ".":
        graph.asset_index_sources = [part for part in str(asset_index.source_path).split(";") if part]
    containers = _load_container_assets(roots)
    shaders_by_name, shader_file_count = _load_shaders(roots, shader_dump_root)
    materials_by_name, materials_by_path_id, material_file_count = _load_materials(
        roots,
        containers,
        asset_index,
        shaders_by_name,
    )
    texture_file_count = sum(_file_count(root / "Texture2D") for root in roots)
    graph.material_file_count = material_file_count
    graph.texture_file_count = texture_file_count
    graph.shader_file_count = shader_file_count

    renderer_roots = [root for root in roots if (root / "SkinnedMeshRenderer").is_dir()]
    if not renderer_roots:
        graph.warnings.append("No SkinnedMeshRenderer directories were found.")
        return graph

    for root in renderer_roots:
        transform_index = load_unity_dump_index(root)
        for path in sorted((root / "SkinnedMeshRenderer").glob("*.txt"), key=lambda item: item.name.lower()):
            try:
                renderer = parse_skinned_mesh_renderer_file(path)
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                graph.warnings.append(f"Failed to parse renderer {path}: {exc}")
                continue
            game_object = transform_index.game_objects.get(renderer.game_object_path_id)
            mesh_ref = _first_ref_after(text, "PPtr<Mesh> m_Mesh")
            row = MaterialGraphRenderer(
                renderer_path_id=renderer.path_id,
                renderer_file_name=path.name,
                source_path=str(path),
                game_object_ref=_first_ref_after(text, "PPtr<GameObject> m_GameObject"),
                game_object_name=game_object.name if game_object else "",
                mesh_ref=mesh_ref,
                root_bone_path_id=renderer.root_bone_path_id,
                root_bone_name=transform_index.name_for_transform(renderer.root_bone_path_id),
                bone_count=len(renderer.bone_path_ids),
            )
            _apply_asset_info(row, mesh_ref, asset_index, containers)
            for material_ref in _refs_in_block(text, "vector m_Materials"):
                material = _resolve_material(material_ref, materials_by_path_id, materials_by_name, containers)
                if material.resolved:
                    graph.linked_material_count += 1
                else:
                    row.unresolved_material_refs.append(material_ref)
                    graph.unresolved_material_count += 1
                for slot in material.texture_slots:
                    if slot.resolved:
                        graph.linked_texture_slot_count += 1
                    elif slot.texture_ref.path_id:
                        graph.unresolved_texture_slot_count += 1
                row.materials.append(material)
            graph.renderers.append(row)

    graph.renderer_count = len(graph.renderers)
    return graph


def preview_material_graph_to_json(graph: PreviewMaterialGraph) -> str:
    return json.dumps(graph.to_dict(), ensure_ascii=False, indent=2)


def preview_material_graph_from_dict(data: dict[str, Any]) -> PreviewMaterialGraph:
    graph = PreviewMaterialGraph(
        schema=str(data.get("schema") or "onion-koi-preview-material-graph-v1"),
        source_roots=[str(item) for item in data.get("source_roots") or []],
        asset_index_sources=[str(item) for item in data.get("asset_index_sources") or []],
        renderer_count=_safe_int(data.get("renderer_count")),
        material_file_count=_safe_int(data.get("material_file_count")),
        texture_file_count=_safe_int(data.get("texture_file_count")),
        shader_file_count=_safe_int(data.get("shader_file_count")),
        linked_material_count=_safe_int(data.get("linked_material_count")),
        unresolved_material_count=_safe_int(data.get("unresolved_material_count")),
        linked_texture_slot_count=_safe_int(data.get("linked_texture_slot_count")),
        unresolved_texture_slot_count=_safe_int(data.get("unresolved_texture_slot_count")),
        warnings=[str(item) for item in data.get("warnings") or []],
    )
    graph.renderers = [_renderer_from_dict(item) for item in data.get("renderers") or [] if isinstance(item, dict)]
    if not graph.renderer_count:
        graph.renderer_count = len(graph.renderers)
    return graph


def load_preview_material_graph(path: str | Path) -> PreviewMaterialGraph:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Preview material graph must be a JSON object: {path}")
    return preview_material_graph_from_dict(data)


def load_preview_material_graph_index(path: str | Path) -> PreviewMaterialGraphIndex:
    return PreviewMaterialGraphIndex.from_graph(load_preview_material_graph(path))


def preview_material_graph_to_text(graph: PreviewMaterialGraph, *, max_renderers: int = 80) -> str:
    lines = [
        "# Preview Material Graph",
        "",
        f"Roots: {len(graph.source_roots)}",
        f"Renderers: {graph.renderer_count}",
        f"Material files: {graph.material_file_count}",
        f"Texture files: {graph.texture_file_count}",
        f"Shader files: {graph.shader_file_count}",
        f"Linked materials: {graph.linked_material_count}",
        f"Unresolved materials: {graph.unresolved_material_count}",
        f"Linked texture slots: {graph.linked_texture_slot_count}",
        f"Unresolved texture slots: {graph.unresolved_texture_slot_count}",
        "",
        "## Renderers",
    ]
    for renderer in graph.renderers[:max_renderers]:
        mesh = renderer.mesh_name or str(renderer.mesh_ref.path_id or "")
        title = renderer.game_object_name or renderer.renderer_file_name or str(renderer.renderer_path_id)
        lines.append(f"### {title}")
        lines.append(f"- Renderer: {renderer.renderer_file_name} | PathID={renderer.renderer_path_id}")
        lines.append(f"- Mesh: {mesh} | PathID={renderer.mesh_ref.path_id}")
        lines.append(f"- Root bone: {renderer.root_bone_name or renderer.root_bone_path_id} | bones={renderer.bone_count}")
        if not renderer.materials:
            lines.append("- Materials: none")
            continue
        lines.append("- Materials:")
        for material in renderer.materials:
            mat_name = material.name or str(material.material_ref.path_id or "")
            status = "ok" if material.resolved else "unresolved"
            lines.append(f"  - [{status}] {mat_name} | PathID={material.material_ref.path_id}")
            if material.shader_name:
                texture_prop_count = sum(1 for prop in material.shader_properties if prop.is_texture)
                lines.append(
                    f"    - Shader: {material.shader_name} | texture slots={texture_prop_count}"
                )
            for slot in material.texture_slots[:8]:
                tex_name = slot.texture_name or str(slot.texture_ref.path_id or "")
                tex_status = "ok" if slot.resolved else "unresolved"
                lines.append(f"    - [{tex_status}] {slot.property_name}: {tex_name} | PathID={slot.texture_ref.path_id}")
    if len(graph.renderers) > max_renderers:
        lines.append(f"... {len(graph.renderers) - max_renderers} more renderers omitted.")
    if graph.warnings:
        lines.append("")
        lines.append("## Warnings")
        lines.extend(f"- {item}" for item in graph.warnings)
    return "\n".join(lines) + "\n"


def save_preview_material_graph(graph: PreviewMaterialGraph, output: str | Path) -> Path:
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".md":
        target.write_text(preview_material_graph_to_text(graph), encoding="utf-8")
        target.with_suffix(".json").write_text(preview_material_graph_to_json(graph), encoding="utf-8")
    else:
        target.write_text(preview_material_graph_to_json(graph), encoding="utf-8")
        target.with_suffix(".md").write_text(preview_material_graph_to_text(graph), encoding="utf-8")
    return target


def _renderer_from_dict(data: dict[str, Any]) -> MaterialGraphRenderer:
    renderer = MaterialGraphRenderer(
        renderer_path_id=_safe_int(data.get("renderer_path_id")),
        renderer_file_name=str(data.get("renderer_file_name") or ""),
        source_path=str(data.get("source_path") or ""),
        game_object_ref=_ref_from_dict(data.get("game_object_ref")),
        game_object_name=str(data.get("game_object_name") or ""),
        mesh_ref=_ref_from_dict(data.get("mesh_ref")),
        mesh_name=str(data.get("mesh_name") or ""),
        mesh_type=str(data.get("mesh_type") or ""),
        mesh_container=str(data.get("mesh_container") or ""),
        mesh_source_path=str(data.get("mesh_source_path") or ""),
        root_bone_path_id=_safe_int(data.get("root_bone_path_id")),
        root_bone_name=str(data.get("root_bone_name") or ""),
        bone_count=_safe_int(data.get("bone_count")),
        materials=[_material_from_dict(item) for item in data.get("materials") or [] if isinstance(item, dict)],
        unresolved_material_refs=[
            _ref_from_dict(item)
            for item in data.get("unresolved_material_refs") or []
            if isinstance(item, dict)
        ],
    )
    return renderer


def _material_from_dict(data: dict[str, Any]) -> MaterialGraphMaterial:
    return MaterialGraphMaterial(
        material_ref=_ref_from_dict(data.get("material_ref")),
        name=str(data.get("name") or ""),
        file_name=str(data.get("file_name") or ""),
        source_path=str(data.get("source_path") or ""),
        container=str(data.get("container") or ""),
        shader_ref=_ref_from_dict(data.get("shader_ref")),
        shader_name=str(data.get("shader_name") or ""),
        shader_source_path=str(data.get("shader_source_path") or ""),
        shader_properties=[
            _shader_property_from_dict(item)
            for item in data.get("shader_properties") or []
            if isinstance(item, dict)
        ],
        shader_keywords=str(data.get("shader_keywords") or ""),
        texture_slots=[
            _texture_slot_from_dict(item)
            for item in data.get("texture_slots") or []
            if isinstance(item, dict)
        ],
        resolved=bool(data.get("resolved")),
    )


def _texture_slot_from_dict(data: dict[str, Any]) -> MaterialGraphTextureSlot:
    return MaterialGraphTextureSlot(
        property_name=str(data.get("property_name") or ""),
        texture_ref=_ref_from_dict(data.get("texture_ref")),
        texture_name=str(data.get("texture_name") or ""),
        texture_type=str(data.get("texture_type") or ""),
        texture_container=str(data.get("texture_container") or ""),
        texture_source_path=str(data.get("texture_source_path") or ""),
        resolved=bool(data.get("resolved")),
    )


def _shader_property_from_dict(data: dict[str, Any]) -> MaterialGraphShaderProperty:
    default_values = []
    for value in data.get("default_values") or []:
        try:
            default_values.append(float(value))
        except Exception:
            pass
    return MaterialGraphShaderProperty(
        name=str(data.get("name") or ""),
        description=str(data.get("description") or ""),
        property_type=_safe_int(data.get("property_type")),
        flags=_safe_int(data.get("flags")),
        default_values=default_values,
        default_texture=str(data.get("default_texture") or ""),
        texture_dimension=_safe_int(data.get("texture_dimension")),
    )


def _ref_from_dict(data: Any) -> UnityObjectRef:
    if not isinstance(data, dict):
        return UnityObjectRef()
    return UnityObjectRef(_safe_int(data.get("file_id")), _safe_int(data.get("path_id")))


def _discover_dump_roots(value: str | Path | Iterable[str | Path]) -> list[Path]:
    raw_roots = [Path(value)] if isinstance(value, (str, Path)) else [Path(item) for item in value]
    found: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path.resolve()).lower() if path.exists() else str(path).lower()
        if path.exists() and path.is_dir() and key not in seen:
            found.append(path)
            seen.add(key)

    for root in raw_roots:
        if _looks_like_dump_root(root):
            add(root)
            for sibling in sorted(root.parent.glob("* dump"), key=lambda item: item.name.lower()):
                if _looks_like_dump_root(sibling):
                    add(sibling)
            continue
        if root.exists() and root.is_dir():
            for child in sorted(root.glob("* dump"), key=lambda item: item.name.lower()):
                if _looks_like_dump_root(child):
                    add(child)
    return found


def _looks_like_dump_root(path: Path) -> bool:
    return path.exists() and path.is_dir() and any(
        (path / name).is_dir()
        for name in ("SkinnedMeshRenderer", "Mesh", "Material", "Texture2D", "AssetBundle")
    )


def _load_materials(
    roots: list[Path],
    containers: dict[int, _ContainerAsset],
    asset_index: CharaAssetIndex,
    shaders_by_name: dict[str, MaterialGraphShader],
) -> tuple[dict[str, MaterialGraphMaterial], dict[int, MaterialGraphMaterial], int]:
    by_name: dict[str, MaterialGraphMaterial] = {}
    by_path_id: dict[int, MaterialGraphMaterial] = {}
    count = 0
    for root in roots:
        material_dir = root / "Material"
        if not material_dir.is_dir():
            continue
        for path in sorted(material_dir.glob("*.txt"), key=lambda item: item.name.lower()):
            count += 1
            try:
                material = _parse_material_file(path, containers, asset_index, shaders_by_name)
            except Exception:
                continue
            if material.name:
                by_name[_norm(material.name)] = material
            if material.material_ref.path_id:
                by_path_id[material.material_ref.path_id] = material
    return by_name, by_path_id, count


def _load_shaders(
    roots: list[Path],
    shader_dump_root: str | Path | Iterable[str | Path] | None,
) -> tuple[dict[str, MaterialGraphShader], int]:
    shader_dirs: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        if path.is_file():
            path = path.parent
        if not path.exists() or not path.is_dir():
            return
        shader_dir = path if path.name.lower() == "shader" else path / "Shader"
        if not shader_dir.is_dir():
            return
        key = str(shader_dir.resolve()).lower()
        if key not in seen:
            seen.add(key)
            shader_dirs.append(shader_dir)

    for root in roots:
        add(root)
    if shader_dump_root is not None:
        raw = [Path(shader_dump_root)] if isinstance(shader_dump_root, (str, Path)) else [Path(item) for item in shader_dump_root]
        for path in raw:
            add(path)

    by_name: dict[str, MaterialGraphShader] = {}
    count = 0
    for shader_dir in shader_dirs:
        for path in sorted(shader_dir.glob("*.txt"), key=lambda item: item.name.lower()):
            count += 1
            try:
                shader = _parse_shader_file(path)
            except Exception:
                continue
            for alias in _shader_aliases(shader):
                by_name.setdefault(alias, shader)
    return by_name, count


def _load_chara_asset_indexes(paths: str | Path | Sequence[str | Path] | None) -> CharaAssetIndex:
    if paths is None:
        return CharaAssetIndex(Path(""))
    path_list = [Path(paths)] if isinstance(paths, (str, Path)) else [Path(item) for item in paths if str(item or "")]
    if not path_list:
        return CharaAssetIndex(Path(""))
    merged: dict[int, CharaAssetInfo] = {}
    used: list[str] = []
    for path in path_list:
        index = load_chara_asset_index(path)
        if index.by_path_id:
            used.append(str(path))
        for path_id, item in index.by_path_id.items():
            existing = merged.get(path_id)
            merged[path_id] = _prefer_asset_info(existing, item)
    return CharaAssetIndex(source_path=Path(";".join(used)), by_path_id=merged)


def _prefer_asset_info(left: CharaAssetInfo | None, right: CharaAssetInfo) -> CharaAssetInfo:
    if left is None:
        return right
    left_score = _asset_info_score(left)
    right_score = _asset_info_score(right)
    return right if right_score > left_score else left


def _asset_info_score(item: CharaAssetInfo) -> int:
    values = [
        item.name,
        item.type,
        item.type_id,
        item.container,
        item.package_name,
        item.main_data_hint,
        item.prefab_name,
        item.source,
    ]
    return sum(1 for value in values if value)


def _parse_material_file(
    path: Path,
    containers: dict[int, _ContainerAsset],
    asset_index: CharaAssetIndex,
    shaders_by_name: dict[str, MaterialGraphShader],
) -> MaterialGraphMaterial:
    text = path.read_text(encoding="utf-8", errors="replace")
    path_id = parse_dump_object_id(path)
    shader_ref = _first_ref_after(text, "PPtr<Shader> m_Shader")
    shader_asset = asset_index.get(shader_ref.path_id)
    shader_name = shader_asset.name if shader_asset else ""
    shader = shaders_by_name.get(_norm(shader_name)) if shader_name else None
    material = MaterialGraphMaterial(
        material_ref=UnityObjectRef(0, path_id),
        name=_string_field(text, "m_Name") or path.stem,
        file_name=path.name,
        source_path=str(path),
        shader_ref=shader_ref,
        shader_name=shader_name or (shader.name if shader else ""),
        shader_source_path=shader.source_path if shader else "",
        shader_properties=list(shader.properties) if shader else [],
        shader_keywords=_string_field(text, "m_ShaderKeywords"),
        resolved=True,
    )
    if path_id and path_id in containers:
        material.container = containers[path_id].container
    for prop_name, file_id, tex_path_id in _TEXTURE_SLOT_RE.findall(text):
        ref = UnityObjectRef(_safe_int(file_id), _safe_int(tex_path_id))
        material.texture_slots.append(_texture_slot(prop_name, ref, containers, asset_index))
    return material


def _parse_shader_file(path: Path) -> MaterialGraphShader:
    text = path.read_text(encoding="utf-8", errors="replace")
    names = [name for name in _SHADER_NAME_RE.findall(text) if name and not name.startswith("_")]
    shader_name = next((name for name in reversed(names) if "/" in name), "")
    if not shader_name:
        shader_name = names[-1] if names else _shader_name_from_file(path)
    shader = MaterialGraphShader(
        name=shader_name,
        file_name=path.name,
        source_path=str(path),
    )
    props_block = extract_indented_block(text, "vector m_Props")
    for match in _SHADER_PROPERTY_RE.finditer(props_block):
        block = match.group(0)
        shader.properties.append(
            MaterialGraphShaderProperty(
                name=match.group(1),
                description=_string_field(block, "m_Description"),
                property_type=_int_field(block, "m_Type"),
                flags=_uint_field(block, "m_Flags"),
                default_values=_default_values(block),
                default_texture=_string_field(block, "m_DefaultName"),
                texture_dimension=_int_field(block, "m_TexDim"),
            )
        )
    return shader


def _texture_slot(
    property_name: str,
    ref: UnityObjectRef,
    containers: dict[int, _ContainerAsset],
    asset_index: CharaAssetIndex,
) -> MaterialGraphTextureSlot:
    asset = asset_index.get(ref.path_id)
    container = containers.get(ref.path_id)
    name = _first_text(
        asset.name if asset else "",
        container.name if container else "",
    )
    type_name = _first_text(
        asset.type if asset else "",
        container.type_hint if container else "",
    )
    container_text = _first_text(
        asset.container if asset else "",
        container.container if container else "",
    )
    return MaterialGraphTextureSlot(
        property_name=property_name,
        texture_ref=ref,
        texture_name=name,
        texture_type=type_name,
        texture_container=container_text,
        texture_source_path=asset.source if asset else (container.source_path if container else ""),
        resolved=bool(name or container_text),
    )


def _resolve_material(
    ref: UnityObjectRef,
    by_path_id: dict[int, MaterialGraphMaterial],
    by_name: dict[str, MaterialGraphMaterial],
    containers: dict[int, _ContainerAsset],
) -> MaterialGraphMaterial:
    material = by_path_id.get(ref.path_id)
    if material:
        return _clone_material_with_ref(material, ref)
    container = containers.get(ref.path_id)
    if container:
        by_container_name = by_name.get(_norm(container.name))
        if by_container_name:
            resolved = _clone_material_with_ref(by_container_name, ref)
            resolved.container = container.container or resolved.container
            return resolved
        return MaterialGraphMaterial(
            material_ref=ref,
            name=container.name,
            container=container.container,
            source_path=container.source_path,
            resolved=True,
        )
    return MaterialGraphMaterial(material_ref=ref, resolved=False)


def _clone_material_with_ref(material: MaterialGraphMaterial, ref: UnityObjectRef) -> MaterialGraphMaterial:
    return MaterialGraphMaterial(
        material_ref=ref,
        name=material.name,
        file_name=material.file_name,
        source_path=material.source_path,
        container=material.container,
        shader_ref=material.shader_ref,
        shader_name=material.shader_name,
        shader_source_path=material.shader_source_path,
        shader_properties=list(material.shader_properties),
        shader_keywords=material.shader_keywords,
        texture_slots=list(material.texture_slots),
        resolved=material.resolved,
    )


def _apply_asset_info(
    row: MaterialGraphRenderer,
    mesh_ref: UnityObjectRef,
    asset_index: CharaAssetIndex,
    containers: dict[int, _ContainerAsset],
) -> None:
    asset = asset_index.get(mesh_ref.path_id)
    container = containers.get(mesh_ref.path_id)
    row.mesh_name = _first_text(asset.name if asset else "", container.name if container else "")
    row.mesh_type = _first_text(asset.type if asset else "", container.type_hint if container else "")
    row.mesh_container = _first_text(asset.container if asset else "", container.container if container else "")
    row.mesh_source_path = asset.source if asset else (container.source_path if container else "")


def _load_container_assets(roots: list[Path]) -> dict[int, _ContainerAsset]:
    out: dict[int, _ContainerAsset] = {}
    for root in roots:
        bundle_dir = root / "AssetBundle"
        if not bundle_dir.is_dir():
            continue
        for path in sorted(bundle_dir.glob("*.txt"), key=lambda item: item.name.lower()):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            for container_path, file_id, path_id in _CONTAINER_RE.findall(text):
                ref = UnityObjectRef(_safe_int(file_id), _safe_int(path_id))
                if not ref.path_id:
                    continue
                out.setdefault(
                    ref.path_id,
                    _ContainerAsset(
                        ref=ref,
                        container=container_path,
                        name=Path(container_path).stem,
                        type_hint=_type_hint_from_container(container_path),
                        source_path=str(path),
                    ),
                )
    return out


def _refs_in_block(text: str, marker: str) -> list[UnityObjectRef]:
    block = extract_indented_block(text, marker)
    return [UnityObjectRef(_safe_int(file_id), _safe_int(path_id)) for file_id, path_id in _PPTR_RE.findall(block)]


def _first_ref_after(text: str, marker: str) -> UnityObjectRef:
    refs = _refs_in_block(text, marker)
    return refs[0] if refs else UnityObjectRef()


def _string_field(text: str, field_name: str) -> str:
    pattern = re.compile(_STRING_FIELD_RE.pattern.format(field=re.escape(field_name)))
    match = pattern.search(text)
    return match.group(1) if match else ""


def _int_field(text: str, field_name: str) -> int:
    pattern = re.compile(_INT_FIELD_RE.pattern.format(field=re.escape(field_name)))
    match = pattern.search(text)
    return _safe_int(match.group(1)) if match else 0


def _uint_field(text: str, field_name: str) -> int:
    pattern = re.compile(_UINT_FIELD_RE.pattern.format(field=re.escape(field_name)))
    match = pattern.search(text)
    return _safe_int(match.group(1)) if match else 0


def _default_values(text: str) -> list[float]:
    values = [0.0, 0.0, 0.0, 0.0]
    found = False
    for index_text, value_text in _FLOAT_DEF_RE.findall(text):
        index = _safe_int(index_text)
        if 0 <= index < len(values):
            try:
                values[index] = float(value_text)
                found = True
            except ValueError:
                pass
    return values if found else []


def _shader_aliases(shader: MaterialGraphShader) -> set[str]:
    aliases = {
        _norm(shader.name),
        _norm(_shader_name_from_file(Path(shader.file_name))),
        _norm(Path(shader.file_name).stem),
    }
    if shader.name.startswith("Shader Forge/"):
        aliases.add(_norm(shader.name.replace("/", "_")))
    return {alias for alias in aliases if alias}


def _shader_name_from_file(path: Path) -> str:
    stem = re.sub(r"\s+#-?\d+$", "", path.stem)
    return stem.replace("_", "/") if stem.startswith("Shader Forge_") else stem


def _type_hint_from_container(container_path: str) -> str:
    suffix = Path(container_path).suffix.lower()
    if suffix == ".mat":
        return "Material"
    if suffix in {".png", ".tex", ".tga", ".jpg", ".jpeg", ".webp"}:
        return "Texture2D"
    if suffix in {".mesh", ".obj"}:
        return "Mesh"
    return ""


def _file_count(path: Path) -> int:
    return len([item for item in path.glob("*.txt") if item.is_file()]) if path.is_dir() else 0


def _first_text(*values: str) -> str:
    for value in values:
        if value:
            return str(value)
    return ""


def _norm(value: Any) -> str:
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())


def _safe_int(value: Any) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0
