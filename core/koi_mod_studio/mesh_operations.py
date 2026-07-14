from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from .project import MeshOperation, TransferPolicy


Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
Vec4 = tuple[float, float, float, float]


@dataclass
class MeshVertex:
    position: Vec3
    normal: Vec3 = (0.0, 0.0, 0.0)
    tangent: Vec4 = (0.0, 0.0, 0.0, 1.0)
    uv: Vec2 = (0.0, 0.0)
    bone_indices: tuple[int, int, int, int] = (0, 0, 0, 0)
    bone_weights: Vec4 = (0.0, 0.0, 0.0, 0.0)


@dataclass
class MeshData:
    name: str
    vertices: list[MeshVertex] = field(default_factory=list)
    submeshes: list[list[int]] = field(default_factory=list)
    material_slots: list[str] = field(default_factory=list)
    bone_names: list[str] = field(default_factory=list)
    blend_shape_names: list[str] = field(default_factory=list)

    @property
    def triangle_count(self) -> int:
        return sum(len(indices) // 3 for indices in self.submeshes)


@dataclass
class TransferStats:
    matched_vertices: int = 0
    unmatched_vertices: int = 0
    mean_distance: float = 0.0
    p95_distance: float = 0.0
    max_distance: float = 0.0


@dataclass
class MeshOperationResult:
    meshes: list[MeshData]
    stats: TransferStats = field(default_factory=TransferStats)
    warnings: list[str] = field(default_factory=list)


@dataclass
class _KDNode:
    point: Vec3
    index: int
    axis: int
    left: "_KDNode | None" = None
    right: "_KDNode | None" = None


class DeterministicKDTree:
    def __init__(self, points: list[Vec3]):
        if not points:
            raise ValueError("KD-tree 至少需要一个顶点。")
        self.points = points
        self.root = self._build(list(range(len(points))), 0)

    def _build(self, indices: list[int], depth: int) -> _KDNode | None:
        if not indices:
            return None
        axis = depth % 3
        indices.sort(
            key=lambda index: (self.points[index][axis], self.points[index], index)
        )
        middle = len(indices) // 2
        index = indices[middle]
        return _KDNode(
            self.points[index],
            index,
            axis,
            self._build(indices[:middle], depth + 1),
            self._build(indices[middle + 1 :], depth + 1),
        )

    def nearest(self, point: Vec3) -> tuple[int, float]:
        best_index = -1
        best_distance_sq = math.inf

        def visit(node: _KDNode | None) -> None:
            nonlocal best_index, best_distance_sq
            if node is None:
                return
            distance_sq = sum((point[i] - node.point[i]) ** 2 for i in range(3))
            if distance_sq < best_distance_sq or (
                distance_sq == best_distance_sq and node.index < best_index
            ):
                best_index = node.index
                best_distance_sq = distance_sq
            delta = point[node.axis] - node.point[node.axis]
            first, second = (
                (node.left, node.right) if delta <= 0 else (node.right, node.left)
            )
            visit(first)
            if delta * delta <= best_distance_sq:
                visit(second)

        visit(self.root)
        return best_index, math.sqrt(best_distance_sq)


def _normalized_weights(indices, weights) -> tuple[tuple[int, int, int, int], Vec4]:
    pairs = sorted(
        (
            (int(index), max(0.0, float(weight)))
            for index, weight in zip(indices, weights)
            if float(weight) > 0.0
        ),
        key=lambda item: (-item[1], item[0]),
    )[:4]
    total = sum(weight for _, weight in pairs)
    if total <= 1e-8:
        return (0, 0, 0, 0), (0.0, 0.0, 0.0, 0.0)
    pairs = [(index, weight / total) for index, weight in pairs]
    while len(pairs) < 4:
        pairs.append((0, 0.0))
    return tuple(item[0] for item in pairs), tuple(item[1] for item in pairs)  # type: ignore[return-value]


def validate_mesh(mesh: MeshData, *, require_weights: bool = False) -> list[str]:
    errors: list[str] = []
    if not mesh.vertices:
        errors.append(f"{mesh.name}: Mesh 没有顶点。")
    if len(mesh.material_slots) != len(mesh.submeshes):
        errors.append(f"{mesh.name}: 子网格与材质槽数量不一致。")
    for submesh_index, indices in enumerate(mesh.submeshes):
        if len(indices) % 3:
            errors.append(
                f"{mesh.name}: 子网格 {submesh_index} 索引数量不是 3 的倍数。"
            )
        if any(index < 0 or index >= len(mesh.vertices) for index in indices):
            errors.append(f"{mesh.name}: 子网格 {submesh_index} 包含越界索引。")
    if require_weights:
        for index, vertex in enumerate(mesh.vertices):
            if sum(vertex.bone_weights) <= 1e-8:
                errors.append(f"{mesh.name}: 顶点 {index} 没有有效权重。")
                break
    return errors


def _bone_name_map(source: MeshData, target: MeshData) -> dict[int, int]:
    source_names = [name.casefold() for name in source.bone_names]
    if len(source_names) != len(set(source_names)):
        raise ValueError("来源骨骼包含重复名称，无法安全映射。")
    folded: dict[str, list[int]] = {}
    for index, name in enumerate(target.bone_names):
        folded.setdefault(name.casefold(), []).append(index)
    mapping: dict[int, int] = {}
    for index, name in enumerate(source.bone_names):
        matches = folded.get(name.casefold(), [])
        if len(matches) != 1:
            raise ValueError(f"骨骼名称无法唯一映射：{name}")
        mapping[index] = matches[0]
    return mapping


def _distance_stats(distances: list[float], unmatched: int) -> TransferStats:
    ordered = sorted(distances)
    p95_index = max(0, math.ceil(len(ordered) * 0.95) - 1) if ordered else 0
    return TransferStats(
        matched_vertices=len(distances),
        unmatched_vertices=unmatched,
        mean_distance=sum(ordered) / len(ordered) if ordered else 0.0,
        p95_distance=ordered[p95_index] if ordered else 0.0,
        max_distance=ordered[-1] if ordered else 0.0,
    )


def transfer_vertex_attributes(
    source: MeshData, target: MeshData, policy: TransferPolicy
) -> tuple[MeshData, TransferStats]:
    result = copy.deepcopy(source)
    nearest_needed = (
        policy.normal_strategy == "target_nearest"
        or policy.bone_strategy == "target_nearest"
    )
    order_needed = (
        policy.normal_strategy == "target_order"
        or policy.bone_strategy == "target_order"
    )
    if order_needed and len(source.vertices) != len(target.vertices):
        raise ValueError("按顺序复制要求来源与目标顶点数量完全一致。")
    tree = (
        DeterministicKDTree([vertex.position for vertex in target.vertices])
        if nearest_needed
        else None
    )
    distances: list[float] = []
    unmatched = 0
    bone_mapping = (
        _bone_name_map(source, target)
        if policy.bone_strategy == "source_by_name" and source.bone_names
        else {}
    )
    if (
        policy.bone_strategy == "source_by_name"
        and any(sum(vertex.bone_weights) > 1e-8 for vertex in source.vertices)
        and not source.bone_names
    ):
        raise ValueError("来源 Mesh 含权重但缺少骨骼名称，无法按骨名映射。")
    if bone_mapping:
        result.bone_names = list(target.bone_names)
    for index, vertex in enumerate(result.vertices):
        reference_index = index
        distance = 0.0
        if tree is not None:
            reference_index, distance = tree.nearest(vertex.position)
            if (
                policy.nearest_max_distance > 0
                and distance > policy.nearest_max_distance
            ):
                unmatched += 1
                continue
            distances.append(distance)
        reference = target.vertices[reference_index] if target.vertices else vertex
        if policy.normal_strategy in {"target_nearest", "target_order"}:
            vertex.normal = reference.normal
            vertex.tangent = reference.tangent
        if policy.bone_strategy in {"target_nearest", "target_order"}:
            vertex.bone_indices, vertex.bone_weights = _normalized_weights(
                reference.bone_indices, reference.bone_weights
            )
            result.bone_names = list(target.bone_names)
        elif policy.bone_strategy == "source_by_name" and bone_mapping:
            remapped = [bone_mapping.get(item, -1) for item in vertex.bone_indices]
            if any(
                item < 0 and weight > 0
                for item, weight in zip(remapped, vertex.bone_weights)
            ):
                raise ValueError(f"顶点 {index} 引用了无法映射的骨骼。")
            vertex.bone_indices, vertex.bone_weights = _normalized_weights(
                remapped, vertex.bone_weights
            )
        elif sum(vertex.bone_weights) > 0:
            vertex.bone_indices, vertex.bone_weights = _normalized_weights(
                vertex.bone_indices, vertex.bone_weights
            )
    if unmatched:
        raise ValueError(f"最近顶点迁移有 {unmatched} 个顶点超过最大距离。")
    if policy.normal_strategy == "recalculate":
        _recalculate_normals_and_tangents(result)
    return result, _distance_stats(distances, unmatched)


def _recalculate_normals_and_tangents(mesh: MeshData) -> None:
    normal_sums = [[0.0, 0.0, 0.0] for _ in mesh.vertices]
    tangent_sums = [[0.0, 0.0, 0.0] for _ in mesh.vertices]
    for indices in mesh.submeshes:
        for offset in range(0, len(indices) - 2, 3):
            ia, ib, ic = indices[offset : offset + 3]
            a, b, c = mesh.vertices[ia], mesh.vertices[ib], mesh.vertices[ic]
            ab = tuple(b.position[i] - a.position[i] for i in range(3))
            ac = tuple(c.position[i] - a.position[i] for i in range(3))
            normal = (
                ab[1] * ac[2] - ab[2] * ac[1],
                ab[2] * ac[0] - ab[0] * ac[2],
                ab[0] * ac[1] - ab[1] * ac[0],
            )
            du1, dv1 = b.uv[0] - a.uv[0], b.uv[1] - a.uv[1]
            du2, dv2 = c.uv[0] - a.uv[0], c.uv[1] - a.uv[1]
            denominator = du1 * dv2 - du2 * dv1
            tangent = (
                (1.0, 0.0, 0.0)
                if abs(denominator) <= 1e-12
                else tuple((ab[i] * dv2 - ac[i] * dv1) / denominator for i in range(3))
            )
            for vertex_index in (ia, ib, ic):
                for axis in range(3):
                    normal_sums[vertex_index][axis] += normal[axis]
                    tangent_sums[vertex_index][axis] += tangent[axis]
    for index, vertex in enumerate(mesh.vertices):
        normal_length = (
            math.sqrt(sum(value * value for value in normal_sums[index])) or 1.0
        )
        tangent_length = (
            math.sqrt(sum(value * value for value in tangent_sums[index])) or 1.0
        )
        vertex.normal = tuple(value / normal_length for value in normal_sums[index])  # type: ignore[assignment]
        vertex.tangent = (
            *tuple(value / tangent_length for value in tangent_sums[index]),
            1.0,
        )  # type: ignore[assignment]


def apply_mesh_operation(
    target: MeshData, source: MeshData, operation: MeshOperation
) -> MeshOperationResult:
    for error in validate_mesh(target):
        raise ValueError(error)
    for error in validate_mesh(source):
        raise ValueError(error)
    transferred, stats = transfer_vertex_attributes(source, target, operation.transfer)
    if (source.bone_names or target.bone_names) and validate_mesh(
        transferred, require_weights=True
    ):
        raise ValueError(validate_mesh(transferred, require_weights=True)[0])
    if operation.operation_type in {"replace_submesh", "merge_submeshes"} and (
        target.blend_shape_names or source.blend_shape_names
    ):
        raise ValueError("子网格 Replace/Merge 无法安全保留 BlendShape。")
    if target.blend_shape_names and operation.transfer.blend_shape_policy == "block":
        raise ValueError("目标 Mesh 含 BlendShape；当前策略禁止可能造成的丢失。")
    if operation.transfer.blend_shape_policy == "preserve_target_order":
        if len(target.vertices) != len(transferred.vertices):
            raise ValueError("保留目标 BlendShape 要求顶点拓扑一致。")
        transferred.blend_shape_names = list(target.blend_shape_names)
    if operation.material_mapping:
        transferred.material_slots = [
            operation.material_mapping.get(item, item)
            for item in transferred.material_slots
        ]
    if operation.operation_type == "replace_full":
        return MeshOperationResult([transferred], stats)
    if operation.operation_type == "merge_renderer":
        return MeshOperationResult([copy.deepcopy(target), transferred], stats)
    if operation.operation_type == "replace_submesh":
        if not (0 <= operation.target_submesh < len(target.submeshes)):
            raise ValueError("目标子网格索引无效。")
        if not (0 <= operation.source_submesh < len(transferred.submeshes)):
            raise ValueError("来源子网格索引无效。")
        merged = copy.deepcopy(target)
        offset = len(merged.vertices)
        merged.vertices.extend(copy.deepcopy(transferred.vertices))
        merged.submeshes[operation.target_submesh] = [
            index + offset for index in transferred.submeshes[operation.source_submesh]
        ]
        if transferred.material_slots:
            merged.material_slots[operation.target_submesh] = (
                transferred.material_slots[operation.source_submesh]
            )
        return MeshOperationResult(
            [merged], stats, ["被替换子网格的旧顶点保留为未引用顶点。"]
        )
    if operation.operation_type == "merge_submeshes":
        merged = copy.deepcopy(target)
        offset = len(merged.vertices)
        merged.vertices.extend(copy.deepcopy(transferred.vertices))
        merged.submeshes.extend(
            [[index + offset for index in indices] for indices in transferred.submeshes]
        )
        merged.material_slots.extend(transferred.material_slots)
        return MeshOperationResult([merged], stats)
    raise ValueError(f"不支持的 Mesh 操作：{operation.operation_type}")
