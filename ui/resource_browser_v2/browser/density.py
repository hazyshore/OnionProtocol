from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceBrowserThumbDensity:
    value: int
    target_columns: int
    fallback_thumb_width: int
    label: str


RESOURCE_BROWSER_THUMB_DENSITIES: tuple[ResourceBrowserThumbDensity, ...] = (
    ResourceBrowserThumbDensity(0, 7, 112, "紧凑"),
    ResourceBrowserThumbDensity(1, 6, 128, "较小"),
    ResourceBrowserThumbDensity(2, 5, 144, "标准"),
    ResourceBrowserThumbDensity(3, 4, 168, "较大"),
    ResourceBrowserThumbDensity(4, 3, 196, "大图"),
)

DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY = RESOURCE_BROWSER_THUMB_DENSITIES[2]
DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE = DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY.value
DEFAULT_RESOURCE_BROWSER_THUMB_WIDTH = DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY.fallback_thumb_width
MIN_INDEX_THUMB_WIDTH = 96
MAX_INDEX_THUMB_WIDTH = 220
INDEX_THUMB_HEIGHT_RATIO = 1.42
INDEX_SCENE_THUMB_ASPECT = 16 / 9


def resource_browser_thumb_density_for_value(value: int) -> ResourceBrowserThumbDensity:
    value = int(value)
    for density in RESOURCE_BROWSER_THUMB_DENSITIES:
        if density.value == value:
            return density
    if value <= RESOURCE_BROWSER_THUMB_DENSITIES[0].value:
        return RESOURCE_BROWSER_THUMB_DENSITIES[0]
    return RESOURCE_BROWSER_THUMB_DENSITIES[-1]


def resource_browser_thumb_slider_range() -> tuple[int, int]:
    return RESOURCE_BROWSER_THUMB_DENSITIES[0].value, RESOURCE_BROWSER_THUMB_DENSITIES[-1].value


def index_grid_thumb_metrics(
    *,
    available_width: int,
    target_columns: int,
    spacing: int,
    chrome_width: int,
) -> tuple[int, int, int]:
    available = max(1, int(available_width))
    spacing = max(0, int(spacing))
    chrome_width = max(0, int(chrome_width))
    target_columns = max(1, int(target_columns))

    for columns in range(target_columns, 0, -1):
        spacing_width = spacing * max(0, columns - 1)
        card_width = (available - spacing_width) // columns
        thumb_width = card_width - chrome_width
        if thumb_width >= MIN_INDEX_THUMB_WIDTH:
            thumb_width = min(int(thumb_width), MAX_INDEX_THUMB_WIDTH)
            return columns, thumb_width, int(thumb_width * INDEX_THUMB_HEIGHT_RATIO)

    thumb_width = min(max(MIN_INDEX_THUMB_WIDTH, available - chrome_width), MAX_INDEX_THUMB_WIDTH)
    return 1, int(thumb_width), int(thumb_width * INDEX_THUMB_HEIGHT_RATIO)


def index_grid_landscape_thumb_size(width: int, aspect: float = INDEX_SCENE_THUMB_ASPECT) -> tuple[int, int]:
    width = max(MIN_INDEX_THUMB_WIDTH, int(width))
    aspect = max(1.0, float(aspect or INDEX_SCENE_THUMB_ASPECT))
    return width, max(72, int(round(width / aspect)))


def resource_browser_thumb_density_tooltip(value: int) -> str:
    density = resource_browser_thumb_density_for_value(value)
    return f"缩略图：{density.label}（行高 {density.fallback_thumb_width}px）"
