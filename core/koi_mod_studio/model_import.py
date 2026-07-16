from __future__ import annotations

import base64
import hashlib
import json
import shutil
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .blender_bridge import BlenderConversionResult
from .fbx_worker import load_scene_document
from .native_fbx import NativeFbxResult, run_project_native_fbx
from .project import (
    BundleStructuralOperation,
    ImportedModelDocument,
    ImportedSceneDocument,
    ModProject,
    RendererEditOperation,
    ensure_within_workspace,
    save_mod_project,
    sha256_file,
)


_COMPONENT_FORMATS = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}
_TYPE_COMPONENTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT4": 16,
}


@dataclass
class GltfPrimitive:
    positions: list[tuple[float, float, float]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    tangents: list[tuple[float, float, float, float]] = field(default_factory=list)
    uv0: list[tuple[float, float]] = field(default_factory=list)
    uv_sets: list[list[tuple[float, float]]] = field(default_factory=list)
    colors: list[tuple[float, float, float, float]] = field(default_factory=list)
    joints: list[tuple[int, int, int, int]] = field(default_factory=list)
    weights: list[tuple[float, float, float, float]] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)
    material_index: int = -1
    topology: int = 4
    morph_targets: int = 0
    morph_channels: list[dict[str, Any]] = field(default_factory=list)
    bone_nodes: list[int] = field(default_factory=list)
    bind_poses: list[list[float]] = field(default_factory=list)


@dataclass
class GltfRenderer:
    node_index: int
    node_name: str
    hierarchy_path: str
    mesh_index: int
    skin_index: int = -1
    primitives: list[GltfPrimitive] = field(default_factory=list)
    resource_id: str = ""


@dataclass
class GltfBone:
    node_index: int
    name: str
    hierarchy_path: str
    parent_index: int = -1
    matrix: list[float] = field(default_factory=list)
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)


@dataclass
class GltfModel:
    source_path: Path
    renderers: list[GltfRenderer] = field(default_factory=list)
    bones: list[GltfBone] = field(default_factory=list)
    materials: list[dict[str, Any]] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    skins: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    nodes: list[dict[str, Any]] = field(default_factory=list)
    animations: list[dict[str, Any]] = field(default_factory=list)
    source_format: str = "gltf"


def _read_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError("GLB 文件头无效。")
    _magic, version, length = struct.unpack_from("<4sII", raw, 0)
    if version != 2 or length != len(raw):
        raise ValueError("仅支持完整的 glTF 2.0 GLB。")
    offset = 12
    document: dict[str, Any] | None = None
    binary = b""
    while offset + 8 <= len(raw):
        chunk_length, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        chunk = raw[offset : offset + chunk_length]
        offset += chunk_length
        if chunk_type == 0x4E4F534A:
            document = json.loads(chunk.rstrip(b"\0 \t\r\n").decode("utf-8"))
        elif chunk_type == 0x004E4942:
            binary = chunk
    if document is None:
        raise ValueError("GLB 缺少 JSON 块。")
    return document, binary


def _data_uri(value: str) -> bytes:
    if not value.startswith("data:") or "," not in value:
        raise ValueError("无效 data URI。")
    header, payload = value.split(",", 1)
    return base64.b64decode(payload) if ";base64" in header else payload.encode()


def _load_document(path: Path) -> tuple[dict[str, Any], list[bytes]]:
    if path.suffix.casefold() == ".glb":
        document, binary = _read_glb(path)
        buffers = []
        for index, item in enumerate(document.get("buffers") or []):
            uri = str(item.get("uri") or "")
            if uri.startswith("data:"):
                buffers.append(_data_uri(uri))
            elif uri:
                target = (path.parent / Path(*PurePosixPath(uri).parts)).resolve()
                target.relative_to(path.parent.resolve())
                buffers.append(target.read_bytes())
            elif index == 0:
                buffers.append(binary)
            else:
                raise ValueError(f"GLB buffer {index} 缺少数据。")
        return document, buffers
    document = json.loads(path.read_text(encoding="utf-8"))
    buffers = []
    for item in document.get("buffers") or []:
        uri = str(item.get("uri") or "")
        if uri.startswith("data:"):
            buffers.append(_data_uri(uri))
            continue
        target = (path.parent / Path(*PurePosixPath(uri).parts)).resolve()
        target.relative_to(path.parent.resolve())
        buffers.append(target.read_bytes())
    return document, buffers


