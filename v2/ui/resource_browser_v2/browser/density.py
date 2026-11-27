# 卡片浏览器密度配置：管理缩略图尺寸、列数和滑条取值映射。
from __future__ import annotations


from app.i18n import tr
from dataclasses import dataclass


# 这个类块封装资源浏览器缩略图密度，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceBrowserThumbDensity:
    value: int
    target_columns: int
    fallback_thumb_width: int
    label: str


RESOURCE_BROWSER_THUMB_DENSITIES: tuple[ResourceBrowserThumbDensity, ...] = (
    ResourceBrowserThumbDensity(0, 7, 112, tr("card_browser.module.text_c837edc258")),
    ResourceBrowserThumbDensity(1, 6, 128, tr("card_browser.module.text_ebffe89979")),
    ResourceBrowserThumbDensity(2, 5, 144, tr("card_browser.module.text_8beedd9bb9")),
    ResourceBrowserThumbDensity(3, 4, 168, tr("card_browser.module.text_3b41eee363")),
    ResourceBrowserThumbDensity(4, 3, 196, tr("card_browser.module.text_9fc6fe7d5b")),
)

DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY = RESOURCE_BROWSER_THUMB_DENSITIES[2]
DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE = DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY.value
DEFAULT_RESOURCE_BROWSER_THUMB_WIDTH = DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY.fallback_thumb_width
MIN_INDEX_THUMB_WIDTH = 96
MAX_INDEX_THUMB_WIDTH = 220
INDEX_THUMB_HEIGHT_RATIO = 1.42
INDEX_SCENE_THUMB_ASPECT = 16 / 9


# 这个函数块负责处理资源浏览器缩略图密度用于value，服务浏览器网格、侧栏或详情的当前运行路径。
def resource_browser_thumb_density_for_value(value: int) -> ResourceBrowserThumbDensity:
    value = int(value)
    for density in RESOURCE_BROWSER_THUMB_DENSITIES:
        if density.value == value:
            return density
    if value <= RESOURCE_BROWSER_THUMB_DENSITIES[0].value:
        return RESOURCE_BROWSER_THUMB_DENSITIES[0]
    return RESOURCE_BROWSER_THUMB_DENSITIES[-1]


# 这个函数块负责处理资源浏览器缩略图sliderrange，服务浏览器网格、侧栏或详情的当前运行路径。
def resource_browser_thumb_slider_range() -> tuple[int, int]:
    return RESOURCE_BROWSER_THUMB_DENSITIES[0].value, RESOURCE_BROWSER_THUMB_DENSITIES[-1].value


# 这个函数块负责处理索引网格缩略图指标，服务浏览器网格、侧栏或详情的当前运行路径。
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


# 这个函数块负责处理索引网格landscape缩略图尺寸，服务浏览器网格、侧栏或详情的当前运行路径。
def index_grid_landscape_thumb_size(width: int, aspect: float = INDEX_SCENE_THUMB_ASPECT) -> tuple[int, int]:
    width = max(MIN_INDEX_THUMB_WIDTH, int(width))
    aspect = max(1.0, float(aspect or INDEX_SCENE_THUMB_ASPECT))
    return width, max(72, int(round(width / aspect)))


# 这个函数块负责处理资源浏览器缩略图密度提示，服务浏览器网格、侧栏或详情的当前运行路径。
def resource_browser_thumb_density_tooltip(value: int) -> str:
    density = resource_browser_thumb_density_for_value(value)
    return tr("card_browser.resource_browser_thumb_density_tooltip.text_f2d0c1ae41", value1=density.label, value2=density.fallback_thumb_width)
