from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TaskEvent:
    stage: str
    message: str
    current: int = 0
    total: int = 0
    cancellable: bool = True

    @property
    def percent(self) -> int | None:
        if self.total <= 0:
            return None
        return max(0, min(100, round(self.current * 100 / self.total)))
