from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


FBX_VERSION = 7400
FBX_TICKS_PER_SECOND = 46_186_158_000
_BINARY_HEADER = b"Kaydara FBX Binary  \x00\x1a\x00" + struct.pack("<I", FBX_VERSION)
_FOOTER_MAGIC_1 = bytes.fromhex("fabcab09d0c8d466b176fb831cf7267e")
_FOOTER_MAGIC_2 = bytes.fromhex("f85a8c6adef5d97eece90ce3758f290b")


@dataclass(frozen=True)
class _Array:
    type_code: str
    values: tuple[Any, ...]


@dataclass(frozen=True)
class _ObjectName:
    type_name: str
    name: str


@dataclass
class _Node:
    name: str
    props: list[Any] = field(default_factory=list)
    children: list["_Node"] = field(default_factory=list)


class _IdAllocator:
    def __init__(self, start: int = 1_000_000):
        self._next = start

    def take(self) -> int:
        value = self._next
        self._next += 1
        return value


def _n(name: str, *props: Any, children: Iterable[_Node] = ()) -> _Node:
    return _Node(name, list(props), list(children))


def _arr(type_code: str, values: Iterable[Any]) -> _Array:
    return _Array(type_code, tuple(values))


def _object_name(type_name: str, name: Any) -> _ObjectName:
    return _ObjectName(type_name, str(name or type_name))


def _flat(values: Iterable[Iterable[Any]]) -> list[Any]:
    return [value for row in values for value in row]


def _quat_to_euler(quat: list[float]) -> list[float]:
    x, y, z, w = (quat + [0.0, 0.0, 0.0, 1.0])[:4]
    sinr_cosp = 2.0 * (w * x + y * z)
    cosr_cosp = 1.0 - 2.0 * (x * x + y * y)
    rx = math.atan2(sinr_cosp, cosr_cosp)
    sinp = 2.0 * (w * y - z * x)
    ry = math.copysign(math.pi / 2.0, sinp) if abs(sinp) >= 1.0 else math.asin(sinp)
    siny_cosp = 2.0 * (w * z + x * y)
    cosy_cosp = 1.0 - 2.0 * (y * y + z * z)
    rz = math.atan2(siny_cosp, cosy_cosp)
    return [math.degrees(rx), math.degrees(ry), math.degrees(rz)]


def _invert_matrix4(values: list[float]) -> list[float]:
    if len(values) != 16:
        return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    matrix = [
        [float(values[column * 4 + row]) for column in range(4)]
        for row in range(4)
    ]
    augmented = [
        [
            *matrix[row],
            *(1.0 if row == column else 0.0 for column in range(4)),
        ]
        for row in range(4)
    ]
    for column in range(4):
        pivot = max(
            range(column, 4), key=lambda row: abs(augmented[row][column])
        )
        if abs(augmented[pivot][column]) <= 1e-12:
            raise ValueError("FBX Skin Bind Pose 矩阵不可逆。")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(4):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                augmented[row][index] - factor * augmented[column][index]
                for index in range(8)
            ]
    inverse = [row[4:] for row in augmented]
    return [inverse[row][column] for column in range(4) for row in range(4)]


def _properties70(properties: list[tuple[str, str, str, str, list[Any]]]) -> _Node:
    return _n(
        "Properties70",
        children=[
            _n("P", name, type_name, label, flags, *values)
            for name, type_name, label, flags, values in properties
        ],
    )


