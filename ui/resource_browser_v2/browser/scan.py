# 卡片浏览器扫描组合 mixin：聚合初始加载、文件夹扫描和流式扫描。
from __future__ import annotations

from ui.resource_browser_v2.browser.scan_folder import ResourceBrowserScanFolderMixin
from ui.resource_browser_v2.browser.scan_initial import ResourceBrowserInitialLoadMixin
from ui.resource_browser_v2.browser.scan_stream import ResourceBrowserScanStreamMixin


# 这个类块封装资源浏览器扫描Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserScanMixin(
    ResourceBrowserInitialLoadMixin,
    ResourceBrowserScanFolderMixin,
    ResourceBrowserScanStreamMixin,
):
    pass


__all__ = ["ResourceBrowserScanMixin"]
