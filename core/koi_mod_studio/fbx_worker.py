from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any


PROTOCOL_VERSION = 1
UFBX_PYTHON_VERSION = "0.0.5"
PROGRESS_PREFIX = "ONION_FBX_PROGRESS:"
MAX_EMBEDDED_TEXTURE_BYTES = 64 * 1024 * 1024
_PROCESS_SCENES: list[Any] = []
_PROCESS_WRAPPERS: list[Any] = []


def _enum(value: Any) -> str:
    return str(getattr(value, "name", value or ""))


def _vec(value: Any, width: int) -> list[float]:
    names = ("x", "y", "z", "w")
    return [float(getattr(value, names[index], 0.0)) for index in range(width)]


def _matrix(value: Any) -> list[float]:
    # ufbx matrices expose column vectors.  Store glTF-compatible column-major
    # values so the existing Unity 5.6 writer can consume them directly.
    result: list[float] = []
    for column in ("cols", "columns"):
        values = getattr(value, column, None)
        if values is not None:
            for item in values:
                result.extend(_vec(item, 4))
            if len(result) == 16:
                return result
            result.clear()
    for column in range(4):
        item = getattr(value, f"c{column}", None)
        if item is not None:
            vector = _vec(item, 3)
            result.extend([*vector, 1.0 if column == 3 else 0.0])
    if len(result) == 16:
        return result
    try:
        flat = [float(item) for item in value]
        if len(flat) == 16:
            return flat
    except Exception:
        pass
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


def _transform(value: Any) -> dict[str, list[float]]:
    return {
        "translation": _vec(value.translation, 3),
        "rotation": _vec(value.rotation, 4),
        "scale": _vec(value.scale, 3),
    }


def _attribute(attribute: Any, polygon_vertex: int, width: int, default: list[float]) -> list[float]:
    if attribute is None or not bool(getattr(attribute, "exists", False)):
        return list(default)
    indices = attribute.indices
    index = int(indices[polygon_vertex]) if len(indices) > polygon_vertex else polygon_vertex
    values = attribute.values
    if index < 0 or index >= len(values):
        return list(default)
    return _vec(values[index], width)


def _node_paths(scene: Any, nodes: list[Any] | None = None) -> tuple[dict[int, str], dict[int, int]]:
    paths: dict[int, str] = {}
    parents: dict[int, int] = {}
    names: dict[int, str] = {}
    # Keep every Node wrapper alive together.  ufbx-python 0.0.5 interns
    # element wrappers and may otherwise reuse a temporary parent wrapper for
    # the next element in a sequential loop.
    node_list = nodes if nodes is not None else list(scene.nodes)
    for node in node_list[1:]:
        element_id = int(node.element_id)
        names[element_id] = str(node.name or f"Node_{element_id}")
        parent = node.parent
        parent_id = int(parent.element_id) if parent is not None else -1
        parents[element_id] = parent_id if parent_id in names else -1

    def build(element_id: int, stack: set[int]) -> str:
        if element_id in paths:
            return paths[element_id]
        if element_id in stack:
            raise ValueError(f"FBX 节点层级形成循环：{names.get(element_id, element_id)}")
        parent_id = parents.get(element_id, -1)
        name = names.get(element_id, f"Node_{element_id}")
        paths[element_id] = (
            f"{build(parent_id, stack | {element_id})}/{name}"
            if parent_id >= 0
            else name
        )
        return paths[element_id]

    for element_id in names:
        build(element_id, set())
    return paths, parents


def _skin_data(mesh: Any) -> dict[str, Any]:
    if not mesh.skin_deformers:
        return {}
    skin = mesh.skin_deformers[0]
    joints = []
    bind_poses = []
    for cluster in skin.clusters:
        bone = cluster.bone_node
        joints.append(int(bone.element_id) if bone is not None else -1)
        bind_poses.append(_matrix(cluster.geometry_to_bone))
    vertices: list[list[list[float | int]]] = []
    for skin_vertex in skin.vertices:
        pairs: list[tuple[int, float]] = []
        begin = int(skin_vertex.weight_begin)
        end = begin + int(skin_vertex.num_weights)
        for index in range(begin, min(end, len(skin.weights))):
            weight = skin.weights[index]
            if float(weight.weight) > 0.0:
                pairs.append((int(weight.cluster_index), float(weight.weight)))
        pairs.sort(key=lambda item: (-item[1], item[0]))
        pairs = pairs[:4]
        total = sum(value for _index, value in pairs)
        if total > 1e-12:
            pairs = [(index, value / total) for index, value in pairs]
        vertices.append([[index, value] for index, value in pairs])
    return {
        "joints": joints,
        "inverse_bind_matrices": bind_poses,
        "weights": vertices,
        "max_weights_per_vertex": int(skin.max_weights_per_vertex),
    }


