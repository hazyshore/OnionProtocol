import json
import tempfile
import unittest
from pathlib import Path

from core.koi_mod_studio import (
    CURRENT_PROJECT_SCHEMA,
    ModAsset,
    ModListEntry,
    create_mod_project,
    load_mod_project,
    save_mod_project,
)
from core.koi_mod_studio.project import ensure_within_workspace, normalize_relative_path


class ModStudioProjectTests(unittest.TestCase):
    def test_project_roundtrip_creates_fixed_workspace_and_preserves_unknown_fields(
        self,
    ):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "示例 Mod"
            project = create_mod_project(root, name="测试饰品", author="作者")
            project.unknown_fields["future_field"] = {"enabled": True}
            (root / "Source" / "hat.fbx").write_bytes(b"fbx")
            project.assets.append(
                ModAsset(
                    "model",
                    "Source/hat.fbx",
                    name="hat",
                    bundle_name="chara/onion/hat.unity3d",
                )
            )
            save_mod_project(project)

            loaded = load_mod_project(root)

            self.assertEqual(loaded.manifest.name, "测试饰品")
            self.assertEqual(loaded.unknown_fields["future_field"], {"enabled": True})
            self.assertTrue((root / ".onionmod" / "project.json").is_file())
            for name in (
                "Source",
                "Textures",
                "Thumbnail",
                "UnityProject",
                "Imported",
                "Build",
                "dist",
                "reports",
                ".backups",
            ):
                self.assertTrue((root / name).is_dir(), name)

    def test_future_schema_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root, name="x", author="a")
            path = project.metadata_path
            data = json.loads(path.read_text(encoding="utf-8"))
            data["schema_version"] = 999
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_mod_project(root)

    def test_changed_project_metadata_keeps_workspace_backup(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root, name="before", author="a")
            project.manifest.name = "after"
            save_mod_project(project)
            backups = list((root / ".backups").glob("project-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertIn('"name": "before"', backups[0].read_text(encoding="utf-8"))

    def test_workspace_rejects_absolute_parent_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp) / "workspace"
            root.mkdir()
            with self.assertRaises(ValueError):
                normalize_relative_path("../outside")
            with self.assertRaises(ValueError):
                normalize_relative_path("C:/outside")
            with self.assertRaises(ValueError):
                ensure_within_workspace(root, "../outside")

    def test_invalid_game_or_mod_type_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            with self.assertRaises(ValueError):
                create_mod_project(raw_tmp, target_game="other")

    def test_v1_project_migrates_workflow_and_structured_asset_bindings(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root, name="Legacy", author="A")
            (root / "Source" / "hat.fbx").write_bytes(b"fbx")
            project.assets = [
                ModAsset(
                    "model",
                    "Source/hat.fbx",
                    name="Hat",
                    bundle_name="chara/hat.unity3d",
                    prefab_name="p_hat",
                )
            ]
            project.list_entries = [
                ModListEntry("accessory_head", 7, "Hat", "chara/hat.unity3d", "p_hat")
            ]
            save_mod_project(project)
            data = json.loads(project.metadata_path.read_text(encoding="utf-8"))
            data["schema_version"] = 1
            for key in ("workflow", "analysis_cache", "safe_edit_operations"):
                data.pop(key, None)
            asset = data["assets"][0]
            for key in ("resource_id", "prefab", "material_bindings"):
                asset.pop(key, None)
            asset["shader"] = "KK/Legacy"
            asset["material_slots"] = {"Hat": "Textures/hat.png"}
            project.metadata_path.write_text(json.dumps(data), encoding="utf-8")

            loaded = load_mod_project(root)

            self.assertEqual(loaded.schema_version, CURRENT_PROJECT_SCHEMA)
            self.assertEqual(loaded.workflow.mode, "new_build")
            self.assertTrue(loaded.assets[0].resource_id)
            self.assertEqual(
                loaded.assets[0].material_bindings[0].texture_slots["_MainTex"],
                "Textures/hat.png",
            )
            self.assertEqual(
                loaded.list_entries[0].asset_id, loaded.assets[0].resource_id
            )


if __name__ == "__main__":
    unittest.main()
