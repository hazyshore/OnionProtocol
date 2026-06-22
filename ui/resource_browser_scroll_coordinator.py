from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GridScrollEvent:
    value: int
    previous_value: int
    direction: int
    generation: int


class GridScrollCoordinator:
    """Small state machine for user-driven grid scroll updates.

    It keeps the fast scroll path explicit: observe user scroll values, mark the
    interaction active, and only allow layout clamp repair for the same
    generation while scrolling downward.
    """

    def __init__(self, *, last_value: int = 0, generation: int = 0) -> None:
        self.last_value = int(last_value or 0)
        self.generation = int(generation or 0)
        self.direction = 0
        self.active = False

    def observe(self, value: int) -> GridScrollEvent:
        current = int(value or 0)
        previous = int(self.last_value)
        if current > previous:
            direction = 1
        elif current < previous:
            direction = -1
        else:
            direction = 0
        self.direction = direction
        self.last_value = current
        self.generation += 1
        self.active = True
        return GridScrollEvent(
            value=current,
            previous_value=previous,
            direction=direction,
            generation=self.generation,
        )

    def finish(self) -> None:
        self.active = False

    def preserve_after_layout(self, current_maximum: int, value: int) -> int:
        target = min(max(0, int(value or 0)), max(0, int(current_maximum or 0)))
        self.last_value = target
        return target

    def stabilize_target(
        self,
        *,
        requested_value: int,
        generation: int,
        direction: int,
        current_value: int,
        maximum: int,
    ) -> int | None:
        if int(generation or 0) != int(self.generation):
            return None
        if int(direction or 0) < 0:
            return None
        target = min(max(0, int(requested_value or 0)), max(0, int(maximum or 0)))
        if target > 0 and int(current_value or 0) < target:
            return target
        return None
