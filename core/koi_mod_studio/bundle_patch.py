from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .builtin_template import builtin_project_sources_unchanged
from .animation_clip import apply_imported_animation_to_clip_tree
from .component_donor import component_donor_unchanged
from .mesh_operations import (
    DeterministicKDTree,
    MeshData,
    MeshVertex,
    transfer_vertex_attributes,
)
from .model_import import GltfModel, GltfPrimitive, GltfRenderer, load_project_model
from .project import (
    BundlePatchArtifact,
    BundleVerificationReport,
    ExpectedBundleDiff,
    ModProject,
    TransferPolicy,
    ensure_within_workspace,
    save_mod_project,
    sha256_file,
)


SUPPORTED_ASSET_TRANSACTION_TYPES = {
    "GameObject",
    "Transform",
    "Animator",
    "Avatar",
    "MeshRenderer",
    "SkinnedMeshRenderer",
    "MeshFilter",
    "Mesh",
    "Material",
    "Texture2D",
    "Cubemap",
    "Shader",
    "MonoBehaviour",
    "MonoScript",
    "TextAsset",
    "AudioClip",
    "AnimationClip",
    "AnimatorController",
}
RAW_REPLACE_ONLY_ASSET_TYPES = {"Shader"}


@dataclass
class BundlePatchResult:
    ok: bool
    output_path: str = ""
    archive_name: str = ""
    report_path: str = ""
    expected_diff: ExpectedBundleDiff = field(default_factory=ExpectedBundleDiff)
    verification: BundleVerificationReport = field(default_factory=BundleVerificationReport)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _type_name(obj: Any) -> str:
    return str(getattr(getattr(obj, "type", None), "name", ""))


def _pid(value: Any) -> int:
    if isinstance(value, dict):
        return int(value.get("m_PathID", 0) or 0)
    return int(getattr(value, "path_id", getattr(value, "m_PathID", 0)) or 0)


def _pptr(path_id: int = 0, file_id: int = 0) -> dict[str, int]:
    return {"m_FileID": int(file_id), "m_PathID": int(path_id)}


