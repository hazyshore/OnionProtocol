import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
import zipfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QPushButton

from core.koi_loader.chalist_parser import ChaListEntry
from core.koi_loader.game_resource_index import game_category_label
from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from ui.mod_repository.compatibility_review import (
    CompatibilityReviewDialog,
    CompatibilityIssueFilterProxyModel,
    CompatibilityIssueTableModel,
    _IssueRow,
    _CandidateTextEdit,
    _RoundedTableView,
    _build_duplicate_groups,
    _candidate_text,
    _fit_icon_pixmap,
    _format_chalist_entries,
    _index_source_counts,
    _reveal_mod_path,
    _select_mod_icon_entry,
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

    def test_index_source_counts_include_total_games_and_repositories(self):
        counts = _index_source_counts(
            [
                {"source_key": "kk_mods", "game": "kk", "valid_mods": 10},
                {"source_key": "kks_mods", "game": "kks", "valid_mods": 20},
                {"source_key": "mod_repository", "game": "repository", "valid_mods": 30},
                {"source_key": "mod_repository_2", "game": "repository", "valid_mods": 4},
            ]
        )
        self.assertEqual(counts, (64, 10, 20, 34))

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
        info.total_uncompressed_size = 200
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
        self.assertIn("50.00%", details)
        self.assertIn("21227", details)
        self.assertIn("Example outfit", details)

    def test_duplicate_candidate_details_report_missing_chalist_entries(self):
        info = _info("/mods/example.zipmod", "com.example.same", "Example")
        details = _candidate_text(info, chalist_entries=[])
        self.assertIn("ChaList", details)

    def test_duplicate_candidate_buttons_reveal_the_selected_file(self):
        info = _info("/mods/example.zipmod", "com.example.same", "Example")
        with patch("ui.mod_repository.compatibility_review._reveal_mod_path") as reveal:
            CompatibilityReviewDialog._open_candidate(info)
        reveal.assert_called_once_with("/mods/example.zipmod")

    def test_mod_icon_selection_prefers_named_thumbnail_over_arbitrary_texture(self):
        names = [
            "abdata/chara/mod_body.png",
            "abdata/chara/thumb/random.png",
            "abdata/chara/thumb/mod.png",
            "abdata/chara/texture/icon_like_name.png",
        ]
        self.assertEqual(_select_mod_icon_entry(names), "abdata/chara/thumb/mod.png")
        self.assertEqual(_select_mod_icon_entry(["abdata/chara/texture/body.png"]), "")

    def test_mod_icon_pixmap_fills_square_frame_by_cropping_edges(self):
        QApplication.instance() or QApplication([])
        pixmap = _fit_icon_pixmap(QPixmap(120, 60), 48)
        self.assertEqual((pixmap.width(), pixmap.height()), (48, 48))

    def test_candidate_details_use_the_main_floating_scrollbar(self):
        app = QApplication.instance() or QApplication([])
        editor = _CandidateTextEdit()
        editor.resize(360, 240)
        editor.setPlainText("detail\n" * 120)
        editor.show()
        app.processEvents()
        try:
            self.assertEqual(
                editor.verticalScrollBarPolicy(),
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
            )
            self.assertEqual(
                editor.horizontalScrollBarPolicy(),
                Qt.ScrollBarPolicy.ScrollBarAsNeeded,
            )
            self.assertEqual(editor._floating_scrollbars.thickness, 8)
            self.assertEqual(editor._floating_scrollbars.vertical.objectName(), "OnionOverlayScrollBar")
            self.assertFalse(editor._floating_scrollbars.horizontal.isVisible())

            icon_geometry = editor.mod_icon_label.geometry()
            scrollbar_geometry = editor._floating_scrollbars.vertical.geometry()
            self.assertLessEqual(icon_geometry.right(), scrollbar_geometry.left() - 1)
        finally:
            editor.close()
            app.processEvents()

    def test_compatibility_tables_use_bidirectional_floating_scrollbars(self):
        app = QApplication.instance() or QApplication([])
        table = _RoundedTableView()
        table.resize(360, 240)
        table.setModel(
            CompatibilityIssueTableModel(
                [
                    _IssueRow(
                        severity="warning",
                        kind="mixed_content",
                        source="KKS Mods",
                        guid="com.example.long.guid",
                        name="A very long Mod name that needs horizontal scrolling",
                        author="Tester",
                        relative_path="ForCharactersLoading\\Tester\\example.zipmod",
                        details="A very long diagnostic message",
                    )
                ],
                table,
            )
        )
        for column in range(table.model().columnCount()):
            table.setColumnWidth(column, 220)
        table.show()
        app.processEvents()
        try:
            self.assertEqual(table.verticalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.assertEqual(table.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.assertEqual(table._floating_scrollbars.vertical.objectName(), "OnionOverlayScrollBar")
            self.assertEqual(table._floating_scrollbars.horizontal.objectName(), "OnionOverlayScrollBar")
        finally:
            table.close()
            app.processEvents()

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
            self.assertTrue(dialog.left_text.recommendation_label.isVisible())
            self.assertTrue(dialog.right_text.recommendation_label.isVisible())
            self.assertEqual(
                dialog.left_text.recommendation_label.text(),
                dialog.right_text.recommendation_label.text(),
            )
            self.assertTrue(dialog.left_text.recommendation_label.toolTip())
            action_buttons = (
                dialog.archive_left_button,
                dialog.next_group_button,
                dialog.archive_right_button,
            )
            self.assertEqual(len({button.width() for button in action_buttons}), 1)
            self.assertEqual(len({button.height() for button in action_buttons}), 1)
            self.assertEqual(action_buttons[0].height(), dialog.open_left.height())
            self.assertGreaterEqual(
                action_buttons[0].width(),
                max(button.sizeHint().width() for button in action_buttons),
            )
            row_buttons = (
                dialog.deep_analysis_button,
                dialog.open_left,
                dialog.archive_left_button,
                dialog.next_group_button,
                dialog.archive_right_button,
                dialog.open_right,
                dialog.archive_history_button,
            )
            self.assertEqual(len({button.y() for button in row_buttons}), 1)
            self.assertLess(dialog.deep_analysis_button.x(), dialog.open_left.x())
            self.assertLess(action_buttons[0].x(), action_buttons[1].x())
            self.assertLess(action_buttons[1].x(), action_buttons[2].x())
        finally:
            dialog.close()
            app.processEvents()
            app.setStyleSheet(previous_stylesheet)

    def test_duplicate_page_marks_the_larger_compression_only_copy_as_recommended(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            stored_path = root / "stored.zipmod"
            compressed_path = root / "compressed.zipmod"
            payload = b"same-model-content" * 20000
            for path, compression in (
                (stored_path, zipfile.ZIP_STORED),
                (compressed_path, zipfile.ZIP_DEFLATED),
            ):
                with zipfile.ZipFile(path, "w", compression=compression) as archive:
                    archive.writestr(
                        "manifest.xml",
                        b"<manifest><guid>com.example.same</guid></manifest>",
                    )
                    archive.writestr("abdata/example.unity3d", payload)

            stored = _info(str(stored_path), "com.example.same", "Stored")
            compressed = _info(str(compressed_path), "com.example.same", "Compressed")
            stored.file_size = stored_path.stat().st_size
            compressed.file_size = compressed_path.stat().st_size
            stored.source_root = str(root)
            compressed.source_root = str(root)
            scan = ZipmodScanResult(
                root=str(root),
                index={stored.guid: stored},
                duplicates=[compressed],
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
                "root": str(root),
                "issues": [],
            }
            dialog = CompatibilityReviewDialog(None, [report], {"kk_mods": scan})
            dialog.show()
            app.processEvents()
            try:
                dialog.tabs.setCurrentIndex(2)
                app.processEvents()
                self.assertEqual(dialog._recommendation.confidence, "exact")
                self.assertFalse(dialog.deep_analysis_button.isEnabled())
                left = dialog.left_combo.currentData()
                right = dialog.right_combo.currentData()
                expected_side = "left" if left.file_size > right.file_size else "right"
                self.assertEqual(dialog._recommendation.archive_side, expected_side)
                expected_label = (
                    dialog.left_text.recommendation_label
                    if expected_side == "left"
                    else dialog.right_text.recommendation_label
                )
                other_label = (
                    dialog.right_text.recommendation_label
                    if expected_side == "left"
                    else dialog.left_text.recommendation_label
                )
                self.assertTrue(expected_label.isVisible())
                self.assertFalse(other_label.isVisible())
                expected_editor = (
                    dialog.left_text if expected_side == "left" else dialog.right_text
                )
                viewport = expected_editor.viewport().geometry()
                label_geometry = expected_label.geometry()
                self.assertLessEqual(viewport.top(), 10)
                self.assertGreater(label_geometry.left(), viewport.center().x())
                self.assertLessEqual(label_geometry.right(), viewport.right())
            finally:
                dialog.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
