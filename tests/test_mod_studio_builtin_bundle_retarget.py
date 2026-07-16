from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

from core.koi_mod_studio import (
    build_bundle_patch,
    build_zipmod,
    builtin_project_sources_unchanged,
    create_builtin_mod_project,
    import_model_document,
    import_component_donor,
    load_mod_project,
    resolve_builtin_template,
    TemplateMaterialOverride,
    AssetEditOperation,
    export_bundle_renderer_fbx,
    export_bundle_renderer_glb,
    load_gltf_model,
    run_native_fbx,
)
from core.koi_mod_studio.project import sha256_file


def _write_skinned_triangle(root: Path) -> Path:
    blob = bytearray()
    views: list[dict[str, int]] = []

    def add(values, format_text: str) -> int:
        while len(blob) % 4:
            blob.append(0)
        offset = len(blob)
        blob.extend(struct.pack("<" + format_text, *values))
        views.append(
            {"buffer": 0, "byteOffset": offset, "byteLength": len(blob) - offset}
        )
        return len(views) - 1

    position = add([0, 0, 0, 1, 0, 0, 0, 1, 0], "9f")
    normal = add([0, 0, 1] * 3, "9f")
    uv = add([0, 0, 1, 0, 0, 1], "6f")
    joints = add([0, 0, 0, 0] * 3, "12H")
    weights = add([1, 0, 0, 0] * 3, "12f")
    indices = add([0, 1, 2], "3H")
    bind_pose = add(
        [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], "16f"
    )
    (root / "model.bin").write_bytes(blob)
    accessors = [
        {"bufferView": position, "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": normal, "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": uv, "componentType": 5126, "count": 3, "type": "VEC2"},
        {"bufferView": joints, "componentType": 5123, "count": 3, "type": "VEC4"},
        {"bufferView": weights, "componentType": 5126, "count": 3, "type": "VEC4"},
        {"bufferView": indices, "componentType": 5123, "count": 3, "type": "SCALAR"},
        {"bufferView": bind_pose, "componentType": 5126, "count": 1, "type": "MAT4"},
    ]
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"uri": "model.bin", "byteLength": len(blob)}],
        "bufferViews": views,
        "accessors": accessors,
        "materials": [{"name": "Onion Material"}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {
                            "POSITION": 0,
                            "NORMAL": 1,
                            "TEXCOORD_0": 2,
                            "JOINTS_0": 3,
                            "WEIGHTS_0": 4,
                        },
                        "indices": 5,
                        "material": 0,
                    }
                ]
            }
        ],
        "skins": [{"joints": [0], "skeleton": 0, "inverseBindMatrices": 6}],
        "nodes": [
            {"name": "OnionBone", "translation": [0, 0, 0]},
            {"name": "OnionRenderer", "mesh": 0, "skin": 0},
        ],
        "scenes": [{"nodes": [0, 1]}],
        "scene": 0,
    }
    path = root / "model.gltf"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _write_multi_renderer_triangle(root: Path) -> Path:
    path = _write_skinned_triangle(root)
    document = json.loads(path.read_text(encoding="utf-8"))
    document["nodes"].append({"name": "SecondRenderer", "mesh": 0, "skin": 0})
    document["scenes"][0]["nodes"].append(2)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


