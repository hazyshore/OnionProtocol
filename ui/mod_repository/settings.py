# Mod 仓库卡片依赖检查设置：集中保存用户可调解析线程数的默认值和边界。
from __future__ import annotations

from typing import Any


MOD_CHECK_QUEUE_PARSE_WORKERS_KEY = "mod_check_queue_parse_workers"
MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT = 3
MOD_CHECK_QUEUE_PARSE_WORKERS_MIN = 1
MOD_CHECK_QUEUE_PARSE_WORKERS_MAX = 8


def normalize_mod_check_queue_parse_workers(value: Any) -> int:
    try:
        workers = int(value)
    except (TypeError, ValueError):
        workers = MOD_CHECK_QUEUE_PARSE_WORKERS_DEFAULT
    return max(
        MOD_CHECK_QUEUE_PARSE_WORKERS_MIN,
        min(MOD_CHECK_QUEUE_PARSE_WORKERS_MAX, workers),
    )


def mod_check_queue_parse_worker_options() -> list[int]:
    return list(
        range(MOD_CHECK_QUEUE_PARSE_WORKERS_MIN, MOD_CHECK_QUEUE_PARSE_WORKERS_MAX + 1)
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