def _normalized(value: int | float, component_type: int) -> float:
    if component_type == 5120:
        return max(float(value) / 127.0, -1.0)
    if component_type == 5121:
        return float(value) / 255.0
    if component_type == 5122:
        return max(float(value) / 32767.0, -1.0)
    if component_type == 5123:
        return float(value) / 65535.0
    return float(value)


def _accessor(document: dict[str, Any], buffers: list[bytes], index: int) -> list[Any]:
    accessors = document.get("accessors") or []
    views = document.get("bufferViews") or []
    source = accessors[index]
    component_type = int(source["componentType"])
    fmt, component_size = _COMPONENT_FORMATS[component_type]
    width = _TYPE_COMPONENTS[str(source["type"])]
    count = int(source["count"])
    unpack = struct.Struct("<" + fmt * width)
    normalized = bool(source.get("normalized", False))

    def convert(values: tuple[Any, ...]) -> Any:
        if normalized:
            values = tuple(_normalized(value, component_type) for value in values)
        return values[0] if width == 1 else tuple(values)

    if "bufferView" in source:
        view = views[int(source["bufferView"])]
        stride = int(view.get("byteStride") or component_size * width)
        start = int(view.get("byteOffset", 0)) + int(source.get("byteOffset", 0))
        blob = buffers[int(view.get("buffer", 0))]
        result = [
            convert(unpack.unpack_from(blob, start + row * stride))
            for row in range(count)
        ]
    else:
        zero = 0.0 if component_type == 5126 or normalized else 0
        result = [zero if width == 1 else tuple(zero for _item in range(width)) for _row in range(count)]

    sparse = source.get("sparse")
    if sparse:
        sparse_count = int(sparse.get("count", 0))
        indices_source = sparse.get("indices") or {}
        index_component = int(indices_source.get("componentType", 0))
        if index_component not in {5121, 5123, 5125}:
            raise ValueError("glTF sparse accessor 使用了非法索引类型。")
        index_fmt, index_size = _COMPONENT_FORMATS[index_component]
        index_view = views[int(indices_source["bufferView"])]
        index_blob = buffers[int(index_view.get("buffer", 0))]
        index_start = int(index_view.get("byteOffset", 0)) + int(
            indices_source.get("byteOffset", 0)
        )
        value_source = sparse.get("values") or {}
        value_view = views[int(value_source["bufferView"])]
        value_blob = buffers[int(value_view.get("buffer", 0))]
        value_start = int(value_view.get("byteOffset", 0)) + int(
            value_source.get("byteOffset", 0)
        )
        index_unpack = struct.Struct("<" + index_fmt)
        for sparse_index in range(sparse_count):
            target_index = int(
                index_unpack.unpack_from(
                    index_blob, index_start + sparse_index * index_size
                )[0]
            )
            if not 0 <= target_index < count:
                raise ValueError("glTF sparse accessor 索引越界。")
            result[target_index] = convert(
                unpack.unpack_from(
                    value_blob, value_start + sparse_index * unpack.size
                )
            )
    return result


def _gltf_morph_id(node_index: int, target_index: int) -> int:
    """Return a deterministic positive id shared by Morph and animation data."""

    return (int(node_index) + 1) * 100_000 + int(target_index)


def _animation_values(
    values: list[Any], key_count: int, interpolation: str
) -> list[Any]:
    if interpolation == "CUBICSPLINE":
        if len(values) != key_count * 3:
            raise ValueError("glTF CUBICSPLINE 动画输出数量无效。")
        return [values[index * 3 + 1] for index in range(key_count)]
    if len(values) != key_count:
        raise ValueError("glTF 动画输入与输出数量不一致。")
    return values


def _animation_curve(times: list[float], values: list[float], interpolation: str) -> list[dict[str, Any]]:
    return [
        {
            "time": float(time),
            "value": float(value),
            "interpolation": interpolation,
        }
        for time, value in zip(times, values)
    ]


def _node_paths(nodes: list[dict[str, Any]]) -> tuple[list[int], list[str]]:
    parents = [-1] * len(nodes)
    for parent, node in enumerate(nodes):
        for child in node.get("children") or []:
            parents[int(child)] = parent
    names = [str(node.get("name") or f"Node_{index}") for index, node in enumerate(nodes)]
    paths: list[str] = []
    for index in range(len(nodes)):
        chain: list[str] = []
        current = index
        seen = set()
        while current >= 0 and current not in seen:
            seen.add(current)
            chain.append(names[current])
            current = parents[current]
        paths.append("/".join(reversed(chain)))
    return parents, paths


