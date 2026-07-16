from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any


_COMPONENT_FORMATS = {
    5123: "H",
    5125: "I",
    5126: "f",
}
_TYPE_WIDTHS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT4": 16,
}


def export_scene_glb(document: dict[str, Any], destination: str | Path) -> Path:
    target = Path(destination).resolve()
    if target.suffix.casefold() != ".glb":
        raise ValueError("glTF 二进制导出路径必须使用 .glb 扩展名。")
    binary = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []

    def align() -> None:
        while len(binary) % 4:
            binary.append(0)

    def accessor(
        values: list[Any],
        component_type: int,
        value_type: str,
        *,
        target_type: int | None = 34962,
        include_bounds: bool = False,
    ) -> int:
        width = _TYPE_WIDTHS[value_type]
        rows = [list(value) if isinstance(value, (list, tuple)) else [value] for value in values]
        flattened = [item for row in rows for item in row]
        if any(len(row) != width for row in rows):
            raise ValueError(f"glTF {value_type} 数据宽度不一致。")
        align()
        offset = len(binary)
        if flattened:
            binary.extend(
                struct.pack(
                    "<" + _COMPONENT_FORMATS[component_type] * len(flattened),
                    *flattened,
                )
            )
        view_index = len(buffer_views)
        view = {
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(binary) - offset,
        }
        if target_type is not None:
            view["target"] = target_type
        buffer_views.append(view)
        item = {
            "bufferView": view_index,
            "componentType": component_type,
            "count": len(rows),
            "type": value_type,
        }
        if include_bounds and rows:
            item["min"] = [min(row[index] for row in rows) for index in range(width)]
            item["max"] = [max(row[index] for row in rows) for index in range(width)]
        accessors.append(item)
        return len(accessors) - 1

    source_nodes = list(document.get("nodes", []))
    node_index_by_id = {
        int(node.get("id", index)): index for index, node in enumerate(source_nodes)
    }
    nodes: list[dict[str, Any]] = []
    for node in source_nodes:
        transform = node.get("local_transform") or {}
        output = {
            "name": str(node.get("name") or "Node"),
            "translation": [
                float(value)
                for value in transform.get("translation", [0.0, 0.0, 0.0])
            ],
            "rotation": [
                float(value)
                for value in transform.get("rotation", [0.0, 0.0, 0.0, 1.0])
            ],
            "scale": [
                float(value) for value in transform.get("scale", [1.0, 1.0, 1.0])
            ],
        }
        nodes.append(output)
    for node, output in zip(source_nodes, nodes):
        node_id = int(node.get("id", -1))
        children = [
            node_index_by_id[int(child.get("id", -1))]
            for child in source_nodes
            if int(child.get("parent_id", -1)) == node_id
            and int(child.get("id", -1)) in node_index_by_id
        ]
        if children:
            output["children"] = children
    materials = [
        {
            "name": str(item.get("name") or "Material"),
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.5,
            },
        }
        for item in document.get("materials", [])
    ]
    meshes = []
    skins = []
    morph_targets_by_id: dict[int, tuple[int, int, int]] = {}
    for renderer in document.get("renderers", []):
        primitives = []
        target_names: list[str] = []
        for primitive in renderer.get("primitives", []):
            attributes = {
                "POSITION": accessor(
                    list(primitive.get("positions", [])),
                    5126,
                    "VEC3",
                    include_bounds=True,
                )
            }
            for semantic, values, value_type in (
                ("NORMAL", primitive.get("normals", []), "VEC3"),
                ("TANGENT", primitive.get("tangents", []), "VEC4"),
                ("COLOR_0", primitive.get("colors", []), "VEC4"),
            ):
                if values:
                    attributes[semantic] = accessor(list(values), 5126, value_type)
            for uv_index, values in enumerate(primitive.get("uv_sets", [])[:4]):
                if values:
                    attributes[f"TEXCOORD_{uv_index}"] = accessor(
                        list(values), 5126, "VEC2"
                    )
            if primitive.get("joints") and primitive.get("weights"):
                attributes["JOINTS_0"] = accessor(
                    list(primitive["joints"]), 5123, "VEC4"
                )
                attributes["WEIGHTS_0"] = accessor(
                    list(primitive["weights"]), 5126, "VEC4"
                )
            output_primitive = {
                "attributes": attributes,
                "indices": accessor(
                    list(primitive.get("indices", [])),
                    5125,
                    "SCALAR",
                    target_type=34963,
                ),
                "mode": 4,
            }
            material_index = int(primitive.get("material_index", -1))
            if 0 <= material_index < len(materials):
                output_primitive["material"] = material_index
            morph_targets = []
            vertex_count = len(primitive.get("positions", []))
            for channel in primitive.get("morphs", []):
                for frame in channel.get("frames", []):
                    position_values = [[0.0, 0.0, 0.0] for _item in range(vertex_count)]
                    normal_values = [[0.0, 0.0, 0.0] for _item in range(vertex_count)]
                    tangent_values = [[0.0, 0.0, 0.0] for _item in range(vertex_count)]
                    for offset, vertex_index in enumerate(frame.get("indices", [])):
                        vertex_index = int(vertex_index)
                        if not (0 <= vertex_index < vertex_count):
                            raise ValueError("Morph 顶点索引超出 primitive 范围。")
                        for source_key, destination_values in (
                            ("position_deltas", position_values),
                            ("normal_deltas", normal_values),
                            ("tangent_deltas", tangent_values),
                        ):
                            source = frame.get(source_key, [])
                            if offset < len(source):
                                destination_values[vertex_index] = list(source[offset])[:3]
                    target_attributes = {
                        "POSITION": accessor(position_values, 5126, "VEC3")
                    }
                    if any(any(abs(value) > 1e-12 for value in row) for row in normal_values):
                        target_attributes["NORMAL"] = accessor(
                            normal_values, 5126, "VEC3"
                        )
                    if any(any(abs(value) > 1e-12 for value in row) for row in tangent_values):
                        target_attributes["TANGENT"] = accessor(
                            tangent_values, 5126, "VEC3"
                        )
                    morph_targets.append(target_attributes)
                    target_names.append(
                        str(frame.get("name") or channel.get("name") or "Morph")
                    )
            if morph_targets:
                output_primitive["targets"] = morph_targets
            primitives.append(output_primitive)
        mesh = {"name": str(renderer.get("mesh_name") or renderer.get("name") or "Mesh"), "primitives": primitives}
        if target_names:
            mesh["weights"] = [0.0] * len(target_names)
            mesh["extras"] = {"targetNames": target_names}
        mesh_index = len(meshes)
        meshes.append(mesh)
        node_index = node_index_by_id[int(renderer["node_id"])]
        target_count = len(target_names)
        for target_index, channel in enumerate(
            channel
            for primitive in renderer.get("primitives", [])
            for channel in primitive.get("morphs", [])
        ):
            try:
                channel_id = int(str(channel.get("id") or "").split(":")[-1])
            except ValueError:
                continue
            morph_targets_by_id[channel_id] = (
                node_index,
                target_index,
                target_count,
            )
        nodes[node_index]["mesh"] = mesh_index
        skin = renderer.get("skin") or {}
        joints = [node_index_by_id[int(value)] for value in skin.get("joints", []) if int(value) in node_index_by_id]
        if joints:
            skin_item = {"joints": joints, "skeleton": joints[0]}
            matrices = list(skin.get("inverse_bind_matrices", []))
            if matrices:
                skin_item["inverseBindMatrices"] = accessor(
                    matrices, 5126, "MAT4", target_type=34962
                )
            nodes[node_index]["skin"] = len(skins)
            skins.append(skin_item)

    def sample(keys: list[dict[str, Any]], time: float, default: float) -> float:
        if not keys:
            return default
        ordered = sorted(keys, key=lambda item: float(item.get("time", 0.0)))
        if time <= float(ordered[0].get("time", 0.0)):
            return float(ordered[0].get("value", default))
        if time >= float(ordered[-1].get("time", 0.0)):
            return float(ordered[-1].get("value", default))
        for left, right in zip(ordered, ordered[1:]):
            left_time = float(left.get("time", 0.0))
            right_time = float(right.get("time", 0.0))
            if left_time <= time <= right_time:
                amount = (time - left_time) / max(right_time - left_time, 1e-12)
                return float(left.get("value", default)) * (1.0 - amount) + float(
                    right.get("value", default)
                ) * amount
        return default

    def curve_times(curves: list[list[dict[str, Any]]]) -> list[float]:
        return sorted(
            {
                float(key.get("time", 0.0))
                for curve in curves
                for key in curve
            }
            or {0.0}
        )

    def euler_quaternion(values: list[float]) -> list[float]:
        rx, ry, rz = (math.radians(value) * 0.5 for value in values[:3])
        sx, cx = math.sin(rx), math.cos(rx)
        sy, cy = math.sin(ry), math.cos(ry)
        sz, cz = math.sin(rz), math.cos(rz)
        return [
            sx * cy * cz - cx * sy * sz,
            cx * sy * cz + sx * cy * sz,
            cx * cy * sz - sx * sy * cz,
            cx * cy * cz + sx * sy * sz,
        ]

    animations: list[dict[str, Any]] = []
    for animation_source in document.get("animations", []):
        output_animation: dict[str, Any] = {
            "name": str(animation_source.get("name") or "Animation"),
            "samplers": [],
            "channels": [],
        }
        morph_properties: dict[int, dict[int, dict[str, Any]]] = {}
        for layer in animation_source.get("layers", []):
            for prop in layer.get("properties", []):
                element_id = int(prop.get("element_id", -1))
                property_name = str(prop.get("property") or "")
                curves = [list(item or []) for item in prop.get("curves", [])]
                if property_name == "DeformPercent" and element_id in morph_targets_by_id:
                    node_index, target_index, _target_count = morph_targets_by_id[
                        element_id
                    ]
                    morph_properties.setdefault(node_index, {})[target_index] = prop
                    continue
                if element_id not in node_index_by_id:
                    continue
                node_index = node_index_by_id[element_id]
                target_path = {
                    "Lcl Translation": "translation",
                    "Lcl Scaling": "scale",
                    "Lcl Rotation": "rotation",
                    "Lcl Quaternion": "rotation",
                }.get(property_name)
                if target_path is None:
                    continue
                times = curve_times(curves)
                default = list(prop.get("default") or [])
                if property_name == "Lcl Quaternion":
                    rows = [
                        [
                            sample(
                                curves[axis] if axis < len(curves) else [],
                                time,
                                float(default[axis])
                                if axis < len(default)
                                else (1.0 if axis == 3 else 0.0),
                            )
                            for axis in range(4)
                        ]
                        for time in times
                    ]
                else:
                    vectors = [
                        [
                            sample(
                                curves[axis] if axis < len(curves) else [],
                                time,
                                float(default[axis])
                                if axis < len(default)
                                else (1.0 if target_path == "scale" else 0.0),
                            )
                            for axis in range(3)
                        ]
                        for time in times
                    ]
                    rows = (
                        [euler_quaternion(values) for values in vectors]
                        if property_name == "Lcl Rotation"
                        else vectors
                    )
                input_index = accessor(
                    times, 5126, "SCALAR", target_type=None, include_bounds=True
                )
                output_index = accessor(
                    rows,
                    5126,
                    "VEC4" if target_path == "rotation" else "VEC3",
                    target_type=None,
                )
                sampler_index = len(output_animation["samplers"])
                output_animation["samplers"].append(
                    {"input": input_index, "output": output_index, "interpolation": "LINEAR"}
                )
                output_animation["channels"].append(
                    {
                        "sampler": sampler_index,
                        "target": {"node": node_index, "path": target_path},
                    }
                )
        for node_index, target_properties in morph_properties.items():
            target_count = max(
                [
                    value[2]
                    for value in morph_targets_by_id.values()
                    if value[0] == node_index
                ]
                or [0]
            )
            times = curve_times(
                [
                    list((prop.get("curves") or [[]])[0])
                    for prop in target_properties.values()
                ]
            )
            rows = []
            for time in times:
                for target_index in range(target_count):
                    prop = target_properties.get(target_index, {})
                    keys = list((prop.get("curves") or [[]])[0]) if prop else []
                    rows.append(sample(keys, time, 0.0) / 100.0)
            input_index = accessor(
                times, 5126, "SCALAR", target_type=None, include_bounds=True
            )
            output_index = accessor(rows, 5126, "SCALAR", target_type=None)
            sampler_index = len(output_animation["samplers"])
            output_animation["samplers"].append(
                {"input": input_index, "output": output_index, "interpolation": "LINEAR"}
            )
            output_animation["channels"].append(
                {
                    "sampler": sampler_index,
                    "target": {"node": node_index, "path": "weights"},
                }
            )
        if output_animation["channels"]:
            animations.append(output_animation)
    roots = [
        index
        for index, node in enumerate(source_nodes)
        if int(node.get("parent_id", -1)) not in node_index_by_id
    ]
    gltf = {
        "asset": {"version": "2.0", "generator": "Onion Protocol"},
        "scene": 0,
        "scenes": [{"nodes": roots}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "skins": skins,
        "animations": animations,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": len(binary)}],
    }
    json_chunk = json.dumps(
        gltf, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    while len(json_chunk) % 4:
        json_chunk += b" "
    align()
    total_length = 12 + 8 + len(json_chunk) + 8 + len(binary)
    output = bytearray(struct.pack("<4sII", b"glTF", 2, total_length))
    output.extend(struct.pack("<I4s", len(json_chunk), b"JSON"))
    output.extend(json_chunk)
    output.extend(struct.pack("<I4s", len(binary), b"BIN\0"))
    output.extend(binary)
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = target.with_name(target.name + ".pending")
    try:
        pending.write_bytes(output)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    return target
