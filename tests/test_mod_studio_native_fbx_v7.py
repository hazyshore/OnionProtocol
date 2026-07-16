from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from core.koi_mod_studio import (
    BundleDocumentRef,
    ImportedSceneDocument,
    MacroDocument,
    NativeFbxStatus,
    RendererEditOperation,
    AssetEditOperation,
    begin_editor_transaction,
    build_bundle_patch,
    builtin_project_sources_unchanged,
    create_builtin_mod_project,
    create_macro_document,
    import_model_document,
    load_mod_project,
    native_fbx_status,
    redo_editor_transaction,
    replay_macro_document,
    run_native_fbx,
    undo_editor_transaction,
)
from core.koi_mod_studio.fbx_export import export_scene_fbx
from core.koi_mod_studio.fbx_worker import load_scene_document
from core.koi_mod_studio.gltf_export import export_scene_glb
from core.koi_mod_studio.model_import import load_gltf_model


def _identity() -> list[float]:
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


def _scene_document() -> dict:
    transform = {
        "translation": [0.0, 0.0, 0.0],
        "rotation": [0.0, 0.0, 0.0, 1.0],
        "scale": [1.0, 1.0, 1.0],
    }
    morph = {
        "id": "blend:77",
        "name": "Smile",
        "weight": 0.0,
        "frames": [
            {
                "frame_index": 0,
                "name": "Smile_100",
                "full_weight": 100.0,
                "indices": [2],
                "position_deltas": [[0.0, 0.1, 0.0]],
                "normal_deltas": [[0.0, 0.0, 0.0]],
                "tangent_deltas": [[0.0, 0.0, 0.0]],
            }
        ],
    }
    return {
        "schema_version": 1,
        "engine": "test",
        "engine_version": "1",
        "settings": {"unit_meters": 1.0, "frames_per_second": 30.0},
        "nodes": [
            {
                "id": 1,
                "name": "骨骼",
                "path": "骨骼",
                "parent_id": -1,
                "attrib_type": "BONE",
                "local_transform": transform,
                "visible": True,
            },
            {
                "id": 2,
                "name": "模型",
                "path": "模型",
                "parent_id": -1,
                "attrib_type": "MESH",
                "local_transform": transform,
                "visible": True,
            },
        ],
        "renderers": [
            {
                "id": "renderer:2",
                "node_id": 2,
                "name": "模型",
                "path": "模型",
                "mesh_id": 3,
                "mesh_name": "三角形",
                "skin": {
                    "joints": [1],
                    "inverse_bind_matrices": [_identity()],
                },
                "primitives": [
                    {
                        "material_index": 0,
                        "positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                        "normals": [[0, 0, 1]] * 3,
                        "tangents": [[1, 0, 0, 1]] * 3,
                        "uv_sets": [
                            [[0, 0], [1, 0], [0, 1]],
                            [[0, 0], [0.5, 0], [0, 0.5]],
                        ],
                        "colors": [[1, 1, 1, 1]] * 3,
                        "joints": [[0, 0, 0, 0]] * 3,
                        "weights": [[1, 0, 0, 0]] * 3,
                        "indices": [0, 1, 2],
                        "morphs": [morph],
                    }
                ],
            }
        ],
        "materials": [
            {
                "id": 10,
                "name": "材质",
                "shading_model": "phong",
                "properties": {"DiffuseColor": [0.5, 0.6, 0.7, 1.0]},
                "textures": [],
            }
        ],
        "textures": [],
        "morphs": [{"renderer_id": "renderer:2", "channels": [morph]}],
        "animations": [
            {
                "id": 100,
                "name": "动作",
                "time_begin": 0.0,
                "time_end": 1.0,
                "layers": [
                    {
                        "name": "Base Layer",
                        "weight": 1.0,
                        "additive": False,
                        "properties": [
                            {
                                "element_id": 1,
                                "element_type": "NODE",
                                "element_name": "骨骼",
                                "property": "Lcl Translation",
                                "default": [0.0, 0.0, 0.0],
                                "curves": [
                                    [
                                        {"time": 0.0, "value": 0.0},
                                        {"time": 1.0, "value": 1.0},
                                    ],
                                    [],
                                    [],
                                ],
                            },
                            {
                                "element_id": 1,
                                "element_type": "NODE",
                                "element_name": "骨骼",
                                "property": "Lcl Rotation",
                                "default": [0.0, 0.0, 0.0],
                                "curves": [
                                    [],
                                    [],
                                    [
                                        {"time": 0.0, "value": 350.0},
                                        {"time": 1.0, "value": 10.0},
                                    ],
                                ],
                            },
                            {
                                "element_id": 1,
                                "element_type": "NODE",
                                "element_name": "骨骼",
                                "property": "Lcl Scaling",
                                "default": [1.0, 1.0, 1.0],
                                "curves": [
                                    [
                                        {"time": 0.0, "value": 1.0},
                                        {"time": 1.0, "value": 1.1},
                                    ],
                                    [],
                                    [],
                                ],
                            },
                            {
                                "element_id": 77,
                                "element_type": "BLEND_CHANNEL",
                                "element_name": "Smile",
                                "property": "DeformPercent",
                                "default": [0.0, 0.0, 0.0],
                                "curves": [
                                    [
                                        {"time": 0.0, "value": 0.0},
                                        {"time": 1.0, "value": 100.0},
                                    ]
                                ],
                            },
                        ],
                    }
                ],
            }
        ],
    }


