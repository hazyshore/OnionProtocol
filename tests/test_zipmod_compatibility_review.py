import unittest

from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from ui.mod_repository.compatibility_review import (
    CompatibilityIssueTableModel,
    _IssueRow,
    _build_duplicate_groups,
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


if __name__ == "__main__":
    unittest.main()
