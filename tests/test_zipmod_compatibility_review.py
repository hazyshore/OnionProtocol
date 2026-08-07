import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QPushButton

from core.koi_loader.chalist_parser import ChaListEntry
from core.koi_loader.game_resource_index import game_category_label
from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from ui.mod_repository.compatibility_review import (
    CompatibilityReviewDialog,
    CompatibilityIssueFilterProxyModel,
    CompatibilityIssueTableModel,
    _IssueRow,
    _build_duplicate_groups,
    _candidate_text,
    _format_chalist_entries,
    _reveal_mod_path,
)
from ui.styles import get_dark_stylesheet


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

    def test_duplicate_candidate_details_include_chalist_csv_category_and_id(self):
        info = _info("/mods/example.zipmod", "com.example.same", "Example")
        entries = [
            ChaListEntry(
                list_name="example",
                id=17432,
                category_no=100,
                name="Example face",
                source_path="/mods/example.zipmod!abdata/list/characustom/example.csv",
            ),
            ChaListEntry(
                list_name="example",
                id=21227,
                category_no=105,
                name="Example outfit",
                source_path="/mods/example.zipmod!abdata/list/characustom/example.csv",
            ),
            ChaListEntry(
                list_name="example",
                id=6974,
                category_no=112,
                name="Example shoes",
                source_path="/mods/example.zipmod!abdata/list/characustom/exampleShoes.csv",
            ),
        ]

        formatted = _format_chalist_entries(entries)
        details = _candidate_text(info, chalist_entries=entries)

        self.assertIn("abdata/list/characustom/example.csv", formatted)
        self.assertIn(f"{game_category_label('clothing')}（105）", formatted)
        self.assertIn(f"{game_category_label('footwear')}（112）", formatted)
        self.assertIn("17432", formatted)
        self.assertIn("21227", details)
        self.assertIn("Example outfit", details)

    def test_duplicate_candidate_details_report_missing_chalist_entries(self):
        info = _info("/mods/example.zipmod", "com.example.same", "Example")
        details = _candidate_text(info, chalist_entries=[])
        self.assertIn("ChaList", details)

    def test_dialog_keeps_combo_borders_native_and_help_button_square(self):
        app = QApplication.instance() or QApplication([])
        previous_stylesheet = app.styleSheet()
        app.setStyleSheet(get_dark_stylesheet())
        first = _info("C:/mods/one.zipmod", "com.example.same", "One")
        second = _info("C:/mods/two.zipmod", "com.example.same", "Two")
        scan = ZipmodScanResult(
            root="C:/mods",
            index={first.guid: first},
            duplicates=[second],
        )
        report = {
            "source_key": "kk_mods",
            "source_label": "KK Mods",
            "game": "kk",
            "status": "warning",
            "valid_mods": 2,
            "severe_count": 0,
            "warning_count": 1,
            "duplicate_guid_count": 1,
            "root": "C:/mods",
            "issues": [
                {
                    "severity": "warning",
                    "code": "duplicate_guid",
                    "guid": first.guid,
                    "path": first.path,
                    "details": "versions=2",
                }
            ],
        }
        dialog = CompatibilityReviewDialog(None, [report], {"kk_mods": scan})
        dialog.show()
        app.processEvents()
        try:
            help_button = dialog.findChild(QPushButton, "KoiZipmodCompatibilityHelpButton")
            self.assertIsNotNone(help_button)
            self.assertEqual(help_button.width(), help_button.height())
            self.assertGreaterEqual(help_button.width(), 28)

            dialog.tabs.setCurrentIndex(1)
            app.processEvents()
            self.assertTrue(dialog.issue_filter.mask().isEmpty())

            dialog.tabs.setCurrentIndex(2)
            app.processEvents()
            self.assertTrue(dialog.group_combo.mask().isEmpty())
            self.assertTrue(dialog.left_combo.mask().isEmpty())
            self.assertTrue(dialog.right_combo.mask().isEmpty())
        finally:
            dialog.close()
            app.processEvents()
            app.setStyleSheet(previous_stylesheet)


if __name__ == "__main__":
    unittest.main()
