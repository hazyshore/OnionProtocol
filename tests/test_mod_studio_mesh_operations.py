import unittest

from core.koi_mod_studio import (
    DeterministicKDTree,
    MeshData,
    MeshOperation,
    MeshVertex,
    TransferPolicy,
    apply_mesh_operation,
    transfer_vertex_attributes,
    validate_mesh,
)


def triangle(name: str, *, offset: float = 0.0, material: str = "mat") -> MeshData:
    return MeshData(
        name,
        vertices=[
            MeshVertex(
                (offset + 0.0, 0.0, 0.0),
                normal=(0.0, 0.0, 1.0),
                bone_indices=(0, 1, 0, 0),
                bone_weights=(0.75, 0.25, 0.0, 0.0),
            ),
            MeshVertex(
                (offset + 1.0, 0.0, 0.0),
                normal=(0.0, 0.0, 1.0),
                bone_indices=(0, 1, 0, 0),
                bone_weights=(0.5, 0.5, 0.0, 0.0),
            ),
            MeshVertex(
                (offset + 0.0, 1.0, 0.0),
                normal=(0.0, 0.0, 1.0),
                bone_indices=(1, 0, 0, 0),
                bone_weights=(1.0, 0.0, 0.0, 0.0),
            ),
        ],
        submeshes=[[0, 1, 2]],
        material_slots=[material],
        bone_names=["Root", "Spine"],
    )


class ModStudioMeshOperationTests(unittest.TestCase):
    def test_kdtree_ties_are_deterministic(self):
        tree = DeterministicKDTree([(-1.0, 0.0, 0.0), (1.0, 0.0, 0.0)])
        self.assertEqual(tree.nearest((0.0, 0.0, 0.0))[0], 0)

    def test_nearest_transfer_reports_distances_and_normalizes_weights(self):
        target = triangle("target")
        source = triangle("source", offset=0.01)
        source.vertices[0].bone_weights = (2.0, 1.0, 0.5, 0.25)
        policy = TransferPolicy(
            normal_strategy="target_nearest", bone_strategy="target_nearest"
        )
        result, stats = transfer_vertex_attributes(source, target, policy)
        self.assertEqual(stats.matched_vertices, 3)
        self.assertAlmostEqual(stats.max_distance, 0.01)
        self.assertAlmostEqual(sum(result.vertices[0].bone_weights), 1.0)

    def test_nearest_threshold_and_order_count_block(self):
        with self.assertRaisesRegex(ValueError, "超过最大距离"):
            transfer_vertex_attributes(
                triangle("source", offset=2.0),
                triangle("target"),
                TransferPolicy(
                    normal_strategy="target_nearest", nearest_max_distance=0.1
                ),
            )
        source = triangle("source")
        source.vertices.append(MeshVertex((2.0, 2.0, 2.0)))
        with self.assertRaisesRegex(ValueError, "顶点数量"):
            transfer_vertex_attributes(
                source,
                triangle("target"),
                TransferPolicy(normal_strategy="target_order"),
            )

    def test_four_replace_and_merge_operations(self):
        target = triangle("target", material="old")
        source = triangle("source", material="new")
        full = apply_mesh_operation(
            target, source, MeshOperation(operation_type="replace_full")
        )
        self.assertEqual(full.meshes[0].name, "source")
        renderer = apply_mesh_operation(
            target, source, MeshOperation(operation_type="merge_renderer")
        )
        self.assertEqual(len(renderer.meshes), 2)
        replace_submesh = apply_mesh_operation(
            target,
            source,
            MeshOperation(
                operation_type="replace_submesh",
                target_submesh=0,
                source_submesh=0,
            ),
        )
        self.assertEqual(replace_submesh.meshes[0].material_slots, ["new"])
        self.assertTrue(replace_submesh.warnings)
        merge_submeshes = apply_mesh_operation(
            target, source, MeshOperation(operation_type="merge_submeshes")
        )
        self.assertEqual(len(merge_submeshes.meshes[0].submeshes), 2)
        self.assertEqual(merge_submeshes.meshes[0].material_slots, ["old", "new"])

    def test_blendshape_and_invalid_mesh_are_blocking(self):
        target = triangle("target")
        target.blend_shape_names = ["Smile"]
        with self.assertRaisesRegex(ValueError, "BlendShape"):
            apply_mesh_operation(
                target, triangle("source"), MeshOperation(operation_type="replace_full")
            )
        broken = triangle("broken")
        broken.submeshes[0] = [0, 1, 99]
        self.assertTrue(any("越界" in item for item in validate_mesh(broken)))

    def test_ambiguous_bones_and_submesh_blendshapes_block(self):
        source = triangle("source")
        source.bone_names = ["Root", "root"]
        with self.assertRaisesRegex(ValueError, "重复"):
            transfer_vertex_attributes(
                source,
                triangle("target"),
                TransferPolicy(bone_strategy="source_by_name"),
            )
        target = triangle("target")
        target.blend_shape_names = ["Shape"]
        with self.assertRaisesRegex(ValueError, "子网格"):
            apply_mesh_operation(
                target,
                triangle("source"),
                MeshOperation(
                    operation_type="replace_submesh",
                    target_submesh=0,
                    source_submesh=0,
                    transfer=TransferPolicy(blend_shape_policy="source"),
                ),
            )


if __name__ == "__main__":
    unittest.main()
