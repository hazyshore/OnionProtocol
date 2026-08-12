import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ui.mod_repository.settings import (
    GIB,
    MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_PARSE_WORKERS_KEY,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY,
    SystemMemoryInfo,
    calculate_regular_worker_runtime_limit,
    calculate_regular_worker_ui_limit,
    calculate_scene_worker_runtime_limit,
    calculate_scene_worker_ui_limit,
    estimate_scene_worker_memory,
    mod_check_queue_parse_worker_options,
    mod_check_queue_parse_workers,
    mod_check_queue_scene_parse_worker_options,
    mod_check_queue_scene_parse_workers,
    normalize_mod_check_queue_parse_workers,
    normalize_mod_check_queue_scene_parse_workers,
    set_mod_check_queue_parse_workers,
    set_mod_check_queue_scene_parse_workers,
    unused_mod_archive_parse_worker_options,
    unused_mod_archive_parse_workers,
)


class ZipmodModCheckSettingsTests(unittest.TestCase):
    def test_parse_worker_options_follow_logical_cpu_with_hard_cap(self):
        self.assertEqual(mod_check_queue_parse_worker_options(2), [1, 2])
        self.assertEqual(mod_check_queue_parse_worker_options(8), list(range(1, 9)))
        self.assertEqual(mod_check_queue_parse_worker_options(32), list(range(1, 17)))
        self.assertEqual(calculate_regular_worker_ui_limit(4), 4)

    def test_parse_worker_value_is_clamped_to_safe_range(self):
        self.assertEqual(normalize_mod_check_queue_parse_workers(None), MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT)
        self.assertEqual(normalize_mod_check_queue_parse_workers(0), 1)
        self.assertEqual(normalize_mod_check_queue_parse_workers("8"), 8)
        self.assertEqual(normalize_mod_check_queue_parse_workers(99), 16)

    def test_parse_worker_setting_reads_and_writes_koi_paths(self):
        owner = SimpleNamespace(koi_paths={MOD_CHECK_QUEUE_PARSE_WORKERS_KEY: "4"})

        self.assertEqual(mod_check_queue_parse_workers(owner), 4)
        self.assertEqual(set_mod_check_queue_parse_workers(owner, 99), 16)
        self.assertEqual(owner.koi_paths[MOD_CHECK_QUEUE_PARSE_WORKERS_KEY], 16)

    def test_regular_runtime_limit_applies_cpu_and_batch_caps(self):
        cpu_limited = calculate_regular_worker_runtime_limit(
            16, logical_cpu_count=6, batch_count=20
        )
        self.assertEqual(cpu_limited.actual, 6)
        self.assertIn("逻辑 CPU 数", cpu_limited.reasons)

        batch_limited = calculate_regular_worker_runtime_limit(
            12, logical_cpu_count=20, batch_count=3
        )
        self.assertEqual(batch_limited.actual, 3)
        self.assertIn("普通卡批次数", batch_limited.reasons)

    def test_unused_archive_reuses_dynamic_regular_worker_cap(self):
        owner = SimpleNamespace(koi_paths={MOD_CHECK_QUEUE_PARSE_WORKERS_KEY: 16})

        with patch("ui.mod_repository.settings.os.cpu_count", return_value=16):
            self.assertEqual(
                unused_mod_archive_parse_worker_options(), list(range(1, 17))
            )
        self.assertEqual(unused_mod_archive_parse_workers(owner), 16)

    def test_scene_ui_limit_scales_with_physical_memory(self):
        expected = {4: 2, 8: 4, 16: 8, 24: 12, 32: 16}

        for total_gib, workers in expected.items():
            with self.subTest(total_gib=total_gib):
                info = SystemMemoryInfo(total_gib * GIB, total_gib * GIB)
                self.assertEqual(calculate_scene_worker_ui_limit(info), workers)
                self.assertEqual(
                    mod_check_queue_scene_parse_worker_options(info),
                    list(range(1, workers + 1)),
                )

        unavailable = SystemMemoryInfo(detected=False)
        self.assertEqual(
            calculate_scene_worker_ui_limit(unavailable),
            MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT,
        )

    def test_scene_worker_memory_estimate_uses_measured_multiplier(self):
        for extra_mib in (22, 64, 128, 256):
            with self.subTest(extra_mib=extra_mib):
                expected_mib = 64 + extra_mib * 3.25
                actual_mib = estimate_scene_worker_memory(extra_mib * 1024**2) / 1024**2
                self.assertEqual(actual_mib, expected_mib)

    def test_scene_runtime_limit_applies_memory_cpu_and_job_caps(self):
        info = SystemMemoryInfo(32 * GIB, 6 * GIB)
        limited = calculate_scene_worker_runtime_limit(
            16,
            memory_info=info,
            largest_scene_extra_bytes=256 * 1024**2,
            scene_count=20,
            logical_cpu_count=20,
        )

        self.assertEqual(limited.estimated_per_worker_bytes, 896 * 1024**2)
        self.assertEqual(limited.reserve_bytes, 4 * GIB)
        self.assertEqual(limited.memory_limit, 2)
        self.assertEqual(limited.actual, 2)
        self.assertIn("当前可用内存", limited.reasons)

        cpu_limited = calculate_scene_worker_runtime_limit(
            12,
            memory_info=SystemMemoryInfo(32 * GIB, 28 * GIB),
            largest_scene_extra_bytes=22 * 1024**2,
            scene_count=3,
            logical_cpu_count=2,
        )
        self.assertEqual(cpu_limited.actual, 2)
        self.assertIn("逻辑 CPU 数", cpu_limited.reasons)
        self.assertIn("场景卡数量", cpu_limited.reasons)

    def test_scene_setting_is_saved_independently_without_runtime_rewrite(self):
        owner = SimpleNamespace(
            koi_paths={MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY: "12"}
        )

        self.assertEqual(mod_check_queue_scene_parse_workers(owner), 12)
        limited = calculate_scene_worker_runtime_limit(
            mod_check_queue_scene_parse_workers(owner),
            memory_info=SystemMemoryInfo(8 * GIB, 3 * GIB),
            largest_scene_extra_bytes=64 * 1024**2,
            scene_count=20,
            logical_cpu_count=16,
        )
        self.assertLess(limited.actual, 12)
        self.assertEqual(owner.koi_paths[MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY], "12")
        self.assertEqual(normalize_mod_check_queue_scene_parse_workers(99), 16)
        self.assertEqual(set_mod_check_queue_scene_parse_workers(owner, 99), 16)


if __name__ == "__main__":
    unittest.main()
