import tempfile
import unittest
from pathlib import Path

from ui.resource_browser_v2.browser.file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    CONFLICT_SKIP,
    FileOperationWorker,
)
from ui.resource_browser_v2.browser.path_utils import path_key
from ui.resource_browser_v2.browser.view_state import OperationMutation


def _worker(sources, target, mode="copy", policy=CONFLICT_AUTO_RENAME):
    return FileOperationWorker(
        sources=sources,
        target_folder=target,
        mode=mode,
        conflict_policy=policy,
    )


class FileOperationWorkerTaskTests(unittest.TestCase):
    def test_move_folder_to_same_parent_is_skipped(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "source"
            source.mkdir()
            result = {"skipped": [], "errors": []}

            tasks = _worker([source], tmp_path, mode="move")._build_tasks(result)

            self.assertEqual(tasks, [])
            self.assertEqual(result["skipped"], ["source: already at target"])
            self.assertEqual(result["errors"], [])

    def test_copy_folder_into_own_child_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "source"
            target = source / "child"
            target.mkdir(parents=True)
            result = {"skipped": [], "errors": []}

            tasks = _worker([source], target, mode="copy")._build_tasks(result)

            self.assertEqual(tasks, [])
            self.assertEqual(result["skipped"], [])
            self.assertEqual(result["errors"], ["source: cannot copy or move into itself"])

    def test_copy_file_auto_renames_top_level_conflict(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source_dir = tmp_path / "source"
            target_dir = tmp_path / "target"
            source_dir.mkdir()
            target_dir.mkdir()
            source = source_dir / "card.png"
            source.write_text("new", encoding="utf-8")
            (target_dir / "card.png").write_text("old", encoding="utf-8")
            result = {"skipped": [], "errors": []}

            tasks = _worker([source], target_dir, mode="copy")._build_tasks(result)

            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0].target, target_dir / "card (1).png")
            self.assertEqual(result["skipped"], [])
            self.assertEqual(result["errors"], [])

    def test_copy_file_skip_conflict(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source_dir = tmp_path / "source"
            target_dir = tmp_path / "target"
            source_dir.mkdir()
            target_dir.mkdir()
            source = source_dir / "card.png"
            source.write_text("new", encoding="utf-8")
            (target_dir / "card.png").write_text("old", encoding="utf-8")
            result = {"skipped": [], "errors": []}

            tasks = _worker([source], target_dir, mode="copy", policy=CONFLICT_SKIP)._build_tasks(result)

            self.assertEqual(tasks, [])
            self.assertEqual(result["skipped"], ["card.png: target exists"])
            self.assertEqual(result["errors"], [])

    def test_overwrite_file_conflict_keeps_target_name(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source_dir = tmp_path / "source"
            target_dir = tmp_path / "target"
            source_dir.mkdir()
            target_dir.mkdir()
            source = source_dir / "card.png"
            source.write_text("new", encoding="utf-8")
            (target_dir / "card.png").write_text("old", encoding="utf-8")
            result = {"skipped": [], "errors": []}

            tasks = _worker([source], target_dir, mode="copy", policy=CONFLICT_OVERWRITE)._build_tasks(result)

            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0].target, target_dir / "card.png")
            self.assertEqual(result["skipped"], [])
            self.assertEqual(result["errors"], [])

    def test_run_returns_operation_mutation_without_storage_sync(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source_dir = tmp_path / "source"
            target_dir = tmp_path / "target"
            source_dir.mkdir()
            target_dir.mkdir()
            source = source_dir / "card.png"
            source.write_text("card", encoding="utf-8")
            worker = _worker([source], target_dir, mode="move")
            results = []
            worker.finished.connect(results.append)

            worker.run()

            self.assertEqual(len(results), 1)
            result = results[0]
            self.assertEqual(result["errors"], [])
            mutation = result["mutation"]
            self.assertIsInstance(mutation, OperationMutation)
            self.assertEqual(mutation.remap_key(path_key(source)), path_key(target_dir / "card.png"))
            self.assertFalse(source.exists())
            self.assertTrue((target_dir / "card.png").exists())


if __name__ == "__main__":
    unittest.main()