def _node_matrix(node: dict[str, Any]) -> list[float]:
    if isinstance(node.get("matrix"), list) and len(node["matrix"]) == 16:
        return [float(item) for item in node["matrix"]]
    translation = [float(item) for item in node.get("translation", [0, 0, 0])]
    rotation = [float(item) for item in node.get("rotation", [0, 0, 0, 1])]
    scale = [float(item) for item in node.get("scale", [1, 1, 1])]
    x, y, z, w = rotation
    sx, sy, sz = scale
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
        translation[0],
        translation[1],
        translation[2],
        1.0,
    ]


def load_gltf_model(path: str | Path) -> GltfModel:
    source = Path(path).resolve()
    if source.suffix.casefold() not in {".glb", ".gltf"}:
        raise ValueError("模型文档必须是 GLB 或 glTF。")
    document, buffers = _load_document(source)
    if str((document.get("asset") or {}).get("version") or "") != "2.0":
        raise ValueError("仅支持 glTF 2.0。")
    nodes = list(document.get("nodes") or [])
    meshes = list(document.get("meshes") or [])
    parents, paths = _node_paths(nodes)
    model = GltfModel(source)
    model.nodes = [
        {
            "id": index,
            "name": str(node.get("name") or f"Node_{index}"),
            "path": paths[index],
            "parent_id": parents[index],
            "attrib_type": "MESH" if "mesh" in node else "BONE",
            "local_transform": {
                "translation": [
                    float(value)
                    for value in node.get("translation", [0.0, 0.0, 0.0])
                ],
                "rotation": [
                    float(value)
                    for value in node.get("rotation", [0.0, 0.0, 0.0, 1.0])
                ],
                "scale": [
                    float(value) for value in node.get("scale", [1.0, 1.0, 1.0])
                ],
            },
            "node_to_world": _node_matrix(node),
            "visible": True,
        }
        for index, node in enumerate(nodes)
    ]
    model.materials = [dict(item) for item in document.get("materials") or []]
    model.images = [dict(item) for item in document.get("images") or []]
    for skin in document.get("skins") or []:
        inverse_bind_matrices = []
        if "inverseBindMatrices" in skin:
            inverse_bind_matrices = [
                [float(value) for value in item]
                for item in _accessor(
                    document, buffers, int(skin["inverseBindMatrices"])
                )
            ]
        model.skins.append(
            {
                "name": str(skin.get("name") or ""),
                "joints": [int(item) for item in skin.get("joints") or []],
                "skeleton": int(skin.get("skeleton", -1)),
                "inverse_bind_matrices": inverse_bind_matrices,
            }
        )
    skin_nodes: set[int] = set()
    for skin in document.get("skins") or []:
        skin_nodes.update(int(item) for item in skin.get("joints") or [])
    for index in sorted(skin_nodes):
        model.bones.append(
            GltfBone(
                node_index=index,
                name=str(nodes[index].get("name") or f"Bone_{index}"),
                hierarchy_path=paths[index],
                parent_index=parents[index],
                matrix=_node_matrix(nodes[index]),
                translation=tuple(
                    float(value) for value in nodes[index].get("translation", [0, 0, 0])
                ),
                rotation=tuple(
                    float(value) for value in nodes[index].get("rotation", [0, 0, 0, 1])
                ),
                scale=tuple(
                    float(value) for value in nodes[index].get("scale", [1, 1, 1])
                ),
            )
        )
    for node_index, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        mesh_index = int(node["mesh"])
        renderer = GltfRenderer(
            node_index=node_index,
            node_name=str(node.get("name") or f"Renderer_{node_index}"),
            hierarchy_path=paths[node_index],
            mesh_index=mesh_index,
            skin_index=int(node.get("skin", -1)),
            resource_id=f"renderer:{node_index}",
        )
        mesh_source = meshes[mesh_index]
        target_names = list((mesh_source.get("extras") or {}).get("targetNames") or [])
        for primitive_source in mesh_source.get("primitives") or []:
            attributes = primitive_source.get("attributes") or {}
            if "POSITION" not in attributes:
                raise ValueError(f"Renderer {renderer.node_name} 缺少 POSITION。")
            primitive = GltfPrimitive(
                positions=[tuple(map(float, item)) for item in _accessor(document, buffers, int(attributes["POSITION"]))],
                material_index=int(primitive_source.get("material", -1)),
                topology=int(primitive_source.get("mode", 4)),
                morph_targets=len(primitive_source.get("targets") or []),
            )
            for semantic, target, cast in (
                ("NORMAL", "normals", float),
                ("TANGENT", "tangents", float),
                ("JOINTS_0", "joints", int),
                ("WEIGHTS_0", "weights", float),
            ):
                if semantic in attributes:
                    values = _accessor(document, buffers, int(attributes[semantic]))
                    setattr(primitive, target, [tuple(cast(value) for value in item) for item in values])
            for uv_index in range(4):
                semantic = f"TEXCOORD_{uv_index}"
                if semantic in attributes:
                    primitive.uv_sets.append(
                        [
                            tuple(float(value) for value in item[:2])
                            for item in _accessor(
                                document, buffers, int(attributes[semantic])
                            )
                        ]
                    )
                else:
                    primitive.uv_sets.append([])
            while primitive.uv_sets and not primitive.uv_sets[-1]:
                primitive.uv_sets.pop()
            primitive.uv0 = list(primitive.uv_sets[0]) if primitive.uv_sets else []
            if "COLOR_0" in attributes:
                colors = _accessor(document, buffers, int(attributes["COLOR_0"]))
                primitive.colors = [
                    tuple(
                        [*(float(value) for value in item[:3]), float(item[3])]
                        if len(item) >= 4
                        else [*(float(value) for value in item[:3]), 1.0]
                    )
                    for item in colors
                ]
            primitive.indices = (
                [int(item) for item in _accessor(document, buffers, int(primitive_source["indices"]))]
                if "indices" in primitive_source
                else list(range(len(primitive.positions)))
            )
            if renderer.skin_index >= 0:
                primitive.bone_nodes = [
                    int(item) for item in model.skins[renderer.skin_index].get("joints", [])
                ]
                primitive.bind_poses = [
                    [float(value) for value in row]
                    for row in model.skins[renderer.skin_index].get(
                        "inverse_bind_matrices", []
                    )
                ]
            for target_index, target_source in enumerate(
                primitive_source.get("targets") or []
            ):
                deltas: dict[str, list[tuple[float, float, float]]] = {}
                for semantic, destination in (
                    ("POSITION", "position_deltas"),
                    ("NORMAL", "normal_deltas"),
                    ("TANGENT", "tangent_deltas"),
                ):
                    if semantic in target_source:
                        deltas[destination] = [
                            tuple(float(value) for value in row[:3])
                            for row in _accessor(
                                document, buffers, int(target_source[semantic])
                            )
                        ]
                changed = [
                    vertex_index
                    for vertex_index in range(len(primitive.positions))
                    if any(
                        any(abs(value) > 1e-12 for value in values[vertex_index])
                        for values in deltas.values()
                        if vertex_index < len(values)
                    )
                ]
                name = (
                    str(target_names[target_index])
                    if target_index < len(target_names)
                    else f"Morph_{target_index}"
                )
                primitive.morph_channels.append(
                    {
                        "id": f"blend:{_gltf_morph_id(node_index, target_index)}",
                        "name": name,
                        "weight": float(
                            (node.get("weights") or mesh_source.get("weights") or [
                                0.0
                            ] * (target_index + 1))[target_index]
                        )
                        if target_index
                        < len(node.get("weights") or mesh_source.get("weights") or [])
                        else 0.0,
                        "frames": [
                            {
                                "frame_index": target_index,
                                "name": name,
                                "full_weight": 100.0,
                                "indices": changed,
                                "position_deltas": [
                                    list(deltas.get("position_deltas", [])[index])
                                    if index < len(deltas.get("position_deltas", []))
                                    else [0.0, 0.0, 0.0]
                                    for index in changed
                                ],
                                "normal_deltas": [
                                    list(deltas.get("normal_deltas", [])[index])
                                    if index < len(deltas.get("normal_deltas", []))
                                    else [0.0, 0.0, 0.0]
                                    for index in changed
                                ],
                                "tangent_deltas": [
                                    list(deltas.get("tangent_deltas", [])[index])
                                    if index < len(deltas.get("tangent_deltas", []))
                                    else [0.0, 0.0, 0.0]
                                    for index in changed
                                ],
                            }
                        ],
                    }
                )
            primitive.morph_targets = sum(
                len(item.get("frames", [])) for item in primitive.morph_channels
            )
            if primitive.topology != 4:
                model.warnings.append(
                    f"{renderer.node_name} 使用 glTF topology {primitive.topology}，正式换芯仅支持三角形。"
                )
            if primitive.joints or primitive.weights:
                if len(primitive.joints) != len(primitive.positions) or len(primitive.weights) != len(primitive.positions):
                    raise ValueError(f"{renderer.node_name} 的权重数量与顶点数量不一致。")
                normalized_weights = []
                for weights in primitive.weights:
                    total = sum(max(0.0, float(item)) for item in weights)
                    if total <= 1e-8:
                        raise ValueError(f"{renderer.node_name} 包含零权重顶点。")
                    normalized_weights.append(tuple(max(0.0, float(item)) / total for item in weights))
                primitive.weights = normalized_weights
            renderer.primitives.append(primitive)
        model.renderers.append(renderer)
    for animation_index, animation_source in enumerate(document.get("animations") or []):
        properties: list[dict[str, Any]] = []
        begin: float | None = None
        end: float | None = None
        for channel in animation_source.get("channels") or []:
            sampler_index = int(channel.get("sampler", -1))
            samplers = animation_source.get("samplers") or []
            if not 0 <= sampler_index < len(samplers):
                raise ValueError("glTF 动画 Channel 引用了无效 Sampler。")
            sampler = samplers[sampler_index]
            times = [
                float(value)
                for value in _accessor(document, buffers, int(sampler["input"]))
            ]
            if not times:
                continue
            begin = min(times) if begin is None else min(begin, min(times))
            end = max(times) if end is None else max(end, max(times))
            interpolation = str(sampler.get("interpolation") or "LINEAR").upper()
            target = channel.get("target") or {}
            node_index = int(target.get("node", -1))
            if not 0 <= node_index < len(nodes):
                raise ValueError("glTF 动画引用了无效节点。")
            target_path = str(target.get("path") or "")
            raw_values = _accessor(document, buffers, int(sampler["output"]))
            if target_path == "weights":
                mesh_index = int(nodes[node_index].get("mesh", -1))
                mesh = meshes[mesh_index] if 0 <= mesh_index < len(meshes) else {}
                target_count = max(
                    [
                        len(primitive.get("targets") or [])
                        for primitive in mesh.get("primitives") or []
                    ]
                    or [0]
                )
                stride = target_count * (3 if interpolation == "CUBICSPLINE" else 1)
                if target_count <= 0 or len(raw_values) != len(times) * stride:
                    raise ValueError("glTF BlendShape 权重动画数量无效。")
                for target_index in range(target_count):
                    if interpolation == "CUBICSPLINE":
                        values = [
                            raw_values[key_index * stride + target_count + target_index]
                            for key_index in range(len(times))
                        ]
                    else:
                        values = [
                            raw_values[key_index * target_count + target_index]
                            for key_index in range(len(times))
                        ]
                    target_names = list((mesh.get("extras") or {}).get("targetNames") or [])
                    name = (
                        str(target_names[target_index])
                        if target_index < len(target_names)
                        else f"Morph_{target_index}"
                    )
                    properties.append(
                        {
                            "element_id": _gltf_morph_id(node_index, target_index),
                            "element_type": "BLEND_CHANNEL",
                            "element_name": name,
                            "property": "DeformPercent",
                            "default": [0.0],
                            "curves": [
                                _animation_curve(
                                    times,
                                    [float(value) * 100.0 for value in values],
                                    interpolation,
                                )
                            ],
                        }
                    )
                continue
            property_name = {
                "translation": "Lcl Translation",
                "rotation": "Lcl Quaternion",
                "scale": "Lcl Scaling",
            }.get(target_path)
            if property_name is None:
                model.warnings.append(
                    f"动画 {animation_source.get('name') or animation_index} 的 {target_path} Channel 不受支持。"
                )
                continue
            values = _animation_values(raw_values, len(times), interpolation)
            width = 4 if target_path == "rotation" else 3
            properties.append(
                {
                    "element_id": node_index,
                    "element_type": "NODE",
                    "element_name": str(nodes[node_index].get("name") or f"Node_{node_index}"),
                    "property": property_name,
                    "default": list(
                        nodes[node_index].get(
                            target_path,
                            [0.0, 0.0, 0.0, 1.0]
                            if target_path == "rotation"
                            else ([1.0, 1.0, 1.0] if target_path == "scale" else [0.0, 0.0, 0.0]),
                        )
                    ),
                    "curves": [
                        _animation_curve(
                            times,
                            [float(value[axis]) for value in values],
                            interpolation,
                        )
                        for axis in range(width)
                    ],
                }
            )
        model.animations.append(
            {
                "id": animation_index,
                "name": str(animation_source.get("name") or f"Animation_{animation_index}"),
                "time_begin": float(begin or 0.0),
                "time_end": float(end or 0.0),
                "layers": [
                    {
                        "name": "Base Layer",
                        "weight": 1.0,
                        "additive": False,
                        "properties": properties,
                    }
                ],
            }
        )
    if not model.renderers:
        raise ValueError("模型中没有 Mesh Renderer。")
    return model


