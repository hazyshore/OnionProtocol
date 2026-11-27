from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, replace
from math import cos, radians, sin
from pathlib import Path
from typing import Iterable, Sequence

from .scene import PreviewScene, PreviewSceneMesh


@dataclass(frozen=True)
class PreviewSourceRef:
    type_name: str = ""
    path_id: str = ""
    object_name: str = ""
    source_path: str = ""
    bundle_path: str = ""


@dataclass
class PreviewTransformData:
    local_position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    local_rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    local_scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    bounds_min: tuple[float, float, float] = (0.0, 0.0, 0.0)
    bounds_max: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class PreviewNode:
    id: str
    name: str
    role: str = "node"
    parent_id: str = ""
    children: list[str] = field(default_factory=list)
    renderer_ids: list[str] = field(default_factory=list)
    transform: PreviewTransformData = field(default_factory=PreviewTransformData)
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)


@dataclass
class PreviewTextureAsset:
    id: str
    name: str
    path: str = ""
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)


@dataclass
class PreviewMaterialAsset:
    id: str
    name: str
    color: tuple[float, float, float, float] = (0.54, 0.70, 0.98, 1.0)
    diffuse_color: tuple[float, float, float] | None = None
    texture_ids: list[str] = field(default_factory=list)
    mtllib: str = ""
    shader_info: dict = field(default_factory=dict)
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)


@dataclass
class PreviewMeshAsset:
    id: str
    name: str
    scene_mesh_index: int = -1
    vertex_count: int = 0
    triangle_count: int = 0
    source_path: str = ""
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)


@dataclass
class PreviewRendererComponent:
    id: str
    node_id: str
    mesh_id: str
    material_ids: list[str] = field(default_factory=list)
    renderer_type: str = "MeshRenderer"
    enabled: bool = True
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)


@dataclass
class PreviewDocumentSelection:
    document: "PreviewDocument"
    node_id: str = ""
    renderer_id: str = ""
    mesh_id: str = ""
    material_id: str = ""
    texture_id: str = ""
    scene_mesh: PreviewSceneMesh | None = None

    @property
    def node(self) -> PreviewNode | None:
        return self.document.nodes.get(self.node_id) if self.node_id else None

    @property
    def renderer(self) -> PreviewRendererComponent | None:
        return self.document.renderers.get(self.renderer_id) if self.renderer_id else None

    @property
    def mesh(self) -> PreviewMeshAsset | None:
        return self.document.meshes.get(self.mesh_id) if self.mesh_id else None

    @property
    def material(self) -> PreviewMaterialAsset | None:
        return self.document.materials.get(self.material_id) if self.material_id else None

    @property
    def texture(self) -> PreviewTextureAsset | None:
        return self.document.textures.get(self.texture_id) if self.texture_id else None


