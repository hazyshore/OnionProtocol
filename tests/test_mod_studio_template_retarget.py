from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import (
    ImportedBundleAnalysis,
    ImportedObjectRecord,
    TemplateRetargetOperation,
    create_mod_project,
    import_template_source,
    import_template_companions,
    infer_template_contract,
    inspect_template_source,
    template_target_fingerprint,
    validate_template_step,
    register_template_output,
    build_zipmod,
    ModListEntry,
)


CSV = """122\r
0\r
0\r
ID,Kind,Possess,Name,MainManifest,MainAB,MainData,Parent,ThumbAB,ThumbTex\r
1,0,1,模板,,chara/moban.unity3d,hair,a_n_headtop,,\r
""".encode("utf-8-sig")


class ModStudioTemplateRetargetTests(unittest.TestCase):
    def _archive(self, root: Path) -> Path:
        archive = root / "模板.zip"
        with zipfile.ZipFile(archive, "w") as handle:
            handle.writestr("abdata/chara/moban.unity3d", b"bundle")
            handle.writestr("abdata/list/characustom/122.csv", CSV)
            handle.writestr(
                "manifest.xml",
                "<manifest schema-ver='1'><guid>moban</guid><name>模板</name><game /></manifest>",
            )
        return archive

    def test_inspect_and_import_zip_selects_main_ab_without_touching_source(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            archive = self._archive(root)
            before = archive.read_bytes()
            inspection = inspect_template_source(archive)
            self.assertEqual(inspection.main_data, "hair")
            self.assertEqual(inspection.selected_bundle, "abdata/chara/moban.unity3d")
            project = create_mod_project(
                root / "project", workflow_mode="template_retarget"
            )
            imported = import_template_source(project, archive)
            self.assertEqual(archive.read_bytes(), before)
            self.assertTrue(
                (
                    project.root / "Imported/TemplateSource/abdata/chara/moban.unity3d"
                ).is_file()
            )
            self.assertEqual(imported.list_entries[0].main_data, "hair")
            self.assertEqual(project.template_source.source_sha256, inspection.sha256)

    def test_zip_slip_duplicate_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            traversal = root / "traversal.zip"
            with zipfile.ZipFile(traversal, "w") as handle:
                handle.writestr("../escape", b"x")
            with self.assertRaises(ValueError):
                inspect_template_source(traversal)

            duplicate = root / "duplicate.zip"
            with zipfile.ZipFile(duplicate, "w") as handle:
                handle.writestr("A.txt", b"a")
                handle.writestr("a.txt", b"b")
            with self.assertRaises(ValueError):
                inspect_template_source(duplicate)

            linked = root / "linked.zip"
            with zipfile.ZipFile(linked, "w") as handle:
                info = zipfile.ZipInfo("link")
                info.create_system = 3
                info.external_attr = 0o120777 << 16
                handle.writestr(info, "target")
            with self.assertRaises(ValueError):
                inspect_template_source(linked)

    def test_single_bundle_accepts_hashed_companion_csv_manifest_and_thumbnail(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = root / "moban.unity3d"
            bundle.write_bytes(b"bundle")
            csv_path = root / "moban.csv"
            csv_path.write_bytes(CSV)
            manifest = root / "manifest.xml"
            manifest.write_text(
                "<manifest schema-ver='1'><guid>moban</guid><name>旧模板</name></manifest>",
                encoding="utf-8",
            )
            thumbnail = root / "thumb.png"
            thumbnail.write_bytes(b"png")
            project = create_mod_project(
                root / "project", workflow_mode="template_retarget"
            )
            import_template_source(project, bundle)
            copied = import_template_companions(
                project, [csv_path, manifest, thumbnail]
            )
            self.assertEqual(len(copied), 3)
            self.assertEqual(project.list_entries[0].main_data, "hair")
            self.assertEqual(
                project.build_options["template_manifest"]["guid"], "moban"
            )
            self.assertEqual(len(project.template_source.companion_sha256), 3)
            csv_path.write_bytes(b"changed")
            codes = {
                item.code
                for item in validate_template_step(
                    project, phase="package", deep_integrity=True
                )
            }
            self.assertIn("template_companion_hash", codes)

    def test_contract_inference_protects_root_and_n_move(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            archive = self._archive(root)
            project = create_mod_project(
                root / "project", workflow_mode="template_retarget"
            )
            import_template_source(project, archive)
            analysis = ImportedBundleAnalysis(
                source_path=project.template_source.bundle_path,
                source_sha256="fake",
                top_level_assets=[1],
                objects=[
                    ImportedObjectRecord(
                        "GameObject", 1, "hair", hierarchy_path="hair"
                    ),
                    ImportedObjectRecord(
                        "GameObject", 2, "N_move", hierarchy_path="hair/N_move"
                    ),
                    ImportedObjectRecord(
                        "GameObject", 3, "骨架", hierarchy_path="hair/N_move/骨架"
                    ),
                    ImportedObjectRecord(
                        "GameObject", 4, "n_c", hierarchy_path="hair/N_move/n_c"
                    ),
                    ImportedObjectRecord(
                        "SkinnedMeshRenderer", 5, hierarchy_path="hair/N_move/n_c"
                    ),
                    ImportedObjectRecord(
                        "MonoBehaviour",
                        6,
                        details={"component_type": "DynamicBone"},
                        hierarchy_path="hair/N_move",
                        references=[3],
                    ),
                ],
            )
            target = infer_template_contract(project, analysis=analysis)
            decisions = {item.hierarchy_path: item for item in target.node_decisions}
            self.assertTrue(decisions["hair"].protected)
            self.assertTrue(decisions["hair/N_move"].protected)
            self.assertEqual(decisions["hair/N_move/骨架"].action, "replace")
            self.assertEqual(decisions["hair/N_move/n_c"].action, "replace")
            self.assertEqual(target.required_components, ["DynamicBone"])
            self.assertEqual(
                target.component_bindings[0].old_target_path, "hair/N_move/骨架"
            )

            decisions["hair"].action = "delete"
            errors = validate_template_step(project, "template_contract")
            self.assertIn("template_protected_delete", {item.code for item in errors})

    def test_fingerprint_changes_and_unconfirmed_operation_blocks(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            archive = self._archive(root)
            project = create_mod_project(
                root / "project", workflow_mode="template_retarget"
            )
            import_template_source(project, archive)
            target = infer_template_contract(
                project,
                analysis=ImportedBundleAnalysis(
                    source_path="x",
                    source_sha256="x",
                    top_level_assets=[1],
                    objects=[
                        ImportedObjectRecord(
                            "GameObject", 1, "hair", hierarchy_path="hair"
                        ),
                        ImportedObjectRecord(
                            "GameObject", 2, "N_move", hierarchy_path="hair/N_move"
                        ),
                    ],
                ),
            )
            target.operations.append(
                TemplateRetargetOperation(
                    operation_type="merge_skeleton", target_path="hair/N_move"
                )
            )
            before = template_target_fingerprint(project, target)
            target.operations[0].confirmed = True
            self.assertNotEqual(before, template_target_fingerprint(project, target))
            target.operations[0].confirmed = False
            codes = {item.code for item in validate_template_step(project)}
            self.assertIn("template_operation_unconfirmed", codes)

    def test_readiness_uses_fast_stats_while_deep_integrity_hashes(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "moban.unity3d"
            source.write_bytes(b"bundle")
            project = create_mod_project(
                root / "project", workflow_mode="template_retarget"
            )
            import_template_source(project, source)
            with patch(
                "core.koi_mod_studio.template_retarget._source_digest",
                side_effect=AssertionError("readiness must not hash"),
            ):
                validate_template_step(project, phase="readiness")
            with patch(
                "core.koi_mod_studio.template_retarget._source_digest",
                side_effect=RuntimeError("deep hash called"),
            ):
                messages = [
                    item.message
                    for item in validate_template_step(
                        project, phase="package", deep_integrity=True
                    )
                ]
            self.assertIn("deep hash called", messages)

    def test_package_contains_generated_bundle_not_imported_template_tree(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "moban.unity3d"
            source.write_bytes(b"template-source")
            project = create_mod_project(
                root / "project",
                name="Retarget",
                author="Author",
                workflow_mode="template_retarget",
            )
            import_template_source(project, source)
            target = infer_template_contract(
                project,
                analysis=ImportedBundleAnalysis(
                    source_path="moban.unity3d",
                    source_sha256="x",
                    top_level_assets=[1],
                    objects=[
                        ImportedObjectRecord(
                            "GameObject", 1, "hair", hierarchy_path="hair"
                        ),
                        ImportedObjectRecord(
                            "GameObject", 2, "N_move", hierarchy_path="hair/N_move"
                        ),
                    ],
                ),
            )
            target.operations.append(
                TemplateRetargetOperation(
                    operation_type="merge_skeleton",
                    target_path="hair/N_move",
                    source_asset_id="model",
                    confirmed=True,
                )
            )
            preview = project.root / "Build" / "preview.json"
            preview.write_text("{}", encoding="utf-8")
            target.artifact.preview_report = preview.relative_to(
                project.root
            ).as_posix()
            project.list_entries = [
                ModListEntry(
                    "accessory_head",
                    123456,
                    "Retarget",
                    "chara/moban.unity3d",
                    "hair",
                    extra={"Parent": "a_n_headtop"},
                )
            ]
            generated = project.root / "Build" / "Generated" / "retarget.unity3d"
            generated.parent.mkdir(parents=True)
            generated.write_bytes(b"generated")
            register_template_output(
                project,
                target,
                generated,
                preview_report=preview,
                verified=True,
            )
            report = build_zipmod(project)
            self.assertTrue(report.ok, [item.message for item in report.diagnostics])
            with zipfile.ZipFile(report.output_path) as archive:
                names = archive.namelist()
            self.assertTrue(any("__onion_" in name for name in names))
            self.assertFalse(any(name.startswith("Imported/") for name in names))
            self.assertFalse(any("TemplateSource" in name for name in names))
            self.assertEqual(source.read_bytes(), b"template-source")


if __name__ == "__main__":
    unittest.main()
