import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.koi_mod_studio import ModAsset, ModListEntry, build_zipmod, create_mod_project, import_zipmod, inspect_zipmod, install_zipmod_copy, validate_project, validate_sideloader_logs
from core.koi_mod_studio.package import verify_zipmod
from core.koi_mod_studio.project import save_mod_project, sha256_file


class ModStudioPackageTests(unittest.TestCase):
    def _buildable_project(self, root: Path):
        project = create_mod_project(root, name="Hat", author="Tester", guid="com.example.hat")
        model = root / "Source" / "hat.fbx"
        model.write_bytes(b"fbx")
        project.assets = [ModAsset("model", "Source/hat.fbx", name="Hat", bundle_name="chara/onion/hat.unity3d", prefab_name="p_hat")]
        project.list_entries = [ModListEntry("accessory_head", 700001, "Hat", "chara/onion/hat.unity3d", "p_hat")]
        bundle = root / "Build" / "Unity" / "chara" / "onion" / "hat.unity3d"
        bundle.parent.mkdir(parents=True)
        bundle.write_bytes(b"synthetic bundle")
        project.build_options["bundle_outputs"] = {
            "abdata/chara/onion/hat.unity3d": bundle.relative_to(root).as_posix()
        }
        save_mod_project(project)
        return project

    def test_build_is_deterministic_and_only_publishes_after_verification(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = self._buildable_project(Path(raw_tmp))
            with patch("core.koi_mod_studio.package.verify_zipmod", return_value=([], ["manifest.xml"])):
                first = build_zipmod(project)
                first_hash = sha256_file(first.output_path)
                second = build_zipmod(project)
                second_hash = sha256_file(second.output_path)
            self.assertTrue(first.ok)
            self.assertEqual(first_hash, second_hash)
            self.assertFalse(Path(first.output_path + ".pending").exists())

    def test_zip_slip_import_is_rejected_and_source_stays_unchanged(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="x", author="a")
            marker = project.root / "Imported" / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            source = root / "bad.zipmod"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("../escape.txt", "bad")
            before = sha256_file(source)
            with self.assertRaises(ValueError):
                import_zipmod(project, source)
            self.assertEqual(before, sha256_file(source))
            self.assertFalse((root / "escape.txt").exists())
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

    def test_import_reads_manifest_and_supported_chalist_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="x", author="a")
            source = root / "source.zipmod"
            csv_raw = b"\xef\xbb\xbf122\r\n0\r\n0\r\nID,Kind,Possess,Name,MainManifest,MainAB,MainData,Parent,ThumbAB,ThumbTex\r\n7,0,1,Hat,,chara/hat.unity3d,p_hat,a_n_headtop,,\r\n"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("manifest.xml", '<manifest schema-ver="1"><guid>com.import.hat</guid><name>Imported</name><version>1.0</version><author>A</author></manifest>')
                archive.writestr("abdata/list/characustom/hat.csv", csv_raw)
                archive.writestr("abdata/chara/hat.unity3d", b"bundle")
            before = sha256_file(source)
            import_zipmod(project, source)
            self.assertEqual(project.manifest.guid, "com.import.hat")
            self.assertEqual(project.list_entries[0].item_id, 7)
            self.assertEqual(before, sha256_file(source))
            self.assertFalse(any(item.code == "missing_bundle" for item in validate_project(project)))
            with patch("core.koi_mod_studio.package.verify_zipmod", return_value=([], [])):
                report = build_zipmod(project)
            self.assertTrue(report.ok)
            with zipfile.ZipFile(report.output_path) as archive:
                names = archive.namelist()
            self.assertNotIn("abdata/list/characustom/hat.csv", names)
            self.assertTrue(any(name.startswith("abdata/list/characustom/onion/") for name in names))

    def test_install_refuses_same_guid(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = self._buildable_project(root / "project")
            package = root / "package.zipmod"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("manifest.xml", '<manifest><guid>com.example.hat</guid><name>Hat</name><author>Tester</author><version>1.0.0</version></manifest>')
            mods = root / "mods"
            mods.mkdir()
            existing = mods / "existing.zipmod"
            with zipfile.ZipFile(existing, "w") as archive:
                archive.writestr("manifest.xml", '<manifest><guid>com.example.hat</guid><name>x</name><author>a</author><version>1</version></manifest>')
            with patch("core.koi_mod_studio.package.verify_zipmod", return_value=([], [])):
                with self.assertRaises(FileExistsError):
                    install_zipmod_copy(project, package, mods)
                target = install_zipmod_copy(project, package, mods, allow_disabled_conflict=True)
            self.assertTrue(target.name.endswith(".zipmod.disabled"))
            self.assertTrue(target.is_file())

    def test_verify_rejects_non_zip(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            path = Path(raw_tmp) / "bad.zipmod"
            path.write_bytes(b"bad")
            diagnostics, _ = verify_zipmod(path)
            self.assertEqual(diagnostics[0].code, "invalid_zip")

    def test_sideloader_log_validation_requires_guid_without_error_line(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = self._buildable_project(root / "project")
            bepinex = root / "BepInEx"
            bepinex.mkdir()
            (bepinex / "LogOutput.log").write_text("Sideloader loaded com.example.hat version 1.0\n", encoding="utf-8")
            result = validate_sideloader_logs(project, bepinex)
            self.assertTrue(result.ok)
            (bepinex / "LogOutput.log").write_text("ERROR failed com.example.hat\n", encoding="utf-8")
            self.assertFalse(validate_sideloader_logs(project, bepinex).ok)

    def test_readiness_validation_does_not_require_outputs_but_package_validation_does(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            project = create_mod_project(Path(raw_tmp), name="Hat", author="A")
            readiness = validate_project(project, phase="readiness")
            package = validate_project(project, phase="package")
            self.assertFalse(any(item.code == "missing_bundle" for item in readiness))
            self.assertTrue(any(item.code == "missing_bundle" for item in package))
            self.assertTrue(any(item.code == "missing_model" and item.step == "source" for item in readiness))

    def test_zipmod_inspection_is_read_only_and_infers_route(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            source = Path(raw_tmp) / "hair.zipmod"
            csv_raw = b"\xef\xbb\xbf101\r\n0\r\n0\r\nID,Kind,Possess,Name,MainManifest,MainAB,MainData,ThumbAB,ThumbTex\r\n8,0,1,Hair,,chara/hair.unity3d,p_hair,,\r\n"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("manifest.xml", '<manifest><guid>com.example.hair</guid><name>Hair</name><author>A</author><version>1.0</version></manifest>')
                archive.writestr("abdata/list/characustom/hair.csv", csv_raw)
                archive.writestr("abdata/chara/hair.unity3d", b"bundle")
            before = sha256_file(source)
            result = inspect_zipmod(source)
            self.assertEqual(result.inferred_mod_type, "hair")
            self.assertEqual(result.bundle_paths, ["abdata/chara/hair.unity3d"])
            self.assertEqual(before, sha256_file(source))

    def test_project_change_marks_recorded_build_stale_for_install(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = self._buildable_project(root / "project")
            with patch("core.koi_mod_studio.package.verify_zipmod", return_value=([], [])):
                report = build_zipmod(project)
                self.assertTrue(report.ok)
                project.manifest.version = "2.0.0"
                with self.assertRaisesRegex(ValueError, "过期"):
                    install_zipmod_copy(project, report.output_path, root / "mods")

    def test_safe_edit_downgrades_legacy_manifest_and_mixed_category_to_warnings(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            project = create_mod_project(root / "project", name="Legacy", author="A", mod_type="clothing")
            source = root / "legacy.zipmod"
            source.write_bytes(b"legacy source remains read-only")
            project.source_zipmod = str(source)
            project.source_sha256 = sha256_file(source)
            project.workflow.mode = "safe_edit"
            project.manifest.guid = "[moonlight]legacy-mod-[2026.06.10]"
            project.list_entries = [ModListEntry("accessory_head", 7, "Hair ornament", "chara/legacy.unity3d", "p_legacy")]
            bundle = project.root / "Imported" / "abdata" / "chara" / "legacy.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")

            diagnostics = validate_project(project, phase="readiness")

            self.assertFalse(any(item.severity == "error" and item.code in {"manifest", "category_mod_type"} for item in diagnostics))
            self.assertTrue(any(item.severity == "warning" and item.code == "legacy_manifest" for item in diagnostics))
            self.assertTrue(any(item.severity == "warning" and item.code == "category_mod_type" for item in diagnostics))
            with patch("core.koi_mod_studio.package.verify_zipmod", return_value=([], [])):
                report = build_zipmod(project)
            self.assertTrue(report.ok)

            project.workflow.mode = "new_build"
            strict = validate_project(project, phase="readiness")
            self.assertTrue(any(item.severity == "error" and item.code == "manifest" for item in strict))
            self.assertTrue(any(item.severity == "error" and item.code == "category_mod_type" for item in strict))

    def test_compatibility_zipmod_readback_warns_for_missing_content_instead_of_blocking(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            package = Path(raw_tmp) / "manifest-only.zipmod"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("manifest.xml", '<manifest><guid>[legacy]</guid><name>Legacy</name><author>A</author><version>1</version></manifest>')
            strict, _ = verify_zipmod(package)
            compatible, _ = verify_zipmod(package, compatibility=True)
            self.assertTrue(any(item.severity == "error" and item.code == "missing_bundle" for item in strict))
            self.assertFalse(any(item.severity == "error" for item in compatible))
            self.assertTrue(any(item.severity == "warning" and item.code == "missing_bundle" for item in compatible))


if __name__ == "__main__":
    unittest.main()
