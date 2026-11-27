import unittest
from types import SimpleNamespace

from ui.resource_browser_v2.indexing.scan_worker import _BatchScanWorker
from ui.resource_browser_v2.settings import (
    RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT,
    RESOURCE_BROWSER_SCAN_WORKERS_KEY,
    normalize_resource_browser_scan_workers,
    resource_browser_scan_worker_options,
    resource_browser_scan_workers,
    set_resource_browser_scan_workers,
)


class ResourceBrowserScanSettingsTests(unittest.TestCase):
    def test_scan_worker_options_are_fixed_one_to_eight(self):
        self.assertEqual(resource_browser_scan_worker_options(), list(range(1, 9)))

    def test_scan_worker_value_is_clamped_to_safe_range(self):
        self.assertEqual(normalize_resource_browser_scan_workers(None), RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT)
        self.assertEqual(normalize_resource_browser_scan_workers(0), 1)
        self.assertEqual(normalize_resource_browser_scan_workers("8"), 8)
        self.assertEqual(normalize_resource_browser_scan_workers(99), 8)

    def test_scan_worker_setting_reads_and_writes_koi_paths(self):
        owner = SimpleNamespace(koi_paths={RESOURCE_BROWSER_SCAN_WORKERS_KEY: "3"})

        self.assertEqual(resource_browser_scan_workers(owner), 3)
        self.assertEqual(set_resource_browser_scan_workers(owner, 99), 8)
        self.assertEqual(owner.koi_paths[RESOURCE_BROWSER_SCAN_WORKERS_KEY], 8)

    def test_batch_scan_worker_clamps_scan_workers(self):
        low = _BatchScanWorker("", False, "kk", "", "", False, scan_workers=0)
        high = _BatchScanWorker("", False, "kk", "", "", False, scan_workers=99)
        default = _BatchScanWorker("", False, "kk", "", "", False)

        self.assertEqual(low.scan_workers, 1)
        self.assertEqual(high.scan_workers, 8)
        self.assertEqual(default.scan_workers, RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT)


if __name__ == "__main__":
    unittest.main()
