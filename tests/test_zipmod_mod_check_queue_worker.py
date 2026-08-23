import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor as NativeThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import koi_tools
from core.koi_loader.models import MaterialShaderRequirement, MaterialShaderResolution, ModRequirement, ZipmodInfo, ZipmodScanResult
from core.koi_loader.mod_check_parser import parse_card_mod_requirements_fast
from core.koi_loader.mod_check_cache import ModCheckCardCacheRecord
from ui.mod_completion import check_queue as koi_zipmod_page
from ui.mod_completion import dependency_table
from ui.mod_repository import state
from ui.mod_completion.check_queue import _MOD_CHECK_CARD_DEP_CACHE, _ZipmodModCheckQueueWorker
from ui.mod_repository.settings import GIB, SystemMemoryInfo


class ZipmodModCheckQueueWorkerTests(unittest.TestCase):
    def setUp(self):
        _MOD_CHECK_CARD_DEP_CACHE.clear()

    def tearDown(self):
        _MOD_CHECK_CARD_DEP_CACHE.clear()

    def test_default_process_workers_uses_three_processes(self):
        worker = _ZipmodModCheckQueueWorker([])

        self.assertEqual(worker.parse_workers, 3)
        self.assertEqual(worker.scene_parse_workers, 4)
        self.assertTrue(worker.use_process_parser)
        self.assertTrue(worker.use_structured_fast_fallback)

    def test_process_workers_are_clamped_to_setting_range(self):
        low = _ZipmodModCheckQueueWorker([], parse_workers=0)
        high = _ZipmodModCheckQueueWorker(
            [], parse_workers=99, scene_parse_workers=99
        )

        self.assertEqual(low.parse_workers, 1)
        self.assertEqual(high.parse_workers, 16)
        self.assertEqual(high.scene_parse_workers, 16)

    def test_regular_process_limit_uses_batch_count(self):
        jobs = [
            {"path": rf"D:\cards\card_{index}.png", "file_type": "character"}
            for index in range(33)
        ]
        worker = _ZipmodModCheckQueueWorker(jobs, parse_workers=16)

        with patch(
            "ui.mod_repository.settings.os.cpu_count", return_value=20
        ):
            limit = worker._regular_worker_limit(list(enumerate(jobs, 1)))

        self.assertIsNotNone(limit)
        self.assertEqual(limit.batch_count, 3)
        self.assertEqual(limit.actual, 3)

    def test_requirements_for_card_skips_plugin_records_by_default(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "card.png"
            card.write_bytes(b"\x89PNG\r\n\x1a\n")
            worker = _ZipmodModCheckQueueWorker([])
            requirement = ModRequirement("com.example.mod", source="uar_modid")

            with (
                patch.object(
                    koi_zipmod_page,
                    "parse_card_mod_check_data",
                    return_value=([requirement], []),
                ) as fast_extract,
                patch.object(koi_zipmod_page, "extract_requirements_from_card", side_effect=AssertionError("deep extraction should not run in fast queue checks")) as extract_requirements,
                patch.object(koi_zipmod_page, "extract_plugin_records_from_card", side_effect=AssertionError("plugin diagnostics should not run in fast queue checks")) as extract_plugins,
            ):
                required, plugin_records, shader_requirements = worker._requirements_for_card(str(card))

            self.assertEqual([req.guid for req in required], ["com.example.mod"])
            self.assertEqual(plugin_records, [])
            self.assertEqual(shader_requirements, [])
            fast_extract.assert_called_once_with(
                str(card),
                use_structured_fallback=True,
                file_type="",
                raise_errors=True,
            )
            extract_requirements.assert_not_called()
            extract_plugins.assert_not_called()

    def test_fast_card_data_reads_png_extra_without_deep_card_parse(self):
        worker = _ZipmodModCheckQueueWorker([])
        blob = b"KoiKatuCharaSun prefix ModID\x00com.example.mod\x00Slot suffix"

        with (
            patch("core.koi_loader.mod_check_parser.read_png_payload", return_value=SimpleNamespace(extra_bytes=blob)) as read_payload,
            patch.object(koi_zipmod_page, "extract_requirements_from_card", side_effect=AssertionError("deep extraction should not run")),
        ):
            required = worker._fast_card_data_for_card(r"D:\cards\card.png")

        self.assertEqual([req.guid for req in required], ["com.example.mod"])
        read_payload.assert_called_once()
        self.assertFalse(read_payload.call_args.kwargs.get("keep_png_bytes", True))

    def test_core_fast_parser_reads_modid_records(self):
        blob = b"prefix ModID\x00com.example.mod\x00Slot suffix"

        with patch("core.koi_loader.mod_check_parser.read_png_payload", return_value=SimpleNamespace(extra_bytes=blob)):
            required = parse_card_mod_requirements_fast(r"D:\cards\card.png")

        self.assertEqual([req.guid for req in required], ["com.example.mod"])

    def test_core_fast_parser_prefers_structured_uar_records(self):
        blob = b"prefix ModID\x00com.example.mod\x00Slot suffix"
        structured = [
            ModRequirement(
                "theresa_c7",
                source="uar_modid",
                category="105",
                slot="5802553",
                property_name="outfit0.ChaFileClothes.ClothesTop",
            )
        ]

        with (
            patch("core.koi_loader.mod_check_parser.read_png_payload", return_value=SimpleNamespace(extra_bytes=blob)),
            patch("core.koi_loader.mod_check_parser.extract_structured_requirements_from_card", return_value=structured),
        ):
            required = parse_card_mod_requirements_fast(r"D:\cards\card.png", use_structured_fallback=True)

        self.assertEqual([req.guid for req in required], ["theresa_c7"])
        self.assertEqual(required[0].category, "105")
        self.assertEqual(required[0].slot, "5802553")

    def test_fast_card_data_can_disable_structured_fallback(self):
        worker = _ZipmodModCheckQueueWorker([])
        blob = b"KoiKatuChara prefix no strict mod records"

        worker.use_structured_fast_fallback = False
        with patch("core.koi_loader.mod_check_parser.read_png_payload", return_value=SimpleNamespace(extra_bytes=blob)):
            required = worker._fast_card_data_for_card(r"D:\cards\card.png")

        self.assertEqual(required, [])

    def test_build_report_requires_confirmed_repo_category_slot(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            repo_info = SimpleNamespace(
                guid="com.example.mod",
                name="Repo Mod",
                file_name="repo.zipmod",
                relative_path="repo.zipmod",
                path=str(tmp / "repo.zipmod"),
                migration_guids=[],
                migration_pairs=[],
            )
            game_scan = koi_zipmod_page.ZipmodScanResult(root="")
            repo_scan = koi_zipmod_page.ZipmodScanResult(root=str(tmp), index={"com.example.mod": repo_info})
            worker = _ZipmodModCheckQueueWorker([])
            req = ModRequirement("com.example.mod", source="uar_modid", category="105", slot="61021")

            with patch.object(koi_zipmod_page.ZipmodDependencyResolver, "resolve") as resolve:
                resolve.side_effect = [
                    koi_zipmod_page.DependencyResolution(guid="com.example.mod", status="not_found", source="none"),
                    koi_zipmod_page.DependencyResolution(guid="com.example.mod", status="mismatch", source="none", diagnostic="slot mismatch"),
                ]

                report = worker._build_report(
                    path=str(tmp / "card.png"),
                    game="kk",
                    card_type="character",
                    mods="",
                    repo=str(tmp),
                    required=[req],
                    plugin_records=[],
                    game_scan=game_scan,
                    repo_scan=repo_scan,
                )

            self.assertEqual(report.available, [])
            self.assertEqual(report.not_found, [req])
            self.assertEqual(report.resolution_for("com.example.mod").status, "mismatch")

    def test_build_report_includes_shader_resolutions(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            worker = _ZipmodModCheckQueueWorker([])
            shader_req = MaterialShaderRequirement("KKUTS", material_count=2, sample_materials=["body"])
            game_scan = koi_zipmod_page.ZipmodScanResult(root="")
            repo_scan = koi_zipmod_page.ZipmodScanResult(root=str(tmp))

            with patch.object(koi_zipmod_page.MaterialShaderResolver, "resolve") as resolve:
                resolve.side_effect = [
                    MaterialShaderResolution(
                        shader_name="KKUTS",
                        status="not_found",
                        source="none",
                    ),
                    MaterialShaderResolution(
                        shader_name="KKUTS",
                        status="available",
                        source="repository",
                        mod_name="KKUTS",
                        path=str(tmp / "kkuts.zipmod"),
                    ),
                ]

                report = worker._build_report(
                    path=str(tmp / "card.png"),
                    game="kk",
                    card_type="character",
                    mods="",
                    repo=str(tmp),
                    required=[],
                    plugin_records=[],
                    shader_requirements=[shader_req],
                    game_scan=game_scan,
                    repo_scan=repo_scan,
                )

            self.assertEqual(report.shader_required, [shader_req])
            self.assertEqual(report.shader_resolution_for("KKUTS").status, "available")

    def test_build_report_does_not_query_repository_for_builtin_shader(self):
        worker = _ZipmodModCheckQueueWorker([])
        shader_req = MaterialShaderRequirement("Shader Forge/main_alpha")

        with patch.object(
            koi_zipmod_page.MaterialShaderResolver,
            "resolve",
            return_value=MaterialShaderResolution(
                shader_name=shader_req.shader_name,
                status="builtin",
                source="builtin",
            ),
        ) as resolve:
            report = worker._build_report(
                path="card.png",
                game="kk",
                card_type="character",
                mods="",
                repo="repository",
                required=[],
                plugin_records=[],
                shader_requirements=[shader_req],
                game_scan=koi_zipmod_page.ZipmodScanResult(root=""),
                repo_scan=koi_zipmod_page.ZipmodScanResult(root="repository"),
            )

        self.assertEqual(resolve.call_count, 1)
        self.assertEqual(
            report.shader_resolution_for(shader_req.shader_name).status,
            "builtin",
        )

    def test_fast_card_data_skips_regex_when_modid_marker_is_absent(self):
        worker = _ZipmodModCheckQueueWorker([])
        blob = b"x" * 4096

        with (
            patch("core.koi_loader.mod_check_parser.read_png_payload", return_value=SimpleNamespace(extra_bytes=blob)),
            patch("core.koi_loader.mod_check_parser.extract_zipmod_requirements_from_bytes", side_effect=AssertionError("regex scan should be skipped without ModID marker")),
        ):
            required = worker._fast_card_data_for_card(r"D:\cards\plain.png")

        self.assertEqual(required, [])

    def test_parse_progress_step_is_batched_for_ui_smoothness(self):
        worker = _ZipmodModCheckQueueWorker([])

        self.assertEqual(worker._progress_emit_step(30), 5)
        self.assertEqual(worker._progress_emit_step(500), 10)
        self.assertEqual(worker._progress_emit_step(5000), 100)

    def test_scan_for_guids_does_not_fallback_to_live_directory_scan(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            worker = _ZipmodModCheckQueueWorker([])

            with (
                patch.object(koi_zipmod_page, "load_global_zipmod_scan_for_guids", return_value=None) as load_global,
                patch.object(
                    koi_tools,
                    "scan_zipmods_result_cached",
                    side_effect=AssertionError("queue checks should not scan a whole mod directory"),
                ) as live_scan,
            ):
                scan = worker._scan_for_guids(
                    str(root),
                    "mod_repository",
                    {"com.example.missing"},
                    {},
                )

            self.assertEqual(scan.index, {})
            self.assertTrue(any("已跳过实时目录扫描" in warning for warning in scan.warnings))
            load_global.assert_called_once()
            live_scan.assert_not_called()

    def test_run_parses_cards_concurrently(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            jobs = []
            for index in range(4):
                card = tmp / f"card_{index}.png"
                card.write_bytes(b"\x89PNG\r\n\x1a\n")
                jobs.append({"path": str(card), "game": "kk", "mods": "", "repo": ""})

            worker = _ZipmodModCheckQueueWorker(jobs)
            worker.parse_workers = 4
            worker.use_process_parser = False
            active = 0
            max_active = 0
            active_lock = threading.Lock()
            finished_payloads = []
            failed_errors = []

            def slow_extract(path, **_kwargs):
                nonlocal active, max_active
                with active_lock:
                    active += 1
                    max_active = max(max_active, active)
                try:
                    time.sleep(0.05)
                    return (
                        [ModRequirement(f"com.example.{Path(path).stem}", source="uar_modid")],
                        [],
                    )
                finally:
                    with active_lock:
                        active -= 1

            worker.finished.connect(lambda payload: finished_payloads.append(payload))
            worker.failed.connect(lambda error: failed_errors.append(error))

            with patch.object(
                koi_zipmod_page,
                "parse_card_mod_check_data",
                side_effect=slow_extract,
            ):
                worker.run()

            self.assertEqual(failed_errors, [])
            self.assertEqual(len(finished_payloads), 1)
            self.assertGreater(max_active, 1)
            self.assertEqual(finished_payloads[0]["processed"], 4)

    def test_parse_job_order_prioritizes_large_files(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            small = tmp / "small.png"
            large = tmp / "large.png"
            missing = tmp / "missing.png"
            small.write_bytes(b"a" * 10)
            large.write_bytes(b"a" * 100)
            jobs = [
                {"path": str(small), "game": "kk", "mods": "", "repo": ""},
                {"path": str(large), "game": "kk", "mods": "", "repo": ""},
                {"path": str(missing), "game": "kk", "mods": "", "repo": ""},
            ]
            worker = _ZipmodModCheckQueueWorker(jobs)

            ordered = worker._parse_job_order()

            self.assertEqual([index for index, _job in ordered], [2, 1, 3])

    def test_scene_parse_queues_prioritize_large_tasks_without_o_n_squared_filtering(self):
        jobs = [
            (1, {"path": "small.png", "file_type": "scene"}),
            (2, {"path": "large.png", "file_type": "scene"}),
            (3, {"path": "medium.png", "file_type": "scene"}),
        ]
        sizes = {"small.png": 8 * 1024 * 1024, "large.png": 256 * 1024 * 1024, "medium.png": 64 * 1024 * 1024}
        worker = _ZipmodModCheckQueueWorker([])

        with patch.object(worker, "_scene_extra_size", side_effect=lambda job: sizes[job["path"]]):
            heavy, normal, threshold, largest = worker._scene_parse_queues(jobs)

        self.assertEqual([job["path"] for _index, job in heavy], ["large.png", "medium.png"])
        self.assertEqual([job["path"] for _index, job in normal], ["small.png"])
        self.assertEqual(threshold, 64 * 1024 * 1024)
        self.assertEqual(largest, 256 * 1024 * 1024)

    def test_scene_persistent_cache_skips_parser_and_is_written_for_changed_cards(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            cached_card = tmp / "cached.png"
            changed_card = tmp / "changed.png"
            cached_card.write_bytes(b"cached")
            changed_card.write_bytes(b"changed")
            jobs = [
                {"path": str(cached_card), "file_type": "scene", "game": "kk", "mods": "", "repo": ""},
                {"path": str(changed_card), "file_type": "scene", "game": "kk", "mods": "", "repo": ""},
            ]
            cached_key = str(cached_card.resolve()).lower()
            cached_requirement = ModRequirement("com.example.cached", source="scene_modid")
            worker = _ZipmodModCheckQueueWorker(jobs, scene_parse_workers=1)
            worker.use_process_parser = False
            finished_payloads = []
            worker.finished.connect(lambda payload: finished_payloads.append(payload))

            with (
                patch.object(
                    koi_zipmod_page,
                    "load_cached_full_card_dependencies_many",
                    return_value={cached_key: [cached_requirement]},
                ),
                patch.object(
                    koi_zipmod_page,
                    "extract_scene_zipmod_requirements",
                    return_value=[ModRequirement("com.example.changed", source="scene_modid")],
                ) as extract_scene,
                patch.object(koi_zipmod_page, "write_full_card_dependency_cache") as write_cache,
            ):
                worker.run()

            self.assertEqual(extract_scene.call_count, 1)
            self.assertTrue(write_cache.called)
            self.assertEqual(finished_payloads[0]["processed"], 2)
            reports = list(finished_payloads[0]["reports"].values())
            self.assertEqual(
                {req.guid for report in reports for req in report.required},
                {"com.example.cached", "com.example.changed"},
            )

    def test_scene_process_pool_receives_recycle_limit_and_skips_cached_job(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            cached_card = tmp / "cached.png"
            changed_card = tmp / "changed.png"
            cached_card.write_bytes(b"cached")
            changed_card.write_bytes(b"changed")
            jobs = [
                {"path": str(cached_card), "file_type": "scene", "game": "kk", "mods": "", "repo": ""},
                {"path": str(changed_card), "file_type": "scene", "game": "kk", "mods": "", "repo": ""},
            ]
            cached_key = str(cached_card.resolve()).lower()
            submitted = []
            executor_options = {}
            worker = _ZipmodModCheckQueueWorker(jobs, scene_parse_workers=1)
            finished_payloads = []
            worker.finished.connect(lambda payload: finished_payloads.append(payload))

            class TrackingExecutor:
                def __init__(self, max_workers, **kwargs):
                    executor_options.update(max_workers=max_workers, **kwargs)
                    self.pool = NativeThreadPoolExecutor(max_workers=max_workers)

                def __enter__(self):
                    return self

                def __exit__(self, exc_type, exc, traceback):
                    self.pool.shutdown(wait=True)

                def submit(self, fn, *args, **kwargs):
                    submitted.append(fn.__name__)
                    return self.pool.submit(fn, *args, **kwargs)

            def parse_scene(payload):
                index, path = payload
                return (
                    index,
                    path,
                    [ModRequirement("com.example.changed", source="scene_modid")],
                    0.01,
                    "",
                )

            with (
                patch.object(koi_zipmod_page, "ProcessPoolExecutor", TrackingExecutor),
                patch.object(
                    koi_zipmod_page,
                    "load_cached_full_card_dependencies_many",
                    return_value={cached_key: [ModRequirement("com.example.cached", source="scene_modid")]},
                ),
                patch.object(koi_zipmod_page, "parse_scene_zipmod_requirements_job", new=parse_scene),
                patch.object(koi_zipmod_page, "write_full_card_dependency_cache"),
            ):
                worker.run()

            self.assertEqual(submitted, ["parse_scene"])
            self.assertEqual(executor_options["max_tasks_per_child"], 128)
            self.assertEqual(finished_payloads[0]["processed"], 2)

    def test_process_failure_falls_back_to_at_most_four_scene_threads(self):
        jobs = [
            {"path": rf"D:\cards\scene_{index}.png", "file_type": "scene", "game": "kk", "mods": "", "repo": ""}
            for index in range(8)
        ]
        worker = _ZipmodModCheckQueueWorker(
            jobs, parse_workers=8, scene_parse_workers=8
        )
        active = 0
        max_active = 0
        active_lock = threading.Lock()
        progress_messages = []

        def slow_scene_extract(path):
            nonlocal active, max_active
            with active_lock:
                active += 1
                max_active = max(max_active, active)
            try:
                time.sleep(0.05)
                return [ModRequirement(f"com.example.{Path(path).stem}", source="scene_modid")]
            finally:
                with active_lock:
                    active -= 1

        worker.progress.connect(lambda _current, _total, message: progress_messages.append(str(message)))

        with (
            patch.object(
                koi_zipmod_page,
                "detect_system_memory",
                return_value=SystemMemoryInfo(32 * GIB, 28 * GIB),
            ),
            patch.object(
                koi_zipmod_page.ProcessPoolExecutor,
                "__init__",
                side_effect=RuntimeError("process unavailable"),
            ),
            patch.object(
                koi_zipmod_page,
                "extract_scene_zipmod_requirements",
                side_effect=slow_scene_extract,
            ),
        ):
            worker.run()

        self.assertLessEqual(max_active, 4)
        self.assertGreater(max_active, 1)
        self.assertTrue(
            any("线程：普通卡 0 / 场景卡 4" in message for message in progress_messages)
        )

    def test_process_item_error_retries_in_thread_instead_of_reporting_empty_card(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "retry.png"
            card.write_bytes(b"card")
            worker = _ZipmodModCheckQueueWorker(
                [
                    {
                        "path": str(card),
                        "file_type": "character",
                        "game": "kk",
                        "mods": "",
                        "repo": "",
                    }
                ],
                parse_workers=1,
            )
            finished_payloads = []

            class TrackingExecutor:
                def __init__(self, max_workers, **_kwargs):
                    self.pool = NativeThreadPoolExecutor(max_workers=max_workers)

                def __enter__(self):
                    return self

                def __exit__(self, exc_type, exc, traceback):
                    self.pool.shutdown(wait=True)

                def submit(self, fn, *args, **kwargs):
                    return self.pool.submit(fn, *args, **kwargs)

            def failed_batch(payloads):
                return [
                    (index, path, [], [], 0.01, "worker read failed")
                    for index, path, _fallback, _file_type in payloads
                ]

            worker.finished.connect(finished_payloads.append)
            with (
                patch.object(koi_zipmod_page, "ProcessPoolExecutor", TrackingExecutor),
                patch.object(
                    koi_zipmod_page,
                    "load_cached_full_card_dependencies_many",
                    return_value={},
                ),
                patch.object(
                    koi_zipmod_page,
                    "load_mod_check_card_cache_many",
                    return_value={},
                ),
                patch.object(
                    koi_zipmod_page,
                    "parse_card_mod_check_data_batch",
                    side_effect=failed_batch,
                ),
                patch.object(
                    koi_zipmod_page,
                    "parse_card_mod_check_data",
                    return_value=([ModRequirement("com.example.retry")], []),
                ) as thread_parse,
                patch.object(koi_zipmod_page, "write_mod_check_card_cache"),
            ):
                worker.run()

            self.assertEqual(thread_parse.call_count, 1)
            self.assertEqual(finished_payloads[0]["processed"], 1)
            report = next(iter(finished_payloads[0]["reports"].values()))
            self.assertEqual(
                [requirement.guid for requirement in report.required],
                ["com.example.retry"],
            )
            self.assertFalse(finished_payloads[0]["errors"])

    def test_mixed_queue_uses_shared_process_pool_for_regular_and_scene_jobs(self):
        jobs = [
            {
                "path": r"D:\cards\character.png",
                "file_type": "character",
                "game": "kk",
                "mods": "",
                "repo": "",
            },
            {
                "path": r"D:\cards\scene.png",
                "file_type": "scene",
                "game": "kk",
                "mods": "",
                "repo": "",
            },
        ]
        worker = _ZipmodModCheckQueueWorker(
            jobs, parse_workers=3, scene_parse_workers=4
        )
        submitted = []
        finished_payloads = []

        class TrackingExecutor:
            def __init__(self, max_workers):
                self.pool = NativeThreadPoolExecutor(max_workers=max_workers)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                self.pool.shutdown(wait=True)

            def submit(self, fn, *args, **kwargs):
                submitted.append(fn.__name__)
                return self.pool.submit(fn, *args, **kwargs)

        def regular_batch(payloads):
            return [
                (
                    index,
                    path,
                    [ModRequirement("com.example.character", source="queue_modid")],
                    [],
                    0.01,
                    "",
                )
                for index, path, _fallback, _file_type in payloads
            ]

        def scene_job(payload):
            index, path = payload
            return (
                index,
                path,
                [ModRequirement("com.example.scene", source="scene_modid")],
                0.01,
                "",
            )

        worker.finished.connect(lambda payload: finished_payloads.append(payload))
        with (
            patch.object(koi_zipmod_page, "ProcessPoolExecutor", TrackingExecutor),
            patch.object(
                koi_zipmod_page,
                "detect_system_memory",
                return_value=SystemMemoryInfo(32 * GIB, 28 * GIB),
            ),
            patch.object(
                koi_zipmod_page,
                "parse_card_mod_check_data_batch",
                new=regular_batch,
            ),
            patch.object(
                koi_zipmod_page,
                "parse_scene_zipmod_requirements_job",
                new=scene_job,
            ),
            patch.object(
                koi_zipmod_page,
                "extract_material_shader_requirements_from_card",
                return_value=[],
            ),
        ):
            worker.run()

        self.assertEqual(len(finished_payloads), 1)
        self.assertEqual(finished_payloads[0]["processed"], 2)
        self.assertFalse(
            any("进程解析不可用" in error for error in finished_payloads[0]["errors"])
        )
        self.assertIn("regular_batch", submitted)
        self.assertIn("scene_job", submitted)
        reports = list(finished_payloads[0]["reports"].values())
        self.assertEqual(
            {report.card_type for report in reports}, {"character", "scene"}
        )

    def test_run_throttles_parse_progress_for_large_queues(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            jobs = []
            for index in range(130):
                card = tmp / f"card_{index:03d}.png"
                card.write_bytes(b"\x89PNG\r\n\x1a\n")
                jobs.append({"path": str(card), "game": "kk", "mods": "", "repo": ""})

            worker = _ZipmodModCheckQueueWorker(jobs)
            worker.parse_workers = 1
            worker.use_process_parser = False
            worker.progress_emit_interval = 999.0
            progress_messages = []

            worker.progress.connect(lambda _current, _total, message: progress_messages.append(str(message)))

            with patch.object(worker, "_fast_card_data_for_card", return_value=[ModRequirement("com.example.mod", source="uar_modid")]):
                worker.run()

            parse_messages = [message for message in progress_messages if "解析卡片依赖" in message]
            self.assertLess(len(parse_messages), len(jobs))
            self.assertTrue(any(f"{len(jobs)}/{len(jobs)}" in message for message in parse_messages))

    def test_parse_card_job_uses_fallback_game_without_detecting_card_game(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "card.png"
            card.write_bytes(b"\x89PNG\r\n\x1a\n")
            worker = _ZipmodModCheckQueueWorker([])
            job = {
                "path": str(card),
                "game": "",
                "file_type": "character",
                "fallback_game": "kk",
                "kk_mods": r"D:\KK\mods",
                "kks_mods": r"D:\KKS\mods",
                "repo": r"D:\Repo",
            }

            with (
                patch.object(
                    worker,
                    "_fast_card_data_for_card",
                    return_value=[ModRequirement("com.example.mod", source="uar_modid")],
                ),
            ):
                parsed = worker._parse_card_job(1, 1, job)

            self.assertEqual(parsed["game"], "kk")
            self.assertEqual(parsed["mods"], r"D:\KK\mods")

    def test_parse_scene_job_uses_scene_requirement_extractor_without_shader_scan(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            scene = Path(raw_tmp) / "scene.png"
            scene.write_bytes(b"\x89PNG\r\n\x1a\n")
            worker = _ZipmodModCheckQueueWorker([])
            job = {
                "path": str(scene),
                "game": "kk",
                "file_type": "scene",
                "kk_mods": r"D:\KK\mods",
                "repo": r"D:\Repo",
            }

            with (
                patch.object(koi_zipmod_page, "extract_scene_zipmod_requirements", return_value=[ModRequirement("yamadamod.nohairb", source="scene_modid")]) as scene_extract,
                patch.object(koi_zipmod_page, "extract_material_shader_requirements_from_card", side_effect=AssertionError("scene queue checks should not collect shader requirements")),
            ):
                parsed = worker._parse_card_job(1, 1, job)

            self.assertEqual(parsed["file_type"], "scene")
            self.assertEqual([req.guid for req in parsed["required"]], ["yamadamod.nohairb"])
            self.assertEqual(parsed["shader_requirements"], [])
            scene_extract.assert_called_once_with(str(scene))

    def test_preferred_mod_target_game_uses_only_configured_kks_mods(self):
        harness = SimpleNamespace(
            koi_manage_current_game="kk",
            koi_paths={"kk_mods": "", "kks_mods": r"D:\KKS\mods"},
            koi_zipmod_mod_check_queue_metadata={},
        )

        self.assertEqual(koi_zipmod_page._preferred_mod_target_game(harness), "kks")
        self.assertEqual(koi_zipmod_page._queue_card_game(harness, r"D:\scene\scene.png"), "kks")

    def test_global_zipmod_sources_include_second_repository(self):
        harness = SimpleNamespace(
            koi_paths={
                "kk_mods": r"D:\KK\mods",
                "kks_mods": r"D:\KKS\mods",
                "mod_repository": r"D:\RepoA",
                "mod_repository_2": r"D:\RepoB",
            }
        )

        sources = state._global_zipmod_sources(harness)

        self.assertIn({"source_key": "mod_repository", "source_label": "Mod 仓库", "game": "repository", "root": r"D:\RepoA"}, sources)
        self.assertIn({"source_key": "mod_repository_2", "source_label": "Mod 仓库 2", "game": "repository", "root": r"D:\RepoB"}, sources)

    def test_repository_scan_merge_keeps_second_repository_mods(self):
        info = ZipmodInfo(
            guid="com.example.repo2",
            name="Repo Two Mod",
            version="1.0",
            author="",
            description="",
            game="KK",
            schema_ver="1",
            path=r"D:\RepoB\mod.zipmod",
            relative_path="mod.zipmod",
            file_name="mod.zipmod",
            file_size=1,
            enabled=True,
            source_root=r"D:\RepoB",
        )
        repo1_scan = ZipmodScanResult(root=r"D:\RepoA")
        repo2_scan = ZipmodScanResult(root=r"D:\RepoB", index={info.guid: info})

        merged = dependency_table._merge_zipmod_scans([repo1_scan, repo2_scan])

        self.assertIsNotNone(merged)
        self.assertIn("com.example.repo2", merged.index)
        self.assertEqual(merged.index["com.example.repo2"].path, r"D:\RepoB\mod.zipmod")

    def test_run_queries_second_repository_source(self):
        worker = _ZipmodModCheckQueueWorker([{"path": r"D:\cards\card.png"}])
        worker.use_process_parser = False
        parsed = {
            "index": 1,
            "total": 1,
            "path": r"D:\cards\card.png",
            "game": "kk",
            "mods": "",
            "repo": r"D:\RepoA",
            "repo_sources": [
                {"source_key": "mod_repository", "source_label": "Mod 仓库", "root": r"D:\RepoA"},
                {"source_key": "mod_repository_2", "source_label": "Mod 仓库 2", "root": r"D:\RepoB"},
            ],
            "required": [ModRequirement("com.example.repo2")],
            "plugin_records": [],
            "shader_requirements": [],
            "guids": {"com.example.repo2"},
            "parse_seconds": 0.0,
        }
        queried_sources = []

        def fake_scan(root, source_key, guids, cache):
            queried_sources.append((source_key, root, set(guids)))
            return ZipmodScanResult(root=root)

        with (
            patch.object(worker, "_parse_job_order", return_value=[(1, worker.jobs[0])]),
            patch.object(worker, "_parse_card_job", return_value=parsed),
            patch.object(worker, "_scan_for_guids", side_effect=fake_scan),
        ):
            worker.run()

        self.assertIn(("mod_repository_2", r"D:\RepoB", {"com.example.repo2"}), queried_sources)

    def test_regular_parse_batches_isolate_large_cards(self):
        sizes = {
            "large": 65 * 1024**2,
            "medium": 20 * 1024**2,
            "small": 5 * 1024**2,
            "tiny": 1024,
        }
        jobs = [
            (1, {"path": "large", "file_type": "character"}),
            (2, {"path": "medium", "file_type": "character"}),
            (3, {"path": "medium", "file_type": "character"}),
            (4, {"path": "small", "file_type": "character"}),
            (5, {"path": "small", "file_type": "character"}),
            (6, {"path": "small", "file_type": "character"}),
            (7, {"path": "small", "file_type": "character"}),
            (8, {"path": "tiny", "file_type": "character"}),
        ]
        worker = _ZipmodModCheckQueueWorker([])

        with patch.object(
            worker,
            "_job_file_size",
            side_effect=lambda job: sizes[job["path"]],
        ):
            batches = worker._regular_parse_batches(jobs)

        self.assertEqual([len(batch) for batch in batches], [1, 2, 4, 1])

    def test_regular_persistent_cache_skips_parser_and_progress_is_monotonic(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "cached.png"
            card.write_bytes(b"cached")
            stat = card.stat()
            key = str(card.resolve()).lower()
            record = ModCheckCardCacheRecord(
                path=str(card.resolve()),
                path_key=key,
                file_size=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                file_type="character",
                requirements=[ModRequirement("com.example.cached")],
                shader_requirements=[],
            )
            worker = _ZipmodModCheckQueueWorker(
                [{"path": str(card), "file_type": "character", "game": "kk"}]
            )
            progress = []
            payloads = []
            worker.progress.connect(
                lambda current, total, _message: progress.append((current, total))
            )
            worker.finished.connect(payloads.append)

            with (
                patch.object(
                    koi_zipmod_page,
                    "load_cached_full_card_dependencies_many",
                    return_value={},
                ),
                patch.object(
                    koi_zipmod_page,
                    "load_mod_check_card_cache_many",
                    return_value={key: record},
                ),
                patch.object(
                    koi_zipmod_page,
                    "parse_card_mod_check_data",
                    side_effect=AssertionError("cache hit must skip parsing"),
                ),
            ):
                worker.run()

            self.assertEqual(payloads[0]["processed"], 1)
            self.assertEqual(len(payloads[0]["usage_rows"]), 1)
            self.assertEqual(
                [req.guid for req in next(iter(payloads[0]["reports"].values())).required],
                ["com.example.cached"],
            )
            self.assertEqual(
                [current for current, _total in progress],
                sorted(current for current, _total in progress),
            )

    def test_build_report_reuses_requirement_resolution_cache(self):
        worker = _ZipmodModCheckQueueWorker([])
        req = ModRequirement("com.example.shared", category="105", slot="12")
        game_scan = ZipmodScanResult(root="game")
        repo_scan = ZipmodScanResult(root="repo")
        resolver = SimpleNamespace(resolve=Mock())
        resolver.resolve.side_effect = [
            koi_zipmod_page.DependencyResolution(
                guid=req.guid,
                status="not_found",
                source="none",
            ),
            koi_zipmod_page.DependencyResolution(
                guid=req.guid,
                status="available",
                source="repository",
            ),
        ]
        resolution_cache = {}

        for path in ("first.png", "second.png"):
            worker._build_report(
                path=path,
                game="kk",
                card_type="character",
                mods="game",
                repo="repo",
                required=[req],
                plugin_records=[],
                game_scan=game_scan,
                repo_scan=repo_scan,
                resolver=resolver,
                resolution_cache=resolution_cache,
            )

        self.assertEqual(resolver.resolve.call_count, 2)

    def test_run_merges_same_repository_source_combination_once(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            repo = root / "repo"
            repo.mkdir()
            jobs = []
            cached = {}
            for index in range(2):
                card = root / f"card-{index}.png"
                card.write_bytes(b"cached")
                stat = card.stat()
                key = str(card.resolve()).lower()
                cached[key] = ModCheckCardCacheRecord(
                    path=str(card.resolve()),
                    path_key=key,
                    file_size=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    file_type="character",
                    requirements=[ModRequirement("com.example.shared")],
                )
                jobs.append(
                    {
                        "path": str(card),
                        "file_type": "character",
                        "game": "kk",
                        "repo": str(repo),
                        "repo_sources": [
                            {
                                "source_key": "mod_repository",
                                "root": str(repo),
                            }
                        ],
                    }
                )
            worker = _ZipmodModCheckQueueWorker(jobs)

            with (
                patch.object(
                    koi_zipmod_page,
                    "load_cached_full_card_dependencies_many",
                    return_value={},
                ),
                patch.object(
                    koi_zipmod_page,
                    "load_mod_check_card_cache_many",
                    return_value=cached,
                ),
                patch.object(
                    koi_zipmod_page,
                    "load_global_zipmod_scan_for_guids",
                    return_value=ZipmodScanResult(root=str(repo)),
                ),
                patch.object(
                    koi_zipmod_page,
                    "_merge_zipmod_scans",
                    wraps=dependency_table._merge_zipmod_scans,
                ) as merge_scans,
            ):
                worker.run()

            self.assertEqual(merge_scans.call_count, 1)


if __name__ == "__main__":
    unittest.main()
