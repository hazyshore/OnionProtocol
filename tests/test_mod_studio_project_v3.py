import json
import tempfile
import unittest
from pathlib import Path

from core.koi_mod_studio import (
    CURRENT_PROJECT_SCHEMA,
    BundleAssetRef,
    ComponentDecision,
    MeshOperation,
    RebuildTarget,
    create_mod_project,
    load_mod_project,
    save_mod_project,
)


class ModStudioProjectV3Tests(unittest.TestCase):
    def test_v2_migrates_to_current_and_preserves_unknown_fields(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root, name="Legacy", author="A")
            data = project.to_dict()
            data["schema_version"] = 2
            data.pop("bundle_assets", None)
            data.pop("rebuild_targets", None)
            data.pop("blender_path", None)
            data["future_extension"] = {"keep": True}
            project.metadata_path.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )

            loaded = load_mod_project(root)

            self.assertEqual(loaded.schema_version, CURRENT_PROJECT_SCHEMA)
            self.assertEqual(loaded.unknown_fields["future_extension"], {"keep": True})
            self.assertTrue(list((root / ".backups").glob("project-*.json")))
            saved = json.loads(loaded.metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], CURRENT_PROJECT_SCHEMA)
            self.assertIn("rebuild_targets", saved)

    def test_v3_rebuild_types_roundtrip(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp), name="Rebuild", author="A")
            project.workflow.mode = "rebuild_imported"
            project.blender_path = "C:/Tools/Blender/blender.exe"
            project.bundle_assets = [
                BundleAssetRef(
                    bundle_path="abdata/chara/item.unity3d",
                    type_name="Mesh",
                    name="Body",
                    path_id=41,
                    main_data="p_item",
                    hierarchy_path="p_item/Body",
                )
            ]
            operation = MeshOperation(
                operation_type="replace_submesh",
                target_renderer_path="p_item/Body",
                target_submesh=1,
                source_asset_id="source-id",
                source_renderer_path="Body",
                source_submesh=0,
            )
            operation.transfer.normal_strategy = "target_nearest"
            operation.transfer.bone_strategy = "target_nearest"
            project.rebuild_targets = [
                RebuildTarget(
                    bundle_path="abdata/chara/item.unity3d",
                    main_data="p_item",
                    operations=[operation],
                    component_decisions=[
                        ComponentDecision(
                            "p_item", "DynamicBone", "template_handler", "模板提供"
                        )
                    ],
                )
            ]
            save_mod_project(project)

            loaded = load_mod_project(project.root)

            self.assertEqual(loaded.blender_path, project.blender_path)
            self.assertEqual(loaded.bundle_assets[0].path_id, 41)
            target = loaded.rebuild_targets[0]
            self.assertEqual(target.operations[0].operation_type, "replace_submesh")
            self.assertEqual(
                target.operations[0].transfer.normal_strategy, "target_nearest"
            )
            self.assertEqual(target.component_decisions[0].action, "template_handler")


if __name__ == "__main__":
    unittest.main()
