from __future__ import annotations

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path

from core.koi_mod_studio import (
    BundleDocumentRef,
    BundleEditTransaction,
    BundleVerificationReport,
    LowLevelArtifactState,
    LowLevelEditOperation,
    create_mod_project,
    export_bundle_asset,
    load_mod_project,
    save_mod_project,
    validate_project,
)


class BundleEditModelTests(unittest.TestCase):
    @unittest.skipUnless(
        Path(r"D:\Koikatu\abdata\sound\data\bgm\bgm_00.unity3d").is_file(),
        "需要用户合法安装的 KK AudioClip 样例",
    )
    def test_real_kk_audioclip_exports_without_touching_game_bundle(self):
        import UnityPy

        source = Path(r"D:\Koikatu\abdata\sound\data\bgm\bgm_00.unity3d")
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            bundle = project.root / "Imported" / "audio.unity3d"
            bundle.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, bundle)
            environment = UnityPy.load(bundle.read_bytes())
            clip = next(
                obj for obj in environment.objects if obj.type.name == "AudioClip"
            )
            output = export_bundle_asset(
                project,
                bundle.relative_to(project.root).as_posix(),
                clip.path_id,
                project.root / "Build" / "audio.wav",
            )
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 44)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_v5_low_level_models_round_trip_and_reject_escape_paths(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            project.bundle_documents = [
                BundleDocumentRef(
                    bundle_path="Imported/chara/body.unity3d",
                    type_name="Texture2D",
                    name="MainTex",
                    path_id=42,
                    references=[3],
                    referenced_by=[7],
                )
            ]
            operation = LowLevelEditOperation(
                bundle_path="Imported/chara/body.unity3d",
                operation_type="set_property",
                object_type="Material",
                object_name="BodyMat",
                path_id=7,
                typetree_path="m_SavedProperties.m_Floats[0].second",
                new_value=0.5,
            )
            project.low_level_operations = [operation]
            project.bundle_transactions = [
                BundleEditTransaction(
                    target_id="body",
                    bundle_path="Imported/chara/body.unity3d",
                    baseline_path="Build/LowLevel/body/Baseline/body.unity3d",
                    working_path="Build/LowLevel/body/Working/body.unity3d",
                    output_path="Build/LowLevel/body/Generated/body.unity3d",
                    operations=[operation],
                )
            ]
            project.bundle_verification["body"] = BundleVerificationReport(
                ok=True, object_count=1, path_ids_before=[7], path_ids_after=[7]
            )
            project.low_level_artifacts["body"] = LowLevelArtifactState(
                input_fingerprint="fingerprint", verified=True
            )
            save_mod_project(project)
            loaded = load_mod_project(project.root)
            self.assertEqual(loaded.schema_version, 7)
            self.assertEqual(loaded.bundle_documents[0].path_id, 42)
            self.assertEqual(
                loaded.low_level_operations[0].typetree_path, operation.typetree_path
            )
            self.assertTrue(loaded.bundle_verification["body"].ok)
            self.assertTrue(loaded.low_level_artifacts["body"].verified)

            with self.assertRaises(ValueError):
                LowLevelEditOperation(bundle_path="../outside.unity3d")

    def test_pending_low_level_operation_blocks_package_phase(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(
                Path(raw) / "project", workflow_mode="safe_edit"
            )
            project.low_level_operations = [
                LowLevelEditOperation(
                    bundle_path="Imported/body.unity3d",
                    object_type="Material",
                    object_name="Body",
                    typetree_path="m_Name",
                    new_value="Body_Changed",
                )
            ]
            diagnostics = validate_project(project, phase="package")
            self.assertIn("low_level_pending", {item.code for item in diagnostics})


if __name__ == "__main__":
    unittest.main()