def _morph_data(mesh: Any, control_points: list[int]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    base_positions = list(mesh.vertices)
    _PROCESS_WRAPPERS.extend(base_positions)
    base_normals: dict[int, list[float]] = {}
    for corner, control in enumerate(mesh.vertex_indices):
        control_index = int(control)
        if control_index not in base_normals:
            base_normals[control_index] = _attribute(
                mesh.vertex_normal, corner, 3, [0.0, 0.0, 0.0]
            )
    # Keep all nested ufbx wrappers alive for the duration of extraction.
    # ufbx-python 0.0.5 interns wrappers; letting a temporary Channel or Shape
    # wrapper die while traversing the next one can otherwise release the
    # backing pointer and crash the isolated process on valid morph FBX files.
    deformers = list(mesh.blend_deformers)
    channel_groups = [list(deformer.channels) for deformer in deformers]
    keyframe_groups = [
        [list(channel.keyframes) for channel in channels]
        for channels in channel_groups
    ]
    shape_groups = [
        [[keyframe.shape for keyframe in keyframes] for keyframes in channels]
        for channels in keyframe_groups
    ]
    _PROCESS_WRAPPERS.extend(deformers)
    for channels in channel_groups:
        _PROCESS_WRAPPERS.extend(channels)
    for channels in keyframe_groups:
        for keyframes in channels:
            _PROCESS_WRAPPERS.extend(keyframes)
    for channels in shape_groups:
        for shapes in channels:
            _PROCESS_WRAPPERS.extend(shapes)
    for deformer_index, _deformer in enumerate(deformers):
        for channel_index, channel in enumerate(channel_groups[deformer_index]):
            frames = []
            keyframes = keyframe_groups[deformer_index][channel_index]
            shapes = shape_groups[deformer_index][channel_index]
            for frame_index, keyframe in enumerate(keyframes):
                shape = shapes[frame_index]
                position_by_control = {
                    int(control): [
                        value - base
                        for value, base in zip(
                            _vec(offset, 3),
                            (
                                _vec(base_positions[int(control)], 3)
                                if 0 <= int(control) < len(base_positions)
                                else [0.0, 0.0, 0.0]
                            ),
                        )
                    ]
                    for control, offset in zip(
                        shape.offset_vertices, shape.position_offsets
                    )
                }
                normal_by_control = {
                    int(control): [
                        value - base
                        for value, base in zip(
                            _vec(offset, 3),
                            base_normals.get(int(control), [0.0, 0.0, 0.0]),
                        )
                    ]
                    for control, offset in zip(
                        shape.offset_vertices, shape.normal_offsets
                    )
                }
                positions = [position_by_control.get(value, [0.0, 0.0, 0.0]) for value in control_points]
                normals = [normal_by_control.get(value, [0.0, 0.0, 0.0]) for value in control_points]
                changed = [
                    index
                    for index, value in enumerate(positions)
                    if any(abs(component) > 1e-12 for component in value)
                    or any(abs(component) > 1e-12 for component in normals[index])
                ]
                frames.append(
                    {
                        "frame_index": frame_index,
                        "name": str(shape.name or f"{channel.name}_{frame_index}"),
                        "full_weight": float(keyframe.target_weight),
                        "indices": changed,
                        "position_deltas": [positions[index] for index in changed],
                        "normal_deltas": [normals[index] for index in changed],
                        "tangent_deltas": [[0.0, 0.0, 0.0] for _index in changed],
                    }
                )
            output.append(
                {
                    "id": f"blend:{int(channel.element_id)}",
                    "name": str(channel.name or f"Blend_{channel.element_id}"),
                    "weight": float(channel.weight),
                    "frames": frames,
                }
            )
    return output


def _mesh_for_node(node: Any, paths: dict[int, str]) -> dict[str, Any]:
    mesh = node.mesh
    skin = _skin_data(mesh)
    uv_sets = list(mesh.uv_sets)[:4]
    primitive_builders: dict[int, dict[str, Any]] = {}
    material_count = max(len(node.materials), len(mesh.materials), 1)
    for material_index in range(material_count):
        primitive_builders[material_index] = {
            "material_index": material_index if material_count > 1 or node.materials else -1,
            "positions": [],
            "normals": [],
            "tangents": [],
            "uv_sets": [[] for _item in uv_sets],
            "colors": [],
            "joints": [],
            "weights": [],
            "indices": [],
            "control_points": [],
        }
    for face_index, face in enumerate(mesh.faces):
        if int(face.num_indices) < 3:
            continue
        material_index = int(mesh.face_material[face_index]) if len(mesh.face_material) > face_index else 0
        if material_index not in primitive_builders:
            material_index = 0
        primitive = primitive_builders[material_index]
        begin = int(face.index_begin)
        corners = [begin + offset for offset in range(int(face.num_indices))]
        triangles = [(corners[0], corners[index], corners[index + 1]) for index in range(1, len(corners) - 1)]
        for triangle in triangles:
            # ufbx has already normalized winding for the requested target axes.
            for corner in triangle:
                control_point = int(mesh.vertex_indices[corner])
                vertex_index = len(primitive["positions"])
                primitive["indices"].append(vertex_index)
                primitive["control_points"].append(control_point)
                primitive["positions"].append(_attribute(mesh.vertex_position, corner, 3, [0.0, 0.0, 0.0]))
                primitive["normals"].append(_attribute(mesh.vertex_normal, corner, 3, [0.0, 1.0, 0.0]))
                tangent = _attribute(mesh.vertex_tangent, corner, 3, [1.0, 0.0, 0.0])
                primitive["tangents"].append([*tangent, 1.0])
                for uv_index, uv_set in enumerate(uv_sets):
                    primitive["uv_sets"][uv_index].append(
                        _attribute(uv_set.vertex_uv, corner, 2, [0.0, 0.0])
                    )
                primitive["colors"].append(_attribute(mesh.vertex_color, corner, 4, [1.0, 1.0, 1.0, 1.0]))
                pairs = skin.get("weights", [])
                vertex_pairs = pairs[control_point] if control_point < len(pairs) else []
                joints = [int(item[0]) for item in vertex_pairs[:4]]
                weights = [float(item[1]) for item in vertex_pairs[:4]]
                while len(joints) < 4:
                    joints.append(0)
                    weights.append(0.0)
                primitive["joints"].append(joints)
                primitive["weights"].append(weights)
    primitives = []
    for material_index in sorted(primitive_builders):
        primitive = primitive_builders[material_index]
        if not primitive["positions"]:
            continue
        primitive["morphs"] = _morph_data(mesh, primitive.pop("control_points"))
        primitives.append(primitive)
    return {
        "id": f"renderer:{int(node.element_id)}",
        "node_id": int(node.element_id),
        "name": str(node.name or mesh.name or f"Renderer_{node.element_id}"),
        "path": paths[int(node.element_id)],
        "mesh_id": int(mesh.element_id),
        "mesh_name": str(mesh.name or node.name or "Mesh"),
        "skin": skin,
        "primitives": primitives,
    }


def _props(value: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    try:
        for prop in value.props.props:
            if prop.value_str:
                result[str(prop.name)] = str(prop.value_str)
            elif prop.value_blob:
                result[str(prop.name)] = {"blob_size": len(prop.value_blob)}
            elif int(prop.value_int):
                result[str(prop.name)] = int(prop.value_int)
            else:
                result[str(prop.name)] = _vec(prop.value_vec4, 4)
    except Exception:
        pass
    return result


def _materials(scene: Any) -> list[dict[str, Any]]:
    output = []
    for material in scene.materials:
        textures = []
        for item in material.textures:
            texture = item.texture
            textures.append(
                {
                    "material_prop": str(item.material_prop or ""),
                    "shader_prop": str(item.shader_prop or ""),
                    "texture_id": int(texture.element_id),
                    "texture_name": str(texture.name or ""),
                }
            )
        output.append(
            {
                "id": int(material.element_id),
                "name": str(material.name or f"Material_{material.element_id}"),
                "shading_model": str(material.shading_model_name or ""),
                "shader_type": _enum(material.shader_type),
                "properties": _props(material),
                "textures": textures,
            }
        )
    return output


def _textures(scene: Any) -> list[dict[str, Any]]:
    output = []
    for texture in scene.textures:
        content = bytes(texture.content or b"")
        output.append(
            {
                "id": int(texture.element_id),
                "name": str(texture.name or f"Texture_{texture.element_id}"),
                "filename": str(texture.filename or ""),
                "relative_filename": str(texture.relative_filename or ""),
                "embedded_size": len(content),
                "embedded_hex": content.hex() if len(content) <= MAX_EMBEDDED_TEXTURE_BYTES else "",
                "wrap_u": _enum(texture.wrap_u),
                "wrap_v": _enum(texture.wrap_v),
                "uv_set": str(texture.uv_set or ""),
            }
        )
    return output


def _animations(scene: Any) -> list[dict[str, Any]]:
    output = []
    stacks = list(scene.anim_stacks)
    layer_groups = [list(stack.layers) for stack in stacks]
    property_groups = [
        [list(layer.anim_props) for layer in layers]
        for layers in layer_groups
    ]
    # See _morph_data(): keep the complete wrapper graph alive while reading
    # curves. AnimationValue/Curve wrappers have the same interned-lifetime
    # constraint in ufbx-python 0.0.5.
    value_groups = [
        [[prop.anim_value for prop in props] for props in layers]
        for layers in property_groups
    ]
    curve_groups = [
        [[list(value.curves) for value in values] for values in layers]
        for layers in value_groups
    ]
    keyframe_groups = [
        [
            [
                [list(curve.keyframes) if curve is not None else [] for curve in curves]
                for curves in values
            ]
            for values in layers
        ]
        for layers in curve_groups
    ]
    _PROCESS_WRAPPERS.extend(stacks)
    for layers in layer_groups:
        _PROCESS_WRAPPERS.extend(layers)
    for layers in property_groups:
        for props in layers:
            _PROCESS_WRAPPERS.extend(props)
    for layers in value_groups:
        for values in layers:
            _PROCESS_WRAPPERS.extend(values)
    for layers in curve_groups:
        for values in layers:
            for curves in values:
                _PROCESS_WRAPPERS.extend(
                    curve for curve in curves if curve is not None
                )
    for layers in keyframe_groups:
        for values in layers:
            for curves in values:
                for keyframes in curves:
                    _PROCESS_WRAPPERS.extend(keyframes)
    for stack_index, stack in enumerate(stacks):
        layers = []
        for layer_index, layer in enumerate(layer_groups[stack_index]):
            props = []
            layer_props = property_groups[stack_index][layer_index]
            for prop_index, prop in enumerate(layer_props):
                element = prop.element
                curves = []
                prop_curves = curve_groups[stack_index][layer_index][prop_index]
                prop_keys = keyframe_groups[stack_index][layer_index][prop_index]
                for curve_index, curve in enumerate(prop_curves):
                    if curve is None:
                        curves.append([])
                        continue
                    curves.append(
                        [
                            {
                                "time": float(key.time),
                                "value": float(key.value),
                                "interpolation": _enum(key.interpolation),
                            }
                            for key in prop_keys[curve_index]
                        ]
                    )
                props.append(
                    {
                        "element_id": int(element.element_id),
                        "element_type": _enum(element.type),
                        "element_name": str(element.name or ""),
                        "property": str(prop.prop_name or ""),
                        "default": _vec(
                            value_groups[stack_index][layer_index][prop_index].default_value,
                            3,
                        ),
                        "curves": curves,
                    }
                )
            layers.append(
                {
                    "name": str(layer.name or "Layer"),
                    "weight": float(layer.weight),
                    "additive": bool(layer.additive),
                    "properties": props,
                }
            )
        output.append(
            {
                "id": int(stack.element_id),
                "name": str(stack.name or f"Animation_{stack.element_id}"),
                "time_begin": float(stack.time_begin),
                "time_end": float(stack.time_end),
                "layers": layers,
            }
        )
    return output


def scene_to_document(scene: Any, source: Path) -> dict[str, Any]:
    node_list = list(scene.nodes)
    _PROCESS_WRAPPERS.extend(node_list)
    paths, parents = _node_paths(scene, node_list)
    nodes = []
    for node in node_list[1:]:
        element_id = int(node.element_id)
        nodes.append(
            {
                "id": element_id,
                "name": str(node.name or f"Node_{element_id}"),
                "path": paths[element_id],
                "parent_id": parents[element_id],
                "attrib_type": _enum(node.attrib_type),
                "local_transform": _transform(node.local_transform),
                "geometry_transform": _transform(node.geometry_transform),
                "node_to_world": _matrix(node.node_to_world),
                "visible": bool(node.visible),
            }
        )
    renderers = [
        _mesh_for_node(node, paths)
        for node in node_list[1:]
        if node.mesh is not None
    ]
    morphs = [
        {
            "renderer_id": renderer["id"],
            "channels": [
                channel
                for primitive in renderer["primitives"]
                for channel in primitive.get("morphs", [])
            ],
        }
        for renderer in renderers
        if any(primitive.get("morphs") for primitive in renderer["primitives"])
    ]
    return {
        "schema_version": 1,
        "engine": "ufbx-python",
        "engine_version": UFBX_PYTHON_VERSION,
        "source_path": str(source),
        "settings": {
            "unit_meters": float(scene.settings.unit_meters),
            "original_unit_meters": float(scene.settings.original_unit_meters),
            "frames_per_second": float(scene.settings.frames_per_second),
            "time_mode": _enum(scene.settings.time_mode),
        },
        "nodes": nodes,
        "renderers": renderers,
        "materials": _materials(scene),
        "textures": _textures(scene),
        "animations": _animations(scene),
        "morphs": morphs,
        "warnings": [],
    }


def _summary(document: dict[str, Any]) -> dict[str, Any]:
    skins = []
    for renderer in document.get("renderers", []):
        skin = renderer.get("skin") or {}
        if skin:
            skins.append(
                {
                    "renderer_id": renderer["id"],
                    "joint_count": len(skin.get("joints", [])),
                    "joints": [int(item) for item in skin.get("joints", [])],
                    "max_weights_per_vertex": int(skin.get("max_weights_per_vertex", 0)),
                }
            )
    return {
        "nodes": document.get("nodes", []),
        "renderers": [
            {
                "id": item["id"],
                "name": item["name"],
                "path": item["path"],
                "mesh_name": item["mesh_name"],
                "primitive_count": len(item.get("primitives", [])),
                "vertex_count": sum(len(p.get("positions", [])) for p in item.get("primitives", [])),
                "index_count": sum(len(p.get("indices", [])) for p in item.get("primitives", [])),
                "morph_channel_count": sum(len(p.get("morphs", [])) for p in item.get("primitives", [])),
            }
            for item in document.get("renderers", [])
        ],
        "skins": skins,
        "morphs": [
            {
                "renderer_id": item.get("renderer_id", ""),
                "channels": [
                    {
                        "id": channel.get("id", ""),
                        "name": channel.get("name", ""),
                        "frame_count": len(channel.get("frames", [])),
                        "full_weights": [
                            float(frame.get("full_weight", 0.0))
                            for frame in channel.get("frames", [])
                        ],
                    }
                    for channel in item.get("channels", [])
                ],
            }
            for item in document.get("morphs", [])
        ],
        "materials": document.get("materials", []),
        "textures": [
            {key: value for key, value in item.items() if key != "embedded_hex"}
            for item in document.get("textures", [])
        ],
        "animations": [
            {
                "id": item["id"],
                "name": item["name"],
                "time_begin": item["time_begin"],
                "time_end": item["time_end"],
                "layer_count": len(item.get("layers", [])),
            }
            for item in document.get("animations", [])
        ],
        "warnings": document.get("warnings", []),
    }


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _write_scene(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    try:
        with gzip.open(temp_name, "wt", encoding="utf-8", newline="\n", compresslevel=6) as handle:
            json.dump(document, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def load_scene_document(path: str | Path) -> dict[str, Any]:
    with gzip.open(Path(path), "rt", encoding="utf-8") as handle:
        payload = json.load(handle)
    if int(payload.get("schema_version", 0)) != 1:
        raise ValueError("不支持的 Onion FBX 场景缓存版本。")
    return payload


def _load_ufbx(source: Path) -> Any:
    import ufbx  # type: ignore

    return ufbx.load_file(
        str(source),
        target_axes=ufbx.axes_right_handed_y_up,
        target_unit_meters=1.0,
        space_conversion=ufbx.SpaceConversion.ADJUST_TRANSFORMS,
        pivot_handling=ufbx.PivotHandling.ADJUST_TO_PIVOT,
        generate_missing_normals=True,
        normalize_normals=True,
        normalize_tangents=True,
        clean_skin_weights=True,
        load_external_files=False,
        ignore_missing_external_files=True,
        strict=False,
    )


def execute(request: dict[str, Any]) -> dict[str, Any]:
    if int(request.get("protocol_version", 0)) != PROTOCOL_VERSION:
        raise ValueError("FBX 工作进程协议版本不匹配。")
    command = str(request.get("command") or "")
    source = Path(str(request.get("input_path") or "")).resolve()
    if command in {"inspect_fbx", "import_fbx", "validate_fbx"}:
        if not source.is_file() or source.suffix.casefold() != ".fbx":
            raise ValueError("FBX 输入不存在或扩展名无效。")
        print(PROGRESS_PREFIX + json.dumps({"stage": "parse", "message": "正在直接解析 FBX"}, ensure_ascii=False), flush=True)
        # The pinned ufbx-python 0.0.5 wrapper can double-release interned
        # nested Shape/Channel wrappers when Scene.__exit__ runs after morph
        # traversal.  This worker is deliberately short-lived, so keep the
        # scene alive until process exit; the OS then releases its arena in one
        # step without risking the main application.
        scene = _load_ufbx(source)
        _PROCESS_SCENES.append(scene)
        document = scene_to_document(scene, source)
        result = {
            "ok": True,
            "command": command,
            "engine": "ufbx-python",
            "engine_version": UFBX_PYTHON_VERSION,
            "summary": _summary(document),
        }
        if command == "import_fbx":
            scene_path = Path(str(request.get("scene_path") or "")).resolve()
            _write_scene(scene_path, document)
            result["scene_path"] = str(scene_path)
        return result
    if command in {"export_fbx", "export_morph_fbx"}:
        from .fbx_export import export_scene_fbx

        scene_path = Path(str(request.get("scene_path") or "")).resolve()
        output_path = Path(str(request.get("output_path") or "")).resolve()
        document = load_scene_document(scene_path)
        export_scene_fbx(
            document,
            output_path,
            binary=bool(request.get("binary", True)),
            morph_only=command == "export_morph_fbx",
        )
        scene = _load_ufbx(output_path)
        _PROCESS_SCENES.append(scene)
        verified = scene_to_document(scene, output_path)
        return {
            "ok": True,
            "command": command,
            "output_path": str(output_path),
            "summary": _summary(verified),
        }
    raise ValueError(f"不支持的 FBX 命令：{command}")


def worker_main(request_path: str | Path) -> int:
    request_file = Path(request_path).resolve()
    result_path: Path | None = None
    try:
        request = json.loads(request_file.read_text(encoding="utf-8"))
        result_path = Path(str(request.get("result_path") or "")).resolve()
        result = execute(request)
        _atomic_json(result_path, result)
        return 0
    except Exception as exc:
        result = {
            "ok": False,
            "errors": [str(exc)],
            "traceback": traceback.format_exc(),
        }
        if result_path is not None:
            _atomic_json(result_path, result)
        else:
            print(json.dumps(result, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m core.koi_mod_studio.fbx_worker REQUEST.json")
    # Bypass third-party extension destructors. The result and log streams are
    # already flushed by worker_main(), and this process owns no shared state.
    os._exit(worker_main(sys.argv[1]))
