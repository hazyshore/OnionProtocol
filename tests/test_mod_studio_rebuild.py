import tempfile
import unittest
from pathlib import Path

from core.koi_mod_studio import (
    MeshOperation,
    ModAsset,
    ModListEntry,
    RebuildTarget,
    compare_rebuild_inventories,
    create_mod_project,
    rebuild_artifact_is_current,
    rebuild_target_fingerprint,
    register_rebuild_output,
    safe_split_bundle_path,
    snapshot_rebuild_inputs,
    validate_project,
)


class ModStudioRebuildTests(unittest.TestCase):
    def _project(self, root: Path):
        project = create_mod_project(root, name="Imported", author="A")
        project.workflow.mode = "rebuild_imported"
        bundle = root / "Imported" / "abdata" / "chara" / "multi.unity3d"
        bundle.parent.mkdir(parents=True)
        bundle.write_bytes(b"original bundle")
        model = root / "Source" / "edit.fbx"
        model.write_bytes(b"fbx")
        asset = ModAsset("model", "Source/edit.fbx", name="Edit")
        project.assets = [asset]
        project.list_entries = [
            ModListEntry("accessory_head", 7, "One", "chara/multi.unity3d", "p_one"),
            ModListEntry("accessory_head", 8, "Two", "chara/multi.unity3d", "p_two"),
        ]
        target = RebuildTarget(
            bundle_path="abdata/chara/multi.unity3d",
            main_data="p_one",
            operations=[
                MeshOperation(
                    target_renderer_path="p_one/Mesh", source_asset_id=asset.resource_id
                )
            ],
        )
        project.rebuild_targets = [target]
        return project, target, bundle

    def test_safe_split_snapshot_and_registration_leave_source_unchanged(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project, target, source = self._project(Path(raw_tmp))
            before = source.read_bytes()
            hashes = snapshot_rebuild_inputs(project, target)
            self.assertIn("abdata/chara/multi.unity3d", hashes)
            built = project.root / "Build" / "Unity" / "rebuilt.unity3d"
            built.parent.mkdir(parents=True)
            built.write_bytes(b"rebuilt")

            archive_path = register_rebuild_output(
                project,
                target,
                built.relative_to(project.root),
                verified=True,
            )

            self.assertEqual(source.read_bytes(), before)
            self.assertIn("__onion_", archive_path)
            self.assertEqual(
                project.list_entries[0].main_ab,
                safe_split_bundle_path(target.bundle_path, target.target_id),
            )
            self.assertEqual(project.list_entries[1].main_ab, "chara/multi.unity3d")
            self.assertTrue(rebuild_artifact_is_current(project, target))

    def test_target_fingerprint_ignores_sibling_list_update(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project, target, _ = self._project(Path(raw_tmp))
            built = project.root / "Build" / "Unity" / "rebuilt.unity3d"
            built.parent.mkdir(parents=True)
            built.write_bytes(b"rebuilt")
            register_rebuild_output(
                project, target, built.relative_to(project.root), verified=True
            )
            project.list_entries[1].main_ab = "chara/other.unity3d"
            self.assertTrue(rebuild_artifact_is_current(project, target))

    def test_inventory_equivalence_records_missing_extra_and_external_refs(self):
        baseline = [
            {"name": "a", "objectName": "p_a", "typeName": "GameObject"},
            {"name": "b", "objectName": "p_b", "typeName": "GameObject"},
        ]
        same = compare_rebuild_inventories(baseline, list(reversed(baseline)))
        self.assertTrue(same["inventory_equivalent"])
        changed = compare_rebuild_inventories(
            baseline, baseline[:1], unresolved_external=True
        )
        self.assertFalse(changed["all_top_level_assets"])
        self.assertTrue(changed["missing"])
        self.assertTrue(changed["unresolved_external_references"])

    def test_rebuild_readiness_does_not_require_new_mod_output_fields(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project, target, _ = self._project(Path(raw_tmp))
            report = (
                project.root
                / "Build"
                / "Rebuild"
                / target.target_id
                / "Reports"
                / "preview.json"
            )
            report.parent.mkdir(parents=True)
            report.write_text("{}", encoding="utf-8")
            target.artifact.preview_report = report.relative_to(project.root).as_posix()
            target.artifact.input_fingerprint = rebuild_target_fingerprint(
                project, target
            )

            diagnostics = validate_project(project, phase="readiness")

            codes = {item.code for item in diagnostics if item.severity == "error"}
            self.assertNotIn("bundle_name", codes)
            self.assertNotIn("prefab_name", codes)
            self.assertNotIn("analysis_stale", codes)
            self.assertNotIn("missing_thumbnail", codes)
            self.assertNotIn("list_asset_link", codes)


if __name__ == "__main__":
    unittest.main()
