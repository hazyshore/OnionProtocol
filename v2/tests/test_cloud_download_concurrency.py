import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.i18n import configure_i18n
from core.koi_loader.cloud_mirror import (
    CloudMirrorConfig,
    CloudMirrorDownloadResult,
    CloudMirrorEntry,
)
from ui.mod_completion.cloud_actions import (
    _download_cloud_jobs_concurrently,
    _localize_cloud_download_error,
)


class _FakeHttpClient:
    instances = []

    def __init__(self, *, max_connections: int) -> None:
        self.max_connections = max_connections
        self.closed = False
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False

    def post_json(self, url, payload, **kwargs):
        return {}

    def urlopen(self, request, timeout=30):
        raise AssertionError("fake download function should not perform network I/O")


class CloudDownloadConcurrencyTests(unittest.TestCase):
    def setUp(self) -> None:
        _FakeHttpClient.instances.clear()
        configure_i18n("zh-CN")

    def test_cloud_download_errors_are_translated_for_beginners(self):
        message = _localize_cloud_download_error(
            "com.test.mod | Example Mod.zipmod | HTTP Error 429: download_daily_quota_exceeded"
        )

        self.assertIn("com.test.mod | Example Mod.zipmod |", message)
        self.assertIn("每日云端下载额度已用完", message)
        self.assertNotIn("download_daily_quota_exceeded", message)

    def test_cloud_download_http_error_keeps_status_for_unknown_errors(self):
        message = _localize_cloud_download_error(
            "com.test.mod | Example Mod.zipmod | HTTP Error 503: upstream unavailable"
        )

        self.assertIn("云端返回 HTTP 503", message)
        self.assertIn("upstream unavailable", message)

    def test_batch_uses_one_shared_client_and_at_most_three_workers(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            destination = Path(raw_tmp)
            jobs = [
                {
                    "key": f"mod-{index}",
                    "guid": f"com.test.{index}",
                    "size": 100,
                    "destination": str(destination),
                    "entry": CloudMirrorEntry(
                        guid=f"com.test.{index}",
                        status="available",
                        name=f"Mod {index}.zipmod",
                        download_url=f"https://worker.example/download/{index}",
                    ),
                }
                for index in range(7)
            ]
            lock = threading.Lock()
            active = 0
            maximum_active = 0
            client_ids = set()
            completed = []

            def fake_download(entry, config, destination_dir, **kwargs):
                nonlocal active, maximum_active
                client_ids.add(id(kwargs["urlopen"].__self__))
                with lock:
                    active += 1
                    maximum_active = max(maximum_active, active)
                try:
                    kwargs["progress_callback"](50, 100)
                    time.sleep(0.04)
                    kwargs["progress_callback"](100, 100)
                    return CloudMirrorDownloadResult(
                        entry=entry,
                        path=str(Path(destination_dir) / entry.name),
                        ok=True,
                    )
                finally:
                    with lock:
                        active -= 1

            cancelled = _download_cloud_jobs_concurrently(
                jobs,
                CloudMirrorConfig(endpoint="https://worker.example", enabled=True),
                max_workers=3,
                download_entry=fake_download,
                http_client_factory=_FakeHttpClient,
                on_completed=lambda index, job, result: completed.append((index, result.ok)),
            )

            self.assertFalse(cancelled)
            self.assertEqual(maximum_active, 3)
            self.assertEqual(len(completed), 7)
            self.assertEqual(len(_FakeHttpClient.instances), 1)
            self.assertEqual(_FakeHttpClient.instances[0].max_connections, 3)
            self.assertTrue(_FakeHttpClient.instances[0].closed)
            self.assertEqual(client_ids, {id(_FakeHttpClient.instances[0])})


if __name__ == "__main__":
    unittest.main()