def load_native_scene_model(path: str | Path) -> GltfModel:
    """Load the compact scene cache emitted by the crash-isolated ufbx worker."""

    source = Path(path).resolve()
    document = load_scene_document(source)
    model = GltfModel(source, source_format="fbx")
    model.nodes = [dict(item) for item in document.get("nodes", [])]
    model.materials = [dict(item) for item in document.get("materials", [])]
    model.images = [dict(item) for item in document.get("textures", [])]
    model.animations = [dict(item) for item in document.get("animations", [])]
    model.warnings = [str(item) for item in document.get("warnings", [])]
    nodes_by_id = {int(item["id"]): item for item in model.nodes}
    required_bones: set[int] = set()
    for renderer_source in document.get("renderers", []):
        skin = renderer_source.get("skin") or {}
        for node_id in skin.get("joints", []):
            current = int(node_id)
            while current in nodes_by_id and current not in required_bones:
                required_bones.add(current)
                current = int(nodes_by_id[current].get("parent_id", -1))
    for node in model.nodes:
        node_id = int(node["id"])
        if node_id not in required_bones:
            continue
        transform = node.get("local_transform") or {}
        model.bones.append(
            GltfBone(
                node_index=node_id,
                name=str(node.get("name") or f"Bone_{node_id}"),
                hierarchy_path=str(node.get("path") or node.get("name") or node_id),
                parent_index=int(node.get("parent_id", -1)),
                matrix=[float(value) for value in node.get("node_to_world", [])],
                translation=tuple(
                    float(value)
                    for value in transform.get("translation", [0.0, 0.0, 0.0])
                ),
                rotation=tuple(
                    float(value)
                    for value in transform.get("rotation", [0.0, 0.0, 0.0, 1.0])
                ),
                scale=tuple(
                    float(value)
                    for value in transform.get("scale", [1.0, 1.0, 1.0])
                ),
            )
        )
    for renderer_source in document.get("renderers", []):
        skin_source = renderer_source.get("skin") or {}
        skin_index = -1
        if skin_source:
            skin_index = len(model.skins)
            model.skins.append(
                {
                    "name": f"Skin_{renderer_source.get('name') or skin_index}",
                    "joints": [int(item) for item in skin_source.get("joints", [])],
                    "skeleton": int((skin_source.get("joints") or [-1])[0]),
                    "inverse_bind_matrices": [
                        [float(value) for value in row]
                        for row in skin_source.get("inverse_bind_matrices", [])
                    ],
                }
            )
        renderer = GltfRenderer(
            node_index=int(renderer_source.get("node_id", -1)),
            node_name=str(renderer_source.get("name") or "Renderer"),
            hierarchy_path=str(renderer_source.get("path") or ""),
            mesh_index=int(renderer_source.get("mesh_id", -1)),
            skin_index=skin_index,
            resource_id=str(renderer_source.get("id") or ""),
        )
        for primitive_source in renderer_source.get("primitives", []):
            uv_sets = [
                [tuple(float(value) for value in row[:2]) for row in values]
                for values in primitive_source.get("uv_sets", [])
            ]
            primitive = GltfPrimitive(
                positions=[
                    tuple(float(value) for value in row[:3])
                    for row in primitive_source.get("positions", [])
                ],
                normals=[
                    tuple(float(value) for value in row[:3])
                    for row in primitive_source.get("normals", [])
                ],
                tangents=[
                    tuple(float(value) for value in row[:4])
                    for row in primitive_source.get("tangents", [])
                ],
                uv0=list(uv_sets[0]) if uv_sets else [],
                uv_sets=uv_sets,
                colors=[
                    tuple(float(value) for value in row[:4])
                    for row in primitive_source.get("colors", [])
                ],
                joints=(
                    [
                        tuple(int(value) for value in row[:4])
                        for row in primitive_source.get("joints", [])
                    ]
                    if skin_source
                    else []
                ),
                weights=(
                    [
                        tuple(float(value) for value in row[:4])
                        for row in primitive_source.get("weights", [])
                    ]
                    if skin_source
                    else []
                ),
                indices=[int(value) for value in primitive_source.get("indices", [])],
                material_index=int(primitive_source.get("material_index", -1)),
                topology=4,
                morph_targets=sum(
                    len(item.get("frames", []))
                    for item in primitive_source.get("morphs", [])
                ),
                morph_channels=[
                    dict(item) for item in primitive_source.get("morphs", [])
                ],
                bone_nodes=[int(item) for item in skin_source.get("joints", [])],
                bind_poses=[
                    [float(value) for value in row]
                    for row in skin_source.get("inverse_bind_matrices", [])
                ],
            )
            if primitive.joints or primitive.weights:
                if len(primitive.joints) != len(primitive.positions) or len(
                    primitive.weights
                ) != len(primitive.positions):
                    raise ValueError(
                        f"{renderer.node_name} 的 FBX 权重数量与顶点数量不一致。"
                    )
                normalized = []
                for values in primitive.weights:
                    total = sum(max(0.0, value) for value in values)
                    if total <= 1e-8:
                        raise ValueError(f"{renderer.node_name} 包含零权重顶点。")
                    normalized.append(
                        tuple(max(0.0, value) / total for value in values)
                    )
                primitive.weights = normalized
            renderer.primitives.append(primitive)
        model.renderers.append(renderer)
    if not model.renderers:
        raise ValueError("FBX 场景中没有可导入的 Mesh Renderer。")
    return model


