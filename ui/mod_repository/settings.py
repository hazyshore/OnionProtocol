"""Settings and memory limits for card dependency parsing."""
from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass
import os
from typing import Any


MIB = 1024 * 1024
GIB = 1024 * MIB

MOD_CHECK_QUEUE_PARSE_WORKERS_KEY = "mod_check_queue_parse_workers"
MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT = 3
MOD_CHECK_QUEUE_PARSE_WORKERS_MIN = 1
MOD_CHECK_QUEUE_PARSE_WORKERS_MAX = 16
MOD_CHECK_QUEUE_PARSE_WORKERS_FALLBACK_MAX = 8
UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX = 8

MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_KEY = "mod_check_queue_scene_parse_workers"
MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT = 4
MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN = 1
MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX = 16

SCENE_PARSE_BASE_MEMORY_BYTES = 64 * MIB
SCENE_PARSE_EXTRA_MEMORY_NUMERATOR = 13
SCENE_PARSE_EXTRA_MEMORY_DENOMINATOR = 4


@dataclass(frozen=True)
class SystemMemoryInfo:
    total_bytes: int = 0
    available_bytes: int = 0
    detected: bool = True
    source: str = ""


@dataclass(frozen=True)
class RegularWorkerLimit:
    requested: int
    actual: int
    ui_limit: int
    cpu_limit: int
    batch_count: int
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SceneWorkerLimit:
    requested: int
    actual: int
    ui_limit: int
    memory_limit: int
    cpu_limit: int
    scene_count: int
    largest_scene_extra_bytes: int
    estimated_per_worker_bytes: int
    reserve_bytes: int
    memory_info: SystemMemoryInfo
    reasons: tuple[str, ...] = ()


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(int(minimum), min(int(maximum), int(value)))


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
    return _clamp(
        cpu_count,
        MOD_CHECK_QUEUE_PARSE_WORKERS_MIN,
        MOD_CHECK_QUEUE_PARSE_WORKERS_MAX,
    )


def calculate_regular_worker_runtime_limit(
    requested: Any,
    *,
    logical_cpu_count: int | None = None,
    batch_count: int = 1,
) -> RegularWorkerLimit:
    requested_workers = normalize_mod_check_queue_parse_workers(requested)
    cpu_count = (
        detect_logical_cpu_count()
        if logical_cpu_count is None or int(logical_cpu_count or 0) <= 0
        else max(1, int(logical_cpu_count))
    )
    ui_limit = calculate_regular_worker_ui_limit(cpu_count)
    batches = max(0, int(batch_count or 0))
    actual = min(requested_workers, ui_limit, cpu_count, batches) if batches else 0
    reasons: list[str] = []
    if actual < requested_workers:
        if cpu_count < requested_workers or ui_limit < requested_workers:
            reasons.append(tr("modrepo.calculate_regular_worker_runtime_limit.text_e2f47ca0fd"))
        if batches < requested_workers:
            reasons.append(tr("modrepo.calculate_regular_worker_runtime_limit.text_f93e5514cc"))
    return RegularWorkerLimit(
        requested=requested_workers,
        actual=max(0, int(actual)),
        ui_limit=ui_limit,
        cpu_limit=max(1, cpu_count),
        batch_count=batches,
        reasons=tuple(reasons),
    )


def detect_system_memory() -> SystemMemoryInfo:
    """Return physical and currently available memory without optional packages."""
    if os.name == "nt":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                raise OSError("GlobalMemoryStatusEx failed")
            total = int(status.ullTotalPhys)
            available = int(status.ullAvailPhys)
            if total <= 0:
                raise OSError("physical memory is unavailable")
            return SystemMemoryInfo(total, max(0, available), True, "windows")
        except Exception:
            return SystemMemoryInfo(detected=False, source="unavailable")

    try:
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        total_pages = int(os.sysconf("SC_PHYS_PAGES"))
        available_pages = int(os.sysconf("SC_AVPHYS_PAGES"))
        total = page_size * total_pages
        available = page_size * available_pages
        if total <= 0:
            raise OSError("physical memory is unavailable")
        return SystemMemoryInfo(total, max(0, available), True, "sysconf")
    except Exception:
        return SystemMemoryInfo(detected=False, source="unavailable")


def calculate_scene_worker_ui_limit(
    memory_info: SystemMemoryInfo | None = None,
) -> int:
    info = memory_info if memory_info is not None else detect_system_memory()
    if not info.detected or int(info.total_bytes or 0) <= 0:
        return MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT
    return _clamp(
        int(info.total_bytes) // (2 * GIB),
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN,
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX,
    )


