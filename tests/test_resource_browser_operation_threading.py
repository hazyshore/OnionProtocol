import re
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FOLDER_OPS = ROOT / "ui" / "resource_browser_v2" / "browser" / "folder_ops.py"


class ResourceBrowserOperationThreadingTests(unittest.TestCase):
    def test_file_delete_rename_worker_ui_callbacks_are_queued(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        for signal_name in ("ready", "progress", "finished"):
            pattern = rf"worker\.{signal_name}\.connect\(bridge\.on_{signal_name}, Qt\.ConnectionType\.QueuedConnection\)"
            self.assertGreaterEqual(
                len(re.findall(pattern, source)),
                2,
                f"file/rename {signal_name} callbacks must return to the UI thread",
            )

    def test_operation_cancel_is_queued_to_worker_thread(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        self.assertIn("cancelRequested = Signal()", source)
        self.assertEqual(source.count("bridge.cancelRequested.connect(worker.cancel, Qt.ConnectionType.QueuedConnection)"), 2)
        self.assertEqual(source.count("progress.canceled.connect(bridge.on_cancel_requested, Qt.ConnectionType.QueuedConnection)"), 2)
        self.assertNotIn("progress.canceled.connect(bridge.on_cancel_requested)\n", source)

    def test_operation_cleanup_callbacks_are_queued(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        self.assertEqual(source.count("worker.finished.connect(thread.quit, Qt.ConnectionType.QueuedConnection)"), 2)
        self.assertEqual(source.count("thread.finished.connect(bridge.deleteLater, Qt.ConnectionType.QueuedConnection)"), 2)
        self.assertEqual(source.count("thread.finished.connect(thread.deleteLater, Qt.ConnectionType.QueuedConnection)"), 2)
        self.assertIn("thread.finished.connect(start_next, Qt.ConnectionType.QueuedConnection)", source)

    def test_operation_progress_dialogs_do_not_use_native_delay_timer(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        self.assertEqual(source.count("progress.setMinimumDuration(0)"), 3)
        self.assertNotIn("progress.setMinimumDuration(300)", source)

    def test_delete_operation_uses_plain_python_thread_not_qthread_worker(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        self.assertIn("class _PlainDeleteOperationHandle", source)
        self.assertIn("Thread(target=self._run", source)
        self.assertIn("timer.timeout.connect(self._poll_plain_delete_operation)", source)
        self.assertNotIn("DeleteOperationWorker", source)

    def test_delete_operation_uses_themed_progress_dialog(self):
        source = FOLDER_OPS.read_text(encoding="utf-8")
        start = source.index("def _start_delete_operation")
        end = source.index("def _poll_plain_delete_operation")
        delete_start_body = source[start:end]
        self.assertIn("ThemedProgressDialog", source)
        self.assertIn("progress = ThemedProgressDialog", delete_start_body)
        self.assertNotIn("progress = QProgressDialog", delete_start_body)


if __name__ == "__main__":
    unittest.main()