@dataclass
class PreviewDocument:
    title: str = "Preview Document"
    scene: PreviewScene | None = None
    root_ids: list[str] = field(default_factory=list)
    nodes: dict[str, PreviewNode] = field(default_factory=dict)
    meshes: dict[str, PreviewMeshAsset] = field(default_factory=dict)
    materials: dict[str, PreviewMaterialAsset] = field(default_factory=dict)
    textures: dict[str, PreviewTextureAsset] = field(default_factory=dict)
    renderers: dict[str, PreviewRendererComponent] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    dirty: bool = False
    revision: int = 0

    @property
    def mesh_count(self) -> int:
        return len(self.meshes)

    @property
    def material_count(self) -> int:
        return len(self.materials)

    @property
    def texture_count(self) -> int:
        return len(self.textures)

    @property
    def renderer_count(self) -> int:
        return len(self.renderers)

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    @property
    def vertex_count(self) -> int:
        return sum(mesh.vertex_count for mesh in self.meshes.values())

    @property
    def triangle_count(self) -> int:
        return sum(mesh.triangle_count for mesh in self.meshes.values())

    def scene_mesh_for_asset(self, mesh_id: str) -> PreviewSceneMesh | None:
        mesh = self.meshes.get(mesh_id)
        if not mesh or not self.scene:
            return None
        if 0 <= mesh.scene_mesh_index < len(self.scene.meshes):
            return self.scene.meshes[mesh.scene_mesh_index]
        return None

    def renderer_for_node(self, node_id: str) -> PreviewRendererComponent | None:
        node = self.nodes.get(node_id)
        if not node or not node.renderer_ids:
            return None
        return self.renderers.get(node.renderer_ids[0])

    def mark_dirty(self) -> None:
        self.dirty = True
        self.revision += 1

    def set_renderer_enabled(self, renderer_id: str, enabled: bool) -> bool:
        renderer = self.renderers.get(renderer_id)
        if renderer is None:
            return False
        value = bool(enabled)
        if renderer.enabled == value:
            return False
        renderer.enabled = value
        mesh = self.scene_mesh_for_asset(renderer.mesh_id)
        if mesh is not None:
            mesh.visible = value
        self.mark_dirty()
        return True

    def set_material_color(self, material_id: str, color: Sequence[float]) -> bool:
        material = self.materials.get(material_id)
        if material is None:
            return False
        value = _rgba_tuple(color)
        if tuple(material.color) == value:
            return False
        material.color = value
        material.diffuse_color = value[:3]
        for mesh in self.scene_meshes_for_material(material_id):
            mesh.color = value
            mesh.diffuse_color = value[:3]
        self.mark_dirty()
        return True

    def set_texture_path(self, texture_id: str, path: str) -> bool:
        texture = self.textures.get(texture_id)
        if texture is None:
            return False
        value = str(path or "")
        if texture.path == value:
            return False
        texture.path = value
        texture.source_ref = replace(texture.source_ref, source_path=value)
        for material_id, material in self.materials.items():
            if texture_id not in material.texture_ids:
                continue
            for mesh in self.scene_meshes_for_material(material_id):
                mesh.texture_path = value
                mesh.material_texture_path = value
                mesh.material_texture = Path(value).name if value else mesh.material_texture
        self.mark_dirty()
        return True

    def set_material_texture_path(self, material_id: str, path: str) -> bool:
        material = self.materials.get(material_id)
        if material is None:
            return False
        value = str(path or "")
        if material.texture_ids:
            return self.set_texture_path(material.texture_ids[0], value)
        if not value:
            return False
        texture_id = _next_asset_id(self.textures, "texture")
        texture_name = Path(value).name or f"{material.name} Texture"
        self.textures[texture_id] = PreviewTextureAsset(
            id=texture_id,
            name=texture_name,
            path=value,
            source_ref=PreviewSourceRef(type_name="Texture2D", object_name=texture_name, source_path=value),
        )
        material.texture_ids.append(texture_id)
        for mesh in self.scene_meshes_for_material(material_id):
            mesh.texture_path = value
            mesh.material_texture_path = value
            mesh.material_texture = texture_name
        self.mark_dirty()
        return True

    def set_node_transform(
        self,
        node_id: str,
        *,
        position: Sequence[float] | None = None,
        rotation: Sequence[float] | None = None,
        scale: Sequence[float] | None = None,
    ) -> bool:
        node = self.nodes.get(node_id)
        if node is None:
            return False
        old_position = tuple(node.transform.local_position)
        old_rotation = tuple(node.transform.local_rotation)
        old_scale = tuple(node.transform.local_scale)
        new_position = _vec3_tuple(position, old_position)
        new_rotation = _vec3_tuple(rotation, old_rotation)
        new_scale = _vec3_tuple(scale, old_scale, minimum=0.001)
        if old_position == new_position and old_rotation == new_rotation and old_scale == new_scale:
            return False

        for renderer_id in node.renderer_ids:
            renderer = self.renderers.get(renderer_id)
            mesh = self.scene_mesh_for_asset(renderer.mesh_id) if renderer else None
            if mesh is None:
                continue
            _apply_transform_delta(mesh.positions, old_position, new_position, old_rotation, new_rotation, old_scale, new_scale)
            bounds_min, bounds_max = _mesh_bounds(mesh)
            node.transform.bounds_min = bounds_min
            node.transform.bounds_max = bounds_max

        node.transform.local_position = new_position
        node.transform.local_rotation = new_rotation
        node.transform.local_scale = new_scale
        self.mark_dirty()
        return True

    def scene_meshes_for_material(self, material_id: str) -> list[PreviewSceneMesh]:
        meshes: list[PreviewSceneMesh] = []
        for renderer in self.renderers.values():
            if material_id not in renderer.material_ids:
                continue
            mesh = self.scene_mesh_for_asset(renderer.mesh_id)
            if mesh is not None:
                meshes.append(mesh)
        return meshes

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "root_ids": list(self.root_ids),
            "nodes": {key: asdict(value) for key, value in self.nodes.items()},
            "meshes": {key: asdict(value) for key, value in self.meshes.items()},
            "materials": {key: asdict(value) for key, value in self.materials.items()},
            "textures": {key: asdict(value) for key, value in self.textures.items()},
            "renderers": {key: asdict(value) for key, value in self.renderers.items()},
            "warnings": list(self.warnings),
            "dirty": self.dirty,
            "revision": self.revision,
            "stats": {
                "nodes": self.node_count,
                "renderers": self.renderer_count,
                "meshes": self.mesh_count,
                "materials": self.material_count,
                "textures": self.texture_count,
                "vertices": self.vertex_count,
                "triangles": self.triangle_count,
            },
        }


