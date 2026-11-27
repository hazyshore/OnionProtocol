# 卡片浏览器标签 mixin：聚合标签详情、管理和元数据能力。
from __future__ import annotations

from ui.resource_browser_v2.browser.tag_detail import ResourceBrowserTagDetailMixin
from ui.resource_browser_v2.browser.tag_manager import ResourceBrowserTagManagerMixin
from ui.resource_browser_v2.browser.tag_metadata import ResourceBrowserTagMetadataMixin


# 这个类块封装资源浏览器标签Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserTagMixin(
    ResourceBrowserTagManagerMixin,
    ResourceBrowserTagDetailMixin,
    ResourceBrowserTagMetadataMixin,
):
    pass


__all__ = ["ResourceBrowserTagMixin"]
