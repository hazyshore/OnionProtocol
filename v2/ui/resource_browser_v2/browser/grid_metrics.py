# 卡片浏览器网格指标：记录布局尺寸和滚动性能相关数据。
from __future__ import annotations

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


# 这个函数块负责处理网格指标enabled，服务浏览器网格、侧栏或详情的当前运行路径。
def grid_metrics_enabled() -> bool:
    return str(os.environ.get("ONION_RESOURCE_BROWSER_PROFILE", "") or "").strip().lower() in {"1", "true", "yes", "on"}


# 这个类块封装网格MetricRecorder，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class GridMetricRecorder:
    enabled: bool = field(default_factory=grid_metrics_enabled)

    # 这个函数块负责处理measure，服务浏览器网格、侧栏或详情的当前运行路径。
    @contextmanager
    def measure(self, event: str, **fields: object) -> Iterator[dict[str, object]]:
        details: dict[str, object] = dict(fields)
        if not self.enabled:
            yield details
            return
        started = time.perf_counter()
        try:
            yield details
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            payload = " ".join(f"{key}={value}" for key, value in details.items())
            print(f"[resource-browser] {event} {elapsed_ms:.2f}ms {payload}".rstrip())