def estimate_scene_worker_memory(largest_scene_extra_bytes: int) -> int:
    extra = max(0, int(largest_scene_extra_bytes or 0))
    scaled = (
        extra * SCENE_PARSE_EXTRA_MEMORY_NUMERATOR
        + SCENE_PARSE_EXTRA_MEMORY_DENOMINATOR
        - 1
    ) // SCENE_PARSE_EXTRA_MEMORY_DENOMINATOR
    return SCENE_PARSE_BASE_MEMORY_BYTES + scaled


def calculate_scene_worker_runtime_limit(
    requested: Any,
    *,
    memory_info: SystemMemoryInfo | None = None,
    largest_scene_extra_bytes: int = 0,
    scene_count: int = 1,
    logical_cpu_count: int | None = None,
    ui_limit: int | None = None,
) -> SceneWorkerLimit:
    info = memory_info if memory_info is not None else detect_system_memory()
    requested_workers = normalize_mod_check_queue_scene_parse_workers(requested)
    stable_ui_limit = _clamp(
        calculate_scene_worker_ui_limit(info) if ui_limit is None else int(ui_limit),
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN,
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX,
    )
    scenes = max(0, int(scene_count or 0))
    cpu_limit = max(1, int(logical_cpu_count or os.cpu_count() or 1))
    estimated = estimate_scene_worker_memory(largest_scene_extra_bytes)

    reserve = 0
    memory_limit = stable_ui_limit
    if info.detected and info.total_bytes > 0 and info.available_bytes >= 0:
        reserve = _clamp(int(info.total_bytes) * 15 // 100, GIB, 4 * GIB)
        usable = max(0, int(info.available_bytes) - reserve)
        memory_limit = max(1, usable // max(estimated, 1))

    actual = (
        min(
            requested_workers,
            stable_ui_limit,
            memory_limit,
            cpu_limit,
            scenes,
            MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX,
        )
        if scenes
        else 0
    )
    reasons: list[str] = []
    if actual < requested_workers:
        if stable_ui_limit < requested_workers:
            reasons.append(tr("modrepo.calculate_scene_worker_runtime_limit.text_d99e52f71d"))
        if memory_limit < requested_workers:
            reasons.append(tr("modrepo.calculate_scene_worker_runtime_limit.text_492b968405"))
        if cpu_limit < requested_workers:
            reasons.append(tr("modrepo.calculate_regular_worker_runtime_limit.text_e2f47ca0fd"))
        if scenes < requested_workers:
            reasons.append(tr("modrepo.calculate_scene_worker_runtime_limit.text_07e8f45cd0"))

    return SceneWorkerLimit(
        requested=requested_workers,
        actual=max(0, int(actual)),
        ui_limit=stable_ui_limit,
        memory_limit=max(1, int(memory_limit)),
        cpu_limit=cpu_limit,
        scene_count=scenes,
        largest_scene_extra_bytes=max(0, int(largest_scene_extra_bytes or 0)),
        estimated_per_worker_bytes=estimated,
        reserve_bytes=reserve,
        memory_info=info,
        reasons=tuple(reasons),
    )


def normalize_mod_check_queue_parse_workers(value: Any) -> int:
    try:
        workers = int(value)
    except (TypeError, ValueError):
        workers = MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT
    return _clamp(
        workers,
        MOD_CHECK_QUEUE_PARSE_WORKERS_MIN,
        MOD_CHECK_QUEUE_PARSE_WORKERS_MAX,
    )


def mod_check_queue_parse_worker_options(
    logical_cpu_count: int | None = None,
) -> list[int]:
    maximum = calculate_regular_worker_ui_limit(logical_cpu_count)
    return list(
        range(MOD_CHECK_QUEUE_PARSE_WORKERS_MIN, maximum + 1)
    )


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


def unused_mod_archive_parse_worker_options() -> list[int]:
    return list(
        range(
            MOD_CHECK_QUEUE_PARSE_WORKERS_MIN,
            UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX + 1,
        )
    )


def unused_mod_archive_parse_workers(source: Any) -> int:
    return min(
        mod_check_queue_parse_workers(source),
        UNUSED_MOD_ARCHIVE_PARSE_WORKERS_MAX,
    )


def normalize_mod_check_queue_scene_parse_workers(value: Any) -> int:
    try:
        workers = int(value)
    except (TypeError, ValueError):
        workers = MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_DEFAULT
    return _clamp(
        workers,
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MIN,
        MOD_CHECK_QUEUE_SCENE_PARSE_WORKERS_MAX,
    )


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