class BuiltinBundleRetargetTests(unittest.TestCase):
    def test_builtin_template_descriptor_and_real_inventory(self):
        descriptor = resolve_builtin_template()
        self.assertEqual(
            descriptor.archive_sha256,
            "7FF8ABDD21FBF2C6E972FAB05C1E7C7BDC4D2AE18172CFF78197A3A9D97661B8",
        )
        self.assertEqual(descriptor.unity_version, "5.6.2f1")
        with zipfile.ZipFile(descriptor.archive_path) as archive:
            self.assertEqual(len(archive.infolist()), 9)
            self.assertIn("abdata/chara/moban.unity3d", archive.namelist())

    def test_atomic_project_creation_uses_builtin_template(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "Project"
            project = create_builtin_mod_project(
                root, name="内置饰品", mod_type="accessory"
            )
            self.assertEqual(project.schema_version, 7)
            self.assertEqual(project.workflow.mode, "bundle_retarget")
            self.assertEqual(project.workflow.current_step, "model_import")
            self.assertEqual(project.manifest.guid, "")
            self.assertTrue(project.owned_path(project.builtin_template.project_archive).is_file())
            self.assertTrue(project.owned_path(project.builtin_template.bundle_path).is_file())
            builtin_project_sources_unchanged(project)

    def test_clothing_starts_with_builtin_but_requires_donor(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_builtin_mod_project(
                Path(raw) / "Clothes", name="衣服", mod_type="clothing"
            )
            self.assertEqual(project.workflow.current_step, "component_donor")
            self.assertTrue(project.build_options["component_donor_required"])
            source = resolve_builtin_template().archive_path
            with self.assertRaisesRegex(ValueError, "ChaClothesComponent"):
                import_component_donor(project, source)
            self.assertFalse((project.root / "Imported" / "ComponentDonor").exists())

    def test_v5_template_project_keeps_legacy_workflow(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            metadata = root / ".onionmod"
            metadata.mkdir()
            (metadata / "project.json").write_text(
                json.dumps(
                    {
                        "schema_version": 5,
                        "project_id": "legacy",
                        "target_game": "kk",
                        "mod_type": "accessory",
                        "manifest": {"guid": "legacy", "name": "legacy"},
                        "workflow": {
                            "mode": "template_retarget",
                            "current_step": "template_source",
                        },
                    }
                ),
                encoding="utf-8",
            )
            project = load_mod_project(root)
            self.assertEqual(project.schema_version, 7)
            self.assertEqual(project.workflow.mode, "template_retarget")

    def test_real_template_mesh_bone_texture_and_zipmod_roundtrip(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            project = create_builtin_mod_project(
                root / "Project", name="Triangle", mod_type="accessory"
            )
            source = _write_skinned_triangle(root)
            document, model, conversion = import_model_document(project, source)
            self.assertIsNone(conversion)
            self.assertEqual(len(document.renderers), 1)
            self.assertEqual(len(model.bones), 1)
            self.assertEqual(len(project.renderer_operations), 1)
            project.renderer_operations[0].confirmed = True
            thumb = project.root / "Thumbnail" / "thumb.png"
            thumb.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (64, 64), (255, 0, 128, 128)).save(thumb)
            texture = project.root / "Textures" / "main.png"
            Image.new("RGBA", (32, 32), (0, 128, 255, 255)).save(texture)
            project.thumbnail_path = thumb.relative_to(project.root).as_posix()
            project.template_targets[0].material_overrides.append(
                TemplateMaterialOverride(
                    renderer_path="OnionRenderer",
                    slot_index=0,
                    template_material="Onion Material",
                    texture_slots={"_MainTex": "Textures/main.png"},
                    float_properties={"_Glossiness": 0.25},
                    keywords=["ONION_TEST"],
                    render_queue=2450,
                )
            )
            project.manifest.guid = "onion.test.triangle"
            project.manifest.author = "Tester"
            project.manifest.version = "1.0.0"
            patch_result = build_bundle_patch(project)
            self.assertTrue(patch_result.ok, patch_result.errors)
            self.assertTrue(Path(patch_result.output_path).is_file())
            self.assertTrue(patch_result.verification.ok)
            self.assertGreater(len(patch_result.expected_diff.added_path_ids), 0)
            import UnityPy

            environment = UnityPy.load(Path(patch_result.output_path).read_bytes())
            game_object_names = {
                str(obj.read().m_Name)
                for obj in environment.objects
                if obj.type.name == "GameObject"
            }
            texture_names = {
                str(obj.read().m_Name)
                for obj in environment.objects
                if obj.type.name == "Texture2D"
            }
            self.assertIn("OnionBone", game_object_names)
            self.assertTrue(
                any(name.startswith("triangle_") and name.endswith("_thumb") for name in texture_names)
            )
            self.assertTrue(any(name.startswith("main_") for name in texture_names))
            renderer = next(
                obj.read()
                for obj in environment.objects
                if obj.type.name == "SkinnedMeshRenderer"
            )
            self.assertEqual(len(renderer.m_Bones), 1)
            self.assertNotEqual(renderer.m_Bones[0].path_id, 13341)
            entry = project.list_entries[0]
            self.assertEqual(entry.thumb_ab, entry.main_ab)
            self.assertTrue(entry.thumb_tex.endswith("_thumb"))
            report = build_zipmod(project)
            self.assertTrue(report.ok, [item.message for item in report.diagnostics])
            with zipfile.ZipFile(report.output_path) as archive:
                names = archive.namelist()
                self.assertIn("manifest.xml", names)
                self.assertNotIn("Imported/TemplateArchive/template.zip", names)
                self.assertIn("abdata/" + entry.main_ab, names)
            builtin_project_sources_unchanged(project)

    def test_multi_renderer_addition_is_deterministic(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            project = create_builtin_mod_project(
                root / "Project", name="Multi", mod_type="accessory"
            )
            import_model_document(project, _write_multi_renderer_triangle(root))
            for operation in project.renderer_operations:
                operation.confirmed = True
            first = build_bundle_patch(project)
            self.assertTrue(first.ok, first.errors)
            first_hash = sha256_file(first.output_path)
            first_added = list(first.expected_diff.added_path_ids)
            second = build_bundle_patch(project)
            self.assertTrue(second.ok, second.errors)
            self.assertEqual(sha256_file(second.output_path), first_hash)
            self.assertEqual(second.expected_diff.added_path_ids, first_added)
            import UnityPy

            environment = UnityPy.load(Path(second.output_path).read_bytes())
            self.assertEqual(
                sum(
                    obj.type.name == "SkinnedMeshRenderer"
                    for obj in environment.objects
                ),
                2,
            )

    def test_real_template_supports_all_renderer_replace_merge_modes(self):
        for operation_type in (
            "replace_full",
            "replace_submesh",
            "merge_submeshes",
            "merge_renderer",
        ):
            with self.subTest(operation_type=operation_type), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                project = create_builtin_mod_project(
                    root / "Project", name=operation_type, mod_type="accessory"
                )
                source_hash = sha256_file(
                    project.owned_path(project.builtin_template.bundle_path)
                )
                import_model_document(project, _write_skinned_triangle(root))
                operation = project.renderer_operations[0]
                operation.operation_type = operation_type
                operation.confirmed = True
                if operation_type in {"replace_submesh", "merge_submeshes"}:
                    operation.source_submesh = 0
                    operation.target_submesh = 0
                if operation_type == "merge_renderer":
                    operation.target_parent_path = project.builtin_template.merge_parent
                result = build_bundle_patch(project, preview=True)
                self.assertTrue(result.ok, result.errors)
                self.assertTrue(result.verification.ok, result.verification.errors)
                self.assertEqual(
                    sha256_file(project.owned_path(project.builtin_template.bundle_path)),
                    source_hash,
                )
                import UnityPy

                environment = UnityPy.load(Path(result.output_path).read_bytes())
                renderers = [
                    obj.read()
                    for obj in environment.objects
                    if obj.type.name == "SkinnedMeshRenderer"
                ]
                self.assertEqual(
                    len(renderers), 2 if operation_type == "merge_renderer" else 1
                )
                meshes = {
                    obj.path_id: obj.read()
                    for obj in environment.objects
                    if obj.type.name == "Mesh"
                }
                renderer_meshes = [meshes[item.m_Mesh.path_id] for item in renderers]
                if operation_type in {"replace_full", "replace_submesh"}:
                    self.assertEqual(renderer_meshes[0].m_VertexData.m_VertexCount, 3)
                elif operation_type == "merge_submeshes":
                    mesh = renderer_meshes[0]
                    self.assertEqual(len(mesh.m_SubMeshes), 2)
                    self.assertGreater(mesh.m_VertexData.m_VertexCount, 3)
                else:
                    self.assertIn(
                        3,
                        [item.m_VertexData.m_VertexCount for item in renderer_meshes],
                    )

    def test_common_unity_asset_copy_clones_dependency_closure(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            project = create_builtin_mod_project(
                root / "Project", name="Assets", mod_type="accessory"
            )
            import_model_document(project, _write_skinned_triangle(root))
            project.renderer_operations[0].confirmed = True
            import UnityPy

            template = project.owned_path(project.builtin_template.bundle_path)
            source_hash = sha256_file(template)
            environment = UnityPy.load(template.read_bytes())
            material = next(
                obj for obj in environment.objects if obj.type.name == "Material"
            )
            project.asset_operations = [
                AssetEditOperation(
                    operation_type="copy",
                    asset_type="Material",
                    source_bundle=project.builtin_template.bundle_path,
                    source_path_id=material.path_id,
                    payload={"container_name": "CopiedMaterial"},
                )
            ]
            result = build_bundle_patch(project, preview=True)
            self.assertTrue(result.ok, result.errors)
            output = UnityPy.load(Path(result.output_path).read_bytes())
            self.assertGreater(
                sum(obj.type.name == "Material" for obj in output.objects),
                sum(obj.type.name == "Material" for obj in environment.objects),
            )
            bundle = next(
                obj.read_typetree()
                for obj in output.objects
                if obj.type.name == "AssetBundle"
            )
            self.assertIn(
                "CopiedMaterial", [str(item[0]) for item in bundle["m_Container"]]
            )
            self.assertEqual(sha256_file(template), source_hash)

    def test_builtin_template_renderer_exports_directly_to_fbx(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            project = create_builtin_mod_project(
                root / "Project", name="Export", mod_type="accessory"
            )
            template = project.owned_path(project.builtin_template.bundle_path)
            source_hash = sha256_file(template)
            output = export_bundle_renderer_fbx(
                project,
                project.builtin_template.bundle_path,
                0,
                root / "模板导出.fbx",
            )
            self.assertTrue(output.is_file())
            inspected = run_native_fbx(
                "inspect_fbx", input_path=output, work_dir=root / "tasks"
            )
            self.assertTrue(inspected.ok, inspected.errors)
            self.assertEqual(len(inspected.summary["renderers"]), 1)
            self.assertGreater(inspected.summary["renderers"][0]["vertex_count"], 0)
            self.assertGreaterEqual(inspected.summary["skins"][0]["joint_count"], 1)
            glb = export_bundle_renderer_glb(
                project,
                project.builtin_template.bundle_path,
                0,
                root / "模板导出.glb",
            )
            gltf_model = load_gltf_model(glb)
            self.assertEqual(len(gltf_model.renderers), 1)
            self.assertGreater(
                len(gltf_model.renderers[0].primitives[0].positions), 0
            )
            self.assertGreaterEqual(len(gltf_model.bones), 1)
            self.assertEqual(sha256_file(template), source_hash)


if __name__ == "__main__":
    unittest.main()
