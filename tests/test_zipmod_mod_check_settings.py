import unittest
from types import SimpleNamespace

from ui.zipmod_mod_check_settings import (
    MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_PARSE_WORKERS_KEY,
    mod_check_queue_parse_worker_options,
    mod_check_queue_parse_workers,
    normalize_mod_check_queue_parse_workers,
    set_mod_check_queue_parse_workers,
)


class ZipmodModCheckSettingsTests(unittest.TestCase):
    def test_parse_worker_options_are_fixed_one_to_eight(self):
        self.assertEqual(mod_check_queue_parse_worker_options(), list(range(1, 9)))

    def test_parse_worker_value_is_clamped_to_safe_range(self):
        self.assertEqual(normalize_mod_check_queue_parse_workers(None), MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT)
        self.assertEqual(normalize_mod_check_queue_parse_workers(0), 1)
        self.assertEqual(normalize_mod_check_queue_parse_workers("8"), 8)
        self.assertEqual(normalize_mod_check_queue_parse_workers(99), 8)

    def test_parse_worker_setting_reads_and_writes_koi_paths(self):
        owner = SimpleNamespace(koi_paths={MOD_CHECK_QUEUE_PARSE_WORKERS_KEY: "4"})

        self.assertEqual(mod_check_queue_parse_workers(owner), 4)
        self.assertEqual(set_mod_check_queue_parse_workers(owner, 99), 8)
        self.assertEqual(owner.koi_paths[MOD_CHECK_QUEUE_PARSE_WORKERS_KEY], 8)


if __name__ == "__main__":
    unittest.main()
