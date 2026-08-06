import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch

from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from ui.mod_repository.compatibility_review import (
    CompatibilityIssueFilterProxyModel,
    CompatibilityIssueTableModel,
    _IssueRow,
    _build_duplicate_groups,
    _reveal_mod_path,
)


def _info(path: str, guid: str, name: str) -> ZipmodInfo:
    return ZipmodInfo(
        guid=guid,
        name=name,
        version="1.0",
        author="Tester",
        description="",
        game="KK",
        schema_ver="1",
        path=path,
        relative_path=path,
        file_name=name + ".zipmod",
        file_size=100,
        enabled=True,
        source_root="/mods",
    )


class CompatibilityReviewTests(unittest.TestCase):
    def test_duplicate_groups_are_source_scoped_and_deduplicated_by_path(self):
        first = _info("/mods/one.zipmod", "com.example.same", "One")
        second = _info("/mods/two.zipmod", "com.example.same", "Two")
        scan = ZipmodScanResult(
            root="/mods",
            index={first.guid: first, "com.example.alias": first},
            duplicates=[second, first],
        )
        groups = _build_duplicate_groups({"kk_mods": scan})

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].guid, "com.example.same")
        self.assertEqual([item.name for item in groups[0].candidates], ["One", "Two"])

    def test_issue_model_exposes_all_review_columns(self):
        model = CompatibilityIssueTableModel(
            [
                _IssueRow(
                    severity="warning",
                    kind="duplicate_guid",
                    source="KK Mods",
                    guid="com.example.same",
                    name="One",
                    author="Tester",
                    relative_path="one.zipmod",
                    details="versions=2",
                )
            ]
        )
        self.assertEqual(model.columnCount(), 8)
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.data(model.index(0, 3)), "com.example.same")
        self.assertEqual(model.data(model.index(0, 7)), "versions=2")

    def test_issue_filter_proxy_filters_by_severity(self):
        model = CompatibilityIssueTableModel(
            [
                _IssueRow(
                    severity="critical",
                    kind="invalid_zipmod",
                    source="KK Mods",
                    guid="com.example.bad",
                    name="Bad",
                    author="Tester",
                    relative_path="bad.zipmod",
                    details="invalid",
                ),
                _IssueRow(
                    severity="warning",
                    kind="mixed_content",
                    source="KK Mods",
                    guid="com.example.mixed",
                    name="Mixed",
                    author="Tester",
                    relative_path="mixed.zipmod",
                    details="shader",
                ),
            ]
        )
        proxy = CompatibilityIssueFilterProxyModel()
        proxy.setSourceModel(model)

        self.assertEqual(proxy.rowCount(), 2)
        proxy.set_severity("critical")
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(proxy.data(proxy.index(0, 3)), "com.example.bad")
        proxy.set_severity("warning")
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(proxy.data(proxy.index(0, 3)), "com.example.mixed")
        proxy.set_severity("")
        self.assertEqual(proxy.rowCount(), 2)

    def test_reveal_mod_path_selects_the_file_in_windows_explorer(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "example.zipmod"
            path.touch()
            with (
                patch("ui.mod_repository.compatibility_review.sys.platform", "win32"),
                patch("ui.mod_repository.compatibility_review.subprocess.Popen") as popen,
            ):
                self.assertTrue(_reveal_mod_path(str(path)))

            popen.assert_called_once_with(["explorer.exe", "/select,", str(path.resolve())])


if __name__ == "__main__":
    unittest.main()
