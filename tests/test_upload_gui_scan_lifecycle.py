import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402
from tools.cloudflare_r2_mod_mirror_worker import upload_gui  # noqa: E402


class UploadGuiScanLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for_scan(self, window, timeout=3.0):
        deadline = time.monotonic() + timeout
        while window.scan_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertIsNone(window.scan_worker, "scan worker did not finish")

    def test_repeated_folder_scans_release_worker_only_after_finished(self):
        with tempfile.TemporaryDirectory() as folder:
            window = upload_gui.UploadWindow()
            window.hide()
            for _ in range(20):
                window.add_paths([Path(folder)])
                worker = window.scan_worker
                self.assertIsNotNone(worker)
                self.wait_for_scan(window)
            window.close()

    def test_second_drop_cannot_replace_active_scan_worker(self):
        original_worker = upload_gui.ModScanWorker

        class SlowScanWorker(original_worker):
            def run(self):
                self.msleep(80)
                self.scan_result = ([], 0, 0, 0, 0, False)

        with tempfile.TemporaryDirectory() as folder, patch.object(upload_gui, "ModScanWorker", SlowScanWorker), patch.object(
            upload_gui.QMessageBox, "information", return_value=None
        ):
            window = upload_gui.UploadWindow()
            window.hide()
            window.add_paths([Path(folder)])
            first_worker = window.scan_worker
            window.add_paths([Path(folder)])
            self.assertIs(window.scan_worker, first_worker)
            self.wait_for_scan(window)
            window.close()


if __name__ == "__main__":
    unittest.main()