def _model_node(model_id: int, node: dict[str, Any], model_type: str) -> _Node:
    transform = node.get("local_transform") or {}
    translation = [float(value) for value in transform.get("translation", [0, 0, 0])]
    rotation = _quat_to_euler([float(value) for value in transform.get("rotation", [0, 0, 0, 1])])
    scale = [float(value) for value in transform.get("scale", [1, 1, 1])]
    return _n(
        "Model",
        model_id,
        _object_name("Model", node.get("name") or "Node"),
        model_type,
        children=[
            _n("Version", 232),
            _properties70(
                [
                    ("Lcl Translation", "Lcl Translation", "", "A", translation),
                    ("Lcl Rotation", "Lcl Rotation", "", "A", rotation),
                    ("Lcl Scaling", "Lcl Scaling", "", "A", scale),
                    ("Visibility", "Visibility", "", "A", [1.0 if node.get("visible", True) else 0.0]),
                ]
            ),
            _n("Shading", True),
            _n("Culling", "CullingOff"),
        ],
    )


def _geometry_node(geometry_id: int, renderer: dict[str, Any]) -> tuple[_Node, dict[str, Any]]:
    positions: list[list[float]] = []
    normals: list[list[float]] = []
    tangents: list[list[float]] = []
    colors: list[list[float]] = []
    uv_sets: list[list[list[float]]] = []
    polygon_indices: list[int] = []
    polygon_materials: list[int] = []
    primitive_offsets: list[int] = []
    for primitive_index, primitive in enumerate(renderer.get("primitives", [])):
        primitive_offsets.append(len(positions))
        local_positions = [list(map(float, row)) for row in primitive.get("positions", [])]
        positions.extend(local_positions)
        normals.extend([list(map(float, row[:3])) for row in primitive.get("normals", [])])
        tangents.extend([list(map(float, row[:3])) for row in primitive.get("tangents", [])])
        colors.extend([list(map(float, row[:4])) for row in primitive.get("colors", [])])
        while len(uv_sets) < len(primitive.get("uv_sets", [])):
            uv_sets.append([])
        for uv_index in range(len(uv_sets)):
            source = primitive.get("uv_sets", [])
            uv_sets[uv_index].extend(
                [list(map(float, row[:2])) for row in source[uv_index]]
                if uv_index < len(source)
                else [[0.0, 0.0] for _item in local_positions]
            )
        indices = [int(value) + primitive_offsets[-1] for value in primitive.get("indices", [])]
        for offset in range(0, len(indices), 3):
            if offset + 2 >= len(indices):
                break
            a, b, c = indices[offset : offset + 3]
            polygon_indices.extend([a, b, -c - 1])
            polygon_materials.append(primitive_index)
    children = [
        _n("GeometryVersion", 124),
        _n("Vertices", _arr("d", _flat(positions))),
        _n("PolygonVertexIndex", _arr("i", polygon_indices)),
    ]
    if normals:
        children.append(
            _n(
                "LayerElementNormal",
                0,
                children=[
                    _n("Version", 101),
                    _n("Name", ""),
                    _n("MappingInformationType", "ByPolygonVertex"),
                    _n("ReferenceInformationType", "Direct"),
                    _n("Normals", _arr("d", _flat(normals))),
                ],
            )
        )
    if tangents:
        children.append(
            _n(
                "LayerElementTangent",
                0,
                children=[
                    _n("Version", 101),
                    _n("Name", ""),
                    _n("MappingInformationType", "ByPolygonVertex"),
                    _n("ReferenceInformationType", "Direct"),
                    _n("Tangents", _arr("d", _flat(tangents))),
                ],
            )
        )
    for uv_index, values in enumerate(uv_sets[:4]):
        children.append(
            _n(
                "LayerElementUV",
                uv_index,
                children=[
                    _n("Version", 101),
                    _n("Name", f"UVSet{uv_index}"),
                    _n("MappingInformationType", "ByPolygonVertex"),
                    _n("ReferenceInformationType", "Direct"),
                    _n("UV", _arr("d", _flat(values))),
                ],
            )
        )
    if colors:
        children.append(
            _n(
                "LayerElementColor",
                0,
                children=[
                    _n("Version", 101),
                    _n("Name", "ColorSet0"),
                    _n("MappingInformationType", "ByPolygonVertex"),
                    _n("ReferenceInformationType", "Direct"),
                    _n("Colors", _arr("d", _flat(colors))),
                ],
            )
        )
    if polygon_materials:
        children.append(
            _n(
                "LayerElementMaterial",
                0,
                children=[
                    _n("Version", 101),
                    _n("Name", ""),
                    _n("MappingInformationType", "ByPolygon"),
                    _n("ReferenceInformationType", "IndexToDirect"),
                    _n("Materials", _arr("i", polygon_materials)),
                ],
            )
        )
    layer_elements = [_n("LayerElement", children=[_n("Type", "LayerElementNormal"), _n("TypedIndex", 0)])]
    if tangents:
        layer_elements.append(_n("LayerElement", children=[_n("Type", "LayerElementTangent"), _n("TypedIndex", 0)]))
    for uv_index in range(min(4, len(uv_sets))):
        layer_elements.append(_n("LayerElement", children=[_n("Type", "LayerElementUV"), _n("TypedIndex", uv_index)]))
    if colors:
        layer_elements.append(_n("LayerElement", children=[_n("Type", "LayerElementColor"), _n("TypedIndex", 0)]))
    if polygon_materials:
        layer_elements.append(_n("LayerElement", children=[_n("Type", "LayerElementMaterial"), _n("TypedIndex", 0)]))
    children.append(_n("Layer", 0, children=[_n("Version", 100), *layer_elements]))
    return (
        _n(
            "Geometry",
            geometry_id,
            _object_name("Geometry", renderer.get("mesh_name") or renderer.get("name") or "Mesh"),
            "Mesh",
            children=children,
        ),
        {
            "positions": positions,
            "primitive_offsets": primitive_offsets,
        },
    )


