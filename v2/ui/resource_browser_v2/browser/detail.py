# 卡片浏览器详情 mixin：管理详情区域、预览状态和选中条目信息。
from __future__ import annotations

from ui.resource_browser_v2.browser.detail_rename import ResourceBrowserDetailRenameMixin
from ui.resource_browser_v2.browser.detail_view import ResourceBrowserDetailViewMixin


# 这个类块封装资源浏览器详情Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserDetailMixin(
    ResourceBrowserDetailViewMixin,
    ResourceBrowserDetailRenameMixin,
):
    pass


__all__ = ["ResourceBrowserDetailMixin"]
