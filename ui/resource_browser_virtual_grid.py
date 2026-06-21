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
