from __future__ import annotations


from app.i18n import tr
import json
import base64
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .obj_preview import ObjMesh, load_obj_mesh


@dataclass
class PreviewSceneMesh:
    name: str
    positions: list[float] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)
    texture_coordinates: list[float] = field(default_factory=list)
    color: tuple[float, float, float, float] = (0.54, 0.70, 0.98, 1.0)
    visible: bool = True
    source_path: str = ""
    mtllib: str = ""
    material_name: str = ""
    material_texture: str = ""
    texture_path: str = ""
    material_texture_path: str = ""
    diffuse_color: tuple[float, float, float] | None = None
    shader_info: dict = field(default_factory=dict)

    @property
    def vertex_count(self) -> int:
        return len(self.positions) // 3

    @property
    def triangle_count(self) -> int:
        return len(self.indices) // 3


@dataclass
class PreviewScene:
    meshes: list[PreviewSceneMesh] = field(default_factory=list)
    title: str = tr("report.previewscene.text_7a9595d884")
    warnings: list[str] = field(default_factory=list)

    @property
    def mesh_count(self) -> int:
        return len(self.meshes)

    @property
    def vertex_count(self) -> int:
        return sum(mesh.vertex_count for mesh in self.meshes)

    @property
    def triangle_count(self) -> int:
        return sum(mesh.triangle_count for mesh in self.meshes)

    def bounds(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for mesh in self.meshes:
            values = mesh.positions
            for i in range(0, len(values), 3):
                try:
                    xs.append(float(values[i]))
                    ys.append(float(values[i + 1]))
                    zs.append(float(values[i + 2]))
                except Exception:
                    continue
        if not xs:
            return (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def center_radius(self) -> tuple[tuple[float, float, float], float]:
        lo, hi = self.bounds()
        cx = (lo[0] + hi[0]) / 2.0
        cy = (lo[1] + hi[1]) / 2.0
        cz = (lo[2] + hi[2]) / 2.0
        radius = max(
            math.sqrt((lo[0] - cx) ** 2 + (lo[1] - cy) ** 2 + (lo[2] - cz) ** 2),
            math.sqrt((hi[0] - cx) ** 2 + (hi[1] - cy) ** 2 + (hi[2] - cz) ** 2),
            1e-6,
        )
        return (cx, cy, cz), radius

    def to_dict(
        self,
        *,
        max_vertices_per_mesh: int = 120_000,
        max_indices_per_mesh: int = 360_000,
    ) -> dict:
        center, radius = self.center_radius()
        meshes = []
        warnings = list(self.warnings)
        for mesh in self.meshes:
            positions = mesh.positions
            indices = mesh.indices
            truncated = False
            if len(positions) // 3 > max_vertices_per_mesh:
                positions = positions[: max_vertices_per_mesh * 3]
                truncated = True
            if len(indices) > max_indices_per_mesh:
                indices = indices[:max_indices_per_mesh]
                truncated = True
            if truncated:
                warnings.append(tr("report.to_dict.text_1efb0ee19d", value1=mesh.name))
            meshes.append(
                {
                    "name": mesh.name,
                    "positions": positions,
                    "indices": indices,
                    "texture_coordinates": mesh.texture_coordinates,
                    "color": list(mesh.color),
                    "visible": bool(getattr(mesh, "visible", True)),
                    "source_path": mesh.source_path,
                    "mtllib": mesh.mtllib,
                    "material_name": mesh.material_name,
                    "material_texture": mesh.material_texture,
                    "texture_path": mesh.texture_path,
                    "material_texture_path": mesh.material_texture_path,
                    "diffuse_color": list(mesh.diffuse_color)
                    if mesh.diffuse_color
                    else None,
                    "shader_info": dict(mesh.shader_info),
                    "vertex_count": mesh.vertex_count,
                    "triangle_count": mesh.triangle_count,
                }
            )
        return {
            "title": self.title,
            "mesh_count": self.mesh_count,
            "vertex_count": self.vertex_count,
            "triangle_count": self.triangle_count,
            "center": list(center),
            "radius": radius,
            "meshes": meshes,
            "warnings": warnings,
        }


def _mesh_color(
    index: int, mesh: ObjMesh | None = None
) -> tuple[float, float, float, float]:
    if mesh and mesh.diffuse_color:
        try:
            r, g, b = mesh.diffuse_color
            return (float(r), float(g), float(b), 1.0)
        except Exception:
            pass
    palette = [
        (0.54, 0.70, 0.98, 1.0),
        (0.65, 0.89, 0.63, 1.0),
        (0.98, 0.89, 0.55, 1.0),
        (0.96, 0.76, 0.91, 1.0),
        (0.58, 0.89, 0.84, 1.0),
        (0.98, 0.70, 0.53, 1.0),
        (0.80, 0.65, 0.97, 1.0),
    ]
    return palette[index % len(palette)]


def _triangulate_faces(mesh: ObjMesh) -> list[int]:
    indices: list[int] = []
    for face in mesh.faces:
        values = list(face.indices)
        if len(values) < 3:
            continue
        first = values[0]
        for i in range(1, len(values) - 1):
            indices.extend([first, values[i], values[i + 1]])
    return indices


def _build_preview_geometry(
    mesh: ObjMesh,
) -> tuple[list[float], list[int], list[float]]:
    positions: list[float] = []
    indices: list[int] = []
    texture_coordinates: list[float] = []
    corner_map: dict[tuple[int, int | None], int] = {}

    def resolve_corner(vertex_index: int, texcoord_index: int | None) -> int:
        key = (
            int(vertex_index),
            int(texcoord_index) if texcoord_index is not None else None,
        )
        cached = corner_map.get(key)
        if cached is not None:
            return cached
        cached = len(positions) // 3
        corner_map[key] = cached
        vx, vy, vz = mesh.vertices[vertex_index]
        positions.extend([float(vx), float(vy), float(vz)])
        if texcoord_index is not None and 0 <= texcoord_index < len(mesh.texcoords):
            u, v = mesh.texcoords[texcoord_index]
            texture_coordinates.extend([float(u), float(v)])
        else:
            texture_coordinates.extend([0.0, 0.0])
        return cached

    for face in mesh.faces:
        vertex_indices = list(face.indices)
        if len(vertex_indices) < 3:
            continue
        texcoord_indices = list(face.texcoord_indices or ())
        for i in range(1, len(vertex_indices) - 1):
            corners = (
                (
                    vertex_indices[0],
                    texcoord_indices[0] if len(texcoord_indices) > 0 else None,
                ),
                (
                    vertex_indices[i],
                    texcoord_indices[i] if len(texcoord_indices) > i else None,
                ),
                (
                    vertex_indices[i + 1],
                    texcoord_indices[i + 1] if len(texcoord_indices) > i + 1 else None,
                ),
            )
            tri = [resolve_corner(v_idx, t_idx) for v_idx, t_idx in corners]
            indices.extend(tri)

    if not indices and mesh.vertex_count >= 3:
        for vertex_index, vertex in enumerate(mesh.vertices):
            positions.extend([float(vertex[0]), float(vertex[1]), float(vertex[2])])
            texture_coordinates.extend([0.0, 0.0])
        indices = list(range(mesh.vertex_count))
    return positions, indices, texture_coordinates


def preview_scene_from_obj_paths(
    paths: Sequence[str | Path], *, title: str = tr("report.preview_scene_from_obj_paths.text_ea91429e49")
) -> PreviewScene:
    scene = PreviewScene(title=title)
    for index, raw in enumerate(paths):
        path = Path(raw)
        try:
            mesh = load_obj_mesh(path)
            if mesh.is_empty:
                scene.warnings.append(tr("report.preview_scene_from_obj_paths.text_a26c2858fb", value1=path))
                continue
            positions, indices, texture_coordinates = _build_preview_geometry(mesh)
            scene.meshes.append(
                PreviewSceneMesh(
                    name=mesh.name or path.stem,
                    positions=positions,
                    indices=indices,
                    texture_coordinates=texture_coordinates,
                    color=_mesh_color(index, mesh),
                    source_path=str(path),
                    mtllib=mesh.mtllib,
                    material_name=mesh.material_name,
                    material_texture=mesh.material_texture,
                    texture_path=mesh.material_texture_path,
                    material_texture_path=mesh.material_texture_path,
                    diffuse_color=mesh.diffuse_color,
                    shader_info=dict(mesh.shader_info),
                )
            )
            scene.warnings.extend(mesh.warnings[:5])
        except Exception as exc:
            scene.warnings.append(tr("report.preview_scene_from_obj_paths.text_0fb01cbc35", value1=path, value2=exc))
    return scene


def _align4(data: bytes, pad: bytes = b" ") -> bytes:
    extra = (-len(data)) % 4
    if extra:
        data += pad * extra
    return data


def _pack_accessor_min_max(values: list[float]) -> tuple[list[float], list[float]]:
    if not values:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    xs = values[0::3]
    ys = values[1::3]
    zs = values[2::3]
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


def export_obj_paths_to_glb(
    paths: Sequence[str | Path],
    output_path: str | Path,
    *,
    title: str = "OnionKoi Preview",
) -> Path:
    """Write a simple GLB 2.0 file from one or more OBJ meshes.

    The writer intentionally emits a small, standards-oriented subset: position
    attributes, optional indices and PBR base colours.  It is a preview/export
    bridge for the phase-4 enhanced viewer, not a DCC-grade converter.
    """
    scene = preview_scene_from_obj_paths(paths, title=title)
    if not scene.meshes:
        raise ValueError(tr("report.export_obj_paths_to_glb.text_817a34575b"))

    bin_blob = bytearray()
    buffer_views = []
    accessors = []
    materials = []
    meshes = []
    nodes = []

    def append_bytes(payload: bytes) -> tuple[int, int]:
        nonlocal bin_blob
        while len(bin_blob) % 4:
            bin_blob.extend(b"\x00")
        offset = len(bin_blob)
        bin_blob.extend(payload)
        while len(bin_blob) % 4:
            bin_blob.extend(b"\x00")
        return offset, len(payload)

    for index, mesh in enumerate(scene.meshes):
        pos_payload = struct.pack("<" + "f" * len(mesh.positions), *mesh.positions)
        pos_offset, pos_len = append_bytes(pos_payload)
        pos_view_index = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": pos_offset,
                "byteLength": pos_len,
                "target": 34962,
            }
        )
        min_values, max_values = _pack_accessor_min_max(mesh.positions)
        pos_accessor_index = len(accessors)
        accessors.append(
            {
                "bufferView": pos_view_index,
                "byteOffset": 0,
                "componentType": 5126,
                "count": len(mesh.positions) // 3,
                "type": "VEC3",
                "min": min_values,
                "max": max_values,
            }
        )

        primitive = {"attributes": {"POSITION": pos_accessor_index}, "mode": 4}
        if mesh.indices:
            max_index = max(mesh.indices) if mesh.indices else 0
            if max_index <= 65535:
                idx_payload = struct.pack("<" + "H" * len(mesh.indices), *mesh.indices)
                component_type = 5123
            else:
                idx_payload = struct.pack("<" + "I" * len(mesh.indices), *mesh.indices)
                component_type = 5125
            idx_offset, idx_len = append_bytes(idx_payload)
            idx_view_index = len(buffer_views)
            buffer_views.append(
                {
                    "buffer": 0,
                    "byteOffset": idx_offset,
                    "byteLength": idx_len,
                    "target": 34963,
                }
            )
            idx_accessor_index = len(accessors)
            accessors.append(
                {
                    "bufferView": idx_view_index,
                    "byteOffset": 0,
                    "componentType": component_type,
                    "count": len(mesh.indices),
                    "type": "SCALAR",
                    "min": [min(mesh.indices)],
                    "max": [max_index],
                }
            )
            primitive["indices"] = idx_accessor_index

        material_index = len(materials)
        materials.append(
            {
                "name": f"mat_{index}_{mesh.name}",
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(mesh.color),
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.78,
                },
                "doubleSided": True,
            }
        )
        primitive["material"] = material_index
        mesh_index = len(meshes)
        meshes.append({"name": mesh.name, "primitives": [primitive]})
        nodes.append({"name": mesh.name, "mesh": mesh_index})

    gltf = {
        "asset": {"version": "2.0", "generator": "OnionKoiLoader Preview GLB Writer"},
        "scene": 0,
        "scenes": [{"name": title, "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    json_chunk = _align4(
        json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        b" ",
    )
    bin_chunk = _align4(bytes(bin_blob), b"\x00")
    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    out = bytearray()
    out.extend(struct.pack("<III", 0x46546C67, 2, total_len))
    out.extend(struct.pack("<I4s", len(json_chunk), b"JSON"))
    out.extend(json_chunk)
    out.extend(struct.pack("<I4s", len(bin_chunk), b"BIN\x00"))
    out.extend(bin_chunk)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes(out))
    return target


def _read_glb_chunks(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    if len(raw) < 20:
        raise ValueError(tr("report.read_glb_chunks.text_ebc19a28bf"))
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise ValueError(tr("report.read_glb_chunks.text_346569b3c8"))
    if version != 2:
        raise ValueError(tr("report.read_glb_chunks.text_b73a5940b2", value1=version))
    if length > len(raw):
        raise ValueError(tr("report.read_glb_chunks.text_c7a039c8bc"))
    offset = 12
    json_data: dict | None = None
    bin_blob = b""
    while offset + 8 <= len(raw):
        chunk_len, chunk_type = struct.unpack_from("<I4s", raw, offset)
        offset += 8
        payload = raw[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == b"JSON":
            json_data = json.loads(payload.decode("utf-8", errors="replace"))
        elif chunk_type == b"BIN\x00":
            bin_blob = payload
    if json_data is None:
        raise ValueError(tr("report.read_glb_chunks.text_a245238a55"))
    return json_data, bin_blob


def _component_size(component_type: int) -> int:
    return {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}.get(
        int(component_type), 0
    )


def _num_components(accessor_type: str) -> int:
    return {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}.get(
        str(accessor_type), 1
    )


def _read_accessor(gltf: dict, bin_blob: bytes, accessor_index: int) -> list:
    accessors = gltf.get("accessors") or []
    views = gltf.get("bufferViews") or []
    accessor = accessors[accessor_index]
    view = views[accessor.get("bufferView", 0)]
    component_type = int(accessor.get("componentType", 0))
    component_size = _component_size(component_type)
    comp_count = _num_components(accessor.get("type", "SCALAR"))
    count = int(accessor.get("count", 0))
    if component_size <= 0 or count <= 0:
        return []
    base = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    stride = int(view.get("byteStride", component_size * comp_count))
    fmt_map = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
    fmt = "<" + fmt_map[component_type] * comp_count
    values = []
    for i in range(count):
        pos = base + i * stride
        try:
            item = struct.unpack_from(fmt, bin_blob, pos)
        except Exception:
            break
        if comp_count == 1:
            values.append(item[0])
        else:
            values.append(tuple(item))
    return values


def _identity_matrix() -> list[float]:
    return [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]


def _matrix_multiply(left: Sequence[float], right: Sequence[float]) -> list[float]:
    # glTF matrices are column-major.
    return [
        sum(left[row + k * 4] * right[k + column * 4] for k in range(4))
        for column in range(4)
        for row in range(4)
    ]


def _node_matrix(node: dict) -> list[float]:
    matrix = node.get("matrix")
    if isinstance(matrix, list) and len(matrix) == 16:
        return [float(value) for value in matrix]
    translation = node.get("translation") or [0.0, 0.0, 0.0]
    scale = node.get("scale") or [1.0, 1.0, 1.0]
    rotation = node.get("rotation") or [0.0, 0.0, 0.0, 1.0]
    x, y, z, w = [float(value) for value in rotation]
    sx, sy, sz = [float(value) for value in scale]
    tx, ty, tz = [float(value) for value in translation]
    return [
        (1 - 2 * y * y - 2 * z * z) * sx,
        (2 * x * y + 2 * z * w) * sx,
        (2 * x * z - 2 * y * w) * sx,
        0.0,
        (2 * x * y - 2 * z * w) * sy,
        (1 - 2 * x * x - 2 * z * z) * sy,
        (2 * y * z + 2 * x * w) * sy,
        0.0,
        (2 * x * z + 2 * y * w) * sz,
        (2 * y * z - 2 * x * w) * sz,
        (1 - 2 * x * x - 2 * y * y) * sz,
        0.0,
        tx,
        ty,
        tz,
        1.0,
    ]


def _mesh_instances(gltf: dict) -> list[tuple[int, str, list[float]]]:
    nodes = gltf.get("nodes") or []
    scenes = gltf.get("scenes") or []
    scene_index = int(gltf.get("scene", 0) or 0)
    roots = (
        list((scenes[scene_index] or {}).get("nodes") or [])
        if 0 <= scene_index < len(scenes)
        else list(range(len(nodes)))
    )
    instances: list[tuple[int, str, list[float]]] = []
    active: set[int] = set()

    def visit(index: int, parent: Sequence[float]) -> None:
        if index in active or not (0 <= index < len(nodes)):
            return
        active.add(index)
        node = nodes[index] or {}
        world = _matrix_multiply(parent, _node_matrix(node))
        if "mesh" in node:
            instances.append((int(node["mesh"]), str(node.get("name") or ""), world))
        for child in node.get("children") or []:
            visit(int(child), world)
        active.remove(index)

    for root in roots:
        visit(int(root), _identity_matrix())
    referenced = {item[0] for item in instances}
    for mesh_index in range(len(gltf.get("meshes") or [])):
        if mesh_index not in referenced:
            instances.append((mesh_index, "", _identity_matrix()))
    return instances


def _transform_positions(values: list[float], matrix: Sequence[float]) -> list[float]:
    transformed: list[float] = []
    for index in range(0, len(values), 3):
        x, y, z = values[index : index + 3]
        transformed.extend(
            [
                matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12],
                matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13],
                matrix[2] * x + matrix[6] * y + matrix[10] * z + matrix[14],
            ]
        )
    return transformed


def _material_texture_path(gltf: dict, material: dict, target: Path) -> str:
    pbr = material.get("pbrMetallicRoughness") or {}
    texture_info = pbr.get("baseColorTexture") or {}
    texture_index = texture_info.get("index")
    textures = gltf.get("textures") or []
    images = gltf.get("images") or []
    if texture_index is None or not (0 <= int(texture_index) < len(textures)):
        return ""
    image_index = (textures[int(texture_index)] or {}).get("source")
    if image_index is None or not (0 <= int(image_index) < len(images)):
        return ""
    uri = str((images[int(image_index)] or {}).get("uri") or "")
    if not uri or uri.startswith("data:"):
        return ""
    texture_path = (target.parent / uri).resolve()
    try:
        texture_path.relative_to(target.parent.resolve())
    except ValueError as exc:
        raise ValueError(tr("report.material_texture_path.text_1c16ac24fc")) from exc
    return str(texture_path) if texture_path.is_file() else ""


def load_glb_preview_scene(path: str | Path) -> PreviewScene:
    target = Path(path)
    if target.suffix.casefold() == ".gltf":
        gltf = json.loads(target.read_text(encoding="utf-8"))
        buffers = gltf.get("buffers") or []
        uri = str(buffers[0].get("uri") or "") if buffers else ""
        if uri.startswith("data:") and ";base64," in uri:
            bin_blob = base64.b64decode(uri.split(";base64,", 1)[1])
        elif uri:
            buffer_path = (target.parent / uri).resolve()
            try:
                buffer_path.relative_to(target.parent.resolve())
            except ValueError as exc:
                raise ValueError(tr("report.load_glb_preview_scene.text_c8650c3981")) from exc
            bin_blob = buffer_path.read_bytes()
        else:
            bin_blob = b""
    else:
        gltf, bin_blob = _read_glb_chunks(target)
    scene = PreviewScene(title=target.name)
    materials = gltf.get("materials") or []
    meshes = gltf.get("meshes") or []
    for mesh_index, node_name, node_matrix in _mesh_instances(gltf):
        if not (0 <= mesh_index < len(meshes)):
            scene.warnings.append(tr("report.load_glb_preview_scene.text_5c70ca9bed", value1=mesh_index))
            continue
        mesh_data = meshes[mesh_index]
        mesh_name = mesh_data.get("name") or f"mesh_{mesh_index}"
        for prim_index, primitive in enumerate(mesh_data.get("primitives") or []):
            attrs = primitive.get("attributes") or {}
            if "POSITION" not in attrs:
                scene.warnings.append(tr("report.load_glb_preview_scene.text_c6ce7cad55", value1=mesh_name))
                continue
            try:
                position_values = _read_accessor(gltf, bin_blob, int(attrs["POSITION"]))
                positions: list[float] = []
                for item in position_values:
                    if isinstance(item, tuple) and len(item) >= 3:
                        positions.extend(
                            [float(item[0]), float(item[1]), float(item[2])]
                        )
                positions = _transform_positions(positions, node_matrix)
                if not positions:
                    continue
                texture_coordinates: list[float] = []
                if "TEXCOORD_0" in attrs:
                    tex_values = _read_accessor(
                        gltf, bin_blob, int(attrs["TEXCOORD_0"])
                    )
                    for item in tex_values:
                        if isinstance(item, tuple) and len(item) >= 2:
                            texture_coordinates.extend([float(item[0]), float(item[1])])
                if "indices" in primitive:
                    idx_values = _read_accessor(
                        gltf, bin_blob, int(primitive["indices"])
                    )
                    indices = [
                        int(v) for v in idx_values if isinstance(v, (int, float))
                    ]
                else:
                    indices = list(range(len(positions) // 3))
                mat_index = primitive.get("material")
                color = _mesh_color(mesh_index)
                if mat_index is not None and 0 <= int(mat_index) < len(materials):
                    material = materials[int(mat_index)] or {}
                    pbr = material.get("pbrMetallicRoughness") or {}
                    factor = pbr.get("baseColorFactor")
                    if isinstance(factor, list) and len(factor) >= 3:
                        color = (
                            float(factor[0]),
                            float(factor[1]),
                            float(factor[2]),
                            float(factor[3] if len(factor) > 3 else 1.0),
                        )
                scene.meshes.append(
                    PreviewSceneMesh(
                        name=f"{node_name or mesh_name}_{prim_index}"
                        if len(mesh_data.get("primitives") or []) > 1
                        else (node_name or mesh_name),
                        positions=positions,
                        indices=indices,
                        texture_coordinates=texture_coordinates,
                        color=color,
                        source_path=str(target),
                        material_name=str(
                            (materials[int(mat_index)] or {}).get("name") or ""
                        )
                        if mat_index is not None
                        and 0 <= int(mat_index) < len(materials)
                        else "",
                        material_texture_path=_material_texture_path(
                            gltf,
                            materials[int(mat_index)] or {},
                            target,
                        )
                        if mat_index is not None
                        and 0 <= int(mat_index) < len(materials)
                        else "",
                    )
                )
            except Exception as exc:
                scene.warnings.append(tr("report.load_glb_preview_scene.text_07e408e24f", value1=mesh_name, value2=exc))
    if not scene.meshes:
        scene.warnings.append(
            tr("report.load_glb_preview_scene.text_db6849f6a3")
        )
    return scene