def _walk_pptrs(value: Any) -> Iterable[tuple[int, int]]:
    if isinstance(value, dict):
        if set(value) >= {"m_FileID", "m_PathID"}:
            yield int(value.get("m_FileID", 0) or 0), int(value.get("m_PathID", 0) or 0)
            return
        for item in value.values():
            yield from _walk_pptrs(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _walk_pptrs(item)


class SerializedBundleAdapter:
    def __init__(self, raw: bytes):
        import UnityPy  # type: ignore

        self.environment = UnityPy.load(raw)
        files = list(getattr(self.environment, "files", {}).values())
        if len(files) != 1 or not hasattr(files[0], "save"):
            raise ValueError("无 Unity Bundle 换芯仅支持单顶层 UnityFS Bundle。")
        self.bundle_file = files[0]
        self.unity_version = str(
            getattr(self.bundle_file, "version_engine", "")
            or getattr(self.bundle_file, "unity_version", "")
            or ""
        )
        objects = list(getattr(self.environment, "objects", []))
        if not objects:
            raise ValueError("Bundle 中没有可编辑对象。")
        self.assets_file = objects[0].assets_file
        self.added: set[int] = set()
        self.removed: set[int] = set()
        self.changed: set[int] = set()
        self._trees: dict[int, dict[str, Any]] = {}
        self._next_path_id = max(self.assets_file.objects) + 1

    @property
    def objects(self) -> list[Any]:
        return list(self.assets_file.objects.values())

    def by_path_id(self, path_id: int) -> Any:
        try:
            return self.assets_file.objects[int(path_id)]
        except KeyError as exc:
            raise ValueError(f"Bundle PathID 不存在：{path_id}") from exc

    def find(self, type_name: str, *, name: str = "") -> list[Any]:
        result = []
        for obj in self.objects:
            if _type_name(obj) != type_name:
                continue
            if name:
                try:
                    if str(self.tree(obj).get("m_Name") or "") != name:
                        continue
                except Exception:
                    continue
            result.append(obj)
        return result

    def tree(self, obj: Any) -> dict[str, Any]:
        path_id = int(obj.path_id)
        if path_id not in self._trees:
            self._trees[path_id] = copy.deepcopy(obj.read_typetree())
        return copy.deepcopy(self._trees[path_id])

    def write(self, obj: Any, tree: dict[str, Any]) -> None:
        path_id = int(obj.path_id)
        stored = copy.deepcopy(tree)
        obj.save_typetree(stored)
        self._trees[path_id] = stored
        self.changed.add(path_id)

    def clone(self, prototype: Any, tree: dict[str, Any] | None = None) -> Any:
        from UnityPy.files.ObjectReader import ObjectReader  # type: ignore

        path_id = self._next_path_id
        self._next_path_id += 1
        clone = ObjectReader(
            prototype.assets_file,
            prototype.reader,
            path_id,
            prototype.type_id,
            prototype.serialized_type,
            prototype.class_id,
            prototype.type,
            prototype.byte_start,
            prototype.byte_size,
            prototype.is_destroyed,
            prototype.is_stripped,
            prototype.get_raw_data(),
            None,
        )
        clone_tree = tree if tree is not None else self.tree(prototype)
        clone.save_typetree(clone_tree)
        self.assets_file.objects[path_id] = clone
        self._trees[path_id] = copy.deepcopy(clone_tree)
        self.added.add(path_id)
        self.changed.add(path_id)
        return clone

    def clone_monobehaviour_raw(
        self, source_obj: Any, raw_data: bytes, script_path_id: int
    ) -> Any:
        from UnityPy.files.ObjectReader import ObjectReader  # type: ignore
        from UnityPy.files.SerializedFile import LocalSerializedObjectIdentifier  # type: ignore

        # TypeTreeNode contains internal memory views that are intentionally
        # shared and cannot be deep-copied.  SerializedType itself is mutable,
        # so a shallow copy safely gives this target its own script index while
        # reusing the immutable type tree.
        serialized_type = copy.copy(source_obj.serialized_type)
        script_index = len(self.assets_file.script_types)
        serialized_type.script_type_index = script_index
        self.assets_file.types.append(serialized_type)
        type_id = len(self.assets_file.types) - 1
        identifier = object.__new__(LocalSerializedObjectIdentifier)
        identifier.local_serialized_file_index = 0
        identifier.local_identifier_in_file = int(script_path_id)
        self.assets_file.script_types.append(identifier)
        path_id = self._next_path_id
        self._next_path_id += 1
        clone = ObjectReader(
            self.assets_file,
            next(iter(self.assets_file.objects.values())).reader,
            path_id,
            type_id,
            serialized_type,
            source_obj.class_id,
            source_obj.type,
            source_obj.byte_start,
            len(raw_data),
            source_obj.is_destroyed,
            source_obj.is_stripped,
            raw_data,
            None,
        )
        self.assets_file.objects[path_id] = clone
        self.added.add(path_id)
        self.changed.add(path_id)
        return clone

    def clone_external(self, source_obj: Any) -> Any:
        """Clone a non-MonoBehaviour object whose class is absent in target.

        The source SerializedType is appended to the target file so assets
        such as AnimationClip, AudioClip or Cubemap do not require a dummy
        object of the same class in the built-in template.
        """

        from UnityPy.files.ObjectReader import ObjectReader  # type: ignore

        if _type_name(source_obj) == "MonoBehaviour":
            raise ValueError("MonoBehaviour 必须通过脚本感知的依赖复制器创建。")
        serialized_type = copy.copy(source_obj.serialized_type)
        type_id = len(self.assets_file.types)
        self.assets_file.types.append(serialized_type)
        path_id = self._next_path_id
        self._next_path_id += 1
        clone = ObjectReader(
            self.assets_file,
            next(iter(self.assets_file.objects.values())).reader,
            path_id,
            type_id,
            serialized_type,
            source_obj.class_id,
            source_obj.type,
            source_obj.byte_start,
            source_obj.byte_size,
            source_obj.is_destroyed,
            source_obj.is_stripped,
            source_obj.get_raw_data(),
            None,
        )
        self.assets_file.objects[path_id] = clone
        self.added.add(path_id)
        self.changed.add(path_id)
        return clone

    def remove(self, path_id: int) -> None:
        if path_id in self.assets_file.objects:
            del self.assets_file.objects[path_id]
            self._trees.pop(int(path_id), None)
            self.removed.add(int(path_id))
            self.changed.discard(int(path_id))

    def save(self) -> bytes:
        return bytes(self.bundle_file.save(packer="original"))


def _hierarchy(adapter: SerializedBundleAdapter) -> tuple[dict[str, tuple[Any, Any]], dict[int, str]]:
    game_objects: dict[int, tuple[Any, dict[str, Any]]] = {}
    transforms: dict[int, tuple[Any, dict[str, Any]]] = {}
    for obj in adapter.objects:
        if _type_name(obj) == "GameObject":
            game_objects[obj.path_id] = (obj, adapter.tree(obj))
        elif _type_name(obj) == "Transform":
            transforms[obj.path_id] = (obj, adapter.tree(obj))
    transform_to_go = {
        path_id: _pid(tree.get("m_GameObject"))
        for path_id, (_obj, tree) in transforms.items()
    }
    go_names = {
        path_id: str(tree.get("m_Name") or f"GameObject_{path_id}")
        for path_id, (_obj, tree) in game_objects.items()
    }
    paths: dict[int, str] = {}

    def build(transform_id: int) -> str:
        if transform_id in paths:
            return paths[transform_id]
        _obj, tree = transforms[transform_id]
        name = go_names.get(transform_to_go.get(transform_id, 0), f"Transform_{transform_id}")
        parent = _pid(tree.get("m_Father"))
        path = f"{build(parent)}/{name}" if parent in transforms else name
        paths[transform_id] = path
        return path

    for transform_id in transforms:
        build(transform_id)
    by_path: dict[str, tuple[Any, Any]] = {}
    transform_path_by_go: dict[int, str] = {}
    for transform_id, path in paths.items():
        transform_obj = transforms[transform_id][0]
        go_id = transform_to_go.get(transform_id, 0)
        if go_id in game_objects:
            by_path[path] = (game_objects[go_id][0], transform_obj)
            transform_path_by_go[go_id] = path
    return by_path, transform_path_by_go


def _renderer_at_path(adapter: SerializedBundleAdapter, path: str) -> Any:
    hierarchy, _ = _hierarchy(adapter)
    if path not in hierarchy:
        raise ValueError(f"目标 Renderer 节点不存在：{path}")
    game_object, _transform = hierarchy[path]
    tree = adapter.tree(game_object)
    components = [_pid(item.get("component")) for item in tree.get("m_Component") or []]
    renderers = [
        adapter.by_path_id(path_id)
        for path_id in components
        if path_id in adapter.assets_file.objects
        and _type_name(adapter.by_path_id(path_id)) in {"SkinnedMeshRenderer", "MeshRenderer"}
    ]
    if len(renderers) != 1:
        raise ValueError(f"目标节点 Renderer 必须唯一：{path}")
    return renderers[0]


def _aabb(points: list[tuple[float, float, float]]) -> dict[str, Any]:
    if not points:
        return {"m_Center": {"x": 0.0, "y": 0.0, "z": 0.0}, "m_Extent": {"x": 0.0, "y": 0.0, "z": 0.0}}
    minimum = [min(item[axis] for item in points) for axis in range(3)]
    maximum = [max(item[axis] for item in points) for axis in range(3)]
    center = [(minimum[axis] + maximum[axis]) / 2.0 for axis in range(3)]
    extent = [(maximum[axis] - minimum[axis]) / 2.0 for axis in range(3)]
    return {
        "m_Center": {"x": center[0], "y": center[1], "z": center[2]},
        "m_Extent": {"x": extent[0], "y": extent[1], "z": extent[2]},
    }


def _normals(positions: list[tuple[float, float, float]], indices: list[int]) -> list[tuple[float, float, float]]:
    values = [[0.0, 0.0, 0.0] for _ in positions]
    for offset in range(0, len(indices), 3):
        a, b, c = (positions[indices[offset + index]] for index in range(3))
        ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        normal = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        for vertex in indices[offset : offset + 3]:
            for axis in range(3):
                values[vertex][axis] += normal[axis]
    result = []
    for value in values:
        length = max((sum(item * item for item in value)) ** 0.5, 1e-12)
        result.append(tuple(item / length for item in value))
    return result


def _unity_matrix(values: list[float]) -> dict[str, float]:
    if len(values) != 16:
        values = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    return {f"e{row}{column}": float(values[column * 4 + row]) for row in range(4) for column in range(4)}


def _write_mesh(tree: dict[str, Any], renderer: GltfRenderer, model: GltfModel) -> None:
    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    tangents: list[tuple[float, float, float, float]] = []
    uv_sets: list[list[tuple[float, float]]] = [[], [], [], []]
    colors: list[tuple[float, float, float, float]] = []
    skins: list[dict[str, Any]] = []
    blend_vertices: list[dict[str, Any]] = []
    blend_shapes: list[dict[str, Any]] = []
    blend_channels: list[dict[str, Any]] = []
    blend_full_weights: list[float] = []
    index_bytes = bytearray()
    submeshes = []
    vertex_base = 0
    index_byte = 0
    renderer_bone_count = (
        len(model.skins[renderer.skin_index].get("joints") or [])
        if 0 <= renderer.skin_index < len(model.skins)
        else 0
    )
    for primitive in renderer.primitives:
        if primitive.topology != 4:
            raise ValueError("Bundle Mesh 仅支持三角形 primitive。")
        converted_positions = [(x, y, -z) for x, y, z in primitive.positions]
        converted_indices = []
        for offset in range(0, len(primitive.indices), 3):
            if offset + 2 >= len(primitive.indices):
                raise ValueError("Mesh 三角形索引数量不是 3 的倍数。")
            a, b, c = primitive.indices[offset : offset + 3]
            converted_indices.extend((a + vertex_base, c + vertex_base, b + vertex_base))
        if converted_indices and max(converted_indices) > 65535:
            raise ValueError("Unity 5.6 模板 Mesh 的单个索引超过 65535，请拆分 Renderer。")
        local_normals = primitive.normals or _normals(primitive.positions, primitive.indices)
        positions.extend(converted_positions)
        normals.extend((x, y, -z) for x, y, z in local_normals)
        tangents.extend(
            (x, y, -z, -w)
            for x, y, z, w in (
                primitive.tangents
                or [(1.0, 0.0, 0.0, 1.0)] * len(primitive.positions)
            )
        )
        primitive_uv_sets = primitive.uv_sets or ([primitive.uv0] if primitive.uv0 else [])
        for uv_index in range(4):
            values = (
                primitive_uv_sets[uv_index]
                if uv_index < len(primitive_uv_sets)
                else []
            )
            uv_sets[uv_index].extend(
                values or [(0.0, 0.0)] * len(primitive.positions)
            )
        colors.extend(
            primitive.colors
            or [(1.0, 1.0, 1.0, 1.0)] * len(primitive.positions)
        )
        for vertex in range(len(primitive.positions)):
            joints = list(
                primitive.joints[vertex]
                if vertex < len(primitive.joints)
                else (0, 0, 0, 0)
            )[:4]
            weights = list(
                primitive.weights[vertex]
                if vertex < len(primitive.weights)
                else (1.0, 0.0, 0.0, 0.0)
            )[:4]
            joints.extend([0] * (4 - len(joints)))
            weights.extend([0.0] * (4 - len(weights)))
            if any(not math.isfinite(float(value)) or float(value) < 0.0 for value in weights):
                raise ValueError(f"Mesh 顶点 {vertex} 包含非法骨骼权重。")
            if renderer_bone_count:
                total = sum(float(value) for value in weights)
                if total <= 1e-12:
                    raise ValueError(f"Mesh 顶点 {vertex} 为零权重顶点。")
                weights = [float(value) / total for value in weights]
                for slot, (joint, weight) in enumerate(zip(joints, weights)):
                    if weight > 0.0 and not (0 <= int(joint) < renderer_bone_count):
                        raise ValueError(
                            f"Mesh 顶点 {vertex} 的骨骼索引 {joint} 越界（槽 {slot}）。"
                        )
            skins.append(
                {
                    **{f"weight[{index}]": float(weights[index]) for index in range(4)},
                    **{f"boneIndex[{index}]": int(joints[index]) for index in range(4)},
                }
            )
        for value in converted_indices:
            index_bytes.extend(struct.pack("<H", value))
        bounds = _aabb(converted_positions)
        submeshes.append(
            {
                "firstByte": index_byte,
                "indexCount": len(converted_indices),
                "topology": 0,
                "firstVertex": vertex_base,
                "vertexCount": len(converted_positions),
                "localAABB": bounds,
            }
        )
        for channel in primitive.morph_channels:
            channel_name = str(channel.get("name") or "BlendShape")
            frame_index = len(blend_shapes)
            frames = list(channel.get("frames") or [])
            for frame in frames:
                first_vertex = len(blend_vertices)
                morph_indices = list(frame.get("indices") or [])
                position_deltas = list(frame.get("position_deltas") or [])
                normal_deltas = list(frame.get("normal_deltas") or [])
                tangent_deltas = list(frame.get("tangent_deltas") or [])
                has_normals = bool(normal_deltas)
                has_tangents = bool(tangent_deltas)
                for delta_index, local_index in enumerate(morph_indices):
                    position = (
                        position_deltas[delta_index]
                        if delta_index < len(position_deltas)
                        else [0.0, 0.0, 0.0]
                    )
                    normal = (
                        normal_deltas[delta_index]
                        if delta_index < len(normal_deltas)
                        else [0.0, 0.0, 0.0]
                    )
                    tangent = (
                        tangent_deltas[delta_index]
                        if delta_index < len(tangent_deltas)
                        else [0.0, 0.0, 0.0]
                    )
                    blend_vertices.append(
                        {
                            "vertex": {
                                "x": float(position[0]),
                                "y": float(position[1]),
                                "z": -float(position[2]),
                            },
                            "normal": {
                                "x": float(normal[0]),
                                "y": float(normal[1]),
                                "z": -float(normal[2]),
                            },
                            "tangent": {
                                "x": float(tangent[0]),
                                "y": float(tangent[1]),
                                "z": -float(tangent[2]),
                            },
                            "index": int(local_index) + vertex_base,
                        }
                    )
                blend_shapes.append(
                    {
                        "firstVertex": first_vertex,
                        "vertexCount": len(morph_indices),
                        "hasNormals": has_normals,
                        "hasTangents": has_tangents,
                    }
                )
                blend_full_weights.append(float(frame.get("full_weight", 100.0)))
            blend_channels.append(
                {
                    "name": channel_name,
                    "nameHash": zlib.crc32(channel_name.encode("utf-8"))
                    & 0xFFFFFFFF,
                    "frameIndex": frame_index,
                    "frameCount": len(frames),
                }
            )
        vertex_base += len(converted_positions)
        index_byte += len(converted_indices) * 2
    stream0 = bytearray()
    for index, (position, normal, tangent) in enumerate(
        zip(positions, normals, tangents)
    ):
        stream0.extend(
            struct.pack(
                "<3f3f4f2f2f2f2f4f",
                *position,
                *normal,
                *colors[index],
                *uv_sets[0][index],
                *uv_sets[1][index],
                *uv_sets[2][index],
                *uv_sets[3][index],
                *tangent,
            )
        )
    all_bounds = _aabb(positions)
    tree["m_Name"] = renderer.node_name or "OnionMesh"
    tree["m_SubMeshes"] = submeshes
    tree["m_IndexBuffer"] = list(index_bytes)
    tree["m_Skin"] = skins
    tree["m_Shapes"] = {
        "vertices": blend_vertices,
        "shapes": blend_shapes,
        "channels": blend_channels,
        "fullWeights": blend_full_weights,
    }
    vertex_data = tree["m_VertexData"]
    vertex_data["m_CurrentChannels"] = 255
    vertex_data["m_VertexCount"] = len(positions)
    vertex_data["m_Channels"] = [
        {"stream": 0, "offset": 0, "format": 0, "dimension": 3},
        {"stream": 0, "offset": 12, "format": 0, "dimension": 3},
        {"stream": 0, "offset": 24, "format": 0, "dimension": 4},
        {"stream": 0, "offset": 40, "format": 0, "dimension": 2},
        {"stream": 0, "offset": 48, "format": 0, "dimension": 2},
        {"stream": 0, "offset": 56, "format": 0, "dimension": 2},
        {"stream": 0, "offset": 64, "format": 0, "dimension": 2},
        {"stream": 0, "offset": 72, "format": 0, "dimension": 4},
    ]
    vertex_data["m_DataSize"] = bytes(stream0)
    tree["m_LocalAABB"] = all_bounds
    tree["m_MeshCompression"] = 0
    tree["m_IsReadable"] = True
    tree["m_KeepVertices"] = True
    tree["m_KeepIndices"] = True
    if renderer.skin_index >= 0:
        skin = model.skins[renderer.skin_index]
        inverse = skin.get("inverse_bind_matrices") or []
        tree["m_BindPose"] = [_unity_matrix(item) for item in inverse]
        if not tree["m_BindPose"]:
            tree["m_BindPose"] = [_unity_matrix([]) for _ in skin.get("joints") or []]
    else:
        tree["m_BindPose"] = [_unity_matrix([])]
    compressed = tree.get("m_CompressedMesh") or {}
    for value in compressed.values():
        if isinstance(value, dict):
            for key in list(value):
                value[key] = 0.0 if key in {"m_Range", "m_Start"} else ([] if key == "m_Data" else 0)


def _stream_layout(vertex_data: dict[str, Any]) -> tuple[dict[int, int], dict[int, int]]:
    strides: dict[int, int] = {}
    for channel in vertex_data.get("m_Channels") or []:
        dimension = int(channel.get("dimension", 0) or 0)
        if dimension <= 0:
            continue
        if int(channel.get("format", 0) or 0) != 0:
            raise ValueError("当前仅支持读取 Float32 Unity Mesh 顶点通道。")
        stream = int(channel.get("stream", 0) or 0)
        strides[stream] = max(
            strides.get(stream, 0), int(channel.get("offset", 0) or 0) + dimension * 4
        )
    bases: dict[int, int] = {}
    cursor = 0
    vertex_count = int(vertex_data.get("m_VertexCount", 0) or 0)
    for stream in sorted(strides):
        cursor = (cursor + 15) & ~15
        bases[stream] = cursor
        cursor += strides[stream] * vertex_count
    return bases, strides


def _decode_channel(
    vertex_data: dict[str, Any], semantic: int, default: tuple[float, ...]
) -> list[tuple[float, ...]]:
    channels = vertex_data.get("m_Channels") or []
    vertex_count = int(vertex_data.get("m_VertexCount", 0) or 0)
    if semantic >= len(channels):
        return [default] * vertex_count
    channel = channels[semantic]
    dimension = int(channel.get("dimension", 0) or 0)
    if dimension <= 0:
        return [default] * vertex_count
    if int(channel.get("format", 0) or 0) != 0:
        raise ValueError("当前仅支持读取 Float32 Unity Mesh 顶点通道。")
    bases, strides = _stream_layout(vertex_data)
    stream = int(channel.get("stream", 0) or 0)
    base = bases[stream] + int(channel.get("offset", 0) or 0)
    stride = strides[stream]
    raw = bytes(vertex_data.get("m_DataSize") or b"")
    values: list[tuple[float, ...]] = []
    unpack = struct.Struct("<" + "f" * dimension)
    for index in range(vertex_count):
        offset = base + index * stride
        if offset + unpack.size > len(raw):
            raise ValueError("Unity Mesh 顶点缓冲区长度不足。")
        row = tuple(float(item) for item in unpack.unpack_from(raw, offset))
        values.append(tuple([*row, *default[len(row) :]])[: len(default)])
    return values


def _decode_renderer_mesh(
    adapter: SerializedBundleAdapter, renderer_obj: Any, renderer_path: str
) -> GltfRenderer:
    renderer_tree = adapter.tree(renderer_obj)
    mesh_obj = adapter.by_path_id(_pid(renderer_tree.get("m_Mesh")))
    mesh_tree = adapter.tree(mesh_obj)
    vertex_data = mesh_tree.get("m_VertexData") or {}
    positions = _decode_channel(vertex_data, 0, (0.0, 0.0, 0.0))
    normals = _decode_channel(vertex_data, 1, (0.0, 1.0, 0.0))
    colors = _decode_channel(vertex_data, 2, (1.0, 1.0, 1.0, 1.0))
    uv_sets = [
        _decode_channel(vertex_data, semantic, (0.0, 0.0))
        for semantic in range(3, 7)
    ]
    tangents = _decode_channel(vertex_data, 7, (1.0, 0.0, 0.0, 1.0))
    skins = list(mesh_tree.get("m_Skin") or [])
    hierarchy, transform_paths_by_go = _hierarchy(adapter)
    del hierarchy
    transform_paths = {
        transform.path_id: path
        for path, (_go, transform) in _hierarchy(adapter)[0].items()
    }
    bone_ids = [_pid(item) for item in renderer_tree.get("m_Bones") or []]
    bind_poses = [
        [
            float(matrix.get(f"e{row}{column}", 1.0 if row == column else 0.0))
            for column in range(4)
            for row in range(4)
        ]
        for matrix in mesh_tree.get("m_BindPose") or []
    ]
    material_ids = [_pid(item) for item in renderer_tree.get("m_Materials") or []]
    material_names = []
    for material_id in material_ids:
        try:
            material_names.append(str(adapter.tree(adapter.by_path_id(material_id)).get("m_Name") or material_id))
        except Exception:
            material_names.append(str(material_id))
    index_buffer = bytes(mesh_tree.get("m_IndexBuffer") or b"")
    shape_data = mesh_tree.get("m_Shapes") or {}
    shapes = list(shape_data.get("shapes") or [])
    shape_vertices = list(shape_data.get("vertices") or [])
    full_weights = list(shape_data.get("fullWeights") or [])
    renderer = GltfRenderer(
        node_index=int(renderer_obj.path_id),
        node_name=renderer_path.rsplit("/", 1)[-1],
        hierarchy_path=renderer_path,
        mesh_index=int(mesh_obj.path_id),
        skin_index=0 if bone_ids else -1,
        resource_id=f"bundle-renderer:{renderer_obj.path_id}",
    )
    for submesh_index, submesh in enumerate(mesh_tree.get("m_SubMeshes") or []):
        first_vertex = int(submesh.get("firstVertex", 0) or 0)
        vertex_count = int(submesh.get("vertexCount", 0) or 0)
        first_byte = int(submesh.get("firstByte", 0) or 0)
        index_count = int(submesh.get("indexCount", 0) or 0)
        raw_indices = [
            struct.unpack_from("<H", index_buffer, first_byte + offset * 2)[0]
            for offset in range(index_count)
            if first_byte + offset * 2 + 2 <= len(index_buffer)
        ]
        if raw_indices and min(raw_indices) >= first_vertex and max(raw_indices) < first_vertex + vertex_count:
            indices = [value - first_vertex for value in raw_indices]
        else:
            indices = list(raw_indices)
        primitive = GltfPrimitive(
            positions=[
                (float(x), float(y), -float(z))
                for x, y, z in positions[first_vertex : first_vertex + vertex_count]
            ],
            normals=[
                (float(x), float(y), -float(z))
                for x, y, z in normals[first_vertex : first_vertex + vertex_count]
            ],
            tangents=[
                (float(x), float(y), -float(z), -float(w))
                for x, y, z, w in tangents[first_vertex : first_vertex + vertex_count]
            ],
            uv0=[tuple(item) for item in uv_sets[0][first_vertex : first_vertex + vertex_count]],
            uv_sets=[
                [tuple(item) for item in values[first_vertex : first_vertex + vertex_count]]
                for values in uv_sets
            ],
            colors=[tuple(item) for item in colors[first_vertex : first_vertex + vertex_count]],
            indices=indices,
            material_index=submesh_index if submesh_index < len(material_ids) else -1,
            topology=4,
            bone_nodes=[-item for item in bone_ids],
            bind_poses=list(bind_poses),
        )
        for skin in skins[first_vertex : first_vertex + vertex_count]:
            primitive.weights.append(
                tuple(float(skin.get(f"weight[{slot}]", 0.0)) for slot in range(4))
            )
            primitive.joints.append(
                tuple(int(skin.get(f"boneIndex[{slot}]", 0)) for slot in range(4))
            )
        for channel in shape_data.get("channels") or []:
            frames = []
            frame_start = int(channel.get("frameIndex", 0) or 0)
            frame_count = int(channel.get("frameCount", 0) or 0)
            for frame_offset in range(frame_count):
                shape_index = frame_start + frame_offset
                if shape_index >= len(shapes):
                    continue
                shape = shapes[shape_index]
                start = int(shape.get("firstVertex", 0) or 0)
                count = int(shape.get("vertexCount", 0) or 0)
                selected = []
                position_deltas = []
                normal_deltas = []
                tangent_deltas = []
                for item in shape_vertices[start : start + count]:
                    global_index = int(item.get("index", -1))
                    if not (first_vertex <= global_index < first_vertex + vertex_count):
                        continue
                    selected.append(global_index - first_vertex)
                    vertex = item.get("vertex") or {}
                    normal = item.get("normal") or {}
                    tangent = item.get("tangent") or {}
                    position_deltas.append([float(vertex.get("x", 0.0)), float(vertex.get("y", 0.0)), -float(vertex.get("z", 0.0))])
                    normal_deltas.append([float(normal.get("x", 0.0)), float(normal.get("y", 0.0)), -float(normal.get("z", 0.0))])
                    tangent_deltas.append([float(tangent.get("x", 0.0)), float(tangent.get("y", 0.0)), -float(tangent.get("z", 0.0))])
                frames.append(
                    {
                        "frame_index": frame_offset,
                        "name": str(channel.get("name") or "BlendShape"),
                        "full_weight": float(full_weights[shape_index]) if shape_index < len(full_weights) else 100.0,
                        "indices": selected,
                        "position_deltas": position_deltas,
                        "normal_deltas": normal_deltas,
                        "tangent_deltas": tangent_deltas,
                    }
                )
            if frames:
                primitive.morph_channels.append(
                    {"name": str(channel.get("name") or "BlendShape"), "frames": frames}
                )
        primitive.morph_targets = sum(len(item["frames"]) for item in primitive.morph_channels)
        primitive._bundle_material_id = (  # type: ignore[attr-defined]
            material_ids[submesh_index] if submesh_index < len(material_ids) else 0
        )
        renderer.primitives.append(primitive)
    renderer._target_bone_paths = [transform_paths.get(item, str(item)) for item in bone_ids]  # type: ignore[attr-defined]
    renderer._target_material_names = material_names  # type: ignore[attr-defined]
    return renderer


def _primitive_mesh_data(
    primitive: GltfPrimitive, name: str, bone_names: list[str]
) -> MeshData:
    return MeshData(
        name=name,
        vertices=[
            MeshVertex(
                position=tuple(primitive.positions[index]),
                normal=tuple(primitive.normals[index]) if index < len(primitive.normals) else (0.0, 1.0, 0.0),
                tangent=tuple(primitive.tangents[index]) if index < len(primitive.tangents) else (1.0, 0.0, 0.0, 1.0),
                uv=tuple(primitive.uv0[index]) if index < len(primitive.uv0) else (0.0, 0.0),
                bone_indices=tuple(primitive.joints[index]) if index < len(primitive.joints) else (0, 0, 0, 0),
                bone_weights=tuple(primitive.weights[index]) if index < len(primitive.weights) else (0.0, 0.0, 0.0, 0.0),
            )
            for index in range(len(primitive.positions))
        ],
        submeshes=[list(primitive.indices)],
        material_slots=[str(primitive.material_index)],
        bone_names=list(bone_names),
        blend_shape_names=[str(item.get("name") or "") for item in primitive.morph_channels],
    )


def _transfer_primitive(
    source: GltfPrimitive,
    target: GltfPrimitive,
    transfer: Any,
    source_bone_names: list[str],
    target_bone_names: list[str],
) -> GltfPrimitive:
    source_data = _primitive_mesh_data(source, "Source", source_bone_names)
    target_data = _primitive_mesh_data(target, "Target", target_bone_names)
    policy = copy.deepcopy(transfer)
    if policy.bone_strategy == "source_by_name":
        # Bone path/name mapping is resolved against the merged Transform tree
        # later.  Do not force imported bones to exist in the old renderer list.
        target_data.bone_names = list(source_data.bone_names)
    transferred, _stats = transfer_vertex_attributes(source_data, target_data, policy)
    result = copy.deepcopy(source)
    for index, vertex in enumerate(transferred.vertices):
        if index < len(result.normals):
            result.normals[index] = tuple(vertex.normal)
        else:
            result.normals.append(tuple(vertex.normal))
        if index < len(result.tangents):
            result.tangents[index] = tuple(vertex.tangent)
        else:
            result.tangents.append(tuple(vertex.tangent))
        if result.joints or result.weights:
            if index < len(result.joints):
                result.joints[index] = tuple(vertex.bone_indices)
            else:
                result.joints.append(tuple(vertex.bone_indices))
            if index < len(result.weights):
                result.weights[index] = tuple(vertex.bone_weights)
            else:
                result.weights.append(tuple(vertex.bone_weights))
    if policy.bone_strategy in {"target_nearest", "target_order"}:
        result.bone_nodes = list(target.bone_nodes)
        result.bind_poses = list(target.bind_poses)
    return result


def _merge_primitive_bones(primitives: list[GltfPrimitive]) -> tuple[list[int], list[list[float]]]:
    merged_nodes: list[int] = []
    merged_poses: list[list[float]] = []
    for primitive in primitives:
        remap: dict[int, int] = {}
        for local_index, node_id in enumerate(primitive.bone_nodes):
            if node_id not in merged_nodes:
                merged_nodes.append(node_id)
                pose = (
                    primitive.bind_poses[local_index]
                    if local_index < len(primitive.bind_poses)
                    else []
                )
                merged_poses.append(list(pose))
            remap[local_index] = merged_nodes.index(node_id)
        if primitive.joints:
            primitive.joints = [
                tuple(remap.get(int(value), 0) for value in row)
                for row in primitive.joints
            ]
    return merged_nodes, merged_poses


def _result_materials(
    adapter: SerializedBundleAdapter,
    renderer: GltfRenderer,
    model: GltfModel,
) -> list[int]:
    prototypes = adapter.find("Material")
    if not prototypes:
        raise ValueError("模板缺少 Material 原型。")
    result: list[int] = []
    for slot, primitive in enumerate(renderer.primitives):
        existing = int(getattr(primitive, "_bundle_material_id", 0) or 0)
        if existing and existing in adapter.assets_file.objects:
            result.append(existing)
            continue
        material = adapter.clone(prototypes[0])
        tree = adapter.tree(material)
        source = (
            model.materials[primitive.material_index]
            if 0 <= primitive.material_index < len(model.materials)
            else {}
        )
        tree["m_Name"] = str(source.get("name") or f"Material_{slot}")
        adapter.write(material, tree)
        result.append(material.path_id)
    return result


def _find_source_morph(
    model: GltfModel, morph_id: str, channel_name: str
) -> tuple[GltfPrimitive, dict[str, Any]]:
    matches = []
    for renderer in model.renderers:
        for primitive in renderer.primitives:
            for channel in primitive.morph_channels:
                if morph_id and str(channel.get("id") or "") == morph_id:
                    matches.append((primitive, channel))
                elif channel_name and str(channel.get("name") or "") == channel_name:
                    matches.append((primitive, channel))
    if len(matches) != 1:
        raise ValueError(
            f"来源 Morph 必须唯一：{morph_id or channel_name}，匹配 {len(matches)}"
        )
    return matches[0]


def _retarget_morph_channel(
    source_primitive: GltfPrimitive,
    target_primitive: GltfPrimitive,
    channel: dict[str, Any],
    *,
    nearest_distance: float = 0.0,
) -> dict[str, Any]:
    if len(source_primitive.positions) == len(target_primitive.positions):
        return copy.deepcopy(channel)
    if not source_primitive.positions or not target_primitive.positions:
        raise ValueError("Morph 最近顶点映射要求来源和目标 Mesh 都有顶点。")
    tree = DeterministicKDTree(list(source_primitive.positions))
    source_to_frames = []
    for frame in channel.get("frames", []):
        source_deltas = {
            int(index): (
                frame.get("position_deltas", [])[offset],
                (
                    frame.get("normal_deltas", [])[offset]
                    if offset < len(frame.get("normal_deltas", []))
                    else [0.0, 0.0, 0.0]
                ),
                (
                    frame.get("tangent_deltas", [])[offset]
                    if offset < len(frame.get("tangent_deltas", []))
                    else [0.0, 0.0, 0.0]
                ),
            )
            for offset, index in enumerate(frame.get("indices", []))
        }
        indices = []
        positions = []
        normals = []
        tangents = []
        for target_index, point in enumerate(target_primitive.positions):
            source_index, distance = tree.nearest(point)
            if nearest_distance > 0.0 and distance > nearest_distance:
                raise ValueError(
                    f"Morph 顶点 {target_index} 最近距离 {distance:.6f} 超过阈值。"
                )
            delta = source_deltas.get(source_index)
            if delta is None:
                continue
            indices.append(target_index)
            positions.append(list(delta[0]))
            normals.append(list(delta[1]))
            tangents.append(list(delta[2]))
        source_to_frames.append(
            {
                **dict(frame),
                "indices": indices,
                "position_deltas": positions,
                "normal_deltas": normals,
                "tangent_deltas": tangents,
            }
        )
    return {**copy.deepcopy(channel), "frames": source_to_frames}


def _apply_morph_operations_to_renderer(
    project: ModProject,
    model: GltfModel,
    renderer_path: str,
    renderer: GltfRenderer,
) -> None:
    for operation in project.morph_operations:
        if not operation.enabled or operation.renderer_path != renderer_path:
            continue
        target_submesh = int(operation.payload.get("target_submesh", 0) or 0)
        if not (0 <= target_submesh < len(renderer.primitives)):
            raise ValueError("Morph 操作目标子网格无效。")
        primitive = renderer.primitives[target_submesh]
        channels = primitive.morph_channels
        operation_type = operation.operation_type
        if operation_type in {"import", "replace"}:
            source_primitive, source_channel = _find_source_morph(
                model, operation.source_morph_id, operation.channel_name
            )
            mapped = _retarget_morph_channel(
                source_primitive,
                primitive,
                source_channel,
                nearest_distance=float(
                    operation.payload.get("nearest_max_distance", 0.0) or 0.0
                ),
            )
            if operation_type == "replace":
                channels[:] = [
                    item
                    for item in channels
                    if str(item.get("name") or "") != operation.channel_name
                ]
            channels.append(mapped)
        elif operation_type == "rename":
            replacement = str(operation.payload.get("name") or "").strip()
            if not replacement:
                raise ValueError("Morph 新名称不能为空。")
            matches = [
                item
                for item in channels
                if str(item.get("name") or "") == operation.channel_name
            ]
            if len(matches) != 1:
                raise ValueError("Morph 重命名目标必须唯一。")
            matches[0]["name"] = replacement
        elif operation_type == "delete":
            before = len(channels)
            channels[:] = [
                item
                for item in channels
                if str(item.get("name") or "") != operation.channel_name
            ]
            if len(channels) == before:
                raise ValueError("要删除的 Morph 不存在。")
        elif operation_type == "duplicate":
            matches = [
                item
                for item in channels
                if str(item.get("name") or "") == operation.channel_name
            ]
            if len(matches) != 1:
                raise ValueError("Morph 复制目标必须唯一。")
            duplicate = copy.deepcopy(matches[0])
            duplicate["name"] = str(
                operation.payload.get("name") or f"{operation.channel_name}_Copy"
            )
            channels.append(duplicate)
        elif operation_type == "set_frame_weight":
            matches = [
                item
                for item in channels
                if str(item.get("name") or "") == operation.channel_name
            ]
            if len(matches) != 1:
                raise ValueError("Morph Frame 编辑目标必须唯一。")
            frames = matches[0].get("frames", [])
            if not (0 <= operation.frame_index < len(frames)):
                raise ValueError("Morph Frame 索引无效。")
            frames[operation.frame_index]["full_weight"] = float(
                operation.payload.get("full_weight", 100.0)
            )
        elif operation_type == "reorder":
            order = [str(item) for item in operation.payload.get("order", [])]
            by_name = {str(item.get("name") or ""): item for item in channels}
            if set(order) != set(by_name):
                raise ValueError("Morph 排序列表必须完整且无重复。")
            channels[:] = [by_name[name] for name in order]
        else:
            raise ValueError(f"不支持的 Morph 操作：{operation_type}")
        primitive.morph_targets = sum(
            len(item.get("frames", [])) for item in primitive.morph_channels
        )


def _clone_bones(
    adapter: SerializedBundleAdapter,
    model: GltfModel,
    merge_parent_path: str,
) -> tuple[dict[int, int], list[int], list[str]]:
    hierarchy, _ = _hierarchy(adapter)
    if merge_parent_path not in hierarchy:
        raise ValueError(f"模板合并节点不存在：{merge_parent_path}")
    _parent_go, parent_transform = hierarchy[merge_parent_path]
    game_prototype = adapter.find("GameObject", name="Bone")
    transform_prototype = adapter.find("Transform")
    if not game_prototype or not transform_prototype:
        raise ValueError("模板缺少可克隆的 GameObject/Transform 原型。")
    bone_by_node = {bone.node_index: bone for bone in model.bones}
    transform_by_node: dict[int, int] = {}
    game_by_node: dict[int, int] = {}
    bone_paths: list[str] = []
    for bone in model.bones:
        game_tree = adapter.tree(game_prototype[0])
        game_tree["m_Name"] = bone.name
        game_tree["m_Component"] = []
        game = adapter.clone(game_prototype[0], game_tree)
        transform_tree = adapter.tree(transform_prototype[0])
        transform_tree["m_GameObject"] = _pptr(game.path_id)
        transform_tree["m_Children"] = []
        x, y, z = bone.translation
        qx, qy, qz, qw = bone.rotation
        transform_tree["m_LocalPosition"] = {"x": x, "y": y, "z": -z}
        transform_tree["m_LocalRotation"] = {"x": -qx, "y": -qy, "z": qz, "w": qw}
        transform_tree["m_LocalScale"] = {"x": bone.scale[0], "y": bone.scale[1], "z": bone.scale[2]}
        parent_id = transform_by_node.get(bone.parent_index, parent_transform.path_id)
        transform_tree["m_Father"] = _pptr(parent_id)
        transform = adapter.clone(transform_prototype[0], transform_tree)
        game_tree["m_Component"] = [{"component": _pptr(transform.path_id)}]
        adapter.write(game, game_tree)
        parent_tree = adapter.tree(adapter.by_path_id(parent_id))
        parent_tree.setdefault("m_Children", []).append(_pptr(transform.path_id))
        adapter.write(adapter.by_path_id(parent_id), parent_tree)
        transform_by_node[bone.node_index] = transform.path_id
        game_by_node[bone.node_index] = game.path_id
        parent_bone = bone_by_node.get(bone.parent_index)
        if parent_bone and parent_bone.node_index in transform_by_node:
            parent_path = next(
                (item for item in bone_paths if item.endswith("/" + parent_bone.name) or item == parent_bone.name),
                parent_bone.name,
            )
            bone_paths.append(f"{parent_path}/{bone.name}")
        else:
            bone_paths.append(f"{merge_parent_path}/{bone.name}")
    root_nodes = [bone.node_index for bone in model.bones if bone.parent_index not in transform_by_node]
    return transform_by_node, root_nodes, bone_paths


def _normalized_bone_name(value: str) -> str:
    return "".join(character.casefold() for character in value if character.isalnum())


def _merge_bones(
    adapter: SerializedBundleAdapter,
    model: GltfModel,
    merge_parent_path: str,
    project: ModProject,
) -> tuple[dict[int, int], list[int], list[str]]:
    """Map imported bones to existing transforms and clone only missing nodes."""

    hierarchy, _ = _hierarchy(adapter)
    if merge_parent_path not in hierarchy:
        raise ValueError(f"模板合并节点不存在：{merge_parent_path}")
    _parent_go, parent_transform = hierarchy[merge_parent_path]
    transform_paths = {
        transform.path_id: path for path, (_go, transform) in hierarchy.items()
    }
    transforms_by_path = {
        path.casefold(): transform.path_id
        for path, (_go, transform) in hierarchy.items()
    }
    transforms_by_name: dict[str, list[int]] = {}
    transforms_by_normalized: dict[str, list[int]] = {}
    for path, (_go, transform) in hierarchy.items():
        name = path.rsplit("/", 1)[-1]
        transforms_by_name.setdefault(name.casefold(), []).append(transform.path_id)
        transforms_by_normalized.setdefault(_normalized_bone_name(name), []).append(
            transform.path_id
        )
    manual = {
        item.source_bone_path.casefold(): item.target_bone_path
        for item in project.bone_operations
        if item.enabled
        and item.confirmed
        and item.operation_type in {"map", "set_bone"}
        and item.source_bone_path
        and item.target_bone_path
    }
    game_prototype = adapter.find("GameObject", name="Bone")
    transform_prototype = adapter.find("Transform")
    if not game_prototype or not transform_prototype:
        raise ValueError("模板缺少可克隆的 GameObject/Transform 原型。")
    transform_by_node: dict[int, int] = {}
    bone_paths: list[str] = []
    bone_by_node = {bone.node_index: bone for bone in model.bones}
    for bone in model.bones:
        source_path = bone.hierarchy_path
        relative = source_path.split("/", 1)[-1] if "/" in source_path else source_path
        candidates: list[int] = []
        manual_target = manual.get(source_path.casefold()) or manual.get(
            relative.casefold()
        )
        if manual_target:
            target_id = transforms_by_path.get(manual_target.casefold())
            if target_id is None:
                raise ValueError(f"人工骨骼映射目标不存在：{manual_target}")
            candidates = [target_id]
        if not candidates:
            for candidate_path in (
                f"{merge_parent_path}/{relative}",
                source_path,
            ):
                target_id = transforms_by_path.get(candidate_path.casefold())
                if target_id is not None:
                    candidates = [target_id]
                    break
        if not candidates:
            exact = transforms_by_name.get(bone.name.casefold(), [])
            if len(exact) == 1:
                candidates = exact
            elif len(exact) > 1:
                raise ValueError(f"模板中存在重复骨名，必须人工映射：{bone.name}")
        if not candidates:
            normalized = transforms_by_normalized.get(
                _normalized_bone_name(bone.name), []
            )
            if len(normalized) == 1:
                candidates = normalized
            elif len(normalized) > 1:
                raise ValueError(f"规范化骨名映射不唯一：{bone.name}")
        if candidates:
            target_id = candidates[0]
            transform_by_node[bone.node_index] = target_id
            bone_paths.append(transform_paths.get(target_id, bone.name))
            continue
        parent_id = transform_by_node.get(bone.parent_index, parent_transform.path_id)
        game_tree = adapter.tree(game_prototype[0])
        game_tree["m_Name"] = bone.name
        game_tree["m_Component"] = []
        game = adapter.clone(game_prototype[0], game_tree)
        transform_tree = adapter.tree(transform_prototype[0])
        transform_tree["m_GameObject"] = _pptr(game.path_id)
        transform_tree["m_Children"] = []
        x, y, z = bone.translation
        qx, qy, qz, qw = bone.rotation
        transform_tree["m_LocalPosition"] = {"x": x, "y": y, "z": -z}
        transform_tree["m_LocalRotation"] = {
            "x": -qx,
            "y": -qy,
            "z": qz,
            "w": qw,
        }
        transform_tree["m_LocalScale"] = {
            "x": bone.scale[0],
            "y": bone.scale[1],
            "z": bone.scale[2],
        }
        transform_tree["m_Father"] = _pptr(parent_id)
        transform = adapter.clone(transform_prototype[0], transform_tree)
        game_tree["m_Component"] = [{"component": _pptr(transform.path_id)}]
        adapter.write(game, game_tree)
        parent_tree = adapter.tree(adapter.by_path_id(parent_id))
        parent_tree.setdefault("m_Children", []).append(_pptr(transform.path_id))
        adapter.write(adapter.by_path_id(parent_id), parent_tree)
        transform_by_node[bone.node_index] = transform.path_id
        parent_path = transform_paths.get(parent_id, merge_parent_path)
        target_path = f"{parent_path}/{bone.name}"
        transform_paths[transform.path_id] = target_path
        transforms_by_path[target_path.casefold()] = transform.path_id
        transforms_by_name.setdefault(bone.name.casefold(), []).append(
            transform.path_id
        )
        transforms_by_normalized.setdefault(
            _normalized_bone_name(bone.name), []
        ).append(transform.path_id)
        bone_paths.append(target_path)
    root_nodes = [
        bone.node_index
        for bone in model.bones
        if bone.parent_index not in bone_by_node
    ]
    return transform_by_node, root_nodes, bone_paths


def _remove_transform_branch(adapter: SerializedBundleAdapter, transform_id: int) -> None:
    if transform_id not in adapter.assets_file.objects:
        return
    transform = adapter.by_path_id(transform_id)
    if _type_name(transform) != "Transform":
        return
    tree = adapter.tree(transform)
    for child in list(tree.get("m_Children") or []):
        _remove_transform_branch(adapter, _pid(child))
    game_id = _pid(tree.get("m_GameObject"))
    if game_id in adapter.assets_file.objects:
        game = adapter.by_path_id(game_id)
        for component in adapter.tree(game).get("m_Component") or []:
            component_id = _pid(component.get("component"))
            if component_id != transform_id:
                adapter.remove(component_id)
        adapter.remove(game_id)
    adapter.remove(transform_id)


def _clone_materials(
    adapter: SerializedBundleAdapter, renderer: GltfRenderer, model: GltfModel
) -> list[int]:
    prototypes = adapter.find("Material")
    if not prototypes:
        raise ValueError("模板缺少 Material 原型。")
    result = []
    for slot, primitive in enumerate(renderer.primitives):
        if slot == 0:
            material = prototypes[0]
        else:
            material = adapter.clone(prototypes[0])
        tree = adapter.tree(material)
        source = (
            model.materials[primitive.material_index]
            if 0 <= primitive.material_index < len(model.materials)
            else {}
        )
        tree["m_Name"] = str(source.get("name") or f"Material_{slot}")
        adapter.write(material, tree)
        result.append(material.path_id)
    return result


def _create_texture(
    adapter: SerializedBundleAdapter, image_path: Path, name: str
) -> Any:
    from PIL import Image

    prototypes = adapter.find("Texture2D")
    if not prototypes:
        raise ValueError("模板缺少 Texture2D 原型。")
    with Image.open(image_path) as image:
        rgba = image.convert("RGBA")
        if rgba.width > 4096 or rgba.height > 4096:
            raise ValueError(f"贴图尺寸超过 4096：{rgba.width}×{rgba.height}")
        flipped = rgba.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        raw = flipped.tobytes("raw", "RGBA")
        width, height = rgba.size
    tree = adapter.tree(prototypes[0])
    tree["m_Name"] = name
    tree["m_Width"] = width
    tree["m_Height"] = height
    tree["m_CompleteImageSize"] = len(raw)
    tree["m_TextureFormat"] = 4
    tree["m_MipCount"] = 1
    tree["m_IsReadable"] = True
    tree["m_ImageCount"] = 1
    tree["m_TextureDimension"] = 2
    tree["image data"] = raw
    if "m_StreamData" in tree:
        tree["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    return adapter.clone(prototypes[0], tree)


def _set_material_value(entries: list[Any], key: str, value: Any) -> list[Any]:
    output = []
    found = False
    for item in entries:
        if isinstance(item, tuple):
            name, current = item
        elif isinstance(item, list) and len(item) == 2:
            name, current = item
        else:
            output.append(item)
            continue
        if str(name) == key:
            output.append((name, value))
            found = True
        else:
            output.append((name, current))
    if not found:
        output.append((key, value))
    return output


def _apply_material_overrides(
    adapter: SerializedBundleAdapter,
    project: ModProject,
    renderer_ids: list[int],
) -> dict[str, int]:
    textures: dict[str, int] = {}
    if not project.template_targets:
        return textures
    overrides = project.template_targets[0].material_overrides
    for override in overrides:
        renderer_index = 0
        if override.renderer_path:
            matching = [
                index
                for index, renderer in enumerate(project.imported_models[0].renderers)
                if str(renderer.get("path") or "") == override.renderer_path
                or str(renderer.get("name") or "") == override.renderer_path.rsplit("/", 1)[-1]
            ]
            if len(matching) == 1:
                renderer_index = matching[0]
        if renderer_index >= len(renderer_ids):
            raise ValueError(f"材质覆盖 Renderer 不存在：{override.renderer_path}")
        renderer = adapter.by_path_id(renderer_ids[renderer_index])
        renderer_tree = adapter.tree(renderer)
        materials = renderer_tree.get("m_Materials") or []
        if override.slot_index < 0 or override.slot_index >= len(materials):
            raise ValueError(f"材质覆盖槽位不存在：{override.slot_index}")
        material = adapter.by_path_id(_pid(materials[override.slot_index]))
        tree = adapter.tree(material)
        if override.template_material:
            tree["m_Name"] = override.template_material
        if override.keywords:
            tree["m_ShaderKeywords"] = " ".join(sorted(set(override.keywords)))
        if override.render_queue >= 0:
            tree["m_CustomRenderQueue"] = override.render_queue
        saved = tree.get("m_SavedProperties") or {}
        for key, value in override.float_properties.items():
            saved["m_Floats"] = _set_material_value(saved.get("m_Floats") or [], key, float(value))
        for key, values in override.color_properties.items():
            rgba = list(values) + [1.0] * (4 - len(values))
            saved["m_Colors"] = _set_material_value(
                saved.get("m_Colors") or [],
                key,
                {"r": rgba[0], "g": rgba[1], "b": rgba[2], "a": rgba[3]},
            )
        for property_name, relative in override.texture_slots.items():
            image = ensure_within_workspace(project.root, relative)
            if not image.is_file():
                raise FileNotFoundError(f"材质贴图不存在：{relative}")
            texture_name = f"{image.stem}_{override.override_id[:6]}"
            texture = _create_texture(adapter, image, texture_name)
            textures[texture_name] = texture.path_id
            old_entries = saved.get("m_TexEnvs") or []
            replacement = {
                "m_Texture": _pptr(texture.path_id),
                "m_Scale": {"x": 1.0, "y": 1.0},
                "m_Offset": {"x": 0.0, "y": 0.0},
            }
            saved["m_TexEnvs"] = _set_material_value(
                old_entries, property_name, replacement
            )
        tree["m_SavedProperties"] = saved
        adapter.write(material, tree)
    return textures


def _update_accessory_components(
    adapter: SerializedBundleAdapter, renderer_ids: list[int], root_bone_ids: list[int]
) -> None:
    scripts = {}
    for obj in adapter.find("MonoScript"):
        tree = adapter.tree(obj)
        scripts[obj.path_id] = str(tree.get("m_Name") or "")
    dynamic_index = 0
    for obj in adapter.find("MonoBehaviour"):
        tree = adapter.tree(obj)
        script_name = scripts.get(_pid(tree.get("m_Script")), "")
        if script_name == "ChaAccessoryComponent" and "rendNormal" in tree:
            values = [_pptr(item) for item in renderer_ids[:5]]
            values.extend(_pptr() for _ in range(max(0, 5 - len(values))))
            tree["rendNormal"] = values
            adapter.write(obj, tree)
        elif script_name == "DynamicBone" and "m_Root" in tree:
            target = root_bone_ids[dynamic_index] if dynamic_index < len(root_bone_ids) else 0
            tree["m_Root"] = _pptr(target)
            adapter.write(obj, tree)
            dynamic_index += 1


def _remap_tree_pptrs(value: Any, mapping: dict[int, int], unresolved: set[int]) -> None:
    if isinstance(value, dict):
        if set(value) >= {"m_FileID", "m_PathID"}:
            if int(value.get("m_FileID", 0) or 0) != 0:
                return
            source_id = int(value.get("m_PathID", 0) or 0)
            if not source_id:
                return
            if source_id not in mapping:
                unresolved.add(source_id)
                return
            value["m_PathID"] = mapping[source_id]
            return
        for item in value.values():
            _remap_tree_pptrs(item, mapping, unresolved)
    elif isinstance(value, list):
        for item in value:
            _remap_tree_pptrs(item, mapping, unresolved)


def _set_tree_value(tree: dict[str, Any], path: str, value: Any) -> None:
    tokens: list[str | int] = []
    for token in path.replace("[", ".").replace("]", "").split("."):
        if token:
            tokens.append(int(token) if token.isdigit() else token)
    if not tokens:
        raise ValueError("资产字段路径不能为空。")
    current: Any = tree
    for token in tokens[:-1]:
        current = current[token] if isinstance(token, int) else current[token]
    last = tokens[-1]
    current[last] = value


def _asset_dependency_closure(
    adapter: SerializedBundleAdapter, root_path_id: int
) -> list[int]:
    pending = [int(root_path_id)]
    found: set[int] = set()
    while pending:
        path_id = pending.pop()
        if path_id in found:
            continue
        obj = adapter.by_path_id(path_id)
        found.add(path_id)
        tree = adapter.tree(obj)
        for file_id, reference in _walk_pptrs(tree):
            if file_id == 0 and reference and reference not in found:
                if reference not in adapter.assets_file.objects:
                    raise ValueError(
                        f"资产 {path_id} 引用了不存在的 PathID {reference}。"
                    )
                pending.append(reference)
    return sorted(found)


def _copy_asset_closure(
    target: SerializedBundleAdapter,
    source: SerializedBundleAdapter,
    root_path_id: int,
    *,
    replace_target_path_id: int = 0,
) -> int:
    closure = _asset_dependency_closure(source, root_path_id)
    mapping: dict[int, int] = {}
    pending_behaviours: list[int] = []
    for source_id in closure:
        source_obj = source.by_path_id(source_id)
        type_name = _type_name(source_obj)
        if source_id == root_path_id and replace_target_path_id:
            target_obj = target.by_path_id(replace_target_path_id)
            if _type_name(target_obj) != type_name:
                raise ValueError("跨包替换要求来源和目标 Unity 类型一致。")
            mapping[source_id] = replace_target_path_id
            continue
        if type_name == "MonoBehaviour":
            pending_behaviours.append(source_id)
            continue
        prototypes = target.find(type_name)
        mapping[source_id] = (
            target.clone(prototypes[0]).path_id
            if prototypes
            else target.clone_external(source_obj).path_id
        )
    for source_id in pending_behaviours:
        source_obj = source.by_path_id(source_id)
        source_tree = source.tree(source_obj)
        source_script_id = _pid(source_tree.get("m_Script"))
        target_script_id = mapping.get(source_script_id, 0)
        if not target_script_id:
            raise ValueError(
                f"MonoBehaviour {source_id} 的 MonoScript 未进入依赖闭包。"
            )
        mapping[source_id] = target.clone_monobehaviour_raw(
            source_obj, source_obj.get_raw_data(), target_script_id
        ).path_id
    for source_id in closure:
        source_obj = source.by_path_id(source_id)
        target_obj = target.by_path_id(mapping[source_id])
        tree = source.tree(source_obj)
        unresolved: set[int] = set()
        _remap_tree_pptrs(tree, mapping, unresolved)
        # References outside the copied dependency closure are safe only when
        # the exact PathID and type already exist in the target Bundle.
        unsafe = []
        for reference in unresolved:
            if reference not in target.assets_file.objects:
                unsafe.append(reference)
                continue
            if _type_name(target.by_path_id(reference)) != _type_name(
                source.by_path_id(reference)
            ):
                unsafe.append(reference)
        if unsafe:
            raise ValueError(
                f"跨包资产存在无法证明等价的外部引用：{sorted(unsafe)}"
            )
        target.write(target_obj, tree)
    return mapping[root_path_id]


def _apply_asset_operations(
    adapter: SerializedBundleAdapter, project: ModProject
) -> dict[str, int]:
    containers: dict[str, int] = {}
    for operation in project.asset_operations:
        if not operation.enabled:
            continue
        operation_type = operation.operation_type
        if operation_type in {"copy", "replace", "replace_raw"}:
            if not operation.source_bundle or not operation.source_path_id:
                raise ValueError("跨包复制/替换缺少来源 Bundle 或 PathID。")
            source_path = ensure_within_workspace(project.root, operation.source_bundle)
            source = SerializedBundleAdapter(source_path.read_bytes())
            source_root = source.by_path_id(operation.source_path_id)
            source_type = _type_name(source_root)
            if source_type not in SUPPORTED_ASSET_TRANSACTION_TYPES:
                raise ValueError(f"Unity 类型默认只读，不能跨包复制：{source_type}")
            if source_type in RAW_REPLACE_ONLY_ASSET_TYPES and operation_type == "copy":
                raise ValueError(f"{source_type} 仅允许同类型原始替换。")
            if (
                adapter.unity_version
                and source.unity_version
                and adapter.unity_version != source.unity_version
            ):
                raise ValueError(
                    "跨包复制要求 Unity 版本一致："
                    f"{source.unity_version} → {adapter.unity_version}"
                )
            target_id = _copy_asset_closure(
                adapter,
                source,
                operation.source_path_id,
                replace_target_path_id=(
                    operation.target_path_id
                    if operation_type in {"replace", "replace_raw"}
                    else 0
                ),
            )
            name = str(operation.payload.get("container_name") or "")
            if name:
                containers[name] = target_id
            continue
        if not operation.target_path_id:
            raise ValueError(f"资产操作 {operation_type} 缺少目标 PathID。")
        target = adapter.by_path_id(operation.target_path_id)
        target_type = _type_name(target)
        if target_type not in SUPPORTED_ASSET_TRANSACTION_TYPES:
            raise ValueError(f"Unity 类型默认只读：{target_type}")
        if operation.asset_type and _type_name(target) != operation.asset_type:
            raise ValueError(
                f"资产操作类型不匹配：{operation.asset_type}/{_type_name(target)}"
            )
        if (
            target_type in RAW_REPLACE_ONLY_ASSET_TYPES
            and operation_type not in {"replace", "replace_raw"}
        ):
            raise ValueError(f"{target_type} 仅允许同类型原始替换。")
        if operation_type == "import_fbx_animation":
            if target_type != "AnimationClip":
                raise ValueError("FBX 动画只能写入 AnimationClip。")
            scene_id = str(operation.payload.get("scene_id") or "")
            scene = next(
                (
                    item
                    for item in project.imported_scenes
                    if item.resource_id == scene_id
                ),
                None,
            )
            if scene is None:
                raise ValueError(f"FBX 动画来源场景不存在：{scene_id}")
            scene_payload: Any = scene
            if scene.scene_cache_path:
                cache_path = ensure_within_workspace(
                    project.root, scene.scene_cache_path
                )
                if cache_path.is_file() and scene.engine == "ufbx":
                    if (
                        scene.scene_cache_sha256
                        and sha256_file(cache_path) != scene.scene_cache_sha256
                    ):
                        raise ValueError("FBX 场景缓存哈希变化，请重新导入。")
                    from .fbx_worker import load_scene_document

                    scene_payload = load_scene_document(cache_path)
            scene_animations = (
                scene_payload.get("animations", [])
                if isinstance(scene_payload, dict)
                else scene.animations
            )
            animation_id = str(operation.payload.get("animation_id") or "")
            animation_name = str(operation.payload.get("animation_name") or "")
            matches = [
                item
                for item in scene_animations
                if (animation_id and str(item.get("id") or "") == animation_id)
                or (
                    not animation_id
                    and animation_name
                    and str(item.get("name") or "") == animation_name
                )
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"FBX Animation Stack 必须唯一，匹配 {len(matches)}。"
                )
            target_tree = adapter.tree(target)
            if int(target_tree.get("m_MuscleClipSize", 0) or 0) > 0:
                raise ValueError(
                    "目标 AnimationClip 包含 Humanoid Muscle 数据；"
                    "当前 FBX Transform/BlendShape 导入不会静默覆盖 Muscle 编码。"
                )
            tree = apply_imported_animation_to_clip_tree(
                target_tree,
                scene_payload,
                matches[0],
                path_mapping={
                    str(key): str(value)
                    for key, value in (
                        operation.payload.get("path_mapping") or {}
                    ).items()
                },
                sample_rate=float(operation.payload.get("sample_rate", 30.0)),
                euler_filter=bool(operation.payload.get("euler_filter", True)),
                precision=int(operation.payload.get("precision", 6)),
                clip_name=str(operation.payload.get("clip_name") or ""),
            )
            adapter.write(target, tree)
        elif operation_type == "delete":
            inbound = []
            for obj in adapter.objects:
                if obj.path_id == target.path_id:
                    continue
                if any(
                    file_id == 0 and path_id == target.path_id
                    for file_id, path_id in _walk_pptrs(adapter.tree(obj))
                ):
                    inbound.append(obj.path_id)
            if inbound:
                raise ValueError(
                    f"资产 {target.path_id} 仍被引用，不能删除：{sorted(inbound)}"
                )
            adapter.remove(target.path_id)
        elif operation_type == "clone":
            clone = adapter.clone(target)
            name = str(operation.payload.get("container_name") or "")
            if name:
                containers[name] = clone.path_id
        elif operation_type == "rename":
            tree = adapter.tree(target)
            if "m_Name" not in tree:
                raise ValueError("目标 Unity 对象不支持重命名。")
            tree["m_Name"] = str(operation.payload.get("name") or "")
            adapter.write(target, tree)
        elif operation_type == "set_property":
            tree = adapter.tree(target)
            _set_tree_value(
                tree,
                str(operation.payload.get("path") or ""),
                operation.payload.get("value"),
            )
            adapter.write(target, tree)
        else:
            raise ValueError(f"不支持的资产事务操作：{operation_type}")
    return containers


def _transform_branch_ids(adapter: SerializedBundleAdapter, transform_id: int) -> set[int]:
    found: set[int] = set()

    def visit(current_id: int) -> None:
        if current_id in found or current_id not in adapter.assets_file.objects:
            return
        transform = adapter.by_path_id(current_id)
        if _type_name(transform) != "Transform":
            return
        found.add(current_id)
        tree = adapter.tree(transform)
        game_id = _pid(tree.get("m_GameObject"))
        if game_id in adapter.assets_file.objects:
            found.add(game_id)
            for component in adapter.tree(adapter.by_path_id(game_id)).get("m_Component") or []:
                component_id = _pid(component.get("component"))
                if component_id:
                    found.add(component_id)
        for child in tree.get("m_Children") or []:
            visit(_pid(child))

    visit(transform_id)
    return found


def _apply_frame_operations(adapter: SerializedBundleAdapter, project: ModProject) -> None:
    for operation in project.frame_operations:
        if not operation.enabled:
            continue
        hierarchy, _ = _hierarchy(adapter)
        if operation.target_path not in hierarchy:
            raise ValueError(f"Frame 操作目标不存在：{operation.target_path}")
        game, transform = hierarchy[operation.target_path]
        operation_type = operation.operation_type
        if operation_type == "rename":
            name = str(operation.payload.get("name") or "").strip()
            if not name:
                raise ValueError("Frame 新名称不能为空。")
            tree = adapter.tree(game)
            tree["m_Name"] = name
            adapter.write(game, tree)
        elif operation_type in {"set_transform", "set_srt", "set_matrix"}:
            tree = adapter.tree(transform)
            if "position" in operation.payload:
                x, y, z = [float(value) for value in operation.payload["position"]]
                tree["m_LocalPosition"] = {"x": x, "y": y, "z": z}
            if "rotation" in operation.payload:
                x, y, z, w = [float(value) for value in operation.payload["rotation"]]
                tree["m_LocalRotation"] = {"x": x, "y": y, "z": z, "w": w}
            if "scale" in operation.payload:
                x, y, z = [float(value) for value in operation.payload["scale"]]
                tree["m_LocalScale"] = {"x": x, "y": y, "z": z}
            adapter.write(transform, tree)
        elif operation_type == "move":
            if operation.parent_path not in hierarchy:
                raise ValueError(f"Frame 新父节点不存在：{operation.parent_path}")
            _parent_game, new_parent = hierarchy[operation.parent_path]
            tree = adapter.tree(transform)
            old_parent_id = _pid(tree.get("m_Father"))
            if old_parent_id in adapter.assets_file.objects:
                old_tree = adapter.tree(adapter.by_path_id(old_parent_id))
                old_tree["m_Children"] = [
                    item
                    for item in old_tree.get("m_Children") or []
                    if _pid(item) != transform.path_id
                ]
                adapter.write(adapter.by_path_id(old_parent_id), old_tree)
            new_tree = adapter.tree(new_parent)
            if transform.path_id not in {
                _pid(item) for item in new_tree.get("m_Children") or []
            }:
                new_tree.setdefault("m_Children", []).append(_pptr(transform.path_id))
            adapter.write(new_parent, new_tree)
            tree["m_Father"] = _pptr(new_parent.path_id)
            adapter.write(transform, tree)
        elif operation_type == "delete":
            branch = _transform_branch_ids(adapter, transform.path_id)
            inbound = []
            for obj in adapter.objects:
                if obj.path_id in branch:
                    continue
                if any(
                    file_id == 0 and path_id in branch
                    for file_id, path_id in _walk_pptrs(adapter.tree(obj))
                ):
                    inbound.append(obj.path_id)
            if inbound:
                raise ValueError(
                    f"Frame 分支仍被组件引用，不能删除：{sorted(inbound)}"
                )
            parent_id = _pid(adapter.tree(transform).get("m_Father"))
            if parent_id in adapter.assets_file.objects:
                parent_tree = adapter.tree(adapter.by_path_id(parent_id))
                parent_tree["m_Children"] = [
                    item
                    for item in parent_tree.get("m_Children") or []
                    if _pid(item) != transform.path_id
                ]
                adapter.write(adapter.by_path_id(parent_id), parent_tree)
            _remove_transform_branch(adapter, transform.path_id)
        else:
            raise ValueError(f"不支持的 Frame 操作：{operation_type}")


def _reorder_renderer_bones(
    adapter: SerializedBundleAdapter,
    renderer_obj: Any,
    ordered_ids: list[int],
) -> None:
    renderer_tree = adapter.tree(renderer_obj)
    old_ids = [_pid(item) for item in renderer_tree.get("m_Bones") or []]
    if set(old_ids) != set(ordered_ids) or len(old_ids) != len(ordered_ids):
        raise ValueError("骨骼重排必须包含 Renderer 当前全部骨骼且不能重复。")
    old_to_new = {old_index: ordered_ids.index(path_id) for old_index, path_id in enumerate(old_ids)}
    mesh = adapter.by_path_id(_pid(renderer_tree.get("m_Mesh")))
    mesh_tree = adapter.tree(mesh)
    for skin in mesh_tree.get("m_Skin") or []:
        for slot in range(4):
            old_index = int(skin.get(f"boneIndex[{slot}]", 0) or 0)
            skin[f"boneIndex[{slot}]"] = old_to_new.get(old_index, 0)
    bind_poses = list(mesh_tree.get("m_BindPose") or [])
    hashes = list(mesh_tree.get("m_BoneNameHashes") or [])
    mesh_tree["m_BindPose"] = [
        bind_poses[old_ids.index(path_id)] for path_id in ordered_ids
    ]
    mesh_tree["m_BoneNameHashes"] = [
        hashes[old_ids.index(path_id)] for path_id in ordered_ids
    ]
    renderer_tree["m_Bones"] = [_pptr(path_id) for path_id in ordered_ids]
    adapter.write(mesh, mesh_tree)
    adapter.write(renderer_obj, renderer_tree)


def _apply_bone_post_operations(adapter: SerializedBundleAdapter, project: ModProject) -> None:
    for operation in project.bone_operations:
        if not operation.enabled or operation.operation_type in {"map", "merge"}:
            continue
        hierarchy, _ = _hierarchy(adapter)
        if operation.operation_type in {"set_transform", "set_srt", "set_matrix"}:
            if operation.target_bone_path not in hierarchy:
                raise ValueError(f"骨骼节点不存在：{operation.target_bone_path}")
            _game, transform = hierarchy[operation.target_bone_path]
            tree = adapter.tree(transform)
            for key, tree_key, width in (
                ("position", "m_LocalPosition", 3),
                ("rotation", "m_LocalRotation", 4),
                ("scale", "m_LocalScale", 3),
            ):
                if key not in operation.payload:
                    continue
                values = [float(value) for value in operation.payload[key]]
                names = ("x", "y", "z", "w")
                tree[tree_key] = {names[index]: values[index] for index in range(width)}
            adapter.write(transform, tree)
            continue
        renderer_obj = _renderer_at_path(adapter, operation.renderer_path)
        renderer_tree = adapter.tree(renderer_obj)
        bone_ids = [_pid(item) for item in renderer_tree.get("m_Bones") or []]
        path_by_id = {
            transform.path_id: path
            for path, (_game, transform) in hierarchy.items()
        }
        if operation.operation_type == "set_root":
            if operation.target_bone_path not in hierarchy:
                raise ValueError(f"RootBone 节点不存在：{operation.target_bone_path}")
            renderer_tree["m_RootBone"] = _pptr(
                hierarchy[operation.target_bone_path][1].path_id
            )
            adapter.write(renderer_obj, renderer_tree)
        elif operation.operation_type == "reorder":
            order = [str(item) for item in operation.payload.get("order", [])]
            ids_by_path = {path: path_id for path_id, path in path_by_id.items()}
            try:
                ordered_ids = [ids_by_path[path] for path in order]
            except KeyError as exc:
                raise ValueError(f"骨骼排序路径不存在：{exc.args[0]}") from exc
            _reorder_renderer_bones(adapter, renderer_obj, ordered_ids)
        elif operation.operation_type == "remove":
            target_id = next(
                (
                    path_id
                    for path_id in bone_ids
                    if path_by_id.get(path_id) == operation.target_bone_path
                ),
                0,
            )
            if not target_id:
                raise ValueError("要移除的 Renderer 骨骼不存在。")
            remove_index = bone_ids.index(target_id)
            mesh = adapter.by_path_id(_pid(renderer_tree.get("m_Mesh")))
            mesh_tree = adapter.tree(mesh)
            for skin in mesh_tree.get("m_Skin") or []:
                for slot in range(4):
                    if (
                        int(skin.get(f"boneIndex[{slot}]", 0) or 0) == remove_index
                        and float(skin.get(f"weight[{slot}]", 0.0) or 0.0) > 1e-8
                    ):
                        raise ValueError("仍有顶点权重引用该骨骼，不能移除。")
            ordered = [path_id for path_id in bone_ids if path_id != target_id]
            # Remove unused bind pose/hash first, then remap the remaining list.
            mesh_tree["m_BindPose"].pop(remove_index)
            mesh_tree["m_BoneNameHashes"].pop(remove_index)
            for skin in mesh_tree.get("m_Skin") or []:
                for slot in range(4):
                    index = int(skin.get(f"boneIndex[{slot}]", 0) or 0)
                    if index > remove_index:
                        skin[f"boneIndex[{slot}]"] = index - 1
            renderer_tree["m_Bones"] = [_pptr(path_id) for path_id in ordered]
            adapter.write(mesh, mesh_tree)
            adapter.write(renderer_obj, renderer_tree)
        else:
            raise ValueError(f"不支持的骨骼操作：{operation.operation_type}")


def _clone_donor_components(
    adapter: SerializedBundleAdapter,
    project: ModProject,
    renderer_ids: list[int],
) -> list[int]:
    component_donor_unchanged(project)
    donor_path = ensure_within_workspace(project.root, project.component_donor.bundle_path)
    donor = SerializedBundleAdapter(donor_path.read_bytes())
    donor_hierarchy, donor_path_by_go = _hierarchy(donor)
    target_hierarchy, target_path_by_go = _hierarchy(adapter)
    donor_root_path = project.component_donor.main_data
    if donor_root_path not in donor_hierarchy:
        roots = [path for path in donor_hierarchy if "/" not in path]
        matching = [path for path in roots if path.casefold() == donor_root_path.casefold()]
        donor_root_path = matching[0] if matching else ""
    if not donor_root_path:
        raise ValueError("组件供体 MainData 根节点无法定位。")
    target_root_path = project.builtin_template.main_data
    if target_root_path not in target_hierarchy:
        raise ValueError("内置模板 MainData 根节点无法定位。")
    donor_root_go, donor_root_transform = donor_hierarchy[donor_root_path]
    target_root_go, target_root_transform = target_hierarchy[target_root_path]
    mapping: dict[int, int] = {
        donor_root_go.path_id: target_root_go.path_id,
        donor_root_transform.path_id: target_root_transform.path_id,
    }
    target_names: dict[str, list[tuple[Any, Any]]] = {}
    for path, pair in target_hierarchy.items():
        target_names.setdefault(path.rsplit("/", 1)[-1].casefold(), []).append(pair)
    for path, (donor_go, donor_transform) in donor_hierarchy.items():
        matches = target_names.get(path.rsplit("/", 1)[-1].casefold(), [])
        if len(matches) == 1:
            mapping[donor_go.path_id] = matches[0][0].path_id
            mapping[donor_transform.path_id] = matches[0][1].path_id
    donor_renderers = sorted(
        donor.find("SkinnedMeshRenderer") + donor.find("MeshRenderer"),
        key=lambda obj: donor_path_by_go.get(
            _pid(donor.tree(obj).get("m_GameObject")), ""
        ).casefold(),
    )
    for source, target_id in zip(donor_renderers, renderer_ids):
        mapping[source.path_id] = target_id
    donor_scripts = {obj.path_id: obj for obj in donor.find("MonoScript")}
    target_scripts_by_name = {
        str(adapter.tree(obj).get("m_Name") or ""): obj
        for obj in adapter.find("MonoScript")
    }
    donor_root_tree = donor.tree(donor_root_go)
    donor_component_ids = [
        _pid(item.get("component"))
        for item in donor_root_tree.get("m_Component") or []
    ]
    donor_components = [
        donor.by_path_id(path_id)
        for path_id in donor_component_ids
        if path_id in donor.assets_file.objects
        and _type_name(donor.by_path_id(path_id)) == "MonoBehaviour"
    ]
    if not donor_components:
        raise ValueError("组件供体 MainData 没有可克隆的 MonoBehaviour。")
    for component in donor_components:
        tree = donor.tree(component)
        script_id = _pid(tree.get("m_Script"))
        script = donor_scripts.get(script_id)
        if script is None:
            raise ValueError(f"供体组件 {component.path_id} 缺少 MonoScript。")
        script_tree = donor.tree(script)
        script_name = str(script_tree.get("m_Name") or f"Script_{script_id}")
        target_script = target_scripts_by_name.get(script_name)
        if target_script is None:
            prototypes = adapter.find("MonoScript")
            if not prototypes:
                raise ValueError("内置模板缺少 MonoScript 原型。")
            target_script = adapter.clone(prototypes[0], script_tree)
            target_scripts_by_name[script_name] = target_script
        mapping[script_id] = target_script.path_id
    cloned: list[tuple[Any, Any]] = []
    for source in donor_components:
        script_id = _pid(donor.tree(source).get("m_Script"))
        clone = adapter.clone_monobehaviour_raw(
            source, source.get_raw_data(), mapping[script_id]
        )
        mapping[source.path_id] = clone.path_id
        cloned.append((source, clone))
    for source, clone in cloned:
        tree = donor.tree(source)
        unresolved: set[int] = set()
        _remap_tree_pptrs(tree, mapping, unresolved)
        if unresolved:
            raise ValueError(
                f"供体组件 {source.path_id} 存在无法迁移的引用：{sorted(unresolved)}"
            )
        raw = source.save_typetree(tree)
        clone.set_raw_data(raw)
    target_root_tree = adapter.tree(target_root_go)
    retained = []
    for item in target_root_tree.get("m_Component") or []:
        path_id = _pid(item.get("component"))
        if path_id in adapter.assets_file.objects and _type_name(adapter.by_path_id(path_id)) == "MonoBehaviour":
            adapter.remove(path_id)
            continue
        retained.append(item)
    retained.extend({"component": _pptr(clone.path_id)} for _source, clone in cloned)
    target_root_tree["m_Component"] = retained
    adapter.write(target_root_go, target_root_tree)
    return [clone.path_id for _source, clone in cloned]


def _rebuild_asset_bundle(
    adapter: SerializedBundleAdapter, archive_name: str, container_assets: dict[str, int]
) -> None:
    bundles = adapter.find("AssetBundle")
    if len(bundles) != 1:
        raise ValueError("Bundle 必须包含唯一 AssetBundle 对象。")
    obj = bundles[0]
    tree = adapter.tree(obj)
    tree["m_Name"] = archive_name.removeprefix("abdata/")
    tree["m_AssetBundleName"] = archive_name.removeprefix("abdata/")
    object_ids = sorted(path_id for path_id in adapter.assets_file.objects if path_id != obj.path_id)
    tree["m_PreloadTable"] = [_pptr(path_id) for path_id in object_ids]
    index_by_id = {path_id: index for index, path_id in enumerate(object_ids)}
    containers = []
    for name, path_id in sorted(container_assets.items(), key=lambda item: item[0].casefold()):
        containers.append(
            (
                name,
                {
                    "preloadIndex": 0 if name == "hair" else index_by_id.get(path_id, 0),
                    "preloadSize": len(object_ids) if name == "hair" else 1,
                    "asset": _pptr(path_id),
                },
            )
        )
    tree["m_Container"] = containers
    adapter.write(obj, tree)


def _verify_output(
    baseline: Path,
    output: Path,
    expected: ExpectedBundleDiff,
    *,
    expected_version: str,
    project: ModProject | None = None,
) -> BundleVerificationReport:
    import UnityPy  # type: ignore

    report = BundleVerificationReport(bundle_path=str(output))
    try:
        before_env = UnityPy.load(baseline.read_bytes())
        after_env = UnityPy.load(output.read_bytes())
        before = {obj.path_id: _type_name(obj) for obj in before_env.objects}
        after = {obj.path_id: _type_name(obj) for obj in after_env.objects}
        actual_added = sorted(set(after) - set(before))
        actual_removed = sorted(set(before) - set(after))
        report.path_ids_before = sorted(before)
        report.path_ids_after = sorted(after)
        report.object_count = len(after)
        versions = {
            str(getattr(obj.assets_file, "unity_version", ""))
            for obj in after_env.objects
        }
        report.unity_version = next((item for item in versions if item), "")
        if actual_added != sorted(expected.added_path_ids):
            report.errors.append(f"未声明的新增 PathID：{actual_added} / {expected.added_path_ids}")
        if actual_removed != sorted(expected.removed_path_ids):
            report.errors.append(f"未声明的删除 PathID：{actual_removed} / {expected.removed_path_ids}")
        if expected_version and expected_version not in report.unity_version:
            report.errors.append(f"Bundle Unity 版本错误：{report.unity_version}")
        known_ids = set(after)
        trees_by_id: dict[int, dict[str, Any]] = {}
        container_names: set[str] = set()
        for obj in after_env.objects:
            try:
                tree = obj.read_typetree()
            except Exception as exc:
                report.errors.append(f"PathID {obj.path_id} 无法回读：{exc}")
                continue
            trees_by_id[int(obj.path_id)] = tree
            for file_id, path_id in _walk_pptrs(tree):
                if file_id == 0 and path_id and path_id not in known_ids:
                    report.missing_references.append(f"{obj.path_id}->{path_id}")
            if _type_name(obj) == "SkinnedMeshRenderer":
                if not _pid(tree.get("m_Mesh")):
                    report.errors.append(f"Renderer {obj.path_id} 缺少 Mesh。")
                if not tree.get("m_Materials"):
                    report.errors.append(f"Renderer {obj.path_id} 缺少 Material。")
            elif _type_name(obj) == "Mesh":
                vertex_data = tree.get("m_VertexData") or {}
                vertex_count = int(vertex_data.get("m_VertexCount", 0) or 0)
                index_buffer = bytes(tree.get("m_IndexBuffer") or b"")
                if vertex_count <= 0 or not tree.get("m_SubMeshes"):
                    report.errors.append(f"Mesh {obj.path_id} 没有有效顶点或子网格。")
                for submesh in tree.get("m_SubMeshes") or []:
                    if int(submesh.get("firstVertex", 0)) + int(submesh.get("vertexCount", 0)) > vertex_count:
                        report.errors.append(f"Mesh {obj.path_id} 子网格顶点越界。")
                    first_byte = int(submesh.get("firstByte", 0) or 0)
                    index_count = int(submesh.get("indexCount", 0) or 0)
                    if first_byte < 0 or first_byte + index_count * 2 > len(index_buffer):
                        report.errors.append(f"Mesh {obj.path_id} 子网格索引缓冲区越界。")
                for shape_vertex in (tree.get("m_Shapes") or {}).get("vertices") or []:
                    shape_index = int(shape_vertex.get("index", -1))
                    if not (0 <= shape_index < vertex_count):
                        report.errors.append(
                            f"Mesh {obj.path_id} BlendShape 顶点索引越界：{shape_index}。"
                        )
                try:
                    bases, strides = _stream_layout(vertex_data)
                    data_size = len(bytes(vertex_data.get("m_DataSize") or b""))
                    required = max(
                        (
                            bases[stream] + strides[stream] * vertex_count
                            for stream in strides
                        ),
                        default=0,
                    )
                    if required > data_size:
                        report.errors.append(
                            f"Mesh {obj.path_id} 顶点流长度不足：{data_size}/{required}。"
                        )
                except Exception as exc:
                    report.errors.append(f"Mesh {obj.path_id} 顶点流无效：{exc}")
                skin_rows = list(tree.get("m_Skin") or [])
                if skin_rows and len(skin_rows) != vertex_count:
                    report.errors.append(
                        f"Mesh {obj.path_id} 权重数量与顶点数不一致。"
                    )
            elif _type_name(obj) == "AssetBundle":
                for entry in tree.get("m_Container") or []:
                    if isinstance(entry, (list, tuple)) and entry:
                        container_names.add(str(entry[0]))
        missing_containers = sorted(
            set(expected.changed_containers) - container_names,
            key=str.casefold,
        )
        if missing_containers:
            report.errors.append(
                f"AssetBundle Container 回读缺失：{missing_containers}"
            )
        for path_id, type_name in after.items():
            if type_name != "SkinnedMeshRenderer":
                continue
            renderer_tree = trees_by_id.get(path_id, {})
            mesh_tree = trees_by_id.get(_pid(renderer_tree.get("m_Mesh")), {})
            bone_count = len(renderer_tree.get("m_Bones") or [])
            bind_count = len(mesh_tree.get("m_BindPose") or [])
            if bone_count <= 0:
                report.errors.append(f"Renderer {path_id} 没有骨骼数组。")
            elif bind_count != bone_count:
                report.errors.append(
                    f"Renderer {path_id} 骨骼与 Bind Pose 数量不一致：{bone_count}/{bind_count}。"
                )
            for vertex_index, skin in enumerate(mesh_tree.get("m_Skin") or []):
                weights = [
                    float(skin.get(f"weight[{slot}]", 0.0) or 0.0)
                    for slot in range(4)
                ]
                if abs(sum(weights) - 1.0) > 1e-4:
                    report.errors.append(
                        f"Renderer {path_id} 顶点 {vertex_index} 权重未归一化。"
                    )
                    break
                for slot, weight in enumerate(weights):
                    bone_index = int(skin.get(f"boneIndex[{slot}]", 0) or 0)
                    if weight > 0.0 and not (0 <= bone_index < bone_count):
                        report.errors.append(
                            f"Renderer {path_id} 顶点 {vertex_index} 骨骼索引越界。"
                        )
                        break
        if project is not None:
            for operation in project.asset_operations:
                if not operation.enabled:
                    continue
                if operation.operation_type == "delete":
                    if operation.target_path_id in after:
                        report.errors.append(
                            f"资产删除未生效：PathID {operation.target_path_id}。"
                        )
                    continue
                if operation.operation_type in {
                    "rename",
                    "replace",
                    "replace_raw",
                    "import_fbx_animation",
                    "set_property",
                }:
                    target_tree = trees_by_id.get(operation.target_path_id)
                    if target_tree is None:
                        report.errors.append(
                            f"资产操作目标回读缺失：PathID {operation.target_path_id}。"
                        )
                        continue
                    if operation.operation_type == "rename" and str(
                        target_tree.get("m_Name") or ""
                    ) != str(operation.payload.get("name") or ""):
                        report.errors.append(
                            f"资产重命名回读不一致：PathID {operation.target_path_id}。"
                        )
                    if operation.operation_type == "import_fbx_animation":
                        curve_count = sum(
                            len(target_tree.get(key) or [])
                            for key in (
                                "m_PositionCurves",
                                "m_RotationCurves",
                                "m_EulerCurves",
                                "m_ScaleCurves",
                                "m_FloatCurves",
                            )
                        )
                        if curve_count <= 0 or float(
                            target_tree.get("m_SampleRate", 0.0) or 0.0
                        ) <= 0.0:
                            report.errors.append(
                                f"AnimationClip {operation.target_path_id} 曲线回读失败。"
                            )
        if report.missing_references:
            report.errors.append("输出 Bundle 存在失效 PPtr 引用。")
        report.changed_objects = [str(item) for item in expected.changed_path_ids]
        report.ok = not report.errors
    except Exception as exc:
        report.errors.append(f"Bundle 独立回读失败：{exc}")
    return report


def export_bundle_renderer_fbx(
    project: ModProject,
    bundle_path: str | Path,
    path_id: int,
    destination: str | Path,
    *,
    binary: bool = True,
) -> Path:
    """Export one Bundle Renderer through the built-in FBX 7.4 writer."""

    raw_path = Path(bundle_path)
    candidates = [
        ensure_within_workspace(project.root, raw_path),
        ensure_within_workspace(project.root, Path("Imported") / raw_path),
    ]
    source = next((item for item in candidates if item.is_file()), None)
    if source is None:
        raise FileNotFoundError(f"Bundle 不存在于项目工作区：{bundle_path}")
    source_hash = sha256_file(source)
    adapter = SerializedBundleAdapter(source.read_bytes())
    renderers = [
        item
        for item in adapter.objects
        if _type_name(item) in {"SkinnedMeshRenderer", "MeshRenderer"}
    ]
    if path_id:
        direct = [item for item in renderers if int(item.path_id) == int(path_id)]
        if direct:
            renderers = direct
        else:
            renderers = [
                item
                for item in renderers
                if _pid(adapter.tree(item).get("m_Mesh")) == int(path_id)
            ]
    if len(renderers) != 1:
        raise ValueError(f"FBX 导出要求唯一 Renderer，匹配 {len(renderers)}。")
    renderer_obj = renderers[0]
    renderer_tree = adapter.tree(renderer_obj)
    hierarchy, path_by_go = _hierarchy(adapter)
    game_id = _pid(renderer_tree.get("m_GameObject"))
    renderer_path = path_by_go.get(game_id, "")
    if not renderer_path or renderer_path not in hierarchy:
        raise ValueError("Renderer 缺少可解析的 GameObject/Transform 层级。")
    decoded = _decode_renderer_mesh(adapter, renderer_obj, renderer_path)
    renderer_transform_id = hierarchy[renderer_path][1].path_id
    bone_ids = [_pid(item) for item in renderer_tree.get("m_Bones") or []]
    transforms = {
        transform.path_id: (path, game, transform)
        for path, (game, transform) in hierarchy.items()
    }
    included: set[int] = {renderer_transform_id, *bone_ids}
    pending = list(included)
    while pending:
        transform_id = pending.pop()
        if transform_id not in transforms:
            continue
        parent_id = _pid(adapter.tree(transforms[transform_id][2]).get("m_Father"))
        if parent_id and parent_id in transforms and parent_id not in included:
            included.add(parent_id)
            pending.append(parent_id)
    nodes = []
    for transform_id in sorted(
        included, key=lambda value: (transforms[value][0].count("/"), transforms[value][0].casefold())
    ):
        path, game, transform = transforms[transform_id]
        tree = adapter.tree(transform)
        position = tree.get("m_LocalPosition") or {}
        rotation = tree.get("m_LocalRotation") or {}
        scale = tree.get("m_LocalScale") or {}
        parent_id = _pid(tree.get("m_Father"))
        nodes.append(
            {
                "id": int(transform_id),
                "name": str(adapter.tree(game).get("m_Name") or path.rsplit("/", 1)[-1]),
                "path": path,
                "parent_id": parent_id if parent_id in included else -1,
                "attrib_type": (
                    "MESH"
                    if transform_id == renderer_transform_id
                    else "BONE"
                    if transform_id in bone_ids
                    else "NULL"
                ),
                "local_transform": {
                    "translation": [
                        float(position.get("x", 0.0)),
                        float(position.get("y", 0.0)),
                        -float(position.get("z", 0.0)),
                    ],
                    "rotation": [
                        -float(rotation.get("x", 0.0)),
                        -float(rotation.get("y", 0.0)),
                        float(rotation.get("z", 0.0)),
                        float(rotation.get("w", 1.0)),
                    ],
                    "scale": [
                        float(scale.get("x", 1.0)),
                        float(scale.get("y", 1.0)),
                        float(scale.get("z", 1.0)),
                    ],
                },
                "visible": True,
            }
        )
    material_ids = [_pid(item) for item in renderer_tree.get("m_Materials") or []]
    materials = []
    for index, material_id in enumerate(material_ids):
        material_tree = adapter.tree(adapter.by_path_id(material_id))
        materials.append(
            {
                "id": material_id,
                "name": str(material_tree.get("m_Name") or f"Material_{index}"),
                "shading_model": "phong",
                "properties": {},
                "textures": [],
            }
        )
    for index, primitive in enumerate(decoded.primitives):
        primitive.material_index = min(index, len(materials) - 1) if materials else -1
        primitive.bone_nodes = [abs(int(item)) for item in primitive.bone_nodes]
    scene_renderer = {
        "id": f"renderer:{renderer_obj.path_id}",
        "node_id": int(renderer_transform_id),
        "name": decoded.node_name,
        "path": renderer_path,
        "mesh_id": int(decoded.mesh_index),
        "mesh_name": decoded.node_name,
        "skin": {
            "joints": bone_ids,
            "inverse_bind_matrices": (
                decoded.primitives[0].bind_poses if decoded.primitives else []
            ),
        }
        if bone_ids
        else {},
        "primitives": [
            {
                "material_index": primitive.material_index,
                "positions": [list(item) for item in primitive.positions],
                "normals": [list(item) for item in primitive.normals],
                "tangents": [list(item) for item in primitive.tangents],
                "uv_sets": [
                    [list(item) for item in values]
                    for values in primitive.uv_sets
                ],
                "colors": [list(item) for item in primitive.colors],
                "joints": [list(item) for item in primitive.joints],
                "weights": [list(item) for item in primitive.weights],
                "indices": list(primitive.indices),
                "morphs": copy.deepcopy(primitive.morph_channels),
            }
            for primitive in decoded.primitives
        ],
    }
    document = {
        "schema_version": 1,
        "engine": "onion-bundle-export",
        "engine_version": "7",
        "nodes": nodes,
        "renderers": [scene_renderer],
        "materials": materials,
        "textures": [],
        "morphs": [
            {
                "renderer_id": scene_renderer["id"],
                "channels": [
                    channel
                    for primitive in scene_renderer["primitives"]
                    for channel in primitive.get("morphs", [])
                ],
            }
        ],
        "animations": [],
    }
    from .fbx_export import export_scene_fbx
    from .native_fbx import run_native_fbx

    target = export_scene_fbx(document, destination, binary=binary)
    validation = run_native_fbx(
        "validate_fbx",
        input_path=target,
        work_dir=project.root / "Build" / "NativeFbx" / "Tasks",
    )
    if not validation.ok:
        target.unlink(missing_ok=True)
        raise RuntimeError("；".join(validation.errors or ["导出 FBX 回读失败。"]))
    if sha256_file(source) != source_hash:
        target.unlink(missing_ok=True)
        raise RuntimeError("Bundle 来源在 FBX 导出期间发生变化。")
    return target


def export_bundle_renderer_glb(
    project: ModProject,
    bundle_path: str | Path,
    path_id: int,
    destination: str | Path,
) -> Path:
    """Export a Bundle Renderer to GLB using only Onion's bundled engines."""

    work_root = project.root / "Build" / "NativeFbx" / "Export"
    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bundle-glb-", dir=work_root) as raw:
        temporary = Path(raw)
        fbx_path = export_bundle_renderer_fbx(
            project,
            bundle_path,
            path_id,
            temporary / "scene.fbx",
            binary=True,
        )
        from .fbx_worker import load_scene_document
        from .gltf_export import export_scene_glb
        from .native_fbx import run_native_fbx

        cache = temporary / "scene.onionscene.gz"
        imported = run_native_fbx(
            "import_fbx",
            input_path=fbx_path,
            scene_path=cache,
            work_dir=temporary / "tasks",
        )
        if not imported.ok:
            raise RuntimeError(
                "；".join(imported.errors or ["Bundle FBX 中间结果无法回读。"])
            )
        target = export_scene_glb(load_scene_document(cache), destination)
        from .model_import import load_gltf_model

        verified = load_gltf_model(target)
        if len(verified.renderers) != 1 or not verified.renderers[0].primitives:
            target.unlink(missing_ok=True)
            raise RuntimeError("GLB 回读没有得到唯一有效 Renderer。")
        return target


def _fingerprint(project: ModProject) -> str:
    payload = {
        "template": asdict(project.builtin_template),
        "models": [asdict(item) for item in project.imported_models],
        "scenes": [asdict(item) for item in project.imported_scenes],
        "operations": {
            "legacy": [asdict(item) for item in project.structural_operations],
            "renderer": [asdict(item) for item in project.renderer_operations],
            "frame": [asdict(item) for item in project.frame_operations],
            "bone": [asdict(item) for item in project.bone_operations],
            "morph": [asdict(item) for item in project.morph_operations],
            "asset": [asdict(item) for item in project.asset_operations],
        },
        "main_ab": project.build_options.get("bundle_retarget_output_main_ab", ""),
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def build_bundle_patch(project: ModProject, *, preview: bool = False) -> BundlePatchResult:
    result = BundlePatchResult(False)
    if project.workflow.mode != "bundle_retarget":
        result.errors.append("当前项目不是无 Unity Bundle 换芯模式。")
        return result
    try:
        builtin_project_sources_unchanged(project)
        if not project.imported_models:
            raise ValueError("请先导入 FBX、GLB 或 glTF 模型。")
        if project.build_options.get("component_donor_required") and not project.component_donor.bundle_path:
            raise ValueError("服装和发型项目必须先选择同类组件供体 Bundle。")
        model = load_project_model(project)
        document = project.imported_models[0]
        renderer_by_id = {
            renderer.resource_id or str(index): renderer
            for index, renderer in enumerate(model.renderers)
        }
        selected_operations: list[dict[str, Any]] = []
        if project.renderer_operations:
            for operation in project.renderer_operations:
                if not operation.enabled or not operation.confirmed:
                    continue
                renderer = renderer_by_id.get(operation.source_renderer_id)
                if renderer is None and operation.operation_type != "remove_renderer":
                    raise ValueError(
                        f"Renderer 操作来源不存在：{operation.source_renderer_id}"
                    )
                selected_operations.append(
                    {
                        "type": operation.operation_type,
                        "target": operation.target_renderer_path,
                        "parent": operation.target_parent_path,
                        "source_submesh": operation.source_submesh,
                        "target_submesh": operation.target_submesh,
                        "transfer": operation.transfer,
                        "renderer": renderer,
                    }
                )
        else:
            operation_map = {
                "replace_renderer": "replace_full",
                "replace_mesh": "replace_full",
                "add_renderer": "add_renderer",
                "replace_submesh": "replace_submesh",
                "merge_renderer": "merge_renderer",
                "merge_submeshes": "merge_submeshes",
                "remove_renderer": "remove_renderer",
            }
            for operation in project.structural_operations:
                if (
                    not operation.enabled
                    or not operation.confirmed
                    or operation.operation_type == "merge_skeleton"
                    or operation.source_resource_id != document.resource_id
                ):
                    continue
                index = int(operation.payload.get("source_renderer_index", 0) or 0)
                renderer = (
                    model.renderers[index]
                    if 0 <= index < len(model.renderers)
                    else None
                )
                if renderer is None and operation.operation_type != "remove_renderer":
                    raise ValueError(f"结构操作来源 Renderer 越界：{index}")
                selected_operations.append(
                    {
                        "type": operation_map.get(operation.operation_type, "replace_full"),
                        "target": operation.target_path,
                        "parent": str(operation.payload.get("target_parent_path") or ""),
                        "source_submesh": int(operation.payload.get("source_submesh", -1)),
                        "target_submesh": int(operation.payload.get("target_submesh", -1)),
                        "transfer": TransferPolicy(),
                        "renderer": renderer,
                    }
                )
        if not selected_operations:
            raise ValueError("项目没有已确认的 Renderer/Mesh Replace/Merge 操作。")
        source = ensure_within_workspace(project.root, project.builtin_template.bundle_path)
        target_root = project.root / "Build" / "BundlePatch" / project.project_id[:12]
        baseline = target_root / "Baseline" / source.name
        generated = target_root / ("Preview" if preview else "Generated")
        main_ab = str(project.build_options.get("bundle_retarget_output_main_ab") or "")
        if not main_ab:
            raise ValueError("项目缺少输出 MainAB。")
        archive_name = "abdata/" + main_ab.removeprefix("abdata/")
        output = generated / Path(main_ab).name
        baseline.parent.mkdir(parents=True, exist_ok=True)
        generated.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, baseline)
        adapter = SerializedBundleAdapter(baseline.read_bytes())
        _apply_frame_operations(adapter, project)
        transform_by_node, root_nodes, _bone_paths = _merge_bones(
            adapter, model, project.builtin_template.merge_parent, project
        )
        renderer_ids: list[int] = []
        mesh_ids: list[int] = []
        material_ids: list[int] = []
        prototype_path = project.builtin_template.renderer_path
        template_renderer = _renderer_at_path(adapter, prototype_path)
        template_renderer_tree = adapter.tree(template_renderer)
        template_mesh = adapter.by_path_id(_pid(template_renderer_tree.get("m_Mesh")))
        hierarchy, _ = _hierarchy(adapter)
        root_go, root_transform = hierarchy[project.builtin_template.main_data]
        template_renderer_go = adapter.by_path_id(_pid(template_renderer_tree.get("m_GameObject")))
        template_renderer_transform = hierarchy[prototype_path][1]
        result_renderers: list[GltfRenderer] = []
        result_bone_nodes: list[list[int]] = []
        for operation in selected_operations:
            operation_type = str(operation["type"])
            target_path = str(operation["target"] or prototype_path)
            if operation_type == "remove_renderer":
                renderer_obj = _renderer_at_path(adapter, target_path)
                renderer_tree = adapter.tree(renderer_obj)
                mesh_id = _pid(renderer_tree.get("m_Mesh"))
                game_id = _pid(renderer_tree.get("m_GameObject"))
                game = adapter.by_path_id(game_id)
                game_tree = adapter.tree(game)
                game_tree["m_Component"] = [
                    item
                    for item in game_tree.get("m_Component") or []
                    if _pid(item.get("component")) != renderer_obj.path_id
                ]
                adapter.write(game, game_tree)
                adapter.remove(renderer_obj.path_id)
                if mesh_id:
                    adapter.remove(mesh_id)
                continue
            source_renderer = copy.deepcopy(operation["renderer"])
            clone_new = operation_type in {"add_renderer", "merge_renderer"}
            if clone_new:
                go_tree = adapter.tree(template_renderer_go)
                go_tree["m_Name"] = source_renderer.node_name
                go_tree["m_Component"] = []
                renderer_go = adapter.clone(template_renderer_go, go_tree)
                transform_tree = adapter.tree(template_renderer_transform)
                transform_tree["m_GameObject"] = _pptr(renderer_go.path_id)
                parent_path = str(operation["parent"] or project.builtin_template.main_data)
                parent_transform = hierarchy.get(parent_path, (root_go, root_transform))[1]
                transform_tree["m_Father"] = _pptr(parent_transform.path_id)
                transform_tree["m_Children"] = []
                renderer_transform = adapter.clone(template_renderer_transform, transform_tree)
                renderer_obj = adapter.clone(template_renderer)
                mesh_obj = adapter.clone(template_mesh)
                go_tree["m_Component"] = [
                    {"component": _pptr(renderer_transform.path_id)},
                    {"component": _pptr(renderer_obj.path_id)},
                ]
                adapter.write(renderer_go, go_tree)
                parent_tree = adapter.tree(parent_transform)
                parent_tree.setdefault("m_Children", []).append(
                    _pptr(renderer_transform.path_id)
                )
                adapter.write(parent_transform, parent_tree)
                target_renderer = None
            else:
                renderer_obj = _renderer_at_path(adapter, target_path)
                renderer_tree = adapter.tree(renderer_obj)
                renderer_go = adapter.by_path_id(_pid(renderer_tree.get("m_GameObject")))
                renderer_transform = hierarchy[target_path][1]
                mesh_obj = adapter.by_path_id(_pid(renderer_tree.get("m_Mesh")))
                target_renderer = _decode_renderer_mesh(adapter, renderer_obj, target_path)
            source_bone_names = [
                next(
                    (
                        bone.hierarchy_path
                        for bone in model.bones
                        if bone.node_index == node_id
                    ),
                    str(node_id),
                )
                for node_id in (
                    source_renderer.primitives[0].bone_nodes
                    if source_renderer.primitives
                    else []
                )
            ]
            target_bone_names = (
                list(getattr(target_renderer, "_target_bone_paths", []))
                if target_renderer is not None
                else []
            )
            if operation_type == "replace_submesh":
                assert target_renderer is not None
                source_index = int(operation["source_submesh"])
                target_index = int(operation["target_submesh"])
                if not (0 <= source_index < len(source_renderer.primitives)):
                    raise ValueError("来源子网格索引无效。")
                if not (0 <= target_index < len(target_renderer.primitives)):
                    raise ValueError("目标子网格索引无效。")
                transferred = _transfer_primitive(
                    source_renderer.primitives[source_index],
                    target_renderer.primitives[target_index],
                    operation["transfer"],
                    source_bone_names,
                    target_bone_names,
                )
                target_renderer.primitives[target_index] = transferred
                output_renderer = target_renderer
            elif operation_type == "merge_submeshes":
                assert target_renderer is not None
                additions = list(source_renderer.primitives)
                source_index = int(operation["source_submesh"])
                if source_index >= 0:
                    if source_index >= len(additions):
                        raise ValueError("来源子网格索引无效。")
                    additions = [additions[source_index]]
                if target_renderer.primitives:
                    additions = [
                        _transfer_primitive(
                            primitive,
                            target_renderer.primitives[
                                min(
                                    max(int(operation["target_submesh"]), 0),
                                    len(target_renderer.primitives) - 1,
                                )
                            ],
                            operation["transfer"],
                            source_bone_names,
                            target_bone_names,
                        )
                        for primitive in additions
                    ]
                target_renderer.primitives.extend(additions)
                output_renderer = target_renderer
            elif operation_type == "replace_full" and target_renderer is not None:
                output_renderer = source_renderer
                if (
                    operation["transfer"].normal_strategy != "source"
                    or operation["transfer"].bone_strategy
                    in {"target_nearest", "target_order"}
                ):
                    output_renderer.primitives = [
                        _transfer_primitive(
                            primitive,
                            target_renderer.primitives[
                                min(index, len(target_renderer.primitives) - 1)
                            ],
                            operation["transfer"],
                            source_bone_names,
                            target_bone_names,
                        )
                        for index, primitive in enumerate(source_renderer.primitives)
                    ]
            else:
                output_renderer = source_renderer
            _apply_morph_operations_to_renderer(
                project, model, target_path, output_renderer
            )
            merged_nodes, merged_poses = _merge_primitive_bones(
                output_renderer.primitives
            )
            output_renderer.skin_index = -1
            if merged_nodes:
                output_renderer.skin_index = len(model.skins)
                model.skins.append(
                    {
                        "name": f"Merged_{output_renderer.node_name}",
                        "joints": merged_nodes,
                        "skeleton": merged_nodes[0],
                        "inverse_bind_matrices": merged_poses,
                    }
                )
            mesh_tree = adapter.tree(mesh_obj)
            _write_mesh(mesh_tree, output_renderer, model)
            adapter.write(mesh_obj, mesh_tree)
            renderer_tree = adapter.tree(renderer_obj)
            renderer_tree["m_GameObject"] = _pptr(renderer_go.path_id)
            renderer_tree["m_Mesh"] = _pptr(mesh_obj.path_id)
            resolved_bones = [
                (-node if node < 0 else transform_by_node.get(node, 0))
                for node in merged_nodes
            ]
            resolved_bones = [node for node in resolved_bones if node]
            old_root = _pid(renderer_tree.get("m_RootBone"))
            renderer_tree["m_RootBone"] = _pptr(
                old_root
                or (
                    resolved_bones[0]
                    if resolved_bones
                    else hierarchy[project.builtin_template.merge_parent][1].path_id
                )
            )
            renderer_tree["m_Bones"] = [_pptr(node) for node in resolved_bones]
            if not renderer_tree["m_Bones"]:
                first_bone = next(iter(transform_by_node.values()), hierarchy[project.builtin_template.merge_parent][1].path_id)
                renderer_tree["m_Bones"] = [_pptr(first_bone)]
            materials = _result_materials(adapter, output_renderer, model)
            renderer_tree["m_Materials"] = [_pptr(item) for item in materials]
            adapter.write(renderer_obj, renderer_tree)
            renderer_ids.append(renderer_obj.path_id)
            mesh_ids.append(mesh_obj.path_id)
            material_ids.extend(materials)
            result_renderers.append(output_renderer)
            result_bone_nodes.append(merged_nodes)
        root_bone_ids = [transform_by_node[item] for item in root_nodes if item in transform_by_node]
        created_textures = _apply_material_overrides(adapter, project, renderer_ids)
        if project.build_options.get("component_donor_required"):
            _clone_donor_components(adapter, project, renderer_ids)
        else:
            _update_accessory_components(adapter, renderer_ids, root_bone_ids)
        _apply_bone_post_operations(adapter, project)
        # Existing template bones remain intact unless an explicit frame/bone
        # delete operation removes them.  This mirrors SB3U's Merge semantics
        # and prevents DynamicBone/unknown component references from becoming
        # dangling merely because a new FBX was imported.
        for index, renderer in enumerate(result_renderers):
            mesh_obj = adapter.by_path_id(mesh_ids[index])
            mesh_tree = adapter.tree(mesh_obj)
            if result_bone_nodes[index]:
                hierarchy_after, _ = _hierarchy(adapter)
                path_by_transform = {
                    transform.path_id: path
                    for path, (_go, transform) in hierarchy_after.items()
                }
                resolved = [
                    (-node if node < 0 else transform_by_node.get(node, 0))
                    for node in result_bone_nodes[index]
                ]
                relative_paths = [
                    path_by_transform.get(node, "N_move").split("/", 1)[-1]
                    for node in resolved
                    if node
                ]
                mesh_tree["m_BoneNameHashes"] = [
                    zlib.crc32(item.encode("utf-8")) & 0xFFFFFFFF
                    for item in relative_paths
                ]
            else:
                mesh_tree["m_BoneNameHashes"] = [zlib.crc32(b"N_move") & 0xFFFFFFFF]
            mesh_tree["m_RootBoneNameHash"] = zlib.crc32(b"N_move") & 0xFFFFFFFF
            adapter.write(mesh_obj, mesh_tree)
        containers = {project.builtin_template.main_data: root_go.path_id}
        for obj in adapter.find("Material"):
            containers[str(adapter.tree(obj).get("m_Name") or f"Material_{obj.path_id}")] = obj.path_id
        for obj in adapter.find("Texture2D"):
            containers[str(adapter.tree(obj).get("m_Name") or f"Texture_{obj.path_id}")] = obj.path_id
        containers.update(_apply_asset_operations(adapter, project))
        containers.update(created_textures)
        thumbnail_name = ""
        if project.thumbnail_path:
            thumbnail = ensure_within_workspace(project.root, project.thumbnail_path)
            thumbnail_name = f"{Path(main_ab).stem}_thumb"
            thumbnail_obj = _create_texture(adapter, thumbnail, thumbnail_name)
            containers[thumbnail_name] = thumbnail_obj.path_id
        _rebuild_asset_bundle(adapter, archive_name, containers)
        expected = ExpectedBundleDiff(
            added_path_ids=sorted(adapter.added),
            removed_path_ids=sorted(adapter.removed),
            changed_path_ids=sorted(adapter.changed),
            changed_containers=sorted(containers, key=str.casefold),
        )
        pending_fd, pending_name = tempfile.mkstemp(
            prefix=output.name + ".", suffix=".pending", dir=str(output.parent)
        )
        os.close(pending_fd)
        pending = Path(pending_name)
        try:
            pending.write_bytes(adapter.save())
            verification = _verify_output(
                baseline,
                pending,
                expected,
                expected_version="5.6.2f1",
                project=project,
            )
            result.verification = verification
            if not verification.ok:
                raise RuntimeError("；".join(verification.errors))
            os.replace(pending, output)
        finally:
            pending.unlink(missing_ok=True)
        if sha256_file(source).upper() != project.builtin_template.bundle_sha256.upper():
            output.unlink(missing_ok=True)
            raise RuntimeError("模板来源在保存期间发生变化。")
        report_dir = target_root / "Reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / ("preview.json" if preview else "bundle_patch.json")
        report_path.write_text(
            json.dumps(
                {
                    "input_fingerprint": _fingerprint(project),
                    "expected_diff": asdict(expected),
                    "verification": asdict(result.verification),
                    "output": str(output.relative_to(project.root)),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        project.expected_bundle_diff = expected
        project.bundle_patch_artifact = BundlePatchArtifact(
            input_fingerprint=_fingerprint(project),
            baseline_path=baseline.relative_to(project.root).as_posix(),
            preview_path=output.relative_to(project.root).as_posix() if preview else "",
            output_path="" if preview else output.relative_to(project.root).as_posix(),
            report_path=report_path.relative_to(project.root).as_posix(),
            verified=True,
            stale=False,
        )
        if not preview:
            project.build_options["bundle_outputs"] = {
                archive_name: output.relative_to(project.root).as_posix()
            }
            for entry in project.list_entries:
                entry.main_ab = main_ab.removeprefix("abdata/")
                entry.main_data = project.builtin_template.main_data
                if thumbnail_name:
                    entry.thumb_ab = entry.main_ab
                    entry.thumb_tex = thumbnail_name
        save_mod_project(project)
        result.ok = True
        result.output_path = str(output)
        result.archive_name = archive_name
        result.report_path = str(report_path)
        result.expected_diff = expected
    except Exception as exc:
        result.errors.append(str(exc))
    return result
