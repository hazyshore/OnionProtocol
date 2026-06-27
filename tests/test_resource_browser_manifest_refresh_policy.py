from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FILE_INDEX_OPS = ROOT / "ui" / "resource_browser_v2" / "browser" / "file_index_ops.py"


class ResourceBrowserManifestRefreshPolicyTests(unittest.TestCase):
    def test_file_operation_dirty_marker_does_not_start_manifest_qthread(self):
        source = FILE_INDEX_OPS.read_text(encoding="utf-8")
        marker_start = source.index("def _mark_resource_index_roots_dirty")
        schedule_start = source.index("def _schedule_resource_index_manifest_refresh")
        marker_body = source[marker_start:schedule_start]

        self.assertIn("mark_resource_index_manifest_dirty", marker_body)
        self.assertNotIn("_schedule_resource_index_manifest_refresh", marker_body)
        self.assertNotIn("QThread", marker_body)

    def test_operation_storage_enqueue_uses_dirty_marker_not_refresh_scheduler(self):
        folder_ops = ROOT / "ui" / "resource_browser_v2" / "browser" / "folder_ops.py"
        source = folder_ops.read_text(encoding="utf-8")
        start = source.index("def _enqueue_manifest_refresh_from_storage")
        end = source.index("def _finish_delete_operation")
        body = source[start:end]

        self.assertIn("_mark_resource_index_roots_dirty", body)
        self.assertNotIn("_schedule_resource_index_manifest_refresh", body)


if __name__ == "__main__":
    unittest.main()