def document_from_scene(scene: PreviewScene | None) -> PreviewDocument:
    document = PreviewDocument(title=getattr(scene, "title", "") or "Preview Document", scene=scene)
    if not scene:
        return document
    document.warnings.extend(scene.warnings)

    root_id = "node:scene"
    root = PreviewNode(
        id=root_id,
        name=document.title,
        role="scene",
        transform=_transform_from_bounds(*scene.bounds()),
    )
    document.nodes[root_id] = root
    document.root_ids.append(root_id)

    role_nodes: dict[str, str] = {}
    material_keys: dict[tuple[str, str, str], str] = {}
    texture_keys: dict[tuple[str, str], str] = {}

    for index, scene_mesh in enumerate(scene.meshes):
        role = infer_mesh_role(scene_mesh)
        role_node_id = role_nodes.get(role)
        if role_node_id is None:
            role_node_id = f"node:role:{_stable_id(role)}"
            role_nodes[role] = role_node_id
            document.nodes[role_node_id] = PreviewNode(
                id=role_node_id,
                name=role,
                role="group",
                parent_id=root_id,
            )
            root.children.append(role_node_id)

        mesh_id = f"mesh:{index}"
        mesh_ref = _source_ref_from_mesh(scene_mesh, "Mesh")
        document.meshes[mesh_id] = PreviewMeshAsset(
            id=mesh_id,
            name=scene_mesh.name or f"Mesh {index + 1}",
            scene_mesh_index=index,
            vertex_count=scene_mesh.vertex_count,
            triangle_count=scene_mesh.triangle_count,
            source_path=scene_mesh.source_path,
            source_ref=mesh_ref,
        )

        texture_ids: list[str] = []
        texture_path = scene_mesh.texture_path or scene_mesh.material_texture_path
        if texture_path or scene_mesh.material_texture:
            tex_key = (scene_mesh.material_texture or Path(texture_path).name, texture_path)
            texture_id = texture_keys.get(tex_key)
            if texture_id is None:
                texture_id = f"texture:{len(texture_keys)}"
                texture_keys[tex_key] = texture_id
                document.textures[texture_id] = PreviewTextureAsset(
                    id=texture_id,
                    name=tex_key[0] or f"Texture {len(texture_keys)}",
                    path=texture_path,
                    source_ref=PreviewSourceRef(type_name="Texture2D", object_name=tex_key[0], source_path=texture_path),
                )
            texture_ids.append(texture_id)

        mat_key = (scene_mesh.material_name, scene_mesh.mtllib, texture_ids[0] if texture_ids else "")
        if not any(mat_key):
            mat_key = (mesh_id, "", "")
        material_id = material_keys.get(mat_key)
        if material_id is None:
            material_id = f"material:{len(material_keys)}"
            material_keys[mat_key] = material_id
            document.materials[material_id] = PreviewMaterialAsset(
                id=material_id,
                name=scene_mesh.material_name or f"Material {len(material_keys)}",
                color=scene_mesh.color,
                diffuse_color=scene_mesh.diffuse_color,
                texture_ids=list(texture_ids),
                mtllib=scene_mesh.mtllib,
                shader_info=dict(scene_mesh.shader_info),
                source_ref=PreviewSourceRef(type_name="Material", object_name=scene_mesh.material_name, source_path=scene_mesh.mtllib),
            )

        node_id = f"node:mesh:{index}"
        renderer_id = f"renderer:{index}"
        bounds_min, bounds_max = _mesh_bounds(scene_mesh)
        node = PreviewNode(
            id=node_id,
            name=scene_mesh.name or f"Mesh {index + 1}",
            role=role,
            parent_id=role_node_id,
            renderer_ids=[renderer_id],
            transform=_transform_from_bounds(bounds_min, bounds_max),
            source_ref=mesh_ref,
        )
        document.nodes[node_id] = node
        document.nodes[role_node_id].children.append(node_id)
        document.renderers[renderer_id] = PreviewRendererComponent(
            id=renderer_id,
            node_id=node_id,
            mesh_id=mesh_id,
            material_ids=[material_id],
            source_ref=mesh_ref,
        )

    return document


def first_scene_mesh(document: PreviewDocument | None) -> PreviewSceneMesh | None:
    if not document:
        return None
    for renderer in document.renderers.values():
        mesh = document.scene_mesh_for_asset(renderer.mesh_id)
        if mesh is not None:
            return mesh
    return None


def infer_mesh_role(mesh: PreviewSceneMesh) -> str:
    value = f"{mesh.name or ''} {mesh.source_path or ''}".lower()
    for role in _ROLE_ORDER:
        if role in value:
            return role
    return "mesh"


