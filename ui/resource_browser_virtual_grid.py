from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GridScrollAnchor:
    key: str = ""
    row_index: int = 0
    offset_px: int = 0
    scroll_value: int = 0

    @property
    def valid(self) -> bool:
        return bool(self.key)


def scroll_value_for_anchor(
    anchor: GridScrollAnchor | None,
    row_by_key: dict[str, int],
    row_height: int,
    maximum: int,
) -> int:
    if anchor is None:
        return 0
    maximum = max(0, int(maximum or 0))
    if anchor.valid and row_height > 0:
        row_index = row_by_key.get(anchor.key)
        if row_index is not None:
            value = int(row_index) * int(row_height) + int(anchor.offset_px or 0)
            return min(max(0, value), maximum)
    return min(max(0, int(anchor.scroll_value or 0)), maximum)


@dataclass(frozen=True)
class VisibleGridWindow:
    start: int
    end: int
    thumb_start: int
    thumb_end: int
    thumb_center: float


def visible_grid_window(
    *,
    scroll_y: int,
    viewport_height: int,
    row_height: int,
    row_count: int,
    buffer_rows: int = 8,
    thumb_buffer_rows: int = 3,
) -> VisibleGridWindow:
    row_height = max(1, int(row_height or 0))
    row_count = max(0, int(row_count or 0))
    scroll_y = max(0, int(scroll_y or 0))
    viewport_height = max(1, int(viewport_height or 0))
    buffer_rows = max(0, int(buffer_rows or 0))
    thumb_buffer_rows = max(0, int(thumb_buffer_rows or 0))

    start = max(0, scroll_y // row_height - buffer_rows)
    end = min(row_count, (scroll_y + viewport_height) // row_height + buffer_rows + 2)
    thumb_start = max(0, scroll_y // row_height - thumb_buffer_rows)
    thumb_end = min(row_count, (scroll_y + viewport_height) // row_height + thumb_buffer_rows + 2)
    return VisibleGridWindow(
        start=start,
        end=end,
        thumb_start=thumb_start,
        thumb_end=thumb_end,
        thumb_center=(thumb_start + thumb_end) / 2.0,
    )