def _copy_gltf_dependencies(source: Path, target: Path) -> None:
    document = json.loads(source.read_text(encoding="utf-8"))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    for item in list(document.get("buffers") or []) + list(document.get("images") or []):
        uri = str(item.get("uri") or "")
        if not uri or uri.startswith("data:"):
            continue
        relative = PurePosixPath(uri)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"glTF 外部资源路径不安全：{uri}")
        source_dependency = (source.parent / Path(*relative.parts)).resolve()
        source_dependency.relative_to(source.parent.resolve())
        destination = target.parent / Path(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_dependency, destination)


def _blender_script_path() -> Path:
    roots = []
    if getattr(sys, "_MEIPASS", ""):
        roots.append(Path(sys._MEIPASS))
    roots.append(Path(__file__).resolve().parents[2])
    for root in roots:
        candidate = root / "tools" / "blender_bridge" / "onion_convert.py"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Blender Bridge 脚本不存在。")


def import_model_document(
    project: ModProject,
    source_path: str | Path,
    *,
    status: Callable[[str], None] | None = None,
    cancel_event=None,
) -> tuple[ImportedModelDocument, GltfModel, BlenderConversionResult | None]:
    source = Path(source_path).resolve()
    suffix = source.suffix.casefold()
    if not source.is_file() or suffix not in {".fbx", ".glb", ".gltf"}:
        raise ValueError("只能导入 FBX、GLB 或 glTF 模型。")
    token = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    model_root = project.root / "Source" / f"{source.stem}_{token}"
    model_root.mkdir(parents=True, exist_ok=True)
    owned_source = model_root / source.name
    if suffix == ".gltf":
        _copy_gltf_dependencies(source, owned_source)
    else:
        shutil.copy2(source, owned_source)
    conversion: BlenderConversionResult | None = None
    native_result: NativeFbxResult | None = None
    intermediate = owned_source
    if suffix == ".fbx":
        intermediate = (
            project.root
            / "Build"
            / "ModelImport"
            / token
            / f"{source.stem}.onionscene.gz"
        )
        intermediate.parent.mkdir(parents=True, exist_ok=True)
        native_result = run_project_native_fbx(
            project,
            "import_fbx",
            input_path=owned_source.relative_to(project.root),
            scene_path=intermediate.relative_to(project.root),
            status_callback=status,
            cancel_event=cancel_event,
        )
        if not native_result.ok:
            raise RuntimeError(
                "；".join(native_result.errors or ["内置 FBX 引擎未能导入模型。"])
            )
    if status:
        status("正在分析 Renderer、Mesh、材质和骨骼...")
    model = (
        load_native_scene_model(intermediate)
        if suffix == ".fbx"
        else load_gltf_model(intermediate)
    )
    document = ImportedModelDocument(
        source_path=owned_source.relative_to(project.root).as_posix(),
        source_sha256=sha256_file(owned_source),
        intermediate_path=intermediate.relative_to(project.root).as_posix(),
        renderers=[
            {
                "id": renderer.resource_id or f"renderer:{renderer.node_index}",
                "node_id": renderer.node_index,
                "name": renderer.node_name,
                "path": renderer.hierarchy_path,
                "skin_index": renderer.skin_index,
                "primitive_count": len(renderer.primitives),
                "vertex_count": sum(len(item.positions) for item in renderer.primitives),
                "index_count": sum(len(item.indices) for item in renderer.primitives),
                "material_slots": [item.material_index for item in renderer.primitives],
                "morph_targets": sum(item.morph_targets for item in renderer.primitives),
            }
            for renderer in model.renderers
        ],
        bones=[
            {
                "node_index": item.node_index,
                "name": item.name,
                "path": item.hierarchy_path,
                "parent_index": item.parent_index,
            }
            for item in model.bones
        ],
        materials=[
            {"index": index, "name": str(item.get("name") or f"Material_{index}")}
            for index, item in enumerate(model.materials)
        ],
        textures=[str(item.get("name") or item.get("uri") or "") for item in model.images],
        warnings=list(model.warnings),
    )
    project.imported_models = [document]
    summary = native_result.summary if native_result is not None else {}
    scene_morphs = [
        {
            "renderer_id": renderer.resource_id or f"renderer:{renderer.node_index}",
            "channels": [
                dict(channel)
                for primitive in renderer.primitives
                for channel in primitive.morph_channels
            ],
        }
        for renderer in model.renderers
        if any(primitive.morph_channels for primitive in renderer.primitives)
    ]
    project.imported_scenes = [
        ImportedSceneDocument(
            resource_id=document.resource_id,
            source_path=document.source_path,
            source_sha256=document.source_sha256,
            scene_cache_path=intermediate.relative_to(project.root).as_posix(),
            scene_cache_sha256=sha256_file(intermediate),
            engine="ufbx" if suffix == ".fbx" else "gltf_native",
            engine_version="0.0.5" if suffix == ".fbx" else "2.0",
            source_format=suffix.lstrip("."),
            nodes=list(summary.get("nodes") or model.nodes),
            renderers=list(summary.get("renderers") or document.renderers),
            skins=list(summary.get("skins") or model.skins),
            morphs=list(summary.get("morphs") or scene_morphs),
            materials=list(summary.get("materials") or document.materials),
            textures=list(summary.get("textures") or []),
            animations=list(summary.get("animations") or model.animations),
            warnings=list(model.warnings),
        )
    ]
    project.structural_operations = [
        BundleStructuralOperation(
            operation_type="replace_renderer" if index == 0 else "add_renderer",
            target_path=project.builtin_template.renderer_path if index == 0 else "",
            source_resource_id=document.resource_id,
            payload={
                "source_renderer_index": index,
                "source_renderer_id": renderer.resource_id or str(index),
            },
            enabled=True,
            confirmed=False,
        )
        for index, renderer in enumerate(model.renderers)
    ]
    project.renderer_operations = [
        RendererEditOperation(
            operation_type="replace_full" if index == 0 else "add_renderer",
            source_scene_id=document.resource_id,
            source_renderer_id=renderer.resource_id or str(index),
            target_renderer_path=(
                project.builtin_template.renderer_path if index == 0 else ""
            ),
            target_parent_path=(
                project.builtin_template.merge_parent if index > 0 else ""
            ),
            enabled=True,
            confirmed=False,
        )
        for index, renderer in enumerate(model.renderers)
    ]
    project.bundle_patch_artifact.stale = True
    project.build_options.pop("bundle_outputs", None)
    save_mod_project(project)
    return document, model, conversion


