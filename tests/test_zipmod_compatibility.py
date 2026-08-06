import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_cache import (
    build_global_zipmod_index,
    load_global_zipmod_compatibility_status,
)
from core.koi_loader.zipmod_compatibility import analyze_zipmod_compatibility


def _info(
    path: str,
    guid: str,
    *,
    game: str = "",
    flags: list[str] | None = None,
    migrations: list[str] | None = None,
) -> ZipmodInfo:
    return ZipmodInfo(
        guid=guid,
        name=Path(path).stem,
        version="1.0",
        author="Tester",
        description="",
        game=game,
        schema_ver="1",
        path=path,
        relative_path=Path(path).name,
        file_name=Path(path).name,
        file_size=10,
        enabled=True,
        source_root="/mods",
        migration_guids=list(migrations or []),
        content_flags=list(flags or []),
    )


class ZipmodCompatibilityTests(unittest.TestCase):
    @staticmethod
    def _write_studio_zipmod(path: Path, rows: list[str]) -> None:
        manifest = """<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1"><guid>com.example.studio</guid><name>Studio Test</name></manifest>
"""
        item_list = "\n".join(rows) + "\n"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.xml", manifest)
            archive.writestr("abdata/studio/info/test/ItemList_01.csv", item_list)

    def test_studio_item_list_short_rows_are_critical_and_persisted(self):
        header = "ID,BigCategory,MidCategory,Name,Manifest,Bundle,Object,Child,IsAnime,IsColor,Pattern,IsColor2,Pattern,IsColor3,Pattern,Scale,Emission"
        short_row = "1,1555,44,Book 1,abdata,bundle.unity3d,Book_1"
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "mods"
            root.mkdir()
            self._write_studio_zipmod(root / "broken_studio.zipmod", [header, short_row])
            cache = Path(raw) / "cache.sqlite3"

            result = build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache,
            )

            info = result.sources[0].scan.index["com.example.studio"]
            self.assertEqual(info.studio_csv_issues[0]["kind"], "short_row")
            source = result.compatibility.sources[0]
            self.assertEqual(source.status, "critical")
            self.assertEqual(source.severe_count, 1)
            issue = next(item for item in source.issues if item.code == "studio_csv_invalid")
            self.assertIn("columns=7", issue.details)
            self.assertIn("expected>=16", issue.details)

            persisted = load_global_zipmod_compatibility_status(cache)
            self.assertEqual(persisted[0]["status"], "critical")
            self.assertIn(
                "studio_csv_invalid",
                {item["code"] for item in persisted[0]["issues"]},
            )

    def test_studio_item_list_allows_legacy_16_columns_and_ignores_blank_rows(self):
        decorative_header = "gonna,have,me,some,fun"
        legacy_row = "1,3,88000,Switch,,studio/switch.unity3d,switch,,FALSE,FALSE,FALSE,FALSE,FALSE,FALSE,FALSE,TRUE"
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "mods"
            root.mkdir()
            self._write_studio_zipmod(
                root / "legacy_studio.zipmod",
                [decorative_header, legacy_row, ""],
            )

            result = build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=Path(raw) / "cache.sqlite3",
            )

            info = result.sources[0].scan.index["com.example.studio"]
            self.assertEqual(info.studio_csv_issues, [])
            self.assertNotIn(
                "studio_csv_invalid",
                {item.code for item in result.compatibility.sources[0].issues},
            )

    def test_game_mismatch_and_duplicate_guid_are_reported(self):
        scan = ZipmodScanResult(
            root="/mods",
            index={"com.example.mod": _info("/mods/a.zipmod", "com.example.mod", game="KKS")},
            duplicates=[_info("/mods/b.zipmod", "com.example.mod", game="KKS")],
        )
        report = analyze_zipmod_compatibility(
            [SimpleNamespace(source_key="kk_mods", source_label="KK Mods", game="kk", root="/mods", scan=scan)]
        )

        source = report.sources[0]
        self.assertEqual(source.status, "warning")
        self.assertEqual(source.game_mismatch_count, 2)
        self.assertEqual(source.duplicate_guid_count, 1)
        self.assertEqual(
            {item.code for item in source.issues},
            {"game_mismatch", "duplicate_guid"},
        )

    def test_migration_alias_is_not_counted_as_another_file(self):
        info = _info(
            "/mods/a.zipmod",
            "com.example.new",
            migrations=["com.example.old"],
        )
        scan = ZipmodScanResult(
            root="/mods",
            index={"com.example.new": info, "com.example.old": info},
        )
        report = analyze_zipmod_compatibility(
            [SimpleNamespace(source_key="kk_mods", game="kk", scan=scan)]
        )
        self.assertEqual(report.sources[0].duplicate_guid_count, 0)
        self.assertEqual(report.sources[0].valid_mods, 1)

    def test_special_and_mixed_content_are_not_called_corrupt(self):
        info = _info(
            "/mods/shader.zipmod",
            "com.example.shader",
            flags=["character_custom", "shader"],
        )
        scan = ZipmodScanResult(root="/mods", index={info.guid: info})
        report = analyze_zipmod_compatibility(
            [SimpleNamespace(source_key="repo", game="repository", scan=scan)]
        )
        source = report.sources[0]
        self.assertEqual(source.status, "warning")
        self.assertEqual(source.severe_count, 0)
        self.assertEqual(source.special_resource_count, 1)
        self.assertIn("mixed_content", {item.code for item in source.issues})

    def test_bad_files_and_invisible_paths_are_critical(self):
        scan = ZipmodScanResult(
            root="/mods",
            bad_files=["broken.zipmod", "路径含不可见字符：作者\u200b/mod.zipmod"],
        )
        report = analyze_zipmod_compatibility(
            [SimpleNamespace(source_key="kk_mods", game="kk", scan=scan)]
        )
        source = report.sources[0]
        self.assertEqual(source.severe_count, 2)
        self.assertEqual(source.warning_count, 0)
        self.assertEqual(source.status, "critical")
        suspicious = next(item for item in source.issues if item.code == "suspicious_path")
        self.assertEqual(suspicious.severity, "critical")

    def test_build_persists_report_for_status_without_rescanning(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "mods"
            cache = Path(raw) / "cache.sqlite3"
            root.mkdir()
            result = build_global_zipmod_index(
                [{"source_key": "kk_mods", "source_label": "KK Mods", "game": "kk", "root": str(root)}],
                cache_path=cache,
            )
            self.assertIsNotNone(result.compatibility)
            rows = load_global_zipmod_compatibility_status(cache)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["source_key"], "kk_mods")
            self.assertEqual(rows[0]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
