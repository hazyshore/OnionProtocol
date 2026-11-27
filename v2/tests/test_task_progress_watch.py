import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QProgressBar

from app.main_window import AutoUnpackerApp


def _app():
    return QApplication.instance() or QApplication([])


class _ProgressWatchHarness:
    format_task_elapsed = staticmethod(AutoUnpackerApp.format_task_elapsed)
    begin_task_progress_watch = AutoUnpackerApp.begin_task_progress_watch
    end_task_progress_watch = AutoUnpackerApp.end_task_progress_watch
    update_task_progress_watch = AutoUnpackerApp.update_task_progress_watch
    set_task_progress = AutoUnpackerApp.set_task_progress

    def __init__(self):
        self.task_progress_states = {}
        self.unpack_progress_bar = QProgressBar()
        self.unpack_progress_label = QLabel()
        self.logs = []

    def log(self, message):
        self.logs.append(str(message))


class TaskProgressWatchTests(unittest.TestCase):
    def setUp(self):
        _app()
        self.window = _ProgressWatchHarness()

    def test_elapsed_time_format(self):
        self.assertEqual(self.window.format_task_elapsed(9), "00:09")
        self.assertEqual(self.window.format_task_elapsed(61), "01:01")
        self.assertEqual(self.window.format_task_elapsed(3661), "01:01:01")

    def test_watch_shows_heartbeat_and_long_running_hint_then_recovers(self):
        with patch("app.main_window.time.monotonic", return_value=100.0):
            self.window.begin_task_progress_watch("unpack")
            self.window.set_task_progress("unpack", 18, "正在标准提取 [1/1] sample.7z")

        with patch("app.main_window.time.monotonic", return_value=111.0):
            self.window.update_task_progress_watch()
        self.assertIn("仍在处理", self.window.unpack_progress_label.text())
        self.assertIn("18% · 已运行 00:11", self.window.unpack_progress_bar.format())
        self.assertEqual(len(self.window.logs), 1)

        with patch("app.main_window.time.monotonic", return_value=161.0):
            self.window.update_task_progress_watch()
            self.window.update_task_progress_watch()
        self.assertIn("正在处理大文件", self.window.unpack_progress_label.text())
        self.assertIn("程序仍在运行，请勿关闭", self.window.unpack_progress_label.text())
        self.assertEqual(len(self.window.logs), 2)

        with patch("app.main_window.time.monotonic", return_value=162.0):
            self.window.set_task_progress("unpack", 32, "正在扫描内层压缩结构")
        self.assertEqual(self.window.unpack_progress_label.text(), "解包进度：正在扫描内层压缩结构")
        self.assertEqual(self.window.task_progress_states["unpack"]["notified_thresholds"], set())

        self.window.end_task_progress_watch("unpack")
        self.assertNotIn("unpack", self.window.task_progress_states)
        self.assertEqual(self.window.unpack_progress_bar.format(), "%p%")


if __name__ == "__main__":
    unittest.main()