def load_project_model(project: ModProject, resource_id: str = "") -> GltfModel:
    scene_candidates = [
        item
        for item in project.imported_scenes
        if not resource_id or item.resource_id == resource_id
    ]
    if len(scene_candidates) == 1:
        scene = scene_candidates[0]
        source_file = ensure_within_workspace(project.root, scene.source_path)
        if sha256_file(source_file) != scene.source_sha256:
            raise RuntimeError("项目来源模型已发生变化，请重新导入。")
        cache = ensure_within_workspace(project.root, scene.scene_cache_path)
        if scene.scene_cache_sha256 and sha256_file(cache) != scene.scene_cache_sha256:
            raise RuntimeError("项目场景缓存已发生变化，请重新导入。")
        if scene.engine == "ufbx":
            return load_native_scene_model(cache)
        if cache.suffix.casefold() in {".glb", ".gltf"}:
            return load_gltf_model(cache)
    candidates = [
        item
        for item in project.imported_models
        if not resource_id or item.resource_id == resource_id
    ]
    if len(candidates) != 1:
        raise ValueError("项目模型必须唯一。")
    document = candidates[0]
    source = ensure_within_workspace(project.root, document.intermediate_path)
    if sha256_file(ensure_within_workspace(project.root, document.source_path)) != document.source_sha256:
        raise RuntimeError("项目来源模型已发生变化，请重新导入。")
    return load_gltf_model(source)
