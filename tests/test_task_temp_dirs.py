import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.utils import (
    cleanup_task_temp_dir,
    create_task_temp_dir,
    get_onion_temp_root,
    path_is_relative_to,
    paths_overlap,
)


class TaskTempDirTests(unittest.TestCase):
    def test_task_temp_dir_is_created_under_onion_temp_root_and_cleaned(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            local_app_data = Path(raw_tmp) / "LocalAppData"
            with patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}):
                root = get_onion_temp_root()
                task_dir = create_task_temp_dir("pack")
                marker = task_dir / "marker.txt"
                marker.write_text("ok", encoding="utf-8")

                self.assertTrue(path_is_relative_to(task_dir, root))
                self.assertTrue(marker.exists())

                cleanup_task_temp_dir(task_dir)

                self.assertFalse(task_dir.exists())

    def test_cleanup_refuses_paths_outside_onion_temp_root(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            local_app_data = tmp_path / "LocalAppData"
            outside = tmp_path / "outside"
            outside.mkdir()
            marker = outside / "keep.txt"
            marker.write_text("keep", encoding="utf-8")

            with patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}):
                with self.assertRaises(RuntimeError):
                    cleanup_task_temp_dir(outside)

            self.assertTrue(marker.exists())

    def test_paths_overlap_detects_parent_child_relationships(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            child = root / "child" / "nested"
            sibling = root.parent / f"{root.name}_sibling"

            self.assertTrue(paths_overlap(root, child))
            self.assertFalse(paths_overlap(root, sibling))


if __name__ == "__main__":
    unittest.main()