def _material_node(material_id: int, material: dict[str, Any]) -> _Node:
    props = material.get("properties") or {}
    diffuse = props.get("DiffuseColor") or props.get("Diffuse") or [0.8, 0.8, 0.8, 1.0]
    if not isinstance(diffuse, list):
        diffuse = [0.8, 0.8, 0.8, 1.0]
    return _n(
        "Material",
        material_id,
        _object_name("Material", material.get("name") or "Material"),
        "",
        children=[
            _n("Version", 102),
            _n("ShadingModel", material.get("shading_model") or "phong"),
            _n("MultiLayer", False),
            _properties70(
                [
                    ("DiffuseColor", "Color", "", "A", [*diffuse[:3]]),
                    ("DiffuseFactor", "Number", "", "A", [1.0]),
                    ("TransparencyFactor", "Number", "", "A", [0.0]),
                ]
            ),
        ],
    )


def _texture_nodes(
    allocator: _IdAllocator,
    texture: dict[str, Any],
) -> tuple[int, int, _Node, _Node]:
    video_id = allocator.take()
    texture_id = allocator.take()
    filename = str(texture.get("filename") or texture.get("relative_filename") or "")
    content = bytes.fromhex(str(texture.get("embedded_hex") or "")) if texture.get("embedded_hex") else b""
    video = _n(
        "Video",
        video_id,
        _object_name("Video", texture.get("name") or "Texture"),
        "Clip",
        children=[
            _n("Type", "Clip"),
            _properties70([]),
            _n("UseMipMap", False),
            _n("Filename", filename),
            _n("RelativeFilename", str(texture.get("relative_filename") or filename)),
            *([_n("Content", content)] if content else []),
        ],
    )
    tex = _n(
        "Texture",
        texture_id,
        _object_name("Texture", texture.get("name") or "Texture"),
        "TextureVideoClip",
        children=[
            _n("Type", "TextureVideoClip"),
            _n("Version", 202),
            _n("TextureName", f"Texture::{texture.get('name') or 'Texture'}"),
            _properties70([]),
            _n("Media", f"Video::{texture.get('name') or 'Texture'}"),
            _n("FileName", filename),
            _n("RelativeFilename", str(texture.get("relative_filename") or filename)),
            _n("ModelUVTranslation", 0.0, 0.0),
            _n("ModelUVScaling", 1.0, 1.0),
            _n("Texture_Alpha_Source", "None"),
            _n("Cropping", 0, 0, 0, 0),
        ],
    )
    return video_id, texture_id, video, tex


