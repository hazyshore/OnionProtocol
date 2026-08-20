import tempfile
import unittest
import zipfile
from pathlib import Path

from core.koi_loader.models import ModRequirement, ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_dependency_resolver import ZipmodDependencyResolver


def _zipmod_info(path: Path, guid: str, *, version: str = "1.0") -> ZipmodInfo:
    return ZipmodInfo(
        guid=guid,
        name=path.stem,
        version=version,
        author="Test Author",
        description="",
        game="kk",
        schema_ver="1",
        path=str(path),
        relative_path=path.name,
        file_name=path.name,
        file_size=path.stat().st_size,
        enabled=True,
        source_root=str(path.parent),
    )


def _write_zipmod(path: Path, guid: str, *, category: int, slot: int) -> ZipmodInfo:
    rows = [
        [str(category)],
        ["0"],
        ["abdata/list/characustom/test.csv"],
        ["ID", "Name", "MainAB", "MainData", "ThumbAB", "ThumbTex"],
        [str(slot), "Example", "abdata/example.unity3d", "data", "", ""],
    ]
    csv_text = "\n".join(",".join(row) for row in rows)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "manifest.xml",
            f"<manifest schema-ver=\"1\"><guid>{guid}</guid><name>{path.stem}</name><version>1.0</version><author>Test Author</author></manifest>",
        )
        zf.writestr("abdata/list/characustom/test.csv", csv_text)
    return _zipmod_info(path, guid)


class ZipmodDependencyResolverTests(unittest.TestCase):
    def test_single_guid_candidate_is_available_without_category_slot_validation(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            info = _write_zipmod(tmp / "match.zipmod", "com.example.mod", category=105, slot=61021)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": info})
            req = ModRequirement("com.example.mod", source="uar_modid", category="105", slot="61021")

            result = ZipmodDependencyResolver().resolve(scan, req, source="repository", confirmed_status="available")

            self.assertEqual(result.status, "available")
            self.assertEqual(result.validation_status, "unique_guid")
            self.assertEqual(result.confirmed_category, "")
            self.assertEqual(result.confirmed_slot, "")

    def test_single_guid_candidate_with_slot_mismatch_is_available_as_guid_fallback(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            info = _write_zipmod(tmp / "mismatch.zipmod", "com.example.mod", category=105, slot=1)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": info})
            req = ModRequirement("com.example.mod", source="uar_modid", category="105", slot="61021")

            result = ZipmodDependencyResolver().resolve(scan, req, source="repository", confirmed_status="available")

            self.assertEqual(result.status, "available")
            self.assertEqual(result.validation_status, "unique_guid")
            self.assertIn("唯一 GUID 命中", result.diagnostic)

    def test_multiple_guid_candidates_with_slot_mismatch_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            old_info = _write_zipmod(tmp / "old.zipmod", "com.example.mod", category=105, slot=1)
            other_info = _write_zipmod(tmp / "other.zipmod", "com.example.mod", category=105, slot=2)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": old_info}, duplicates=[other_info])
            req = ModRequirement("com.example.mod", source="uar_modid", category="105", slot="61021")

            result = ZipmodDependencyResolver().resolve(scan, req, source="repository", confirmed_status="available")

            self.assertEqual(result.status, "guid_only")
            self.assertEqual(result.validation_status, "multi_candidate_unverified")
            self.assertEqual(result.candidate_count, 2)

    def test_guid_only_repository_hit_is_available_when_unique(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            info = _write_zipmod(tmp / "guid.zipmod", "com.example.mod", category=105, slot=1)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": info})
            req = ModRequirement("com.example.mod", source="queue_modid")

            result = ZipmodDependencyResolver().resolve(scan, req, source="repository", confirmed_status="available")

            self.assertEqual(result.status, "available")
            self.assertEqual(result.validation_status, "unique_guid")

    def test_duplicate_candidate_can_satisfy_same_guid(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            old_info = _write_zipmod(tmp / "old.zipmod", "com.example.mod", category=105, slot=1)
            new_info = _write_zipmod(tmp / "new.zipmod", "com.example.mod", category=105, slot=61021)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": old_info}, duplicates=[new_info])
            req = ModRequirement("com.example.mod", source="uar_modid", category="105", slot="61021")

            result = ZipmodDependencyResolver().resolve(scan, req, source="repository", confirmed_status="available")

            self.assertEqual(result.status, "available")
            self.assertEqual(result.path, str(new_info.path))
            self.assertEqual(result.candidate_count, 2)
            self.assertEqual(result.validation_status, "confirmed")

    def test_guid_only_game_hit_counts_as_installed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            info = _write_zipmod(tmp / "installed.zipmod", "com.example.mod", category=105, slot=1)
            scan = ZipmodScanResult(root=str(tmp), index={"com.example.mod": info})
            req = ModRequirement("com.example.mod", source="queue_modid")

            result = ZipmodDependencyResolver().resolve(
                scan,
                req,
                source="game",
                confirmed_status="installed",
                allow_guid_only_installed=True,
            )

            self.assertEqual(result.status, "installed")
            self.assertEqual(result.validation_status, "unique_guid")

    def test_stale_index_candidate_is_not_treated_as_installed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            path = tmp / "removed.zipmod"
            info = _write_zipmod(path, "com.example.removed", category=105, slot=1)
            path.unlink()
            scan = ZipmodScanResult(root=str(tmp), index={info.guid: info})

            result = ZipmodDependencyResolver().resolve(
                scan,
                ModRequirement(info.guid),
                source="game",
                confirmed_status="installed",
                allow_guid_only_installed=True,
            )

            self.assertEqual(result.status, "not_found")

    def test_size_changed_index_candidate_is_not_treated_as_installed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            path = tmp / "changed.zipmod"
            info = _write_zipmod(path, "com.example.changed", category=105, slot=1)
            path.write_bytes(b"changed after indexing")
            scan = ZipmodScanResult(root=str(tmp), index={info.guid: info})

            result = ZipmodDependencyResolver().resolve(
                scan,
                ModRequirement(info.guid),
                source="game",
                confirmed_status="installed",
                allow_guid_only_installed=True,
            )

            self.assertEqual(result.status, "not_found")


if __name__ == "__main__":
    unittest.main()