def _mesh_bounds(mesh: PreviewSceneMesh) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    positions = mesh.positions or []
    if len(positions) < 3:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    xs = [float(value) for value in positions[0::3]]
    ys = [float(value) for value in positions[1::3]]
    zs = [float(value) for value in positions[2::3]]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _transform_from_bounds(
    bounds_min: Iterable[float],
    bounds_max: Iterable[float],
) -> PreviewTransformData:
    lo = tuple(float(value) for value in bounds_min)
    hi = tuple(float(value) for value in bounds_max)
    center = tuple((lo[index] + hi[index]) / 2.0 for index in range(3))
    return PreviewTransformData(local_position=center, bounds_min=lo, bounds_max=hi)


def _vec3_tuple(values: Sequence[float] | None, fallback: Sequence[float], *, minimum: float | None = None) -> tuple[float, float, float]:
    source = fallback if values is None else values
    result: list[float] = []
    for index in range(3):
        try:
            value = float(source[index])
        except Exception:
            value = float(fallback[index])
        if minimum is not None:
            value = max(float(minimum), value)
        result.append(value)
    return result[0], result[1], result[2]


def _rgba_tuple(values: Sequence[float]) -> tuple[float, float, float, float]:
    fallback = (0.54, 0.70, 0.98, 1.0)
    result: list[float] = []
    for index in range(4):
        try:
            value = float(values[index])
        except Exception:
            value = fallback[index]
        result.append(max(0.0, min(1.0, value)))
    return result[0], result[1], result[2], result[3]


def _apply_transform_delta(
    positions: list[float],
    old_position: tuple[float, float, float],
    new_position: tuple[float, float, float],
    old_rotation: tuple[float, float, float],
    new_rotation: tuple[float, float, float],
    old_scale: tuple[float, float, float],
    new_scale: tuple[float, float, float],
) -> None:
    if len(positions) < 3:
        return
    scale_ratio = tuple(new_scale[index] / old_scale[index] if abs(old_scale[index]) > 1e-6 else new_scale[index] for index in range(3))
    delta_rotation = tuple(new_rotation[index] - old_rotation[index] for index in range(3))
    delta_position = tuple(new_position[index] - old_position[index] for index in range(3))
    for index in range(0, len(positions) - 2, 3):
        x = float(positions[index]) - old_position[0]
        y = float(positions[index + 1]) - old_position[1]
        z = float(positions[index + 2]) - old_position[2]
        x *= scale_ratio[0]
        y *= scale_ratio[1]
        z *= scale_ratio[2]
        x, y, z = _rotate_euler_delta(x, y, z, delta_rotation)
        positions[index] = x + old_position[0] + delta_position[0]
        positions[index + 1] = y + old_position[1] + delta_position[1]
        positions[index + 2] = z + old_position[2] + delta_position[2]


def _rotate_euler_delta(x: float, y: float, z: float, rotation_degrees: tuple[float, float, float]) -> tuple[float, float, float]:
    rx, ry, rz = (radians(value) for value in rotation_degrees)
    if abs(rx) > 1e-9:
        c, s = cos(rx), sin(rx)
        y, z = y * c - z * s, y * s + z * c
    if abs(ry) > 1e-9:
        c, s = cos(ry), sin(ry)
        x, z = x * c + z * s, -x * s + z * c
    if abs(rz) > 1e-9:
        c, s = cos(rz), sin(rz)
        x, y = x * c - y * s, x * s + y * c
    return x, y, z


def _source_ref_from_mesh(mesh: PreviewSceneMesh, type_name: str) -> PreviewSourceRef:
    path_id = _path_id_hint(mesh.source_path, mesh.name)
    return PreviewSourceRef(
        type_name=type_name,
        path_id=path_id,
        object_name=mesh.name,
        source_path=mesh.source_path,
    )


def _path_id_hint(*values: str) -> str:
    for value in values:
        text = str(value or "")
        for pattern in (
            r"#(?P<id>-?\d+)\b",
            r"path[_ -]?id[_ -]?(?P<id>-?\d+)\b",
            r"\bPathID[_ -]?(?P<id>-?\d+)\b",
        ):
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                return match.group("id")
    return ""


def _stable_id(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", value.strip().lower()).strip("_")
    return cleaned or "item"


def _next_asset_id(values: dict[str, object], prefix: str) -> str:
    index = len(values)
    while f"{prefix}:{index}" in values:
        index += 1
    return f"{prefix}:{index}"


_ROLE_ORDER = (
    "body",
    "head",
    "face",
    "eyeline",
    "eyebrow",
    "noseline",
    "hitomi",
    "pupil",
    "eye",
    "hair_front",
    "hair_back",
    "hair_side",
    "hair",
    "clothes_top",
    "clothes_bottom",
    "underwear",
    "legwear",
    "shoes",
    "accessory",
)