def _skin_and_morph_nodes(
    allocator: _IdAllocator,
    renderer: dict[str, Any],
    geometry_id: int,
    node_models: dict[int, int],
    geometry_info: dict[str, Any],
) -> tuple[list[_Node], list[tuple[str, int, int, str]], dict[int, int]]:
    nodes: list[_Node] = []
    connections: list[tuple[str, int, int, str]] = []
    blend_channel_ids: dict[int, int] = {}
    skin = renderer.get("skin") or {}
    joints = [int(value) for value in skin.get("joints", [])]
    if joints:
        skin_id = allocator.take()
        nodes.append(_n("Deformer", skin_id, _object_name("Deformer", f"Skin_{geometry_id}"), "Skin", children=[_n("Version", 101), _n("Link_DeformAcuracy", 50.0)]))
        connections.append(("OO", skin_id, geometry_id, ""))
        bind_poses = skin.get("inverse_bind_matrices") or []
        primitive_offsets = geometry_info["primitive_offsets"]
        for joint_index, node_id in enumerate(joints):
            cluster_id = allocator.take()
            indices: list[int] = []
            weights: list[float] = []
            for primitive_index, primitive in enumerate(renderer.get("primitives", [])):
                base = primitive_offsets[primitive_index]
                for vertex_index, (bone_indices, bone_weights) in enumerate(zip(primitive.get("joints", []), primitive.get("weights", []))):
                    for slot, bone_index in enumerate(bone_indices[:4]):
                        if int(bone_index) == joint_index and slot < len(bone_weights) and float(bone_weights[slot]) > 0.0:
                            indices.append(base + vertex_index)
                            weights.append(float(bone_weights[slot]))
            transform_link = (
                _invert_matrix4(bind_poses[joint_index])
                if joint_index < len(bind_poses)
                else [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
            )
            nodes.append(
                _n(
                    "Deformer",
                    cluster_id,
                    _object_name("SubDeformer", f"Cluster_{joint_index}"),
                    "Cluster",
                    children=[
                        _n("Version", 100),
                        _n("Indexes", _arr("i", indices)),
                        _n("Weights", _arr("d", weights)),
                        _n(
                            "Transform",
                            _arr(
                                "d",
                                bind_poses[joint_index]
                                if joint_index < len(bind_poses)
                                else [
                                    1,
                                    0,
                                    0,
                                    0,
                                    0,
                                    1,
                                    0,
                                    0,
                                    0,
                                    0,
                                    1,
                                    0,
                                    0,
                                    0,
                                    0,
                                    1,
                                ],
                            ),
                        ),
                        _n("TransformLink", _arr("d", transform_link)),
                    ],
                )
            )
            connections.append(("OO", cluster_id, skin_id, ""))
            if node_id in node_models:
                connections.append(("OO", node_models[node_id], cluster_id, ""))
    primitive_offsets = geometry_info["primitive_offsets"]
    all_channels = [
        (primitive_index, channel)
        for primitive_index, primitive in enumerate(renderer.get("primitives", []))
        for channel in primitive.get("morphs", [])
    ]
    if all_channels:
        blend_id = allocator.take()
        nodes.append(_n("Deformer", blend_id, _object_name("Deformer", f"BlendShape_{geometry_id}"), "BlendShape", children=[_n("Version", 100)]))
        connections.append(("OO", blend_id, geometry_id, ""))
        for primitive_index, channel in all_channels:
            channel_id = allocator.take()
            try:
                original_channel_id = int(str(channel.get("id") or "").split(":")[-1])
                blend_channel_ids[original_channel_id] = channel_id
            except ValueError:
                pass
            full_weights = [float(frame.get("full_weight", 100.0)) for frame in channel.get("frames", [])]
            nodes.append(
                _n(
                    "Deformer",
                    channel_id,
                    _object_name("SubDeformer", channel.get("name") or "BlendChannel"),
                    "BlendShapeChannel",
                    children=[
                        _n("Version", 100),
                        _n("DeformPercent", float(channel.get("weight", 0.0))),
                        _n("FullWeights", _arr("d", full_weights)),
                    ],
                )
            )
            connections.append(("OO", channel_id, blend_id, ""))
            primitive_base = primitive_offsets[primitive_index]
            for frame in channel.get("frames", []):
                shape_id = allocator.take()
                indices = [primitive_base + int(value) for value in frame.get("indices", [])]
                absolute_positions = []
                absolute_normals = []
                primitive = renderer["primitives"][primitive_index]
                for local_index, delta, normal_delta in zip(
                    frame.get("indices", []),
                    frame.get("position_deltas", []),
                    frame.get("normal_deltas", []),
                ):
                    base_position = primitive.get("positions", [])[int(local_index)]
                    base_normal = primitive.get("normals", [[0.0, 1.0, 0.0]])[int(local_index)]
                    absolute_positions.append([float(base_position[i]) + float(delta[i]) for i in range(3)])
                    absolute_normals.append([float(base_normal[i]) + float(normal_delta[i]) for i in range(3)])
                nodes.append(
                    _n(
                        "Geometry",
                        shape_id,
                        _object_name("Geometry", frame.get("name") or channel.get("name") or "Shape"),
                        "Shape",
                        children=[
                            _n("Version", 100),
                            _n("Indexes", _arr("i", indices)),
                            _n("Vertices", _arr("d", _flat(absolute_positions))),
                            _n("Normals", _arr("d", _flat(absolute_normals))),
                        ],
                    )
                )
                connections.append(("OO", shape_id, channel_id, ""))
    return nodes, connections, blend_channel_ids


def _animation_nodes(
    allocator: _IdAllocator,
    document: dict[str, Any],
    node_models: dict[int, int],
    blend_channel_ids: dict[int, int],
) -> tuple[list[_Node], list[tuple[str, int, int, str]]]:
    nodes: list[_Node] = []
    connections: list[tuple[str, int, int, str]] = []
    for animation in document.get("animations", []):
        stack_id = allocator.take()
        nodes.append(
            _n(
                "AnimationStack",
                stack_id,
                _object_name("AnimStack", animation.get("name") or "Take"),
                "",
                children=[
                    _properties70(
                        [
                            ("LocalStart", "KTime", "Time", "", [int(float(animation.get("time_begin", 0.0)) * FBX_TICKS_PER_SECOND)]),
                            ("LocalStop", "KTime", "Time", "", [int(float(animation.get("time_end", 0.0)) * FBX_TICKS_PER_SECOND)]),
                        ]
                    )
                ],
            )
        )
        for layer in animation.get("layers", []):
            layer_id = allocator.take()
            nodes.append(_n("AnimationLayer", layer_id, _object_name("AnimLayer", layer.get("name") or "Layer"), "", children=[_properties70([])]))
            connections.append(("OO", layer_id, stack_id, ""))
            for prop in layer.get("properties", []):
                element_id = int(prop.get("element_id", -1))
                target_id = node_models.get(element_id) or blend_channel_ids.get(element_id)
                if target_id is None:
                    continue
                prop_name = str(prop.get("property") or "")
                target_property = {
                    "Lcl Translation": "Lcl Translation",
                    "Lcl Rotation": "Lcl Rotation",
                    "Lcl Scaling": "Lcl Scaling",
                    "DeformPercent": "DeformPercent",
                }.get(prop_name, prop_name)
                curve_node_id = allocator.take()
                nodes.append(
                    _n(
                        "AnimationCurveNode",
                        curve_node_id,
                        _object_name("AnimCurveNode", f"{prop.get('element_name') or 'Node'}_{target_property}"),
                        "",
                        children=[_properties70([])],
                    )
                )
                connections.append(("OO", curve_node_id, layer_id, ""))
                connections.append(("OP", curve_node_id, target_id, target_property))
                for axis_index, keys in enumerate(prop.get("curves", [])):
                    if not keys:
                        continue
                    curve_id = allocator.take()
                    times = [int(float(key["time"]) * FBX_TICKS_PER_SECOND) for key in keys]
                    values = [float(key["value"]) for key in keys]
                    nodes.append(
                        _n(
                            "AnimationCurve",
                            curve_id,
                            _object_name("AnimCurve", f"{target_property}_{axis_index}"),
                            "",
                            children=[
                                _n("Default", float((prop.get("default") or [0.0, 0.0, 0.0])[axis_index] if axis_index < 3 else 0.0)),
                                _n("KeyVer", 4008),
                                _n("KeyTime", _arr("l", times)),
                                _n("KeyValueFloat", _arr("f", values)),
                                _n("KeyAttrFlags", _arr("i", [24836 for _item in keys])),
                                _n("KeyAttrDataFloat", _arr("f", [0.0, 0.0, 0.0, 0.0] * len(keys))),
                                _n("KeyAttrRefCount", _arr("i", [1 for _item in keys])),
                            ],
                        )
                    )
                    connections.append(("OP", curve_id, curve_node_id, f"d|{'XYZ'[axis_index] if axis_index < 3 else 'X'}"))
    return nodes, connections


def _build_document(document: dict[str, Any], *, morph_only: bool = False) -> list[_Node]:
    allocator = _IdAllocator()
    node_models: dict[int, int] = {}
    renderer_by_node = {int(item["node_id"]): item for item in document.get("renderers", [])}
    objects: list[_Node] = []
    connections: list[tuple[str, int, int, str]] = []
    for node in document.get("nodes", []):
        node_id = int(node["id"])
        model_id = allocator.take()
        node_models[node_id] = model_id
        attrib = str(node.get("attrib_type") or "").upper()
        model_type = "Mesh" if node_id in renderer_by_node else ("LimbNode" if "BONE" in attrib else "Null")
        objects.append(_model_node(model_id, node, model_type))
    for node in document.get("nodes", []):
        model_id = node_models[int(node["id"])]
        parent_id = node_models.get(int(node.get("parent_id", -1)), 0)
        connections.append(("OO", model_id, parent_id, ""))
    material_ids: dict[int, int] = {}
    for material in document.get("materials", []):
        material_id = allocator.take()
        material_ids[int(material.get("id", len(material_ids)))] = material_id
        objects.append(_material_node(material_id, material))
    texture_ids: dict[int, int] = {}
    for texture in document.get("textures", []):
        video_id, texture_id, video, tex = _texture_nodes(allocator, texture)
        texture_ids[int(texture.get("id", len(texture_ids)))] = texture_id
        objects.extend([video, tex])
        connections.append(("OO", video_id, texture_id, ""))
    blend_channel_ids: dict[int, int] = {}
    if not morph_only:
        renderers = document.get("renderers", [])
    else:
        renderers = [item for item in document.get("renderers", []) if any(p.get("morphs") for p in item.get("primitives", []))]
    for renderer in renderers:
        geometry_id = allocator.take()
        geometry, geometry_info = _geometry_node(geometry_id, renderer)
        objects.append(geometry)
        model_id = node_models[int(renderer["node_id"])]
        connections.append(("OO", geometry_id, model_id, ""))
        for primitive in renderer.get("primitives", []):
            material_index = int(primitive.get("material_index", -1))
            if 0 <= material_index < len(document.get("materials", [])):
                source_material = document["materials"][material_index]
                target_material = material_ids.get(int(source_material.get("id", material_index)))
                if target_material is not None:
                    connections.append(("OO", target_material, model_id, ""))
        extra_nodes, extra_connections, channels = _skin_and_morph_nodes(
            allocator, renderer, geometry_id, node_models, geometry_info
        )
        objects.extend(extra_nodes)
        connections.extend(extra_connections)
        blend_channel_ids.update(channels)
    for material in document.get("materials", []):
        target_material = material_ids.get(int(material.get("id", -1)))
        if target_material is None:
            continue
        for mapping in material.get("textures", []):
            target_texture = texture_ids.get(int(mapping.get("texture_id", -1)))
            if target_texture is not None:
                property_name = str(mapping.get("material_prop") or mapping.get("shader_prop") or "DiffuseColor")
                connections.append(("OP", target_texture, target_material, property_name))
    animation_nodes, animation_connections = _animation_nodes(
        allocator, document, node_models, blend_channel_ids
    )
    objects.extend(animation_nodes)
    connections.extend(animation_connections)
    definitions: dict[str, int] = {}
    for obj in objects:
        definitions[obj.name] = definitions.get(obj.name, 0) + 1
    definition_children = [_n("Version", 100), _n("Count", len(objects))]
    for type_name, count in sorted(definitions.items()):
        definition_children.append(_n("ObjectType", type_name, children=[_n("Count", count)]))
    connection_nodes = [
        _n("C", kind, source, target, *([property_name] if property_name else []))
        for kind, source, target, property_name in connections
    ]
    return [
        _n(
            "FBXHeaderExtension",
            children=[
                _n("FBXHeaderVersion", 1003),
                _n("FBXVersion", FBX_VERSION),
                _n("EncryptionType", 0),
                _n("Creator", "Onion Protocol FBX Engine"),
            ],
        ),
        _n(
            "GlobalSettings",
            children=[
                _n("Version", 1000),
                _properties70(
                    [
                        ("UpAxis", "int", "Integer", "", [1]),
                        ("UpAxisSign", "int", "Integer", "", [1]),
                        ("FrontAxis", "int", "Integer", "", [2]),
                        ("FrontAxisSign", "int", "Integer", "", [1]),
                        ("CoordAxis", "int", "Integer", "", [0]),
                        ("CoordAxisSign", "int", "Integer", "", [1]),
                        ("UnitScaleFactor", "double", "Number", "", [100.0]),
                        ("OriginalUnitScaleFactor", "double", "Number", "", [100.0]),
                    ]
                ),
            ],
        ),
        _n("Documents", children=[_n("Count", 1), _n("Document", allocator.take(), "Scene", "Scene", children=[_properties70([]), _n("RootNode", 0)])]),
        _n("References"),
        _n("Definitions", children=definition_children),
        _n("Objects", children=objects),
        _n("Connections", children=connection_nodes),
        _n("Takes", children=[_n("Current", "")]),
    ]


def _escape(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _ascii_scalar(value: Any) -> str:
    if isinstance(value, _ObjectName):
        return _escape(f"{value.type_name}::{value.name}")
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, str):
        return _escape(value)
    if isinstance(value, bytes):
        return _escape(value.hex())
    if isinstance(value, float):
        if not math.isfinite(value):
            value = 0.0
        return format(value, ".17g")
    return str(int(value))


def _write_ascii_node(handle: Any, node: _Node, depth: int) -> None:
    indent = "\t" * depth
    if len(node.props) == 1 and isinstance(node.props[0], _Array):
        array = node.props[0]
        handle.write(f"{indent}{node.name}: *{len(array.values)} {{\n")
        handle.write(f"{indent}\ta: {','.join(_ascii_scalar(value) for value in array.values)}\n")
        handle.write(f"{indent}}}\n")
        return
    props = ", ".join(_ascii_scalar(value) for value in node.props)
    if not node.props and not node.children and node.name in {
        "Properties70",
        "References",
    }:
        handle.write(f"{indent}{node.name}:  {{\n{indent}}}\n")
        return
    separator = ": " if node.props or node.children else ":"
    handle.write(f"{indent}{node.name}{separator}{props}")
    if node.children:
        handle.write(" {\n")
        for child in node.children:
            _write_ascii_node(handle, child, depth + 1)
        handle.write(f"{indent}}}\n")
    else:
        handle.write("\n")


def _encode_property(value: Any) -> bytes:
    if isinstance(value, _Array):
        type_code = value.type_code
        formats = {"b": "B", "i": "i", "l": "q", "f": "f", "d": "d"}
        if type_code not in formats:
            raise ValueError(f"不支持的 FBX 数组类型：{type_code}")
        raw = struct.pack("<" + formats[type_code] * len(value.values), *value.values) if value.values else b""
        return type_code.encode("ascii") + struct.pack("<III", len(value.values), 0, len(raw)) + raw
    if isinstance(value, bool):
        return b"C" + (b"\x01" if value else b"\x00")
    if isinstance(value, int):
        return b"L" + struct.pack("<q", value)
    if isinstance(value, float):
        return b"D" + struct.pack("<d", value if math.isfinite(value) else 0.0)
    if isinstance(value, bytes):
        return b"R" + struct.pack("<I", len(value)) + value
    if isinstance(value, _ObjectName):
        raw = value.name.encode("utf-8") + b"\x00\x01" + value.type_name.encode("utf-8")
        return b"S" + struct.pack("<I", len(raw)) + raw
    raw = str(value).encode("utf-8")
    return b"S" + struct.pack("<I", len(raw)) + raw


def _binary_node_size(node: _Node) -> int:
    props = b"".join(_encode_property(value) for value in node.props)
    children = sum(_binary_node_size(child) for child in node.children)
    return 13 + len(node.name.encode("utf-8")) + len(props) + children + (13 if node.children else 0)


def _write_binary_node(handle: Any, node: _Node, offset: int) -> int:
    name = node.name.encode("utf-8")
    props = b"".join(_encode_property(value) for value in node.props)
    size = _binary_node_size(node)
    end_offset = offset + size
    handle.write(struct.pack("<IIIB", end_offset, len(node.props), len(props), len(name)))
    handle.write(name)
    handle.write(props)
    current = offset + 13 + len(name) + len(props)
    for child in node.children:
        current = _write_binary_node(handle, child, current)
    if node.children:
        handle.write(b"\0" * 13)
        current += 13
    if current != end_offset:
        raise RuntimeError("FBX Binary 节点长度计算错误。")
    return current


def _write_binary(path: Path, nodes: list[_Node]) -> None:
    with path.open("wb") as handle:
        handle.write(_BINARY_HEADER)
        offset = len(_BINARY_HEADER)
        for node in nodes:
            offset = _write_binary_node(handle, node, offset)
        handle.write(b"\0" * 13)
        handle.write(_FOOTER_MAGIC_1)
        handle.write(struct.pack("<I", 0))
        while handle.tell() % 16:
            handle.write(b"\0")
        handle.write(struct.pack("<I", FBX_VERSION))
        handle.write(b"\0" * 120)
        handle.write(_FOOTER_MAGIC_2)


def export_scene_fbx(
    document: dict[str, Any],
    output_path: str | Path,
    *,
    binary: bool = True,
    morph_only: bool = False,
) -> Path:
    target = Path(output_path).resolve()
    if target.suffix.casefold() != ".fbx":
        raise ValueError("FBX 导出路径必须使用 .fbx 扩展名。")
    target.parent.mkdir(parents=True, exist_ok=True)
    nodes = _build_document(document, morph_only=morph_only)
    temporary = target.with_name(target.name + ".pending")
    try:
        if binary:
            _write_binary(temporary, nodes)
        else:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write("; FBX 7.4.0 project file\n")
                handle.write("; Created by Onion Protocol FBX Engine\n\n")
                for node in nodes:
                    _write_ascii_node(handle, node, 0)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
