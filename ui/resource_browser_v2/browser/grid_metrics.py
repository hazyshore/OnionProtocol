from __future__ import annotations

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


def grid_metrics_enabled() -> bool:
    return str(os.environ.get("ONION_RESOURCE_BROWSER_PROFILE", "") or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class GridMetricRecorder:
    enabled: bool = field(default_factory=grid_metrics_enabled)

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
