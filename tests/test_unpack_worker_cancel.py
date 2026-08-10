import subprocess
import threading
import time
import unittest
from unittest.mock import patch

from workers.unpack_worker import UnpackWorker


class _SlowProcess:
    def __init__(self):
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def communicate(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired(["fake-tool"], timeout)
        return "", ""


class UnpackWorkerCancelTests(unittest.TestCase):
    def test_cancel_before_launch_skips_external_tool(self):
        worker = UnpackWorker("", [], ".", [], False, False)
        worker.request_cancel()

        with patch("workers.unpack_worker.subprocess.Popen") as popen:
            code, _output = worker.run_command_capture(["fake-tool"])

        self.assertEqual(code, -15)
        popen.assert_not_called()

    def test_cancel_terminates_waiting_external_tool(self):
        worker = UnpackWorker("", [], ".", [], False, False)
        process = _SlowProcess()
        result = {}

        def run_command():
            result["value"] = worker.run_command_capture(["fake-tool"], timeout=10)

        with patch("workers.unpack_worker.subprocess.Popen", return_value=process):
            thread = threading.Thread(target=run_command)
            thread.start()
            deadline = time.monotonic() + 2
            while worker.active_process is None and time.monotonic() < deadline:
                time.sleep(0.01)
            worker.request_cancel()
            thread.join(2)

        self.assertFalse(thread.is_alive())
        self.assertTrue(process.terminated or process.killed)
        self.assertEqual(result["value"][0], -15)


if __name__ == "__main__":
    unittest.main()
