# 卡片浏览器滚动协调器：同步网格、滚动条和虚拟内容高度。
from __future__ import annotations

from dataclasses import dataclass


# 这个类块封装网格滚动事件，集中维护浏览器 UI 核心的状态和回调。
@dataclass
class GridScrollEvent:
    value: int
    previous_value: int
    direction: int
    generation: int


# 这个类块封装网格滚动Coordinator，集中维护浏览器 UI 核心的状态和回调。
class GridScrollCoordinator:
    """Small state machine for user-driven grid scroll updates.

    It keeps the fast scroll path explicit: observe user scroll values, mark the
    interaction active, and only allow layout clamp repair for the same
    generation while scrolling downward.
    """

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, *, last_value: int = 0, generation: int = 0) -> None:
        self.last_value = int(last_value or 0)
        self.generation = int(generation or 0)
        self.direction = 0
        self.active = False

    # 这个函数块负责处理observe，服务浏览器网格、侧栏或详情的当前运行路径。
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

    # 这个函数块负责处理收尾，服务浏览器网格、侧栏或详情的当前运行路径。
    def finish(self) -> None:
        self.active = False

    # 这个函数块负责处理preserveafter布局，服务浏览器网格、侧栏或详情的当前运行路径。
    def preserve_after_layout(self, current_maximum: int, value: int) -> int:
        target = min(max(0, int(value or 0)), max(0, int(current_maximum or 0)))
        self.last_value = target
        return target

    # 这个函数块负责处理stabilize目标，服务浏览器网格、侧栏或详情的当前运行路径。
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
