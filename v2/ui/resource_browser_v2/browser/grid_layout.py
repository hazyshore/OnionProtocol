# 卡片浏览器网格布局算法：计算卡片位置、可见范围和锚点。
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from PySide6.QtCore import QSize


DEFAULT_SCENE_ASPECT = 16 / 9
DEFAULT_PORTRAIT_ASPECT = 1 / 1.42


# 这个类块封装卡片布局条目，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class CardLayoutItem:
    index: int
    key: str
    file_type: str = ""
    width: int = 0
    height: int = 0
    ref: Any = None


# 这个类块封装卡片Cell计划，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class CardCellPlan:
    index: int
    key: str
    file_type: str
    thumb_size: QSize
    ref: Any = None


# 这个类块封装卡片行计划，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class CardRowPlan:
    cells: tuple[CardCellPlan, ...]
    spacing: int


# 这个函数块负责处理aspect来源dims，服务浏览器网格、侧栏或详情的当前运行路径。
def aspect_from_dims(width: int, height: int, file_type: str = "") -> float:
    width = int(width or 0)
    height = int(height or 0)
    if width > 0 and height > 0:
        return max(0.18, min(4.8, width / height))
    if str(file_type or "").strip().lower() == "scene":
        return DEFAULT_SCENE_ASPECT
    return DEFAULT_PORTRAIT_ASPECT


# 这个函数块负责处理缩略图宽度用于aspect，服务浏览器网格、侧栏或详情的当前运行路径。
def thumb_width_for_aspect(
    aspect: float,
    target_height: int,
    *,
    available_width: int,
    max_width_fraction: float = 0.52,
) -> int:
    target_height = max(72, int(target_height))
    max_item_width = max(120, int(max(1, int(available_width)) * float(max_width_fraction)))
    return max(48, min(max_item_width, int(round(target_height * float(aspect or 1.0)))))


# 这个函数块负责处理缩略图宽度用于高度，服务浏览器网格、侧栏或详情的当前运行路径。
def thumb_width_for_height(aspect: float, height: int) -> int:
    return max(48, min(680, int(round(max(1, int(height)) * float(aspect or 1.0)))))


# 这个类块封装卡片网格布局Engine，集中维护浏览器 UI 核心的状态和回调。
class CardGridLayoutEngine:
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        available_width: int,
        target_height: int,
        spacing: int,
        chrome_width: int,
    ):
        self.available_width = max(1, int(available_width))
        self.target_height = max(72, int(target_height))
        self.spacing = max(0, int(spacing))
        self.chrome_width = max(0, int(chrome_width))

    # 这个函数块负责构建justified行数据或控件，供后续渲染和操作复用。
    def build_justified_rows(self, items: Iterable[CardLayoutItem]) -> list[CardRowPlan]:
        prepared = [
            (
                aspect_from_dims(item.width, item.height, item.file_type),
                item,
            )
            for item in list(items or [])
        ]
        if not prepared:
            return []

        raw_rows: list[list[tuple[CardLayoutItem, int]]] = []
        row: list[tuple[CardLayoutItem, int]] = []
        used_width = 0
        for aspect, item in prepared:
            width = thumb_width_for_aspect(
                aspect,
                self.target_height,
                available_width=self.available_width,
            )
            card_width = width + self.chrome_width
            next_width = card_width if not row else used_width + self.spacing + card_width
            if row and next_width > self.available_width:
                raw_rows.append(row)
                row = []
                used_width = 0
            row.append((item, width))
            used_width = card_width if used_width <= 0 else used_width + self.spacing + card_width
        if row:
            raw_rows.append(row)

        rows: list[CardRowPlan] = []
        last_index = len(raw_rows) - 1
        for row_index, raw_row in enumerate(raw_rows):
            widths = [width for _item, width in raw_row]
            spacing = self.spacing
            if row_index < last_index and len(widths) > 1:
                used = sum(widths) + self.chrome_width * len(widths)
                spacing = max(self.spacing, (self.available_width - used) // (len(widths) - 1))
            rows.append(
                CardRowPlan(
                    cells=tuple(
                        CardCellPlan(
                            index=int(item.index),
                            key=str(item.key or ""),
                            file_type=str(item.file_type or ""),
                            thumb_size=QSize(int(width), self.target_height),
                            ref=item.ref,
                        )
                        for item, width in raw_row
                    ),
                    spacing=spacing,
                )
            )
        return rows


# 这个函数块负责处理行计划到legacy索引，服务浏览器网格、侧栏或详情的当前运行路径。
def row_plans_to_legacy_index(rows: Iterable[CardRowPlan]) -> list[tuple[list[tuple[int, QSize, str, str]], int]]:
    return [
        (
            [(int(cell.index), cell.thumb_size, cell.key, cell.file_type) for cell in row.cells],
            int(row.spacing),
        )
        for row in list(rows or [])
    ]


# 这个函数块负责构建uniform索引行数据或控件，供后续渲染和操作复用。
def build_uniform_index_rows(
    *,
    total: int,
    columns: int,
    thumb_size: QSize,
    spacing: int,
    available_width: int,
    chrome_width: int,
    file_type: str = "",
) -> list[CardRowPlan]:
    total = max(0, int(total or 0))
    columns = max(1, int(columns or 1))
    spacing = max(0, int(spacing or 0))
    available_width = max(1, int(available_width or 1))
    chrome_width = max(0, int(chrome_width or 0))
    thumb = QSize(max(1, int(thumb_size.width())), max(1, int(thumb_size.height())))
    if total <= 0:
        return []

    rows: list[CardRowPlan] = []
    row_count = (total + columns - 1) // columns
    for row_index in range(row_count):
        start = row_index * columns
        end = min(total, start + columns)
        count = max(0, end - start)
        row_spacing = spacing
        if row_index < row_count - 1 and count > 1:
            used = count * (thumb.width() + chrome_width)
            row_spacing = max(spacing, (available_width - used) // (count - 1))
        rows.append(
            CardRowPlan(
                cells=tuple(
                    CardCellPlan(
                        index=offset,
                        key="",
                        file_type=str(file_type or ""),
                        thumb_size=thumb,
                        ref=offset,
                    )
                    for offset in range(start, end)
                ),
                spacing=row_spacing,
            )
        )
    return rows


# 这个函数块负责处理行计划到legacymemory，服务浏览器网格、侧栏或详情的当前运行路径。
def row_plans_to_legacy_memory(rows: Iterable[CardRowPlan]) -> list[tuple[list[tuple[Any, QSize]], int]]:
    return [
        (
            [(cell.ref, cell.thumb_size) for cell in row.cells],
            int(row.spacing),
        )
        for row in list(rows or [])
    ]
