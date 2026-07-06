# 卡片浏览器设置：集中保存用户可调性能参数的默认值和边界。
from __future__ import annotations

from typing import Any


RESOURCE_BROWSER_SCAN_WORKERS_KEY = "resource_browser_scan_workers"
RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT = 6
RESOURCE_BROWSER_SCAN_WORKERS_MIN = 1
RESOURCE_BROWSER_SCAN_WORKERS_MAX = 8


# 这个函数块负责标准化扫描线程数，确保设置页和扫描 worker 使用同一套安全边界。
def normalize_resource_browser_scan_workers(value: Any) -> int:
    try:
        workers = int(value)
    except (TypeError, ValueError):
        workers = RESOURCE_BROWSER_SCAN_WORKERS_DEFAULT
    return max(RESOURCE_BROWSER_SCAN_WORKERS_MIN, min(RESOURCE_BROWSER_SCAN_WORKERS_MAX, workers))


# 这个函数块负责提供设置页下拉框选项，避免 UI 和扫描策略各自维护范围。
def resource_browser_scan_worker_options() -> list[int]:
    return list(range(RESOURCE_BROWSER_SCAN_WORKERS_MIN, RESOURCE_BROWSER_SCAN_WORKERS_MAX + 1))


# 这个函数块负责从主窗口或配置字典读取扫描线程数，扫描启动时调用所以修改后下次扫描生效。
def resource_browser_scan_workers(source: Any) -> int:
    cfg = getattr(source, "koi_paths", source)
    if not isinstance(cfg, dict):
        cfg = {}
    return normalize_resource_browser_scan_workers(cfg.get(RESOURCE_BROWSER_SCAN_WORKERS_KEY))


# 这个函数块负责把设置页选择写回主配置，返回夹紧后的实际值。
def set_resource_browser_scan_workers(owner: Any, value: Any) -> int:
    workers = normalize_resource_browser_scan_workers(value)
    cfg = getattr(owner, "koi_paths", None)
    if not isinstance(cfg, dict):
        cfg = {}
        setattr(owner, "koi_paths", cfg)
    cfg[RESOURCE_BROWSER_SCAN_WORKERS_KEY] = workers
    return workers
