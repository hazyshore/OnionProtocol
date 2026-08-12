"""Settings and worker limits for card dependency parsing."""
from __future__ import annotations

import os
from typing import Any

from core.koi_loader.card_parse_limits import (
    GIB,
    MIB,
    MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_PARSE_WORKERS_FALLBACK_MAX,
    MOD_CHECK_QUEUE_PARSE_WORKERS_MAX,
    MOD_CHECK_QUEUE_PARSE_WORKERS_MIN,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX,
    MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN,
    RegularWorkerLimit,
    SceneWorkerLimit,
    SystemMemoryInfo,
    calculate_regular_worker_runtime_limit as _calculate_regular_worker_runtime_limit,
    calculate_regular_worker_ui_limit as _calculate_regular_worker_ui_limit,
    calculate_scene_worker_runtime_limit as _calculate_scene_worker_runtime_limit,
    calculate_scene_worker_ui_limit as _calculate_scene_worker_ui_limit,
    detect_system_memory,
    estimate_scene_worker_memory,
    normalize_regular_parse_workers,
    normalize_scene_parse_workers,
)


MOD_CHECK_QUEUE_PARSE_WORKERS_KEY = "mod_check_queue_parse_workers"
MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY = "mod_check_queue_scene_parse_workers"
UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX = MOD_CHECK_QUEUE_PARSE_WORKERS_MAX


def detect_logical_cpu_count() -> int:
    try:
        count = int(os.cpu_count() or 0)
    except Exception:
        count = 0
    return count if count > 0 else MOD_CHECK_QUEUE_PARSE_WORKERS_FALLBACK_MAX


def calculate_regular_worker_ui_limit(logical_cpu_count: int | None = None) -> int:
    cpu_count = (
        detect_logical_cpu_count()
        if logical_cpu_count is None or int(logical_cpu_count or 0) <= 0
        else int(logical_cpu_count)
    )
    return _calculate_regular_worker_ui_limit(cpu_count)


def calculate_regular_worker_runtime_limit(
    requested: Any,
    *,
    logical_cpu_count: int | None = None,
    batch_count: int = 1,
) -> RegularWorkerLimit:
    cpu_count = (
        detect_logical_cpu_count()
        if logical_cpu_count is None or int(logical_cpu_count or 0) <= 0
        else int(logical_cpu_count)
    )
    return _calculate_regular_worker_runtime_limit(
        requested,
        logical_cpu_count=cpu_count,
        batch_count=batch_count,
    )


def calculate_scene_worker_ui_limit(
    memory_info: SystemMemoryInfo | None = None,
) -> int:
    return _calculate_scene_worker_ui_limit(memory_info)


def calculate_scene_worker_runtime_limit(
    requested: Any,
    *,
    memory_info: SystemMemoryInfo | None = None,
    largest_scene_extra_bytes: int = 0,
    scene_count: int = 1,
    logical_cpu_count: int | None = None,
    ui_limit: int | None = None,
) -> SceneWorkerLimit:
    cpu_count = (
        detect_logical_cpu_count()
        if logical_cpu_count is None or int(logical_cpu_count or 0) <= 0
        else int(logical_cpu_count)
    )
    return _calculate_scene_worker_runtime_limit(
        requested,
        memory_info=memory_info,
        largest_scene_extra_bytes=largest_scene_extra_bytes,
        scene_count=scene_count,
        logical_cpu_count=cpu_count,
        ui_limit=ui_limit,
    )


def normalize_mod_check_queue_parse_workers(value: Any) -> int:
    return normalize_regular_parse_workers(value)


def mod_check_queue_parse_worker_options(
    logical_cpu_count: int | None = None,
) -> list[int]:
    maximum = calculate_regular_worker_ui_limit(logical_cpu_count)
    return list(range(MOD_CHECK_QUEUE_PARSE_WORKERS_MIN, maximum + 1))


def mod_check_queue_parse_workers(source: Any) -> int:
    cfg = getattr(source, "koi_paths", source)
    if not isinstance(cfg, dict):
        cfg = {}
    return normalize_mod_check_queue_parse_workers(
        cfg.get(MOD_CHECK_QUEUE_PARSE_WORKERS_KEY)
    )


def set_mod_check_queue_parse_workers(owner: Any, value: Any) -> int:
    workers = normalize_mod_check_queue_parse_workers(value)
    cfg = getattr(owner, "koi_paths", None)
    if not isinstance(cfg, dict):
        cfg = {}
        setattr(owner, "koi_paths", cfg)
    cfg[MOD_CHECK_QUEUE_PARSE_WORKERS_KEY] = workers
    return workers


def unused_mod_archive_parse_worker_options(
    logical_cpu_count: int | None = None,
) -> list[int]:
    maximum = min(
        calculate_regular_worker_ui_limit(logical_cpu_count),
        UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX,
    )
    return list(range(MOD_CHECK_QUEUE_PARSE_WORKERS_MIN, maximum + 1))


def unused_mod_archive_parse_workers(source: Any) -> int:
    return min(
        mod_check_queue_parse_workers(source),
        UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX,
    )


def normalize_mod_check_queue_scene_parse_workers(value: Any) -> int:
    return normalize_scene_parse_workers(value)


def mod_check_queue_scene_parse_worker_options(
    memory_info: SystemMemoryInfo | None = None,
) -> list[int]:
    maximum = calculate_scene_worker_ui_limit(memory_info)
    return list(range(MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN, maximum + 1))


def mod_check_queue_scene_parse_workers(source: Any) -> int:
    cfg = getattr(source, "koi_paths", source)
    if not isinstance(cfg, dict):
        cfg = {}
    return normalize_mod_check_queue_scene_parse_workers(
        cfg.get(MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY)
    )


def set_mod_check_queue_scene_parse_workers(owner: Any, value: Any) -> int:
    workers = normalize_mod_check_queue_scene_parse_workers(value)
    cfg = getattr(owner, "koi_paths", None)
    if not isinstance(cfg, dict):
        cfg = {}
        setattr(owner, "koi_paths", cfg)
    cfg[MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY] = workers
    return workers


__all__ = [
    "GIB",
    "MIB",
    "MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT",
    "MOD_CHECK_QUEUE_PARSE_WORKERS_FALLBACK_MAX",
    "MOD_CHECK_QUEUE_PARSE_WORKERS_KEY",
    "MOD_CHECK_QUEUE_PARSE_WORKERS_MAX",
    "MOD_CHECK_QUEUE_PARSE_WORKERS_MIN",
    "MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT",
    "MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY",
    "MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX",
    "MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN",
    "RegularWorkerLimit",
    "SceneWorkerLimit",
    "SystemMemoryInfo",
    "UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX",
    "calculate_regular_worker_runtime_limit",
    "calculate_regular_worker_ui_limit",
    "calculate_scene_worker_runtime_limit",
    "calculate_scene_worker_ui_limit",
    "detect_logical_cpu_count",
    "detect_system_memory",
    "estimate_scene_worker_memory",
    "mod_check_queue_parse_worker_options",
    "mod_check_queue_parse_workers",
    "mod_check_queue_scene_parse_worker_options",
    "mod_check_queue_scene_parse_workers",
    "normalize_mod_check_queue_parse_workers",
    "normalize_mod_check_queue_scene_parse_workers",
    "set_mod_check_queue_parse_workers",
    "set_mod_check_queue_scene_parse_workers",
    "unused_mod_archive_parse_worker_options",
    "unused_mod_archive_parse_workers",
]