class NativeFbxV7Tests(unittest.TestCase):
    def test_glb_import_preserves_extended_vertex_morph_and_animation_data(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = export_scene_glb(_scene_document(), root / "统一场景.glb")
            model = load_gltf_model(source)
            primitive = model.renderers[0].primitives[0]
            self.assertEqual(len(primitive.uv_sets), 2)
            self.assertEqual(primitive.uv_sets[1][1], (0.5, 0.0))
            self.assertEqual(primitive.colors[0], (1.0, 1.0, 1.0, 1.0))
            self.assertEqual(len(primitive.joints), 3)
            self.assertEqual(len(primitive.bind_poses), 1)
            self.assertEqual(primitive.morph_channels[0]["name"], "Smile_100")
            self.assertAlmostEqual(
                primitive.morph_channels[0]["frames"][0]["position_deltas"][0][1],
                0.1,
                places=5,
            )
            properties = model.animations[0]["layers"][0]["properties"]
            self.assertIn("Lcl Quaternion", {item["property"] for item in properties})
            deform = next(
                item for item in properties if item["property"] == "DeformPercent"
            )
            self.assertEqual(deform["curves"][0][-1]["value"], 100.0)

            project = create_builtin_mod_project(
                root / "Project", name="GLB", mod_type="accessory"
            )
            document, _loaded, conversion = import_model_document(project, source)
            self.assertIsNone(conversion)
            scene = project.imported_scenes[0]
            self.assertEqual(scene.resource_id, document.resource_id)
            self.assertEqual(scene.engine, "gltf_native")
            self.assertEqual(scene.morphs[0]["channels"][0]["name"], "Smile_100")
            self.assertEqual(scene.animations[0]["name"], "动作")

    def test_pinned_native_engine_hash_and_distribution_metadata(self):
        status = native_fbx_status()
        self.assertTrue(status.ok, status.messages)
        self.assertEqual(status.version, "0.0.5")
        if sys.platform == "win32" and sys.version_info[:2] == (3, 12):
            self.assertEqual(
                status.native_sha256,
                "1438fa84b7ed4d679cfac4b4433c6b2cee4475eeaa509279baaa628d9665492e",
            )
        descriptor = json.loads(
            (Path("resources") / "native_fbx" / "ufbx.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(descriptor["binding_version"], "0.0.5")
        self.assertEqual(
            descriptor["windows_x64_runtime_sha256"].casefold(),
            "1438fa84b7ed4d679cfac4b4433c6b2cee4475eeaa509279baaa628d9665492e",
        )

    def test_ascii_binary_fbx_and_isolated_worker_round_trip(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "中文 FBX"
            root.mkdir()
            for binary, filename in ((False, "模型 ASCII.fbx"), (True, "模型 Binary.fbx")):
                source = export_scene_fbx(
                    _scene_document(), root / filename, binary=binary
                )
                inspected = run_native_fbx(
                    "inspect_fbx", input_path=source, work_dir=root / "tasks"
                )
                self.assertTrue(inspected.ok, inspected.errors)
                self.assertEqual(len(inspected.summary["renderers"]), 1)
                self.assertEqual(inspected.summary["renderers"][0]["vertex_count"], 3)
                self.assertEqual(inspected.summary["skins"][0]["joint_count"], 1)
                self.assertEqual(inspected.summary["morphs"][0]["channels"][0]["name"], "Smile")
                self.assertEqual(inspected.summary["animations"][0]["name"], "动作")
                cache = root / f"{binary}.onionscene.gz"
                imported = run_native_fbx(
                    "import_fbx",
                    input_path=source,
                    scene_path=cache,
                    work_dir=root / "tasks",
                )
                self.assertTrue(imported.ok, imported.errors)
                document = load_scene_document(cache)
                self.assertEqual(document["renderers"][0]["mesh_name"], "三角形")
                self.assertEqual(
                    document["nodes"][0]["local_transform"]["rotation"],
                    [0.0, 0.0, 0.0, 1.0],
                )
                self.assertEqual(
                    document["nodes"][0]["local_transform"]["scale"],
                    [1.0, 1.0, 1.0],
                )
                self.assertEqual(
                    len(document["animations"][0]["layers"][0]["properties"]), 4
                )
                morph_frame = document["renderers"][0]["primitives"][0][
                    "morphs"
                ][0]["frames"][0]
                self.assertAlmostEqual(
                    morph_frame["position_deltas"][0][1], 0.1, places=5
                )
                self.assertEqual(
                    morph_frame["normal_deltas"][0], [0.0, 0.0, 0.0]
                )
                exported = run_native_fbx(
                    "export_fbx",
                    scene_path=cache,
                    output_path=root / f"往返-{binary}.fbx",
                    work_dir=root / "tasks",
                )
                self.assertTrue(exported.ok, exported.errors)
                self.assertEqual(exported.summary["renderers"][0]["vertex_count"], 3)

    def test_corrupt_fbx_timeout_and_cancel_are_isolated(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            damaged = root / "damaged.fbx"
            damaged.write_bytes(b"not an fbx")
            result = run_native_fbx(
                "validate_fbx", input_path=damaged, work_dir=root / "tasks"
            )
            self.assertFalse(result.ok)
            self.assertNotEqual(result.exit_code, 0)
            slow_command = [sys.executable, "-c", "import time; time.sleep(5)"]
            with (
                mock.patch(
                    "core.koi_mod_studio.native_fbx.native_fbx_status",
                    return_value=NativeFbxStatus(True),
                ),
                mock.patch(
                    "core.koi_mod_studio.native_fbx._worker_command",
                    return_value=slow_command,
                ),
            ):
                timed = run_native_fbx(
                    "inspect_fbx",
                    input_path=damaged,
                    work_dir=root / "timeout",
                    timeout=0.05,
                )
                self.assertTrue(timed.timed_out)
                cancelled_event = threading.Event()
                cancelled_event.set()
                cancelled = run_native_fbx(
                    "inspect_fbx",
                    input_path=damaged,
                    work_dir=root / "cancel",
                    cancel_event=cancelled_event,
                )
                self.assertTrue(cancelled.cancelled)

    def test_non_identity_bind_pose_round_trips(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            document = _scene_document()
            document["nodes"][0]["local_transform"] = copy.deepcopy(
                document["nodes"][0]["local_transform"]
            )
            document["nodes"][0]["local_transform"]["translation"] = [
                0.0,
                1.0,
                0.0,
            ]
            bind_pose = _identity()
            bind_pose[13] = -1.0
            document["renderers"][0]["skin"]["inverse_bind_matrices"] = [
                bind_pose
            ]
            source = export_scene_fbx(document, root / "bind.fbx", binary=True)
            cache = root / "bind.onionscene.gz"
            imported = run_native_fbx(
                "import_fbx",
                input_path=source,
                scene_path=cache,
                work_dir=root / "tasks",
            )
            self.assertTrue(imported.ok, imported.errors)
            actual = load_scene_document(cache)["renderers"][0]["skin"][
                "inverse_bind_matrices"
            ][0]
            for expected, value in zip(bind_pose, actual):
                self.assertAlmostEqual(value, expected, places=5)

    def test_native_fbx_skin_and_morph_are_written_to_real_template_copy(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = export_scene_fbx(
                _scene_document(), root / "带骨骼与形变.fbx", binary=True
            )
            project = create_builtin_mod_project(
                root / "Project", name="Morph", mod_type="accessory"
            )
            document, model, conversion = import_model_document(project, source)
            self.assertIsNone(conversion)
            self.assertEqual(document.resource_id, project.imported_scenes[0].resource_id)
            self.assertEqual(len(model.bones), 1)
            self.assertEqual(len(model.renderers[0].primitives[0].morph_channels), 1)
            self.assertEqual(project.imported_scenes[0].animations[0]["name"], "动作")
            project.renderer_operations[0].confirmed = True
            result = build_bundle_patch(project, preview=True)
            self.assertTrue(result.ok, result.errors)
            import UnityPy

            environment = UnityPy.load(Path(result.output_path).read_bytes())
            mesh = next(
                obj.read_typetree()
                for obj in environment.objects
                if obj.type.name == "Mesh" and obj.read_typetree().get("m_Name") == "模型"
            )
            self.assertEqual(mesh["m_VertexData"]["m_VertexCount"], 3)
            self.assertEqual(len(mesh["m_Shapes"]["channels"]), 1)
            self.assertEqual(len(mesh["m_Shapes"]["shapes"]), 1)
            self.assertEqual(len(mesh["m_Shapes"]["vertices"]), 1)
            self.assertAlmostEqual(
                mesh["m_Shapes"]["vertices"][0]["vertex"]["y"], 0.1, places=5
            )
            renderer = next(
                obj.read()
                for obj in environment.objects
                if obj.type.name == "SkinnedMeshRenderer"
            )
            self.assertEqual(len(renderer.m_Bones), 1)
            builtin_project_sources_unchanged(project)

    @unittest.skipUnless(
        Path(
            r"D:\Koikatu\abdata\adv\motion\controller\c-10\00.unity3d"
        ).is_file(),
        "需要用户合法安装的 KK AnimationClip 供体",
    )
    def test_real_kk_animationclip_donor_copy_and_fbx_curve_write(self):
        import UnityPy

        donor_source = Path(
            r"D:\Koikatu\abdata\adv\motion\controller\c-10\00.unity3d"
        )
        donor_hash = hashlib.sha256(donor_source.read_bytes()).hexdigest()
        donor_environment = UnityPy.load(donor_source.read_bytes())
        source_clip = next(
            obj
            for obj in donor_environment.objects
            if obj.type.name == "AnimationClip"
            and int(obj.read_typetree().get("m_MuscleClipSize", 0) or 0) == 0
        )
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source_fbx = export_scene_fbx(
                _scene_document(), root / "animation.fbx", binary=True
            )
            project = create_builtin_mod_project(
                root / "Project", name="Animation", mod_type="accessory"
            )
            import_model_document(project, source_fbx)
            project.renderer_operations[0].confirmed = True
            donor = project.root / "Imported" / "AssetDonor" / "animation.unity3d"
            donor.parent.mkdir(parents=True)
            shutil.copy2(donor_source, donor)
            project.asset_operations = [
                AssetEditOperation(
                    operation_type="copy",
                    asset_type="AnimationClip",
                    source_bundle=donor.relative_to(project.root).as_posix(),
                    source_path_id=source_clip.path_id,
                    payload={"container_name": "ImportedClip"},
                )
            ]
            copied = build_bundle_patch(project, preview=True)
            self.assertTrue(copied.ok, copied.errors)
            copied_environment = UnityPy.load(Path(copied.output_path).read_bytes())
            copied_clip_id = next(
                obj.path_id
                for obj in copied_environment.objects
                if obj.type.name == "AnimationClip"
            )
            project.asset_operations.append(
                AssetEditOperation(
                    operation_type="import_fbx_animation",
                    asset_type="AnimationClip",
                    target_path_id=copied_clip_id,
                    payload={
                        "scene_id": project.imported_scenes[0].resource_id,
                        "animation_id": "10",
                        "sample_rate": 30.0,
                        "euler_filter": True,
                        "precision": 6,
                    },
                )
            )
            written = build_bundle_patch(project, preview=True)
            self.assertTrue(written.ok, written.errors)
            output_environment = UnityPy.load(Path(written.output_path).read_bytes())
            output_clip = next(
                obj.read_typetree()
                for obj in output_environment.objects
                if obj.type.name == "AnimationClip"
            )
            self.assertEqual(output_clip["m_Name"], "动作")
            self.assertEqual(len(output_clip["m_PositionCurves"]), 1)
            self.assertEqual(len(output_clip["m_RotationCurves"]), 1)
            self.assertEqual(len(output_clip["m_ScaleCurves"]), 1)
            self.assertEqual(len(output_clip["m_FloatCurves"]), 1)
            self.assertFalse(output_clip["m_Compressed"])
            self.assertEqual(
                hashlib.sha256(donor_source.read_bytes()).hexdigest(),
                donor_hash,
            )
            builtin_project_sources_unchanged(project)

    def test_v6_migration_keeps_legacy_cache_and_unknown_fields(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            metadata = root / ".onionmod"
            metadata.mkdir()
            (metadata / "project.json").write_text(
                json.dumps(
                    {
                        "schema_version": 6,
                        "project_id": "legacy-v6",
                        "manifest": {"name": "Legacy"},
                        "workflow": {"mode": "bundle_retarget"},
                        "imported_models": [
                            {
                                "resource_id": "scene-old",
                                "source_path": "Imported/Models/a.fbx",
                                "source_sha256": "abc",
                                "intermediate_path": "Imported/Models/a.glb",
                                "renderers": [{"name": "Body"}],
                            }
                        ],
                        "structural_operations": [
                            {
                                "operation_id": "replace-old",
                                "operation_type": "replace_renderer",
                                "target_path": "hair/N_move/n_c",
                                "source_resource_id": "scene-old",
                                "payload": {"source_renderer_index": 0},
                                "confirmed": True,
                            }
                        ],
                        "future_extension": {"keep": True},
                    }
                ),
                encoding="utf-8",
            )
            project = load_mod_project(root)
            self.assertEqual(project.schema_version, 7)
            self.assertEqual(project.imported_scenes[0].engine, "legacy_gltf")
            self.assertEqual(project.renderer_operations[0].operation_type, "replace_full")
            self.assertTrue(project.renderer_operations[0].confirmed)
            self.assertEqual(project.unknown_fields["future_extension"], {"keep": True})
            self.assertTrue(any((root / ".backups").glob("project-*.json")))

    def test_macro_validation_is_atomic_and_transaction_undo_redo(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_builtin_mod_project(
                Path(raw) / "Project", name="Macro", mod_type="accessory"
            )
            project.imported_scenes = [
                ImportedSceneDocument(resource_id="scene-1", source_format="fbx")
            ]
            project.bundle_documents = [BundleDocumentRef(path_id=42, name="Mesh")]
            operation = RendererEditOperation(
                source_scene_id="scene-1",
                source_renderer_id="renderer:1",
                target_renderer_path="hair/N_move/n_c",
                confirmed=True,
            )
            project.renderer_operations = [operation]
            transaction = begin_editor_transaction(project, "Replace")
            self.assertTrue(undo_editor_transaction(project, transaction.transaction_id))
            self.assertFalse(operation.enabled)
            self.assertTrue(redo_editor_transaction(project, transaction.transaction_id))
            self.assertTrue(operation.enabled)
            macro = create_macro_document(project, "Safe Replace")
            inserted = replay_macro_document(project, macro)
            self.assertEqual(len(inserted), 1)
            before = len(project.renderer_operations)
            invalid = MacroDocument.from_dict(copy.deepcopy(macro.__dict__))
            invalid.commands = [
                *copy.deepcopy(macro.commands),
                {
                    "kind": "renderer",
                    "operation": {
                        **copy.deepcopy(macro.commands[0]["operation"]),
                        "source_scene_id": "missing-scene",
                    },
                },
            ]
            with self.assertRaisesRegex(ValueError, "来源场景不存在"):
                replay_macro_document(project, invalid)
            self.assertEqual(len(project.renderer_operations), before)
            wrong_hash = MacroDocument.from_dict(copy.deepcopy(macro.__dict__))
            wrong_hash.baseline_sha256 = "0" * 64
            with self.assertRaisesRegex(ValueError, "Baseline"):
                replay_macro_document(project, wrong_hash)


if __name__ == "__main__":
    unittest.main()
